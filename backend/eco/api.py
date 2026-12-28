"""Public ECO API. Device identities never satisfy the current_user dependency."""
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import StreamingResponse

from backend.auth import Principal, current_user
from backend.common import ApiError
from backend.upstream.memory_text import DIRECT, FACT, PREFERENCE
from . import service
from .memory_rules import expired, sensitive_memory
from .schemas import (
    Deleted, MemoryCreate, MemoryDoc, MemoryPatch, MemoryType, Notifications, Page, Queued,
    RecordId, ReminderAck, ReminderData, Single, SuggestInput, Suggestion, TaskData, TaskDoc,
    TaskPatch, now,
)

router = APIRouter(prefix="/api/v1", tags=["ECO"])
User = Annotated[Principal, Depends(current_user)]
Key = Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=200)]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0, le=10000)]
RevParam = Annotated[int, Query(ge=1)]
Search = Annotated[str, Query(max_length=300)]


@router.get("/eco/memory", response_model=Page[MemoryDoc])
async def memories(request: Request, user: User, q: Search = "", type: MemoryType | None = None,
                   include_expired: bool = False, offset: Offset = 0, limit: Limit = 100):
    return await service.search_memories(request, user, q, type, include_expired, offset, limit)


@router.get("/eco/memory/export", response_class=StreamingResponse,
            responses={200: {"content": {"application/x-ndjson": {}}, "description": "逐行 JSON，末行含校验摘要"}})
async def export_memories(request: Request, user: User):
    # Check reachability before sending HTTP 200 and the stream's header.
    await service.storage(request, user.owner_id, "list", {"kind": "memory", "limit": 1})
    return StreamingResponse(service.memory_export(request, user), media_type="application/x-ndjson",
                             headers={"Content-Disposition": 'attachment; filename="eco-memory.ndjson"',
                                      "Cache-Control": "no-store"})


@router.post("/eco/memory/preview", response_model=Suggestion)
async def preview_memory(value: SuggestInput, user: User):
    direct = DIRECT.match(value.text)
    content = (direct.group(1) if direct else value.text).strip()
    if len(content) > 300 or sensitive_memory({"content": content}) or any(ch in content for ch in "\n?？"):
        return {"proposed": False, "reason": "此内容不适合自动提议"}
    kind = "preference" if PREFERENCE.match(content) else "long_term" if FACT.match(content) or direct else None
    return {"proposed": bool(kind), "type": kind, "content": content if kind else None,
            "reason": "请核对后明确保存" if kind else "未找到明确记忆请求"}


@router.get("/eco/memory/{record_id}", response_model=Single[MemoryDoc])
async def get_memory(record_id: RecordId, request: Request, user: User, include_expired: bool = False):
    reply = await service.storage(request, user.owner_id, "get", {"kind": "memory", "id": record_id})
    if not service.owned_memory(reply.get("item"), user.owner_id) or reply["item"]["id"] != record_id:
        raise ApiError(404, "RECORD_NOT_FOUND", "未找到本人在当前范围内的记录")
    data = reply["item"]["data"]
    await service.require_project(request, user, data)
    if not include_expired and expired(data, now()):
        raise ApiError(410, "MEMORY_EXPIRED", "该记忆已过期")
    return reply


@router.post("/eco/memory", response_model=Single[MemoryDoc] | Queued)
async def create_memory(value: MemoryCreate, request: Request, response: Response, user: User,
                        key: Key = None, queue_if_offline: bool = False):
    data = service.memory_document(value)
    await service.require_project(request, user, data)
    if queue_if_offline and data.get("project_ref"):
        raise ApiError(409, "PROJECT_ONLINE_REQUIRED", "工程记忆关联需要在线核验项目授权")
    return await service.write(request, response, user, "memory", "create", data=data,
                               queue=queue_if_offline, key=key)


@router.patch("/eco/memory/{record_id}", response_model=Single[MemoryDoc])
async def update_memory(record_id: RecordId, value: MemoryPatch, request: Request, response: Response,
                        user: User, key: Key = None):
    # Recheck the grant even if this is an ordinary field edit to a linked note.
    await get_memory(record_id, request, user, include_expired=True)
    return await patch_record("memory", record_id, value, request, response, user, key, False)


async def patch_record(kind, record_id, value, request, response, user, key, queue):
    patch = value.model_dump(mode="json", exclude={"revision"}, exclude_unset=True)
    return await service.write(request, response, user, kind, "update", data=patch,
                               record_id=record_id, revision=value.revision, patch=True, key=key, queue=queue)


async def delete(kind, record_id, request, response, user, revision, confirm, key):
    if not confirm:
        raise ApiError(409, "CONFIRM_REQUIRED", "永久删除需要明确确认")
    return await service.write(request, response, user, kind, "delete", record_id=record_id,
                               revision=revision, key=key)


@router.delete("/eco/memory/{record_id}", response_model=Deleted)
async def delete_memory(record_id: RecordId, request: Request, response: Response, user: User,
                        revision: RevParam, confirm: bool = False, key: Key = None):
    return await delete("memory", record_id, request, response, user, revision, confirm, key)


@router.get("/eco/tasks", response_model=Page[TaskDoc])
async def tasks(request: Request, user: User, q: Search = "", completed: bool | None = None,
                offset: Offset = 0, limit: Limit = 100):
    filters = {} if completed is None else {"completed": completed}
    return await service.storage(request, user.owner_id, "list", {"kind": "tasks", "q": q, "filter": filters,
                                 "limit": limit, "offset": offset, "order": "newest"})


@router.get("/eco/tasks/{record_id}", response_model=Single[TaskDoc])
async def get_task(record_id: RecordId, request: Request, user: User):
    return await service.storage(request, user.owner_id, "get", {"kind": "tasks", "id": record_id})


@router.post("/eco/tasks", response_model=Single[TaskDoc] | Queued)
async def create_task(value: TaskData, request: Request, response: Response, user: User, key: Key = None,
                      queue_if_offline: bool = False):
    return await service.write(request, response, user, "tasks", "create", data=value.model_dump(mode="json", by_alias=True),
                               key=key, queue=queue_if_offline)


@router.patch("/eco/tasks/{record_id}", response_model=Single[TaskDoc] | Queued)
async def update_task(record_id: RecordId, value: TaskPatch, request: Request, response: Response,
                      user: User, key: Key = None, queue_if_offline: bool = False):
    return await patch_record("tasks", record_id, value, request, response, user, key, queue_if_offline)


@router.delete("/eco/tasks/{record_id}", response_model=Deleted)
async def delete_task(record_id: RecordId, request: Request, response: Response, user: User,
                      revision: RevParam, confirm: bool = False, key: Key = None):
    return await delete("tasks", record_id, request, response, user, revision, confirm, key)


@router.get("/eco/reminders", response_model=Page[TaskDoc])
async def reminders(request: Request, user: User, offset: Offset = 0, limit: Limit = 100):
    return await service.storage(request, user.owner_id, "list", {"kind": "reminders", "limit": limit,
                                 "offset": offset, "order": "newest"})


@router.get("/eco/reminders/{record_id}", response_model=Single[TaskDoc])
async def get_reminder(record_id: RecordId, request: Request, user: User):
    return await service.storage(request, user.owner_id, "get", {"kind": "reminders", "id": record_id})


@router.post("/eco/reminders", response_model=Single[TaskDoc] | Queued)
async def create_reminder(value: ReminderData, request: Request, response: Response, user: User,
                          key: Key = None, queue_if_offline: bool = False):
    return await service.write(request, response, user, "reminders", "create",
                               data=value.model_dump(mode="json", by_alias=True), key=key, queue=queue_if_offline)


@router.patch("/eco/reminders/{record_id}", response_model=Single[TaskDoc] | Queued)
async def update_reminder(record_id: RecordId, value: TaskPatch, request: Request, response: Response,
                          user: User, key: Key = None, queue_if_offline: bool = False):
    return await patch_record("reminders", record_id, value, request, response, user, key, queue_if_offline)


@router.delete("/eco/reminders/{record_id}", response_model=Deleted)
async def delete_reminder(record_id: RecordId, request: Request, response: Response, user: User,
                          revision: RevParam, confirm: bool = False, key: Key = None):
    return await delete("reminders", record_id, request, response, user, revision, confirm, key)


@router.get("/notifications", response_model=Notifications)
async def notifications(request: Request, user: User, limit: Limit = 100, offset: Offset = 0):
    return await service.due_items(request, user.owner_id, offset, limit)


@router.post("/notifications/{record_id}/ack", response_model=Single[TaskDoc])
async def acknowledge(record_id: RecordId, value: ReminderAck, request: Request, response: Response,
                      user: User, key: Key = None):
    kind, _, _ = value.occurrence_id.partition(":")
    if kind not in ("tasks", "reminders"):
        raise ApiError(422, "INVALID_OCCURRENCE", "期次编号不属于提醒")
    return await service.write(request, response, user, kind, "update",
                               data={"ack_occurrence_id": value.occurrence_id}, record_id=record_id,
                               revision=value.revision, patch=True, key=key)

"""Pure ECO business rules executed within the data-owning node's transaction."""
import re
from datetime import datetime
from typing import Iterable

from pydantic import ValidationError

from backend.upstream.memory_text import SENSITIVITY, SUBJECT, normalized
from backend.upstream.reminders import reminder_window
from .schemas import MemoryData, MemoryPatch, ReminderData, TaskData, TaskPatch, now


def expired(data, reference):
    return bool(data.get("expires_at") and datetime.fromisoformat(data["expires_at"]) <= reference)


def sensitive_memory(data):
    if data.get("sensitive"):
        return True
    # Check the same text that participates in ranking, including legacy metadata.
    text = " ".join([data["content"], data.get("summary", ""), *data.get("tags", [])])
    folded = normalized(text)
    return bool(SENSITIVITY.search(folded) or re.search(r"(?<![a-z0-9])bearer\s+\S+", folded))


def protect_memory(data):
    if sensitive_memory(data):
        data["sensitive"] = True
    if data.get("sensitive") or data.get("type") == "project" or data.get("project_ref") is not None:
        data["permission_scope"] = "private"
    # v1 has no embedding provider. Never retain a stale reference across revisions.
    data["embedding_reference"] = None
    return data


def subject_of(content):
    match = SUBJECT.match(normalized(content))
    return normalized(match.group("zh") or match.group("en")) if match else None


def check_duplicate(data: dict, candidates: Iterable[dict], current_id: str | None):
    """Keep project boundaries and archive state when coalescing equivalent memories."""
    from home_node.errors import StorageFault

    content = normalized(data["content"])
    subject = subject_of(content)
    reference = now()
    if not data.get("active", True) or expired(data, reference):
        return None
    for row in candidates:
        other = row["data"]
        if (row["id"] == current_id or data["type"] != other.get("type")
                or data.get("project_ref") != other.get("project_ref")
                or not other.get("active", True) or expired(other, reference)):
            continue
        if normalized(other["content"]) == content:
            if current_id:
                raise StorageFault(409, "DUPLICATE_MEMORY", "已有同类记忆，请编辑目标记录")
            return row
        if subject and subject_of(other["content"]) == subject:
            raise StorageFault(409, "MEMORY_CONFLICT", "同一属性已有其他值，请核对并按修订号编辑")
    return None


def current_notification(row, reference):
    data = row["data"]
    if not data.get("remind_at") or data.get("completed") or data.get("paused"):
        return None
    due, upcoming = reminder_window(datetime.fromisoformat(data["remind_at"]),
                                    data.get("repeat"), data.get("timezone"), reference)
    if not due or (data.get("last_ack_at") and datetime.fromisoformat(data["last_ack_at"]) >= due):
        return None
    occurrence = due.isoformat()
    return {"id": row["id"], "kind": row["kind"], "title": data["title"], "revision": row["revision"],
            "occurrence_id": f"{row['kind']}:{row['id']}:{row['revision']}:{occurrence}",
            "occurrence_at": occurrence, "next_at": upcoming.isoformat() if upcoming else None}


def apply_patch(kind, current_row, patch):
    """A retry is resolved by its receipt before touching current row contents."""
    from home_node.errors import StorageFault

    original = current_row["data"]
    if kind in ("tasks", "reminders") and set(patch) == {"ack_occurrence_id"}:
        due = current_notification(current_row, now())
        if not due or due["occurrence_id"] != patch["ack_occurrence_id"]:
            raise StorageFault(409, "OCCURRENCE_CHANGED", "提醒期次已经变化，请刷新后确认")
        return {**original, "last_ack_at": due["occurrence_at"]}

    if kind == "memory":
        validator, model = MemoryPatch, MemoryData
    elif kind in ("tasks", "reminders"):
        validator, model = TaskPatch, (TaskData if kind == "tasks" else ReminderData)
    else:
        raise StorageFault(422, "INVALID_ECO_KIND", "该记录类型不支持局部编辑")
    try:
        edits = validator.model_validate({**patch, "revision": current_row["revision"]})
        changes = edits.model_dump(mode="json", exclude_unset=True, exclude={"revision"})
        if not changes:
            raise StorageFault(422, "EMPTY_PATCH", "请至少修改一个字段")
        # Source and acknowledgement metadata are owned exclusively by the service.
        owned = {k: original[k] for k in ("source", "origin", "last_ack_at", "embedding_reference") if k in original}
        fields = {k: v for k, v in original.items() if k not in owned}
        result = model.model_validate({**fields, **changes}).model_dump(mode="json", by_alias=True)
    except ValidationError:
        raise StorageFault(422, "INVALID_ECO_RECORD", "更新后的记录字段或日程组合无效") from None
    result.update(owned)
    if kind == "memory":
        return protect_memory(result)
    rescheduled = any(result.get(k) != original.get(k) for k in ("remind_at", "repeat", "timezone"))
    reopened = original["completed"] and not result["completed"]
    if rescheduled or (reopened and not result.get("repeat")):
        result["last_ack_at"] = None
    return result

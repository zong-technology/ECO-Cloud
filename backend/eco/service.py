"""User-scoped ECO application operations. Persistence is reached only via the v1 node contract."""
import asyncio
import hashlib
import heapq
import json
import re
from datetime import datetime
from urllib.parse import quote
from uuid import uuid4

import httpx
from pydantic import ValidationError

from backend.common import ApiError, publish
from backend.storage import dispatch
from backend.upstream.memory_text import normalized, terms
from .memory_rules import current_notification, expired, protect_memory, sensitive_memory
from .schemas import MemoryDoc, Row, now


async def storage(conn, owner, op, payload, key=None):
    return await dispatch(conn, owner, "eco", op, payload, key)


async def project_allowed(request, user, project_id, cache):
    if project_id not in cache:
        # Traverse the published authorization boundary even in the modular monolith.
        # The ASGI transport binds this operation to the current app and never contacts a host.
        headers = {"Authorization": request.headers.get("authorization", "")}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=request.app),
                                     base_url="http://localhost", timeout=5.0) as client:
            try:
                async with asyncio.timeout(5):
                    response = await client.get("/api/v1/eco/deskbox/projects/" + quote(project_id, safe=""),
                                                headers=headers)
            except TimeoutError:
                raise ApiError(504, "PROJECT_AUTH_TIMEOUT", "项目授权核验超时") from None
        if response.status_code in {403, 404}:
            cache[project_id] = False
        elif response.status_code == 200:
            project = response.json()["item"]
            cache[project_id] = (project["user_id"] == user.owner_id and project["id"] == project_id
                                 and project["kind"] == "projects" and project["project_id"] is None)
        else:
            raise ApiError(response.status_code, "PROJECT_AUTH_UNAVAILABLE", "项目授权服务暂时不可用")
    return cache[project_id]


async def require_project(request, user, data):
    if data.get("project_ref") and not await project_allowed(request, user, data["project_ref"], {}):
        raise ApiError(403, "PROJECT_GRANT_REQUIRED", "关联这条工程记忆需要有效的项目读取授权")


async def page_batches(conn, owner, kind, *, filters=None, newest=False, max_items=None):
    offset = 0
    while max_items is None or offset < max_items:
        count = min(24, max_items - offset) if max_items is not None else 24
        reply = await storage(conn, owner, "list", {"kind": kind, "limit": count, "offset": offset,
                              "filter": filters or {}, "order": "newest" if newest else "created"})
        yield reply["items"]
        offset += len(reply["items"])
        if not reply["items"] or offset >= reply["total"]:
            break


async def pages(conn, owner, kind, **options):
    async for batch in page_batches(conn, owner, kind, **options):
        for row in batch:
            yield row


def owned_memory(row, owner):
    """Check the v1 node reply before ranking, counting, exporting or sharing."""
    if (not isinstance(row, dict) or row.get("user_id") != owner
            or row.get("kind") != "memory" or row.get("project_id") is not None):
        return False
    try:
        doc = Row[MemoryDoc].model_validate(row).data
    except ValidationError:
        return False
    # Never infer a missing classification or parse a naive/epoch value as an authorization deadline.
    if "type" not in row["data"] or doc.project_ref != row["data"].get("project_ref"):
        return False
    if doc.expires_at is not None:
        try:
            if datetime.fromisoformat(row["data"]["expires_at"]).tzinfo is None:
                return False
        except (TypeError, ValueError):
            return False
    return True


async def visible_memories(request, user, *, kind=None, include_expired=False, newest=True):
    filters = {"type": kind} if kind else {}
    async for batch in page_batches(request, user.owner_id, "memory", filters=filters, newest=newest):
        # Grants expire with this node page, including during a long export.
        grants = {}
        for row in batch:
            if not owned_memory(row, user.owner_id):
                continue
            data = row["data"]
            if kind and data["type"] != kind:
                continue
            project = data.get("project_ref")
            if project and not await project_allowed(request, user, project, grants):
                continue
            if include_expired or not expired(data, now()):
                yield row


def query_weights(text):
    # Same weighted Chinese bigrams/trigrams and English whole-word matches as the Alpha MemoryEngine.
    return {term: 1 if len(term) == 2 and not term.isascii() else 2 for term in terms(text)}


def relevance(data, weights, phrase=None):
    haystack = " ".join([data["content"], data.get("summary", ""), *data.get("tags", [])])
    words = terms(haystack)
    score = sum(weights[term] for term in words & weights.keys())
    if phrase and phrase.search(normalized(haystack)):
        score += max(1, sum(weights.values()))
    return score, -len(words), data.get("importance", 3), data.get("confidence", 1)


async def search_memories(request, user, query, kind, include_expired, offset, limit):
    total = 0
    selected = []
    projects = set()
    weights = query_weights(query)
    needle = normalized(query)
    if query.strip() and not needle:
        return {"items": [], "total": 0, "offset": offset, "limit": limit}
    # Apply the same ASCII word boundaries as terms(), without breaking Han substring searches.
    left = r"(?<![a-z0-9])" if re.match("[a-z0-9]", needle) else ""
    right = r"(?![a-z0-9])" if re.search("[a-z0-9]$", needle) else ""
    phrase = re.compile(left + re.escape(needle) + right) if needle else None
    async for row in visible_memories(request, user, kind=kind, include_expired=include_expired):
        if not needle:
            if offset <= total < offset + limit:
                selected.append(row)
        else:
            rank = relevance(row["data"], weights, phrase)
            if rank[0] <= 0:
                continue
            entry = (rank, row["updated_at"], row["id"], row)
            if len(selected) < offset + limit:
                heapq.heappush(selected, entry)
            elif entry[:3] > selected[0][:3]:
                heapq.heapreplace(selected, entry)
        total += 1
        if project := row["data"].get("project_ref"):
            projects.add(project)
    # Counts also disclose matches. Discard the whole response if a contributing grant changed.
    for project in projects:
        if not await project_allowed(request, user, project, {}):
            raise ApiError(403, "PROJECT_GRANT_REQUIRED", "项目读取授权已变化，请刷新记忆列表")
    if needle:
        selected = [entry[-1] for entry in sorted(selected, reverse=True)[offset:]]
    return {"items": selected, "total": total, "offset": offset, "limit": limit}


def shareable_memory(row, owner):
    if not owned_memory(row, owner):
        return False
    data = row["data"]
    return (data["type"] != "project" and data.get("project_ref") is None
            and data.get("permission_scope") == "model_context" and data.get("active") is True
            and data.get("sensitive") is False and not sensitive_memory(data) and not expired(data, now()))


async def related_memories(request_or_ws, user_id, query, *, consent=False, limit=4, byte_budget=1800):
    """Only pre-authorized records enter an explicitly opted-in turn; bounded context in UTF-8."""
    if consent is not True or limit <= 0 or byte_budget <= 0:
        return []
    weights = query_weights(query[:3000])
    if not weights:
        return []
    ranked = []
    budget = min(byte_budget, 6000)
    filters = {"permission_scope": "model_context", "active": True}
    async for row in pages(request_or_ws, user_id, "memory", filters=filters, newest=True, max_items=1000):
        if not shareable_memory(row, user_id):
            continue
        size = len(row["data"]["content"].encode())
        if size > budget:
            continue
        rank = relevance(row["data"], weights)
        if rank[0] > 0:
            ranked.append((rank, row["updated_at"], row["id"], row["revision"], row["data"]["content"]))
    selected = []
    # Re-read at most five candidates. A long scan can outlive a sharing decision.
    for _, _, record_id, revision, text in sorted(ranked, reverse=True):
        size = len(text.encode())
        if size <= budget:
            selected.append((record_id, revision, text))
            budget -= size
            if len(selected) >= min(limit, 5):
                break
    result = []
    for record_id, revision, text in selected:
        try:
            reply = await storage(request_or_ws, user_id, "get", {"kind": "memory", "id": record_id})
        except ApiError as exc:
            if exc.status == 404:
                continue
            raise
        row = reply.get("item")
        if (shareable_memory(row, user_id) and row["id"] == record_id
                and row["revision"] == revision and row["data"]["content"] == text):
            result.append({"id": record_id, "content": text})
    return result


def memory_document(value, origin=None):
    data = value.model_dump(mode="json", by_alias=True, exclude={"confirmed"})
    data.update(source="eco_alpha" if origin else "manual", origin=origin)
    return protect_memory(data)


async def write(request, response, user, kind, op, *, data=None, record_id=None,
                revision=None, queue=False, key=None, patch=False):
    payload = {"kind": kind}
    if record_id:
        payload["id"] = record_id
    if data is not None:
        payload["data"] = data
    if revision is not None:
        payload["expected_revision"] = revision
    if patch:
        payload["eco_patch"] = True
    if queue:
        if not key:
            raise ApiError(422, "IDEMPOTENCY_KEY_REQUIRED", "离线暂存需要 Idempotency-Key")
        payload["queue_if_offline"] = True
    reply = await storage(request, user.owner_id, op, payload, key)
    if reply.get("queued"):
        response.status_code = 202
        return reply
    record = reply.get("item", {})
    publish(request, user.owner_id, f"eco.{kind}.{op}", record.get("id", record_id))
    return reply


async def memory_export(request, user):
    """NDJSON trailer allows clients to reject an interrupted export."""
    digest = hashlib.sha256()
    count = 0
    yield b'{"format":"eco.memory.ndjson","version":1}\n'
    async for row in visible_memories(request, user, include_expired=True, newest=False):
        data = (json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
        digest.update(data)
        count += 1
        yield data
    yield (json.dumps({"complete": True, "count": count, "sha256": digest.hexdigest()}) + "\n").encode()


async def due_items(conn, owner, offset=0, limit=100):
    reference = now()
    total = 0
    earliest = []
    for kind in ("reminders", "tasks"):
        async for row in pages(conn, owner, kind, filters={"completed": False, "paused": False}):
            due = current_notification(row, reference)
            if due:
                total += 1
                earliest.append(due)
                # Avoid retaining a whole account's past-due records.
                if len(earliest) >= 2 * (limit + offset):
                    earliest.sort(key=lambda x: (x["occurrence_at"], x["id"]))
                    del earliest[limit + offset:]
    earliest.sort(key=lambda x: (x["occurrence_at"], x["id"]))
    return {"items": earliest[offset:offset + limit], "evaluated_at": reference, "total": total}


async def stream_due_events(ws, owner_id, emit):
    """Send one metadata event per outstanding occurrence during this subscription."""
    seen = set()
    unavailable = False
    while True:
        try:
            # One account can receive the oldest 100 outstanding notifications per batch.
            reply = await due_items(ws, owner_id, limit=100)
        except ApiError as error:
            if error.status not in {503, 504, 429}:
                raise
            if not unavailable:
                await emit({"type": "eco.reminders.unavailable", "version": 1, "code": error.code})
            unavailable = True
        else:
            outstanding = set()
            for item in reply["items"]:
                occurrence = item["occurrence_id"]
                outstanding.add(occurrence)
                if occurrence not in seen:
                    await emit({"version": 1, "event_id": uuid4().hex, "type": "eco.reminder.due",
                                "id": item["id"], "occurrence_id": occurrence})
            seen = outstanding
            unavailable = False
        await asyncio.sleep(30)

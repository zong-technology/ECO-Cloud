import hashlib
import re

from fastapi import Request

from backend.auth import Principal
from backend.common import ApiError, publish
from backend.storage import dispatch
from .models import Id, Summary

def write_key(request: Request):
    key = request.headers.get("idempotency-key")
    if key is not None and not re.fullmatch(r"[a-zA-Z0-9_:.@-]{1,128}", key):
        raise ApiError(422, "BAD_IDEMPOTENCY_KEY", "幂等键需为 1 至 128 位可打印标识符")
    return key


def derive_key(*parts):
    return hashlib.sha256("\0".join(str(x) for x in parts).encode()).hexdigest()


async def operate(request: Request, user: Principal, kind: str, project_id: str | None,
                  operation: str, *, key=None, **payload):
    if user.kind != "user" or "deskbox" not in user.scopes:
        raise ApiError(403, "DESKBOX_SCOPE", "当前身份无工程数据访问权限")
    args = {"kind": kind, **payload}
    if project_id:
        args["project_id"] = project_id
    response = await dispatch(request, user.id, "deskbox", operation, args, key)
    if operation in {"create", "update", "delete", "file_finish"} and hasattr(request.app.state, "listeners"):
        target = response.get("item", {}).get("id", response.get("id"))
        publish(request, user.id, "deskbox." + kind + "." + operation, target)
    return response


async def project_row(request: Request, user: Principal, project_id: Id):
    return (await operate(request, user, "projects", None, "get", id=project_id))["item"]


async def check_links(request, user, project_id, data):
    for field, kind in (("tag_id", "tags"), ("evidence_file_id", "files")):
        if related := data.get(field):
            await operate(request, user, kind, project_id, "get", id=related)


async def summary(request, user, project_id):
    project = await project_row(request, user, project_id)
    values = {}
    counts = [("tasks", "tasks", {}), ("done", "tasks", {"status": "done"}),
              ("doing", "tasks", {"status": "doing"}), ("events", "events", {}),
              ("issues", "events", {"category": "issue"}), ("files", "files", {}),
              ("tags", "tags", {}), ("instruments", "instruments", {}), ("validation", "validation", {})]
    for label, kind, filters in counts:
        page = await operate(request, user, kind, project_id, "list", limit=1, filter=filters)
        values[label] = page["total"]
    return Summary(project_id=project_id, name=project["data"]["name"], stage=project["data"].get("stage", ""),
                   **values, open=values["tasks"] - values["doing"] - values["done"],
                   task_completion=round(values["done"] / values["tasks"], 4) if values["tasks"] else None)

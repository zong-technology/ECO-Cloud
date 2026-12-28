from datetime import UTC, date, datetime

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, TypeAdapter, ValidationError

from backend.clock import utc_now
from backend.auth import Principal, current_user
from backend.common import ApiError
from .models import Confirm, Event, Grant, Id, Item, Page, ProposalIn, Receipt, Report, Row, ScopeName, Summary, Task
from .service import derive_key, operate, project_row, summary, write_key

router = APIRouter(tags=["DeskBox 项目授权联动"])
BRIDGE = "/api/v1/eco/deskbox"
OWNER = "/api/v1/deskbox/bridge"
Who = Depends(current_user)
GRANT_SCOPES = TypeAdapter(list[ScopeName])


def grant_id(user_id, project_id):
    return derive_key("eco-grant-v1", user_id, project_id)


async def grant_record(request, user, project_id):
    try:
        result = await operate(request, user, "grants", project_id, "get", id=grant_id(user.id, project_id))
    except ApiError as error:
        if error.status == 404:
            raise ApiError(403, "PROJECT_GRANT_REQUIRED", "当前项目尚未授权此联动操作") from None
        raise
    return result["item"]


async def require(request, user, project_id, scope):
    row = await grant_record(request, user, project_id)
    # Stored grants may predate the current PUT validator. Never match substrings or mapping keys.
    data = row.get("data")
    try:
        scopes = GRANT_SCOPES.validate_python(data.get("scopes") if isinstance(data, dict) else None, strict=True)
    except ValidationError:
        scopes = []
    if (scope not in scopes or data.get("client") != "eco-v1" or row.get("kind") != "grants"
            or row.get("user_id") != user.id or row.get("project_id") != project_id
            or row.get("id") != grant_id(user.id, project_id)):
        raise ApiError(403, "PROJECT_SCOPE_DENIED", "当前项目尚未授权此联动操作")
    return row


@router.get(OWNER + "/grants/{project_id}", response_model=Item)
async def show_grant(project_id: Id, request: Request, user: Principal = Who):
    return await operate(request, user, "grants", project_id, "get", id=grant_id(user.id, project_id))


@router.put(OWNER + "/grants/{project_id}", response_model=Item)
async def save_grant(project_id: Id, body: Grant, request: Request, user: Principal = Who):
    await project_row(request, user, project_id)
    args = {"id": grant_id(user.id, project_id), "data": {"scopes": body.scopes, "client": "eco-v1"}}
    if body.expected_revision:
        args["expected_revision"] = body.expected_revision
    return await operate(request, user, "grants", project_id, "update" if body.expected_revision else "create",
                         **args, key=write_key(request))


@router.get(BRIDGE + "/projects", response_model=Page)
async def granted_projects(request: Request, limit: int = Query(50, ge=1, le=100),
                           offset: int = Query(0, ge=0), user: Principal = Who):
    # Scope filtering happens in DeskBox. Never return counts of ungranted projects.
    visible = []
    visited = 0
    while True:
        page = await operate(request, user, "projects", None, "list", offset=visited, limit=100)
        for row in page["items"]:
            try:
                await require(request, user, row["id"], "projects.read")
            except ApiError as error:
                if error.code in ("PROJECT_GRANT_REQUIRED", "PROJECT_SCOPE_DENIED"):
                    continue
                raise
            visible.append(row)
        visited += len(page["items"])
        if not page["items"] or visited >= page["total"]:
            break
    return {"items": visible[offset:offset + limit], "total": len(visible), "offset": offset, "limit": limit}


@router.get(BRIDGE + "/projects/{project_id}", response_model=Item)
async def read_project(request: Request, user: Principal = Who, project_id: Id = ...):
    await require(request, user, project_id, "projects.read")
    return {"item": await project_row(request, user, project_id)}


@router.get(BRIDGE + "/projects/{project_id}/summary", response_model=Summary)
async def read_summary(project_id: Id, request: Request, user: Principal = Who):
    await require(request, user, project_id, "reports.read")
    return await summary(request, user, project_id)


def shared_list(kind, scope, suffix=None, **filters):
    async def read(project_id: Id, request: Request, q: str = Query("", max_length=300),
                   limit: int = Query(100, ge=1, le=300), offset: int = Query(0, ge=0), user: Principal = Who):
        await require(request, user, project_id, scope)
        return await operate(request, user, kind, project_id, "list", q=q, filter=filters, limit=limit, offset=offset)
    name = suffix or kind
    router.add_api_route(BRIDGE + "/projects/{project_id}/" + name, read, methods=["GET"], response_model=Page,
                         name="granted_" + name)


shared_list("tasks", "tasks.read")
shared_list("events", "events.read")
shared_list("events", "events.read", suffix="issues", category="issue")
shared_list("files", "files.read")


@router.get(BRIDGE + "/projects/{project_id}/report", response_model=Report)
async def report(project_id: Id, request: Request, day: date | None = None, user: Principal = Who):
    await require(request, user, project_id, "reports.read")
    day = day or utc_now().date()
    overview = await summary(request, user, project_id)
    rows = {}
    truncated = False
    for kind in ("tasks", "events"):
        page_offset = 0
        rows[kind] = []
        while True:
            page = await operate(request, user, kind, project_id, "list", limit=128, offset=page_offset, order="newest")
            items = page["items"]
            rows[kind].extend(r for r in items if datetime.fromisoformat(r["updated_at"]).astimezone(UTC).date() == day)
            page_offset += len(items)
            if not items or page_offset >= page["total"] or datetime.fromisoformat(items[-1]["updated_at"]).astimezone(UTC).date() < day:
                break
            if len(rows[kind]) >= 128 or page_offset >= 4096:
                truncated = True
                break
        if len(rows[kind]) > 128:
            truncated = True
        rows[kind] = rows[kind][:128]
    return Report(project_id=project_id, date=day, title=f"{overview.name} 工程日报", summary=overview,
                  tasks=rows["tasks"], events=rows["events"], truncated=truncated)


class Checklist(BaseModel):
    project_id: str
    items: list[Row]
    pending: int
    truncated: bool


@router.get(BRIDGE + "/projects/{project_id}/checklist", response_model=Checklist)
async def checklist(project_id: Id, request: Request, user: Principal = Who):
    await require(request, user, project_id, "reports.read")
    data = await operate(request, user, "validation", project_id, "list", limit=128, filter={"result": "pending"})
    return {"project_id": project_id, "items": data["items"], "pending": data["total"], "truncated": data["total"] > len(data["items"])}


@router.post(BRIDGE + "/proposals", response_model=Item)
async def propose(body: ProposalIn, request: Request, user: Principal = Who):
    grant = await require(request, user, body.project_id, body.kind + ".create")
    data = {"kind": body.kind, "title": body.title, "description": body.description, "grant_revision": grant["revision"]}
    return await operate(request, user, "proposals", body.project_id, "create", data=data, key=write_key(request),
                         requires={"kind": "grants", "id": grant["id"], "revision": grant["revision"]})


@router.post(BRIDGE + "/proposals/{proposal_id}/confirm", response_model=Receipt)
async def confirm(proposal_id: Id, body: Confirm, request: Request, user: Principal = Who):
    proposal = (await operate(request, user, "proposals", body.project_id, "get", id=proposal_id))["item"]
    fields = proposal["data"]
    kind = fields["kind"]
    grant = await require(request, user, body.project_id, kind + ".create")
    if proposal["revision"] != body.expected_revision or grant["revision"] != fields["grant_revision"]:
        raise ApiError(409, "STALE_PROPOSAL", "提议或项目授权已变化，请重新提交提议")
    details = {"title": fields["title"], "description": fields["description"]}
    record = Event(**details, category="issue") if kind == "events" else Task(**details)
    target_id = derive_key("eco-approved-v1", user.id, body.project_id, proposal_id)
    result = await operate(request, user, kind, body.project_id, "create", id=target_id,
                           data={**record.model_dump(mode="json"), "source": "eco", "proposal_id": proposal_id},
                           requires={"kind": "grants", "id": grant["id"], "revision": grant["revision"]},
                           key=derive_key("confirm", target_id))
    return {"status": "confirmed", "proposal_id": proposal_id, **result}

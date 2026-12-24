from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field, create_model, field_validator

from backend.auth import Principal, current_user
from backend.common import Input, publish
from .models import Delete, Event, Id, Instrument, Item, Page, Project, Removed, Summary, Tag, Task, Validation
from .service import check_links, operate, summary, write_key

router = APIRouter(prefix="/api/v1/deskbox", tags=["DeskBox 工程"])
Who = Depends(current_user)


@router.get("/projects", response_model=Page)
async def projects(request: Request, q: str = Query("", max_length=300), limit: int = Query(100, ge=1, le=1000),
                   offset: int = Query(0, ge=0), user: Principal = Who):
    return await operate(request, user, "projects", None, "list", q=q, limit=limit, offset=offset)


@router.post("/projects", response_model=Item)
async def new_project(body: Project, request: Request, user: Principal = Who):
    return await operate(request, user, "projects", None, "create", data=body.model_dump(mode="json"), key=write_key(request))


class ConfirmBinding(Input):
    confirmed: Literal[True]

    @field_validator("confirmed", mode="before")
    @classmethod
    def explicit_consent(cls, value):
        if value is not True:
            raise ValueError("请明确确认同步项目")
        return value


class StartSync(ConfirmBinding):
    project: Project


class BindExisting(ConfirmBinding):
    target_id: Id
    expected_revision: int = Field(ge=1, strict=True)


class Binding(Item):
    changed: bool


@router.put("/project-bindings/{native_id}", response_model=Binding)
async def bind_project(native_id: Id, body: StartSync | BindExisting, request: Request, user: Principal = Who):
    if isinstance(body, StartSync):
        params = {"data": body.project.model_dump(mode="json")}
        action = "create"
    else:
        params = {"target_id": body.target_id, "expected_revision": body.expected_revision}
        action = "update"
    result = await operate(request, user, "projects", None, "bind_project", native_id=native_id, **params)
    if result["changed"] and hasattr(request.app.state, "listeners"):
        publish(request, user.id, "deskbox.projects." + action, result["item"]["id"])
    return result


@router.get("/projects/{project_id}/summary", response_model=Summary)
async def project_summary(project_id: Id, request: Request, user: Principal = Who):
    return await summary(request, user, project_id)


@router.get("/projects/{project_id}", response_model=Item)
async def project(project_id: Id, request: Request, user: Principal = Who):
    return await operate(request, user, "projects", None, "get", id=project_id)


class ProjectEdit(Input):
    expected_revision: int = Field(ge=1)
    data: Project


@router.patch("/projects/{project_id}", response_model=Item)
async def edit_project(project_id: Id, body: ProjectEdit, request: Request, user: Principal = Who):
    return await operate(request, user, "projects", None, "update", id=project_id, expected_revision=body.expected_revision,
                         data=body.data.model_dump(mode="json", exclude_unset=True), deskbox_patch=True, key=write_key(request))


def collection(kind, fields):
    # Each route publishes its own concrete create and revision schema in OpenAPI.
    create_schema = create_model(fields.__name__ + "InProject", project_id=(Id, ...), __base__=fields)
    edit_schema = create_model(fields.__name__ + "Revision", expected_revision=(int, Field(ge=1)),
                               data=(fields, ...), __base__=Input)

    async def search(project_id: Id, request: Request, q: str = Query("", max_length=300),
                     limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0), user: Principal = Who):
        return await operate(request, user, kind, project_id, "list", q=q, limit=limit, offset=offset)

    async def add(body: create_schema, request: Request, user: Principal = Who):
        data = body.model_dump(mode="json", exclude={"project_id"})
        await check_links(request, user, body.project_id, data)
        return await operate(request, user, kind, body.project_id, "create", data=data, key=write_key(request))

    async def get(project_id: Id, item_id: Id, request: Request, user: Principal = Who):
        return await operate(request, user, kind, project_id, "get", id=item_id)

    async def edit(project_id: Id, item_id: Id, body: edit_schema, request: Request, user: Principal = Who):
        data = body.data.model_dump(mode="json", exclude_unset=True)
        await check_links(request, user, project_id, data)
        return await operate(request, user, kind, project_id, "update", id=item_id, data=data, deskbox_patch=True,
                             expected_revision=body.expected_revision, key=write_key(request))

    async def remove(project_id: Id, item_id: Id, body: Delete, request: Request, user: Principal = Who):
        return await operate(request, user, kind, project_id, "delete", id=item_id,
                             expected_revision=body.expected_revision, key=write_key(request))

    async def history(project_id: Id, item_id: Id, request: Request, limit: int = Query(100, ge=1, le=1000),
                      offset: int = Query(0, ge=0), user: Principal = Who):
        return await operate(request, user, kind, project_id, "history", id=item_id, limit=limit, offset=offset)

    routes = [("", search, "GET", Page), ("", add, "POST", Item), ("/{item_id}", get, "GET", Item),
              ("/{item_id}", edit, "PATCH", Item), ("/{item_id}/history", history, "GET", Page)]
    if kind == "tasks":
        routes.append(("/{item_id}", remove, "DELETE", Removed))
    for suffix, handler, method, response in routes:
        router.add_api_route("/" + kind + suffix, handler, methods=[method], response_model=response,
                             name=kind + "_" + handler.__name__)


for resource, schema in (("tasks", Task), ("events", Event), ("tags", Tag), ("instruments", Instrument),
                         ("validation", Validation)):
    collection(resource, schema)

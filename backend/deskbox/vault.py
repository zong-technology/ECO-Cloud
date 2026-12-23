"""User-scoped transfer tickets, outbound node relay and content-free progress."""
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import Field

from backend.auth import Principal, current_user
from backend.common import ApiError, Input, control
from backend.storage import dispatch
from home_node.records import now

router=APIRouter(prefix="/api/v1/deskbox/vault",tags=["DeskBox 资料备份与恢复中心"])


def account(user: Principal=Depends(current_user)):
    if "deskbox" not in user.scopes:
        raise ApiError(403,"DESKBOX_SCOPE","需要 DeskBox 账户权限")
    return user.id


class Session(Input):
    scope: Literal["backup","restore"]


class Transfer(Input):
    ticket: str = Field(min_length=40,max_length=64)
    action: Literal["begin","chunk","finish","list","read"]
    root: str | None = None
    label: str | None = None
    path: str | None = None
    modified: str | None = None
    sha: str | None = None
    size: int | None = None
    upload: str | None = None
    offset: int | None = None
    chunk: str | None = Field(default=None,max_length=350000)
    version: int | None = None
    after: int | None = None


class Progress(Input):
    job: str = Field(pattern="^[a-f0-9]{32}$")
    kind: Literal["backup","restore"]
    state: Literal["running","paused","reconnecting","stopped","complete","failed"]
    files: int = Field(ge=0,le=2**31-1)
    transferred: int = Field(ge=0,le=2**60)
    failures: int = Field(ge=0,le=2**31-1)


@router.post("/session")
async def session(request: Request, body: Session, owner=Depends(account)):
    return await dispatch(request,owner,"vault","issue",body.model_dump())


@router.post("/transfer")
async def transfer(request: Request, body: Transfer, owner=Depends(account)):
    return await dispatch(request,owner,"vault","transfer",body.model_dump(exclude_none=True))


@router.put("/jobs")
def progress(request: Request, body: Progress, owner=Depends(account)):
    with control(request.app.state.config,write=True) as db:
        db.execute("""INSERT INTO backup_jobs VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(owner,job) DO UPDATE SET state=excluded.state,files=excluded.files,
            transferred=excluded.transferred,failures=excluded.failures,updated=excluded.updated
            WHERE kind=excluded.kind AND state NOT IN ('stopped','complete','failed')""",
            (owner,body.job,body.kind,body.state,body.files,body.transferred,body.failures,now()))
        return dict(db.execute("SELECT job,state FROM backup_jobs WHERE owner=? AND job=?",(owner,body.job)).fetchone())


@router.get("/jobs")
def jobs(request: Request, owner=Depends(account)):
    with control(request.app.state.config) as db:
        return {"items":[dict(r) for r in db.execute(
            "SELECT job,kind,state,files,transferred,failures,updated FROM backup_jobs WHERE owner=? ORDER BY updated DESC LIMIT 100",
            (owner,))]}

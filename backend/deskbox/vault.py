"""User-scoped transfer tickets, outbound node relay and content-free progress."""
import json
import secrets
import time
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Security
from pydantic import Field

from backend.auth import Principal, current_user, bearer, digest, user_bearer
from backend.common import ApiError, Input, control, audit
from backend.storage import dispatch
from home_node.records import now

router=APIRouter(prefix="/api/v1/deskbox/vault",tags=["DeskBox 资料备份与恢复中心"])


def account(user: Principal=Depends(current_user)):
    if "deskbox" not in user.scopes:
        raise ApiError(403,"DESKBOX_SCOPE","需要 DeskBox 账户权限")
    return user.id


Identifier = Annotated[str, Field(pattern="^[a-f0-9]{32}$")]


class Worker(Input):
    worker: Identifier
    roots: list[Identifier] = Field(min_length=1, max_length=128)


@router.post("/workers")
def authorize(request: Request, body: Worker, owner=Depends(account)):
    token = "vb." + secrets.token_urlsafe(36)
    expires = int(time.time()) + 90 * 86400
    with control(request.app.state.config,write=True) as db:
        db.execute("""INSERT INTO backup_workers VALUES(?,?,?,?,?)
            ON CONFLICT(owner,worker) DO UPDATE SET digest=excluded.digest,
            roots=excluded.roots,expires=excluded.expires""",
            (owner,body.worker,digest(token),json.dumps(body.roots),expires))
        audit(db,"backup.authorized",owner,body.worker)
    return {"token":token,"expires":expires}


@router.get("/workers")
def grants(request: Request, owner=Depends(account)):
    with control(request.app.state.config) as db:
        return {"items":[dict(row) for row in db.execute(
            "SELECT worker,expires FROM backup_workers WHERE owner=?", (owner,))]}


@router.delete("/workers/{worker}")
def revoke(request: Request, worker: Identifier, owner=Depends(account)):
    with control(request.app.state.config,write=True) as db:
        db.execute("DELETE FROM backup_workers WHERE owner=? AND worker=?", (owner,worker))
        audit(db,"backup.revoked",owner,worker)
    return {"revoked":True}


def writer(request: Request, credentials=Security(user_bearer)):
    token = bearer(request.headers)
    if not token.startswith("vb."):
        return account(current_user(request, credentials)), None
    with control(request.app.state.config) as db:
        row = db.execute("""SELECT owner,roots FROM backup_workers w JOIN users u ON w.owner=u.id
            WHERE w.digest=? AND w.expires>? AND u.enabled=1""",
            (digest(token), int(time.time()))).fetchone()
    if not row:
        raise ApiError(401,"WORKER_INVALID","后台授权已失效，请重新授权")
    return row[0], json.loads(row[1])


def check(grant, allowed):
    if grant[1] is not None and not allowed:
        raise ApiError(403,"BACKUP_ONLY","后台授权仅限指定目录备份")
    return grant[0]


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
async def session(request: Request, body: Session, grant=Depends(writer)):
    owner = check(grant,body.scope=="backup")
    payload = body.model_dump()
    if grant[1] is not None:
        payload["roots"] = grant[1]
        # A legacy node must reject the restricted scope, never issue an unrestricted ticket.
        payload["scope"] = "backup_roots"
    return await dispatch(request,owner,"vault","issue",payload)


@router.post("/transfer")
async def transfer(request: Request, body: Transfer, grant=Depends(writer)):
    owner = check(grant,body.action in ("begin","chunk","finish"))
    return await dispatch(request,owner,"vault","transfer",body.model_dump(exclude_none=True))


@router.put("/jobs")
def progress(request: Request, body: Progress, grant=Depends(writer)):
    owner = check(grant,body.kind=="backup")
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

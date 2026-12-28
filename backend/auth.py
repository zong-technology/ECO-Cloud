import hashlib
import hmac
import secrets
import sqlite3
import time
from dataclasses import dataclass
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, Request, Security, WebSocket
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, SecretStr, StrictBool, field_validator

from .common import ApiError, Config, Input, audit, control, now

router = APIRouter(prefix="/api/v1")
SESSION_TTL = 12 * 3600
REFRESH_TTL = 30 * 86400
DEVICE_TTL = 180 * 86400
ROUNDS = 600_000
user_bearer = HTTPBearer(auto_error=False, scheme_name="SessionToken")


class Credentials(Input):
    username: str = Field(min_length=1, max_length=80)
    password: SecretStr = Field(min_length=1, max_length=512)


class Login(Credentials):
    refreshable: StrictBool = False


class Refresh(Input):
    refresh_token: SecretStr = Field(min_length=48, max_length=48)


class NewUser(Credentials):
    role: Literal["admin", "member"] = "member"

    @field_validator("password")
    @classmethod
    def strong_password(cls, value):
        if len(value.get_secret_value()) < 12:
            raise ValueError("密码至少需要 12 个字符")
        return value


class UserUpdate(Input):
    role: Literal["admin", "member"]
    enabled: bool


class UserView(BaseModel):
    id: str
    username: str
    role: str
    enabled: bool = True


class Users(BaseModel):
    items: list[UserView]


class Session(BaseModel):
    access_token: str
    expires_in: int
    user: UserView
    refresh_token: str | None = None
    refresh_expires_in: int | None = None


class DeviceInput(Input):
    name: str = Field(min_length=1, max_length=80)
    kind: Literal["device", "node"]
    profile: Literal["standard","esp8266"] = "standard"


class DeviceView(DeviceInput):
    id: str
    owner_id: str
    created_at: str
    revoked: bool = False
    last_seen: str | None = None
    firmware: str | None = None


class Devices(BaseModel):
    items: list[DeviceView]


class Credential(BaseModel):
    id: str
    token: str
    expires_in: int


class Pairing(Credential):
    code: str
    pair_expires_in: int


class Approval(Input):
    code: str = Field(pattern=r"^[0-9A-Fa-f]{8}$")


@dataclass(frozen=True)
class Principal:
    id: str
    owner_id: str
    username: str
    role: str
    kind: str
    scopes: frozenset[str]


def password_hash(password, salt=None):
    salt = bytes.fromhex(salt) if salt else secrets.token_bytes(16)
    value = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ROUNDS)
    return salt.hex() + "." + value.hex()


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def create_user(config: Config, username, password, role="member"):
    name = username.strip()
    data = NewUser(username=name, password=password, role=role)
    uid = uuid4().hex
    encoded = password_hash(data.password.get_secret_value())
    try:
        with control(config, write=True) as db:
            db.execute(
                "INSERT INTO users(id,username,password,role,created_at) VALUES(?,?,?,?,?)",
                (uid, name, encoded, role, now()),
            )
            audit(db, "user.created", uid, uid)
    except sqlite3.IntegrityError:
        raise ApiError(409, "USERNAME_IN_USE", "用户名已被使用") from None
    return {"id": uid, "username": name, "role": role, "enabled": True}


def issue(db, *, user_id=None, device_id=None, clock=None, ttl=None):
    if ttl is None:
        ttl = SESSION_TTL if user_id else DEVICE_TTL
    token = secrets.token_urlsafe(36)
    clock = int(time.time()) if clock is None else clock
    db.execute("DELETE FROM tokens WHERE expires<=?", (clock,))
    db.execute("DELETE FROM refresh_tokens WHERE expires<=?", (clock,))
    db.execute(
        "INSERT INTO tokens VALUES(?,?,?,?)",
        (digest(token), user_id, device_id, clock + ttl),
    )
    return token


def user_session(db, user, clock, *, family=None, deadline=None):
    ttl = SESSION_TTL if deadline is None else min(SESSION_TTL, deadline - clock)
    access = issue(db, user_id=user["id"], clock=clock, ttl=ttl)
    result = {
        "access_token": access,
        "expires_in": ttl,
        "user": {k: user[k] for k in ("id", "username", "role", "enabled")},
    }
    if deadline is not None:
        refresh = secrets.token_urlsafe(36)
        db.execute(
            "INSERT INTO refresh_tokens(digest,family,user_id,access_digest,expires) VALUES(?,?,?,?,?)",
            (digest(refresh), family or uuid4().hex, user["id"], digest(access), deadline),
        )
        result.update(refresh_token=refresh, refresh_expires_in=deadline - clock)
    return result


def revoke_family(db, family):
    db.execute(
        "DELETE FROM tokens WHERE digest IN (SELECT access_digest FROM refresh_tokens WHERE family=?)",
        (family,),
    )
    db.execute("DELETE FROM refresh_tokens WHERE family=?", (family,))


def bearer(headers):
    auth = headers.get("authorization", "")
    return auth[7:] if auth[:7].lower() == "bearer " else ""


def lookup(config, token):
    if not 20 <= len(token) <= 256:
        raise ApiError(401, "UNAUTHORIZED", "需要有效的身份凭据")
    with control(config) as db:
        row = db.execute(
            """SELECT u.id AS uid,u.username,u.role,d.id AS did,d.kind,ld.device_id AS light
            FROM tokens t LEFT JOIN devices d ON d.id=t.device_id
            LEFT JOIN light_devices ld ON ld.device_id=d.id
            JOIN users u ON u.id=coalesce(t.user_id,d.owner_id)
            WHERE t.digest=? AND t.expires>? AND u.enabled=1 AND coalesce(d.revoked,0)=0""",
            (digest(token), int(time.time())),
        ).fetchone()
    if not row:
        raise ApiError(401, "UNAUTHORIZED", "凭据无效、已过期或已吊销")
    uid, name, role, did, kind, light = row
    if did:
        scopes = {"audio", "vision", "telemetry"} if kind == "device" else {"node:sync"}
        if light:
            scopes = {"telemetry"}
        return Principal(did, uid, name, kind, kind, frozenset(scopes))
    return Principal(
        uid,
        uid,
        name,
        role,
        "user",
        frozenset(
            {"eco", "deskbox", "admin"} if role == "admin" else {"eco", "deskbox"}
        ),
    )


def current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Security(user_bearer),
) -> Principal:
    who = lookup(request.app.state.config, bearer(request.headers))
    if who.kind != "user":
        raise ApiError(403, "USER_REQUIRED", "此操作需要用户身份")
    request.state.principal = who
    return who


def admin(user: Principal = Depends(current_user)):
    if user.role != "admin":
        raise ApiError(403, "ADMIN_REQUIRED", "此操作需要管理员权限")
    return user


def socket_token(ws):
    token = bearer(ws.headers)
    if not token:
        token = next(
            (
                p[7:]
                for p in ws.scope.get("subprotocols", [])
                if p.startswith("bearer.")
            ),
            "",
        )
    return token


async def authenticate_socket(ws: WebSocket, kind="user"):
    who = lookup(ws.app.state.config, socket_token(ws))
    if who.kind != kind and not (kind == "either" and who.kind in {"user", "device"}):
        raise ApiError(403, "IDENTITY_KIND", "当前身份未获此通道授权")
    ws.state.principal = who
    return who


def socket_protocol(ws):
    return "eco.v1" if "eco.v1" in ws.scope.get("subprotocols", []) else None


@router.post("/auth", response_model=Session, response_model_exclude_none=True)
def login(data: Login, request: Request):
    config = request.app.state.config
    with control(config) as db:
        user = db.execute(
            "SELECT * FROM users WHERE username=? AND enabled=1", (data.username,)
        ).fetchone()
    stored = user["password"] if user else ("00" * 16 + "." + "00" * 32)
    if (
        not hmac.compare_digest(
            stored,
            password_hash(data.password.get_secret_value(), stored.split(".")[0]),
        )
        or not user
    ):
        raise ApiError(401, "BAD_LOGIN", "用户名或密码无效")
    with control(config, write=True) as db:
        # The account can be disabled or changed during password verification.
        user = db.execute(
            "SELECT * FROM users WHERE id=? AND password=? AND enabled=1", (user["id"], stored)
        ).fetchone()
        if not user:
            raise ApiError(401, "BAD_LOGIN", "用户名或密码无效")
        clock = int(time.time())
        result = user_session(db, user, clock, deadline=clock + REFRESH_TTL if data.refreshable else None)
        audit(db, "session.created", user["id"], request_id=request.state.request_id)
    return result


@router.post("/auth/refresh", response_model=Session)
def refresh_session(data: Refresh, request: Request):
    key = digest(data.refresh_token.get_secret_value())
    result = None
    with control(request.app.state.config, write=True) as db:
        clock = int(time.time())
        row = db.execute(
            """SELECT r.family,r.expires,r.used,r.access_digest,u.id,u.username,u.role,u.enabled
               FROM refresh_tokens r JOIN users u ON u.id=r.user_id
               WHERE r.digest=? AND r.expires>? AND u.enabled=1""",
            (key, clock),
        ).fetchone()
        if row and row["used"]:
            revoke_family(db, row["family"])
            audit(db, "session.reuse", row["id"], request_id=request.state.request_id, status=401)
        elif row:
            db.execute("UPDATE refresh_tokens SET used=1 WHERE digest=?", (key,))
            db.execute("DELETE FROM tokens WHERE digest=?", (row["access_digest"],))
            result = user_session(db, row, clock, family=row["family"], deadline=row["expires"])
            audit(db, "session.refreshed", row["id"], request_id=request.state.request_id)
    # A replay must commit the revocation and invalidate live sockets even on HTTP 401.
    request.state.session_changed = row is not None
    if result is None:
        raise ApiError(401, "INVALID_REFRESH", "刷新凭据无效，请重新登录")
    return result


@router.post("/auth/logout")
def logout(
    request: Request, user: Principal = Depends(current_user)
) -> dict[str, bool]:
    with control(request.app.state.config, write=True) as db:
        key = digest(bearer(request.headers))
        row = db.execute("SELECT family FROM refresh_tokens WHERE access_digest=?", (key,)).fetchone()
        if row:
            revoke_family(db, row["family"])
        else:
            db.execute("DELETE FROM tokens WHERE digest=?", (key,))
        audit(db, "session.revoked", user.id)
    return {"revoked": True}


@router.get("/users", response_model=Users)
def users(request: Request, user: Principal = Depends(admin)):
    with control(request.app.state.config) as db:
        return {
            "items": [
                dict(r)
                for r in db.execute(
                    "SELECT id, username, role, enabled FROM users ORDER BY username"
                )
            ]
        }


@router.post("/users", response_model=UserView, status_code=201)
def add_user(data: NewUser, request: Request, user: Principal = Depends(admin)):
    return create_user(
        request.app.state.config,
        data.username,
        data.password.get_secret_value(),
        data.role,
    )


@router.patch("/users/{uid}", response_model=UserView)
def change_user(
    uid: str, data: UserUpdate, request: Request, user: Principal = Depends(admin)
):
    if uid == user.id and (data.role != "admin" or not data.enabled):
        raise ApiError(409, "ACTIVE_ADMIN", "当前管理员不能在会话内撤销自身管理权限")
    with control(request.app.state.config, write=True) as db:
        if not db.execute(
            "UPDATE users SET enabled=?,role=? WHERE id=?",
            (data.enabled, data.role, uid),
        ).rowcount:
            raise ApiError(404, "USER_MISSING", "未找到用户")
        if not data.enabled:
            db.execute("DELETE FROM refresh_tokens WHERE user_id=?", (uid,))
            db.execute("DELETE FROM backup_workers WHERE owner=?", (uid,))
            db.execute(
                "DELETE FROM tokens WHERE user_id=? OR device_id IN (SELECT id FROM devices WHERE owner_id=?)",
                (uid, uid),
            )
        audit(db, "user.updated", user.id, uid)
        return dict(
            db.execute(
                "SELECT id,username,role,enabled FROM users WHERE id=?", (uid,)
            ).fetchone()
        )


@router.get("/devices", response_model=Devices)
def devices(request: Request, user: Principal = Depends(current_user)):
    with control(request.app.state.config) as db:
        return {
            "items": [
                dict(r)
                for r in db.execute(
                    "SELECT d.*,CASE WHEN l.device_id IS NULL THEN 'standard' ELSE 'esp8266' END AS profile "
                    "FROM devices d LEFT JOIN light_devices l ON l.device_id=d.id WHERE owner_id=? ORDER BY created_at",
                    (user.id,),
                )
            ]
        }


def provision(db, data, owner):
    did = uuid4().hex
    db.execute(
        "INSERT INTO devices(id,owner_id,name,kind,created_at) VALUES(?,?,?,?,?)",
        (did, owner, data.name, data.kind, now()),
    )
    if data.profile == "esp8266":
        if data.kind != "device":
            raise ApiError(422, "PROFILE_KIND", "轻量设备不能使用节点身份")
        db.execute("INSERT INTO light_devices(device_id) VALUES(?)", (did,))
    return {"id": did, "token": issue(db, device_id=did), "expires_in": DEVICE_TTL}


@router.post("/devices", response_model=Credential, status_code=201)
def new_device(
    data: DeviceInput, request: Request, user: Principal = Depends(current_user)
):
    with control(request.app.state.config, write=True) as db:
        result = provision(db, data, user.id)
        audit(db, "device.provisioned", user.id, result["id"])
        return result


@router.post("/devices/pair", response_model=Pairing, status_code=201)
def pair(data: DeviceInput, request: Request):
    with control(request.app.state.config, write=True) as db:
        expired = "SELECT device_id FROM pairings WHERE expires<=?"
        t = (int(time.time()),)
        db.execute(f"DELETE FROM tokens WHERE device_id IN ({expired})", t)
        db.execute("DELETE FROM pairings WHERE expires<=?", t)
        db.execute(
            "DELETE FROM devices WHERE owner_id IS NULL AND id NOT IN (SELECT device_id FROM pairings)"
        )
        if db.execute("SELECT count(*) FROM pairings").fetchone()[0] >= 32:
            raise ApiError(429, "PAIR_LIMIT", "待配对设备已满")
        result = provision(db, data, None)
        code = secrets.token_hex(4).upper()
        db.execute(
            "INSERT INTO pairings VALUES(?,?,?)", (code, result["id"], t[0] + 300)
        )
        return {**result, "code": code, "pair_expires_in": 300}


@router.post("/devices/pair/approve", response_model=DeviceView)
def approve(data: Approval, request: Request, user: Principal = Depends(current_user)):
    with control(request.app.state.config, write=True) as db:
        row = db.execute(
            "SELECT device_id FROM pairings WHERE code=? AND expires>?",
            (data.code.upper(), int(time.time())),
        ).fetchone()
        if not row:
            raise ApiError(404, "PAIR_EXPIRED", "配对码不存在或已失效")
        db.execute("UPDATE devices SET owner_id=? WHERE id=?", (user.id, row[0]))
        db.execute("DELETE FROM pairings WHERE device_id=?", (row[0],))
        audit(db, "device.paired", user.id, row[0])
        return dict(
            db.execute("SELECT d.*,CASE WHEN l.device_id IS NULL THEN 'standard' ELSE 'esp8266' END AS profile "
                       "FROM devices d LEFT JOIN light_devices l ON l.device_id=d.id WHERE d.id=?", (row[0],)).fetchone()
        )


def check_device(db, uid, did):
    row = db.execute(
        "SELECT * FROM devices WHERE id=? AND owner_id=? AND revoked=0", (did, uid)
    ).fetchone()
    if not row:
        raise ApiError(404, "DEVICE_MISSING", "设备不存在或已吊销")
    return row


@router.post("/devices/{did}/rotate", response_model=Credential)
def rotate(did: str, request: Request, user: Principal = Depends(current_user)):
    with control(request.app.state.config, write=True) as db:
        check_device(db, user.id, did)
        db.execute("DELETE FROM tokens WHERE device_id=?", (did,))
        token = issue(db, device_id=did)
        audit(db, "device.rotated", user.id, did)
    return {"id": did, "token": token, "expires_in": DEVICE_TTL}


@router.delete("/devices/{did}")
def revoke(
    did: str, request: Request, user: Principal = Depends(current_user)
) -> dict[str, bool]:
    with control(request.app.state.config, write=True) as db:
        check_device(db, user.id, did)
        db.execute("UPDATE devices SET revoked=1 WHERE id=?", (did,))
        db.execute("DELETE FROM tokens WHERE device_id=?", (did,))
        audit(db, "device.revoked", user.id, did)
    return {"revoked": True}

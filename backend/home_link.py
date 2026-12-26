"""家庭节点的出站 WSS 注册、调用回执及有序离线重放。"""
from __future__ import annotations

import asyncio
import json
import os
import time
from contextlib import suppress
from dataclasses import dataclass, field
from uuid import uuid4

from fastapi import APIRouter, Depends, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from .auth import Principal, authenticate_socket, current_user, socket_protocol
from .common import ApiError, Input
from home_node.errors import StorageFault
from home_node.queue import Outbox
from home_node.records import KINDS, encode, now
from home_node.store import QUEUEABLE, READS, WRITES, Store

router = APIRouter()
MAX_FRAME = 2 * 1024 * 1024
HEARTBEAT_SECONDS = 10
RPC_TIMEOUT = 15
MAX_PENDING = 8


def offline():
    return StorageFault(503, "NODE_OFFLINE", "家庭节点离线，长期数据暂不可用")


@dataclass
class Peer:
    websocket: WebSocket
    node_id: str
    received: float = field(default_factory=time.monotonic)
    last_seen: str = field(default_factory=now)
    rtt_ms: float | None = None
    sent_ping: tuple[str, float] | None = None
    requests: dict = field(default_factory=dict)
    sending: asyncio.Lock = field(default_factory=asyncio.Lock)
    wake: asyncio.Event = field(default_factory=asyncio.Event)

    async def send(self, message):
        async with self.sending:
            async with asyncio.timeout(5):
                await self.websocket.send_json(message)


class HomeLink:
    def __init__(self, config):
        self.config = config
        self.store = Store(config.data_dir, config.database_url) if config.storage_mode == "local" else None
        self.outbox = None
        if config.storage_mode == "remote" and config.queue_enabled:
            key_file = os.environ.get("ECO_QUEUE_KEY_FILE")
            if not key_file:
                raise ValueError("启用离线暂存时须配置独立的 ECO_QUEUE_KEY_FILE")
            self.outbox = Outbox(config.data_dir, key_file)
        self.peers: dict[str, Peer] = {}
        self.seen: dict[str, str] = {}
        self.locks: dict[str, asyncio.Lock] = {}

    def lock(self, owner):
        return self.locks.setdefault(owner, asyncio.Lock())

    def status(self, owner):
        peer = self.peers.get(owner)
        counts = self.outbox.counts(owner) if self.outbox else {}
        return {
            "online": bool(peer), "mode": self.config.storage_mode,
            "node_id": peer.node_id if peer else None,
            "last_seen": peer.last_seen if peer else self.seen.get(owner),
            "pending": counts.get("pending", 0), "conflicts": counts.get("conflict", 0),
            "dead": counts.get("dead", 0),
            "rtt_ms": peer.rtt_ms if peer else None,
            "cache_enabled": bool(self.outbox and self.outbox.preference(owner)),
        }

    def queue_status(self, owner):
        return self.outbox.list(owner) if self.outbox else []

    async def rpc(self, owner, command, request_id):
        peer = self.peers.get(owner)
        if not peer:
            raise offline()
        if len(peer.requests) >= MAX_PENDING:
            raise StorageFault(429, "NODE_BUSY", "节点并发请求已满")
        try:
            await authenticate_socket(peer.websocket, kind="node")
        except ApiError:
            await peer.websocket.close(code=1008)
            raise offline() from None
        token = uuid4().hex
        reply = asyncio.get_running_loop().create_future()
        peer.requests[token] = reply
        try:
            async with asyncio.timeout(RPC_TIMEOUT):
                await peer.send({"v": 1, "type": "command", "id": token, "request_id": request_id,
                                 "owner": owner, **command})
                return await reply
        except TimeoutError:
            raise StorageFault(504, "NODE_TIMEOUT", "节点未在期限内确认，写操作请使用原幂等标识重试") from None
        except (OSError, RuntimeError, WebSocketDisconnect):
            raise offline() from None
        finally:
            peer.requests.pop(token, None)
            if not reply.done():
                reply.cancel()

    async def call(self, owner, domain, op, payload, key, request_id, allow_queue):
        if domain == "vault" and op in ("issue", "transfer"):
            return await self.rpc(owner, dict(domain=domain, op=op, payload=payload), request_id)
        if domain not in KINDS or payload.get("kind") not in KINDS[domain] or op not in READS | WRITES:
            raise StorageFault(422, "INVALID_OPERATION", "未登记的数据操作")
        command = {"domain": domain, "op": op, "payload": payload, "key": key}
        if op in READS:
            return await self.rpc(owner, command, request_id)
        async with self.lock(owner):
            backlog = self.outbox and self.outbox.head(owner)
            if not backlog:
                try:
                    return await self.rpc(owner, command, request_id)
                except StorageFault as error:
                    if error.code not in {"NODE_OFFLINE", "NODE_TIMEOUT"} or not (allow_queue and self.outbox and op in QUEUEABLE):
                        raise
            elif not (allow_queue and self.outbox and op in QUEUEABLE):
                raise StorageFault(409, "SYNC_PENDING", "请先处理家庭节点的待同步操作")
            return self.outbox.add(owner, command)

    async def flush(self, owner, peer):
        if self.outbox is None:
            return
        while self.peers.get(owner) is peer:
            async with self.lock(owner):
                head = self.outbox.head(owner)
                if head and head["status"] == "pending":
                    try:
                        await self.rpc(owner, head["command"], head["queue_id"])
                    except StorageFault as error:
                        if error.status < 500 and error.status != 429:
                            self.outbox.mark(owner, head["queue_id"], "conflict", error.code)
                        else:
                            # 可重试失败：退避重试，达上限落死信不再阻塞头部。
                            self.outbox.fail(owner, head["queue_id"], error.code)
                    else:
                        self.outbox.mark(owner, head["queue_id"], "synced")
                        continue
            try:
                async with asyncio.timeout(HEARTBEAT_SECONDS):
                    await peer.wake.wait()
            except TimeoutError:
                pass
            peer.wake.clear()

    async def heartbeat(self, owner, peer):
        while self.peers.get(owner) is peer:
            await asyncio.sleep(HEARTBEAT_SECONDS)
            try:
                await authenticate_socket(peer.websocket, kind="node")
            except ApiError:
                await peer.websocket.close(code=1008)
                return
            if time.monotonic() - peer.received > HEARTBEAT_SECONDS * 3:
                await peer.websocket.close(code=1011)
                return
            nonce = uuid4().hex
            peer.sent_ping = (nonce, time.monotonic())
            await peer.send({"type": "ping", "v": 1, "id": nonce})

    def detach(self, owner, peer):
        if self.peers.get(owner) is peer:
            del self.peers[owner]
            self.seen[owner] = peer.last_seen
        for pending in tuple(peer.requests.values()):
            if not pending.done():
                pending.set_exception(offline())


async def startup_home(app):
    app.state.home = await asyncio.to_thread(HomeLink, app.state.config)
    if app.state.home.outbox:
        async def expire_entries():
            while True:
                await asyncio.to_thread(app.state.home.outbox.expire)
                await asyncio.sleep(60)
        app.state.outbox_expiry = asyncio.create_task(expire_entries())


async def shutdown_home(app):
    if getattr(app.state, "outbox_expiry", None):
        app.state.outbox_expiry.cancel()
        await asyncio.gather(app.state.outbox_expiry, return_exceptions=True)
    for owner, peer in tuple(app.state.home.peers.items()):
        with suppress(RuntimeError):
            await peer.websocket.close(code=1001)
        app.state.home.detach(owner, peer)


async def read_message(ws, timeout):
    async with asyncio.timeout(timeout):
        raw = await ws.receive_text()
    if len(raw.encode()) > MAX_FRAME:
        raise ValueError("消息过大")
    msg = json.loads(raw)
    if not isinstance(msg, dict) or msg.get("v") != 1:
        raise ValueError("帧格式或版本无效")
    return msg


@router.websocket("/ws/v1/home-node")
async def home_socket(ws: WebSocket):
    try:
        principal = await authenticate_socket(ws, kind="node")
    except ApiError:
        await ws.close(code=1008)
        return
    home: HomeLink = ws.app.state.home
    owner = principal.owner_id
    await ws.accept(subprotocol=socket_protocol(ws))
    if home.store is not None or owner in home.peers:
        await ws.close(code=1008, reason="需要 remote 模式且每个账户限一个活动节点")
        return
    peer = Peer(ws, principal.id)
    tasks = []
    try:
        hello = await read_message(ws, 5)
        if hello.get("type") != "hello" or owner in home.peers:
            await ws.close(code=1008)
            return
        await peer.send({"v": 1, "type": "ready", "owner": owner, "node_id": principal.id,
                         "heartbeat": HEARTBEAT_SECONDS, "max_frame": MAX_FRAME})
        # 发布连接前完成配对回执；同一线程中并发注册需再次核对。
        if owner in home.peers:
            await ws.close(code=1008)
            return
        home.peers[owner] = peer
        tasks = [asyncio.create_task(home.heartbeat(owner, peer)), asyncio.create_task(home.flush(owner, peer))]
        while True:
            msg = await read_message(ws, HEARTBEAT_SECONDS * 4)
            await authenticate_socket(ws, kind="node")
            peer.received, peer.last_seen = time.monotonic(), now()
            kind = msg.get("type")
            if kind == "pong":
                if peer.sent_ping and msg.get("id") == peer.sent_ping[0]:
                    peer.rtt_ms = round((time.monotonic() - peer.sent_ping[1]) * 1000, 2)
                    peer.sent_ping = None
                continue
            if kind != "ack" or not isinstance(msg.get("id"), str):
                raise ValueError("未知节点消息")
            reply = peer.requests.get(msg["id"])
            if not reply or reply.done():
                continue
            if msg.get("ok") is True and isinstance(msg.get("result"), dict):
                reply.set_result(msg["result"])
            else:
                error = msg.get("error") or {}
                if not isinstance(error, dict) or type(error.get("status")) is not int or not 400 <= error["status"] < 600:
                    raise ValueError("异常回执格式无效")
                reply.set_exception(StorageFault(error["status"], str(error.get("code", "NODE_ERROR"))[:80],
                                                 str(error.get("message", "节点处理失败"))[:160]))
    except WebSocketDisconnect:
        pass
    except (ApiError, ValueError, TypeError, TimeoutError):
        with suppress(RuntimeError):
            await ws.close(code=1008)
    finally:
        home.detach(owner, peer)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)


class NodeStatus(BaseModel):
    online: bool
    mode: str
    node_id: str | None
    last_seen: str | None
    pending: int
    conflicts: int
    dead: int = 0
    rtt_ms: float | None
    cache_enabled: bool


class QueueEntry(BaseModel):
    queue_id: str
    status: str
    created_at: str
    code: str | None


class ConfirmDiscard(Input):
    confirmed: bool = Field(strict=True)


class CacheSetting(Input):
    enabled: bool = Field(strict=True)


@router.get("/api/v1/home-node/status", response_model=NodeStatus)
def status(request: Request, user: Principal = Depends(current_user)):
    return request.app.state.home.status(user.id)


@router.get("/api/v1/home-node/queue", response_model=list[QueueEntry])
def queue_entries(request: Request, user: Principal = Depends(current_user)):
    return request.app.state.home.queue_status(user.id)


@router.put("/api/v1/home-node/cache", response_model=CacheSetting)
def cache_setting(data: CacheSetting, request: Request, user: Principal = Depends(current_user)):
    queue = request.app.state.home.outbox
    if not queue and data.enabled:
        raise ApiError(409, "CACHE_UNAVAILABLE", "服务器未提供离线缓存")
    return queue.set_preference(user.id, data.enabled) if queue else {"enabled": False}


@router.post("/api/v1/home-node/queue/{queue_id}/discard")
async def discard(queue_id: str, confirmation: ConfirmDiscard, request: Request,
                  user: Principal = Depends(current_user)) -> dict[str, bool]:
    home = request.app.state.home
    if not confirmation.confirmed:
        raise ApiError(422, "CONFIRM_REQUIRED", "放弃同步需要用户确认")
    if not home.outbox:
        raise ApiError(404, "QUEUE_ENTRY_MISSING", "未找到暂存条目")
    async with home.lock(user.id):
        try:
            home.outbox.mark(user.id, queue_id, "discarded")
        except StorageFault as error:
            raise ApiError(error.status, error.code, error.message) from None
        if peer := home.peers.get(user.id):
            peer.wake.set()
    return {"discarded": True}

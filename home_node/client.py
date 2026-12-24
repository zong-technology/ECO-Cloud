"""家庭节点仅主动外连，如断线按带抖动的指数退避重新注册。"""
from __future__ import annotations

import asyncio
import json
import os
import random
import ssl
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import httpx
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from .errors import StorageFault
from .records import encode, identifier, now
from .store import Store

MAX_FRAME = 2 * 1024 * 1024


def endpoint(url):
    parsed = urlsplit(url)
    if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("节点地址须为不含凭据和查询参数的 WebSocket 地址")
    if parsed.scheme == "ws":
        dev_local = parsed.hostname in ("localhost", "127.0.0.1", "::1")
        if not dev_local:
            raise ValueError("非环回节点地址必须使用 WSS")
    elif parsed.scheme != "wss":
        raise ValueError("节点地址必须使用 WSS")
    if not parsed.path.endswith("/ws/v1/home-node"):
        raise ValueError("节点地址需要 /ws/v1/home-node 版本化路径")
    return parsed


def tls_context(ca_file=None):
    return ssl.create_default_context(cafile=ca_file or None)


def private_write(path, text):
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())


async def pair(url, token_file, name="ECO Home Node", ca_file=None):
    parsed = endpoint(url)
    token_file = Path(token_file)
    if token_file.exists():
        raise ValueError("令牌文件已存在，请选择新的私有路径")
    target = urlunsplit(("https" if parsed.scheme == "wss" else "http", parsed.netloc,
                         parsed.path.removesuffix("/ws/v1/home-node") + "/api/v1/devices/pair", "", ""))
    async with httpx.AsyncClient(timeout=10, verify=tls_context(ca_file), follow_redirects=False) as http:
        response = await http.post(target, json={"name": name, "kind": "node"})
        response.raise_for_status()
        registration = response.json()
    private_write(token_file, registration["token"] + "\n")
    return {"code": registration["code"], "expires_in": registration["pair_expires_in"]}


class NodeClient:
    def __init__(self, store: Store, url, token, directory, ca_file=None):
        self.store, self.url, self.token = store, url, token
        self.tls = tls_context(ca_file) if endpoint(url).scheme == "wss" else None
        self.pinning = Path(directory) / "node-pairing.json"
        self.ready = asyncio.Event()
        self.last_online = None

    def check_owner(self, ready):
        owner = identifier(ready.get("owner"))
        if not self.pinning.exists():
            try:
                private_write(self.pinning, encode({"protocol": 1, "owner": owner}) + "\n")
            except FileExistsError:
                pass
        existing = json.loads(self.pinning.read_text())
        if existing != {"protocol": 1, "owner": owner}:
            raise ValueError("已配对的用户与本次会话不符，请核验身份和备份")
        return owner

    async def reply(self, ws, owner, frame):
        token = identifier(frame.get("id"))
        if frame.get("owner") != owner:
            raise ValueError("操作用户与配对不符")
        try:
            result = await asyncio.to_thread(self.store.execute, owner, frame["domain"], frame["op"],
                                             frame["payload"], frame.get("key"))
            response = {"v": 1, "type": "ack", "id": token, "ok": True, "result": result}
            if len(encode(response).encode()) > MAX_FRAME:
                raise StorageFault(413, "RESULT_SIZE", "结果过大，请减小分页或分块大小")
        except StorageFault as error:
            response = {"v": 1, "type": "ack", "id": token, "ok": False,
                        "error": {"status": error.status, "code": error.code, "message": error.message}}
        except Exception:
            response = {"v": 1, "type": "ack", "id": token, "ok": False,
                        "error": {"status": 503, "code": "NODE_STORAGE_ERROR", "message": "家庭存储暂不可用"}}
        await ws.send(encode(response))

    async def session(self):
        async with connect(self.url, ssl=self.tls, subprotocols=["eco.v1"],
                           additional_headers={"Authorization": "Bearer " + self.token},
                           open_timeout=8, close_timeout=2, max_size=MAX_FRAME, max_queue=8,
                           ping_interval=15, ping_timeout=15, compression=None) as ws:
            await ws.send(encode({"v": 1, "type": "hello"}))
            async with asyncio.timeout(6):
                ready = json.loads(await ws.recv())
            if ready.get("type") != "ready" or ready.get("v") != 1:
                raise ValueError("网关协议不兼容")
            owner = self.check_owner(ready)
            try:
                self.ready.set()
                self.last_online = time.monotonic()
                while True:
                    async with asyncio.timeout(45):
                        frame = json.loads(await ws.recv())
                    if not isinstance(frame, dict) or frame.get("v") != 1:
                        raise ValueError("消息版本不兼容")
                    if frame.get("type") == "ping":
                        await ws.send(encode({"v": 1, "type": "pong", "id": identifier(frame.get("id"))}))
                    elif frame.get("type") == "command":
                        await self.reply(ws, owner, frame)
                    else:
                        raise ValueError("不支持的消息类型")
            finally:
                self.ready.clear()

    async def run(self):
        delay = 1.0
        while True:
            try:
                await self.session()
            except (WebSocketException, OSError, TimeoutError, ValueError) as error:
                # 不记录异常文本，其中可能包含远端响应头或地址。
                print(encode({"at": now(), "event": "node.disconnected", "category": type(error).__name__}), flush=True)
            if self.last_online is not None and time.monotonic() - self.last_online >= 30:
                delay = 1.0
            self.last_online = None
            await asyncio.sleep(random.uniform(delay * 0.8, delay * 1.2))
            delay = min(60.0, 2 * delay)

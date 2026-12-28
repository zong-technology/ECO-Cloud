"""网关限流、字节上限、请求标识、延迟统计及连接吊销。"""

import asyncio
import json
import logging
import re
import tempfile
import time
from collections import OrderedDict, deque
from contextlib import suppress
from urllib.parse import urlsplit
from uuid import uuid4

from anyio import CancelScope
from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from .auth import bearer, lookup
from .common import ApiError, audit, control

log = logging.getLogger("eco.gateway")


class Metrics:
    def __init__(self):
        self.started = time.monotonic()
        self.requests = self.failures = self.active_http = self.active_ws = (
            self.epoch
        ) = 0
        self.latencies = deque(maxlen=1024)
        self.buckets = OrderedDict()

    def allowed(self, key, limit):
        clock = int(time.monotonic() // 60)
        old, count = self.buckets.get(key, (clock, 0))
        count = (count if old == clock else 0) + 1
        self.buckets[key] = clock, count
        self.buckets.move_to_end(key)
        if len(self.buckets) > 4096:
            self.buckets.popitem(last=False)
        return count <= limit


def error_body(code, message, rid):
    return {"code": code, "message": message, "request_id": rid}


def allowed_origin(headers):
    if not headers.get("origin"):
        return True
    try:
        url = urlsplit(headers["origin"])
        return (
            url.scheme in {"https", "http"}
            and url.netloc.casefold() == headers.get("host", "").casefold()
        )
    except ValueError:
        return False


class Boundary:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in {"http", "websocket"}:
            return await self.app(scope, receive, send)
        state = scope["app"].state
        config, metrics = state.config, state.metrics
        headers = Headers(scope=scope)
        rid = headers.get("x-request-id", "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", rid):
            rid = uuid4().hex
        scope.setdefault("state", {})["request_id"] = rid
        peer = (scope.get("client") or ("local", 0))[0]
        ws = scope["type"] == "websocket"

        async def deny(status, code, message):
            if ws:
                return await send(
                    {
                        "type": "websocket.close",
                        "code": 4403 if status == 403 else 4429,
                        "reason": code,
                    }
                )
            response = JSONResponse(
                error_body(code, message, rid),
                status_code=status,
                headers={"X-Request-ID": rid, "Cache-Control": "no-store"},
            )
            await response(scope, receive, send)

        if not allowed_origin(headers):
            return await deny(403, "ORIGIN_DENIED", "请求来源未获准")
        if ws:
            if metrics.active_ws >= 32 or not metrics.allowed((peer, "connect"), 90):
                return await deny(429, "WS_LIMIT", "连接数达到上限")
            return await self.websocket(scope, receive, send, headers, state)
        path = scope["path"]
        auth_route = path in {
            "/api/v1/auth",
            "/api/v1/auth/refresh",
            "/api/v1/devices/pair",
            "/api/v1/devices/pair/approve",
        }
        if path.startswith("/api/") and not metrics.allowed(
            (peer, "auth" if auth_route else "api"),
            24 if auth_route else config.rate_limit,
        ):
            return await deny(429, "RATE_LIMIT", "请求过于频繁，请稍后重试")
        if metrics.active_http >= config.max_concurrency:
            return await deny(429, "BUSY", "并发请求达到上限")
        metrics.active_http += 1
        started = time.monotonic()
        status = 500
        file = None

        async def outbound(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                h = list(message.get("headers", []))
                h += [
                    (b"x-request-id", rid.encode()),
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"x-frame-options", b"DENY"),
                ]
                if not path.startswith("/assets/"):
                    h.append((b"cache-control", b"no-store"))
                message = dict(message, headers=h)
                invalidates_sessions = status < 400 and (
                    path.endswith(("/rotate", "/logout"))
                    or path.startswith("/api/v1/users/")
                    or scope["method"] == "DELETE"
                )
                if invalidates_sessions or scope["state"].get("session_changed"):
                    metrics.epoch += 1
            await send(message)

        try:
            size = headers.get("content-length")
            if size and (
                not size.isdecimal() or len(size) > 10 or int(size) > config.max_body
            ):
                status = 413
                return await deny(413, "UPLOAD_LIMIT", "请求超过大小限制")
            inbound = receive
            if scope["method"] in {"POST", "PUT", "PATCH", "DELETE"}:
                file = tempfile.SpooledTemporaryFile(max_size=65536)
                count = 0
                try:
                    async with asyncio.timeout(45):
                        while True:
                            message = await receive()
                            if message["type"] == "http.disconnect":
                                status = 499
                                return
                            block = message.get("body", b"")
                            count += len(block)
                            if count > config.max_body:
                                status = 413
                                return await deny(
                                    413, "UPLOAD_LIMIT", "请求超过大小限制"
                                )
                            file.write(block)
                            if not message.get("more_body"):
                                break
                except TimeoutError:
                    status = 408
                    return await deny(408, "UPLOAD_TIMEOUT", "上传超时")
                file.seek(0)
                sent = False

                async def replay():
                    nonlocal sent
                    if sent:
                        return await receive()
                    block = file.read(65536)
                    sent = file.tell() >= count
                    return {
                        "type": "http.request",
                        "body": block,
                        "more_body": not sent,
                    }

                inbound = replay
            await self.app(scope, inbound, outbound)
        finally:
            if file:
                file.close()
            metrics.active_http -= 1
            if path.startswith("/api/"):
                elapsed = (time.monotonic() - started) * 1000
                metrics.requests += 1
                metrics.failures += int(status >= 400)
                metrics.latencies.append(elapsed)
                route = getattr(scope.get("route"), "path", "unmatched")
                who = scope["state"].get("principal")
                if who and (
                    scope["method"] != "GET"
                    or status >= 400
                    or path.startswith("/api/v1/deskbox")
                ):
                    with control(config, write=True) as db:
                        audit(
                            db,
                            scope["method"] + " " + route,
                            who.owner_id,
                            request_id=rid,
                            status=status,
                        )
                log.info(
                    json.dumps(
                        {
                            "request_id": rid,
                            "route": route,
                            "status": status,
                            "elapsed_ms": round(elapsed, 2),
                        }
                    )
                )

    async def websocket(self, scope, receive, send, headers, state):
        metrics = state.metrics
        token = bearer(headers) or next(
            (p[7:] for p in scope.get("subprotocols", []) if p.startswith("bearer.")),
            "",
        )
        accepted = False
        epoch = metrics.epoch
        last = time.monotonic()
        window = last
        frames = total = 0
        closed = False

        def validate():
            nonlocal last, epoch
            now = time.monotonic()
            if accepted and (epoch != metrics.epoch or now - last >= 3):
                lookup(state.config, token)
                epoch, last = metrics.epoch, now

        async def inbound():
            nonlocal window, frames, total, closed
            msg = await receive()
            if msg["type"] == "websocket.disconnect":
                closed = True
            if msg["type"] == "websocket.receive":
                validate()
                now = time.monotonic()
                if now - window >= 1:
                    window, frames, total = now, 0, 0
                data = msg.get("bytes") or (msg.get("text") or "").encode()
                frames += 1
                total += len(data)
                if (
                    len(data) > state.config.max_body
                    or frames > 160
                    or total > 8 * 1024 * 1024
                ):
                    raise ApiError(429, "WS_LIMIT", "帧速率或大小超过限制")
            return msg

        async def outbound(msg):
            nonlocal accepted, closed
            if msg["type"] == "websocket.accept":
                accepted = True
            if msg["type"] == "websocket.close":
                closed = True
            if msg["type"] == "websocket.send":
                validate()
            await send(msg)

        async def guard():
            while True:
                await asyncio.sleep(3)
                validate()

        metrics.active_ws += 1
        jobs = [
            asyncio.create_task(self.app(scope, inbound, outbound)),
            asyncio.create_task(guard()),
        ]
        try:
            done, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                await task
        except ApiError as exc:
            if not closed:
                with suppress(RuntimeError):
                    await send(
                        {
                            "type": "websocket.close",
                            "code": 4401 if exc.status == 401 else 4403,
                            "reason": exc.code[:80],
                        }
                    )
        finally:
            with CancelScope(shield=True):
                for task in jobs:
                    task.cancel()
                await asyncio.gather(*jobs, return_exceptions=True)
                metrics.active_ws -= 1

"""Official Aveia Cloud v1 client. Credentials are sent only to the configured origin."""
import ipaddress
import re
from urllib.parse import urlsplit
from uuid import uuid4

import httpx


class APIError(Exception):
    def __init__(self, status, code, message, request_id):
        super().__init__(message)
        self.status, self.code, self.request_id = status, code, request_id


class Client:
    def __init__(self, origin, token=None, *, timeout=15.0, transport=None):
        url = urlsplit(origin)
        host = url.hostname or ""
        try:
            loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            loopback = host == "localhost"
        if (not host or url.username is not None or url.password is not None or url.query or url.fragment
                or url.path not in ("", "/") or (url.scheme != "https" and not (url.scheme == "http" and loopback))):
            raise ValueError("使用 HTTPS 服务来源或本机环回 HTTP")
        self._client = httpx.Client(base_url=origin.rstrip("/"), timeout=timeout, follow_redirects=False,
                                    transport=transport)
        self._token = token

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        self._client.close()

    def request(self, method, path, *, data=None, params=None, key=None):
        if not re.fullmatch(r"/api/v1(?:/[A-Za-z0-9_-]+)+", path):
            raise ValueError("须提供本服务版本化业务路径")
        headers = {"X-Request-ID": uuid4().hex}
        if self._token:
            headers["Authorization"] = "Bearer " + self._token
        if key:
            headers["Idempotency-Key"] = key
        # A caller may retry a transient failure with the SAME key and exact payload.
        response = self._client.request(method, path, json=data, params=params, headers=headers)
        if not response.is_success:
            try:
                problem = response.json()
            except ValueError:
                problem = {}
            if not isinstance(problem, dict):
                problem = {}
            raise APIError(response.status_code, problem.get("code", "TRANSPORT_ERROR"),
                           problem.get("message", "服务返回错误"), response.headers.get("X-Request-ID"))
        return response.json()

    def login(self, username, password):
        reply = self.request("POST", "/api/v1/auth", data={"username": username, "password": password})
        self._token = reply["access_token"]
        return reply["user"]

    def memories(self, *, query="", offset=0, limit=50):
        return self.request("GET", "/api/v1/eco/memory", params={"q": query, "offset": offset, "limit": limit})

    def save_memory(self, *, content, confirmed, key, **fields):
        if confirmed is not True:
            raise ValueError("须明确确认保存")
        return self.request("POST", "/api/v1/eco/memory",
                            data={**fields, "content": content, "confirmed": True}, key=key)

    def projects(self, *, offset=0, limit=50):
        return self.request("GET", "/api/v1/eco/deskbox/projects", params={"offset": offset, "limit": limit})

    def propose_issue(self, project_id, title, description, *, key):
        return self.request("POST", "/api/v1/eco/deskbox/proposals",
                            data={"project_id": project_id, "kind": "events", "title": title,
                                  "description": description}, key=key)

    def confirm_proposal(self, *, project_id, proposal_id, revision, confirmed, key):
        if confirmed is not True:
            raise ValueError("须在用户核对项目和内容后明确确认")
        return self.request("POST", f"/api/v1/eco/deskbox/proposals/{proposal_id}/confirm",
                            data={"project_id": project_id, "expected_revision": revision, "confirmed": True}, key=key)

    def stream_chat(self, text, *, model="local-test", authorized_models=(), share_memory=False,
                    propose_task=False, timeout=60):
        """迭代 delta、done 事件。关闭生成器会断开，不重放已提交的模型请求。"""
        import asyncio
        events=self.astream_chat(text,model=model,authorized_models=authorized_models,
                                 share_memory=share_memory,propose_task=propose_task,timeout=timeout)
        with asyncio.Runner() as runner:
            try:
                while True:
                    try:
                        yield runner.run(anext(events))
                    except StopAsyncIteration:
                        return
            finally:
                runner.run(events.aclose())

    async def astream_chat(self, text, *, model="local-test", authorized_models=(), share_memory=False,
                           propose_task=False, timeout=60):
        """让 TLS 握手与帧收发在同一事件循环，避免接收线程和握手线程并发访问 SSLSocket。"""
        import asyncio
        import json
        from websockets.asyncio.client import connect

        class Direct(connect):
            def process_redirect(self, exc):
                return exc  # 不跟随重定向发送 Bearer

        if not self._token:
            raise ValueError("请先登录")
        url = str(self._client.base_url).rstrip("/").replace("http", "ws", 1)
        from contextlib import AsyncExitStack
        from websockets.exceptions import ConnectionClosed
        async with AsyncExitStack() as stack:
            for attempt in range(3):
                try:
                    socket = await stack.enter_async_context(Direct(url+"/ws/v1/chat", additional_headers={"Authorization":"Bearer "+self._token},
                     open_timeout=10, close_timeout=3, proxy=None, max_size=256*1024))
                    if json.loads(await asyncio.wait_for(socket.recv(),timeout)).get("type") != "ready":
                        raise RuntimeError("对话协议握手失败")
                    break
                except (ConnectionClosed, OSError):
                    await stack.aclose()
                    if attempt == 2:
                        raise
                    await asyncio.sleep(.5 * (2 ** attempt))
            # Only reconnect before sending. An acknowledged or ambiguous send is never replayed.
            await socket.send(json.dumps({"type":"chat","protocol":"1.0","text":text,"model":model,
                                     "share_memory":share_memory,"propose_task":propose_task,
                                     "authorized_models":list(authorized_models)}))
            while True:
                event=json.loads(await asyncio.wait_for(socket.recv(),timeout))
                if event["type"]=="error":
                    raise APIError(None,event["code"],event["message"],event.get("request_id"))
                if event["type"] in ("delta","done"):
                    yield event
                if event["type"]=="done":
                    return

    def inspect_png(self, image, *, model="local-test", approved=False):
        """临时上传一张 PNG，不请求保存。只有获准的单个模型能收到图片。"""
        if not self._token or not model or (model!="local-test" and approved is not True):
            raise ValueError("请先登录并确认图片外发")
        if len(image)>524288 or not image.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("需要 512 KiB 以内的 PNG")
        result=self._client.post("/api/v1/eco/vision",headers={
            "Authorization":"Bearer "+self._token,"X-Request-ID":uuid4().hex},
            files={"file":("image.png",image,"image/png")},
            data={"question":"图片的主要颜色是什么？","model":model,
                  "authorized_models":model if model!="local-test" else ""})
        result.raise_for_status()
        return result.json()

    def tasks(self):
        return self.request("GET","/api/v1/eco/tasks")

    def create_task(self,title,*,confirmed,key):
        if confirmed is not True or not key:
            raise ValueError("请核对生活待办并提供幂等键")
        return self.request("POST","/api/v1/eco/tasks",data={"title":title},key=key)

    def engineering_projects(self):
        return self.request("GET","/api/v1/deskbox/projects")

    def engineering_records(self,project_id,kind,*,q=""):
        if not project_id or kind not in {"tasks","events","files","tags","instruments","analysis"}:
            raise ValueError("请指定项目与受支持的工程类别")
        return self.request("GET","/api/v1/deskbox/"+kind,params={"project_id":project_id,"q":q})

    def engineering_tool(self,project_id,tool,*,confirmed,q=""):
        if confirmed is not True or not project_id:
            raise ValueError("请确认项目和只读工具")
        return self.request("POST","/api/v1/deskbox/mcp/call",data={
            "tool":tool,"project_id":project_id,"q":q,"confirmed":True})

    def logout(self):
        try:
            return self.request("POST","/api/v1/auth/logout")
        finally:
            self._token=None

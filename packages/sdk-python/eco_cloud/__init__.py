"""Official ECO Cloud v1 client. Credentials are sent only to the configured origin."""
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

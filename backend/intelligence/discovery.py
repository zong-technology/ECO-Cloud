"""Read a bounded compatible model list through an existing server profile."""

import asyncio
import json
import re

import httpx
from pydantic import BaseModel, ConfigDict

from backend.common import ApiError
from .contracts import Id
from .gateway import transport, verify_caller
from .management import registry
from .trial import PREFIX


class DiscoveryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: Id


class DiscoveredModels(BaseModel):
    source: Id
    models: list[str]


def model_ids(raw, key):
    doc = json.loads(raw)
    if (
        not isinstance(doc, dict)
        or "error" in doc
        or "usage" in doc
        or doc.get("has_more", False) is not False
        or doc.get("next")
    ):
        raise ValueError
    entries = doc.get("data")
    if not isinstance(entries, list) or len(entries) > 2048:
        raise ValueError
    ids = set()
    for entry in entries:
        name = entry.get("id") if isinstance(entry, dict) else None
        if (
            not isinstance(name, str)
            or not re.fullmatch(r"[A-Za-z0-9._:/-]{1,120}", name)
            or (key and key in name)
        ):
            raise ValueError
        ids.add(name)
    return sorted(ids)


async def discover(conn, source):
    profile = registry(conn).profiles.get(source)
    if not profile or not profile.enabled or profile.mode != "external" or source.startswith(PREFIX):
        raise ApiError(404, "MODEL_UNAVAILABLE", "请选择已启用的常规模型配置")
    verify_caller(conn)
    key = profile.key()
    base = httpx.URL(profile.base_url)
    path = base.raw_path.rstrip(b"/").removesuffix(b"/chat/completions")
    url = base.copy_with(raw_path=path + b"/models")
    headers = {"Accept": "application/json", "Accept-Encoding": "identity"}
    if key:
        headers["Authorization"] = "Bearer " + key
    try:
        async with (
            asyncio.timeout(profile.timeout),
            httpx.AsyncClient(
                transport=transport(conn, profile, retries=0),
                trust_env=False,
                follow_redirects=False,
                timeout=profile.timeout,
            ) as client,
        ):
            async with client.stream("GET", url, headers=headers) as response:
                mime = response.headers.get("content-type", "").split(";")[0].strip().lower()
                if (
                    response.status_code != 200
                    or mime != "application/json"
                    or response.headers.get("content-encoding", "identity").lower() != "identity"
                ):
                    raise ValueError
                raw = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(raw) + len(chunk) > 262144:
                        raise ValueError
                    raw.extend(chunk)
                return {"source": source, "models": model_ids(raw, key)}
    except (TimeoutError, httpx.TimeoutException):
        raise ApiError(504, "MODEL_TIMEOUT", "供应商模型列表请求超时") from None
    except (httpx.HTTPError, ValueError, RecursionError):
        raise ApiError(502, "MODEL_DISCOVERY", "无法取得完整有效的供应商模型列表") from None

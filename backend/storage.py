"""产品访问数据节点的唯一入口。认证主体由服务端给出。"""
import asyncio
from uuid import uuid4

from .common import ApiError
from home_node.errors import StorageFault
from home_node.store import WRITES


async def dispatch(request, user_id: str, domain: str, operation: str, payload: dict, key: str | None = None) -> dict:
    home = request.app.state.home
    payload = dict(payload)
    allow_queue = payload.pop("queue_if_offline", False) is True
    try:
        if home.store is not None:
            return await asyncio.to_thread(home.store.execute, user_id, domain, operation, payload, key)
        request_id = getattr(request.state, "request_id", None) or uuid4().hex
        return await home.call(user_id, domain, operation, payload, key, request_id, allow_queue)
    except StorageFault as exc:
        raise ApiError(exc.status, exc.code, exc.message) from None

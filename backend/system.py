import asyncio
import json
import shutil
import time

import psutil
from fastapi import APIRouter, Depends, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from .auth import Principal, admin, authenticate_socket, current_user, socket_protocol
from .common import VERSION, control

router = APIRouter()


class Health(BaseModel):
    status: str
    version: str
    protocol: str = "1.0"


class Status(BaseModel):
    version: str
    storage_mode: str
    home_node: dict
    username: str
    role: str


class MetricsView(BaseModel):
    version: str
    schema_version: int
    uptime_seconds: float
    cpu_percent: float
    memory_rss_bytes: int
    memory_total_bytes: int
    disk_used_bytes: int
    disk_total_bytes: int
    network_rx_bytes: int
    network_tx_bytes: int
    requests: int
    failures: int
    failure_rate: float
    p95_ms: float | None
    active_ws: int
    active_http: int


@router.get("/api/v1/health", response_model=Health)
def health():
    return {"status": "ok", "version": VERSION}


@router.get("/api/v1/status", response_model=Status)
async def status(request: Request, user: Principal = Depends(current_user)):
    state = request.app.state
    return {
        "version": VERSION,
        "storage_mode": state.config.storage_mode,
        "home_node": state.home.status(user.id),
        "username": user.username,
        "role": user.role,
    }


@router.get("/api/v1/system", response_model=MetricsView)
async def system(request: Request, user: Principal = Depends(admin)):
    state = request.app.state
    latency = sorted(state.metrics.latencies)
    disk = shutil.disk_usage(state.config.data_dir)
    net = psutil.net_io_counters()
    m = state.metrics
    with control(state.config) as db:
        schema = db.execute("PRAGMA user_version").fetchone()[0]
    return MetricsView(
        version=VERSION,
        schema_version=schema,
        uptime_seconds=time.monotonic() - m.started,
        cpu_percent=state.process.cpu_percent(),
        memory_rss_bytes=state.process.memory_info().rss,
        memory_total_bytes=psutil.virtual_memory().total,
        disk_used_bytes=disk.used,
        disk_total_bytes=disk.total,
        network_rx_bytes=net.bytes_recv,
        network_tx_bytes=net.bytes_sent,
        requests=m.requests,
        failures=m.failures,
        failure_rate=m.failures / m.requests if m.requests else 0,
        p95_ms=latency[int((len(latency) - 1) * 0.95)] if latency else None,
        active_ws=m.active_ws,
        active_http=m.active_http,
    )


class AuditItem(BaseModel):
    at: str
    action: str
    target: str | None
    request_id: str | None
    status: int


class AuditList(BaseModel):
    items: list[AuditItem]


@router.get("/api/v1/system/audit", response_model=AuditList)
def recent_audit(
    request: Request, errors_only: bool = False, user: Principal = Depends(admin)
):
    with control(request.app.state.config) as db:
        return {
            "items": [
                dict(r)
                for r in db.execute(
                    "SELECT at,action,target,request_id,status FROM audit WHERE status>=? ORDER BY seq DESC LIMIT 100",
                    (400 if errors_only else 0,),
                )
            ]
        }


@router.get("/api/v1/backup")
def backup_records(
    request: Request, user: Principal = Depends(admin)
) -> dict[str, list[dict]]:
    base = request.app.state.config.data_dir / "operations"
    fields = {
        "action",
        "backup_id",
        "timestamp",
        "application_version",
        "database_version",
        "source_commit",
        "backup_size",
        "validation_result",
        "tier",
    }
    items = []
    for path in sorted(
        base.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True
    )[:100]:
        if path.is_symlink() or path.stat().st_size > 65536:
            continue
        try:
            row = json.loads(path.read_text())
        except (ValueError, OSError):
            continue
        if isinstance(row, dict):
            items.append({k: v for k, v in row.items() if k in fields})
    return {"items": items}


@router.get("/api/v1/system/openapi")
def api_schema(request: Request, user: Principal = Depends(current_user)) -> dict:
    return request.app.openapi()


@router.websocket("/ws/v1/events")
async def events(ws: WebSocket):
    from .eco.service import stream_due_events

    user = await authenticate_socket(ws)
    await ws.accept(subprotocol=socket_protocol(ws))
    subscribers = ws.app.state.listeners.setdefault(user.id, set())
    q = asyncio.Queue(64)
    subscribers.add(q)
    lock = asyncio.Lock()

    async def emit(event):
        async with lock:
            await ws.send_json(event)

    async def incoming():
        while True:
            message = await ws.receive_json()
            if isinstance(message, dict) and message.get("type") == "ping":
                await emit({"type": "pong", "version": 1})
            else:
                await emit({"type": "error", "code": "UNKNOWN_EVENT"})

    async def outgoing():
        while True:
            await emit(await q.get())

    jobs = []
    try:
        await emit({"type": "ready", "version": 1})
        jobs = [asyncio.create_task(f()) for f in (incoming, outgoing)]
        jobs.append(asyncio.create_task(stream_due_events(ws, user.id, emit)))
        done, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
        for job in done:
            await job
    except (WebSocketDisconnect, ValueError):
        pass
    finally:
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        subscribers.discard(q)
        if not subscribers:
            ws.app.state.listeners.pop(user.id, None)

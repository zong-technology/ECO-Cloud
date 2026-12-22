"""仅允许请求诊断快照。命令不含设备控制参数，不接受任意字符串。"""
import time
from uuid import uuid4

from fastapi import APIRouter, Depends, Request
from pydantic import Field

from .auth import Principal, check_device, current_user
from .common import Input, ApiError, audit, control, now

router = APIRouter(prefix="/api/v1/devices", tags=["设备诊断"])


class Report(Input):
    request_id: str = Field(pattern="^[a-f0-9]{32}$")
    free_heap: int = Field(strict=True,ge=0,le=2**24)
    rssi: int = Field(strict=True,ge=-128,le=0)
    uptime: int = Field(strict=True,ge=0,le=2**32-1)


class Snapshot(Input):
    device_id: str
    request_id: str | None
    expires: int | None
    acknowledged: str | None
    free_heap: int | None
    rssi: int | None
    uptime: int | None
    sampled_at: str | None


def get_row(db, device):
    row = db.execute("SELECT * FROM light_devices WHERE device_id=?", (device,)).fetchone()
    if not row:
        raise ApiError(404,"DIAGNOSTIC_UNAVAILABLE","该设备没有轻量诊断能力")
    return Snapshot(**dict(row))


@router.get("/{did}/telemetry",response_model=Snapshot)
def read(did: str,request: Request,user: Principal=Depends(current_user)):
    with control(request.app.state.config) as db:
        check_device(db,user.id,did)
        return get_row(db,did)


@router.post("/{did}/telemetry",response_model=Snapshot)
def request_report(did: str,request: Request,user: Principal=Depends(current_user)):
    with control(request.app.state.config,write=True) as db:
        check_device(db,user.id,did)
        old=get_row(db,did)
        t=int(time.time())
        if old.request_id and old.request_id!=old.acknowledged and old.expires>t:
            return old
        db.execute("UPDATE light_devices SET request_id=?,expires=? WHERE device_id=?", (uuid4().hex,t+90,did))
        audit(db,"device.diagnostics",user.id,did,request.state.request_id)
        return get_row(db,did)


def pending(config,device):
    with control(config) as db:
        row=get_row(db,device)
        if row.request_id and row.acknowledged!=row.request_id and row.expires>time.time():
            return {"type":"command","action":"report_status","id":row.request_id}


def acknowledge(config,device,data):
    sample=Report.model_validate(data)
    with control(config,write=True) as db:
        row=get_row(db,device)
        if row.request_id!=sample.request_id:
            raise ApiError(409,"DIAGNOSTIC_ID","诊断请求编号不匹配")
        if row.acknowledged!=sample.request_id:
            if row.expires<=time.time():
                raise ApiError(409,"DIAGNOSTIC_EXPIRED","诊断请求已过期")
            db.execute("UPDATE light_devices SET acknowledged=?,free_heap=?,rssi=?,uptime=?,sampled_at=? WHERE device_id=?",
                       (sample.request_id,sample.free_heap,sample.rssi,sample.uptime,now(),device))
        return {"type":"ack","id":sample.request_id}

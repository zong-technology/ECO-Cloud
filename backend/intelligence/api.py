import base64
import hashlib
import re
from uuid import uuid4
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile, WebSocket
from pydantic import BaseModel, ValidationError
from fastapi.responses import Response

from backend.auth import Principal, admin, current_user
from backend.common import ApiError, audit, control
from .contracts import Chat, ChatResult, ModelChoice, ModelList, Options, Vision, VisionResult
from .discovery import DiscoveredModels, DiscoveryRequest, discover
from .gateway import FRAME_BYTES, MAX_FRAMES, MAX_IMAGE, activity, chat, prepare_image, vision
from .management import registry, router as management
from .trial import router as trials
from backend.storage import dispatch
from .sockets import accept_session

router = APIRouter(tags=["AI、语音与视觉"])
router.include_router(management)
router.include_router(trials)


async def ignore_delta(_):
    return None


@router.get("/api/v1/models", response_model=ModelList)
def models(request: Request, user: Principal = Depends(current_user)):
    reg = registry(request)
    extra = request.app.state.trial.public() if user.role=="admin" else []
    return {"models":[p.public() for p in reg.profiles.values()]+extra,"default_model":reg.default(),
            "usage":reg.usage(None if user.role == "admin" else user.id)}


@router.post("/api/v1/models/discover", response_model=DiscoveredModels)
async def discover_models(body: DiscoveryRequest, request: Request, user: Principal = Depends(admin)):
    async with activity(request):
        return await discover(request, body.model)


@router.put("/api/v1/models/default", response_model=ModelChoice)
def select_model(body: ModelChoice, request: Request, user: Principal = Depends(admin)):
    registry(request).set_default(body.model)
    with control(request.app.state.config,write=True) as db:
        audit(db,"model.default",user.id,body.model)
    return body


@router.post("/api/v1/models/test", response_model=ChatResult)
async def probe(body: Options, request: Request, user: Principal = Depends(admin)):
    async with activity(request):
        return await chat(request,user.id,Chat(text="ping", model=body.model,
                          authorized_models=body.authorized_models),ignore_delta,probe=True)


@router.post("/api/v1/eco/chat", response_model=ChatResult)
async def talk(body: Chat, request: Request, user: Principal = Depends(current_user)):
    async with activity(request):
        return await chat(request,user.id,body,ignore_delta)


@router.post("/api/v1/eco/vision", response_model=VisionResult)
async def inspect(request: Request, file: Annotated[UploadFile, File()],
                  question: Annotated[str, Form(max_length=600)] = "看看这个是什么。",
                  model: Annotated[str|None, Form(max_length=64)] = None,
                  authorized_models: Annotated[str, Form(max_length=520)] = "",
                  user: Principal = Depends(current_user)):
    if file.content_type not in {"image/jpeg","image/png"}:
        raise ApiError(415,"IMAGE_TYPE","仅接收 JPEG 或 PNG 图片")
    try:
        body = Vision(question=question,model=model,
                      authorized_models=[m.strip() for m in authorized_models.split(",") if m.strip()])
    except ValidationError:
        raise ApiError(422,"INVALID_INPUT","问题或模型选择无效") from None
    async with activity(request):
        return await vision(request,user.id,body,await file.read(MAX_IMAGE+1))



class Photo(BaseModel):
    id: str
    revision: int
    width: int
    height: int


@router.post("/api/v1/eco/vision/photos", response_model=Photo, status_code=201)
async def save_photo(request: Request, file: Annotated[UploadFile, File()],
                     confirmed: Annotated[bool, Form()], user: Principal = Depends(current_user)):
    if not confirmed:
        raise ApiError(422, "CONFIRM_REQUIRED", "保存至家庭数据节点需要逐张确认")
    if file.content_type not in {"image/jpeg", "image/png"}:
        raise ApiError(415, "IMAGE_TYPE", "仅接收 JPEG 或 PNG 图片")
    key = request.headers.get("Idempotency-Key", uuid4().hex)
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", key):
        raise ApiError(422, "INVALID_KEY", "图片保存幂等标识格式无效")
    raw, (width, height) = prepare_image(await file.read(MAX_IMAGE + 1))
    meta = {"name":"capture.jpg", "content_type":"image/jpeg", "size":len(raw),
            "sha256": hashlib.sha256(raw).hexdigest()}

    async def write(op, payload, step):
        return await dispatch(request, user.id, "eco", op, {"kind":"files", **payload}, f"photo:{key}:{step}")

    session = await write("file_begin", {"data":meta}, "begin")
    upload_id, size = session["upload_id"], session["chunk_size"]
    for offset in range(0, len(raw), size):
        chunk = base64.b64encode(raw[offset:offset+size]).decode("ascii")
        await write("file_chunk", {"id":upload_id, "offset":offset, "chunk":chunk}, str(offset))
    row = (await write("file_finish", {"id":upload_id}, "finish"))["item"]
    return {"id":row["id"], "revision":row["revision"], "width":width, "height":height}


@router.get("/api/v1/eco/vision/photos/{photo_id}", response_class=Response,
            responses={200:{"content":{"image/jpeg":{}}}})
async def read_photo(photo_id: str, request: Request, user: Principal = Depends(current_user)):
    payload = {"kind":"files", "id":photo_id}
    row = (await dispatch(request, user.id, "eco", "get", payload))["item"]
    if row["data"].get("content_type") != "image/jpeg" or row["data"]["size"] > 1024*1024:
        raise ApiError(404, "PHOTO_MISSING", "未找到可读取的图片")
    raw = bytearray()
    while len(raw) < row["data"]["size"]:
        part = await dispatch(request, user.id, "eco", "file_read", {**payload, "offset":len(raw)})
        block = base64.b64decode(part["chunk"], validate=True)
        if not block:
            raise ApiError(503, "FILE_INTEGRITY", "已保存的图片缺少分块")
        raw.extend(block)
    if hashlib.sha256(raw).hexdigest() != row["data"]["sha256"]:
        raise ApiError(503, "FILE_INTEGRITY", "已保存的图片未通过校验")
    return Response(bytes(raw), media_type="image/jpeg")


@router.delete("/api/v1/eco/vision/photos/{photo_id}")
async def delete_photo(photo_id: str, expected_revision: int, request: Request,
                       user: Principal = Depends(current_user)) -> dict[str, bool]:
    payload = {"kind":"files", "id":photo_id}
    row = (await dispatch(request, user.id, "eco", "get", payload))["item"]
    if row["data"].get("content_type") != "image/jpeg":
        raise ApiError(404, "PHOTO_MISSING", "未找到可删除的图片")
    await dispatch(request, user.id, "eco", "delete", {**payload, "expected_revision":expected_revision})
    return {"deleted":True}

class VoiceOffer(BaseModel):
    sample_rate: Literal[16000] = 16000
    channels: Literal[1] = 1
    encoding: Literal["pcm_s16le"] = "pcm_s16le"


class VoiceDetails(VoiceOffer):
    websocket: str = "/ws/v1/voice"
    frame_bytes: int = FRAME_BYTES
    max_frames: int = MAX_FRAMES
    duplex: str = "half"


@router.get("/api/v1/eco/voice",response_model=VoiceDetails)
def formats(user: Principal = Depends(current_user)):
    return VoiceDetails()


@router.post("/api/v1/eco/voice",response_model=VoiceDetails)
def negotiate(offer: VoiceOffer, user: Principal = Depends(current_user)):
    return VoiceDetails(**offer.model_dump())


@router.websocket("/ws/v1/chat")
async def chat_socket(socket: WebSocket):
    await accept_session(socket,"chat","user")


@router.websocket("/ws/v1/voice")
async def voice_socket(socket: WebSocket):
    await accept_session(socket,"voice","either")


@router.websocket("/ws/v1/device")
async def device_socket(socket: WebSocket):
    await accept_session(socket,"device","device")

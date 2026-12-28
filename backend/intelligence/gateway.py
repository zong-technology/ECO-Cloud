"""ECO 的模型适配及预算边界。语音、图像只按各自能力路由。"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import math
import struct
import tempfile
import wave
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
from PIL import Image, ImageOps, UnidentifiedImageError

from backend.auth import lookup, socket_token
from backend.common import ApiError
from backend.eco import service as memory_service
from backend.upstream.context import build_context
from backend.upstream.models import GatewayError, OpenAICompatible
from backend.upstream.settings import Personality
from .contracts import Chat, RouteInfo, Vision, TaskProposal
from .management import registry
from .outbound import ModelTransport, ProviderTransport
from .routing import DifficultyRouter, ModelTier, classify_difficulty
from .trial import PREFIX, trial_chat

MAX_IMAGE = 512 * 1024
WIDTH_LIMIT = 4096
MAX_PIXELS = 4_194_304
FRAME_BYTES = 640
MAX_FRAMES = 1500   # 30 s, mono 16 kHz 16-bit
MAX_TTS_BYTES = 4 * 1024 * 1024


@asynccontextmanager
async def activity(conn):
    """Bound active generation independently of idle websocket connections."""
    state = conn.app.state
    if not hasattr(state, "ai_slots"):
        state.ai_slots = asyncio.Semaphore(3)
    try:
        await asyncio.wait_for(state.ai_slots.acquire(), timeout=0.25)
    except TimeoutError:
        raise ApiError(429,"MODEL_BUSY","模型并发请求已达上限") from None
    try:
        yield
    finally:
        state.ai_slots.release()


def request_id(conn):
    return getattr(conn.state, "request_id", None) or uuid4().hex


async def shared_memories(conn, owner, body):
    memories = []
    memory_status = "disabled"
    if body.share_memory is True:
        who = conn.state.principal
        if who.kind != "user" or who.owner_id != owner or "eco" not in who.scopes:
            raise ApiError(403, "MEMORY_PERMISSION", "当前身份不能共享该账号的记忆")
        try:
            memories = await memory_service.related_memories(conn, owner, body.text, consent=True, limit=4)
            memory_status = "available"
        except ApiError as exc:
            if exc.status not in (503,504):
                raise
            memory_status = "unavailable"
    return memories, memory_status


async def context(conn, owner, body, history, budget):
    memories, memory_status = await shared_memories(conn, owner, body)
    try:
        messages, _ = build_context(Personality(), body.text, history, memories, budget)
    except ValueError:
        raise ApiError(422,"CONTEXT_LIMIT","消息超过当前模型上下文预算") from None
    return messages, memory_status


def transport(conn, profile, *, retries=1):
    # Tests may inject a restricted upstream within their own app instance.
    injected = getattr(conn.app.state, "ai_transport", None)
    if injected is not None:
        return injected
    adapter = ProviderTransport if profile._secret is not None else ModelTransport
    return adapter(retries=retries, trust_env=False)


def verify_caller(conn):
    # A queued request or a memory read may outlive the original access token.
    if lookup(conn.app.state.config, socket_token(conn)) != conn.state.principal:
        raise ApiError(403, "IDENTITY_CHANGED", "身份或权限已变化，请重新授权")


TASK_TOOL = {"type":"function","function":{"name":"suggest_task",
    "description":"只提议生活待办。尚未写入，须用户查看后手动确认。",
    "parameters":{"type":"object","properties":{"title":{"type":"string","maxLength":160}},
                  "required":["title"],"additionalProperties":False}}}


def text_ceiling(profile, messages, tool):
    # Same bound for model ranking and reservation, including provider framing.
    units = len(json.dumps(messages, ensure_ascii=False).encode("utf-8")) + 256
    if tool:
        units += len(json.dumps(tool).encode()) + 128
    return profile.price(units, profile.max_output)


async def routed_choices(conn, owner, body, history, capability):
    if not body.authorized_models:
        raise ApiError(403, "MODEL_CONSENT", "难度路由需要本轮明确授权候选模型")
    level, reason = classify_difficulty(
        body.text, tools=body.propose_task,
        explicit=None if body.difficulty == "auto" else body.difficulty,
    )
    required = {capability}
    if body.propose_task:
        required.add("function_calling")
    profiles = [
        p for p in registry(conn).profiles.values()
        if p.id in body.authorized_models and p.enabled and p.mode == "external"
        and not p.id.startswith(PREFIX) and required <= p.capabilities
        and p.difficulty_level is not None and p.difficulty_level >= level
    ]
    if not profiles:
        raise ApiError(422, "MODEL_TIER", "授权清单没有符合难度和能力要求的模型")

    # No upstream I/O during ranking. Use one privacy-filtered snapshot for this single call.
    memories, status = await shared_memories(conn, owner, body)
    prepared, tiers = {}, []
    for profile in sorted(profiles, key=lambda p: (p.rank, p.id)):
        try:
            messages, _ = build_context(Personality(), body.text, history, memories, profile.context_bytes)
        except ValueError:
            continue
        cost = text_ceiling(profile, messages, TASK_TOOL if body.propose_task else None)
        tiers.append(ModelTier(profile.id, profile.difficulty_level, cost))
        prepared[profile.id] = profile, messages
    if not tiers:
        raise ApiError(422, "CONTEXT_LIMIT", "消息超过候选模型的上下文预算")
    choices = DifficultyRouter(tiers).candidates(level)
    if body.max_cost_micro_usd is not None:
        choices = [t for t in choices if t.cost_micro <= body.max_cost_micro_usd]
        if not choices:
            raise ApiError(429, "MODEL_BUDGET", "模型费用预留超过单轮上限")
    return [
        (*prepared[t.name], status, RouteInfo(difficulty=level, model_level=t.level,
                                              reason=reason, reserved_micro_usd=t.cost_micro))
        for t in choices
    ]


async def generate(conn, owner, profile, messages, *, capability="text", probe=False, proposals=None, route=None):
    tool = TASK_TOOL if proposals is not None else None
    if tool and "function_calling" not in profile.capabilities:
        raise ApiError(422,"MODEL_CAPABILITY","所选模型不支持待办提议")
    reg = registry(conn)
    if reg.profiles.get(profile.id) is not profile:
        raise ApiError(409, "CONFIG_CONFLICT", "模型配置已变化，请重新确认授权")
    if profile.mode == "external":
        verify_caller(conn)
    key = profile.key()  # Missing credentials do not consume the budget.
    config = {"model":profile.model,"stream":"streaming" in profile.capabilities,
              "retry_stream_options":route is None,
              "timeout":profile.timeout,"max_output":profile.max_output,"base_url":profile.base_url}
    if capability == "vision":
        ceiling = profile.media_ceiling_micro_usd
    elif route is not None:
        ceiling = route.reserved_micro_usd
    else:
        ceiling = text_ceiling(profile, messages, tool)
    receipt = reg.reserve(owner,profile,capability,ceiling,route=route)
    usage, status = None, "interrupted"
    try:
        if profile.mode == "test":
            if capability == "vision":
                reply = "本机图片传输测试成功。测试模型未识别图片内容。"
            else:
                size = len(messages[-1]["content"])
                reply = f"本机会话测试已收到 {size} 个字符。此回复用于验证协议。"
            for part in (reply[:8], reply[8:]):
                await asyncio.sleep(0)
                yield part
        else:
            length = 0
            async for event in OpenAICompatible().generate(config,key,messages,transport=transport(conn, profile),probe=probe,tool=tool):
                if event.call:
                    if proposals is None or event.call.name != "suggest_task":
                        raise ApiError(502,"TOOL_DENIED","模型请求了未经授权的工具")
                    try:
                        proposal = TaskProposal.model_validate_json(event.call.arguments)
                    except ValueError:
                        raise ApiError(502,"TOOL_INVALID","待办提议字段无效") from None
                    proposals.append(proposal.model_dump())
                    length += 1
                    yield "已生成待办提议，确认后才会保存。"
                if event.usage:
                    usage = event.usage
                if event.text:
                    length += len(event.text)
                    if length > 16000:
                        raise ApiError(502,"MODEL_OUTPUT_LIMIT","上游输出超过长度限制")
                    yield event.text
            if length == 0:
                raise ApiError(502,"MODEL_EMPTY","上游未返回可显示内容")
        status = "succeeded"
    except GatewayError as exc:
        status = "failed"
        if "超时" in str(exc):
            raise ApiError(504,"MODEL_TIMEOUT","模型请求超时") from None
        raise ApiError(502,"MODEL_FAILURE",str(exc)) from None
    except ApiError:
        status = "failed"
        raise
    finally:
        reg.settle(receipt,profile,status,usage if capability != "vision" else None)


async def chat_choices(conn, owner, body, history, capability):
    if body.difficulty is not None:
        for choice in await routed_choices(conn, owner, body, history, capability):
            yield choice
        return
    reg = registry(conn)
    primary = reg.choose(capability,body.model,body.authorized_models)
    choices = [primary]
    for candidate in body.fallback_models:
        fallback = reg.choose(capability,candidate,body.authorized_models)
        if fallback.provider != primary.provider or fallback.base_url.rstrip("/") != primary.base_url.rstrip("/"):
            raise ApiError(403,"MODEL_FALLBACK_SCOPE","备用模型必须属于同一授权供应商及服务地址")
        if fallback.context_bytes >= primary.context_bytes and fallback.id not in {p.id for p in choices}:
            choices.append(fallback)
    for profile in choices:
        # A grant or expiry may change while the previous provider request is pending.
        messages, memory_status = await context(conn, owner, body, history, primary.context_bytes)
        yield profile, messages, memory_status, None


async def chat(conn, owner, body: Chat, emit, *, history=(), probe=False):
    if body.model and body.model.startswith(PREFIX):
        return await trial_chat(conn,conn.state.principal,body,emit,history,probe)
    capability = "reasoning" if body.reasoning else "text"
    chunks = []
    last_error = ApiError(422, "MODEL_TIER", "没有可用的模型")
    async for profile, messages, memory_status, route in chat_choices(conn, owner, body, history, capability):
        proposals = [] if body.propose_task else None
        try:
            async for part in generate(conn, owner, profile, messages, capability=capability,
                                       probe=probe, proposals=proposals, route=route):
                chunks.append(part)
                await emit({"type":"delta","text":part,"mode":profile.mode,"model":profile.id})
            return {**({"route":route.model_dump()} if route else {}),
                    **({"task_proposal":proposals[0]} if proposals else {}),"text":"".join(chunks),"mode":profile.mode,"model":profile.id,
                    "memory_status":memory_status,"request_id":request_id(conn)}
        except ApiError as exc:
            # Automatic routing can try another tier only before an upstream request.
            retryable = {"MODEL_BUDGET"} if route else {"MODEL_FAILURE","MODEL_TIMEOUT"}
            if chunks or exc.code not in retryable:
                raise
            last_error = exc
    raise last_error


def prepare_image(raw: bytes):
    if len(raw) > MAX_IMAGE:
        raise ApiError(413,"IMAGE_LIMIT","图片超过 512 KiB")
    try:
        with Image.open(io.BytesIO(raw), formats=("JPEG","PNG")) as picture:
            if (min(picture.size) < 1 or max(picture.size) > WIDTH_LIMIT
                    or picture.width * picture.height > MAX_PIXELS or getattr(picture, "n_frames", 1) != 1):
                raise ApiError(422,"IMAGE_DIMENSIONS","需要单帧且不超过四百万像素的图片")
            picture.load()
            normalized = ImageOps.exif_transpose(picture).convert("RGB")
            normalized.thumbnail((1024,1024))
            buf = io.BytesIO()
            normalized.save(buf,format="JPEG",quality=78,optimize=True)
            return buf.getvalue(),normalized.size
    except (UnidentifiedImageError,OSError,ValueError,Image.DecompressionBombError):
        raise ApiError(422,"IMAGE_FORMAT","无法读取有效的 JPEG 或 PNG") from None


async def vision(conn, owner, body: Vision, raw):
    profile = registry(conn).choose("vision",body.model,body.authorized_models)
    data,(width,height) = await asyncio.to_thread(prepare_image,raw)
    content = [{"type":"text","text":body.question}, {"type":"image_url","image_url":{
        "url":"data:image/jpeg;base64,"+base64.b64encode(data).decode("ascii"),"detail":"low"}}]
    messages = [{"role":"user","content":content}]
    parts = [part async for part in generate(conn,owner,profile,messages,capability="vision")]
    return {"text":"".join(parts),"model":profile.id,"mode":profile.mode,"width":width,
            "height":height,"request_id":request_id(conn)}


class Capture:
    """Bounded ephemeral WAV file written per frame. No filesystem path is published."""
    def __init__(self):
        self.file = tempfile.TemporaryFile(mode="w+b")
        self.wave = wave.open(self.file,"wb")
        self.wave.setparams((1,2,16000,0,"NONE","not compressed"))
        self.frames = 0
        self.clips = 0
        self.voiced_frames = 0

    def put(self, block):
        if len(block) != FRAME_BYTES+4:
            raise ApiError(422,"AUDIO_FRAME","每帧需要 4 字节序号及 640 字节 PCM")
        seq, = struct.unpack("!I",block[:4])
        if seq != self.frames:
            raise ApiError(409,"AUDIO_SEQUENCE","音频帧缺失、重复或乱序，请重新录音")
        if seq >= MAX_FRAMES:
            raise ApiError(413,"AUDIO_LIMIT","录音时长上限为 30 秒")
        samples = struct.unpack("<320h",block[4:])
        self.clips += sum(abs(i)>=32760 for i in samples)
        if max(abs(i) for i in samples)>=256:
            self.voiced_frames += 1
        self.wave.writeframesraw(block[4:])
        self.frames += 1

    def seal(self):
        self.wave.close()
        self.wave = None
        self.file.seek(0)
        if not self.frames:
            raise ApiError(422,"AUDIO_EMPTY","录音没有音频帧")

    def close(self):
        if self.wave is not None:
            self.wave.close()
            self.wave = None
        self.file.close()


@asynccontextmanager
async def media_request(conn, owner, profile, capability):
    reg = registry(conn)
    token = profile.key()
    receipt = reg.reserve(owner,profile,capability,profile.media_ceiling_micro_usd)
    status = "interrupted"
    try:
        async with asyncio.timeout(profile.timeout):
            async with httpx.AsyncClient(transport=transport(conn, profile),timeout=profile.timeout,trust_env=False,
                       headers={"Authorization":f"Bearer {token}"} if token else {}) as client:
                yield client
                status = "succeeded"
    except (TimeoutError,httpx.TimeoutException):
        status = "failed"
        raise ApiError(504,"MODEL_TIMEOUT","媒体模型请求超时") from None
    except (httpx.HTTPError,ValueError,KeyError):
        status = "failed"
        raise ApiError(502,"MEDIA_UPSTREAM","媒体服务响应无效或连接失败") from None
    finally:
        reg.settle(receipt,profile,status)


async def transcribe(conn, owner, profile, capture):
    async with media_request(conn,owner,profile,"audio_input") as client:
        if profile.mode == "test":
            return f"本机音频传输测试，收到 {capture.frames} 帧；未执行语音识别。"
        async with client.stream("POST",profile.base_url.rstrip("/")+"/audio/transcriptions",
                data={"model":profile.model},files={"file":("turn.wav",capture.file,"audio/wav")}) as resp:
            resp.raise_for_status()
            output = bytearray()
            async for block in resp.aiter_bytes():
                if len(output) + len(block) > 24000:
                    raise ApiError(502,"ASR_LIMIT","语音转写超过长度限制")
                output.extend(block)
        text = json.loads(output)["text"]
        if not isinstance(text,str) or not 0 < len(text.strip()) <= 3600:
            raise ApiError(502,"ASR_EMPTY","未收到有效语音转写")
        return text.strip()


async def synthesize(conn, owner, profile, text):
    async with media_request(conn,owner,profile,"audio_output") as client:
        if profile.mode == "test":
            # Quiet diagnostic signal; no generated speech is claimed.
            chunk = struct.pack("<320h",*(int(650*math.sin(2*math.pi*440*i/16000)) for i in range(320)))
            for _ in range(6):
                await asyncio.sleep(0.002)
                yield chunk
            return
        payload = {"model":profile.model,"input":text[:3600],"voice":profile.tts_voice,"response_format":"pcm"}
        total = 0
        async with client.stream("POST",profile.base_url.rstrip("/")+"/audio/speech",json=payload) as resp:
            resp.raise_for_status()
            if resp.headers.get("content-type","").split(";")[0].strip() not in {"audio/pcm","application/octet-stream","audio/L16","audio/raw"}:
                raise ApiError(502,"TTS_FORMAT","语音服务未返回已配置的原始 PCM 格式")
            async for block in resp.aiter_bytes(chunk_size=profile.output_rate//50*2):
                total += len(block)
                if total > MAX_TTS_BYTES or len(block)%2:
                    raise ApiError(502,"TTS_LIMIT","合成音频超出长度或格式限制")
                yield block
        if not total:
            raise ApiError(502,"TTS_EMPTY","语音服务未返回音频")

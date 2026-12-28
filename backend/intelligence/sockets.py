"""Half-duplex sessions. A control reader stays active while a model task is streaming."""
from __future__ import annotations

import asyncio
import json
import re
import struct
import time
from collections import deque
from contextlib import suppress
from uuid import uuid4

from fastapi import WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from backend import telemetry
from backend.auth import authenticate_socket, socket_protocol
from backend.common import ApiError, control, now as timestamp
from .contracts import Chat, SpeechStart, Vision
from .gateway import Capture, MAX_IMAGE, activity, chat, synthesize, transcribe, vision
from .management import registry


class Session:
    def __init__(self, ws, channel, principal):
        self.ws, self.channel, self.who = ws, channel, principal
        self.state = "IDLE"
        self.turn = uuid4().hex
        self.job = None
        self.capture = None
        self.image = None
        self.history = deque(maxlen=4)
        self.controls = deque()
        self.last_auth = time.monotonic()
        self.deadline = None
        self.last_seen = 0.0

    async def event(self, data):
        await self.ws.send_json({**data, "request_id":self.turn, "protocol":"1.0"})

    async def state_event(self, state, **details):
        self.state = state
        await self.event({"type":"state","state":state,**details})

    def scope(self, name):
        if self.who.kind == "device" and name not in self.who.scopes:
            raise ApiError(403,"DEVICE_SCOPE","设备没有此能力授权")

    def clear_input(self):
        if self.capture:
            self.capture.close()
        self.capture = None
        self.image = None
        self.deadline = None

    async def interrupt(self, *, silent=False):
        if self.job is not None:
            self.job.cancel()
            with suppress(asyncio.CancelledError,WebSocketDisconnect):
                await self.job
            self.job = None
        self.clear_input()
        if not silent:
            await self.state_event("INTERRUPTED")
            await self.state_event("IDLE")

    async def output(self, profile, text):
        await self.state_event("SPEAKING",sample_rate=profile.output_rate,channels=1,
                               encoding="pcm_s16le",mode=profile.mode,model=profile.id)
        seq = 0
        async for pcm in synthesize(self.ws,self.who.owner_id,profile,text):
            await asyncio.wait_for(self.ws.send_bytes(struct.pack("!I",seq)+pcm),5)
            seq += 1

    async def execute(self, worker, *args):
        try:
            async with activity(self.ws):
                result = await worker(*args)
            await self.event({"type":"done",**result})
            await self.state_event("IDLE")
        except ApiError as exc:
            await self.error(exc)
        except TimeoutError:
            await self.error(ApiError(504,"SEND_TIMEOUT","接收端超时"))
        finally:
            self.clear_input()

    async def error(self, exc):
        await self.event({"type":"error","code":exc.code,"message":exc.message})
        await self.state_event("ERROR")
        await self.state_event("IDLE")

    async def respond(self, body, *, history=()):
        return await chat(self.ws,self.who.owner_id,body,self.event,history=history)

    async def speech_turn(self, body, asr, tts):
        capture = self.capture
        captured = capture.frames
        text = await transcribe(self.ws,self.who.owner_id,asr,capture)
        capture.close()
        self.capture = None
        await self.event({"type":"transcript","text":text,"mode":asr.mode,"frames":captured})
        query = Chat(text=text,model=body.model,authorized_models=body.authorized_models,
                     share_memory=body.share_memory)
        result = await self.respond(query,history=list(self.history) if body.share_session else ())
        await self.output(tts,result["text"])
        # A generated answer can quote one-turn memories. Do not cache that exchange.
        if body.share_session and not body.share_memory:
            self.history.extend([{"role":"user","content":text[:1200]},
                                 {"role":"assistant","content":result["text"][:1200]}])
        return result

    async def identify(self, body, raw, tts):
        result = await vision(self.ws,self.who.owner_id,body,raw)
        await self.event({"type":"vision",**result})
        if tts:
            await self.output(tts,result["text"])
        return result

    async def handle_binary(self, payload):
        if self.state == "LISTENING":
            self.capture.put(payload)
        elif self.state == "CAPTURING":
            if not 4 < len(payload) <= 16*1024+4:
                raise ApiError(422,"IMAGE_CHUNK","无效图片分块")
            if struct.unpack("!I",payload[:4])[0] != self.image_seq:
                raise ApiError(409,"IMAGE_SEQUENCE","图片序号不连续")
            if len(self.image)+len(payload)-4 > self.image_length:
                raise ApiError(413,"IMAGE_LIMIT","图片数据过多")
            self.image.extend(payload[4:])
            self.image_seq += 1
            if len(self.image) == self.image_length:
                raw,self.image = self.image,None
                self.deadline = None
                await self.event({"type":"camera","active":False})
                await self.state_event("PROCESSING")
                self.job = asyncio.create_task(self.execute(self.identify,self.image_body,raw,self.image_tts))
        else:
            raise ApiError(409,"TURN_STATE","当前未启动采集")

    async def control(self, data):
        now = time.monotonic()
        while self.controls and now-self.controls[0] > 1:
            self.controls.popleft()
        if len(self.controls) >= 20:
            raise ApiError(429,"SOCKET_RATE","控制消息过于频繁")
        self.controls.append(now)
        if not isinstance(data,dict):
            raise ApiError(422,"MESSAGE_FORMAT","需要 JSON 对象")
        if data.pop("protocol","1.0") != "1.0":
            raise ApiError(422,"PROTOCOL_VERSION","不支持此协议版本")
        kind = data.pop("type", None)
        light = self.who.kind == "device" and self.who.scopes == {"telemetry"}
        if light and kind == "status" and self.channel == "device":
            await self.event(telemetry.acknowledge(self.ws.app.state.config,self.who.id,data))
            return
        if kind in ("ping","hello"):
            firmware = data.get("firmware")
            if firmware is not None and (not isinstance(firmware,str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,48}",firmware)):
                raise ApiError(422,"FIRMWARE_VERSION","无效固件版本标识")
            if self.who.kind == "device" and (now-self.last_seen >= 15 or kind=="hello"):
                self.scope("telemetry")
                with control(self.ws.app.state.config,write=True) as db:
                    db.execute("UPDATE devices SET last_seen=?,firmware=COALESCE(?,firmware) WHERE id=?",
                               (timestamp(),firmware,self.who.id))
                self.last_seen = now
            extra = {"capabilities": sorted(self.who.scopes)} if self.who.kind=="device" else {}
            await self.event({"type":"pong" if kind == "ping" else "hello","state":self.state,**extra})
            if light and self.channel=="device":
                if command := telemetry.pending(self.ws.app.state.config,self.who.id):
                    await self.event(command)
            return
        if kind == "cancel":
            await self.interrupt()
            return
        if kind == "stop" and self.state == "LISTENING":
            self.capture.seal()
            self.deadline = None
            await self.state_event("PROCESSING")
            self.job = asyncio.create_task(self.execute(self.speech_turn,*self.speech))
            return
        if self.state != "IDLE" or (self.job and not self.job.done()):
            raise ApiError(409,"TURN_BUSY","当前轮次仍在处理，可打断后再启动")
        self.turn = uuid4().hex
        self.ws.state.request_id = self.turn
        reg = registry(self.ws)
        if kind == "chat" and self.channel == "chat":
            body = Chat.model_validate(data)
            await self.state_event("PROCESSING")
            self.job = asyncio.create_task(self.execute(self.respond,body))
        elif kind == "start" and self.channel in ("device","voice"):
            self.scope("audio")
            body = SpeechStart.model_validate(data)
            asr = reg.choose("audio_input",body.asr_model,body.authorized_models)
            tts = reg.choose("audio_output",body.tts_model,body.authorized_models)
            reg.choose("text",body.model,body.authorized_models)
            if self.who.kind == "device" and body.share_memory:
                raise ApiError(403,"MEMORY_PERMISSION","设备凭据不能向模型授予记忆访问权限")
            if not body.share_session:
                self.history.clear()
            self.capture = Capture()
            self.speech = body,asr,tts
            self.deadline = now+40
            await self.state_event("LISTENING",sample_rate=16000,channels=1,frame_bytes=640,
                                   mode=asr.mode,model=asr.id)
        elif kind == "capture" and self.channel == "device":
            self.scope("vision")
            size = data.pop("bytes",None)
            readback = data.pop("readback",False)
            voice_id = data.pop("tts_model",None)
            if type(size) is not int or not 1 <= size <= MAX_IMAGE:
                raise ApiError(413,"IMAGE_LIMIT","声明的图片长度无效")
            if not isinstance(readback,bool) or (voice_id is not None and not isinstance(voice_id,str)):
                raise ApiError(422,"MESSAGE_FORMAT","无效的图片播报设置")
            body = Vision.model_validate(data)
            reg.choose("vision",body.model,body.authorized_models)
            self.image_tts = reg.choose("audio_output",voice_id,body.authorized_models) if readback else None
            if readback:
                self.scope("audio")
            self.image = bytearray()
            self.image_seq,self.image_length,self.image_body = 0,size,body
            self.deadline = now+30
            await self.event({"type":"camera","active":True})
            await self.state_event("CAPTURING",chunk_bytes=16384)
        else:
            raise ApiError(422,"COMMAND_UNKNOWN","此通道不接受该操作")

    async def run(self):
        await self.event({"type":"ready","state":"IDLE","channel":self.channel})
        try:
            while True:
                timeout = max(0.01,self.deadline-time.monotonic()) if self.deadline else 90
                envelope = await asyncio.wait_for(self.ws.receive(),timeout=timeout)
                if envelope["type"] == "websocket.disconnect":
                    return
                try:
                    binary = envelope.get("bytes")
                    if binary is None or time.monotonic()-self.last_auth >= 2:
                        kind = "either" if self.channel == "voice" else ("device" if self.channel=="device" else "user")
                        self.who = await authenticate_socket(self.ws,kind)
                        self.last_auth = time.monotonic()
                    if binary is not None:
                        await self.handle_binary(binary)
                    else:
                        raw = envelope.get("text") or ""
                        if len(raw.encode("utf-8")) > 20000:
                            raise ApiError(413,"MESSAGE_LIMIT","控制消息超限")
                        await self.control(json.loads(raw))
                except (ValueError,ValidationError):
                    await self.event({"type":"error","code":"INVALID_INPUT","message":"控制消息格式无效"})
                except ApiError as exc:
                    if exc.status in (401,403) and exc.code in ("UNAUTHORIZED","IDENTITY_KIND"):
                        await self.ws.close(4403)
                        return
                    if self.state in ("LISTENING","CAPTURING") and exc.code != "TURN_BUSY":
                        was_camera = self.image is not None
                        self.clear_input()
                        if was_camera:
                            await self.event({"type":"camera","active":False})
                        await self.error(exc)
                    else:
                        await self.event({"type":"error","code":exc.code,"message":exc.message})
        except TimeoutError:
            await self.ws.close(1001,"idle or capture timeout")
        except WebSocketDisconnect:
            pass
        finally:
            await self.interrupt(silent=True)


async def accept_session(ws: WebSocket, channel: str, kind: str):
    try:
        who = await authenticate_socket(ws,kind)
    except ApiError:
        await ws.close(4403)
        return
    state = ws.app.state
    count = getattr(state,"ai_sessions",0)
    if count >= 12:
        await ws.close(1013)
        return
    state.ai_sessions = count+1
    try:
        await ws.accept(subprotocol=socket_protocol(ws))
        await Session(ws,channel,who).run()
    finally:
        state.ai_sessions -= 1

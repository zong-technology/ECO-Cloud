"""只使用合成音频和图片的 ESP32-S3 协议模拟器。"""
from __future__ import annotations

import argparse
import asyncio
import io
import json
import math
import os
import struct
import time
from urllib.parse import urlsplit

from PIL import Image
from websockets.asyncio.client import connect


def jpeg_fixture():
    out = io.BytesIO()
    Image.new("RGB",(320,240),(22,55,89)).save(out,format="JPEG")
    return out.getvalue()


def pcm_frame(index):
    values = (round(1000*math.sin(2*math.pi*440*(index*320+i)/16000)) for i in range(320))
    return struct.pack("!I",index)+struct.pack("<320h",*values)


async def until(socket, kind, state=None):
    packets = []
    async with asyncio.timeout(12):
        while True:
            raw = await socket.recv()
            if isinstance(raw,bytes):
                packets.append(raw)
                continue
            message = json.loads(raw)
            if message["type"]=="error":
                raise RuntimeError(message["code"])
            if message["type"]==kind and (state is None or message.get("state")==state):
                return message,packets


async def run(base: str, token: str):
    url = urlsplit(base)
    if (url.username or url.password or url.query or url.fragment or not url.hostname or
            not (url.scheme=="wss" or (url.scheme=="ws" and url.hostname in {"localhost","127.0.0.1","::1"}))):
        raise ValueError("远程连接需要 WSS，测试服务可使用环回 WS")
    result = {"source":"esp32-protocol-simulator","audio_frames_sent":0,"audio_bytes_received":0,"turns":0}
    path = base.rstrip("/")+"/ws/v1/device"
    async def send(sock, payload):
        await sock.send(json.dumps(payload,ensure_ascii=False))
    headers = {"Authorization":"Bearer "+token}
    async with connect(path,additional_headers=headers,max_size=65536,open_timeout=5) as sock:
        await until(sock,"ready")
        start = time.perf_counter()
        await send(sock,{"type":"ping"})
        await until(sock,"pong")
        result["ping_ms"] = round((time.perf_counter()-start)*1000,3)
        for _ in range(2):
            await send(sock,{"type":"start","sample_rate":16000,"channels":1,"encoding":"pcm_s16le",
                             "model":"local-test","tts_model":"local-test","asr_model":"local-test"})
            await until(sock,"state","LISTENING")
            for index in range(8):
                await sock.send(pcm_frame(index))
                result["audio_frames_sent"] += 1
            start = time.perf_counter()
            await send(sock,{"type":"stop"})
            await until(sock,"state","SPEAKING")
            first = await asyncio.wait_for(sock.recv(),5)
            if not isinstance(first,bytes) or struct.unpack("!I",first[:4])[0] != 0:
                raise ValueError("缺少首个播放帧")
            result["first_audio_ms"] = round((time.perf_counter()-start)*1000,3)
            final,more = await until(sock,"done")
            packets = [first,*more]
            if any(struct.unpack("!I",p[:4])[0]!=i or len(p)!=644 for i,p in enumerate(packets)):
                raise ValueError("音频序号或帧长不符")
            if final["mode"] != "test":
                raise ValueError("需要使用本机测试模式")
            result["audio_bytes_received"] += sum(len(p)-4 for p in packets)
            result["turns"] += 1
            await until(sock,"state","IDLE")
        # Cancel in LISTENING and verify a fresh capture does not reuse the audio.
        await send(sock,{"type":"start","model":"local-test"})
        await until(sock,"state","LISTENING")
        await sock.send(pcm_frame(0))
        await send(sock,{"type":"cancel"})
        await until(sock,"state","INTERRUPTED")
        await until(sock,"state","IDLE")
        picture = jpeg_fixture()
        start = time.perf_counter()
        await send(sock,{"type":"capture","bytes":len(picture),"question":"读一下图片","model":"local-test"})
        await until(sock,"state","CAPTURING")
        for index,offset in enumerate(range(0,len(picture),300)):
            await sock.send(struct.pack("!I",index)+picture[offset:offset+300])
        recognized,_ = await until(sock,"vision")
        result["image_round_trip_ms"] = round((time.perf_counter()-start)*1000,3)
        result["image_size"] = [recognized["width"],recognized["height"]]
        if result["image_size"] != [320,240] or recognized["mode"] != "test":
            raise ValueError("图像测试结果异常")
        await until(sock,"state","IDLE")
    start = time.perf_counter()
    async with connect(path,additional_headers=headers,open_timeout=5) as sock:
        await until(sock,"ready")
        await send(sock,{"type":"hello","protocol":"1.0","firmware":"simulator-1.0"})
        await until(sock,"hello")
    result["reconnect_ms"] = round((time.perf_counter()-start)*1000,3)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base",required=True,help="示例 ws://127.0.0.1:18610")
    args = parser.parse_args()
    token = os.environ.get("ECO_SIM_DEVICE_TOKEN")
    if not token:
        parser.error("需要已配对的 ECO_SIM_DEVICE_TOKEN")
    print(json.dumps(asyncio.run(run(args.base,token)),ensure_ascii=False,indent=2))

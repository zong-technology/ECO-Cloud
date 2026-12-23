"""仅使用临时 CA、合成账号、环回 OpenAI 兼容 SSE 和本机受限 TLS 网关。"""
import asyncio
import contextlib
import io
import json
import os
from pathlib import Path
import random
import secrets
import socket
import ssl
import subprocess
import tempfile
import time
from unittest.mock import patch

import httpx
from PIL import Image
import uvicorn
from websockets.asyncio.client import connect

from backend.auth import create_user
from backend.common import Config
from backend.intelligence.registry import Catalog, Registry
from backend.main import create_app

clock = time.perf_counter


def cert(root, name):
    alt = "DNS:localhost" if name == "localhost" else "IP:127.0.0.1"
    def command(*args):
        subprocess.run(["openssl", *args], cwd=root, check=True, capture_output=True)
    command("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj",
            "/CN=ECO isolated lab", "-addext", "basicConstraints=critical,CA:TRUE",
            "-keyout", "ca.key", "-out", "ca.crt")
    command("req", "-new", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN="+name,
            "-keyout", "server.key", "-out", "server.csr")
    (root/"ext").write_text("subjectAltName="+alt+"\nbasicConstraints=CA:FALSE\nextendedKeyUsage=serverAuth\n")
    command("x509","-req","-in","server.csr","-CA","ca.crt","-CAkey","ca.key","-CAcreateserial",
            "-days","1","-out","server.crt","-extfile","ext")


class Link:
    """每方向全连接共享同一 3,000,000 bit/s 排队器。只转发不透明的 TLS 字节。"""
    def __init__(self, port):
        self.port=port
        self.locks=[asyncio.Lock(),asyncio.Lock()]
        self.count=[0,0]

    async def accept(self, reader, writer):
        remote, dest=await asyncio.open_connection("127.0.0.1",self.port)
        async def pump(src,dst,direction):
            try:
                while block:=await src.read(4096):
                    async with self.locks[direction]:
                        await asyncio.sleep(len(block)*8/3_000_000)
                        self.count[direction]+=len(block)
                        dst.write(block)
                        await dst.drain()
            except (OSError,asyncio.CancelledError):
                pass
            finally:
                dst.close()
        await asyncio.gather(pump(reader,dest,0),pump(remote,writer,1))


@contextlib.asynccontextmanager
async def environment(name, shaped=True, mode="local"):
    async with contextlib.AsyncExitStack() as stack:
        folder=stack.enter_context(tempfile.TemporaryDirectory())
        root=Path(folder)
        cert(root,name)
        key=secrets.token_urlsafe(32)
        password=secrets.token_urlsafe(24)
        stack.enter_context(patch.dict(os.environ,{"ECO_AI_MODELS_FILE":"","LAB_SSE_KEY":key,"SSL_CERT_FILE":str(root/"ca.crt")}))
        requests=[]
        async def provider(reader,writer):
            try:
                head=(await reader.readuntil(b"\r\n\r\n")).decode().split("\r\n")
                headers={s.split(":",1)[0].lower():s.split(":",1)[1].strip() for s in head if ":" in s}
                body=json.loads(await reader.readexactly(int(headers["content-length"])))
                assert headers["authorization"]=="Bearer "+key
                assert head[0].startswith("POST /v1/chat/completions ") and body["stream"]
                requests.append(body["model"])
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n")
                if body.get("tools"):
                    assert body["tools"][0]["function"]["name"]=="suggest_task"
                    call={"index":0,"function":{"name":"suggest_task","arguments":json.dumps({"title":"review"})}}
                    event={"choices":[{"delta":{"tool_calls":[call]},"finish_reason":"tool_calls"}]}
                    writer.write(("data: "+json.dumps(event)+"\n\n").encode())
                    reply=""
                elif isinstance(body["messages"][-1]["content"],list):
                    reply="blue"
                else:
                    reply="cloud-stream"
                for part in reply:
                    packet={"choices":[{"delta":{"content":part}}]}
                    writer.write(("data: "+json.dumps(packet)+"\n\n").encode())
                    await writer.drain()
                    await asyncio.sleep(.085)
                writer.write(b"data: [DONE]\n\n")
                await writer.drain()
            finally:
                writer.close()
        stub=await stack.enter_async_context(await asyncio.start_server(provider,"127.0.0.1",0))
        config=Config(data_dir=root/"data",rate_limit=1000,storage_mode=mode,database_url=None,queue_enabled=False)
        app=create_app(config)
        sock=stack.enter_context(socket.socket())
        sock.bind(("127.0.0.1",0))
        sock.listen(64)
        port=sock.getsockname()[1]
        async def fault(scope,receive,send):
            if scope["type"]=="websocket" and scope["path"]=="/ws/v1/chat" and getattr(link,"drop_once",False):
                link.drop_once=False
                await receive()
                await send({"type":"websocket.accept"})
                await asyncio.sleep(.08)
                await send({"type":"websocket.close","code":1001})
                return
            await app(scope,receive,send)
        link=Link(port)
        server=uvicorn.Server(uvicorn.Config(fault,access_log=False,log_level="error",
            ws="websockets-sansio",ssl_certfile=str(root/"server.crt"),ssl_keyfile=str(root/"server.key")))
        task=asyncio.create_task(server.serve(sockets=[sock]))
        async def stop():
            server.should_exit=True
            await asyncio.wait_for(task,10)
        stack.push_async_callback(stop)
        async with asyncio.timeout(10):
            while not server.started:
                if task.done(): await task
                await asyncio.sleep(.02)
        create_user(config,"tester",password,"admin")
        profiles=[dict(id=m,model=m,provider="isolated",adapter=m,key_env="LAB_SSE_KEY",
                       base_url="http://127.0.0.1:%d/v1"%stub.sockets[0].getsockname()[1],
                       capabilities=["text","streaming","vision","function_calling"] if m=="openai" else ["text","streaming"],
                       media_ceiling_micro_usd=10,input_usd_per_million=1,output_usd_per_million=2)
                  for m in ("openai","deepseek")]
        app.state.ai_registry=Registry(config.data_dir,Catalog(models=profiles,daily_micro_usd=100000,monthly_micro_usd=100000))
        if shaped:
            proxy=await stack.enter_async_context(await asyncio.start_server(link.accept,"127.0.0.1",0))
            port=proxy.sockets[0].getsockname()[1]
        ctx=ssl.create_default_context(cafile=str(root/"ca.crt"))
        assert ctx.check_hostname and ctx.verify_mode==ssl.CERT_REQUIRED
        yield root, f"https://{name}:{port}", ctx, password, requests, link


def image():
    buf=io.BytesIO()
    Image.frombytes("RGB",(400,400),random.Random(12).randbytes(480000)).save(buf,format="PNG")
    return buf.getvalue()


async def roundtrip(name, model):
    async with environment(name) as (root,url,ctx,password,requests,link):
        wrong=url.replace(name,"localhost" if name!="localhost" else "127.0.0.1")
        bad=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        rejected=0
        for target, trust in ((wrong,ctx),(url,bad)):
            async with httpx.AsyncClient(verify=trust,trust_env=False) as unauth:
                try: await unauth.get(target+"/api/v1/health")
                except httpx.ConnectError as e:
                    assert "CERTIFICATE_VERIFY_FAILED" in str(e)
                    rejected+=1
                else: raise AssertionError("HTTPS accepted wrong certificate")
            try:
                async with connect(target.replace("https:","wss:")+"/ws/v1/chat",ssl=trust,proxy=None):
                    raise AssertionError("WSS accepted wrong certificate")
            except ssl.SSLCertVerificationError:
                rejected+=1
        async with httpx.AsyncClient(verify=ctx,base_url=url+"/api/v1/",trust_env=False,timeout=10) as client:
            result=await client.post("auth",json={"username":"tester","password":password})
            auth={"Authorization":"Bearer "+result.raise_for_status().json()["access_token"]}
            client.headers.update(auth)
            wsurl=url.replace("https:","wss:")+"/ws/v1/chat"
            def dial():
                return connect(wsurl,ssl=ctx,proxy=None,additional_headers=auth,open_timeout=8)
            async def ready(ws):
                assert json.loads(await asyncio.wait_for(ws.recv(),8))["type"]=="ready"
            media=image()
            async with dial() as ws:
                await ready(ws)
                start=clock()
                transferred=link.count[0]
                upload=asyncio.create_task(client.post("eco/vision",data={"model":"local-test"},
                                                  files={"file":("noise.png",media,"image/png")}))
                # 在传输开始后触发第二个连接的 WSS 对话。
                async with asyncio.timeout(5):
                    while link.count[0]-transferred<16384:
                        await asyncio.sleep(.005)
                assert not upload.done()
                sent=clock()
                await ws.send(json.dumps(dict(type="chat",protocol="1.0",model=model,text="fixture",authorized_models=[model])))
                parts=[]
                async with asyncio.timeout(10):
                    while True:
                        event=json.loads(await ws.recv())
                        if event["type"]=="delta":
                            if not parts:
                                first=clock()
                                assert not upload.done()
                            parts.append(event["text"])
                        if event["type"]=="done":
                            assert event["text"]=="".join(parts)=="cloud-stream" and event["model"]==model
                            break
                        assert event["type"]!="error",event.get("code")
                done=clock()
                response=(await upload).raise_for_status().json()
                finish=clock()
                assert response["width"]==400 and response["mode"]=="test"
                uplink=link.count[0]-transferred
                ws.transport.abort()
                drop=clock()
            async with dial() as second:
                await ready(second)
                recovered=clock()
                await second.send(json.dumps(dict(type="chat",protocol="1.0",model="local-test",text="after-drop")))
                async with asyncio.timeout(8):
                    while True:
                        reply=json.loads(await second.recv())
                        if reply["type"]=="done":
                            assert reply["mode"]=="test"
                            break
                        assert reply["type"]!="error"
            (await client.post("auth/logout")).raise_for_status()
            assert requests==[model]
            return dict(host=name,adapter_fixture=model,negative_checks=rejected,upload_bytes=len(media),
                        encrypted_up_bytes=uplink,upload_ms=round((finish-start)*1000,2),
                        payload_mbps=round(len(media)*8/(finish-start)/1e6,3),
                        first_text_ms=round((first-sent)*1000,2),chat_ms=round((done-sent)*1000,2),
                        deltas=len(parts),timeouts=0,forced_disconnects=1,reconnected=True,
                        reconnect_ms=round((recovered-drop)*1000,2))


async def main():
    for name,model in [("localhost","openai"),("127.0.0.1","deepseek")]:
        result=await roundtrip(name,model)
        print(json.dumps(result),flush=True)


if __name__=="__main__":
    asyncio.run(main())

"""独立宿主 Caddy 模板，动态端口和一次性私有 CA。仅绑定 IPv4 环回。"""
import asyncio
import os
from pathlib import Path
import secrets
import socket
import subprocess
import tempfile

import httpx
import uvicorn
from backend.auth import create_user
from backend.common import Config
from backend.main import create_app
from scripts.terminal_check import Client,stream
from tests.native_lab import cert
import ssl
from unittest.mock import patch


async def probe(host,root):
    cert(root,host)
    password=secrets.token_urlsafe(24)
    cfg=Config(data_dir=root/"state",storage_mode="local",database_url=None,queue_enabled=False)
    app=create_app(cfg)
    proxy_config=Path("deploy/proxy/Caddyfile.protected").resolve()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        sock.listen(8)
        server=uvicorn.Server(uvicorn.Config(app,ws="websockets-sansio",log_level="error",access_log=False))
        task=asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(8):
                while not server.started:
                    if task.done(): await task
                    await asyncio.sleep(.02)
            create_user(cfg,"tester",password,"member")
            with socket.socket() as spare:
                spare.bind(("127.0.0.1",0))
                port=spare.getsockname()[1]
            env=dict(os.environ,HOME=str(root),XDG_DATA_HOME=str(root),XDG_CONFIG_HOME=str(root),
                     ECO_PORT=str(sock.getsockname()[1]),ECO_TLS_HOST=host,ECO_TLS_PORT=str(port),
                     ECO_TLS_BIND="127.0.0.1",ECO_TLS_CHAIN=str(root/"server.crt"),ECO_TLS_KEY=str(root/"server.key"))
            proc=await asyncio.create_subprocess_exec("caddy","run","--config",str(proxy_config),"--adapter","caddyfile",
                       cwd=root,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            try:
                async with asyncio.timeout(8):
                    while True:
                        if proc.returncode is not None: raise RuntimeError("Caddy 启动失败")
                        try:
                            _,w=await asyncio.open_connection("127.0.0.1",port)
                            w.close()
                            break
                        except OSError: await asyncio.sleep(.05)
                def run():
                    tls=ssl.create_default_context(cafile=root/"ca.crt")
                    with Client(f"https://{host}:{port}",transport=httpx.HTTPTransport(verify=tls,trust_env=False)) as api:
                        user=api.login("tester",password)
                        try: stream(api,user)
                        finally: api.logout()
                    print("PASS Caddy",host,"HTTPS login + authorized WSS + logout")
                with patch.dict(os.environ,SSL_CERT_FILE=str(root/"ca.crt")):
                    await asyncio.to_thread(run)
            finally:
                if proc.returncode is None: proc.terminate()
                await proc.wait()
        finally:
            server.should_exit=True
            await asyncio.wait_for(task,8)


async def main():
    for host in ("localhost","127.0.0.1"):
        with tempfile.TemporaryDirectory() as folder:
            await probe(host,Path(folder))


if __name__=="__main__":
    asyncio.run(main())

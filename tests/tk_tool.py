"""仅临时网关的 Tk 待办确认回归。"""
import asyncio
import os
from pathlib import Path
import subprocess
import sys
from tests.native_lab import environment
from scripts.terminal_check import Client
import httpx


async def main():
    async with environment("127.0.0.1",False) as (root,url,tls,password,calls,_):
        def run():
            with Client(url,transport=httpx.HTTPTransport(verify=tls,trust_env=False)) as api:
                api.login("tester",password)
                try:
                    api.create_task("personal",confirmed=True,key="tk1")
                    api.save_memory(content="client interop",confirmed=True,key="tk2")
                    subprocess.run([sys.executable,"-B","tests/native/tk_probe.py",url,"--tool-fixture"],
                                   env=dict(os.environ,HOME=str(root),LOCALAPPDATA=str(root)),
                                   input=password+"\n",text=True,timeout=40,check=True)
                    assert sorted(x["data"]["title"] for x in api.tasks()["items"])==["personal","review"]
                    assert calls==["openai","openai"]
                    print("PASS two synthetic proposals, one persisted record")
                finally:
                    api.logout()
        await asyncio.to_thread(run)


if __name__=="__main__":
    asyncio.run(main())

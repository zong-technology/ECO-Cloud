"""Temporary CA, real loopback HTTPS and outgoing WSS. No production credentials."""
import asyncio
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
from unittest.mock import patch

import httpx
import uvicorn

from home_node.client import NodeClient
from home_node.direct import direct_app
from home_node.store import Store
from tests.native_lab import environment


class DropOnce(NodeClient):
    dropped = False

    async def reply(self, ws, owner, frame):
        if not self.dropped and frame["payload"].get("action")=="chunk":
            self.dropped=True
            self.store.execute(owner,"vault","transfer",frame["payload"])
            await ws.close()
            return
        await super().reply(ws,owner,frame)


async def test(actions):
    lab=Path(os.environ["NATIVE"])
    async with environment("127.0.0.1",False,"remote") as (tmp,url,ctx,password,requests,link):
        env={k:v for k,v in os.environ.items() if "PROXY" not in k.upper()}
        env.update(HOME=str(tmp),XDG_CONFIG_HOME=str(tmp/".config"),XDG_DATA_HOME=str(tmp/".local/share"))
        subprocess.run(["mono",str(Path(env["MONO_PATH"])/"cert-sync.exe"),"--user",str(tmp/"ca.crt")],
                       capture_output=True,env=env,check=True)
        async with httpx.AsyncClient(base_url=url,verify=ctx,trust_env=False) as cloud:
            auth=await cloud.post("/api/v1/auth",json=dict(username="tester",password=password))
            cloud.headers["Authorization"]="Bearer "+auth.json()["access_token"]
            node_token=(await cloud.post("/api/v1/devices",json=dict(kind="node",name="isolated"))).json()["token"]
            directory=tmp/"nas"
            directory.mkdir()
            node=DropOnce(Store(directory),"wss"+url[5:]+"/ws/v1/home-node",node_token,directory,tmp/"ca.crt")
            node.dropped="backup" not in actions
            sock=socket.socket()
            sock.bind(("127.0.0.1",0))
            address="https://127.0.0.1:"+str(sock.getsockname()[1])
            server=uvicorn.Server(uvicorn.Config(direct_app(node.store.vault),access_log=False,log_level="error",
                ssl_keyfile=str(tmp/"server.key"),ssl_certfile=str(tmp/"server.crt")))
            direct=asyncio.create_task(server.serve(sockets=[sock]))
            run=asyncio.create_task(node.run())
            try:
                await asyncio.wait_for(node.ready.wait(),10)
                for action in actions:
                    if action=="damage":
                        # Simulate independent NAS loss only inside this disposable fixture.
                        with sqlite3.connect(next((directory/"deskbox-vault").glob("*.sqlite3"))) as db:
                            db.execute("DELETE FROM versions WHERE label='beta'")
                            db.execute("UPDATE blocks SET content=zeroblob(length(content)) WHERE offset=0")
                            db.execute("UPDATE blocks SET content=? WHERE offset=0 AND upload IN (SELECT upload FROM versions)",
                                       (b"!"*262144,))
                    with patch.dict(os.environ,ECO_VAULT_DIRECT_URL="" if action=="backup" else address):
                        proc=await asyncio.create_subprocess_exec("mono",str(lab/"VaultProbe.exe"),url,str(tmp),action,
                            env=env,stdin=asyncio.subprocess.PIPE)
                        await asyncio.wait_for(proc.communicate((password+"\n").encode()),100)
                        assert proc.returncode==(73 if action=="crash" else 0)
                assert node.dropped and not requests
                states=(await cloud.get("/api/v1/deskbox/vault/jobs")).json()["items"]
                assert states and states[0]["state"]==("failed" if actions[-1]=="damage" else "complete")
                if "backup" in actions:
                    assert any(i["state"]=="stopped" for i in states)
                    print("PASS lost ACK after durable chunk, outbound WSS reconnect, Cloud task state")
            finally:
                run.cancel()
                server.should_exit=True
                await asyncio.gather(run,direct,return_exceptions=True)
                sock.close()


if __name__=="__main__":
    import sys
    cases = [sys.argv[1:]] if sys.argv[1:] else [["backup","direct"], ["crash","restart"], ["restore","damage"]]
    for actions in cases:
        asyncio.run(test(actions))

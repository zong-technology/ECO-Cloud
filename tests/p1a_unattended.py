"""Unattended only. Isolated Mono processes, synthetic data, loopback TLS and WSS."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import httpx

from home_node.client import NodeClient
from home_node.store import Store
from tests.native_lab import environment

API="/api/v1/deskbox/vault/"


class SlowNode(NodeClient):
    async def reply(self,ws,owner,frame):
        if frame["payload"].get("action")=="chunk":
            await asyncio.sleep(.32)
        await super().reply(ws,owner,frame)


async def permissions(cloud):
    worker="3"*32
    grant=await cloud.post(API+"workers",json=dict(worker=worker,roots=["2"*32]))
    assert grant.status_code==200,grant.status_code
    headers={"Authorization":"Bearer "+grant.json()["token"]}
    assert (await cloud.get(API+"jobs",headers=headers)).status_code==401
    assert (await cloud.post(API+"session",json=dict(scope="restore"),headers=headers)).status_code==403
    assert (await cloud.post(API+"workers",json=dict(worker=worker,roots=["2"*32]),headers=headers)).status_code==401
    result=await cloud.post(API+"session",json=dict(scope="backup"),headers=headers)
    assert result.status_code==200,result.status_code
    ticket=result.json()["ticket"]
    for action in ["begin","list","read"]:
        r=await cloud.post(API+"transfer",json=dict(action=action,ticket=ticket,root="1"*32),headers=headers)
        assert r.status_code==403,(action,r.status_code)
    assert (await cloud.delete(API+"workers/"+worker)).status_code==200
    assert (await cloud.post(API+"session",json=dict(scope="backup"),headers=headers)).status_code==401
    print("PASS restricted grant denies restore, jobs read, re-grant, wrong root, list/read and revoked token")


async def test():
    lab=Path(os.environ["NATIVE"])
    async with environment("127.0.0.1",False,"remote") as (tmp,url,ctx,password,requests,link):
        env={k:v for k,v in os.environ.items() if "PROXY" not in k.upper()}
        env.update(HOME=str(tmp),XDG_CONFIG_HOME=str(tmp/".config"),XDG_DATA_HOME=str(tmp/".local/share"),
                   LOCALAPPDATA=str(tmp/".local/share"),ECO_VAULT_DIRECT_URL="")
        subprocess.run(["mono",str(Path(env["MONO_PATH"])/"cert-sync.exe"),"--user",str(tmp/"ca.crt")],
                       capture_output=True,env=env,check=True)
        async def spawn(*args):
            return await asyncio.create_subprocess_exec("mono",str(lab/args[0]),*args[1:],env=env,
                stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE)
        async def connected(r,w):
            reader,writer=await asyncio.open_connection("127.0.0.1",link.port)
            async def pump(src,dst):
                try:
                    while data:=await src.read(65536):
                        dst.write(data)
                        await dst.drain()
                except OSError:
                    pass
                finally:
                    dst.close()
            await asyncio.gather(pump(r,writer),pump(reader,w))
        proxy=await asyncio.start_server(connected,"127.0.0.1",0)
        port=proxy.sockets[0].getsockname()[1]
        address="https://127.0.0.1:"+str(port)
        async with httpx.AsyncClient(base_url=url,verify=ctx,trust_env=False) as cloud:
            auth=await cloud.post("/api/v1/auth",json=dict(username="tester",password=password))
            cloud.headers["Authorization"]="Bearer "+auth.json()["access_token"]
            token=(await cloud.post("/api/v1/devices",json=dict(kind="node",name="isolated"))).json()["token"]
            directory=tmp/"nas"
            directory.mkdir()
            def node():
                return SlowNode(Store(directory),"wss"+url[5:]+"/ws/v1/home-node",token,directory,tmp/"ca.crt")
            nas=node()
            run=asyncio.create_task(nas.run())
            try:
                await asyncio.wait_for(nas.ready.wait(),10)
                await permissions(cloud)
                root=tmp/"synthetic"
                root.mkdir()
                src=root/"private-test-file"
                src.write_bytes(b"x"*(262144*12+37))
                ui=await spawn("Unattended.exe","ui",address,str(root))
                ui.stdin.write((password+"\n").encode())
                key=(await asyncio.wait_for(ui.stdout.readline(),20)).decode().strip()
                assert len(key)==64,ui.returncode
                folder=Path(env["XDG_DATA_HOME"])/"DeskBox-P1A"/"Vault"/key
                def state():
                    return json.loads((folder/"worker.json").read_text())
                def log():
                    return (folder/"worker.log").read_text()
                async def worker():
                    return await spawn("DeskBox.exe","--vault-worker",key)
                async def send(action):
                    proc=await spawn("Unattended.exe","command",key,action)
                    assert await proc.wait()==0
                async def tick(code=0):
                    proc=await worker()
                    actual=await asyncio.wait_for(proc.wait(),45)
                    assert actual==code,(actual,state()["State"],log()[-260:])
                async def until(condition):
                    async with asyncio.timeout(15):
                        while not condition():
                            await asyncio.sleep(.06)
                proc=await worker()
                await until(lambda:state()["Bytes"]>0 or proc.returncode is not None)
                assert proc.returncode is None,log()
                job=state()["Job"]
                await tick(4)
                ui.stdin.write(b"close\n")
                assert await asyncio.wait_for(ui.wait(),10)==0
                before=state()["Bytes"]
                await until(lambda:state()["Bytes"]>before)
                print("PASS WinForms closed and cloud user logged out, independent scheduled worker advances, concurrent worker denied")
                await send("pause")
                assert await proc.wait()==0 and state()["Paused"]
                await tick()
                assert state()["Paused"] and state()["Job"]==job
                await send("resume")
                proc=await worker()
                await until(lambda:state()["State"]=="后台备份中" and state()["Bytes"]>=262144)
                proc.kill()
                await proc.wait()
                assert state()["Job"]==job
                dbfile=next((directory/"deskbox-vault").glob("*.sqlite3"))
                def query(sql):
                    with sqlite3.connect(dbfile) as db:
                        return db.execute(sql).fetchone()[0]
                offset=query("SELECT offset FROM drafts")
                await tick()
                assert state()["State"]=="已完成" and state()["Bytes"]<=src.stat().st_size-offset and offset>0
                assert query("SELECT sha FROM versions")==hashlib.sha256(src.read_bytes()).hexdigest()
                print("PASS durable pause, resume, kill/relaunch, offset",offset,"sent",state()["Bytes"],"size",src.stat().st_size,"SHA256 match")
                await tick()
                assert query("SELECT count(*) FROM versions")==1
                src.write_bytes(b"second")
                await send("start")
                proxy.close()
                await proxy.wait_closed()
                await tick(1)
                assert state()["Alert"] and state()["Attempts"]==1 and state()["RetryUtc"]>0
                await tick()
                assert state()["Attempts"]==1
                proxy=await asyncio.start_server(connected,"127.0.0.1",port)
                # Advance only the persisted backoff deadline, not system time.
                data=state()
                data["RetryUtc"]=0
                (folder/"worker.json").write_text(json.dumps(data))
                await tick()
                assert not state()["Alert"] and query("SELECT count(*) FROM versions")==2
                print("PASS HTTPS endpoint down, failure alert, durable retry suppression, simulated backoff expiry and recovery")
                run.cancel()
                await asyncio.gather(run,return_exceptions=True)
                src.write_bytes(b"third")
                await send("start")
                await tick(1)
                assert state()["Alert"] and "失败" in log()
                nas=node()
                run=asyncio.create_task(nas.run())
                await asyncio.wait_for(nas.ready.wait(),10)
                await send("resume")
                await tick()
                assert not state()["Alert"] and query("SELECT count(*) FROM versions")==3
                print("PASS outbound node offline, manual continue after WSS reconnect; three immutable versions")
                src.write_bytes(b"q"*1048576)
                await send("start")
                proc=await worker()
                await until(lambda:bool(state()["Job"]))
                await send("stop")
                await proc.wait()
                await tick()
                assert not state()["Job"] and state()["State"]=="已停止"
                # Commit a competing immutable version while a background draft is live.
                await send("start")
                proc=await worker()
                await until(lambda:query("SELECT count(*) FROM drafts WHERE size=1048576")>0)
                grant=(await cloud.post(API+"session",json={"scope":"backup"})).json()
                async def transfer(action,**body):
                    response=await cloud.post(API+"transfer",json=dict(action=action,ticket=grant["ticket"],**body))
                    assert response.status_code==200
                    return response.json()
                zero=hashlib.sha256(b"").hexdigest()
                other=await transfer("begin",root="a"*32,label=root.name,path=src.name,size=0,
                                     sha=zero,modified="2026-02-01T00:00:00+00:00")
                await transfer("finish",upload=other["upload"])
                assert await proc.wait()==2 and state()["Blocked"]
                await tick()
                assert query("SELECT sha FROM versions ORDER BY revision DESC LIMIT 1")==zero
                assert src.read_bytes()==b"q"*1048576 and query("SELECT count(*) FROM versions")==4
                print("PASS concurrent NAS commit, background conflict blocks retry, both sides preserved")
                assert all(b"vb." not in f.read_bytes() and password.encode() not in f.read_bytes()
                           for f in folder.iterdir() if f.is_file())
                assert src.name not in log() and str(root) not in log()
                proc=await spawn("Unattended.exe","revoke",address,str(root))
                await proc.communicate((password+"\n").encode())
                assert proc.returncode==0 and not (folder/"worker.dpapi").exists()
                assert not (await cloud.get(API+"workers")).json()["items"] and not requests
                print("PASS stop survives restart, log redaction, encrypted grant removed and revoked, no provider calls")
            finally:
                proxy.close()
                run.cancel()
                await asyncio.gather(run,return_exceptions=True)


if __name__=="__main__":
    asyncio.run(asyncio.wait_for(test(),180))

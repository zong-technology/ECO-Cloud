"""Linux 上运行实际客户端网络代码。使用 native_lab 的合成身份与独立信任根。"""
import asyncio
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

from tests.native_lab import environment

lab=Path(os.environ["NATIVE"])
sys.path.insert(0,str(lab/"build/ECO"))
from eco.cloud_window import login


async def verify(host):
    async with environment(host,shaped=False) as (root,url,ctx,password,requests,link):
        def run():
            env={k:v for k,v in os.environ.items() if "PROXY" not in k.upper()}
            env.update(HOME=str(root),XDG_CONFIG_HOME=str(root/".config"),
                       XDG_DATA_HOME=str(root/".local/share"),CURL_CA_BUNDLE=str(root/"ca.crt"))
            print("host",host,flush=True)
            subprocess.run(["mono",str(Path(env["MONO_PATH"])/"cert-sync.exe"),"--user",str(root/"ca.crt")],
                           capture_output=True,env=env,check=True)
            client,registry=login(url,"tester",password)
            try:
                assert registry["models"]
                client.create_task("personal",confirmed=True,key=uuid4().hex)
                client.save_memory(content="client interop",confirmed=True,key=uuid4().hex)
                parts=list(client.stream_chat("fixture",model="openai",authorized_models=["openai"]))
                assert parts[-1]["text"]=="cloud-stream" and parts[-1]["mode"]=="external"
                print("PASS Python ECO TLS login + WSS + task + memory",flush=True)
                codes=[]
                for cmd in ([sys.executable,"-B","tests/native/tk_probe.py",url],["mono",str(lab/"WinProbe.exe"),url],["bwrap","--ro-bind","/","/","--dev","/dev","--ro-bind",str(lab),str(lab),"--ro-bind",str(root/"ca.crt"),"/etc/ssl/certs/ca-certificates.crt","stdbuf","-o0",str(lab/"SwiftProbe"),url]):
                    if cmd[0]=="bwrap":
                        link.drop_once=True
                    proc=subprocess.run(cmd,input=password+"\n",capture_output=True,text=True,env=env,timeout=60)
                    if cmd[0]=="bwrap" and proc.returncode==0:
                        assert not link.drop_once
                        print("PASS Swift pre-ready WSS drop + reconnect",flush=True)
                    codes.append(proc.returncode)
                    for line in (proc.stdout+proc.stderr).splitlines():
                        if line.startswith(("PASS","FAIL")): print(line[:145],flush=True)
                    print("exit",Path(cmd[0]).name,proc.returncode,flush=True)
                projects=client.engineering_projects()["items"]
                works=client.engineering_records(projects[0]["id"],"tasks")["items"] if projects else []
                complete=any(r["data"]["title"]=="swift-task" and r["data"]["status"]=="done" for r in works)
                print("cross-read completed work",complete,"personal",client.tasks()["items"][0]["data"]["completed"],flush=True)
                print("provider_fixture_calls",requests,flush=True)
                assert complete and client.tasks()["items"][0]["data"]["completed"]
                assert requests==["openai","openai","deepseek"] and not any(codes)
            finally:
                client.logout()
                client.close()
        await asyncio.to_thread(run)


async def main():
    for name in ("localhost","127.0.0.1"):
        await verify(name)


if __name__=="__main__":
    asyncio.run(main())

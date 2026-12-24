"""Local-only integration, with the assembled ECO and the actual WinForms client transport."""
import asyncio
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from tests.native_lab import environment

root = Path(os.environ["NATIVE"])
sys.path.insert(0,str(root/"build/ECO"))
from eco.cloud_window import login, APIError


async def main():
    async with environment("127.0.0.1",shaped=False) as (tmp,url,ctx,password,requests,link):
        def run():
            env={k:v for k,v in os.environ.items() if "PROXY" not in k.upper()}
            env.update(HOME=str(tmp),XDG_CONFIG_HOME=str(tmp/".config"),XDG_DATA_HOME=str(tmp/".local/share"))
            subprocess.run(["mono",str(Path(env["MONO_PATH"])/"cert-sync.exe"),"--user",str(tmp/"ca.crt")],
                           capture_output=True,env=env,check=True)
            c,_=login(url,"tester",password)
            try:
                assert c.projects()["total"]==0
                link.drop_once=True
                subprocess.run(["mono",str(root/"P1A.exe"),url,str(tmp)],input=password+"\n",text=True,env=env,check=True,timeout=65)
                assert not link.drop_once
                project=c.projects()["items"][0]["id"]
                for kind in ["files","tasks"]:
                    assert c.request("GET",f"/api/v1/eco/deskbox/projects/{project}/{kind}")["total"]==1
                c.request("PUT",f"/api/v1/deskbox/bridge/grants/{project}",data={"expected_revision":1,"scopes":[]},key=uuid4().hex)
                assert c.projects()["total"]==0
                try:
                    c.request("GET",f"/api/v1/eco/deskbox/projects/{project}/files")
                    raise AssertionError
                except APIError as ex:
                    assert ex.status==403
                c.save_memory(content="synthetic",confirmed=True,key=uuid4().hex)
                assert c.memories()["items"][0]["data"]["content"]=="synthetic"
                link.drop_once=True
                result=list(c.stream_chat("synthetic"))
                assert result[-1]["type"]=="done" and not link.drop_once and not requests
                print("PASS ECO grants visibility + revoke denial, memory, WSS before-ready disconnect & recovery, external calls 0")
            finally:
                c.logout()
                c.close()
        await asyncio.to_thread(run)


if __name__=="__main__":
    asyncio.run(main())

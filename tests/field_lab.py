"""用真实本机 TLS 和隔离身份运行现场工具。无模型外发，不接触现有节点。"""
import asyncio
from contextlib import suppress
import json

import httpx
from firmware.simulator.__main__ import run as simulate
from home_node.client import NodeClient
from home_node.store import Store
from scripts.terminal_check import Blocked, Client, capability, stream, watch_node
from tests.after_migration import light_device
from tests.native_lab import environment


async def devices():
    async with environment("127.0.0.1",False) as (_,url,tls,secret,calls,_):
        def run():
            with Client(url,transport=httpx.HTTPTransport(verify=tls,trust_env=False)) as api:
                user=api.login("tester",secret)
                try:
                    stream(api,user)
                    try:
                        stream(api,user,"deepseek",lambda message:"no")
                    except Blocked:
                        assert not calls
                        print("PASS 拒绝计费时无请求")
                    else:
                        raise AssertionError()
                    stream(api,user,"deepseek",lambda message:"deepseek")
                    assert calls==["deepseek"]
                    for kind in ("vision","tool"):
                        capability(api,user,"openai",kind,lambda message:"openai")
                    assert not api.tasks()["items"]
                    ws=url.replace("https:","wss:")
                    for profile in ("standard","esp8266"):
                        pair=api.request("POST","/api/v1/devices/pair",data={
                            "name":"lab","kind":"device","profile":profile})
                        row=api.request("POST","/api/v1/devices/pair/approve",data={"code":pair["code"]})
                        assert pair["id"]==row["id"]
                        try:
                            if profile=="standard":
                                result=asyncio.run(simulate(ws,pair["token"]))
                                assert result["turns"]==2 and result["audio_bytes_received"]>0
                                print("PASS S3 WSS 模拟",json.dumps(result))
                            else:
                                light_device(api,ws,pair)
                        finally:
                            assert api.request("DELETE","/api/v1/devices/"+pair["id"])["revoked"]
                    assert calls==["deepseek","openai","openai"]
                finally:
                    api.logout()
        await asyncio.to_thread(run)


async def home():
    async with environment("localhost",False,mode="remote") as (root,url,tls,secret,calls,_):
        api=Client(url,transport=httpx.HTTPTransport(verify=tls,trust_env=False))
        await asyncio.to_thread(api.login,"tester",secret)
        async def provision(kind):
            return await asyncio.to_thread(api.request,"POST","/api/v1/devices",
                                           data={"name":"lab","kind":kind})
        cred=await provision("node")
        store=Store(root/"isolated")
        node=NodeClient(store,url.replace("https:","wss:")+"/ws/v1/home-node",cred["token"],
                        root/"isolated",root/"ca.crt")
        async def start():
            node.ready.clear()
            t=asyncio.create_task(node.session())
            await asyncio.wait_for(node.ready.wait(),10)
            return t
        async def stop(t):
            t.cancel()
            with suppress(asyncio.CancelledError):
                await t
        t=await start()
        try:
            key="field-one"
            async def write():
                return (await asyncio.to_thread(api.save_memory,content="lab",confirmed=True,key=key))["item"]
            old=await write()
            observer=asyncio.create_task(asyncio.to_thread(watch_node,api,15))
            await asyncio.sleep(.6)
            await stop(t)
            await asyncio.sleep(2.8)
            t=await start()
            await observer
            assert old["id"]==(await write())["id"] and not calls
            print("PASS DNS WSS Home Node 同一身份重连与记忆去重")
        finally:
            await stop(t)
            await asyncio.to_thread(api.logout)
            api.close()


async def main():
    await devices()
    await home()


if __name__=="__main__":
    asyncio.run(main())

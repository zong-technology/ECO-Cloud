"""现场验收 HTTPS、WSS、模型流、设备和出站家庭节点。仅输出状态与耗时。"""
import argparse
import getpass
import os
from pathlib import Path
import ssl
import sys
import time
from urllib.parse import urlsplit

import httpx

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/("sdk" if (root/"sdk").is_dir() else "packages")/"sdk-python"))
from eco_cloud import APIError, Client


class Blocked(Exception):
    pass


def stream(api,user,model=None,confirm=input):
    selected=model or "local-test"
    catalog=api.request("GET","/api/v1/models")
    if model:
        usage=catalog["usage"]
        if user["role"]!="admin" or min(usage["daily_limit_micro_usd"],usage["monthly_limit_micro_usd"])<=0:
            raise Blocked("需要管理员及正数日、月预算")
        if not any(p["id"]==model and p["enabled"] and p["mode"]=="external" and
                   {"text","streaming"}<=set(p["capabilities"]) for p in catalog["models"]):
            raise Blocked("请核对外部模型编号和流式文字能力")
        if confirm("会外发 ping 并可能计费。输入已获授权的模型编号确认：")!=model:
            raise Blocked("取消外发")
    start=time.monotonic()
    first=None
    pieces=[]
    for frame in api.stream_chat("ping",model=selected,authorized_models=[model] if model else [],timeout=90):
        if frame["type"]=="delta" and frame["text"]:
            first=first or time.monotonic()
            pieces.append(frame["text"])
        if frame["type"]=="done":
            if (frame["model"]!=selected or frame["mode"]!=("external" if model else "test")
                    or not first or not frame["text"].strip() or "".join(pieces)!=frame["text"]):
                raise ValueError("流式回执不一致")
            print("PASS WSS",frame["mode"],"分片",len(pieces),"首段 ms",round((first-start)*1000,1),
                  "总 ms",round((time.monotonic()-start)*1000,1))
            return
    raise ValueError("流式回执缺失")


def capability(api,user,model,kind,confirm=input):
    """用程序生成的色块或固定工具提示检查外部适配器，无文件访问和任务写入。"""
    catalog=api.request("GET","/api/v1/models")
    usage=catalog["usage"]
    if user["role"]!="admin" or min(usage["daily_limit_micro_usd"],usage["monthly_limit_micro_usd"])<=0:
        raise Blocked("需要管理员及正数日、月预算")
    caps={"vision"} if kind=="vision" else {"text","function_calling"}
    if not any(m["id"]==model and m["mode"]=="external" and m["enabled"]
               and caps<=set(m["capabilities"]) for m in catalog["models"]):
        raise Blocked("请检查服务端的能力登记")
    sample="生成的蓝色图案" if kind=="vision" else "固定待办提议请求"
    if confirm("会外发"+sample+"并可能计费。输入模型编号确认：")!=model:
        raise Blocked("取消外发")
    if kind=="vision":
        import struct
        import zlib
        def chunk(label,data):
            return struct.pack(">I",len(data))+label+data+struct.pack(">I",zlib.crc32(label+data))
        png=(b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",128,128,8,2,0,0,0))
             +chunk(b"IDAT",zlib.compress((bytes([0])+bytes([0,0,255])*128)*128))+chunk(b"IEND",b""))
        result=api.inspect_png(png,model=model,approved=True)
        if result["width"]!=128 or result["height"]!=128 or not result["text"].strip():
            raise ValueError("视觉回执缺失")
        if "蓝" not in result["text"] and "blue" not in result["text"].lower():
            raise ValueError("未识别预期颜色")
    else:
        result=api.request("POST","/api/v1/eco/chat",data={"text":"请调用 suggest_task 提议一条名为 review 的生活待办。",
                           "model":model,"authorized_models":[model],"propose_task":True})
        if (result.get("task_proposal") or {}).get("title")!="review":
            raise ValueError("模型未提供指定待办提议")
    if result["model"]!=model or result["mode"]!="external":
        raise ValueError("错误模型")
    print("PASS",kind,"指定模型返回预期结果，未申请保存")


def watch_node(api,seconds):
    def status():
        return api.request("GET","/api/v1/home-node/status")
    old=status()
    if old["mode"]!="remote" or not old["online"] or not old["node_id"]:
        raise Blocked("需使用已配对且在线的远程节点账号")
    print("PASS 远程节点在线，待同步",old["pending"],"冲突",old["conflicts"],flush=True)
    if not seconds:
        return
    print("请在隔离节点手动断开并恢复连接。工具不会改变网络或处理冲突。",flush=True)
    start=time.monotonic()
    lost=None
    while time.monotonic()-start<seconds:
        time.sleep(2)
        node=status()
        if not node["online"]:
            if lost is None:
                lost=time.monotonic()
                print("已观察到离线，请恢复连接",flush=True)
        elif node["node_id"]!=old["node_id"]:
            raise ValueError("绑定节点变化")
        elif lost and node["pending"]==0 and node["conflicts"]==0:
            print("PASS 原节点重新上线且队列为空，观测间隔秒",round(time.monotonic()-lost,2))
            return
    if lost is None:
        raise Blocked("未观察到离线")
    raise TimeoutError("节点未恢复或仍有待同步记录")


def device(api,device_id,profile,diagnose):
    def get():
        for row in api.request("GET","/api/v1/devices")["items"]:
            if (row["id"]==device_id and row["kind"]=="device" and
                    row["profile"]==profile and not row["revoked"]):
                return row
        raise Blocked("请核对当前账号、设备编号、配置与吊销状态")
    before=get()
    if diagnose:
        if profile!="esp8266":
            raise Blocked("仅轻量终端支持授权诊断")
        path="/api/v1/devices/"+device_id+"/telemetry"
        request=api.request("POST",path)["request_id"]
        for _ in range(44):
            time.sleep(2)
            report=api.request("GET",path)
            if request and report["acknowledged"]==request and report["sampled_at"]:
                print("PASS 同一诊断请求的状态回执")
                return
        raise TimeoutError("未收到诊断回执")
    print("请让终端主动重连并发送 hello，等待新的活动记录",flush=True)
    for _ in range(30):
        time.sleep(2)
        current=get()
        if current["last_seen"] and current["last_seen"]!=before["last_seen"]:
            print("PASS 新活动记录。此结果不能确认物理型号、音视频或重连。")
            return
    raise Blocked("没有观察到新活动记录")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("origin")
    p.add_argument("user")
    p.add_argument("--ca",type=Path,help="经核对的根 CA 文件，仅当前进程")
    options=p.add_mutually_exclusive_group()
    options.add_argument("--paid-model")
    options.add_argument("--paid-vision")
    options.add_argument("--paid-tool")
    options.add_argument("--node",action="store_true")
    options.add_argument("--node-reconnect",action="store_true")
    options.add_argument("--device-id")
    p.add_argument("--profile",choices=["esp8266","standard"],default="standard")
    p.add_argument("--request-diagnostics",action="store_true")
    a=p.parse_args()
    if not sys.stdin.isatty() or urlsplit(a.origin).scheme!="https":
        p.error("仅支持交互终端和 HTTPS 地址")
    if a.request_diagnostics and (not a.device_id or a.profile!="esp8266"):
        p.error("需指定 ESP8266 编号")
    if a.ca:
        os.environ["SSL_CERT_FILE"]=str(a.ca.resolve(strict=True))
    tls=ssl.create_default_context(cafile=a.ca)
    with Client(a.origin,timeout=130,transport=httpx.HTTPTransport(verify=tls,trust_env=False)) as api:
        user=api.login(a.user,getpass.getpass("密码（隐藏）："))
        try:
            print("PASS HTTPS 登录")
            stream(api,user,a.paid_model)
            if a.paid_vision or a.paid_tool:
                capability(api,user,a.paid_vision or a.paid_tool,"vision" if a.paid_vision else "tool")
            if a.node or a.node_reconnect:
                watch_node(api,180 if a.node_reconnect else 0)
            if a.device_id:
                device(api,a.device_id,a.profile,a.request_diagnostics)
        finally:
            api.logout()


if __name__=="__main__":
    try:
        main()
    except Blocked as e:
        print("BLOCKED",e)
        sys.exit(2)
    except APIError as e:
        print("FAIL",e.status,e.code)
        sys.exit(1)
    except Exception as e:
        print("FAIL",type(e).__name__,"请核对证书、网络、权限与回执")
        sys.exit(1)

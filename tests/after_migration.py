"""复验隔离恢复目标。仅限含指定合成任务和工程的本机测试实例。
从发布目录加载两种 SDK 和设备模拟器，临时配对两台模拟终端后吊销。
"""
import argparse
import asyncio
import json
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlsplit

from websockets.sync.client import connect


def ensure(condition, message):
    if not condition:
        raise RuntimeError(message)


def light_device(client, ws, pair):
    endpoint = f"/api/v1/devices/{pair['id']}/telemetry"
    request = client.request("POST", endpoint)["request_id"]
    for attempt in range(2):
        with connect(ws + "/ws/v1/device", additional_headers={
            "Authorization": "Bearer " + pair["token"]
        }, proxy=None, open_timeout=10) as stream:
            def send(**message):
                stream.send(json.dumps(message))

            def receive():
                return json.loads(stream.recv(timeout=10))

            ensure(receive()["type"] == "ready", "设备未就绪")
            send(type="hello", protocol="1.0", firmware="esp8266-rc2")
            ensure(receive()["capabilities"] == ["telemetry"], "轻量设备权限不符")
            command = receive()
            ensure(command["action"] == "report_status" and command["id"] == request, "重连请求不一致")
            if not attempt:
                continue
            for kind in ("start", "capture"):
                send(type=kind)
                ensure(receive()["code"] == "DEVICE_SCOPE", "媒体授权错误")
            for _ in range(2):
                send(type="status", request_id=request, uptime=500, free_heap=24000, rssi=-50)
                ensure(receive()["id"] == request, "确认编号不一致")
    ensure(client.request("GET", endpoint)["acknowledged"] == request, "未持久化确认")
    print("PASS ESP8266 模拟设备重连、命令重发、重复确认和音视频拒绝")


def run(args):
    url = urlsplit(args.origin)
    ensure(args.origin == f"http://127.0.0.1:{url.port}", "仅允许明确指定测试环回端口")
    release = args.release.resolve()
    sys.dont_write_bytecode = True
    sys.path[:0] = [str(release / "sdk/sdk-python"), str(release / "source/ECO-Cloud")]
    from eco_cloud import Client
    from firmware.simulator.__main__ import run as simulate

    instance = args.instance.resolve()
    state = json.loads((instance / "instance.json").read_text())
    manifest = json.loads((release / "manifests/release.json").read_text())
    ensure(state.get("imported") and state["commit"] == manifest["source_commit"], "需要匹配的受管导入目标")
    config = (instance / "config.env").read_text().splitlines()
    ensure("ECO_BIND=127.0.0.1" in config and f"ECO_PORT={url.port}" in config, "端口与实例不符")
    task_id = args.task_id_file.read_text().strip()
    project_id, file_id = json.loads(args.project_file.read_text())
    pwd = (instance / "secrets/bootstrap").read_text().strip()
    with Client(args.origin, timeout=20) as client:
        client.login("operator", pwd)
        try:
            ensure(any(row["id"] == task_id and row["data"]["title"] == "isolated-boot-check"
                       for row in client.tasks()["items"]), "未找到原合成任务")
            ensure(any(row["id"] == project_id and row["data"]["name"] == "synthetic-cloud-qa"
                       for row in client.engineering_projects()["items"]), "未找到原合成工程")
            ensure(any(row["id"] == file_id for row in client.engineering_records(project_id, "files")["items"]),
                   "附件索引不符")
            models = client.request("GET", "/api/v1/models")
            fixture = next(p for p in models["models"] if p["id"] == "local-test")
            ensure(fixture["mode"] == "test", "模拟器仅可访问协议测试模型")
            ensure(not any(p["enabled"] and p["mode"] == "external" for p in models["models"]),
                   "检测到真实模型，请另建纯测试实例")
            info = client.request("GET", "/api/v1/status")
            ensure(info["storage_mode"] == "local", "禁止在真实 NAS 上跑模拟任务")
            print("PASS Python SDK 读取原任务、项目和文件，服务端处于本机测试模式")
            for profile in ["standard", "esp8266"]:
                pair = client.request("POST", "/api/v1/devices/pair", data={
                    "name": "isolated-migration-" + profile, "kind": "device", "profile": profile})
                approved = client.request("POST", "/api/v1/devices/pair/approve", data={"code": pair["code"]})
                ensure(approved["id"] == pair["id"], "配对编号不符")
                try:
                    ws = f"ws://127.0.0.1:{url.port}"
                    if profile == "standard":
                        result = asyncio.run(simulate(ws, pair["token"]))
                        ensure(result["turns"] == 2 and result["audio_bytes_received"] > 0, "音频链路未完成")
                        print("PASS ESP32-S3 模拟", json.dumps(result))
                    else:
                        light_device(client, ws, pair)
                finally:
                    ensure(client.request("DELETE", "/api/v1/devices/" + pair["id"])["revoked"], "吊销失败")
            print("PASS 两个临时设备凭据均已吊销")
        finally:
            client.logout()

    node = """
import {readFileSync} from 'node:fs'
import assert from 'node:assert/strict'
const {ECOClient} = await import(process.argv[1])
const [base,password,task,project,file] = JSON.parse(readFileSync(0, 'utf8'))
const c = new ECOClient(base)
await c.login("operator", password)
try {
    assert.ok((await c.tasks()).items.some(x => x.id === task))
    assert.ok((await c.engineeringProjects()).items.some(x => x.id === project))
    assert.ok((await c.records(project, 'files')).items.some(x => x.id === file))
    await c.records(project, 'tasks')
    await c.records(project, 'events')
    let text = ''
    const result = await c.streamChat("protocol-check", v => { text += v })
    assert.ok(result && result === text)
    console.log("PASS TypeScript SDK 独立登录、原任务与项目、资料索引、工程查询和 WebSocket 测试流")
} finally {
    await c.request('POST','/api/v1/auth/logout',{data:{}})
}
"""
    result = subprocess.run(["node", "--input-type=module", "-e", node,
                             (release / "sdk/sdk-typescript/dist/index.js").as_uri()],
                            input=json.dumps([args.origin, pwd, task_id, project_id, file_id]), text=True,
                            capture_output=True, timeout=60)
    ensure(result.returncode == 0, "TypeScript SDK 跨会话验证失败，检查 Node 22+ 和归档 SDK")
    print(result.stdout.strip())


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--origin", required=True)
    for name in ("release", "instance", "task-id-file", "project-file"):
        p.add_argument("--" + name, type=Path, required=True)
    run(p.parse_args())

"""在两个全新目录运行本地 HTTPS + 出站 WSS，测量端到端时间并从冷备复原。"""

import argparse
import io
import ipaddress
import json
import os
import secrets
import socket
import sqlite3
import ssl
import statistics
import struct
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import psutil
from cryptography import x509
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from PIL import Image
from websockets.sync.client import connect

from backend.auth import create_user
from backend.common import Config, ROOT, VERSION, init_control
from scripts.backup_core import create_backup, restore_backup, verify_backup

clock = time.perf_counter


def tls(root):
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name(
        [x509.NameAttribute(x509.NameOID.COMMON_NAME, "ECO integration test")]
    )
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(hours=1))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
            ),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    (root / "tls.crt").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (root / "tls.key").write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return ssl.create_default_context(cafile=str(root / "tls.crt"))


@contextmanager
def process(command, **environment):
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("ECO_", "HOME_NODE_", "DATABASE_URL"))
    }
    proc = subprocess.Popen(
        [sys.executable, "-m", *command], env={**env, **environment}, cwd=ROOT
    )
    try:
        yield proc
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def available_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for(fn, timeout=12):
    started = clock()
    while clock() - started < timeout:
        try:
            if fn():
                return round((clock() - started) * 1000, 2)
        except httpx.ConnectError:
            pass
        time.sleep(0.03)
    raise TimeoutError("隔离服务未达到预期状态")


def measure(fn, n=20):
    times = []
    for _ in range(n):
        start = clock()
        fn()
        times.append((clock() - start) * 1000)
    return {
        "n": n,
        "median_ms": round(statistics.median(times), 3),
        "p95_ms": round(sorted(times)[int(0.95 * n) - 1], 3),
    }


@contextmanager
def gateway(root, ctx, cloud, login):
    port = available_port()
    addr = f"127.0.0.1:{port}"
    command = [
        "uvicorn",
        "backend.main:app",
        "--port",
        str(port),
        "--ssl-keyfile",
        str(root / "tls.key"),
        "--ssl-certfile",
        str(root / "tls.crt"),
        "--no-access-log",
        "--log-level",
        "error",
    ]
    with process(
        command,
        ECO_DATA_DIR=str(cloud),
        ECO_STORAGE_MODE="remote",
        ECO_QUEUE_ENABLED="true",
        ECO_QUEUE_KEY_FILE=str(root / "queue.key"),
    ) as server:
        with httpx.Client(
            base_url=f"https://{addr}/api/v1/", verify=ctx, timeout=10, trust_env=False
        ) as client:
            wait_for(lambda: client.get("health").is_success)
            session = client.post("auth", json=login).raise_for_status().json()
            client.headers.update(
                {"Authorization": "Bearer " + session["access_token"]}
            )
            yield client, f"wss://{addr}/ws/v1/", psutil.Process(server.pid)


@contextmanager
def node(root, ws, home, client):
    with process(
        ["home_node"],
        ECO_DATA_DIR=str(home),
        HOME_NODE_URL=ws + "home-node",
        HOME_NODE_TOKEN_FILE=str(root / "node.token"),
        HOME_NODE_CA_FILE=str(root / "tls.crt"),
    ) as child:
        delay = wait_for(
            lambda: client.get("home-node/status").raise_for_status().json()["online"]
        )
        yield psutil.Process(child.pid), delay


def receive(ws, predicate):
    for _ in range(100):
        raw = ws.recv(timeout=5)
        data = raw if isinstance(raw, bytes) else json.loads(raw)
        if isinstance(data, dict) and data.get("type") == "error":
            raise RuntimeError(data["code"])
        if predicate(data):
            return data
    raise AssertionError("未收到预期事件")


def media(client, ctx, ws, metrics):
    def socket_client(name):
        return connect(
            ws + name,
            ssl=ctx,
            additional_headers={"Authorization": client.headers["authorization"]},
            subprotocols=["eco.v1"],
            proxy=None,
            open_timeout=5,
        )

    with socket_client("events") as socket_ws:
        receive(socket_ws, lambda data: data.get("type") == "ready")

        def ping():
            socket_ws.send('{"type":"ping"}')
            receive(socket_ws, lambda data: data.get("type") == "pong")

        metrics["event_round_trip"] = measure(ping)
    with socket_client("chat") as text_ws:
        receive(text_ws, lambda data: data.get("type") == "ready")
        t = clock()
        text_ws.send('{"type":"chat","text":"合成测量","model":"local-test"}')
        result = receive(text_ws, lambda data: data.get("type") == "delta")
        metrics["fixture_first_delta_ms"] = round((clock() - t) * 1000, 3)
        assert result["mode"] == "test"
        receive(text_ws, lambda data: data.get("type") == "done")
    with socket_client("voice") as voice:
        receive(voice, lambda data: data.get("type") == "ready")
        voice.send('{"type":"start"}')
        receive(voice, lambda data: data.get("state") == "LISTENING")
        for i in range(10):
            voice.send(
                struct.pack("!I", i) + struct.pack("<320h", *([700, -700] * 160))
            )
        t = clock()
        voice.send('{"type":"stop"}')
        block = receive(voice, lambda data: isinstance(data, bytes))
        metrics["fixture_after_stop_audio_ms"] = round((clock() - t) * 1000, 3)
        assert len(block) > 4
        receive(
            voice, lambda data: isinstance(data, dict) and data.get("type") == "done"
        )
    buff = io.BytesIO()
    Image.new("RGB", (320, 240), (30, 120, 180)).save(buff, "JPEG")
    t = clock()
    result = client.post(
        "eco/vision", files={"file": ("fixture.jpg", buff.getvalue(), "image/jpeg")}
    ).raise_for_status()
    metrics["image_post_ms"] = round((clock() - t) * 1000, 3)
    assert result.json()["mode"] == "test"


def run(root):
    ctx = tls(root)
    queue_key = root / "queue.key"
    queue_key.write_bytes(Fernet.generate_key())
    queue_key.chmod(0o600)
    login = {"username": "operator", "password": secrets.token_urlsafe(24)}
    cloud, home = root / "cloud", root / "home"
    config = Config(data_dir=cloud, storage_mode="remote", database_url=None)
    init_control(config)
    create_user(config, **login, role="admin")
    stats = {
        "version": VERSION,
        "python": sys.version.split()[0],
        "started": datetime.now(UTC).isoformat(),
    }
    with gateway(root, ctx, cloud, login) as (api, ws, server):
        result = (
            api.post("devices/pair", json={"name": "演练", "kind": "node"})
            .raise_for_status()
            .json()
        )
        token = root / "node.token"
        token.write_text(result["token"])
        token.chmod(0o600)
        api.post(
            "devices/pair/approve", json={"code": result["code"]}
        ).raise_for_status()
        with node(root, ws, home, api) as (nas, registered):
            stats["first_node_start_ms"] = registered
            samples = []
            stop = threading.Event()

            def sample():
                while not stop.wait(0.02):
                    samples.append([p.memory_info().rss for p in (server, nas)])

            monitor = threading.Thread(target=sample, daemon=True)
            monitor.start()
            for process_ in (server, nas):
                process_.cpu_percent()
            try:
                stats["idle_rss_mib"] = [
                    round(p.memory_info().rss / 2**20, 2) for p in (server, nas)
                ]
                memory = (
                    api.post(
                        "eco/memory",
                        json={"content": "合成偏好草莓", "confirmed": True},
                    )
                    .raise_for_status()
                    .json()["item"]
                )
                project = (
                    api.post("deskbox/projects", json={"name": "隔离验证"})
                    .raise_for_status()
                    .json()["item"]["id"]
                )
                params = {"project_id": project}
                original = b"tag,address\nT01,I0.1\n" * 18000
                f = (
                    api.post(
                        "deskbox/files",
                        params={**params, "name": "input.csv"},
                        content=original,
                    )
                    .raise_for_status()
                    .json()
                )
                download = f"deskbox/files/{f['item']['id']}/download"
                assert (
                    api.get(download, params=params).raise_for_status().content
                    == original
                )
                stats["https_status"] = measure(
                    lambda: api.get("status").raise_for_status()
                )
                stats["wss_node_memory_read"] = measure(
                    lambda: api.get("eco/memory").raise_for_status()
                )
                media(api, ctx, ws, stats)
            finally:
                stop.set()
                monitor.join()
            stats["sampled_peak_rss_mib"] = [
                round(max(v) / 2**20, 2) for v in zip(*samples)
            ]
            stats["load_cpu_percent"] = [p.cpu_percent() for p in (server, nas)]
        wait_for(lambda: not api.get("home-node/status").json()["online"])
        assert api.get("eco/memory").status_code == 503
        offline = (
            api.post("eco/chat", json={"text": "离线测试", "share_memory": True})
            .raise_for_status()
            .json()
        )
        stats["offline_memory_status"] = offline["memory_status"]
        data = {"content": "重启之前仅暂存的合成内容", "confirmed": True}
        for _ in range(2):
            res = api.post(
                "eco/memory?queue_if_offline=true",
                json=data,
                headers={"Idempotency-Key": "test-offline"},
            )
            assert res.status_code == 202 and res.json()["queued"], res.text
        assert data["content"].encode() not in (cloud / "queue.sqlite3").read_bytes()
        reconnect = clock()
        with node(root, ws, home, api):
            wait_for(lambda: api.get("home-node/status").json()["pending"] == 0)
            restored = api.get("eco/memory").raise_for_status().json()
            stats["restart_to_sync_ms"] = round((clock() - reconnect) * 1000, 2)
            assert restored["total"] == 2 and memory["id"] in {
                i["id"] for i in restored["items"]
            }
    with sqlite3.connect((home / "eco.sqlite3").as_uri() + "?mode=ro", uri=True) as db:
        stats["sql_query"] = measure(
            lambda: db.execute("SELECT count(*) FROM records").fetchone(), 100
        )
    commit = (
        subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip()
        if (ROOT / ".git").exists()
        else "release"
    )
    stats["backup"] = {}
    for src in (cloud, home):
        archive = create_backup(
            src, root / "archive", version=VERSION, commit=commit, tier="migration"
        )
        info = verify_backup(archive)
        restore_backup(archive, root / "restored" / src.name)
        stats["backup"][src.name] = {
            k: info[k]
            for k in ("backup_id", "backup_size", "validation_result", "source_commit")
        }
    with gateway(root, ctx, root / "restored" / "cloud", login) as (api, ws, _):
        with node(root, ws, root / "restored" / "home", api):
            assert api.get("eco/memory").raise_for_status().json() == restored
            assert (
                api.get(download, params=params).raise_for_status().content == original
            )
            assert api.get("deskbox/projects").json()["items"][0]["id"] == project
            assert api.get("backup").json()["items"][0]["action"] == "restore"
            stats["restore"] = "matched"
            stats["attachment_bytes"] = len(original)
    return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        output = json.dumps(run(Path(temp)), ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(output + "\n")
    print(output)

"""以真实回环 TLS 和独立家庭节点进程执行配对、断线、重放及冲突回归。"""
import asyncio
import json
import os
import re
import secrets
import socket
import ssl
import statistics
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import uvicorn
from cryptography.fernet import Fernet

from backend.auth import create_user
from backend.common import Config
from backend.main import create_app
from home_node.client import endpoint, private_write
from home_node.errors import StorageFault
from home_node.queue import Outbox


class QueueTests(unittest.TestCase):
    def test_bounds_preferences_expiry_and_owner(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "data").mkdir()
            private_write(root / "key", Fernet.generate_key().decode())
            queue = Outbox(root / "data", root / "key")
            command = {"op": "create", "domain": "eco", "key": "a", "payload": {"kind": "tasks", "data": {"title": "secret-outbox-test"}}}
            ticket = queue.add("alice", command)
            self.assertEqual(ticket, queue.add("alice", command))
            self.assertNotIn(b"secret-outbox-test", queue.path.read_bytes())
            self.assertEqual(queue.list("bob"), [])
            self.assertEqual(queue.head("alice")["command"], command)
            with self.assertRaises(StorageFault):
                queue.mark("bob", ticket["queue_id"], "discarded")
            with patch("home_node.queue.MAX_ENTRIES", 1):
                with self.assertRaisesRegex(StorageFault, "已满"):
                    queue.add("bob", dict(command, key="second"))
            queue.set_preference("bob", False)
            with self.assertRaisesRegex(StorageFault, "禁用"):
                queue.add("bob", dict(command, key="third"))
            with queue.db(write=True) as db:
                db.execute("UPDATE outbox SET created_at='2000-01-01T00:00:00+00:00'")
            queue.expire()
            self.assertEqual(queue.head("alice")["status"], "conflict")
            with queue.db() as db:
                self.assertIsNone(db.execute("SELECT body FROM outbox").fetchone()[0])
            self.assertEqual(queue.list("alice")[0]["code"], "QUEUE_EXPIRED")
            queue.mark("alice", ticket["queue_id"], "discarded")
            self.assertIsNone(queue.head("alice"))

    def test_insecure_nonlocal_url_and_embedded_credentials_rejected(self):
        for url in ("ws://example.test/ws/v1/home-node", "wss://user:pass@example.test/ws/v1/home-node",
                    "wss://example.test/ws/v1/home-node?token=x"):
            with self.assertRaises(ValueError):
                endpoint(url)
        self.assertEqual(endpoint("ws://localhost/ws/v1/home-node").hostname, "localhost")


class NodeWireFixture(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        key, cert = self.root / "tls.key", self.root / "tls.crt"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
                        "-nodes", "-days", "1", "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1",
                        "-keyout", str(key), "-out", str(cert)], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        secret = self.root / "outbox.key"
        private_write(secret, Fernet.generate_key().decode())
        self.enterContext(patch.dict(os.environ, {"ECO_QUEUE_KEY_FILE": str(secret)}))
        self.cfg = Config(data_dir=self.root / "cloud", storage_mode="remote", queue_enabled=True, rate_limit=3000)
        self.app = create_app(self.cfg)
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        sock.listen(64)
        self.addCleanup(sock.close)
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(self.app, log_level="error", ws="websockets-sansio",
                                                ssl_keyfile=str(key), ssl_certfile=str(cert)))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        async def stop_server():
            server.should_exit = True
            await asyncio.wait_for(task, 10)
        self.addAsyncCleanup(stop_server)
        async with asyncio.timeout(10):
            while not server.started:
                if task.done():
                    await task
                await asyncio.sleep(0.02)
        client = httpx.AsyncClient(base_url=f"https://127.0.0.1:{port}/api/v1/",
                                   verify=ssl.create_default_context(cafile=cert), timeout=10, trust_env=False)
        self.http = await self.enterAsyncContext(client)
        self.env = dict(os.environ, HOME_NODE_URL=f"wss://127.0.0.1:{port}/ws/v1/home-node",
                        HOME_NODE_CA_FILE=str(cert), HOME_NODE_TOKEN_FILE=str(self.root / "auth" / "token"),
                        ECO_DATA_DIR=str(self.root / "nas"), DATABASE_URL="")
        password = secrets.token_urlsafe(18)
        self.owner = create_user(self.cfg, "wire-test", password, "member")["id"]
        login = await self.http.post("auth", json={"username": "wire-test", "password": password})
        login.raise_for_status()
        self.http.headers["Authorization"] = "Bearer " + login.json()["access_token"]

    async def status(self):
        response = await self.http.get("home-node/status")
        response.raise_for_status()
        return response.json()

    async def until(self, test):
        async with asyncio.timeout(15):
            while True:
                if test(await self.status()):
                    return
                await asyncio.sleep(0.04)


class NodeWireTests(NodeWireFixture):
    async def test_real_wss_registration_replay_disconnect_reconnect_and_conflict(self):
        command = [sys.executable, "-m", "home_node"]
        registration = await asyncio.create_subprocess_exec(*command, "--pair", env=self.env,
                                                           stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        stdout, _ = await asyncio.wait_for(registration.communicate(), 8)
        self.assertEqual(registration.returncode, 0)
        code = re.search(rb"[A-F0-9]{8}", stdout).group().decode()
        response = await self.http.post("devices/pair/approve", json={"code": code})
        response.raise_for_status()
        node_id = response.json()["id"]
        self.assertNotIn(Path(self.env["HOME_NODE_TOKEN_FILE"]).read_bytes().strip(), stdout)
        self.assertEqual((await self.http.get("eco/memory")).status_code, 503)
        draft = {"title": "outbox-unique-synthetic-task"}
        headers = {"Idempotency-Key": "registration-write"}
        for _ in range(2):
            queued = await self.http.post("eco/tasks?queue_if_offline=true", json=draft, headers=headers)
            self.assertEqual(queued.status_code, 202, queued.text)
        self.assertEqual((await self.status())["pending"], 1)
        self.assertFalse((self.cfg.data_dir / "eco.sqlite3").exists())
        self.assertNotIn(draft["title"].encode(), (self.cfg.data_dir / "queue.sqlite3").read_bytes())

        node = await asyncio.create_subprocess_exec(*command, env=self.env, stdout=asyncio.subprocess.DEVNULL,
                                                    stderr=asyncio.subprocess.DEVNULL)
        async def stop_node():
            if node.returncode is None:
                node.terminate()
                await asyncio.wait_for(node.wait(), 6)
        self.addAsyncCleanup(stop_node)
        await self.until(lambda s: s["online"] and s["pending"] == 0)
        response = await self.http.get("eco/tasks")
        response.raise_for_status()
        task = response.json()["items"][0]
        self.assertEqual(task["data"]["title"], draft["title"])
        self.assertEqual((await self.http.get("home-node/queue")).json()[0]["status"], "synced")
        self.assertEqual((await self.http.post("eco/tasks", json=draft, headers=headers)).json()["item"]["id"], task["id"])
        path = "eco/tasks/" + task["id"]
        latencies = []
        for _ in range(12):
            started = time.perf_counter_ns()
            (await self.http.get(path)).raise_for_status()
            latencies.append((time.perf_counter_ns() - started) / 1e6)
        changed = await self.http.patch(path, json={"revision": 1, "title": "修订二"})
        self.assertEqual(changed.json()["item"]["revision"], 2, changed.text)

        peer = self.app.state.home.peers[self.owner]
        started = time.perf_counter()
        await peer.websocket.close(code=1011, reason="synthetic link interruption")
        await self.until(lambda s: not s["online"])
        queued = await self.http.patch(path + "?queue_if_offline=true", json={"revision": 1, "completed": True},
                                      headers={"Idempotency-Key": "conflict-entry"})
        self.assertEqual(queued.status_code, 202, queued.text)
        conflict_id = queued.json()["queue_id"]
        after = await self.http.post("eco/tasks?queue_if_offline=true", json={"title": "排在冲突后"},
                                     headers={"Idempotency-Key": "later-entry"})
        self.assertEqual(after.status_code, 202, after.text)
        await self.until(lambda s: s["online"] and s["conflicts"] == 1 and s["pending"] == 1)
        reconnect_ms = (time.perf_counter() - started) * 1000
        self.assertFalse((await self.http.get(path)).json()["item"]["data"]["completed"])
        self.assertEqual(len((await self.http.get("eco/tasks")).json()["items"]), 1)
        entries = (await self.http.get("home-node/queue")).json()
        self.assertEqual([e["code"] for e in entries if e["queue_id"] == conflict_id], ["REVISION_CONFLICT"])
        discard = await self.http.post(f"home-node/queue/{conflict_id}/discard", json={"confirmed": True})
        discard.raise_for_status()
        await self.until(lambda s: s["pending"] == 0 and s["conflicts"] == 0)
        self.assertEqual(len((await self.http.get("eco/tasks")).json()["items"]), 2)
        (await self.http.put("home-node/cache", json={"enabled": False})).raise_for_status()
        revoke = await self.http.delete("devices/" + node_id)
        revoke.raise_for_status()
        await self.until(lambda s: not s["online"])
        blocked = await self.http.post("eco/tasks?queue_if_offline=true", json={"title": "禁用缓存"},
                                       headers={"Idempotency-Key": "do-not-cache"})
        self.assertEqual(blocked.status_code, 503)
        self.assertEqual(blocked.json()["code"], "CACHE_DISABLED")
        if output := os.getenv("ECO_TEST_NODE_METRICS"):
            Path(output).write_text(json.dumps({"samples": len(latencies), "https_wss_read_ms": latencies,
                                               "median_ms": statistics.median(latencies),
                                               "reconnect_and_first_conflict_ack_ms": reconnect_ms}, indent=2))


if __name__ == "__main__":
    unittest.main()

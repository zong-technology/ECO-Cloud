import hashlib
import json
import os
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.auth import create_user
from backend.common import Config
from backend.main import create_app


class GatewayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        cls.cfg = Config(data_dir=cls.root / "data", rate_limit=2000)
        cls.app = create_app(cls.cfg)
        cls.client = cls.enterClassContext(TestClient(cls.app))
        cls.password = secrets.token_urlsafe(18)
        cls.tokens = {}
        for name, role in (("operator", "admin"), ("reader", "member")):
            create_user(cls.cfg, name, cls.password, role)
            answer = cls.client.post(
                "/api/v1/auth", json={"username": name, "password": cls.password}
            )
            cls.tokens[name] = answer.json()["access_token"]
        cls.admin = {"Authorization": "Bearer " + cls.tokens["operator"]}
        cls.member = {"Authorization": "Bearer " + cls.tokens["reader"]}

    def test_unauthenticated_trace_and_limits(self):
        resp = self.client.get("/api/v1/status", headers={"X-Request-ID": "corr123"})
        self.assertEqual(
            (resp.status_code, resp.headers["x-request-id"]), (401, "corr123")
        )
        self.assertEqual(resp.json()["request_id"], "corr123")
        self.assertEqual(
            self.client.post(
                "/api/v1/auth", json={"username": "operator", "password": "wrong"}
            ).status_code,
            401,
        )
        self.assertEqual(
            self.client.get("/api/v1/system", headers=self.member).status_code, 403
        )
        self.assertEqual(
            self.client.get("/api/v1/users", headers=self.member).status_code, 403
        )
        self.assertEqual(
            self.client.post(
                "/api/v1/auth", headers={"origin": "https://elsewhere.invalid"}
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                "/api/v1/auth", content=b"a" * (self.cfg.max_body + 1)
            ).status_code,
            413,
        )
        self.assertNotIn(
            self.password, self.client.get("/api/v1/users", headers=self.admin).text
        )
        self.assertNotIn(
            self.tokens["reader"],
            self.client.get("/api/v1/system/audit", headers=self.admin).text,
        )
        with patch.object(self.cfg, "rate_limit", 1):
            self.client.get("/api/v1/status", headers=self.admin)
            self.assertEqual(
                self.client.get("/api/v1/status", headers=self.admin).status_code, 429
            )

    def test_auth_lifecycle(self):
        new = {"username": "disabled", "password": secrets.token_hex(12)}
        result = self.client.post("/api/v1/users", json=new, headers=self.admin)
        self.assertEqual(result.status_code, 201)
        url = "/api/v1/users/" + result.json()["id"]
        fresh = self.client.post("/api/v1/auth", json=new).json()
        auth = {"Authorization": "Bearer " + fresh["access_token"]}
        self.assertEqual(
            self.client.post("/api/v1/auth/logout", headers=auth).status_code, 200
        )
        self.assertEqual(
            self.client.get("/api/v1/status", headers=auth).status_code, 401
        )
        again = self.client.post("/api/v1/auth", json=new).json()
        self.assertEqual(
            self.client.patch(
                url, json={"enabled": False, "role": "member"}, headers=self.admin
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(
                "/api/v1/status",
                headers={"Authorization": "Bearer " + again["access_token"]},
            ).status_code,
            401,
        )

    def test_device_approval_revocation_and_socket(self):
        pair = self.client.post(
            "/api/v1/devices/pair", json={"name": "实验终端", "kind": "device"}
        ).json()
        auth = {"Authorization": "Bearer " + pair["token"]}
        url = "/api/v1/devices/" + pair["id"]
        self.assertEqual(
            self.client.get("/api/v1/status", headers=auth).status_code, 401
        )
        for status in (200, 404):
            r = self.client.post(
                "/api/v1/devices/pair/approve",
                json={"code": pair["code"]},
                headers=self.member,
            )
            self.assertEqual(r.status_code, status)
        self.assertEqual(
            self.client.get("/api/v1/eco/tasks", headers=auth).status_code, 403
        )
        self.assertEqual(self.client.delete(url, headers=self.admin).status_code, 404)
        with self.client.websocket_connect("/ws/v1/device", headers=auth) as ws:
            self.assertEqual(ws.receive_json()["type"], "ready")
            res = self.client.post(url + "/rotate", headers=self.member)
            ws.send_json({"type": "ping"})
            with self.assertRaises(WebSocketDisconnect):
                ws.receive_json()
        auth2 = {"Authorization": "Bearer " + res.json()["token"]}
        self.assertEqual(
            self.client.get("/api/v1/status", headers=auth).status_code, 401
        )
        with self.client.websocket_connect("/ws/v1/device", headers=auth2) as ws:
            self.assertEqual(ws.receive_json()["state"], "IDLE")
        self.assertEqual(self.client.delete(url, headers=self.member).status_code, 200)
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect("/ws/v1/device", headers=auth2):
                self.fail("吊销凭据被接受")

    def test_websocket_notifications(self):
        with self.client.websocket_connect(
            "/ws/v1/events", subprotocols=["eco.v1", "bearer." + self.tokens["reader"]]
        ) as ws:
            self.assertEqual(ws.receive_json()["type"], "ready")
            for _ in range(4):
                ws.send_json({"type": "ping"})
                self.assertEqual(ws.receive_json()["type"], "pong")
            r = self.client.post(
                "/api/v1/eco/tasks", headers=self.member, json={"title": "合成测试记录"}
            )
            self.assertIn(r.status_code, (200, 201))
            event = ws.receive_json()
            self.assertEqual(event["id"], r.json()["item"]["id"])
            self.assertNotIn("合成测试记录", str(event))

    def test_ota_signed_preflight_and_tamper(self):
        creds = self.client.post(
            "/api/v1/devices",
            headers=self.admin,
            json={"name": "台架", "kind": "device"},
        ).json()
        auth = {"Authorization": "Bearer " + creds["token"]}
        key = Ed25519PrivateKey.generate()
        public = self.root / "public.pem"
        public.write_bytes(
            key.public_key().public_bytes(
                Encoding.PEM, PublicFormat.SubjectPublicKeyInfo
            )
        )
        image_dir = self.root / "candidate"
        image_dir.mkdir()
        data = b"synthetic-test"
        binary = image_dir / "firmware.bin"
        binary.write_bytes(data)
        doc = {
            "version": "1.2.0-rc.2",
            "board": "test-board",
            "protocol": 1,
            "channel": "candidate",
            "sha256": hashlib.sha256(data).hexdigest(),
            "size": len(data),
            "notes": "测试签名",
        }
        raw = json.dumps(doc).encode()
        (image_dir / "firmware.json").write_bytes(raw)
        (image_dir / "firmware.sig").write_bytes(key.sign(raw))
        diag = {
            "current": "1.0.0",
            "board": "test-board",
            "power_stable": True,
            "dual_slot": True,
            "rollback_enabled": True,
            "slot_bytes": 4096,
            "running_bytes": 24,
            "flash_bytes": 16777216,
            "allow_candidate": True,
        }
        with patch.dict(
            os.environ,
            ECO_FIRMWARE_DIR=str(image_dir),
            ECO_FIRMWARE_PUBLIC_KEY=str(public),
        ):

            def check(**kw):
                return self.client.post(
                    "/api/v1/ota/check", json=diag | kw, headers=auth
                ).json()

            self.assertEqual(check()["status"], "review_required")
            for field, value in (
                ("power_stable", False),
                ("dual_slot", False),
                ("board", "other"),
                ("slot_bytes", 1),
                ("current", "2.0.0"),
                ("allow_candidate", False),
                ("rollback_enabled", False),
            ):
                self.assertEqual(check(**{field: value})["status"], "blocked")
            binary.write_bytes(b"wrong")
            self.assertEqual(check()["reasons"], ["INVALID_PACKAGE"])
            binary.write_bytes(data)
            (image_dir / "firmware.sig").write_bytes(bytes(64))
            self.assertEqual(check()["reasons"], ["INVALID_PACKAGE"])

    def test_contract_access(self):
        info = self.client.get("/api/v1/system/openapi", headers=self.admin).json()
        for name in (
            "devices",
            "models",
            "system",
            "eco/chat",
            "eco/vision",
            "deskbox/analysis",
            "notifications",
        ):
            self.assertIn("/api/v1/" + name, info["paths"])
        self.assertEqual(self.client.get("/api/v1/system/openapi").status_code, 401)
        self.assertIn("SessionToken", info["components"]["securitySchemes"])

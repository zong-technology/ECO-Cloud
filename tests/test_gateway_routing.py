"""Real TCP client -> v1 Cloud -> synthetic loopback provider. No model SDK/mocks."""

import asyncio
import json
import os
import secrets
import socket
import tempfile
import threading
import time
import unittest
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import httpx
import uvicorn
from websockets.sync.client import connect

from backend.auth import create_user
from backend.common import Config
from backend.intelligence.registry import Catalog, Registry
from backend.main import create_app


class Provider(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        lab = self.server
        lab.listings.append(self.path)
        if self.path != "/custom/v1/models" or self.headers.get("authorization") != lab.auth:
            self.send_error(403)
            return
        if lab.list_status == 504:
            lab.release.wait(5)
            return
        self.send_response(lab.list_status, lab.auth if lab.list_status == 401 else None)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        if lab.list_status == 302:
            self.send_header("Location", "/redirect")
        self.end_headers()
        self.wfile.write(json.dumps(lab.list_body).encode())

    def do_POST(self):
        lab = self.server
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        lab.calls.append(body)
        if self.path != "/custom/v1/chat/completions" or self.headers.get("authorization") != lab.auth:
            self.send_error(403)
            return
        if lab.failure:
            self.send_error(lab.failure)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream" if body["stream"] else "application/json")
        self.end_headers()
        usage = {"prompt_tokens": 7, "completion_tokens": 3}
        if not body["stream"]:
            self.wfile.write(
                json.dumps({"choices": [{"message": {"content": "ok"}}], "usage": usage}).encode()
            )
            return

        def part(event):
            self.wfile.write(("data: " + json.dumps(event) + "\n\n").encode())
            self.wfile.flush()

        part({"choices": [{"delta": {"content": "first"}}]})
        if not lab.release.wait(8):
            return
        part({"choices": [{"delta": {"content": "second"}}], "usage": usage})
        if not lab.truncate:
            self.wfile.write(b"data: [DONE]\n\n")


class GatewayWire(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cfg = Config(data_dir=root / "state")
        self.lab = lab = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
        self.addCleanup(lab.server_close)
        secret = secrets.token_urlsafe(32)
        lab.auth = "Bearer " + secret
        lab.calls = []
        lab.listings = []
        lab.list_status = 200
        lab.list_body = {"data": [{"id": "z"}, {"id": "org/a:1", "metadata": "not public"}, {"id": "z"}]}
        lab.failure = None
        lab.release = threading.Event()
        lab.release.set()
        lab.truncate = False
        thread = threading.Thread(target=lab.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 3)
        self.addCleanup(lab.shutdown)
        self.base = f"http://127.0.0.1:{lab.server_port}/custom/v1"
        catalog = root / "catalog.json"
        initial = Catalog(
            models=[
                self.model("basic", 1),
                self.model("code", 3),
                self.model("hard", 4),
                self.model("max", 5),
            ],
            daily_micro_usd=100000,
            monthly_micro_usd=100000,
        )
        catalog.write_text(initial.model_dump_json())
        self.enterContext(patch.dict(os.environ, ECO_AI_MODELS_FILE=str(catalog), ROUTE_LAB_KEY=secret))
        self.app = create_app(self.cfg)
        sock = self.enterContext(socket.socket())
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        config = uvicorn.Config(self.app, log_config=None, access_log=False, ws="websockets-sansio")
        server = uvicorn.Server(config)
        runner = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        runner.start()

        def stop():
            lab.release.set()
            server.should_exit = True
            runner.join(10)
            self.assertFalse(runner.is_alive())

        self.addCleanup(stop)
        deadline = time.monotonic() + 10
        while not server.started and runner.is_alive() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(server.started)
        self.ws_url = f"ws://127.0.0.1:{port}/ws/v1/chat"
        self.api = self.enterContext(
            httpx.Client(base_url=f"http://127.0.0.1:{port}/api/v1/", trust_env=False, timeout=10)
        )
        self.password = secrets.token_urlsafe(24)
        self.owner = create_user(self.cfg, "reader", self.password)["id"]
        self.session = self.api.post(
            "auth", json={"username": "reader", "password": self.password, "refreshable": True}
        ).json()
        self.api.headers["Authorization"] = "Bearer " + self.session["access_token"]

    def model(self, name, level, **fields):
        return (
            dict(
                id=name,
                provider="lab",
                adapter="openai",
                model="vendor/" + name,
                difficulty_level=level,
                key_env="ROUTE_LAB_KEY",
                base_url=self.base,
                input_usd_per_million=1,
                output_usd_per_million=2,
                capabilities=["text"],
                max_output=64,
                timeout=10,
            )
            | fields
        )

    def catalog(self, *profiles, daily=100000, monthly=100000):
        catalog = Catalog(models=list(profiles), daily_micro_usd=daily, monthly_micro_usd=monthly)
        self.app.state.ai_registry = Registry(self.cfg.data_dir, catalog)

    def chat(self, status=200, **fields):
        result = self.api.post(
            "eco/chat",
            json={
                "text": "hi",
                "difficulty": "auto",
                "authorized_models": ["basic", "code", "hard", "max"],
                **fields,
            },
        )
        self.assertEqual(result.status_code, status, result.json().get("code"))
        return result.json()

    def usage(self):
        return self.api.get("models").json()["usage"]


class RoutingTests(GatewayWire):
    def test_rotation_during_context_read_prevents_model_call(self):
        async def rotate(*args, **kwargs):
            response = await asyncio.to_thread(
                self.api.post, "auth/refresh", json={"refresh_token": self.session["refresh_token"]}
            )
            self.assertEqual(response.status_code, 200)
            return []

        with patch("backend.intelligence.gateway.memory_service.related_memories", side_effect=rotate):
            self.assertEqual(self.chat(401, share_memory=True)["code"], "UNAUTHORIZED")
        self.assertFalse(self.lab.calls)
        self.assertEqual(self.app.state.ai_registry.usage()["calls"], 0)

    def test_login_refresh_auto_explicit_and_actual_usage(self):
        rotated = self.api.post("auth/refresh", json={"refresh_token": self.session["refresh_token"]}).json()
        self.chat(401)
        self.assertFalse(self.lab.calls)
        self.api.headers["Authorization"] = "Bearer " + rotated["access_token"]
        models = self.api.get("models").json()["models"]
        self.assertEqual(
            {m["id"]: m.get("difficulty_level") for m in models if m["mode"] == "external"},
            {"basic": 1, "code": 3, "hard": 4, "max": 5},
        )
        for text, difficulty, model, level, reason in [
            ("hi", "auto", "basic", 1, "simple"),
            ("a" * 401, "auto", "code", 2, "long"),
            ("debug", "auto", "code", 3, "code"),
            ("架构设计", "auto", "hard", 4, "hard"),
            ("hi", 5, "max", 5, "explicit"),
        ]:
            result = self.chat(text=text, difficulty=difficulty)
            self.assertEqual(result["model"], model)
            self.assertEqual(result["route"]["difficulty"], level)
            self.assertEqual(result["route"]["reason"], reason)
            payload = self.lab.calls[-1]
            self.assertEqual((payload["model"], payload["max_tokens"]), ("vendor/" + model, 64))
            self.assertTrue({"difficulty", "authorized_models", "max_cost_micro_usd"}.isdisjoint(payload))
        self.assertEqual(len(self.lab.calls), 5)
        usage = self.usage()
        self.assertEqual((usage["calls"], usage["charged_micro_usd"], usage["pending_micro_usd"]), (5, 65, 0))
        with closing(self.app.state.ai_registry.connect()) as db:
            rows = db.execute("SELECT * FROM model_calls c JOIN model_routes r ON c.id=r.receipt").fetchall()
        self.assertEqual(len(rows), 5)
        self.assertTrue(all(r["owner"] == self.owner and r["model_level"] >= r["difficulty"] for r in rows))
        self.assertTrue(all(r["charged"] == 13 and r["reserved"] > 13 for r in rows))
        self.assertNotIn("架构设计", repr([dict(row) for row in rows]))

    def test_unavailable_consent_capability_and_invalid_options_never_sent(self):
        self.catalog(
            self.model("basic", 1),
            self.model("max", 5, enabled=False),
            self.model("hard", None),
            self.model("trial.fake", 5),
            self.model("other", 5),
        )
        self.assertEqual(self.chat(403, authorized_models=[])["code"], "MODEL_CONSENT")
        for fields in (
            {"difficulty": 5},
            {"reasoning": True},
            {"propose_task": True},
            {"authorized_models": ["local-test", "trial.fake"]},
        ):
            self.assertEqual(self.chat(422, **fields)["code"], "MODEL_TIER")
        for fields in (
            {"model": "basic"},
            {"fallback_models": ["max"]},
            {"difficulty": False},
            {"difficulty": 6},
            {"difficulty": "3"},
            {"difficulty": 0},
            {"max_cost_micro_usd": True},
            {"max_cost_micro_usd": -1},
            {"difficulty": None, "max_cost_micro_usd": 1},
        ):
            self.assertEqual(self.chat(422, **fields)["code"], "INVALID_INPUT")
        self.assertFalse(self.lab.calls)
        self.assertEqual(self.usage()["calls"], 0)

    def test_capabilities_tool_cost_and_context_are_applied_before_reservation(self):
        self.catalog(
            self.model("basic", 3),
            self.model("code", 3, context_bytes=2048),
            self.model("max", 5, capabilities=["text", "reasoning", "function_calling"]),
        )
        result = self.chat(propose_task=True)
        self.assertEqual((result["model"], result["route"]["difficulty"]), ("max", 3))
        self.assertEqual(self.lab.calls[-1]["tools"][0]["function"]["name"], "suggest_task")
        normal = self.chat(reasoning=True)
        self.assertEqual(normal["model"], "max")
        self.assertGreater(result["route"]["reserved_micro_usd"], normal["route"]["reserved_micro_usd"])
        self.chat(429, propose_task=True, max_cost_micro_usd=normal["route"]["reserved_micro_usd"])
        self.assertEqual(self.chat(422, text="长" * 900, authorized_models=["code"])["code"], "CONTEXT_LIMIT")
        self.assertEqual(self.chat(text="长" * 900, authorized_models=["code", "max"])["model"], "max")
        self.assertEqual(len(self.lab.calls), 3)

    def test_turn_day_and_month_limits_use_full_reservation(self):
        cap = self.chat()["route"]["reserved_micro_usd"]
        self.assertEqual(self.chat(max_cost_micro_usd=cap)["model"], "basic")
        self.assertEqual(self.chat(429, max_cost_micro_usd=cap - 1)["code"], "MODEL_BUDGET")
        self.chat(429, max_cost_micro_usd=0)
        for limits in ({"daily": cap + 25}, {"monthly": cap + 25}):
            self.catalog(self.model("basic", 1), **limits)
            self.assertEqual(self.chat(429)["code"], "MODEL_BUDGET")
        self.assertEqual((len(self.lab.calls), self.usage()["calls"]), (2, 2))

    def test_cheapest_within_tier_and_affordable_higher_tier_only(self):
        profiles = [
            self.model("code", 3, input_usd_per_million=5, rank=1),
            self.model("hard", 3, input_usd_per_million=4),
            self.model("max", 5),
            self.model("basic", 1, input_usd_per_million="0.01"),
        ]
        self.catalog(*profiles)
        self.assertEqual(self.chat(difficulty=3)["model"], "hard")
        self.assertEqual(self.chat(difficulty=3, max_cost_micro_usd=2000)["model"], "max")
        self.catalog(*profiles, daily=2000)
        self.assertEqual(self.chat(difficulty=3)["model"], "max")
        self.chat(429, difficulty=3, max_cost_micro_usd=500)
        self.assertEqual([r["model"] for r in self.lab.calls], ["vendor/hard", "vendor/max", "vendor/max"])
        self.assertEqual(self.usage()["calls"], 3)

    def test_live_sse_before_done_pending_blocks_competing_request(self):
        profile = self.model("basic", 1, capabilities=["text", "streaming"])
        self.catalog(profile)
        cap = self.chat()["route"]["reserved_micro_usd"]
        self.catalog(profile, daily=cap + 13)
        self.lab.release.clear()
        with connect(
            self.ws_url, proxy=None, additional_headers={"Authorization": self.api.headers["Authorization"]}
        ) as ws:

            def read():
                return json.loads(ws.recv(timeout=5))

            self.assertEqual(read()["type"], "ready")
            ws.send(
                json.dumps(
                    {"type": "chat", "text": "hi", "authorized_models": ["basic"], "difficulty": "auto"}
                )
            )
            self.assertEqual(read()["state"], "PROCESSING")
            self.assertEqual(read()["text"], "first")
            self.assertEqual(self.usage()["pending_micro_usd"], cap)
            self.chat(429)
            self.assertEqual(len(self.lab.calls), 2)
            self.lab.release.set()
            self.assertEqual(read()["text"], "second")
            done = read()
            self.assertEqual(
                (done["type"], done["text"], done["route"]["difficulty"]), ("done", "firstsecond", 1)
            )
            self.assertEqual(read()["state"], "IDLE")
        self.assertEqual(self.usage()["charged_micro_usd"], 26)

    def test_incomplete_or_rejected_stream_is_not_resent_or_discounted(self):
        self.catalog(self.model("basic", 1, capabilities=["text", "streaming"]), self.model("max", 5))
        self.lab.failure = 422
        self.chat(502)
        self.lab.failure = None
        self.lab.truncate = True
        self.chat(502)
        self.assertEqual([p["model"] for p in self.lab.calls], ["vendor/basic"] * 2)
        self.assertEqual(self.usage()["estimated_calls"], 2)
        with closing(self.app.state.ai_registry.connect()) as db:
            rows = db.execute("SELECT * FROM model_calls").fetchall()
        self.assertTrue(all(r["status"] == "failed" and r["charged"] == r["reserved"] for r in rows))

    def test_config_replaced_during_memory_read_cancels_dispatch(self):
        async def replaced(*args, **kwargs):
            self.catalog(self.model("basic", 1, enabled=False))
            return []

        with patch("backend.intelligence.gateway.memory_service.related_memories", side_effect=replaced):
            self.assertEqual(self.chat(409, share_memory=True)["code"], "CONFIG_CONFLICT")
        self.assertFalse(self.lab.calls)
        self.assertEqual(self.usage()["calls"], 0)


class DiscoveryTests(GatewayWire):
    def admin(self):
        create_user(self.cfg, "operator", self.password, "admin")
        login = self.api.post("auth", json={"username": "operator", "password": self.password}).json()
        self.api.headers["Authorization"] = "Bearer " + login["access_token"]

    def discover(self, status=200, **fields):
        result = self.api.post("models/discover", json={"model": "basic", **fields})
        self.assertEqual(result.status_code, status)
        self.assertFalse(self.lab.auth[7:] in result.text)
        return result.json()

    def test_admin_only_registered_source_and_read_only(self):
        self.discover(403)
        self.admin()
        self.discover(422, base_url=self.base)
        self.discover(422, api_key="illegal")
        self.catalog(self.model("basic", 1), self.model("off", 2, enabled=False), self.model("trial.fake", 3))
        for name in ("local-test", "unknown", "off", "trial.fake"):
            self.discover(404, model=name)
        self.assertFalse(self.lab.listings)
        before = self.api.get("models").json()
        self.assertEqual(self.discover(), {"source": "basic", "models": ["org/a:1", "z"]})
        self.assertEqual(self.api.get("models").json(), before)
        self.assertEqual(self.lab.listings, ["/custom/v1/models"])
        self.assertFalse(self.lab.calls)
        self.assertEqual(self.usage()["calls"], 0)

    def test_full_chat_url_normalized_no_redirect_or_generation(self):
        self.admin()
        self.catalog(self.model("basic", 1, base_url=self.base + "/chat/completions/"))
        self.assertEqual(self.discover()["models"], ["org/a:1", "z"])
        self.lab.list_status = 302
        self.assertEqual(self.discover(502)["code"], "MODEL_DISCOVERY")
        self.assertEqual(self.lab.listings, ["/custom/v1/models"] * 2)
        self.assertFalse(self.lab.calls)

    def test_missing_key_redacted_http_error_and_timeout(self):
        self.admin()
        self.catalog(self.model("basic", 1, key_env="ROUTE_LAB_MISSING"))
        self.assertEqual(self.discover(503)["code"], "MODEL_KEY_MISSING")
        self.assertFalse(self.lab.listings)
        self.catalog(self.model("basic", 1))
        self.lab.list_status = 401
        with self.assertLogs("httpx", level="INFO") as logs:
            self.discover(502)
        self.assertFalse(any(self.lab.auth[7:] in line for line in logs.output))
        self.catalog(self.model("basic", 1, timeout=0.5))
        self.lab.list_status = 504
        self.lab.release.clear()
        self.assertEqual(self.discover(504)["code"], "MODEL_TIMEOUT")
        self.assertEqual(len(self.lab.listings), 2)
        self.assertFalse(self.lab.calls)

    def test_reject_partial_invalid_oversize_and_credential_echo(self):
        self.admin()
        for data in (
            {"data": [{"id": "partial"}], "has_more": True},
            {"data": [], "usage": {}},
            {"data": ["unstructured"]},
            {"data": [{"id": "bad\nline"}]},
            {"data": [{"id": "lab/" + self.lab.auth[7:]}]},
            {"data": [], "extra": "A" * 262144},
            {"data": [{"id": "duplicate"}] * 2049},
            {"error": "upstream message"},
        ):
            self.lab.list_body = data
            self.assertEqual(self.discover(502)["code"], "MODEL_DISCOVERY")
        self.assertEqual(len(self.lab.listings), 8)
        self.assertFalse(self.lab.calls)

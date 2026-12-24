"""Isolated API tests. Replace the provider transport before exercising any request."""

import asyncio
import hashlib
import json
import os
import secrets
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from backend.auth import create_user
from backend.common import Config
from backend.intelligence import trial as t
from backend.main import create_app

ROOT = "/api/v1/models/trial"
CHAT = "/api/v1/eco/chat"
A, B = t.MODELS


def authorization(root, key, quantity=40, ceiling=10000):
    proof = root / "review.evidence"
    proof.write_bytes(secrets.token_bytes(32))
    proof.chmod(0o600)
    path = root / "review"
    path.write_text(
        json.dumps(
            dict(
                origin=t.BASE,
                evidence_sha256=hashlib.sha256(proof.read_bytes()).hexdigest(),
                key_sha256=hashlib.sha256(key.encode()).hexdigest(),
                expires=int(time.time() + 600),
                dedicated_no_credit_no_recharge=True,
                metered_usage_including_reasoning=True,
                enforced_output_limit=True,
                hard_remaining_micro_cny=t.MAX_MONEY,
                list_micro_cny=0,
                ceilings={
                    m: dict(
                        input_bound=quantity,
                        ordinary_micro_cny=ceiling,
                        stream_micro_cny=ceiling,
                    )
                    for m in t.MODELS
                },
            )
        )
    )
    path.chmod(0o600)
    return {"ECO_TEST_API_KEY": key, "ECO_TRIAL_APPROVAL_FILE": str(path)}


class Provider:
    def __init__(self, key):
        self.key = key
        self.calls = []
        self.mode = "ok"
        self.models = [A, B, "not-authorized"]

    def __call__(self, r):
        assert r.headers["authorization"] == "Bearer " + self.key
        assert str(r.url) == t.BASE + (
            "/models" if r.method == "GET" else "/chat/completions"
        )
        body = json.loads(r.content) if r.content else {}
        self.calls.append((r.method, body.get("model"), body.get("stream")))
        if self.mode == "timeout":
            raise httpx.ReadTimeout("synthetic")
        if self.mode == "redirect":
            return httpx.Response(307, headers={"location": "https://invalid.example/"})
        if self.mode == "http":
            return httpx.Response(503, text=self.key)
        if r.method == "GET":
            return httpx.Response(200, json={"data": [{"id": m} for m in self.models]})
        model = body["model"]
        assert (
            body["messages"] == [dict(role="user", content=t.PROMPT)]
            and body["max_tokens"] == 256
        )
        assert model in t.MODELS and body["n"] == 1
        if self.mode == "wrong":
            model = "another"
        usage = dict(prompt_tokens=8, completion_tokens=1, total_tokens=9)
        if self.mode == "missing":
            usage = None
        if self.mode == "over":
            usage = dict(prompt_tokens=8, completion_tokens=257, total_tokens=265)
        if self.mode == "billing":
            usage["cost"] = "uncertain"
        if not body["stream"]:
            return httpx.Response(
                200,
                json=dict(
                    model=model,
                    usage=usage,
                    choices=[
                        dict(
                            message={
                                "content": self.key if self.mode == "echo" else "OK"
                            },
                            finish_reason="stop",
                        )
                    ],
                ),
            )
        assert body["stream_options"] == {"include_usage": True}
        packets = [
            dict(model=model, choices=[dict(delta=dict(content=c), finish_reason=None)])
            for c in "OK"
        ]
        packets.extend(
            [
                dict(model=model, choices=[dict(delta={}, finish_reason="stop")]),
                dict(model=model, choices=[], usage=usage),
            ]
        )
        data = "".join("data: " + json.dumps(packet) + "\n\n" for packet in packets)
        if self.mode != "broken":
            data += "data: [DONE]\n\n"
        return httpx.Response(
            200, text=data, headers={"content-type": "text/event-stream"}
        )


class Checks(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = Config(data_dir=self.root / "data")
        self.key = secrets.token_urlsafe(32)
        self.provider = Provider(self.key)
        self.enterContext(
            patch.object(t, "transport", lambda: httpx.MockTransport(self.provider))
        )
        self.enterContext(patch.dict(os.environ, authorization(self.root, self.key)))
        self.start()
        self.auth = {}
        for role in ("admin", "member"):
            pw = secrets.token_urlsafe(24)
            create_user(self.config, role, pw, role)
            tok = self.c.post(
                "/api/v1/auth", json={"username": role, "password": pw}
            ).json()["access_token"]
            self.auth[role] = {"Authorization": "Bearer " + tok}

    def start(self):
        self.app = create_app(self.config)
        self.c = self.enterContext(TestClient(self.app))

    def call(self, path=ROOT, method="GET", body=None, expected=200, role="admin"):
        res = self.c.request(method, path, headers=self.auth[role], json=body)
        self.assertFalse(self.key in res.text)
        self.assertEqual(
            res.status_code, expected, (path, res.status_code, res.json().get("code"))
        )
        return res.json()

    def action(self, action, expected=200):
        return self.call(ROOT + "/" + action, "POST", expected=expected)

    def enable(self):
        self.action("enable")
        return self.action("refresh")

    def payload(self, m):
        return dict(model=t.PREFIX + m, text=t.PROMPT, authorized_models=[t.PREFIX + m])

    def stream(self, m):
        events = []
        with self.c.websocket_connect("/ws/v1/chat", headers=self.auth["admin"]) as ws:
            self.assertEqual(ws.receive_json()["type"], "ready")
            ws.send_json(dict(type="chat", **self.payload(m)))
            for _ in range(10):
                event = ws.receive_json()
                events.append(event)
                if event["type"] in ("done", "error"):
                    break
        return events

    def test_no_credentials_and_bad_hard_limit(self):
        self.action("disable")
        self.start()
        self.assertEqual(self.call()["status"], "blocked")
        self.action("enable", 403)
        for field, value in (
            ("hard_remaining_micro_cny", 1000001),
            ("dedicated_no_credit_no_recharge", False),
            ("metered_usage_including_reasoning", False),
            ("enforced_output_limit", False),
            ("expires", 0),
        ):
            os.environ.update(authorization(self.root, self.key))
            path = self.root / "review"
            path.write_text(json.dumps(json.loads(path.read_bytes()) | {field: value}))
            self.start()
            self.action("enable", 403)
            self.assertFalse(self.app.state.trial.key.get_secret_value())
        self.assertFalse(self.provider.calls)

    def test_race_and_stop_in_flight(self):
        self.enable()
        trial = self.app.state.trial

        async def run():
            waiting = asyncio.Event()

            async def slow(req):
                waiting.set()
                await asyncio.sleep(15)

            with patch.object(t, "transport", lambda: httpx.MockTransport(slow)):
                job = asyncio.create_task(trial.execute("actor", A, "ordinary"))
                await asyncio.wait_for(waiting.wait(), 3)
                with self.assertRaises(t.ApiError) as err:
                    await trial.execute("actor", B, "ordinary")
                self.assertEqual(err.exception.code, "TRIAL_BUSY")
                trial.action("revoke")
                with self.assertRaises(t.ApiError) as revoked:
                    await job
                self.assertEqual(revoked.exception.code, "TRIAL_STOPPED")

        asyncio.run(run())
        state = self.call()
        self.assertEqual((len(state["attempts"]), state["status"]), (2, "revoked"))
        self.assertFalse(trial.key.get_secret_value())

    def test_discovery_failure_keeps_settings(self):
        self.call(ROOT, "PUT", dict(revision=0, budget_micro_cny=80000, whitelist=[B]))
        self.provider.mode = "http"
        self.action("enable")
        self.action("refresh", 502)
        self.assertEqual(self.call()["whitelist"], [B])
        self.assertEqual(self.call()["attempts"][0]["http_status"], 503)
        self.assertEqual(len(self.provider.calls), 1)

    def test_gate_rbac_zero_requests(self):
        self.call(expected=403, role="member")
        self.call(ROOT + "/enable", "POST", expected=403, role="member")
        self.action("refresh", 403)
        self.call(
            ROOT,
            "PUT",
            dict(whitelist=["not-authorized"], revision=0, budget_micro_cny=1),
            422,
        )
        self.call(
            ROOT,
            "PUT",
            dict(whitelist=list(t.MODELS), revision=0, budget_micro_cny=1000001),
            422,
        )
        (self.root / "review.evidence").write_bytes(b"changed")
        self.action("enable", 403)
        self.assertFalse(self.provider.calls)

    def test_two_models_each_once_and_restart(self):
        s = self.enable()
        self.assertIn("not-authorized", s["discovered"])
        self.action("refresh", 429)
        self.call(CHAT, "POST", self.payload("not-authorized"), 403)
        for i, m in enumerate(t.MODELS):
            self.assertEqual(self.call(CHAT, "POST", self.payload(m))["text"], "OK")
            self.call(CHAT, "POST", self.payload(m), 409)
            if i == 0:
                os.environ["ECO_TEST_API_KEY"] = self.key
                self.start()
                self.assertEqual(len(self.call()["attempts"]), 2)
                self.call(CHAT, "POST", self.payload(m), 409)
            events = self.stream(m)
            self.assertEqual(
                [e["text"] for e in events if e["type"] == "delta"], ["O", "K"]
            )
            self.assertEqual(events[-1]["type"], "done")
        s = self.call()
        self.assertEqual(
            (s["status"], len(self.provider.calls), s["reserved_micro_cny"]),
            ("complete", 5, 40000),
        )
        for a in s["attempts"][1:]:
            self.assertEqual((a["input_tokens"], a["output_tokens"]), (8, 1))
            self.assertIsNotNone(a["first_ms"])
        self.assertFalse(self.app.state.trial.key.get_secret_value())
        self.assertFalse(self.key.encode() in self.app.state.trial.db.read_bytes())

    def test_manual_whitelist_settings_and_missing(self):
        self.provider.models = [A]
        self.call(ROOT, "PUT", dict(whitelist=[B], budget_micro_cny=7000, revision=0))
        self.enable()
        self.call(CHAT, "POST", self.payload(B), 409)
        self.call(CHAT, "POST", self.payload(A), 403)
        self.action("disable")
        self.start()
        self.assertEqual(self.call()["whitelist"], [B])
        self.assertEqual(self.call()["budget_micro_cny"], 7000)
        self.assertEqual(self.call()["status"], "blocked")
        self.assertEqual(len(self.provider.calls), 1)

    def test_spend_and_context_rejection(self):
        self.call(
            ROOT,
            "PUT",
            dict(whitelist=list(t.MODELS), budget_micro_cny=9999, revision=0),
        )
        self.enable()
        body = self.payload(A)
        for extras in [
            dict(share_memory=True),
            dict(propose_task=True),
            dict(text="private"),
            dict(fallback_models=["x"]),
        ]:
            self.call(CHAT, "POST", body | extras, 422)
        self.call(CHAT, "POST", body, 429)
        self.assertEqual(len(self.provider.calls), 1)

    def test_no_automatic_retry_or_redirect(self):
        self.provider.mode = "redirect"
        self.action("enable")
        self.action("refresh", 502)
        self.action("refresh", 403)
        self.assertEqual(self.call()["attempts"][0]["http_status"], 307)
        self.assertEqual(len(self.provider.calls), 1)

    def test_request_ceiling(self):
        self.action("enable")
        clock = time.time()
        with patch.object(t.time, "time") as fake:
            for i in range(10):
                fake.return_value = clock + 31 * i
                self.action("refresh")
            self.action("refresh", 403)
        self.assertEqual(len(self.provider.calls), 10)

    def test_pending_crash_retains_reservation(self):
        self.enable()
        self.app.state.trial.reserve("actor", A, "ordinary")
        self.call(CHAT, "POST", self.payload(B), 409)
        os.environ["ECO_TEST_API_KEY"] = self.key
        self.start()
        s = self.call()
        self.assertEqual((s["status"], s["reserved_micro_cny"]), ("halted", 10000))
        self.assertEqual(len(self.provider.calls), 1)
        self.action("enable", 409)

    def test_revoked_remains_locked(self):
        self.enable()
        self.action("revoke")
        os.environ["ECO_TEST_API_KEY"] = self.key
        self.start()
        self.assertEqual(self.call()["status"], "revoked")
        self.action("enable", 409)
        self.assertFalse(self.app.state.trial.key.get_secret_value())

    def test_broken_stream(self):
        self.enable()
        self.provider.mode = "broken"
        events = self.stream(A)
        self.assertEqual(events[-1]["type"], "error")
        self.assertEqual(self.call()["status"], "halted")

    def test_token_bound(self):
        self.action("disable")
        os.environ.update(authorization(self.root, self.key, quantity=6000))
        self.start()
        self.enable()
        self.call(CHAT, "POST", self.payload(A))
        self.call(CHAT, "POST", self.payload(B), 429)
        self.assertEqual(len(self.provider.calls), 2)


def failure(mode):
    def test(self):
        self.enable()
        self.provider.mode = mode
        self.call(CHAT, "POST", self.payload(A), 504 if mode == "timeout" else 502)
        state = self.call()
        self.assertEqual(state["status"], "halted")
        self.assertEqual(state["reserved_micro_cny"], 10000)
        self.assertFalse(self.app.state.trial.key.get_secret_value())
        self.call(CHAT, "POST", self.payload(B), 403)
        self.assertEqual(len(self.provider.calls), 2)

    return test


for case in ("timeout", "missing", "over", "billing", "wrong", "echo", "http"):
    setattr(Checks, "test_stop_" + case, failure(case))

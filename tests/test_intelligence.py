import asyncio
import concurrent.futures
import json
import secrets
import socket
import tempfile
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import httpx
import uvicorn
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.auth import create_user
from backend.common import ApiError, Config
from backend.intelligence.registry import Catalog, Profile, Registry
from backend.main import create_app
from firmware.simulator.__main__ import jpeg_fixture, pcm_frame, run


def profile(name="fixture", **overrides):
    return Profile(**dict({"id":name,"provider":"合成供应商","adapter":"openai","model":name,
                          "base_url":"http://127.0.0.1:1/v1", "capabilities":["text","streaming"],
                          "input_usd_per_million":"1.0","output_usd_per_million":"2",
                          "max_output":64, "timeout":2}, **overrides))


class IntelligenceTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.config = Config(data_dir=Path(self.directory.name))
        self.app = create_app(self.config)
        self.client = TestClient(self.app)
        self.client.__enter__()
        secret = secrets.token_urlsafe(22)
        self.owner = create_user(self.config,"tester",secret,"admin")["id"]
        reply = self.client.post("/api/v1/auth",json={"username":"tester","password":secret})
        self.token = reply.json()["access_token"]
        self.headers = {"Authorization":"Bearer "+self.token}
        self.app.state.ai_registry = Registry(self.config.data_dir, Catalog())

    def tearDown(self):
        self.client.__exit__(None,None,None)
        self.directory.cleanup()

    def catalog(self, profiles, *, daily=100000, monthly=100000):
        self.app.state.ai_registry = Registry(self.config.data_dir,
            Catalog(models=profiles,daily_micro_usd=daily,monthly_micro_usd=monthly))
        return self.app.state.ai_registry

    def http_chat(self, **options):
        return self.client.post("/api/v1/eco/chat",headers=self.headers,json={"text":"合成测试",**options})

    def device(self):
        result = self.client.post("/api/v1/devices",headers=self.headers,json={"kind":"device","name":"合成设备"})
        self.assertEqual(result.status_code,201)
        return result.json()

    def test_test_mode_consent_and_capability(self):
        reg = self.catalog([profile()])
        self.assertEqual(self.http_chat().json()["mode"],"test")
        self.assertEqual(self.http_chat(model="fixture").status_code,403)
        self.assertEqual(self.http_chat(model="fixture",authorized_models=["fixture"],reasoning=True).status_code,422)
        self.assertEqual(reg.usage()["calls"],1)
        self.assertEqual(self.client.get("/api/v1/models").status_code,401)
        self.assertEqual(self.client.put("/api/v1/models/default",headers=self.headers,json={"model":"fixture"}).status_code,200)
        self.assertEqual(self.http_chat().status_code,403)

    def test_stream_usage_and_explicit_same_vendor_fallback(self):
        reg = self.catalog([profile("p"),profile("f"),profile("other",provider="其他")])
        requested = []
        def fake(req):
            body = json.loads(req.content)
            requested.append(body["model"])
            if body["model"] == "p":
                return httpx.Response(503)
            delta = {"choices":[{"delta":{"content":"真实解析测试片段"}}],"usage":{"prompt_tokens":8,"completion_tokens":3}}
            return httpx.Response(200,text="data: "+json.dumps(delta)+"\n\ndata: [DONE]\n\n")
        self.app.state.ai_transport = httpx.MockTransport(fake)
        result = self.http_chat(model="p",authorized_models=["f","p"],fallback_models=["f"])
        self.assertEqual(result.json()["text"],"真实解析测试片段")
        self.assertEqual(requested,["p","f"])
        self.assertEqual(reg.usage()["reported_input_tokens"],8)
        self.assertEqual(reg.usage()["estimated_calls"],1)
        result = self.http_chat(model="p",authorized_models=["p","other"],fallback_models=["other"])
        self.assertEqual(result.status_code,403)
        self.assertEqual(requested,["p","f"])

    def test_timeout_empty_and_broken_stream(self):
        self.catalog([profile()])
        def timeout(_):
            raise httpx.ReadTimeout("fixture")
        for response,expected in [(timeout,504),(lambda _:httpx.Response(200,text="data: {}\n\n"),502),
                                  (lambda _:httpx.Response(200,text="data: [DONE]\n\n"),502)]:
            self.app.state.ai_transport = httpx.MockTransport(response)
            self.assertEqual(self.http_chat(model="fixture",authorized_models=["fixture"]).status_code,expected)

    def test_budget_atomic_across_users_and_restart(self):
        reg = self.catalog([profile()],daily=20,monthly=20)
        def reserve(user):
            try:
                return reg.reserve(user,reg.profiles["fixture"],"text",20)
            except ApiError as exc:
                self.assertEqual(exc.code,"MODEL_BUDGET")
                return None
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(reserve,["a","b","c","d","e","f"]))
        good = [r for r in results if r]
        self.assertEqual(len(good),1)
        fresh = Registry(self.config.data_dir,reg.catalog)
        self.assertEqual(fresh.usage()["pending_micro_usd"],20)
        fresh.settle(good[0],reg.profiles["fixture"],"succeeded",(1,2))
        self.assertEqual(fresh.usage()["charged_micro_usd"],5)
        self.assertEqual(self.http_chat(model="fixture",authorized_models=["fixture"]).status_code,429)

    def test_memory_consent_must_be_boolean_for_http_and_voice(self):
        for invalid in ("true", "yes", 1):
            with self.subTest(value=invalid):
                self.assertEqual(self.http_chat(share_memory=invalid).status_code, 422)
        with self.client.websocket_connect("/ws/v1/voice", headers=self.headers) as ws:
            self.assertEqual(ws.receive_json()["type"], "ready")
            for field in ("share_memory", "share_session"):
                ws.send_json({"type": "start", field: "true"})
                self.assertEqual(ws.receive_json().get("code"), "INVALID_INPUT")

    def test_authorized_memory_only_this_turn_and_rechecked_on_fallback(self):
        self.catalog([profile("primary"), profile("backup")])
        uri = "/api/v1/eco/memory"

        def save(label, **fields):
            data = {"content": "garden " + label, "confirmed": True, "permission_scope": "model_context", **fields}
            return self.client.post(uri, headers=self.headers, json=data).json()["item"]

        allowed = save("allowed")
        save("private", permission_scope="private")
        save("sensitive", tags=["病历"])
        save("expired", expires_at="2000-01-01T05:30:00+05:30")
        save("inactive", active=False)
        seen = []

        async def fake(req):
            body = json.loads(req.content)
            seen.append(body["messages"][0]["content"])
            if body["model"] == "primary":
                result = await asyncio.to_thread(self.client.patch, uri + "/" + allowed["id"], headers=self.headers,
                                                 json={"revision": 1, "permission_scope": "private"})
                self.assertEqual(result.status_code, 200)
                return httpx.Response(503)
            delta = {"choices": [{"delta": {"content": "ok"}}]}
            return httpx.Response(200, text="data: " + json.dumps(delta) + "\n\ndata: [DONE]\n\n")

        self.app.state.ai_transport = httpx.MockTransport(fake)
        options = {"text": "garden", "authorized_models": ["primary", "backup"]}
        self.assertEqual(self.http_chat(**options, model="backup").status_code, 200)
        self.assertEqual(self.http_chat(**options, model="primary", share_memory=True,
                                        fallback_models=["backup"]).status_code, 200)
        self.assertEqual(len(seen), 3)
        self.assertNotIn("garden", seen[0])
        self.assertIn("garden allowed", seen[1])
        for label in ("private", "sensitive", "expired", "inactive"):
            self.assertNotIn("garden " + label, seen[1])
        self.assertNotIn("garden", seen[2])

    def test_memory_unavailable_continues_without_claim(self):
        async def offline(*args,**kwargs):
            raise ApiError(503,"NODE_OFFLINE","离线")
        with patch("backend.eco.service.related_memories",new=offline):
            result = self.http_chat(share_memory=True)
        self.assertEqual(result.json()["memory_status"],"unavailable")
        self.assertEqual(self.http_chat().json()["memory_status"],"disabled")

    def test_image_limits_no_retention_explicit_save_and_delete(self):
        path = "/api/v1/eco/vision"
        def post(raw,sub="",data=None):
            return self.client.post(path+sub,headers=self.headers,files={"file":("test.jpg",raw,"image/jpeg")},data=data or {})
        image = jpeg_fixture()
        result = post(image)
        self.assertEqual(result.json()["height"],240)
        self.assertFalse(any(self.config.data_dir.rglob("*.bin")))
        self.assertEqual(post(b"not a photo").status_code,422)
        self.assertEqual(post(b"z"*524289).status_code,413)
        self.assertEqual(post(image,"/photos",{"confirmed":"false"}).status_code,422)
        photo = post(image,"/photos",{"confirmed":"true"}).json()
        stored = path+"/photos/"+photo["id"]
        self.assertEqual(self.client.get(stored,headers=self.headers).content[:2],bytes.fromhex("ffd8"))
        self.assertEqual(self.client.delete(stored+"?expected_revision=1",headers=self.headers).status_code,200)
        self.assertEqual(self.client.get(stored,headers=self.headers).status_code,404)

    def test_device_identity_scopes_frames_and_revocation(self):
        cred = self.device()
        headers = {"Authorization":"Bearer "+cred["token"]}
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect("/ws/v1/device",headers=self.headers):
                pass
        self.assertEqual(self.client.get("/api/v1/models",headers=headers).status_code,403)
        with self.client.websocket_connect("/ws/v1/voice",headers=headers) as ws:
            self.assertEqual(ws.receive_json()["type"],"ready")
            ws.send_bytes(pcm_frame(0))
            self.assertEqual(ws.receive_json()["code"],"TURN_STATE")
            ws.send_json({"type":"start","share_memory":True})
            self.assertEqual(ws.receive_json()["code"],"MEMORY_PERMISSION")
            ws.send_json({"type":"start","sample_rate":8000})
            self.assertEqual(ws.receive_json()["code"],"INVALID_INPUT")
            ws.send_json({"type":"start"})
            self.assertEqual(ws.receive_json()["state"],"LISTENING")
            ws.send_bytes(pcm_frame(3))
            self.assertEqual(ws.receive_json()["code"],"AUDIO_SEQUENCE")
            self.assertEqual(ws.receive_json()["state"],"ERROR")
            self.assertEqual(ws.receive_json()["state"],"IDLE")
            self.assertTrue(self.client.delete("/api/v1/devices/"+cred["id"],headers=self.headers).json()["revoked"])
            ws.send_json({"type":"ping"})
            with self.assertRaises(WebSocketDisconnect):
                ws.receive_json()

    def test_external_compatible_asr_text_tts_and_vision_fixture(self):
        reg = self.catalog([profile("all",capabilities=["text","vision","audio_input","audio_output"],
                                    media_ceiling_micro_usd=33,output_rate=24000)])
        paths = []
        def vendor(req):
            paths.append(req.url.path)
            if req.url.path.endswith("/transcriptions"):
                self.assertIn(b"RIFF",req.content)
                self.assertIn(b"WAVE",req.content)
                return httpx.Response(200,json={"text":"合成语音上游应答"})
            if req.url.path.endswith("/speech"):
                self.assertEqual(json.loads(req.content)["input"],"合成文字应答")
                return httpx.Response(200,headers={"Content-Type":"audio/pcm"},content=b"\x00\x00"*960)
            text = json.loads(req.content)["messages"][-1]["content"]
            if isinstance(text,list):
                self.assertTrue(text[1]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
            else:
                self.assertEqual(text,"合成语音上游应答")
            return httpx.Response(200,json={"choices":[{"message":{"content":"合成文字应答"}}],
                                            "usage":{"prompt_tokens":3,"completion_tokens":3}})
        self.app.state.ai_transport = httpx.MockTransport(vendor)
        with self.client.websocket_connect("/ws/v1/voice",headers=self.headers) as ws:
            self.assertEqual(ws.receive_json()["type"],"ready")
            ws.send_json({"type":"start","model":"all","asr_model":"all","tts_model":"all","authorized_models":["all"]})
            self.assertEqual(ws.receive_json()["state"],"LISTENING")
            ws.send_bytes(pcm_frame(0))
            ws.send_json({"type":"stop"})
            records = []
            pcm = bytearray()
            while True:
                item = ws.receive()
                if packet := item.get("bytes"):
                    pcm.extend(packet[4:])
                else:
                    message = json.loads(item["text"])
                    records.append(message)
                    if message.get("type")=="error":
                        self.fail(message["code"])
                    if message.get("state")=="IDLE":
                        break
            self.assertEqual(len(pcm),1920)
            self.assertTrue(any(m.get("state")=="SPEAKING" and m["sample_rate"]==24000 for m in records))
        image = self.client.post("/api/v1/eco/vision",headers=self.headers,files={"file":("t.jpg",jpeg_fixture(),"image/jpeg")},
                                 data={"model":"all","authorized_models":"all","question":"读出文字"})
        self.assertEqual(image.json()["mode"],"external")
        self.assertEqual(reg.usage()["calls"],4)
        self.assertEqual(paths,["/v1/audio/transcriptions","/v1/chat/completions","/v1/audio/speech","/v1/chat/completions"])

    def test_cancel_generation_browser_subprotocol(self):
        self.catalog([profile()])
        entered = threading.Event()
        cancelled = threading.Event()
        async def slow(_):
            entered.set()
            try:
                await asyncio.sleep(20)
            finally:
                cancelled.set()
        self.app.state.ai_transport = httpx.MockTransport(slow)
        with self.client.websocket_connect("/ws/v1/chat",subprotocols=["eco.v1","bearer."+self.token]) as ws:
            self.assertEqual(ws.accepted_subprotocol,"eco.v1")
            ws.receive_json()
            ws.send_json({"type":"chat","text":"合成测试","model":"fixture","authorized_models":["fixture"]})
            self.assertEqual(ws.receive_json()["state"],"PROCESSING")
            self.assertTrue(entered.wait(3))
            ws.send_json({"type":"cancel"})
            self.assertEqual(ws.receive_json()["state"],"INTERRUPTED")
            self.assertEqual(ws.receive_json()["state"],"IDLE")
            self.assertTrue(cancelled.wait(3))

    def test_device_simulator_loopback_network(self):
        cred = self.device()
        with closing(socket.socket()) as bound:
            bound.bind(("127.0.0.1",0))
            port = bound.getsockname()[1]
            server = uvicorn.Server(uvicorn.Config(self.app,log_level="warning",lifespan="off",ws="websockets-sansio"))
            thread = threading.Thread(target=server.run,kwargs={"sockets":[bound]},daemon=True)
            thread.start()
            try:
                for _ in range(100):
                    if server.started:
                        break
                    time.sleep(0.02)
                result = asyncio.run(run(f"ws://127.0.0.1:{port}",cred["token"]))
                self.assertEqual(result["turns"],2)
                self.assertEqual(result["audio_bytes_received"],7680)
                print("\nESP32_SIM "+json.dumps(result,sort_keys=True))
            finally:
                server.should_exit = True
                thread.join(8)
            self.assertFalse(thread.is_alive())
        items = self.client.get("/api/v1/devices",headers=self.headers).json()["items"]
        self.assertEqual(items[0]["firmware"],"simulator-1.0")
        self.assertIsNotNone(items[0]["last_seen"])


class TurnPrivacyTests(unittest.IsolatedAsyncioTestCase):
    async def test_voice_history_does_not_replay_memory_derived_answers(self):
        from unittest.mock import AsyncMock, Mock

        from backend.intelligence.contracts import SpeechStart
        from backend.intelligence.sockets import Session

        session = Session(None, "voice", None)
        session.event = AsyncMock()
        session.output = AsyncMock()
        session.respond = AsyncMock(return_value={"text": "one turn only"})
        with patch("backend.intelligence.sockets.transcribe", return_value="garden"):
            session.who = Mock(owner_id="owner")
            for share in (True, False):
                session.capture = Mock(frames=1)
                await session.speech_turn(SpeechStart(share_memory=share, share_session=True), Mock(), Mock())
                self.assertEqual(session.respond.call_args.kwargs["history"], [])
            self.assertEqual(len(session.history), 2)

    async def test_memory_requires_matching_user_principal(self):
        from types import SimpleNamespace

        from backend.intelligence.contracts import Chat
        from backend.intelligence.gateway import context

        for kind, owner in (("user", "other"), ("device", "owner")):
            who = SimpleNamespace(kind=kind, owner_id=owner, scopes={"eco"})
            conn = SimpleNamespace(state=SimpleNamespace(principal=who))
            with self.assertRaises(ApiError) as error:
                await context(conn, "owner", Chat(text="garden", share_memory=True), (), 8192)
            self.assertEqual(error.exception.status, 403)

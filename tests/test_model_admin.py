import json
import os
import secrets
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

import httpx
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from backend.auth import create_user
from backend.common import ApiError, Config
from backend.main import create_app
from backend.intelligence.registry import Catalog, Registry
from backend.intelligence.management import ManagedCatalog, Vault

CONFIG = "/api/v1/models/config"


class AdminTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        key = self.root / "model_key"
        key.write_bytes(Fernet.generate_key())
        env = patch.dict(os.environ, ECO_WEB_MODELS=tmp.name, ECO_WEB_MODELS_KEY=str(key))
        env.start()
        self.addCleanup(env.stop)
        self.config = Config(data_dir=self.root / "data")
        self.app = create_app(self.config)
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__,None,None,None)
        self.admin = self.login("admin")
        self.member = self.login("member")
        self.secret = secrets.token_urlsafe(32)
        self.profile = dict(id="test-web", provider="实验室", model="model-name", adapter="openai",
                            base_url="https://example.org/v1", capabilities=["text","streaming"],
                            input_usd_per_million=1, output_usd_per_million=2)
        self.change = dict(profile=self.profile, api_key=self.secret, expected_revision=0,
                           daily_micro_usd=100000, monthly_micro_usd=100000)

    def login(self,role):
        password = secrets.token_urlsafe(22)
        create_user(self.config,role,password,role)
        login = self.client.post("/api/v1/auth",json={"username":role,"password":password})
        return {"Authorization":"Bearer "+login.json()["access_token"]}

    def test_permissions_encryption_revision_and_reload(self):
        for verb in ("GET","PUT"):
            result = self.client.request(verb,CONFIG,headers=self.member,json=self.change)
            self.assertEqual(result.status_code,403)
        response = self.client.put(CONFIG,headers=self.admin,json=self.change)
        self.assertEqual(response.status_code,200,response.text)
        self.assertNotIn(self.secret,response.text)
        self.assertNotIn(self.secret.encode(),(self.root/"catalog.enc").read_bytes())
        del self.app.state.ai_registry
        self.assertEqual(self.client.get(CONFIG,headers=self.admin).json()["revision"],1)
        self.assertNotIn(self.secret,self.client.get("/api/v1/models",headers=self.member).text)
        self.assertEqual(self.client.put(CONFIG,headers=self.admin,json=self.change).status_code,409)
        change = {**self.change,"expected_revision":1}
        change.pop("api_key")
        self.assertEqual(self.client.put(CONFIG,headers=self.admin,json=change).status_code,200)
        change.update(expected_revision=2,profile={**self.profile,"base_url":"https://other.example/v1"})
        self.assertEqual(self.client.put(CONFIG,headers=self.admin,json=change).status_code,409)
        def upstream(r):
            self.assertEqual(r.headers["authorization"],"Bearer "+self.secret)
            return httpx.Response(200,json={"choices":[{"message":{"content":"ok"}}]})
        self.app.state.ai_transport = httpx.MockTransport(upstream)
        data = {"model":"test-web","authorized_models":["test-web"]}
        self.assertEqual(self.client.post("/api/v1/models/test",headers=self.admin,json=data).json()["text"],"ok")

    def test_reject_environment_reference_and_private_destinations(self):
        change = self.change | {"profile":self.profile | {"key_env":"HOME"}}
        self.assertEqual(self.client.put(CONFIG,headers=self.admin,json=change).status_code,422)
        self.profile["base_url"] = "https://127.0.0.1/v1"
        self.assertEqual(self.client.put(CONFIG,headers=self.admin,json=self.change).status_code,200)
        with patch("httpx.AsyncHTTPTransport.handle_async_request",side_effect=AssertionError("unexpected egress")):
            res = self.client.post("/api/v1/models/test",headers=self.admin,
                json={"model":"test-web","authorized_models":["test-web"]})
            self.assertEqual(res.status_code,502)
            self.assertNotIn(self.secret,res.text)

    def test_invalid_base_url_never_saved_or_echoed(self):
        for url in ("https://example.org/\x01v1", "https://@example.org/v1",
                    "https://example.org/v1?", "https://example.org/v1#",
                    "https://[fe80::1%25eth0]/v1", "https://example.org:/v1"):
            change = self.change | {"profile": self.profile | {"base_url": url}}
            res = self.client.put(CONFIG, headers=self.admin, json=change)
            self.assertEqual(res.status_code, 422, url)
            self.assertFalse(self.secret in res.text)
        self.assertFalse((self.root / "catalog.enc").exists())

    def test_legacy_bad_endpoint_does_not_break_catalog_or_release_key(self):
        vault = Vault()
        entries = [self.profile | {"base_url": "https://example.org/\x01v1"},
                   self.profile | {"id": "alias", "base_url": "https://api.ccmax.lol./v1"}]
        vault.save(ManagedCatalog(models=entries), {entry["id"]: self.secret for entry in entries})
        del self.app.state.ai_registry  # Simulate startup with a pre-existing encrypted catalog.
        self.assertEqual(self.client.get(CONFIG, headers=self.admin).status_code, 200)
        reg = self.app.state.ai_registry
        for model, code in (("test-web", "MODEL_URL"), ("alias", "TRIAL_REQUIRED")):
            with self.subTest(model=model):
                with self.assertRaises(ApiError) as err:
                    reg.profiles[model].key()
                self.assertEqual(err.exception.code, code)
        self.assertEqual(reg.usage()["calls"], 0)

    def test_trial_hostname_root_dot_stays_reserved(self):
        self.profile["base_url"] = "https://API.CCMAX.LOL./v1"
        res = self.client.put(CONFIG, headers=self.admin, json=self.change)
        self.assertEqual(res.status_code, 422)
        self.assertEqual(res.json()["code"], "TRIAL_REQUIRED")
        self.assertFalse((self.root / "catalog.enc").exists())

    def probe(self):
        return self.client.post("/api/v1/models/test", headers=self.admin,
                                json={"model": "test-web", "authorized_models": ["test-web"]})

    def test_mixed_dns_and_site_local_never_connect(self):
        self.assertEqual(self.client.put(CONFIG, headers=self.admin, json=self.change).status_code, 200)
        with patch("asyncio.BaseEventLoop.getaddrinfo") as resolve, \
             patch("httpx.AsyncHTTPTransport.handle_async_request", return_value=httpx.Response(503)) as send:
            for addresses in ([], ["fec0::1"], ["8.8.8.8", "fec0::1"],
                              ["8.8.8.8", "10.0.0.1"], ["::ffff:127.0.0.1"], ["169.254.169.254"]):
                with self.subTest(addresses=addresses):
                    send.reset_mock()
                    resolve.return_value = [(0, 0, 0, "", (address, 443)) for address in addresses]
                    self.assertEqual(self.probe().status_code, 502)
                    self.assertEqual(send.await_count, 0)

    def test_pinned_request_redacts_provider_errors_and_timeout(self):
        self.assertEqual(self.client.put(CONFIG, headers=self.admin, json=self.change).status_code, 200)
        address = "8.8.8.8"
        results = [
            (httpx.Response(401, text=self.secret, extensions={"reason_phrase": self.secret.encode()}),
             502, "MODEL_FAILURE"),
            (httpx.ReadTimeout(self.secret), 504, "MODEL_TIMEOUT"),
        ]
        with patch("asyncio.BaseEventLoop.getaddrinfo", return_value=[(0, 0, 0, "", (address, 443))]), \
             patch("httpx.AsyncHTTPTransport.handle_async_request") as send:
            for result, status, code in results:
                with self.subTest(status=status), self.assertLogs(level="INFO") as logs:
                    send.side_effect = [result]
                    res = self.probe()
                    self.assertEqual((res.status_code, res.json()["code"]), (status, code))
                    req = send.await_args.args[0]
                    self.assertEqual(req.url.host, address)
                    self.assertEqual(req.headers["host"], "example.org")
                    self.assertEqual(req.extensions["sni_hostname"], "example.org")
                    self.assertTrue(req.headers["authorization"] == "Bearer " + self.secret)
                    self.assertFalse(self.secret in res.text)
                    self.assertFalse(any(self.secret in line for line in logs.output))
        self.assertEqual(send.await_count, len(results))

    def test_tool_is_proposal_only(self):
        self.profile["capabilities"]=["text","function_calling"]
        self.assertEqual(self.client.put(CONFIG,headers=self.admin,json=self.change).status_code,200)
        def upstream(r):
            name=json.loads(r.content)["tools"][0]["function"]["name"]
            call={"function":{"name":name,"arguments":json.dumps({"title":"review"})}}
            return httpx.Response(200,json={"choices":[{"message":{"tool_calls":[call]},"finish_reason":"tool_calls"}]})
        self.app.state.ai_transport=httpx.MockTransport(upstream)
        body={"text":"draft","model":"test-web","authorized_models":["test-web"],"propose_task":True}
        response=self.client.post("/api/v1/eco/chat",headers=self.member,json=body)
        self.assertEqual(response.json()["task_proposal"],{"title":"review"})
        self.assertEqual(self.client.get("/api/v1/eco/tasks",headers=self.member).json()["items"],[])

    def test_real_loopback_sse_to_websocket(self):
        sent = []
        class Stub(BaseHTTPRequestHandler):
            def log_message(self,*args): pass
            def do_POST(self):
                payload=json.loads(self.rfile.read(int(self.headers["content-length"])))
                sent.append((self.path,payload["stream"],self.headers.get("Authorization")))
                self.send_response(200)
                self.send_header("Content-Type","text/event-stream")
                self.end_headers()
                for part in ["alpha","beta"]:
                    self.wfile.write(("data: "+json.dumps({"choices":[{"delta":{"content":part}}]})+"\n\n").encode())
                    self.wfile.flush()
                self.wfile.write(b"data: [DONE]\n\n")
        server = HTTPServer(("127.0.0.1",0),Stub)
        thread = threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        os.environ["LAB_API_KEY"] = self.secret
        self.change["profile"].update(key_env="LAB_API_KEY",base_url=f"http://127.0.0.1:{server.server_port}/v1")
        cat=Catalog(models=[self.profile],daily_micro_usd=100000,monthly_micro_usd=100000)
        self.app.state.ai_registry=Registry(self.config.data_dir,cat)
        with self.client.websocket_connect("/ws/v1/chat",headers=self.member) as ws:
            self.assertEqual(ws.receive_json()["type"],"ready")
            ws.send_json({"type":"chat","text":"synthetic","model":"test-web","authorized_models":["test-web"]})
            events=[ws.receive_json() for _ in range(5)]
            self.assertEqual([ev.get("text") for ev in events if ev["type"]=="delta"],["alpha","beta"])
            self.assertEqual(events[-2]["text"],"alphabeta")
        self.assertEqual(sent,[("/v1/chat/completions",True,"Bearer "+self.secret)])

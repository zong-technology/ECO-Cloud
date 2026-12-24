import hashlib
import importlib.util
import json
import os
import secrets
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from backend import auth
from backend.common import ApiError, Config, ROOT, init_control
from backend.deskbox.api import router
from home_node.store import Store

DESK = "/api/v1/deskbox"
ECO = "/api/v1/eco/deskbox"


class DeskBoxFixture(unittest.TestCase):
    """合成工程经过真实 FastAPI 路由、身份验证、两个分离的业务库及文件系统。"""

    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.directory.cleanup)
        config = Config(data_dir=Path(cls.directory.name))
        init_control(config)
        cls.app = app = FastAPI()
        app.state.config = config
        app.state.home = SimpleNamespace(store=Store(config.data_dir))
        app.include_router(auth.router)
        app.include_router(router)

        @app.middleware("http")
        async def request_id(request, next_handler):
            request.state.request_id = "deskbox-regression"
            return await next_handler(request)

        @app.exception_handler(ApiError)
        async def invalid(request, error):
            return JSONResponse({"code": error.code}, status_code=error.status)

        cls.client = TestClient(app)
        cls.addClassCleanup(cls.client.close)
        cls.tokens = []
        for name in ["engineering-one", "engineering-two"]:
            password = secrets.token_urlsafe(18)
            auth.create_user(config, name, password)
            reply = cls.client.post("/api/v1/auth", json={"username": name, "password": password})
            if reply.status_code != 200:
                raise AssertionError(reply.text)
            cls.tokens.append({"Authorization": "Bearer " + reply.json()["access_token"]})

    def call(self, method, route, *, who=0, key=None, **kwargs):
        headers = {**self.tokens[who], **kwargs.pop("headers", {})}
        if key:
            headers["Idempotency-Key"] = key
        return self.client.request(method, route, headers=headers, **kwargs)

    def item(self, method, route, **kwargs):
        out = self.call(method, route, **kwargs)
        self.assertEqual(out.status_code, 200, out.text)
        return out.json()["item"]

    def project(self, **kwargs):
        return self.item("POST", DESK + "/projects", json={"name": "合成工程"}, **kwargs)["id"]

    def grant(self, pid, scopes, revision):
        return self.item("PUT", f"{DESK}/bridge/grants/{pid}", json={"scopes": scopes, "expected_revision": revision})

    def upload(self, pid, name, content, **query):
        return self.item("POST", DESK + "/files", params={"project_id": pid, "name": name, **query}, content=content,
                         headers={"Content-Type": "application/octet-stream"})


class DeskBoxIntegration(DeskBoxFixture):
    def test_project_authentication_idempotency_ownership(self):
        self.assertEqual(self.client.get(DESK + "/projects").status_code, 401)
        body = {"name": "重复提交测试"}
        a = self.item("POST", DESK + "/projects", key="project-create-once", json=body)
        b = self.item("POST", DESK + "/projects", key="project-create-once", json=body)
        self.assertEqual(a, b)
        different = self.call("POST", DESK + "/projects", key="project-create-once", json={"name": "另一项"})
        self.assertEqual(different.status_code, 409)
        self.assertEqual(self.call("GET", DESK + "/projects/" + a["id"], who=1).status_code, 404)

    def test_task_revision_history_and_project_boundaries(self):
        p, other = self.project(), self.project()
        first = self.item("POST", DESK + "/tasks", json={"project_id": p, "title": "准备清单"})
        path = DESK + "/tasks/" + first["id"]
        updated = {"expected_revision": 1, "data": {"title": "准备清单", "status": "done"}}
        self.assertEqual(self.call("PATCH", path, params={"project_id": other}, json=updated).status_code, 404)
        next_row = self.item("PATCH", path, params={"project_id": p}, json=updated)
        self.assertEqual(next_row["revision"], 2)
        self.assertEqual(self.call("PATCH", path, params={"project_id": p}, json=updated).status_code, 409)
        hist = self.call("GET", path + "/history", params={"project_id": p}).json()["items"]
        self.assertEqual([s["data"]["status"] for s in hist], ["done", "open"])
        summary = self.call("GET", f"{DESK}/projects/{p}/summary").json()
        self.assertEqual((summary["tasks"], summary["done"], summary["task_completion"]), (1, 1, 1.0))
        self.assertEqual(self.call("DELETE", path, params={"project_id": p},
                                   json={"expected_revision": 2, "confirmed": False}).status_code, 422)
        self.assertTrue(self.call("DELETE", path, params={"project_id": p},
                                  json={"expected_revision": 2, "confirmed": True}).json()["deleted"])

    def test_engineering_tag_instrument_validation_links(self):
        p, other = self.project(), self.project()
        tag = self.item("POST", DESK + "/tags", json={"project_id": p, "name": "SYNTHETIC-TT", "address": "IW4"})
        details = {"name": "合成传感器", "tag_id": tag["id"], "range_text": "0–100"}
        self.assertEqual(self.call("POST", DESK + "/instruments", json={"project_id": other, **details}).status_code, 404)
        self.item("POST", DESK + "/instruments", json={"project_id": p, **details})
        file = self.upload(p, "evidence.txt", b"synthetic acceptance evidence")
        fields = {"title": "台账复核", "evidence_file_id": file["id"], "phase": "IQ", "result": "pass"}
        self.assertEqual(self.call("POST", DESK + "/validation", json={"project_id": other, **fields}).status_code, 404)
        self.assertEqual(self.item("POST", DESK + "/validation", json={"project_id": p, **fields})["data"]["phase"], "IQ")

    def test_grant_confirmation_receipt_and_revocation(self):
        p = self.project()
        scopes = ["projects.read", "events.create", "events.read"]
        proposed = {"project_id": p, "kind": "events", "title": "合成问题", "description": "与纸面资料复核"}
        self.assertEqual(self.call("POST", ECO + "/proposals", json=proposed).status_code, 403)
        self.grant(p, scopes, 0)
        first = self.item("POST", ECO + "/proposals", json=proposed)
        self.assertEqual(self.call("GET", DESK + "/events", params={"project_id": p}).json()["total"], 0)
        route = ECO + "/proposals/" + first["id"] + "/confirm"
        approved = {"project_id": p, "confirmed": True, "expected_revision": 1}
        self.assertEqual(self.call("POST", route, json={**approved, "confirmed": False}).status_code, 422)
        self.assertEqual(self.call("POST", route, json={**approved, "project_id": self.project()}).status_code, 404)
        self.assertEqual(self.call("POST", route, json=approved, who=1).status_code, 404)
        done = self.item("POST", route, json=approved)
        self.assertEqual(self.item("POST", route, json=approved)["id"], done["id"])
        self.assertEqual(self.call("GET", f"{ECO}/projects/{p}/issues").json()["total"], 1)
        self.grant(p, [], 1)
        self.assertEqual(self.call("GET", f"{ECO}/projects/{p}/events").status_code, 403)
        self.grant(p, scopes, 2)
        self.assertEqual(self.call("POST", route, json=approved).status_code, 409)

    def test_project_scoped_daily_report_and_checklist(self):
        p, other = self.project(), self.project()
        self.grant(p, ["projects.read", "reports.read"], 0)
        granted_ids = [x["id"] for x in self.call("GET", ECO + "/projects").json()["items"]]
        self.assertIn(p, granted_ids)
        self.assertNotIn(other, granted_ids)
        self.assertEqual(self.call("GET", f"{ECO}/projects/{p}/tasks").status_code, 403)
        self.item("POST", DESK + "/tasks", json={"project_id": p, "title": "日报用待办"})
        self.item("POST", DESK + "/tasks", json={"project_id": other, "title": "其他工程"})
        self.item("POST", DESK + "/validation", json={"project_id": p, "title": "现场复核", "phase": "SAT"})
        report = self.call("GET", f"{ECO}/projects/{p}/report").json()
        self.assertEqual([x["data"]["title"] for x in report["tasks"]], ["日报用待办"])
        self.assertEqual(self.call("GET", f"{ECO}/projects/{p}/checklist").json()["pending"], 1)
        self.assertEqual(self.call("GET", f"{ECO}/projects/{p}/report", who=1).status_code, 403)

    def test_resumable_file_chunks_hash_and_download(self):
        p, other = self.project(), self.project()
        content = b"a" * 65536 + b"synthetic last chunk"
        payload = {"project_id": p, "name": "record.csv", "size": len(content), "sha256": hashlib.sha256(content).hexdigest()}
        start = self.call("POST", DESK + "/files/uploads", json=payload).json()
        base = f"{DESK}/files/uploads/{start['upload_id']}"
        params = {"project_id": p}
        options = {"headers": {"Content-Type": "application/octet-stream"}}
        for _ in range(2):
            part = self.call("PUT", base, params={**params, "offset": 0}, content=content[:65536], **options)
            self.assertEqual(part.json()["offset"], 65536, part.text)
        self.assertEqual(self.call("GET", base, params=params).json()["offset"], 65536)
        self.assertEqual(self.call("POST", base + "/finish", params=params).status_code, 409)
        self.assertEqual(self.call("GET", base, params={"project_id": other}).status_code, 404)
        self.call("PUT", base, params={**params, "offset": 65536}, content=content[65536:], **options)
        final = self.item("POST", base + "/finish", key="finish-unique", params=params)
        self.assertEqual(self.item("POST", base + "/finish", key="finish-unique", params=params)["id"], final["id"])
        file = f"{DESK}/files/{final['id']}/download"
        downloaded = self.call("GET", file, params=params)
        self.assertEqual(downloaded.content, content)
        self.assertEqual(downloaded.headers["x-content-sha256"], payload["sha256"])
        self.assertEqual(self.call("GET", file, params={"project_id": other}).status_code, 404)
        self.assertEqual(self.call("GET", file, params=params, who=1).status_code, 404)

    def test_file_versions_and_rejected_types(self):
        p = self.project()
        a = self.upload(p, "scope.txt", b"revision one")
        b = self.upload(p, "scope.txt", b"revision two", supersedes=a["id"])
        self.assertNotEqual(a["id"], b["id"])
        self.assertEqual(b["data"]["version"], 2)
        first = self.call("GET", f"{DESK}/files/{a['id']}/download", params={"project_id": p})
        self.assertEqual(first.content, b"revision one")
        ext = self.call("POST", DESK + "/files", params={"project_id": p, "name": "invalid.bin"}, content=b"x")
        self.assertEqual(ext.status_code, 415)

    def test_mcp_readonly_project_scope_and_consent(self):
        p = self.project()
        tag = self.item("POST", DESK + "/tags", json={"project_id": p, "name": "SYNTH-TT"})
        spec = self.call("GET", DESK + "/mcp").json()
        self.assertEqual(len(spec["items"]), 6)
        call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "search_tags", "arguments": {"project_id": p, "confirmed": True}}}
        reply = self.call("POST", DESK + "/mcp", json=call).json()
        self.assertIn(tag["id"], reply["result"]["content"][0]["text"])
        call["params"]["arguments"]["confirmed"] = False
        self.assertEqual(self.call("POST", DESK + "/mcp", json=call).json()["error"]["code"], -32602)
        call["params"]["arguments"]["confirmed"] = True
        call["params"]["name"] = "unregistered"
        self.assertEqual(self.call("POST", DESK + "/mcp", json=call).json()["error"]["code"], -32602)

    def test_v5_snapshot_import_keeps_native_ids_on_retry(self):
        spec = importlib.util.spec_from_file_location("deskbox_import", ROOT / "local-agent/import_v5.py")
        importer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(importer)
        project_id, tag_id = "ws_synthetic", "12345678123456781234567812345678"
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            ws, ledger_file = folder / "engineering-workspaces.json", folder / "tags.json"
            ws.write_text(json.dumps([{"Id": project_id, "Name": "原生合成项目", "Stage": "FAT", "Root": "private"}]))
            native = {"ProjectId": project_id, "TagId": tag_id, "Revision": 3, "TagName": "F-A",
                      "SystemId": "SYNTHETIC", "Sources": [], "Relations": [], "EngineeringUnit": "kPa"}
            payload = json.dumps({"ProjectId": project_id, "Stamp": "synthetic", "Tags": [native], "History": [native]})
            envelope = {"Version": 1, "Payload": payload, "Sha256": hashlib.sha256(payload.encode()).hexdigest()}
            ledger_file.write_text(json.dumps(envelope))
            plan = importer.build_plan(ws, ledger_file, project_id)
            self.assertNotIn("private", json.dumps(plan))
            self.assertEqual(plan.pop("history_count"), 1)
            body = {**plan, "confirmed": True}
            endpoint = DESK + "/import/deskbox-v5"
            for _ in range(2):
                reply = self.call("POST", endpoint, json=body)
                self.assertEqual(reply.status_code, 200, reply.text)
                self.assertEqual(reply.json()["tag_ids"], [tag_id])
            tags = self.call("GET", DESK + "/tags", params={"project_id": project_id}).json()
            self.assertEqual(tags["total"], 1)
            self.assertEqual(tags["items"][0]["data"]["native_revision"], 3)
            path = f"{DESK}/tags/{tag_id}"
            edited = self.item("PATCH", path, params={"project_id": project_id},
                               json={"expected_revision": 1, "data": {"name": "已编辑"}})
            self.assertEqual(edited["data"]["unit"], "kPa")
            self.assertEqual(edited["data"]["native_revision"], 3)
            self.assertEqual(self.call("POST", endpoint, json={**body, "ledger_sha256": "f"*64}).status_code, 409)
            ledger_file.write_text(json.dumps({**envelope, "Sha256": "0"*64}))
            with self.assertRaises(ValueError):
                importer.build_plan(ws, ledger_file, project_id)

    def test_dotnet_fhx_plc_diff_and_recorded_provenance(self):
        if not shutil.which(os.getenv("DESKBOX_DOTNET", "dotnet")) or not Path(
            os.getenv("DESKBOX_READER", ROOT / "local-agent/bin/Release/net8.0/DeskBox.Reader.dll")).is_file():
            self.skipTest("需要 .NET 8 和已编译的 DeskBox.Reader")
        p = self.project()
        sample = b'MODULE NAME="TEST" {\nTAG NAME="P01" {\nUNIT="kPa"\n}\n}\n'
        a = self.upload(p, "one.fhx", sample)
        b = self.upload(p, "two.fhx", sample.replace(b"kPa", b"bar"), supersedes=a["id"])
        report = self.item("POST", DESK + "/analysis", json={"project_id": p, "file_id": a["id"]})["data"]
        self.assertEqual(report["record_count"], 2)
        self.assertEqual(report["records"][1]["location"], "L2:1–L4:1")
        self.assertEqual(report["sha256"], hashlib.sha256(sample).hexdigest())
        diff = self.item("POST", DESK + "/analysis", json={"project_id": p, "file_id": a["id"], "compare_file_id": b["id"]})["data"]
        self.assertEqual(diff["counts"], {"modified": 1, "ambiguous": 0, "added": 0, "removed": 0})
        source = self.upload(p, "export.scl", b'FUNCTION_BLOCK "UNIT_TEST"\nBEGIN\nEND_FUNCTION_BLOCK\n')
        plc = self.item("POST", DESK + "/analysis", json={"project_id": p, "file_id": source["id"]})["data"]
        self.assertEqual(plc["records"][0]["name"], "UNIT_TEST")
        other = self.project()
        self.assertEqual(self.call("POST", DESK + "/analysis", json={"project_id": other, "file_id": a["id"]}).status_code, 404)
        self.assertEqual(self.call("GET", DESK + "/analysis", params={"project_id": p}).json()["total"], 3)


if __name__ == "__main__":
    unittest.main()

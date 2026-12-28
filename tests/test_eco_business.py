import asyncio
import hashlib
import json
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from backend.auth import create_user
from backend.common import Config
from backend.eco.memory_rules import apply_patch, current_notification
from backend.eco.service import related_memories
from backend.main import create_app

BASE = "/api/v1/eco"
PW = "synthetic-test-password-01"


class ECOIntegration(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.config = Config(data_dir=Path(self.directory.name))
        self.app = create_app(self.config)
        self.client = self.enterContext(TestClient(self.app))
        self.user = create_user(self.config, "life", PW)
        create_user(self.config, "other", PW)
        self.auth = self.login("life")
        self.other = self.login("other")

    def login(self, username):
        token = self.client.post("/api/v1/auth", json={"username": username, "password": PW}).json()["access_token"]
        return {"Authorization": "Bearer " + token}

    def memory(self, content, *, headers=None, **fields):
        return self.client.post(BASE + "/memory", headers=headers or self.auth,
                                json={"content": content, "confirmed": True, **fields})

    def test_explicit_request_preview_and_owner_scope(self):
        response = self.client.post(BASE + "/memory/preview", headers=self.auth, json={"text": "请记住：我喜欢海水鱼"})
        self.assertTrue(response.json()["proposed"])
        self.assertEqual(self.client.get(BASE + "/memory", headers=self.auth).json()["total"], 0)
        self.assertFalse(self.client.post(BASE + "/memory/preview", headers=self.auth,
                         json={"text": "请记住：我的密码是合成测试值"}).json()["proposed"])
        self.assertEqual(self.client.post(BASE + "/memory", headers=self.auth, json={"content": "未经确认"}).status_code, 422)
        row = self.memory("周末去看海").json()["item"]
        target = BASE + "/memory/" + row["id"]
        self.assertEqual(self.client.get(target, headers=self.other).status_code, 404)
        self.assertEqual(self.client.delete(target + "?revision=1&confirm=true", headers=self.other).status_code, 404)
        self.assertEqual(self.client.patch(target, headers=self.other, json={"revision": 1, "content": "篡改"}).status_code, 404)
        self.assertEqual(self.client.get(BASE + "/memory", headers=self.other).json()["items"], [])
        self.assertEqual(self.client.get(target, headers=self.auth).json()["item"]["data"]["content"], "周末去看海")

    def test_grant_shape_and_search_statistics(self):
        uri = BASE + "/memory"
        query = {"q": "pump valve", "limit": 1}
        self.memory("pump")
        self.memory("valve")
        before = self.client.get(uri, headers=self.auth, params=query).json()
        self.assertEqual(before["total"], 2)
        project = self.client.post("/api/v1/deskbox/projects", headers=self.auth, json={"name": "隔离项目"}).json()["item"]["id"]
        grant = "/api/v1/deskbox/bridge/grants/" + project
        result = self.client.put(grant, headers=self.auth, json={"scopes": ["projects.read"], "expected_revision": 0})
        grant_id = result.json()["item"]["id"]
        note = self.memory("pump valve", type="project", project_ref=project).json()["item"]
        self.assertEqual(self.client.get(uri, headers=self.auth, params=query).json()["total"], 3)
        # Simulate a legacy or malformed grant at the storage boundary, bypassing PUT validation.
        for rev, scopes in enumerate(("prefix.projects.read", {"projects.read": False}, ["projects.read", None], None), 1):
            with self.subTest(revision=rev):
                self.app.state.home.store.execute(self.user["id"], "deskbox", "update", {
                    "kind": "grants", "project_id": project, "id": grant_id, "expected_revision": rev,
                    "data": {"scopes": scopes, "client": "eco-v1"} if scopes is not None else {},
                })
                self.assertEqual(self.client.get(uri + "/" + note["id"], headers=self.auth).status_code, 403)
                self.assertEqual(self.client.get(BASE + "/deskbox/projects", headers=self.auth).json()["total"], 0)
                self.assertEqual(self.client.get(uri, headers=self.auth, params=query).json(), before)

        self.app.state.home.store.execute(self.user["id"], "deskbox", "update", {
            "kind": "grants", "project_id": project, "id": grant_id, "expected_revision": 5,
            "data": {"scopes": ["projects.read"], "client": "another-client"},
        })
        self.assertEqual(self.client.get(uri, headers=self.auth, params=query).json(), before)

    def test_memory_query_boundaries_and_list_mode(self):
        self.memory("aggregate")
        entry = self.memory("园艺 GATE-01").json()["item"]
        for query in ("gate", "ＧＡＴＥ", "园艺", "gate-01"):
            with self.subTest(query=query):
                result = self.client.get(BASE + "/memory", headers=self.auth, params={"q": query}).json()
                self.assertEqual([row["id"] for row in result["items"]], [entry["id"]])
        for query in ("missing", "gat", "？"):
            with self.subTest(query=query):
                self.assertEqual(self.client.get(BASE + "/memory", headers=self.auth, params={"q": query}).json()["total"], 0)
        self.assertEqual(self.client.get(BASE + "/memory", headers=self.auth).json()["total"], 2)
        for limit in (0, -1):
            self.assertEqual(self.client.get(BASE + "/memory", headers=self.auth, params={"limit": limit}).status_code, 422)

    def test_normalized_preview_write_edit_and_logs(self):
        uri = BASE + "/memory"
        marker = "synthetic-marker"
        with self.assertLogs("eco.gateway", level="INFO") as logs:
            for text in ("ＴＯＫＥＮ：" + marker, "Ｂｅａｒｅｒ " + marker, "凭据Bearer " + marker):
                with self.subTest(kind=text[:2]):
                    reply = self.client.post(uri + "/preview", headers=self.auth, json={"text": "请记住：" + text})
                    self.assertFalse(reply.json()["proposed"])
            row = self.memory("garden " + marker, summary="ＴＯＫＥＮ：示例", permission_scope="model_context").json()["item"]
            edited = self.memory("garden update", permission_scope="model_context").json()["item"]
            changed = self.client.patch(uri + "/" + edited["id"], headers=self.auth,
                                        json={"revision": 1, "tags": ["Bearer " + marker]}).json()["item"]
            for item in (row, changed):
                self.assertTrue(item["data"]["sensitive"])
                self.assertEqual(item["data"]["permission_scope"], "private")
                self.assertIsNone(item["data"]["embedding_reference"])
            conn = SimpleNamespace(app=self.app, state=SimpleNamespace())
            self.assertEqual(asyncio.run(related_memories(conn, self.user["id"], "garden", consent=True)), [])
        self.assertNotIn(marker, "\n".join(logs.output))

    def test_untrusted_node_rows_never_enter_ranking_export_or_detail(self):
        from copy import deepcopy
        from backend.eco import service

        good = self.memory("garden allowed", permission_scope="model_context").json()["item"]
        foreign = self.memory("garden foreign", headers=self.other, permission_scope="model_context").json()["item"]
        rows = [foreign, dict(good, kind="tasks"), dict(good, project_id="other")]
        for change in ({"type": "project"}, {"project_ref": ""}, {"expires_at": "invalid"},
                       {"type": "session", "expires_at": None}, {"expires_at": "2026-01-01T00:00:00"}):
            row = deepcopy(good)
            row["data"].update(change)
            rows.append(row)

        async def mixed(conn, owner, op, payload):
            if op == "get":
                return {"item": foreign if conn is not None else good}
            return {"items": rows + [good], "total": len(rows) + 1}

        with patch.object(service, "storage", mixed), patch.object(service, "relevance", wraps=service.relevance) as rank:
            result = self.client.get(BASE + "/memory", headers=self.auth, params={"q": "garden", "limit": 1}).json()
            self.assertEqual((result["total"], result["items"]), (1, [good]))
            self.assertEqual(rank.call_count, 1)
            export = self.client.get(BASE + "/memory/export", headers=self.auth).text.splitlines()
            self.assertEqual(json.loads(export[-1])["count"], 1)
            self.assertNotIn("foreign", "".join(export))
            self.assertEqual(self.client.get(BASE + "/memory/" + good["id"], headers=self.auth).status_code, 404)
            found = asyncio.run(related_memories(None, self.user["id"], "garden", consent=True))
            self.assertEqual(found, [{"id": good["id"], "content": "garden allowed"}])
            self.assertEqual(rank.call_count, 2)

    def test_revoke_during_paging_rechecks_project_before_scoring(self):
        from backend.eco import service

        project = self.client.post("/api/v1/deskbox/projects", headers=self.auth, json={"name": "分页"}).json()["item"]["id"]
        grant = "/api/v1/deskbox/bridge/grants/" + project
        self.client.put(grant, headers=self.auth, json={"scopes": ["projects.read"], "expected_revision": 0})
        fields = {"type": "project", "project_ref": project}
        older = self.memory("garden blocked", **fields).json()["item"]
        self.assertEqual(self.memory("garden visible", **fields).status_code, 200)
        original = service.storage

        async def paged(conn, owner, op, payload):
            if payload["offset"]:
                reply = await asyncio.to_thread(self.client.put, grant, headers=self.auth,
                                                json={"scopes": [], "expected_revision": 1})
                self.assertEqual(reply.status_code, 200)
            return await original(conn, owner, op, {**payload, "limit": 1})

        with patch.object(service, "storage", paged), patch.object(service, "relevance", wraps=service.relevance) as rank:
            result = self.client.get(BASE + "/memory", headers=self.auth, params={"q": "garden"})
            self.assertEqual(result.status_code, 403)
            self.assertNotIn("total", result.json())
            self.assertNotIn("garden", result.text)
            self.assertEqual(rank.call_count, 1)
        self.assertEqual(self.client.get(BASE + "/memory/" + older["id"], headers=self.auth).status_code, 403)

    def test_model_candidate_must_still_be_current_at_readback(self):
        from backend.eco import service

        note = self.memory("garden once", permission_scope="model_context").json()["item"]
        original = service.storage
        conn = SimpleNamespace(app=self.app, state=SimpleNamespace())

        async def revoke(request, owner, op, payload, key=None):
            if request is conn and op == "get":
                result = await asyncio.to_thread(self.client.patch, BASE + "/memory/" + note["id"],
                                                 headers=self.auth, json={"revision": 1, "permission_scope": "private"})
                self.assertEqual(result.status_code, 200)
            return await original(request, owner, op, payload, key)

        with patch.object(service, "storage", revoke):
            self.assertEqual(asyncio.run(related_memories(conn, self.user["id"], "garden", consent=True)), [])
        self.assertEqual(self.client.get(BASE + "/memory/" + note["id"], headers=self.auth).json()["item"]["revision"], 2)

    def test_revision_and_permanent_deletion(self):
        args = {"content": "薄荷育苗", "confirmed": True}
        key = {**self.auth, "Idempotency-Key": "memo-create"}
        first = self.client.post(BASE + "/memory", headers=key, json=args).json()["item"]
        target = BASE + "/memory/" + first["id"]
        revision = self.client.patch(target, headers=self.auth, json={"revision": 1, "tags": ["园艺"]}).json()["item"]["revision"]
        stale = self.client.patch(target, headers=self.auth, json={"revision": 1, "content": "测试值"})
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(self.client.delete(target, headers=self.auth, params={"revision": revision}).status_code, 409)
        self.assertTrue(self.client.delete(target, headers=self.auth,
                                         params={"revision": revision, "confirm": "true"}).json()["deleted"])
        self.assertEqual(self.client.post(BASE + "/memory", headers=key, json=args).status_code, 410)
        self.assertEqual(self.client.get(target, headers=self.auth).status_code, 404)
        self.assertNotIn("薄荷育苗", self.client.get(BASE + "/memory/export", headers=self.auth).text)

    def test_parallel_dedup_and_subject_conflict(self):
        def make(text):
            return self.memory(text).json()["item"]["id"]
        with ThreadPoolExecutor(2) as pool:
            ids = list(pool.map(make, ("My plant is BASIL!", "my plant is basil")))
        self.assertEqual(ids[0], ids[1])
        conflict = self.memory("my plant is thyme")
        self.assertEqual((conflict.status_code, conflict.json()["code"]), (409, "MEMORY_CONFLICT"))
        other_user = self.memory("my plant is thyme", headers=self.other)
        self.assertEqual(other_user.status_code, 200)

    def test_rank_privacy_two_levels_of_consent_and_ttl(self):
        one = self.memory("山茶花移栽步骤", permission_scope="model_context").json()["item"]
        self.memory("山茶花种子", permission_scope="private")
        sensitive = self.memory("山茶花病历在家", permission_scope="model_context").json()["item"]
        self.assertEqual(sensitive["data"]["permission_scope"], "private")
        self.memory("山茶花不活跃", permission_scope="model_context", active=False)
        until = (datetime.now(UTC) - timedelta(days=1)).isoformat()
        expired = self.memory("山茶花昨日计划", expires_at=until, permission_scope="model_context").json()["item"]
        self.assertEqual(self.client.get(BASE + "/memory/" + expired["id"], headers=self.auth).status_code, 410)
        self.assertEqual(self.client.get(BASE + "/memory", headers=self.auth, params={"q": "昨日"}).json()["total"], 0)
        self.assertEqual(self.client.get(BASE + "/memory", headers=self.auth,
                         params={"q": "昨日", "include_expired": True}).json()["total"], 1)
        conn = SimpleNamespace(app=self.app, state=SimpleNamespace())
        args = (conn, self.user["id"], "怎么移栽山茶花")
        self.assertEqual(asyncio.run(related_memories(*args)), [])
        self.assertEqual(asyncio.run(related_memories(*args, consent=True, byte_budget=5)), [])
        self.assertEqual(asyncio.run(related_memories(*args, consent=True)), [{"id": one["id"], "content": "山茶花移栽步骤"}])

    def test_export_trailer_covers_multiple_pages(self):
        for i in range(29):
            self.memory(f"测试种植样本 {i:02}")
        result = self.client.get(BASE + "/memory/export", headers=self.auth)
        self.assertTrue(result.headers["content-type"].startswith("application/x-ndjson"))
        lines = result.content.splitlines(keepends=True)
        footer = json.loads(lines[-1])
        self.assertEqual(footer, {"complete": True, "count": 29,
                                 "sha256": hashlib.sha256(b"".join(lines[1:-1])).hexdigest()})
        self.assertEqual(len({json.loads(line)["id"] for line in lines[1:-1]}), 29)

    def test_task_patch_replay_occurrence_and_scope(self):
        uri = BASE + "/tasks"
        task = self.client.post(uri, headers=self.auth, json={"title": "校准手帐", "due_on": "2026-05-12"}).json()["item"]
        target = uri + "/" + task["id"]
        key = {**self.auth, "Idempotency-Key": "completed1"}
        payload = {"revision": 1, "completed": True}
        first = self.client.patch(target, headers=key, json=payload).json()["item"]
        self.client.patch(target, headers=self.auth, json={"revision": 2, "notes": "第二次修改"})
        replay = self.client.patch(target, headers=key, json=payload)
        self.assertEqual(replay.json()["item"], first)
        self.assertEqual(self.client.get(target, headers=self.auth).json()["item"]["data"]["notes"], "第二次修改")
        self.assertEqual(self.client.patch(target, headers=key, json={"revision": 2, "notes": "覆盖"}).status_code, 409)
        self.assertEqual(self.client.get(target, headers=self.other).status_code, 404)

    def test_due_ack_pause_dst_and_stale_occurrences(self):
        at = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
        invalid = self.client.post(BASE + "/reminders", headers=self.auth, json={"title": "日程", "remind_at": "2026-05-12T07:00:00"})
        self.assertEqual(invalid.status_code, 422)
        row = self.client.post(BASE + "/reminders", headers=self.auth,
                               json={"title": "日程", "remind_at": at, "repeat": "daily", "timezone": "Asia/Shanghai"}).json()["item"]
        notifications = "/api/v1/notifications"
        first = self.client.get(notifications, headers=self.auth).json()["items"][0]
        self.assertEqual(first["id"], row["id"])
        plan = BASE + "/reminders/" + row["id"]
        self.client.patch(plan, headers=self.auth, json={"revision": 1, "paused": True})
        self.assertEqual(self.client.get(notifications, headers=self.auth).json()["items"], [])
        self.client.patch(plan, headers=self.auth, json={"revision": 2, "paused": False})
        ack = notifications + "/" + row["id"] + "/ack"
        self.assertEqual(self.client.post(ack, headers=self.auth, json={"revision": 3,
                         "occurrence_id": first["occurrence_id"]}).status_code, 409)
        current = self.client.get(notifications, headers=self.auth).json()["items"][0]
        ack_key = {**self.auth, "Idempotency-Key": "ack1"}
        body = {"revision": 3, "occurrence_id": current["occurrence_id"]}
        self.assertEqual(self.client.post(ack, headers=ack_key, json=body).status_code, 200)
        self.assertEqual(self.client.post(ack, headers=ack_key, json=body).status_code, 200)
        self.assertEqual(self.client.get(notifications, headers=self.auth).json()["total"], 0)
        synthetic = {"kind": "tasks", "id": "dst", "revision": 1, "data": {"title": "DST", "repeat": "daily",
                     "timezone": "America/New_York", "remind_at": "2025-03-08T14:00:00+00:00"}}
        captured = current_notification(synthetic, datetime.fromisoformat("2025-03-09T13:15:00+00:00"))
        self.assertEqual(captured["occurrence_at"], "2025-03-09T13:00:00+00:00")

    def test_project_link_requires_live_grant_never_shared_with_model(self):
        project = self.client.post("/api/v1/deskbox/projects", headers=self.auth, json={"name": "合成工程"}).json()["item"]["id"]
        note = {"type": "project", "project_ref": project, "permission_scope": "model_context"}
        self.assertEqual(self.memory("工程时间表", **note).status_code, 403)
        grant = "/api/v1/deskbox/bridge/grants/" + project
        self.assertEqual(self.client.put(grant, headers=self.auth, json={"scopes": ["projects.read"], "expected_revision": 0}).status_code, 200)
        entry = self.memory("工程时间表", **note).json()["item"]
        self.assertEqual(entry["data"]["permission_scope"], "private")
        self.assertEqual(self.client.put(grant, headers=self.auth,
                         json={"scopes": [], "expected_revision": 1}).status_code, 200)
        self.assertEqual(self.client.get(BASE + "/memory/" + entry["id"], headers=self.auth).status_code, 403)
        self.assertEqual(self.client.get(BASE + "/memory", headers=self.auth).json()["total"], 0)
        self.assertNotIn("工程时间表", self.client.get(BASE + "/memory/export", headers=self.auth).text)

    def test_python_sdk_drives_versioned_api(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages/sdk-python"))
        try:
            from eco_cloud import Client
        finally:
            sys.path.pop(0)

        def send(req):
            return self.client.request(req.method, req.url.raw_path.decode(), content=req.content, headers=req.headers)

        with Client("http://localhost", transport=httpx.MockTransport(send)) as sdk:
            self.assertEqual(sdk.login("life", PW)["id"], self.user["id"])
            row = sdk.save_memory(content="SDK 合成样本", confirmed=True, key="sdk1")["item"]
            self.assertEqual(sdk.memories(query="SDK")["items"][0]["id"], row["id"])
            self.assertEqual(sdk.projects()["items"], [])
            with self.assertRaises(ValueError):
                sdk.request("GET", "//not-an-origin")


class LegacyMemoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_context_rechecks_every_field_and_project_link(self):
        async def rows(*args, **kwargs):
            changes = [{}, {"tags": ["病历"]}, {"summary": "ＴＯＫＥＮ：示例"}, {"content": "garden Bearer example"},
                       {"project_ref": "synthetic"}, {"sensitive": True}, {"active": "false"}]
            for i, extra in enumerate(changes):
                yield {"id": str(i), "kind": "memory", "user_id": "owner", "revision": 1,
                       "updated_at": "2026-01-01T00:00:00Z", "created_at": "2026-01-01T00:00:00Z",
                       "data": {"source": "manual", "sensitive": False,
                    "content": "garden", "permission_scope": "model_context", "type": "knowledge", "active": True, **extra}}

        async def read(*args):
            return {"item": await anext(rows())}

        with patch("backend.eco.service.pages", rows), patch("backend.eco.service.storage", read):
            self.assertEqual(await related_memories(None, "owner", "garden", consent="true"), [])
            self.assertEqual(await related_memories(None, "owner", "garden", consent=True),
                             [{"id": "0", "content": "garden"}])

    def test_patch_invalidates_stale_reference(self):
        old = {"revision": 1, "data": {"content": "garden", "type": "knowledge", "embedding_reference": "old"}}
        for edits in ({"content": "garden update"}, {"summary": "病历"}, {"tags": ["green"]}):
            with self.subTest(field=next(iter(edits))):
                self.assertIsNone(apply_patch("memory", old, edits)["embedding_reference"])

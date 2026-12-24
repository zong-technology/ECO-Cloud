"""Only new binding paths. Reuse the existing signed-in integration fixture."""
from concurrent.futures import ThreadPoolExecutor

from backend.home_link import HomeLink
from home_node.errors import StorageFault
from tests import test_deskbox as lab

D = lab.DESK
B = D + "/project-bindings/"


class ProjectBinding(lab.DeskBoxFixture):
    def test_offline_retry_and_existing_v5_identity(self):
        native = "ws_1234567890"
        body = {"confirmed": True, "project": {"name": "合成旧项目"}}
        old = self.app.state.home
        self.app.state.home = HomeLink(lab.Config(data_dir=self.app.state.config.data_dir, storage_mode="remote"))
        try:
            reply = self.call("PUT", B+native, json=body)
            self.assertEqual((reply.status_code, reply.json()["code"]), (503, "NODE_OFFLINE"))
        finally:
            self.app.state.home = old
        self.assertEqual(self.call("GET", D+"/projects/"+native).status_code, 404)
        legacy = dict(body, project_id=native, tags=[], ledger_sha256="b"*64)
        self.assertEqual(self.call("POST", D+"/import/deskbox-v5", json=legacy).status_code, 200)
        result = self.call("PUT", B+native, json=body).json()
        self.assertFalse(result["changed"])
        self.assertEqual(result["item"]["revision"], 1)
        self.assertEqual(result["item"]["data"]["native_ledger_sha256"], "b"*64)

    def test_concurrent_first_sync_and_restart(self):
        native = "ws_0123456789"
        data = {"confirmed": True, "project": {"name": "合成新项目"}}
        with ThreadPoolExecutor(2) as pool:
            replies = list(pool.map(lambda n: self.call("PUT", B+native, key=str(n), json=data), range(2)))
        self.assertEqual([r.status_code for r in replies], [200, 200])
        self.assertCountEqual([r.json()["changed"] for r in replies], [True, False])
        self.app.state.home.store = lab.Store(self.app.state.config.data_dir)
        replay = self.call("PUT", B+native, json=data).json()
        self.assertFalse(replay["changed"])
        self.assertEqual((replay["item"]["id"], replay["item"]["revision"]), (native, 1))
        other = self.item("PUT", B+native, json=data, who=1)
        self.assertNotEqual(other["user_id"], replay["item"]["user_id"])
        changed = dict(data, project={"name": "不允许覆盖"})
        self.assertEqual(self.call("PUT", B+native, json=changed).status_code, 409)
        self.assertEqual(self.item("GET", D+"/projects/"+native)["data"]["name"], "合成新项目")

    def test_explicit_link_preserves_children_permissions_and_legacy_import_guard(self):
        native = "ws_abcdef1234"
        pid = self.item("POST", D+"/projects", json={"name": "ABC 站", "stage": "FAT"})["id"]
        task = self.item("POST", D+"/tasks", json={"project_id": pid, "title": "合成任务"})
        event = self.item("POST", D+"/events", json={"project_id": pid, "title": "合成记录"})
        file = self.upload(pid, "binding.txt", b"fixture")
        grant = self.grant(pid, ["projects.read", "tasks.read"], 0)
        data = {"confirmed": True, "project": {"name": "ＡＢＣ 站"}}
        response = self.call("PUT", B+native, json=data)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "PROJECT_MATCH_REQUIRED")
        link = {"confirmed": True, "target_id": pid, "expected_revision": 1}
        self.assertEqual(self.call("PUT", B+native, who=1, json=link).status_code, 404)
        self.assertEqual(self.call("PUT", B+native, json=dict(link, expected_revision=2)).status_code, 409)
        row = self.item("PUT", B+native, json=link)
        self.assertEqual((row["id"], row["revision"], row["data"]["native_project_id"]), (pid, 2, native))
        self.assertEqual(row["data"]["stage"], "FAT")
        self.assertEqual(self.item("PUT", B+native, json=link), row)
        self.assertEqual(self.call("PUT", B+"ws_other", json=dict(link, expected_revision=2)).status_code, 409)
        self.assertEqual(self.call("PUT", B+native, json=data).status_code, 409)
        legacy = dict(data, project_id=native, tags=[], ledger_sha256="a"*64)
        self.assertEqual(self.call("POST", D+"/import/deskbox-v5", json=legacy).status_code, 409)
        self.assertEqual(self.call("GET", D+"/projects/"+native).status_code, 404)
        self.assertEqual(self.item("GET", D+"/bridge/grants/"+pid), grant)
        for kind, child in [("tasks", task), ("events", event)]:
            rows = self.call("GET", D+"/"+kind, params={"project_id": pid}).json()["items"]
            self.assertEqual(rows, [child])
        content = self.call("GET", D+"/files/"+file["id"]+"/download", params={"project_id": pid})
        self.assertEqual(content.content, b"fixture")

    def test_confirmation_and_scope_fail_closed(self):
        url = B+"ws_rejected"
        data = {"project": {"name": "拒绝写入"}}
        self.assertEqual(self.client.put(url, json=dict(data, confirmed=True)).status_code, 401)
        for invalid in [data, dict(data, confirmed=False), dict(data, confirmed=1), dict(data, confirmed=True, target_id="other"),
                        dict(data, confirmed=True, root="private")]:
            self.assertEqual(self.call("PUT", url, json=invalid).status_code, 422)
        self.assertEqual(self.call("GET", D+"/projects/ws_rejected").status_code, 404)
        store = self.app.state.home.store
        for domain in ("eco", "deskbox"):
            with self.assertRaises(StorageFault):
                store.execute("tester", domain, "bind_project", {"kind": "tasks"})

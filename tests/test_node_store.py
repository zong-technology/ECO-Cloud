"""SQLite 及可选独立 PostgreSQL 实例共用的节点契约回归。"""
import base64
import concurrent.futures
import hashlib
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from home_node.database import SCHEMA_VERSION
from home_node.errors import StorageFault
from home_node.store import Store


class NodeCases:
    url = None

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.store = Store(self.directory, self.url)
        self.uid = uuid4().hex
        self.project = self.op("create", "projects", data={"name": "合成试验工程"})["item"]["id"]

    def op(self, op, kind, key=None, **payload):
        if kind != "projects":
            payload.setdefault("project_id", self.project)
        return self.store.execute(self.uid, "deskbox", op, {"kind": kind, **payload}, key)

    def test_revision_receipt_isolation_history_and_persistence(self):
        draft = {"data": {"title": "合成任务", "tag": "TT-1"}}
        original = self.op("create", "tasks", key="create-a", **draft)
        self.assertEqual(original, self.op("create", "tasks", key="create-a", **draft))
        item_id = original["item"]["id"]
        other = self.op("create", "projects", data={"name": "其他工程"})["item"]["id"]
        for user, project in ((uuid4().hex, self.project), (self.uid, other)):
            with self.assertRaises(StorageFault) as missing:
                self.store.execute(user, "deskbox", "get", {"kind": "tasks", "id": item_id, "project_id": project})
            self.assertEqual(404, missing.exception.status)
        with self.assertRaisesRegex(StorageFault, "绑定不同"):
            self.op("create", "tasks", key="create-a", data={"title": "另一任务"})
        update = {"id": item_id, "expected_revision": 1, "data": {"title": "修订值", "tag": "TT-1"}}
        self.op("update", "tasks", key="edit-a", **update)
        self.assertEqual(self.op("update", "tasks", key="edit-a", **update)["item"]["revision"], 2)
        with self.assertRaises(StorageFault) as conflict:
            self.op("update", "tasks", key="edit-b", **update)
        self.assertEqual(conflict.exception.code, "REVISION_CONFLICT")
        self.store = Store(self.directory, self.url)
        self.assertEqual([2, 1], [r["revision"] for r in self.op("history", "tasks", id=item_id)["items"]])
        filtered = self.op("list", "tasks", q="修订", filter={"tag": "TT-1"}, limit=1)
        self.assertEqual(filtered["total"], 1)
        self.assertEqual(self.op("list", "tasks", filter={"tag": "TT-2"})["items"], [])
        self.op("delete", "tasks", id=item_id, expected_revision=2)
        with self.assertRaises(StorageFault) as gone:
            self.op("create", "tasks", key="create-a", **draft)
        self.assertEqual(gone.exception.status, 410)
        with self.assertRaises(StorageFault):
            self.op("history", "tasks", id=item_id)
        with self.store.db.transaction("deskbox") as tx:
            for table, col in (("records", "data"), ("revisions", "data"), ("receipts", "response")):
                rows = tx.execute(f"SELECT {col} FROM {table} WHERE user_id=? AND kind='tasks'", (self.uid,)).fetchall()
                self.assertFalse(any("合成任务" in (r[col] or "") or "修订值" in (r[col] or "") for r in rows))

    def test_concurrent_idempotency_and_grant_guard(self):
        grant = self.op("create", "grants", data={"scopes": ["events"]})["item"]
        request = {"data": {"text": "经确认的问题"}, "requires": {"kind": "grants", "id": grant["id"], "revision": 1}}
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            receipts = list(pool.map(lambda _: self.op("create", "events", key="confirm", **request), range(12)))
        self.assertEqual(len({r["item"]["id"] for r in receipts}), 1)
        self.assertEqual(self.op("list", "events")["total"], 1)
        self.op("update", "grants", id=grant["id"], expected_revision=1, data={"scopes": []})
        with self.assertRaises(StorageFault) as denied:
            self.op("create", "events", key="confirm-after-revoke", **request)
        self.assertEqual(denied.exception.code, "GRANT_CHANGED")

    def test_file_resume_integrity_versions_and_removal(self):
        raw = bytes(range(256)) * 300
        data = {"name": "synthetic.csv", "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
        start = self.op("file_begin", "files", key="begin", data=data)
        upload = start["upload_id"]
        def chunk(item, at, block):
            return self.op("file_chunk", "files", id=item, offset=at, chunk=base64.b64encode(block).decode())
        first = raw[:start["chunk_size"]]
        self.assertEqual(chunk(upload, 0, first)["offset"], len(first))
        self.store = Store(self.directory, self.url)
        self.assertEqual(self.op("file_stat", "files", id=upload)["offset"], len(first))
        self.assertEqual(chunk(upload, 0, first)["offset"], len(first))
        with self.assertRaisesRegex(StorageFault, "偏移"):
            chunk(upload, 1, b"unrelated")
        with self.assertRaisesRegex(StorageFault, "未确认"):
            self.op("file_finish", "files", id=upload)
        chunk(upload, len(first), raw[len(first):])
        row = self.op("file_finish", "files", id=upload, key="finish")["item"]
        self.assertEqual(row["data"]["version"], 1)
        output, at = bytearray(), 0
        while at < len(raw):
            page = self.op("file_read", "files", id=row["id"], offset=at, length=10000)
            output.extend(base64.b64decode(page["chunk"]))
            at = page["next_offset"]
        self.assertEqual(bytes(output), raw)
        new_data = {"name": "v2.csv", "size": 0, "sha256": hashlib.sha256(b"").hexdigest(), "supersedes": upload}
        first_new = self.op("file_begin", "files", data=new_data)["upload_id"]
        second_new = self.op("file_begin", "files", data=new_data)["upload_id"]
        self.assertEqual(self.op("file_finish", "files", id=first_new)["item"]["data"]["version"], 2)
        with self.assertRaises(StorageFault) as conflict:
            self.op("file_finish", "files", id=second_new)
        self.assertEqual(conflict.exception.code, "FILE_VERSION_CONFLICT")
        self.op("file_abort", "files", id=second_new)
        wrong = self.op("file_begin", "files", data={**data, "sha256": "0"*64})["upload_id"]
        chunk(wrong, 0, first)
        chunk(wrong, len(first), raw[len(first):])
        with self.assertRaisesRegex(StorageFault, "校验失败"):
            self.op("file_finish", "files", id=wrong)
        self.op("file_abort", "files", id=wrong)
        self.op("delete", "files", id=upload, expected_revision=1)
        self.assertFalse(self.store.files.path("deskbox", self.uid, self.project, upload).exists())
        with self.assertRaises(StorageFault):
            self.op("file_read", "files", id=upload)

    def test_isolated_domains_migrations_and_deterministic_paging(self):
        for n in range(7):
            self.op("create", "tags", data={"tag": f"T-{n}"})
        pages = [self.op("list", "tags", limit=3, offset=x) for x in (0, 3, 6)]
        self.assertEqual([r["data"]["tag"] for page in pages for r in page["items"]], [f"T-{i}" for i in range(7)])
        with self.assertRaises(StorageFault):
            self.store.execute(self.uid, "eco", "get", {"kind": "projects", "id": self.project})
        with self.assertRaises(StorageFault):
            self.op("delete", "projects", id=self.project, expected_revision=1)
        for domain in ("eco", "deskbox"):
            with self.store.db.transaction(domain) as tx:
                row = tx.execute("SELECT MAX(version) v FROM schema_migrations").fetchone()
                self.assertEqual(row["v"], SCHEMA_VERSION)


class SQLiteNodeTests(NodeCases, unittest.TestCase):
    def test_unknown_schema_rejected(self):
        with sqlite3.connect(self.directory / "eco.sqlite3") as db:
            db.execute("INSERT INTO schema_migrations VALUES(2, 'synthetic-future-version')")
        with self.assertRaisesRegex(RuntimeError, "版本高于"):
            Store(self.directory)


@unittest.skipUnless(os.environ.get("ECO_TEST_PG_URL"), "需要独立合成测试 PostgreSQL DSN")
class PostgreSQLNodeTests(NodeCases, unittest.TestCase):
    url = os.environ.get("ECO_TEST_PG_URL")


if __name__ == "__main__":
    unittest.main()

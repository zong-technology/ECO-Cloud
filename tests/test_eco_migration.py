import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from backend.eco.import_legacy import migrate
from home_node.store import Store


class AlphaMigration(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.base = Path(root.name)
        self.source = self.base / "alpha.sqlite"
        self.target = self.base / "isolated-node"
        self.owner = "synthetic-cloud-owner"
        with closing(sqlite3.connect(self.source)) as db:
            db.executescript("""
                CREATE TABLE memories(id TEXT,kind TEXT,content TEXT,source TEXT,importance INTEGER,
                  confidence REAL,sensitivity TEXT,active INTEGER,created_at TEXT,updated_at TEXT);
                INSERT INTO memories VALUES ('old-1','preference','喜爱山茶花','manual',4,0.9,'normal',1,
                  '2025-03-01T00:00:00+00:00','2025-03-02T00:00:00+00:00');
                CREATE TABLE tasks(id TEXT,title TEXT,notes TEXT,due_on TEXT,completed_at TEXT,created_at TEXT,updated_at TEXT);
                INSERT INTO tasks VALUES ('old-2','记笔记','合成任务',NULL,NULL,'2025-02-01T01:00:00+00:00','2025-02-01T01:00:00+00:00');
                CREATE TABLE providers (secret BLOB);
                INSERT INTO providers VALUES('fixture-not-to-copy');
            """)

    def run_import(self, apply=False):
        return migrate(self.source, self.target, self.owner, "test-copy", apply)

    def test_legacy_queued_create_rechecks_sensitivity_without_mutating_request(self):
        store = Store(self.target)
        draft = {"kind": "memory", "data": {"type": "knowledge", "content": "garden",
                 "summary": "ＴＯＫＥＮ：示例", "permission_scope": "model_context", "sensitive": False,
                 "embedding_reference": None}}
        created = store.execute(self.owner, "eco", "create", draft, "legacy-queued")
        self.assertEqual(draft["data"]["permission_scope"], "model_context")
        self.assertEqual(created, store.execute(self.owner, "eco", "create", draft, "legacy-queued"))
        data = created["item"]["data"]
        self.assertTrue(data["sensitive"])
        self.assertEqual(data["permission_scope"], "private")
        self.assertIsNone(data["embedding_reference"])

    def test_old_schema_dry_run_and_replay(self):
        before = self.source.read_bytes()
        self.assertEqual(self.run_import()["tasks"], 1)
        self.assertFalse(self.target.exists())
        self.assertEqual(self.run_import(True)["memory"], 1)
        self.assertEqual(self.run_import(True)["tasks"], 1)
        store = Store(self.target)
        memories = store.execute(self.owner, "eco", "list", {"kind": "memory"})
        self.assertEqual(memories["total"], 1)
        data = memories["items"][0]["data"]
        self.assertEqual(data["permission_scope"], "private")
        self.assertIsNone(data["embedding_reference"])
        self.assertEqual(data["origin"]["record_id"], "old-1")
        tasks = store.execute(self.owner, "eco", "list", {"kind": "tasks"})
        self.assertEqual(tasks["items"][0]["data"]["notes"], "合成任务")
        self.assertTrue(json.loads((self.target / "eco-alpha-import.json").read_bytes())["complete"])
        self.assertEqual(before, self.source.read_bytes())
        self.assertNotIn(b"fixture-not-to-copy", (self.target / "eco.sqlite3").read_bytes())
        with self.assertRaises(ValueError):
            migrate(self.source, self.target, "other-user", "test-copy", True)

    def test_changed_source_nonempty_target_and_wal_refused(self):
        self.target.mkdir()
        keep = self.target / "keep"
        keep.write_text("original")
        with self.assertRaises(ValueError):
            self.run_import(True)
        self.assertEqual(keep.read_text(), "original")
        self.target = self.base / "new-data"
        self.run_import(True)
        with closing(sqlite3.connect(self.source)) as db:
            db.execute("UPDATE memories SET content=?", ("测试修订",))
            db.commit()
        with self.assertRaises(ValueError):
            self.run_import(True)
        self.source.with_name(self.source.name + "-wal").write_bytes(b"synthetic-wal")
        with self.assertRaisesRegex(ValueError, "事务日志"):
            self.run_import()

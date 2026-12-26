"""Local regression cases for the preserved Cloud v5 diff."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from cryptography.fernet import Fernet

from backend.eco.memory_rules import apply_patch
from backend.eco.schemas import MemoryCreate
from backend.eco.service import memory_document, related_memories
from backend.eco.vector_index import MemoryVectorIndex, concept_features, embedding_reference
from backend.home_link import HomeLink
from backend.main import create_app
from home_node.client import private_write
from home_node.errors import StorageFault
from home_node.queue import MAX_ATTEMPTS, Outbox


class VectorTests(unittest.TestCase):
    def test_hidden_documents_cannot_affect_scores_or_ranks(self):
        visible = [{"id": "a", "group": "team", "text": "pump"},
                   {"id": "b", "group": "team", "content": "valve"}]
        mixed = visible + [{"id": "c", "group": "other", "text": "pump"}]
        for method in ("search", "search_lexical"):
            with self.subTest(method=method):
                expected = getattr(MemoryVectorIndex(visible), method)("pump valve", {"team"})
                actual = getattr(MemoryVectorIndex(mixed), method)("pump valve", {"team"})
                self.assertEqual(len(expected), 2)
                self.assertEqual(actual, expected)

    def test_only_exact_explicit_groups(self):
        index = MemoryVectorIndex([{"id": "none", "text": "pump"},
                                   {"id": "empty", "group": "", "text": "pump"},
                                   {"id": "part", "group": "pub", "text": "pump"},
                                   {"id": "ok", "group": "public", "text": "pump"}])
        for search in (index.search, index.search_lexical):
            with self.subTest(method=search.__name__):
                self.assertEqual([i for _, i in search("pump", {"public", ""})], ["ok"])
                self.assertEqual(search("pump", "public"), [])
                self.assertEqual(search("pump", None), [])
                self.assertEqual(search("pump", set()), [])

    def test_no_padding_or_negative_slicing(self):
        index = MemoryVectorIndex([{"id": i, "group": "g", "text": "pump"} for i in ("b", "a")])
        for search in (index.search, index.search_lexical):
            for query, k in (("", 2), ("xyz", 2), ("pump", -1), ("pump", 0)):
                with self.subTest(method=search.__name__, query=query, k=k):
                    self.assertEqual(search(query, {"g"}, top_k=k), [])
            self.assertEqual([i for _, i in search("pump", {"g"}, 1)], ["a"])

    def test_declared_concepts_and_chinese(self):
        self.assertNotIn("concept:valve", concept_features("aggregate"))
        index = MemoryVectorIndex([{"id": "a", "text": "booster", "group": "g"},
                                   {"id": "b", "text": "园艺日程", "group": "g"}])
        self.assertEqual([i for _, i in index.search("pump", {"g"})], ["a"])
        self.assertEqual([i for _, i in index.search("园艺", {"g"})], ["b"])


class PrivacyTests(unittest.TestCase):
    def test_reference_follows_current_content(self):
        doc = memory_document(MemoryCreate(content="pump", confirmed=True))
        self.assertEqual(doc["embedding_reference"], embedding_reference("pump"))
        changed = apply_patch("memory", {"data": doc, "revision": 1}, {"content": "valve"})
        self.assertEqual(changed["embedding_reference"], embedding_reference("valve"))
        private = apply_patch("memory", {"data": changed, "revision": 2}, {"tags": ["病历"]})
        self.assertIsNone(private["embedding_reference"])

    def test_protected_content_has_no_fingerprint(self):
        for fields in ({"sensitive": True}, {"tags": ["密码"]}, {"summary": "病历"},
                       {"summary": "ＴＯＫＥＮ：示例"}, {"summary": "Authorization: Bearer synthetic"},
                       {"type": "project", "project_ref": "example"}):
            with self.subTest(field=next(iter(fields))):
                doc = memory_document(MemoryCreate(content="pump", confirmed=True,
                                                   permission_scope="model_context", **fields))
                self.assertEqual(doc["permission_scope"], "private")
                self.assertIsNone(doc["embedding_reference"])

    def test_contract_matches_runtime(self):
        path = Path(__file__).resolve().parents[1] / "packages/contracts/openapi-v1.json"
        schemas = json.loads(path.read_text())["components"]["schemas"]
        runtime = create_app().openapi()["components"]["schemas"]
        for model, field in (("MemoryDoc", "embedding_reference"), ("NodeStatus", "dead")):
            with self.subTest(field=field):
                self.assertIn(field, runtime[model]["properties"])
                self.assertEqual(schemas[model]["properties"].get(field), runtime[model]["properties"][field])


class ContextTests(unittest.IsolatedAsyncioTestCase):
    async def test_recheck_legacy_metadata_before_model_context(self):
        async def rows(*args, **kwargs):
            for idx, fields in enumerate(({"tags": ["密钥"]}, {"summary": "病历"}, {})):
                yield {"id": str(idx), "updated_at": "2026", "data": {
                    "content": "pump", "type": "knowledge", "active": True,
                    "permission_scope": "model_context", **fields}}
        with patch("backend.eco.service.pages", rows):
            self.assertEqual(await related_memories(None, "owner", "pump", consent=True),
                             [{"id": "2", "content": "pump"}])


class QueueTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "data").mkdir()
        private_write(root / "key", Fernet.generate_key().decode())
        self.queue = Outbox(root / "data", root / "key")
        self.first = self.queue.add("a", {"key": "first"})["queue_id"]
        self.second = self.queue.add("a", {"key": "second"})["queue_id"]

    def exhaust(self):
        for i in range(MAX_ATTEMPTS):
            status = self.queue.fail("a", self.first, "NODE_TIMEOUT")
            if i + 1 < MAX_ATTEMPTS:
                self.assertEqual(status, "backoff")
                self.assertEqual(self.queue.head("a")["status"], "backoff")
                with self.queue.db(write=True) as db:
                    db.execute("UPDATE outbox SET next_retry_at=NULL WHERE queue_id=?", (self.first,))
        self.assertEqual(status, "dead")
        self.assertEqual(self.queue.head("a")["queue_id"], self.second)

    def test_dead_stays_nonblocking_after_expiry(self):
        self.exhaust()
        with self.queue.db(write=True) as db:
            db.execute("UPDATE outbox SET created_at='2000-01-01T00:00:00+00:00' WHERE queue_id=?",
                       (self.first,))
        self.queue.expire()
        with self.queue.db() as db:
            self.assertIsNone(db.execute("SELECT body FROM outbox WHERE queue_id=?", (self.first,)).fetchone()[0])
        self.assertEqual(self.queue.head("a")["queue_id"], self.second)
        self.assertEqual(self.queue.counts("a"), {"dead": 1, "pending": 1})

    def test_expiry_during_rpc_preserves_conflict_on_timeout(self):
        self.assertEqual(self.queue.head("a")["status"], "pending")
        with self.queue.db(write=True) as db:
            db.execute("UPDATE outbox SET created_at='2000-01-01T00:00:00+00:00' WHERE queue_id=?",
                       (self.first,))
        self.queue.expire()
        self.assertEqual(self.queue.fail("a", self.first, "NODE_TIMEOUT"), "conflict")
        self.assertEqual(self.queue.list("a")[0]["code"], "QUEUE_EXPIRED")
        self.queue.mark("a", self.first, "discarded")
        self.assertEqual(self.queue.head("a")["queue_id"], self.second)

    def test_status_exposes_only_owners_dead_count(self):
        self.exhaust()
        home = HomeLink(SimpleNamespace(storage_mode="remote", queue_enabled=False))
        home.outbox = self.queue
        self.assertEqual(home.status("a").get("dead"), 1)
        self.assertEqual(home.status("b").get("dead"), 0)

    def test_owner_can_discard_dead(self):
        self.exhaust()
        with self.assertRaises(StorageFault):
            self.queue.mark("b", self.first, "discarded")
        self.queue.mark("a", self.first, "discarded")
        self.assertEqual(self.queue.counts("a"), {"pending": 1})
        with self.queue.db() as db:
            self.assertIsNone(db.execute("SELECT body FROM outbox WHERE queue_id=?", (self.first,)).fetchone()[0])

    def test_node_error_does_not_persist_arbitrary_text(self):
        marker = "synthetic private detail"
        self.queue.fail("a", self.first, marker)
        self.queue.mark("a", self.second, "conflict", marker)
        self.assertEqual([r["code"] for r in self.queue.list("a")], ["NODE_ERROR", "NODE_ERROR"])
        self.assertNotIn(marker.encode(), self.queue.path.read_bytes())

"""Exercise queue transitions with a real SQLite file and deterministic RPC failures."""
import asyncio
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from cryptography.fernet import Fernet

from backend.home_link import HomeLink
from backend.main import create_app
from home_node.client import private_write
from home_node.errors import StorageFault
from home_node.queue import Outbox


class ReplayTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.data, self.key = root / "data", root / "key"
        self.data.mkdir()
        private_write(self.key, Fernet.generate_key().decode())
        self.queue = Outbox(self.data, self.key)
        self.first, self.second = [self.queue.add("owner", {"key": k})["queue_id"] for k in ("first", "second")]
        self.home = HomeLink(SimpleNamespace(storage_mode="remote", queue_enabled=False))
        self.home.outbox = self.queue

    def expire_first(self):
        with self.queue.db(write=True) as db:
            db.execute("UPDATE outbox SET created_at='2000-01-01T00:00:00+00:00' WHERE queue_id=?", (self.first,))
        self.queue.expire()
        with self.queue.db() as db:
            self.assertIsNone(db.execute("SELECT body FROM outbox WHERE queue_id=?", (self.first,)).fetchone()[0])

    def test_unknown_error_filtered_before_commit_and_on_legacy_read(self):
        marker = "private synthetic detail"
        self.queue.mark("owner", self.second, "conflict", marker)
        self.assertFalse(marker.encode() in self.queue.path.read_bytes(), "queue leaked raw node detail")
        self.queue.fail("owner", self.first, marker)
        self.assertFalse(marker.encode() in self.queue.path.read_bytes(), "queue leaked raw node detail")
        with self.queue.db(write=True) as db:
            db.execute("UPDATE outbox SET code=?", (marker,))
        self.assertEqual([row["code"] for row in self.home.queue_status("owner")], ["NODE_ERROR"] * 2)

    def test_legacy_schema_upgrade_and_backoff_survive_reopen(self):
        with self.queue.db(write=True) as db:
            db.execute("ALTER TABLE outbox DROP COLUMN attempts")
            db.execute("ALTER TABLE outbox DROP COLUMN next_retry_at")
        upgraded = Outbox(self.data, self.key)
        self.assertEqual(upgraded.head("owner")["command"], {"key": "first"})
        self.assertEqual(upgraded.fail("owner", self.first, "NODE_BUSY"), "backoff")
        reopened = Outbox(self.data, self.key)
        self.assertEqual(reopened.head("owner")["status"], "backoff")
        self.assertEqual(reopened.counts("owner"), {"pending": 2})
        self.assertEqual(reopened.list("owner")[0]["code"], "NODE_BUSY")
        with reopened.db() as db:
            row = db.execute("SELECT attempts,next_retry_at FROM outbox WHERE queue_id=?", (self.first,)).fetchone()
        self.assertEqual(row["attempts"], 1)
        self.assertIsNotNone(datetime.fromisoformat(row["next_retry_at"]).tzinfo)

    def test_dead_expiry_and_owner_discard(self):
        for attempt in range(5):
            state = self.queue.fail("owner", self.first, "NODE_TIMEOUT")
            self.assertEqual(state, "dead" if attempt == 4 else "backoff")
            if attempt != 4:
                self.assertEqual(self.queue.head("owner")["status"], "backoff")
                with self.queue.db(write=True) as db:
                    db.execute("UPDATE outbox SET next_retry_at=NULL WHERE queue_id=?", (self.first,))
        self.assertEqual(self.queue.head("owner")["queue_id"], self.second)
        self.expire_first()
        self.assertEqual(self.queue.head("owner")["queue_id"], self.second)
        self.assertEqual(self.home.status("owner")["dead"], 1)
        self.assertEqual(self.home.status("other")["dead"], 0)
        with self.assertRaises(StorageFault):
            self.queue.mark("other", self.first, "discarded")
        with self.assertRaises(StorageFault):
            self.queue.mark("owner", self.first, "synced")
        self.queue.mark("owner", self.first, "discarded")
        self.assertEqual(self.queue.counts("owner"), {"pending": 1})

    def test_expiry_wins_over_late_failures(self):
        self.assertEqual(self.queue.head("owner")["status"], "pending")
        self.expire_first()
        self.assertEqual(self.queue.fail("owner", self.first, "NODE_TIMEOUT"), "conflict")
        self.queue.mark("owner", self.first, "conflict", "REVISION_CONFLICT")
        self.assertEqual(self.queue.list("owner")[0]["code"], "QUEUE_EXPIRED")
        self.assertEqual(self.queue.head("owner")["status"], "conflict")
        self.queue.mark("owner", self.first, "discarded")
        self.assertEqual(self.queue.head("owner")["queue_id"], self.second)

    def test_timeout_crosses_ttl_before_sweeper(self):
        with self.queue.db(write=True) as db:
            db.execute("UPDATE outbox SET attempts=4,created_at='2000-01-01T00:00:00+00:00' WHERE queue_id=?",
                       (self.first,))
        self.assertEqual(self.queue.fail("owner", self.first, "NODE_TIMEOUT"), "conflict")
        self.assertEqual(self.queue.list("owner")[0]["code"], "QUEUE_EXPIRED")

    async def test_flush_skips_exhausted_but_stops_on_business_conflict(self):
        peer = SimpleNamespace(wake=asyncio.Event())
        self.home.peers["owner"] = peer
        with self.queue.db(write=True) as db:
            db.execute("UPDATE outbox SET attempts=4 WHERE queue_id=?", (self.first,))
        errors = [StorageFault(429, "NODE_BUSY", "busy"), StorageFault(409, "REVISION_CONFLICT", "revision")]
        self.home.rpc = AsyncMock(side_effect=errors)
        with patch.object(peer.wake, "wait", side_effect=lambda: self.home.peers.clear()):
            await asyncio.wait_for(self.home.flush("owner", peer), timeout=2)
        self.assertEqual(self.home.rpc.await_count, 2)
        self.assertEqual(self.queue.counts("owner"), {"dead": 1, "conflict": 1})
        self.assertEqual(self.queue.list("owner")[1]["code"], "REVISION_CONFLICT")

    def test_contract_matches_queue_and_reference(self):
        path = Path(__file__).resolve().parents[1] / "packages/contracts/openapi-v1.json"
        saved = json.loads(path.read_text())["components"]["schemas"]
        runtime = create_app().openapi()["components"]["schemas"]
        for model, field in (("NodeStatus", "dead"), ("MemoryDoc", "embedding_reference")):
            self.assertEqual(saved[model]["properties"][field], runtime[model]["properties"][field])

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from scripts.backup_core import OpsError, create_backup, restore_backup, verify_backup


class ColdSnapshotTests(unittest.TestCase):
    def test_read_only_wal_sidecar_and_integrity(self):
        with tempfile.TemporaryDirectory() as place:
            root = Path(place)
            data = root / "data"
            data.mkdir()
            with closing(sqlite3.connect(data / "control.sqlite3")) as db, db:
                db.execute("PRAGMA journal_mode=WAL")
                db.execute("PRAGMA user_version=1")
                db.execute("CREATE TABLE fixture (value TEXT)")
                db.execute("INSERT INTO fixture VALUES ('original')")
            src = create_backup(data, root / "backup", version="test", commit="fixture")
            restore_backup(src, root / "restored")
            with closing(sqlite3.connect(root / "restored/control.sqlite3")) as restored:
                self.assertEqual(restored.execute("SELECT value FROM fixture").fetchone()[0], "original")
            with self.assertRaisesRegex(OpsError, "新目录"):
                restore_backup(src, root / "restored")
            (src / "payload/control.sqlite3").write_bytes(b"corrupt")
            with self.assertRaisesRegex(OpsError, "文件校验失败"):
                verify_backup(src)

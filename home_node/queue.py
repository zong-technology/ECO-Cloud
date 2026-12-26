"""云端有界暂存。在同一用户的头部冲突解决前，后续写入保持原顺序。"""
import hashlib
import json
import os
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from cryptography.fernet import Fernet, InvalidToken

from .errors import StorageFault
from .records import digest, encode, now

MAX_ENTRIES = 256
MAX_TOTAL_BYTES = 4 * 1024 * 1024
TTL = timedelta(days=1)
MAX_ATTEMPTS = 5
BACKOFF_BASE_SECONDS = 30
BACKOFF_CAP_SECONDS = 1800

# Only protocol codes belong in plaintext queue metadata, never free-form node replies.
QUEUE_CODES = frozenset({
    "NODE_BUSY", "NODE_TIMEOUT", "NODE_OFFLINE", "NODE_ERROR", "NODE_STORAGE_ERROR",
    "RESULT_SIZE", "SCHEMA_MISSING", "INVALID_OPERATION", "RECORD_NOT_FOUND", "RECORD_GONE",
    "ID_CONFLICT", "IDEMPOTENCY_CONFLICT", "REVISION_CONFLICT", "GRANT_CHANGED", "PROJECT_IN_USE",
    "DUPLICATE_MEMORY", "MEMORY_CONFLICT", "OCCURRENCE_CHANGED", "EMPTY_PATCH", "INVALID_ECO_KIND",
    "INVALID_ECO_RECORD", "RETRY_EXHAUSTED", "QUEUE_EXPIRED", "QUEUE_KEY_MISMATCH",
})


def queue_code(code):
    return code if code is None or code in QUEUE_CODES else "NODE_ERROR"


class Outbox:
    def __init__(self, directory, key_file):
        self.path = Path(directory) / "queue.sqlite3"
        key_file = Path(key_file).resolve()
        if key_file.is_relative_to(self.path.parent.resolve()):
            raise ValueError("ECO_QUEUE_KEY_FILE 需要位于数据备份目录之外")
        if os.name == "posix" and key_file.stat().st_mode & 0o077:
            raise ValueError("队列密钥文件须限定为所属用户可读")
        self.cipher = Fernet(key_file.read_bytes().strip())
        with self.db(write=True) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS outbox(
                seq INTEGER PRIMARY KEY, queue_id TEXT UNIQUE NOT NULL, owner TEXT NOT NULL,
                keyhash TEXT NOT NULL, fingerprint TEXT NOT NULL, body BLOB,
                created_at TEXT NOT NULL, status TEXT NOT NULL, code TEXT,
                UNIQUE(owner,keyhash))""")
            db.execute("CREATE INDEX IF NOT EXISTS outbox_head ON outbox(owner,status,seq)")
            db.execute("CREATE TABLE IF NOT EXISTS cache_preferences(owner TEXT PRIMARY KEY,enabled INTEGER NOT NULL)")
            # 退避重试/死信列（存量库迁移，幂等）。
            cols = {row["name"] for row in db.execute("PRAGMA table_info(outbox)")}
            if "attempts" not in cols:
                db.execute("ALTER TABLE outbox ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0")
            if "next_retry_at" not in cols:
                db.execute("ALTER TABLE outbox ADD COLUMN next_retry_at TEXT")
        if os.name == "posix":
            self.path.chmod(0o600)

    @contextmanager
    def db(self, write=False):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA secure_delete=ON")
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db

    def preference(self, owner):
        with self.db() as db:
            row = db.execute("SELECT enabled FROM cache_preferences WHERE owner=?", (owner,)).fetchone()
        return row is None or bool(row["enabled"])

    def set_preference(self, owner, enabled):
        with self.db(write=True) as db:
            db.execute("INSERT INTO cache_preferences VALUES(?,?) ON CONFLICT(owner) DO UPDATE SET enabled=excluded.enabled",
                       (owner, int(enabled)))
        return {"enabled": enabled}

    def add(self, owner, command):
        key = command.get("key")
        if not key:
            raise StorageFault(422, "QUEUE_KEY_REQUIRED", "离线排队需要稳定的幂等标识")
        if len(encode(command).encode()) > 48 * 1024:
            raise StorageFault(413, "QUEUE_ITEM_SIZE", "待同步操作超出单项大小限制")
        keyhash = hashlib.sha256(key.encode()).hexdigest()
        fingerprint = digest(command)
        with self.db(write=True) as db:
            pref = db.execute("SELECT enabled FROM cache_preferences WHERE owner=?", (owner,)).fetchone()
            if pref and not pref["enabled"]:
                raise StorageFault(503, "CACHE_DISABLED", "用户已禁用云端临时缓存")
            row = db.execute("SELECT * FROM outbox WHERE owner=? AND keyhash=?", (owner, keyhash)).fetchone()
            if row:
                if row["fingerprint"] != fingerprint:
                    raise StorageFault(409, "IDEMPOTENCY_CONFLICT", "幂等标识已用于其他内容")
                if row["status"] != "pending":
                    raise StorageFault(409, "QUEUE_DECIDED", "此暂存条目已有处理结果，请查询同步记录")
                return {"queued": True, "queue_id": row["queue_id"], "status": "pending"}
            encrypted = self.cipher.encrypt(encode(command).encode())
            usage = db.execute("SELECT COUNT(*) AS n,COALESCE(SUM(length(body)),0) AS sz FROM outbox WHERE body IS NOT NULL").fetchone()
            if usage["n"] >= MAX_ENTRIES or usage["sz"] + len(encrypted) > MAX_TOTAL_BYTES:
                raise StorageFault(507, "QUEUE_FULL", "云端暂存已满，本次写入未排队")
            queue_id = uuid4().hex
            db.execute("""INSERT INTO outbox(queue_id,owner,keyhash,fingerprint,body,created_at,status)
                       VALUES(?,?,?,?,?,?,'pending')""", (queue_id, owner, keyhash, fingerprint, encrypted, now()))
        return {"queued": True, "queue_id": queue_id, "status": "pending"}

    def head(self, owner):
        with self.db(write=True) as db:
            row = db.execute("SELECT * FROM outbox WHERE owner=? AND status IN ('pending','conflict') ORDER BY seq LIMIT 1",
                             (owner,)).fetchone()
            if not row:
                return None
            if datetime.fromisoformat(row["created_at"]) < datetime.now(UTC) - TTL:
                db.execute("UPDATE outbox SET body=NULL,status='conflict',code='QUEUE_EXPIRED' WHERE queue_id=?", (row["queue_id"],))
                return {"status": "conflict", "queue_id": row["queue_id"]}
            if row["status"] == "conflict":
                return {"status": "conflict", "queue_id": row["queue_id"]}
            if row["next_retry_at"] and datetime.fromisoformat(row["next_retry_at"]) > datetime.now(UTC):
                return {"status": "backoff", "queue_id": row["queue_id"],
                        "next_retry_at": row["next_retry_at"]}
            try:
                command = json.loads(self.cipher.decrypt(row["body"]))
            except (InvalidToken, ValueError):
                db.execute("UPDATE outbox SET status='conflict',code='QUEUE_KEY_MISMATCH' WHERE queue_id=?", (row["queue_id"],))
                return {"status": "conflict", "queue_id": row["queue_id"]}
        return {"status": "pending", "queue_id": row["queue_id"], "command": command}

    def fail(self, owner, queue_id, code=None):
        """记录一次可重试失败：指数退避；达上限落死信（status='dead'，
        正文保留供人工处理，不再阻塞队列头部）。返回新状态。"""
        code = queue_code(code)
        with self.db(write=True) as db:
            row = db.execute("SELECT attempts,status,code FROM outbox WHERE owner=? AND queue_id=?",
                             (owner, queue_id)).fetchone()
            # The periodic expiry task can clear a pending body while the RPC is in flight.
            if row and row["status"] == "conflict" and row["code"] == "QUEUE_EXPIRED":
                return "conflict"
            if not row or row["status"] != "pending":
                raise StorageFault(404, "QUEUE_ENTRY_MISSING", "未找到本人待处理的条目")
            attempts = row["attempts"] + 1
            if attempts >= MAX_ATTEMPTS:
                db.execute("UPDATE outbox SET status='dead',code=?,attempts=?,next_retry_at=NULL WHERE queue_id=?",
                           (code or "RETRY_EXHAUSTED", attempts, queue_id))
                return "dead"
            delay = min(BACKOFF_BASE_SECONDS * 2 ** (attempts - 1), BACKOFF_CAP_SECONDS)
            retry_at = (datetime.now(UTC) + timedelta(seconds=delay)).isoformat(timespec="microseconds")
            db.execute("UPDATE outbox SET attempts=?,next_retry_at=?,code=? WHERE queue_id=?",
                       (attempts, retry_at, code, queue_id))
            return "backoff"

    def counts(self, owner):
        with self.db() as db:
            rows = db.execute("SELECT status,COUNT(*) n FROM outbox WHERE owner=? AND status IN ('pending','conflict','dead') GROUP BY status",
                              (owner,)).fetchall()
        return {row["status"]: row["n"] for row in rows}

    def expire(self):
        cutoff = (datetime.now(UTC) - TTL).isoformat(timespec="microseconds")
        with self.db(write=True) as db:
            # 保留顺序标记供本人决定；过期正文立即销毁。
            db.execute("""UPDATE outbox SET body=NULL,code='QUEUE_EXPIRED',
                       status=CASE WHEN status='dead' THEN 'dead' ELSE 'conflict' END
                       WHERE created_at<? AND body IS NOT NULL""", (cutoff,))

    def mark(self, owner, queue_id, status, code=None):
        with self.db(write=True) as db:
            changed = db.execute("""UPDATE outbox SET status=?,code=?,body=CASE WHEN ?='conflict' THEN body ELSE NULL END
                            WHERE owner=? AND queue_id=? AND (status IN ('pending','conflict')
                            OR (status='dead' AND ?='discarded'))""",
                                 (status, queue_code(code), status, owner, queue_id, status)).rowcount
            if not changed:
                raise StorageFault(404, "QUEUE_ENTRY_MISSING", "未找到本人待处理的条目")
            db.execute("""DELETE FROM outbox WHERE seq IN (SELECT seq FROM outbox WHERE owner=?
                       AND status IN ('discarded','synced') ORDER BY seq DESC LIMIT -1 OFFSET 128)""", (owner,))

    def list(self, owner):
        with self.db() as db:
            rows = db.execute("SELECT queue_id,status,created_at,code FROM outbox WHERE owner=? ORDER BY seq",
                              (owner,))
            return [dict(row, code=queue_code(row["code"])) for row in rows]

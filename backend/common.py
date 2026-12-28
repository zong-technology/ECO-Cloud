from __future__ import annotations

import os
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, ConfigDict

from backend.clock import utc_now

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / "VERSION").read_text().strip()


def now() -> str:
    return utc_now().isoformat(timespec="milliseconds")


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = self.status_code = status
        self.code = code
        self.message = message


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


@dataclass
class Config:
    data_dir: Path = field(
        default_factory=lambda: Path(os.environ.get("ECO_DATA_DIR", "./state"))
    )
    storage_mode: str = field(
        default_factory=lambda: os.getenv("ECO_STORAGE_MODE", "local")
    )
    database_url: str | None = field(
        default_factory=lambda: os.getenv("DATABASE_URL") or None
    )
    queue_enabled: bool = field(
        default_factory=lambda: (
            os.getenv("ECO_QUEUE_ENABLED", "false").lower() in {"true", "1"}
        )
    )
    max_body: int = 6 * 1024 * 1024
    rate_limit: int = 240
    max_concurrency: int = 32

    def __post_init__(self):
        self.data_dir = Path(self.data_dir).resolve()
        if self.storage_mode not in {"local", "remote"}:
            raise ValueError("ECO_STORAGE_MODE 必须为 local 或 remote")
        if self.database_url and self.storage_mode == "remote":
            raise ValueError("远端节点模式应在 Home Node 上配置业务数据库")


def open_control(config: Config):
    db = sqlite3.connect(config.data_dir / "control.sqlite3", timeout=5)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


@contextmanager
def control(config: Config, *, write=False):
    with closing(open_control(config)) as db:
        with db:
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db


def init_control(config):
    config.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    with control(config) as db:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version not in (0, 1):
            raise RuntimeError(f"控制库版本 {version} 与本发行版不兼容")
        db.execute("PRAGMA journal_mode=WAL")
        if version == 0:
            schema = (ROOT / "database/migrations/control_001.sql").read_text()
            db.executescript(
                "BEGIN IMMEDIATE;\n" + schema + "\nPRAGMA user_version=1; COMMIT;"
            )
        db.executescript((ROOT / "database/migrations/device_telemetry_001.sql").read_text())
        db.executescript((ROOT / "database/migrations/deskbox_backup_001.sql").read_text())
        db.executescript((ROOT / "database/migrations/deskbox_worker_001.sql").read_text())
        db.executescript((ROOT / "database/migrations/session_refresh_001.sql").read_text())
    if os.name == "posix":
        (config.data_dir / "control.sqlite3").chmod(0o600)


def audit(db, action, owner=None, target=None, request_id=None, status=200):
    row = db.execute(
        "INSERT INTO audit(at,owner_id,action,target,request_id,status) VALUES(?,?,?,?,?,?)",
        (now(), owner, action, target, request_id, status),
    )
    if row.lastrowid % 128 == 0:
        db.execute("DELETE FROM audit WHERE seq<=?", (row.lastrowid - 20000,))


def publish(request, owner_id, topic, record_id=None):
    event = {
        "version": 1,
        "event_id": uuid4().hex,
        "type": topic,
        "id": record_id,
        "at": now(),
    }
    for channel in tuple(request.app.state.listeners.get(owner_id, ())):
        if channel.full():
            channel.get_nowait()
        channel.put_nowait(event)

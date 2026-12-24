"""短事务、参数化查询；SQLite 开发库与 PostgreSQL 使用同一套业务迁移。"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .errors import StorageFault

SCHEMA_VERSION = 1
SCHEMAS = {"eco": "eco_data", "deskbox": "deskbox_data"}
MIGRATIONS = Path(__file__).resolve().parents[1] / "database/migrations/business"


class Transaction:
    def __init__(self, conn, postgres):
        self.conn = conn
        self.postgres = postgres

    def execute(self, sql, values=()):
        if self.postgres:
            sql = sql.replace("?", "%s")
        return self.conn.execute(sql, values)


class Database:
    def __init__(self, directory, url=None):
        self.directory = Path(directory)
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.url = url
        self.postgres = bool(url)
        if url and not url.startswith(("postgres://", "postgresql://")):
            raise ValueError("DATABASE_URL 应使用 PostgreSQL DSN，SQLite 模式留空")
        for domain in SCHEMAS:
            self._migrate(domain)

    @contextmanager
    def transaction(self, domain, user_id=None, *, write=False, migrating=False):
        schema = SCHEMAS[domain]
        if self.postgres:
            import psycopg
            from psycopg.rows import dict_row

            conn = psycopg.connect(self.url, row_factory=dict_row, connect_timeout=5)
        else:
            conn = sqlite3.connect(self.directory / f"{domain}.sqlite3", timeout=5)
            conn.row_factory = sqlite3.Row
        try:
            tx = Transaction(conn, self.postgres)
            if self.postgres:
                if migrating:
                    tx.execute("SELECT pg_advisory_xact_lock(hashtextextended(?, 0))", ("eco-cloud-schema/" + schema,))
                    tx.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
                tx.execute(f"SET LOCAL search_path TO {schema}, pg_catalog")
                tx.execute("SET LOCAL statement_timeout = '10s'")
                if write and user_id:
                    tx.execute("SELECT pg_advisory_xact_lock(hashtextextended(?, 0))", (schema + "/" + user_id,))
            else:
                tx.execute("PRAGMA secure_delete=ON")
                tx.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield tx
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _migrate(self, domain):
        with self.transaction(domain, write=True, migrating=True) as tx:
            tx.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, digest TEXT NOT NULL)")
            applied = {r["version"]: r["digest"] for r in tx.execute("SELECT * FROM schema_migrations")}
            if applied and sorted(applied) != list(range(1, max(applied) + 1)):
                raise RuntimeError("业务数据库迁移记录不连续")
            if applied and max(applied) > SCHEMA_VERSION:
                raise RuntimeError("业务数据库版本高于此程序")
            import hashlib
            for path in sorted(MIGRATIONS.glob("*.sql")):
                version = int(path.name.split("_", 1)[0])
                raw = path.read_bytes()
                digest = hashlib.sha256(raw).hexdigest()
                if version in applied:
                    if applied[version] != digest:
                        raise RuntimeError("业务数据库迁移文件与安装记录不一致")
                    continue
                # 迁移只含独立 DDL；每个文件在同一数据库事务内执行。
                for statement in raw.decode("utf-8").split(";"):
                    if statement.strip():
                        tx.execute(statement)
                tx.execute("INSERT INTO schema_migrations VALUES(?,?)", (version, digest))
            version = tx.execute("SELECT MAX(version) AS version FROM schema_migrations").fetchone()["version"]
            if version != SCHEMA_VERSION:
                raise StorageFault(503, "SCHEMA_MISSING", "业务数据库迁移文件不完整")

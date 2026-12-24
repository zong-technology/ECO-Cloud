"""Import a checkpointed ECO Alpha database copy into an isolated Home Node directory."""
import argparse
import hashlib
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from pydantic import TypeAdapter, ValidationError

from home_node.errors import StorageFault
from home_node.store import Store
from .schemas import LegacyOrigin, MemoryCreate, RecordId, TaskData
from .service import memory_document

KINDS = {"episode": "life_event", "fact": "long_term", "preference": "preference",
         "task": "task", "system": "long_term"}
ID = TypeAdapter(RecordId)
MARKER = "eco-alpha-import.json"


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_source(path):
    if not path.is_file():
        raise ValueError("未找到旧版 SQLite 副本")
    if any(p.exists() and p.stat().st_size for p in (Path(str(path) + "-wal"), Path(str(path) + "-journal"))):
        raise ValueError("源副本仍有事务日志，请提供由 SQLite backup API 生成的一致副本")
    db = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 128 * 1024 * 1024)
        if db.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok":
            raise ValueError("旧数据库完整性检查失败")
        actual = {r["name"]: r["type"] for r in db.execute(
            "SELECT name,type FROM sqlite_master WHERE name IN ('memories','tasks')")}
        if actual.get("memories") != "table" or actual.get("tasks", "table") != "table":
            raise ValueError("未找到受支持的 ECO Alpha 记忆表")
    except BaseException:
        db.close()
        raise
    return db


def origin(row, namespace, source):
    return LegacyOrigin(namespace=namespace, record_id=row["id"], source=source, created_at=row["created_at"],
                        updated_at=row["updated_at"]).model_dump(mode="json")


def records(connection, namespace):
    for row in connection.execute("""
        SELECT id,kind,content,source,importance,confidence,sensitivity,active,created_at,updated_at
        FROM memories ORDER BY id
    """):
        kind = KINDS.get(row["kind"])
        if not kind:
            raise ValueError("发现未登记的旧版记忆类型")
        body = MemoryCreate(type=kind, content=row["content"], confirmed=True, active=bool(row["active"]),
                            importance=row["importance"], confidence=row["confidence"],
                            sensitive=row["sensitivity"] != "normal")
        yield "memory", row["id"], memory_document(body, origin(row, namespace, row["source"]))

    columns = {row["name"] for row in connection.execute("PRAGMA table_info(tasks)")}
    if not columns:
        return
    required = {"id", "title", "notes", "due_on", "completed_at", "created_at", "updated_at"}
    if not required <= columns:
        raise ValueError("旧版待办表的必备字段不完整")
    optional = {"remind_at", "reminded_at", "reminder_repeat", "reminder_timezone", "reminder_paused"}
    # Column identifiers come from these constant whitelists.
    query = "SELECT " + ",".join(sorted(required | (optional & columns))) + " FROM tasks ORDER BY id"
    for item in connection.execute(query):
        row = dict(item)
        task = TaskData(title=row["title"], notes=row["notes"], due_on=row["due_on"],
                        completed=row["completed_at"] is not None, remind_at=row.get("remind_at"),
                        repeat=row.get("reminder_repeat"), timezone=row.get("reminder_timezone"),
                        paused=bool(row.get("reminder_paused")))
        document = task.model_dump(mode="json", by_alias=True)
        document.update(source="eco_alpha", origin=origin(row, namespace, "tasks"), last_ack_at=row.get("reminded_at"))
        yield "tasks", row["id"], document


def migrate(source: Path, target: Path, owner_id: str, namespace: str, apply: bool = False):
    """A partial run may resume only with the same database snapshot, namespace and account."""
    ID.validate_python(owner_id)
    ID.validate_python(namespace)
    source, target = source.resolve(), target.resolve()
    if target == source or target in source.parents:
        raise ValueError("导入目标必须与原始数据库独立")
    with closing(read_source(source)) as connection:
        fingerprint = file_digest(source)
        identity = {"format": 1, "source_sha256": fingerprint, "owner_id": owner_id, "namespace": namespace}
        report = {"memory": 0, "tasks": 0, "coalesced": 0, "applied": apply, **identity}
        marker = target / MARKER
        if target.exists():
            if not target.is_dir():
                raise ValueError("目标需为独立目录")
            if marker.exists():
                previous = json.loads(marker.read_bytes())
                if any(previous.get(k) != v for k, v in identity.items()):
                    raise ValueError("目标已有其他导入批次，请使用新目录")
            elif any(target.iterdir()):
                raise ValueError("目标必须为空目录或同一来源已标记的导入目录")
        store = None
        if apply:
            target.mkdir(mode=0o700, parents=True, exist_ok=True)
            if not marker.exists():
                with marker.open("x", encoding="utf-8") as stream:
                    json.dump({**identity, "complete": False}, stream)
            store = Store(target)
        for kind, old_id, data in records(connection, namespace):
            stable_id = hashlib.sha256(f"{namespace}\0{kind}\0{old_id}".encode()).hexdigest()
            if store:
                response = store.execute(owner_id, "eco", "create", {"kind": kind, "id": stable_id, "data": data},
                                         key="legacy-" + stable_id)
                if response["item"]["id"] != stable_id:
                    report["coalesced"] += 1
            report[kind] += 1
        if file_digest(source) != fingerprint:
            raise ValueError("导入过程中源副本发生变化，请从新的稳定副本重新开始")
        if store:
            temporary = target / (MARKER + "." + uuid4().hex)
            with temporary.open("x", encoding="utf-8") as stream:
                json.dump({**report, "complete": True}, stream, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, marker)
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="旧库已检查点的只读副本")
    parser.add_argument("--target", type=Path, required=True, help="独立空目录")
    parser.add_argument("--owner-id", required=True, help="已授权目标用户的稳定 ID")
    parser.add_argument("--namespace", required=True, help="本次来源的稳定非敏感名称")
    parser.add_argument("--apply", action="store_true", help="执行导入，默认只校验")
    try:
        result = migrate(**vars(parser.parse_args()))
    except ValidationError:
        parser.exit(2, "旧数据中有不符合 v1 约束的字段，导入未完成\n")
    except (sqlite3.Error, OSError, ValueError, StorageFault) as err:
        parser.exit(2, f"导入未完成：{err}\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()

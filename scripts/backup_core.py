"""ECO 数据备份格式 1。仅在已隔离的目录生成和验证快照。"""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

TIERS = ("daily", "weekly", "monthly", "manual", "upgrade", "schema", "migration")
SQLITE_SUFFIXES = {".sqlite", ".sqlite3", ".db"}
FORMAT = "eco-cloud/data-v1"


class OpsError(RuntimeError):
    pass


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def encoded(value):
    return (json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode()


def private_write(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
        file.write(data)


def safe_name(name):
    value = PurePosixPath(name)
    if (not name or value.is_absolute() or str(value) != name or ".." in value.parts
            or ":" in name or "\\" in name or "\x00" in name):
        raise OpsError("备份条目路径无效")
    return value


def separate(a, b):
    a, b = a.resolve(), b.resolve()
    if a == b or a.is_relative_to(b) or b.is_relative_to(a):
        raise OpsError("源与目标必须位于不同目录树")


def payload_paths(root):
    for item in sorted(root.rglob("*")):
        if item.is_symlink() or not (item.is_file() or item.is_dir()):
            raise OpsError("资料目录包含链接或特殊文件")
        if item.is_file():
            yield item


def database_path(rel):
    return (len(rel.parts) == 1 and rel.suffix.lower() in SQLITE_SUFFIXES
            or bool(re.fullmatch(r"deskbox-vault/[0-9a-f]{64}\.sqlite3", rel.as_posix())))


def inventory(root):
    """只选数据库、受管附件与运维回执。密钥和真实配置有独立通道。"""
    if not root.is_dir() or root.is_symlink():
        raise OpsError("数据目录无效")
    selected = []
    for item in sorted(root.iterdir()):
        if item.suffix.lower() in SQLITE_SUFFIXES:
            if item.is_symlink() or not item.is_file():
                raise OpsError("数据库文件无效")
            selected.append(item)
    vault = root / "deskbox-vault"
    if vault.exists() or vault.is_symlink():
        if vault.is_symlink() or not vault.is_dir():
            raise OpsError("资料备份库目录无效")
        selected.extend(file for file in payload_paths(vault) if database_path(file.relative_to(root)))
    pairing = root / "node-pairing.json"
    if pairing.exists() or pairing.is_symlink():
        if pairing.is_symlink() or not pairing.is_file():
            raise OpsError("配对归属记录无效")
        selected.append(pairing)
    for name in ("files", "operations"):
        directory = root / name
        if directory.exists() or directory.is_symlink():
            if directory.is_symlink() or not directory.is_dir():
                raise OpsError("资料目录无效")
            selected.extend(payload_paths(directory))
    return selected


def fingerprint(root, files):
    # 侦测文件集合变化，同时纳入 WAL / rollback journal 变化。
    observed = list(files)
    for file in files:
        if database_path(file.relative_to(root)):
            for suffix in ("-wal", "-journal"):
                sidecar = Path(str(file) + suffix)
                # SQLite 打开只读 WAL 库也会新建零字节日志。它没有可提交的帧。
                if sidecar.is_file() and (suffix != "-wal" or sidecar.stat().st_size > 0):
                    observed.append(sidecar)
    return [(str(file.relative_to(root)), st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
            for file in observed if (st := file.stat())]


def sqlite_uri(path, immutable=False):
    return path.resolve().as_uri() + "?mode=ro" + ("&immutable=1" if immutable else "")


def inspect_sqlite(path):
    with closing(sqlite3.connect(sqlite_uri(path, True), uri=True)) as connection:
        if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise OpsError("SQLite 完整性检查失败")
        report = {"user_version": connection.execute("PRAGMA user_version").fetchone()[0]}
        if connection.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='schema_migrations'").fetchone():
            report["schema_migrations"] = [list(row) for row in connection.execute(
                "SELECT version,digest FROM schema_migrations ORDER BY version")]
        return report


def mirror_sqlite(source, target):
    with closing(sqlite3.connect(sqlite_uri(source), uri=True, timeout=5)) as original, closing(sqlite3.connect(target)) as copy:
        original.backup(copy, pages=128)
    return inspect_sqlite(target)


def check_space(parent, size):
    while not parent.exists():
        parent = parent.parent
    if shutil.disk_usage(parent).free < size + 1024 * 1024:
        raise OpsError("可用空间不足")
    if not os.access(parent, os.W_OK):
        raise OpsError("目标目录不可写")


def verify_backup(directory):
    root = Path(directory)
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file() or manifest_path.is_symlink():
        raise OpsError("缺少受支持的备份清单")
    manifest = json.loads(manifest_path.read_text())
    if (manifest.get("format") != FORMAT or manifest.get("validation_result") != "passed"
            or manifest.get("tier") not in TIERS or not isinstance(manifest.get("backup_id"), str)):
        raise OpsError("备份格式或验证状态无效")
    try:
        uuid.UUID(manifest["backup_id"])
    except ValueError as error:
        raise OpsError("备份编号无效") from error
    payload = root / "payload"
    if not payload.is_dir() or payload.is_symlink() or root.is_symlink():
        raise OpsError("备份载荷目录无效")
    names = {str(file.relative_to(payload).as_posix()) for file in payload_paths(payload)}
    checks = manifest.get("checksums", {})
    files = manifest.get("file_list", [])
    if not isinstance(files, list) or len(files) != len(set(files)) or names != set(files) or names != set(checks):
        raise OpsError("备份文件清单不匹配")
    db_names = set()
    size = 0
    for name in sorted(names):
        rel = safe_name(name)
        if database_path(rel):
            db_names.add(name)
        elif not (rel.parts[0] in {"files", "operations"} and len(rel.parts) >= 2 or name in {"postgres.dump", "node-pairing.json"}):
            raise OpsError("备份包含未授权的资料类别")
        file = payload / rel
        if digest(file) != checks[name]:
            raise OpsError("文件校验失败")
        size += file.stat().st_size
        if name in db_names and inspect_sqlite(file) != manifest["database_version"].get(name):
            raise OpsError("快照数据库版本不匹配")
    if not db_names and "postgres.dump" not in names and not any(n.startswith("files/") for n in names):
        raise OpsError("备份中没有业务数据库或附件")
    if size != manifest["backup_size"]:
        raise OpsError("备份大小不匹配")
    return manifest


def receipt(data_dir, manifest, action):
    safe = {k: manifest[k] for k in ("backup_id", "application_version", "database_version",
                                      "source_commit", "backup_size", "validation_result", "tier")}
    safe.update(action=action, timestamp=now())
    dest = data_dir / "operations"
    if dest.is_symlink():
        raise OpsError("运维回执目录不可用")
    private_write(dest / (uuid.uuid4().hex + ".json"), encoded(safe))


def create_backup(data_dir, store, *, version, commit, tier="manual", pg_dump=None):
    data_dir, store = Path(data_dir).resolve(), Path(store).resolve()
    separate(data_dir, store)
    if tier not in TIERS:
        raise OpsError("备份类别无效")
    files = inventory(data_dir)
    before = fingerprint(data_dir, files)
    check_space(store, sum(f.stat().st_size for f in files))
    store.mkdir(mode=0o700, parents=True, exist_ok=True)
    backup_id = str(uuid.uuid4())
    final = store / backup_id
    stage = Path(tempfile.mkdtemp(prefix=".pending-", dir=store))
    try:
        payload = stage / "payload"
        payload.mkdir(mode=0o700)
        db_versions = {}
        for original in files:
            rel = original.relative_to(data_dir)
            target = payload / rel
            target.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
            if database_path(rel):
                db_versions[rel.as_posix()] = mirror_sqlite(original, target)
            else:
                shutil.copyfile(original, target)
            target.chmod(0o600)
        if pg_dump:
            db_versions["postgres.dump"] = pg_dump(payload / "postgres.dump")
        if fingerprint(data_dir, inventory(data_dir)) != before:
            raise OpsError("快照期间数据发生变动，请在写入者停止后重试")
        paths = list(payload_paths(payload))
        checks = {p.relative_to(payload).as_posix(): digest(p) for p in paths}
        manifest = {"format": FORMAT, "backup_id": backup_id, "timestamp": now(), "tier": tier,
                    "application_version": version, "source_commit": commit, "database_version": db_versions,
                    "file_list": sorted(checks), "checksums": checks,
                    "backup_size": sum(p.stat().st_size for p in paths), "validation_result": "passed"}
        private_write(stage / "manifest.json", encoded(manifest))
        verify_backup(stage)
        stage.rename(final)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    receipt(data_dir, manifest, "backup")
    return final


def restore_backup(backup, destination, pg_restore=None):
    backup, dest = Path(backup).resolve(), Path(destination).absolute()
    separate(backup, dest)
    if dest.is_symlink() or dest.exists():
        raise OpsError("恢复目标必须是尚未创建的新目录")
    manifest = verify_backup(backup)
    has_pg = "postgres.dump" in manifest["file_list"]
    if has_pg and pg_restore is None:
        raise OpsError("含 PostgreSQL 的备份须指定独立新数据库")
    check_space(dest.parent, manifest["backup_size"])
    dest.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".restore-", dir=dest.parent))
    try:
        for name in manifest["file_list"]:
            if name == "postgres.dump":
                continue
            original = backup / "payload" / name
            target = stage / safe_name(name)
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            shutil.copyfile(original, target)
            target.chmod(0o600)
            if digest(target) != manifest["checksums"][name]:
                raise OpsError("恢复后校验失败")
        if has_pg:
            if digest(backup / "payload/postgres.dump") != manifest["checksums"]["postgres.dump"]:
                raise OpsError("恢复前 PostgreSQL 校验失败")
            pg_restore(backup / "payload/postgres.dump")
        receipt(stage, manifest, "restore")
        if dest.exists() or dest.is_symlink():
            raise OpsError("恢复目标已被另一任务占用")
        stage.rename(dest)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    return manifest


def replicate(backup, target):
    source, store = Path(backup).resolve(), Path(target).resolve()
    separate(source.parent, store)
    manifest = verify_backup(source)
    check_space(store, manifest["backup_size"])
    store.mkdir(mode=0o700, parents=True, exist_ok=True)
    if store.stat().st_dev == source.stat().st_dev:
        raise OpsError("异地副本接口要求独立挂载目标，请核实磁盘及物理位置")
    final = store / manifest["backup_id"]
    if final.exists():
        if verify_backup(final) != manifest:
            raise OpsError("副本编号碰撞")
        return final
    stage = Path(tempfile.mkdtemp(prefix=".copy-", dir=store))
    try:
        shutil.copytree(source, stage, dirs_exist_ok=True)
        if verify_backup(stage) != manifest:
            raise OpsError("异地副本复核失败")
        stage.rename(final)
        return final
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def retention(store, tier, keep, *, apply=False):
    if keep < 1 or tier not in ("daily", "weekly", "monthly"):
        raise OpsError("保留数量或类别无效")
    valid = []
    for candidate in Path(store).iterdir():
        if not candidate.is_dir() or candidate.is_symlink() or candidate.name.startswith("."):
            continue
        manifest = verify_backup(candidate)
        if candidate.name != manifest["backup_id"]:
            raise OpsError("备份目录与编号不一致")
        if manifest["tier"] == tier:
            valid.append((manifest["timestamp"], candidate))
    surplus = [d for _, d in sorted(valid, reverse=True)[keep:]]
    if apply:
        # 可恢复地退出保留集。归档回收由操作者另行决定。
        retired = Path(store) / ".retired"
        retired.mkdir(mode=0o700, exist_ok=True)
        if retired.is_symlink():
            raise OpsError("回收目录无效")
        for path in surplus:
            path.rename(retired / path.name)
    return [p.name for p in surplus]

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
from pathlib import Path
from uuid import uuid4

from .errors import StorageFault
from .records import bad, encode, identifier, integer, now

CHUNK_SIZE = 65536
MAX_FILE = 32 * 1024 * 1024
MAX_UPLOADS = 16
EXTENSIONS = {".csv", ".tsv", ".fhx", ".xml", ".aml", ".scl", ".txt", ".md", ".json", ".pdf",
              ".docx", ".xlsx", ".png", ".jpg", ".jpeg", ".wav", ".st", ".l5x", ".udt"}


class Files:
    def __init__(self, directory):
        self.root = Path(directory) / "files"

    def path(self, domain, user, project, file_id):
        # 所有文件名均来自服务端派生值；显示名称不参与文件系统寻址。
        owner_dir = hashlib.sha256(user.encode()).hexdigest()
        name = hashlib.sha256((project + "/" + identifier(file_id)).encode()).hexdigest()
        return self.root / domain / owner_dir / (name + ".bin")

    def collect(self, domain, tx, user):
        rows = tx.execute("SELECT project_id,id FROM pending_unlinks WHERE user_id=?", (user,)).fetchall()
        for row in rows:
            self.path(domain, user, row["project_id"], row["id"]).unlink(missing_ok=True)
            tx.execute("DELETE FROM pending_unlinks WHERE user_id=? AND project_id=? AND id=?",
                       (user, row["project_id"], row["id"]))

    def begin(self, scope, payload):
        meta = payload.get("data")
        if not isinstance(meta, dict) or not set(meta) <= {
            "name", "size", "sha256", "content_type", "document_id", "version", "supersedes",
        } or len(encode(meta).encode()) > 2048:
            raise bad("文件元数据无效")
        name = meta.get("name")
        if not isinstance(name, str) or not 1 <= len(name) <= 180 or any(c in name for c in '/\\\0') or any(ord(c) < 32 for c in name):
            raise bad("文件名无效")
        if Path(name).suffix.lower() not in EXTENSIONS:
            raise StorageFault(415, "FILE_TYPE", "文件扩展名未获准")
        integer(meta.get("size"), 0, MAX_FILE)
        if not isinstance(meta.get("sha256"), str) or not re.fullmatch("[0-9a-f]{64}", meta["sha256"]):
            raise bad("文件需要完整的 SHA-256（小写十六进制）")
        count = scope.tx.execute("SELECT COUNT(*) AS n FROM uploads WHERE user_id=?", (scope.user,)).fetchone()["n"]
        if count >= MAX_UPLOADS:
            raise StorageFault(429, "UPLOAD_LIMIT", "此用户未完成的上传过多")
        item_id = uuid4().hex
        scope.tx.execute("INSERT INTO uploads VALUES(?,?,?,?,?,?,?)", (*scope.params, item_id, encode(meta), 0, now()))
        return {"upload_id": item_id, "offset": 0, "chunk_size": CHUNK_SIZE}

    def act(self, domain, scope, op, payload):
        if op == "file_begin":
            return self.begin(scope, payload)
        item_id = identifier(payload.get("id"))
        path = self.path(domain, scope.user, scope.project, item_id)
        if op == "file_read":
            meta = scope.get(item_id)["data"]
            offset = integer(payload.get("offset", 0), 0, meta["size"])
            length = integer(payload.get("length", CHUNK_SIZE), 1, CHUNK_SIZE)
            with path.open("rb") as f:
                f.seek(offset)
                part = f.read(length)
            if len(part) != min(meta["size"] - offset, length):
                raise StorageFault(503, "FILE_INTEGRITY", "文件长度与索引不一致")
            end = offset + len(part)
            return {"chunk": base64.b64encode(part).decode(), "offset": offset, "next_offset": end,
                    "size": meta["size"], "eof": end == meta["size"]}
        where = " WHERE user_id=? AND kind=? AND project_id=? AND id=?"
        params = (*scope.params, item_id)
        upload = scope.tx.execute("SELECT * FROM uploads" + where, params).fetchone()
        if not upload:
            raise StorageFault(404, "UPLOAD_NOT_FOUND", "上传会话不存在或已经结束")
        offset, meta = upload["byte_offset"], json.loads(upload["metadata"])
        if op == "file_stat":
            return {"upload_id": item_id, "offset": offset, "chunk_size": CHUNK_SIZE, "size": meta["size"]}
        if op == "file_abort":
            scope.tx.execute("DELETE FROM uploads" + where, params)
            scope.tx.execute("INSERT INTO pending_unlinks VALUES(?,?,?) ON CONFLICT DO NOTHING",
                             (scope.user, scope.project, item_id))
            return {"aborted": True, "id": item_id}
        path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        if op == "file_chunk":
            start = integer(payload.get("offset"), 0, meta["size"])
            raw = payload.get("chunk")
            if not isinstance(raw, str) or len(raw) > (CHUNK_SIZE + 2) // 3 * 4:
                raise bad("分块超出最大长度")
            try:
                part = base64.b64decode(raw, validate=True)
            except (ValueError, binascii.Error):
                raise bad("分块编码无效") from None
            if not 0 < len(part) <= CHUNK_SIZE or start + len(part) > meta["size"]:
                raise bad("分块超出声明文件大小")
            if start != offset:
                if start < offset and start + len(part) <= offset and path.is_file():
                    with path.open("rb") as f:
                        f.seek(start)
                        if f.read(len(part)) == part:
                            return {"offset": offset}
                raise StorageFault(409, "OFFSET_CONFLICT", "偏移不匹配，请查询已确认的偏移")
            if offset and (not path.is_file() or path.stat().st_size < offset):
                raise StorageFault(503, "FILE_INTEGRITY", "已确认分块缺失")
            with path.open("r+b" if path.exists() else "xb") as f:
                f.seek(offset)
                f.write(part)
                f.truncate()
                f.flush()
                os.fsync(f.fileno())
            end = offset + len(part)
            scope.tx.execute("UPDATE uploads SET byte_offset=?,updated_at=?" + where, (end, now(), *params))
            return {"offset": end}
        if offset != meta["size"]:
            raise StorageFault(409, "UPLOAD_INCOMPLETE", "尚有未确认的分块")
        if offset == 0 and not path.exists():
            path.touch(mode=0o600, exist_ok=False)
        with path.open("rb") as f:
            actual = hashlib.file_digest(f, "sha256").hexdigest()
        if path.stat().st_size != offset or actual != meta["sha256"]:
            raise StorageFault(409, "CHECKSUM_MISMATCH", "文件校验失败，请取消此上传并重新发送")
        if domain == "deskbox":
            self.version(scope, item_id, meta)
        result = scope.save(item_id, meta, None, domain)
        scope.tx.execute("DELETE FROM uploads" + where, params)
        return result

    @staticmethod
    def version(scope, item_id, meta):
        parent_id = meta.get("supersedes")
        if parent_id:
            previous = scope.get(identifier(parent_id))["data"]
            document = previous.get("document_id") or parent_id
            sequence = previous.get("version", 1) + 1
        else:
            document, sequence = item_id, 1
        if meta.get("document_id", document) != document or meta.get("version", sequence) != sequence:
            raise StorageFault(409, "FILE_VERSION_CONFLICT", "文档版本与前一版不一致")
        if scope.page({"filter": {"document_id": document, "version": sequence}, "limit": 1})["total"]:
            raise StorageFault(409, "FILE_VERSION_CONFLICT", "此文档版本已存在，请以最新版重新提交")
        meta.update(document_id=document, version=sequence)

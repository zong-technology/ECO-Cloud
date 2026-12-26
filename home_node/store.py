from __future__ import annotations

import json
from uuid import uuid4

from .database import Database
from .errors import StorageFault
from .files import Files
from .vault import Vault
from .records import KINDS, Scope, bad, digest, encode, identifier, now, record_data

READS = frozenset({"get", "list", "history", "file_read", "file_stat"})
WRITES = frozenset({"bind_project", "create", "update", "delete", "file_begin", "file_chunk", "file_abort", "file_finish"})
QUEUEABLE = frozenset({"create", "update", "delete"})


class Store:
    def __init__(self, directory, database_url=None):
        self.db = Database(directory, database_url)
        self.files = Files(directory)
        self.vault = Vault(directory)

    def execute(self, user, domain, op, payload, key=None):
        identifier(user)
        if domain == "vault":
            return self.vault.dispatch(user, op, payload)
        if domain not in KINDS or op not in READS | WRITES or not isinstance(payload, dict):
            raise bad("未登记的数据操作")
        kind = payload.get("kind")
        if kind not in KINDS[domain]:
            raise bad("未登记的记录类型")
        if op == "bind_project" and (domain != "deskbox" or kind != "projects"):
            raise bad("仅工程项目可建立本地绑定")
        if op.startswith("file_") and kind != "files":
            raise bad("上传协议仅用于文件类型")
        if kind == "files" and op in {"create", "update"}:
            raise bad("文件索引只能通过校验后的分块上传创建")
        project = payload.get("project_id") or ""
        if (domain == "deskbox" and kind != "projects") != bool(project):
            raise bad("工程作用域缺失或不适用")
        if project:
            identifier(project)
        if key is not None:
            if not isinstance(key, str) or not 1 <= len(key) <= 200 or any(ord(ch) < 33 or ord(ch) > 126 for ch in key):
                raise bad("幂等标识格式无效")
        write = op in WRITES
        with self.db.transaction(domain, user, write=write) as tx:
            scope = Scope(tx, user, kind, project)
            if project:
                Scope(tx, user, "projects", "").get(project)
            if guard := payload.get("requires"):
                scope.check_guard(guard, domain)
            fingerprint = digest([op, payload]) if write and key else None
            if fingerprint:
                receipt = tx.execute("SELECT fingerprint,response FROM receipts WHERE user_id=? AND request_key=?",
                                     (user, key)).fetchone()
                if receipt:
                    if fingerprint != receipt["fingerprint"]:
                        raise StorageFault(409, "IDEMPOTENCY_CONFLICT", "幂等标识已绑定不同请求")
                    if receipt["response"] is None:
                        raise StorageFault(410, "RECORD_GONE", "此请求对应的记录已永久删除")
                    return json.loads(receipt["response"])
            result = self._execute(tx, scope, domain, op, payload)
            if fingerprint:
                ref = result.get("item", {}).get("id") or result.get("upload_id") or payload.get("id") or ""
                tx.execute("INSERT INTO receipts VALUES(?,?,?,?,?,?,?,?)",
                           (user, key, fingerprint, kind, project, ref, encode(result), now()))
        if op in {"file_abort", "delete"}:
            with self.db.transaction(domain, user, write=True) as tx:
                self.files.collect(domain, tx, user)
        return result

    def _execute(self, tx, scope, domain, op, payload):
        if op == "bind_project":
            from .project_binding import bind
            return bind(scope, payload)
        if op.startswith("file_"):
            try:
                return self.files.act(domain, scope, op, payload)
            except OSError:
                raise StorageFault(503, "FILE_IO", "文件存储不可用，请检查节点磁盘与权限") from None
        if op in {"list", "history"}:
            return scope.page(payload, history=(op == "history"))
        if op == "get":
            return {"item": scope.get(payload.get("id"))}
        if op == "delete":
            return scope.remove(payload.get("id"), payload.get("expected_revision"))
        current = None
        item_id = identifier(payload.get("id") or uuid4().hex)
        data = record_data(payload.get("data"))
        if domain == "eco" and scope.kind == "memory" and op == "create":
            # Old offline drafts can arrive after an upgrade. Keep the original receipt fingerprint.
            from backend.eco.memory_rules import protect_memory
            data = protect_memory(data.copy())
        if domain == "deskbox" and scope.kind == "projects" and op == "create" and data.get("native_project_id"):
            from .project_binding import check_import
            check_import(scope, data)
        if op == "update":
            current = scope.get(item_id)
            scope.check_revision(current, payload.get("expected_revision"))
            if domain == "eco" and payload.get("eco_patch") is True:
                from backend.eco.memory_rules import apply_patch
                data = apply_patch(scope.kind, current, data)
            if domain == "deskbox" and payload.get("deskbox_patch") is True:
                data = current["data"] | data
        return scope.save(item_id, data, current, domain)

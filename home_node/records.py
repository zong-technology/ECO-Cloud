from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime

from .errors import StorageFault


KINDS = {
    "eco": frozenset({"memory", "tasks", "reminders", "files"}),
    "deskbox": frozenset({
        "projects", "tasks", "events", "files", "tags", "instruments", "validation",
        "analysis", "grants", "proposals",
    }),
}
MAX_RECORD_BYTES = 32768
IDENTIFIER = re.compile(r"^[a-zA-Z0-9_:.@-]{1,128}$")


def bad(message):
    return StorageFault(422, "INVALID_OPERATION", message)


def identifier(value):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise bad("标识符格式无效")
    return value


def integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise bad("数值超出允许范围")
    return value


def now():
    return datetime.now(UTC).isoformat(timespec="microseconds")


def encode(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True, allow_nan=False)


def digest(data):
    return hashlib.sha256(encode(data).encode()).hexdigest()


def record_data(value):
    if not isinstance(value, dict) or len(encode(value).encode()) > MAX_RECORD_BYTES:
        raise bad("记录必须为不超过 32 KiB 的对象")
    return value


def public(row):
    val = dict(row)
    val["data"] = json.loads(val["data"])
    val["project_id"] = val["project_id"] or None
    return val


class Scope:
    """每条记录查询同时约束用户、产品数据源、类型及工程。"""
    def __init__(self, tx, user, kind, project):
        self.tx = tx
        self.user, self.kind, self.project = user, kind, project
        self.params = (user, kind, project)

    def find(self, item_id):
        return self.tx.execute(
            "SELECT * FROM records WHERE user_id=? AND kind=? AND project_id=? AND id=?",
            (*self.params, identifier(item_id)),
        ).fetchone()

    def get(self, item_id):
        row = self.find(item_id)
        if not row:
            raise StorageFault(404, "RECORD_NOT_FOUND", "未找到本人在当前范围内的记录")
        return public(row)

    def check_revision(self, row, expected):
        if integer(expected, 1, 2**31 - 1) != row["revision"]:
            raise StorageFault(409, "REVISION_CONFLICT", "修订号已变化，请重新读取后决定如何合并")

    def check_guard(self, requirement, domain):
        if not isinstance(requirement, dict) or requirement.get("kind") not in KINDS[domain]:
            raise bad("授权前置条件无效")
        related = Scope(self.tx, self.user, requirement["kind"], self.project)
        row = related.find(requirement.get("id"))
        if not row or row["revision"] != requirement.get("revision"):
            raise StorageFault(409, "GRANT_CHANGED", "关联记录或授权已变化，请重新确认")

    def page(self, payload, history=False):
        limit = integer(payload.get("limit", 100), 1, 1000)
        offset = integer(payload.get("offset", 0), 0, 2**31 - 1)
        clauses = ["user_id=?", "kind=?", "project_id=?"]
        values = list(self.params)
        table, ordering = "records", "created_at,id"
        if history:
            self.get(payload.get("id"))
            table, ordering = "revisions", "revision DESC"
            clauses.append("id=?")
            values.append(payload["id"])
        else:
            if payload.get("order") == "newest":
                ordering = "updated_at DESC,id DESC"
            if query := payload.get("q"):
                if not isinstance(query, str) or len(query) > 300:
                    raise bad("搜索词过长")
                # 字符串匹配不解释用户输入中的通配符。
                clauses.append("strpos(lower(data),lower(?))>0" if self.tx.postgres else "instr(lower(data),lower(?))>0")
                values.append(query)
            filters = payload.get("filter", {})
            if not isinstance(filters, dict) or len(filters) > 12:
                raise bad("字段过滤格式无效")
            for field, value in filters.items():
                if not re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]{0,63}", field) or not isinstance(value, (str, bool, int, float)):
                    raise bad("仅支持标量字段精确过滤")
                if self.tx.postgres:
                    clauses.append("(data::jsonb -> ?::text) = ?::jsonb")
                    values.extend((field, encode(value)))
                else:
                    clauses.append("json_extract(data,?) = ?")
                    values.extend(("$." + field, value))
        query = f" FROM {table} WHERE " + " AND ".join(clauses)
        total = self.tx.execute("SELECT COUNT(*) AS n" + query, values).fetchone()["n"]
        rows = self.tx.execute("SELECT *" + query + f" ORDER BY {ordering} LIMIT ? OFFSET ?", (*values, limit, offset))
        return {"items": [public(r) for r in rows], "offset": offset, "limit": limit, "total": total}

    def save(self, item_id, data, current, domain):
        record_data(data)
        if self.kind == "memory" and domain == "eco":
            from backend.eco.memory_rules import check_duplicate
            rows = self.tx.execute("SELECT * FROM records WHERE user_id=? AND kind=? AND project_id=?", self.params)
            duplicate = check_duplicate(data, (public(r) for r in rows), current["id"] if current else None)
            if duplicate is not None:
                return {"item": duplicate}
        stamp = now()
        packed = encode(data)
        if current:
            revision = current["revision"] + 1
            created = current["created_at"]
            self.tx.execute(
                "UPDATE records SET data=?,revision=?,updated_at=? WHERE user_id=? AND kind=? AND project_id=? AND id=?",
                (packed, revision, stamp, *self.params, item_id),
            )
        else:
            if self.find(item_id):
                raise StorageFault(409, "ID_CONFLICT", "记录标识符已存在")
            revision, created = 1, stamp
            self.tx.execute(
                "INSERT INTO records(user_id,kind,project_id,id,data,revision,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)",
                (*self.params, item_id, packed, revision, created, stamp),
            )
        self.tx.execute("INSERT INTO revisions VALUES(?,?,?,?,?,?,?,?)",
                        (*self.params, item_id, revision, packed, created, stamp))
        return {"item": self.get(item_id)}

    def remove(self, item_id, expected):
        current = self.get(item_id)
        self.check_revision(current, expected)
        if self.kind == "projects":
            for table in ("records", "uploads"):
                if self.tx.execute(f"SELECT 1 FROM {table} WHERE user_id=? AND project_id=? LIMIT 1",
                                   (self.user, item_id)).fetchone():
                    raise StorageFault(409, "PROJECT_IN_USE", "工程仍含资料或未完成的上传，请先处理其关联项")
        where = " WHERE user_id=? AND kind=? AND project_id=? AND id=?"
        for table in ("records", "revisions"):
            self.tx.execute("DELETE FROM " + table + where, (*self.params, item_id))
        self.tx.execute(
            "UPDATE receipts SET response=NULL WHERE user_id=? AND kind=? AND project_id=? AND item_id=?",
            (*self.params, item_id),
        )
        if self.kind == "files":
            self.tx.execute("INSERT INTO pending_unlinks VALUES(?,?,?) ON CONFLICT DO NOTHING",
                            (self.user, self.project, item_id))
        return {"deleted": True, "id": item_id}

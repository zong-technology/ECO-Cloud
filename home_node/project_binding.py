"""DeskBox identity decisions run under the existing owner write lock."""
import unicodedata

from .errors import StorageFault
from .records import bad, identifier, public, record_data


def projects(scope):
    rows = scope.tx.execute(
        "SELECT * FROM records WHERE user_id=? AND kind=? AND project_id=?", scope.params
    )
    return (public(row) for row in rows)


def conflict():
    return StorageFault(409, "PROJECT_BINDING_CONFLICT", "项目已有其他绑定，请核对两端标识")


def check_import(scope, data):
    # Legacy V5 import also creates records. A native ID mapped to an older
    # cloud ID must never become a second project via this entry point.
    native = data.get("native_project_id")
    if native and any(row["data"].get("native_project_id") == native for row in projects(scope)):
        raise conflict()


def name_key(name):
    return unicodedata.normalize("NFKC", name).strip().casefold()


def bind(scope, payload):
    native = identifier(payload.get("native_id"))
    target = payload.get("target_id")
    first = target is None
    if first:
        target = native
        data = record_data(payload.get("data"))
        if not isinstance(data.get("name"), str) or not data["name"].strip():
            raise bad("缺少项目名称")
    else:
        target = identifier(target)
        if "data" in payload:
            raise bad("绑定已有项目不能同时修改资料")

    current = None
    same_name = False
    for row in projects(scope):
        linked = row["data"].get("native_project_id")
        if row["id"] == target:
            current = row
            if linked and linked != native:
                raise conflict()
        elif linked == native or row["id"] == native:
            raise conflict()
        elif first and name_key(row["data"]["name"]) == name_key(data["name"]):
            same_name = True

    if current and current["data"].get("native_project_id") == native:
        if first and any(current["data"].get(k, "") != v for k, v in data.items()):
            raise StorageFault(409, "PROJECT_DATA_CONFLICT", "项目内容已变化，请先读取最新版本")
        return {"item": current, "changed": False}

    if first:
        if current:
            raise conflict()
        if same_name:
            raise StorageFault(409, "PROJECT_MATCH_REQUIRED", "发现同名项目，请明确选择已有项目或更名")
    else:
        current = scope.get(target)
        scope.check_revision(current, payload.get("expected_revision"))
        data = current["data"]
    result = scope.save(target, {**data, "native_project_id": native}, current, "deskbox")
    return {**result, "changed": True}

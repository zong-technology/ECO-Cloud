"""从显式选取、已备份的 DeskBox V5 台账构建只增量导入。"""
import argparse
import hashlib
import ipaddress
import json
import math
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit


def read_selected(file):
    path = Path(file).absolute()
    if any(p.is_symlink() for p in (path, *path.parents)) or not path.is_file():
        raise ValueError("请选择常规本地文件")
    with path.open("rb") as source:
        data = source.read(32 * 1024 * 1024 + 1)
    if len(data) > 32 * 1024 * 1024:
        raise ValueError("单份导出不能超过 32 MiB")
    return json.loads(data.decode("utf-8-sig"))


def text(row, name, max_length=200):
    value = row.get(name, "") or ""
    if not isinstance(value, str) or len(value) > max_length:
        raise ValueError("字段格式或长度不符合 Cloud 约束：" + name)
    return value


def build_plan(workspaces_path, tag_path, project_id):
    if not re.fullmatch(r"[A-Za-z0-9_.:@-]{1,128}", project_id):
        raise ValueError("原 ProjectId 格式不支持")
    workspaces = read_selected(workspaces_path)
    if not isinstance(workspaces, list):
        raise ValueError("需要 V5 工作区条目数组")
    matches = [row for row in workspaces if isinstance(row, dict) and row.get("Id") == project_id]
    if len(matches) != 1:
        raise ValueError("工作区清单中需要一个匹配的原 ProjectId")
    ws = matches[0]
    envelope = read_selected(tag_path)
    if not isinstance(envelope, dict) or envelope.get("Version") != 1 or not isinstance(envelope.get("Payload"), str):
        raise ValueError("需要 V5 v1 JSON TagEnvelope")
    digest = hashlib.sha256(envelope["Payload"].encode("utf-8")).hexdigest()
    if digest != envelope.get("Sha256"):
        raise ValueError("Tag 台账原始 Payload 校验失败")
    ledger = json.loads(envelope["Payload"])
    if (ledger.get("ProjectId") != project_id or not ledger.get("Stamp") or not isinstance(ledger.get("Tags"), list)
            or not isinstance(ledger.get("History"), list)):
        raise ValueError("Tag 台账结构或项目归属不匹配")
    seen = set()
    rows = []
    for x in ledger["Tags"]:
        tag_id = x.get("TagId", "")
        if (not re.fullmatch(r"[a-fA-F0-9]{32}", tag_id) or tag_id in seen or x.get("ProjectId") != project_id
                or type(x.get("Revision")) != int or x["Revision"] < 1 or not x.get("TagName")
                or not x.get("SystemId") or not isinstance(x.get("Sources"),list) or not isinstance(x.get("Relations"),list)):
            raise ValueError("TagId、项目归属、修订或字段格式无效")
        seen.add(tag_id)
        record = {"id": tag_id, "native_revision": x["Revision"]}
        fields = {"name": "TagName", "system": "SystemId", "description": "Description", "address": "Address",
                  "data_type": "DataType", "signal_type": "SignalType", "unit": "EngineeringUnit", "equipment_id": "EquipmentId"}
        for target, native in fields.items():
            limit = 160 if target == "name" else 2800 if target == "description" else 200
            record[target] = text(x, native, limit)
        for target, native in (("range_low", "RangeLow"), ("range_high", "RangeHigh")):
            value = x.get(native)
            if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
                raise ValueError("量程必须是有限数字")
            record[target] = value
        rows.append(record)
    if any(not isinstance(x, dict) or x.get("TagId") not in seen or x.get("ProjectId") != project_id for x in ledger["History"]):
        raise ValueError("台账历史引用与所选项目不一致")
    project = {"name": text(ws, "Name", 160), "stage": text(ws, "Stage"), "system": text(ws, "System"),
               "customer": text(ws, "Customer"), "description": text(ws, "Notes", 2800)}
    if not project["name"].strip():
        raise ValueError("工程名称为空")
    return {"project_id": project_id, "project": project, "tags": rows, "ledger_sha256": digest,
            "history_count": len(ledger["History"])}


def deliver(plan, url, token):
    import httpx
    target = urlsplit(url)
    if not target.hostname or target.username or target.password or target.query or target.fragment:
        raise ValueError("服务地址必须是无凭证的 HTTPS 基础地址")
    try:
        loopback = ipaddress.ip_address(target.hostname).is_loopback
    except ValueError:
        loopback = target.hostname == "localhost"
    if target.scheme != "https" and not (target.scheme == "http" and loopback):
        raise ValueError("远程 Cloud 需要 HTTPS")
    if not token:
        raise ValueError("提交需要在服务端环境中设置临时 ECO_CLOUD_TOKEN")
    batches = [plan["tags"][i:i + 64] for i in range(0, len(plan["tags"]), 64)] or [[]]
    total = 0
    with httpx.Client(base_url=url.rstrip("/") + "/", headers={"Authorization": "Bearer " + token},
                      follow_redirects=False, timeout=40) as client:
        for tags in batches:
            payload = {k: plan[k] for k in ("project_id", "project", "ledger_sha256")}
            response = client.post("api/v1/deskbox/import/deskbox-v5", json={**payload, "tags": tags, "confirmed": True})
            if response.status_code != 200:
                raise RuntimeError(f"Cloud 导入返回 HTTP {response.status_code}；修复原因后可用相同快照重试")
            receipt = response.json()
            if (receipt.get("tag_ids") != [x["id"] for x in tags] or receipt.get("project_id") != plan["project_id"]
                    or receipt.get("source_sha256") != plan["ledger_sha256"]):
                raise RuntimeError("Cloud 回执与当前批次不匹配")
            total += len(tags)
    return total


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspaces", required=True, help="选取 engineering-workspaces.json 备份副本")
    parser.add_argument("--tag-ledger", required=True, help="选取当前工程 engineering-tags JSON 台账副本")
    parser.add_argument("--project-id", required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--confirm-project", help="提交时再次指定原 ProjectId")
    parser.add_argument("--base-url")
    opts = parser.parse_args()
    plan = build_plan(opts.workspaces, opts.tag_ledger, opts.project_id)
    print(json.dumps({"project_id": plan["project_id"], "tags": len(plan["tags"]), "history_retained_upstream": plan["history_count"],
                      "ledger_sha256": plan["ledger_sha256"]}, ensure_ascii=False))
    if opts.apply:
        if opts.confirm_project != plan["project_id"] or not opts.base_url:
            raise ValueError("提交需指定 --base-url 并用 --confirm-project 确认实际 ProjectId")
        total = deliver(plan, opts.base_url, os.getenv("ECO_CLOUD_TOKEN"))
        print(f"Cloud 已确认当前 Tag {total} 条")
    else:
        print("当前为本地预览，尚未写入")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, TypeError, KeyError, OSError, RuntimeError) as error:
        print("导入中止：" + str(error), file=sys.stderr)
        raise SystemExit(2)

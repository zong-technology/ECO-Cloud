"""使用受信任的服务器地址和账号复核接入条件。默认不调用外部模型。"""
import argparse
import getpass
from pathlib import Path
import sys

sys.dont_write_bytecode = True
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / ("sdk" if (root / "sdk").is_dir() else "packages") / "sdk-python"))
from eco_cloud import APIError, Client


def check(origin, username, password, paid_model=None):
    with Client(origin, timeout=65) as service:
        user = service.login(username, password)
        try:
            info = service.request("GET", "/api/v1/status")
            if info["username"] != user["username"]:
                raise RuntimeError("会话账号不一致")
            print("PASS 登录与状态接口", info["version"])
            node = info["home_node"]
            if info["storage_mode"] == "remote" and node["online"]:
                print("PASS 当前账号 Home Node 在线。现场设备、文件和灾备仍需单独验收。")
                print("待同步", node["pending"], "冲突", node["conflicts"])
            else:
                print("BLOCKED 需要远程存储模式及当前账号在线的 Home Node")
            devices = service.request("GET", "/api/v1/devices")["items"]
            for profile in ("standard", "esp8266"):
                seen = [d for d in devices if d["kind"] == "device" and d["profile"] == profile
                        and d["last_seen"] and not d["revoked"]]
                print("记录", profile, "曾连接且未撤销", len(seen), "台。该记录无法证明硬件型号或实机通过。")
            models = service.request("GET", "/api/v1/models")
            available = {m["id"] for m in models["models"] if m["enabled"] and
                         m["mode"] == "external" and "text" in m["capabilities"]}
            print("PASS 已读取模型注册表，启用的外部文字模型数", len(available))
            if not paid_model:
                print("BLOCKED 未指定获费用授权的模型，已跳过外部调用")
                return
            usage = models["usage"]
            if user["role"] != "admin" or paid_model not in available or min(
                    usage["daily_limit_micro_usd"], usage["monthly_limit_micro_usd"]) <= 0:
                print("BLOCKED 请核对管理员权限、文字模型和日月预算")
                return
            if not sys.stdin.isatty() or input("将经服务器外发 ping，可能计费。输入模型编号确认授权：") != paid_model:
                print("BLOCKED 未确认，已取消")
                return
            result = service.request("POST", "/api/v1/models/test",
                                     data={"model": paid_model, "authorized_models": [paid_model]})
            if result["mode"] != "external" or result["model"] != paid_model or not result["text"].strip():
                raise RuntimeError("模型回执无效")
            print("PASS 已收到指定外部文字模型回执。请另行核对供应商账单。")
        finally:
            service.logout()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin", help="HTTPS 域名，或受保护的本机 HTTP 隧道地址")
    parser.add_argument("username")
    parser.add_argument("--paid-model", help="只在已获费用授权时填写模型编号，需交互确认")
    args = parser.parse_args()
    if not sys.stdin.isatty():
        parser.exit(2, "请在私密交互终端执行，避免密码回显。\n")
    try:
        check(args.origin, args.username, getpass.getpass("登录密码（隐藏）："), args.paid_model)
    except APIError as error:
        parser.exit(1, f"FAIL HTTP {error.status} {error.code}\n")
    except Exception as error:
        parser.exit(1, "FAIL " + type(error).__name__ + "，请核对地址、证书和服务器状态。\n")

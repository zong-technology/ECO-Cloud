#!/usr/bin/env python3
"""Aveia Cloud 面向新服务器的中文部署与模型配置入口。"""
import argparse
from decimal import Decimal, InvalidOperation
import getpass
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

sys.dont_write_bytecode = True

import preflight  # noqa: E402
from backup_core import OpsError, encoded, private_write, separate
from ops import (parse_config, Instance, MODEL_CATALOG, ROOT, config_values, lock, published_ports,
                 recover, verify_portable)
from release import verify_release

DOMAIN_KEYS = ("ECO_DOMAIN", "DESKBOX_DOMAIN", "API_DOMAIN", "DEVICE_DOMAIN", "ADMIN_DOMAIN")
EMPTY_CATALOG = {"models": [], "daily_micro_usd": 0, "monthly_micro_usd": 0}
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
MODEL_PREFLIGHT = """
import json
import os
import sys
from pathlib import Path

from pydantic import ValidationError
from backend.intelligence.registry import Catalog

try:
    if "--candidate" in sys.argv:
        settings = json.load(sys.stdin)
        names = set(settings["nonempty"])
        catalog = Catalog.model_validate_json(settings["catalog"])
    else:
        names = {k for k, v in os.environ.items() if v}
        catalog = Catalog.model_validate_json(Path(os.environ["ECO_AI_MODELS_FILE"]).read_bytes())
except ValidationError as error:
    for field in error.errors(include_input=False)[:8]:
        print("配置字段无效：" + ".".join(map(str, field["loc"])), file=sys.stderr)
    raise SystemExit(2)
except (OSError, KeyError):
    print("无法读取服务器模型配置", file=sys.stderr)
    raise SystemExit(2)

missing = [profile.key_env for profile in catalog.models
           if profile.enabled and profile.key_env and profile.key_env not in names]
if missing:
    print("未设置密钥环境变量：" + "、".join(missing), file=sys.stderr)
    raise SystemExit(2)
print("已校验模型配置及密钥注入，未调用供应商 API。")
"""


def ask(message, default=""):
    hint = f" [{default}]" if default else ""
    return input(f"{message}{hint}：").strip() or default


def ask_mode():
    choices = {"1": ("cloud", False), "2": ("cloud", True), "3": ("standalone", False), "4": ("nas", False)}
    print("1. 公网云服务器，数据由家庭节点保存\n2. 公网云服务器，数据保存在本机\n"
          "3. 单机独立运行，仅本机端口\n4. 家庭 NAS 节点")
    option = ask("部署模式", "1")
    if option not in choices:
        raise OpsError("部署模式请选择 1、2、3 或 4")
    return choices[option]


def domain(value):
    name = value.lower().rstrip(".")
    if (len(name) > 253 or "." not in name or name.endswith(".invalid")
            or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part) for part in name.split("."))):
        raise OpsError("请填写已解析至服务器的域名，只填主机名，例如 eco.example.com")
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return name
    raise OpsError("公网 HTTPS 模式需要 DNS 域名")


def email_address(value):
    if not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+", value):
        raise OpsError("请填写有效的证书联系邮箱")
    domain(value.rsplit("@", 1)[1])
    return value


def nas_url(value):
    try:
        url = urlsplit(value)
        port = url.port
    except ValueError:
        raise OpsError("家庭节点 WSS 地址无效") from None
    if (url.scheme != "wss" or not url.hostname or url.path != "/ws/v1/home-node"
            or url.username or url.password or url.query or url.fragment
            or port == 0 or any(c.isspace() or c in "\\$" for c in value)):
        raise OpsError("节点地址格式应为 wss://云端域名/ws/v1/home-node")
    return value


def validate_settings(mode, settings):
    config = dict(settings)
    if mode == "cloud":
        layout = config.get("ECO_DOMAIN_LAYOUT", "split")
        if layout not in {"single", "split"}:
            raise OpsError("域名布局应为 single（单域名）或 split（五个子域名）")
        if config.get("ECO_CLOUD_STORAGE_MODE", "remote") not in {"local", "remote"}:
            raise OpsError("ECO_CLOUD_STORAGE_MODE 请选择 local 或 remote")
        for key in DOMAIN_KEYS:
            config[key] = domain(config.get("ECO_DOMAIN" if layout == "single" else key, ""))
        if layout == "split" and len({config[key] for key in DOMAIN_KEYS}) != 5:
            raise OpsError("分域部署需要五个不同域名。单域部署请使用 ECO_DOMAIN_LAYOUT=single")
        config["TLS_EMAIL"] = email_address(config.get("TLS_EMAIL", ""))
    elif mode == "nas":
        config["HOME_NODE_URL"] = nas_url(config.get("HOME_NODE_URL", ""))

    if mode == "standalone" and config.get("ECO_BIND", "127.0.0.1") != "127.0.0.1":
        raise OpsError("单机向导仅开放 127.0.0.1，外部访问请使用 SSH 隧道或公网 HTTPS 模式")
    values = set()
    # Instance also parses ECO_PORT from a NAS env file, though nothing is published.
    ports = [("ECO_PORT", None, config.get("ECO_PORT", "8780"))] if mode == "nas" else published_ports(mode, config)
    for key, _, port in ports:
        val = str(port)
        if not val.isascii() or not val.isdecimal() or len(val) > 5 or not 1 <= int(val) <= 65535:
            raise OpsError(f"{key} 需要 1 到 65535 之间的端口")
        if int(val) in values:
            raise OpsError("同一服务器端口不可重复配置")
        values.add(int(val))
    return config


def settings_for(args, interactive):
    template = {"cloud": ".env.cloud.example", "nas": ".env.nas.example"}.get(args.mode, ".env.example")
    if args.env_file:
        return validate_settings(args.mode, config_values(args.env_file))
    config = config_values(ROOT / template)
    if args.mode == "cloud":
        config["ECO_DOMAIN_LAYOUT"] = "single"
        config["ECO_CLOUD_STORAGE_MODE"] = "local" if args.local_data else "remote"
        config["ECO_DOMAIN"] = args.domain or (ask("访问域名，例如 cloud.example.com") if interactive else "")
        config["TLS_EMAIL"] = args.tls_email or (ask("HTTPS 证书联系邮箱") if interactive else "")
    if args.mode == "nas":
        config["HOME_NODE_URL"] = args.node_url or (ask("云端家庭节点 WSS 地址") if interactive else "")
    return validate_settings(args.mode, config)


def port_url(host, port):
    return f"https://{host}" + (f":{port}" if port != "443" else "")


def show_endpoints(mode, settings):
    if mode == "cloud":
        port = settings.get("ECO_HTTPS_PORT", "443")
        print("ECO      " + port_url(settings["ECO_DOMAIN"], port) + "/eco")
        print("DeskBox  " + port_url(settings["DESKBOX_DOMAIN"], port) + "/deskbox")
        print("管理后台  " + port_url(settings["ADMIN_DOMAIN"], port) + "/admin")
        base = port_url(settings["DEVICE_DOMAIN"], port).removeprefix("https://")
        if settings.get("ECO_CLOUD_STORAGE_MODE") != "local":
            print(f"家庭节点  wss://{base}/ws/v1/home-node")
        print(f"ESP32    wss://{base}/ws/v1/device")
        print("数据位置  " + ("云主机本机" if settings.get("ECO_CLOUD_STORAGE_MODE") == "local" else "已配对的家庭节点"))
    elif mode == "standalone":
        host = settings.get("ECO_BIND", "127.0.0.1")
        host = f"[{host}]" if ":" in host else host
        for label,path in (("ECO","eco"),("DeskBox","deskbox"),("管理后台","admin")):
            print(f"{label}  http://{host}:{settings.get('ECO_PORT','8780')}/{path}")
    else:
        print("家庭节点目标  " + settings["HOME_NODE_URL"])


def engine_ready():
    preflight.platform()
    preflight.compose_version()
    try:
        subprocess.run(["docker", "info"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (FileNotFoundError, subprocess.CalledProcessError):
        raise OpsError("Docker 或 Compose 不可用。新服务器可使用 --bootstrap") from None


def validate_options(args):
    if args.local_data and (args.mode != "cloud" or args.env_file):
        raise OpsError("--local-data 用于由向导生成的 cloud 模式，配置文件可直接填写 ECO_CLOUD_STORAGE_MODE")
    if args.username is not None and not 1 <= len(args.username.strip()) <= 80:
        raise OpsError("管理员名须为 1 到 80 个字符")


def check_deployment(args):
    if not args.portable or args.release or args.public_key:
        raise OpsError("--check 仅适用于已解包的便携源码包")
    if args.dry_run:
        raise OpsError("--check 与 --dry-run 请分开使用")
    args.mode = args.mode or "cloud"
    checks = {}

    def inspect(name, action, *params, private=False):
        try:
            detail = action(*params)
        except OpsError as error:
            checks[name] = {"ok": False, "error": str(error)}
        except (OSError, ValueError):
            checks[name] = {"ok": False, "error": "请检查文件内容、目录与访问权限"}
        else:
            checks[name] = {"ok": True}
            if not private:
                checks[name]["detail"] = detail
            return detail

    def configuration():
        validate_options(args)
        if args.env_file and (args.env_file.is_symlink() or not args.env_file.is_file()
                              or args.env_file.stat().st_size > 256 * 1024):
            raise OpsError("请提供不超过 256 KiB 的普通配置文件")
        if args.node_token_file:
            token = config_bytes(args.node_token_file, private=True).strip()
            if args.mode != "nas" or not re.fullmatch(rb"[A-Za-z0-9_-]{20,256}", token):
                raise OpsError("请仅在 NAS 模式提供有效的节点令牌文件")
        return settings_for(args, False)

    if inspect("platform", preflight.platform):
        inspect("package", preflight.package)
    target = inspect("directory", preflight.destination, args.instance)
    settings = inspect("configuration", configuration, private=True)
    if settings is not None:
        inspect("ports", preflight.ports, args.mode, settings)
    if args.check == "full" and target:
        if inspect("docker_capacity", preflight.docker_space, args.instance, args.mode):
            inspect("compose", preflight.compose_version)
    ok = all(item["ok"] for item in checks.values())
    print(json.dumps({"ok": ok, "scope": args.check, "mode": args.mode, "checks": checks}, ensure_ascii=False))
    return ok


def run_ops(action, instance, extra=()):
    sys.stdout.flush()
    subprocess.run([sys.executable, str(ROOT / "scripts/ops.py"), action,
                    "--instance", str(instance), *map(str, extra)], check=True)


def deploy(args):
    interactive = sys.stdin.isatty()
    old = args.instance / "instance.json"
    existing = Instance(args.instance) if old.is_file() else None
    if args.portable:
        if args.release or args.public_key:
            raise OpsError("便携包不能使用签名发行参数")
        separate(args.instance, ROOT)
        commit, _ = verify_portable(ROOT)
        if existing and existing.state["commit"] != commit:
            raise OpsError("实例已安装其他提交，请使用新的实例目录或签名升级包")
        print(f"Aveia Cloud 便携源码包 {commit} 已核对 SHA-256。此包未签名。")
    if args.mode is None and existing is None and interactive and not args.dry_run:
        args.mode, args.local_data = ask_mode()
    args.mode = args.mode or (existing.mode if existing else "cloud")
    validate_options(args)
    if args.dry_run and not (args.env_file or args.domain or args.node_url or existing):
        if args.portable:
            print("预览。使用包内源码构建镜像 → 安装实例 → 启动 → 探测健康。")
        else:
            print("预览。读取配置 → 核对签名和镜像 → 安装实例 → 启动 → 探测健康。")
        print("可在交互模式填写域名和证书邮箱，或提供 --domain/--tls-email、--node-url 或 --env-file。")
        return
    if existing:
        if args.mode != existing.mode:
            raise OpsError("现有实例已经设置部署模式，请使用新的实例目录")
        settings = validate_settings(existing.mode, existing.settings)
        if any((args.env_file, args.domain, args.node_url, args.tls_email)):
            requested = settings_for(args, False)
            if settings != requested:
                raise OpsError("实例已安装，配置调整请编辑该实例的 config.env 后重启")
    else:
        settings = settings_for(args, interactive)
    if args.dry_run:
        print(f"预览 · {args.mode} · {args.instance}")
        show_endpoints(args.mode, settings)
        return
    if not args.portable and args.release is None and not (ROOT / ".git").exists():
        raise OpsError("从发行包部署时请在已解包目录运行 ./deploy.sh，或显式传入 --release")
    if args.release and not args.public_key:
        raise OpsError("请通过 --public-key 提供独立保存的验签公钥")
    if args.release:
        separate(args.instance, args.release)
        try:
            release = verify_release(args.release, args.public_key)
        except ImportError:
            raise OpsError("缺少服务器签名校验依赖。新服务器可使用 --bootstrap") from None
        if existing and existing.state["commit"] != release["source_commit"]:
            raise OpsError("该目录已安装其他发行提交。请使用 upgrade.sh 或独立的实例目录")
    else:
        release = None
    engine_ready()
    username = args.username or (ask("首个管理员用户名", "operator") if interactive and not existing and args.mode != "nas" else "operator")
    if not 1 <= len(username.strip()) <= 80:
        raise OpsError("管理员名须为 1 到 80 个字符")
    args.instance.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".eco-setup-", dir=args.instance.parent) as temporary:
        temp = Path(temporary)
        cfg = temp / "config.env"
        # 维持操作方的原始文件语法及注释。生成的单域名配置已验证。
        private_write(cfg, args.env_file.read_bytes() if args.env_file else "".join(
            f"{k}={v}\n" for k, v in settings.items()
        ).encode())
        token_file = args.node_token_file
        if args.mode == "nas" and not existing and token_file is None:
            token = getpass.getpass("家庭节点配对令牌（输入隐藏）：") if interactive else ""
            if not re.fullmatch(r"[A-Za-z0-9_-]{20,256}", token):
                raise OpsError("请提供有效的节点令牌，或使用 --node-token-file")
            token_file = temp / "node-token"
            private_write(token_file, token.encode())
        extra = ["--mode", args.mode, "--engine", "docker", "--env-file", cfg, "--username", username]
        if args.release:
            extra += ["--release", args.release, "--public-key", args.public_key, "--channel", release["channel"],
                      "--version", release["application_version"]]
        if args.portable:
            extra.append("--portable")
        if token_file:
            extra += ["--node-token-file", token_file]
        if args.offline:
            extra += ["--offline"]
        print("正在安装独立实例并启动服务…", flush=True)
        run_ops("install", args.instance, extra)
        run_ops("start", args.instance)
        run_ops("healthcheck", args.instance)
    show_endpoints(args.mode, settings)
    if args.mode != "nas":
        print(f"首次管理员密码文件  {args.instance / 'secrets/bootstrap'}")
        print(f"管理台的「模型与用量」可添加模型。SSH 向导为 sudo {args.instance}/ecoctl models")
    if args.mode == "cloud":
        print("本机探测已通过。公网入口以 DNS 传播及 HTTPS 证书签发为准。")


def money(value, *, micro=False):
    try:
        amount = Decimal(value)
    except InvalidOperation:
        raise OpsError("费率和预算请填写数字，单位为美元") from None
    if not amount.is_finite() or amount < 0 or amount > 100000:
        raise OpsError("金额超出范围")
    if micro:
        scaled = amount * 1_000_000
        if scaled != int(scaled):
            raise OpsError("金额最多支持 6 位小数")
        return int(scaled)
    return str(amount)


def guided_model(old_catalog, old_env):
    profiles = old_catalog["models"]
    if profiles:
        print("已登记模型：" + "、".join(str(p["id"]) for p in profiles))
    vendor = ask("选择供应商，1 DeepSeek，2 OpenAI 兼容接口", "1")
    if vendor not in {"1", "2"}:
        raise OpsError("供应商请选择 1 或 2")
    adapter = "deepseek" if vendor == "1" else "openai"
    mid = ask("模型自定义编号", "deepseek-text" if vendor == "1" else "custom-model")
    if not MODEL_ID.fullmatch(mid):
        raise OpsError("模型编号可用字母、数字、点、下划线和连字符")
    previous = next((m for m in profiles if m["id"] == mid), {})
    label = ask("供应商显示名称", previous.get("provider") or ("DeepSeek" if vendor == "1" else "自定义接口"))
    url = ask("API 基础地址", previous.get("base_url") or ("https://api.deepseek.com/v1" if vendor == "1" else ""))
    model = ask("供应商的模型名称", previous.get("model") or ("deepseek-chat" if vendor == "1" else ""))
    if not model or not url:
        raise OpsError("需要填写 API 基础地址和供应商模型名称")
    capabilities = ask("能力列表，逗号分隔，可填 text,reasoning,streaming,vision,audio_input,audio_output",
                       ",".join(previous.get("capabilities") or ["text", "streaming"]))
    caps = list(dict.fromkeys(part.strip() for part in capabilities.split(",") if part.strip()))
    if not caps:
        raise OpsError("至少需要一项能力")
    token = getpass.getpass("供应商 API Key（输入隐藏，留空保留已保存值）：")
    env_name = previous.get("key_env", "")
    if env_name and previous.get("base_url") != url and not token:
        raise OpsError("更换 API 地址时请重新输入密钥，原密钥不会转交新地址")
    if token:
        if not re.fullmatch(r"[A-Za-z0-9._~+/:=-]{1,4096}", token):
            raise OpsError("此密钥含特殊字符，请使用私有环境文件导入")
        # 不同模型编号共用可读前缀时，摘要后缀避免覆盖另一份密钥。
        env_name = env_name or "ECO_MODEL_KEY_" + hashlib.sha256(mid.encode()).hexdigest()[:12].upper()
        lines = old_env.decode().splitlines()
        lines = [line for line in lines if not line.strip().startswith(env_name + "=")]
        old_env = ("\n".join([*lines, f"{env_name}={token}"]) + "\n").encode()
    if adapter == "deepseek" and not env_name:
        raise OpsError("首次配置 DeepSeek 需要输入该供应商的 API 密钥")
    entry = {**previous, "id": mid, "provider": label, "adapter": adapter, "base_url": url,
             "model": model, "capabilities": caps, "enabled": True, "key_env": env_name}
    if set(caps) & {"text", "reasoning"}:
        entry["input_usd_per_million"] = money(ask("每百万输入 Token 的美元费率", str(previous.get("input_usd_per_million", ""))))
        entry["output_usd_per_million"] = money(ask("每百万输出 Token 的美元费率", str(previous.get("output_usd_per_million", ""))))
    if set(caps) & {"vision", "audio_input", "audio_output"}:
        entry["media_ceiling_micro_usd"] = money(ask("每次媒体请求的美元费用上界",
                                                   str(Decimal(previous.get("media_ceiling_micro_usd", 0)) / 1_000_000)), micro=True)
    result = {**old_catalog, "models": [m for m in profiles if m["id"] != mid] + [entry]}
    for key, name in (("daily_micro_usd", "每日预算"), ("monthly_micro_usd", "每月预算")):
        result[key] = money(ask(name + "（美元，0 禁止付费调用）",
                                str(Decimal(old_catalog.get(key, 0)) / 1_000_000)), micro=True)
    return encoded(result), old_env


def atomic_bytes(path, data):
    with tempfile.TemporaryDirectory(prefix=".model-config-", dir=path.parent) as workspace:
        temp = Path(workspace) / path.name
        private_write(temp, data)
        os.replace(temp, path)


def config_bytes(path, *, private=False):
    if not path.is_file() or path.is_symlink() or path.stat().st_size > 256 * 1024:
        raise OpsError("配置需要不超过 256 KiB 的普通文件")
    if private and os.name == "posix" and path.stat().st_mode & 0o077:
        raise OpsError("密钥环境文件必须是私有文件（chmod 600）")
    return path.read_bytes()


def models(args):
    if args.dry_run:
        print("预览。校验模型配置和密钥注入，在当前实例保存私有文件并重新加载运行中的服务。")
        return
    with lock(args.instance / ".ops.lock"):
        recover(args.instance)
        instance = Instance(args.instance)
        if instance.mode == "nas":
            raise OpsError("模型应在云端或单机实例上配置")
        if not instance.native and not (instance.code / "deploy/models.default.json").is_file():
            raise OpsError("该实例版本没有自动模型挂载，请先升级到支持此向导的版本")
        dest = instance.root / "secrets" / MODEL_CATALOG
        env = dest.parent / "service.env"
        before = dest.read_bytes() if dest.exists() else None
        before_env = env.read_bytes()
        if args.file:
            edited = config_bytes(args.file)
            edited_env = config_bytes(args.env_file, private=True) if args.env_file else before_env
        elif sys.stdin.isatty():
            edited, edited_env = guided_model(json.loads(before) if before else EMPTY_CATALOG, before_env)
        else:
            raise OpsError("非交互运行请传入 --file，可选 --env-file")
        active = instance.active()
        stopped = False
        if active and not instance.native:
            # 验证复用已运行的镜像。通过 stdin 仅传清单与有值的变量名。
            values = {k: v for k, v in parse_config(edited_env.decode()).items() if v}
            instance.compose("exec", "-T", "api", "python", "-B", "-c", MODEL_PREFLIGHT,
                             "--candidate", input=encoded({"nonempty": list(values), "catalog": edited.decode()}))
        try:
            atomic_bytes(env, edited_env)
            atomic_bytes(dest, edited)
            if instance.native:
                subprocess.run([instance.state["python"], "-B", "-c", MODEL_PREFLIGHT], cwd=instance.code,
                               env=instance.native_env(), check=True)
            elif not active:
                instance.compose("run", "--rm", "--no-deps", "-T", "--entrypoint", "python",
                                 "api", "-B", "-c", MODEL_PREFLIGHT)
            if active:
                instance.stop(only_writer=True)
                stopped = True
                if not instance.native:
                    # 仅移除本实例的无状态 API 容器，挂载保持，重新绑定新配置文件。
                    instance.compose("rm", "-f", "api")
                instance.start(bootstrap=False)
        except BaseException:
            if stopped:
                instance.stop(only_writer=True)
                if not instance.native:
                    instance.compose("rm", "-f", "api")
            atomic_bytes(env, before_env)
            if before is None:
                dest.unlink(missing_ok=True)
            else:
                atomic_bytes(dest, before)
            if stopped:
                instance.start(bootstrap=False)
            raise
        print(f"已保存服务器配置。模型清单 {dest}，密钥环境文件 {env}")
        print("可在管理后台查看、选择已登记模型和设为默认。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    first = actions.add_parser("deploy", description="Aveia Cloud 部署向导", help="验证、安装、启动、健康检查",
                               allow_abbrev=False)
    edit = actions.add_parser("models", help="配置模型和预算")
    for sub in (first, edit):
        sub.add_argument("--instance", type=Path, default=Path(os.environ.get("ECO_INSTANCE", "/opt/eco-cloud")))
        sub.add_argument("--env-file", type=Path,
                         help="部署使用普通服务器配置，模型导入使用私有密钥环境文件")
        sub.add_argument("--dry-run", action="store_true")
    first.add_argument("--mode", choices=("cloud", "standalone", "nas"))
    first.add_argument("--check", nargs="?", choices=("full", "host"), const="full",
                       help="便携包新实例只读自检，host 跳过 Docker，默认 full。不会安装依赖或启动服务")
    first.add_argument("--portable", action="store_true", help="从已核对的便携源码包安装")
    first.add_argument("--release", type=Path, default=os.getenv("ECO_RELEASE_DIR"))
    first.add_argument("--public-key", type=Path)
    first.add_argument("--domain", help="单域名公网入口")
    first.add_argument("--tls-email")
    first.add_argument("--local-data", action="store_true", help="公网模式用云主机本机数据库")
    first.add_argument("--username")
    first.add_argument("--node-url")
    first.add_argument("--node-token-file", type=Path)
    first.add_argument("--bootstrap", action="store_true", help="由 deploy.sh 安装新服务器的系统依赖")
    first.add_argument("--offline", action="store_true")
    edit.add_argument("--file", type=Path, help="导入一份模型目录 JSON")
    args = parser.parse_args()
    try:
        if args.action == "deploy" and args.check:
            parser.exit(0 if check_deployment(args) else 1)
        args.instance = args.instance.resolve()
        (deploy if args.action == "deploy" else models)(args)
    except subprocess.CalledProcessError:
        parser.exit(1, "操作失败。请按上方提示检查配置、服务和实例日志。\n")
    except (OpsError, OSError, ValueError, KeyError, EOFError) as error:
        parser.exit(1, f"操作失败：{error}\n")
    except KeyboardInterrupt:
        parser.exit(130, "操作已取消。\n")


if __name__ == "__main__":
    main()

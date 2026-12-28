#!/usr/bin/env python3
"""Aveia Cloud 本地运维。实例、备份和已安装的版本分别管理。"""
import argparse
import base64
import contextlib
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

# 运维入口也从签名的发行目录直接执行。导入不能改变该目录的清单。
sys.dont_write_bytecode = True

from backup_core import (OpsError, TIERS, digest, check_space, create_backup, encoded, inventory, now,
                         payload_paths, private_write, replicate, restore_backup, retention,
                         safe_name, separate, verify_backup)
from capacity import require as check_capacity
from release import ROOT, git, snapshot, sums, verify_release

MODES = ("local", "cloud", "nas", "standalone")
DEFAULT_INSTANCE = Path(os.environ.get("ECO_INSTANCE", Path.home() / ".local/share/eco-cloud"))
NAME = re.compile(r"[A-Za-z0-9_]+\Z")
MODEL_CATALOG = "models.json"


def run(args, **kwargs):
    return subprocess.run(list(map(str, args)), check=True, **kwargs)


def need(cmd):
    if not shutil.which(cmd):
        raise OpsError("需要安装依赖 " + cmd)


def record(path, obj):
    tmp = path.parent / ("." + path.name + "-" + uuid.uuid4().hex)
    try:
        private_write(tmp, encoded(obj))
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def lock(path):
    """OS 解锁随进程结束。避免备份、恢复、换版并发修改同一实例。"""
    @contextlib.contextmanager
    def held():
        path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        with path.open("a+b") as file:
            if os.name == "nt":
                import msvcrt
                file.seek(0)
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield
    return held()


def safe_version(path):
    value = (path / "VERSION").read_text().strip()
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[a-zA-Z0-9.]+)?", value):
        raise OpsError("软件版本无效")
    return value


def config_values(path):
    return parse_config(path.read_text())


def parse_config(text):
    values = {}
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            key, mark, value = line.partition("=")
            if not mark or not re.fullmatch(r"[A-Z][A-Z0-9_]*", key):
                raise OpsError("配置行无效")
            values[key] = value.strip().strip("'").strip('"')
    return values


class Instance:
    def __init__(self, path, state=None):
        self.root = Path(path).resolve()
        self.state = state or json.loads((self.root / "instance.json").read_bytes())
        self.mode = self.state["mode"]
        self.code = Path(self.state["code"])
        self.data = Path(self.state["data"])
        self.env_path = self.root / "config.env"
        self.settings = config_values(self.env_path)
        self.unit = "node" if self.mode == "nas" else "api"
        self.native = self.state["engine"] == "native"
        self.port = int(self.settings.get("ECO_PORT", "8780"))

    def compose(self, *args, **kwargs):
        need("docker")
        variables = dict(os.environ)
        # 托管路径、版本和网络隔离由实例记录决定。
        variables.update(self.settings)
        variables.update(ECO_IMAGE=self.state["image"], ECO_HOST_DATA=str(self.data),
                         ECO_PG_DIR=self.state["pg"], ECO_SECRETS_DIR=str(self.root / "secrets"),
                         ECO_SERVICE_ENV=str(self.root / "secrets/service.env"),
                         ECO_CONTAINER_USER=self.state["container_user"])
        catalog = self.root / "secrets" / MODEL_CATALOG
        extra = []
        overlay = self.code / "deploy/web-models.yml"
        if self.mode != "nas" and overlay.is_file() and (self.root / "secrets/model_key").is_file():
            extra = ["-f", overlay]
        if catalog.is_file():
            variables["ECO_MODEL_CONFIG_FILE"] = str(catalog)
        layout = self.settings.get("ECO_DOMAIN_LAYOUT", "split")
        if layout not in {"single", "split"}:
            raise OpsError("ECO_DOMAIN_LAYOUT 只支持 single 或 split")
        if layout == "single":
            variables["ECO_CADDY_CONFIG"] = str(self.code / "deploy/proxy/Caddyfile.single")
            for name in ("DESKBOX_DOMAIN", "API_DOMAIN", "DEVICE_DOMAIN", "ADMIN_DOMAIN"):
                variables[name] = variables["ECO_DOMAIN"]
        cmd = ["docker", "compose", "--project-directory", str(self.code),
               "--project-name", self.state["project"], "--env-file", self.env_path,
               "-f", self.code / f"compose.{self.mode}.yml", *extra, *args]
        return run(cmd, env=variables, **kwargs)

    def native_env(self):
        env = dict(os.environ)
        env.update(self.settings)
        env.update(config_values(self.root / "secrets/service.env"))
        env.update(ECO_DATA_DIR=str(self.data), ECO_STORAGE_MODE="local",
                   ECO_QUEUE_KEY_FILE=str(self.root / "secrets/queue_key"),
                   ECO_BOOTSTRAP_PASSWORD_FILE=str(self.root / "secrets/bootstrap"))
        if (self.root / "secrets/model_key").is_file():
            env.update(ECO_WEB_MODELS=str(self.root / "secrets/web"),
                       ECO_WEB_MODELS_KEY=str(self.root / "secrets/model_key"))
        env.pop("DATABASE_URL", None)
        catalog = self.root / "secrets" / MODEL_CATALOG
        if catalog.is_file():
            env.setdefault("ECO_AI_MODELS_FILE", str(catalog))
        return env

    def process(self):
        import psutil
        marker = self.root / "process.json"
        if not marker.exists():
            return None
        known = json.loads(marker.read_bytes())
        try:
            p = psutil.Process(known["pid"])
            if abs(p.create_time() - known["created"]) > 0.01 or p.status() == psutil.STATUS_ZOMBIE:
                return None
            for _ in range(10):
                if (Path(p.cwd()).resolve() == self.code.resolve()
                        and "backend.main:app" in p.cmdline()
                        and p.environ().get("ECO_DATA_DIR") == str(self.data)):
                    return p
                # 新启动的 Python 进程尚可能处于 exec 前后的切换。
                if time.time() - known["created"] > 2:
                    break
                time.sleep(0.05)
            raise OpsError("无法验证服务进程归属")
        except psutil.NoSuchProcess:
            return None

    def active(self):
        if self.native:
            return bool(self.process())
        out = self.compose("ps", "--status", "running", "--services", capture_output=True, text=True)
        return self.unit in out.stdout.splitlines()

    def docker_api_ready(self):
        # 直接按 Compose 标签筛选，不启动另一个容器或把正在运行等同于就绪。
        project = self.state["project"]
        result = run(["docker", "ps", "--filter", f"label=com.docker.compose.project={project}",
                      "--filter", "label=com.docker.compose.service=api",
                      "--filter", "health=healthy", "--format", "{{.ID}}"],
                     capture_output=True, text=True, timeout=20)
        return len(result.stdout.strip().splitlines()) == 1

    def health(self, timeout=150):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.native and not self.process():
                raise OpsError("受管服务已经退出，参见实例 logs/runtime.log")
            try:
                if self.mode == "nas":
                    # 此处验证本机数据库及节点进程；云端配对用 /status 另验。
                    self.compose("exec", "-T", "database", "pg_isready", "-U", "postgres",
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    if self.active():
                        return {"postgres": "ready", "node_process": "running", "pairing": "check_cloud_status"}
                else:
                    with urlopen(f"http://127.0.0.1:{self.port}/api/v1/health", timeout=2) as resp:
                        value = json.load(resp)
                        if value.get("status") == "ok" and value.get("version") == self.state["version"]:
                            if self.native or self.docker_api_ready():
                                return value
                            # 冷启动时给 Docker 调度首轮探针的时间。
                            time.sleep(2)
                            continue
            except (OSError, URLError, ValueError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
                pass
            time.sleep(0.4)
        raise OpsError("本实例健康检查未通过，请核对服务版本、HTTP 回执及 Docker 健康探针")

    def start(self, *, bootstrap=True):
        if self.active():
            return self.health()
        if self.mode != "nas":
            check_port(self.settings.get("ECO_BIND", "127.0.0.1"), self.port)
        if self.native:
            import psutil
            python = self.state["python"]
            if bootstrap:
                run([python, "-m", "backend.cli", "init-admin", "--username", self.state["admin"]],
                    cwd=self.code, env=self.native_env(), stdout=subprocess.DEVNULL)
            logfile = self.root / "logs/runtime.log"
            logfile.parent.mkdir(mode=0o700, exist_ok=True)
            with logfile.open("ab") as out:
                proc = subprocess.Popen([python, "-m", "uvicorn", "backend.main:app", "--host",
                                         self.settings.get("ECO_BIND", "127.0.0.1"), "--port", str(self.port),
                                         "--no-access-log", "--ws-max-size", "6291456"],
                                        env=self.native_env(), cwd=self.code, start_new_session=True,
                                        stdin=subprocess.DEVNULL, stdout=out, stderr=out)
            record(self.root / "process.json", {"pid": proc.pid, "created": psutil.Process(proc.pid).create_time()})
        else:
            check_capacity(self.root, self.state["image"], mode=self.mode)
            if self.mode == "nas" and not (self.root / "secrets/node_token").read_text().strip():
                raise OpsError("先将当前配对令牌放入实例 secrets/node_token")
            if self.mode == "cloud" and any(".invalid" in self.settings.get(n, "")
                                            for n in ("ECO_DOMAIN", "ADMIN_DOMAIN", "DEVICE_DOMAIN", "TLS_EMAIL")):
                raise OpsError("请先在实例配置中填写已授权的域名")
            self.compose("config", "--quiet")
            if self.mode != "nas" and bootstrap:
                with (self.root / "secrets/bootstrap").open("rb") as secret:
                    self.compose("run", "--rm", "-T", "--no-deps", "-e", "ECO_BOOTSTRAP_PASSWORD_FILE=/dev/stdin",
                                 "api", "-m", "backend.cli", "init-admin", "--username", self.state["admin"], stdin=secret)
            self.compose("up", "-d", "--no-build")
        return self.health()

    def stop(self, only_writer=False):
        if self.native:
            process = self.process()
            if process:
                process.terminate()
                deadline = time.monotonic() + 15
                while self.process() is not None:
                    if time.monotonic() >= deadline:
                        raise OpsError("服务未在 15 秒内退出，保留数据和进程供检查")
                    time.sleep(0.1)
            (self.root / "process.json").unlink(missing_ok=True)
            return
        self.compose("stop", "--timeout", "20", *([self.unit] if only_writer else []))

    def pg_dump(self, out):
        with out.open("xb") as destination:
            self.compose("exec", "-T", "database", "pg_dump", "-Fc", "--no-owner", "-U", "postgres",
                         "eco_business", stdout=destination)
        with out.open("rb") as dump:
            self.compose("exec", "-T", "database", "pg_restore", "--list", stdin=dump, stdout=subprocess.DEVNULL)
        version = self.compose("exec", "-T", "database", "psql", "-XAt", "-U", "postgres", "-d", "eco_business",
                               "-c", "SHOW server_version", text=True, capture_output=True).stdout.strip()
        return {"server": version, "format": "pg_dump-custom"}

    def pg_restore(self, dump):
        # 切换使用全新数据库目录。绝不把旧库当恢复目标。
        directory = Path(self.state["pg"])
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if any(directory.iterdir()):
            raise OpsError("PostgreSQL 目标数据目录须为空")
        self.compose("up", "-d", "--wait", "--wait-timeout", "90", "database")
        with dump.open("rb") as file:
            self.compose("exec", "-T", "database", "pg_restore", "--single-transaction", "--exit-on-error",
                         "--no-owner", "--role=eco_node", "-U", "postgres", "-d", "eco_business", stdin=file)

    def backup(self, store, tier, *, resume=True):
        was_active = self.active()
        if was_active:
            self.stop(only_writer=True)
        try:
            return create_backup(self.data, store, version=self.state["version"], commit=self.state["commit"],
                                 tier=tier, pg_dump=self.pg_dump if self.mode == "nas" else None)
        finally:
            if was_active and resume:
                self.start(bootstrap=False)

    def save(self):
        record(self.root / "instance.json", self.state)


def published_ports(mode, settings):
    """Host TCP bindings from compose.{mode}.yml. NAS only connects outbound."""
    if mode == "nas":
        return
    bind = "127.0.0.1" if mode == "cloud" else settings.get("ECO_BIND", "127.0.0.1")
    yield "ECO_PORT", bind, settings.get("ECO_PORT", "8780")
    if mode == "cloud":
        yield "ECO_HTTP_PORT", "0.0.0.0", settings.get("ECO_HTTP_PORT", "80")
        yield "ECO_HTTPS_PORT", "0.0.0.0", settings.get("ECO_HTTPS_PORT", "443")


def check_port(address, port, *, bind_only=False):
    if not 0 < port < 65536:
        raise OpsError("端口越界")
    with socket.socket(socket.AF_INET6 if ":" in address else socket.AF_INET) as sock:
        try:
            if os.name == "posix" and not bind_only:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((address, port))
            if not bind_only:
                sock.listen(1)
        except OSError as err:
            raise OpsError(f"配置端口 {port} 已占用或无权限") from err


def portable_sums(root):
    return sums({item.relative_to(root).as_posix(): digest(item)
                 for item in payload_paths(root) if item != root / "SHA256SUMS"})


def verify_portable(root):
    """Check the extracted source tree, including unexpected files. No signing key is implied."""
    if (root / ".git").exists() or (root / "manifests/release.json").exists():
        raise OpsError("便携包不能与 Git 工作区或签名发行包混用")
    checks = portable_sums(root)
    if checks != (root / "SHA256SUMS").read_bytes():
        raise OpsError("便携包文件缺失、额外或哈希不符")
    commit = (root / "SOURCE_COMMIT").read_text().strip()
    if not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise OpsError("便携包源码指纹不合法")
    manifest = json.loads((root / "manifests/deployment.json").read_bytes())
    if not isinstance(manifest, dict) or manifest.get("release") != safe_version(root):
        raise OpsError("部署版本与 VERSION 不一致")
    for name in ("deploy.sh", "scripts/deploy.sh", "scripts/ecoctl"):
        if not os.access(root / name, os.X_OK):
            raise OpsError(f"{name} 缺少执行权限")
    return commit, checks


def load_release(instance_root, release, public_key, channel, version, *, portable=False):
    if portable:
        if release or public_key:
            raise OpsError("便携包不能使用签名发行参数")
        separate(instance_root, ROOT)
        commit, checks = verify_portable(ROOT)
        source = ROOT
    elif release:
        if not public_key:
            raise OpsError("安装已发布包须提供独立来源的发布公钥")
        manifest = verify_release(release, public_key)
        if manifest["channel"] == "candidate" and channel != "candidate":
            raise OpsError("当前通道仅接收稳定版")
        commit = manifest["source_commit"]
        if not re.fullmatch(r"[a-f0-9]{40}", commit):
            raise OpsError("源码指纹不合法")
        source = release.resolve() / "source/ECO-Cloud"
        if version and safe_version(source) != version:
            raise OpsError("请求版本与发行包不符")
    else:
        source = None
        ref = "HEAD" if not version or version == safe_version(ROOT) else "refs/tags/v" + version
        commit = git(ROOT, "rev-parse", "--verify", ref + "^{commit}")
    tree = instance_root / "revisions" / commit
    if not tree.exists():
        tree.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temp = Path(tempfile.mkdtemp(prefix=".install-", dir=tree.parent))
        try:
            if portable:
                shutil.copytree(source, temp / "tree", symlinks=True)
                if verify_portable(temp / "tree") != (commit, checks):
                    raise OpsError("安装时便携包源码发生变化")
            elif source:
                shutil.copytree(source, temp / "tree")
                for item, digest_ in manifest["files"].items():
                    if item.startswith("source/ECO-Cloud/"):
                        if digest(temp / "tree" / item.removeprefix("source/ECO-Cloud/")) != digest_:
                            raise OpsError("安装时发行源码发生变化")
            else:
                snapshot(ROOT, commit, temp / "tree")
            (temp / "tree").rename(tree)
        finally:
            shutil.rmtree(temp, ignore_errors=True)
    actual = safe_version(tree)
    if version and version != actual:
        raise OpsError("安装版本不匹配")
    return {"code": str(tree), "commit": commit, "version": actual, "image": f"eco-cloud:{actual}-{commit[:12]}"}


def prepare_image(instance, release=None, offline=False):
    if instance.native:
        # 发行包的 wheelhouse 可在独立虚拟环境中预装，运行前检查导入。
        run([instance.state["python"], "-c",
             "import fastapi,httpx,pydantic,cryptography,websockets,psycopg,PIL,psutil,uvicorn"],
            cwd=instance.code)
        return
    image = instance.state["image"]
    manifest = json.loads((release / "manifests/release.json").read_bytes()) if release else {}
    images = manifest.get("images", {})
    accepted = {images[image]} if image in images else set()
    identities = manifest.get("oci_identities", {}).get(image)
    if identities:
        if set(identities) != {"config","manifest"} or images.get(image) not in identities.values():
            raise OpsError("发行镜像标识链不一致")
        accepted.update(identities.values())
    archive = next((release / "offline" / name for name in ("images.tar.gz", "images.tar")
                    if (release / "offline" / name).is_file()), None) if release else None
    loaded = False
    actual = image_id(image)
    if release and image in images and actual not in accepted:
        if archive is None:
            raise OpsError("发行清单登记了镜像，但缺少镜像档案")
        check_capacity(instance.root, image, importing=True, mode=instance.mode)
        run(["docker", "image", "load", "-i", archive])
        loaded = True
        actual = image_id(image)
    if image in images and actual not in accepted:
        raise OpsError("应用镜像 ID 与发行记录不符")
    if actual is None:
        if offline:
            raise OpsError("缺少所选版本的离线镜像。请使用包含应用镜像的发行包")
        check_capacity(instance.root, image, importing=True, mode=instance.mode)
        run(["docker", "build", "-t", image, instance.code])
    if not instance.native:
        rendered = json.loads(instance.compose("config", "--format", "json", text=True, capture_output=True).stdout)
        for service in rendered["services"].values():
            ref = service["image"]
            if ref != image:
                actual = image_id(ref)
                if actual is None and offline and archive and not loaded:
                    run(["docker", "image", "load", "-i", archive])
                    loaded = True
                    actual = image_id(ref)
                if actual is None:
                    if offline:
                        raise OpsError("缺少锁定的运行依赖镜像 " + ref.split("@")[0])
                    run(["docker", "pull", ref])


def image_id(ref):
    check = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", ref],
                           text=True, capture_output=True)
    return check.stdout.strip() if check.returncode == 0 else None


def writable_container_user(image, directory, candidates):
    probe = ("from pathlib import Path; p = Path('/data/.write-probe'); "
             "p.touch(exist_ok=False); p.unlink()")
    for user in candidates:
        result = subprocess.run(
            ["docker", "run", "--rm", "--network", "none", "--cap-drop", "ALL",
             "--security-opt", "no-new-privileges", "--read-only", "--user", user,
             "--mount", "type=bind,src=" + str(directory) + ",dst=/data",
             "--entrypoint", "python", image, "-c", probe],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if result.returncode == 0:
            return user
    raise OpsError("容器用户无法写入实例私有数据目录，请核对 Docker 的 UID 映射")


def install(args):
    root = args.instance.resolve()
    if (root / "instance.json").is_file():
        old = Instance(root)
        if old.mode != args.mode or old.state["engine"] != args.engine or args.version not in (None, old.state["version"]):
            raise OpsError("已有实例配置不同，请使用独立目录或升级入口")
        return {"installed": True, "version": old.state["version"], "project": old.state["project"]}
    if root.exists() and any(p.name != ".ops.lock" for p in root.iterdir()):
        raise OpsError("安装目录已含其他资料")
    if args.engine == "native" and args.mode not in ("local", "standalone"):
        raise OpsError("原生开发进程仅提供 local 和 standalone 模式")
    stage = Path(tempfile.mkdtemp(prefix=".eco-install-", dir=root.parent))
    try:
        root.mkdir(mode=0o700, exist_ok=True)
        source = load_release(stage, args.release, args.public_key, args.channel, args.version,
                              portable=args.portable)
        tree = Path(source["code"])
        if (tree/"scripts/ecoctl").is_file():
            shutil.copy2(tree/"scripts/ecoctl",stage/"ecoctl")
        template = {"cloud": ".env.cloud.example", "nas": ".env.nas.example"}.get(args.mode, ".env.example")
        private_write(stage / "config.env", (args.env_file or tree / template).read_bytes())
        for key in ("bootstrap", "queue_key", "pg_admin", "pg_app", "node_token", "service.env"):
            value = secrets.token_urlsafe(32)
            if key == "queue_key":
                value = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
            if key == "node_token":
                value = args.node_token_file.read_text().strip() if args.node_token_file else ""
            if key == "service.env":
                value = ""
            destination = stage / "secrets" / key
            private_write(destination, (value + "\n").encode())
            if key in ("pg_admin", "pg_app"):
                # 挂载到容器后 postgres UID 需读；宿主父目录为 0700。
                destination.chmod(0o444)
        if args.mode != "nas":
            (stage / "secrets/web").mkdir(mode=0o700)
            private_write(stage / "secrets/model_key", base64.urlsafe_b64encode(secrets.token_bytes(32)))
            private_write(stage / "secrets" / MODEL_CATALOG, b'{"models":[],"daily_micro_usd":0,"monthly_micro_usd":0}\n')
        user = str(os.getuid()) + ":" + str(os.getgid()) if os.name == "posix" else "1000:1000"
        container_users = [user]
        if args.engine != "native":
            need("docker")
            security = run(["docker", "info", "--format", "{{json .SecurityOptions}}"], capture_output=True, text=True)
            if "rootless" in security.stdout:
                container_users.append("0:0")
        state = dict(source, mode=args.mode, engine=args.engine, admin=args.username,
                     project="ecocloud-" + uuid.uuid4().hex[:12], python=str(args.python.absolute()),
                     container_user=user, data=str(root / "data/initial"), pg=str(root / "postgres/initial"))
        prepared = dict(state, data=str(stage / "data/initial"), pg=str(stage / "postgres/initial"))
        for dir_name in (prepared["data"], prepared["pg"]):
            Path(dir_name).mkdir(mode=0o700, parents=True)
        staged = Instance(stage, prepared)
        for _, address, port in published_ports(staged.mode, staged.settings):
            check_port(address, int(port))
        check_space(stage, 1024 * 1024)
        prepare_image(staged, args.release, args.offline)
        if not staged.native:
            check_capacity(stage, state["image"], mode=args.mode)
            state["container_user"] = writable_container_user(state["image"], staged.data, container_users)
        state["code"] = str(root / "revisions" / state["commit"])
        private_write(stage / "instance.json", encoded(state))
        # 根内锁文件保持在原处，崩溃前留下分段可识别，核心记录最后发布。
        moved = []
        try:
            for child in sorted(stage.iterdir(), key=lambda p: p.name == "instance.json"):
                child.rename(root / child.name)
                moved.append(child.name)
        except BaseException:
            for name in reversed(moved):
                (root / name).rename(stage / name)
            raise
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    return {"mode": args.mode, "project": state["project"], "version": state["version"], "instance": str(root)}


def external_pg_dump(service):
    if not NAME.fullmatch(service):
        raise OpsError("PG service 标识无效")
    def do_dump(out):
        need("pg_dump")
        run(["pg_dump", "-Fc", "--no-owner", "-d", f"service={service}", "-f", out])
        run(["pg_restore", "--list", out], stdout=subprocess.DEVNULL)
        version = run(["psql", "-XAt", "-d", f"service={service}", "-c", "SHOW server_version"],
                      text=True, capture_output=True).stdout.strip()
        return {"server": version, "format": "pg_dump-custom"}
    return do_dump


def external_pg_restore(service, database):
    if not all(NAME.fullmatch(value) for value in (service, database)):
        raise OpsError("PG service 或新库标识无效")
    def restore(dump):
        need("createdb")
        run(["createdb", "--maintenance-db", f"service={service}", database])
        run(["pg_restore", "--single-transaction", "--exit-on-error", "--no-owner",
             "-d", f"service={service} dbname={database}", dump])
    return restore


def make_backup(args, tier=None, resume=True):
    store = args.store or args.instance / "backups"
    if args.data_dir:
        version = safe_version(ROOT)
        try:
            commit = git(ROOT, "rev-parse", "HEAD")
        except subprocess.CalledProcessError:
            commit = "unavailable"
        return create_backup(args.data_dir, store, version=version, commit=commit, tier=tier or args.tier,
                             pg_dump=external_pg_dump(args.pg_service) if args.pg_service else None)
    instance = Instance(args.instance)
    return instance.backup(store, tier or args.tier, resume=resume)


def encrypted_secrets(args):
    from cryptography.fernet import Fernet, InvalidToken
    separate(args.key_file, args.package.parent)
    cipher = Fernet(args.key_file.read_bytes().strip())
    if args.command == "backup-secrets":
        separate(args.instance, args.package.parent)
        separate(args.key_file, args.instance)
        directory = args.instance / "secrets"
        files = [args.instance / "config.env", *payload_paths(directory)]
        if directory.is_symlink() or any(p.is_symlink() for p in files) or sum(p.stat().st_size for p in files) > 1024*1024:
            raise OpsError("密钥档案须为不超过 1 MiB 的普通文件")
        data = {p.relative_to(args.instance).as_posix(): base64.b64encode(p.read_bytes()).decode() for p in files}
        private_write(args.package, cipher.encrypt(encoded({"format": 1, "files": data})))
        return {"encrypted": True, "files": len(files)}
    separate(args.to, args.key_file)
    separate(args.to, args.package)
    if args.to.exists() or args.package.stat().st_size > 3 * 1024 * 1024:
        raise OpsError("需要全新的密钥恢复目录及受支持的密文大小")
    try:
        decoded = json.loads(cipher.decrypt(args.package.read_bytes()))
    except InvalidToken as err:
        raise OpsError("密钥档案认证失败") from err
    if decoded["format"] != 1:
        raise OpsError("密钥包版本不匹配")
    args.to.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".keys-", dir=args.to.parent))
    try:
        for name, value in decoded["files"].items():
            rel = safe_name(name)
            if str(rel) not in {"config.env", "secrets/web/catalog.enc"} and not (len(rel.parts) == 2 and rel.parts[0] == "secrets"):
                raise OpsError("密钥档案含未知类别")
            private_write(stage / rel, base64.b64decode(value, validate=True))
        if (stage / "secrets/model_key").is_file():
            (stage / "secrets/web").mkdir(mode=0o700, exist_ok=True)
        stage.rename(args.to)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    return {"restored": True, "files": len(decoded["files"])}


def switch(args):
    old = Instance(args.instance)
    if args.command == "upgrade":
        candidate = load_release(old.root, args.release, args.public_key, args.channel, None)
        if candidate["commit"] == old.state["commit"]:
            return {"version": old.state["version"], "already_current": True}
        branch = uuid.uuid4().hex
        target = dict(old.state, **candidate)
        target.update(data=str(old.root / "data" / branch), pg=str(old.root / "postgres" / branch))
        new = Instance(old.root, target)
        if new.mode != "nas" and (new.code / "deploy/web-models.yml").is_file():
            (new.root / "secrets/web").mkdir(mode=0o700, exist_ok=True)
            key = new.root / "secrets/model_key"
            if not key.exists():
                if (new.root / "secrets/web/catalog.enc").exists():
                    raise OpsError("缺少模型密钥，请先从加密备份恢复")
                private_write(key, base64.urlsafe_b64encode(secrets.token_bytes(32)))
        prepare_image(new, args.release, args.offline)
    else:
        if not (old.root / "previous.json").exists():
            raise OpsError("此实例无上一版本")
        new = Instance(old.root, json.loads((old.root / "previous.json").read_bytes()))
    if not new.native:
        count = total = 0
        for path in (old.data, Path(old.state["pg"])):
            for entry in path.rglob("*"):
                if entry.is_file() and not entry.is_symlink():
                    count += 1
                    total += entry.stat().st_size
        check_capacity(new.root, new.state["image"], mode=new.mode, restored=total, files=count,
                       store=args.store or old.root / "backups")
    was_active = old.active()
    backup = None
    try:
        backup = old.backup(args.store or old.root / "backups", "upgrade", resume=False)
        old.stop()
        record(old.root / "pending.json", {"from": old.state, "to": new.state, "was_active": was_active})
        if args.command == "upgrade":
            restore_backup(backup, new.data, pg_restore=new.pg_restore if new.mode == "nas" else None)
        new.start(bootstrap=False)
        record(old.root / "previous.json", old.state)
        new.save()
        (old.root / "pending.json").unlink()
    except BaseException:
        if (old.root / "pending.json").exists():
            new.stop()
        old.save()
        if was_active:
            old.start(bootstrap=False)
        (old.root / "pending.json").unlink(missing_ok=True)
        raise
    return {"version": new.state["version"], "commit": new.state["commit"], "backup": str(backup),
            "previous_data_retained": True}


def recover(instance):
    # 中断事务始终从原记录和原数据重启。保留新数据供诊断。
    pending = Path(instance) / "pending.json"
    if not pending.exists():
        return
    journal = json.loads(pending.read_bytes())
    new = Instance(instance, journal["to"])
    new.stop()
    old = Instance(instance, journal["from"])
    old.save()
    if journal["was_active"]:
        old.start(bootstrap=False)
    pending.unlink()


def execute(args):
    cmd = args.command
    if args.dry_run:
        planned = {"install": ["检查运行时、磁盘与端口", "准备不可变版本目录及私有配置"],
                   "upgrade": ["验证独立公钥签名和兼容性", "停写、备份、恢复到新目录", "检查健康后切换"],
                   "rollback": ["备份当前分支数据", "回到上一组代码及数据并复核健康"],
                   "migrate": ["完整备份并校验", "恢复到独立新目录", "待人工切换"],
                   "backup": ["检查写入者", "备份数据库与附件", "校验再发布"],
                   "restore": ["验证清单及数据", "写入独立新目录"]}
        return {"dry_run": True, "operation": cmd, "steps": planned.get(cmd, [cmd]),
                "instance": str(args.instance), "target": str(getattr(args, "to", "") or "")}
    if cmd == "verify":
        if args.backup:
            m = verify_backup(args.backup)
            return {"backup_id": m["backup_id"], "validation_result": "passed", "size": m["backup_size"]}
        if args.release:
            m = verify_release(args.release, args.public_key)
            return {"commit": m["source_commit"], "channel": m["channel"], "signature_checked": bool(args.public_key)}
        raise OpsError("指定 --backup 或 --release")
    if cmd in ("backup-secrets", "restore-secrets"):
        return encrypted_secrets(args)
    if cmd == "retention":
        return {"eligible": retention(args.store, args.tier, args.keep, apply=args.apply), "applied": args.apply}
    if cmd in ("backup", "migrate"):
        backup = make_backup(args, "migration" if cmd == "migrate" else None)
        result = {"backup": str(backup), "backup_id": backup.name}
        if cmd == "backup" and args.tier in ("daily", "weekly", "monthly"):
            defaults = json.loads((ROOT / "manifests/deployment.json").read_bytes())["retention"]
            keep = int(os.environ.get("ECO_" + args.tier.upper() + "_KEEP", defaults[args.tier]))
            result["retired"] = retention(backup.parent, args.tier, keep, apply=True)
        if args.replica:
            result["replica"] = str(replicate(backup, args.replica))
        if cmd == "migrate":
            pg = external_pg_restore(args.target_pg_service, args.pg_new_db) if args.target_pg_service else None
            restore_backup(backup, args.to, pg)
            result.update(data=str(args.to), cutover="manual", database=args.pg_new_db if pg else None)
        return result
    if cmd == "restore":
        pg = external_pg_restore(args.target_pg_service, args.pg_new_db) if args.target_pg_service else None
        m = restore_backup(args.backup, args.to, pg)
        return {"restored": m["backup_id"], "destination": str(args.to), "database": args.pg_new_db if pg else None}
    if cmd == "import-backup":
        instance = Instance(args.instance)
        manifest = verify_backup(args.backup)
        if instance.state.get("imported") == manifest["backup_id"]:
            return {"backup_id": manifest["backup_id"], "already_imported": True}
        if instance.active() or any(instance.data.iterdir()) or any(Path(instance.state["pg"]).iterdir()):
            raise OpsError("导入目标必须是尚未启动写入的新实例")
        if ("postgres.dump" in manifest["file_list"]) != (instance.mode == "nas"):
            raise OpsError("备份数据库与目标部署模式不匹配")
        token = uuid.uuid4().hex
        state = dict(instance.state, data=str(instance.root / "data" / token),
                     pg=str(instance.root / "postgres" / token), imported=manifest["backup_id"])
        target = Instance(instance.root, state)
        if not target.native:
            check_capacity(target.root, target.state["image"], mode=target.mode,
                           restored=manifest["backup_size"], files=len(manifest["file_list"]))
        restore_backup(args.backup, target.data, target.pg_restore if target.mode == "nas" else None)
        Path(state["pg"]).mkdir(mode=0o700, exist_ok=True, parents=True)
        target.save()
        return {"backup_id": manifest["backup_id"], "new_data": str(target.data)}
    if cmd == "install":
        return install(args)
    if cmd in ("upgrade", "rollback"):
        return switch(args)
    instance = Instance(args.instance)
    if cmd == "start":
        try:
            return instance.start()
        except BaseException:
            instance.stop()
            raise
    if cmd == "uninstall":
        if not args.confirm:
            raise OpsError("请用 --confirm 确认停止本实例并移除服务容器。数据和密钥保留")
        instance.stop()
        if not instance.native:
            instance.compose("down", "--timeout", "20")
        return {"removed_services": instance.state["project"], "kept": str(instance.root)}
    if cmd == "stop":
        instance.stop()
        return {"stopped": instance.state["project"]}
    if cmd == "healthcheck":
        return instance.health(timeout=6)
    raise OpsError("不支持的操作")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("install", "start", "stop", "healthcheck", "uninstall", "upgrade", "rollback", "backup", "restore",
                 "migrate", "verify", "retention", "backup-secrets", "restore-secrets", "import-backup"):
        p = commands.add_parser(name)
        p.add_argument("--instance", type=Path, default=DEFAULT_INSTANCE)
        p.add_argument("--dry-run", action="store_true")
        if name in ("install", "upgrade", "verify"):
            p.add_argument("--release", type=Path, required=name == "upgrade")
            p.add_argument("--public-key", type=Path)
            p.add_argument("--channel", choices=["stable", "candidate"], default="stable")
            p.add_argument("--offline", action="store_true")
        if name == "uninstall":
            p.add_argument("--confirm", action="store_true")
        if name == "install":
            p.add_argument("--portable", action="store_true", help="从已核对的便携源码包安装")
            p.add_argument("--mode", choices=MODES, default="local")
            p.add_argument("--engine", choices=["docker", "native"], default="docker")
            p.add_argument("--env-file", type=Path)
            p.add_argument("--node-token-file", type=Path)
            p.add_argument("--version")
            p.add_argument("--python", type=Path, default=Path(sys.executable))
            p.add_argument("--username", default="operator")
        if name in ("backup", "migrate", "rollback", "upgrade", "retention"):
            p.add_argument("--store", type=Path, required=name == "retention")
        if name in ("backup", "migrate"):
            p.add_argument("--data-dir", type=Path)
            p.add_argument("--replica", type=Path)
            p.add_argument("--pg-service", help="显式源数据库的 libpq service 名")
        if name in ("backup", "retention"):
            p.add_argument("--tier", choices=TIERS, default="manual")
        if name in ("migrate", "restore"):
            p.add_argument("--target-pg-service")
            p.add_argument("--pg-new-db", default="eco_restore_" + uuid.uuid4().hex[:10])
        if name in ("backup-secrets", "restore-secrets"):
            p.add_argument("--package", required=True, type=Path)
            p.add_argument("--key-file", required=True, type=Path)
        if name in ("restore", "import-backup", "verify"):
            p.add_argument("--backup", type=Path, required=name != "verify")
        if name in ("migrate", "restore", "restore-secrets"):
            p.add_argument("--to", required=True, type=Path)
        if name == "retention":
            p.add_argument("--keep", required=True, type=int)
            p.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    managed = args.command in ("install", "start", "stop", "uninstall", "upgrade", "rollback", "import-backup") or (
        args.command in ("migrate", "backup") and not args.data_dir)
    try:
        with lock(args.instance / ".ops.lock") if managed and not args.dry_run else contextlib.nullcontext():
            if managed and not args.dry_run:
                recover(args.instance)
            result = execute(args)
        if managed and not args.dry_run:
            directory = args.instance / "logs"
            directory.mkdir(mode=0o700, exist_ok=True)
            with (directory / "operations.jsonl").open("ab") as f:
                f.write((json.dumps({"at": now(), "action": args.command, "result": "ok"}) + "\n").encode())
        print(json.dumps(result, ensure_ascii=False))
    except (OpsError, OSError, ValueError, KeyError, sqlite3.Error, subprocess.CalledProcessError) as err:
        if isinstance(err, subprocess.CalledProcessError):
            message = f"{Path(err.cmd[0]).name} 返回 {err.returncode}"
        else:
            message = str(err)
        parser.exit(1, "操作失败：" + message + "\n")


if __name__ == "__main__":
    main()

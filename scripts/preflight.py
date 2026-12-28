"""Read-only checks for a fresh Aveia Cloud source installation."""
import os
import re
import stat
import sys

import capacity
from backup_core import OpsError, separate
from ops import ROOT, check_port, published_ports, safe_version, verify_portable


def platform():
    if sys.platform != "linux" or os.uname().machine != "x86_64":
        raise OpsError("发行版一键容器部署支持 Linux x86_64")
    if sys.version_info < (3, 11):
        raise OpsError("便携包需要 Python 3.11 或更新版本")
    return {"os": "linux", "arch": "x86_64", "python": sys.version.split()[0]}


def package():
    commit, _ = verify_portable(ROOT)
    return {"version": safe_version(ROOT), "commit": commit, "signed": False}


def destination(instance):
    # The installer stages beside the instance, then renames entries into it.
    path = instance.absolute()
    if ".." in path.parts:
        raise OpsError("请指定不含 .. 的实例路径")
    parent = path.parent
    for part in (*reversed(path.parents), path):
        try:
            mode = part.lstat().st_mode
        except FileNotFoundError:
            break
        if not stat.S_ISDIR(mode):
            raise OpsError("实例路径含链接或非目录项")
        if part != path:
            parent = part
    separate(path, ROOT)
    if not os.access(parent, os.W_OK | os.X_OK):
        raise OpsError("实例上级目录不可写或不可进入")
    if path.exists():
        meta = path.stat()
        if meta.st_dev != parent.stat().st_dev:
            raise OpsError("实例和安装暂存目录必须在同一文件系统")
        if (meta.st_uid != os.geteuid() or meta.st_mode & 0o777 != 0o700
                or not os.access(path, os.R_OK | os.W_OK | os.X_OK)):
            raise OpsError("已有实例目录须归当前用户所有且为可读写的私有目录（0700）")
        if any(path.iterdir()):
            raise OpsError("新实例目录必须为空，不能复用已有资料")
        return {"target": "empty"}
    return {"target": "new"}


def ports(mode, settings):
    bindings = list(published_ports(mode, settings))
    # Compose inherits unspecified environment variables from the calling shell.
    keys = [key for key, _, _ in bindings]
    if mode == "standalone":
        keys.append("ECO_BIND")
    for key in keys:
        if key not in settings and os.environ.get(key):
            raise OpsError(f"请清除宿主环境变量 {key} 或在配置文件中显式指定")
    for _, address, port in bindings:
        check_port(address, int(port), bind_only=True)
    return {key: f"{address}:{port}" for key, address, port in bindings}


def compose_version():
    try:
        result = capacity.docker("compose", "version", "--short")
    except ValueError as error:
        raise OpsError("无法读取 Docker Compose 版本，请检查 Docker 与 Compose 插件") from error
    version = re.fullmatch(r"v?(\d+)\.(\d+)(?:\.\d+)?(?:[-+][\w.+-]+)?", result)
    if not version or tuple(map(int, version.groups())) < (2, 24):
        raise OpsError("Docker Compose 需要 v2.24 或更新版本")
    return result


def docker_space(instance, mode):
    try:
        plan = capacity.plan(instance, None, importing=True, mode=mode)
    except ValueError as error:
        raise OpsError("无法核对本机 Docker 容量，请检查 Docker CLI、本地 socket、服务和权限") from error
    if not plan["ok"]:
        raise OpsError("Docker 可用空间或 inode 不足，请用 scripts/capacity.py 核对各卷")
    metrics = ("free_bytes", "required_bytes", "free_inodes", "required_inodes")
    return {"driver": plan["driver"], "estimated": True,
            "volumes": [{key: row[key] for key in metrics} for row in plan["volumes"]]}

"""Linux 本机 Docker 容量预检。只读，不执行清理。估算值按文件系统合并。"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

MIB = 1024 ** 2


def docker(*args):
    try:
        return subprocess.check_output(["docker", *args], text=True, stderr=subprocess.DEVNULL,
                                       timeout=18).strip()
    except (OSError, subprocess.SubprocessError) as e:
        raise ValueError("无法读取本机 Docker，请检查服务、上下文及权限") from e


def local_docker():
    # A named context takes precedence over DOCKER_HOST, even if that looks local.
    host = os.environ.get("DOCKER_HOST")
    if os.environ.get("DOCKER_CONTEXT") or not host:
        host = docker("context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
    if not host.startswith("unix:///") or sys.platform != "linux":
        raise ValueError("请在实际 Linux Docker 主机使用本地 socket 运行预检")


def location(path):
    path = Path(path).absolute()
    while True:
        try:
            stat = path.stat()
            fs = os.statvfs(path)
            return stat.st_dev, fs.f_bavail * fs.f_frsize, fs.f_favail if fs.f_files else None
        except FileNotFoundError:
            path = path.parent
        except PermissionError as e:
            # rootless 守护进程的私有目录可能不可遍历。按 Linux 挂载表找同一个卷，
            # 不读取该目录内容，也不跨过不可访问的独立子挂载。
            mounts = [Path(x.split()[4].replace(r"\040", " ")) for x in
                      Path("/proc/self/mountinfo").read_text().splitlines()]
            closest = max((m for m in mounts if path.is_relative_to(m)), key=lambda m:len(m.parts))
            if closest == path:
                raise ValueError("无法核对 Docker 所在文件系统，请在宿主检查卷权限") from e
            path = closest


def assess(entries):
    volumes = {}
    for purpose, path, size, count in entries:
        if size < 0 or count < 0:
            raise ValueError("容量必须非负")
        dev, free, inodes = location(path)
        row = volumes.setdefault(dev, dict(paths=[], free_bytes=free, required_bytes=128*MIB,
                                            free_inodes=inodes, required_inodes=512))
        row["paths"].append([purpose, str(path)])
        row["free_bytes"] = min(row["free_bytes"], free)
        row["required_bytes"] += size
        row["required_inodes"] += count
    for row in volumes.values():
        row["ok"] = (row["free_bytes"] >= row["required_bytes"] and
                     (row["free_inodes"] is None or row["free_inodes"] >= row["required_inodes"]))
    return list(volumes.values())


def plan(root, image, *, importing=False, restored=0, files=0, store=None,
         archive_bytes=0, mode="standalone", fresh_host=False):
    if fresh_host:
        driver, data, size = "unknown", "/var/lib/docker", 0
    else:
        local_docker()
        driver, data = docker("info", "--format", "{{.Driver}}|{{.DockerRootDir}}").split("|", 1)
        if not driver or not os.path.isabs(data):
            raise ValueError("Docker 数据目录未知")
        size = 0 if importing else int(docker("image", "inspect", "--format", "{{.Size}}", image))
    image_size = max(344*MIB, size)
    deep_copy = driver in ("vfs", "unknown")
    # VFS 各镜像层独立复制，还需容纳 init、运行层和临时容器。
    extra = {"standalone": 0, "cloud": 150, "nas": 600, "local": 0}[mode] * MIB
    write = (image_size+extra)*2 if deep_copy else 96*MIB
    entries = [("Docker 写层", data, write, 40000 if deep_copy else 1500),
               ("实例和恢复副本", root, 32*MIB + restored, files+256)]
    if importing or fresh_host:
        load = (image_size*22 + extra*12) if deep_copy else (image_size+extra)*3
        entries.append(("镜像展开预算", data, load, 180000 if deep_copy else 30000))
        # Docker 29 containerd 快照可能独占文件系统。
        if not deep_copy and Path("/var/lib/containerd").is_dir():
            entries.append(("containerd", "/var/lib/containerd", image_size+extra, 20000))
    if store:
        entries.append(("升级前快照", store, restored+32*MIB, files+256))
    if archive_bytes:
        entries.append(("安装暂存", tempfile.gettempdir(), 2*archive_bytes+96*MIB, 2500))
    if fresh_host:
        entries.append(("系统依赖", "/var", 1024*MIB, 15000))
    rows = assess(entries)
    return {"driver":driver, "estimated":True, "volumes":rows, "ok":all(x["ok"] for x in rows)}


def require(*args, **kwargs):
    result = plan(*args, **kwargs)
    if not result["ok"]:
        raise ValueError("Docker 空间或 inode 不足，未执行清理。"+json.dumps(result,ensure_ascii=False))
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--instance",type=Path,default=Path("/opt/eco-cloud"))
    p.add_argument("--archive",type=Path)
    p.add_argument("--restore-from",type=Path)
    p.add_argument("--store",type=Path)
    p.add_argument("--mode",choices=("standalone","cloud","local","nas"))
    args=p.parse_args()
    state=args.instance/"instance.json"
    current=json.loads(state.read_bytes()) if state.exists() else {}
    size=count=0
    if args.restore_from:
        if not args.restore_from.is_dir():
            p.error("恢复目录不存在")
        for entry in args.restore_from.rglob("*"):
            if entry.is_symlink():
                p.error("请单独核算链接指向的存储")
            count+=1
            if entry.is_file():
                size+=entry.stat().st_size
    result=plan(args.instance,current.get("image"),importing=bool(args.archive) or not current,
                restored=size,files=count,store=args.store,mode=args.mode or current.get("mode","standalone"),
                archive_bytes=args.archive.stat().st_size if args.archive else 0,
                fresh_host=not shutil.which("docker"))
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result["ok"] else 2


if __name__=="__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError) as err:
        sys.exit("预检未通过："+str(err))

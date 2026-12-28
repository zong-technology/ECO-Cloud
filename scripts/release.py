#!/usr/bin/env python3
"""从固定 Git 对象构建可迁移发行包，签名密钥由发行人独立保管。"""
import argparse
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True

from backup_core import OpsError, digest, encoded, payload_paths, private_write, safe_name, separate

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = "manifests/release.json"
SIGNATURE = "checksums/release.ed25519"
SUMS = "checksums/SHA256SUMS"
IGNORED = {MANIFEST, SIGNATURE, SUMS}


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def source_allowed(name):
    path = safe_name(name)
    skip = {".git", ".venv", "node_modules", "__pycache__", ".pytest_cache", "obj", "bin",
            ".ruff_cache", ".mypy_cache", "htmlcov", "test-results"}
    if any(p.lower() in skip for p in path.parts):
        return False
    filename = path.name.lower()
    if filename == ".coverage" or filename.startswith(".coverage."):
        return False
    if filename.endswith(("-wal", "-shm", "-journal")):
        if filename.rsplit("-", 1)[0].endswith((".sqlite", ".sqlite3", ".db")):
            return False
    if filename.startswith(".env") and not filename.endswith(".example"):
        return False
    return path.suffix.lower() not in {".db", ".sqlite", ".sqlite3", ".pem", ".pfx", ".p12", ".key",
                                        ".zip", ".exe", ".msi", ".dmp", ".bak", ".pyc", ".tgz", ".ipa",
                                        ".whl", ".pyo", ".pdb", ".tar", ".gz", ".7z", ".rar"}


def snapshot(repo, ref, destination):
    commit = git(repo, "rev-parse", "--verify", ref + "^{commit}")
    destination.mkdir(parents=True)
    omissions = []
    with tempfile.TemporaryFile() as raw:
        subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", commit], stdout=raw, check=True)
        raw.seek(0)
        with tarfile.open(fileobj=raw, mode="r|") as archive:
            for item in archive:
                if item.isdir():
                    continue
                if not item.isfile() or not source_allowed(item.name):
                    omissions.append(item.name)
                    continue
                output = destination / item.name
                output.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(item) as src, output.open("xb") as dst:
                    shutil.copyfileobj(src, dst)
                output.chmod(0o755 if item.mode & 0o111 else 0o644)
    return {"commit": commit, "tags": git(repo, "tag", "--points-at", commit).splitlines(),
            "source_exclusions": omissions}


def list_checks(tree):
    return {p.relative_to(tree).as_posix(): digest(p) for p in payload_paths(tree)
            if p.relative_to(tree).as_posix() not in IGNORED}


def verify_release(root, public_key=None):
    root = Path(root).resolve()
    for item in (MANIFEST, SUMS, SIGNATURE):
        if (root / item).is_symlink():
            raise OpsError("发行材料不接受符号链接")
    raw = (root / MANIFEST).read_bytes()
    manifest = json.loads(raw)
    if manifest.get("format") != "eco-cloud/release-v1" or manifest.get("protocol") != 1:
        raise OpsError("发行格式或协议主版本不兼容")
    if manifest.get("control_schema") != 1 or manifest.get("data_format") != 1:
        raise OpsError("数据库或备份格式与此升级器不兼容")
    if public_key:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        separate(Path(public_key), root)
        key = serialization.load_pem_public_key(Path(public_key).read_bytes())
        if not isinstance(key, Ed25519PublicKey):
            raise OpsError("升级公钥类型不支持")
        try:
            key.verify((root / SIGNATURE).read_bytes(), raw)
        except (InvalidSignature, FileNotFoundError) as err:
            raise OpsError("发行签名缺失或验证失败") from err
    checks = list_checks(root)
    if manifest.get("files") != checks:
        raise OpsError("发行文件缺失、额外或哈希不符")
    expected = sums(checks | {MANIFEST: digest(root / MANIFEST)})
    if (root / SUMS).read_bytes() != expected:
        raise OpsError("发行哈希清单不符")
    return manifest


def sums(files):
    return "".join(h + "  " + n + "\n" for n, h in sorted(files.items())).encode()


def oci_identities(archive, images):
    """Authenticate both classic config IDs and Docker 29 containerd manifest IDs."""
    index,configs={},{}
    with tarfile.open(archive,"r|*") as stream:
        for member in stream:
            if not member.isfile() or member.size > 1024 * 1024:
                continue
            name=member.name
            if name=="index.json":
                index=json.loads(stream.extractfile(member).read())
            elif re.fullmatch(r"blobs/sha256/[0-9a-f]{64}",name):
                raw=stream.extractfile(member).read()
                if not raw.startswith(b"{"):
                    continue
                try:
                    blob=json.loads(raw)
                except (UnicodeError,ValueError):
                    continue
                if blob.get("schemaVersion")!=2 or not isinstance(blob.get("config"),dict):
                    continue
                digest="sha256:"+hashlib.sha256(raw).hexdigest()
                if digest!="sha256:"+name.split("/")[-1]:
                    raise OpsError("镜像清单内容与摘要不符")
                configs[digest]=blob["config"].get("digest")
    result={}
    for desc in index.get("manifests",[]):
        name=desc.get("annotations",{}).get("io.containerd.image.name","")
        ref=name.removeprefix("docker.io/library/")
        if ref not in images or not ref.startswith("eco-cloud:"):
            continue
        manifest=desc["digest"]
        config=configs.get(manifest)
        if not config or not re.fullmatch("sha256:[a-f0-9]{64}",config) or images[ref] not in (manifest,config):
            raise OpsError("无法核实已导出应用的 OCI 清单与配置摘要")
        if ref in result:
            raise OpsError("镜像归档中出现重复应用标签")
        result[ref]={"config":config,"manifest":manifest}
    return result



def reuse_health_image(base, public_key, cloud, target, version, commit):
    """仅在 health.1 镜像全部构建输入一致时换发行标签。所有内容寻址对象保持不变。"""
    from io import BytesIO
    old = verify_release(base, public_key)
    if (old["source_commit"] != "f17daf69eba964c250c0b068aa37fdbffd11bde8"
            or version != old["application_version"] or len(old["images"]) != 1):
        raise OpsError("须使用原版 RC2-health.1 及其公钥")
    inputs = ("Dockerfile","VERSION","requirements.lock","local-agent","backend","database",
              "home_node","manifests","apps/dist","deploy/entrypoint.py")
    def inventory(root):
        paths = (root/p for p in inputs)
        return {f.relative_to(root):digest(f) for p in paths
                for f in (payload_paths(p) if p.is_dir() else [p])}
    if inventory(cloud) != inventory(base/"source/ECO-Cloud"):
        raise OpsError("镜像构建输入已改变，请重新构建")
    old_ref, image_id = next(iter(old["images"].items()))
    new_ref = "eco-cloud:" + version + "-" + commit[:12]
    before,after = old_ref.split(":")[1],new_ref.split(":")[1]
    target.parent.mkdir()
    with tarfile.open(base/"offline/images.tar.gz","r|gz") as src, gzip.open(target,"wb",compresslevel=3) as gz:
        with tarfile.open(fileobj=gz,mode="w|") as dst:
            for item in src:
                if item.isdir():
                    dst.addfile(item)
                    continue
                if not item.isfile():
                    raise OpsError("镜像内存在非普通文件")
                with src.extractfile(item) as data:
                    if item.name in ("manifest.json","index.json","repositories"):
                        content = data.read().replace(before.encode(),after.encode())
                        if after.encode() not in content:
                            raise OpsError("归档标签不匹配")
                        item.size = len(content)
                        dst.addfile(item, BytesIO(content))
                    else:
                        dst.addfile(item, data)
    images = {new_ref:image_id}
    identities = oci_identities(target, images)
    if identities.get(new_ref) != old["oci_identities"][old_ref]:
        raise OpsError("OCI 配置或清单摘要已改变")
    return images,identities


def build_release(args):
    output_dir = Path(args.output).resolve()
    upstream = dict(item.split("=", 1) for item in args.upstream)
    ref = args.ref
    source_commit = git(ROOT, "rev-parse", "--verify", ref + "^{commit}")
    version = git(ROOT, "show", source_commit + ":VERSION")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9.]+)?", version):
        raise OpsError("版本串无效")
    name = "ECO-Cloud-Release-v" + version
    final = output_dir / name
    if final.exists() or (args.archive and (output_dir / (name + ".tar.gz")).exists()):
        raise OpsError("目标发行包已存在，请采用新的输出目录")
    if args.dry_run:
        return {"version": version, "commit": source_commit, "path": str(final), "dry_run": True}
    output_dir.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".pack-", dir=output_dir))
    archive_tmp = stage.with_suffix(".tgz-part")
    try:
        cloud = stage / "source/ECO-Cloud"
        sources = {"ECO-Cloud": snapshot(ROOT, source_commit, cloud)}
        known = json.loads((cloud / "manifests/upstream.json").read_bytes())
        if set(upstream) - set(known):
            raise OpsError("未登记的上游名称")
        for product, pin in known.items():
            sources[product] = {"commit": pin["commit"], "url": pin["url"], "included": product in upstream}
            if product in upstream:
                sources[product].update(snapshot(Path(upstream[product]), pin["commit"], stage / "source" / product))
        for group, rel in (("deploy", "deploy"), ("scripts", "scripts"), ("firmware", "firmware"),
                            ("sdk", "packages"), ("migrations", "database/migrations"), ("docs", "docs"),
                            ("manifests", "manifests")):
            shutil.copytree(cloud / rel, stage / group)
        for filename in cloud.glob("*.md"):
            shutil.copyfile(filename, stage / "docs" / filename.name)
        for filename in ("VERSION", "MIGRATION.md", "BACKUP.md", "RESTORE.md", "ROLLBACK.md"):
            shutil.copyfile(cloud / filename, stage / filename)
        shutil.copyfile(cloud / "DEPLOYMENT.md", stage / "INSTALL.md")
        launcher = cloud / "scripts/deploy.sh"
        if launcher.is_file():
            shutil.copy2(launcher, stage / "deploy.sh")
        for pattern in ("compose*.yml", "compose*.yaml", ".env*.example", "Dockerfile"):
            for entry in cloud.glob(pattern):
                shutil.copyfile(entry, stage / "deploy" / entry.name)
        images = {}
        identities = {}
        if getattr(args, "health_release", None):
            if args.image or not args.health_public_key:
                raise OpsError("复用镜像时须提供独立公钥，不能同时使用 --image")
            images, identities = reuse_health_image(args.health_release, args.health_public_key, cloud,
                    stage/"offline/images.tar.gz", version, source_commit)
        if args.image:
            folder = stage / "offline"
            folder.mkdir()
            for name_ref in args.image:
                image_id = subprocess.check_output(["docker", "image", "inspect", "--format", "{{.Id}}", name_ref], text=True).strip()
                images[name_ref] = image_id
            with subprocess.Popen(["docker", "image", "save", *images], stdout=subprocess.PIPE) as process:
                with gzip.open(folder / "images.tar.gz", "wb", compresslevel=3) as sink:
                    shutil.copyfileobj(process.stdout, sink, length=1024 * 1024)
                if process.wait():
                    raise OpsError("镜像归档失败")
            identities = oci_identities(folder / "images.tar.gz", images)
        if args.wheelhouse:
            folder = stage / "offline/wheels"
            folder.mkdir(parents=True)
            for file in sorted(Path(args.wheelhouse).glob("*.whl")):
                if file.is_symlink():
                    raise OpsError("依赖仓不接受符号链接")
                shutil.copyfile(file, folder / file.name)
            if not any(folder.iterdir()):
                raise OpsError("离线轮包目录为空")
        manifest = {"format": "eco-cloud/release-v1", "application_version": version,
                    "channel": "candidate" if "-" in version else "stable",
                    "protocol": 1, "control_schema": 1, "data_format": 1,
                    "source_commit": source_commit, "sources": sources, "images": images, "oci_identities": identities,
                    "files": list_checks(stage)}
        private_write(stage / MANIFEST, encoded(manifest))
        private_write(stage / SUMS, sums(manifest["files"] | {MANIFEST: digest(stage / MANIFEST)}))
        if args.sign_key:
            from cryptography.hazmat.primitives import serialization
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
            separate(args.sign_key, output_dir)
            key = serialization.load_pem_private_key(Path(args.sign_key).read_bytes(), password=None)
            if not isinstance(key, Ed25519PrivateKey):
                raise OpsError("发行签名使用 Ed25519 私钥")
            private_write(stage / SIGNATURE, key.sign((stage / MANIFEST).read_bytes()))
        verify_release(stage)
        if args.archive:
            with tarfile.open(archive_tmp, "w:gz", compresslevel=5) as tar:
                tar.add(stage, arcname=name)
        stage.rename(final)
        if args.archive:
            archive = output_dir / (name + ".tar.gz")
            archive_tmp.rename(archive)
            checks = sums({archive.name: digest(archive)})
            private_write(output_dir / (archive.name + ".sha256"), checks)
            if args.sign_key:
                private_write(output_dir / (archive.name + ".sha256.sig"), key.sign(checks))
    finally:
        shutil.rmtree(stage, ignore_errors=True)
        archive_tmp.unlink(missing_ok=True)
    return {"path": str(final), "commit": source_commit, "version": version, "files": len(manifest["files"]),
            "images": list(manifest["images"]), "signed": bool(args.sign_key)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--upstream", action="append", default=[], metavar="NAME=GIT_DIR")
    parser.add_argument("--image", action="append", default=[], help="归档一个已核对的本机镜像，可重复")
    parser.add_argument("--health-release", type=Path, help="仅供构建输入与 health.1 完全一致的客户端和运维修订")
    parser.add_argument("--health-public-key", type=Path)
    parser.add_argument("--wheelhouse", type=Path)
    parser.add_argument("--sign-key", type=Path)
    parser.add_argument("--archive", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    try:
        print(json.dumps(build_release(parser.parse_args()), ensure_ascii=False))
    except (OpsError, ValueError, OSError, subprocess.CalledProcessError) as err:
        parser.exit(1, f"发行失败：{err}\n")


if __name__ == "__main__":
    main()

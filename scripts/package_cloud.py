#!/usr/bin/env python3
"""Build a reproducible, unsigned Aveia Cloud source installer from Git HEAD."""
import argparse
import gzip
import json
import os
import subprocess
import tarfile
import tempfile
from pathlib import Path

from backup_core import OpsError, digest, payload_paths
from ops import portable_sums, safe_version, verify_portable
from release import ROOT, snapshot, sums

# Ship runtime and development sources, not work logs, deployment state or field kits.
SOURCES = {"apps", "backend", "database", "deploy", "firmware", "home_node", "local-agent",
           "manifests", "native", "packages", "scripts", "tests"}
TOP = {"deploy.sh", ".dockerignore", ".env.example", ".env.cloud.example", ".env.nas.example", "Dockerfile",
       "VERSION", "requirements.in", "requirements.lock", "requirements-dev.lock", "pyproject.toml",
       "compose.yaml", "compose.local.yml", "compose.cloud.yml", "compose.nas.yml", "compose.standalone.yml"}
# The offline regression tests read these four tracked protocol fixtures verbatim.
FIXTURES = {f"docs/evidence/model-round1/gateway-{n:02}.json" for n in (5, 6, 8, 10)}


def include(path):
    if any(name.lower() in {"secrets", "state", "backups"} for name in path.parts):
        return False
    if path.as_posix() in FIXTURES:
        return True
    if path.parts[0] == "docs":
        return path.suffix == ".md" and len(path.parts) == 2
    if len(path.parts) == 1:
        return path.name in TOP or (path.suffix == ".md" and path.name != "AGENTS.md")
    return path.parts[0] in SOURCES and path.suffix.lower() not in {".log", ".env"}


def normalize(member):
    member.uid = member.gid = member.mtime = 0
    member.uname = member.gname = ""
    member.mode = 0o755 if member.isdir() or member.mode & 0o111 else 0o644
    return member


def build(repo, output):
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        source = Path(tmp) / "source"
        commit = snapshot(repo, "HEAD", source)["commit"]
        version = safe_version(source)
        name = "aveia-cloud-" + version
        archive = output / (name + ".tar.gz")
        checksum = output / (archive.name + ".sha256")
        if os.path.lexists(archive) or os.path.lexists(checksum):
            raise OpsError("目标文件已存在，请使用新的输出目录")
        tree = Path(tmp) / name
        for item in payload_paths(source):
            rel = item.relative_to(source)
            if include(rel):
                target = tree / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                item.rename(target)
        for filename in TOP | {"apps/dist/index.html", "apps/dist/sw.js", "backend/main.py",
                               "deploy/app.yml", "scripts/deploy.sh", "scripts/provision.py", "scripts/ops.py",
                               "scripts/preflight.py", "scripts/ecoctl", "manifests/deployment.json"}:
            if not (tree / filename).is_file():
                raise OpsError(f"缺少安装文件 {filename}")
        (tree / "SOURCE_COMMIT").write_text(commit + "\n")
        (tree / "SHA256SUMS").write_bytes(portable_sums(tree))
        verify_portable(tree)
        blob = Path(tmp) / archive.name
        with blob.open("xb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as stream:
            with tarfile.open(fileobj=stream, mode="w|") as tar:
                tar.add(tree, arcname=name, filter=normalize)
        sha = digest(blob)
        with checksum.open("xb") as handle:
            handle.write(sums({archive.name: sha}))
        blob.rename(archive)
        return {"archive": str(archive), "commit": commit, "version": version,
                "bytes": archive.stat().st_size, "sha256": sha}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("artifacts"))
    try:
        print(json.dumps(build(ROOT, parser.parse_args().output)))
    except (OpsError, OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"打包失败：{exc}\n")

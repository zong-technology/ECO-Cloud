"""Exercise the actual archive, without running an installer or starting Docker."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / "VERSION").read_text().strip()

with patch.object(sys, "path", [str(ROOT / "scripts"), *sys.path]):
    import ops
    import package_cloud
    import preflight


class PortableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.base = Path(cls.temp.name)
        cls.repo = cls.base / "repo"
        cls.repo.mkdir()
        # The main test runner itself may be a Git archive without .git.
        for name in package_cloud.TOP | {"apps/dist/index.html", "apps/dist/sw.js", "backend/main.py",
                                        "deploy/app.yml", "manifests/deployment.json"}:
            (cls.repo / name).parent.mkdir(exist_ok=True, parents=True)
            shutil.copy2(ROOT / name, cls.repo / name)
        for file in (ROOT / "scripts").iterdir():
            if file.is_file():
                (cls.repo / "scripts").mkdir(exist_ok=True)
                shutil.copy2(file, cls.repo / "scripts")
        # Even a broken preview/check dispatcher must never reach the real bootstrap.
        (cls.repo / "scripts/host-bootstrap.sh").write_text("exit 97\n")
        for name in (".env", "backend/test.key", "backend/state/data", "backend/log.log", "backend/db.sqlite",
                     ".github/workflows/other.yml", "docs/evidence/other.log"):
            path = cls.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("excluded")
        cls.git("init", "-q")
        cls.git("add", "-f", ".")
        cls.git("commit", "-qm", "fixture")
        (cls.repo / "backend/untracked.py").write_text("untracked")
        (cls.repo / "VERSION").write_text("dirty")
        cls.info = package_cloud.build(cls.repo, cls.base / "first")
        cls.archive = Path(cls.info["archive"])

    @classmethod
    def git(cls, *args):
        return subprocess.check_output(["git", "-c", "user.name=Test", "-c", "user.email=test@localhost",
                                        "-c", "commit.gpgsign=false", *args], cwd=cls.repo, text=True).strip()

    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = self.work / f"aveia-cloud-{VERSION}"
        with tarfile.open(self.archive) as tar:
            tar.extractall(self.work, filter="data")

    def test_reproducible_snapshot_and_checksum(self):
        self.assertEqual(self.archive.name, f"{self.source.name}.tar.gz")
        result = package_cloud.build(self.repo, self.work / "second")
        self.assertEqual(self.archive.read_bytes(), Path(result["archive"]).read_bytes())
        sha = hashlib.sha256(self.archive.read_bytes()).hexdigest()
        self.assertEqual(Path(str(self.archive) + ".sha256").read_text(), f"{sha}  {self.archive.name}\n")
        self.assertEqual((self.source / "VERSION").read_text().strip(), VERSION)
        self.assertEqual(ops.verify_portable(self.source)[0], self.git("rev-parse", "HEAD"))
        self.assertTrue((self.source / ".env.cloud.example").is_file())
        self.assertEqual(list((self.source / "backend").rglob("*")), [self.source / "backend/main.py"])
        for name in (".env", ".git", ".github", "docs/evidence/other.log"):
            self.assertFalse((self.source / name).exists())
        with self.assertRaises(ops.OpsError):
            package_cloud.build(self.repo, self.archive.parent)

    def test_extracted_help_and_preview_do_not_install(self):
        instance = self.work / "instance"
        for args in (["--help"], ["--dry-run", "--mode", "cloud", "--domain", "cloud.example.org",
                                  "--tls-email", "ops@example.org", "--instance", str(instance)]):
            run = subprocess.run([self.source / "deploy.sh", "--bootstrap", *args], check=True,
                                 env=dict(PATH=os.environ["PATH"], ECO_PYTHON=sys.executable),
                                 text=True, capture_output=True, cwd=self.work)
            self.assertIn("Aveia Cloud", run.stdout)
        self.assertIn("https://cloud.example.org/admin", run.stdout)
        self.assertFalse(instance.exists())

    def test_stage_without_git_or_signed_release(self):
        with patch.object(ops, "ROOT", self.source):
            result = ops.load_release(self.work / "stage", None, None, "candidate", VERSION, portable=True)
            with self.assertRaises(ops.OpsError):
                ops.load_release(self.work / "other", self.source, None, "candidate", VERSION, portable=True)
        self.assertEqual(result["commit"], self.info["commit"])
        self.assertEqual(result["image"], f"eco-cloud:{VERSION}-{result['commit'][:12]}")
        self.assertEqual(ops.verify_portable(Path(result["code"])), ops.verify_portable(self.source))

    def test_modified_or_unlisted_source_rejected(self):
        extra = self.source / "extra"
        extra.write_text("unexpected")
        with self.assertRaises(ops.OpsError):
            ops.verify_portable(self.source)
        extra.unlink()
        (self.source / "VERSION").write_text("altered")
        with self.assertRaises(ops.OpsError):
            ops.verify_portable(self.source)
        run = subprocess.run([self.source / "deploy.sh", "--dry-run"], capture_output=True)
        self.assertNotEqual(run.returncode, 0)

    def check(self, *args, mode="standalone", instance=None, env=None, passed=True, flag="--check=host"):
        result = subprocess.run(
            [self.source / "deploy.sh", flag, "--mode", mode, "--instance", instance or self.work / "new", *args],
            env={"PATH": os.environ["PATH"], "ECO_PYTHON": sys.executable,
                 "PYTHONPATH": str(ROOT / "tests/offline"), **(env or {})},
            stdin=subprocess.DEVNULL, cwd=self.work, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0 if passed else 1, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        report = json.loads(result.stdout)
        self.assertEqual(report["ok"], passed)
        self.assertEqual(report["mode"], mode)
        self.assertEqual(report["scope"], "full" if flag == "--check" else "host")
        return report["checks"]

    def test_check_busy_port_then_retry_without_writing_or_bootstrapping(self):
        env = self.work / "settings"
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            port = listener.getsockname()[1]
            env.write_text(f"ECO_PORT={port}\n")
            checks = self.check("--env-file", env, "--bootstrap", passed=False)
            self.assertIn(str(port), checks["ports"]["error"])
        checks = self.check("--env-file", env, "--bootstrap")
        self.assertEqual(checks["ports"]["detail"], {"ECO_PORT": f"127.0.0.1:{port}"})
        self.assertEqual(checks["package"]["detail"], {"commit": self.info["commit"],
                                                      "version": VERSION, "signed": False})
        self.assertNotIn("docker_capacity", checks)
        self.assertFalse((self.work / "new").exists())
        self.assertEqual(ops.verify_portable(self.source)[0], self.info["commit"])
        with socket.socket() as released:
            released.bind(("127.0.0.1", port))

    def test_check_directory_rejects_overlap_links_and_files(self):
        link = self.work / "alias"
        link.symlink_to(self.work)
        file = self.work / "marker"
        file.write_bytes(b"unchanged")
        for path in (self.work, self.source / "data", link, link / "target", file / "target"):
            with self.subTest(path=path):
                checks = self.check(instance=path, passed=False)
                self.assertFalse(checks["directory"]["ok"])
        self.assertEqual(file.read_bytes(), b"unchanged")
        self.assertFalse((self.work / "target").exists())

    def test_check_private_empty_directory_and_existing_data(self):
        target = self.work / "new"
        target.mkdir()
        target.chmod(0o755)
        self.assertIn("0700", self.check(passed=False)["directory"]["error"])
        target.chmod(0o700)
        args = ["--node-url", "wss://cloud.example.org/ws/v1/home-node"]
        checks = self.check(*args, mode="nas")
        self.assertEqual(checks["directory"]["detail"]["target"], "empty")
        self.assertEqual(list(target.iterdir()), [])
        marker = target / "instance.json"
        marker.write_bytes(b"do not parse or change")
        self.assertIn("为空", self.check(*args, mode="nas", passed=False)["directory"]["error"])
        self.assertEqual(marker.read_bytes(), b"do not parse or change")

    def test_check_nas_no_host_ports_or_token_disclosure(self):
        token = self.work / "node"
        token.write_text("synthetic_node_fixture_only")
        args = ["--node-url", "wss://cloud.example.org/ws/v1/home-node", "--node-token-file", token]
        for mask, passed in ((0o644, False), (0o600, True)):
            token.chmod(mask)
            checks = self.check(*args, mode="nas", env={"ECO_PORT": "8780"}, passed=passed)
            self.assertNotIn(token.read_text(), json.dumps(checks))
            if passed:
                self.assertEqual(checks["ports"]["detail"], {})
        self.check("--node-url", "ws://cloud.example.org/ws/v1/home-node", mode="nas", passed=False)

    def test_check_uses_wizard_validation_and_rejects_implicit_bind(self):
        config = self.work / "settings"
        config.write_text("ECO_DOMAIN_LAYOUT=single\nECO_DOMAIN=cloud.example.org\nTLS_EMAIL=ops@example.org\n"
                          "ECO_HTTPS_PORT=80\n")
        checks = self.check("--env-file", config, mode="cloud", passed=False)
        self.assertIn("不可重复", checks["configuration"]["error"])
        for value in ("0", "65536", "invalid", "８０"):
            config.write_text("ECO_PORT=" + value)
            self.assertIn("ECO_PORT", self.check("--env-file", config, passed=False)["configuration"]["error"])
        config.write_text("ECO_PORT=8780")
        checks = self.check("--env-file", config, env={"ECO_BIND": "0.0.0.0"}, passed=False)
        self.assertIn("ECO_BIND", checks["ports"]["error"])

    def test_check_cloud_bindings_never_listen(self):
        with patch.object(ops.socket, "socket") as sock, patch.dict(os.environ, {}, clear=True):
            bound = preflight.ports("cloud", {"ECO_HTTP_PORT": "8080", "ECO_HTTPS_PORT": "8443"})
        self.assertEqual(bound, {"ECO_PORT": "127.0.0.1:8780", "ECO_HTTP_PORT": "0.0.0.0:8080",
                                 "ECO_HTTPS_PORT": "0.0.0.0:8443"})
        opened = sock.return_value.__enter__.return_value
        self.assertEqual(opened.bind.call_count, 3)
        opened.listen.assert_not_called()
        opened.connect.assert_not_called()

    def test_check_version_disagreement_even_with_matching_checksums(self):
        (self.source / "VERSION").write_text("1.0.1")
        (self.source / "SHA256SUMS").write_bytes(ops.portable_sums(self.source))
        checks = self.check(passed=False)
        self.assertIn("VERSION", checks["package"]["error"])

    def test_check_missing_control_executable_permission(self):
        (self.source / "scripts/ecoctl").chmod(0o644)
        checks = self.check(passed=False)
        self.assertIn("ecoctl", checks["package"]["error"])

    def test_full_check_refuses_remote_docker_before_any_command(self):
        binary = self.work / "docker"
        binary.write_text("#!/bin/sh\ntouch docker-called\nexit 99\n")
        binary.chmod(0o700)
        checks = self.check("--bootstrap", flag="--check", passed=False, env={
            "PATH": f"{self.work}:{os.environ['PATH']}", "DOCKER_HOST": "tcp://remote.invalid:2376"})
        self.assertFalse(checks["docker_capacity"]["ok"])
        self.assertFalse((self.work / "docker-called").exists())
        self.assertFalse((self.work / "new").exists())

    def test_check_incompatible_options_stop_before_bootstrap(self):
        instance = self.work / "new"
        for extra in (["--dry-run"], ["--release", self.work], ["--public-key", self.work]):
            result = subprocess.run([self.source / "deploy.sh", "--bootstrap", "--check", "host", *extra,
                                     "--mode", "standalone", "--instance", instance],
                                    env={"PATH": os.environ["PATH"], "ECO_PYTHON": sys.executable},
                                    cwd=self.work, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 1)
            self.assertIn("--check", result.stderr)
            self.assertFalse(instance.exists())

    def test_check_context_takes_precedence_over_local_host(self):
        with patch.dict(os.environ, DOCKER_HOST="unix:///local", DOCKER_CONTEXT="fixture"), \
                patch.object(preflight.capacity, "docker", return_value="ssh://remote.invalid") as docker:
            with self.assertRaises(ops.OpsError):
                preflight.docker_space(self.work, "standalone")
        docker.assert_called_once_with("context", "inspect", "--format", "{{.Endpoints.docker.Host}}")

    def test_check_space_and_inodes_fail_closed_without_exposing_paths(self):
        capacity = preflight.capacity
        with patch.dict(os.environ, {"DOCKER_HOST": "unix:///local"}, clear=True), \
                patch.object(capacity, "docker", return_value="overlay2|/private-path"), \
                patch.object(capacity, "location") as location:
            for free, count in ((16 * capacity.MIB, 200000), (4096 * capacity.MIB, 32)):
                location.return_value = (1, free, count)
                with self.assertRaisesRegex(ops.OpsError, "inode"):
                    preflight.docker_space(self.work, "cloud")
            location.return_value = (1, 4096 * capacity.MIB, 200000)
            detail = preflight.docker_space(self.work, "cloud")
            self.assertNotIn("private-path", json.dumps(detail))
            self.assertEqual(len(detail["volumes"]), 1)
            self.assertGreater(detail["volumes"][0]["required_bytes"], 1024 * capacity.MIB)

    def test_full_check_compose_version_gate(self):
        for value in ("v2.23.9", "v2.2", "v2.24bad", "unavailable"):
            with self.subTest(value=value), patch.object(preflight.capacity, "docker", return_value=value):
                with self.assertRaisesRegex(ops.OpsError, "2.24"):
                    preflight.compose_version()
        for value in ("2.24.0", "v5.8.1"):
            with patch.object(preflight.capacity, "docker", return_value=value):
                self.assertEqual(preflight.compose_version(), value)

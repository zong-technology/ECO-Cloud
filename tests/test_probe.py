"""只在环回端口验证 Compose 的实际探针语法及运维健康门槛。"""
import io
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
try:
    import ops
finally:
    sys.path.pop(0)


class ProbeTests(unittest.TestCase):
    def test_status_line_boundaries_and_timeout(self):
        # 从受管模板直接读取命令。Compose 将 $$ 传成字面量 $。
        source = (ROOT / "deploy/app.yml").read_text()
        body = source.split("        - |\n", 1)[1].split("      interval:", 1)[0]
        command = "\n".join(row[10:] for row in body.splitlines()).replace("$$", "$")
        for response, expected in (
            (b"HTTP/1.1 200 OK\r\n", True),
            (b"HTTP/1.0 200 OK\r\n", True),
            (b"HTTP/1.1 503 Unavailable\r\n\r\nHTTP/1.1 200 OK\r\n", False),
            (b"HTTP/1.1 2000 bad\r\n", False),
            (b"HTTP/1.1 200 OK", False),
            (b"", False),
            (None, False),
        ):
            with self.subTest(response=response), socket.socket() as server:
                server.bind(("127.0.0.1", 0))
                server.listen()
                server.settimeout(5)
                port = server.getsockname()[1]
                received = []
                def respond():
                    with server.accept()[0] as peer:
                        peer.settimeout(5)
                        received.append(peer.makefile("rb").readline())
                        if response is not None:
                            peer.sendall(response)
                        else:
                            time.sleep(3.4)

                thread = threading.Thread(target=respond)
                thread.start()
                result = subprocess.run(
                    ["/bin/bash", "--noprofile", "--norc", "-ec", command.replace("/8780", f"/{port}")],
                    timeout=4.5, capture_output=True,
                )
                thread.join()
                self.assertEqual(received, [b"GET /api/v1/health HTTP/1.0\r\n"])
                self.assertEqual(result.returncode == 0, expected)

    def test_http_ok_alone_cannot_pass_a_docker_deployment(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "config.env").touch()
            service = ops.Instance(root, dict(code=folder, mode="standalone", data=folder,
                                              version="test", project="isolated", engine="docker"))
            for ready, status, version, expected in [
                (True, "ok", "test", True), (False, "ok", "test", False),
                (True, "error", "test", False), (True, "ok", "old", False),
            ]:
                response = io.BytesIO(json.dumps({"status": status, "version": version}).encode())
                with patch.object(ops, "urlopen", return_value=response), \
                        patch.object(service, "docker_api_ready", return_value=ready), \
                        patch.object(ops.time, "sleep"), \
                        patch.object(ops.time, "monotonic", side_effect=[0, 1, 9]):
                    if expected:
                        self.assertEqual(service.health(timeout=5)["version"], version)
                    else:
                        with self.assertRaises(ops.OpsError):
                            service.health(timeout=5)

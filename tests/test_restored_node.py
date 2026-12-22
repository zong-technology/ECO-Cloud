"""验证从独立快照恢复的 Home Node 通过 WSS 继续服务同一所有者。"""
import asyncio
from contextlib import asynccontextmanager
import hashlib
from pathlib import Path
import re
import sys

from scripts.backup_core import create_backup, restore_backup, verify_backup
from tests import test_node_link


class NodeRestore(test_node_link.NodeWireFixture):
    @asynccontextmanager
    async def running_node(self, root):
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "home_node",
            env=dict(self.env, ECO_DATA_DIR=str(root)),
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            await self.until(lambda s: s["online"])
            yield
        finally:
            if proc.returncode is None:
                proc.terminate()
            await asyncio.wait_for(proc.wait(), 8)
            await self.until(lambda s: not s["online"])

    async def test_restore_with_owner_memory_and_attachment(self):
        p = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "home_node", "--pair", env=self.env,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        output, _ = await asyncio.wait_for(p.communicate(), 10)
        self.assertEqual(p.returncode, 0)
        code = re.search(rb"[A-F0-9]{8}", output).group().decode()
        approved = await self.http.post("devices/pair/approve", json={"code": code})
        approved.raise_for_status()
        old = Path(self.env["ECO_DATA_DIR"])
        body = {"content": "isolated-wss-restore", "confirmed": True}
        attachment = b"home node synthetic data\n" * 8192
        digest = hashlib.sha256(attachment).hexdigest()
        async with self.running_node(old):
            initial = await self.status()
            memory = (await self.http.post("eco/memory", json=body,
                      headers={"Idempotency-Key": "node-restore-memory"})).raise_for_status().json()["item"]
            project = (await self.http.post("deskbox/projects", json={"name": "synthetic-recovery"})).raise_for_status()
            pid = project.json()["item"]["id"]
            file = (await self.http.post("deskbox/files", params={"project_id": pid, "name": "evidence.txt"},
                    content=attachment, headers={"Content-Type": "application/octet-stream"})).raise_for_status()
            fid = file.json()["item"]["id"]
        self.assertEqual((await self.http.get("eco/memory")).status_code, 503)
        backup = create_backup(old, self.root / "snapshots", version="1.0.0-rc.2", commit="isolated-test")
        manifest = verify_backup(backup)
        restored = self.root / "new-node"
        restore_backup(backup, restored)
        self.assertNotIn(Path(self.env["HOME_NODE_TOKEN_FILE"]).read_bytes().strip(),
                         (backup / "manifest.json").read_bytes())
        async with self.running_node(restored):
            self.assertEqual((await self.status())["node_id"], initial["node_id"])
            replay = (await self.http.post("eco/memory", json=body,
                      headers={"Idempotency-Key": "node-restore-memory"})).raise_for_status().json()["item"]
            self.assertEqual(replay["id"], memory["id"])
            self.assertEqual((await self.http.get("eco/memory")).json()["total"], 1)
            result = await self.http.get(f"deskbox/files/{fid}/download", params={"project_id": pid})
            result.raise_for_status()
            self.assertEqual(hashlib.sha256(result.content).hexdigest(), digest)
            self.assertEqual(result.headers["x-content-sha256"], digest)
            self.assertEqual((await self.status())["conflicts"], 0)
        print("PASS Home Node WSS: SQLite snapshot, same owner, memory replay, attachment",
              len(attachment), digest, "files", len(manifest["file_list"]))

"""Git 工作树内的隔离演练。真实旧实例、临时签名和合成资料，不连接 NAS。"""
import argparse
import json
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
from unittest.mock import patch

import httpx
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PrivateFormat,PublicFormat,NoEncryption

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import ops


def drill(base):
    key=Ed25519PrivateKey.generate()
    signer,verifier=base/"signer",base/"verifier"
    signer.write_bytes(key.private_bytes(Encoding.PEM,PrivateFormat.PKCS8,NoEncryption()))
    verifier.write_bytes(key.public_key().public_bytes(Encoding.PEM,PublicFormat.SubjectPublicKeyInfo))
    def command(script,*args):
        output=subprocess.check_output([sys.executable,str(ROOT/"scripts"/script),*map(str,args)],cwd=ROOT)
        return json.loads(output.decode().splitlines()[-1])
    release=Path(command("release.py","--sign-key",signer,"--output",base/"release")["path"])
    instance=base/"instance"
    def action(cmd,*args):
        return command("ops.py",cmd,"--instance",instance,*args)
    env=base/"config.env"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port=sock.getsockname()[1]
    env.write_text(f"ECO_BIND=127.0.0.1\nECO_PORT={port}\n")
    state=action("install","--engine","native","--version","1.0.0-rc.1","--env-file",env)
    client=httpx.Client(base_url=f"http://127.0.0.1:{port}/api/v1",trust_env=False,timeout=20)
    try:
        action("start")
        user=client.post("/auth",json={"username":"operator","password":(instance/"secrets/bootstrap").read_text().strip()})
        user.raise_for_status()
        client.headers["Authorization"]="Bearer "+user.json()["access_token"]
        made=client.post("/eco/tasks",json={"title":"isolated-upgrade"},headers={"Idempotency-Key":"upgrade-test"})
        made.raise_for_status()
        task=made.json()["item"]["id"]
        def verify(version):
            assert client.get("/health").json()["version"]==version
            assert client.get("/eco/tasks/"+task).json()["item"]["data"]["title"]=="isolated-upgrade"
        args=argparse.Namespace(instance=instance,command="upgrade",release=release,public_key=verifier,
                                channel="candidate",offline=True,store=None)
        original=ops.Instance.start
        def fail_candidate(self,**kwargs):
            if self.state["version"]!=state["version"]:
                raise RuntimeError("synthetic start failure")
            return original(self,**kwargs)
        with patch.object(ops.Instance,"start",fail_candidate):
            try:
                ops.switch(args)
            except RuntimeError as exc:
                assert str(exc)=="synthetic start failure"
            else:
                raise AssertionError("failed to inject failure")
        verify(state["version"])
        print("PASS 故障注入后恢复旧进程和合成任务",flush=True)
        receipt=action("upgrade","--release",release,"--public-key",verifier,"--channel","candidate")
        verify(receipt["version"])
        action("verify","--backup",receipt["backup"])
        print("PASS 旧版升级及升级前备份校验",flush=True)
        fixture=secrets.token_urlsafe(22)
        model={"adapter":"openai","model":"lab","id":"lab","provider":"lab","capabilities":["text"],
               "base_url":"https://example.org/v1","input_usd_per_million":1,"output_usd_per_million":1}
        client.put("/models/config",json={"profile":model,"api_key":fixture,"expected_revision":0,
                    "daily_micro_usd":0,"monthly_micro_usd":0}).raise_for_status()
        recovery=base/"key"
        recovery.write_bytes(Fernet.generate_key())
        package=base/"material"/"secret.bin"
        for name in ["backup-secrets","restore-secrets"]:
            action(name,"--key-file",recovery,"--package",package,*(["--to",base/"isolated"] if name=="restore-secrets" else []))
        assert fixture.encode() not in package.read_bytes()
        for rel in ["secrets/web/catalog.enc","secrets/model_key","secrets/bootstrap","config.env"]:
            assert (instance/rel).read_bytes()==(base/"isolated"/rel).read_bytes()
        print("PASS 加密配置及密钥异目录恢复",flush=True)
        new=action("migrate","--to",base/"moved")
        action("verify","--backup",new["backup"])
        import sqlite3
        with sqlite3.connect(base/"moved/control.sqlite3") as db:
            assert db.execute("SELECT count(*) FROM users").fetchone()[0]==1
        verify(receipt["version"])
        print("PASS 新目录迁移及源端回读",flush=True)
        previous=action("rollback")
        verify(state["version"])
        action("verify","--backup",previous["backup"])
        print("PASS 回滚后登录会话及历史任务回读",flush=True)
    finally:
        client.close()
        action("stop")


if __name__=="__main__":
    with tempfile.TemporaryDirectory(prefix="eco-upgrade-lab-") as folder:
        drill(Path(folder))

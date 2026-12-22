"""对独立签名归档执行离线 Docker 演练，仅在全新的环回临时实例上操作。"""
import argparse
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import tempfile
import time
from urllib.request import Request, urlopen

def exercise(archive,key,installer):
    env={k:v for k,v in os.environ.items() if k not in {"ECO_PYTHON","ECO_INSTANCE","ECO_RELEASE_DIR","PYTHONPATH"}}
    with tempfile.TemporaryDirectory(prefix="eco-rc2-test-",dir=str(Path.cwd())) as lab:
        folder=Path(lab)
        instance=folder/"server"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            port=sock.getsockname()[1]
        settings=folder/"ports.env"
        settings.write_text(f"ECO_BIND=127.0.0.1\nECO_PORT={port}\n")
        command=["sh",installer,archive,key,"--mode","standalone","--env-file",settings,
                 "--instance",instance,"--offline"]
        def deploy():
            subprocess.run(command,cwd=lab,env=env,check=True)
        def manage(*args):
            return json.loads(subprocess.check_output([instance/"ecoctl",*args],cwd=lab,env=env).splitlines()[-1])
        base=f"http://127.0.0.1:{port}"
        token=""
        def api(path,body=None,method=None):
            headers={"Content-Type":"application/json"}
            if token:
                headers["Authorization"]="Bearer "+token
            req=Request(base+"/api/v1"+path,data=json.dumps(body).encode() if body else None,
                        method=method,headers=headers)
            with urlopen(req,timeout=60) as response:
                return json.load(response)
        try:
            deploy()
            password=(instance/"secrets/bootstrap").read_text().strip()
            admin=api("/auth",{"username":"operator","password":password})
            token=admin["access_token"]
            assert admin["user"]["role"]=="admin"
            for path in ("/eco","/deskbox","/admin"):
                with urlopen(base+path) as response:
                    assert b'id="root"' in response.read()
            secret=secrets.token_urlsafe(30)
            config={"expected_revision":0,"daily_micro_usd":0,"monthly_micro_usd":0,"api_key":secret,
                    "profile":{"id":"lab","model":"fixture","provider":"lab","adapter":"openai",
                    "capabilities":["text"],"base_url":"https://example.org/v1",
                    "input_usd_per_million":1,"output_usd_per_million":1}}
            result=api("/models/config",config,"PUT")
            assert secret not in str(result)
            assert secret.encode() not in (instance/"secrets/web/catalog.enc").read_bytes()
            task=api("/eco/tasks",{"title":"isolated-release-smoke"})["item"]
            m=api("/system")
            print("PASS 首次管理员、三入口、模型配置、任务写入",flush=True)
            print("服务 RSS 字节",m["memory_rss_bytes"],"进程 CPU %",m["cpu_percent"],flush=True)
            state=(instance/"instance.json").read_bytes()
            project = json.loads(state)["project"]
            for _ in range(60):
                status = subprocess.check_output(
                    ["docker", "ps", "--filter", f"label=com.docker.compose.project={project}",
                     "--filter", "label=com.docker.compose.service=api", "--filter", "health=healthy",
                     "--format", "{{.ID}}"], env=env, text=True)
                if status.strip():
                    break
                time.sleep(2)
            else:
                raise AssertionError("Docker 健康探针未通过")
            print("PASS Docker 内部探针 healthy", flush=True)
            deploy()
            assert (instance/"instance.json").read_bytes()==state
            assert (instance/"secrets/bootstrap").read_text().strip()==password
            print("PASS 重复部署，未改写实例与密码",flush=True)
            backup=manage("backup")
            assert manage("verify","--backup",backup["backup"])["validation_result"]=="passed"
            assert api("/models/config")["revision"]==1
            assert api("/eco/tasks/"+task["id"])["item"]["id"]==task["id"]
            print("PASS 受管备份、重启、模型和任务持久化",flush=True)
            manage("uninstall","--confirm")
            assert (instance/"secrets/bootstrap").is_file()
            assert Path(json.loads(state)["data"]).is_dir()
            print("PASS 保留数据卸载",flush=True)
        finally:
            if (instance/"ecoctl").exists():
                manage("uninstall","--confirm")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive",type=Path)
    p.add_argument("key",type=Path)
    p.add_argument("--installer",type=Path,default=Path(__file__).resolve().parents[1]/"scripts/install-archive.sh")
    args=p.parse_args()
    exercise(args.archive.resolve(),args.key.resolve(),args.installer.resolve())

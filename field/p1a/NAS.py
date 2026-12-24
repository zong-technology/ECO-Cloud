#!/usr/bin/env python3
"""P1-A Auto 飞牛现场向导。仅操作本次新建的两个容器和专用测试目录。"""
import datetime as dt
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import socket
import sqlite3
import ssl
import subprocess
import sys
import tarfile
import time
import urllib.request
import zipfile

BASE=Path(__file__).resolve().parent
ZIP=BASE/"ECO-Cloud-P1A-Auto-full.zip"
ROOT=BASE/"isolated-22c46f4"
IMAGE="eco-cloud:1.0.0-rc.2-c2407ab8b322"
IDS={"sha256:0b8d086860a122c9b79a0198c2d824838362ea4452296c8e66f45e47cb096d02",
     "sha256:f56aaa36f22a07f9ba497bb77f29298ce3df13eec936ec9e67adfca6b5be6de1"}
ARCH="ECO-Cloud-Release-v1.0.0-rc.2"
def require(condition,message):
    if not condition:
        raise ValueError(message)

def sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1048576),b""):h.update(b)
    return h.hexdigest()

def run(*args,interactive=False,stdin=None):
    result=subprocess.run(args,stdin=stdin,stdout=None if interactive else subprocess.PIPE,
                          stderr=None if interactive else subprocess.PIPE,check=True)
    return "" if interactive else result.stdout.decode().strip()

def docker(*args,**opts):
    return run("docker",*args,**opts)

def event(action,**data):
    rec=dict(utc=dt.datetime.now(dt.timezone.utc).isoformat(),event=action,**data)
    with (ROOT/"NAS-report.jsonl").open("a",encoding="utf8") as out:
        print(json.dumps(rec,ensure_ascii=False),file=out)
    print(json.dumps(rec,ensure_ascii=False))

def image():
    try:return docker("image","inspect","-f","{{.Id}}",IMAGE)
    except subprocess.CalledProcessError:return ""

def verify():
    require(sha(ZIP)=="663913077f86f8c13f1516550998463a87150af7de79ab69737dfa94dff59584","原始完整包 SHA256 不符")
    import tempfile
    with tempfile.TemporaryDirectory() as t,zipfile.ZipFile(ZIP) as z:
        t=Path(t)
        for name in ("candidate-public.pem","SHA256SUMS","SHA256SUMS.sig"):
            (t/name).write_bytes(z.read(name))
        require(sha(t/"candidate-public.pem")=="c54f4d111c2609bd296e8b20ce8bf1c5ee026ed5ec48629538c2c0e0d28b9970","公钥不符")
        run("openssl","pkeyutl","-verify","-pubin","-inkey",str(t/"candidate-public.pem"),"-rawin",
            "-in",str(t/"SHA256SUMS"),"-sigfile",str(t/"SHA256SUMS.sig"))
        require(z.read("COMMIT").decode().strip()=="22c46f4638f542ca51f7e374ebaf460210ec54cc","检查点不符")
        for line in (t/"SHA256SUMS").read_text().splitlines():
            expected,name=line.split("  ",1)
            with z.open(name) as f:
                h=hashlib.sha256()
                for block in iter(lambda:f.read(1048576),b""):h.update(block)
            require(expected==h.hexdigest(),"发行内容校验失败")
    print("原始包、公钥、Ed25519 清单和文件完整性已核对。")

def bind(path,dst,write=False):
    return ["--mount","type=bind,src="+str(path)+",dst="+dst+("" if write else ",readonly")]

def create():
    started=time.monotonic()
    verify()
    require(not ROOT.exists() and not ROOT.is_symlink(),"目录已存在，拒绝覆盖")
    require(shutil.disk_usage(BASE).free>2*1024**3,"测试卷至少预留 2 GiB")
    require(image() in IDS|{""},"同名镜像摘要不同，未替换")
    ip=ipaddress.IPv4Address(input("仅输入本机隔离局域网 IPv4：").strip())
    require(any(ip in ipaddress.ip_network(n) for n in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16")),"只允许 RFC1918")
    for port in (28843,28844):
        with socket.socket() as s:s.bind((str(ip),port))
    require(input("请确保是专用测试网段，无端口转发，Docker 数据盘有 2 GiB 余量。输入 LAN 确认：")=="LAN","已取消")
    ROOT.mkdir(mode=0o700)
    os.chmod(ROOT,0o700)
    if not image():
        with zipfile.ZipFile(ZIP) as z,z.open(ARCH+".tar.gz") as packed,tarfile.open(fileobj=packed,mode="r|gz") as tar:
            for entry in tar:
                if entry.name==ARCH+"/offline/images.tar.gz" and entry.isfile():
                    with (ROOT/"image.tar.gz").open("xb") as f:shutil.copyfileobj(tar.extractfile(entry),f)
                    break
        with (ROOT/"image.tar.gz").open("rb") as f:docker("image","load",stdin=f)
    require(image() in IDS,"镜像 ID 不符")
    ident="p1a-"+secrets.token_hex(6)
    uid=os.getuid() or 1000
    gid=os.getgid() or 1000
    shutil.copyfile(BASE/"prepare.py",ROOT/"prepare.py")
    os.chmod(ROOT/"prepare.py",0o444)
    for name in ("api","node","tls","grant"):
        d=ROOT/name
        d.mkdir(mode=0o700)
        if os.getuid()==0:os.chown(d,uid,gid)
    user=str(uid)+":"+str(gid)
    lab=dict(name=ident,ip=str(ip),user=user)

    opts=["--user",user,"--read-only","--cap-drop=ALL","--security-opt=no-new-privileges","--pids-limit=80",
          "--tmpfs","/tmp:rw,noexec,nosuid,size=32m","--pull=never"]
    print("仅在 NAS 本机设置新的 fieldtest 测试密码，不要输入现有密码。")
    docker("run","--rm","-it","--network","none",*opts,"--memory=256m",*bind(ROOT/"api","/data",True),
           *bind(ROOT/"tls","/tls",True),*bind(ROOT/"grant","/grant",True),
           *bind(ROOT/"prepare.py","/app/prepare.py"),"--entrypoint","python",IMAGE,"/app/prepare.py",str(ip),interactive=True)
    shutil.copyfile(ROOT/"tls"/"field.cer",ROOT/"field.cer")
    (ROOT/"field.json").write_text(json.dumps(dict(ip=str(ip),cert=sha(ROOT/"field.cer"),lab=ident)))
    (ROOT/"lab.json").write_text(json.dumps(lab))
    docker("network","create","--label","p1a.field="+ident,ident)
    common=["run","-d","--init",*opts,"--label","p1a.field="+ident,"--network",ident,
            *bind(ROOT/"tls"/"ca.pem","/tls/ca.pem")]
    docker(*common,*bind(ROOT/"tls"/"api.pem","/tls/api.pem"),*bind(ROOT/"tls"/"api.key","/tls/api.key"),
           "--name",ident+"-api","--network-alias","api","--memory=384m","--cpus=1",
           "-p",str(ip)+":28843:8780",*bind(ROOT/"api","/data",True),"-e","ECO_STORAGE_MODE=remote",
           "--entrypoint","python",IMAGE,"-m","uvicorn","backend.main:app","--host","0.0.0.0","--port","8780",
           "--ssl-certfile","/tls/api.pem","--ssl-keyfile","/tls/api.key","--no-access-log","--ws-max-size","6291456")
    docker(*common,*bind(ROOT/"tls"/"node.pem","/tls/node.pem"),*bind(ROOT/"tls"/"node.key","/tls/node.key"),
           "--name",ident+"-node","--memory=256m","--cpus=1","-p",str(ip)+":28844:8843",
           *bind(ROOT/"node","/data",True),*bind(ROOT/"grant","/grant"),
           "-e","HOME_NODE_URL=wss://api:8780/ws/v1/home-node","-e","HOME_NODE_CA_FILE=/tls/ca.pem",
           "-e","HOME_NODE_TOKEN_FILE=/grant/node","-e","ECO_VAULT_DIRECT_URL=https://"+str(ip)+":28844",
           "-e","ECO_VAULT_CERT=/tls/node.pem","-e","ECO_VAULT_KEY=/tls/node.key",IMAGE,"node")
    event("created",seconds=round(time.monotonic()-started,2),kernel=platform.release(),arch=platform.machine(),
          docker=docker("version","--format","{{.Server.Version}}"))
    v=input("飞牛关于页面版本号（仅版本号，可留空）：").strip()
    if re.fullmatch(r"[0-9][.0-9-]{0,23}",v):event("fnOS_manual",version=v)
    return lab

def confirm(lab,role):
    name=lab["name"]+"-"+role
    label=docker("inspect","--type","container","-f",'{{index .Config.Labels "p1a.field"}}',name)
    require(label==lab["name"],"容器标签不符")
    return name

def show(lab):
    ip=lab["ip"]
    print("地址 https://"+ip+":28843  账号 fieldtest")
    for name in ("field.cer","field.json"):
        public=BASE/name
        if not public.exists():
            with public.open("xb") as out:out.write((ROOT/name).read_bytes())
            os.chmod(public,0o644)
        require(not public.is_symlink() and sha(public)==sha(ROOT/name),"公开文件已存在且不匹配")
    print("请只复制工具旁的 field.cer 和 field.json。证书 SHA256：",sha(ROOT/"field.cer"))
    for role in ["api","node"]:
        name=confirm(lab,role)
        event("container",role=role,status=docker("inspect","-f","{{.State.Status}}",name))
    ctx=ssl.create_default_context(cafile=str(ROOT/"tls"/"ca.pem"))
    op=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPSHandler(context=ctx))
    for n in range(16):
        try:
            with op.open("https://"+ip+":28843/api/v1/health",timeout=3) as r:
                require(json.load(r).get("status")=="ok","健康响应异常")
            event("https_health",observed="ok")
            break
        except OSError:
            if n==15:raise
            time.sleep(1)

def vault():
    folder=ROOT/"node"/"deskbox-vault"
    matches=list(folder.glob("*.sqlite3"))
    require(len(matches)==1 and not folder.is_symlink() and not matches[0].is_symlink(),"需唯一测试资料库，先完成备份")
    return matches[0]

def snapshot():
    db=sqlite3.connect(vault().as_uri()+"?mode=ro",uri=True)
    try:
        rows=db.execute("SELECT revision,size,sha,saved FROM versions ORDER BY id").fetchall()
        drafts=db.execute("SELECT count(*),coalesce(sum(offset),0) FROM drafts").fetchone()
        event("vault",versions=rows,drafts=drafts[0],acknowledged=drafts[1])
        control=ROOT/"api"/"control.sqlite3"
        with sqlite3.connect(control.as_uri()+"?mode=ro",uri=True) as cloud:
            jobs=cloud.execute("SELECT kind,state,files,transferred,failures,updated FROM backup_jobs ORDER BY updated DESC LIMIT 12").fetchall()
            event("receipts",jobs=jobs)
    finally:db.close()

def remove_fixture(lab):
    name=confirm(lab,"node")
    require(docker("inspect","-f","{{.State.Status}}",name)=="exited","须先停止隔离 node")
    dbfile=vault()
    require(not any(Path(str(dbfile)+ext).exists() for ext in ("-wal","-shm","-journal")),"存在未合并事务，停止")
    marker=hashlib.sha256(b"P1A-ONLY-NAS-22c46f4").hexdigest()
    backup=ROOT/"before-nas-delete.sqlite3"
    require(not backup.exists() and not backup.is_symlink(),"已有保护副本，拒绝重复")
    require(input("确认已停止所有计划且只删除合成 nas-only.txt 的 NAS 版本，输入 NAS-ONLY：")=="NAS-ONLY","已取消")
    db=sqlite3.connect(dbfile)
    try:
        rows=db.execute("SELECT upload,sha FROM versions WHERE label='B' AND path='nas-only.txt'").fetchall()
        require(len(rows)==1 and rows[0][1]==marker,"标记不匹配或存在多版本，未删除")
        with backup.open("xb") as out,dbfile.open("rb") as src:shutil.copyfileobj(src,out)
        require(sha(backup)==sha(dbfile),"保护副本校验失败")
        with db:
            db.execute("DELETE FROM blocks WHERE upload=?",(rows[0][0],))
            require(db.execute("DELETE FROM versions WHERE upload=? AND sha=?",(rows[0][0],marker)).rowcount==1,"变更冲突")
        event("nas_fixture_removed",marker=marker,before=sha(backup))
    finally:db.close()

def main():
    os.umask(0o077)
    require(sys.version_info>=(3,9) and platform.machine()=="x86_64","需 x86_64 / Python 3.9+")
    require("," not in str(BASE) and not ROOT.is_symlink(),"工作路径不安全")
    require(not os.getenv("DOCKER_HOST") and not os.getenv("DOCKER_CONTEXT"),"仅允许本机 Docker")
    os.environ["DOCKER_HOST"]="unix:///var/run/docker.sock"
    if "--verify-only" in sys.argv:
        verify()
        return
    require(sys.stdin.isatty(),"请在 NAS 交互终端执行")
    if ROOT.exists():
        lab=json.loads((ROOT/"lab.json").read_text())
        require(re.fullmatch("p1a-[a-f0-9]{12}",lab["name"]) and str(ipaddress.IPv4Address(lab["ip"]))==lab["ip"],"实例不匹配")
    else:
        lab=create()
        show(lab)
    while True:
        try:
            op=input("1 状态和证书  2 记录版本与断点  3 停节点  4 开节点  5 删除NAS合成标记  6 停两端  7 启两端  8 导出证据  0 退出向导：").strip()
            if op=="0":return
            if op=="1":show(lab)
            elif op=="2":snapshot()
            elif op=="5":remove_fixture(lab)
            elif op=="8":
                target=BASE/("NAS-report-"+str(int(time.time()))+".jsonl")
                with target.open("xb") as f:f.write((ROOT/"NAS-report.jsonl").read_bytes())
                os.chmod(target,0o644)
                print("脱敏证据文件",target.name)
            elif op in ("3","4","6","7"):
                act="stop" if op in ("3","6") else "start"
                for role in {"3":["node"],"4":["node"],"6":["node","api"],"7":["api","node"]}[op]:
                    docker(act,confirm(lab,role))
                    event(act,role=role)
        except (ValueError,OSError,sqlite3.Error,subprocess.CalledProcessError) as e:
            print("未完成：",str(e) if isinstance(e,ValueError) else type(e).__name__)
            event("attention",kind=type(e).__name__)

if __name__=="__main__":
    try:main()
    except Exception as e:
        print("停止，未清理或覆盖原有服务。",str(e) if isinstance(e,ValueError) else type(e).__name__)
        sys.exit(1)

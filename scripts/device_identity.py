"""离线生成 ESP 配对文件。不会连接网络、串口、刷写分区或设置 GPIO。"""
import argparse
import getpass
import json
import os
from pathlib import Path
import re
import ssl
import sys
from urllib.parse import urlsplit


def encode(profile,origin,ca,ntp,ssid,password,token):
    url=urlsplit(origin)
    if (profile not in ("s3","esp8266") or url.scheme!="https" or url.path not in ("","/") or
            url.username is not None or url.password is not None or url.query or url.fragment or url.port==0 or
            not re.fullmatch(r"[a-z0-9.-]{1,253}",url.hostname or "") or
            not re.fullmatch(r"[A-Za-z0-9.-]{1,253}",ntp)):
        raise ValueError("需正确的 HTTPS 域名或 IPv4 和时间源")
    if not 1<=len(ssid.encode())<=32 or len(password.encode())>64 or any(ord(c)<32 for c in ssid+password):
        raise ValueError("请核对无线网络参数")
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,256}",token):
        raise ValueError("请输入当前设备的独立令牌")
    pem=ca.strip()
    if not re.fullmatch(r"-----BEGIN CERTIFICATE-----[A-Za-z0-9+/=\s]+-----END CERTIFICATE-----",pem):
        raise ValueError("必须是单张可信根 CA 公共证书")
    if not ssl.create_default_context(cadata=pem).get_ca_certs():
        raise ValueError("需要 CA 证书")
    data=dict(host=url.hostname,port=url.port or 443,token=token,ntp=ntp,ssid=ssid)
    if profile=="s3":
        data.update(cmd="provision",ca_pem=pem+"\n",wifi_password=password)
    else:
        data.update(ca=pem+"\n",wifi=password)
    raw=(json.dumps(data,ensure_ascii=False,separators=(",",":"))+"\n").encode()
    if len(raw)>(8192 if profile=="s3" else 6144):
        raise ValueError("超过固件的配置帧大小")
    return raw


def save(path,data):
    parent=path.parent.resolve(strict=True)
    if (os.name!="posix" or parent.stat().st_mode&0o077 or parent.stat().st_uid!=os.getuid()
            or any((d/".git").exists() for d in (parent,*parent.parents))
            or parent.is_relative_to(Path(__file__).resolve().parents[1])):
        raise ValueError("请在发行目录和 Git 之外使用本人独占的 0700 私有目录")
    fd=os.open(parent/path.name,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("profile",choices=["s3","esp8266"])
    p.add_argument("origin")
    p.add_argument("ca",type=Path)
    p.add_argument("ntp")
    p.add_argument("output",type=Path)
    args=p.parse_args()
    if not sys.stdin.isatty() or os.name!="posix":
        p.error("请在 POSIX 私密交互终端执行")
    try:
        raw=encode(args.profile,args.origin,args.ca.read_text("ascii"),args.ntp,
                   input("SSID："),getpass.getpass("WiFi 密码："),getpass.getpass("设备令牌："))
        save(args.output,raw)
        print("已创建私密配置，未连接设备。请勿发到聊天、工单、日志或源码目录。")
    except (OSError,ValueError) as e:
        p.exit(1,"未导出，请核对配置及私有目录，禁止覆盖已有文件。"+type(e).__name__+"\n")

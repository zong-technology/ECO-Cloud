"""在无网络的一次性候选容器中运行。测试 CA 私钥仅存于内存。"""
import datetime as dt
from getpass import getpass
import ipaddress
import os
from pathlib import Path
import sys
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization as ser
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID,ExtendedKeyUsageOID
from backend.auth import create_user,provision,DeviceInput
from backend.common import Config,control,init_control

os.umask(0o077)
if not sys.stdin.isatty():raise SystemExit("必须使用本地交互终端")
secret=getpass("新建 fieldtest 专用测试密码，至少 12 个字符（不回显）：")
if len(secret)<12 or getpass("再次输入：")!=secret:raise SystemExit("两次不符或过短")
config=Config()
init_control(config)
uid=create_user(config,"fieldtest",secret,role="member")["id"]
del secret
with control(config,write=True) as db:
    token=provision(db,DeviceInput(kind="node",name="P1A field"),uid)["token"]
Path("/grant/node").write_text(token)
now=dt.datetime.now(dt.timezone.utc)
rootkey=rsa.generate_private_key(public_exponent=65537,key_size=2048)
def name(cn):return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,cn)])
issuer=name("DeskBox field "+os.urandom(6).hex())
def cert(cn,key):
    return (x509.CertificateBuilder().issuer_name(issuer).subject_name(cn).serial_number(x509.random_serial_number())
            .not_valid_before(now-dt.timedelta(minutes=5)).not_valid_after(now+dt.timedelta(days=7))
            .public_key(key.public_key()))
root=(cert(issuer,rootkey).add_extension(x509.BasicConstraints(ca=True,path_length=0),True)
      .add_extension(x509.KeyUsage(False,False,False,False,False,True,True,False,False),True)
      .add_extension(x509.SubjectKeyIdentifier.from_public_key(rootkey.public_key()),False)
      .sign(rootkey,hashes.SHA256()))
tls=Path("/tls")
(tls/"field.cer").write_bytes(root.public_bytes(ser.Encoding.DER))
(tls/"ca.pem").write_bytes(root.public_bytes(ser.Encoding.PEM))
for role in ("api","node"):
    key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    leaf=(cert(name(role),key).add_extension(x509.SubjectAlternativeName([
        x509.DNSName(role),x509.IPAddress(ipaddress.ip_address(sys.argv[1]))]),False)
        .add_extension(x509.BasicConstraints(ca=False,path_length=None),True)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(rootkey.public_key()),False)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),False)
        .sign(rootkey,hashes.SHA256()))
    (tls/(role+".pem")).write_bytes(leaf.public_bytes(ser.Encoding.PEM))
    (tls/(role+".key")).write_bytes(key.private_bytes(ser.Encoding.PEM,ser.PrivateFormat.PKCS8,ser.NoEncryption()))

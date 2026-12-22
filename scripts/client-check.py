"""跨端接入自检，只读工程数据，不发起付费请求，不打印凭据或业务字段。"""
import argparse
import getpass
from pathlib import Path
import sys

sys.dont_write_bytecode = True
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root / ("sdk" if (root/"sdk").is_dir() else "packages") / "sdk-python"))
from eco_cloud import APIError, Client


def check(origin,username,password):
    with Client(origin,timeout=30) as cloud:
        cloud.login(username,password)
        try:
            assert cloud.request("GET","/api/v1/health")["status"]=="ok"
            chunks=list(cloud.stream_chat("protocol-check"))
            if not chunks or chunks[-1]["type"]!="done" or chunks[-1]["mode"]!="test":
                raise RuntimeError("模型测试回执无效")
            print("PASS 登录及本机协议测试流")
            cloud.memories(limit=1)
            cloud.tasks()
            print("PASS ECO 记忆与生活任务读取")
            records=cloud.engineering_projects()["items"]
            if records:
                project=records[0]["id"]
                for kind in ("tasks","events","files"):
                    cloud.engineering_records(project,kind)
                print("PASS DeskBox 项目、任务、事件及资料索引读取")
            else:
                print("BLOCKED 工程列表为空，无法验证项目子资源")
        finally:
            cloud.logout()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("username")
    args=parser.parse_args()
    try:
        check(args.origin,args.username,getpass.getpass("服务器登录密码（隐藏输入）："))
    except APIError as e:
        parser.exit(1,f"FAIL {e.status} {e.code} request_id={e.request_id}\n")
    except Exception as e:
        parser.exit(1,"FAIL "+type(e).__name__+"，请检查服务器、证书、SDK 依赖与网络。\n")

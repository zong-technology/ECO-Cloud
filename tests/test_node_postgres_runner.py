"""手动入口：只启动本机临时 PostgreSQL 容器，用独占数据库执行同一套契约。"""
import os
import secrets
import subprocess
import sys
import time
from uuid import uuid4


def main():
    image = "postgres:16.11-bookworm"
    name = "eco-node-test-" + uuid4().hex[:12]
    env = dict(os.environ, POSTGRES_PASSWORD=secrets.token_urlsafe(32))
    docker = ["docker", "--host=unix:///var/run/docker.sock"]
    subprocess.run([*docker, "run", "--detach", "--rm", "--name", name, "-e", "POSTGRES_PASSWORD",
                    "-e", "POSTGRES_DB=eco_node_test", "-p", "127.0.0.1::5432", image], env=env,
                   check=True, stdout=subprocess.DEVNULL)
    try:
        port = subprocess.check_output([*docker, "port", name, "5432/tcp"], text=True).strip().split(":")[-1]
        env["ECO_TEST_PG_URL"] = f"postgresql://postgres:{env['POSTGRES_PASSWORD']}@127.0.0.1:{port}/eco_node_test"
        for _ in range(100):
            ready = subprocess.run([*docker, "exec", name, "pg_isready", "-h", "127.0.0.1", "-d", "eco_node_test"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if ready.returncode == 0:
                break
            time.sleep(0.2)
        else:
            raise RuntimeError("合成 PostgreSQL 实例启动超时")
        return subprocess.call([sys.executable, "-m", "unittest", "-v", "tests.test_node_store.PostgreSQLNodeTests"], env=env)
    finally:
        subprocess.run([*docker, "stop", "--time", "3", name], check=True, stdout=subprocess.DEVNULL)


if __name__ == "__main__":
    sys.exit(main())

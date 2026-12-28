import argparse
import getpass
import os
from pathlib import Path

from .auth import create_user
from .common import ApiError, Config, control, init_control


def main():
    parser = argparse.ArgumentParser(description="Aveia Cloud 本机管理员初始化")
    parser.add_argument("action", choices=["init-admin"])
    parser.add_argument("--username", required=True)
    args = parser.parse_args()
    config = Config()
    init_control(config)
    with control(config) as db:
        if db.execute(
            "SELECT 1 FROM users WHERE role='admin' AND enabled=1"
        ).fetchone():
            print("已有管理员，无需再次初始化")
            return
    key_file = os.getenv("ECO_BOOTSTRAP_PASSWORD_FILE")
    password = (
        Path(key_file).read_text().rstrip("\r\n")
        if key_file
        else getpass.getpass("管理员密码（至少 12 字符）: ")
    )
    try:
        create_user(config, args.username, password, "admin")
    except ApiError as exc:
        parser.exit(1, exc.message + "\n")
    print("已建立管理员")


if __name__ == "__main__":
    main()

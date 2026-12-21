"""受管容器入口。密钥从只读文件载入，永不回显。"""
import os
import sys
from pathlib import Path
from urllib.parse import quote


def main():
    if os.getenv("ECO_DB_PASSWORD_FILE"):
        password = Path(os.environ["ECO_DB_PASSWORD_FILE"]).read_text().strip()
        os.environ["DATABASE_URL"] = "postgresql://eco_node:" + quote(password, safe="") + "@database/eco_business"
    command = sys.argv[1:] or ["api"]
    if command == ["api"]:
        command = ["-m", "uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8780",
                   "--no-access-log", "--ws-max-size", "6291456", "--ws-max-queue", "16"]
    elif command == ["node"]:
        command = ["-m", "home_node"]
    elif command[:2] != ["-m", "backend.cli"]:
        raise SystemExit("不支持的容器入口")
    os.execv(sys.executable, [sys.executable, *command])


if __name__ == "__main__":
    main()

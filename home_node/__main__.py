import argparse
import asyncio
import os
from pathlib import Path

from .client import NodeClient, pair
from .store import Store


def main():
    parser = argparse.ArgumentParser(description="ECO Home Node · 经授权的出站家庭数据节点")
    parser.add_argument("--pair", action="store_true", help="首次注册，显示供本人批准的短期配对码")
    parser.add_argument("--once", action="store_true", help="运行一次会话，用于联调")
    args = parser.parse_args()
    url = os.environ.get("HOME_NODE_URL")
    directory = Path(os.environ.get("ECO_DATA_DIR", "./state"))
    path = os.environ.get("HOME_NODE_TOKEN_FILE")
    ca = os.environ.get("HOME_NODE_CA_FILE")
    if not url:
        parser.error("需要 HOME_NODE_URL")
    if path and Path(path).resolve().is_relative_to(directory.resolve()):
        parser.error("令牌文件须保存在业务数据及普通备份目录之外")
    if args.pair:
        if not path:
            parser.error("首次配对需要 HOME_NODE_TOKEN_FILE")
        result = asyncio.run(pair(url, path, os.getenv("HOME_NODE_NAME", "ECO Home Node"), ca))
        print(f"请登录网关批准配对码 {result['code']}，有效期 {result['expires_in']} 秒。", flush=True)
        return
    if path:
        token_path = Path(path)
        if os.name == "posix" and token_path.stat().st_mode & 0o077:
            parser.error("令牌文件需要 0600 权限")
        token = token_path.read_text().strip()
    else:
        token = os.getenv("HOME_NODE_TOKEN", "")
    if not token:
        parser.error("需要有效的节点专用令牌")
    store = Store(directory, os.getenv("DATABASE_URL") or None)
    node = NodeClient(store, url, token, directory, ca)
    try:
        if os.getenv("ECO_VAULT_DIRECT_URL") and not args.once:
            from .direct import serve
            asyncio.run(serve(node, os.environ["ECO_VAULT_CERT"], os.environ["ECO_VAULT_KEY"]))
        else:
            asyncio.run(node.session() if args.once else node.run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

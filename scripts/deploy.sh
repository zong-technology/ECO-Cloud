#!/bin/sh
set -eu

entry=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if [ -f "$entry/manifests/release.json" ]; then
    root="$entry/source/ECO-Cloud"
    export ECO_RELEASE_DIR="$entry"
else
    root=$(CDPATH= cd -- "$entry/.." && pwd)
fi

bootstrap=no
simulate=no
offline=no
for arg in "$@"; do
    case "$arg" in
        --bootstrap) bootstrap=yes ;;
        --dry-run|--check|--check=*|--help|-h) simulate=yes ;;
        --offline) offline=yes ;;
    esac
done
if [ "$bootstrap" = yes ] && [ "$simulate" = no ]; then
    if [ "$offline" = yes ]; then
        echo '--bootstrap 需要联网安装系统依赖。离线服务器请先准备好 Docker 和 Python。' >&2
        exit 2
    fi
    sh "$root/scripts/host-bootstrap.sh"
fi

if [ -n "${ECO_PYTHON:-}" ]; then
    runner=$ECO_PYTHON
elif [ "$bootstrap" = yes ] && [ -x /usr/bin/python3 ]; then
    runner=/usr/bin/python3
elif [ -x "$root/.venv/bin/python" ]; then
    runner="$root/.venv/bin/python"
else
    runner=python3
fi
if ! command -v "$runner" >/dev/null; then
    echo '请在 Ubuntu 或 Debian 新服务器上以 sudo 执行 deploy.sh --bootstrap。' >&2
    exit 1
fi
exec "$runner" -B "$root/scripts/provision.py" deploy "$@"

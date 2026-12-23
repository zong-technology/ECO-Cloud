#!/bin/sh
# 放在已验签的现场工具目录，在 Docker 宿主上执行。
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if [ "$#" -lt 3 ]; then
    echo '用法: sh preflight-install.sh 包.tar.gz 公钥.pem standalone|cloud|nas [--bootstrap] [--dry-run]' >&2
    exit 2
fi
archive=$1 key=$2 mode=$3
shift 3
value=no
for arg in "$@"; do
    if [ "$value" = yes ]; then
        case "$arg" in ""|-*) echo '缺少向导参数值' >&2; exit 2;; esac
        value=no
        continue
    fi
    case "$arg" in
        --username|--domain|--tls-email|--node-url) value=yes;;
        --bootstrap|--dry-run|--offline|--local-data) ;;
        *) echo '该入口仅支持标准向导参数。自定义路径请先单独运行 capacity.py。' >&2; exit 2;;
    esac
done
[ "$value" = no ] || { echo "缺少向导参数值" >&2; exit 2; }
command -v python3 >/dev/null || { echo '请先安装 Ubuntu 系统 Python 3。' >&2; exit 2; }
python3 -I -B "$here/capacity.py" --instance "${ECO_INSTANCE:-/opt/eco-cloud}" --mode "$mode" --archive "$archive"
exec sh "$here/install-archive.sh" "$archive" "$key" --mode "$mode" "$@"

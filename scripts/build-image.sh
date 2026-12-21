#!/bin/sh
set -eu

repo=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
print_usage() {
    printf '%s\n' '用法: scripts/build-image.sh [--dry-run] IMAGE' '需要 Linux AMD64 .NET SDK 8.0.428 / Runtime 8.0.34、Docker BuildKit 和已构建前端。'
}
if [ "$#" -eq 1 ] && [ "$1" = --help ]; then
    print_usage
    exit 0
fi
if [ "$#" -eq 2 ] && [ "$1" = --dry-run ]; then
    printf '本机发布 DeskBox.Reader 后以 reader 构建上下文生成镜像 %s\n' "$2"
    exit 0
fi
if [ "$#" -ne 1 ]; then
    print_usage >&2
    exit 2
fi
image=$1
dotnet_path=$(command -v "${ECO_DOTNET:-dotnet}") || { echo '缺少 .NET 8 SDK' >&2; exit 1; }
command -v docker >/dev/null || { echo '缺少 Docker' >&2; exit 1; }
[ "$(uname -sm)" = 'Linux x86_64' ] || { echo '此构建路径需要 Linux x86_64' >&2; exit 1; }
[ "$("$dotnet_path" --version)" = 8.0.428 ] || { echo '需要固定 .NET SDK 8.0.428' >&2; exit 1; }
[ -f "$repo/apps/dist/index.html" ] || { echo '请先构建 Web 客户端' >&2; exit 1; }
sdk=$(dirname "$(realpath "$dotnet_path")")
runtime=8.0.34
[ -d "$sdk/shared/Microsoft.NETCore.App/$runtime" ] && [ -d "$sdk/host/fxr/$runtime" ] ||
    { echo '缺少固定 .NET 运行时 8.0.34' >&2; exit 1; }

context=$(mktemp -d "${ECO_BUILD_TEMP_DIR:-${TMPDIR:-/tmp}}/eco-reader.XXXXXX")
trap 'rm -r "$context"' EXIT
dotnet_root="$context/usr/share/dotnet"
mkdir -p "$dotnet_root/host/fxr" "$dotnet_root/shared/Microsoft.NETCore.App"
cp "$sdk/dotnet" "$dotnet_root/"
cp -R "$sdk/host/fxr/$runtime" "$dotnet_root/host/fxr/"
cp -R "$sdk/shared/Microsoft.NETCore.App/$runtime" "$dotnet_root/shared/Microsoft.NETCore.App/"
"$dotnet_path" publish "$repo/local-agent/DeskBox.Reader.csproj" -c Release --no-self-contained -o "$context/out"
set -- --build-context "reader=$context"
if [ -n "${ECO_WHEELHOUSE:-}" ]; then
    set -- "$@" --build-context "wheels=$ECO_WHEELHOUSE" --build-arg ECO_PIP_OFFLINE=1
fi
docker build "$@" -t "$image" "$repo"

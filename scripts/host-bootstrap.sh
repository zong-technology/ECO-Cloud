#!/bin/sh
set -eu

problem() {
    echo "$1" >&2
    exit 1
}

[ "$(id -u)" -eq 0 ] || problem '--bootstrap 需要 sudo 或 root 权限。'
[ "$(uname -m)" = x86_64 ] || problem '当前发行镜像支持 Linux x86_64。'
. /etc/os-release
case "$ID:${VERSION_CODENAME:-}" in
    ubuntu:noble|debian:bookworm|debian:trixie) ;;
    *) problem '自动装依赖支持 Ubuntu 24.04、Debian 12/13。已有兼容 Docker 的机器可以省略 --bootstrap。' ;;
esac

export DEBIAN_FRONTEND=noninteractive
if ! /usr/bin/python3 -c 'import cryptography' 2>/dev/null; then
    apt-get update
    apt-get install -y --no-install-recommends python3 python3-cryptography
fi
if command -v docker >/dev/null; then
    docker compose version >/dev/null 2>&1 || problem '发现已有 Docker，但缺少 Compose v2。请按原安装渠道补装 Compose 插件后重试。'
    docker info >/dev/null 2>&1 || problem '发现已有 Docker，但服务不可用。请启动原有 Docker 后重试。'
    exit 0
fi

for pkg in docker.io docker-ce moby-engine podman-docker containerd runc; do
    if dpkg-query -W -f='${db:Status-Status}' "$pkg" 2>/dev/null | grep -qx installed; then
        problem "发现已有容器组件 $pkg。请先确保当前容器环境可用。"
    fi
done
if ! command -v curl >/dev/null || ! command -v gpg >/dev/null || [ ! -s /etc/ssl/certs/ca-certificates.crt ]; then
    apt-get update
    apt-get install -y --no-install-recommends ca-certificates curl gnupg
fi
temp=$(mktemp -d)
trap 'rm -rf "$temp"' EXIT
curl --fail --silent --show-error --location "https://download.docker.com/linux/$ID/gpg" -o "$temp/key.asc"
fingerprint=$(gpg --batch --homedir "$temp" --with-colons --show-keys "$temp/key.asc" | awk -F: '($1 == "fpr") && !seen {print $10; seen=1}')
[ "$fingerprint" = 9DC858229FC7DD38854AE2D88D81803C0EBFCD88 ] || problem 'Docker 官方签名密钥指纹不匹配。'
printf 'Types: deb\nURIs: https://download.docker.com/linux/%s\nSuites: %s\nComponents: stable\nArchitectures: amd64\nSigned-By: /etc/apt/keyrings/eco-docker.asc\n' \
    "$ID" "$VERSION_CODENAME" > "$temp/source"
install -d -m 0755 /etc/apt/keyrings
if [ -e /etc/apt/sources.list.d/eco-docker.sources ]; then
    cmp -s "$temp/source" /etc/apt/sources.list.d/eco-docker.sources ||
        problem '已有同名 Docker 软件源配置，内容与本系统不同。'
fi
install -m 0644 "$temp/key.asc" /etc/apt/keyrings/eco-docker.asc
install -m 0644 "$temp/source" /etc/apt/sources.list.d/eco-docker.sources
apt-get update
apt-get install -y --no-install-recommends docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
systemctl enable --now docker
docker info >/dev/null
docker compose version >/dev/null

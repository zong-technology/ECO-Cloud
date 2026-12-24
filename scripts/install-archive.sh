#!/bin/sh
# 从解包前就验签。启动器及公钥应通过可信途径取得。
set -eu
umask 077
die() { printf '%s\n' "$1" >&2; exit 1; }
for tool in openssl sha256sum tar mktemp; do
    command -v "$tool" >/dev/null || die "当前系统缺少 $tool，请先安装。"
done
[ "$#" -ge 2 ] || die "用法：sh install-archive.sh 发行包.tar.gz 公钥.pem [部署参数]"
file=$(realpath "$1")
key=$(realpath "$2")
shift 2
[ -f "$file" ] && [ -f "$key" ] || die '请核对发行包与公钥路径。'
name=$(basename "$file")
printf '%s\n' "$name" | grep -Eq '^ECO-Cloud-Release-v[0-9]+\.[0-9]+\.[0-9]+(-[a-z0-9.]+)?\.tar\.gz$' || die '请保留原始发行包文件名。'
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cp -- "$file" "$file.sha256" "$file.sha256.sig" "$work/"
file="$work/$name"
cp -- "$key" "$work/trust.pem"
key="$work/trust.pem"
openssl pkeyutl -verify -pubin -inkey "$key" -rawin -in "$file.sha256" -sigfile "$file.sha256.sig" ||
    die '校验单签名验证失败，请重新获取可信的发行材料。'
expected=$(cat "$file.sha256")
actual=$(sha256sum < "$file")
[ "$expected" = "${actual%% *}  $name" ] || die '发行包大小或内容可能损坏。'
for param in "$@"; do
    [ "$param" != "--dry-run" ] || { echo "签名与压缩包校验通过。正式执行时将在临时目录解包并部署。"; exit 0; }
done
tar --no-same-owner -xzf "$file" -C "$work"
"$work/${name%.tar.gz}/deploy.sh" --public-key "$key" "$@"

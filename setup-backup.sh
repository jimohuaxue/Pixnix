#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
umask 077
if [[ $(uname -sm) != 'Linux x86_64' ]]; then
  printf '此安装脚本仅用于 Linux x86_64，其他平台可直接使用 PATH 中的 rclone。\n' >&2
  exit 1
fi
mkdir -p .tools
stage=$(mktemp -d .tools/install.XXXXXXXX)
trap 'rm -f "$stage/rclone.zip" "$stage/rclone"; rmdir "$stage"' EXIT
release=rclone-v1.76.1-linux-amd64
sha=76e009a1d5d9325eeec3f9e0f6140c48f7b06a8cc66cec4d8ce8f1024ffa6c31
curl --fail --show-error --silent --location --retry 2 --connect-timeout 15 "https://downloads.rclone.org/v1.76.1/$release.zip" -o "$stage/rclone.zip"
printf '%s  %s\n' "$sha" "$stage/rclone.zip" | sha256sum --check
unzip -j "$stage/rclone.zip" "$release/rclone" -d "$stage"
chmod 700 "$stage/rclone"
"$stage/rclone" version
mv "$stage/rclone" .tools/rclone

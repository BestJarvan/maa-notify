#!/bin/bash
# 用 Sparkle 的 generate_appcast 为已打好的更新包生成 appcast.xml。
#
#   SPARKLE_BIN=/path/to/Sparkle/bin \
#   SPARKLE_KEY_FILE=/path/to/private-key \
#   ./scripts/make-appcast.sh 1.3.0
#
# SPARKLE_KEY_FILE 是 generate_keys 导出的私钥文件（base64 文本）。
# Sparkle 发行版：https://github.com/sparkle-project/Sparkle/releases
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd -P)"
VERSION="${1:-$(cat "$ROOT/VERSION")}"
SPARKLE_BIN="${SPARKLE_BIN:-}"
SPARKLE_KEY_FILE="${SPARKLE_KEY_FILE:-}"

if [ -z "$SPARKLE_BIN" ] || [ ! -x "$SPARKLE_BIN/generate_appcast" ]; then
  echo "请把 SPARKLE_BIN 指向 Sparkle 发行版的 bin 目录。" >&2
  exit 2
fi
if [ -z "$SPARKLE_KEY_FILE" ] || [ ! -f "$SPARKLE_KEY_FILE" ]; then
  echo "请用 SPARKLE_KEY_FILE 指向 EdDSA 私钥文件。" >&2
  exit 2
fi

ZIP="$ROOT/dist/MaaNotify-$VERSION-sparkle.zip"
if [ ! -f "$ZIP" ]; then
  echo "找不到 $ZIP，请先运行 ./menuapp/package.sh。" >&2
  exit 2
fi

WORK="$ROOT/dist/sparkle-$VERSION"
rm -rf "$WORK"
mkdir -p "$WORK"
cp "$ZIP" "$WORK/"

"$SPARKLE_BIN/generate_appcast" \
  --ed-key-file "$SPARKLE_KEY_FILE" \
  --download-url-prefix "https://github.com/BestJarvan/maa-notify/releases/download/v$VERSION/" \
  --maximum-deltas 0 \
  "$WORK"

cp "$WORK/appcast.xml" "$ROOT/dist/appcast.xml"
echo "已生成：$ROOT/dist/appcast.xml"

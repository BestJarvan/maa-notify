#!/bin/bash
# 不安装、不碰现有数据，验证 Sparkle 自动更新链路：
#   构建 1.2.0 / 1.2.1 两个测试 App
#   → 生成临时 EdDSA key
#   → 把 1.2.1 打包成本地 appcast
#   → 用 1.2.0 启动（独立 bundle id + 临时 App Support）
#   → 等待它自动下载、校验、替换成 1.2.1
#
# 用法：
#   ./scripts/test-sparkle-update.sh
#   KEEP=1 ./scripts/test-sparkle-update.sh   # 保留临时目录排查
#
# 注意：会启动一个测试 App；不会替换 ~/Applications/MaaNotify.app。
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd -P)"
KEEP="${KEEP:-0}"
TMP="$(mktemp -d /tmp/maa-sparkle-verify.XXXXXX)"
PORT="$(python3 - <<'PY'
import socket
s = socket.socket()
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])
s.close()
PY
)"
SERVER_PID=""
TEST_APP_PID=""

cleanup() {
  if [ -n "$TEST_APP_PID" ]; then
    pkill -P "$TEST_APP_PID" 2>/dev/null || true
    kill "$TEST_APP_PID" 2>/dev/null || true
  fi
  # 只杀临时目录里的测试 App / watcher，不碰已安装版本
  for pid in $(pgrep -f "$TMP/.*MaaNotify" 2>/dev/null || true); do
    pkill -P "$pid" 2>/dev/null || true
    kill "$pid" 2>/dev/null || true
  done
  if [ -n "$SERVER_PID" ]; then
    kill "$SERVER_PID" 2>/dev/null || true
    wait "$SERVER_PID" 2>/dev/null || true
  fi
  if [ -n "${TEST_BUNDLE:-}" ]; then
    defaults delete "$TEST_BUNDLE" 2>/dev/null || true
  fi
  if [ "$KEEP" = "1" ]; then
    echo "保留临时目录：$TMP"
  else
    rm -rf "$TMP"
  fi
}
trap cleanup EXIT

echo "临时目录：$TMP"
mkdir -p "$TMP/tmp" "$TMP/clang" "$TMP/swift-cache" \
  "$TMP/support/app" "$TMP/support/menuapp" "$TMP/feed" "$TMP/v1" "$TMP/v2"

# 1. 构建两个版本（使用本仓库当前代码）
echo "构建测试版本 1.2.0 / 1.2.1……"
TMPDIR="$TMP/tmp" CLANG_MODULE_CACHE_PATH="$TMP/clang" \
  MAA_NOTIFY_VERSION=1.2.0 ./menuapp/build.sh "$TMP/v1" >/dev/null
TMPDIR="$TMP/tmp" CLANG_MODULE_CACHE_PATH="$TMP/clang" \
  MAA_NOTIFY_VERSION=1.2.1 ./menuapp/build.sh "$TMP/v2" >/dev/null

# 2. 生成一次性测试 EdDSA key（不碰正式私钥）
cat > "$TMP/genkey.swift" <<'SWIFT'
import CryptoKit
import Foundation
let key = Curve25519.Signing.PrivateKey()
print(key.publicKey.rawRepresentation.base64EncodedString())
try! key.rawRepresentation.base64EncodedString().data(using: .utf8)!
    .write(to: URL(fileURLWithPath: CommandLine.arguments[1]), options: .atomic)
SWIFT
swiftc -module-cache-path "$TMP/swift-cache" -o "$TMP/genkey" "$TMP/genkey.swift"
PUBLIC_KEY="$("$TMP/genkey" "$TMP/private-key")"
echo "测试公钥：$PUBLIC_KEY"

# 3. 两个 App 都改成测试 bundle id / 本地 feed，并写入测试公钥
TEST_BUNDLE="com.jarvan.maa-notify.sparkle-test"
# 清掉上次测试的 Sparkle 检查时间，保证这次立即检查
defaults delete "$TEST_BUNDLE" 2>/dev/null || true
for app in "$TMP/v1/MaaNotify.app" "$TMP/v2/MaaNotify.app"; do
  plist="$app/Contents/Info.plist"
  /usr/libexec/PlistBuddy -c "Set :CFBundleIdentifier $TEST_BUNDLE" "$plist"
  /usr/libexec/PlistBuddy -c "Set :SUFeedURL http://127.0.0.1:$PORT/appcast.xml" "$plist"
  /usr/libexec/PlistBuddy -c "Set :SUPublicEDKey $PUBLIC_KEY" "$plist"
  /usr/libexec/PlistBuddy -c "Add :NSAppTransportSecurity dict" "$plist" 2>/dev/null || true
  /usr/libexec/PlistBuddy -c "Add :NSAppTransportSecurity:NSAllowsArbitraryLoads bool true" "$plist" 2>/dev/null \
    || /usr/libexec/PlistBuddy -c "Set :NSAppTransportSecurity:NSAllowsArbitraryLoads true" "$plist"
  # Sparkle 重启后环境变量会丢，用包内标记固定到临时 App Support
  printf '%s\n' "$TMP/support" > "$app/Contents/Resources/support-dir.txt"
  codesign --force --deep --sign - "$app" >/dev/null
done

# 4. 打包 1.2.1 并签名
ZIP="$TMP/feed/MaaNotify-1.2.1.zip"
ditto -c -k --sequesterRsrc --keepParent "$TMP/v2/MaaNotify.app" "$ZIP"
cat > "$TMP/sign.swift" <<'SWIFT'
import CryptoKit
import Foundation
let args = CommandLine.arguments
let seed = Data(base64Encoded: try String(contentsOfFile: args[1], encoding: .utf8)
    .trimmingCharacters(in: .whitespacesAndNewlines))!
let key = try Curve25519.Signing.PrivateKey(rawRepresentation: seed)
let payload = try Data(contentsOf: URL(fileURLWithPath: args[2]))
print(try key.signature(for: payload).base64EncodedString())
SWIFT
swiftc -module-cache-path "$TMP/swift-cache" -o "$TMP/sign" "$TMP/sign.swift"
SIG="$("$TMP/sign" "$TMP/private-key" "$ZIP")"
SIZE="$(stat -f%z "$ZIP")"
DATE="$(LC_ALL=C date -u '+%a, %d %b %Y %H:%M:%S +0000')"

cat > "$TMP/feed/appcast.xml" <<XML
<?xml version="1.0" standalone="yes"?>
<rss xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle" version="2.0">
  <channel>
    <title>MaaNotify Test</title>
    <item>
      <title>1.2.1</title>
      <pubDate>$DATE</pubDate>
      <sparkle:version>10201</sparkle:version>
      <sparkle:shortVersionString>1.2.1</sparkle:shortVersionString>
      <sparkle:minimumSystemVersion>13.0</sparkle:minimumSystemVersion>
      <enclosure url="http://127.0.0.1:$PORT/MaaNotify-1.2.1.zip"
        length="$SIZE" type="application/octet-stream"
        sparkle:edSignature="$SIG"/>
    </item>
  </channel>
</rss>
XML

# 5. 准备隔离的 App Support 和 MAA Data（避免碰真实状态）
cat > "$TMP/support/app/config.json" <<'JSON'
{
  "projects": [],
  "notify": {"provider": "feishu", "webhook": "", "notify_on_update": false},
  "runtime": {"dry_run": true},
  "policy": {"poll_seconds": 2}
}
JSON
cat > "$TMP/support/menuapp/settings.json" <<'JSON'
{"onboarding_completed": true}
JSON

SOURCE="$HOME/Library/Containers/com.hguandl.MeoAsstMac/Data"
if [ ! -r "$SOURCE/Library/Application Support/debug/gui.log" ]; then
  mkdir -p "$TMP/source/Library/Application Support/debug" \
    "$TMP/source/Library/Application Support/DailyTasks"
  printf '\n' > "$TMP/source/Library/Application Support/debug/gui.log"
  printf '\n' > "$TMP/source/Library/Application Support/debug/asst.log"
  cat > "$TMP/source/Library/Application Support/DailyTasks/Default.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><array/></plist>
PLIST
  SOURCE="$TMP/source"
fi

# 6. 起本地 feed，启动 1.2.0
cd "$TMP/feed"
python3 -m http.server "$PORT" --bind 127.0.0.1 > "$TMP/http.log" 2>&1 &
SERVER_PID=$!
cd "$ROOT"
open -n \
  --env MAA_NOTIFY_SUPPORT_DIR="$TMP/support" \
  --env MAA_NOTIFY_SOURCE_DIR="$SOURCE" \
  "$TMP/v1/MaaNotify.app"
sleep 2
TEST_APP_PID="$(pgrep -f "$TMP/v1/MaaNotify.app/Contents/MacOS/MaaNotify" | head -1 || true)"
echo "测试 App pid：${TEST_APP_PID:-未找到}"

# 7. 等自动更新替换成 1.2.1
echo "等待 Sparkle 自动更新（最多 90 秒）……"
VERSION=""
for _ in $(seq 1 45); do
  VERSION="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' \
    "$TMP/v1/MaaNotify.app/Contents/Info.plist" 2>/dev/null || true)"
  if [ "$VERSION" = "1.2.1" ]; then
    break
  fi
  sleep 2
done

echo "----------------------------------------"
echo "更新后版本：${VERSION:-未知}（期望 1.2.1）"
echo "HTTP 请求："
tail -5 "$TMP/http.log" || true
echo "----------------------------------------"

if [ "$VERSION" = "1.2.1" ]; then
  echo "✅ 自动更新验证通过：下载 → EdDSA 校验 → 替换 App → 重启"
  exit 0
fi

echo "❌ 没有完成自动更新，请加 KEEP=1 保留目录排查。"
echo "常见原因：本地防火墙拦截 127.0.0.1:${PORT}、测试 App 没启动成功、签名 key 不匹配。"
exit 1

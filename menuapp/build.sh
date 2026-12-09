#!/bin/bash
# 构建 MaaNotify.app（无需 Xcode 工程）
set -euo pipefail

SRC="$(cd "$(dirname "$0")" && pwd -P)"
OUT="${1:-$SRC/build}"
APP="$OUT/MaaNotify.app"
VERSION="${MAA_NOTIFY_VERSION:-$(cat "$SRC/../VERSION" 2>/dev/null || echo 1.0.0)}"

# Sparkle 用 CFBundleVersion 判断版本，必须单调递增。
# 1.2.0 -> 10200，1.10.3 -> 11003；可用 MAA_NOTIFY_BUILD 覆盖。
if [ -z "${MAA_NOTIFY_BUILD:-}" ]; then
  IFS=. read -r v_major v_minor v_patch <<< "$VERSION"
  v_major="${v_major%%[!0-9]*}"
  v_minor="${v_minor%%[!0-9]*}"
  v_patch="${v_patch%%[!0-9]*}"
  BUILD_NUMBER=$((10#${v_major:-1} * 10000 + 10#${v_minor:-0} * 100 + 10#${v_patch:-0}))
else
  BUILD_NUMBER="$MAA_NOTIFY_BUILD"
fi

SPARKLE="$SRC/vendor/Sparkle.framework"
if [ ! -d "$SPARKLE" ]; then
  echo "缺少 $SPARKLE；自动更新需要 Sparkle.framework。" >&2
  exit 1
fi

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources" "$APP/Contents/Frameworks"

echo "编译 Swift…"
swiftc -O -swift-version 5 -framework Cocoa -framework SwiftUI \
  -F "$SRC/vendor" -framework Sparkle \
  -Xlinker -rpath -Xlinker @executable_path/../Frameworks \
  -o "$APP/Contents/MacOS/MaaNotify" \
  "$SRC/MaaNotifyMenu.swift" "$SRC/SettingsView.swift" "$SRC/MenuPanelView.swift"

swiftc -O -swift-version 5 -framework AppKit \
  -o "$APP/Contents/MacOS/PlayCoverLauncher" \
  "$SRC/PlayCoverLauncher.swift"

# 把 Python 运行时放进 App 包，Sparkle 更新 App 时一并更新。
cp "$SRC/../maa_notify.py" "$APP/Contents/Resources/maa_notify.py"
chmod +x "$APP/Contents/Resources/maa_notify.py"
cp "$SRC/AppIcon.icns" "$APP/Contents/Resources/AppIcon.icns"

# Sparkle 是版本化 framework，必须用 ditto 保留符号链接。
ditto "$SPARKLE" "$APP/Contents/Frameworks/Sparkle.framework"

cp "$SRC/Info.plist" "$APP/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $VERSION" "$APP/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Set :CFBundleVersion $BUILD_NUMBER" "$APP/Contents/Info.plist"
/usr/bin/plutil -lint "$APP/Contents/Info.plist" >/dev/null

echo "签名（ad-hoc）…"
codesign --force --deep --sign - "$APP" >/dev/null

echo "构建完成：${APP}（版本 ${VERSION}，build ${BUILD_NUMBER}）"

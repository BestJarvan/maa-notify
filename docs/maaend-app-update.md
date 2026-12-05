# MaaEnd 应用更新：为什么需要本工具代劳

## 背景

MaaEnd（MXU）在 macOS 上的更新流程是"下载完就不管了"：

1. 检查更新，下载 `MaaEnd-macos-aarch64-vX.Y.Z.dmg` 到
   `~/Library/Application Support/MXU/cache/`；
2. 提示用户"退出应用，安装完整的新版本"；
3. 之后没有任何自动化动作——需要手动挂载 DMG、把 `MaaEnd.app` 拖进 `/Applications`。

原因写在 MXU 自己的文案里：

> In-place updates inside a macOS app bundle are unavailable. Quit the app and install the complete new version; manually replaced files require re-signing. The downloaded update is kept.

macOS 的 `.app` 是代码签名包（本机这份 MaaEnd 还是 ad-hoc 签名），往里覆盖文件会破坏签名。
MAA 用 Sparkle 的 `Autoupdate` 辅助进程做原子替换，所以能"自动更新"；MaaEnd 自研更新器只实现了
Windows 的原地/增量更新，macOS 上就停在"下载完成"这一步。

## 本工具做的补充

`maa_notify.py` 新增 `maaend-update` 命令，并在 `MaaEndWatcher` 主循环里按需调用：

```text
扫缓存目录里 MaaEnd-macos-*.dmg
  → 取文件名里的版本号，与 /Applications/MaaEnd.app 的 CFBundleShortVersionString 比较
  → 有更新：hdiutil 只读挂载
  → osascript quit（15 秒不退则 pkill -x MaaEnd）
  → 旧包改名 MaaEnd.app.bak
  → ditto 复制新包
  → 去 quarantine
  → 重新打开
  → 失败自动把 .bak 改回来
```

不碰游戏进程，也不需要 sudo（`/Applications/MaaEnd.app` 属于当前用户）。

## 配置

```json
"maaend": {
  "auto_install_update": false,
  "update_relaunch": true,
  "update_cache_dir": "~/Library/Application Support/MXU/cache",
  "update_check_seconds": 600
}
```

- `auto_install_update`：是否在监控循环里自动安装。默认 `false`，需要显式打开；
- `update_relaunch`：装完是否重新启动 MaaEnd，默认 `true`；
- `update_cache_dir`：MXU 的下载缓存目录，换成别的路径也支持；
- `update_check_seconds`：两次检查的最小间隔，默认 600 秒（不会频繁挂载/退出）。

自动安装只在**没有正在跟踪的运行**时触发（`self.active is None`），避免打断任务。
但它不检测"MaaEnd 里手动点的、MaaNotify 没跟到的任务"——所以建议把检查放在任务空档，
或者干脆只在手动执行 `maaend-update` 时装。

## 命令行

```bash
# 只检查
python3 maa_notify.py maaend-update --check

# 有就装（装完自动重启）
python3 maa_notify.py maaend-update

# 装完不重启 / JSON 输出
python3 maa_notify.py maaend-update --no-relaunch
python3 maa_notify.py maaend-update --check --json
```

`--dry-run` 会走完检查流程但不挂载、不替换。

## 验证

```bash
# 已安装版本 / 缓存里的 DMG / 是否有待装版本
python3 maa_notify.py maaend-update --check --json
```

实测（2026-12-05）：缓存里有 `MaaEnd-macos-aarch64-v3.4.0.dmg`、已装 `v3.4.0` 时显示"没有待安装"；
把目标换成一个假的 3.0.0 包后，能正确挑出 3.4.0、挂载、备份并覆盖，安装后版本变为 3.4.0。

## 注意

- 安装期间会退出 MaaEnd；如果你正在 MaaEnd 里跑任务，请手动等它结束再装。
- 旧版留在 `/Applications/MaaEnd.app.bak`，确认新版正常后可以删。
- 缓存里的 DMG 不会自动清理，每个约 295MB，可以手动删。
- 本功能只处理"MXU 已经下载好的包"；不会主动联网查 GitHub 新版本（那一步 MXU 自己会做）。

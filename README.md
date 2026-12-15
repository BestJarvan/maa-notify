<div align="center">

<img src="docs/images/readme-hero.webp" alt="MaaNotify 菜单栏界面预览" width="100%">

<img src="docs/images/maa-notify-icon.png" width="88" alt="MaaNotify 图标">

# MaaNotify

**人不在电脑前，也能知道 MAA 任务跑得怎么样。**<br>
到点拉起 MAA、结束后退出、逐任务判断结果，并推送到手机。

<p>
  <img alt="macOS" src="https://img.shields.io/badge/macOS-13%2B-111111?logo=apple&logoColor=white">
  <img alt="版本" src="https://img.shields.io/badge/版本-1.2.4-2ea44f">
  <img alt="License" src="https://img.shields.io/badge/License-MIT-blue">
  <a href="https://github.com/BestJarvan/maa-notify/releases/latest"><img alt="Release" src="https://img.shields.io/github/v/release/BestJarvan/maa-notify?label=release"></a>
  <a href="https://github.com/BestJarvan/maa-notify/actions/workflows/pr-review.yml"><img alt="PR 审核" src="https://github.com/BestJarvan/maa-notify/actions/workflows/pr-review.yml/badge.svg?branch=main"></a>
</p>

<p>
  <a href="#快速开始">快速开始</a> ·
  <a href="#功能">功能</a> ·
  <a href="#消息机器人">消息机器人</a> ·
  <a href="#常见问题">常见问题</a> ·
  <a href="#开发与维护">开发与维护</a>
</p>

</div>

---

> **只读 MAA 日志，不需要给 Python 开“完全磁盘访问权限”。**<br>
> 只有你主动开启“自动启停 MAA”或“更新后自动重启”时，MaaNotify 才会操作 MAA。

## 为什么需要 MaaNotify

MAA 可以自己按计划跑，但人不在电脑前时，经常遇到这些问题：

- 到点了，MAA 没有启动；
- 任务跑完了，不知道结果；
- 某个任务失败了，还要远程连回 Mac 看日志；
- 跑完后 MAA 一直挂着，还要手动退出。

MaaNotify 补的是这一段：

- 按设定时间由 App 拉起 MAA（可选）；
- 任务结束后自动退出 MAA（可选）；
- 读取 MAA 日志，逐任务判断成功、失败、重试恢复；
- 把失败任务和失败原因整理出来；
- 通过飞书、钉钉、企业微信等机器人推送到手机。

适合这些场景：

- 外出、上班时，MAA 在 Mac 上按计划执行；
- 想第一时间知道有没有任务失败；
- 不想为了看结果专门开远程桌面回电脑；
- Mac 长期挂机、MAA 一直开着：自动退出 + 下次任务前启动，会让 MAA 重新走启动时的更新检查，避免长期不重启一直不触发自动更新。

> MaaNotify 不是云控，不会绕过 MAA 的本地计划。它做的是本地定时拉起、监控和通知。<br>
> Mac 在任务时间需要保持唤醒；睡眠唤醒尚未实现。

## 功能

| 能力 | 说明 |
|---|---|
| 逐任务结果 | 成功、失败、重试后恢复、未执行、超时、取消 |
| 失败原因 | 尽量从 `asst.log` 中提取，例如关卡识别失败 |
| 菜单栏常驻 | 当前状态、上次结果、监控定时 |
| 终末地 | 监控 MaaEnd（MXU）运行，可与 MAA 单开或同时监控 |
| 消息机器人 | 飞书 / Lark、通用 Webhook、Bark、钉钉、企业微信 |
| 更新提醒 | MAA 版本变化、发现新资源版本时各推送一次 |
| 更新后重启 MAA | 检测到 MAA 新版本后，在空闲时自动重启 MAA（不提供手动按钮） |
| 自动更新 | 内置 Sparkle：每天检查、自动下载并安装 MaaNotify 新版本，也可手动检查 |
| MaaEnd 自动更新 | 发现 MXU 已下载的新版 DMG 时，空闲自动整包替换（可关闭） |
| 消息可选 | 不填机器人也能监控，只是不发送通知 |
| 自动启停 MAA | 任务前启动、结束后退出，可设置提前量和退出延迟 |
| 屏幕唤醒 | 到点前唤醒显示器、运行期间保持唤醒，避免显示器睡眠/黑屏导致任务失败 |
| 登录自启 | 开机登录桌面后自动运行 MaaNotify |
| 目录可修改 | 默认 MAA Data 目录，可手动改路径或重新选择 |
| 本地优先 | Webhook 和配置只保存在本机，不上传 |

## 快速开始

### 方式一：DMG（推荐）

1. 打开 [Releases](https://github.com/BestJarvan/maa-notify/releases/latest)，下载 `MaaNotify-1.2.4.dmg`
2. 双击挂载 DMG
3. 双击 `安装.command`
4. 按提示完成安装，菜单栏会出现 MaaNotify 图标

> 当前没有 Apple 开发者签名和公证。从浏览器下载后，macOS 可能提示“无法验证开发者”，右键“打开”或在“系统设置 → 隐私与安全性”里允许一次即可。

### 方式二：ZIP

下载 `MaaNotify-1.2.4.zip`，解压后运行：

```bash
cd MaaNotify-1.2.4
./install_menuapp.sh
```

### 首次配置

第一次打开会要求选择 MAA 的 Data 目录，默认位置是：

```text
~/Library/Containers/com.hguandl.MeoAsstMac/Data
```

确认目录后：

1. 打开设置窗口；
2. 需要推送时填写消息机器人 Webhook；
3. 不需要推送可以留空，直接关闭；
4. 在“定时与自动启停”里确认监控时间；
5. 点“保存并应用”。

Webhook 默认固定显示 10 个圆点，点小眼睛或字段本身可以查看/编辑完整内容。

## 消息机器人

| 类型 | 说明 |
|---|---|
| 飞书 / Lark | 交互卡片，支持签名和关键词 |
| 通用 Webhook | POST JSON，包含 `title`、`content`、`status`、`slot`、`report`；更新提醒带 `status=update`、`kind`、`version`、`update` |
| Bark | 使用 Bark `/push` 接口 |
| 钉钉 | Markdown 消息，支持加签 |
| 企业微信 | Markdown 消息 |

机器人是**可选**的：

- 不填：正常监控、菜单状态、历史记录都可用；
- 填了：在任务结束、漏跑、MAA 版本变化或发现新资源版本时发送通知；
- 同一个 MAA 版本或资源版本只推送一次；
- 不需要推送时，留空即可。

更新提醒的识别方式：

- **资源更新**：`gui.log` 出现 `发现新资源版本：...`；
- **MAA 版本更新**：`asst.log` 的 `Version v6.x.x` 发生变化。

如果不想收更新提醒，在 `config.json` 的 `notify` 中设置：

```json
"notify_on_update": false
```

### 更新后重启 MAA

MAA 用 Sparkle 下载更新，**新版本要等 MAA 重启后才会生效**。MaaNotify 检测到
`gui.log` 里的「发现新版本」后，可以自动在空闲时重启 MAA：

```json
"policy": {
  "auto_restart_maa_on_update": true,
  "auto_restart_delay_seconds": 120
}
```

- `auto_restart_maa_on_update`：默认 `false`，不会悄悄操作 MAA；设置窗口的
  「自动启停」里也有开关；
- `auto_restart_delay_seconds`：检测到更新后先等多久再重启，默认 120 秒，
  给 Sparkle 留出下载时间；
- 自动重启**只会在没有任务运行时执行**，有运行就等它结束；
- 如果已开启「运行结束后自动退出」，不再额外自动重启：那次退出 + 下次启动就会应用更新；
- 它看不到“在 MAA 里手动点的、MaaNotify 没跟到”的任务，这类情况请手动重启；
- 如果 MAA 已经退出，不会为了更新专门启动它，下次启动时 Sparkle 会自行安装；
- 重启结果写入 `state.json` 的 `last_maa_restart`，可在日志里看到。

MaaNotify 不提供手动「重启 MAA」按钮；需要手动重启时，直接退出并重新打开 MAA 即可。

> 更新提醒卡片里会写明「需要重启 MAA」，并提示当前是否已开启自动重启。

## 自动更新

MaaNotify 内置 [Sparkle](https://sparkle-project.org/)（和 MAA 用的同一套更新框架），
默认每天检查一次新版本，发现后自动下载、安装并重启，不需要手动下载 DMG。

- 左键菜单栏图标 → 面板「设置…」下方的「检查更新…」；
- 右键菜单栏图标 →「检查更新…」；
- 设置窗口右上角「检查更新」按钮，或 通用设置 →「软件更新」；
- 更新只替换 `MaaNotify.app`，配置、书签、`state.json`、历史记录都在
  App Support 里，不会丢失；
- App 包内的 `maa_notify.py` 会在下次启动时自动同步到 App Support，
  Python 运行时也一起更新；
- 更新包用 EdDSA 签名校验，签名不匹配会被拒绝。

> **首次升级注意**：1.2.0 及更早版本没有内置更新器，需要手动安装一次带 Sparkle 的
> 版本（1.2.1+）。之后就能自动更新。
>
> 自动更新依赖 GitHub Release 里的 `appcast.xml` 资产，访问地址是
> `https://github.com/BestJarvan/maa-notify/releases/latest/download/appcast.xml`。

### 本地验证自动更新（不安装）

不想覆盖正在用的 MaaNotify，也可以验证整条 Sparkle 链路：

```bash
./scripts/test-sparkle-update.sh
```

脚本会：

1. 用当前代码构建 1.2.0 和 1.2.1 两个测试 App；
2. 生成一次性的测试 EdDSA key（不碰正式私钥）；
3. 给 1.2.1 生成本地 appcast，并在 127.0.0.1 起临时 HTTP 服务；
4. 用 1.2.0 启动（独立 bundle id、临时 App Support），等待它自动升级到 1.2.1；
5. 用完清理临时目录，**不会替换 `~/Applications/MaaNotify.app`**。

成功时输出：

```text
更新后版本：1.2.1（期望 1.2.1）
✅ 自动更新验证通过：下载 → EdDSA 校验 → 替换 App → 重启
```

排查时用 `KEEP=1 ./scripts/test-sparkle-update.sh` 保留临时目录。需要
`swiftc`（Xcode Command Line Tools）和 `python3`；本地 feed 不依赖外网。

### 维护者：更新签名

自动更新只需要一个 EdDSA 密钥对。**公钥已经写进 `menuapp/Info.plist`，
不要重新生成**；只需要把对应的私钥保存为 GitHub Secret：

- 名称：`SPARKLE_ED_PRIVATE_KEY`
- 值：私钥文件内容（base64 字符串，一次生成、长期复用）
- 位置：GitHub 仓库 → Settings → Secrets and variables → Actions

发布时 CI 会下载 Sparkle 2.10.1 工具，为 `MaaNotify-<版本>-sparkle.zip`
生成签名和 `appcast.xml`。

只有在密钥泄露或轮换时才运行：

```bash
swift scripts/generate-sparkle-key.swift
```

轮换需要按 Sparkle 的 key rotation 规则保留旧 key 做过渡，否则老用户会收不到更新。

本地生成 appcast（需要 Sparkle 发行版的 `bin/`）：

```bash
SPARKLE_BIN=/path/to/Sparkle/bin \
SPARKLE_KEY_FILE=/path/to/private-key \
./scripts/make-appcast.sh 1.2.4
```

如果仓库没有配置 `SPARKLE_ED_PRIVATE_KEY`，发布仍会继续，但不会上传
`appcast.xml` 和 Sparkle 更新包，这一版只能手动下载——CI 会打 warning。

## 终末地（MaaEnd）

除了 MAA，也可以监控终末地助手 **MaaEnd**（MaaFramework + MXU，v3.4.0 实测）。它和 MAA 可以单开，也可以同时监控。

`config.json`：

```json
{
  "projects": ["maa", "maaend"],
  "maaend": {
    "app_path": "/Applications/MaaEnd.app",
    "instance": "全套日常",
    "start_mode": "launch",
    "schedule_times": ["07:05"]
  }
}
```

- `projects`：要监控的项目，`["maa"]`、`["maaend"]` 或两个都放；
- `instance`：MXU 里的实例名（设置里能看到，例如“全套日常”）；
- `start_mode`：
  - `launch`（默认）：到点前 `auto_start_lead_minutes` 分钟（默认 5）拉起 MaaEnd，但**不直接开始任务**；真正执行仍由 MaaEnd 的应用内定时在整点触发——和 MAA 的行为一致；
  - `direct`：到点后 `direct_trigger_delay_seconds`（默认 65 秒）仍没有检测到应用内定时触发时，强制退出并用 `--autostart -i <实例> -q` 重开 MaaEnd，直接执行任务。**每个定时只触发一次**，状态会写入 `state-maaend.json`，watcher 重启不会重复拉起；已处理过的定时、正在运行时会跳过；锁屏不会跳过，因为 `--autostart` 不依赖 MaaEnd 的界面定时器。适合定时同步不可靠的场景；
  - `monitor`：完全不拉起，适合 MaaEnd 常驻/开机自启的场景。
- `schedule_times`：MaaNotify 的定时（漏跑提醒、屏幕唤醒、提前量都以它为准）。
  修改定时后，如果新加的时间今天已经过去，watcher 会直接把它标成已忽略，
  不会补发“未检测到运行”；第二天按新时间正常跑。

> 手动在 MaaEnd 里开始的运行默认不推送；把 `policy.notify_manual_runs` 设为 `true` 后，任意实例的手动运行也会生成报告（`MXU_KILLPROC` 这类内部任务不会出现在报告里）。
>
> `launch` 模式必须把定时同步到 MaaEnd，否则应用被提前打开后不会自己开始任务。设置里点“同步到 MaaEnd…”会自动退出 MaaEnd、写入实例的“定时执行”策略、再重新打开；也可以命令行：
>
> ```bash
> python3 maa_notify.py --config config.json sync-maaend-schedule \
>   --times "07:05,19:05" --instance "全套日常" --restart
> ```
>
> 同步会覆盖名为 `MaaNotify` 的那条策略，保留其他策略。

日志只读自：

```text
~/Library/Application Support/MXU/debug/
```

这个目录不是沙盒容器，Python 不需要“完全磁盘访问权限”。

终末地同样有屏幕唤醒/防睡眠：到点前自动亮屏，运行期间保持唤醒；锁屏但不睡眠时也能正常工作。新增的 `wake` / `doctor` 命令对两个项目都生效。

> **临时兜底**：MaaEnd 的“关闭游戏（PlayCover）”不会真正结束游戏进程。MaaNotify 在该任务报告完成后会再确认一次进程，仍在运行就强制结束，并在推送里注明。这是上游修复前的兜底，细节和删除清单见 [docs/maaend-upstream-workarounds.md](docs/maaend-upstream-workarounds.md)。

### 自动安装 MaaEnd 新版

MXU（MaaEnd 的 GUI）自己只会把新版 DMG 下载到 `~/Library/Application Support/MXU/cache/`，macOS 上无法原地替换签名包，需要手动拖进 `/Applications`。MaaNotify 可以接管这一步：

```json
"maaend": {
  "auto_install_update": true,
  "update_relaunch": true,
  "update_cache_dir": "~/Library/Application Support/MXU/cache",
  "update_check_seconds": 600
}
```

- `auto_install_update` 默认关闭，需要显式改成 `true`；
- 监控循环发现缓存里有比已装版本新的 DMG，且当前没有正在跟踪的运行 → 挂载 DMG、备份旧包（`MaaEnd.app.bak`）、`ditto` 覆盖、重新启动；失败自动回滚；
- 也可以手动：`python3 maa_notify.py maaend-update --check`，去掉 `--check` 就安装；
- 只处理 MXU 已经下载好的包，不会替你联网查新版本；细节见 [docs/maaend-app-update.md](docs/maaend-app-update.md)。

当前限制：

- 每个项目只监控一个实例；
- 不提供失败截图，也没有“理智”字段；
- 锁屏不影响运行，程序只负责让显示器不睡；
- 菜单栏 App 已支持双项目开关、实例选择和面板分项目显示。

```bash
python3 maa_notify.py --config config.json status
python3 maa_notify.py --config config.json doctor
python3 maa_notify.py --config config.json replay --project maaend \
  --date 2026-12-03 --from "2026-12-03 07:04" --to "2026-12-03 08:10"
```

## 工作方式

```text
MAA.app
  ├─ gui.log
  ├─ asst.log
  └─ asst.bak.log
          │
          ▼
  用户授权 Data 目录
          │
          ▼
  MaaNotify.app
  ├─ 镜像日志到 ~/Library/Application Support/MaaNotify/feed/
  ├─ 启动/守护 Python watcher
  └─ 菜单栏 + 设置窗口
          │
          ▼
  maa_notify.py
  ├─ 解析日志
  ├─ 任务状态机
  └─ 消息机器人
```

MaaNotify 通过系统文件选择框获得 MAA Data 目录的访问权限，再把日志镜像到自己的目录。Python 只读镜像目录，因此不需要给 Python 单独开“完全磁盘访问权限”。

## 自动启停与登录启动

在设置窗口里可以开启：

- 定时前自动唤醒屏幕并启动 MAA；
- 任务结束后自动退出 MAA；
- MAA 有新版本时，在空闲时自动重启 MAA 以应用更新；
- 提前几分钟启动；
- 报告发送后多少秒退出；
- 登录时自动启动 MaaNotify。

注意：

- Mac 在启动时间点睡眠时不会执行；
- 合盖、低电量或系统电源策略可能阻止唤醒；
- 自动退出优先使用 AppleScript，失败时用 `SIGTERM` 兜底；
- 自动重启只在空闲时执行，并会先等 `auto_restart_delay_seconds`（默认 120 秒）；
- MAA 长期常驻时，自动退出后下次任务再启动，也会触发 MAA 启动时的更新检查。

睡眠唤醒尚未实现，已放入 [TODO](#todo)。

### 屏幕唤醒

定时点前 60 秒会自动唤醒显示器，并在任务开始前 10 秒再唤醒一次；进入定时窗口后挂一个 `caffeinate` assertion，**一直保持到这次运行结束**（最长 `keep_awake_max_minutes`，默认 240 分钟），不会因为 `grace_minutes` 的窗口到期而在长任务中途释放。这解决的是“人不在电脑前、屏幕黑了，MAA 或 MaaEnd 截图全失败”的问题。

```json
"policy": {
  "wake_screen": true,
  "wake_lead_seconds": 60,
  "wake_prestart_seconds": 10,
  "keep_awake": true,
  "keep_awake_max_minutes": 240
}
```

手动检查/测试：

```bash
python3 maa_notify.py --config config.json wake
python3 maa_notify.py --config config.json wake --test
```

注意：锁屏但不睡眠是本项目的预期场景，程序只负责唤醒并保持显示器不睡，不会尝试解锁。系统真正进入睡眠时后台进程不会执行，任何软件都唤不醒。

## 常见问题

### 没有收到消息

- 是否填写了 Webhook；
- Webhook 是否还是 `REPLACE_ME`；
- 是否点了“发送测试消息”；
- 查看日志：

```bash
tail -50 "$HOME/Library/Application Support/MaaNotify/menuapp/watcher.log"
```

### 菜单栏没有图标

```bash
launchctl print gui/$(id -u)/com.jarvan.maa-notify.menu
tail -30 "$HOME/Library/Application Support/MaaNotify/menuapp/launchd.err.log"
```

### 提示重新选择目录

系统让 security-scoped bookmark 失效了。重新选择默认目录：

```text
~/Library/Containers/com.hguandl.MeoAsstMac/Data
```

也可以在设置里手动修改路径，然后点“应用目录”。

### 显示器黑屏后任务全失败

- 确认 `policy.wake_screen` 是 `true`；
- 用 `python3 maa_notify.py --config config.json wake` 看当前屏幕/锁屏状态；
- 锁屏本身不影响运行；关键是显示器不能被关掉，保活会跟随运行持续到结束（上限 `keep_awake_max_minutes`）；
- 屏幕能亮但游戏窗口不在前台时，仍可能识别失败，建议让 MAA/MaaEnd 保持前台运行。

### 自动启停不生效

- 确认两个自动启停开关都打开；
- 确认启动时间点 Mac 没有睡眠；
- 确认 MAA 路径是 `/Applications/MAA.app`；
- 确认 MaaNotify 的 watcher 正在运行。

## 隐私

- Webhook、secret 只保存在本机；
- `config.json` 权限为 `600`；
- 配置不会提交到 Git；
- App 只获得你选择的 MAA Data 目录访问权；
- Python 只读镜像目录；
- 唯一外部网络请求是发送消息机器人 Webhook。

---

# 开发与维护

## 技术栈

| 部分 | 技术 |
|---|---|
| 菜单栏 App | Swift + AppKit + SwiftUI |
| 自动更新 | Sparkle 2.10.1（vendored，EdDSA 签名） |
| 日志解析 / 状态机 / 通知 | Python 3.9+ 标准库 |
| 后台运行 | LaunchAgent |
| 构建 | `swiftc`，不需要 Xcode 工程 |
| CI | GitHub Actions，macOS runner |

## 目录结构

```text
maa-notify/
├── maa_notify.py                 # 解析、状态机、通知、CLI
├── VERSION                       # 版本号，当前 1.2.4
├── config.example.json
├── install_menuapp.sh            # ZIP 安装脚本
├── 安装.command                   # DMG 双击安装入口
├── uninstall_menuapp.sh
├── .github/
│   ├── CODEOWNERS                # 管理员审核规则（预留）
│   └── workflows/
│       ├── pr-review.yml         # PR 语法/安全/构建检查
│       └── release.yml           # main 构建与 Release
├── menuapp/
│   ├── MaaNotifyMenu.swift       # 主进程、菜单栏、镜像、守护
│   ├── MenuPanelView.swift       # 自定义状态面板
│   ├── SettingsView.swift        # 设置窗口（MAA / 终末地 Tab + 通用设置）
│   ├── PlayCoverLauncher.swift   # 预启动 / 关闭 PlayCover 游戏的小工具
│   ├── Info.plist
│   ├── AppIcon.icns               # 应用图标（M + 通知点）
│   ├── vendor/Sparkle.framework  # 自动更新框架（随 App 分发）
│   ├── build.sh                  # 编译 App
│   └── package.sh                # 生成 zip + dmg + Sparkle 更新包
├── scripts/
│   ├── generate-sparkle-key.swift  # 一次性生成 EdDSA 密钥
│   └── make-appcast.sh             # 生成并签名 appcast.xml
├── tests/
│   ├── test_maa_notify.py
│   ├── test_maaend.py            # 终末地配置 / 日志解析
│   ├── test_maaend_update.py     # MaaEnd 自动更新
│   └── test_maaend_watcher.py    # 终末地运行状态机 / 多项目
├── docs/
│   ├── endfield-compat-plan.md   # 兼容方案与进度
│   ├── maaend-app-update.md      # MaaEnd 自动更新说明
│   ├── maaend-log-notes.md       # MaaEnd 日志采样笔记
│   ├── maaend-schedule-pitfall.md      # 定时同步踩坑
│   ├── maaend-upstream-workarounds.md  # 上游问题与临时兜底
│   ├── maaend-verify.md          # 终末地验证清单
│   ├── settings-tabs-plan.md     # 设置窗口改版方案
│   └── images/readme-hero.webp
├── AGENTS.md                     # 给新会话/协作者的项目地图与约定
├── README.md
├── CONTRIBUTING.md
└── LICENSE
```

运行数据：

```text
~/Applications/MaaNotify.app
~/Library/Application Support/MaaNotify/app/          # Python 运行时 + 基础配置
~/Library/Application Support/MaaNotify/menuapp/      # 书签/设置/状态/watcher 日志
~/Library/Application Support/MaaNotify/feed/         # 镜像日志
~/Library/LaunchAgents/com.jarvan.maa-notify.menu.plist
```

## 本地开发

环境：

- macOS 13+
- Xcode Command Line Tools
- Python 3.9+

编译菜单栏 App：

```bash
cd menuapp
./build.sh
open build/MaaNotify.app
```

安装到本机：

```bash
./install_menuapp.sh
```

运行测试：

```bash
PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -m unittest discover -s tests -v
```

当前 153 个测试，覆盖：

- 同名刷理智任务映射；
- 重试、失败、取消、超时；
- 资源更新不触发运行开始；
- MAA 版本 / 资源更新提醒与去重；
- 更新后重启 MAA（dry-run、退出失败中止、SIGTERM 兜底、空闲等待）；
- 自动启动时间窗与自动退出状态；
- 多消息机器人 payload；
- 定时数组；
- 屏幕唤醒窗口、显示器状态、caffeinate 生命周期；
- 终末地：JSONC / locale 标签 / 实例与控制器开关；
- 终末地：任务序列解析、内部任务过滤、事件去重、失败原因、启动失败、漏跑；
- 多项目运行时与状态隔离；
- PlayCover 关游戏兜底（仅在上游任务报告完成后触发）；
- 定时同步到 MaaEnd（策略创建/更新、运行中退出重开、保留其他策略）；
- direct 模式直接触发（只触发一次、已处理/运行中跳过、锁屏照常触发、状态持久化）；
- MaaEnd 自动更新（版本比较、缓存扫描、dry-run 不落盘）；
- 手动运行（`policy.notify_manual_runs`，支持任意实例，过滤 `MXU_` 内部任务）；
- 真实日志回放（本机不存在或日志已轮转时跳过）。

## 打包

```bash
./menuapp/package.sh
```

产物：

```text
dist/MaaNotify-1.2.4.zip              # 完整安装包（zip 安装脚本）
dist/MaaNotify-1.2.4.zip.sha256
dist/MaaNotify-1.2.4.dmg              # 双击安装
dist/MaaNotify-1.2.4.dmg.sha256
dist/MaaNotify-1.2.4-sparkle.zip      # Sparkle 更新包（只含 .app）
dist/MaaNotify-1.2.4-sparkle.zip.sha256
```

zip / dmg 是给人手动安装的完整包；`-sparkle.zip` 只给自动更新用：

- 预构建 `MaaNotify.app`
- `maa_notify.py`
- `config.example.json`
- `install_menuapp.sh`（ZIP）
- `安装.command`（DMG）
- `README.md`
- `LICENSE`

## 分支管理规范

### 分支命名

| 分支 | 用途 | 示例 |
|---|---|---|
| `main` | 稳定分支，只接受 PR | `main` |
| `feat/*` | 新功能 | `feat/sleep-wake` |
| `fix/*` | 缺陷修复 | `fix/menu-icon` |
| `docs/*` | 文档 | `docs/readme` |
| `chore/*` | CI、构建、杂项 | `chore/release-flow` |

### 基本规则

- 不直接向 `main` 提交功能代码；
- 从最新 `main` 切分支；
- 一个 PR 只做一件事；
- 提交信息使用简体中文；
- PR 标题和描述使用简体中文；
- 合并后删除功能分支。

### 提交信息

```text
feat: 增加睡眠唤醒设置
fix: 修复 webhook 输入框抖动
docs: 重写 README
chore: 调整发布工作流
```

## PR 审核

所有进入 `main` 的变更都必须通过 PR。

### 机器人检查

`.github/workflows/pr-review.yml` 会执行：

| 检查 | 内容 |
|---|---|
| Python 语法 | `py_compile` |
| Shell 语法 | `bash -n` |
| plist | `plutil -lint` |
| YAML | GitHub Actions 工作流解析 |
| 敏感信息 | 私钥、Token、飞书 Webhook 特征扫描 |
| 安全扫描 | CodeQL Python |
| 构建 | Swift 编译、zip、dmg |
| 完整性 | `hdiutil verify` |

全部通过后，机器人会：

- 提交 `APPROVED` 审批；
- 打上 `机器人审核通过` 标签；
- 留言提示仍需人工复核。

失败会打上 `需要修复`。

### 合并条件

当前是单人维护模式：

```text
PR
+ 机器人语法/安全检查通过
+ 构建通过
+ 管理员自审
= 可以合并
```

原因是 GitHub 不允许 PR 作者审批自己的 PR。只有一个管理员账号时，无法同时满足“机器人审批”和“独立管理员审批”。

如果以后增加第二个管理员/审核账号，可以开启严格模式：

- 至少 1 个管理员审批；
- Code Owner 审批；
- 管理员也不可绕过；
- 仍然必须通过机器人和构建检查。

### 标签

| 标签 | 含义 |
|---|---|
| `机器人审核通过` | 自动检查全部通过 |
| `需要修复` | 自动检查失败 |

## 发布流程

版本号在根目录 `VERSION` 中维护：

```bash
cat VERSION
# 1.2.4
```

PR 合并到 `main` 后，`.github/workflows/release.yml` 会：

1. 检查该版本是否已发布；
2. 运行测试；
3. 构建 zip、dmg 和 Sparkle 更新包；
4. 校验 dmg；
5. 用 `SPARKLE_ED_PRIVATE_KEY` 生成签名后的 `appcast.xml`；
6. 创建 `v$(cat VERSION)` 标签和 GitHub Release，上传上述产物。

自动更新要求每次发版都递增 `VERSION`（`CFBundleVersion` 由它计算：
`1.2.4 → 10204`）。

## 更新日志

版本历史与升级说明见 [CHANGELOG.md](CHANGELOG.md)，完整版本号规则见
[docs/versioning.md](docs/versioning.md)：

- 最后一位（1.2.x）：小功能迭代 / 修复；
- 中间位（1.x.0）：新增兼容或较大功能（例如 MaaEnd 兼容）；
- 第一位：除非维护者明确要求，否则不动。

## TODO

- [x] 定时前唤醒显示器、运行期间保持唤醒（每个项目独立定时；锁屏不睡眠为预期场景）
- [ ] 从系统睡眠中唤醒（需要 `pmset` / root，暂不支持）
- [ ] 唤醒状态常驻展示（当前只提供“测试唤醒屏幕”按钮）
- [ ] 增加第二个管理员后开启严格 PR 审批

## 贡献

提交前请先阅读 [CONTRIBUTING.md](CONTRIBUTING.md)：

- 提交信息、PR 标题和描述使用简体中文；
- 一个 PR 只做一件事；
- 功能改动补测试；

## License

[MIT](LICENSE) © 2026 BestJarvan

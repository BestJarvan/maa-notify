<div align="center">

<img src="docs/images/readme-hero.webp" alt="MaaNotify 菜单栏界面预览" width="100%">

# MaaNotify

**人不在电脑前，也能知道 MAA 任务跑得怎么样。**<br>
到点拉起 MAA、结束后退出、逐任务判断结果，并推送到手机。

<p>
  <img alt="macOS" src="https://img.shields.io/badge/macOS-13%2B-111111?logo=apple&logoColor=white">
  <img alt="版本" src="https://img.shields.io/badge/版本-1.2.0-2ea44f">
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
> 只有你主动开启“自动启停 MAA”时，MaaNotify 才会操作 MAA。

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
| MaaEnd 自动更新 | 发现 MXU 已下载的新版 DMG 时，空闲自动整包替换（可关闭） |
| 消息可选 | 不填机器人也能监控，只是不发送通知 |
| 自动启停 MAA | 任务前启动、结束后退出，可设置提前量和退出延迟 |
| 屏幕唤醒 | 到点前唤醒显示器、运行期间保持唤醒，避免显示器睡眠/黑屏导致任务失败 |
| 登录自启 | 开机登录桌面后自动运行 MaaNotify |
| 目录可修改 | 默认 MAA Data 目录，可手动改路径或重新选择 |
| 本地优先 | Webhook 和配置只保存在本机，不上传 |

## 快速开始

### 方式一：DMG（推荐）

1. 打开 [Releases](https://github.com/BestJarvan/maa-notify/releases/latest)，下载 `MaaNotify-1.2.0.dmg`
2. 双击挂载 DMG
3. 双击 `安装.command`
4. 按提示完成安装，菜单栏会出现 MaaNotify 图标

> 当前没有 Apple 开发者签名和公证。从浏览器下载后，macOS 可能提示“无法验证开发者”，右键“打开”或在“系统设置 → 隐私与安全性”里允许一次即可。

### 方式二：ZIP

下载 `MaaNotify-1.2.0.zip`，解压后运行：

```bash
cd MaaNotify-1.2.0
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
  - `monitor`：完全不拉起，适合 MaaEnd 常驻/开机自启的场景。
- `schedule_times`：MaaNotify 的定时（漏跑提醒、屏幕唤醒、提前量都以它为准）。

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
- 提前几分钟启动；
- 报告发送后多少秒退出；
- 登录时自动启动 MaaNotify。

注意：

- Mac 在启动时间点睡眠时不会执行；
- 合盖、低电量或系统电源策略可能阻止唤醒；
- 自动退出优先使用 AppleScript，失败时用 `SIGTERM` 兜底；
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
| 日志解析 / 状态机 / 通知 | Python 3.9+ 标准库 |
| 后台运行 | LaunchAgent |
| 构建 | `swiftc`，不需要 Xcode 工程 |
| CI | GitHub Actions，macOS runner |

## 目录结构

```text
maa-notify/
├── maa_notify.py                 # 解析、状态机、通知、CLI
├── VERSION                       # 版本号，当前 1.2.0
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
│   ├── SettingsView.swift        # 设置窗口
│   ├── Info.plist
│   ├── build.sh                  # 编译 App
│   └── package.sh                # 生成 zip + dmg
├── tests/
│   ├── test_maa_notify.py
│   ├── test_maaend.py            # 终末地配置 / 日志解析
│   ├── test_maaend_update.py     # MaaEnd 自动更新
│   └── test_maaend_watcher.py    # 终末地运行状态机 / 多项目
├── docs/
│   ├── endfield-compat-plan.md   # 兼容方案与进度
│   ├── maaend-app-update.md      # MaaEnd 自动更新说明
│   ├── maaend-log-notes.md       # MaaEnd 日志采样笔记
│   ├── maaend-upstream-workarounds.md  # 上游问题与临时兜底
│   ├── maaend-verify.md          # 终末地验证清单
│   └── images/readme-hero.webp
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

当前 103 个测试，覆盖：

- 同名刷理智任务映射；
- 重试、失败、取消、超时；
- 资源更新不触发运行开始；
- MAA 版本 / 资源更新提醒与去重；
- 自动启动时间窗与自动退出状态；
- 多消息机器人 payload；
- 定时数组；
- 屏幕唤醒窗口、显示器状态、caffeinate 生命周期；
- 终末地：JSONC / locale 标签 / 实例与控制器开关；
- 终末地：任务序列解析、内部任务过滤、事件去重、失败原因、启动失败、漏跑；
- 多项目运行时与状态隔离；
- PlayCover 关游戏兜底（仅在上游任务报告完成后触发）；
- 定时同步到 MaaEnd（策略创建/更新、运行中退出重开、保留其他策略）；
- MaaEnd 自动更新（版本比较、缓存扫描、dry-run 不落盘）；
- 手动运行（`policy.notify_manual_runs`，支持任意实例，过滤 `MXU_` 内部任务）；
- 真实日志回放（本机不存在时跳过）。

## 打包

```bash
./menuapp/package.sh
```

产物：

```text
dist/MaaNotify-1.2.0.zip
dist/MaaNotify-1.2.0.zip.sha256
dist/MaaNotify-1.2.0.dmg
dist/MaaNotify-1.2.0.dmg.sha256
```

两种包内容一致：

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
# 1.2.0
```

PR 合并到 `main` 后，`.github/workflows/release.yml` 会：

1. 检查该版本是否已发布；
2. 运行测试；
3. 构建 zip 和 dmg；
4. 校验 dmg；
5. 创建 `v$(cat VERSION)` 标签和 GitHub Release。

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

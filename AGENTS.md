# AGENTS.md — MaaNotify 项目上下文

> 给新的 DSH 会话 / 协作者：先读这一页，再按需读 `README.md`、
> `README-DEVELOPMENT.md` 和 `docs/`。
> 本文件是**项目地图与约定**，不是用户手册；用户文档以 README 为准。
>
> DSH 的新会话会自动加载仓库根目录的 `AGENTS.md`（`dsh-agent-instructions`，
> 单文件上限 64 KB）。架构、配置键或流程变化时，请同步更新本文件。

## 1. 项目是什么

MaaNotify 是一个 macOS 菜单栏常驻工具，用来盯 MAA（明日方舟助手）和
MaaEnd（终末地 / MXU）的无人值守运行：

- 读取 MAA 日志，逐任务判断成功、失败、重试恢复、取消、超时；
- 通过飞书 / Lark、通用 Webhook、Bark、钉钉、企业微信推送结果卡片；
- 可选：定时前拉起 MAA / MaaEnd、运行结束后退出、屏幕唤醒、保持唤醒；
- 可选：MAA 发现新版本时提醒；更新后空闲时自动重启 MAA；
- 可选：自动安装 MXU 已下载的 MaaEnd 新版 DMG（整包替换 + 回滚）；
- MaaNotify 自己用 Sparkle 自动更新（和 MAA 同一套框架，EdDSA 签名）。

设计原则：**默认只读日志，不操作 MAA**。任何自动启停 / 自动重启都必须显式开启，
并且有 dry-run、空闲保护、状态持久化和失败回退。

- 语言：Python 3.9+（只用标准库）+ Swift 5 / SwiftUI（无 Xcode 工程）
- 平台：macOS 13+
- 当前版本：`VERSION` = 1.2.4（2026-12-15 发布）

## 2. 快速命令

```bash
# 全量测试（当前 157 个）
PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -m unittest discover -s tests -v

# 单个测试类
PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -m unittest tests.test_maa_notify.TestMaaRestart -v

# 编译菜单栏 App（产物在 menuapp/build/MaaNotify.app）
cd menuapp && ./build.sh

# 安装到本机
./install_menuapp.sh

# 只检查，不操作 MAA
python3 maa_notify.py --config config.json status --json
python3 maa_notify.py --config config.json doctor
python3 maa_notify.py --config config.json restart-maa --dry-run
python3 maa_notify.py --config config.json maaend-update --check --json

# 本地验证自动更新（不安装、不碰现有 App/数据）
./scripts/test-sparkle-update.sh

# 真正重启 MAA（会打断正在跑的任务，慎用）
python3 maa_notify.py --config config.json restart-maa --json
```

在 DSH 的 workspace-write 沙箱里直接跑 `swiftc` 会因模块缓存目录不可写而失败。
临时绕法（不要提交 `.tmp-swift-module-cache`）：

```bash
mkdir -p .tmp-swift-module-cache
swiftc -O -swift-version 5 -module-cache-path .tmp-swift-module-cache \
  -framework Cocoa -framework SwiftUI -o /tmp/MaaNotify \
  menuapp/MaaNotifyMenu.swift menuapp/SettingsView.swift menuapp/MenuPanelView.swift
rm -rf .tmp-swift-module-cache
```

## 3. 架构总览

```text
菜单栏 App（Swift，~/Applications/MaaNotify.app）
  │  1. 首次启动让用户选 MAA Data 目录 → security-scoped bookmark
  │  2. Sparkle：每天检查更新，自动下载/安装并重启 App
  │  3. 启动时把 App 包内 maa_notify.py 同步到 App Support
  │  4. MirrorEngine 每 2 秒把 MAA 容器里的日志镜像到 feed/
  │  5. 启动 / 守护 Python watcher：
  │       /usr/bin/python3 -B app/maa_notify.py \
  │         --config menuapp/config.json --state-dir menuapp/state watch
  │  6. 读 state*/status.json 渲染菜单面板、设置窗口
  ▼
Python watcher（单进程，可同时跑 maa + maaend 两个 runtime）
  ├─ GuiTail：增量读 feed/gui.log、feed/asst.log（处理轮转、截断）
  ├─ parse_gui_line / parse_update_event / parse_maaend_app_line
  ├─ Run / TaskState 状态机：开始 → 逐任务 → 完成 / 失败 / 超时
  ├─ Watcher：自动启停、屏幕唤醒、更新提醒、更新后重启
  ├─ MaaEndWatcher：MXU 日志、定时同步、DMG 自动更新、PlayCover 兜底
  └─ 推送层：build_*_payload → send_feishu / 其他 provider
```

多项目时由 `Runner` 按同一个 tick 依次推进；`build_runtimes()` 根据
`projects` 决定实例列表。

### 为什么要有“镜像”

MAA 运行在 App Sandbox 容器里，launchd 下的 Python 直接读容器会触发 TCC
（Operation not permitted）。菜单栏 App 通过用户选择的目录拿到 security-scoped
权限，把日志复制到自己的 `feed/`，Python 只读 `feed/`，因此**不需要给 Python
单独开完全磁盘访问权限**。Python 侧的 `config` 实际指向 `menuapp/config.json`
（`ensureMenuConfig()` 生成），不是仓库里的 `config.json`。

## 4. 关键文件与符号

| 文件 | 职责 |
|---|---|
| `maa_notify.py` | 全部 Python 逻辑：配置、日志解析、状态机、通知、MAA/MaaEnd 控制、CLI |
| `menuapp/MaaNotifyMenu.swift` | AppDelegate、菜单栏图标/面板、目录授权、镜像、watcher 守护、设置读写、MAA 启停/重启 |
| `menuapp/SettingsView.swift` | `SettingsModel` + 设置窗口（MAA / 终末地 Tab + 通用设置 sheet） |
| `menuapp/MenuPanelView.swift` | 菜单栏下拉面板（状态、上次结果、定时、重启/设置/日志/退出） |
| `menuapp/PlayCoverLauncher.swift` | 预启动 / 结束 PlayCover 游戏的小命令行工具 |
| `menuapp/AppIcon.icns` | 应用图标（M + 通知点，由 `docs/images/maa-notify-icon.svg/png` 导出） |
| `menuapp/vendor/Sparkle.framework` | Sparkle 2.10.1，自动更新框架（2.9 MB，随 App 嵌入） |
| `scripts/generate-sparkle-key.swift` | 一次性生成 EdDSA 更新签名密钥 |
| `scripts/make-appcast.sh` | 用 Sparkle 工具生成/签名 `appcast.xml` |
| `scripts/test-sparkle-update.sh` | 不安装、本地 appcast 端到端验证 Sparkle 自动更新 |
| `scripts/maaend-launch-forensics.py` | 抓 MaaEnd 被拉起现场（argv / 父进程 / osascript）的调试脚本 |
| `tests/test_maa_notify.py` | 日志解析、更新提醒、重启、状态机、通知 payload |
| `tests/test_maaend*.py` | 终末地配置、日志、状态机、DMG 更新 |
| `config.example.json` | 配置参考；不要提交真实 Webhook |
| `VERSION` | 发布版本号；打包脚本读取 |
| `install*.sh` / `uninstall*.sh` | ZIP / DMG 安装与卸载 |
| `menuapp/build.sh` / `package.sh` | 编译 App / 生成 zip + dmg + Sparkle 更新包 |

`maa_notify.py` 里最常打交道的符号：

| 符号 | 说明 |
|---|---|
| `DEFAULT_CONFIG` | 全部默认值（新增配置键必须加这里） |
| `load_config` / `deep_merge` | 读配置、合并默认值、`feishu` → `notify` 迁移 |
| `GUI_RE` / `parse_gui_line` | `[时间][级别]消息` |
| `MAA_VERSION_RE` / `read_maa_version` | 从 `asst.log` 的 `Version vX` 读运行版本 |
| `parse_update_event` | 识别资源更新 / MAA 应用更新；应用更新带 `requires_restart=True` |
| `UpdateEvent` | `kind`、`version`、`source`、`requires_restart`、去重 `key` |
| `GuiTail` | 增量读日志，处理 inode/截断 |
| `ExpectedTask` / `TaskState` / `Run` | 任务映射与运行状态机 |
| `build_report` / `build_text_report` | 报告结构 / 文本 |
| `build_update_payload` | 更新提醒卡片（飞书 / 通用 / Bark / 钉钉 / 企微） |
| `send_feishu` / `get_notify` | provider 归一化与发送 |
| `maa_process_running` | `pgrep -f <app_path>` |
| `maa_app_bundle_version` | 读 `/Applications/MAA.app` 的 `CFBundleShortVersionString` |
| `quit_maa_app` | AppleScript 退出 → 等待 → SIGTERM 兜底 |
| `open_maa_app` | `open -a <app_path>` |
| `restart_maa` | 退出（可选）+ 重新打开，返回结果 dict |
| `Watcher` | MAA 主状态机与策略 |
| `Watcher.tick` | 每 2 秒：刷新定时、唤醒、自动启动、读日志、检查运行/退出/重启/漏跑 |
| `Watcher._handle_update` | 更新去重、推送、`_schedule_maa_restart` |
| `Watcher._schedule_maa_restart` / `_check_pending_restart` | 空闲时执行更新后重启 |
| `Watcher._check_auto_start` / `_quit_maa` / `_check_pending_quit` | 原有自动启停 |
| `MaaEndWatcher` | 终末地的对应实现（`_check_version`、`_maybe_install_update`） |
| `find_pending_maaend_update` / `install_maaend_update` | 扫描 MXU 缓存 DMG、挂载替换、回滚 |
| `build_parser` / `main` / `cmd_*` | CLI 入口与各子命令 |

## 5. 关键流程

### 5.1 菜单栏 App 启动

0. 单实例保护：`applicationDidFinishLaunching` 先检查同 bundle id 是否已有实例；有则激活它并退出自己，避免 LaunchAgent（登录/kickstart）与手动 `open`/Sparkle 重启同时拉起两个副本，出现两个菜单栏图标和两个 watcher；
1. `applicationDidFinishLaunching` 建目录、读 `settings.json`、装状态栏图标；
2. `bootstrap()` 解析 security bookmark / `MAA_NOTIFY_SOURCE_DIR`；
3. `syncBundledRuntime()` 把 App 包内 `Contents/Resources/maa_notify.py`
   同步到 App Support（内容不同才写），保证 Sparkle 更新后 Python 也是新版；
4. `startMonitoring()`：`ensureMenuConfig()` 生成 `menuapp/config.json`，
   `MirrorEngine.start()` 先同步一次，再 `startWatcher()`；
5. watcher 退出会被自动重启（`scheduleWatcherRestart`），除非 App 正在退出；
6. `SPUStandardUpdaterController` 启动 Sparkle；`MaaUpdaterDelegate` 在下载完成后
   立即安装（常驻 App 不能等用户退出）；左键面板「设置…」下方的
   「检查更新…」、右键菜单项、设置窗口和「通用设置 → 软件更新」都调用
   `checkForUpdates(nil)`；
7. 状态栏图标按 `status.json` / 错误 / 进程状态变色。

### 5.2 一次运行的判定

1. `gui.log` 出现 `开始任务：...` 或 `StartTasksFailed` → 匹配最近的 slot →
   创建 `Run`（`handled_slots[slot] = running`）；
2. 逐条任务事件匹配 `ExpectedTask`，处理重试、中断、`关闭游戏`、MaaEnd 事件；
3. 完成 / 失败 / 超时 / 取消 → `_finalize()` 生成 report，写
   `state.last_run`、`runs.jsonl`，按 `notify_on_*` 推送；
4. 推送失败进入 `state.pending` 队列，后续 tick 重试（`_flush_pending`）。

### 5.3 更新提醒与“更新后重启 MAA”（本次新增）

```text
gui.log「发现新版本：vX」
  → parse_update_event → UpdateEvent(kind=app, requires_restart=True)
  → _handle_update：handled_updates 去重 → 推飞书（卡片带“需要重启 MAA”提示）
  → policy.auto_restart_maa_on_update == true
      → state.pending_restart_at = now + auto_restart_delay_seconds
  → 每个 tick _check_pending_restart：
      启用？→ 没有 active run？→ 到点？→ MAA 还活着？
      → restart_maa()：osascript quit → 等退出 → open -a MAA.app
      → state.last_maa_restart 记录结果，清除 pending
```

- `asst.log` 的 `Version vX` 变化表示**新版本已经在跑**，只提醒、不再重启；
- 资源更新（`发现新资源版本：...`）只提醒，不重启；
- 自动重启默认关闭（`auto_restart_maa_on_update: false`），设置窗口可开；
- 已开启 `auto_quit_maa` 时不额外重启：退出后的下次启动就会应用更新，避免
  “刚自动退出又被重启”打架；
- 不提供手动「重启 MAA」按钮；只保留自动能力，CLI `restart-maa` 仅作内部排查。

## 6. 配置

仓库里的 `config.json` 是本地开发配置（已 gitignore，含真实 Webhook）；
用户安装后实际使用的是
`~/Library/Application Support/MaaNotify/app/config.json`（基础）+
`menuapp/config.json`（运行配置）。配置结构：

```json
{
  "projects": ["maa", "maaend"],
  "notify": { "provider": "feishu", "webhook": "", "secret": "", "keyword": "MAA",
              "notify_on_success": true, "notify_on_partial": true,
              "notify_on_missed": true, "notify_on_update": true },
  "maa": { "app_path": "/Applications/MAA.app", "gui_log": "...", "asst_log": "...",
           "daily_tasks_plist": "...", "schedule_times": [], "fallback_times": ["07:02", "19:01"] },
  "maaend": { "app_path": "/Applications/MaaEnd.app", "instance": "全套日常",
              "start_mode": "launch", "schedule_times": [], "auto_install_update": false,
              "update_relaunch": true, "update_cache_dir": ".../MXU/cache",
              "prelaunch_game": true, "playcover_launcher": "..." },
  "policy": { "auto_start_maa": false, "auto_quit_maa": false,
              "auto_restart_maa_on_update": false, "auto_restart_delay_seconds": 120,
              "auto_start_lead_minutes": 5, "auto_quit_delay_seconds": 60,
              "wake_screen": true, "keep_awake": true, "poll_seconds": 2 },
  "runtime": { "dry_run": false }
}
```

要点：

- 旧配置只有 `feishu` 时，`load_config` 自动迁移成 `notify`，同时保留旧字段；
- `projects` 决定跑哪些 runtime；为空/未知时回退到 `maa`；
- `policy` 里自动控制 MAA 的键全部默认 `false`；
- `maa.schedule_times` 优先于 MAA 自身的定时；
- 新增配置键必须同时更新：`DEFAULT_CONFIG`、`config.example.json`、
  `menuapp/MaaNotifyMenu.swift` 的 `makeSettingsModel` / `refreshSettingsModel` /
  `saveSettings`，以及 `ensureMenuConfig` 的 policy 白名单（否则升级后用户设置会丢）。

环境变量（开发/测试用）：

| 变量 | 作用 |
|---|---|
| `MAA_NOTIFY_SUPPORT_DIR` | 覆盖菜单栏 App 的 App Support 根目录 |
| `MAA_NOTIFY_SOURCE_DIR` | 直接指定 MAA Data 目录，跳过授权 |
| `MAA_NOTIFY_VERSION` / `MAA_NOTIFY_BUILD` | 打包版本号 / build number |

CLI 全局参数：`--config`、`--dry-run`、`--verbose`、`--state-dir`。
子命令：`watch`、`status`、`replay`、`report`、`schedule`、
`sync-maa-schedule`、`sync-maaend-schedule`、`test`、`restart-maa`、
`maaend-update`、`wake`、`doctor`。

## 7. 状态与运行数据

| 路径 | 内容 |
|---|---|
| `~/Library/Logs/MaaNotify/maa-notify.log` | watcher 日志（Python） |
| `~/Library/Application Support/MaaNotify/menuapp/watcher.log` | watcher stdout/stderr |
| `.../menuapp/status.json` | 镜像状态，供菜单栏显示 |
| `.../menuapp/settings.json` | 图标、onboarding、上次设置 Tab（无记录时默认 MAA） |
| `.../menuapp/state/state.json` | MAA 运行状态（菜单栏实际读这里） |
| `.../menuapp/state/state-maaend.json` | 终末地状态 |
| `.../menuapp/state/runs.jsonl` | 历史报告（JSON Lines） |
| `.../feed/` | MAA 日志镜像（gui/asst/asst.bak/interface/Default.plist/prefs.plist） |

`state.json` 重要键：`installed_at`、`gui_offset`/`gui_ident`、`handled_slots`、
`schedule_times`、`active`、`last_run`、`handled_updates`、`pending`、`maa_app_version`、
`pending_quit_at`/`pending_quit_slot`、`pending_restart_at`/`pending_restart_version`、
`last_update`、`last_maa_restart`、`auto_started`、`direct_triggered`（终末地
已直接触发的 slot，watcher 重启后仍有效）、`game_prelaunched`。

兼容原则：**只增键、不改旧键语义**；`load_state` 用默认 state 合并旧文件。

## 8. 开发约定 / 不变量

- Python 只用标准库，兼容 3.9；不要引入第三方依赖；
- 日志、注释、用户文案用中文；时间用本地 naive `datetime`，持久化用
  `iso()`（`%Y-%m-%dT%H:%M:%S`）；
- **任何外部副作用都必须支持 `dry_run`**：不发送、不写外部文件、不启停 App；
- 推送按 `status` / 版本 key 去重；同一 MAA 版本、同一资源版本只提醒一次；
- 自动控制 MAA 默认关闭；新增自动操作要满足：显式配置、`active is None`、
  可延迟、状态可持久化、失败可回退、日志可追踪；
- 不修改 MAA 自身文件；MaaEnd DMG 更新必须先备份、失败回滚；
- `MAAEND_UPSTREAM_CLOSE_GAME_BROKEN` 是上游兜底，清理步骤写在源码 FIXME 里；
- 不把 Webhook / 密钥写进仓库；`config.json` 已忽略，`config.example.json` 只能放
  `REPLACE_ME`；
- 菜单栏 App 没有 Xcode 工程，新增 Swift 文件必须加进 `build.sh` 的 `swiftc` 列表；
- 改动配置结构时同步 `ensureMenuConfig()` 白名单、设置窗口模型、README、本文件。

## 9. 测试

```bash
PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -m unittest discover -s tests -v
```

- 目前 157 个测试；纯标准库，临时目录 + `unittest.mock`；
- 常用模式：`object.__new__(mn.Watcher)` 构造轻量 watcher、patch `STATE_PATH`、
  patch `subprocess.run`、`tempfile.TemporaryDirectory`；
- 更新提醒测试在 `TestUpdateNotification` / `TestUpdateRestartWiring`；
  重启函数测试在 `TestMaaRestart`；
- **真实日志测试**：`TestRealLogs.test_replay_2026_11_23_0702` 依赖本机真实
  `gui.log` / `asst.log`。日志轮转后找不到对应时间段的错误行会自动 skip
  （2026-12-08 起加了 `_asst_error_available()` 守卫；此前会拿到 `任务出错`
  并失败，与业务代码无关）；
- Sparkle 自动更新用 `./scripts/test-sparkle-update.sh` 做端到端验证：临时构建
  1.2.0/1.2.1、临时 key、本地 appcast、独立 bundle id、临时 App Support；
  成功标志是测试 App 被替换成 1.2.1 并重启，不碰已安装 App。`KEEP=1` 保留现场；
- Swift 没有单元测试，靠 `build.sh` 编译 + 手动冒烟；编译后至少验证设置窗口和
  菜单面板能打开。

## 10. 1.2.4 发布内容（2026-12-15）

本次发布包含：

- **MaaEnd 日志读取**：`GuiTail` 保持只读 fd，轮转时先读完旧文件；原地截断时
  按时间戳从最新 `.bak.*`（含 gz）补读，同毫秒事件保留，补读失败不再让 watcher 崩掉；
- **MaaEnd 任务清单**：缓存先于 `run_start` 到达的 `task_spec`，按 `任务[i]` 序号
  重排（含 watcher 启动接管），修复任务顺序错乱与卡 pending；
- **改定时不补报**：`state.schedule_times` 记录当前定时，新增且今天已过的时段
  直接标成 `ignored`；
- **direct 模式**：锁屏照常触发；窗口激活只在 `launch` 模式下执行，避免
  direct/monitor 隐式拉起 MaaEnd；
- **展示修复**：0 秒任务也显示耗时；dry-run 下不激活 MaaEnd 窗口；
- 测试隔离：MaaEnd 测试默认不激活窗口 / 不唤醒屏幕，避免误拉起本机 App。

发布状态：

- `VERSION` 已升到 1.2.4（`CFBundleVersion` 10204）；
- `SPARKLE_ED_PRIVATE_KEY` 已配置为仓库级 GitHub Secret（2026-12-09）；
- 线上验证：推送 main 后 CI 生成 zip/dmg/sparkle zip + `appcast.xml`；
- **1.2.0 及更早用户必须手动安装一次 1.2.1+** 才能进入自动更新链；
- 私钥不要提交、不要重新生成（重新生成会让老用户因公钥不匹配收不到更新）。

已知边界仍保留：

- 自动重启 MAA 依赖 `gui.log` 的「发现新版本」，macOS 上不一定有；没有时用户
  可自行退出/重开 MAA；
- `direct` 模式会强杀重开 MaaEnd，锁屏也会触发（默认锁屏场景）；不想强杀就用 `launch` 模式。

## 11. 已知坑 / 边界

- **MAA 更新机制**：MAA 用 Sparkle（`SUFeedURL`、`SUAutomaticallyUpdate=1`），
  下载与安装有时需要重启 MAA 才生效；`asst.log` 的 `Version` 只在启动时写；
- **日志轮转**：`asst.log` 会轮转到 `asst.bak.log`；`GuiTail` 已处理截断/inode，
  但依赖真实日志的测试会随轮转失效；
- **时区/时间格式**：`gui.log` 偶发带 ` +0000`，`GUI_RE` 已兼容；`asst.log`
  是本地时间；不要混用；
- **TCC / 沙箱**：launchd 下的 Python 读 MAA 容器会被拒；只读 `feed/` 是设计，
  不要为了“方便”改成直接读容器；
- **自动重启的空闲判断有盲区**：只看 `active`（MaaNotify 跟踪到的运行）。
  用户在 MAA 里手动点的、`notify_manual_runs=false` 没跟到的任务不在保护范围内，
  文档里已注明；
- **改定时不补报**：watcher 把当前定时记录在 `state.schedule_times`；重启后发现
  新增且今天已过的时段，会写进 `handled_slots` 标成 `ignored`，避免 `_check_missed`
  立刻推一条“未检测到运行”。首次升级时没有该键，只记录不补标记；
- **MaaEnd 定时**：`launch` 模式必须先把定时同步进 MXU 实例策略，否则应用被
  提前拉起也不会自动开始任务；`direct` 模式会在到点后强制重启 MaaEnd，
  已处理 slot 会跳过（锁屏照常触发），但不要同时用 direct 和手动操作，容易误以为被反复调起；
  细节见 `docs/maaend-schedule-pitfall.md`；
- **PlayCover 路径**：游戏容器和启动器路径与机器相关，默认值写死；
  `config.example.json` 里不要保留个人绝对路径；
- **Sparkle 自动更新**：`SUFeedURL` 指向
  `https://github.com/BestJarvan/maa-notify/releases/latest/download/appcast.xml`，
  依赖每个 Release 都上传同名 `appcast.xml` 资产；`CFBundleVersion` 必须单调递增；
- **首次升级门槛**：1.2.0 及更早没有 Sparkle，必须手动装一次 1.2.1+ 才能进入自动更新链；
- **签名密钥**：`SUPublicEDKey` 在 Info.plist，私钥只在 GitHub Secret
  `SPARKLE_ED_PRIVATE_KEY`；换 key 会影响已安装用户（Sparkle 允许 key rotation，
  但需要保留旧 key 完成过渡，别随手重新生成）；
- **测试隔离标记**：App 包内如有 `Contents/Resources/support-dir.txt`，会覆盖
  App Support 路径（`scripts/test-sparkle-update.sh` 用来避免污染真实数据）；
  正式包没有该文件；
- **LaunchAgent 与更新**：`AbandonProcessGroup` 让 Sparkle helper 在 App 退出后
  继续替换并重启；`KeepAlive.SuccessfulExit=false` 保证正常退出时 launchd 不抢着重启旧进程；
- **真实日志测试**：见第 9 节，失败先看是否日志轮转，不要误判为回归。

## 12. 文档索引

| 文档 | 内容 |
|---|---|
| `README.md` | 用户手册、功能、配置、FAQ |
| `README-DEVELOPMENT.md` | 开发与维护手册（环境、测试、构建、发布、配置维护） |
| `CHANGELOG.md` | 版本历史、升级说明 |
| `docs/versioning.md` | 版本管理规则（升位、发布流程、Sparkle 版本号） |
| `CONTRIBUTING.md` | 单人维护 / PR 规则 |
| `docs/endfield-compat-plan.md` | 终末地兼容方案与进度 |
| `docs/maaend-app-update.md` | MaaEnd DMG 自动更新原理与命令 |
| `docs/maaend-log-notes.md` | MaaEnd 日志采样 |
| `docs/maaend-schedule-pitfall.md` | 定时同步踩坑 |
| `docs/maaend-upstream-workarounds.md` | 上游问题与临时兜底（含清理条件） |
| `docs/maaend-verify.md` | 终末地验证清单 |
| `docs/settings-tabs-plan.md` | 设置窗口改版方案 |

## 13. 发布

```bash
# 1. 改 VERSION（例如 1.2.1 → 1.2.2）
# 2. 更新 README / README-DEVELOPMENT / AGENTS 中受影响的说明
# 3. 打包
./menuapp/package.sh
# 产物：dist/MaaNotify-<版本>.zip|dmg、MaaNotify-<版本>-sparkle.zip 及 .sha256
# 发布时 CI 还需要 SPARKLE_ED_PRIVATE_KEY 生成 dist/appcast.xml
```

- GitHub Actions：`pr-review.yml` 做语法/安全/构建检查，`release.yml` 在 main
  构建 Release；
- 纯文档 PR 会跳过构建；版本已发布时 release 会跳过；
- 发布前确认没有把 `config.json`、Webhook、个人路径带进包；
- 版本规则见 `docs/versioning.md`：小功能/修复升最后一位，新增兼容/较大功能升中间位，
  第一位除非维护者明确要求否则不动；

## 14. 新会话开工清单

1. `pwd` + `git status --short`：确认在 `/Users/jarvan/git/maa-notify`，并了解
   当前未提交改动（见第 10 节）；
2. 读本文件 + `README.md` / `README-DEVELOPMENT.md` 的相关章节；需要细节再读 `docs/`；
3. 跑测试拿基线；真实日志测试失败先核对是否轮转导致；
4. 改动前先确认是否有正在进行的 WIP，避免覆盖；
5. 新增配置键 / 命令 / 自动操作时，按第 8 节同步所有入口；
6. 完成后：跑全量测试 + 编译 Swift；更新 README 与本文件；
7. 不要在未确认的情况下真正重启用户的 MAA 或安装 MaaEnd 更新（用 `--dry-run`）。

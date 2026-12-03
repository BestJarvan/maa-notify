# 终末地（MaaEnd）推送兼容 · 实施计划

- 状态：实施中（目标版本 1.2.0）
- 目标版本：`1.2.0`
- 涉及仓库：`maa-notify`（Python 监控 + 菜单栏 App）
- 一句话：**不复制一份脚本，加一层“项目适配 + 事件归一化”，把 MaaEnd/MXU 的日志翻译成现有状态机能识别的运行事件；MAA 与终末地可单开，也可并行监控。**

---

## 0. 实施进度（滚动更新）

- [x] 屏幕唤醒/防睡眠/锁屏检测 + `wake` 命令 + `doctor` 检查（对应 6.4）
- [x] 终末地配置、`interface.json`（JSONC）、locale、MXU 实例解析
- [x] MXU 应用日志 + MaaFramework `Tasker.Task.*` 事件解析与单测
- [x] 真实运行日志采样（P0），见 [maaend-log-notes.md](maaend-log-notes.md)
- [x] 多项目运行时（`projects` + 每项目独立 state 文件）
- [x] 终末地运行循环（拉起/监控/结束/漏跑/去重/失败原因）
- [x] 推送文案与 Webhook 字段适配
- [x] 菜单 App 双项目界面（项目开关、实例选择、定时归属、面板分项目、测试唤醒）
- [x] 文档收尾（README / 配置示例 / 采样笔记）
- [ ] 发布验证（安装冒烟、CI 产物、版本标签）
- [x] 自动化冒烟：终末地单开 / 双开菜单 App 启动与 state 生成
- [x] 临时兜底：PlayCover 关闭游戏不生效时二次确认并强制结束（[上游问题记录](maaend-upstream-workarounds.md)）
- [x] 与 MAA 对齐：默认提前 5 分钟拉起，定时同步写入 MaaEnd 的应用内策略
- [x] 手动运行报告（任意实例）与 `MXU_KILLPROC` 过滤；关游戏兜底已实测
- [ ] 现场验证见 [maaend-verify.md](maaend-verify.md)
- [ ] 现场验证：窗口最小化时的应用内定时、`--autostart -i` 行为、锁屏唤醒效果

---

## 1. 现状与目标

### 1.1 现在怎么工作（MAA 侧）

`maa_notify.py` 是一个约 3300 行的单文件：`watch` 常驻，增量 tail `gui.log`，用字符串匹配识别运行：

| 现有信号 | 位置 |
|---|---|
| `[时间][级别] 消息` 解析 | `parse_gui_line` |
| `开始任务：` / `完成任务：` / `任务出错：` / `任务已全部完成` / `已停止` | `Run.handle_event`（`maa_notify.py:1342`） |
| 定时来自 MAA 自己的 plist | `read_schedule`（`maa_notify.py:632`） |
| 启动 `open -a MAA`、退出 AppleScript | `_open_maa`（`maa_notify.py:2499`） |
| 任务清单来自 `DailyTasks/Default.plist` | `load_expected_tasks` |
| 失败原因扫 `asst.log` 的 `[ERR]` | `ReasonFinder` |
| 报告 / 飞书卡片写死 MAA 文案与“理智” | `build_report`、`report_headline`、`build_feishu_payload` |

### 1.2 终末地这边是什么

本机实测：`/Applications/MaaEnd.app`，版本 `v3.3.0`，Bundle ID `com.maaend.app`。它是 **MaaFramework PI V2 项目 + MXU 通用 GUI**（不是 MAA 的分支）：

```text
MaaEnd.app/Contents/MacOS/
├── MaaEnd            # Tauri 应用（内含 MXU 前端 + Rust 后端）
├── interface.json    # PI V2 项目描述（任务/选项/资源/预置）
├── tasks/*.json      # 任务定义（JSONC，允许注释和尾逗号）
├── locales/interface/zh_cn.json
└── debug/            # 运行日志都在这里
```

用户配置与日志：

| 内容 | 路径 |
|---|---|
| 实例配置（任务开关、控制器、**定时策略**） | `~/Library/Application Support/MXU/config/mxu-MaaEnd.json` |
| 应用日志（按天，可能一天多份） | `~/Library/Application Support/MXU/debug/YYYY-MM-DD-N.log` |
| Rust 后端日志 | `~/Library/Application Support/MXU/debug/mxu-tauri.log` |
| MaaFramework 核心日志 | `~/Library/Application Support/MXU/debug/maafw.log` |

> 关键差异：MXU 的数据目录和 app 内 `debug/` **不在沙盒容器里**，Python 可以直接读，不需要给 Python 开“完全磁盘访问权限”。MAA 那套 bookmark + 镜像目录的机制，对终末地不是必需品。

### 1.3 MAA 与终末地对照

| 维度 | MAA | MaaEnd / MXU | 兼容思路 |
|---|---|---|---|
| 日志格式 | `[ts][LEVEL] msg` | 应用日志 `ts LEVEL [Tag] msg`；核心日志 `[ts.ms][LVL][Px][Tx][File][L] ...` | 每种来源一个解析器 |
| 运行开始 | `开始任务：刷理智` | `启动任务, 实例: xxx , 任务数: N` + N 条 `任务[i]: entry=...` | 归一化成 `RunStarted(entries)` |
| 逐任务结果 | `完成任务：` / `任务出错：` | MaaFramework 回调 `Tasker.Task.Succeeded/Failed`（含 `entry`、`task_id`、`reason`） | 归一化成 `TaskCompleted/TaskFailed` |
| 运行结束 | `任务已全部完成` | 全部任务终态 / `state-changed: tasks-completed` / 进程退出 | 两者都支持 |
| 任务清单 | `Default.plist` | MXU 实例的 `tasks[].enabled` + `interface.json` + locale 标签 | 运行中以日志里的 entry 序列为准 |
| 定时 | MAA 自带 plist 计划 | 应用内定时策略（精确到分钟）或命令行 `--autostart` | 每项目独立选择定时归属 |
| 启停 | `open -a MAA` / AppleScript | `open -a MaaEnd --args --autostart -i "实例名" -q` | 复用 auto_start / auto_quit |
| 更新提醒 | `gui.log` 资源版本 / `asst.log` Version | 应用日志“检查更新/最新版本”，`interface.json` 版本与资源 hash | 单独解析 |
| 失败原因 | `asst.log` 的 `[ERR]` | `Tasker.Task.Failed.reason` + `maafw.log` 的 `[ERR]` | 映射成中文短语 |
| 失败截图 | `debug/interface/*.png` | 默认没有落盘 | v1 不提供，字段留空 |

---

## 2. 实测证据（本机日志，2026-12-02）

一次失败运行（PlayCover 未就绪）留下的真实片段：

```text
[Task] 实例 全套日常: 自动搜索设备并连接...
[Task] 实例 全套日常: 开始执行任务, 数量: 21
[MAA] 启动任务, 实例: etylril , 任务数: 21 , cwd: /Applications/MaaEnd.app/Contents/MacOS
[MAA]   任务[0]: entry=VisitFriendsMain, pipelineOverride=[...]
[MAA]   任务[3]: entry=CreditShoppingMain, ...
[MAA]   任务[20]: entry=MXU_KILLPROC, ...
[Task] 实例 全套日常: 任务启动失败: 请先连接设备并加载资源，或在连接面板保存设备配置
[App] 收到 state-changed，已刷新运行时状态, kind: task-stopped
```

核心日志里的 MaaFramework 事件（同一套回调协议也会在真正跑任务时出现）：

```text
[...][INF][Px54826][Tx57120][EventDispatcher.hpp][L77][...notify...]
  !!!OnEventNotify!!! [handle=true] [msg=Resource.Loading.Starting] [details={"res_id":...,"hash":"..."}]
```

任务事件的结构由 MaaFramework 回调协议定义（`Tasker.Task.Starting/Succeeded/Failed`，`details` 含 `task_id`、`entry`、`uuid`、`hash`，终态含 `reason`）：

- https://github.com/MaaXYZ/MaaFramework/blob/main/docs/zh_cn/2.3-回调协议.md
- MXU 项目说明（命令行参数、定时任务）：https://github.com/MistEO/MXU

应用内的“定时执行”是真实存在的功能（从应用内文案实测）：`添加定时策略`、`策略名称`、`重复日`（周日～周六）、`启用策略`、`hint: 定时策略将在设定时间自动开始任务`，落在实例级的 `schedulePolicies`：

```json
"schedulePolicies": [
  { "id": "...", "name": "早班", "enabled": true, "weekdays": [0,1,2,3,4], "times": ["07:05"] }
]
```

但它的实现是**前端调度器**：每 30 秒轮询、`weekday + HH:MM` **精确匹配**、已触发槽位存 localStorage、实例运行中跳过、窗口获得焦点/可见时补一次检查。也就是说它是“应用内定时”，不是系统级计划。

> 已知缺口：本机还没有一次“跑完整套日常”的日志（唯一一次在连接设备阶段失败），`Tasker.Task.*` 的真实落盘行、`任务启动失败` 之外的失败形态、`maafw.log` 轮转命名，都需要在 P0 采样确认。因此本计划把“先采样、再定解析规则”作为第一步，而不是拍脑袋写正则。

---

## 3. 回答问题：到点后 MaaEnd 会自己拉起自己吗

**不会。** 它不会在“未运行”的情况下被时间唤醒。边界如下：

| 场景 | 会按点执行吗 | 说明 |
|---|---|---|
| MaaEnd 没运行，到了设定时间 | ❌ 不会 | 定时器在应用内（前端 JS），不是 launchd/系统计划；没有“到点启动程序”的能力 |
| MaaEnd 在运行，窗口正常 | ✅ 会在整分钟触发 | 应用日志：`[调度器] 准时触发: 时间槽 07:05...` |
| MaaEnd 在运行，窗口最小化/隐藏 | ⚠️ 可能漏 | 只匹配当前分钟、错过不补；WebKit 对隐藏窗口的定时器可能节流，P0 需实测 |
| Mac 处于睡眠 | ❌ 不会 | 不会唤醒系统 |
| 到点时该实例正在跑 | ⏭ 跳过 | `实例 "X" 正在运行，跳过时间槽` |
| 开机登录后 | ✅ 可以“启动并立即跑一次” | 设置里的 `开机自启动`（登录项）+ `启动后自动执行`；注意这是**登录时**执行，不是定时 |

实测文案也印证了这个边界：

```text
autoStartHint: "系统启动时自动运行本程序"
autoRunOnLaunchHint: "每次手动打开程序时，也自动执行上方选定的配置（关闭则仅在开机自启动时触发）"
schedule.hint: "定时策略将在设定时间自动开始任务"
```

所以想要“到点自动跑”，只有两条路：

1. **让 MaaEnd 常驻**：开启登录自启动 + 应用内定时策略。前提是 Mac 不睡眠、窗口别被系统彻底挂起，且接受“错过不补”。
2. **由 MaaNotify 拉起**（推荐）：到点执行 `open -a /Applications/MaaEnd.app --args --autostart -i "全套日常" -q`，跑完自动退出。这样和现在 MAA 的体验一致，也能做提前量、漏跑提醒和失败推送。

本机 `~/Library/LaunchAgents` 里没有 MaaEnd 的计划任务，也印证了“没有系统级定时”；它的“开机自启动”是登录项，不是定时器。

计划里每个项目都有独立的 `start_mode`：

- `monitor`：只监控，定时交给应用自己（MaaEnd 用应用内策略，MAA 用 plist）；
- `launch`：由 MaaNotify 到点拉起、跑完退出。

---

## 4. 总体设计

### 4.1 分层

```text
config.json
   │  projects: ["maa", "maaend"]
   ▼
Watcher（单进程协调器）
   └─ ProjectRuntime × N
        ├─ ProjectBackend      路径 / 任务 / 定时 / 启停 / 更新
        ├─ LogEventSource      应用日志 + 核心日志（增量 tail）
        ├─ 归一化事件          RunStarted / TaskFailed / ...
        └─ Run 状态机（现有逻辑，不重写）
   ▼
报告（带 project）→ 通知 + 状态 + 历史
```

### 4.2 核心取舍：事件归一化，而不是复制状态机

`Run` 现在靠 `message.startswith("开始任务：")` 这类字符串推进。终末地的日志语义不同，但**运行/任务/失败/结束这套判定逻辑是通用的**。所以：

1. 把 `Run.handle_event` 拆成类型化方法：`run_started(tasks)`、`task_started(key)`、`task_completed(key)`、`task_failed(key, reason)`、`run_all_done()`、`run_stopped()`、`start_failed(reason)`、`run_interrupted(reason)`。
2. MAA 适配器继续把 `gui.log` 字符串翻译成这些调用（行为零变化，现有 39 个测试全绿）。
3. MaaEnd 适配器把 MXU 日志翻译成同样的调用。

这样 `classify()`、重试/失败/超时/漏跑、报告、卡片、历史全部复用；新项目只增加“翻译层 + 路径 + 启停 + 标签”。

### 4.3 多项目运行时

- 一个 `watch` 进程里跑多个 `ProjectRuntime`，每个项目有自己的日志 tail、状态机、定时、`handled_slots`；
- 单开 = `projects` 只有一个元素，双开 = 两个元素；菜单里用两个开关控制；
- 主循环每 `poll_seconds` 依次 tick 各项目，互不阻塞；
- 定时各自算：MAA 用 plist 时间，终末地用自己的 `schedule_times`；
- 通知共用一个 webhook，标题带项目名区分；历史记录带 `project` 字段；
- 同一分钟两个项目都到点：**并行执行**（两个不同游戏，互不操作同一客户端）。如果 PlayCover 性能吃紧，建议把两个时间错开 ≥ 5 分钟。

### 4.4 后端接口（草案）

```python
class ProjectBackend:
    name: str                 # "maa" / "maaend"
    display_name: str         # "MAA" / "终末地"
    def app_path(self) -> Path: ...
    def log_paths(self) -> list[Path]: ...          # 用于 tail 与心跳
    def check_access(self) -> tuple[bool, str, str]: ...
    def expected_tasks(self) -> list[ExpectedTask]: ...
    def task_label(self, entry: str) -> tuple[str, str]: ...   # key, 中文
    def read_schedule(self) -> list[tuple[int, int]]: ...
    def start_app(self) -> bool: ...
    def stop_app(self) -> bool: ...
    def is_running(self) -> bool | None: ...
    def app_version(self) -> str: ...
    def parse_updates(self, line) -> UpdateEvent | None: ...
```

实现放在同一个文件里（`backend_maa.py` / `backend_maaend.py` 也可以，但**单文件打包、install.sh、CI 的 py_compile 都按单文件写的**），v1 先保持单文件、按段落分区，避免动打包链路。

---

## 5. 数据解析设计（MaaEnd）

### 5.1 任务清单：以“这次实际提交的任务”为准

不直接用 MXU 配置里的任务列表，因为实测就出现过配置与界面漂移：

- 配置里启用的是 `CreditShoppingN2`，界面里已改名，实际 entry 是 `CreditShoppingMain`；
- 配置里还有 `PuzzleSolver` 这类当前 `interface.json` 找不到定义的名字；
- 链条末尾有 `MXU_KILLPROC` 这种 MXU 内部任务，不能算完成率。

规则：

1. **运行中**：读到 `启动任务, 实例: X , 任务数: N` 后，收集紧随其后的 `任务[i]: entry=<Entry>`，得到本次运行的精确 entry 序列（顺序与提交一致）。
2. 过滤 `MXU_` 前缀的内部任务（`MXU_KILLPROC` 等），保留 `CloseGame*`（终末地把它当常规任务，默认计入完成率）。
3. **兜底**（应用启动时接管、回放）：MXU 配置实例的有效启用任务（`enabledByController[controller] ?? enabled`）→ `interface.json` 的 `entry` → 标签。
4. 预任务 `__MXU_PRETASK__*` 单独处理（`执行预任务` / `预任务执行完成, 退出码: 0`），不计入任务完成率；失败则作为“启动失败原因”。

标签来源：`interface.json` 的 `label`（`$task.VisitFriends.label`）+ `locales/interface/zh_cn.json` 的 `task.<Name>.label`。展示时去掉标签里的 emoji（卡片已有 ✅/❌ 图标，避免“✅ 🤝拜访好友”重复）。找不到标签就回退成 entry 原文，不阻塞判定。

### 5.2 运行与任务状态

| 归一化事件 | 主信号 | 备用信号 |
|---|---|---|
| `run_started` | `启动任务, 实例: X , 任务数: N` | 首个 `Tasker.Task.Starting` |
| `task_started` | `Tasker.Task.Starting`（`task_id` 对应 `entry`） | 应用日志 `任务开始: <name>`（待 P0 确认） |
| `task_completed` | `Tasker.Task.Succeeded` | `任务完成: <name>` |
| `task_failed` | `Tasker.Task.Failed` + `reason` | `任务失败: <name>` |
| `run_all_done` | 提交的 N 个任务全部终态 + 2 秒静默 | `state-changed: tasks-completed` |
| `run_stopped` | `[MAA] 停止任务, 实例: X` | `[task-stop#X] 停止任务` |
| `start_failed` | `任务启动失败: <原因>` | `预任务执行完成, 退出码 != 0`（P0 确认） |
| `run_interrupted` | MaaEnd 进程消失且任务未终态 | 日志心跳超过 `idle_timeout_minutes` |

失败原因映射（`reason` → 中文）：`recognition_timeout` → “图像识别超时”，`cancelled` → “任务被取消”，`unknown` → “任务出错”；再用失败时间窗内 `maafw.log` 的最后一条 `[ERR]` 兜底（截图失败、控制器断开、资源未加载等），截断到 100 字。

### 5.3 实例归属

`maafw.log` 的任务事件不带实例 ID；应用日志的 `[Task] 实例 全套日常: ...` 带实例名。每个项目配置 **一个监控实例**：

- `maaend.instance`（默认 `全套日常`，也可从 MXU 的 `lastActiveInstanceId` 自动带出）；
- 同一项目下其他实例的事件忽略并记日志；
- 若同机并行跑同一项目的多个实例，`doctor` 明确警告“逐任务归因可能不准”。

### 5.4 更新提醒

- **新版本可用**：`更新检查完成: 最新版本=v3.3.0, 有更新=true` → 推送一次；
- **已升级**：`interface.json` 的 `version`（或应用日志 `检查更新: ... 当前版本`）发生变化 → 推送一次；
- **资源更新**：`interface.json` 的 `resource[].hash` 变化 → 推送一次（MaaEnd 的资源随 app 更新，和 MAA 的独立资源更新不是一回事，文案要改）。

### 5.5 权限与路径探测

1. `maaend.app_path` 默认 `/Applications/MaaEnd.app`；
2. `log_dir` 默认 `<app>/Contents/MacOS/debug`；
3. MXU 配置目录默认 `~/Library/Application Support/MXU`，在 `config/mxu-*.json` 中选 `instances` 非空、且项目名匹配的那个；
4. `interface.json` 默认 `<app>/Contents/MacOS/interface.json`；
5. 读不到时 `doctor` 输出“缺哪个文件、当前解析到哪一步”，不直接崩。

---

## 6. 定时与启停

### 6.1 每个项目各自选定时归属

| 模式 | 做法 | 适用 |
|---|---|---|
| A. `monitor`（默认） | 定时交给应用自己：MAA 读 plist，MaaEnd 用应用内策略；MaaNotify 只监控、漏跑提醒 | 想保持现状、不想让 MaaNotify 碰启停 |
| B. `launch` | MaaNotify 到点拉起：`open -a <app> --args ...`，结束再退出 | 想要和 MAA 一样“到点自动跑”的体验 |

建议：MAA 保持 A（现状），终末地默认 A，可在设置里切 B。

### 6.2 拉起与退出细节（终末地）

- 启动参数：`--autostart -i <实例名> -q`；实例名来自配置（`全套日常`），不要拿实例 ID（`etylril`）。
- `-q` 让 MXU 在本次运行结束后自己退出；只有“MaaNotify 启动的那次”才依赖 `-q`。
- 用户在设置里开启“运行后退出”但应用不是我们启动的：用 `osascript -e 'tell application id "com.maaend.app" to quit'`，失败再 `SIGTERM`，和现有 MAA 逻辑一致。
- 已在运行：跳过拉起，记一条“MaaEnd 已在运行，继续监控”；若 60 秒内仍无运行，按漏跑/未启动处理。
- 设备没连接：透传 `任务启动失败: 请先连接设备并加载资源...`，并给一条排查提示（PlayCover 是否启动、`127.0.0.1:1718` 是否可连）。
- 双跑互斥：如果 30 秒内检测到 MXU 自己触发的运行（`[调度器] 准时触发`），本次不再拉起。

### 6.3 定时数据

- MAA：继续读 `schedule_domain` 的 plist（不动）。
- MaaEnd：读 `maaend.schedule_times`（数组，`HH:MM`），没有就用 `fallback_times`。
- 菜单里“同步定时到 MAA”只对 MAA 显示；终末地的定时写入 `config.json` 即可，不回写 MXU。
- 两个项目同一分钟到点：各自独立执行，互不等待。

### 6.4 屏幕唤醒与防睡眠（新增需求）

**问题**：MaaEnd 没有 MAA 那种“运行前唤醒屏幕”的能力。Mac 锁屏、显示器睡眠后，PlayCover / 游戏窗口不再渲染，截图和点击都会失败，任务会整体报错——这不是任务逻辑失败，而是“机器没醒”。

**能力拆解**（Python 标准库 + 系统自带 `caffeinate`，不引入依赖）：

| 能力 | 实现 | 说明 |
|---|---|---|
| 唤醒显示器 | `caffeinate -u -t 2`（`IOPMAssertionDeclareUserActivity`） | 只关屏、未锁屏时可恢复到桌面 |
| 运行期间防睡眠 | 常驻 `caffeinate -dims -w <watcher pid>` | 防止显示器睡眠、系统空闲睡眠；watcher 退出后自动释放 |
| 屏幕状态检测 | `CGDisplayIsAsleep` + `CGSessionCopyCurrentDictionary`（ctypes） | 判断“显示器是否睡”“会话是否锁屏” |
| 锁屏告警 | 运行开始时检测，带进报告与推送 | 锁屏无法用程序解锁，必须提前告知用户，而不是等任务全失败 |
| 清理 | `finalize` / 收到退出信号 / 达到 `keep_awake_max_minutes` 上限时结束 | 不会让屏幕整夜亮着 |

**触发时机**：

1. 定时点前 `wake_lead_seconds`（默认 60 秒）开始：先 `wake_display`，再挂上常驻 assertion；
2. 运行期间持续保持；
3. 运行结束（含自动退出延迟）后释放；
4. 超过 `keep_awake_max_minutes`（默认 240 分钟）强制释放，避免异常情况下屏幕长亮；
5. `start_mode=monitor` 也生效——因为这时是 MaaEnd 自己到点跑，同样需要屏幕醒着。

**能力边界（必须写进文档）**：

- 锁屏且要求密码时，程序**无法**输入密码解锁；只能把“锁屏”检测出来并提前告警，不能绕过；
- 系统已经进入睡眠（不是显示器睡眠）时，watcher 不会被执行，任何软件都唤不醒；需要 `pmset schedule`（root）或关闭系统睡眠，本期不做；
- 合盖、外接显示器断开、低电量策略属于系统行为，超出工具能力；
- 建议用户的系统设置：关闭“显示器关闭后立即要求密码”，或把延迟设长一点，配合本工具的定时唤醒使用。

**配置**：

```json
"policy": {
  "wake_screen": true,
  "wake_lead_seconds": 60,
  "keep_awake": true,
  "keep_awake_max_minutes": 240
}
```

**验收**：

1. 手动让显示器睡眠（不锁屏），到点能自动亮屏并跑完；
2. 锁屏状态下运行，报告/推送出现“屏幕已锁定，可能无法操作游戏”的告警，而不是只有“任务全失败”；
3. 运行结束后 30 秒内 `pmset -g assertions` 里不再有 caffeinate 的 assertion；
4. `python3 maa_notify.py wake` 能打印当前屏幕/锁屏状态，`--test` 能主动唤醒一次。

---

## 7. 推送与报告

### 7.1 文案

- 标题：`✅ MAA · 07:02 运行成功` / `✅ 终末地 · 全套日常 · 07:05 运行成功`（未配置实例名时省略实例段）。
- 卡片 note：`MAA 监控 · 2026-12-03 07:40 · <日志路径>` / `终末地监控 · ...`。
- 任务行：沿用 `✅/❌/⏭️/⏳`，标签用中文，失败带原因。
- “理智”字段：终末地没有稳定来源，置空隐藏（不伪造）。
- “失败截图”：v1 不提供（MaaFramework 默认不落盘失败截图），字段留空。

### 7.2 通用 Webhook

在现有字段后**追加**，不改旧字段：

```json
{
  "project": "maaend",
  "project_name": "终末地",
  "instance": "全套日常",
  "title": "...",
  "content": "...",
  "status": "partial",
  "slot": "07:05",
  "report": { "...": "..." }
}
```

### 7.3 更新提醒

复用 `notify_on_update` 开关，文案区分“MaaEnd 有新版本 / 已升级 / 资源已更新”。

---

## 8. 状态、历史与迁移

- `state.json` 升级为 v2 结构，按项目分区：

```json
{
  "version": 2,
  "installed_at": "2026-12-03T08:00:00",
  "projects": {
    "maa":    { "active": null, "handled_slots": {}, "last_run": {}, "pending": [] },
    "maaend": { "active": null, "handled_slots": {}, "last_run": {}, "pending": [] }
  }
}
```

- 旧文件（顶层 `active` / `handled_slots` / `last_run`）加载时自动迁到 `projects.maa`，不丢历史；迁移失败只记日志，不阻塞启动。
- `runs.jsonl` 每行增加 `project`、`instance`；旧行缺省视为 `maa`。
- 切换/启停某个项目只影响自己的分区，重启 watcher 不会误伤另一个项目。

---

## 9. 配置结构

```json
{
  "projects": ["maa", "maaend"],

  "notify": { "...": "不变" },

  "maa": { "...": "完全不变，旧配置零改动" },

  "maaend": {
    "app_path": "/Applications/MaaEnd.app",
    "mxu_data_dir": "~/Library/Application Support/MXU",
    "config_file": "",
    "interface_file": "",
    "locale": "zh_cn",
    "instance": "全套日常",
    "log_dir": "",
    "start_mode": "monitor",
    "schedule_times": ["07:05"],
    "fallback_times": [],
    "include_closedown": true
  },

  "policy": {
    "...": "沿用现有键；auto_start_maa / auto_quit_maa 语义扩展到当前项目",
    "wake_screen": true,
    "wake_lead_seconds": 60,
    "keep_awake": true,
    "keep_awake_max_minutes": 240
  }
}
```

兼容策略：

- `projects` 缺省 = `["maa"]`，旧配置文件不改也能跑；
- 只写 `projects: ["maaend"]` 就是只监控终末地；
- 菜单 App 保存时只增不删，不覆盖未知字段；
- `config.example.json` 增加 `projects` 与 `maaend` 两段说明。

---

## 10. 菜单栏 App 改动

| 位置 | 改动 |
|---|---|
| 首次配置 | 勾选要监控的项目（MAA / 终末地，可多选）；终末地自动探测路径，不需要文件选择框 |
| 设置 · 项目 | 两个项目分区，各自开关；关闭的项目不启动运行时 |
| 设置 · 定时 | 共用时间列表控件；MAA 额外显示“同步到 MAA”，终末地不显示 |
| 设置 · 实例 | 终末地读取 MXU 配置，用下拉框选实例 |
| 设置 · 自动启停 | 文案改为“自动启动/退出 MAA 或 MaaEnd”，每个项目独立开关 |
| 设置 · 屏幕 | 开关“定时前唤醒屏幕/运行期间保持唤醒”；显示当前屏幕与锁屏状态；提供“立即测试唤醒”按钮 |
| 菜单面板 | 每项目一行：项目名、上次结果、下次定时、运行状态；不再写死“MAA 监控” |
| 状态解析 | `status.json` 输出每项目摘要；兼容旧单项目结构 |
| 图标 | 默认一个图标；面板里列两行。可选加“双图标”模式（后续再做） |

Swift 侧预计 +450～600 行，集中在 `SettingsView.swift`、`MaaNotifyMenu.swift`、`MenuPanelView.swift`。

---

## 11. 分阶段实施计划

> 人日为估算，含自测，不含等待反馈的时间。

| 阶段 | 内容 | 产出 | 验收 | 预估 |
|---|---|---|---|---|
| **P0 采样与验证** | 完整跑一次“全套日常”，保存脱敏日志；验证 `--autostart -i` 在“未启动/已启动”两种状态下的行为；实测应用内定时在“窗口前台/最小化”时是否触发；确认 `maafw.log` 轮转、逐任务日志行、失败形态 | `docs/maaend-log-notes.md` + `tests/fixtures/maaend/*` | 同一份日志连续 3 次解析出相同任务序列与结果；定时行为有结论 | 1d |
| **P1 运行时骨架** | `projects` 配置、`ProjectRuntime` 容器、state v2 + 迁移、`Run` 事件类型化、MAA 适配器迁移 | 多项目可同时跑空转 | 现有 39 个测试全绿；MAA 回放结果与改前一致；双项目状态互不覆盖 | 2d |
| **P2 终末地解析** | MXU 配置/interface/locale 读取、运行与任务状态机、失败原因、实例过滤、回放 | `replay --project maaend ...` | 用真实日志回放，任务数/失败/未执行与人工核对一致 | 3d |
| **P3 定时与启停** | 每项目 `start_mode`、`schedule_times`、拉起/退出、已在运行降级、双跑互斥、启动失败原因；**屏幕唤醒/防睡眠/锁屏告警** | `doctor` + `wake` 命令 | dry-run + 真实拉起各一次；黑屏可唤醒；锁屏有告警；结束后 assertion 释放 | 3d |
| **P4 推送与 CLI** | 标题/字段/Webhook 扩展、`status`/`doctor`/`test` 支持多项目 | 消息可读 | 飞书与通用 Webhook 各收到两条（两项目）正确报告 | 1d |
| **P5 菜单 App** | 双项目开关、实例下拉、面板双行、状态迁移、图标 | 可切换、可并行 | 两项目同时运行时状态正确；关掉一个不影响另一个 | 3.5d |
| **P6 文档/测试/发布** | README、config.example、测试补齐、版本 1.2.0、CI、DMG | 发布包 | 全新机器照 README 配置成功；CI 全绿 | 1.5d |

合计约 **15 人日**。P0 结束后如果发现日志信息不足以支撑“逐任务判定”，先停下来对方案做一次校准，再进 P2。

---

## 12. 测试计划

**单元测试（新增约 20 个）**

- MXU 配置解析：`enabledByController` 生效规则、实例枚举、`lastActiveInstanceId`；
- `interface.json`（JSONC：注释、尾逗号）解析与 entry→标签映射；
- `任务[i]: entry=` 序列解析、`MXU_*` 过滤、共用 entry 的归属；
- `Tasker.Task.*` 事件解析（含 `reason`、乱序、重复 task_id）；
- 启动失败、取消、进程退出、心跳超时；
- 唤醒窗口计算（提前量、宽限、运行中延长）、锁屏/黑屏状态解析、caffeinate 生命周期与超时释放；
- 非目标实例事件被忽略；
- 旧配置（无 `projects`）按 MAA 运行；旧 state 迁移；
- 双项目：同分钟各自触发、一个漏跑不影响另一个、状态分区不串。

**回放**

```bash
python3 maa_notify.py --config config.json replay \
  --project maaend --date 2026-12-03 --from 07:04 --to 08:10 --json
```

**端到端清单**

1. 只开 MAA → 行为与 1.1.0 一致；
2. 只开终末地 → 到点拉起/监控/推送/退出；
3. 两个都开 → 同一分钟并行跑，两条报告互不干扰；
4. MaaEnd 已运行 → 不重复拉起，仍能监控并推送；
5. 设备未连接 → 推送“启动失败 + 原因”；
6. 中途杀掉 MaaEnd → 推送“中断”；
7. 故意漏跑 → 推送“未检测到运行”；
8. 关闭推送开关 → 只写状态与历史；
9. 显示器睡眠（未锁屏）→ 到点自动亮屏并跑完；
10. 锁屏 → 报告出现“屏幕已锁定”告警；运行结束 assertion 已释放。

---

## 13. 风险与对策

| 风险 | 影响 | 对策 |
|---|---|---|
| MXU/MaaEnd 迭代快，日志格式变化 | 解析失效 | 结构化事件优先；`doctor` 做“日志自检”；解析失败降级为“只报运行结果，不报逐任务”；版本号写进日志 |
| `maafw.log` 不带实例 ID | 同一项目多实例并发时归因错 | 每项目只监控一个实例；多实例时 `doctor` 警告 |
| `singleInstance` + 应用已运行 | `--autostart` 无效 | 检测到已运行就不拉起，转“只监控”；文档说明 |
| 和 MXU 应用内定时双跑 | 重复运行、重复推送 | 30 秒互斥窗口 + slot 去重 |
| 两个项目同分钟并行 | CPU/PlayCover 争用 | 默认允许；文档建议错开 ≥5 分钟；P5 可加“串行”开关（待定） |
| 应用自动更新替换 `.app` | 日志文件被换、offset 失效 | `GuiTail` 的 inode/大小检测；更新后重建状态；版本变化推送一次 |
| PlayCover/游戏未启动 | 启动即失败 | 透传原因 + 排查提示 |
| 无失败截图、无理智 | 报告信息变少 | 字段置空隐藏；截图列 TODO |
| 任务改名/entry 复用 | 标签错位 | 以 entry 为准、标签失败回退原文；共用 entry 按 task_id 顺序区分 |
| 用户从 DMG 直接运行 MaaEnd | 日志写在只读/临时位置 | `doctor` 检测 app 路径并提示装到 `/Applications` |
| 锁屏需要密码 | 程序无法解锁，任务仍会失败 | 运行前检测锁屏并推送告警；文档给出系统设置建议；不尝试绕过密码 |
| 系统已睡眠 | watcher 不执行，无法唤醒 | 文档说明；建议关闭系统睡眠或用 `pmset`（本期不做） |
| 屏幕长亮打扰 | 耗电/烧屏 | `keep_awake_max_minutes` 上限 + 运行结束即释放 |

**回滚**：MAA 路径逻辑保持不变；出问题把 `projects` 改回 `["maa"]`（或回退版本）即可，终末地代码不会影响 MAA 判定。

---

## 14. 本期不做

- 失败截图、理智/抽数等终末地专有统计；
- 直接调用 MXU 的本地 HTTP 服务（`127.0.0.1:12701`，非公开接口，版本一变就挂）；
- Windows / Linux 客户端；
- 修改 MXU/MaaEnd 的设置（不替用户打开 `autoRunOnLaunch`，不改 `schedulePolicies`）；
- 双菜单栏图标（先做一个图标 + 面板两行）；
- 绕开 macOS 锁屏密码（做不到，也不应该做）；
- 用 `pmset schedule` 从系统睡眠中唤醒（需要 root，超出范围）。

---

## 15. 决策记录与待确认

已确认：

1. 支持“只开一个”和“两个一起监控”，通过 `projects` 列表 + 菜单开关实现；
2. 菜单 App 同期改；
3. 终末地默认实例：`全套日常`；
4. 定时默认 `monitor`（定时交给应用自己），可切 `launch`（MaaNotify 拉起）；
5. 按推荐处理剩余细节：同分钟并行、共用一个 webhook、一个菜单栏图标、只读展示 MaaEnd 应用内定时；
6. **新增：补上屏幕唤醒/防睡眠**，解决锁屏、显示器黑屏导致任务全失败的问题（见 6.4）。

还需要你确认（不阻塞看计划，但会影响 P5 细节）：

1. **同一分钟两个项目都到点**：并行跑（推荐）还是让 MaaNotify 串行排队？
2. **通知**：共用一个机器人 webhook、标题区分（推荐），还是每个项目单独 webhook？
3. **菜单栏**：一个图标 + 面板里两行（推荐），还是两个图标？
4. **要不要只读展示 MaaEnd 应用内定时策略**（免得和你自己配的定时混淆）？

确认后按 P0 → P6 推进，每个阶段结束给出可验收结果再进下一阶段。

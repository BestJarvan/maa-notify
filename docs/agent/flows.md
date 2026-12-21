# 关键流程

> 何时读：改状态机、启动流程、更新提醒，或排查某次运行为什么没有判对时。
> 什么时候不用读：只改界面/文档，或只查某个具体符号时。
> 关键词：单实例、MirrorEngine、GuiTail、Run、TaskState、_finalize、handled_slots、pending_restart、更新提醒、startWatcher、Sparkle。
> 最后核对版本：1.2.6（2026-12-21）

### 5.1 菜单栏 App 启动

0. 单实例保护：`applicationDidFinishLaunching` 先检查同 bundle id 是否已有实例；有则激活它并退出自己，避免 LaunchAgent（登录/kickstart）与手动 `open`/Sparkle 重启同时拉起两个副本，出现两个菜单栏图标和两个 watcher；
1. `applicationDidFinishLaunching` 建目录、读 `settings.json`、装状态栏图标；
2. `bootstrap()` 解析 security bookmark / `MAA_NOTIFY_SOURCE_DIR`；
3. `syncBundledRuntime()` 把 App 包内 `Contents/Resources/maa_notify.py`
   同步到 App Support（内容不同才写），保证 Sparkle 更新后 Python 也是新版；
4. `startMonitoring()`：`ensureMenuConfig()` 生成
   `~/Library/Application Support/MaaNotify/menuapp/config.json`，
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

### 5.3 更新提醒与“更新后重启 MAA”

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
- 菜单栏面板不提供手动「重启 MAA」按钮；设置窗口的定时同步流程可能按用户确认
  重启 MAA，CLI `restart-maa` 用于明确的排查或运维操作。

### 5.4 随机拉起（1.2.6）

```text
maa.random_launch / maaend.random_launch == true
  → 每 tick _update_effective_schedule：
      生效定时 = apply_random_launch(基准, 当日, ±30min 种子偏移)
      MAA / MaaEnd launch：已写入/同步成功前，沿用 state 里上次存储值
  → MAA：_check_random_schedule_write（每 5 分钟重试）
      MAA 未运行 → write_maa_schedule(当日随机, restart=False)
      关闭开关 → 写回基准并清除 random_base_schedule
  → MaaEnd launch：_check_random_schedule_sync
      MaaEnd 未运行 → sync_maaend_schedule(当日随机, restart=False)
  → MaaEnd direct：不写外部配置，_check_direct_trigger 按生效 slot 触发
  → 唤醒/保活、游戏预启动、自动拉起、漏跑判定、_slot_for_event 全部用生效定时
```

- 偏移种子 = `日期|项目|HH:MM`，当日稳定、重启不重掷；跨午夜钳制到当天；
- 多个定时点各自独立随机，生效列表排序去重；`_slot_for_event` 取最近未处理 slot；
- 基准快照 `random_base_schedule` 防止“随机值再随机”漂移；
- dry-run 不写入 MAA / MXU；monitor 模式开关视为关闭。

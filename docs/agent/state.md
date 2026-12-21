# 状态与运行数据

> 何时读：排查状态文件、字段兼容、运行数据结构，或改 watcher 持久化时。
> 什么时候不用读：只查内存状态机流程时（看 flows.md）。
> 关键词：state.json、state-maaend.json、runs.jsonl、handled_slots、pending、iso()、只增键。
> 最后核对版本：1.2.6（2026-12-21）

| 路径 | 内容 |
|---|---|
| `~/Library/Logs/MaaNotify/maa-notify.log` | Python watcher 日志（独立运行时使用） |
| `~/Library/Application Support/MaaNotify/menuapp/watcher.log` | 菜单栏 watcher stdout/stderr |
| `~/Library/Application Support/MaaNotify/menuapp/status.json` | 镜像状态，供菜单栏显示 |
| `~/Library/Application Support/MaaNotify/menuapp/settings.json` | 图标、onboarding、上次设置 Tab |
| `~/Library/Application Support/MaaNotify/menuapp/state/state.json` | MAA 运行状态 |
| `~/Library/Application Support/MaaNotify/menuapp/state/state-maaend.json` | 终末地状态 |
| `~/Library/Application Support/MaaNotify/menuapp/state/runs.jsonl` | 历史报告（JSON Lines） |
| `~/Library/Application Support/MaaNotify/feed/` | MAA 日志镜像（gui/asst/asst.bak/interface/Default.plist/prefs.plist） |

`state.json` 重要键：`installed_at`、`gui_offset`/`gui_ident`、`handled_slots`、
`schedule_times`、`active`、`last_run`、`handled_updates`、`pending`、`maa_app_version`、
`pending_quit_at`/`pending_quit_slot`、`pending_restart_at`/`pending_restart_version`、
`last_update`、`last_maa_restart`、`auto_started`、`direct_triggered`（终末地
已直接触发的 slot，watcher 重启后仍有效）、`game_prelaunched`。

随机拉起相关键（1.2.6 新增）：

- `random_base_schedule`（state.json）：开启随机时的基准定时快照，防止定时来源
  是 MAA 自身时把写入的随机值再随机一次；关闭开关并恢复基准后清除；
- `random_schedule_written`（state.json）：最近一次成功写入 MAA 的随机定时
  `{enabled, slots, date}`（dry-run 时带 `dry_run: true`）；生效定时跟随它；
- `random_schedule_synced`（state-maaend.json）：launch 模式最近一次成功同步进
  MXU 策略的随机定时，结构同上。

兼容原则：**只增键、不改旧键语义**；`load_state` 用默认 state 合并旧文件。

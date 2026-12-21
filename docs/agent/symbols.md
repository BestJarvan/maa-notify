# 符号速查（maa_notify.py）

> 何时读：找入口函数、改某段代码、不知道从哪个符号入手时。
> 什么时候不用读：只查文件分工时（看 AGENTS.md 第 4 节的表）。
> 关键词：DEFAULT_CONFIG、GuiTail、Watcher、MaaEndWatcher、build_report、send_feishu、restart_maa、cmd_*。
> 最后核对版本：1.3.0（2026-12-21）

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
| `random_launch_enabled` / `random_launch_offset` / `apply_random_launch` | 随机拉起开关、种子偏移（±30min）、生效定时计算 |
| `maa_base_schedule` / `effective_schedule_for` | 基准定时（含防漂移快照）/ 当前生效定时（CLI 与状态输出） |
| `Watcher._update_effective_schedule` | 每 tick 按日期/开关重算生效定时；MAA/launch 跟随已存储值 |
| `Watcher._check_random_schedule_write` | MAA 空闲时写入当日随机定时；关闭后恢复基准 |
| `MaaEndWatcher._check_random_schedule_sync` | launch 模式空闲时同步随机定时进 MXU 策略 |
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

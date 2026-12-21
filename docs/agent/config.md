# 配置

> 何时读：新增/修改配置键、排查用户设置不生效、查看环境变量和 CLI 参数时。
> 什么时候不用读：只改日志解析或通知文案时。
> 关键词：DEFAULT_CONFIG、config.json、ensureMenuConfig、policy 白名单、schedule_times、notify、feishu 迁移、MAA_NOTIFY_*。
> 最后核对版本：1.2.6（2026-12-21）

仓库里的 `config.json` 是本地私有开发配置，已被 gitignore，可能包含 Webhook、secret
和个人路径；不要读取、展示、复制或提交其中的敏感值。

用户安装后实际使用的是：

- `~/Library/Application Support/MaaNotify/app/config.json`（基础配置）；
- `~/Library/Application Support/MaaNotify/menuapp/config.json`（运行配置，
  `ensureMenuConfig()` 生成）。

配置结构：

```json
{
  "projects": ["maa", "maaend"],
  "notify": { "provider": "feishu", "webhook": "", "secret": "", "keyword": "MAA",
              "notify_on_success": true, "notify_on_partial": true,
              "notify_on_missed": true, "notify_on_update": true },
  "maa": { "app_path": "/Applications/MAA.app", "gui_log": "...", "asst_log": "...",
           "daily_tasks_plist": "...", "schedule_times": [], "fallback_times": ["07:02", "19:01"],
           "random_launch": false },
  "maaend": { "app_path": "/Applications/MaaEnd.app", "instance": "全套日常",
              "start_mode": "launch", "schedule_times": [], "random_launch": false,
              "auto_install_update": false,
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
- `maa.random_launch` / `maaend.random_launch`：随机拉起开关（默认 false）。开启后每个
  定时点当天在 ±30 分钟内随机（种子=日期+项目+时间点，当日稳定）；MaaEnd 的
  monitor 模式视为关闭。MAA 随机值空闲时写入 MAA 定时，launch 模式空闲时同步进
  MXU 策略，direct 模式由 Notify 直接触发；相关 state 键见 [state.md](state.md)；
- 新增用户配置键必须按字段类型同步：`DEFAULT_CONFIG`、`config.example.json`、
  必要的设置窗口模型读写、`ensureMenuConfig` 的旧值保留逻辑、用户文档和测试。
  不需要界面暴露的内部键不应机械加入 Swift 设置模型。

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

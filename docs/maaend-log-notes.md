# MaaEnd / MXU 日志采样笔记（P0）

采样机器：macOS，MaaEnd `v3.3.0`，MaaFramework `v6.0.0-beta.3`，控制器 `PlayCover`。
采样时间：2026-12-02 22:17 – 23:58（含一次 11 分钟的完整运行）。

## 1. 路径

真正在写的日志在 **MXU 用户数据目录**，不在 app 包内：

```text
~/Library/Application Support/MXU/debug/
├── YYYY-MM-DD-N.log        # 应用日志（同一天可能有多份：-1、-2、-3）
├── mxu-tauri.log           # Rust 后端日志
├── maafw.log               # MaaFramework 核心日志（含 Tasker 事件）
├── go-service.log
└── cpp-algo/
```

> app 包内的 `Contents/MacOS/debug/` 只有 `go-service.log`，不要拿它当应用日志。
> `maaend.log_dir` 默认应指向 `~/Library/Application Support/MXU/debug`。

应用日志行格式：

```text
2026-12-02 23:46:27 INFO  [MAA] 启动任务, 实例: etylril , 任务数: 21 , cwd: /Applications/MaaEnd.app/Contents/MacOS
2026-12-02 23:46:27 INFO  [Task] 实例 全套日常: 任务已提交, task_ids: [200000045, ...]
2026-12-02 23:46:27 DEBUG [App] 收到 state-changed，已刷新运行时状态, kind: task-progress
```

核心日志行格式：

```text
[2026-12-02 23:48:47.237][INF][Px58318][Tx19368][EventDispatcher.hpp][L77][...]
  !!!OnEventNotify!!! [handle=true] [msg=Tasker.Task.Failed]
  [details={"entry":"CreditShoppingMain","hash":"35f27773e4777ce0","reason":"recognition_timeout","task_id":200000048,"uuid":"maa.playcover"}]
```

## 2. 实测到的关键事实

### 2.1 事件重复

同一个任务事件会在日志里出现 2 次，进程号不同（`Px` 不同），时间相差几毫秒：

```text
23:48:23.993 [Px58318] Tasker.Task.Failed GiftOperatorMain
23:48:23.995 [Px59743] Tasker.Task.Failed GiftOperatorMain
```

解析时必须按 `(task_id, 事件类型)` 去重，否则会重复计数、把 `Starting` 当成重试。

### 2.2 失败原因

`Tasker.Task.Failed` 的 `reason` 实测值：

| reason | 含义 | 展示文案 |
|---|---|---|
| `recognition_timeout` | 识别超时 | 图像识别超时 |
| `action_failed` | 动作执行失败 | 任务动作失败 |
| `cancelled` | 被停止 | 任务被取消 |
| `unknown` / 未识别 | 未知原因 | 未识别到具体原因（详见日志） |

`reason` 是机器可读的短字符串，不要直接塞进推送，按上表映射。`maafw.log`
里无法归类的原文也只写日志，不直接显示在飞书卡片里。

### 2.3 运行不一定以 `tasks-completed` 结束

实测 23:46 那次运行：应用在 23:58:25 被关闭（`Close log`），日志里没有 `tasks-completed`，最后一条是 `task-progress`。

所以结束判定要做三层兜底：

1. 全部提交任务都有终态事件；
2. `state-changed: tasks-completed`；
3. 进程退出 / 日志心跳超时 / 硬超时。

### 2.4 提交列表

`任务[i]: entry=...` 是本次运行的真实任务序列（21 条），末尾包含 `MXU_KILLPROC`，需要在完成率里过滤掉。配置里的任务名校验不准（存在改名、旧名字），以这里为准。

### 2.5 MXU 内部任务不会返回结果

`MXU_KILLPROC` 是 MXU 的收尾任务，参数是 `kill_self: true`：它会杀掉 MaaEnd 自己，因此日志里只有 `Tasker.Task.Starting`，永远不会有 `Succeeded/Failed`。

解析时必须把 `MXU_` 前缀的任务从“期望任务”和“逐任务报告”里排除，否则每轮都会等一个不会来的结果，最后误判超时。2026-12-03 20:53 的手动运行验证了这一点：报告只有 `CloseGamePlayCover` 一条，`MXU_KILLPROC` 不出现。

### 2.6 事件顺序

应用日志和核心日志是两个文件，读到的顺序不保证一致：

- 核心日志里 `Tasker.Task.Starting` 可能先于应用日志的 `启动任务` 被读到；
- 应用日志的 `tasks-completed` 可能先于核心日志的终态事件被读到。

两种情况都会打乱状态机，因此实现里：

1. 每个 tick **先读核心日志**，run 还没建立时把任务事件缓存（最多 200 条）；
2. run 建立后再把缓存事件按时间过滤后应用；
3. `tasks-completed` 到达后如果还有任务事件，说明结束标记提前了，不会被“开始任务”清掉。

### 2.7 一次真实运行的形态

2026-12-02 23:46:27 开始的运行，到 23:58:00 为止：

- 提交 21 个任务（过滤内部任务后 20 个）；
- 唯一事件：24 个 `Starting`、17 个 `Failed`、6 个 `Succeeded`（跨多个运行累计，单次运行以时间窗过滤）；
- 失败原因以 `recognition_timeout` 和 `action_failed` 为主——与“锁屏 / 显示器黑屏”现象一致，正是需要补屏幕唤醒的场景；
- 把这段真实日志按时间平移后喂给 watcher，得到 `partial`、2/20 完成、17 个失败（原因已映射为“图像识别超时 / 任务动作失败”），与人工核对一致；
- 2026-12-03 20:53 用“配置 1”实例手动跑了一次（`CloseGamePlayCover` + `MXU_KILLPROC`）：报告 `success`、1/1、实例名“配置 1”；关游戏兜底返回 `closed`，说明 MaaEnd 报告关闭后游戏进程确实还在。

## 3. 解析规则（已实现）

- 应用日志：`启动任务` / `任务[i]: entry=` / `任务启动失败` / `停止任务` / `state-changed` / `更新检查完成` / `[调度器] 准时触发`；
- 核心日志：`!!!OnEventNotify!!!` 里的 `Tasker.Task.*`；`[ERR]` 行保留给失败原因兜底；
- 去重：`(task_id, event_kind)`；
- 任务顺序：以 `任务[i]: entry=` 里的**序号 i** 为准。MXU 的 task_spec 由并发线程写出，日志到达顺序会乱（实测 0,2,4,3,1…），按到达顺序排会让报告/飞书任务列表和实际执行顺序不一致（2026-12-13 发现）；标签从 `interface.json` + locale 解析，找不到回退 entry；
- 核心日志轮转：MaaFramework 会生成 `maafw.bak.<时间>.log.gz` 并重建 `maafw.log`。轮转是先 rename 再 gzip，只按路径重开会丢掉 rename 瞬间的最后几条事件（2026-12-13 14:21:15 的 `AutoEssenceSchedule Succeeded`、14:32:06 的 `AutoCollect Failed` 就因此丢了，报告把两条都当成 running，最后误判 timeout + 兜底关游戏）。`GuiTail` 现在保持只读 fd，检测到 inode 变化时先把旧文件剩余内容读完再切到新文件；轮转/截断日志会带文件名（`maafw.log` / `gui.log`），排查时能区分。

- 核心日志原地截断（2026-12-14 12:53:34）：`maafw.log` 的 inode 不变、大小变小，旧 fd 读不到被截掉的内容，`AutoEssenceSchedule Succeeded`（基质刷取完成）只留在 `maafw.bak.<时间>.log.gz` 里，报告把基质刷取当成 running。现在 `GuiTail` 在截断时按行首时间戳从最新的 `.bak.*`（含 gz）补读 `last_ts` 之后的行，再从头读新文件；测试见 `TestGuiTailRotation.test_truncate_recovers_tail_from_backup`。补读按 `ts < last_ts - 3s` 过滤（同毫秒及 3 秒窗口内的交错行保留，重复 task 事件由 `_seen_core` 去重）：2026-12-15 信用点购物的完成事件和上一条 `task end` 同为 12:37:43.915，之前用 `<=` 被过滤掉；2026-12-16 购买稳定物资的失败事件 12:38:42.787 在时间戳 12:38:42.797 的行之后才被截断，只用 `< last_ts` 仍会丢。测试见 `test_truncate_recovers_same_timestamp_lines` / `test_truncate_recovers_out_of_order_lines`。

轮转的 `.bak.*.log.gz` 是边压边写的（2026-12-17 12:40:16 的 `OutpostTradingSchedule completed`、13:23:32 的 `ProtocolSpaceSchedule completed` 就因此丢了，报告把这两项显示成 running，最后整轮判 timeout + 兜底结束）。现在 `_recover_backup` 读到没写完的 gzip 不会放弃：保留 pending 备份路径和 cutoff，后续每个 tick 继续补读，压缩完成后补回事件。测试见 `test_truncate_waits_for_backup_completion`。另外补读时无条件保留备份最后 300 行（`_BACKUP_TAIL_LINES`，按行文本去重），防止 cutoff 取晚时漏掉轮转瞬间的完成事件（2026-12-18 12:54:05 基质刷取完成事件再次丢失就是这个原因）；补读日志会记录 cutoff、备份最后时间、按 cutoff 行数和尾部兜底行数。测试见 `test_truncate_recovers_backup_tail_when_cutoff_late`。

MaaFramework 轮转时先写 `maafw.bak.<时间>.log.gz.<时间>.tmp`，压缩完才改名成 `.log.gz`（2026-12-19 12:39/13:01 两次轮转都是这样）。`_find_backup` 遇到“最新的是 .tmp”会返回 None 并保留 pending（下个 tick 再找），`_read_backup` 读到没有时间戳的文件也按未就绪重试；否则会把 .tmp 当文本读、补读 0 行还清掉 pending，丢掉完成事件。测试见 `test_truncate_waits_for_tmp_backup_to_be_renamed`。

按执行周期跳过的任务在报告里不再显示 `0s`：`MaaEndWatcher` 按 MXU 实例配置的 `*Schedule` 勾选判断当天不在执行日、且任务 0 秒完成，标记 `skipped`，文本/飞书卡片显示「任务跳过」。
- 2026-12-11 实测 MaaEnd v3.4.0：`--autostart` 下第一条 `任务[1]: entry=` 会**先于**
  `启动任务, 实例: ..., 任务数: N` 写出（同一秒）。解析器会缓存 10 秒内的
  `task_spec`，等 `run_start` 到达时补齐，否则任务数永远少 1、运行无法开始；
- 结束：全部终态 → `tasks-completed` → 进程退出/超时。

## 4. 还没验证的

- 窗口最小化/隐藏时，MXU 应用内定时是否仍按整分钟触发（WebKit 定时器节流）；
- `--autostart -i "实例名" -q` 在“应用未启动 / 已启动”两种情况下的实际行为；
- 锁屏时 `caffeinate -u` 能否把会话唤醒到桌面（取决于“关闭显示器后是否需要密码”）。

这三项留到有真实运行条件时补测。

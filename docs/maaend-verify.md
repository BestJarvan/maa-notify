# 终末地兼容 · 验证清单

这份清单区分“已经自动验证过”和“需要真实环境手动确认”两部分。

## 一、已经验证过（本机 / 自动化）

| 项 | 方式 | 结果 |
|---|---|---|
| MXU 配置、interface.json、locale 解析 | 单测 + 真实文件 | 57 个任务、`全套日常` 20 个有效任务 |
| 应用日志与 `Tasker.Task.*` 解析 | 单测 + 真实日志 | 事件去重、失败原因映射正确 |
| 真实运行回放 | 12-02 23:46 日志平移后喂 watcher | `partial`，2/20 完成、17 失败，原因正确 |
| 多项目运行时 | 单测 + 双项目 `watch` 冒烟 | 两份 state 独立生成，SIGTERM 干净退出 |
| 菜单 App 只开终末地 | 临时支持目录启动真实 app | 生成 `projects: ["maaend"]`、启动 watcher、生成 `state-maaend.json` |
| 菜单 App 双项目 | 临时支持目录 + 真实 MAA 日志 | 镜像日志、两份 state 均生成 |
| 屏幕唤醒 | `wake --test` + `pmset -g assertions` | 断言出现并在释放后消失 |
| 打包 | `package.sh` | zip 成功；dmg 受当前沙盒 `hdiutil` 限制未在本机生成 |

## 二、需要真实环境确认

### 1. 安装 / 升级冒烟

```bash
cd ~/git/maa-notify
./menuapp/package.sh          # 或直接 ./install_menuapp.sh
open ~/Applications/MaaNotify.app
```

检查：

- 菜单栏图标出现，面板标题按项目显示“MAA / 终末地 监控”；
- 设置 → 监控项目，能开关两个项目；
- 只开终末地时不再弹“选择 MAA 目录”；
- 保存后 `~/Library/Application Support/MaaNotify/menuapp/state/` 下出现对应 state 文件。

### 2. 由 MaaNotify 到点拉起

设置里的“定时归属”默认就是“到点前拉起”。加一个 2 分钟后的定时，然后点 **“同步到 MaaEnd…”**（会退出 MaaEnd、写入定时策略、再重新打开）。

```bash
# 观察是否执行了 open 命令
tail -f ~/Library/Application\ Support/MaaNotify/menuapp/watcher.log | grep -E "自动启动|已请求启动 MaaEnd"
```

预期：

- MaaEnd 未运行 → 到点前 5 分钟亮屏并 `open -a MaaEnd`（只打开应用，不立即跑）；到点由 MaaEnd 自己的定时策略开始任务；
- MaaEnd 已运行 → 日志出现“MaaEnd 已在运行，不重复拉起”，不再启动第二个实例；
- 跑完 → 如果开了“任务结束后自动退出”，MaaNotify 会退出 MaaEnd；报告推送里带“终末地 · 实例名”。

### 3. 锁屏 / 黑屏

1. 把监控时间设到 2 分钟后；
2. 手动让显示器睡眠（不要锁屏），观察是否自动亮屏并跑完；
3. 再锁屏测试一次：

```bash
python3 maa_notify.py --config ~/Library/Application\ Support/MaaNotify/app/config.json wake
```

预期：

- 黑屏未锁 → 能唤醒并执行；
- 锁屏 → 推送里出现“**屏幕**：检测到锁屏，可能无法操作游戏”；
- 运行结束 30 秒内 `pmset -g assertions | grep caffeinate` 应该为空。

> 锁屏需要密码时，程序无法代输密码；只能提前告警。系统已经睡眠时 watcher 不会执行。

### 4. MXU 应用内定时（monitor 模式）

如果想用 MaaEnd 自己的“定时执行”：

1. 设置里终末地选择“只监控”；
2. 在 MaaEnd 里配置一个 2 分钟后的定时策略；
3. **把 MaaEnd 窗口最小化**，等触发。

重点确认：最小化/隐藏时应用内定时是否仍会触发（WebKit 可能节流）。把结果记下来：

- 触发 → 可以在文档里推荐“常驻 + 应用内定时”；
- 不触发 → 文档明确建议用 `launch` 模式。

### 5. 中断与漏跑

- 运行中直接退出 MaaEnd → 推送应显示“中断：MaaEnd 进程已退出”；
- 到点后完全不启动 → 宽限期后推送“未检测到运行”，原因区分“进程未运行”和“无日志活动”。

## 三、排障命令

```bash
# 看两个项目的状态
python3 maa_notify.py --config "~/Library/Application Support/MaaNotify/app/config.json" status

# 检查目录/实例/定时/屏幕
python3 maa_notify.py --config "~/Library/Application Support/MaaNotify/app/config.json" doctor

# 回放某天终末地运行
python3 maa_notify.py --config "~/Library/Application Support/MaaNotify/app/config.json" \
  replay --project maaend --date 2026-12-03 --from "2026-12-03 07:00" --to "2026-12-03 08:10"

# 看 watcher 日志
tail -50 "~/Library/Application Support/MaaNotify/menuapp/watcher.log"
```

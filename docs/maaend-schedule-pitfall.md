# MaaEnd 定时同步的坑（留档）

记录时间：2026-12-08
适用于：MaaEnd / MXU v3.3.0（MaaFramework v6.0.0-beta.3）

## 结论

**不要把 MaaEnd 的应用内定时当作可靠触发源，也不需要把 MaaNotify 的定时同步进去。**

- MaaNotify 的 `schedule_times` 才是唯一来源；
- `direct` 模式（到点直接 `--autostart` 触发）完全不依赖 MaaEnd 的定时策略；
- 同步到 MaaEnd 的策略在 `direct` 模式下无效，留着还可能在应用内定时器偶尔恢复时造成重复触发。

## 为什么同步过去没用

MXU 的“定时执行”实现是在**前端 WebView** 里：

- 每 30 秒轮询一次；
- 只匹配 `HH:MM` 当前分钟，错过不补；
- 窗口不可见（最小化、被锁屏盖住、显示器熄灭）时，WebKit 会挂起/节流定时器；
- 只有等窗口重新可见/获得焦点时才会补一次检查，但那时时间槽已经过了。

所以：

| 场景 | 同步策略有用吗 |
|---|---|
| `launch` 模式，Mac 解锁、窗口可见 | 有用，应用内定时会触发 |
| `launch` 模式，锁屏/窗口不可见 | 不可靠，可能整分钟不触发 |
| `direct` 模式 | 不需要，且应删除；由启动时 `--autostart` 直接跑 |

## 本机处理记录

- 2026-12-08：删除 MXU 配置里两个实例（全套日常、配置 1）的 `MaaNotify` 定时策略；
- MaaNotify 改为 `direct` 模式，只保留自己的 `schedule_times`；
- 原策略备份在 `mxu-MaaEnd.json.bak-*`。

## 如果以后还要用 `launch` 模式

才需要点“同步到 MaaEnd”：

- 同步会退出/重开 MaaEnd；
- 只写当前实例的 `MaaNotify` 策略；
- `launch` 模式在锁屏时仍然不保证；`direct` 模式锁屏也会触发（`--autostart` 不依赖界面定时器），建议直接用 `direct`。

## 上游修复后的变化

如果 MXU/MaaEnd 把定时执行从 React 前端挪到 Tauri Rust 后端或 launchd：

- 应用内定时不再受窗口可见性影响；
- 同步策略会重新变得有意义；
- 本文档和 `direct` 兜底可以一起删除。

## 关闭游戏与收尾（2026-12-08 更新）

- Notify 现在默认在定时前用 `NSWorkspace.openApplication` 预启动 PlayCover 游戏，不需要把定时同步给 MaaEnd；
- MaaEnd 的 `CloseGamePlayCover` 只保证任务动作完成，不保证进程退出；跑完仍可能残留游戏进程；
- 兜底关闭改为先调用 `PlayCoverLauncher --terminate com.hypergryph.endfield`（`NSRunningApplication.terminate`，与 MAA 的 `MaaToolClient.terminate()` 语义一致），失败后再 SIGTERM/SIGKILL；
- `MXU_KILLPROC` 会在任务结束时杀掉 MaaEnd 自身；如果还有任务处于 running，watcher 现在把它标为“任务被中断”，整体按 `partial` 收尾，不再误报 `cancelled`。

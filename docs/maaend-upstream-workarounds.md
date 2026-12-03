# MaaEnd 上游问题与临时兜底

这里记录两处**上游行为不符合预期**、由 MaaNotify 临时兜底的地方。
它们不是长期设计，MaaEnd 修复后应当删除；代码里用 `FIXME(maaend-upstream)` 标记。

## 1. CloseGamePlayCover 不会真正关闭游戏

**现象**：MaaEnd 的 `CloseGamePlayCover` 任务报告成功、日志显示“关闭游戏”完成后，PlayCover 里的游戏进程仍在运行。

**影响**：下一次到点启动时会变成“游戏已在运行”，连接/截图状态不可控；MaaNotify 的“自动退出 MaaEnd”也不会关掉游戏。

**兜底**：终末地运行结束（`_finalize`）时，如果本次运行包含 `CloseGamePlayCover` 且该任务状态为完成：

1. 用 `pgrep -f <game_process_pattern>` 二次确认游戏进程；
2. 仍在运行 → `SIGTERM`，最多等 2 秒；
3. 还活着 → `SIGKILL`；
4. 结果写入报告的 `close_game_fallback` 字段，推送里显示“**收尾**：MaaEnd 未真正关闭游戏，已兜底结束进程”。

默认进程匹配：

```text
~/Library/Containers/io.playcover.PlayCover/Applications/com.hypergryph.endfield.app
```

只处理 PlayCover；ADB / Win32 的 CloseGame 任务不受影响。

**实测**：2026-12-03 20:53，用“配置 1”实例手动运行 `CloseGamePlayCover`，MaaEnd 报告 `completed` 后游戏进程仍在，兜底返回 `closed` 并成功结束进程，报告里出现“已兜底结束进程”。

## 2. “关闭”日志不等于进程已退出

**现象**：日志只是事后记录，任务完成不代表游戏进程真的没了（可能被系统挂起、PlayCover 没响应等）。

**兜底**：不信任日志，直接查进程；只有进程确实不存在才认为关闭成功。这也是上面流程第 1 步存在的原因。

## 配置

```json
"maaend": {
  "close_game_fallback": true,
  "game_process_pattern": "~/Library/Containers/io.playcover.PlayCover/Applications/com.hypergryph.endfield.app"
}
```

- `close_game_fallback=false` 可关闭兜底；
- 游戏装在别的 PlayCover 容器/包名时，改 `game_process_pattern` 即可。

## 删除清单（上游 PR 合并后）

- [ ] 把 `maa_notify.py` 的 `MAAEND_UPSTREAM_CLOSE_GAME_BROKEN` 改为 `False`；
- [ ] 删除 `MaaEndWatcher._maybe_close_game`、`_game_pids`、`_terminate_game`；
- [ ] 删除 `_finalize` 里的 `close_game` 调用和 `report["close_game_fallback"]`；
- [ ] 删除飞书 / 文本报告里的“收尾”两行；
- [ ] 删除 `config.example.json` 与 `DEFAULT_CONFIG` 的两个配置项；
- [ ] 删除本文档和 README 的临时说明；
- [ ] 删除 `tests/test_maaend_watcher.py` 里的 `TestCloseGameFallback`。

## 代码位置

- 常量与 `FIXME` 注释：`maa_notify.py` 顶部，`MAAEND_PLAYCOVER_GAME` 附近；
- 兜底逻辑：`MaaEndWatcher._maybe_close_game`（`_finalize` 之前）；
- 调用点：`MaaEndWatcher._finalize` 构建报告之前。

# 测试

> 何时读：跑测试、加测试、CI 失败、真实日志测试 skip 时。
> 什么时候不用读：只改文档或纯界面文案时。
> 关键词：unittest、159 个测试、TestRealLogs、_asst_error_available、test-sparkle-update.sh、KEEP=1、build.sh、Swift 冒烟。
> 对应版本：1.2.5（2026-12-21）

```bash
PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -m unittest discover -s tests -v
```

- 目前 159 个测试；纯标准库，临时目录 + `unittest.mock`；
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

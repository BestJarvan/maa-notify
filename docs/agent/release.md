# 发布流程与当前发布内容

> 何时读：发版、改版本号、查当前发布内容/发布状态、处理 Release 或 Sparkle appcast 时。
> 什么时候不用读：日常 bug 修复还没到发版时（先看 docs/versioning.md 的版本规则）。
> 关键词：VERSION、package.sh、release.yml、appcast.xml、SPARKLE_ED_PRIVATE_KEY、1.2.5、release notes、GitHub Actions。
> 最后核对版本：1.2.5（2026-12-21）

## 当前版本与发布内容（1.2.5，2026-12-21）

本次发布包含：

- **任务跳过显示**：按 MXU 实例配置的 `*Schedule` 勾选判断，当天不在执行日的
  0 秒完成任务在报告和飞书卡片里显示「任务跳过」，不再显示 `0s`；
- **日志轮转补读加固**：备份未写完/正在压缩时保留 pending 下个 tick 重试；
  补读额外保留备份最后 300 行；适配 MaaFramework 先写 `.log.gz.<时间>.tmp`
  再改名的轮转方式；补读窗口放宽到 `last_ts` 前 3 秒；
- **单实例保护**：菜单栏 App 启动时若已有同 bundle id 实例，激活它并退出自己，
  避免两个菜单栏图标和两个 watcher；
- **补读诊断日志**：记录 cutoff、备份最后时间、命中行数和尾部兜底行数。

发布状态：

- `VERSION` 已升到 1.2.5（`CFBundleVersion` 10205）；
- Release workflow 需要仓库 Secret `SPARKLE_ED_PRIVATE_KEY`；发布前在 GitHub
  Repository Secrets / Actions 中确认其存在，不要在仓库中记录密钥值；
- 推送 main 后，CI 负责生成 zip/dmg/Sparkle zip，并在密钥可用时生成 `appcast.xml`；
- **1.2.0 及更早用户必须手动安装一次 1.2.1+** 才能进入自动更新链；
- 私钥不要提交、不要重新生成（重新生成会让老用户因公钥不匹配收不到更新）。

已知边界仍保留：

- 自动重启 MAA 依赖 `gui.log` 的「发现新版本」，macOS 上不一定有；没有时用户
  可自行退出/重开 MAA；
- `direct` 模式会强杀重开 MaaEnd，锁屏也会触发（默认锁屏场景）；不想强杀就用 `launch` 模式。

## 发布流程

```bash
# 1. 改 VERSION（例如 1.2.1 → 1.2.2）
# 2. 更新 README / README-DEVELOPMENT / AGENTS 中受影响的说明
# 3. 打包
./menuapp/package.sh
# 产物：dist/MaaNotify-<版本>.zip|dmg、MaaNotify-<版本>-sparkle.zip 及 .sha256
# 发布时 CI 还需要 SPARKLE_ED_PRIVATE_KEY 生成 dist/appcast.xml
```

- GitHub Actions：`pr-review.yml` 做语法/安全/构建检查，`release.yml` 在 main
  构建 Release；
- 纯文档 PR 会跳过构建；版本已发布时 release 会跳过；
- 发布前确认没有把 `config.json`、Webhook、个人路径带进包；
- 版本规则见 `docs/versioning.md`：小功能/修复升最后一位，新增兼容/较大功能升中间位，
  第一位除非维护者明确要求否则不动；

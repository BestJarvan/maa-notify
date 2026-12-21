# 已知坑 / 边界

> 何时读：排查线上异常、评估改动风险，或处理 MaaEnd 定时、PlayCover、Sparkle 更新问题时。
> 什么时候不用读：只是了解项目结构或查接口时。
> 关键词：TCC、feed、锁屏、direct、launch、自动重启盲区、改定时不补报、PlayCover、Sparkle 签名、测试隔离、LaunchAgent。
> 最后核对版本：1.2.5（2026-12-21）

- **MAA 更新机制**：MAA 用 Sparkle（`SUFeedURL`、`SUAutomaticallyUpdate=1`），
  下载与安装有时需要重启 MAA 才生效；`asst.log` 的 `Version` 只在启动时写；
- **日志轮转**：`asst.log` 会轮转到 `asst.bak.log`；`GuiTail` 已处理截断/inode，
  但依赖真实日志的测试会随轮转失效；
- **时区/时间格式**：`gui.log` 偶发带 ` +0000`，`GUI_RE` 已兼容；`asst.log`
  是本地时间；不要混用；
- **TCC / 沙箱**：launchd 下的 Python 读 MAA 容器会被拒；只读 `feed/` 是设计，
  不要为了“方便”改成直接读容器；
- **自动重启的空闲判断有盲区**：只看 `active`（MaaNotify 跟踪到的运行）。
  用户在 MAA 里手动点的、`notify_manual_runs=false` 没跟到的任务不在保护范围内，
  文档里已注明；
- **改定时不补报**：watcher 把当前定时记录在 `state.schedule_times`；重启后发现
  新增且今天已过的时段，会写进 `handled_slots` 标成 `ignored`，避免 `_check_missed`
  立刻推一条“未检测到运行”。首次升级时没有该键，只记录不补标记；
- **MaaEnd 定时**：`launch` 模式必须先把定时同步进 MXU 实例策略，否则应用被
  提前拉起也不会自动开始任务；`direct` 模式会在到点后强制重启 MaaEnd，
  已处理 slot 会跳过（锁屏照常触发），但不要同时用 direct 和手动操作，容易误以为被反复调起；
  细节见 `docs/maaend-schedule-pitfall.md`；
- **PlayCover 路径**：游戏容器和启动器路径与机器相关，默认值写死；
  `config.example.json` 里不要保留个人绝对路径；
- **Sparkle 自动更新**：`SUFeedURL` 指向
  `https://github.com/BestJarvan/maa-notify/releases/latest/download/appcast.xml`，
  依赖每个 Release 都上传同名 `appcast.xml` 资产；`CFBundleVersion` 必须单调递增；
- **首次升级门槛**：1.2.0 及更早没有 Sparkle，必须手动装一次 1.2.1+ 才能进入自动更新链；
- **签名密钥**：`SUPublicEDKey` 在 Info.plist，私钥只在 GitHub Secret
  `SPARKLE_ED_PRIVATE_KEY`；换 key 会影响已安装用户（Sparkle 允许 key rotation，
  但需要保留旧 key 完成过渡，别随手重新生成）；
- **测试隔离标记**：App 包内如有 `Contents/Resources/support-dir.txt`，会覆盖
  App Support 路径（`scripts/test-sparkle-update.sh` 用来避免污染真实数据）；
  正式包没有该文件；
- **LaunchAgent 与更新**：`AbandonProcessGroup` 让 Sparkle helper 在 App 退出后
  继续替换并重启；`KeepAlive.SuccessfulExit=false` 保证正常退出时 launchd 不抢着重启旧进程；
- **真实日志测试**：见第 9 节，失败先看是否日志轮转，不要误判为回归。

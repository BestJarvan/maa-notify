# AGENTS.md — MaaNotify 项目上下文

> 给新的协作会话 / 协作者：先读这一页，再按需读 `README.md`、
> `README-DEVELOPMENT.md` 和 `docs/`。
> 本文件是**项目地图与约定**，不是用户手册；用户文档以 README 为准。
> 它同时是**入口摘要 + 路由表**：详细内容按需读 `docs/` 或 `docs/agent/`
> 下的具体文件（微型 RAG，只读与当前任务相关的文件），不要一次全量读完。
>
> 协作会话通常会优先读取仓库根目录的 `AGENTS.md`；如果工具不会自动加载，
> 请手动读取。架构、配置键或流程变化时更新对应的唯一事实来源；只有入口摘要、
> 全局不变量或文档路由变化时才更新本文件。内容变多时按第 15 节拆分。

## 1. 项目是什么

MaaNotify 是一个 macOS 菜单栏常驻工具，用来盯 MAA（明日方舟助手）和
MaaEnd（终末地 / MXU）的无人值守运行：

- 读取 MAA 日志，逐任务判断成功、失败、重试恢复、取消、超时；
- 通过飞书 / Lark、通用 Webhook、Bark、钉钉、企业微信推送结果卡片；
- 可选：定时前拉起 MAA / MaaEnd、运行结束后退出、屏幕唤醒、保持唤醒；
- 可选：MAA 发现新版本时提醒；更新后空闲时自动重启 MAA；
- 可选：自动安装 MXU 已下载的 MaaEnd 新版 DMG（整包替换 + 回滚）；
- MaaNotify 自己用 Sparkle 自动更新（和 MAA 同一套框架，EdDSA 签名）。

设计原则：**默认只读日志，不操作 MAA**。任何自动启停 / 自动重启都必须显式开启，
并且有 dry-run、空闲保护、状态持久化和失败回退。

- 语言：Python 3.9+（只用标准库）+ Swift 5 / SwiftUI（无 Xcode 工程）
- 平台：macOS 13+
- 当前版本：`VERSION` = 1.2.5（2026-12-21 发布）

## 2. 快速命令

```bash
# 全量测试（当前 159 个）
PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -m unittest discover -s tests -v

# 单个测试类
PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -m unittest tests.test_maa_notify.TestMaaRestart -v

# 编译菜单栏 App（产物在 menuapp/build/MaaNotify.app）
cd menuapp && ./build.sh

# 只读 / 安全检查
python3 maa_notify.py --config config.json status --json
python3 maa_notify.py --config config.json doctor
python3 maa_notify.py --config config.json restart-maa --dry-run
python3 maa_notify.py --config config.json maaend-update --check --json

# 本地验证自动更新（不安装、不碰现有 App/数据）
./scripts/test-sparkle-update.sh
```

以下命令会修改本机 App、配置、定时或运行中的进程；执行前必须确认目标并获得
用户明确授权，优先先运行对应的 dry-run / check：

```bash
# 安装到本机
./install_menuapp.sh

# 真正重启 MAA（会打断正在跑的任务）
python3 maa_notify.py --config config.json restart-maa --json

# 其他有副作用的命令：sync-maa-schedule、sync-maaend-schedule、maaend-update
```

在受限的 workspace-write 沙箱里直接跑 `swiftc` 会因模块缓存目录不可写而失败。
临时绕法（不要提交 `.tmp-swift-module-cache`）：

```bash
mkdir -p .tmp-swift-module-cache
swiftc -O -swift-version 5 -module-cache-path .tmp-swift-module-cache \
  -framework Cocoa -framework SwiftUI -o /tmp/MaaNotify \
  menuapp/MaaNotifyMenu.swift menuapp/SettingsView.swift menuapp/MenuPanelView.swift
rm -rf .tmp-swift-module-cache
```

## 3. 架构总览

```text
菜单栏 App（Swift，~/Applications/MaaNotify.app）
  │  1. 首次启动让用户选 MAA Data 目录 → security-scoped bookmark
  │  2. Sparkle：每天检查更新，自动下载/安装并重启 App
  │  3. 启动时把 App 包内 maa_notify.py 同步到 App Support
  │  4. MirrorEngine 每 2 秒把 MAA 容器里的日志镜像到 feed/
  │  5. 启动 / 守护 Python watcher：
  │       /usr/bin/python3 -B \
  │         ~/Library/Application\ Support/MaaNotify/app/maa_notify.py \
  │         --config ~/Library/Application\ Support/MaaNotify/menuapp/config.json \
  │         --state-dir ~/Library/Application\ Support/MaaNotify/menuapp/state watch
  │  6. 读 state*/status.json 渲染菜单面板、设置窗口
  ▼
Python watcher（单进程，可同时跑 maa + maaend 两个 runtime）
  ├─ GuiTail：增量读 feed/gui.log、feed/asst.log（处理轮转、截断）
  ├─ parse_gui_line / parse_update_event / parse_maaend_app_line
  ├─ Run / TaskState 状态机：开始 → 逐任务 → 完成 / 失败 / 超时
  ├─ Watcher：自动启停、屏幕唤醒、更新提醒、更新后重启
  ├─ MaaEndWatcher：MXU 日志、定时同步、DMG 自动更新、PlayCover 兜底
  └─ 推送层：build_*_payload → send_feishu / 其他 provider
```

多项目时由 `Runner` 按同一个 tick 依次推进；`build_runtimes()` 根据
`projects` 决定实例列表。

### 为什么要有“镜像”

MAA 运行在 App Sandbox 容器里，launchd 下的 Python 直接读容器会触发 TCC
（Operation not permitted）。菜单栏 App 通过用户选择的目录拿到 security-scoped
权限，把日志复制到自己的 `feed/`，Python 只读 `feed/`，因此**不需要给 Python
单独开完全磁盘访问权限**。Python 侧的 `config` 实际指向
`~/Library/Application Support/MaaNotify/menuapp/config.json`
（`ensureMenuConfig()` 生成），不是仓库里的 `config.json`。

## 4. 关键文件与符号

| 文件 | 职责 |
|---|---|
| `maa_notify.py` | 全部 Python 逻辑：配置、日志解析、状态机、通知、MAA/MaaEnd 控制、CLI |
| `menuapp/MaaNotifyMenu.swift` | AppDelegate、菜单栏图标/面板、目录授权、镜像、watcher 守护、设置读写、MAA 启停/重启 |
| `menuapp/SettingsView.swift` | `SettingsModel` + 设置窗口（MAA / 终末地 Tab + 通用设置 sheet） |
| `menuapp/MenuPanelView.swift` | 菜单栏下拉面板（状态、上次结果、定时、设置、检查更新、日志、退出） |
| `menuapp/PlayCoverLauncher.swift` | 预启动 / 结束 PlayCover 游戏的小命令行工具 |
| `menuapp/AppIcon.icns` | 应用图标（M + 通知点，由 `docs/images/maa-notify-icon.svg/png` 导出） |
| `menuapp/vendor/Sparkle.framework` | Sparkle 2.10.1，自动更新框架（2.9 MB，随 App 嵌入） |
| `scripts/generate-sparkle-key.swift` | 一次性生成 EdDSA 更新签名密钥 |
| `scripts/make-appcast.sh` | 用 Sparkle 工具生成/签名 `appcast.xml` |
| `scripts/test-sparkle-update.sh` | 不安装、本地 appcast 端到端验证 Sparkle 自动更新 |
| `scripts/maaend-launch-forensics.py` | 抓 MaaEnd 被拉起现场（argv / 父进程 / osascript）的调试脚本 |
| `tests/test_maa_notify.py` | 日志解析、更新提醒、重启、状态机、通知 payload |
| `tests/test_maaend*.py` | 终末地配置、日志、状态机、DMG 更新 |
| `config.example.json` | 配置参考；不要提交真实 Webhook |
| `VERSION` | 发布版本号；打包脚本读取 |
| `install*.sh` / `uninstall*.sh` | ZIP / DMG 安装与卸载 |
| `menuapp/build.sh` / `package.sh` | 编译 App / 生成 zip + dmg + Sparkle 更新包 |

`maa_notify.py` 里最常打交道的符号见 [docs/agent/symbols.md](docs/agent/symbols.md)（`DEFAULT_CONFIG`、`GuiTail`、`Watcher`、`MaaEndWatcher`、`build_report`、`send_feishu` 等）。

## 5. 关键流程

- 菜单栏 App 启动：单实例保护 → bootstrap → `syncBundledRuntime` → `startMonitoring` → watcher 守护 → Sparkle；
- 一次运行判定：日志开始事件创建 `Run` → 逐任务匹配 `ExpectedTask` → 完成/失败/超时/取消 → report → 推送；
- 更新提醒：更新事件去重 → 推送 → 可选的更新后空闲重启 MAA。

完整流程见 [docs/agent/flows.md](docs/agent/flows.md)。

## 6. 配置

菜单栏 App 使用两层配置：

- 基础配置：`~/Library/Application Support/MaaNotify/app/config.json`；
- 运行配置：`~/Library/Application Support/MaaNotify/menuapp/config.json`，由
  `ensureMenuConfig()` 生成，日志路径会被改写到 `feed/` 镜像目录。

仓库里的 `config.json` 是本地私有开发配置，已被 gitignore，可能包含敏感值。
新增用户配置键时，按字段类型同步 `DEFAULT_CONFIG`、`config.example.json`、
必要的设置窗口模型、`ensureMenuConfig()` 的旧值保留逻辑、用户文档和测试。

字段、环境变量和 CLI 参数见 [docs/agent/config.md](docs/agent/config.md)。

## 7. 状态与运行数据

主要目录：`~/Library/Application Support/MaaNotify/`（`menuapp/state/`、`feed/`）、
`~/Library/Logs/MaaNotify/`。`state.json` 只增键、不改旧键语义。

完整路径表、state 键和兼容原则见 [docs/agent/state.md](docs/agent/state.md)。

## 8. 开发约定 / 不变量

- Python 只用标准库，兼容 3.9；不要引入第三方依赖；
- 日志、注释、用户文案用中文；时间用本地 naive `datetime`，持久化用
  `iso()`（`%Y-%m-%dT%H:%M:%S`）；
- **任何外部副作用都必须支持 `dry_run`**：dry-run 不发送网络通知、不启动/退出/重启
  MAA 或 MaaEnd、不修改目标应用及其配置；允许写入 MaaNotify 自己的本地日志、状态
  和模拟报告；
- 推送按 `status` / 版本 key 去重；同一 MAA 版本、同一资源版本只提醒一次；
- 自动控制 MAA 默认关闭；新增自动操作要满足：显式配置、`active is None`、
  可延迟、状态可持久化、失败可回退、日志可追踪；
- 不修改 MAA 自身文件；MaaEnd DMG 更新必须先备份、失败回滚；
- `MAAEND_UPSTREAM_CLOSE_GAME_BROKEN` 是上游兜底，清理步骤写在源码 FIXME 里；
- 不把 Webhook / 密钥写进仓库；`config.json` 已忽略，`config.example.json` 只能放
  `REPLACE_ME`；
- 菜单栏 App 没有 Xcode 工程，新增 Swift 文件必须加进 `build.sh` 的 `swiftc` 列表；
- 改动配置结构时同步 `ensureMenuConfig()` 白名单、设置窗口模型、README、本文件。

## 9. 测试

```bash
PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -m unittest discover -s tests -v
```

当前 159 个测试；测试结构、真实日志测试的轮转 skip 规则、Sparkle 端到端验证见
[docs/agent/testing.md](docs/agent/testing.md)。

## 10. 1.2.5 发布内容（2026-12-21）

1.2.5 的内容和发布状态见 [docs/agent/release.md](docs/agent/release.md)；
历史版本见 `CHANGELOG.md`。`VERSION` 当前为 1.2.5（build 10205）。

## 11. 已知坑 / 边界

最容易踩的几条：TCC 决定 Python 只能读 `feed/`，不要直接读 MAA 容器；自动控制 MAA 默认关闭；
Sparkle 私钥只在 GitHub Secret，不要重新生成；真实日志测试失败先确认是否日志轮转。

完整清单（MaaEnd 定时、PlayCover 路径、签名、测试隔离等）见
[docs/agent/pitfalls.md](docs/agent/pitfalls.md)。

## 12. 文档索引

| 文档 | 内容 |
|---|---|
| `README.md` | 用户手册、功能、配置、FAQ |
| `README-DEVELOPMENT.md` | 开发与维护手册（环境、测试、构建、发布、配置维护） |
| `CHANGELOG.md` | 版本历史、升级说明 |
| `docs/versioning.md` | 版本管理规则（升位、发布流程、Sparkle 版本号） |
| `CONTRIBUTING.md` | 单人维护 / PR 规则 |
| `docs/endfield-compat-plan.md` | 终末地兼容方案与进度 |
| `docs/maaend-app-update.md` | MaaEnd DMG 自动更新原理与命令 |
| `docs/maaend-log-notes.md` | MaaEnd 日志采样 |
| `docs/maaend-schedule-pitfall.md` | 定时同步踩坑 |
| `docs/maaend-upstream-workarounds.md` | 上游问题与临时兜底（含清理条件） |
| `docs/maaend-verify.md` | 终末地验证清单 |
| `docs/settings-tabs-plan.md` | 设置窗口改版方案 |
| `docs/agent/symbols.md` | maa_notify.py 符号速查 |
| `docs/agent/flows.md` | 启动、运行判定、更新重启流程 |
| `docs/agent/config.md` | 配置字段、环境变量、CLI 参数 |
| `docs/agent/state.md` | 状态与运行数据 |
| `docs/agent/testing.md` | 测试结构、真实日志测试、Sparkle 验证 |
| `docs/agent/release.md` | 发布流程、1.2.5 内容与状态 |
| `docs/agent/pitfalls.md` | 已知坑 / 边界 |

## 13. 发布

```bash
# 1. 改 VERSION
# 2. 更新 README / AGENTS / CHANGELOG 与 release notes
# 3. ./menuapp/package.sh
```

推送 main 后 CI 构建并发布 Release；版本规则见 `docs/versioning.md`；完整发布步骤见
[docs/agent/release.md](docs/agent/release.md)。

## 14. 新会话开工清单

1. `pwd` + `git status --short`：确认在 `/Users/jarvan/git/maa-notify`，并了解
   当前未提交改动；
2. 读本文件 + `README.md` / `README-DEVELOPMENT.md` 的相关章节；需要细节时按第 15 节
   的路由只读相关的 `docs/agent/*.md` / `docs/*.md`；
3. 跑测试拿基线；真实日志测试失败先核对是否轮转导致；
4. 改动前先确认是否有正在进行的 WIP，避免覆盖；
5. 新增配置键 / 命令 / 自动操作时，按第 8 节同步所有入口；
6. 完成后：跑全量测试 + 编译 Swift；更新对应的唯一事实来源，必要时再更新 README、
   本文件或详情路由；
7. 不要在未确认的情况下真正重启用户的 MAA 或安装 MaaEnd 更新（用 `--dry-run`）。

## 15. 文档组织：入口摘要 + 微型 RAG

- `AGENTS.md` 只放**入口摘要和路由**：项目是什么、快速命令、全局不变量、接口总览、
  故障速查。它应保持短小，详情放入按主题拆分的文档。
- 体积控制：全文**控制在 32 KB 以内**；某节超过约 60 行，或全文超过 32 KB 时，
  把该节的长流程、长清单、版本细节、排障案例移到 `docs/agent/<主题>.md`，
  本文件只留 3~8 行摘要 + 链接 + 关键词。
- `docs/agent/` 下每个文件是一个**微型 RAG 单元**：
  - 一个主题一个文件，文件名英文小写连字符，如 `docs/agent/log-rotation.md`；
  - 文件开头 3~5 行写清：`何时读`、`什么时候不用读`、`关键词`（中文、英文、
    报错原文、节点名、日志片段都能命中）、`对应版本/日期`；
  - 正文只写该主题的事实、流程、命令、排障步骤和测试名，不重复 AGENTS.md 的全局约定；
  - 用相对链接互相引用（`../maaend-log-notes.md`）。
- 本文件的详情路由表（新增详情文件时登记）：

| 主题 | 详情文件 | 什么时候读 | 关键词 |
|---|---|---|---|
| 文档组织约定 | 本文件第 15 节 | 新增/拆分文档时 | 微型 RAG、入口摘要 |
| 符号速查 | `docs/agent/symbols.md` | 找函数 / 改代码入口时 | DEFAULT_CONFIG、GuiTail、Watcher、MaaEndWatcher |
| 关键流程 | `docs/agent/flows.md` | 改状态机 / 启动 / 更新重启时 | 单实例、tick、Run、_finalize、pending_restart |
| 配置 | `docs/agent/config.md` | 加配置键 / 排查设置不生效 | DEFAULT_CONFIG、ensureMenuConfig、policy、MAA_NOTIFY_ |
| 状态与数据 | `docs/agent/state.md` | 查 state 文件 / 持久化字段 | state.json、runs.jsonl、handled_slots、兼容 |
| 测试 | `docs/agent/testing.md` | 跑测试 / CI 失败 / 加测试 | unittest、TestRealLogs、test-sparkle-update.sh |
| 发布 | `docs/agent/release.md` | 发版 / 查发布内容 / Release 问题 | VERSION、package.sh、appcast.xml、Sparkle |
| 已知坑 | `docs/agent/pitfalls.md` | 线上异常 / 评估风险 | TCC、锁屏、direct、PlayCover、测试隔离 |

- 检索方式：先看本页和 §12 文档索引，再按任务关键词/报错选择相关文件；复杂任务
  可以同时读取多个详情文件，不要求机械限制数量。
- 维护：改细节改对应的唯一事实来源；改全局约定、开工清单、路由才改本文件；新增详情文件要同时
  登记到上面的路由表和 §12 文档索引。
- 详情文件模板：

```markdown
# <主题>

> 何时读：<具体场景>
> 什么时候不用读：<可选>
> 关键词：<中文 / English / 报错原文 / 节点名>
> 对应版本：1.2.x（YYYY-MM-DD）

## 结论 / 规则
...
## 流程 / 排障步骤
...
## 相关测试
...
```

当前 `AGENTS.md` 约 15 KB；超过 32 KB 时按上述方式继续拆分。

# MaaNotify 开发与维护说明

本文件面向项目维护者和贡献者。普通用户请先看 [README.md](README.md)。

## 项目概览

MaaNotify 由两部分组成：

- `menuapp/`：Swift 5 / SwiftUI 菜单栏 App，负责目录授权、日志镜像、设置窗口、菜单栏界面和 watcher 守护；
- `maa_notify.py`：Python 3.9+ 标准库程序，负责日志解析、任务状态机、定时策略、通知和 MAA / MaaEnd 控制。

支持 macOS 13+。项目没有 Xcode 工程，使用 `swiftc` 编译。

## 开发环境

- macOS 13 或更高版本；
- Xcode Command Line Tools；
- Python 3.9 或更高版本；
- Python 只使用标准库，不要引入第三方依赖。

先检查工作区状态：

```bash
pwd
git status --short
```

开始改动前确认没有覆盖其他人的 WIP。不要提交本机 `config.json`、Webhook、密钥或个人绝对路径。

## 常用命令

### Python 测试

```bash
PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -m unittest discover -s tests -v
```

运行单个测试类：

```bash
PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -m unittest tests.test_maa_notify.TestMaaRestart -v
```

真实日志测试依赖本机日志。日志不存在或已经轮转时，相关测试会自动 skip；不要把这类 skip 误判成业务回归。

### 编译菜单栏 App

```bash
cd menuapp
./build.sh
open build/MaaNotify.app
```

在受限沙箱中直接运行 `swiftc` 可能因为 Swift 模块缓存目录不可写而失败。需要临时指定缓存目录时：

```bash
mkdir -p .tmp-swift-module-cache
swiftc -O -swift-version 5 -module-cache-path .tmp-swift-module-cache \
  -framework Cocoa -framework SwiftUI -o /tmp/MaaNotify \
  menuapp/MaaNotifyMenu.swift menuapp/SettingsView.swift menuapp/MenuPanelView.swift
rm -rf .tmp-swift-module-cache
```

不要提交 `.tmp-swift-module-cache`。

### 本地安装

```bash
./install_menuapp.sh
```

安装脚本会构建或使用 `menuapp/build/MaaNotify.app`，安装到 `~/Applications/MaaNotify.app`，并配置 LaunchAgent。它会保留已有用户配置和登录自启状态。

### 卸载

```bash
./uninstall_menuapp.sh
```

默认只移除 App、LaunchAgent 和运行进程，保留 `feed/state`。确认不再需要菜单栏版数据时才使用：

```bash
./uninstall_menuapp.sh --purge
```

### 打包

```bash
./menuapp/package.sh
```

产物位于 `dist/`：

```text
MaaNotify-<版本>.zip              # 手动安装包
MaaNotify-<版本>.dmg              # DMG 安装包
MaaNotify-<版本>-sparkle.zip      # Sparkle 自动更新包，只含 App
```

## 代码结构

| 文件 | 职责 |
| --- | --- |
| `maa_notify.py` | 配置、日志解析、状态机、通知、MAA / MaaEnd 控制和 CLI |
| `menuapp/MaaNotifyMenu.swift` | AppDelegate、菜单栏、目录授权、日志镜像、watcher 守护、设置读写 |
| `menuapp/SettingsView.swift` | 设置模型和 MAA / 终末地 / 通用设置界面 |
| `menuapp/MenuPanelView.swift` | 菜单栏下拉面板 |
| `menuapp/PlayCoverLauncher.swift` | PlayCover 游戏预启动和结束工具 |
| `menuapp/build.sh` | 编译菜单栏 App |
| `menuapp/package.sh` | 生成 ZIP、DMG 和 Sparkle 更新包 |
| `config.example.json` | 脱敏后的配置参考 |
| `tests/` | Python 单元测试和日志回放测试 |
| `scripts/` | Sparkle 密钥、appcast 和本地更新验证脚本 |
| `docs/` | MaaEnd、发布和兼容性说明 |
| `AGENTS.md` | 项目入口摘要、架构约定、维护不变量和详情文档路由 |

新增 Swift 文件时，必须把它加入 `menuapp/build.sh` 的 `swiftc` 文件列表。

## 运行架构

```text
MAA / MaaEnd
    │ 日志
    ▼
菜单栏 App：取得目录授权并镜像日志
    │ feed/
    ▼
Python watcher：解析日志、维护状态、生成报告、发送通知
    │ state.json / runs.jsonl
    ▼
菜单栏面板和设置窗口
```

MAA 运行在 App Sandbox 容器中。菜单栏 App 通过用户选择的目录取得 security-scoped bookmark，再把日志复制到 MaaNotify 的 `feed/`。Python 只读镜像目录，不要为了方便改成直接读取 MAA 容器，否则可能触发 TCC 权限问题。

watcher 的主要入口是：

```bash
/usr/bin/python3 -B \
  ~/Library/Application\ Support/MaaNotify/app/maa_notify.py \
  --config ~/Library/Application\ Support/MaaNotify/menuapp/config.json \
  --state-dir ~/Library/Application\ Support/MaaNotify/menuapp/state watch
```

主要运行逻辑在 `Watcher.tick` 和 `MaaEndWatcher`。新增自动操作时，必须同时考虑 dry-run、空闲保护、状态持久化、失败回退和日志记录。

## 配置维护规则

新增配置键时，至少同步检查：

1. `DEFAULT_CONFIG`；
2. `config.example.json`；
3. `menuapp/MaaNotifyMenu.swift` 的设置模型读写；
4. `ensureMenuConfig()` 的 policy 白名单；
5. `README.md` 或相关用户文档；
6. 相关测试。

约定：

- 只增键，不改变旧键语义；
- 自动控制 MAA / MaaEnd 的配置默认必须为 `false`；
- 所有外部副作用必须支持 `dry_run`；
- 不把真实 Webhook、secret 或个人路径写进仓库；
- `config.json` 已被 gitignore，示例文件只能使用 `REPLACE_ME`；
- 时间使用本地 naive `datetime`，持久化格式为 `%Y-%m-%dT%H:%M:%S`；
- 日志、注释和用户文案使用中文。

当前用户实际使用的配置不是仓库根目录的 `config.json`，而是：

```text
~/Library/Application Support/MaaNotify/app/config.json
~/Library/Application Support/MaaNotify/menuapp/config.json
```

菜单栏 App 启动时会把 App 包内的 `maa_notify.py` 同步到 App Support，保证 Sparkle 更新后 Python 运行时也更新。

## 状态和运行数据

```text
~/Library/Logs/MaaNotify/maa-notify.log
~/Library/Application Support/MaaNotify/menuapp/watcher.log
~/Library/Application Support/MaaNotify/menuapp/status.json
~/Library/Application Support/MaaNotify/menuapp/settings.json
~/Library/Application Support/MaaNotify/menuapp/state/state.json
~/Library/Application Support/MaaNotify/menuapp/state/state-maaend.json
~/Library/Application Support/MaaNotify/menuapp/state/runs.jsonl
~/Library/Application Support/MaaNotify/feed/
```

处理状态时要使用 `load_state` 的默认值合并旧文件，保持旧版本用户升级后的兼容性。

## CLI 与排查

只检查，不操作 MAA：

```bash
python3 maa_notify.py --config config.json status --json
python3 maa_notify.py --config config.json doctor
python3 maa_notify.py --config config.json restart-maa --dry-run
python3 maa_notify.py --config config.json maaend-update --check --json
```

常用命令包括：`watch`、`status`、`replay`、`report`、`schedule`、`sync-maa-schedule`、`sync-maaend-schedule`、`test`、`restart-maa`、`maaend-update`、`wake` 和 `doctor`。

真正重启 MAA 或安装 MaaEnd 更新前，先使用 `--dry-run` 或 `--check` 验证目标和配置。

本地验证 Sparkle 自动更新，不会替换已安装 App：

```bash
./scripts/test-sparkle-update.sh
```

## 发布流程

1. 按 [docs/versioning.md](docs/versioning.md) 修改根目录 `VERSION`；
2. 同步更新用户可见的 `README.md`、`CHANGELOG.md` 和必要的 `AGENTS.md`；
3. 运行完整测试；
4. 编译并手动检查设置窗口和菜单栏面板；
5. 运行 `./menuapp/package.sh` 检查本地产物；
6. 合并到 `main` 后由 GitHub Actions 构建 Release。

Sparkle 发布注意事项：

- `CFBundleVersion` 必须单调递增；
- `menuapp/Info.plist` 中的 EdDSA 公钥不能随意更换；
- GitHub Secret 名称为 `SPARKLE_ED_PRIVATE_KEY`；
- 每个 Release 需要上传同名 `appcast.xml`；
- 1.2.0 及更早用户必须手动安装一次 1.2.1+ 才能进入自动更新链；
- 不要重新生成正式签名密钥。

## 分支和提交

推荐使用以下分支前缀：

```text
codex/       # Codex 或协作者的工作分支
feat/        # 新功能
fix/         # 缺陷修复
docs/        # 文档
chore/       # CI、构建和杂项
```

一个 PR 尽量只做一件事。提交信息和 PR 标题、描述使用简体中文；功能改动补测试，配置结构变化同步文档。

## 相关文档

- [项目地图与维护约定](AGENTS.md)
- [贡献指南](CONTRIBUTING.md)
- [更新日志](CHANGELOG.md)
- [版本管理规则](docs/versioning.md)
- [MaaEnd 自动更新](docs/maaend-app-update.md)
- [MaaEnd 定时同步注意事项](docs/maaend-schedule-pitfall.md)
- [MaaEnd 验证清单](docs/maaend-verify.md)

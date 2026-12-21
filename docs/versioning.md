# 版本管理规则

本文件是 MaaNotify 版本号与发布流程的唯一规则来源。`CHANGELOG.md` 记录历史，
`README.md` 面向用户，`README-DEVELOPMENT.md` 和 `AGENTS.md` 面向开发与协作者。

## 1. 版本号怎么升

格式：`MAJOR.MINOR.PATCH`，例如 `1.2.2`。

| 变更类型 | 升级位 | 示例 |
|---|---|---|
| 小功能迭代、常规修复、UI/菜单调整、测试/CI 修复 | **PATCH（最后一位）** | `1.2.1` → `1.2.2` |
| 新增兼容或较大功能（例如新增 MaaEnd / MXU 兼容、较大的架构调整） | **MINOR（中间位）** | `1.2.x` → `1.3.0` |
| 破坏性变更，或维护者明确要求 | **MAJOR（第一位）** | `1.x.x` → `2.0.0` |

补充规则：

- **默认只升最后一位**。不确定时按 PATCH 处理。
- 中间位只给“新兼容 / 较大功能”，不要因为一次普通功能迭代就升。
- 第一位除非维护者明确要求，否则**永远不动**。
- 不跳号，不为了“好看”补空版本。
- 纯文档、注释、开发脚本、CI 配置变更不单独发版；随下一次代码发布一起带走。

### 什么算“较大功能”

- 新增一个可监控的项目或平台（例如 MaaEnd / MXU）；
- 改变核心交互模型（例如设置窗口从单页改为分 Tab，并伴随新的配置结构）；
- 需要用户迁移配置/状态结构的变更；
- 维护者明确指定为 MINOR 的功能。

普通按钮、菜单、提示文案、单个 bug、单个字段、测试修复，都算 PATCH。

## 2. 版本历史中的特殊节点

### 1.1.0 没有 GitHub Release

1.1.0 的代码提交存在（`v1.1.0` tag），但当时的发布 workflow 失败，未生成
GitHub Release。相关功能随后包含在 1.2.0 中。这是历史事实，不再补发一个
“今天的 1.1.0 Release”，避免旧版本被 GitHub 排到发布列表最上面。

### 1.3.0 曾被撤回，现允许复用

1.3.0 曾短暂发布，因当时内容仍属于 1.2.x 的小功能迭代而删除 Release/tag，
重新发布为 1.2.1。维护者已确认（2026-12-21）：**1.3.0 版本号可以复用**，
自随机拉起功能起正式启用 1.3.0，旧 tag 不存在冲突。

## 3. 发布流程

1. 确认变更类型，按上面的表决定版本号。
2. 修改根目录 `VERSION`。
3. 在 `CHANGELOG.md` 顶部增加该版本条目。
4. 新增 `docs/release-notes-<版本>.md`，CI 会优先用它作为 GitHub Release 正文。
5. 更新 README / AGENTS 中与当前版本相关的引用。
6. 本地验证：

   ```bash
   PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -m unittest discover -s tests -v
   ./menuapp/build.sh
   ./scripts/test-sparkle-update.sh
   ```

7. 提交并推送 `main`。CI 会构建 zip/dmg/Sparkle 更新包、生成 `appcast.xml`
   并创建 GitHub Release。纯文档变更会自动跳过发布。
8. 发布后检查 Release 资产和 `latest/download/appcast.xml`，确认版本号、签名、
   Sparkle 更新包都正确。

## 4. Sparkle 版本号

`CFBundleVersion` 由 `VERSION` 自动计算：

```text
MAJOR * 10000 + MINOR * 100 + PATCH
```

例如：`1.2.2 → 10202`，`1.3.0 → 10300`。它必须严格递增，否则 Sparkle 不会更新。
不要手动改 `CFBundleVersion`，统一走 `menuapp/build.sh`。

## 5. 发布前检查清单

- [ ] `VERSION` 已按规则修改，且比上一个发布版本大；
- [ ] `CHANGELOG.md` 有对应条目；
- [ ] `docs/release-notes-<版本>.md` 存在；
- [ ] 全量 Python 测试通过；
- [ ] Swift App 编译、签名通过；
- [ ] `SPARKLE_ED_PRIVATE_KEY` 仍是仓库级 Secret；
- [ ] 没有把 `config.json`、Webhook、私钥、个人绝对路径带进包；
- [ ] 发布后 Sparkle appcast 可访问、EdDSA 签名可验证。

## 6. 相关文件

- `CHANGELOG.md`：版本历史与升级说明；
- `docs/release-notes-*.md`：GitHub Release 正文；
- `.github/workflows/release.yml`：构建与发布；
- `menuapp/build.sh`：计算 `CFBundleVersion`；
- `scripts/test-sparkle-update.sh`：本地验证自动更新链路。

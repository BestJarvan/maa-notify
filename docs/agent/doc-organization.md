# 文档组织：入口摘要 + 微型 RAG

> 何时读：新增或拆分文档、调整 `AGENTS.md` 的结构、给 `docs/agent/` 加详情文件时。
> 什么时候不用读：日常改代码、查符号或排查问题时（按 `AGENTS.md` 第 11 节的文档索引直接读对应文件）。
> 关键词：微型 RAG、入口摘要、唯一事实来源、AGENTS.md、docs/agent、详情路由表、何时读、关键词、最后核对版本、32 KB。
> 最后核对版本：1.2.5（2026-12-21）

## 结论 / 规则

- `AGENTS.md` 只放**入口摘要和路由**：项目是什么、快速命令、全局不变量、接口总览、
  故障速查。它应保持短小，详情放入按主题拆分的文档。
- 体积控制：`AGENTS.md` 全文**控制在 32 KB 以内**；某节超过约 60 行，或全文超过 32 KB 时，
  把该节的长流程、长清单、版本细节、排障案例移到 `docs/agent/<主题>.md`，
  `AGENTS.md` 只留 3~8 行摘要 + 链接 + 关键词。
- 会变动的数字（测试数、版本号、日期、build 号、文件体积）只写在对应的唯一事实来源里，
  不要在多处重复：
  - 测试数：`docs/agent/testing.md` 正文一处；
  - 当前版本、发布内容、发布状态：`docs/agent/release.md`；版本号本身以 `VERSION` 为准；
  - 详情文件头部的 `最后核对版本` 只在真正核对该文件时才改，发版时不必逐个更新。
- 唯一事实来源：改细节改对应的详情文件；只有全局约定、开工清单、文档索引变化时才改
  `AGENTS.md`。

## 详情路由表

`docs/agent/` 下每个文件是一个**微型 RAG 单元**。新增详情文件时要同时登记到本表和
`AGENTS.md` 第 11 节的文档索引。

| 主题 | 详情文件 | 什么时候读 | 关键词 |
|---|---|---|---|
| 文档组织约定 | 本文件 | 新增/拆分文档时 | 微型 RAG、入口摘要、唯一事实来源 |
| 符号速查 | `symbols.md` | 找函数 / 改代码入口时 | DEFAULT_CONFIG、GuiTail、Watcher、MaaEndWatcher |
| 关键流程 | `flows.md` | 改状态机 / 启动 / 更新重启时 | 单实例、tick、Run、_finalize、pending_restart |
| 配置 | `config.md` | 加配置键 / 排查设置不生效 | DEFAULT_CONFIG、ensureMenuConfig、policy、MAA_NOTIFY_ |
| 状态与数据 | `state.md` | 查 state 文件 / 持久化字段 | state.json、runs.jsonl、handled_slots、兼容 |
| 测试 | `testing.md` | 跑测试 / CI 失败 / 加测试 | unittest、TestRealLogs、test-sparkle-update.sh |
| 发布 | `release.md` | 发版 / 查发布内容 / Release 问题 | VERSION、package.sh、appcast.xml、Sparkle |
| 已知坑 | `pitfalls.md` | 线上异常 / 评估风险 | TCC、锁屏、direct、PlayCover、测试隔离 |

## 详情文件的写法

- 一个主题一个文件，文件名英文小写连字符，如 `docs/agent/log-rotation.md`；
- 文件开头 3~5 行写清：`何时读`、`什么时候不用读`、`关键词`（中文、英文、
  报错原文、节点名、日志片段都能命中）、`最后核对版本`；
- 正文只写该主题的事实、流程、命令、排障步骤和测试名，不重复 `AGENTS.md` 的全局约定；
- 用相对链接互相引用（`../maaend-log-notes.md`）。

## 检索方式

先看 `AGENTS.md` 和它的文档索引，再按任务关键词或报错选择相关文件；复杂任务可以同时
读取多个详情文件，不要求机械限制数量。

## 详情文件模板

```markdown
# <主题>

> 何时读：<具体场景>
> 什么时候不用读：<可选>
> 关键词：<中文 / English / 报错原文 / 节点名>
> 最后核对版本：1.2.x（YYYY-MM-DD）

## 结论 / 规则
...
## 流程 / 排障步骤
...
## 相关测试
...
```

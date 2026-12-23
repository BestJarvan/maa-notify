<div align="center">

<img src="docs/images/readme-hero.webp" alt="MaaNotify 菜单栏界面预览" width="100%">

<img src="docs/images/maa-notify-icon.png" width="88" alt="MaaNotify 图标">

# MaaNotify

**让 MAA 在 Mac 上按计划运行，并把结果发到你的手机。**

<p>
  <img alt="macOS" src="https://img.shields.io/badge/macOS-13%2B-111111?logo=apple&logoColor=white">
  <img alt="版本" src="https://img.shields.io/badge/版本-1.2.5-2ea44f">
  <img alt="License" src="https://img.shields.io/badge/License-MIT-blue">
  <a href="https://github.com/BestJarvan/maa-notify/releases/latest"><img alt="Release" src="https://img.shields.io/github/v/release/BestJarvan/maa-notify?label=release"></a>
</p>

<p>
  <a href="#三分钟开始使用">三分钟开始使用</a> ·
  <a href="#配置消息推送可选">消息推送</a> ·
  <a href="#使用终末地maaend">终末地</a> ·
  <a href="#遇到问题">遇到问题</a>
</p>

</div>

---

## MaaNotify 是什么

MaaNotify 是一个运行在 macOS 菜单栏里的小工具。它读取 MAA（明日方舟助手）的运行日志，告诉你每个任务是否成功；也可以在指定时间拉起 MAA、运行结束后退出，并把结果推送到手机。

它不会代替 MAA 执行任务，也不是云端托管服务。MAA 仍然负责具体的任务和应用内设置，MaaNotify 负责“定时启动、观察结果、提醒你”。

支持：

- MAA；
- 终末地助手 MaaEnd / MXU；
- 飞书 / Lark、钉钉、企业微信、Bark 和通用 Webhook；
- MAA 版本变化和资源更新提醒；
- 屏幕唤醒和运行期间防止显示器睡眠。

默认情况下，MaaNotify 只读日志，不会启动、退出或重启 MAA。所有自动操作都需要你在设置中主动打开。

## 使用前确认

请先确认：

- Mac 系统为 macOS 13 或更高版本；
- MAA 或 MaaEnd 已经安装，并且你单独运行过一次；
- Mac 在任务时间不能进入系统睡眠。锁屏可以运行，但“睡眠唤醒”目前不支持；
- 如果任务需要截图或识别，显示器不能处于睡眠状态。MaaNotify 可以帮助唤醒显示器，但不会替你解锁 Mac；
- MAA 的定时任务仍然由 MAA 自己管理，除非你在 MaaNotify 里明确启用自动启停。

## 三分钟开始使用

### 1. 下载并安装

打开 [最新版本下载页](https://github.com/BestJarvan/maa-notify/releases/latest)，下载带有 `.dmg` 的文件，例如 `MaaNotify-1.2.5.dmg`。

1. 双击打开 DMG；
2. 双击里面的“安装.command”；
3. 如果 macOS 提示“无法验证开发者”，请右键“安装.command”并选择“打开”，或到“系统设置 → 隐私与安全性”允许本次打开；
4. 安装完成后，查看屏幕右上角菜单栏，找到 MaaNotify 图标。

MaaNotify 没有 Apple 开发者签名和公证，因此第一次安装时出现安全提示是正常的。

也可以下载 ZIP，解压后双击文件夹里的“安装.command”。不需要打开终端，也不需要安装 Python 或 Xcode。

### 2. 第一次打开时选择 MAA 目录

第一次启动会弹出目录选择框，请选择 **MAA 的 Data 目录**，不要选择 `/Applications/MAA.app` 本身。

一般默认目录是：

```text
~/Library/Containers/com.hguandl.MeoAsstMac/Data
```

在目录选择框中：

1. 按 `Command + Shift + G`；
2. 粘贴上面的路径并回车；
3. 点击“使用此目录”。

如果你安装 MAA 时修改过数据目录，请选择实际使用的 Data 目录。MaaNotify 只读取你选择的目录，不需要给 Python 或终端开启“完全磁盘访问权限”。

### 3. 先保持默认设置测试

打开菜单栏图标，进入“设置…”：

1. 确认 MAA 已启用；
2. 确认能看到 MAA 的目录和定时；
3. 暂时不要打开“到点前自动拉起”或“运行结束后自动退出”；
4. 点击“保存并应用”；
5. 手动运行一次 MAA，确认菜单栏中的状态和上次运行结果会更新。

这一步只验证日志读取是否正常，不会改变 MAA 的运行方式。

### 4. 需要时再开启自动启停

进入“设置… → 通用设置”：

- “到点前自动拉起”：MaaNotify 会在任务时间前启动已安装的 MAA；
- “运行结束后自动退出”：本次任务完成并发送报告后，等待设定秒数再退出 MAA；
- “提前几分钟拉起”：默认提前 5 分钟；
- “报告发送后多少秒退出”：默认等待 60 秒。

第一次使用建议只打开一个开关，观察一天后再打开另一个。自动操作默认关闭，避免误操作正在运行的任务。

## 设置定时

MAA 的定时有两种来源：

- **读取 MAA 自己的定时**：MaaNotify 可以显示 MAA 当前的定时，并按它进行监控；
- **由 MaaNotify 管理定时**：在 MAA 页面添加时间，再点击“写入 MAA 定时…”，工具会把时间写回 MAA。

通常不需要手动编辑配置文件。设置时间后点击“保存并应用”，再按页面提示同步即可。

### 随机拉起（可选）

MAA 定时卡片和终末地监控定时卡片里各有一个「随机拉起」开关，默认关闭：

- 开启后，每个定时点当天会在**前后 30 分钟**内随机一个时间执行（例如定时 07:00，实际在 06:30–07:30 之间随机）；多个定时点各自独立随机；
- 同一天的随机时间保持稳定，重启 MaaNotify 不会重新随机；
- MAA：随机时间会在 MAA 未运行时自动写入 MAA 的定时（写入前自动备份，失败自动回滚）；MAA 正在运行时不会写入，稍后自动重试；关闭开关后恢复原来的固定时间；
- MaaEnd：「到点直接触发（direct）」由 MaaNotify 按随机时间直接触发，不修改 MaaEnd 配置；「到点前拉起（launch）」会在 MaaEnd 空闲时自动把随机时间同步到 MaaEnd；「只监控（monitor）」模式下不可用；
- 自动拉起、屏幕唤醒、游戏预启动和漏跑判定都会跟随随机后的实际时间；菜单栏面板和 `status` 显示的也是当天生效的时间。

注意：MaaNotify 只能在 Mac 处于唤醒状态时工作。合盖、系统睡眠或电量策略可能导致任务不启动。

## 配置消息推送（可选）

不配置机器人也能使用：菜单栏状态、运行结果和历史记录仍然有效，只是不会发消息。

### 常用配置流程

1. 在飞书、钉钉、企业微信、Bark 等服务中创建机器人，复制 Webhook 地址；
2. 打开“设置… → 通用设置”；
3. 选择机器人类型，粘贴 Webhook；
4. 点击“发送测试消息”；
5. 确认手机收到测试消息后，点击“保存并应用”。

支持的类型：

| 类型 | 适合谁 |
| --- | --- |
| 飞书 / Lark | 希望收到卡片样式结果的人；支持关键词和签名 |
| 钉钉 | 使用钉钉群机器人；支持加签 |
| 企业微信 | 使用企业微信群机器人 |
| Bark | 使用 iPhone Bark 接收推送 |
| 通用 Webhook | 需要接入自己的服务或自动化平台 |

Webhook、密钥和配置只保存在本机，不会上传到 MaaNotify。Webhook 输入框默认会隐藏内容，点击小眼睛即可查看或修改。

默认会推送成功、部分失败、漏跑和更新提醒。想关闭某类消息时，再编辑本机配置中的对应选项；普通用户一般不需要改这些内容。

## 菜单栏里能看到什么

打开 MaaNotify 菜单栏面板，可以看到：

- MAA 或 MaaEnd 当前是否正在运行；
- 当前监控的定时；
- 最近一次运行结果；
- 是否出现错误；
- “设置…”和“检查更新…”入口。

任务报告会区分成功、失败、重试后恢复、未执行、超时和取消。失败原因会尽量从 MAA 日志中提取，具体内容取决于 MAA 实际写入的日志。如果刷理智卡在当天未开放的关卡，报告会显示「关卡今日未开放」，并建议在 MAA 中启用「备选关卡」或按开放日设置「周计划」。若 MAA 把一场都没打的刷理智也报成完成，报告会标记为「未实际作战」；无法映射的失败原因只显示「未识别到具体原因（详见日志）」，不直接透出内部日志文本。

## 使用终末地（MaaEnd）

MaaNotify 可以单独监控 MaaEnd，也可以和 MAA 同时监控。

### 基本设置

打开“设置…”，启用“终末地（MaaEnd）”后：

1. 选择 MXU 中已经存在的实例，例如“全套日常”；
2. 添加 MaaNotify 要监控的时间；
3. 选择运行方式；
4. 点击“保存并应用”。

三种运行方式的区别：

| 方式 | 什么时候用 | MaaNotify 会做什么 |
| --- | --- | --- |
| 到点前拉起（launch） | 推荐先用这个；希望由 MaaEnd 自己的定时开始任务 | 提前打开 MaaEnd，任务仍由 MaaEnd 内的定时策略触发 |
| 到点直接触发（direct） | MaaEnd 应用内定时不可靠，或需要锁屏时也触发 | 到点后用直接启动方式重开 MaaEnd 并开始任务；每个定时只触发一次 |
| 只监控（monitor） | MaaEnd 已经常驻或由其他工具启动 | 不启动 MaaEnd，只读取和记录运行结果 |

### launch 模式必须同步定时

如果选择“到点前拉起（launch）”，添加时间后还要点击“同步到 MaaEnd…”。这会把定时写入选定实例的“定时执行”策略，并重启一次 MaaEnd。

不做同步时，MaaNotify 可能会提前打开 MaaEnd，但 MaaEnd 不会在整点自动开始任务。

如果你不想让 MaaNotify 修改 MaaEnd 的定时，选择“direct”或“monitor”。

开启「随机拉起」后，launch 模式会由 MaaNotify 每天自动把随机时间同步到 MaaEnd（仅在 MaaEnd 空闲时），不需要再手动点“同步到 MaaEnd…”。

### MaaEnd 自动更新

MaaEnd / MXU 下载好的新版 DMG 可以由 MaaNotify 自动安装，但默认关闭。开启前请确认：

- MaaEnd 当前没有运行；
- 你允许工具替换 `/Applications/MaaEnd.app`；
- 电脑有足够的磁盘空间。

自动更新会先备份旧版本，替换失败时尝试回滚。它只处理 MXU 已经下载好的 DMG，不会自行联网查找版本。

## 更新 MaaNotify

MaaNotify 内置自动更新：默认每天检查一次，发现新版本后自动下载、验证、安装并重启 MaaNotify。配置、目录授权、历史记录不会因为更新丢失。

也可以手动检查：菜单栏图标 →“设置…”→“检查更新…”。

1.2.0 及更早版本没有自动更新功能，需要从 [Releases](https://github.com/BestJarvan/maa-notify/releases/latest) 手动安装一次 1.2.1 或更高版本；之后才能使用自动更新。

### MAA 更新后要不要重启

MAA 的新版本有时要重启 MAA 才会生效。MaaNotify 默认不会自动重启 MAA。你可以在“通用设置”打开“MAA 有新版本时自动重启”：

- 只在没有正在跟踪的任务时执行；
- 会先等待一段时间，让 MAA 完成下载；
- 如果已开启“运行结束后自动退出”，通常不需要再开启这一项；
- MaaNotify 没有跟踪到的手动任务不在保护范围内。

不想让 MAA 被自动操作，就保持关闭。

## 屏幕唤醒和锁屏

“通用设置”里的“唤醒屏幕”和“运行期间保持唤醒”默认开启：

- 任务开始前会尝试唤醒显示器；
- 运行期间防止显示器再次睡眠；
- 锁屏但系统没有睡眠时，任务仍可运行；
- 不会解锁 Mac；
- Mac 已经进入系统睡眠时，后台程序不会继续执行。

可以点击设置里的“测试唤醒屏幕”确认当前 Mac 的电源状态。

## 遇到问题

### 菜单栏没有图标

先确认 MaaNotify 已安装到“应用程序”或用户的 `Applications` 文件夹，并重新登录一次 macOS。仍然没有图标时，可以重新运行 DMG 里的“安装.command”。

### 一直提示重新选择 MAA 目录

这是 macOS 的目录授权失效了。重新打开设置，选择 MAA 的 Data 目录：

```text
~/Library/Containers/com.hguandl.MeoAsstMac/Data
```

不要选择 `MAA.app`，也不要只选择 `debug` 文件夹。

### 菜单栏显示“没有运行结果”

请依次确认：

1. MAA 或 MaaEnd 确实运行过任务；
2. 选择的目录是对应程序的 Data 目录；
3. 在设置中启用了正确的项目；
4. 任务期间 Mac 没有睡眠。

### 没有收到推送

- 先在“通用设置”点击“发送测试消息”；
- 确认 Webhook 没有复制多余空格；
- 确认机器人没有被平台禁用；
- 确认推送开关没有关闭；
- 如果测试消息也失败，打开下面的日志文件查看最后几十行。

### 显示器黑屏后任务失败

在“通用设置”确认“唤醒屏幕”和“运行期间保持唤醒”已打开。锁屏本身不是问题，但系统睡眠、合盖和某些电源策略会阻止后台任务。MaaNotify 不会解锁 Mac，也不能从系统睡眠中唤醒电脑。

### 自动启动或自动退出没有生效

- 确认对应开关已打开并点击“保存并应用”；
- 确认设置的时间属于当前启用的项目；
- 确认 Mac 在时间点没有睡眠；
- MAA 的应用路径通常应为 `/Applications/MAA.app`，MaaEnd 通常应为 `/Applications/MaaEnd.app`；
- 关闭后重新打开一次 MaaNotify，再观察菜单栏状态。

### 查看日志

如果需要把问题发给维护者，请附上相关时间点和日志末尾内容。日志默认在：

```text
~/Library/Application Support/MaaNotify/menuapp/watcher.log
```

不要把 Webhook、secret 或完整配置文件直接发到公开 issue 中。

## 隐私和权限

- MaaNotify 只读取你选择的 MAA Data 目录；
- Python 读取的是 MaaNotify 自己的日志镜像，不需要“完全磁盘访问权限”；
- Webhook、secret 和运行记录保存在本机；
- 配置文件权限为仅当前用户可读写；
- 只有配置了机器人时，MaaNotify 才会向对应 Webhook 发送消息；
- MaaNotify 不修改 MAA 的文件。开启自动启停、MAA 更新后自动重启或 MaaEnd 自动更新后，才会执行对应的系统操作。

## 卸载

在项目目录或安装包中运行：

```bash
./uninstall_menuapp.sh
```

卸载脚本会移除 MaaNotify 应用和登录启动项。若你希望保留历史记录、配置和目录授权，请不要手动删除下面的文件夹：

```text
~/Library/Application Support/MaaNotify/
```

如果确认不再需要历史记录和配置，再删除这个文件夹即可。

## 开发与维护

普通用户不需要阅读开发文档。需要修改代码、运行测试、构建 App、发布版本或维护配置时，请看 [README-DEVELOPMENT.md](README-DEVELOPMENT.md)。

## License

[MIT](LICENSE) © 2026 BestJarvan

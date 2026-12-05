import AppKit
import Combine
import SwiftUI

struct IconOption: Identifiable {
    let id: String
    let title: String
}

let kIconOptions: [IconOption] = [
    IconOption(id: "antenna", title: "天线（默认）"),
    IconOption(id: "gamecontroller", title: "手柄"),
    IconOption(id: "shield.lefthalf.filled", title: "盾牌"),
    IconOption(id: "bolt.horizontal.circle", title: "闪电"),
    IconOption(id: "waveform", title: "波形"),
    IconOption(id: "text", title: "MAA 文字"),
    IconOption(id: "maa", title: "MAA App 图标"),
]

final class SettingsModel: ObservableObject {
    @Published var provider: String
    @Published var webhook: String
    @Published var secret: String
    @Published var keyword: String
    @Published var autoStart: Bool
    @Published var autoQuit: Bool
    @Published var leadMinutes: Int
    @Published var quitDelay: Int
    @Published var icon: String
    @Published var launchAtLogin: Bool
    @Published var scheduleTimes: [String]
    @Published var maaEnabled: Bool
    @Published var maaendEnabled: Bool
    @Published var maaendInstance: String
    @Published var maaendStartMode: String
    @Published var maaendScheduleTimes: [String]
    @Published var instances: [String]
    @Published var maaSchedule: String
    @Published var folderPath: String
    @Published var status: String
    @Published var testing: Bool

    init(
        provider: String,
        webhook: String,
        secret: String,
        keyword: String,
        autoStart: Bool,
        autoQuit: Bool,
        leadMinutes: Int,
        quitDelay: Int,
        icon: String,
        launchAtLogin: Bool,
        scheduleTimes: [String],
        maaEnabled: Bool,
        maaendEnabled: Bool,
        maaendInstance: String,
        maaendStartMode: String,
        maaendScheduleTimes: [String],
        instances: [String],
        maaSchedule: String,
        folderPath: String,
        status: String
    ) {
        self.provider = provider
        self.webhook = webhook
        self.secret = secret
        self.keyword = keyword
        self.autoStart = autoStart
        self.autoQuit = autoQuit
        self.leadMinutes = leadMinutes
        self.quitDelay = quitDelay
        self.icon = icon
        self.launchAtLogin = launchAtLogin
        self.scheduleTimes = scheduleTimes
        self.maaEnabled = maaEnabled
        self.maaendEnabled = maaendEnabled
        self.maaendInstance = maaendInstance
        self.maaendStartMode = maaendStartMode
        self.maaendScheduleTimes = maaendScheduleTimes
        self.instances = instances
        self.maaSchedule = maaSchedule
        self.folderPath = folderPath
        self.status = status
        self.testing = false
    }

    var isWebhookConfigured: Bool {
        let value = webhook.trimmingCharacters(in: .whitespacesAndNewlines)
        return !value.isEmpty && !value.contains("REPLACE_ME")
    }

    var needsSetup: Bool {
        maaEnabled && folderPath.isEmpty
    }
}

struct SettingsActions {
    let save: () -> Void
    let test: () -> Void
    let chooseFolder: () -> Void
    let applyFolder: () -> Void
    let testWake: () -> Void
    let syncMaaEnd: () -> Void
    let readMAA: () -> Void
    let syncMAA: () -> Void
    let refreshSchedule: () -> Void
    let startMAA: () -> Void
    let quitMAA: () -> Void
    let openAdvanced: () -> Void
    let close: () -> Void
}

struct SettingsView: View {
    @ObservedObject var model: SettingsModel
    let actions: SettingsActions

    var body: some View {
        VStack(spacing: 0) {
            header
            Divider()
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    if model.needsSetup {
                        onboarding
                    } else if !model.isWebhookConfigured {
                        optionalNotificationBanner
                    }
                    projectsCard
                    feishuCard
                    scheduleCard
                    if model.maaEnabled {
                        maaCard
                    }
                    maaEndCard
                    appearanceCard
                    HStack {
                        Text(model.status)
                            .font(.caption)
                            .foregroundStyle(.secondary)
                            .lineLimit(2)
                        Spacer()
                        Button("高级配置（JSON）") { actions.openAdvanced() }
                            .buttonStyle(.link)
                    }
                }
                .padding(18)
            }
            Divider()
            footer
        }
        .frame(width: 600, height: 820)
    }

    private var header: some View {
        HStack(spacing: 12) {
            Image(systemName: "antenna.radiowaves.left.and.right")
                .font(.title2)
                .foregroundStyle(.tint)
            VStack(alignment: .leading, spacing: 3) {
                Text("MAA / 终末地状态监控").font(.title2.bold())
                Text("配置保存在本机，Webhook 不会上传。")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            Spacer()
        }
        .padding(18)
    }

    private var onboarding: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("开始监控").font(.headline)
            if model.maaEnabled {
                step(1, "选择 MAA 的 Data 目录", done: !model.folderPath.isEmpty)
            } else {
                step(1, "确认终末地实例", done: !model.maaendInstance.isEmpty)
            }
            step(2, "消息机器人（可选）", done: model.isWebhookConfigured)
            step(3, "需要推送时再发送测试消息", done: false)
            Text("不填机器人也能正常监控、记录历史和更新菜单，只是收不到推送。支持飞书 / 通用 Webhook / Bark / 钉钉 / 企业微信。")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.accentColor.opacity(0.08))
        .cornerRadius(10)
    }

    private var optionalNotificationBanner: some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: "bell.slash")
                .foregroundStyle(.secondary)
            VStack(alignment: .leading, spacing: 3) {
                Text("未配置消息机器人")
                    .font(.callout).fontWeight(.medium)
                Text("监控、菜单状态和历史记录仍然可用；只跳过消息推送。需要时在下方填写 Webhook 即可。")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.secondary.opacity(0.08))
        .cornerRadius(10)
    }

    private func step(_ number: Int, _ text: String, done: Bool) -> some View {
        HStack(spacing: 8) {
            Image(systemName: done ? "checkmark.circle.fill" : "\(number).circle")
                .foregroundStyle(done ? .green : .secondary)
            Text(text).font(.callout)
        }
    }

    private var projectsCard: some View {
        card("监控项目") {
            Toggle("MAA（明日方舟）", isOn: $model.maaEnabled)
            Toggle("终末地（MaaEnd）", isOn: $model.maaendEnabled)
            Text("可以只开一个，也可以同时监控。改动后点“保存并应用”会重启解析进程。")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
    }

    private var maaEndCard: some View {
        card("终末地（MaaEnd）") {
            Text("日志直接读取 ~/Library/Application Support/MXU/debug，不需要完全磁盘访问权限。")
                .font(.caption)
                .foregroundStyle(.secondary)

            Picker("监控实例", selection: $model.maaendInstance) {
                if !model.instances.contains(model.maaendInstance) {
                    Text(model.maaendInstance.isEmpty ? "未找到实例" : model.maaendInstance)
                        .tag(model.maaendInstance)
                }
                ForEach(model.instances, id: \.self) { name in
                    Text(name).tag(name)
                }
            }
            .pickerStyle(.menu)

            Picker("定时归属", selection: $model.maaendStartMode) {
                Text("到点前拉起（推荐，需同步定时）").tag("launch")
                Text("只监控（MaaEnd 常驻/自启）").tag("monitor")
            }
            .pickerStyle(.menu)

            Text("监控定时").font(.subheadline).fontWeight(.medium)
            ForEach(Array(model.maaendScheduleTimes.enumerated()), id: \.offset) { index, _ in
                HStack(spacing: 8) {
                    TimePickerField(value: Binding(
                        get: {
                            model.maaendScheduleTimes.indices.contains(index)
                                ? model.maaendScheduleTimes[index]
                                : "00:00"
                        },
                        set: { value in
                            if model.maaendScheduleTimes.indices.contains(index) {
                                model.maaendScheduleTimes[index] = value
                            }
                        }
                    ))
                    Button {
                        if model.maaendScheduleTimes.indices.contains(index) {
                            model.maaendScheduleTimes.remove(at: index)
                        }
                    } label: {
                        Image(systemName: "minus.circle")
                    }
                    .buttonStyle(.borderless)
                    .foregroundStyle(.red)
                    Spacer()
                }
            }
            HStack {
                Button("添加时间") {
                    model.maaendScheduleTimes.append("07:05")
                }
                Spacer()
                Button("同步到 MaaEnd…") { actions.syncMaaEnd() }
                    .disabled(model.maaendScheduleTimes.isEmpty)
                Button("测试唤醒屏幕") { actions.testWake() }
            }
            Text("“到点前拉起”只负责在定时前打开 MaaEnd，真正开始任务仍由 MaaEnd 的定时策略触发，所以设好时间后必须点一次“同步到 MaaEnd”。提前量沿用全局设置（当前提前 \(model.leadMinutes) 分钟）。MaaEnd 已在运行时不会重复拉起。")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
        .disabled(!model.maaendEnabled)
        .opacity(model.maaendEnabled ? 1 : 0.55)
    }

    private var feishuCard: some View {
        card("消息机器人") {
            Text("机器人可选：不填写也能监控，只是不会发送通知。")
                .font(.caption)
                .foregroundStyle(.secondary)
            Picker("机器人类型", selection: $model.provider) {
                Text("飞书 / Lark").tag("feishu")
                Text("通用 Webhook").tag("generic")
                Text("Bark").tag("bark")
                Text("钉钉").tag("dingtalk")
                Text("企业微信").tag("wecom")
            }
            .pickerStyle(.menu)
            SecretInput(
                placeholder: "Webhook 地址",
                emptyText: "未填写（不会推送）",
                text: $model.webhook
            )
            SecretInput(
                placeholder: "签名密钥（飞书/钉钉，可选）",
                emptyText: "未填写（可选）",
                text: $model.secret
            )
            TextField("自定义关键词（可选）", text: $model.keyword)
                .textFieldStyle(.roundedBorder)
            Text("Webhook 默认固定显示 10 个圆点，点眼睛或字段可查看/编辑完整内容。")
                .font(.caption2)
                .foregroundStyle(.secondary)
            HStack {
                Button(model.testing ? "发送中…" : "发送测试消息") { actions.test() }
                    .disabled(model.testing || !model.isWebhookConfigured)
                if model.testing {
                    ProgressView().controlSize(.small)
                }
                Spacer()
            }
        }
    }

    private var scheduleCard: some View {
        card("MAA 定时与自动启停") {
            Text("监控定时").font(.subheadline).fontWeight(.medium)
            ForEach(Array(model.scheduleTimes.enumerated()), id: \.offset) { index, _ in
                HStack(spacing: 8) {
                    TimePickerField(value: Binding(
                        get: { model.scheduleTimes.indices.contains(index) ? model.scheduleTimes[index] : "00:00" },
                        set: { value in
                            if model.scheduleTimes.indices.contains(index) {
                                model.scheduleTimes[index] = value
                            }
                        }
                    ))
                    Button {
                        if model.scheduleTimes.indices.contains(index) {
                            model.scheduleTimes.remove(at: index)
                        }
                    } label: {
                        Image(systemName: "minus.circle")
                    }
                    .buttonStyle(.borderless)
                    .foregroundStyle(.red)
                    Spacer()
                }
            }
            HStack {
                Button("添加时间") {
                    model.scheduleTimes.append("12:00")
                }
                Button("从 MAA 读取") { actions.readMAA() }
                Spacer()
                Button("写入 MAA 定时…") { actions.syncMAA() }
                    .disabled(model.scheduleTimes.isEmpty)
            }

            HStack {
                Text("MAA 当前定时")
                Spacer()
                Text(model.maaSchedule.isEmpty ? "未读取" : model.maaSchedule)
                    .foregroundStyle(.secondary)
                Button("刷新") { actions.refreshSchedule() }
                    .buttonStyle(.link)
            }

            Toggle("定时前自动启动 MAA", isOn: $model.autoStart)
            Toggle("任务结束后自动退出 MAA", isOn: $model.autoQuit)
            Stepper(value: $model.leadMinutes, in: 1...30) {
                Text("提前 \(model.leadMinutes) 分钟启动")
            }
            Stepper(value: $model.quitDelay, in: 0...600, step: 10) {
                Text("报告发送后 \(model.quitDelay) 秒退出")
            }
            Text("“监控定时”决定软件何时检测/启动 MAA；改动后如需 MAA 自己也在新时间执行，请点“写入 MAA 定时…”。")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
    }

    private var maaCard: some View {
        card("MAA 目录") {
            TextField("MAA Data 目录", text: $model.folderPath)
                .textFieldStyle(.roundedBorder)
                .font(.caption)
            HStack {
                Button("选择…") { actions.chooseFolder() }
                Button("应用目录") { actions.applyFolder() }
                Button("打开目录") {
                    let path = NSString(string: model.folderPath).expandingTildeInPath
                    NSWorkspace.shared.open(URL(fileURLWithPath: path))
                }
                .disabled(model.folderPath.isEmpty)
                Spacer()
                Button("启动 MAA") { actions.startMAA() }
                Button("退出 MAA") { actions.quitMAA() }
            }
            Text("默认 \(kDefaultMaaDataPath)，可直接修改路径后点“应用目录”。第一次授权仍需在系统选择框里确认。")
                .font(.caption2)
                .foregroundStyle(.secondary)
        }
    }

    private var appearanceCard: some View {
        card("启动与外观") {
            Toggle("登录时自动启动 MaaNotify", isOn: $model.launchAtLogin)
            Text("开启后，开机登录桌面时自动运行；关闭后仍可从“应用程序”手动打开。")
                .font(.caption)
                .foregroundStyle(.secondary)
            Divider()
            Picker("菜单栏图标", selection: $model.icon) {
                ForEach(kIconOptions) { option in
                    Text(option.title).tag(option.id)
                }
            }
            .pickerStyle(.menu)
        }
    }

    private var footer: some View {
        HStack {
            Text("修改后点“保存并应用”立即生效。")
                .font(.caption)
                .foregroundStyle(.secondary)
            Spacer()
            Button("关闭") { actions.close() }
                .keyboardShortcut(.cancelAction)
            Button("保存并应用") { actions.save() }
                .keyboardShortcut(.defaultAction)
        }
        .padding(14)
    }

    private func card<Content: View>(
        _ title: String,
        @ViewBuilder content: () -> Content
    ) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(title).font(.headline)
            content()
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color(nsColor: .controlBackgroundColor))
        .cornerRadius(10)
    }
}

/// 弹出式时/分选择器：替代手输的 "HH:mm" 文本框，点按钮后在弹层里选小时和分钟。
struct TimePickerField: View {
    @Binding var value: String
    @State private var expanded = false

    private var hour: Int { component(at: 0, upperBound: 24) }
    private var minute: Int { component(at: 1, upperBound: 60) }
    private var formatted: String { String(format: "%02d:%02d", hour, minute) }

    private func component(at index: Int, upperBound: Int) -> Int {
        let parts = value.split(separator: ":", omittingEmptySubsequences: false)
        guard parts.count == 2, let number = Int(parts[index]) else { return 0 }
        return min(max(number, 0), upperBound - 1)
    }

    private var hourBinding: Binding<Int> {
        Binding(get: { hour }, set: { value = String(format: "%02d:%02d", $0, minute) })
    }

    private var minuteBinding: Binding<Int> {
        Binding(get: { minute }, set: { value = String(format: "%02d:%02d", hour, $0) })
    }

    var body: some View {
        Button {
            if value != formatted { value = formatted }
            expanded.toggle()
        } label: {
            HStack(spacing: 4) {
                Text(formatted).font(.body.monospacedDigit())
                Image(systemName: "chevron.down")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }
            .frame(width: 66)
        }
        .buttonStyle(.bordered)
        .accessibilityLabel("选择时间")
        .popover(isPresented: $expanded, arrowEdge: .bottom) {
            TimePickerPopover(hour: hourBinding, minute: minuteBinding)
        }
    }
}

private struct TimePickerPopover: View {
    @Binding var hour: Int
    @Binding var minute: Int
    @Environment(\.dismiss) private var dismiss

    private let hourColumns = Array(repeating: GridItem(.fixed(28), spacing: 4), count: 8)
    private let minuteColumns = Array(repeating: GridItem(.fixed(28), spacing: 4), count: 10)

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            sectionTitle("小时")
            LazyVGrid(columns: hourColumns, spacing: 4) {
                ForEach(0..<24, id: \.self) { h in
                    cell(String(format: "%02d", h), selected: h == hour) { hour = h }
                }
            }
            Divider()
            sectionTitle("分钟")
            LazyVGrid(columns: minuteColumns, spacing: 4) {
                ForEach(0..<60, id: \.self) { m in
                    cell(String(format: "%02d", m), selected: m == minute) { minute = m }
                }
            }
            Divider()
            HStack {
                Text(String(format: "%02d:%02d", hour, minute))
                    .font(.headline.monospacedDigit())
                Spacer()
                Button("完成") { dismiss() }
            }
        }
        .padding(12)
        .frame(width: 330)
    }

    private func sectionTitle(_ text: String) -> some View {
        Text(text).font(.caption).foregroundStyle(.secondary)
    }

    private func cell(_ text: String, selected: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(text)
                .font(.caption.monospacedDigit())
                .frame(width: 28, height: 22)
                .background(selected ? Color.accentColor : Color.secondary.opacity(0.12))
                .foregroundStyle(selected ? Color.white : Color.primary)
                .clipShape(RoundedRectangle(cornerRadius: 4))
        }
        .buttonStyle(.plain)
    }
}

struct SecretInput: View {
    let placeholder: String
    let emptyText: String
    @Binding var text: String
    @State private var reveal = false

    private var trimmed: String {
        text.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    var body: some View {
        HStack(spacing: 6) {
            if reveal {
                TextField(placeholder, text: $text)
                    .textFieldStyle(.roundedBorder)
            } else {
                // 用同一种输入控件承载掩码，避免切换时高度变化导致窗口抖动。
                TextField(
                    "",
                    text: .constant(
                        trimmed.isEmpty
                            ? emptyText
                            : String(repeating: "•", count: 10)
                    )
                )
                .textFieldStyle(.roundedBorder)
                .disabled(true)
                .overlay {
                    Color.clear
                        .contentShape(Rectangle())
                        .onTapGesture { reveal = true }
                }
                .help("点击查看并编辑")
            }
            Button {
                reveal.toggle()
            } label: {
                Image(systemName: reveal ? "eye.slash" : "eye")
            }
            .buttonStyle(.borderless)
            .help(reveal ? "隐藏" : "显示并编辑")
        }
    }
}

final class SettingsWindowController: NSWindowController {
    init(model: SettingsModel, actions: SettingsActions) {
        let hosting = NSHostingController(
            rootView: SettingsView(model: model, actions: actions)
        )
        let window = NSWindow(contentViewController: hosting)
        window.title = "MAA / 终末地状态监控设置"
        window.styleMask = [.titled, .closable, .miniaturizable]
        window.setContentSize(NSSize(width: 600, height: 820))
        window.minSize = NSSize(width: 560, height: 680)
        window.center()
        window.isReleasedWhenClosed = false
        super.init(window: window)
    }

    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }
}

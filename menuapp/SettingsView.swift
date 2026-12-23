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
    @Published var autoRestartOnUpdate: Bool
    @Published var restartDelay: Int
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
    @Published var maaRandomLaunch: Bool
    @Published var maaendRandomLaunch: Bool
    @Published var instanceSchedules: [String: [String]]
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
        autoRestartOnUpdate: Bool,
        restartDelay: Int,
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
        instanceSchedules: [String: [String]],
        instances: [String],
        maaSchedule: String,
        folderPath: String,
        status: String,
        maaRandomLaunch: Bool = false,
        maaendRandomLaunch: Bool = false
    ) {
        self.provider = provider
        self.webhook = webhook
        self.secret = secret
        self.keyword = keyword
        self.autoStart = autoStart
        self.autoQuit = autoQuit
        self.autoRestartOnUpdate = autoRestartOnUpdate
        self.restartDelay = restartDelay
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
        self.maaRandomLaunch = maaRandomLaunch
        self.maaendRandomLaunch = maaendRandomLaunch
        self.instanceSchedules = instanceSchedules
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

    func selectInstance(_ newName: String, fallback: [String]) {
        guard newName != maaendInstance else { return }
        if !maaendInstance.isEmpty {
            instanceSchedules[maaendInstance] = maaendScheduleTimes
        }
        maaendInstance = newName
        let stored = instanceSchedules[newName] ?? fallback
        maaendScheduleTimes = stored
        if instanceSchedules[newName] == nil, !stored.isEmpty {
            instanceSchedules[newName] = stored
        }
    }
}

struct SettingsActions {
    let save: () -> Bool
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
    let checkForUpdates: () -> Void
    let openAdvanced: () -> Void
    let close: () -> Void
}

struct SettingsView: View {
    @ObservedObject var model: SettingsModel
    let actions: SettingsActions
    @State private var tab: SettingsTab = .maa
    @State private var showGeneral = false
    @State private var didInitTab = false

    private var hasEnabledProject: Bool {
        model.maaEnabled || model.maaendEnabled
    }

    var body: some View {
        VStack(spacing: 0) {
            header
            Divider()
            tabBar
            if !model.isWebhookConfigured {
                webhookHint
            }
            Divider()
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    if tab == .maa {
                        maaTab
                    } else {
                        maaEndTab
                    }
                }
                .padding(18)
            }
            Divider()
            footer
        }
        .frame(width: 620, height: 700)
        .sheet(isPresented: $showGeneral) {
            GeneralSettingsView(model: model, actions: actions)
        }
        .onAppear(perform: initTabIfNeeded)
        .onChange(of: tab) { newValue in
            var settings = loadJSON(kSettings) ?? [:]
            settings["settings_tab"] = newValue.rawValue
            writeJSON(settings, to: kSettings)
        }
    }

    /// 恢复上次停留的 Tab；没有记录时固定落在 MAA（不因只启用终末地而跳走）。
    private func initTabIfNeeded() {
        guard !didInitTab else { return }
        didInitTab = true
        if let saved = (loadJSON(kSettings) ?? [:])["settings_tab"] as? String,
           let stored = SettingsTab(rawValue: saved) {
            tab = stored
        }
    }

    // MARK: - Header / tabs / footer

    private var header: some View {
        HStack(spacing: 12) {
            Image(systemName: "antenna.radiowaves.left.and.right")
                .font(.title2)
                .foregroundStyle(.tint)
            VStack(alignment: .leading, spacing: 3) {
                Text("MAA / 终末地状态监控").font(.title2.bold())
                Text("项目配置分开管理，公共设置点右上角“通用设置”。")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            Spacer()
            Button {
                actions.checkForUpdates()
            } label: {
                Label("检查更新", systemImage: "arrow.triangle.2.circlepath")
            }
            .buttonStyle(.bordered)
            Button {
                showGeneral = true
            } label: {
                Label("通用设置", systemImage: "gearshape")
            }
            .buttonStyle(.bordered)
        }
        .padding(18)
    }

    private var tabBar: some View {
        HStack(spacing: 8) {
            tabButton(.maa, title: "MAA", enabled: model.maaEnabled)
            tabButton(.maaend, title: "终末地", enabled: model.maaendEnabled)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
    }

    private func tabButton(
        _ value: SettingsTab,
        title: String,
        enabled: Bool
    ) -> some View {
        let selected = tab == value
        let needsAttention: Bool = {
            switch value {
            case .maa:
                return model.maaEnabled && model.folderPath.isEmpty
            case .maaend:
                return model.maaendEnabled && model.maaendInstance.isEmpty
            }
        }()
        return Button {
            tab = value
        } label: {
            HStack(spacing: 6) {
                Circle()
                    .fill(
                        needsAttention
                            ? Color.orange
                            : (enabled ? Color.green : Color.secondary.opacity(0.35))
                    )
                    .frame(width: 7, height: 7)
                Text(title)
                    .font(.system(size: 13, weight: selected ? .semibold : .regular))
                if !enabled {
                    Text("未启用")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                }
            }
            .frame(maxWidth: .infinity, minHeight: 38)
            .contentShape(Rectangle())
            .background(
                RoundedRectangle(cornerRadius: 8, style: .continuous)
                    .fill(selected ? Color.accentColor.opacity(0.16) : Color.secondary.opacity(0.06))
            )
            .overlay(
                RoundedRectangle(cornerRadius: 8, style: .continuous)
                    .stroke(
                        selected ? Color.accentColor.opacity(0.35) : Color.clear,
                        lineWidth: 1
                    )
            )
        }
        .buttonStyle(.plain)
        .frame(maxWidth: .infinity)
        .help(selected ? "当前页：\(title)" : "切换到 \(title)")
    }

    private var webhookHint: some View {
        HStack(spacing: 8) {
            Image(systemName: "bell.slash")
                .foregroundStyle(.secondary)
            Text("未配置消息机器人：只监控和记录，不发送推送。")
                .font(.caption)
                .foregroundStyle(.secondary)
            Spacer()
            Button("去配置") { showGeneral = true }
                .buttonStyle(.link)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 6)
        .background(Color.secondary.opacity(0.06))
    }

    private var footer: some View {
        HStack(spacing: 10) {
            if !hasEnabledProject {
                Text("请至少启用一个监控项目。")
                    .font(.caption)
                    .foregroundStyle(.orange)
            } else {
                Text(model.status)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(2)
            }
            Spacer()
            Button("关闭") { actions.close() }
                .keyboardShortcut(.cancelAction)
            Button("保存并应用") {
                if actions.save() { actions.close() }
            }
            .keyboardShortcut(.defaultAction)
            .disabled(!hasEnabledProject)
        }
        .padding(14)
    }

    // MARK: - MAA tab

    private var maaTab: some View {
        VStack(alignment: .leading, spacing: 16) {
            projectToggleCard(
                title: "MAA（明日方舟）",
                isOn: $model.maaEnabled,
                detail: "读取 MAA 日志，逐任务判断结果并推送。"
            )
            if model.maaEnabled {
                if model.folderPath.isEmpty {
                    setupBanner("还需要选择 MAA 的 Data 目录，才能开始监控。")
                }
                maaFolderCard
                maaScheduleCard
            } else {
                disabledHint("启用 MAA 后，这里会显示目录、定时和启停配置。")
            }
        }
    }

    private var maaFolderCard: some View {
        SettingsCard("MAA 目录") {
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

    private var maaScheduleCard: some View {
        SettingsCard("MAA 定时") {
            ForEach(Array(model.scheduleTimes.enumerated()), id: \.offset) { index, _ in
                HStack(spacing: 8) {
                    TimePickerField(value: Binding(
                        get: {
                            model.scheduleTimes.indices.contains(index)
                                ? model.scheduleTimes[index]
                                : "00:00"
                        },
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
                Button("添加时间") { model.scheduleTimes.append("12:00") }
                Button("从 MAA 读取") { actions.readMAA() }
                Spacer()
                Button("写入 MAA 定时…") { actions.syncMAA() }
                    .disabled(model.scheduleTimes.isEmpty)
            }
            Toggle("随机拉起", isOn: $model.maaRandomLaunch)
            Text("开启后每个定时点当天在前后 30 分钟内随机时间执行（如 07:00 → 06:30–07:30），多个定时点各自独立随机。随机时间会在 MAA 未运行时自动写入 MAA 定时；关闭则按固定时间执行。")
                .font(.caption2)
                .foregroundStyle(.secondary)
            HStack {
                Text("MAA 当前定时")
                Spacer()
                Text(model.maaSchedule.isEmpty ? "未读取" : model.maaSchedule)
                    .foregroundStyle(.secondary)
                Button("刷新") { actions.refreshSchedule() }
                    .buttonStyle(.link)
            }
            Text("自动启停、提前量在“通用设置”里统一配置。")
                .font(.caption2)
                .foregroundStyle(.secondary)
        }
    }

    // MARK: - Endfield tab

    private var maaEndTab: some View {
        VStack(alignment: .leading, spacing: 16) {
            projectToggleCard(
                title: "终末地（MaaEnd）",
                isOn: $model.maaendEnabled,
                detail: "读取 MXU 日志，逐任务判断结果并推送。"
            )
            if model.maaendEnabled {
                if model.maaendInstance.isEmpty {
                    setupBanner("还没有选择 MXU 实例，请选择一个实例后再保存。")
                }
                maaEndInstanceCard
                maaEndScheduleCard
                maaEndNotesCard
            } else {
                disabledHint("启用终末地后，这里会显示实例、定时和同步配置。")
            }
        }
    }

    private var maaEndInstanceCard: some View {
        SettingsCard("实例与定时归属") {
            Picker("监控实例", selection: Binding(
                get: { model.maaendInstance },
                set: { newName in
                    model.selectInstance(
                        newName,
                        fallback: mxuScheduleTimes(instanceName: newName)
                    )
                }
            )) {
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
                Text("到点前拉起（需同步定时）").tag("launch")
                Text("到点直接触发（锁屏也会跑）").tag("direct")
                Text("只监控（MaaEnd 常驻/自启）").tag("monitor")
            }
            .pickerStyle(.menu)

            Text("“到点前拉起”只负责提前打开 MaaEnd，任务仍由 MaaEnd 的定时策略触发；“到点直接触发”会在到点后由本工具带 --autostart 重启 MaaEnd，不依赖应用内定时器；锁屏也会触发，--autostart 不依赖界面定时器。")
                .font(.caption2)
                .foregroundStyle(.secondary)
        }
    }

    private var maaEndScheduleCard: some View {
        SettingsCard("监控定时") {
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
                Button("添加时间") { model.maaendScheduleTimes.append("07:05") }
                Spacer()
                Button("测试唤醒屏幕") { actions.testWake() }
            }
            Toggle("随机拉起", isOn: $model.maaendRandomLaunch)
                .disabled(model.maaendStartMode == "monitor")
            Text(model.maaendStartMode == "monitor"
                 ? "“只监控”模式不负责拉起，随机拉起不可用。"
                 : "开启后每个定时点当天在前后 30 分钟内随机时间执行，多个定时点各自独立随机。“到点直接触发”由 Notify 直接触发；“到点前拉起”会在 MaaEnd 空闲时自动把随机时间同步到 MaaEnd。")
                .font(.caption2)
                .foregroundStyle(.secondary)
            Text("时间按实例分别保存；切换实例会自动带出对应时间。定时由 Notify 直接触发，不需要同步到 MaaEnd。")
                .font(.caption2)
                .foregroundStyle(.secondary)
        }
    }

    private var maaEndNotesCard: some View {
        SettingsCard("说明") {
            Text("• 提前量、自动退出在“通用设置”里统一配置。")
            Text("• 锁屏时应用内定时会被系统挂起；direct 模式由 --autostart 直接执行，锁屏也会跑（前提是显示器未睡眠）。")
            Text("• Notify 默认会在定时前用 NSWorkspace 预启动 PlayCover 游戏，不需要把定时同步给 MaaEnd。")
            Text("• MaaEnd 窗口不可见时，前端定时器可能被系统挂起；launch 模式会在定时前尝试唤醒并激活窗口。")
            Text("• 锁屏本身不影响 direct 模式；系统真正进入睡眠时 watcher 不会执行。")
            Text("• MaaEnd 的“关闭游戏”不真正结束进程时，会由本工具兜底关闭。")
        }
        .font(.caption)
        .foregroundStyle(.secondary)
    }

    // MARK: - small pieces

    private func projectToggleCard(
        title: String,
        isOn: Binding<Bool>,
        detail: String
    ) -> some View {
        SettingsCard("监控项目") {
            Toggle(title, isOn: isOn)
            Text(detail)
                .font(.caption)
                .foregroundStyle(.secondary)
        }
    }

    private func setupBanner(_ text: String) -> some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: "exclamationmark.triangle.fill")
                .foregroundStyle(.orange)
            Text(text)
                .font(.caption)
                .foregroundStyle(.secondary)
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.orange.opacity(0.08))
        .cornerRadius(10)
    }

    private func disabledHint(_ text: String) -> some View {
        Text(text)
            .font(.caption)
            .foregroundStyle(.secondary)
            .padding(.vertical, 8)
    }
}

private enum SettingsTab: String {
    case maa
    case maaend
}

struct SettingsCard<Content: View>: View {
    private let title: String
    private let content: Content

    init(_ title: String, @ViewBuilder content: () -> Content) {
        self.title = title
        self.content = content()
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(title).font(.headline)
            content
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color(nsColor: .controlBackgroundColor))
        .cornerRadius(10)
    }
}

struct GeneralSettingsView: View {
    @ObservedObject var model: SettingsModel
    let actions: SettingsActions
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Text("通用设置").font(.title3.bold())
                Spacer()
                Button("完成") { dismiss() }
                    .keyboardShortcut(.defaultAction)
            }
            .padding(16)
            Divider()
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    notifyCard
                    autoControlCard
                    updateRestartCard
                    appUpdateCard
                    appearanceCard
                    advancedCard
                }
                .padding(18)
            }
            Divider()
            HStack(spacing: 10) {
                Text(model.status)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(2)
                Spacer()
                Button("保存并应用") {
                    if actions.save() {
                        dismiss()
                        DispatchQueue.main.asyncAfter(deadline: .now() + 0.15) {
                            actions.close()
                        }
                    }
                }
            }
            .padding(14)
        }
        .frame(width: 540, height: 640)
    }

    private var notifyCard: some View {
        SettingsCard("消息机器人") {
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

    private var autoControlCard: some View {
        SettingsCard("自动启停（两个项目共用）") {
            Toggle("到点前自动拉起", isOn: $model.autoStart)
            Toggle("运行结束后自动退出", isOn: $model.autoQuit)
            Stepper(value: $model.leadMinutes, in: 1...30) {
                Text("提前 \(model.leadMinutes) 分钟拉起")
            }
            Stepper(value: $model.quitDelay, in: 0...600, step: 10) {
                Text("报告发送后 \(model.quitDelay) 秒退出")
            }
            Text("对已启用的 MAA / 终末地都生效。")
                .font(.caption2)
                .foregroundStyle(.secondary)
        }
    }

    private var updateRestartCard: some View {
        SettingsCard("MAA 更新重启") {
            Toggle("MAA 有新版本时自动重启", isOn: $model.autoRestartOnUpdate)
            Stepper(value: $model.restartDelay, in: 0...1800, step: 30) {
                Text("检测到更新后等待 \(model.restartDelay) 秒重启")
            }
            .disabled(!model.autoRestartOnUpdate)
            Text("只在 MAA 没有任务运行时执行；等待是为了让更新先下载完。已开启“运行结束后自动退出”时不需要这一项。")
                .font(.caption2)
                .foregroundStyle(.secondary)
        }
    }

    private var appUpdateCard: some View {
        SettingsCard("软件更新") {
            HStack {
                Text("MaaNotify \(appVersion)")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                Spacer()
                Button("检查更新…") { actions.checkForUpdates() }
            }
            Text("默认每天自动检查；发现新版本会自动下载并安装，MaaNotify 会重启一次，监控状态和配置会保留。")
                .font(.caption2)
                .foregroundStyle(.secondary)
        }
    }

    private var appVersion: String {
        Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "—"
    }

    private var appearanceCard: some View {
        SettingsCard("启动与外观") {
            Toggle("登录时自动启动 MaaNotify", isOn: $model.launchAtLogin)
            Divider()
            Picker("菜单栏图标", selection: $model.icon) {
                ForEach(kIconOptions) { option in
                    Text(option.title).tag(option.id)
                }
            }
            .pickerStyle(.menu)
        }
    }

    private var advancedCard: some View {
        SettingsCard("高级") {
            HStack {
                Button("打开高级配置（JSON）") { actions.openAdvanced() }
                Spacer()
                if let version = Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String {
                    Text("版本 \(version)")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                }
            }
            Text("配置和 Webhook 只保存在本机，权限为 600。")
                .font(.caption2)
                .foregroundStyle(.secondary)
        }
    }
}

/// 时/分下拉选择器：替代原来的 "HH:mm" 文本框，避免手输非法时间。
struct TimePickerField: View {
    @Binding var value: String

    private var hour: Int { component(at: 0, upperBound: 24) }
    private var minute: Int { component(at: 1, upperBound: 60) }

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
        HStack(spacing: 2) {
            Picker("", selection: hourBinding) {
                ForEach(0..<24, id: \.self) { h in
                    Text(String(format: "%02d", h)).tag(h)
                }
            }
            .labelsHidden()
            .pickerStyle(.menu)
            .frame(width: 68)
            .accessibilityLabel("小时")

            Text(":")
                .font(.body.monospacedDigit())
                .foregroundStyle(.secondary)

            Picker("", selection: minuteBinding) {
                ForEach(0..<60, id: \.self) { m in
                    Text(String(format: "%02d", m)).tag(m)
                }
            }
            .labelsHidden()
            .pickerStyle(.menu)
            .frame(width: 68)
            .accessibilityLabel("分钟")
        }
        .fixedSize()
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
        window.setContentSize(NSSize(width: 620, height: 700))
        window.minSize = NSSize(width: 580, height: 620)
        window.center()
        window.isReleasedWhenClosed = false
        super.init(window: window)
    }

    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }
}

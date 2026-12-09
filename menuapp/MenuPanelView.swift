import AppKit
import SwiftUI

enum MenuPanelStatus {
    case running
    case warning
    case error
    case unauthorized

    var color: Color {
        switch self {
        case .running: return Color(red: 0.22, green: 0.85, blue: 0.54)
        case .warning: return Color(red: 1.0, green: 0.68, blue: 0.22)
        case .error: return Color(red: 1.0, green: 0.32, blue: 0.32)
        case .unauthorized: return Color(red: 1.0, green: 0.68, blue: 0.22)
        }
    }
}

struct MenuPanelProject {
    let name: String
    let last: String?
    let schedule: String?
}

struct MenuPanelInfo {
    let headline: String
    let status: MenuPanelStatus
    let scope: String
    let projects: [MenuPanelProject]
    let maaEnabled: Bool
    let error: String?
}

struct MenuPanelView: View {
    let info: MenuPanelInfo
    let onSettings: () -> Void
    let onOpenLog: () -> Void
    let onRestartMAA: () -> Void
    let onCheckUpdates: () -> Void
    let onQuit: () -> Void

    private let panelWidth: CGFloat = 348

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 9) {
                Circle()
                    .fill(info.status.color)
                    .frame(width: 8, height: 8)
                    .shadow(color: info.status.color.opacity(0.8), radius: 4)
                Text("\(info.scope) · \(info.headline)")
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(Color.white)
            }
            .padding(.horizontal, 18)
            .padding(.top, 16)
            .padding(.bottom, 10)

            Button(action: onCheckUpdates) {
                Label("检查更新", systemImage: "arrow.triangle.2.circlepath")
                    .font(.system(size: 12.5, weight: .medium))
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.bordered)
            .controlSize(.small)
            .padding(.horizontal, 18)
            .padding(.bottom, 12)

            ForEach(info.projects.indices, id: \.self) { index in
                let project = info.projects[index]
                VStack(alignment: .leading, spacing: 3) {
                    Text(project.name)
                        .font(.system(size: 11.5, weight: .semibold))
                        .foregroundStyle(Color.white.opacity(0.5))
                    if let last = project.last {
                        infoRow("上次：", last)
                    }
                    if let schedule = project.schedule {
                        infoRow("定时：", schedule)
                    }
                }
                .padding(.horizontal, 18)
                .padding(.vertical, 6)
            }

            if let error = info.error, !error.isEmpty {
                Text("错误：\(error)")
                    .font(.system(size: 12.5))
                    .foregroundStyle(Color.orange)
                    .lineLimit(2)
                    .padding(.horizontal, 18)
                    .padding(.top, 5)
            }

            Divider()
                .overlay(Color.white.opacity(0.12))
                .padding(.horizontal, 12)
                .padding(.vertical, 10)

            MenuPanelRow(title: "设置…", action: onSettings)
            MenuPanelRow(title: "打开日志", action: onOpenLog)
            if info.maaEnabled {
                MenuPanelRow(title: "重启 MAA", action: onRestartMAA)
            }

            Divider()
                .overlay(Color.white.opacity(0.12))
                .padding(.horizontal, 12)
                .padding(.vertical, 10)

            MenuPanelRow(title: "退出", action: onQuit)
                .padding(.bottom, 9)
        }
        .frame(width: panelWidth)
        .background(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .fill(Color(red: 0.125, green: 0.129, blue: 0.145).opacity(0.97))
                .overlay(
                    RoundedRectangle(cornerRadius: 14, style: .continuous)
                        .stroke(Color.white.opacity(0.16), lineWidth: 1)
                )
        )
        .shadow(color: Color.black.opacity(0.45), radius: 28, y: 14)
    }

    private func infoRow(_ label: String, _ value: String) -> some View {
        HStack(spacing: 0) {
            Text(label)
                .foregroundStyle(Color.white.opacity(0.55))
            Text(value)
                .foregroundStyle(Color.white.opacity(0.92))
                .lineLimit(1)
        }
        .font(.system(size: 13.5))
    }
}

private struct MenuPanelRow: View {
    let title: String
    let action: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            HStack {
                Text(title)
                    .font(.system(size: 13.5))
                    .foregroundStyle(Color.white.opacity(0.95))
                Spacer(minLength: 0)
            }
            .padding(.horizontal, 10)
            .frame(height: 31)
            .background(
                RoundedRectangle(cornerRadius: 6, style: .continuous)
                    .fill(hovering ? Color.white.opacity(0.09) : Color.clear)
            )
        }
        .buttonStyle(.plain)
        .padding(.horizontal, 8)
        .padding(.vertical, 1)
        .onHover { hovering = $0 }
    }
}

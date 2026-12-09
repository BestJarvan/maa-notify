import AppKit
import Foundation

// PlayCover 游戏启动/关闭辅助工具。
// 启动使用 NSWorkspace（与 MAA Mac GUI 相同），关闭使用 NSRunningApplication.terminate，
// 避免命令行 `open` 对 PlayCover 包挂起、以及只看 CloseGame 任务导致进程残留。

func launchGame(path: String) -> Int32 {
    let expanded = NSString(string: path).expandingTildeInPath
    let url = URL(fileURLWithPath: expanded)
    guard FileManager.default.fileExists(atPath: expanded) else {
        FileHandle.standardError.write(Data("not found: \(expanded)\n".utf8))
        return 3
    }
    let semaphore = DispatchSemaphore(value: 0)
    var ok = false
    var message = "no callback"
    NSWorkspace.shared.openApplication(at: url, configuration: NSWorkspace.OpenConfiguration()) { app, error in
        if let error = error {
            message = "error: \(error)"
        } else {
            ok = true
            message = "opened: \(app?.bundleIdentifier ?? "nil")"
        }
        semaphore.signal()
    }
    let deadline = Date().addingTimeInterval(20)
    while semaphore.wait(timeout: .now() + 0.2) == .timedOut {
        RunLoop.current.run(until: Date().addingTimeInterval(0.2))
        if Date() > deadline {
            message = "timeout"
            break
        }
    }
    FileHandle.standardOutput.write(Data((message + "\n").utf8))
    return ok ? 0 : 1
}

func terminateGame(bundleID: String) -> Int32 {
    let apps = NSRunningApplication.runningApplications(withBundleIdentifier: bundleID)
    if apps.isEmpty {
        FileHandle.standardOutput.write(Data("not running: \(bundleID)\n".utf8))
        return 0
    }
    for app in apps { _ = app.terminate() }
    let gracefulDeadline = Date().addingTimeInterval(3)
    while Date() < gracefulDeadline {
        RunLoop.current.run(until: Date().addingTimeInterval(0.1))
        if apps.allSatisfy({ $0.isTerminated }) {
            FileHandle.standardOutput.write(Data("terminated: \(bundleID)\n".utf8))
            return 0
        }
    }
    for app in apps where !app.isTerminated { _ = app.forceTerminate() }
    let forceDeadline = Date().addingTimeInterval(2)
    while Date() < forceDeadline {
        RunLoop.current.run(until: Date().addingTimeInterval(0.1))
        if apps.allSatisfy({ $0.isTerminated }) {
            FileHandle.standardOutput.write(Data("force terminated: \(bundleID)\n".utf8))
            return 0
        }
    }
    FileHandle.standardError.write(Data("still running: \(bundleID)\n".utf8))
    return 1
}

let args = CommandLine.arguments
if args.count >= 3 && args[1] == "--terminate" {
    exit(terminateGame(bundleID: args[2]))
}
if args.count >= 2 {
    exit(launchGame(path: args[1]))
}
FileHandle.standardError.write(Data("usage: PlayCoverLauncher <game.app> | --terminate <bundle-id>\n".utf8))
exit(2)

import AppKit
import ServiceManagement
import SwiftUI
import UserNotifications

@main
struct EightIApp: App {
    @NSApplicationDelegateAdaptor(Delegate.self) private var delegate
    @StateObject private var node = Node.shared

    var body: some Scene {
        Window("8i", id: "main") {
            PageView().frame(minWidth: 560, minHeight: 520).ignoresSafeArea(edges: .bottom)
                // The title bar has no color of its own, so this one shows there.
                .background(Color(nsColor: Page.background).ignoresSafeArea())
        }
        .windowStyle(.hiddenTitleBar)
        .windowResizability(.contentMinSize)
        .defaultSize(width: 1080, height: 720)
        .commands { CommandGroup(after: .appInfo) { UpdateButton() } }

        MenuBarExtra {
            MenuContent(node: node)
        } label: {
            Image(systemName: node.waiting.isEmpty ? "hexagon" : "hexagon.fill")
            if !node.waiting.isEmpty { Text("\(node.waiting.count)") }
        }
    }
}

extension Node {
    static let shared = Node(vault: .account)
}

private func notify(_ id: String, _ title: String, _ text: String) {
    let center = UNUserNotificationCenter.current()
    center.requestAuthorization(options: [.alert, .sound]) { allowed, _ in
        guard allowed else { return }
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = String(text.prefix(160))
        content.sound = .default
        center.add(UNNotificationRequest(identifier: id, content: content, trigger: nil))
    }
}

@MainActor
final class Delegate: NSObject, NSApplicationDelegate, UNUserNotificationCenterDelegate {
    func applicationDidFinishLaunching(_: Notification) {
        // The node program can end while a command is on its way.
        signal(SIGPIPE, SIG_IGN)
        NSApp.appearance = Node.shared.theme.appearance
        // Notifications need a bundle; `swift run` has none.
        if Bundle.main.bundleIdentifier != nil {
            UNUserNotificationCenter.current().delegate = self
            Node.shared.onWaiting = { notify($0.id, "有任务等你批准", $0.body) }
            Node.shared.onPlanned = { notify($0.id, "计划等你批准", $0.goal) }
        }
        Node.shared.resume()
        UpdateButton.start()
    }

    // The person may come back from signing in to a CLI or from a conversation in its app.
    func applicationDidBecomeActive(_: Notification) {
        Node.shared.look()
        Node.shared.refresh()
    }

    // The node keeps working from the menu bar after the window closes.
    func applicationShouldTerminateAfterLastWindowClosed(_: NSApplication) -> Bool { false }

    func applicationWillTerminate(_: Notification) { Node.shared.endProcess() }

    nonisolated func userNotificationCenter(
        _: UNUserNotificationCenter, didReceive _: UNNotificationResponse, withCompletionHandler done: @escaping () -> Void
    ) {
        DispatchQueue.main.async {
            NSApp.activate(ignoringOtherApps: true)
            NSApp.windows.first { $0.canBecomeMain }?.makeKeyAndOrderFront(nil)
            done()
        }
    }

    nonisolated func userNotificationCenter(
        _: UNUserNotificationCenter, willPresent _: UNNotification,
        withCompletionHandler show: @escaping (UNNotificationPresentationOptions) -> Void
    ) { show([.banner, .sound]) }
}

struct MenuContent: View {
    @ObservedObject var node: Node
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        Text(Variant.store ? (node.account.state == "signedIn" ? "已登录" : "未登录") : node.phase.shown.title)
        if !node.waiting.isEmpty { Text("\(node.waiting.count) 个任务等你批准") }
        if let task = node.active.first { Text("正在运行：\(String(task.body.prefix(30)))") }
        Divider()
        Button("打开 8i") {
            openWindow(id: "main")
            NSApp.activate(ignoringOtherApps: true)
        }
        Button("打开 Hive") { NSWorkspace.shared.open(node.hive) }
        if !Variant.store { Button("用量（CodexBar）") { Desktop.openUsage() } }
        if node.phase == .paused {
            Button("继续收取任务") { node.start() }
        } else if node.phase == .online || node.phase == .offline {
            Button("暂停收取任务") { node.pause() }
        }
        Divider()
        UpdateButton()
        Button("退出 8i") { NSApp.terminate(nil) }.keyboardShortcut("q")
    }
}

/// Start with the Mac. macOS owns this setting, so read it back instead of storing it.
@MainActor
final class LoginItem: ObservableObject {
    @Published private(set) var enabled = SMAppService.mainApp.status == .enabled
    func set(_ value: Bool) {
        if value { try? SMAppService.mainApp.register() } else { try? SMAppService.mainApp.unregister() }
        enabled = SMAppService.mainApp.status == .enabled
    }
}

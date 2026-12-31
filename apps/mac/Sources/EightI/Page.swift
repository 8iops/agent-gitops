import AppKit
import Combine
import SwiftUI
import WebKit

extension Node.Phase {
    /// The name that the page knows, the words for a person and the Hive color class.
    var shown: (id: String, title: String, tone: String) {
        switch self {
        case .setup: return ("setup", "还没有连接", "")
        case .starting: return ("starting", "正在连接", "work")
        case .pairing: return ("pairing", "等你在 Hive 中确认", "work")
        case .expired: return ("expired", "配对代码已过期", "late")
        case .online: return ("online", "在线", "on")
        case .offline: return ("offline", "离线，正在重试", "")
        case .suspended: return ("suspended", "你的组织成员资格已暂停", "late")
        case .paused: return ("paused", "已暂停收取任务", "")
        case .hosted: return ("hosted", "云端 agent", "")
        case .failed: return ("failed", "没有运行", "late")
        }
    }
}

struct PageView: NSViewRepresentable {
    func makeNSView(context _: Context) -> WKWebView { Page.shared.view }
    func updateNSView(_: WKWebView, context _: Context) {}
}

/// The look that the person chose. The page follows it through `prefers-color-scheme`,
/// and so do the window controls and the system dialogs.
enum Theme: String {
    case auto, light, dark
    var appearance: NSAppearance? {
        switch self {
        case .auto: return nil
        case .light: return NSAppearance(named: .aqua)
        case .dark: return NSAppearance(named: .darkAqua)
        }
    }
}

/// Gives the window the color of the page, also after the window reopens.
final class PageWebView: WKWebView {
    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        window?.backgroundColor = Page.background
    }
}

/// Shows the Hive design from files inside the app. The page gets nothing from the
/// network and can only ask for the actions in `act`.
@MainActor
final class Page: NSObject, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler, WKURLSchemeHandler {
    static let shared = Page(node: .shared)
    static let scheme = "eighti"
    private static let home = URL(string: "eighti://app/index.html")!
    private static let policy = "default-src 'none'; script-src eighti://app; style-src eighti://app; img-src data:; connect-src eighti://app; base-uri 'none'; form-action 'none'"
    nonisolated static let files = [
        "/index.html": "text/html", "/app.css": "text/css", "/app.js": "text/javascript",
        "/hive/theme.js": "text/javascript", "/hive/style.css": "text/css", "/hive/marks.js": "text/javascript", "/hive/reply.js": "text/javascript", "/hive/comb.js": "text/javascript", "/hive/portraits.json": "application/json",
        "/hive/three.module.min.js": "text/javascript", "/hive/three.core.min.js": "text/javascript",
    ]

    private let node: Node
    private let login = LoginItem()
    private var ready = false
    private var reported = ""
    private var watch: Set<AnyCancellable> = []

    private(set) lazy var view: WKWebView = {
        let settings = WKWebViewConfiguration()
        settings.websiteDataStore = .nonPersistent()
        settings.setURLSchemeHandler(self, forURLScheme: Self.scheme)
        settings.userContentController.add(self, name: "app")
        let view = PageWebView(frame: .zero, configuration: settings)
        view.navigationDelegate = self
        view.uiDelegate = self
        view.underPageBackgroundColor = Self.background
        // The published values change after this signal, so read them on the next turn.
        node.objectWillChange.merge(with: login.objectWillChange)
            .debounce(for: .milliseconds(30), scheduler: DispatchQueue.main)
            .sink { [weak self] in self?.show() }
            .store(in: &watch)
        view.load(URLRequest(url: Self.home))
        return view
    }()

    static let background = NSColor(name: nil) { look in
        look.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua ? shade(0x18, 0x18, 0x18) : shade(0xFF, 0xFF, 0xFF)
    }
    nonisolated private static func shade(_ red: CGFloat, _ green: CGFloat, _ blue: CGFloat) -> NSColor {
        NSColor(srgbRed: red / 255, green: green / 255, blue: blue / 255, alpha: 1)
    }

    private let confirm: @MainActor (_ title: String, _ text: String, _ action: String) -> Bool

    init(node: Node, confirm: (@MainActor (String, String, String) -> Bool)? = nil) {
        self.node = node
        self.confirm = confirm ?? Page.dialog
    }

    struct State: Encodable {
        struct Agent: Encodable { let id, version, path: String; let signedIn: Bool? }
        struct Task: Encodable {
            let id, agent, body, state, reply, session, folder: String
            let steps: Int
            let updated: Double
            let openable, here: Bool
        }
        let phase, title, tone, reason, code, name, folder, folderLabel, theme: String
        let ask, login: Bool
        let agents: [Agent]
        let tasks: [Task]
        let around: Around
        let stores: [String]
        let sessions: [String: SessionList]
        let reading: OpenSession?
        let readingOpens: Bool
        let account: CloudAccount
        let talks: [String: CloudTalk]
        let keeps, store, listed, agreed: Bool
        let swarms: [Swarm]
        let opened, home: String
    }

    func state() -> State {
        var code = "", reason = ""
        if case let .pairing(value) = node.phase { code = value }
        if case let .failed(value) = node.phase { reason = value }
        let phase = node.phase.shown
        return State(
            phase: phase.id, title: phase.title, tone: phase.tone, reason: reason, code: code, name: node.name,
            folder: node.folder, folderLabel: NSString(string: node.folder).abbreviatingWithTildeInPath,
            theme: node.theme.rawValue,
            ask: !node.auto, login: login.enabled,
            agents: (Variant.store ? [] : node.agents).map { .init(id: $0.id, version: $0.version, path: $0.path, signedIn: $0.signedIn) },
            tasks: node.tasks.map {
                .init(id: $0.id, agent: $0.agent, body: $0.body, state: $0.state, reply: $0.reply, session: $0.session ?? "", folder: $0.folder, steps: $0.steps,
                      updated: $0.updated.timeIntervalSince1970 * 1000, openable: Desktop.opener(for: $0, agents: node.agents) != nil, here: $0.here)
            },
            around: node.around, stores: node.stores, sessions: node.sessions, reading: node.reading,
            readingOpens: sessionOpener() != nil, account: node.account, talks: node.talks, keeps: node.keepsAccount, store: Variant.store, listed: node.listed, agreed: node.agreed,
            swarms: node.swarms, opened: node.opened, home: NSHomeDirectory())
    }

    private func sessionOpener() -> (() -> Void)? {
        guard let open = node.reading, let kept = node.sessions[open.agent]?.items.first(where: { $0.id == open.id }) else { return nil }
        return Desktop.opener(session: open.id, of: open.agent, folder: kept.folder, agents: node.agents)
    }

    private func show() {
        guard ready, let data = try? JSONEncoder().encode(state()) else { return }
        view.callAsyncJavaScript(
            "show(JSON.parse(state)); return true", arguments: ["state": String(decoding: data, as: UTF8.self)], in: nil, in: .page
        ) { [weak self] result in
            guard let self else { return }
            // check.sh reads these lines.
            switch result {
            case .success:
                let phase = self.node.phase.shown.id
                if phase != self.reported { self.reported = phase; print("page shows \(phase)"); fflush(stdout) }
            case let .failure(error): print("page failed: \(error)"); fflush(stdout)
            }
        }
    }

    func userContentController(_: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.frameInfo.isMainFrame, message.frameInfo.securityOrigin.protocol == Self.scheme,
              let body = message.body as? [String: Any], let name = body["do"] as? String else { return }
        act(name, id: body["id"] as? String ?? "", text: body["text"] as? String ?? "", on: body["on"] as? Bool, more: body)
    }

    func act(_ name: String, id: String = "", text: String = "", on: Bool? = nil, more: [String: Any] = [:]) {
        let task = node.tasks.first { $0.id == id }, swarm = node.swarms.first { $0.id == id }, agent = node.agents.first { $0.id == id }
        switch name {
        case "ready":
            ready = true
            reported = ""
            show()
        case "failed": print("page failed: \(text)"); fflush(stdout)
        case "library": ChatLibrary.present()
        case "hive": NSWorkspace.shared.open(address(of: id))
        case "start":
            if !text.isEmpty { node.name = text }
            node.start()
        case "pause": node.pause()
        case "folder": chooseFolder()
        case "usage": if !Variant.store { Desktop.openUsage() }
        case "approve": if let task, task.state == "waiting" { node.approve(task) }
        case "decline": if let task, task.state == "waiting" { node.decline(task) }
        case "stop": if let task, task.state == "working" || task.here { node.stop(task) }
        case "open": if let task { Desktop.opener(for: task, agents: node.agents)?() }
        case "sessions": node.listSessions(of: id)
        case "session": node.read(session: id, of: text)
        case "closeSession": node.closeSession()
        case "openSession": sessionOpener()?()
        case "signIn": if let agent { Desktop.signIn(agent) }
        // Sending is the approval: the person typed it in this window.
        case "say":
            if let agent, !text.isEmpty { node.ask(agent, text, task: more["task"] as? String ?? "", session: more["session"] as? String ?? "") }
        case "opened": node.opened = text
        case "swarmPlan": node.plan(id, goal: text, lead: more["lead"] as? String ?? "", members: more["members"] as? [String] ?? [])
        // Pressing this under the plan is the approval of its steps.
        case "swarmRun": if let swarm { node.run(swarm, steps: more["steps"] as? [[String: Any]]) }
        case "swarmStop": if let swarm { node.stop(swarm) }
        case "swarmForget": if let swarm { node.forget(swarm) }
        case "cloudSignIn": node.cloudSignIn()
        case "cloudCancel": node.cloudCancel()
        case "copySignIn":
            if let page = node.signInPage {
                NSPasteboard.general.clearContents()
                NSPasteboard.general.setString(page.absoluteString, forType: .string)
            }
        case "cloudSignOut": node.cloudSignOut()
        case "cloudAgree": node.cloudAgree()
        case "cloudOpen": node.cloudOpen(id)
        case "cloudSend": if !text.isEmpty { node.cloudSend(text, to: id) }
        case "cloudRetry": node.cloudRetry(id)
        case "cloudDrop": node.cloudDrop(id)
        case "fresh": if let agent { node.startFresh(agent) }
        case "copy":
            NSPasteboard.general.clearContents()
            NSPasteboard.general.setString(text, forType: .string)
        case "theme": if let theme = Theme(rawValue: text) { node.theme = theme }
        case "login": if let on { login.set(on) }
        // A system dialog asks before a rule is relaxed, so the page alone cannot do it.
        case "ask":
            if on == true { node.auto = false }
            if on == false, confirm(
                "以后直接运行从 Hive 派来的任务？",
                "能登录你的 Hive 账号的人，就能让这台 Mac 上的 CLI 干活。已经在等的任务，和 Claude 插件派来的任务，仍要你批准。", "直接运行"
            ) { node.auto = true }
        case "leave":
            if case .pairing = node.phase { node.leave(); return }
            if confirm("断开这台 Mac？", "它会从 Hive 中移除，未结束的任务会取消。文件不受影响。", "断开") { node.leave() }
        default: break
        }
    }

    /// Hive's own address, with the conversation of an agent that the service listed.
    func address(of id: String) -> URL {
        let known = node.around.agents.contains { $0.agentRef == id }
            || node.around.nodes.contains { computer in computer.agents.contains { "local:\(computer.nodeRef):\($0)" == id } }
        guard known, var parts = URLComponents(url: node.hive, resolvingAgainstBaseURL: false) else { return node.hive }
        parts.fragment = "thread/" + id
        return parts.url ?? node.hive
    }

    private static func dialog(_ title: String, _ text: String, _ action: String) -> Bool {
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = text
        // The first button answers Return, so the safe choice comes first.
        alert.addButton(withTitle: "取消")
        alert.addButton(withTitle: action)
        return alert.runModal() == .alertSecondButtonReturn
    }

    private func chooseFolder() {
        guard node.active.isEmpty else { return }
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.canCreateDirectories = true
        panel.prompt = "选择"
        if panel.runModal() == .OK, let url = panel.url, node.active.isEmpty { node.use(folder: url.path) }
    }

    func webView(_: WKWebView, start task: WKURLSchemeTask) {
        guard let url = task.request.url, url.host == "app", let type = Self.files[url.path],
              let data = try? Data(contentsOf: Bundle.main.bundleURL.appendingPathComponent("Contents/Resources/page" + url.path)),
              let reply = HTTPURLResponse(url: url, statusCode: 200, httpVersion: "HTTP/1.1", headerFields: [
                  "Content-Type": type + "; charset=utf-8", "Content-Security-Policy": Self.policy, "Cache-Control": "no-store",
              ])
        else { return task.didFailWithError(URLError(.fileDoesNotExist)) }
        task.didReceive(reply)
        task.didReceive(data)
        task.didFinish()
    }

    func webView(_: WKWebView, stop _: WKURLSchemeTask) {}

    func webView(_: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
        guard let url = action.request.url else { return .cancel }
        if url == Self.home { return .allow }
        // Links in a reply open in the browser, never in this window.
        if action.navigationType == .linkActivated, url.scheme == "https" { NSWorkspace.shared.open(url) }
        return .cancel
    }

    func webViewWebContentProcessDidTerminate(_ view: WKWebView) {
        ready = false
        view.load(URLRequest(url: Self.home))
    }
}

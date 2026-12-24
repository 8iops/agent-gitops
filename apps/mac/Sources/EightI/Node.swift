import AppKit
import Foundation

struct LocalAgent: Decodable, Identifiable {
    let id: String
    let version: String
    let path: String
    /// Nil when the CLI cannot tell. Sign-in is the CLI's own, so 8i only opens it.
    var signedIn: Bool?
    var name: String { ["codex": "Codex", "claude": "Claude Code", "agy": "Antigravity", "grok": "Grok Build"][id] ?? id }
}

struct NodeTask: Identifiable {
    let id: String
    let agent: String
    let body: String
    var state: String
    var reply = ""
    var steps = 0
    var session: String?
    var folder = ""
    /// The person typed it in this window, so Hive does not know it.
    var here = false
    var updated = Date()
}

/// What Hive shows around this Mac: hosted agents and the owner's other computers.
/// The service sends names, times and counts only.
struct Around: Codable, Equatable {
    struct Agent: Codable, Equatable {
        let agentRef, name: String
        let seenAt: Double?
        let tasks, open: Int
        let working: Bool
    }
    struct Computer: Codable, Equatable {
        let nodeRef, name: String
        let agents: [String]
        let online: Bool
    }
    var agents: [Agent] = []
    var nodes: [Computer] = []
}

/// A conversation that an agent app keeps on this Mac. It is shown here and never sent anywhere.
struct LocalSession: Codable, Equatable {
    let id, title, folder: String
    let updated: Double
}
struct SessionList: Encodable, Equatable {
    var items: [LocalSession] = []
    var error = ""
}
struct OpenSession: Encodable, Equatable {
    struct Message: Codable, Equatable { let role, text: String }
    let agent, id: String
    var messages: [Message]?
    var error = ""
}

/// Messages between the signed-in person and one hosted agent, oldest first.
struct CloudTalk: Encodable, Equatable {
    struct Message: Codable, Equatable { let id, state, body, reply, at: String }
    var messages: [Message] = []
    var error = ""
}
struct CloudAccount: Encodable, Equatable {
    /// `signedOut`, `waiting` for the browser, or `signedIn`.
    var state = "signedOut"
    var message = ""
}

/// One line from `eighti node run`. Fields depend on the event.
struct NodeEvent: Decodable {
    var event: String
    var state: String?
    var userCode: String?
    var verificationUri: String?
    var agents: [LocalAgent]?
    var taskRef: String?
    var agent: String?
    var body: String?
    var reply: String?
    var steps: Int?
    var session: String?
    var message: String?
    var hive: Around?
    var stores: [String]?
    var sessions: [LocalSession]?
    var id: String?
    var messages: [OpenSession.Message]?
    var here: Bool?
    var url: String?
    var cloud: [CloudTalk.Message]?
}

/// Owns the bundled node program. The program holds the key, the queue and the rules;
/// this class shows its events and passes on what the person decides.
@MainActor
final class Node: ObservableObject {
    enum Phase: Equatable {
        case setup, starting, pairing(code: String), expired
        case online, offline, suspended, paused, failed(String)
    }

    @Published private(set) var phase = Phase.setup
    @Published private(set) var agents: [LocalAgent] = []
    @Published private(set) var tasks: [NodeTask] = []
    @Published private(set) var around = Around()
    /// Agent apps that keep conversations on this Mac, also those without a CLI.
    @Published private(set) var stores: [String] = []
    @Published private(set) var sessions: [String: SessionList] = [:]
    @Published private(set) var reading: OpenSession?
    @Published private(set) var account = CloudAccount()
    @Published private(set) var talks: [String: CloudTalk] = [:]
    @Published private(set) var hive = URL(string: "https://eighti.service.re8ch.com/hive/")!
    @Published var folder: String { didSet { defaults.set(folder, forKey: "folder") } }
    @Published var name: String { didSet { defaults.set(name, forKey: "name") } }
    @Published var theme: Theme {
        didSet {
            defaults.set(theme.rawValue, forKey: "theme")
            NSApp?.appearance = theme.appearance
        }
    }
    @Published var auto: Bool {
        didSet {
            defaults.set(auto, forKey: "auto")
            send(["do": "auto", "value": auto])
        }
    }

    var onWaiting: ((NodeTask) -> Void)?
    /// Good for one sign-in, so that the person can use another browser for it.
    private(set) var signInPage: URL?
    var openInBrowser: (URL) -> Void = { NSWorkspace.shared.open($0) }
    private let defaults: UserDefaults
    private var process: Process?
    private var input: FileHandle?
    private var buffer = Data()
    private var lastError = ""

    var waiting: [NodeTask] { tasks.filter { $0.state == "waiting" } }
    var active: [NodeTask] { tasks.filter { ["approved", "working"].contains($0.state) } }
    var recent: [NodeTask] {
        tasks.filter { !["waiting", "approved", "working"].contains($0.state) }.sorted { $0.updated > $1.updated }
    }

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        folder = defaults.string(forKey: "folder")
            ?? FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("8i").path
        name = defaults.string(forKey: "name") ?? Host.current().localizedName ?? "Mac"
        theme = defaults.string(forKey: "theme").flatMap(Theme.init(rawValue:)) ?? .auto
        auto = defaults.bool(forKey: "auto")
    }

    /// Reconnect after a restart of the Mac, but never before the person set it up.
    func resume() {
        if defaults.bool(forKey: "configured") { start() }
    }

    func start() {
        guard process == nil else { return }
        do {
            try FileManager.default.createDirectory(atPath: folder, withIntermediateDirectories: true)
        } catch {
            phase = .failed("无法使用这个文件夹：\(error.localizedDescription)")
            return
        }
        defaults.set(true, forKey: "configured")
        var arguments = ["node", "run", "--attached", "--folder", folder, "--name", shortName]
        if auto { arguments.append("--auto") }
        phase = .starting
        forgetAccount()
        launch(arguments)
    }

    func pause() {
        guard process != nil else { return }
        phase = .paused
        endProcess()
        forgetAccount()
    }

    /// Change the folder. The node program reads it only when it starts.
    func use(folder path: String) {
        folder = path
        guard process != nil else { return }
        pause()
        start()
    }

    /// Remove this Mac from Hive and delete its key.
    func leave() {
        endProcess()
        forgetAccount()
        defaults.set(false, forKey: "configured")
        tasks = []
        around = Around()
        phase = .setup
        let leaving = Process()
        leaving.executableURL = Self.program
        leaving.arguments = ["node", "leave"]
        leaving.standardOutput = FileHandle.nullDevice
        leaving.standardError = FileHandle.nullDevice
        try? leaving.run()
    }

    func approve(_ task: NodeTask) { send(["do": "approve", "taskRef": task.id]) }
    func decline(_ task: NodeTask) { send(["do": "decline", "taskRef": task.id]) }
    func stop(_ task: NodeTask) { send(["do": "stop", "taskRef": task.id]) }
    func listSessions(of agent: String) {
        if stores.contains(agent) { send(["do": "sessions", "agent": agent]) }
    }
    /// Only a conversation from the list can be opened.
    func read(session id: String, of agent: String) {
        guard sessions[agent]?.items.contains(where: { $0.id == id }) == true else { return }
        reading = OpenSession(agent: agent, id: id)
        send(["do": "session", "agent": agent, "id": id])
    }
    func closeSession() { reading = nil }
    /// Run what the person typed, on this Mac and without Hive.
    func ask(_ agent: LocalAgent, _ text: String) { send(["do": "ask", "agent": agent.id, "body": text]) }
    func cloudSignIn() { send(["do": "cloudSignIn"]) }
    func cloudSignOut() { send(["do": "cloudSignOut"]) }
    /// Only agents that Hive listed can be opened or written to. An empty name closes.
    func cloudOpen(_ agent: String) {
        if agent.isEmpty || hosts(agent) { send(["do": "cloudOpen", "to": agent]) }
    }
    func cloudSend(_ text: String, to agent: String) {
        if hosts(agent), account.state == "signedIn" { send(["do": "cloudSend", "to": agent, "body": text]) }
    }
    func cloudRetry(_ id: String) { send(["do": "cloudRetry", "id": id]) }
    func cloudDrop(_ id: String) { send(["do": "cloudDrop", "id": id]) }
    private func hosts(_ agent: String) -> Bool { around.agents.contains { $0.agentRef == agent } }
    /// The sign-in lives in the node program and ends with it.
    private func forgetAccount() {
        account = CloudAccount()
        signInPage = nil
        talks = [:]
    }
    func startFresh(_ agent: LocalAgent) { send(["do": "fresh", "agent": agent.id]) }

    /// Ask again only while something is missing: each look starts every CLI.
    func look() {
        if agents.isEmpty || agents.contains(where: { $0.signedIn == false }) { send(["do": "look"]) }
    }

    /// Close the pipe and wait, so that a running CLI stops before the app is gone.
    func endProcess() {
        guard let running = process else { return }
        process = nil
        running.terminationHandler = nil
        try? input?.close()
        input = nil
        let limit = Date().addingTimeInterval(10)
        while running.isRunning, Date() < limit { usleep(50_000) }
        if running.isRunning { running.terminate() }
    }

    private static var program: URL {
        if let path = ProcessInfo.processInfo.environment["EIGHTI_CLI"] { return URL(fileURLWithPath: path) }
        return Bundle.main.bundleURL.appendingPathComponent("Contents/Helpers/eighti")
    }

    /// The server accepts one line of at most 60 characters.
    private var shortName: String {
        let line = name.components(separatedBy: .controlCharacters).joined(separator: " ")
            .trimmingCharacters(in: .whitespaces)
        return line.isEmpty ? "Mac" : String(String.UnicodeScalarView(line.unicodeScalars.prefix(60)))
    }

    private func launch(_ arguments: [String]) {
        let child = Process(), stdin = Pipe(), stdout = Pipe(), stderr = Pipe()
        child.executableURL = Self.program
        child.arguments = arguments
        child.standardInput = stdin
        child.standardOutput = stdout
        child.standardError = stderr
        buffer = Data()
        lastError = ""
        stdout.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty { handle.readabilityHandler = nil }
            DispatchQueue.main.async { self?.read(data, from: child) }
        }
        stderr.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty { handle.readabilityHandler = nil }
            let text = String(decoding: data, as: UTF8.self)
            DispatchQueue.main.async { self?.lastError = String(((self?.lastError ?? "") + text).suffix(400)) }
        }
        child.terminationHandler = { [weak self] ended in
            // Let the last lines arrive before the end is handled.
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) { self?.ended(ended) }
        }
        do {
            try child.run()
            process = child
            input = stdin.fileHandleForWriting
        } catch {
            phase = .failed("无法启动 8i 节点程序：\(error.localizedDescription)")
        }
    }

    private func ended(_ child: Process) {
        guard child === process else { return }
        process = nil
        input = nil
        forgetAccount()
        if phase == .expired || phase == .setup { return }
        phase = .failed(lastError.isEmpty ? "节点程序意外退出。" : lastError.trimmingCharacters(in: .whitespacesAndNewlines))
        // A crash must not leave the Mac offline until somebody notices.
        DispatchQueue.main.asyncAfter(deadline: .now() + 15) { [weak self] in
            guard let self, case .failed = self.phase else { return }
            self.start()
        }
    }

    private func read(_ data: Data, from child: Process) {
        guard child === process else { return }
        buffer.append(data)
        while let end = buffer.firstIndex(of: 10) {
            let line = buffer[buffer.startIndex..<end]
            if let event = try? JSONDecoder().decode(NodeEvent.self, from: line) { handle(event) }
            buffer.removeSubrange(buffer.startIndex...end)
        }
    }

    func handle(_ event: NodeEvent) {
        switch event.event {
        case "pairing":
            if let url = event.verificationUri.flatMap(URL.init(string:)), url.scheme == "https" { hive = url }
            phase = .pairing(code: event.userCode ?? "")
        case "pairingExpired":
            phase = .expired
        case "paired":
            phase = .starting
        case "agents":
            agents = event.agents ?? []
        case "stores":
            stores = event.stores ?? []
        case "sessions":
            if let agent = event.agent { sessions[agent] = SessionList(items: event.sessions ?? [], error: event.message ?? "") }
        case "session":
            // A late answer must not replace the conversation opened after it.
            if let open = reading, open.agent == event.agent, open.id == event.id {
                reading?.messages = event.messages ?? []
                reading?.error = event.message ?? ""
            }
        case "hive":
            if let hive = event.hive { around = hive }
        case "openUrl":
            if let url = event.url.flatMap(URL.init(string:)), url.scheme == "https" {
                signInPage = url
                openInBrowser(url)
            }
        case "cloud":
            let returned = account.state == "waiting" && event.state == "signedIn"
            account = CloudAccount(state: event.state ?? "signedOut", message: event.message ?? "")
            if account.state == "signedOut" { talks = [:] }
            if account.state != "waiting" { signInPage = nil }
            // The person is in the browser now. Bring them back to the conversation.
            if returned { NSApp?.activate(ignoringOtherApps: true) }
        case "cloudTasks":
            if let agent = event.agent { talks[agent] = CloudTalk(messages: event.cloud ?? [], error: event.message ?? "") }
        case "status":
            switch event.state {
            case "online": phase = .online
            case "offline": phase = .offline
            case "suspended": phase = .suspended
            case "removed":
                defaults.set(false, forKey: "configured")
                tasks = []
                around = Around()
                phase = .setup
            default: break
            }
        case "task", "progress":
            guard let id = event.taskRef else { return }
            let index = tasks.firstIndex { $0.id == id } ?? {
                tasks.append(NodeTask(id: id, agent: event.agent ?? "", body: event.body ?? "", state: "", folder: folder, here: event.here ?? false))
                return tasks.count - 1
            }()
            tasks[index].updated = Date()
            if let reply = event.reply, !reply.isEmpty { tasks[index].reply = reply }
            if let steps = event.steps { tasks[index].steps = steps }
            if let session = event.session { tasks[index].session = session }
            if let state = event.state {
                tasks[index].state = state
                if state == "waiting" { onWaiting?(tasks[index]) }
            }
            if let oldest = recent.dropFirst(50).last { tasks.removeAll { $0.id == oldest.id } }
        default: break
        }
    }

    private func send(_ command: [String: Any]) {
        guard let input, let line = try? JSONSerialization.data(withJSONObject: command) else { return }
        try? input.write(contentsOf: line + Data([10]))
    }
}

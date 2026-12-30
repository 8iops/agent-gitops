import AppKit

// Only the bundled worker holds the node key. Commands travel over inherited pipes.
final class Companion: NSObject, NSApplicationDelegate {
    private let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    private let folder = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("8i")
    private let state = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(
        "Library/Application Support/8i Companion")
    private var pairingCode: String?
    private var worker: Process?
    private var input = Pipe()
    private var buffer = Data()
    private var connection = "正在连接"
    private var agents = [[String: Any]]()
    private var waiting = [String: [String: Any]]()
    private var active = Set<String>()
    private let defaults = UserDefaults.standard

    func applicationDidFinishLaunching(_ notification: Notification) {
        start()
    }

    @objc private func start() {
        guard worker == nil else { return }
        buffer.removeAll()
        pairingCode = nil
        let process = Process(), output = Pipe()
        process.executableURL = Bundle.main.bundleURL.appendingPathComponent("Contents/Helpers/eighti")
        process.arguments = ["node", "run", "--attached", "--name", "Macmini · Companion", "--folder", folder.path, "--state", state.path]
        var env = ProcessInfo.processInfo.environment.filter { !$0.key.hasPrefix("EIGHTI_") }
        env["EIGHTI_COMPANION"] = "1"
        process.environment = env
        input = Pipe()
        process.standardInput = input
        process.standardOutput = output
        process.standardError = FileHandle.nullDevice
        buffer.removeAll()
        output.fileHandleForReading.readabilityHandler = { [weak self, weak process] handle in
            let chunk = handle.availableData
            if chunk.isEmpty { handle.readabilityHandler = nil; return }
            DispatchQueue.main.async {
                guard let self, let process, self.worker === process else { return }
                self.read(chunk)
            }
        }
        process.terminationHandler = { [weak self] child in
            DispatchQueue.main.async {
                guard let self, self.worker === child else { return }
                self.worker = nil
                self.pairingCode = nil
                self.agents = []
                self.waiting.removeAll()
                self.active.removeAll()
                if self.connection != "配对码过期 · 请重新连接" { self.connection = "连接已停止 · 请重新连接" }
                self.render()
            }
        }
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
            worker = process
            connection = "正在检测 CLI"
            try process.run()
        } catch {
            worker = nil
            connection = "启动失败 · 请检查本机权限"
        }
        render()
    }

    private func read(_ data: Data) {
        buffer.append(data)
        while let end = buffer.firstIndex(of: 10) {
            let line = buffer.prefix(upTo: end)
            buffer.removeSubrange(...end)
            guard let event = try? JSONSerialization.jsonObject(with: line) as? [String: Any] else { continue }
            switch event["event"] as? String {
            case "pairing":
                pairingCode = event["userCode"] as? String
                connection = "在 Hive 的“连接电脑”中输入配对码"
            case "paired":
                pairingCode = nil
                connection = "已配对 · 正在检测 CLI"
            case "pairingExpired":
                pairingCode = nil
                connection = "配对码过期 · 请重新连接"
            case "agents":
                agents = event["agents"] as? [[String: Any]] ?? []
            case "inventory":
                // Retain only the acknowledged capability fields, never tasks or credentials.
                let fields = ["id", "version", "signedIn", "running"]
                let rows = event["reported"] as? [[String: Any]] ?? []
                defaults.set(rows.map { $0.filter { fields.contains($0.key) && !($0.value is NSNull) } }, forKey: "reportedAgents")
                defaults.set(Date(), forKey: "lastSync")
            case "status":
                let status = event["state"] as? String ?? ""
                connection = ["online":"已连接 Hive", "connecting":"连接中", "suspended":"已暂停", "removed":"已解除配对"][status] ?? "离线 · 正在重连"
            case "task":
                guard let ref = event["taskRef"] as? String else { continue }
                let status = event["state"] as? String ?? ""
                waiting[ref] = status == "waiting" ? event : nil
                if ["approved", "working"].contains(status) { active.insert(ref) } else { active.remove(ref) }
            default: continue
            }
            render()
        }
    }

    private func send(_ command: [String: String]) {
        guard worker?.isRunning == true, var data = try? JSONSerialization.data(withJSONObject: command) else { return }
        data.append(10)
        try? input.fileHandleForWriting.write(contentsOf: data)
    }

    private func render() {
        item.button?.title = waiting.isEmpty ? "⬡ 8i" : "⬡ 8i · \(waiting.count)"
        item.button?.toolTip = connection
        let menu = NSMenu()
        func row(_ title: String, _ action: Selector? = nil, _ ref: String? = nil) {
            let entry = NSMenuItem(title: title, action: action, keyEquivalent: "")
            entry.target = self
            entry.representedObject = ref
            menu.addItem(entry)
        }
        row(connection)
        if let code = pairingCode { row("配对码  " + code) }
        for agent in agents {
            let id = agent["id"] as? String ?? ""
            let name = id == "agy" ? "Agy" : "Codex"
            let login = agent["signedIn"] as? Bool
            row(name + "   " + (login == true ? "已登录" : login == false ? "待登录" : "登录未确认"))
            if login == false { row("登录 " + name + "…", #selector(loginCLI(_:)), id) }
        }
        menu.addItem(.separator())
        for (ref, event) in waiting {
            row("审批任务 · " + (event["agent"] as? String ?? ""), #selector(review(_:)), ref)
        }
        if !active.isEmpty { row("正在执行 \(active.count) 项任务") }
        row("打开 Hive", #selector(openHive))
        if worker == nil { row("重新连接", #selector(start)) }
        else { row("刷新 CLI 状态", #selector(refresh)) }
        row("退出 8i Companion", #selector(quit))
        item.menu = menu
    }

    @objc private func review(_ sender: NSMenuItem) {
        guard let ref = sender.representedObject as? String, let task = waiting[ref],
              let body = task["body"] as? String, let agent = task["agent"] as? String else { return }
        let alert = NSAlert()
        alert.messageText = "允许 \(agent) 在 ~/8i 执行此任务？"
        alert.informativeText = body
        alert.addButton(withTitle: "稍后")
        alert.addButton(withTitle: "拒绝")
        alert.addButton(withTitle: "批准执行")
        let response = alert.runModal()
        guard waiting[ref] != nil, response != .alertFirstButtonReturn else { return }
        guard response == .alertSecondButtonReturn || response == .alertThirdButtonReturn else { return }
        send(["do":response == .alertThirdButtonReturn ? "approve" : "decline", "taskRef":ref])
    }

    @objc private func loginCLI(_ sender: NSMenuItem) {
        guard let id = sender.representedObject as? String,
              let path = agents.first(where: { $0["id"] as? String == id })?["path"] as? String else { return }
        let file = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".command")
        let escaped = path.replacingOccurrences(of: "'", with: "'\\''")
        let command = "#!/bin/sh\nrm -f -- \"$0\"\nexec '\(escaped)' login\n"
        if FileManager.default.createFile(atPath: file.path, contents: Data(command.utf8), attributes: [.posixPermissions: 0o700]) {
            NSWorkspace.shared.open(file)
        }
    }
    @objc private func refresh() { send(["do":"look"]) }
    @objc private func openHive() { NSWorkspace.shared.open(URL(string:"https://8i.fyi/hive/")!) }
    @objc private func quit() { NSApp.terminate(nil) }
    func applicationWillTerminate(_ notification: Notification) {
        try? input.fileHandleForWriting.close()
    }
}

let app = NSApplication.shared
let companion = Companion()
app.delegate = companion
app.setActivationPolicy(.accessory)
app.run()

import AppKit

/// Hands work over to the vendors' own apps and sign-ins.
@MainActor
enum Desktop {
    /// Nil when the desktop app is missing or cannot open one conversation.
    static func opener(for task: NodeTask, agents: [LocalAgent]) -> (() -> Void)? {
        task.session.flatMap { opener(session: $0, of: task.agent, folder: task.folder, agents: agents) }
    }

    static func opener(session: String, of agent: String, folder: String, agents: [LocalAgent]) -> (() -> Void)? {
        guard isIdentifier(session) else { return nil }
        switch agent {
        case "codex":
            guard let url = URL(string: "codex://threads/\(session)"),
                  NSWorkspace.shared.urlForApplication(toOpen: url) != nil else { return nil }
            return { NSWorkspace.shared.open(url) }
        case "claude":
            guard let claude = agents.first(where: { $0.id == "claude" }),
                  NSWorkspace.shared.urlForApplication(withBundleIdentifier: "com.anthropic.claudefordesktop") != nil
            else { return nil }
            // Claude Code finds a conversation only from the folder it ran in.
            return { terminal([claude.path, "--desktop", "--resume", session], folder: folder) }
        default: return nil
        }
    }

    static func signIn(_ agent: LocalAgent) {
        switch agent.id {
        case "codex": terminal([agent.path, "login"], folder: NSHomeDirectory())
        case "claude": terminal([agent.path, "auth", "login"], folder: NSHomeDirectory())
        default: break
        }
    }

    /// CodexBar shows how much of each provider's limit is used. Two copies would both sit in the
    /// menu bar, so one that the person installed comes before the one inside 8i.
    static func openUsage() {
        let app = NSWorkspace.shared.urlForApplication(withBundleIdentifier: "com.steipete.codexbar")
            ?? Bundle.main.bundleURL.appendingPathComponent("Contents/Helpers/CodexBar.app")
        NSWorkspace.shared.openApplication(at: app, configuration: .init()) { _, error in
            guard let error else { return }
            DispatchQueue.main.async { NSAlert(error: error).runModal() }
        }
    }

    nonisolated static func isIdentifier(_ text: String) -> Bool {
        !text.isEmpty && text.utf8.allSatisfy { $0 == 45 || (48...57).contains($0) || (65...90).contains($0) || (97...122).contains($0) }
    }

    nonisolated static func script(_ command: [String], folder: String) -> String {
        let quoted = ([folder] + command).map { "'" + $0.replacingOccurrences(of: "'", with: "'\\''") + "'" }
        return "#!/bin/sh\nrm -f \"$0\"\ncd \(quoted[0]) && exec \(quoted.dropFirst().joined(separator: " "))\n"
    }

    /// These commands need a terminal. Terminal runs a .command file without asking for Automation access.
    private static func terminal(_ command: [String], folder: String) {
        let file = FileManager.default.temporaryDirectory.appendingPathComponent("8i-\(UUID().uuidString).command")
        guard FileManager.default.createFile(
            atPath: file.path, contents: Data(script(command, folder: folder).utf8), attributes: [.posixPermissions: 0o700]
        ) else { return }
        NSWorkspace.shared.open(file)
    }
}

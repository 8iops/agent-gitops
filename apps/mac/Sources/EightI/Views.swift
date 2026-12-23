import AppKit
import SwiftUI

private let gold = Color(red: 1, green: 0.75, blue: 0.25)

extension Node.Phase {
    var title: String {
        switch self {
        case .setup: return "还没有连接"
        case .starting: return "正在连接"
        case .pairing: return "等你在 Hive 中确认"
        case .expired: return "配对代码已过期"
        case .online: return "在线"
        case .offline: return "离线，正在重试"
        case .suspended: return "你的组织成员资格已暂停"
        case .paused: return "已暂停收取任务"
        case .failed: return "没有运行"
        }
    }
    var color: Color {
        switch self {
        case .online: return .green
        case .starting, .pairing: return gold
        case .failed, .expired: return .orange
        default: return .gray
        }
    }
}

private let stateNames = [
    "approved": "排队中", "working": "正在运行", "completed": "已完成", "failed": "未完成",
    "declined": "已拒绝", "interrupted": "已中断", "cancelled": "已取消",
]

struct ContentView: View {
    @ObservedObject var node: Node

    var body: some View {
        Group {
            switch node.phase {
            case .setup, .expired: SetupView(node: node)
            case let .pairing(code): PairingView(node: node, code: code)
            default: WorkView(node: node)
            }
        }
        .frame(minWidth: 460, minHeight: 520)
        .tint(gold)
    }
}

struct SetupView: View {
    @ObservedObject var node: Node

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            Text("把这台 Mac 接入蜂巢").font(.title.weight(.semibold))
            Text("8i 会调用这台 Mac 上已经安装并登录的 Codex、Claude Code 或 agy，运行你在 Hive 里派给它们的任务。只有你能派发。每个任务都要先在这里批准。")
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            if node.phase == .expired {
                Label("上一个代码已过期，请重新获取。", systemImage: "clock").foregroundStyle(.orange)
            }
            Form {
                TextField("名称", text: $node.name)
                LabeledContent("任务文件夹") { FolderButton(node: node) }
            }
            .formStyle(.grouped)
            .scrollDisabled(true)
            .frame(height: 130)
            Text("任务从这个文件夹开始。各 CLI 自己的沙箱和权限设置仍然有效。8i 只上传回复和步骤类型，不上传命令、路径或输出。")
                .font(.callout).foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            Spacer()
            Button("获取配对代码") { node.start() }
                .buttonStyle(.borderedProminent).controlSize(.large)
                .foregroundStyle(.black)
                .keyboardShortcut(.defaultAction)
        }
        .padding(28)
    }
}

struct FolderButton: View {
    @ObservedObject var node: Node

    var body: some View {
        Button(NSString(string: node.folder).abbreviatingWithTildeInPath) {
            let panel = NSOpenPanel()
            panel.canChooseDirectories = true
            panel.canChooseFiles = false
            panel.canCreateDirectories = true
            panel.prompt = "选择"
            if panel.runModal() == .OK, let url = panel.url { node.use(folder: url.path) }
        }
        .disabled(!node.active.isEmpty)
        .help(node.active.isEmpty ? "选择任务文件夹" : "任务结束后才能更换")
    }
}

struct PairingView: View {
    @ObservedObject var node: Node
    let code: String

    var body: some View {
        VStack(spacing: 20) {
            Spacer()
            Text("在 Hive 中输入这个代码").font(.title2.weight(.semibold))
            Text(code)
                .font(.system(size: 44, weight: .medium, design: .monospaced))
                .textSelection(.enabled)
                .accessibilityLabel(code.map(String.init).joined(separator: " "))
            Text("登录 Hive，选择“连接电脑”。代码 10 分钟内有效。")
                .foregroundStyle(.secondary)
            HStack {
                Button("复制代码") {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(code, forType: .string)
                }
                Button("打开 Hive") { NSWorkspace.shared.open(node.hive) }
                    .buttonStyle(.borderedProminent).foregroundStyle(.black)
            }
            .controlSize(.large)
            Spacer()
            Button("取消") { node.leave() }.buttonStyle(.link)
        }
        .padding(28)
        .frame(maxWidth: .infinity)
    }
}

struct WorkView: View {
    @ObservedObject var node: Node
    @StateObject private var login = LoginItem()
    @State private var confirmAuto = false
    @State private var confirmLeave = false

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 8) {
                Circle().fill(node.phase.color).frame(width: 9, height: 9).accessibilityHidden(true)
                Text(node.phase.title).font(.headline)
                Text(node.name).foregroundStyle(.secondary).lineLimit(1)
                Spacer()
                if node.phase == .paused { Button("继续") { node.start() } }
                Button("打开 Hive") { NSWorkspace.shared.open(node.hive) }
            }
            .padding(16)
            Divider()
            List {
                if case let .failed(reason) = node.phase {
                    Section {
                        Text(reason).foregroundStyle(.orange).textSelection(.enabled)
                        Button("立即重试") { node.start() }
                    }
                }
                if !node.waiting.isEmpty {
                    Section("等你批准") { ForEach(node.waiting) { WaitingRow(node: node, task: $0) } }
                }
                if !node.active.isEmpty {
                    Section("进行中") {
                        ForEach(node.active) { task in
                            HStack {
                                TaskRow(task: task)
                                if task.state == "working" { Button("停止") { node.stop(task) } }
                            }
                        }
                    }
                }
                Section("最近") {
                    if node.recent.isEmpty { Text("还没有任务。在 Hive 中选择这台 Mac 上的 agent，给它派一个。").foregroundStyle(.secondary) }
                    ForEach(node.recent) { task in
                        HStack {
                            TaskRow(task: task)
                            if let open = Desktop.opener(for: task, agents: node.agents) {
                                Button("在桌面版中打开", action: open)
                            }
                        }
                    }
                    if node.recent.contains(where: { Desktop.opener(for: $0, agents: node.agents) != nil }) {
                        Text("在桌面版里接着聊，会按桌面版自己的权限运行，不再经过 8i 批准。").font(.callout).foregroundStyle(.secondary)
                    }
                }
                Section("这台 Mac 上的 CLI") {
                    if node.agents.isEmpty && node.phase != .starting {
                        Text("没有找到 Codex、Claude Code 或 agy。请先安装并登录 ChatGPT 或 Claude 桌面版，或者其中一个 CLI。").foregroundStyle(.secondary)
                    }
                    ForEach(node.agents) { agent in
                        HStack {
                            Text(agent.name)
                            Text(agent.version).foregroundStyle(.secondary).lineLimit(1)
                            Spacer()
                            if agent.signedIn == false {
                                Text("未登录").foregroundStyle(.orange)
                                Button("登录") { Desktop.signIn(agent) }.help("在“终端”中打开这个 CLI 自己的登录")
                            }
                            Button("开始新对话") { node.startFresh(agent) }
                                .help("下一个任务不再接着上一次的对话")
                        }
                        .help(agent.path)
                    }
                }
                Section("设置") {
                    LabeledContent("任务文件夹") { FolderButton(node: node) }
                    Toggle("每个任务都先问我", isOn: Binding(
                        get: { !node.auto },
                        set: { ask in if ask { node.auto = false } else { confirmAuto = true } }
                    ))
                    Toggle("登录 Mac 时启动", isOn: Binding(get: { login.enabled }, set: { login.set($0) }))
                    Button("断开这台 Mac", role: .destructive) { confirmLeave = true }
                }
            }
        }
        .confirmationDialog("以后直接运行从 Hive 派来的任务？", isPresented: $confirmAuto) {
            Button("直接运行") { node.auto = true }
        } message: {
            Text("能登录你的 Hive 账号的人，就能让这台 Mac 上的 CLI 干活。已经在等的任务，和 Claude 插件派来的任务，仍要你批准。")
        }
        .confirmationDialog("断开这台 Mac？", isPresented: $confirmLeave) {
            Button("断开", role: .destructive) { node.leave() }
        } message: {
            Text("它会从 Hive 中移除，未结束的任务会取消。文件不受影响。")
        }
    }
}

struct WaitingRow: View {
    @ObservedObject var node: Node
    let task: NodeTask

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(LocalAgent(id: task.agent, version: "", path: "").name).font(.callout).foregroundStyle(.secondary)
            // The whole text is shown, because this is what the person approves.
            Text(task.body).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
            HStack {
                Button("运行") { node.approve(task) }.buttonStyle(.borderedProminent).foregroundStyle(.black)
                Button("拒绝") { node.decline(task) }
            }
        }
        .padding(.vertical, 6)
    }
}

struct TaskRow: View {
    let task: NodeTask

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(task.body).lineLimit(2)
            HStack(spacing: 6) {
                Text(stateNames[task.state] ?? task.state)
                Text(LocalAgent(id: task.agent, version: "", path: "").name)
                if task.steps > 0 { Text("\(task.steps) 个步骤") }
                Text(task.updated, style: .time)
            }
            .font(.callout).foregroundStyle(.secondary)
            if !task.reply.isEmpty { Text(task.reply).font(.callout).lineLimit(3).textSelection(.enabled) }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.vertical, 3)
    }
}

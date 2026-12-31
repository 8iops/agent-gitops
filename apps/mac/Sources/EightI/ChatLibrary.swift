import SwiftUI
import UniformTypeIdentifiers

struct SavedChat: Codable, Identifiable {
    struct Turn: Codable { let role, text: String }
    let source, key, title: String
    let turns: [Turn]
    var id: String { source + "/" + key }

    // Adapted from ask-my-chatgpt d38f336, chatgpt-tabs.js (MIT).
    // Project links and /c/ links identify the same durable conversation.
    var original: URL? {
        guard key.range(of: #"\A[A-Za-z0-9-]{1,128}\z"#, options:.regularExpression) != nil else { return nil }
        switch source {
        case "ChatGPT": return URL(string:"https://chatgpt.com/c/" + key)
        case "Claude": return URL(string:"https://claude.ai/chat/" + key)
        default: return nil
        }
    }

    static func parse(_ data: Data) throws -> [SavedChat] {
        typealias Row = [String:Any]
        guard let rows = try JSONSerialization.jsonObject(with:data) as? [Row] else { throw Failure.format }
        return rows.compactMap { row in
            var messages = [Turn]()
            var source = "", key = "", title = ""
            if let nodes = row["mapping"] as? [String:Row], var cursor = row["current_node"] as? String {
                source = "ChatGPT"
                key = row["conversation_id"] as? String ?? row["id"] as? String ?? ""
                title = row["title"] as? String ?? ""
                var visited = Set<String>()
                while let node = nodes[cursor], visited.insert(cursor).inserted {
                    if let m = node["message"] as? Row, let role = (m["author"] as? Row)?["role"] as? String,
                       ["user","assistant"].contains(role), (m["metadata"] as? Row)?["is_visually_hidden_from_conversation"] as? Bool != true,
                       let content = m["content"] as? Row, ["text","multimodal_text"].contains(content["content_type"] as? String ?? "text") {
                        let text = (content["parts"] as? [Any] ?? []).compactMap { $0 as? String }.joined(separator:"\n")
                        if !text.isEmpty { messages.append(Turn(role:role,text:text)) }
                    }
                    guard let parent = node["parent"] as? String else {break}
                    cursor = parent
                }
                messages.reverse()
            } else if let items = row["chat_messages"] as? [Row] {
                source = "Claude"
                key = row["uuid"] as? String ?? ""
                title = row["name"] as? String ?? ""
                for item in items {
                    guard let sender = item["sender"] as? String, ["human","assistant"].contains(sender) else {continue}
                    let parts = (item["content"] as? [Row] ?? []).filter { $0["type"] as? String == "text" }
                    let text = parts.isEmpty ? item["text"] as? String ?? "" : parts.compactMap { $0["text"] as? String }.joined(separator:"\n")
                    if !text.isEmpty { messages.append(Turn(role:sender == "human" ? "user":"assistant",text:text)) }
                }
            }
            let chat = SavedChat(source:source,key:key,title:title.isEmpty ? "未命名对话" : title,turns:messages)
            return !messages.isEmpty && chat.original != nil ? chat : nil
        }
    }

    enum Failure: LocalizedError {
        case format, size
        var errorDescription: String? {
            self == .size ? "文件过大，请选择单个分卷 JSON。" : "未找到可导入的对话。请选择官方导出的 ZIP 或 conversations.json。"
        }
    }

    static func load(_ file: URL) throws -> [SavedChat] {
        let access = file.startAccessingSecurityScopedResource()
        defer { if access { file.stopAccessingSecurityScopedResource() } }
        let limit = 128 * 1024 * 1024
        if file.pathExtension.lowercased() != "zip" {
            guard try file.resourceValues(forKeys:[.fileSizeKey]).fileSize ?? 0 <= limit else { throw Failure.size }
            return try parse(Data(contentsOf:file))
        }
        // In the sandbox `unzip` may not read what the person chose, only a copy in our folder.
        var file = file
        let copy = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".zip")
        defer { try? FileManager.default.removeItem(at:copy) }
        if Variant.store {
            try FileManager.default.copyItem(at:file,to:copy)
            file = copy
        }
        // Stream only conversation JSON. Never extract arbitrary archive paths.
        func unzip(_ args: [String], max: Int) throws -> Data {
            let p = Process(), pipe = Pipe()
            p.executableURL = URL(fileURLWithPath:"/usr/bin/unzip")
            p.arguments = args
            p.standardInput = FileHandle.nullDevice
            p.standardOutput = pipe
            p.standardError = FileHandle.nullDevice
            try p.run()
            var data = Data()
            while let chunk = try pipe.fileHandleForReading.read(upToCount:65536), !chunk.isEmpty {
                if data.count + chunk.count > max { p.terminate(); throw Failure.size }
                data.append(chunk)
            }
            p.waitUntilExit()
            guard p.terminationStatus == 0 else {throw Failure.format}
            return data
        }
        let names = String(decoding:try unzip(["-Z1",file.path],max:8*1024*1024),as:UTF8.self)
        var result = [SavedChat]()
        var remaining = limit
        let files = names.split(separator:"\n").map(String.init).filter {
            $0.range(of:#"^(?:[^/*?\[\]\\]+/)*conversations(?:[-_]\d+)?\.json$"#,options:.regularExpression) != nil
        }
        guard files.count <= 100 else {throw Failure.size}
        for name in files {
            let data = try unzip(["-p",file.path,name],max:remaining)
            remaining -= data.count
            result += try parse(data)
        }
        return result
    }
}

@MainActor struct ChatLibrary: View {
    private static var window: NSWindow?
    static func present() {
        if window == nil {
            let w = NSWindow(contentViewController:NSHostingController(rootView:ChatLibrary()))
            w.title = "本机聊天"
            w.styleMask = [.titled,.closable,.resizable,.miniaturizable]
            w.isReleasedWhenClosed = false
            w.setContentSize(NSSize(width:940,height:640))
            w.center()
            window = w
        }
        window?.makeKeyAndOrderFront(nil)
    }
    @State private var chats = [SavedChat]()
    @State private var selection: String?
    @State private var search = ""
    @State private var status = ""
    @State private var busy = false
    @State private var loaded = false
    @State private var source = "全部"
    private var file: URL {
        FileManager.default.urls(for:.applicationSupportDirectory,in:.userDomainMask)[0]
            .appendingPathComponent("8i/PrivateChats/library.json")
    }
    private var visible: [SavedChat] {
        chats.filter { chat in
            (source == "全部" || source == chat.source) &&
            (search.isEmpty || chat.title.localizedCaseInsensitiveContains(search) ||
             chat.turns.contains { $0.text.localizedCaseInsensitiveContains(search) })
        }
    }
    private func save(_ items: [SavedChat]) {
        do {
            var dir = file.deletingLastPathComponent()
            try FileManager.default.createDirectory(at:dir,withIntermediateDirectories:true,attributes:[.posixPermissions:0o700])
            var values = URLResourceValues()
            values.isExcludedFromBackup = true
            try dir.setResourceValues(values)
            if items.isEmpty {
                if FileManager.default.fileExists(atPath:file.path) {try FileManager.default.removeItem(at:file)}
            } else {
                try JSONEncoder().encode(items).write(to:file,options:.atomic)
                try FileManager.default.setAttributes([.posixPermissions:0o600],ofItemAtPath:file.path)
            }
            chats = items
            selection = items.first?.id
            search = ""
            source = "全部"
            status = ""
        } catch { status = error.localizedDescription }
    }
    private func confirm(_ title:String, _ detail:String, _ action:String) -> Bool {
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = detail
        alert.addButton(withTitle:"取消")
        alert.addButton(withTitle:action)
        return alert.runModal() == .alertSecondButtonReturn
    }
    private func importFile() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.json,.zip]
        panel.message = "选择 ChatGPT 或 Claude 官方导出。仅在本机预览，确认后保存文本。"
        guard panel.runModal() == .OK, let url = panel.url else {return}
        busy = true
        status = "正在本机读取…"
        Task {
            defer { busy = false }
            do {
                let rows = try await Task.detached { try SavedChat.load(url) }.value
                guard !rows.isEmpty else { throw SavedChat.Failure.format }
                var seen = Set<String>()
                let merged = (rows + chats).filter { seen.insert($0.id).inserted }
                let names = Set(rows.map(\.source)).sorted().joined(separator:"、")
                status = ""
                guard confirm("导入 \(names) 的 \(rows.count) 条对话？","新增 \(merged.count - chats.count) 条，同一账号的同编号记录会更新。仅保存本机文本，不发送到 Hive 或 Agent。不保留源文件访问权限。","保存到本机") else {return}
                save(merged)
            } catch {status = error.localizedDescription}
        }
    }
    var body: some View {
        VStack(spacing:0) {
            HStack {
                Label("仅本机 · \(chats.count) 条",systemImage:"lock").foregroundStyle(.secondary)
                Spacer()
                Button("清空本机记录") {
                    if confirm("清空本机聊天？","不会删除官方对话或原始导出文件。","清空") {save([])}
                }.disabled(chats.isEmpty || busy)
                Button("导入 ZIP 或 JSON",action:importFile).buttonStyle(.borderedProminent).disabled(busy || !loaded)
            }.padding()
            if !status.isEmpty { Text(status).foregroundColor(.orange).padding(.bottom,8) }
            Divider()
            HSplitView {
                VStack {
                    Picker("",selection:$source) {ForEach(["全部","ChatGPT","Claude"],id:\.self){Text($0)}}.labelsHidden().pickerStyle(.segmented)
                    TextField("搜索标题或内容",text:$search)
                    List(visible,selection:$selection) { c in
                        VStack(alignment:.leading,spacing:4) {
                            Text(c.title).lineLimit(2)
                            Text("\(c.source) · \(c.turns.count) 条消息").font(.caption).foregroundStyle(.secondary)
                        }.padding(.vertical,4).tag(c.id)
                    }
                }.padding(12).frame(minWidth:225,idealWidth:270,maxWidth:360)
                if let c = visible.first(where:{$0.id == selection}) {
                    VStack {
                        HStack {
                            Text(c.title).font(.headline).lineLimit(1)
                            Spacer()
                            Button("删除") {
                                if confirm("删除本机副本？","原对话不受影响。","删除"){save(chats.filter{$0.id != c.id})}
                            }.disabled(busy)
                            Button("在 \(c.source) 继续 ↗") { if let url=c.original { NSWorkspace.shared.open(url) } }
                        }.padding()
                        Divider()
                        ScrollView {
                            LazyVStack(alignment:.leading,spacing:20) {
                                ForEach(c.turns.indices,id:\.self) { i in
                                    VStack(alignment:.leading,spacing:6) {
                                        Text(c.turns[i].role == "user" ? "我" : c.source).font(.caption.bold()).foregroundStyle(.secondary)
                                        Text(verbatim:c.turns[i].text).textSelection(.enabled)
                                    }
                                }
                            }.padding(24).frame(maxWidth:.infinity,alignment:.leading)
                        }.id(c.id)
                        Text("本机快照 · 重新导入可更新记录").font(.caption).foregroundStyle(.secondary).padding(8)
                    }.frame(minWidth:400)
                } else {
                    VStack(spacing:14) {
                        Image(systemName:"bubble.left.and.bubble.right").font(.largeTitle)
                        Text(chats.isEmpty ? "把普通聊天保存到这台 Mac" : "请选择对话").font(.title2.bold())
                        Text("在官方设置中导出数据，再选择 ZIP 或 conversations.json。\n只读取文本，不同步到云端。继续聊天时请使用原账号。").multilineTextAlignment(.center).foregroundStyle(.secondary)
                        HStack {
                            Link("ChatGPT 导出说明",destination:URL(string:"https://help.openai.com/en/articles/7260999")!)
                            Link("Claude 导出说明",destination:URL(string:"https://support.claude.com/en/articles/9450526-export-your-claude-data")!)
                        }
                    }.frame(minWidth:400,maxWidth:.infinity,maxHeight:.infinity)
                }
            }
        }.frame(minWidth:720,minHeight:440).onAppear {
            guard !loaded else {return}
            do {
                if FileManager.default.fileExists(atPath:file.path) {
                    chats = try JSONDecoder().decode([SavedChat].self,from:Data(contentsOf:file))
                    selection = chats.first?.id
                }
                loaded = true
            } catch {status = "无法读取本机记录，已暂停导入以避免覆盖。"}
        }
    }
}

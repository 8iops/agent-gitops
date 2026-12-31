import WebKit
import XCTest
@testable import EightI

@MainActor
final class NodeTests: XCTestCase {
    private func node() -> Node {
        let suite = "node-tests-\(UUID().uuidString)"
        return Node(defaults: UserDefaults(suiteName: suite)!)
    }
    private func feed(_ node: Node, _ line: String) throws {
        node.handle(try JSONDecoder().decode(NodeEvent.self, from: Data(line.utf8)))
    }

    func testEventsMoveOneTaskThroughItsStates() throws {
        let node = node()
        var asked = 0
        node.onWaiting = { _ in asked += 1 }
        XCTAssertFalse(node.auto, "a new Mac must ask before each task")
        try feed(node, #"{"event":"pairing","userCode":"BCDF-GHJK","verificationUri":"https://example.com/hive/","expiresAt":"x"}"#)
        XCTAssertEqual(node.phase, .pairing(code: "BCDF-GHJK"))
        try feed(node, #"{"event":"agents","agents":[{"id":"codex","version":"1","path":"/x/codex"}]}"#)
        try feed(node, #"{"event":"status","state":"online"}"#)
        XCTAssertEqual(node.phase, .online)
        try feed(node, #"{"event":"task","taskRef":"t","agent":"codex","body":"do it","state":"waiting","reply":""}"#)
        XCTAssertEqual(node.waiting.map(\.body), ["do it"])
        try feed(node, #"{"event":"task","taskRef":"t","agent":"codex","body":"do it","state":"working","reply":"","folder":"/w"}"#)
        XCTAssertEqual(node.active.first?.folder, "/w")
        try feed(node, #"{"event":"progress","taskRef":"t","steps":3,"reply":"half"}"#)
        XCTAssertEqual(node.active.first?.steps, 3)
        try feed(node, #"{"event":"task","taskRef":"t","agent":"codex","body":"do it","state":"completed","reply":"done","session":"s-1"}"#)
        XCTAssertEqual(node.recent.first?.session, "s-1")
        XCTAssertEqual(node.recent.map(\.reply), ["done"])
        XCTAssertEqual(asked, 1)
        try feed(node, #"{"event":"status","state":"removed"}"#)
        XCTAssertEqual(node.phase, .setup)
        XCTAssertTrue(node.tasks.isEmpty)
    }

    func testACommandForTerminalKeepsQuotesAndRefusesOddIdentifiers() {
        XCTAssertEqual(Desktop.script(["/a b/claude", "it's"], folder: "/tmp/x"),
                       "#!/bin/sh\nrm -f \"$0\"\ncd '/tmp/x' && exec '/a b/claude' 'it'\\''s'\n")
        XCTAssertTrue(Desktop.isIdentifier("019b-Ab"))
        XCTAssertFalse(Desktop.isIdentifier("a/b"))
        XCTAssertFalse(Desktop.isIdentifier("a b"))
    }

    func testAnUnsafeHiveAddressIsIgnored() throws {
        let node = node(), before = node.hive
        try feed(node, #"{"event":"pairing","userCode":"X","verificationUri":"file:///etc"}"#)
        XCTAssertEqual(node.hive, before)
    }

    func testThePageShowsTheWholeTaskAndActsOnlyOnKnownOnes() throws {
        let node = node(), page = Page(node: node)
        let body = String(repeating: "长", count: 5000)
        try feed(node, #"{"event":"agents","agents":[{"id":"claude","version":"2","path":"/x","signedIn":false}]}"#)
        try feed(node, #"{"event":"status","state":"online"}"#)
        try feed(node, #"{"event":"task","taskRef":"t","agent":"claude","body":"\#(body)","state":"waiting"}"#)
        let state = page.state()
        XCTAssertEqual([state.phase, state.tone], ["online", "on"])
        XCTAssertEqual(state.tasks.map(\.body), [body])
        XCTAssertEqual(state.store, Variant.store)
        if Variant.store { XCTAssertTrue(state.agents.isEmpty, "the sandbox cannot run them") }
        else { XCTAssertEqual(state.agents.first?.signedIn, false) }
        XCTAssertTrue(state.ask)
        XCTAssertFalse(state.tasks[0].openable)
        for name in ["approve", "stop", "open", "signIn", "fresh", "nonsense"] { page.act(name, id: "other") }
        page.act("ask", on: true)
        XCTAssertFalse(node.auto)
        XCTAssertEqual(node.waiting.count, 1)
    }

    func testHostedAgentsAreShownAndOnlyListedOnesOpenInHive() throws {
        let node = node(), page = Page(node: node)
        try feed(node, #"{"event":"hive","hive":{"organizationRef":"o","agents":[{"agentRef":"minerva","name":"Minerva","seenAt":1700000000000,"tasks":2,"open":1,"working":true},{"agentRef":"clio","name":"Clio","seenAt":null,"tasks":0,"open":0,"working":false}],"nodes":[{"nodeRef":"n2","name":"Air","agents":["codex"],"online":false}]}}"#)
        XCTAssertEqual(page.state().around.agents.map(\.name), ["Minerva", "Clio"])
        XCTAssertEqual(page.address(of: "minerva").fragment, "thread/minerva")
        XCTAssertEqual(page.address(of: "local:n2:codex").fragment, "thread/local:n2:codex")
        XCTAssertEqual(page.address(of: "elsewhere"), node.hive)
        try feed(node, #"{"event":"status","state":"removed"}"#)
        XCTAssertTrue(node.around.agents.isEmpty)
    }

    func testAnAccountListsItsHostedAgentsWithoutAPairing() throws {
        let node = node(), page = Page(node: node)
        try feed(node, #"{"event":"status","state":"hosted"}"#)
        XCTAssertEqual(page.state().phase, "hosted")
        try feed(node, #"{"event":"cloud","state":"signedIn","message":""}"#)
        XCTAssertFalse(page.state().listed)
        try feed(node, #"{"event":"hosted","hosted":[{"centurion":"minerva","name":"Minerva","lastSeenAt":"2023-11-14T22:13:20.123456Z","unfinishedTasks":2},{"centurion":"clio"}]}"#)
        XCTAssertTrue(page.state().listed)
        XCTAssertEqual(page.state().around.agents.map(\.name), ["Minerva", "clio"])
        XCTAssertEqual(page.state().around.agents.map(\.seenAt), [1_700_000_000_000, nil])
        try feed(node, #"{"event":"cloud","state":"signedOut","message":""}"#)
        XCTAssertEqual(page.state().around.agents.isEmpty, Variant.store, "the list ends with the account only without a pairing")
    }

    func testTheStoreAsksBeforeTheFirstMessageOfEachSignIn() throws {
        let suite = "node-tests-\(UUID().uuidString)", defaults = UserDefaults(suiteName: suite)!
        let node = Node(defaults: defaults)
        func signIn() throws {
            try feed(node, #"{"event":"cloud","state":"signedIn","message":""}"#)
            try feed(node, #"{"event":"hosted","hosted":[{"centurion":"minerva"}]}"#)
        }
        node.cloudAgree()
        XCTAssertFalse(node.agreed, "nobody is signed in")
        try signIn()
        XCTAssertEqual(node.cloudSend("hello", to: "minerva"), !Variant.store)
        node.cloudAgree()
        XCTAssertTrue(node.cloudSend("hello", to: "minerva"))
        XCTAssertTrue(Node(defaults: defaults).agreed, "a restart does not ask again")
        node.cloudSignOut()
        XCTAssertFalse(Node(defaults: defaults).agreed)
        try signIn()
        XCTAssertEqual(node.cloudSend("hello", to: "minerva"), !Variant.store)
        node.cloudAgree()
        try feed(node, #"{"event":"cloudKeep","secret":""}"#)
        XCTAssertFalse(node.agreed, "an ended sign-in takes the consent with it")
    }

    func testTheBrowserOpensOnlyForASafeSignIn() throws {
        let node = node()
        var opened: [String] = []
        node.openInBrowser = { opened.append($0.absoluteString) }
        try feed(node, #"{"event":"openUrl","url":"file:///etc/passwd"}"#)
        try feed(node, #"{"event":"openUrl","url":"https://example.com/authorize?x=1"}"#)
        XCTAssertEqual(opened, ["https://example.com/authorize?x=1"])
        XCTAssertEqual(node.signInPage?.host, "example.com")
        try feed(node, #"{"event":"cloud","state":"signedIn","message":""}"#)
        XCTAssertNil(node.signInPage, "a used address is not offered again")
    }

    func testCloudMessagesAreShownUntilTheAccountSignsOut() throws {
        let node = node(), page = Page(node: node)
        XCTAssertEqual(page.state().account.state, "signedOut")
        try feed(node, #"{"event":"cloud","state":"signedIn","message":""}"#)
        try feed(node, #"{"event":"cloudTasks","agent":"minerva","cloud":[{"id":"m","state":"completed","body":"hi","reply":"done","at":"2030-01-01T00:00:00Z"}],"message":""}"#)
        XCTAssertEqual(page.state().talks["minerva"]?.messages.map(\.reply), ["done"])
        try feed(node, #"{"event":"task","taskRef":"here-1","agent":"codex","body":"x","state":"working","here":true}"#)
        XCTAssertEqual(page.state().tasks.map(\.here), [true])
        try feed(node, #"{"event":"cloud","state":"signedOut","message":"again"}"#)
        XCTAssertEqual(page.state().account.message, "again")
        XCTAssertTrue(page.state().talks.isEmpty)
    }

    func testALocalConversationOpensOnlyFromTheList() throws {
        let node = node(), page = Page(node: node)
        try feed(node, #"{"event":"stores","stores":["codex","grok"]}"#)
        try feed(node, #"{"event":"sessions","agent":"grok","sessions":[{"id":"g-1","title":"Plan","folder":"/w","updated":5}]}"#)
        page.act("session", id: "g-2", text: "grok")
        XCTAssertNil(node.reading)
        page.act("session", id: "g-1", text: "grok")
        XCTAssertNil(page.state().reading?.messages, "still reading")
        try feed(node, #"{"event":"session","agent":"grok","id":"g-0","messages":[{"role":"user","text":"late"}]}"#)
        XCTAssertNil(node.reading?.messages)
        try feed(node, #"{"event":"session","agent":"grok","id":"g-1","messages":[{"role":"user","text":"hi"}]}"#)
        XCTAssertEqual(page.state().reading?.messages?.map(\.text), ["hi"])
        try feed(node, #"{"event":"sessions","agent":"codex","sessions":[],"message":"no Codex program"}"#)
        XCTAssertEqual(page.state().sessions["codex"]?.error, "no Codex program")
        page.act("closeSession")
        XCTAssertNil(node.reading)
    }

    func testAPlanIsShownAndAnnouncedOnceWhenItWaits() throws {
        let node = node(), page = Page(node: node)
        var announced: [String] = []
        node.onPlanned = { announced.append($0.goal) }
        func swarm(_ state: String) -> String {
            #"{"id":"w","goal":"ship","lead":"codex","folder":"/w","state":"\#(state)","summary":"","error":"","updated":5,"members":[{"id":"codex","name":"Codex"}],"steps":[{"title":"a","agent":"codex","prompt":"do a","after":[],"state":"","reply":"","steps":0}]}"#
        }
        try feed(node, #"{"event":"swarms","swarms":[]}"#)
        for state in ["planning", "planned", "planned", "running"] {
            try feed(node, #"{"event":"swarm","swarm":\#(swarm(state))}"#)
        }
        XCTAssertEqual(announced, ["ship"])
        XCTAssertEqual(page.state().swarms.map(\.state), ["running"])
        XCTAssertEqual(page.state().swarms.first?.steps.map(\.prompt), ["do a"])
        try feed(node, #"{"event":"swarms","swarms":[]}"#)
        XCTAssertTrue(page.state().swarms.isEmpty)
    }

    func testTheOpenConversationAndTheSignInOutliveTheApp() throws {
        let defaults = UserDefaults(suiteName: "node-tests-\(UUID().uuidString)")!
        var kept = "old"
        let vault = Vault(read: { kept }, write: { kept = $0 })
        let node = Node(defaults: defaults, vault: vault), page = Page(node: node)
        XCTAssertTrue(page.state().keeps)
        page.act("opened", text: "s:codex:a")
        XCTAssertEqual(Page(node: Node(defaults: defaults)).state().opened, "s:codex:a")
        try feed(node, #"{"event":"cloudKeep","secret":"new"}"#)
        XCTAssertEqual(kept, "new")
        node.leave()
        XCTAssertEqual(kept, "", "disconnecting this Mac forgets the sign-in")
        XCTAssertFalse(self.node().keepsAccount)
    }

    func testTheThemeFollowsTheSystemUntilThePersonChooses() {
        let node = node(), page = Page(node: node)
        XCTAssertEqual(page.state().theme, "auto")
        XCTAssertNil(node.theme.appearance)
        page.act("theme", text: "light")
        XCTAssertEqual(page.state().theme, "light")
        page.act("theme", text: "nonsense")
        XCTAssertEqual(node.theme, .light)
    }

    func testARuleIsRelaxedOnlyAfterAYesInTheDialog() {
        let node = node()
        var answer = false, asked = 0
        let page = Page(node: node) { _, _, _ in asked += 1; return answer }
        page.act("ask", on: false)
        XCTAssertFalse(node.auto)
        page.act("ask")
        XCTAssertEqual(asked, 1)
        answer = true
        page.act("ask", on: false)
        XCTAssertTrue(node.auto)
        page.act("ask", on: true)
        XCTAssertFalse(node.auto)
        XCTAssertEqual(asked, 2, "asking again needs no dialog")
    }

    func testThePageFilesExist() {
        let mac = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        let hive = mac.appendingPathComponent("../../runtime/8i/cmd/8i").standardizedFileURL
        for path in Page.files.keys {
            let file = (path.hasPrefix("/hive/") ? hive : mac.appendingPathComponent("Page")).appendingPathComponent(path)
            XCTAssertTrue(FileManager.default.fileExists(atPath: file.path), path)
        }
    }

    /// The styles of Hive hide the map in a narrow window until its phone tabs choose it. The app has no such tabs.
    func testTheFirstViewShowsAtEveryWindowWidth() async throws {
        let mac = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        func text(_ path: String) throws -> String { try String(contentsOf: mac.appendingPathComponent(path), encoding: .utf8) }
        let styles = try text("../../runtime/8i/cmd/8i/hive/style.css") + text("Page/app.css")
        let page = try text("Page/index.html").replacingOccurrences(of: "<script[^>]*></script>|<link[^>]*>", with: "", options: .regularExpression)
        let view = WKWebView(frame: NSRect(x: 0, y: 0, width: 1440, height: 720))
        view.loadHTMLString(page + "<style>\(styles)</style>", baseURL: nil)
        for width in [560.0, 800, 1080, 1440] {
            view.setFrameSize(NSSize(width: width, height: 720))
            for id in ["welcome", "work"] {
                var shown: [String: Any]?
                for _ in 0 ..< 100 where shown?["width"] as? Double != width {
                    try await Task.sleep(nanoseconds: 50_000_000)
                    shown = try await view.callAsyncJavaScript("""
                    const e = document.getElementById(id); if (!e) return {};
                    e.hidden = false; const height = e.offsetHeight; e.hidden = true; return {width: innerWidth, height};
                    """, arguments: ["id": id], contentWorld: .page) as? [String: Any]
                }
                XCTAssertEqual(shown?["width"] as? Double, width)
                XCTAssertGreaterThan(shown?["height"] as? Double ?? 0, 100, "\(id) at \(width)")
            }
        }
    }
}

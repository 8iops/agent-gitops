import XCTest
@testable import EightI

final class ChatLibraryTests: XCTestCase {
    let data = Data(#"""
    [{"conversation_id":"test-18","title":"Branch test","current_node":"b","mapping":{
      "a":{"parent":null,"message":{"author":{"role":"user"},"content":{"parts":["alpha"]}}},
      "stale":{"parent":"a","message":{"author":{"role":"assistant"},"content":{"parts":["excluded"]}}},
      "b":{"parent":"a","message":{"author":{"role":"assistant"},"content":{"parts":["beta"]}}}}},
     {"uuid":"test-18","name":"Claude history","chat_messages":[{"sender":"human","text":"gamma"},{"sender":"assistant","content":[{"type":"thinking","text":"excluded"},{"type":"text","text":"delta"}]}]}]
    """#.utf8)

    func testBranchesRolesAndLinks() throws {
        let rows = try SavedChat.parse(data)
        XCTAssertEqual(rows.count,2)
        XCTAssertEqual(rows.flatMap { $0.turns.map(\.text) },["alpha","beta","gamma","delta"])
        XCTAssertEqual(rows.compactMap { $0.original?.absoluteString },["https://chatgpt.com/c/test-18","https://claude.ai/chat/test-18"])
        XCTAssertNotEqual(rows[0].id,rows[1].id)
    }

    func testRejectUntrustedLinks() {
        for key in ["../other","https://example.com","x?temporary-chat=true","a#x",""] {
            XCTAssertNil(SavedChat(source:"Claude",key:key,title:"",turns:[]).original)
        }
    }

    func testZip() throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at:dir,withIntermediateDirectories:true)
        defer {try? FileManager.default.removeItem(at:dir)}
        try data.write(to:dir.appendingPathComponent("conversations-001.json"))
        try Data("invalid".utf8).write(to:dir.appendingPathComponent("private.json"))
        let p = Process()
        p.currentDirectoryURL = dir
        p.executableURL = URL(fileURLWithPath:"/usr/bin/zip")
        p.arguments = ["-q","export.zip","conversations-001.json","private.json"]
        try p.run()
        p.waitUntilExit()
        XCTAssertEqual(try SavedChat.load(dir.appendingPathComponent("export.zip")).count,2)
    }
}

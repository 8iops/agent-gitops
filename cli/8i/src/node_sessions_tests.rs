use super::*;
use std::os::unix::fs::PermissionsExt;

fn write(home: &Path, path: &str, text: &str) {
    let path = home.join(path);
    std::fs::create_dir_all(path.parent().unwrap()).unwrap();
    std::fs::write(path, text).unwrap();
}
fn said(messages: &[Message]) -> Vec<(&str, &str)> {
    messages
        .iter()
        .map(|m| (m.role.as_str(), m.text.as_str()))
        .collect()
}

#[tokio::test]
async fn claude_sessions_have_the_titles_of_the_desktop_app() {
    let dir = tempfile::tempdir().unwrap();
    let home = dir.path();
    let desktop = "Library/Application Support/Claude/claude-code-sessions/a/b";
    let meta = |id: &str, title: &str, archived: bool| {
        json!({"sessionId":format!("local_{id}"),"cliSessionId":id,"title":title,"cwd":"/work/app",
            "createdAt":1700000000000i64,"lastActivityAt":1700000500000i64,"isArchived":archived})
        .to_string()
    };
    write(
        home,
        &format!("{desktop}/local_1.json"),
        &meta("s-1", "修复登录", false),
    );
    write(
        home,
        &format!("{desktop}/local_2.json"),
        &meta("s-2", "旧的", true),
    );
    let talk = r#"{"type":"user","sessionId":"s","cwd":"/work/app","timestamp":"2026-01-01T00:00:00Z","message":{"role":"user","content":"please fix it"}}
not json
{"type":"assistant","timestamp":"2026-01-01T00:00:01Z","message":{"role":"assistant","content":[{"type":"text","text":"Done."},{"type":"tool_use","id":"t","name":"Bash","input":{"command":"secret"}}]}}
{"type":"user","timestamp":"2026-01-01T00:00:02Z","message":{"role":"user","content":[{"type":"tool_result","tool_use_id":"t","content":"output"}]}}
"#;
    for id in ["s-1", "s-2", "s-3"] {
        write(
            home,
            &format!(".claude/projects/-work-app/{id}.jsonl"),
            talk,
        );
    }
    write(
        home,
        ".claude/projects/-work-app/s-1/subagents/agent-x.jsonl",
        talk,
    );
    assert_eq!(stores(home), ["claude"]);
    let found = list("claude", home.into(), None).await.unwrap();
    let names: Vec<_> = found
        .iter()
        .map(|s| (s.id.as_str(), s.title.as_str()))
        .collect();
    // The archived one is hidden, and a session of the CLI alone is still there.
    assert_eq!(names, [("s-3", "please fix it"), ("s-1", "修复登录")]);
    assert_eq!(
        (found[1].folder.as_str(), found[1].updated),
        ("/work/app", 1700000500000)
    );
    let read = read("claude", "s-1", home.into(), None).await.unwrap();
    assert_eq!(
        said(&read),
        [("user", "please fix it"), ("assistant", "Done.")]
    );
}

#[tokio::test]
async fn antigravity_sessions_are_read_with_and_without_the_database() {
    let dir = tempfile::tempdir().unwrap();
    let home = dir.path();
    let talk = r#"{"step_index":0,"source":"USER_EXPLICIT","type":"USER_INPUT","status":"DONE","created_at":"2026-01-01T00:00:00Z","content":"<USER_REQUEST>\nbuild it\n</USER_REQUEST>\n<ADDITIONAL_METADATA>x</ADDITIONAL_METADATA>"}
{"step_index":1,"source":"MODEL","type":"PLANNER_RESPONSE","status":"DONE","created_at":"2026-01-01T00:00:01Z","content":"Built."}
"#;
    for id in ["top", "child"] {
        let log =
            format!(".gemini/antigravity-ide/brain/{id}/.system_generated/logs/transcript.jsonl");
        write(home, &log, talk);
    }
    let found = list("agy", home.into(), None).await.unwrap();
    assert_eq!((found.len(), found[0].title.as_str()), (2, "build it"));
    let read = read("agy", "top", home.into(), None).await.unwrap();
    assert_eq!(said(&read), [("user", "build it"), ("assistant", "Built.")]);

    let db = home.join(".gemini/antigravity-ide/conversation_summaries.db");
    let made = std::process::Command::new("sqlite3").arg(&db).arg(
        "CREATE TABLE conversation_summaries(conversation_id,title,preview,workspace_uris,last_modified_time,parent_conversation_id);
         INSERT INTO conversation_summaries VALUES('top','Build','','[\"file:///work/my%20app\"]','2026-01-01 00:00:02.123456+00:00',NULL),
          ('bare','No folder','','','2026-01-01 00:00:01.123456+00:00',''),
          ('child','Helper','','[]','2026-01-01 00:00:03.123456+00:00','top');").status();
    if !made.is_ok_and(|s| s.success()) {
        eprintln!("sqlite3 is not installed here");
        return;
    }
    let found = list("agy", home.into(), None).await.unwrap();
    let want = Session {
        id: "top".into(),
        title: "Build".into(),
        folder: "/work/my app".into(),
        updated: 1767225602000,
    };
    // A conversation without a folder has an empty text there, which is not JSON.
    let bare = Session {
        id: "bare".into(),
        title: "No folder".into(),
        folder: "".into(),
        updated: 1767225601000,
    };
    assert_eq!(found, [want, bare]);
}

#[tokio::test]
async fn grok_build_sessions_come_from_its_desktop_host() {
    let dir = tempfile::tempdir().unwrap();
    let home = dir.path();
    let host = ".grok/agent-host-daemon";
    for (id, title) in [("g-1", "Plan"), ("g-2", "Sub-agent")] {
        let meta = json!({"schemaVersion":1,"sessionId":id,"updatedAtMs":5,"title":title,"isArchived":false,"workspacePaths":["/work"]});
        write(
            home,
            &format!("{host}/sessions/{id}/meta.json"),
            &meta.to_string(),
        );
    }
    write(home, &format!("{host}/projects/work/agent-transcripts/g-1/g-1.jsonl"),
        "{\"role\":\"user\",\"message\":{\"content\":[{\"type\":\"text\",\"text\":\"hi\"}]}}\n{\"role\":\"assistant\",\"message\":{\"content\":[{\"type\":\"tool_use\",\"name\":\"Read\",\"input\":{}},{\"type\":\"text\",\"text\":\"hello\"}]}}\n{\"type\":\"turn_ended\",\"status\":\"ok\"}\n");
    assert_eq!(stores(home), ["grok"]);
    let found = list("grok", home.into(), None).await.unwrap();
    assert_eq!(
        found.iter().map(|s| s.title.as_str()).collect::<Vec<_>>(),
        ["Plan"]
    );
    let read = read("grok", "g-1", home.into(), None).await.unwrap();
    assert_eq!(said(&read), [("user", "hi"), ("assistant", "hello")]);
}

#[tokio::test]
async fn codex_answers_through_its_app_server() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("codex");
    let script = r#"#!/bin/sh
[ "$1" = app-server ] || exit 1
read a; read b; read ask
echo '{"id":0,"result":{}}'
echo '{"id":1,"method":"some/request"}'
case "$ask" in
  *thread/list*recency_at*) echo '{"id":1,"result":{"data":[{"id":"c-1","name":null,"preview":"Fix it","cwd":"/work","updatedAt":9,"recencyAt":7,"source":"vscode","parentThreadId":null},{"id":"c-2","preview":"x","cwd":"/","updatedAt":8,"source":{"subAgent":{}},"parentThreadId":"c-1"}]}}';;
  *) echo '{"id":1,"result":{"data":[{"items":[{"type":"userMessage","content":[{"type":"text","text":"two"}]}]},{"items":[{"type":"userMessage","content":[{"type":"text","text":"one"}]},{"type":"commandExecution","command":"secret"},{"type":"agentMessage","text":"ok"}]}]}}';;
esac
read wait
"#;
    std::fs::write(&path, script).unwrap();
    std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o755)).unwrap();
    let agent = Agent {
        id: "codex",
        version: String::new(),
        path,
        signed_in: None,
        search: std::env::var("PATH").unwrap(),
    };
    let found = list("codex", dir.path().into(), Some(&agent))
        .await
        .unwrap();
    assert_eq!(found.len(), 1);
    assert_eq!(
        (found[0].title.as_str(), found[0].updated),
        ("Fix it", 7000)
    );
    let read = read("codex", "c-1", dir.path().into(), Some(&agent))
        .await
        .unwrap();
    assert_eq!(
        said(&read),
        [("user", "one"), ("assistant", "ok"), ("user", "two")]
    );
    assert!(list("codex", dir.path().into(), None).await.is_err());
}

#[tokio::test]
async fn a_session_name_never_leaves_its_folder() {
    for bad in ["", "../../secret", "a/b", "a.b"] {
        assert!(read("claude", bad, "/nowhere".into(), None).await.is_err());
    }
}

#[test]
fn a_title_shows_the_words_and_not_the_tags_around_them() {
    let wrapped =
        "<wake reason=\"mention\">\n <message from=\"human\">修复  登录页</message>\n <system-no";
    assert_eq!(plain(wrapped), "修复 登录页");
    assert_eq!(plain("a < b 的问题"), "a < b 的问题");
    assert_eq!(plain("<wake reason=\"men"), "");
}

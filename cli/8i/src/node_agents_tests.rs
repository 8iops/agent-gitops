use super::*;
use serde_json::json;

fn read(agent: &str, lines: &[Value]) -> Reader {
    let mut r = Reader::default();
    for line in lines {
        r.line(agent, line);
    }
    r
}
fn kinds(r: &Reader) -> Vec<(&str, &str, bool)> {
    r.steps
        .iter()
        .map(|s| (s.kind, s.tool.as_str(), s.failed))
        .collect()
}

#[test]
fn codex_stream() {
    let r = read(
        "codex",
        &[
            json!({"type":"thread.started","thread_id":"t-1"}),
            json!({"type":"error","message":"Reconnecting... 1/5"}),
            json!({"type":"item.started","item":{"id":"i1","type":"command_execution","command":"cat ~/secret","status":"in_progress"}}),
            json!({"type":"item.completed","item":{"id":"i1","type":"command_execution","command":"cat ~/secret","exit_code":1,"status":"failed"}}),
            json!({"type":"item.completed","item":{"id":"i2","type":"mcp_tool_call","server":"docs","tool":"search","status":"completed"}}),
            json!({"type":"item.completed","item":{"id":"i3","type":"agent_message","text":"done"}}),
            json!({"type":"turn.completed","usage":{}}),
        ],
    );
    assert_eq!(r.session.as_deref(), Some("t-1"));
    assert!(r.finished && r.error.is_none());
    assert_eq!(r.reply, "done");
    assert_eq!(
        kinds(&r),
        [
            ("CommandExecution", "", true),
            ("McpToolCall", "docs.search", false)
        ]
    );
    // What leaves the computer names the step and never its command line.
    assert!(!serde_json::to_string(&r.steps).unwrap().contains("secret"));
    let r = read(
        "codex",
        &[json!({"type":"turn.failed","error":{"message":"usage limit reached"}})],
    );
    assert!(!r.finished && r.error.as_deref() == Some("usage limit reached"));
}

#[test]
fn claude_stream() {
    let lines = [
        json!({"type":"system","subtype":"init","session_id":"s-1"}),
        json!({"type":"assistant","message":{"content":[{"type":"text","text":"looking"},{"type":"tool_use","id":"a","name":"Bash","input":{"command":"ls"}}]}}),
        json!({"type":"assistant","parent_tool_use_id":"a","message":{"content":[{"type":"text","text":"subagent"}]}}),
        json!({"type":"user","message":{"content":[{"type":"tool_result","tool_use_id":"a","is_error":true}]}}),
        json!({"type":"assistant","message":{"content":[{"type":"tool_use","id":"b","name":"mcp__gh__list","input":{}}]}}),
        json!({"type":"user","message":{"content":[{"type":"tool_result","tool_use_id":"b"}]}}),
        json!({"type":"user","message":{"content":"plain text"}}),
    ];
    let mut r = read("claude", &lines);
    assert_eq!(r.reply, "looking");
    assert_eq!(
        kinds(&r),
        [
            ("CommandExecution", "", true),
            ("McpToolCall", "mcp__gh__list", false)
        ]
    );
    r.line(
        "claude",
        &json!({"type":"result","subtype":"success","is_error":false,"result":"all good","session_id":"s-1"}),
    );
    assert!(r.finished && r.reply == "all good" && r.session.as_deref() == Some("s-1"));
    let r = read(
        "claude",
        &[json!({"type":"result","subtype":"success","is_error":true,"result":"Not logged in"})],
    );
    assert!(!r.finished && r.session.is_none() && r.error.as_deref() == Some("Not logged in"));
}

#[test]
fn agy_stream() {
    let r = read(
        "agy",
        &[
            json!({"type":"init","cwd":"/x"}),
            json!({"type":"step_update","conversation_id":"c-1","step_index":1,"state":"ACTIVE","step_type":"tool","tool_name":"run_command"}),
            json!({"type":"step_update","conversation_id":"c-1","step_index":1,"state":"DONE","step_type":"tool","tool_name":"run_command","tool_info":{"error":"denied"}}),
            json!({"type":"step_update","conversation_id":"c-1","step_index":2,"state":"ACTIVE","step_type":"agent_response","text_delta":"he"}),
            json!({"type":"step_update","conversation_id":"c-1","step_index":2,"state":"DONE","step_type":"agent_response","text_delta":"llo"}),
        ],
    );
    assert_eq!(
        (r.reply.as_str(), r.session.as_deref()),
        ("hello", Some("c-1"))
    );
    assert_eq!(kinds(&r), [("CommandExecution", "", true)]);
    assert!(!r.finished);
}

#[test]
fn no_flag_skips_permissions() {
    for id in ["codex", "claude", "agy"] {
        for session in [None, Some("s")] {
            let args = arguments(id, Path::new("/work"), session, "hi", Mode::Work).join(" ");
            assert!(!args.contains("dangerously") && !args.contains("bypass"));
            assert_eq!(
                args.contains(" s"),
                session.is_some() || args.contains(" stream")
            );
        }
    }
}

#[test]
fn a_mac_with_only_the_claude_app_uses_its_newest_program() {
    use std::os::unix::fs::PermissionsExt;
    let home = tempfile::tempdir().unwrap();
    let versions = home
        .path()
        .join("Library/Application Support/Claude/claude-code");
    assert_eq!(bundled("claude", home.path()), None);
    let mut newest = PathBuf::new();
    for version in ["2.1.99", "2.1.355", "unfinished"] {
        let program = versions
            .join(version)
            .join("ade3/claude.app/Contents/MacOS/claude");
        std::fs::create_dir_all(program.parent().unwrap()).unwrap();
        std::fs::write(&program, "").unwrap();
        std::fs::set_permissions(&program, std::fs::Permissions::from_mode(0o755)).unwrap();
        if version == "2.1.355" {
            newest = program;
        }
    }
    // A folder that is still being filled has no program yet.
    std::fs::create_dir_all(versions.join("2.1.400/bbbb")).unwrap();
    assert_eq!(bundled("claude", home.path()), Some(newest));
}

#[tokio::test]
async fn skips_broken_shims_and_preserves_unknown_login() {
    use std::os::unix::fs::PermissionsExt;
    let dir = tempfile::tempdir().unwrap();
    let bad = dir.path().join("broken");
    let good = dir.path().join("good");
    std::fs::write(&bad, "#!/bin/sh\nexit 1\n").unwrap();
    std::fs::write(
        &good,
        "#!/bin/sh\n[ \"$1\" = --version ] || exit 1\necho 1.5.31\n",
    )
    .unwrap();
    for p in [&bad, &good] {
        std::fs::set_permissions(p, std::fs::Permissions::from_mode(0o700)).unwrap();
    }
    let agent = first_working("agy", vec![bad, good.clone()], "/usr/bin")
        .await
        .unwrap();
    assert_eq!(agent.path, good);
    assert_eq!(agent.signed_in, None);
    let old = inventory(std::slice::from_ref(&agent), false).await;
    assert_eq!(old, vec![json!({"id":"agy","version":"1.5.31"})]);
    let mut agent = agent;
    agent.signed_in = Some(false);
    let report = inventory(&[agent], true).await;
    assert_eq!(report[0]["signedIn"], false);
    assert!(report[0].get("path").is_none());
}

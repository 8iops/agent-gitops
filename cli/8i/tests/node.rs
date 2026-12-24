//! Runs the real binary against fake services and a fake CLI on 127.0.0.1.
#![cfg(unix)]
use axum::{
    extract::State,
    http::{HeaderMap, StatusCode},
    routing::post,
    Json, Router,
};
use serde_json::{json, Value};
use std::{
    os::unix::fs::PermissionsExt,
    path::Path,
    process::Stdio,
    sync::{Arc, Mutex},
    time::Duration,
};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader, Lines},
    process::{Child, ChildStdin, ChildStdout, Command},
};

#[derive(Default)]
struct Cloud {
    approved: bool,
    removed: bool,
    left: bool,
    tasks: Vec<Value>,
    cancel: Vec<String>,
    reports: Vec<Value>,
    synced: Vec<Value>,
}
type Shared = Arc<Mutex<Cloud>>;

async fn cloud() -> (Shared, String) {
    let shared = Shared::default();
    let app = Router::new()
        .route("/id/pair", post(|Json(v): Json<Value>| async move {
            assert_eq!(v["publicKey"].as_str().unwrap().len(), 43);
            Json(json!({"nodeId":"n1","userCode":"BCDF-GHJK","verificationUri":"https://x","expiresAt":"2030-01-01T00:00:00Z","interval":1}))
        }))
        .route("/id/challenge", post(|State(s): State<Shared>| async move {
            let s = s.lock().unwrap();
            Json(if s.removed { json!({"state":"gone"}) } else if s.approved {
                json!({"state":"approved","challenge":"userhub:node:v1:n1:x"})
            } else { json!({"state":"pending"}) })
        }))
        .route("/id/token", post(|| async { Json(json!({"accessToken":"8in_t","expiresAt":"2030-01-01T00:00:00Z"})) }))
        .route("/id/leave", post(|State(s): State<Shared>| async move { s.lock().unwrap().left = true; Json(json!({})) }))
        .route("/run/leave", post(|State(s): State<Shared>| async move { s.lock().unwrap().left = true; Json(json!({})) }))
        .route("/run/sync", post(|State(s): State<Shared>, headers: HeaderMap, Json(v): Json<Value>| async move {
            assert_eq!(headers["x-8i-node-confirm"], "1");
            tokio::time::sleep(Duration::from_millis(50)).await;
            let mut s = s.lock().unwrap();
            s.synced.push(v);
            if s.removed { return (StatusCode::GONE, Json(json!({"error":{"code":"node_removed"}}))); }
            let (tasks, cancel) = (std::mem::take(&mut s.tasks), std::mem::take(&mut s.cancel));
            (StatusCode::OK, Json(json!({"result":{"tasks":tasks,"cancel":cancel}})))
        }))
        .route("/run/hive", post(|| async { Json(json!({"result":{"agents":[{"agentRef":"minerva","name":"Minerva"}],"nodes":[]}})) }))
        .route("/run/report", post(|State(s): State<Shared>, Json(v): Json<Value>| async move {
            s.lock().unwrap().reports.push(v);
            Json(json!({"result":{"accepted":true}}))
        }))
        .with_state(shared.clone());
    let socket = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let base = format!("http://{}", socket.local_addr().unwrap());
    tokio::spawn(async move { axum::serve(socket, app).await.unwrap() });
    (shared, base)
}

// The fake CLI answers like Claude Code and records each start.
const CLI: &str = r#"#!/bin/sh
[ "$1" = --version ] && { echo "9.9.9 (Claude Code)"; exit 0; }
[ "$1 $2" = "auth status" ] && { echo '{"loggedIn":'"$([ -e "$HOME/signed" ] && echo true || echo false)"'}'; exit 0; }
prompt=$(cat)
echo "$* :: $prompt" >> "$HOME/starts"
echo '{"type":"system","subtype":"init","session_id":"s-1"}'
echo '{"type":"assistant","message":{"content":[{"type":"tool_use","id":"a","name":"Bash","input":{"command":"secret"}}]}}'
echo '{"type":"user","message":{"content":[{"type":"tool_result","tool_use_id":"a"}]}}'
case "$prompt" in
  broken*) echo "Not logged in at $HOME" >&2; exit 1;;
  slow*) sleep 300 & echo $! > "$HOME/child"; wait;;
  server*) sleep 300 & echo $! > "$HOME/child";;
esac
echo '{"type":"result","is_error":false,"result":"done: '"$prompt"'"}'
"#;

struct App {
    child: Child,
    input: ChildStdin,
    lines: Lines<BufReader<ChildStdout>>,
}
impl App {
    fn start(home: &Path, base: &str) -> Self {
        let mut child = Command::new(env!("CARGO_BIN_EXE_eighti"))
            .args(["node", "run", "--attached", "--name", "Test Mac"])
            .arg("--folder")
            .arg(home.join("work"))
            .arg("--state")
            .arg(home.join("state"))
            .env("HOME", home)
            .env("SHELL", home.join("bin/shell"))
            .env(
                "PATH",
                format!("{}:/usr/bin:/bin", home.join("bin").display()),
            )
            .env("EIGHTI_NODE_IDENTITY", format!("{base}/id"))
            .env("EIGHTI_NODE_RUNTIME", format!("{base}/run"))
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .kill_on_drop(true)
            .spawn()
            .unwrap();
        Self {
            input: child.stdin.take().unwrap(),
            lines: BufReader::new(child.stdout.take().unwrap()).lines(),
            child,
        }
    }
    async fn say(&mut self, v: Value) {
        self.input
            .write_all(format!("{v}\n").as_bytes())
            .await
            .unwrap();
    }
    /// Read events until one matches every given field.
    async fn until(&mut self, want: Value) -> Value {
        let read = async {
            loop {
                let line = self.lines.next_line().await.unwrap().expect("node ended");
                let v: Value = serde_json::from_str(&line).unwrap();
                if want.as_object().unwrap().iter().all(|(k, w)| &v[k] == w) {
                    return v;
                }
            }
        };
        tokio::time::timeout(Duration::from_secs(20), read)
            .await
            .unwrap_or_else(|_| panic!("no event {want}"))
    }
}
fn task(id: &str, body: &str, state: &str) -> Value {
    json!({"taskRef":id,"agent":"claude","body":body,"state":state,"createdAt":"2030-01-01T00:00:00Z"})
}
/// Wait until the fake CLI has written down the process it started.
async fn started(home: &Path) {
    for _ in 0..200 {
        let pid = std::fs::read_to_string(home.join("child")).unwrap_or_default();
        if pid.ends_with('\n') {
            return;
        }
        tokio::time::sleep(Duration::from_millis(50)).await;
    }
    panic!("the fake CLI started nothing");
}
fn alive(home: &Path) -> bool {
    let pid: i32 = std::fs::read_to_string(home.join("child"))
        .unwrap()
        .trim()
        .parse()
        .unwrap();
    // A killed orphan can stay as a zombie until init collects it.
    let stat = std::fs::read_to_string(format!("/proc/{pid}/stat")).unwrap_or_default();
    unsafe { libc::kill(pid, 0) == 0 && !stat.contains(") Z ") }
}

/// The kernel ends a killed process a moment after the signal is sent.
async fn stopped(home: &Path) {
    for _ in 0..40 {
        if !alive(home) {
            return;
        }
        tokio::time::sleep(Duration::from_millis(50)).await;
    }
    panic!("a process of the CLI outlived its task");
}

#[tokio::test]
async fn a_task_runs_only_after_approval_and_at_most_once() {
    let dir = tempfile::tempdir().unwrap();
    let home = dir.path();
    for sub in ["bin", "work"] {
        std::fs::create_dir(home.join(sub)).unwrap();
    }
    // The login shell of this machine must not add its own CLIs to the search path.
    for (name, text) in [
        ("claude", CLI),
        ("shell", "#!/bin/sh\nexec /bin/sh -c \"$2\"\n"),
    ] {
        let path = home.join("bin").join(name);
        std::fs::write(&path, text).unwrap();
        std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o755)).unwrap();
    }
    let starts = || std::fs::read_to_string(home.join("starts")).unwrap_or_default();
    let (cloud, base) = cloud().await;
    let last = |id: &str| {
        let c = cloud.lock().unwrap();
        c.reports
            .iter()
            .rfind(|r| r["taskRef"] == id)
            .cloned()
            .unwrap_or_default()
    };

    let mut app = App::start(home, &base);
    app.until(json!({"event":"pairing","userCode":"BCDF-GHJK"}))
        .await;
    cloud.lock().unwrap().approved = true;
    app.until(json!({"event":"paired"})).await;
    let mode = |p: &str| home.join(p).metadata().unwrap().permissions().mode() & 0o777;
    assert_eq!((mode("state"), mode("state/node.json")), (0o700, 0o600));
    let agents = app.until(json!({"event":"agents"})).await;
    assert!(agents["agents"]
        .as_array()
        .unwrap()
        .iter()
        .any(|a| a["id"] == "claude"
            && a["version"] == "9.9.9 (Claude Code)"
            && a["signedIn"] == false));
    // After a sign-in the app asks again instead of waiting for the next check.
    std::fs::write(home.join("signed"), "").unwrap();
    app.say(json!({"do":"look"})).await;
    let agents = app.until(json!({"event":"agents"})).await;
    assert!(agents["agents"]
        .as_array()
        .unwrap()
        .iter()
        .any(|a| a["id"] == "claude" && a["signedIn"] == true));

    let around = app.until(json!({"event":"hive"})).await;
    assert_eq!(around["hive"]["agents"][0]["name"], "Minerva");

    // Nothing runs before the person approves it here.
    cloud.lock().unwrap().tasks.extend([
        task("t1", "hello", "received"),
        task("t2", "no", "received"),
    ]);
    app.until(json!({"event":"task","taskRef":"t2","state":"waiting"}))
        .await;
    tokio::time::sleep(Duration::from_millis(300)).await;
    assert_eq!(starts(), "");
    app.say(json!({"do":"decline","taskRef":"t2"})).await;
    app.say(json!({"do":"approve","taskRef":"t1"})).await;
    let done = app
        .until(json!({"event":"task","taskRef":"t1","state":"completed"}))
        .await;
    assert_eq!(done["reply"], "done: hello");
    assert_eq!(done["session"], "s-1");
    assert_eq!(last("t2")["state"], "declined");
    let sent = last("t1");
    assert_eq!(sent["steps"][0]["type"], "CommandExecution");
    assert!(!sent.to_string().contains("secret") && !sent.to_string().contains("s-1"));

    // A follow-up continues the same conversation, and a server the CLI left behind stops.
    app.say(json!({"do":"auto","value":true})).await;
    cloud
        .lock()
        .unwrap()
        .tasks
        .push(task("t3", "server", "received"));
    app.until(json!({"event":"task","taskRef":"t3","state":"completed"}))
        .await;
    assert!(starts().contains("--resume s-1 :: server"));
    stopped(home).await;

    // A task from an AI client still waits, although Hive tasks now run directly.
    let mut asked = task("t7", "from the plugin", "received");
    asked["confirm"] = json!(true);
    cloud.lock().unwrap().tasks.push(asked);
    app.until(json!({"event":"task","taskRef":"t7","state":"waiting"}))
        .await;
    tokio::time::sleep(Duration::from_millis(300)).await;
    assert!(!starts().contains("from the plugin"));
    app.say(json!({"do":"approve","taskRef":"t7"})).await;
    app.until(json!({"event":"task","taskRef":"t7","state":"completed"}))
        .await;

    // Why a CLI failed can name local paths, so only this computer shows it.
    cloud
        .lock()
        .unwrap()
        .tasks
        .push(task("t6", "broken", "received"));
    let failed = app
        .until(json!({"event":"task","taskRef":"t6","state":"failed"}))
        .await;
    assert!(failed["reply"].as_str().unwrap().contains("Not logged in"));
    assert!(!last("t6").to_string().contains("Not logged in"));

    // Cancelling in Hive stops the CLI and everything it started.
    std::fs::remove_file(home.join("child")).unwrap();
    cloud
        .lock()
        .unwrap()
        .tasks
        .push(task("t4", "slow", "received"));
    app.until(json!({"event":"progress","taskRef":"t4"})).await;
    started(home).await;
    assert!(alive(home));
    cloud.lock().unwrap().cancel.push("t4".into());
    app.until(json!({"event":"task","taskRef":"t4","state":"interrupted"}))
        .await;
    stopped(home).await;

    // Closing the app stops a running task, and a restart never runs it again.
    std::fs::remove_file(home.join("child")).unwrap();
    cloud
        .lock()
        .unwrap()
        .tasks
        .push(task("t5", "slow", "received"));
    app.until(json!({"event":"progress","taskRef":"t5"})).await;
    started(home).await;
    assert!(alive(home));
    drop(app.input);
    tokio::time::timeout(Duration::from_secs(15), app.child.wait())
        .await
        .expect("node outlived its app")
        .unwrap();
    stopped(home).await;
    let before = starts();
    cloud.lock().unwrap().reports.clear();
    cloud
        .lock()
        .unwrap()
        .tasks
        .push(task("t5", "slow", "working"));
    let mut app = App::start(home, &base);
    app.until(json!({"event":"task","taskRef":"t5","state":"interrupted"}))
        .await;
    tokio::time::sleep(Duration::from_millis(300)).await;
    assert_eq!(
        (starts(), last("t5")["state"].as_str()),
        (before, Some("interrupted"))
    );

    // Removal in Hive ends the enrolment on the computer.
    cloud.lock().unwrap().removed = true;
    app.until(json!({"event":"status","state":"removed"})).await;
    let ended = tokio::time::timeout(Duration::from_secs(10), app.child.wait()).await;
    assert!(ended.expect("node still runs").unwrap().success());
    assert!(!home.join("state/node.json").exists());
}

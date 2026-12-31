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
    /// Requests of any kind to the identity and node services.
    calls: usize,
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
    let count = shared.clone();
    let app = app.layer(axum::middleware::map_request(
        move |r: axum::extract::Request| {
            count.lock().unwrap().calls += 1;
            async move { r }
        },
    ));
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
  "You coordinate a team"*)
    printf '{"type":"result","is_error":false,"result":"%s"}\n' "$(sed 's/"/\\"/g' "$HOME/plan")"; exit 0;;
  "You coordinated"*) echo '{"type":"result","is_error":false,"result":"done: summary"}'; exit 0;;
esac
echo '{"type":"result","is_error":false,"result":"done: '"$prompt"'"}'
"#;

/// Only the sign-in test listens here.
const PORT: u16 = 18457;
/// The two modes sign in at the same time in these tests.
fn port(mode: &str) -> u16 {
    PORT + u16::from(mode == "account")
}

struct App {
    child: Child,
    input: ChildStdin,
    lines: Lines<BufReader<ChildStdout>>,
}
impl App {
    fn start(home: &Path, base: &str, plugin: &str) -> Self {
        Self::launch(home, base, plugin, false)
    }
    fn launch(home: &Path, base: &str, plugin: &str, companion: bool) -> Self {
        Self::mode(home, base, plugin, companion, "run")
    }
    fn mode(home: &Path, base: &str, plugin: &str, companion: bool, mode: &str) -> Self {
        let mut child = Command::new(env!("CARGO_BIN_EXE_eighti"))
            .env("EIGHTI_COMPANION", if companion { "1" } else { "0" })
            .args(["node", mode, "--attached", "--name", "Test Mac"])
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
            .env("EIGHTI_NODE_CLOUD", format!("{plugin}/plugin/mcp"))
            .env("EIGHTI_NODE_CLOUD_PORT", port(mode).to_string())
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

fn furnish(home: &Path) {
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
}

#[tokio::test]
async fn a_task_runs_only_after_approval_and_at_most_once() {
    let dir = tempfile::tempdir().unwrap();
    let home = dir.path();
    furnish(home);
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

    let mut app = App::start(home, &base, &base);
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

    // What the person types here runs at once, keeps the conversation and stays off Hive.
    let (reports, before) = {
        let c = cloud.lock().unwrap();
        (c.reports.len(), c.synced.len())
    };
    app.say(json!({"do":"auto","value":false})).await;
    let work = home.join("work");
    app.say(json!({"do":"ask","agent":"claude","body":"typed here","session":"s-1","folder":work}))
        .await;
    let done = app
        .until(json!({"event":"task","body":"typed here","state":"completed"}))
        .await;
    assert_eq!(
        (&done["reply"], &done["here"]),
        (&json!("done: typed here"), &json!(true))
    );
    assert!(starts().contains("--resume s-1 :: typed here"));
    // One that still waits for its turn can be taken back.
    std::fs::remove_file(home.join("child")).unwrap();
    for body in ["slow here", "never"] {
        app.say(json!({"do":"ask","agent":"claude","body":body,"session":"s-1","folder":work}))
            .await;
    }
    let slow = app.until(json!({"event":"task","body":"slow here"})).await;
    let queued = app.until(json!({"event":"task","body":"never"})).await;
    started(home).await;
    app.say(json!({"do":"stop","taskRef":queued["taskRef"]}))
        .await;
    app.until(json!({"event":"task","body":"never","state":"cancelled"}))
        .await;
    app.say(json!({"do":"stop","taskRef":slow["taskRef"]}))
        .await;
    app.until(json!({"event":"task","body":"slow here","state":"interrupted"}))
        .await;
    stopped(home).await;
    assert!(!starts().contains("never"));
    // A new conversation does not wait for another one, and Hive keeps its own.
    for body in ["slow one", "aside"] {
        app.say(json!({"do":"ask","agent":"claude","body":body,"id":body.replace(' ', "-")}))
            .await;
    }
    let done = app
        .until(json!({"event":"task","body":"aside","state":"completed"}))
        .await;
    assert_eq!(done["taskRef"], "here-aside");
    assert!(starts().contains("acceptEdits :: aside"));
    app.say(json!({"do":"stop","taskRef":"here-slow-one"}))
        .await;
    app.until(json!({"event":"task","body":"slow one","state":"interrupted"}))
        .await;
    // A conversation is not continued outside its folder, and its name is no option.
    for (session, folder) in [("s-1", home.join("gone")), ("--help", work.clone())] {
        app.say(
            json!({"do":"ask","agent":"claude","body":"lost","session":session,"folder":folder}),
        )
        .await;
        app.until(json!({"event":"task","body":"lost","state":"failed"}))
            .await;
    }
    assert!(!starts().contains("lost"));
    app.say(json!({"do":"auto","value":true})).await;
    {
        let c = cloud.lock().unwrap();
        assert_eq!(c.reports.len(), reports);
        assert!(c.synced[before..]
            .iter()
            .all(|s| !s["active"].to_string().contains("here-")));
    }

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
    let mut app = App::start(home, &base, &base);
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

// A dot cannot occur in the node's random Base64URL key. Keep searching the
// entire persisted file so even a token embedded in another string is caught.
const ACCESS_CANARY: &str = "eighti.node-test-access-canary";
const RENEWED_CANARY: &str = "eighti.node-test-renewed-canary";

#[derive(Default)]
struct Service {
    base: String,
    clients: usize,
    tasks: Vec<Value>,
    keys: Vec<String>,
    fail: bool,
    refreshes: usize,
    /// Whether a refresh token is still good.
    lasting: bool,
}
type Host = Arc<Mutex<Service>>;

/// The 8i plugin service and its sign-in, as the live ones answer.
fn tool(s: &mut Service, name: &str, input: &Value) -> Result<Value, String> {
    // The agent is in the second workspace of this account.
    if name == "list_centurions" {
        let second = input["workspace"] == "two";
        let agents = if second {
            json!([{"centurion":"minerva"}])
        } else {
            json!([])
        };
        return Ok(
            json!({"workspace":if second {"two"} else {"one"},"workspaces":[{"ref":"one"},{"ref":"two"}],"centurions":agents}),
        );
    }
    assert_eq!(input["workspace"], "two");
    match name {
        "send_task" => {
            let key = input["requestKey"].as_str().unwrap().to_string();
            s.keys.push(key.clone());
            if s.fail {
                return Err("busy".into());
            }
            s.tasks.insert(0, json!({"taskRef":"m1","centurion":"minerva","state":"queued","message":input["message"],"createdAt":"2030-01-01T00:00:00Z"}));
            Ok(json!({"taskRef":"m1","centurion":"minerva","workspace":"two","state":"queued"}))
        }
        "list_tasks" => {
            assert_eq!(input["centurion"], "minerva");
            let mut tasks = s.tasks.clone();
            for t in &mut tasks {
                let reply: Vec<char> = t["reply"].as_str().unwrap_or_default().chars().collect();
                if reply.len() > 300 {
                    t["reply"] = json!(reply[..300].iter().collect::<String>() + "…");
                }
            }
            Ok(json!({"workspace":"two","tasks":tasks}))
        }
        "get_task" => Ok(s.tasks[0].clone()),
        _ => Err("unknown".into()),
    }
}

async fn host() -> (Host, String) {
    use axum::{extract::Form, response::IntoResponse, routing::get};
    use std::collections::HashMap;
    let host = Host::default();
    let app = Router::new()
        .route("/.well-known/oauth-protected-resource/plugin/mcp", get(|State(s): State<Host>| async move {
            let base = s.lock().unwrap().base.clone();
            Json(json!({"resource":format!("{base}/plugin/mcp"),"authorization_servers":[format!("{base}/auth/v1")],"scopes_supported":["openid","profile","email"]}))
        }))
        .route("/.well-known/oauth-authorization-server/auth/v1", get(|State(s): State<Host>| async move {
            let b = format!("{}/auth/v1", s.lock().unwrap().base);
            Json(json!({"issuer":b,"authorization_endpoint":format!("{b}/oauth/authorize"),"token_endpoint":format!("{b}/oauth/token"),"registration_endpoint":format!("{b}/oauth/clients/register"),
                "scopes_supported":["openid","profile","email","offline_access"],"response_types_supported":["code"],"grant_types_supported":["authorization_code","refresh_token"],"token_endpoint_auth_methods_supported":["none"],"code_challenge_methods_supported":["S256"]}))
        }))
        .route("/auth/v1/oauth/clients/register", post(|State(s): State<Host>, Json(v): Json<Value>| async move {
            assert!(["run", "account"].iter().any(|mode| {
                let back = format!("http://localhost:{}/callback", port(mode));
                v["redirect_uris"] == json!([back])
            }));
            s.lock().unwrap().clients += 1;
            (StatusCode::CREATED, Json(json!({"client_id":"c1","redirect_uris":v["redirect_uris"]})))
        }))
        .route("/auth/v1/oauth/token", post(|State(s): State<Host>, Form(v): Form<HashMap<String, String>>| async move {
            assert_eq!(v["client_id"], "c1");
            if v["grant_type"] == "refresh_token" {
                let mut s = s.lock().unwrap();
                s.refreshes += 1;
                if s.lasting {
                    assert_eq!(v["refresh_token"], "r");
                    return (StatusCode::OK, Json(json!({"access_token":ACCESS_CANARY,"token_type":"bearer","expires_in":3600,"refresh_token":RENEWED_CANARY})));
                }
                return (StatusCode::BAD_REQUEST, Json(json!({"error":"invalid_grant"})));
            }
            assert_eq!(v["code"], "code-1");
            assert!(v["code_verifier"].len() >= 43);
            // The second sign-in gets a token that ends at once.
            let life = if s.lock().unwrap().tasks.is_empty() { 3600 } else { 1 };
            (StatusCode::OK, Json(json!({"access_token":ACCESS_CANARY,"token_type":"bearer","expires_in":life,"refresh_token":"r"})))
        }))
        .route("/plugin/mcp", post(|State(s): State<Host>, headers: HeaderMap, Json(v): Json<Value>| async move {
            let bearer = format!("Bearer {ACCESS_CANARY}");
            if headers.get("authorization").is_none_or(|h| h != bearer.as_str()) {
                return StatusCode::UNAUTHORIZED.into_response();
            }
            let result = match v["method"].as_str().unwrap() {
                "initialize" => json!({"protocolVersion":v["params"]["protocolVersion"],"capabilities":{"tools":{}},"serverInfo":{"name":"8i","version":"0"}}),
                "tools/call" => match tool(&mut s.lock().unwrap(), v["params"]["name"].as_str().unwrap(), &v["params"]["arguments"]) {
                    Ok(out) => json!({"content":[{"type":"text","text":out.to_string()}],"structuredContent":out}),
                    Err(e) => json!({"content":[{"type":"text","text":e}],"isError":true}),
                },
                _ if v["id"].is_null() => return StatusCode::ACCEPTED.into_response(),
                _ => return Json(json!({"jsonrpc":"2.0","id":v["id"],"error":{"code":-32601,"message":"no"}})).into_response(),
            };
            Json(json!({"jsonrpc":"2.0","id":v["id"],"result":result})).into_response()
        }).get(|| async { StatusCode::METHOD_NOT_ALLOWED }))
        .with_state(host.clone());
    let socket = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let base = format!("http://{}", socket.local_addr().unwrap());
    host.lock().unwrap().base = base.clone();
    tokio::spawn(async move { axum::serve(socket, app).await.unwrap() });
    (host, base)
}

#[tokio::test]
async fn the_person_signs_in_and_talks_to_a_cloud_agent() {
    let dir = tempfile::tempdir().unwrap();
    let home = dir.path();
    furnish(home);
    let (cloud, base) = cloud().await;
    let (host, plugin) = host().await;
    cloud.lock().unwrap().approved = true;
    let mut app = App::start(home, &base, &plugin);
    app.until(json!({"event":"cloud","state":"signedOut"}))
        .await;
    app.say(json!({"do":"cloudOpen","to":"minerva"})).await;

    let sign_in = |url: Value, answer: &'static str| async move {
        let url = reqwest::Url::parse(url["url"].as_str().unwrap()).unwrap();
        let of = |name: &str| {
            url.query_pairs()
                .find(|(k, _)| k == name)
                .unwrap()
                .1
                .into_owned()
        };
        assert_eq!(of("code_challenge_method"), "S256");
        assert_eq!(of("scope"), "openid profile email offline_access");
        let ask = |query: String| async move {
            let to = format!("http://127.0.0.1:{PORT}/callback?{query}");
            let host = format!("localhost:{PORT}");
            reqwest::Client::new()
                .get(to)
                .header("host", host)
                .send()
                .await
                .unwrap()
                .status()
        };
        // Another program cannot answer for the browser.
        assert_eq!(ask("code=code-1&state=guess".into()).await, 404);
        assert_eq!(ask(format!("{answer}&state={}", of("state"))).await, 200);
    };
    app.say(json!({"do":"cloudSignIn"})).await;
    let page = app.until(json!({"event":"openUrl"})).await;
    sign_in(page, "code=code-1").await;
    app.until(json!({"event":"cloud","state":"signedIn"})).await;
    app.until(json!({"event":"cloudTasks","agent":"minerva","cloud":[],"message":""}))
        .await;

    // What could not be sent stays here, and a second try carries the same key.
    host.lock().unwrap().fail = true;
    app.say(json!({"do":"cloudSend","to":"minerva","body":"hello"}))
        .await;
    let failed = loop {
        let v = app.until(json!({"event":"cloudTasks"})).await;
        if v["cloud"][0]["state"] == "unsent" {
            break v;
        }
    };
    assert!(failed["message"].as_str().unwrap().contains("busy"));
    host.lock().unwrap().fail = false;
    app.say(json!({"do":"cloudRetry","id":failed["cloud"][0]["id"]}))
        .await;
    loop {
        let v = app.until(json!({"event":"cloudTasks"})).await;
        if v["cloud"][0]["id"] == "m1" {
            assert_eq!(v["cloud"].as_array().unwrap().len(), 1);
            break;
        }
    }
    {
        let s = host.lock().unwrap();
        assert_eq!((s.keys.len(), &s.keys[0]), (2, &s.keys[1]));
    }

    // A long reply arrives whole.
    let long = "长".repeat(900);
    {
        let mut s = host.lock().unwrap();
        s.tasks[0]["reply"] = json!(long);
        s.tasks[0]["state"] = json!("completed");
        s.tasks[0]["updatedAt"] = json!("2030-01-01T00:05:00Z");
    }
    app.say(json!({"do":"cloudOpen","to":"minerva"})).await;
    loop {
        let v = app.until(json!({"event":"cloudTasks"})).await;
        if v["cloud"][0]["reply"] == long.as_str() {
            break;
        }
    }

    // No token reaches the disk, and the client name does.
    let kept = std::fs::read_to_string(home.join("state/node.json")).unwrap();
    assert!(kept.contains("\"cloudApp\":\"c1\"") && !kept.contains(ACCESS_CANARY));
    // The person can say no, and an ended sign-in asks for a new one.
    app.say(json!({"do":"cloudSignOut"})).await;
    app.until(json!({"event":"cloud","state":"signedOut"}))
        .await;
    app.say(json!({"do":"cloudSignIn"})).await;
    let page = app.until(json!({"event":"openUrl"})).await;
    sign_in(page, "error=access_denied").await;
    let no = app
        .until(json!({"event":"cloud","state":"signedOut"}))
        .await;
    assert_ne!(no["message"], "");
    app.say(json!({"do":"cloudSignIn"})).await;
    let page = app.until(json!({"event":"openUrl"})).await;
    sign_in(page, "code=code-1").await;
    app.until(json!({"event":"cloud","state":"signedIn"})).await;
    tokio::time::sleep(Duration::from_millis(1100)).await;
    app.say(json!({"do":"cloudOpen","to":"minerva"})).await;
    let over = app
        .until(json!({"event":"cloud","state":"signedOut"}))
        .await;
    assert_ne!(over["message"], "");
    assert!(host.lock().unwrap().refreshes > 0);
}

/// The App Store build: hosted agents without a node key, a CLI or a call to the node service.
#[tokio::test]
async fn an_account_alone_lists_and_talks_to_hosted_agents() {
    let dir = tempfile::tempdir().unwrap();
    let home = dir.path();
    furnish(home);
    let (cloud, base) = cloud().await;
    let (host, plugin) = host().await;
    host.lock().unwrap().lasting = true;
    let kept = json!({"client_id":"c1","granted_scopes":["openid"],"token_received_at":1,"issuer":format!("{plugin}/auth/v1"),
        "token_response":{"access_token":"old","token_type":"bearer","expires_in":60,"refresh_token":"r"}});
    let mut app = App::mode(home, &base, &plugin, false, "account");
    app.until(json!({"event":"status","state":"hosted"})).await;
    // Commands for local agents do nothing here.
    app.say(json!({"do":"look"})).await;
    app.say(json!({"do":"ask","agent":"claude","body":"no"}))
        .await;
    app.say(json!({"do":"cloudRestore","secret":kept.to_string()}))
        .await;
    app.until(json!({"event":"cloud","state":"signedIn"})).await;
    app.until(json!({"event":"hosted"})).await;
    app.say(json!({"do":"cloudSignOut"})).await;
    app.until(json!({"event":"cloud","state":"signedOut"}))
        .await;
    // Closing the window frees the port and says nothing about an error.
    app.say(json!({"do":"cloudSignIn"})).await;
    app.until(json!({"event":"openUrl"})).await;
    app.say(json!({"do":"cloudCancel"})).await;
    let closed = app
        .until(json!({"event":"cloud","state":"signedOut"}))
        .await;
    assert_eq!(closed["message"], "");
    let at = ("127.0.0.1", port("account"));
    assert!(tokio::net::TcpStream::connect(at).await.is_err());
    // The answer sends the window on to the app, without the code or the state.
    app.say(json!({"do":"cloudSignIn"})).await;
    let page = app.until(json!({"event":"openUrl"})).await;
    let page = reqwest::Url::parse(page["url"].as_str().unwrap()).unwrap();
    let state = page.query_pairs().find(|(k, _)| k == "state").unwrap().1;
    let browser = reqwest::Client::builder()
        .redirect(reqwest::redirect::Policy::none())
        .build()
        .unwrap();
    for (state, code, onward) in [
        ("guess", 404, None),
        (&*state, 302, Some("fyi.8i.mac://signed-in")),
    ] {
        let to = format!("http://127.0.0.1:{}/callback", at.1);
        let r = browser
            .get(to)
            .query(&[("code", "code-1"), ("state", state)])
            .header("host", format!("localhost:{}", at.1))
            .send()
            .await
            .unwrap();
        assert_eq!(r.status(), code);
        let location = r.headers().get("location").map(|l| l.to_str().unwrap());
        assert_eq!(location, onward);
    }
    app.until(json!({"event":"cloud","state":"signedIn"})).await;
    let listed = app.until(json!({"event":"hosted"})).await;
    assert_eq!(listed["hosted"], json!([{"centurion":"minerva"}]));
    app.say(json!({"do":"cloudOpen","to":"minerva"})).await;
    app.until(json!({"event":"cloudTasks","agent":"minerva","cloud":[]}))
        .await;
    app.say(json!({"do":"cloudSend","to":"minerva","body":"hello"}))
        .await;
    loop {
        let v = app.until(json!({"event":"cloudTasks"})).await;
        if v["cloud"][0]["id"] == "m1" {
            break;
        }
    }
    drop(app.input);
    let left = tokio::time::timeout(Duration::from_secs(10), app.child.wait()).await;
    assert!(left.unwrap().unwrap().success());
    // The fake node service counts every request, and no key or CLI start is left behind.
    assert_eq!(cloud.lock().unwrap().calls, 0);
    assert!(!home.join("starts").exists());
    // The file has the client name of the sign-in, but nothing of a node or a token.
    let kept = std::fs::read_to_string(home.join("state/node.json")).unwrap();
    assert!(!kept.contains(ACCESS_CANARY));
    let kept: Value = serde_json::from_str(&kept).unwrap();
    assert_eq!(
        (&kept["cloudApp"], &kept["key"]),
        (&json!("c1"), &json!(""))
    );
}

/// The app keeps the sign-in, so a restart needs no browser until the service ends it.
#[tokio::test]
async fn a_kept_sign_in_outlives_the_app_and_a_plan_waits_for_approval() {
    let dir = tempfile::tempdir().unwrap();
    let home = dir.path();
    furnish(home);
    let (cloud, base) = cloud().await;
    let (host, plugin) = host().await;
    cloud.lock().unwrap().approved = true;
    // A sign-in from an earlier start, whose access token is over.
    let kept = json!({"client_id":"c1","granted_scopes":["openid"],"token_received_at":1,"issuer":format!("{plugin}/auth/v1"),
        "token_response":{"access_token":"old","token_type":"bearer","expires_in":60,"refresh_token":"r"}});
    host.lock().unwrap().lasting = true;
    let mut app = App::start(home, &base, &plugin);
    app.until(json!({"event":"hive"})).await;
    app.say(json!({"do":"cloudRestore","secret":kept.to_string()}))
        .await;
    // It is renewed before the person opens anything.
    let newer = app.until(json!({"event":"cloudKeep"})).await;
    let renewed: Value = serde_json::from_str(newer["secret"].as_str().unwrap()).unwrap();
    assert!(renewed["token_response"]["access_token"] == ACCESS_CANARY);
    assert!(renewed["token_response"]["refresh_token"] == RENEWED_CANARY);
    app.until(json!({"event":"cloud","state":"signedIn"})).await;
    app.say(json!({"do":"cloudOpen","to":"minerva"})).await;
    app.until(json!({"event":"cloudTasks","agent":"minerva"}))
        .await;

    // The lead plans, nothing starts, and an approved plan runs here and in the cloud.
    let plan = r#"{"steps":[{"title":"a","agent":"claude","prompt":"first"},{"title":"b","agent":"cloud:minerva","prompt":"second","after":[0]}]}"#;
    std::fs::write(home.join("plan"), plan).unwrap();
    app.say(
        json!({"do":"swarmPlan","id":"w1","goal":"ship it","lead":"claude",
        "members":[{"id":"claude","name":"Claude"},{"id":"cloud:minerva","name":"Minerva"}]}),
    )
    .await;
    let state = |v: &Value| v["swarm"]["state"].as_str().unwrap().to_string();
    let planned = loop {
        let v = app.until(json!({"event":"swarm"})).await;
        if state(&v) == "planned" {
            break v;
        }
    };
    assert_eq!(planned["swarm"]["steps"][1]["after"], json!([0]));
    let starts = || std::fs::read_to_string(home.join("starts")).unwrap_or_default();
    assert!(starts().contains("--tools Read,Grep,Glob"));
    assert!(!starts().contains(":: first") && host.lock().unwrap().tasks.is_empty());
    app.say(json!({"do":"swarmRun","id":"w1"})).await;
    loop {
        let v = app.until(json!({"event":"swarm"})).await;
        if v["swarm"]["steps"][1]["taskRef"] == "m1" {
            break;
        }
    }
    {
        let mut s = host.lock().unwrap();
        assert!(s.tasks[0]["message"]
            .as_str()
            .unwrap()
            .contains("done: first"));
        s.tasks[0]["state"] = json!("completed");
        s.tasks[0]["reply"] = json!("found it");
    }
    let done = loop {
        let v = app.until(json!({"event":"swarm"})).await;
        if state(&v) == "completed" {
            break v;
        }
    };
    assert!(done["swarm"]["summary"].as_str().unwrap().contains("done:"));
    // The window leaves out the conversation that a step made.
    assert_eq!(done["swarm"]["steps"][0]["sessions"], json!(["s-1"]));
    assert_eq!(done["swarm"]["steps"][1]["sessions"], json!([]));

    // Signing out makes the app forget it.
    app.say(json!({"do":"cloudSignOut"})).await;
    app.until(json!({"event":"cloudKeep","secret":""})).await;
    let files = std::fs::read_to_string(home.join("state/node.json")).unwrap();
    assert!(!files.contains(ACCESS_CANARY) && !files.contains(RENEWED_CANARY));
}

#[tokio::test]
async fn closing_companion_before_approval_leaves_no_enrollment() {
    let dir = tempfile::tempdir().unwrap();
    furnish(dir.path());
    let (cloud, base) = cloud().await;
    let mut app = App::launch(dir.path(), &base, &base, true);
    app.until(json!({"event":"pairing","userCode":"BCDF-GHJK"}))
        .await;
    drop(app.input);
    let exit = tokio::time::timeout(Duration::from_secs(5), app.child.wait())
        .await
        .unwrap()
        .unwrap();
    assert!(exit.success());
    assert!(!dir.path().join("state/node.json").exists());
    assert!(cloud.lock().unwrap().synced.is_empty());
}

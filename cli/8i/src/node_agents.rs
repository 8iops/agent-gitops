//! Finds the agent CLIs on this computer and reads their event streams.
//!
//! Each CLI keeps its own sign-in, settings and sandbox. Nothing here passes a flag that
//! skips permission checks, so an action that would need a prompt is refused by the CLI.
use serde::Serialize;
use serde_json::Value;
use std::{
    collections::HashMap,
    path::{Path, PathBuf},
    process::Stdio,
    time::{Duration, Instant},
};
use tokio::{
    io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader},
    process::Command,
    sync::{mpsc, watch},
    time::timeout,
};

const LIMIT: Duration = Duration::from_secs(2 * 3600);

#[derive(Clone, Debug)]
pub struct Agent {
    pub id: &'static str,
    pub version: String,
    pub path: PathBuf,
    /// What the CLI says about its own sign-in. None when it has no such command.
    pub signed_in: Option<bool>,
    pub(crate) search: String,
}

/// What a step was, never its command line, path or output.
#[derive(Clone, Debug, Default, PartialEq, Serialize)]
pub struct Step {
    #[serde(rename = "type")]
    pub kind: &'static str,
    #[serde(skip_serializing_if = "String::is_empty")]
    pub tool: String,
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub failed: bool,
    pub ms: u64,
}
#[derive(Clone, Debug, Default)]
pub struct Progress {
    pub reply: String,
    pub steps: Vec<Step>,
    pub session: Option<String>,
}
#[derive(Debug)]
pub struct Outcome {
    pub state: &'static str,
    pub reply: String,
    pub steps: Vec<Step>,
    pub session: Option<String>,
    /// What the CLI printed when it failed. Shown on this computer and never uploaded.
    pub detail: String,
}

/// An app started from the Finder gets a short PATH, so ask the login shell as well.
async fn search_path() -> String {
    let mut dirs: Vec<PathBuf> = vec![];
    let shell = std::env::var("SHELL").unwrap_or_else(|_| "/bin/sh".into());
    let asked = Command::new(shell)
        .args(["-lic", "printf '\\n__8i__%s\\n' \"$PATH\""])
        .stdin(Stdio::null())
        .stderr(Stdio::null())
        .process_group(0)
        .kill_on_drop(true)
        .output();
    if let Ok(Ok(out)) = timeout(Duration::from_secs(8), asked).await {
        let text = String::from_utf8_lossy(&out.stdout).into_owned();
        if let Some(path) = text.lines().rev().find_map(|l| l.strip_prefix("__8i__")) {
            dirs.extend(std::env::split_paths(path));
        }
    }
    dirs.extend(std::env::split_paths(
        &std::env::var_os("PATH").unwrap_or_default(),
    ));
    if let Some(home) = std::env::var_os("HOME").map(PathBuf::from) {
        for sub in [
            ".local/bin",
            ".npm-global/bin",
            ".bun/bin",
            ".volta/bin",
            ".gemini/bin",
        ] {
            dirs.push(home.join(sub));
        }
    }
    dirs.extend(["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"].map(PathBuf::from));
    let mut seen = std::collections::HashSet::new();
    dirs.retain(|d| d.is_absolute() && seen.insert(d.clone()));
    std::env::join_paths(dirs)
        .ok()
        .and_then(|p| p.into_string().ok())
        .unwrap_or_default()
}
fn executable(path: &Path) -> bool {
    use std::os::unix::fs::PermissionsExt;
    path.metadata()
        .is_ok_and(|m| m.is_file() && m.permissions().mode() & 0o111 != 0)
}
/// The program inside a desktop app, for a Mac that has the app and no separate CLI.
fn bundled(id: &str, home: &Path) -> Option<PathBuf> {
    match id {
        "codex" => [PathBuf::from("/Applications"), home.join("Applications")]
            .map(|d| d.join("ChatGPT.app/Contents/Resources/codex-cli/bin/codex"))
            .into_iter()
            .find(|p| executable(p)),
        "agy" => [PathBuf::from("/Applications"), home.join("Applications")]
            .map(|d| d.join("Gemini.app/Contents/Helpers/agy"))
            .into_iter()
            .find(|p| executable(p)),
        // Claude keeps each version as claude-code/VERSION/HASH and removes old ones.
        "claude" => {
            let folders = |d: &Path| {
                std::fs::read_dir(d)
                    .into_iter()
                    .flatten()
                    .flatten()
                    .map(|e| e.path())
                    .collect::<Vec<_>>()
            };
            folders(&home.join("Library/Application Support/Claude/claude-code"))
                .into_iter()
                .filter_map(|d| {
                    let name = d.file_name()?.to_str()?;
                    let version: Option<Vec<u64>> =
                        name.split('.').map(|n| n.parse().ok()).collect();
                    let program = folders(&d)
                        .into_iter()
                        .map(|h| h.join("claude.app/Contents/MacOS/claude"))
                        .find(|p| executable(p))?;
                    Some((version?, program))
                })
                .max()
                .map(|(_, program)| program)
        }
        _ => None,
    }
}
/// Only a hint for the person. A task still runs when the answer is no or unknown.
async fn signed_in(id: &str, path: &Path, search: &str) -> Option<bool> {
    let args = match id {
        "codex" => ["login", "status"],
        "claude" => ["auth", "status"],
        "agy" => ["usage", "--json"],
        _ => return None,
    };
    let asked = Command::new(path)
        .args(args)
        .env("PATH", search)
        .stdin(Stdio::null())
        .kill_on_drop(true)
        .output();
    let out = timeout(Duration::from_secs(8), asked).await.ok()?.ok()?;
    if id == "claude" {
        return serde_json::from_slice::<Value>(&out.stdout).ok()?["loggedIn"].as_bool();
    }
    if out.status.success() {
        return Some(true);
    }
    // Network failures and unsupported commands are not sign-out signals.
    let message = String::from_utf8_lossy(&out.stderr).to_ascii_lowercase();
    (message.contains("please sign in") || message.contains("not logged in")).then_some(false)
}

pub fn companion() -> bool {
    cfg!(target_os = "macos")
        && std::env::var_os("EIGHTI_COMPANION").as_deref() == Some(std::ffi::OsStr::new("1"))
}

async fn probe(id: &'static str, path: PathBuf, search: &str) -> Option<Agent> {
    let asked = Command::new(&path)
        .arg("--version")
        .env("PATH", search)
        .stdin(Stdio::null())
        .stderr(Stdio::null())
        .kill_on_drop(true)
        .output();
    let out = timeout(Duration::from_secs(5), asked).await.ok()?.ok()?;
    if !out.status.success() {
        return None;
    }
    let version: String = String::from_utf8_lossy(&out.stdout)
        .lines()
        .next()?
        .chars()
        .filter(|c| c.is_ascii_alphanumeric() || " ._()+-".contains(*c))
        .take(60)
        .collect();
    if version.trim().is_empty() {
        return None;
    }
    let signed_in = signed_in(id, &path, search).await;
    Some(Agent {
        id,
        version,
        path,
        signed_in,
        search: search.to_string(),
    })
}

async fn first_working(id: &'static str, paths: Vec<PathBuf>, search: &str) -> Option<Agent> {
    let mut tried = std::collections::HashSet::new();
    for path in paths {
        if executable(&path) && tried.insert(path.clone()) {
            if let Some(agent) = probe(id, path, search).await {
                return Some(agent);
            }
        }
    }
    None
}

pub async fn discover() -> Vec<Agent> {
    let search = search_path().await;
    let home = std::env::var_os("HOME").map(PathBuf::from);
    let mut found = vec![];
    for id in ["codex", "claude", "agy"] {
        if companion() && id == "claude" {
            continue;
        }
        let mut paths: Vec<_> = std::env::split_paths(&search).map(|d| d.join(id)).collect();
        if let Some(program) = home.as_deref().and_then(|h| bundled(id, h)) {
            if companion() {
                paths.insert(0, program)
            } else {
                paths.push(program)
            }
        }
        if let Some(agent) = first_working(id, paths, &search).await {
            found.push(agent)
        }
    }
    found
}

// Never transmit a process list, arguments, paths, or account identifiers.
pub async fn inventory(agents: &[Agent], detailed: bool) -> Vec<Value> {
    let processes = if detailed && cfg!(target_os = "macos") {
        let query = Command::new("/bin/ps")
            .args(["-U", &unsafe { libc::getuid() }.to_string(), "-o", "comm="])
            .kill_on_drop(true)
            .output();
        timeout(Duration::from_secs(2), query)
            .await
            .ok()
            .and_then(Result::ok)
            .filter(|o| o.status.success())
            .map(|o| String::from_utf8_lossy(&o.stdout).into_owned())
    } else {
        None
    };
    agents
        .iter()
        .map(|a| {
            let mut row = serde_json::json!({"id":a.id,"version":a.version});
            if detailed {
                if let Some(login) = a.signed_in {
                    row["signedIn"] = Value::Bool(login)
                }
                if let Some(list) = &processes {
                    row["running"] = Value::Bool(list.lines().any(|s| {
                        Path::new(s.trim()).file_name() == Some(std::ffi::OsStr::new(a.id))
                    }));
                }
            }
            row
        })
        .collect()
}

/// How a run may act and what it leaves behind.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub enum Mode {
    #[default]
    Work,
    /// Think about the work: change nothing and keep no conversation.
    Think,
}

fn arguments(
    id: &str,
    folder: &Path,
    session: Option<&str>,
    prompt: &str,
    mode: Mode,
) -> Vec<String> {
    let folder = folder.display().to_string();
    let mut args: Vec<&str> = vec![];
    match id {
        "codex" => {
            args.extend([
                "exec",
                "--json",
                "--skip-git-repo-check",
                "-C",
                &folder,
                "--sandbox",
            ]);
            match mode {
                Mode::Work => args.push("workspace-write"),
                Mode::Think => args.extend(["read-only", "--ephemeral"]),
            }
            if let Some(s) = session {
                args.extend(["resume", s]);
            }
            args.push("-");
        }
        "claude" => {
            args.extend([
                "-p",
                "--output-format",
                "stream-json",
                "--verbose",
                "--permission-mode",
            ]);
            match mode {
                Mode::Work => args.push("acceptEdits"),
                Mode::Think => args.extend([
                    "default",
                    "--tools",
                    "Read,Grep,Glob",
                    "--strict-mcp-config",
                    "--no-session-persistence",
                ]),
            }
            if let Some(s) = session {
                args.extend(["--resume", s]);
            }
        }
        _ => {
            args.extend(["--output-format", "stream-json", "--sandbox"]);
            if let Some(s) = session {
                args.extend(["--conversation", s]);
            }
            args.extend(["--print", prompt]);
        }
    }
    args.into_iter().map(String::from).collect()
}

/// Folds one CLI's JSON lines into a reply, steps and a conversation id.
#[derive(Default)]
struct Reader {
    reply: String,
    partial: String,
    steps: Vec<Step>,
    session: Option<String>,
    error: Option<String>,
    finished: bool,
    open: HashMap<String, (Instant, Step)>,
}
fn text(v: &Value) -> String {
    v.as_str().unwrap_or_default().to_string()
}
fn tool_name(name: &str) -> String {
    name.chars()
        .filter(|c| c.is_ascii_alphanumeric() || "_.:-".contains(*c))
        .take(120)
        .collect()
}
fn classify(name: &str) -> Step {
    let lower = name.to_lowercase();
    let kind = if lower.starts_with("mcp") {
        "McpToolCall"
    } else if lower.contains("web") {
        "WebSearch"
    } else if lower == "bash" || lower.contains("command") || lower.contains("shell") {
        "CommandExecution"
    } else if ["edit", "write", "replace"]
        .iter()
        .any(|w| lower.contains(w))
        && lower != "todowrite"
    {
        "FileChange"
    } else if lower.contains("todo") || lower.contains("plan") {
        "Plan"
    } else {
        "Other"
    };
    Step {
        kind,
        tool: if matches!(kind, "McpToolCall" | "Other") {
            tool_name(name)
        } else {
            String::new()
        },
        ..Step::default()
    }
}
impl Reader {
    fn begin(&mut self, id: String, step: Step) {
        self.open.entry(id).or_insert((Instant::now(), step));
    }
    fn end(&mut self, id: &str, fallback: Step, failed: bool) {
        let (since, mut step) = self
            .open
            .remove(id)
            .unwrap_or_else(|| (Instant::now(), fallback));
        step.failed = failed;
        step.ms = since.elapsed().as_millis() as u64;
        self.steps.push(step);
        if self.steps.len() > 200 {
            self.steps.remove(0);
        }
    }
    /// Returns true when there is something new to show.
    fn line(&mut self, agent: &str, v: &Value) -> bool {
        let before = (self.steps.len(), self.reply.len());
        match agent {
            "codex" => self.codex(v),
            "claude" => self.claude(v),
            _ => self.agy(v),
        }
        before != (self.steps.len(), self.reply.len())
    }
    fn codex(&mut self, v: &Value) {
        let item = &v["item"];
        match v["type"].as_str().unwrap_or_default() {
            "thread.started" => self.session = v["thread_id"].as_str().map(String::from),
            "turn.completed" => {
                self.finished = true;
                self.error = None;
            }
            "turn.failed" => self.error = Some(text(&v["error"]["message"])),
            // Codex also sends this for a reconnect that later succeeds.
            "error" => self.error = Some(text(&v["message"])),
            kind @ ("item.started" | "item.completed") => {
                let step = match item["type"].as_str().unwrap_or_default() {
                    "agent_message" => {
                        if kind == "item.completed" {
                            self.reply = text(&item["text"]);
                        }
                        return;
                    }
                    "command_execution" => classify("bash"),
                    "file_change" => classify("edit"),
                    "web_search" => classify("web"),
                    "mcp_tool_call" => Step {
                        kind: "McpToolCall",
                        tool: tool_name(&format!(
                            "{}.{}",
                            text(&item["server"]),
                            text(&item["tool"])
                        )),
                        ..Step::default()
                    },
                    "todo_list" => classify("plan"),
                    _ => return,
                };
                let id = text(&item["id"]);
                if kind == "item.started" {
                    self.begin(id, step);
                } else {
                    let failed = item["status"] == "failed"
                        || item["exit_code"].as_i64().is_some_and(|c| c != 0);
                    self.end(&id, step, failed);
                }
            }
            _ => {}
        }
    }
    fn claude(&mut self, v: &Value) {
        let parts = || v["message"]["content"].as_array().into_iter().flatten();
        // A subagent's own lines are part of one step of the main agent.
        let nested = v["parent_tool_use_id"].is_string();
        match v["type"].as_str().unwrap_or_default() {
            "system" if v["subtype"] == "init" => {
                self.session = v["session_id"].as_str().map(String::from)
            }
            "assistant" if !nested => {
                for part in parts() {
                    match part["type"].as_str() {
                        Some("text") => self.reply = text(&part["text"]),
                        Some("tool_use") => {
                            self.begin(text(&part["id"]), classify(&text(&part["name"])))
                        }
                        _ => {}
                    }
                }
            }
            "user" if !nested => {
                for part in parts().filter(|p| p["type"] == "tool_result") {
                    let id = text(&part["tool_use_id"]);
                    self.end(&id, classify("tool"), part["is_error"] == true);
                }
            }
            "result" => {
                // The subtype can say success for a failed run; is_error decides.
                if v["is_error"] == true {
                    self.error = Some(text(&v["result"]));
                } else {
                    self.finished = true;
                    if let Some(result) = v["result"].as_str().filter(|r| !r.is_empty()) {
                        self.reply = result.into();
                    }
                }
            }
            _ => {}
        }
    }
    fn agy(&mut self, v: &Value) {
        if let Some(id) = v["conversation_id"]
            .as_str()
            .or(v["result"]["conversation_id"].as_str())
            .filter(|id| !id.is_empty())
        {
            self.session = Some(id.into());
        }
        match v["type"].as_str().or(v["event"].as_str()) {
            Some("step_update") => {
                let (done, id) = (v["state"] == "DONE", v["step_index"].to_string());
                match v["step_type"].as_str() {
                    Some("agent_response") => {
                        if !self.open.contains_key(&id) {
                            self.partial.clear();
                            self.begin(id.clone(), Step::default());
                        }
                        self.partial
                            .push_str(v["text_delta"].as_str().unwrap_or_default());
                        if done {
                            self.open.remove(&id);
                            if !self.partial.is_empty() {
                                self.reply = std::mem::take(&mut self.partial);
                            }
                        }
                    }
                    Some("tool") => {
                        let step = classify(&text(&v["tool_name"]));
                        if done {
                            let error = &v["tool_info"]["error"];
                            let failed = !error.is_null() && error != "";
                            self.end(&id, step, failed);
                        } else {
                            self.begin(id, step);
                        }
                    }
                    _ => {}
                }
            }
            Some("result") => {
                let result = &v["result"];
                if result["status"] == "SUCCESS" {
                    self.finished = true;
                    if let Some(r) = result["response"].as_str().filter(|r| !r.is_empty()) {
                        self.reply = r.into();
                    }
                } else {
                    self.error = Some(match &result["error"] {
                        Value::String(s) => s.clone(),
                        other => text(&other["message"]),
                    });
                }
            }
            _ => {}
        }
    }
}

/// The CLI leads its own process group, so its shells and servers stop with it.
fn signal(group: Option<u32>, signal: i32) {
    if let Some(id) = group.and_then(|id| i32::try_from(id).ok()) {
        unsafe { libc::killpg(id, signal) };
    }
}

#[allow(clippy::too_many_arguments)]
pub async fn run(
    agent: &Agent,
    folder: &Path,
    session: Option<&str>,
    prompt: &str,
    mode: Mode,
    progress: mpsc::UnboundedSender<Progress>,
    mut stop: watch::Receiver<bool>,
) -> Outcome {
    // agy takes the prompt as an argument, where a leading dash would read as an option.
    let prompt = if prompt.starts_with('-') {
        format!("\n{prompt}")
    } else {
        prompt.to_string()
    };
    let mut reader = Reader::default();
    let outcome = |state, reply: String, reader: Reader| Outcome {
        state,
        reply,
        steps: reader.steps,
        session: reader.session,
        detail: String::new(),
    };
    let spawned = Command::new(&agent.path)
        .args(arguments(agent.id, folder, session, &prompt, mode))
        .current_dir(folder)
        .env("PATH", &agent.search)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .process_group(0)
        .kill_on_drop(true)
        .spawn();
    let mut child = match spawned {
        Ok(child) => child,
        Err(_) => return outcome("failed", "无法启动本机的 CLI。".into(), reader),
    };
    let group = child.id();
    let mut stdin = child.stdin.take().expect("piped");
    let input = (agent.id != "agy").then_some(prompt);
    tokio::spawn(async move {
        if let Some(text) = input {
            let _ = stdin.write_all(text.as_bytes()).await;
        }
    });
    let mut stderr = child.stderr.take().expect("piped");
    // Drain stderr so the CLI never blocks on it, and keep the end for the person here.
    let printed = tokio::spawn(async move {
        let (mut chunk, mut tail) = ([0u8; 4096], vec![]);
        while let Ok(n @ 1..) = stderr.read(&mut chunk).await {
            tail.extend_from_slice(&chunk[..n]);
            let extra = tail.len().saturating_sub(1500);
            tail.drain(..extra);
        }
        String::from_utf8_lossy(&tail).trim().to_string()
    });
    let mut lines = BufReader::new(child.stdout.take().expect("piped")).lines();
    let deadline = tokio::time::sleep(LIMIT);
    tokio::pin!(deadline);
    let mut ended = "";
    let mut exit = None;
    loop {
        tokio::select! {
            line = lines.next_line() => match line {
                Ok(Some(line)) => {
                    let Ok(value) = serde_json::from_str::<Value>(&line) else { continue };
                    if reader.line(agent.id, &value) {
                        let _ = progress.send(Progress { reply: reader.reply.clone(), steps: reader.steps.clone(), session: reader.session.clone() });
                    }
                }
                _ => break,
            },
            // A server that the agent left running keeps stdout open after the CLI ends.
            done = child.wait(), if exit.is_none() => {
                exit = Some(done.ok());
                deadline.as_mut().reset(tokio::time::Instant::now() + Duration::from_secs(1));
            }
            _ = stop.wait_for(|s| *s) => { ended = "stopped"; break }
            _ = &mut deadline => {
                if exit.is_none() { ended = "timeout" }
                break
            }
        }
    }
    if exit.is_none() {
        if !ended.is_empty() {
            signal(group, libc::SIGINT);
        }
        exit = timeout(Duration::from_secs(5), child.wait())
            .await
            .ok()
            .map(Result::ok);
    }
    signal(group, libc::SIGKILL);
    let _ = child.wait().await;
    let succeeded = exit.flatten().is_some_and(|e| e.success());
    match ended {
        "stopped" => outcome("interrupted", "已在本机停止。".into(), reader),
        "timeout" => outcome("failed", "超过 2 小时，已停止。".into(), reader),
        _ if reader.finished && succeeded => {
            let reply = std::mem::take(&mut reader.reply);
            outcome("completed", reply, reader)
        }
        _ => {
            let why = reader.error.take().filter(|e| !e.is_empty());
            let detail = match timeout(Duration::from_secs(1), printed).await {
                Ok(Ok(text)) if why.is_none() => text,
                _ => String::new(),
            };
            let reply = why.unwrap_or_else(|| {
                "本机的 CLI 没有正常结束，可能还没有登录。原因显示在那台电脑的 8i 里。".into()
            });
            Outcome {
                detail,
                ..outcome("failed", reply, reader)
            }
        }
    }
}

#[cfg(test)]
#[path = "node_agents_tests.rs"]
mod tests;

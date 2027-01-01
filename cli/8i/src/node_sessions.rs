//! Reads the conversations that the desktop agent apps keep on this computer.
//!
//! Codex answers through its own app server. The `franken-agent-detection` library knows
//! the files of the other apps. Nothing here writes to an app's folder, opens a sign-in
//! file or sends anything to a server: the result goes to the window on this computer.
use crate::node_agents::Agent;
use anyhow::{bail, ensure, Context, Result};
use franken_agent_detection::{
    AntigravityConnector, ClaudeCodeConnector, Connector, GrokConnector, NormalizedConversation,
    ScanContext, ScanRoot,
};
use serde::Serialize;
use serde_json::{json, Value};
use std::{
    collections::HashSet,
    path::{Path, PathBuf},
    process::Stdio,
    time::{Duration, UNIX_EPOCH},
};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    process::Command,
    time::timeout,
};

const LISTED: usize = 60;
/// Reading a conversation only for its title costs time, so few are read for that.
const PARSED: usize = 20;
const SHOWN: usize = 200;
const LENGTH: usize = 8000;

#[derive(Debug, PartialEq, Serialize)]
pub struct Session {
    pub id: String,
    pub title: String,
    pub folder: String,
    /// Milliseconds since 1970.
    pub updated: i64,
}
#[derive(Debug, PartialEq, Serialize)]
pub struct Message {
    pub role: String,
    pub text: String,
}

fn agy_roots(home: &Path) -> Vec<PathBuf> {
    ["antigravity", "antigravity-ide", "antigravity-cli"]
        .map(|d| home.join(".gemini").join(d))
        .into_iter()
        .filter(|d| d.join("brain").is_dir())
        .collect()
}
/// Grok Build has used both names for the folder of its desktop agent host.
fn grok_hosts(home: &Path) -> Vec<PathBuf> {
    ["agent-host-daemon", "agent-host"]
        .map(|d| home.join(".grok").join(d))
        .into_iter()
        .filter(|d| d.join("sessions").is_dir())
        .collect()
}
fn claude_desktop(home: &Path) -> PathBuf {
    home.join("Library/Application Support/Claude/claude-code-sessions")
}

/// The apps that keep conversations here, whether or not they have a CLI to run tasks.
pub fn stores(home: &Path) -> Vec<&'static str> {
    let mut found = vec![];
    if home.join(".codex/sessions").is_dir() {
        found.push("codex");
    }
    if home.join(".claude/projects").is_dir() || claude_desktop(home).is_dir() {
        found.push("claude");
    }
    if !agy_roots(home).is_empty() {
        found.push("agy");
    }
    if !grok_hosts(home).is_empty() || home.join(".grok/sessions").is_dir() {
        found.push("grok");
    }
    found
}

pub async fn list(id: &str, home: PathBuf, codex: Option<&Agent>) -> Result<Vec<Session>> {
    let mut sessions = match id {
        "codex" => codex_list(codex).await?,
        "claude" => tokio::task::spawn_blocking(move || claude_list(&home)).await??,
        "agy" => agy_list(home).await?,
        "grok" => tokio::task::spawn_blocking(move || grok_list(&home)).await??,
        _ => bail!("unknown app"),
    };
    sessions.sort_by_key(|s| std::cmp::Reverse(s.updated));
    sessions.truncate(LISTED);
    for s in &mut sessions {
        s.title = plain(&s.title).chars().take(120).collect();
    }
    Ok(sessions)
}

/// Names of conversations become part of a path or an argument of a CLI.
pub fn is_id(name: &str) -> bool {
    !name.is_empty()
        && name.len() <= 100
        && !name.starts_with('-')
        && name
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || c == b'-' || c == b'_')
}

pub async fn read(
    id: &str,
    session: &str,
    home: PathBuf,
    codex: Option<&Agent>,
) -> Result<Vec<Message>> {
    ensure!(is_id(session), "invalid session");
    let name = session.to_string();
    let mut messages = match id {
        "codex" => codex_read(codex, session).await?,
        "claude" => {
            tokio::task::spawn_blocking(move || {
                conversation(
                    &ClaudeCodeConnector::new(),
                    in_folders(&home.join(".claude/projects"), &format!("{name}.jsonl")),
                )
            })
            .await??
        }
        "agy" => {
            tokio::task::spawn_blocking(move || {
                let folder = agy_roots(&home)
                    .into_iter()
                    .map(|r| r.join("brain").join(&name))
                    .find(|d| d.is_dir());
                conversation(&AntigravityConnector::new(), folder)
            })
            .await??
        }
        "grok" => tokio::task::spawn_blocking(move || grok_read(&home, &name)).await??,
        _ => bail!("unknown app"),
    };
    messages.retain(|m| !m.text.is_empty());
    messages.drain(..messages.len().saturating_sub(SHOWN));
    for m in &mut messages {
        if let Some((end, _)) = m.text.char_indices().nth(LENGTH) {
            m.text.truncate(end);
            m.text.push('…');
        }
    }
    Ok(messages)
}

// ---- Codex: its own app server ----

/// One question to `codex app-server`, the interface that Codex offers to other apps.
pub(crate) async fn codex_ask(codex: Option<&Agent>, method: &str, params: Value) -> Result<Value> {
    let codex = codex.context("no Codex program")?;
    let mut child = Command::new(&codex.path)
        .arg("app-server")
        .env("PATH", &codex.search)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .kill_on_drop(true)
        .spawn()?;
    let mut input = child.stdin.take().context("no input")?;
    let mut lines = BufReader::new(child.stdout.take().context("no output")?).lines();
    let client = json!({"name":"8i","title":"8i","version":env!("CARGO_PKG_VERSION")});
    for message in [
        json!({"id":0,"method":"initialize","params":{"clientInfo":client}}),
        json!({"method":"initialized"}),
        json!({"id":1,"method":method,"params":params}),
    ] {
        input.write_all(format!("{message}\n").as_bytes()).await?;
    }
    let answer = async {
        while let Some(line) = lines.next_line().await? {
            let mut v: Value = serde_json::from_str(&line).unwrap_or_default();
            // A request from the server also has an id, but it names a method.
            if v["id"] == 1 && v["method"].is_null() {
                ensure!(
                    v["error"].is_null(),
                    "Codex refused: {}",
                    v["error"]["message"]
                );
                return Ok(v["result"].take());
            }
        }
        bail!("Codex ended without an answer")
    };
    timeout(Duration::from_secs(40), answer).await?
}
/// Another program can wrap its request in tags. The words between them name the
/// conversation, not the tags.
fn plain(title: &str) -> String {
    let title = title.trim();
    if !title.starts_with('<') {
        return title.into();
    }
    let words = title.split('<').skip(1);
    // A title can end inside a tag, because the app cuts it.
    let words = words.filter_map(|part| part.split_once('>').map(|(_, after)| after));
    let words = words.flat_map(str::split_whitespace);
    words.collect::<Vec<_>>().join(" ")
}
fn text(v: &Value) -> String {
    v.as_str().unwrap_or_default().trim().into()
}
async fn codex_list(codex: Option<&Agent>) -> Result<Vec<Session>> {
    // The default order is by creation, and "updated_at" follows the time of the files,
    // which Codex changes when it compresses old ones.
    let params = json!({"limit":LISTED,"sortKey":"recency_at",
        // Without this Codex leaves out what 8i itself started with `codex exec`.
        "sourceKinds":["cli","vscode","exec","appServer"]});
    let found = codex_ask(codex, "thread/list", params).await?;
    let threads = found["data"].as_array().context("unknown thread list")?;
    Ok(threads
        .iter()
        // A sub-agent belongs to the thread that started it.
        .filter(|t| t["parentThreadId"].is_null() && !t["source"]["subAgent"].is_object())
        .map(|t| Session {
            id: text(&t["id"]),
            title: [&t["name"], &t["preview"]]
                .map(text)
                .into_iter()
                .find(|s| !s.is_empty())
                .unwrap_or_default(),
            folder: text(&t["cwd"]),
            updated: t["recencyAt"]
                .as_i64()
                .or(t["updatedAt"].as_i64())
                .unwrap_or_default()
                * 1000,
        })
        .collect())
}
async fn codex_read(codex: Option<&Agent>, id: &str) -> Result<Vec<Message>> {
    let params = json!({"threadId":id,"limit":50,"sortDirection":"desc"});
    let found = codex_ask(codex, "thread/turns/list", params).await?;
    let turns = found["data"].as_array().context("unknown turn list")?;
    let mut messages = vec![];
    for item in turns
        .iter()
        .rev()
        .flat_map(|t| t["items"].as_array().into_iter().flatten())
    {
        match item["type"].as_str() {
            Some("userMessage") => messages.push(Message {
                role: "user".into(),
                text: item["content"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .map(|c| text(&c["text"]))
                    .filter(|t| !t.is_empty())
                    .collect::<Vec<_>>()
                    .join("\n"),
            }),
            Some("agentMessage") => messages.push(Message {
                role: "assistant".into(),
                text: text(&item["text"]),
            }),
            _ => {}
        }
    }
    Ok(messages)
}

// ---- The others: files that the library knows ----

fn context(root: PathBuf) -> ScanContext {
    ScanContext::with_roots(root.clone(), vec![ScanRoot::local(root)], None)
}
fn modified(path: &Path) -> i64 {
    path.metadata()
        .and_then(|m| m.modified())
        .ok()
        .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
        .map_or(0, |d| d.as_millis() as i64)
}
fn in_folders(root: &Path, name: &str) -> Option<PathBuf> {
    folders(root)
        .into_iter()
        .map(|d| d.join(name))
        .find(|p| p.exists())
}
fn folders(root: &Path) -> Vec<PathBuf> {
    let entries = std::fs::read_dir(root).into_iter().flatten().flatten();
    entries.map(|e| e.path()).filter(|p| p.is_dir()).collect()
}
fn conversation(app: &dyn Connector, source: Option<PathBuf>) -> Result<Vec<Message>> {
    let source = source.context("the conversation is no longer on this computer")?;
    let found = app.scan(&context(source))?;
    let found = found.into_iter().next().context("unknown format")?;
    Ok(spoken(&found))
}
/// What the person and the agent said, without tool calls and their output.
fn spoken(c: &NormalizedConversation) -> Vec<Message> {
    c.messages
        .iter()
        .filter(|m| matches!(m.role.as_str(), "user" | "assistant") && m.extra["isMeta"] != true)
        .map(|m| Message {
            role: m.role.clone(),
            text: m
                .content
                .lines()
                .filter(|l| !(l.starts_with("[Tool: ") && l.ends_with(']')))
                .collect::<Vec<_>>()
                .join("\n")
                .trim()
                .into(),
        })
        .collect()
}
fn session(id: String, c: &NormalizedConversation) -> Session {
    Session {
        id,
        title: c.title.clone().unwrap_or_default(),
        folder: c
            .workspace
            .as_ref()
            .map(|w| w.display().to_string())
            .unwrap_or_default(),
        updated: c.ended_at.or(c.started_at).unwrap_or(0),
    }
}
/// The newest sources first. Only these are read for a title.
fn newest(mut paths: Vec<PathBuf>) -> Vec<PathBuf> {
    paths.sort_by_cached_key(|p| std::cmp::Reverse(modified(p)));
    paths.truncate(PARSED);
    paths
}

/// The desktop app keeps a title and the id of the transcript that the CLI wrote.
fn claude_list(home: &Path) -> Result<Vec<Session>> {
    let (app, mut listed, mut known) = (ClaudeCodeConnector::new(), vec![], HashSet::new());
    let desktop = claude_desktop(home);
    if desktop.is_dir() {
        for c in app.scan(&context(desktop))? {
            let raw = c.messages.first().map_or(&Value::Null, |m| &m.extra["raw"]);
            let id = text(&raw["cliSessionId"]);
            for old in raw["priorCliSessionIds"].as_array().into_iter().flatten() {
                known.insert(text(old));
            }
            if !id.is_empty() {
                known.insert(id.clone());
                if raw["isArchived"] != true {
                    listed.push(session(id, &c));
                }
            }
        }
    }
    let stem = |p: &Path| {
        p.file_stem()
            .unwrap_or_default()
            .to_string_lossy()
            .into_owned()
    };
    let transcripts = folders(&home.join(".claude/projects"))
        .iter()
        .flat_map(|d| std::fs::read_dir(d).into_iter().flatten().flatten())
        .map(|e| e.path())
        .filter(|p| p.extension().is_some_and(|e| e == "jsonl") && !known.contains(&stem(p)))
        .collect();
    for path in newest(transcripts) {
        let id = stem(&path);
        if let Some(c) = app.scan(&context(path))?.first() {
            listed.push(session(id, c));
        }
    }
    Ok(listed)
}

/// Antigravity keeps titles in a database that the `sqlite3` of macOS can read. Without
/// it the library still finds each conversation and names it after its first request.
async fn agy_list(home: PathBuf) -> Result<Vec<Session>> {
    let (mut listed, mut rest) = (vec![], vec![]);
    for root in agy_roots(&home) {
        match agy_titles(&root.join("conversation_summaries.db")).await {
            Some(found) if !found.is_empty() => listed.extend(found),
            _ => rest.push(root),
        }
    }
    let parsed = tokio::task::spawn_blocking(move || -> Result<Vec<Session>> {
        let all = rest.iter().flat_map(|r| folders(&r.join("brain")));
        let mut listed = vec![];
        for path in newest(all.collect()) {
            let id = path
                .file_name()
                .unwrap_or_default()
                .to_string_lossy()
                .into_owned();
            if let Some(c) = AntigravityConnector::new().scan(&context(path))?.first() {
                listed.push(session(id, c));
            }
        }
        Ok(listed)
    });
    listed.extend(parsed.await??);
    Ok(listed)
}
async fn agy_titles(db: &Path) -> Option<Vec<Session>> {
    if !db.is_file() {
        return None;
    }
    // While the app is closed there is no log beside the database, and a read-only open
    // would need to create one. Then the file does not change and can be read as it is.
    let closed = !db.with_extension("db-wal").exists();
    let path = db.display().to_string();
    let path = path
        .replace('%', "%25")
        .replace('?', "%3f")
        .replace('#', "%23");
    let source = format!(
        "file:{path}?{}",
        if closed { "immutable=1" } else { "mode=ro" }
    );
    let query = "SELECT conversation_id AS id, coalesce(nullif(title,''),preview,'') AS title, \
        CASE WHEN json_valid(workspace_uris) \
        THEN coalesce(json_extract(workspace_uris,'$[0]'),'') ELSE '' END AS folder, \
        CAST(strftime('%s',last_modified_time) AS INTEGER)*1000 AS updated \
        FROM conversation_summaries WHERE coalesce(parent_conversation_id,'')='' \
        ORDER BY last_modified_time DESC LIMIT 60";
    let asked = Command::new("sqlite3")
        .args([
            "-readonly",
            "-json",
            "-cmd",
            ".timeout 3000",
            &source,
            query,
        ])
        .stdin(Stdio::null())
        .stderr(Stdio::null())
        .kill_on_drop(true)
        .output();
    let out = timeout(Duration::from_secs(10), asked).await.ok()?.ok()?;
    // After an error in one row sqlite3 still prints the rows before it as valid JSON.
    if !out.status.success() {
        return None;
    }
    let rows: Vec<Value> = serde_json::from_slice(&out.stdout).ok()?;
    let folder = |v: &Value| {
        let uri = reqwest::Url::parse(&text(v)).ok();
        let path = uri.and_then(|u| u.to_file_path().ok());
        path.map(|p| p.display().to_string()).unwrap_or_default()
    };
    Some(
        rows.iter()
            .map(|r| Session {
                id: text(&r["id"]),
                title: text(&r["title"]),
                folder: folder(&r["folder"]),
                updated: r["updated"].as_i64().unwrap_or_default(),
            })
            .collect(),
    )
}

/// The desktop agent host writes a small description and a transcript of plain JSON lines
/// for each session. The library reads the same transcript for Cursor, but only together
/// with a whole database engine, so these few lines read it here. It reads the Grok CLI.
fn grok_transcript(host: &Path, id: &str) -> Option<PathBuf> {
    in_folders(
        &host.join("projects"),
        &format!("agent-transcripts/{id}/{id}.jsonl"),
    )
}
fn grok_list(home: &Path) -> Result<Vec<Session>> {
    let mut listed = vec![];
    for host in grok_hosts(home) {
        for folder in folders(&host.join("sessions")) {
            let id = folder
                .file_name()
                .unwrap_or_default()
                .to_string_lossy()
                .into_owned();
            let raw = std::fs::read(folder.join("meta.json")).unwrap_or_default();
            let meta: Value = serde_json::from_slice(&raw).unwrap_or_default();
            // A sub-agent has a description and no transcript of its own.
            if meta["isArchived"] == true || grok_transcript(&host, &id).is_none() {
                continue;
            }
            listed.push(Session {
                id,
                title: text(&meta["title"]),
                folder: text(&meta["workspacePaths"][0]),
                updated: meta["updatedAtMs"].as_i64().unwrap_or_default(),
            });
        }
    }
    for path in newest(grok_cli(home)) {
        let id = path
            .file_name()
            .unwrap_or_default()
            .to_string_lossy()
            .into_owned();
        if let Some(c) = GrokConnector::new().scan(&context(path))?.first() {
            listed.push(session(id, c));
        }
    }
    Ok(listed)
}
/// `~/.grok/sessions/FOLDER/ID`
fn grok_cli(home: &Path) -> Vec<PathBuf> {
    folders(&home.join(".grok/sessions"))
        .iter()
        .flat_map(|d| folders(d))
        .collect()
}
fn grok_read(home: &Path, id: &str) -> Result<Vec<Message>> {
    let found = grok_hosts(home).iter().find_map(|h| grok_transcript(h, id));
    let Some(path) = found else {
        let cli = grok_cli(home).into_iter().find(|p| p.ends_with(id));
        return conversation(&GrokConnector::new(), cli);
    };
    let lines = std::fs::read_to_string(path)?;
    let lines = lines
        .lines()
        .filter_map(|l| serde_json::from_str::<Value>(l).ok());
    Ok(lines
        .filter(|v| matches!(v["role"].as_str(), Some("user" | "assistant")))
        .map(|v| Message {
            role: text(&v["role"]),
            text: v["message"]["content"]
                .as_array()
                .into_iter()
                .flatten()
                .filter(|c| c["type"] == "text")
                .map(|c| text(&c["text"]))
                .collect::<Vec<_>>()
                .join("\n"),
        })
        .collect())
}

#[cfg(test)]
#[path = "node_sessions_tests.rs"]
mod tests;

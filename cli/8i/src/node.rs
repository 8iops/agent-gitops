//! Local node: runs the Codex, Claude Code or agy CLI already installed on this computer
//! for tasks that its owner sends from Hive.
//!
//! The process opens outbound HTTPS only. Identity pairs the node and issues its token;
//! the 8i runtime holds the queue. Events go to stdout and commands come from stdin, one
//! JSON object per line, so the Mac app and a terminal drive the same process.
use crate::{
    node_agents::{self, Agent, Mode, Outcome, Progress},
    node_cloud, node_sessions,
    node_swarm::{Act, Member, Part, Slot, Step, Swarms},
    node_usage,
};
use anyhow::{bail, ensure, Context, Result};
use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine};
use reqwest::{Client, StatusCode};
use ring::{
    rand::SystemRandom,
    signature::{Ed25519KeyPair, KeyPair},
};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{
    collections::{BTreeMap, VecDeque},
    io::Write,
    path::{Path, PathBuf},
    sync::Arc,
    time::{Duration, Instant},
};
use tokio::{
    sync::{mpsc, watch, Mutex},
    time::sleep,
};

const IDENTITY: &str = "https://api.re8ch.com/auth/v2/node";
const RUNTIME: &str = "https://eighti.service.re8ch.com/v1/node";
const REPLY_LIMIT: usize = 32768;

pub(crate) fn emit(value: Value) {
    let mut out = std::io::stdout().lock();
    // A closed pipe means that the app is gone; the stdin reader ends the process.
    let _ = writeln!(out, "{value}");
    let _ = out.flush();
}
fn status(state: &str) {
    emit(json!({"event":"status","state":state}));
}

#[derive(Default, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", default)]
pub struct State {
    key: String,
    node_id: String,
    name: String,
    paired: bool,
    /// Last conversation for each agent and folder, so a follow-up keeps its context.
    sessions: BTreeMap<String, String>,
    /// The name of this app at the sign-in service. It is not a secret. An older version
    /// kept one under `cloudClient` that was not registered for a lasting sign-in.
    #[serde(rename = "cloudApp")]
    cloud_client: Option<String>,
}

/// The state file holds the private key, so only this user may read it.
pub struct Store {
    dir: PathBuf,
    _lock: std::fs::File,
}
impl Store {
    pub fn open(dir: PathBuf) -> Result<Self> {
        use std::os::{
            fd::AsRawFd,
            unix::fs::{DirBuilderExt, OpenOptionsExt},
        };
        std::fs::DirBuilder::new()
            .recursive(true)
            .mode(0o700)
            .create(&dir)
            .context("create node folder")?;
        let lock = std::fs::OpenOptions::new()
            .create(true)
            .truncate(false)
            .write(true)
            .mode(0o600)
            .open(dir.join("node.lock"))?;
        ensure!(
            unsafe { libc::flock(lock.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } == 0,
            "another 8i node is already running for this user"
        );
        Ok(Self { dir, _lock: lock })
    }
    pub fn load(&self) -> Result<State> {
        let path = self.dir.join("node.json");
        if !path.exists() {
            return Ok(State::default());
        }
        serde_json::from_str(&crate::client::read_bearer(&path)?).context("read node state")
    }
    fn save(&self, state: &State) -> Result<()> {
        use std::os::unix::fs::OpenOptionsExt;
        let part = self.dir.join("node.json.part");
        let _ = std::fs::remove_file(&part);
        let mut file = std::fs::OpenOptions::new()
            .create_new(true)
            .write(true)
            .mode(0o600)
            .open(&part)?;
        file.write_all(&serde_json::to_vec(state)?)?;
        file.sync_all()?;
        std::fs::rename(part, self.dir.join("node.json"))?;
        Ok(())
    }
    fn forget(&self) -> Result<()> {
        match std::fs::remove_file(self.dir.join("node.json")) {
            Err(e) if e.kind() != std::io::ErrorKind::NotFound => Err(e.into()),
            _ => Ok(()),
        }
    }
}

/// Why a call did not succeed. Only `Gone` ends the enrolment.
#[derive(Debug, PartialEq)]
pub enum Refusal {
    /// Network or server trouble: keep everything and try again.
    Unavailable,
    /// The owner has not approved the code yet.
    Pending,
    /// The owner's membership is paused.
    Suspended,
    /// Removed, expired or never known: pair again.
    Gone,
    /// The server refused this request for good.
    Rejected,
}

struct Token {
    value: String,
    until: Instant,
}
pub struct Api {
    client: Client,
    identity: String,
    runtime: String,
    node_id: String,
    key: Ed25519KeyPair,
    token: Mutex<Option<Token>>,
}

pub(crate) fn endpoint(name: &str, default: &str) -> Result<String> {
    let value = std::env::var(name).unwrap_or_else(|_| default.into());
    let url = reqwest::Url::parse(&value)?;
    ensure!(
        url.scheme() == "https" || url.host_str() == Some("127.0.0.1"),
        "HTTPS endpoint required"
    );
    Ok(value.trim_end_matches('/').into())
}
fn http() -> Result<Client> {
    Ok(Client::builder()
        .redirect(reqwest::redirect::Policy::none())
        .connect_timeout(Duration::from_secs(10))
        .timeout(Duration::from_secs(40))
        .user_agent(concat!("eighti-node/", env!("CARGO_PKG_VERSION")))
        .build()?)
}
async fn post(
    client: &Client,
    url: String,
    bearer: Option<&str>,
    body: &Value,
) -> Result<(StatusCode, Value), Refusal> {
    let mut request = client.post(url).json(body);
    if let Some(token) = bearer {
        // This program honors `confirm`. Without the header the service keeps such tasks back.
        request = request.bearer_auth(token).header("X-8i-Node-Confirm", "1");
    }
    let reply = request.send().await.map_err(|_| Refusal::Unavailable)?;
    let code = reply.status();
    if code.is_server_error() || code == StatusCode::TOO_MANY_REQUESTS {
        return Err(Refusal::Unavailable);
    }
    // An edge or captive portal can answer with a page. That says nothing about the node.
    let value = reply.json().await.map_err(|_| Refusal::Unavailable)?;
    Ok((code, value))
}

impl Api {
    pub fn new(state: &State) -> Result<Self> {
        let key = URL_SAFE_NO_PAD
            .decode(&state.key)
            .ok()
            .and_then(|k| Ed25519KeyPair::from_pkcs8(&k).ok())
            .context("node key unreadable")?;
        Ok(Self {
            client: http()?,
            identity: endpoint("EIGHTI_NODE_IDENTITY", IDENTITY)?,
            runtime: endpoint("EIGHTI_NODE_RUNTIME", RUNTIME)?,
            node_id: state.node_id.clone(),
            key,
            token: Mutex::new(None),
        })
    }
    /// Prove the key again when the last token is close to its end.
    async fn token(&self) -> Result<String, Refusal> {
        let mut held = self.token.lock().await;
        if let Some(t) = held.as_ref().filter(|t| t.until > Instant::now()) {
            return Ok(t.value.clone());
        }
        let url = |path: &str| format!("{}/{path}", self.identity);
        let (_, reply) = post(
            &self.client,
            url("challenge"),
            None,
            &json!({"nodeId":self.node_id}),
        )
        .await?;
        let challenge = match reply["state"].as_str() {
            Some("approved") => reply["challenge"].as_str().unwrap_or_default(),
            Some("pending") => return Err(Refusal::Pending),
            Some("suspended") => return Err(Refusal::Suspended),
            Some("gone") => return Err(Refusal::Gone),
            _ => return Err(Refusal::Unavailable),
        };
        // Never sign text that another protocol could accept as a proof.
        if !challenge.starts_with(&format!("userhub:node:v1:{}:", self.node_id)) {
            return Err(Refusal::Rejected);
        }
        let signature = URL_SAFE_NO_PAD.encode(self.key.sign(challenge.as_bytes()));
        let (code, reply) = post(
            &self.client,
            url("token"),
            None,
            &json!({"nodeId":self.node_id,"challenge":challenge,"signature":signature}),
        )
        .await?;
        // A second process or a slow network can use up the challenge first.
        let value = match reply["accessToken"].as_str() {
            Some(v) if code.is_success() => v.to_string(),
            _ => return Err(Refusal::Unavailable),
        };
        *held = Some(Token {
            value: value.clone(),
            until: Instant::now() + Duration::from_secs(50 * 60),
        });
        Ok(value)
    }
    async fn runtime(&self, action: &str, body: &Value) -> Result<Value, Refusal> {
        for _ in 0..2 {
            let token = self.token().await?;
            let url = format!("{}/{action}", self.runtime);
            let (code, mut reply) = post(&self.client, url, Some(&token), body).await?;
            match code.as_u16() {
                200 => return Ok(reply["result"].take()),
                // The token ended early. The next challenge says why.
                401 => {
                    let mut held = self.token.lock().await;
                    if held.as_ref().is_some_and(|t| t.value == token) {
                        *held = None;
                    }
                }
                410 => return Err(Refusal::Gone),
                // The route appears only after the runtime release that enables nodes.
                404 => return Err(Refusal::Unavailable),
                _ => return Err(Refusal::Rejected),
            }
        }
        Err(Refusal::Unavailable)
    }
    /// Tell both services. Neither answer matters once the key is deleted here.
    async fn leave(&self) {
        let _ = self.runtime("leave", &json!({})).await;
        if let Ok(token) = self.token().await {
            let url = format!("{}/leave", self.identity);
            let _ = post(&self.client, url, Some(&token), &json!({})).await;
        }
    }
    /// Deliver a report until the server takes or refuses it.
    async fn report(&self, body: Value) -> Result<(), Refusal> {
        let mut pause = 2;
        loop {
            match self.runtime("report", &body).await {
                Ok(_) => return Ok(()),
                Err(Refusal::Unavailable | Refusal::Suspended | Refusal::Pending) => {
                    sleep(Duration::from_secs(pause)).await;
                    pause = (pause * 2).min(60);
                }
                Err(refused) => return Err(refused),
            }
        }
    }
}

/// Ask Identity for a code and wait until the owner approves it.
async fn pair(store: &Store, name: &str) -> Result<State> {
    let identity = endpoint("EIGHTI_NODE_IDENTITY", IDENTITY)?;
    let document = Ed25519KeyPair::generate_pkcs8(&SystemRandom::new())
        .map_err(|_| anyhow::anyhow!("cannot create a node key"))?;
    let key = Ed25519KeyPair::from_pkcs8(document.as_ref())
        .map_err(|_| anyhow::anyhow!("cannot read the new node key"))?;
    let platform = if cfg!(target_os = "macos") {
        "macos"
    } else {
        "linux"
    };
    let (code, reply) = post(
        &http()?,
        format!("{identity}/pair"),
        None,
        &json!({"publicKey":URL_SAFE_NO_PAD.encode(key.public_key()),"name":name,"platform":platform}),
    )
    .await
    .map_err(|_| anyhow::anyhow!("pairing service unavailable"))?;
    let node_id = reply["nodeId"].as_str().unwrap_or_default();
    ensure!(
        code.is_success() && !node_id.is_empty(),
        "pairing request refused"
    );
    let mut state = State {
        key: URL_SAFE_NO_PAD.encode(document.as_ref()),
        node_id: node_id.into(),
        name: name.into(),
        ..State::default()
    };
    emit(
        json!({"event":"pairing","userCode":reply["userCode"],"verificationUri":reply["verificationUri"],"expiresAt":reply["expiresAt"]}),
    );
    let api = Api::new(&state)?;
    let every = Duration::from_secs(reply["interval"].as_u64().unwrap_or(3).clamp(1, 30));
    loop {
        match api.token().await {
            Ok(_) => break,
            Err(Refusal::Pending | Refusal::Unavailable | Refusal::Suspended) => sleep(every).await,
            Err(_) => {
                emit(json!({"event":"pairingExpired"}));
                bail!("the pairing code expired");
            }
        }
    }
    state.paired = true;
    store.save(&state)?;
    emit(json!({"event":"paired","name":state.name}));
    Ok(state)
}

#[derive(Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
struct Task {
    task_ref: String,
    agent: String,
    body: String,
    state: String,
    /// An AI client sent it, so ask here even when Hive tasks run directly.
    #[serde(default)]
    confirm: bool,
    /// The person typed it in the app on this computer. Hive never hears of it.
    #[serde(skip)]
    here: bool,
    /// The conversation that it goes on with, and the folder of that conversation.
    #[serde(skip)]
    session: Option<String>,
    #[serde(skip)]
    folder: Option<PathBuf>,
    /// The coordinated run that it is part of. The window shows that run, not this task.
    #[serde(skip)]
    slot: Option<Slot>,
}

#[derive(Deserialize)]
#[serde(
    tag = "do",
    rename_all = "camelCase",
    rename_all_fields = "camelCase",
    deny_unknown_fields
)]
pub(crate) enum Command {
    Approve {
        task_ref: String,
    },
    Decline {
        task_ref: String,
    },
    Stop {
        task_ref: String,
    },
    Auto {
        value: bool,
    },
    Fresh {
        agent: String,
    },
    /// Look for CLIs again, for example after a sign-in.
    Look,
    /// List the conversations that an agent app keeps on this computer.
    Sessions {
        agent: String,
    },
    /// Read one of them.
    Session {
        agent: String,
        id: String,
    },
    /// Run a task that the person typed on this computer. Typing it is the approval.
    /// With a session it goes on with that conversation, in its folder.
    Ask {
        agent: String,
        body: String,
        #[serde(default)]
        id: Option<String>,
        #[serde(default)]
        session: Option<String>,
        #[serde(default)]
        folder: Option<PathBuf>,
    },
    /// Let a lead agent split a goal into steps. Nothing runs before `swarmRun`.
    SwarmPlan {
        id: String,
        goal: String,
        lead: String,
        members: Vec<Member>,
    },
    /// Run an approved plan, or go on with one that ended early.
    SwarmRun {
        id: String,
        #[serde(default)]
        steps: Option<Vec<Step>>,
    },
    SwarmStop {
        id: String,
    },
    SwarmForget {
        id: String,
    },
    /// Talk to the agents in the cloud as the signed-in person.
    CloudSignIn,
    CloudSignOut,
    /// The sign-in window is gone.
    CloudCancel {
        #[serde(default)]
        why: String,
    },
    /// The app can keep a sign-in, and this is the one it kept.
    CloudRestore {
        secret: String,
    },
    CloudOpen {
        to: String,
    },
    CloudSend {
        to: String,
        body: String,
    },
    CloudRetry {
        id: String,
    },
    CloudDrop {
        id: String,
    },
}
impl Command {
    /// What it asks of the person's own account, if anything.
    fn cloud(self) -> Option<node_cloud::Ask> {
        use node_cloud::Ask;
        Some(match self {
            Command::CloudSignIn => Ask::SignIn,
            Command::CloudSignOut => Ask::SignOut,
            Command::CloudCancel { why } => Ask::Cancel(why),
            Command::CloudRestore { secret } => Ask::Restore(secret),
            Command::CloudOpen { to } => Ask::Open(to),
            Command::CloudSend { to, body } => Ask::Send { to, body },
            Command::CloudRetry { id } => Ask::Retry(id),
            Command::CloudDrop { id } => Ask::Drop(id),
            _ => return None,
        })
    }
}
pub(crate) enum Event {
    Command(Command),
    InputClosed,
    Synced(Result<Value, Refusal>),
    /// The owner's hosted agents and other computers, for display only.
    Around(Value),
    Usage(serde_json::Map<String, Value>),
    Progress(String, Progress),
    /// The report for this task is settled, so the slot is free.
    Closed(String, Result<(), Refusal>, Option<Outcome>),
    /// The sign-in service knows this app under a new name.
    Client(String),
    /// News about a hosted step of a coordinated run.
    Hosted {
        key: String,
        state: String,
        reply: String,
        task: Option<String>,
    },
}

fn show(task: &Task, state: &str, reply: &str) {
    show_session(task, state, reply, task.session.as_deref());
}
/// The conversation id stays on this computer. The app uses it to open the desktop app.
fn show_session(task: &Task, state: &str, reply: &str, session: Option<&str>) {
    if task.slot.is_some() {
        return;
    }
    emit(
        json!({"event":"task","taskRef":task.task_ref,"agent":task.agent,"body":task.body,"state":state,"reply":reply,"session":session,"folder":task.folder,"here":task.here}),
    );
}
fn show_agents(agents: &[Agent]) {
    let agents: Vec<_> = agents
        .iter()
        .map(|a| json!({"id":a.id,"version":a.version,"path":a.path,"signedIn":a.signed_in}))
        .collect();
    emit(json!({"event":"agents","agents":agents}));
    let stores = user_home().map(|h| node_sessions::stores(&h));
    emit(json!({"event":"stores","stores":stores.unwrap_or_default()}));
}
fn user_home() -> Result<PathBuf> {
    Ok(PathBuf::from(
        std::env::var_os("HOME").context("HOME is not set")?,
    ))
}
/// Local conversations go to the app on this computer and nowhere else.
fn show_sessions(agents: &[Agent], agent: String, id: Option<String>) {
    let codex = agents.iter().find(|a| a.id == "codex").cloned();
    tokio::spawn(async move {
        let mut event = json!({"event":"sessions","agent":agent});
        let found = async {
            let home = user_home()?;
            Ok::<_, anyhow::Error>(match &id {
                None => json!(node_sessions::list(&agent, home, codex.as_ref()).await?),
                Some(id) => json!(node_sessions::read(&agent, id, home, codex.as_ref()).await?),
            })
        };
        let found = found.await;
        if let Err(e) = &found {
            event["message"] = json!(e.to_string());
        }
        match id {
            None => event["sessions"] = found.unwrap_or_else(|_| json!([])),
            Some(id) => {
                event["event"] = json!("session");
                event["id"] = json!(id);
                event["messages"] = found.unwrap_or_else(|_| json!([]));
            }
        }
        emit(event);
    });
}
fn clip(text: &str) -> String {
    let text = text.replace('\0', "");
    let mut end = text.len().min(REPLY_LIMIT);
    while !text.is_char_boundary(end) {
        end -= 1;
    }
    text[..end].into()
}

pub struct Options {
    pub folder: PathBuf,
    pub auto: bool,
    /// End when stdin closes, so the node never outlives the app that started it.
    pub attached: bool,
}

/// More CLIs at once would only slow each other down.
const AT_ONCE: usize = 4;
struct Running {
    task: Task,
    /// Runs that share a name here must not overlap.
    lanes: Vec<String>,
    stop: watch::Sender<bool>,
}
struct Node {
    api: Arc<Api>,
    store: Store,
    state: State,
    options: Options,
    agents: Vec<Agent>,
    inventory_ack: bool,
    /// What each agent last said about its subscription, for a service that takes it.
    usage: serde_json::Map<String, Value>,
    accepts_usage: bool,
    events: mpsc::UnboundedSender<Event>,
    waiting: BTreeMap<String, Task>,
    approved: VecDeque<Task>,
    running: Vec<Running>,
    /// Tasks whose final report is still on its way.
    closing: BTreeMap<String, Task>,
    cloud: mpsc::UnboundedSender<node_cloud::Ask>,
    swarms: Swarms,
    /// The owner's hosted agents and other computers, as last seen.
    around: Value,
}

impl Node {
    /// Tasks from Hive that this process still has.
    fn held(&self) -> Vec<&str> {
        self.waiting
            .values()
            .chain(&self.approved)
            .chain(self.running.iter().map(|r| &r.task))
            .chain(self.closing.values())
            .filter(|t| !t.here)
            .map(|t| &t.task_ref)
            .map(String::as_str)
            .collect()
    }
    fn sync(&self, wait: bool, pause: Duration) {
        let local = self.agents.clone();
        let detailed = self.inventory_ack && node_agents::companion();
        let active = self
            .held()
            .into_iter()
            .map(str::to_owned)
            .collect::<Vec<_>>();
        let usage = self.accepts_usage.then(|| self.usage.clone());
        let (api, events) = (self.api.clone(), self.events.clone());
        tokio::spawn(async move {
            sleep(pause).await;
            let mut agents = node_agents::inventory(&local, detailed).await;
            for row in &mut agents {
                let id = row["id"].as_str().unwrap_or_default().to_owned();
                if let Some(found) = usage.as_ref().and_then(|u| u.get(&id)) {
                    row["usage"] = found.clone();
                }
            }
            let body = json!({"agents":agents,"active":active,"wait":wait});
            let _ = events.send(Event::Synced(api.runtime("sync", &body).await));
        });
    }
    /// Ask what is around this computer in Hive. An older service has no such route, and
    /// the next look simply tries again.
    fn look_around(&self) {
        let (api, events) = (self.api.clone(), self.events.clone());
        tokio::spawn(async move {
            if let Ok(hive) = api.runtime("hive", &json!({})).await {
                let _ = events.send(Event::Around(hive));
            }
        });
    }
    /// Close a task that never ran, or whose run was lost.
    fn close(&mut self, task: Task, state: &'static str) {
        show(&task, state, "");
        if let Some(slot) = &task.slot {
            let acts = self.swarms.done(slot, state, "这台电脑上找不到这个 CLI。");
            return self.act(acts);
        }
        if task.here {
            return;
        }
        let (api, events) = (self.api.clone(), self.events.clone());
        let id = task.task_ref.clone();
        self.closing.insert(id.clone(), task);
        tokio::spawn(async move {
            let done = api.report(json!({"taskRef":id,"state":state})).await;
            let _ = events.send(Event::Closed(id, done, None));
        });
    }
    fn receive(&mut self, task: Task) {
        if self.held().contains(&task.task_ref.as_str()) {
            return;
        }
        if task.state == "working" {
            // It had started before this process did. Running it again could repeat its
            // effects, so report it and let the owner decide.
            return self.close(task, "interrupted");
        }
        if self.options.auto && !task.confirm {
            show(&task, "approved", "");
            self.approved.push_back(task);
        } else {
            show(&task, "waiting", "");
            self.waiting.insert(task.task_ref.clone(), task);
        }
    }
    fn drop_cancelled(&mut self, id: &str) {
        if let Some(run) = self.running.iter().find(|r| r.task.task_ref == id) {
            let _ = run.stop.send(true);
            return;
        }
        let queued = self.approved.iter().position(|t| t.task_ref == id);
        let task = self
            .waiting
            .remove(id)
            .or_else(|| queued.and_then(|i| self.approved.remove(i)));
        if let Some(task) = task {
            show(&task, "cancelled", "");
        }
    }
    fn session_key(&self, agent: &str) -> String {
        format!("{agent}|{}", self.options.folder.display())
    }
    /// Tasks from Hive share a folder and a conversation, so they run one after another.
    fn lanes(&self, task: &Task, session: Option<&String>) -> Vec<String> {
        let hive = (!task.here).then(|| "hive".to_string());
        let talk = session.map(|s| format!("{}|{s}", task.agent));
        hive.into_iter().chain(talk).collect()
    }
    fn start_next(&mut self) {
        let mut i = 0;
        while i < self.approved.len() && self.running.len() < AT_ONCE {
            let task = &self.approved[i];
            let session = if task.here {
                task.session.clone()
            } else {
                let key = self.session_key(&task.agent);
                self.state.sessions.get(&key).cloned()
            };
            let lanes = self.lanes(task, session.as_ref());
            // Look at the queue before this one too, so that nobody is overtaken in a lane.
            let earlier = self.approved.iter().take(i).any(|t| {
                let key = self.session_key(&t.agent);
                let held = t.session.as_ref().or(self.state.sessions.get(&key));
                self.lanes(t, held.filter(|_| t.session.is_some() || !t.here))
                    .iter()
                    .any(|l| lanes.contains(l))
            });
            let taken = |r: &Running| r.lanes.iter().any(|l| lanes.contains(l));
            if earlier || self.running.iter().any(taken) {
                i += 1;
                continue;
            }
            let mut task = self.approved.remove(i).expect("checked above");
            task.session = session;
            self.start(task, lanes);
        }
    }
    fn start(&mut self, task: Task, lanes: Vec<String>) {
        let Some(agent) = self.agents.iter().find(|a| a.id == task.agent).cloned() else {
            return self.close(task, "failed");
        };
        let (stop, stopped) = watch::channel(false);
        let session = task.session.clone();
        let mode = match &task.slot {
            Some(s) if !matches!(s.part, Part::Step(_)) => Mode::Think,
            _ => Mode::Work,
        };
        let (api, events, folder) = (
            self.api.clone(),
            self.events.clone(),
            task.folder
                .clone()
                .unwrap_or_else(|| self.options.folder.clone()),
        );
        show(&task, "working", "");
        if let Some(slot) = &task.slot {
            self.swarms.working(slot);
        }
        self.running.push(Running {
            task: task.clone(),
            lanes,
            stop,
        });
        tokio::spawn(async move {
            let (id, here) = (task.task_ref.clone(), task.here);
            // The server records the start first. If it refuses, nothing runs.
            let begun = if here {
                Ok(())
            } else {
                api.report(json!({"taskRef":id,"state":"working"})).await
            };
            if begun.is_err() || *stopped.borrow() {
                let _ = events.send(Event::Closed(id, begun, None));
                return;
            }
            let (progress, mut updates) = mpsc::unbounded_channel::<Progress>();
            let relay = {
                let (api, events, id) = (api.clone(), events.clone(), id.clone());
                tokio::spawn(async move {
                    while let Some(mut p) = updates.recv().await {
                        while let Ok(newer) = updates.try_recv() {
                            p = newer;
                        }
                        let body = json!({"taskRef":id,"state":"working","reply":clip(&p.reply),"steps":p.steps});
                        let _ = events.send(Event::Progress(id.clone(), p));
                        // The final report carries everything, so a lost update is harmless.
                        if !here {
                            let _ = api.runtime("report", &body).await;
                        }
                        sleep(Duration::from_secs(if here { 1 } else { 2 })).await;
                    }
                })
            };
            let outcome = node_agents::run(
                &agent,
                &folder,
                session.as_deref(),
                &task.body,
                mode,
                progress,
                stopped,
            )
            .await;
            relay.abort();
            let done = if here {
                Ok(())
            } else {
                api.report(json!({"taskRef":id,"state":outcome.state,"reply":clip(&outcome.reply),"steps":outcome.steps}))
                    .await
            };
            let _ = events.send(Event::Closed(id, done, Some(outcome)));
        });
    }
    fn command(&mut self, command: Command) -> Result<()> {
        match command {
            Command::Approve { task_ref } => {
                if let Some(task) = self.waiting.remove(&task_ref) {
                    show(&task, "approved", "");
                    self.approved.push_back(task);
                }
            }
            Command::Decline { task_ref } => {
                if let Some(task) = self.waiting.remove(&task_ref) {
                    self.close(task, "declined");
                }
            }
            Command::Stop { task_ref } => {
                for run in self.running.iter().filter(|r| r.task.task_ref == task_ref) {
                    let _ = run.stop.send(true);
                }
                let queued = |t: &Task| t.here && t.task_ref == task_ref;
                if self.approved.iter().any(queued) {
                    self.drop_cancelled(&task_ref);
                }
            }
            Command::Auto { value } => self.options.auto = value,
            Command::Fresh { agent } => {
                let key = self.session_key(&agent);
                self.state.sessions.remove(&key);
                self.store.save(&self.state)?;
            }
            // Handled in the event loop, which can wait for the CLIs.
            Command::Look => {}
            Command::Sessions { agent } => show_sessions(&self.agents, agent, None),
            Command::Session { agent, id } => show_sessions(&self.agents, agent, Some(id)),
            Command::Ask {
                agent,
                body,
                id,
                session,
                folder,
            } => {
                let id = id.filter(|id| node_sessions::is_id(id));
                let id = id.unwrap_or_else(|| uuid::Uuid::new_v4().to_string());
                let mut task = Task {
                    task_ref: format!("here-{id}"),
                    agent,
                    body,
                    state: "approved".into(),
                    confirm: false,
                    here: true,
                    session,
                    folder: None,
                    slot: None,
                };
                // A conversation belongs to its folder, which can be gone or too wide.
                let checked = match &task.session {
                    Some(s) if !node_sessions::is_id(s) => Err(anyhow::anyhow!("invalid session")),
                    Some(_) => folder
                        .context("no folder")
                        .and_then(|f| check_folder(&f))
                        .map(Some),
                    None => Ok(None),
                };
                match checked {
                    Ok(folder) => task.folder = folder,
                    Err(_) => {
                        let why = "这个对话的文件夹已经不在，或者是整个个人文件夹，不能从这里接着运行。请在它自己的应用里继续。";
                        show(&task, "failed", why);
                        return Ok(());
                    }
                }
                show(&task, "approved", "");
                self.approved.push_back(task);
            }
            Command::SwarmPlan {
                id,
                goal,
                lead,
                members,
            } => {
                let known = |m: &Member| match m.id.strip_prefix(crate::node_swarm::HOSTED) {
                    Some(name) => self.hosts(name),
                    None => self.agents.iter().any(|a| a.id == m.id),
                };
                // Only these two can promise a run that changes nothing.
                let able = ["codex", "claude"].contains(&lead.as_str());
                if able && node_sessions::is_id(&id) && members.iter().all(known) {
                    let folder = self.options.folder.clone();
                    let acts = self.swarms.plan(id, goal, lead, members, folder);
                    self.act(acts);
                }
            }
            Command::SwarmRun { id, steps } => {
                let acts = self.swarms.run(&id, steps);
                self.act(acts);
            }
            Command::SwarmStop { id } => {
                let keys = self.swarms.stop(&id);
                self.cloud(node_cloud::Ask::Leave(keys));
                let part = |t: &Task| t.slot.as_ref().is_some_and(|s| s.swarm == id);
                self.approved.retain(|t| !part(t));
                for run in self.running.iter().filter(|r| part(&r.task)) {
                    let _ = run.stop.send(true);
                }
            }
            Command::SwarmForget { id } => self.swarms.forget(&id),
            command => {
                if let Some(ask) = command.cloud() {
                    self.cloud(ask);
                }
            }
        }
        Ok(())
    }
    fn hosts(&self, agent: &str) -> bool {
        let agents = self.around["agents"].as_array();
        agents.is_some_and(|all| all.iter().any(|a| a["agentRef"] == agent))
    }
    /// Do what a coordinated run asks for next.
    fn act(&mut self, acts: Vec<Act>) {
        for act in acts {
            match act {
                Act::Local {
                    slot,
                    agent,
                    prompt,
                    folder,
                } => self.approved.push_back(Task {
                    task_ref: format!("here-{}", uuid::Uuid::new_v4()),
                    agent,
                    body: prompt,
                    state: "approved".into(),
                    confirm: false,
                    here: true,
                    session: None,
                    folder: Some(folder),
                    slot: Some(slot),
                }),
                Act::Hosted {
                    key,
                    to,
                    body,
                    task_ref,
                } => self.cloud(node_cloud::Ask::Step {
                    key,
                    to,
                    body,
                    task_ref,
                }),
            }
        }
    }
    fn cloud(&self, ask: node_cloud::Ask) {
        // It lives as long as this process.
        let _ = self.cloud.send(ask);
    }
    fn closed(&mut self, id: String, done: Result<(), Refusal>, outcome: Option<Outcome>) {
        self.closing.remove(&id);
        let Some(at) = self.running.iter().position(|r| r.task.task_ref == id) else {
            return;
        };
        let task = self.running.remove(at).task;
        if let Some(slot) = &task.slot {
            let (state, reply) = match &outcome {
                Some(o) if o.detail.is_empty() => (o.state, o.reply.as_str()),
                Some(o) => (o.state, o.detail.as_str()),
                None => ("interrupted", ""),
            };
            self.swarms
                .held(slot, outcome.as_ref().and_then(|o| o.session.clone()));
            let acts = self.swarms.done(slot, state, reply);
            return self.act(acts);
        }
        let Some(outcome) = outcome else {
            return show(&task, "cancelled", "");
        };
        // What the person types here does not change where the next Hive task goes on.
        let key = self.session_key(&task.agent);
        match &outcome.session {
            _ if task.here => {}
            Some(session) => {
                self.state.sessions.insert(key, session.clone());
            }
            // The CLI could not even open the old conversation. Start a new one next time.
            None if outcome.state == "failed" => {
                self.state.sessions.remove(&key);
            }
            None => {}
        }
        if !node_agents::companion() {
            let _ = self.store.save(&self.state);
        }
        // A refused report means that the owner cancelled the task in Hive.
        let state = if done.is_err() {
            "cancelled"
        } else {
            outcome.state
        };
        let shown = if outcome.detail.is_empty() {
            &outcome.reply
        } else {
            &outcome.detail
        };
        show_session(
            &task,
            state,
            shown,
            outcome.session.as_deref().or(task.session.as_deref()),
        );
    }
}

fn check_folder(folder: &Path) -> Result<PathBuf> {
    let folder = folder.canonicalize().context("work folder unavailable")?;
    let home = std::env::var_os("HOME").and_then(|h| PathBuf::from(h).canonicalize().ok());
    ensure!(
        folder.is_dir() && folder.parent().is_some() && Some(&folder) != home.as_ref(),
        "choose a folder for tasks that is not the disk or your whole home folder"
    );
    Ok(folder)
}

/// Read the commands of the app from stdin.
fn listen(input: mpsc::UnboundedSender<Event>) {
    // A plain thread: Tokio would wait at exit for a read that may never return.
    std::thread::spawn(move || {
        for line in std::io::stdin().lines().map_while(Result::ok) {
            match serde_json::from_str(&line) {
                Ok(command) => {
                    let _ = input.send(Event::Command(command));
                }
                Err(_) => emit(json!({"event":"error","message":"unknown command"})),
            }
        }
        let _ = input.send(Event::InputClosed);
    });
}

/// Only the person's own account: talk to hosted agents. This makes no node key, looks for
/// no CLI and sends nothing to the node service, so the computer never shows up in Hive.
async fn account(store: Store, mut state: State) -> Result<()> {
    let (events, mut inbox) = mpsc::unbounded_channel();
    listen(events.clone());
    let cloud = node_cloud::start(state.cloud_client.clone(), events, true);
    status("hosted");
    let mut terminate = tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate())?;
    loop {
        let event = tokio::select! {
            event = inbox.recv() => event.context("event channel closed")?,
            _ = terminate.recv() => break,
        };
        match event {
            Event::InputClosed => break,
            Event::Client(id) => {
                state.cloud_client = Some(id);
                store.save(&state)?;
            }
            Event::Command(command) => {
                if let Some(ask) = command.cloud() {
                    let _ = cloud.send(ask);
                }
            }
            _ => {}
        }
    }
    status("stopped");
    Ok(())
}

async fn run(store: Store, state: State, mut options: Options) -> Result<()> {
    options.folder = check_folder(&options.folder)?;
    let agents = node_agents::discover().await;
    show_agents(&agents);
    let (events, mut inbox) = mpsc::unbounded_channel();
    listen(events.clone());
    let cloud = node_cloud::start(state.cloud_client.clone(), events.clone(), false);
    let swarms = Swarms::open(&store.dir);
    swarms.show_all();
    let mut node = Node {
        api: Arc::new(Api::new(&state)?),
        store,
        state,
        options,
        agents,
        inventory_ack: false,
        usage: Default::default(),
        accepts_usage: false,
        events,
        waiting: BTreeMap::new(),
        approved: VecDeque::new(),
        running: vec![],
        closing: BTreeMap::new(),
        cloud,
        swarms,
        around: Value::Null,
    };
    let mut terminate = tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate())?;
    let mut shown = "connecting";
    status(shown);
    node.sync(false, Duration::ZERO);
    let mut pause = 2;
    let mut checked = Instant::now();
    let mut looked = None::<Instant>;
    let mut measured = None::<Instant>;
    loop {
        let event = tokio::select! {
            event = inbox.recv() => event.context("event channel closed")?,
            _ = terminate.recv() => break,
            _ = tokio::signal::ctrl_c() => break,
        };
        match event {
            Event::InputClosed if node.options.attached => break,
            Event::InputClosed => {}
            Event::Command(Command::Look) if node.running.is_empty() => {
                node.agents = node_agents::discover().await;
                show_agents(&node.agents);
            }
            Event::Command(command) => node.command(command)?,
            Event::Progress(id, progress) => {
                let run = node.running.iter().find(|r| r.task.task_ref == id);
                if let Some(slot) = run.and_then(|r| r.task.slot.clone()) {
                    let steps = progress.steps.len();
                    node.swarms.progress(&slot, steps, &progress.reply);
                    node.swarms.held(&slot, progress.session);
                    continue;
                }
                emit(
                    json!({"event":"progress","taskRef":id,"steps":progress.steps.len(),"reply":progress.reply}),
                );
            }
            Event::Around(hive) => {
                if hive.is_object() && hive != node.around {
                    emit(json!({"event":"hive","hive":hive}));
                    node.around = hive;
                }
            }
            Event::Usage(usage) => node.usage = usage,
            Event::Closed(id, done, outcome) => node.closed(id, done, outcome),
            Event::Client(id) => {
                node.state.cloud_client = Some(id);
                node.store.save(&node.state)?;
            }
            Event::Hosted {
                key,
                state,
                reply,
                task,
            } => {
                let acts = node.swarms.hosted(&key, &state, &reply, task);
                node.act(acts);
            }
            Event::Synced(Ok(work)) => {
                node.inventory_ack = work["reportedAgents"].is_array();
                node.accepts_usage = work["acceptsUsage"] == true;
                if node.inventory_ack && node_agents::companion() {
                    emit(json!({"event":"inventory","reported":work["reportedAgents"]}));
                }
                pause = 2;
                if shown != "online" {
                    shown = "online";
                    status(shown);
                }
                for id in work["cancel"].as_array().into_iter().flatten() {
                    node.drop_cancelled(id.as_str().unwrap_or_default());
                }
                let tasks: Vec<Task> =
                    serde_json::from_value(work["tasks"].clone()).unwrap_or_default();
                for task in tasks {
                    node.receive(task);
                }
                // CLIs come, go and update while the app stays open.
                if checked.elapsed()
                    > Duration::from_secs(if node_agents::companion() { 120 } else { 600 })
                    && node.running.is_empty()
                {
                    checked = Instant::now();
                    node.agents = node_agents::discover().await;
                    show_agents(&node.agents);
                }
                if looked.is_none_or(|t| t.elapsed() > Duration::from_secs(30)) {
                    looked = Some(Instant::now());
                    node.look_around();
                }
                if node.accepts_usage && measured.is_none_or(|t| t.elapsed() > node_usage::EVERY) {
                    measured = Some(Instant::now());
                    let (agents, events) = (node.agents.clone(), node.events.clone());
                    tokio::spawn(async move {
                        let _ = events.send(Event::Usage(node_usage::read(agents).await));
                    });
                }
                node.sync(true, Duration::ZERO);
            }
            Event::Synced(Err(Refusal::Gone)) => {
                halt(&node.running, &mut inbox).await;
                if !node_agents::companion() {
                    node.api.leave().await;
                    node.store.forget()?;
                }
                status("removed");
                return Ok(());
            }
            Event::Synced(Err(refused)) => {
                let now = if refused == Refusal::Suspended {
                    "suspended"
                } else {
                    "offline"
                };
                if shown != now {
                    shown = now;
                    status(shown);
                }
                node.sync(false, Duration::from_secs(pause));
                pause = (pause * 2).min(60);
            }
        }
        node.start_next();
    }
    // Stop the CLI before leaving and try to say so. If that report is lost, the next
    // start reports the task as interrupted.
    halt(&node.running, &mut inbox).await;
    status("stopped");
    Ok(())
}

/// Stop every CLI and wait for its last word.
async fn halt(running: &[Running], inbox: &mut mpsc::UnboundedReceiver<Event>) {
    for run in running {
        let _ = run.stop.send(true);
    }
    let _ = tokio::time::timeout(Duration::from_secs(8), async {
        let mut left = running.len();
        while left > 0 {
            match inbox.recv().await {
                None => return,
                Some(Event::Closed(..)) => left -= 1,
                Some(_) => {}
            }
        }
    })
    .await;
}

fn home_dir() -> Result<PathBuf> {
    let home = user_home()?;
    Ok(if cfg!(target_os = "macos") {
        home.join("Library/Application Support/8i")
    } else {
        home.join(".local/share/8i")
    })
}

/// `eighti node run|account|leave|status`. `run` pairs first when the computer has no enrolment.
pub async fn cli(args: Vec<String>) -> Result<()> {
    const USAGE: &str = "usage: eighti node run --folder DIR [--name NAME] [--auto] [--attached] | eighti node account | eighti node leave | eighti node status";
    let mut args = args.into_iter();
    let action = args.next().context(USAGE)?;
    let (mut folder, mut name, mut home) = (None, None, None);
    let (mut auto, mut attached) = (false, false);
    while let Some(flag) = args.next() {
        let mut value = || args.next().context("option value absent");
        match flag.as_str() {
            "--folder" => folder = Some(PathBuf::from(value()?)),
            "--name" => name = Some(value()?),
            "--state" => home = Some(PathBuf::from(value()?)),
            "--auto" => auto = true,
            "--attached" => attached = true,
            _ => bail!(USAGE),
        }
    }
    let store = Store::open(home.map_or_else(home_dir, Ok)?)?;
    let mut state = store.load()?;
    match action.as_str() {
        "status" => {
            emit(json!({"event":"enrolment","paired":state.paired,"name":state.name}));
            Ok(())
        }
        "leave" => {
            if state.paired {
                Api::new(&state)?.leave().await;
            }
            store.forget()?;
            status("removed");
            Ok(())
        }
        "account" => account(store, state).await,
        "run" => {
            let folder = check_folder(&folder.context(USAGE)?)?;
            if !state.paired {
                let name = name.unwrap_or_else(|| "My computer".into());
                let waiting = pair(&store, &name);
                state = if attached {
                    tokio::select! {
                        paired = waiting => paired?,
                        _ = closed_input() => return Ok(()),
                    }
                } else {
                    waiting.await?
                };
            }
            run(
                store,
                state,
                Options {
                    folder,
                    auto,
                    attached,
                },
            )
            .await
        }
        _ => bail!(USAGE),
    }
}

/// Resolve when the parent closes our stdin, without consuming any command.
async fn closed_input() {
    loop {
        let mut fd = libc::pollfd {
            fd: 0,
            events: libc::POLLIN,
            revents: 0,
        };
        let ready = unsafe { libc::poll(&mut fd, 1, 0) };
        if ready > 0 && fd.revents & (libc::POLLHUP | libc::POLLERR | libc::POLLNVAL) != 0 {
            return;
        }
        sleep(Duration::from_millis(500)).await;
    }
}

//! The person's own 8i account, for talking to the agents that run in the cloud.
//!
//! The node key can only take tasks. Sending one is the person's act, so it uses their
//! own sign-in, in their own browser, and the same service as the 8i plugin for Claude.
//! A CLI that runs a task on this computer must not find the tokens, so they never reach
//! a file. The Mac app keeps them in the Keychain between starts, if it says that it can.
use crate::node::{emit, Event};
use anyhow::{bail, ensure, Context, Result};
use rmcp::{
    model::CallToolRequestParams,
    service::RunningService,
    transport::{
        auth::{
            AuthClient, AuthError, AuthorizationManager, AuthorizationRequest,
            AuthorizationSession, CredentialStore, InMemoryCredentialStore, StoredCredentials,
        },
        streamable_http_client::StreamableHttpClientTransportConfig,
        StreamableHttpClientTransport,
    },
    RoleClient, ServiceExt,
};
use serde::Deserialize;
use serde_json::{json, Value};
use std::{
    collections::{BTreeMap, VecDeque},
    time::Duration,
};
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    net::TcpListener,
    sync::mpsc,
    task::JoinHandle,
    time::{sleep_until, timeout, Instant},
};

const SERVICE: &str = "https://eighti.service.re8ch.com/plugin/mcp";
/// The sign-in service keeps the return address with the client, so the port is fixed.
const PORT: u16 = 18456;
/// Ends the sign-in window of the App Store build. It says only that the browser is done.
const DONE: &str = "fyi.8i.mac://signed-in";
const SCOPES: [&str; 3] = ["openid", "profile", "email"];
/// Lets the sign-in outlive its first hour, where the service offers that.
const LASTING: &str = "offline_access";
const SIGN_IN_TIME: Duration = Duration::from_secs(600);
const CALL_TIME: Duration = Duration::from_secs(30);
/// An agent looks into its inbox every few minutes, so this is quick enough.
const EVERY: Duration = Duration::from_secs(10);
const SHOWN: usize = 30;
/// How often the hosted agents are listed for a computer without a node key.
const LIST: Duration = Duration::from_secs(30);

type Http = AuthClient<reqwest13::Client>;

pub enum Ask {
    SignIn,
    /// The person closed the sign-in window, or it did not open for this reason.
    Cancel(String),
    SignOut,
    /// The agent whose conversation is on screen. An empty name closes it.
    Open(String),
    Send {
        to: String,
        body: String,
    },
    /// Send again what could not be sent, or forget it.
    Retry(String),
    Drop(String),
    SignedIn(Result<Http>),
    /// The service no longer accepts the kept sign-in.
    Ended,
    /// The app can keep a sign-in. The text is the one it kept, or empty.
    Restore(String),
    /// Send a step of a coordinated run and follow it to its end.
    Step {
        key: String,
        to: String,
        body: String,
        task_ref: Option<String>,
    },
    /// Stop following these steps.
    Leave(Vec<String>),
}

struct Followed {
    key: String,
    to: String,
    task: String,
}

/// Holds the tokens and tells the app about each new version of them.
#[derive(Clone)]
struct Kept {
    now: InMemoryCredentialStore,
    tell: bool,
}
impl Kept {
    fn new(tell: bool) -> Self {
        Self {
            now: InMemoryCredentialStore::new(),
            tell,
        }
    }
}
#[async_trait::async_trait]
impl CredentialStore for Kept {
    async fn load(&self) -> Result<Option<StoredCredentials>, AuthError> {
        self.now.load().await
    }
    async fn save(&self, credentials: StoredCredentials) -> Result<(), AuthError> {
        if self.tell && credentials.token_response.is_some() {
            if let Ok(secret) = serde_json::to_string(&credentials) {
                keep(&secret);
            }
        }
        self.now.save(credentials).await
    }
    async fn clear(&self) -> Result<(), AuthError> {
        self.now.clear().await
    }
}
fn keep(secret: &str) {
    emit(json!({"event":"cloudKeep","secret":secret}));
}

#[derive(Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
struct Message {
    task_ref: String,
    state: String,
    message: String,
    #[serde(default)]
    reply: String,
    created_at: String,
    updated_at: Option<String>,
}
impl Message {
    /// The list shortens long text and marks the cut.
    fn cut(&self) -> bool {
        [&self.message, &self.reply]
            .iter()
            .any(|t| t.ends_with('…') && t.chars().count() == 301)
    }
    fn version(&self) -> String {
        format!(
            "{}|{}|{}",
            self.task_ref,
            self.state,
            self.updated_at.as_deref().unwrap_or_default()
        )
    }
}

struct Outgoing {
    key: String,
    to: String,
    body: String,
    state: &'static str,
}

struct Cloud {
    asks: mpsc::UnboundedSender<Ask>,
    events: mpsc::UnboundedSender<Event>,
    client: Option<String>,
    signing: Option<JoinHandle<()>>,
    http: Option<Http>,
    service: Option<RunningService<RoleClient, ()>>,
    /// Workspace of each agent, because an account can have more than one.
    places: BTreeMap<String, String>,
    open: String,
    listed: Vec<Message>,
    /// Whole texts, by task, state and time of the last change.
    whole: BTreeMap<String, Message>,
    missing: VecDeque<Message>,
    outgoing: Vec<Outgoing>,
    followed: Vec<Followed>,
    /// The app keeps sign-ins, so it hears about new ones.
    keeps: bool,
    /// Show the agents of the account too. A paired computer gets them with its node key.
    lists: bool,
    list_at: Instant,
    /// The last list could not be read, and the app knows.
    unread: bool,
    next: Instant,
    shown: Value,
}

/// Start the part that speaks for the person. It ends with the process.
pub(crate) fn start(
    client: Option<String>,
    events: mpsc::UnboundedSender<Event>,
    lists: bool,
) -> mpsc::UnboundedSender<Ask> {
    let (asks, inbox) = mpsc::unbounded_channel();
    let cloud = Cloud {
        asks: asks.clone(),
        events,
        client,
        signing: None,
        http: None,
        service: None,
        places: BTreeMap::new(),
        open: String::new(),
        listed: vec![],
        whole: BTreeMap::new(),
        missing: VecDeque::new(),
        outgoing: vec![],
        followed: vec![],
        keeps: false,
        lists,
        list_at: Instant::now(),
        unread: false,
        next: Instant::now(),
        shown: Value::Null,
    };
    tokio::spawn(cloud.run(inbox));
    asks
}

fn say(state: &str, message: &str) {
    emit(json!({"event":"cloud","state":state,"message":message}));
}

impl Cloud {
    async fn run(mut self, mut inbox: mpsc::UnboundedReceiver<Ask>) {
        say("signedOut", "");
        loop {
            let busy = self.http.is_some()
                && (self.lists || !(self.open.is_empty() && self.followed.is_empty()));
            let ask = tokio::select! {
                biased;
                ask = inbox.recv() => match ask { Some(ask) => Some(ask), None => return },
                _ = sleep_until(self.next), if busy => None,
            };
            match ask {
                Some(ask) => self.handle(ask).await,
                None => self.look().await,
            }
        }
    }

    async fn handle(&mut self, ask: Ask) {
        match ask {
            Ask::SignIn => {
                if let Some(old) = self.signing.take() {
                    old.abort();
                    // The port is free only when the old task is gone.
                    let _ = old.await;
                }
                say("waiting", "");
                let done = self.lists.then_some(DONE);
                let (asks, events, client, kept) = (
                    self.asks.clone(),
                    self.events.clone(),
                    self.client.clone(),
                    Kept::new(self.keeps),
                );
                self.signing = Some(tokio::spawn(async move {
                    let done = timeout(SIGN_IN_TIME, sign_in(client, events, kept, done)).await;
                    let done = done.unwrap_or_else(|_| Err(anyhow::anyhow!("登录超时，请重试。")));
                    let _ = asks.send(Ask::SignedIn(done));
                }));
            }
            Ask::SignedIn(Ok(http)) => {
                self.signing = None;
                self.http = Some(http);
                self.service = None;
                self.places.clear();
                self.next = Instant::now();
                self.list_at = Instant::now();
                self.unread = false;
                say("signedIn", "");
            }
            Ask::SignedIn(Err(e)) => {
                self.signing = None;
                // The service may have forgotten this client. The next try registers again.
                self.client = None;
                let state = if self.http.is_some() {
                    "signedIn"
                } else {
                    "signedOut"
                };
                say(state, &e.to_string());
            }
            Ask::Cancel(why) => {
                if let Some(old) = self.signing.take() {
                    old.abort();
                    let _ = old.await;
                    let signed_in = self.http.is_some();
                    say(if signed_in { "signedIn" } else { "signedOut" }, &why);
                }
            }
            Ask::SignOut => self.sign_out(""),
            Ask::Ended => self.sign_out("登录已过期，请重新登录。"),
            Ask::Restore(secret) => {
                self.keeps = true;
                if secret.is_empty() || self.http.is_some() || self.signing.is_some() {
                    return;
                }
                let Ok(stored) = serde_json::from_str(&secret) else {
                    return self.sign_out("");
                };
                say("restoring", "");
                let (asks, kept) = (self.asks.clone(), Kept::new(true));
                self.signing = Some(tokio::spawn(async move {
                    let done = restore(stored, kept).await;
                    let _ = asks.send(match done {
                        Some(http) => Ask::SignedIn(Ok(http)),
                        None => Ask::Ended,
                    });
                }));
            }
            Ask::Step {
                key,
                to,
                body,
                task_ref,
            } => self.step(key, to, body, task_ref).await,
            Ask::Leave(keys) => self.followed.retain(|f| !keys.contains(&f.key)),
            Ask::Open(to) => {
                if to != self.open {
                    self.open = to;
                    self.listed.clear();
                    self.missing.clear();
                    self.shown = Value::Null;
                }
                self.next = Instant::now();
            }
            Ask::Send { to, body } => {
                self.outgoing.push(Outgoing {
                    key: format!("mac-{}", uuid::Uuid::new_v4()),
                    to,
                    body,
                    state: "sending",
                });
                self.deliver(self.outgoing.len() - 1).await;
            }
            Ask::Retry(key) => {
                if let Some(i) = self.outgoing.iter().position(|o| o.key == key) {
                    self.deliver(i).await;
                }
            }
            Ask::Drop(key) => {
                self.outgoing.retain(|o| o.key != key);
                self.show("");
            }
        }
    }

    fn sign_out(&mut self, why: &str) {
        if let Some(old) = self.signing.take() {
            old.abort();
        }
        self.http = None;
        self.service = None;
        self.places.clear();
        self.listed.clear();
        self.whole.clear();
        self.missing.clear();
        self.shown = Value::Null;
        if self.keeps {
            keep("");
        }
        say("signedOut", why);
    }

    fn news(&self, key: &str, state: &str, reply: &str, task: Option<String>) {
        let _ = self.events.send(Event::Hosted {
            key: key.into(),
            state: state.into(),
            reply: reply.into(),
            task,
        });
    }
    async fn step(&mut self, key: String, to: String, body: String, task: Option<String>) {
        let task = match task {
            Some(task) => Ok(task),
            None => self.send(&key, &to, &body).await,
        };
        match task {
            Ok(task) => {
                self.news(&key, "queued", "", Some(task.clone()));
                self.followed.push(Followed { key, to, task });
                self.next = Instant::now();
            }
            Err(e) => self.news(&key, "failed", &e.to_string(), None),
        }
    }
    /// Look at every followed step. One that cannot be read now is read next time.
    async fn follow(&mut self) {
        let all: Vec<_> = self
            .followed
            .iter()
            .map(|f| (f.key.clone(), f.to.clone(), f.task.clone()))
            .collect();
        for (key, to, task) in all {
            let read = async {
                let place = self.place(&to).await?;
                let input = json!({"workspace":place,"taskRef":task});
                let found = self.call("get_task", input).await?;
                Ok::<Message, anyhow::Error>(serde_json::from_value(found)?)
            };
            let Ok(found) = read.await else {
                // Without a sign-in the others cannot be read either.
                if self.http.is_none() {
                    return;
                }
                continue;
            };
            self.news(&key, &found.state, &found.reply, Some(task));
            let over = [
                "completed",
                "failed",
                "declined",
                "interrupted",
                "cancelled",
                "expired",
            ];
            if over.contains(&found.state.as_str()) {
                self.followed.retain(|f| f.key != key);
            }
        }
    }
    async fn send(&mut self, key: &str, to: &str, body: &str) -> Result<String> {
        let place = self.place(to).await?;
        let input = json!({"workspace":place,"centurion":to,"message":body,"requestKey":key});
        let receipt = self.call("send_task", input).await?;
        Ok(receipt["taskRef"].as_str().unwrap_or(key).into())
    }

    /// The same key goes with every try, so the service never takes one message twice.
    async fn deliver(&mut self, i: usize) {
        self.outgoing[i].state = "sending";
        self.show("");
        let Outgoing { key, to, body, .. } = &self.outgoing[i];
        let (key, to, body) = (key.clone(), to.clone(), body.clone());
        match self.send(&key, &to, &body).await {
            Ok(task_ref) => {
                let gone = self.outgoing.remove(i);
                if gone.to == self.open {
                    self.listed.insert(
                        0,
                        Message {
                            task_ref,
                            state: "queued".into(),
                            message: gone.body,
                            reply: String::new(),
                            created_at: String::new(),
                            updated_at: None,
                        },
                    );
                }
                self.show("");
                self.next = Instant::now();
            }
            Err(e) => {
                self.outgoing[i].state = "unsent";
                self.show(&e.to_string());
            }
        }
    }

    /// Read the open conversation, or one long text of it.
    async fn look(&mut self) {
        if let Some(short) = self.missing.pop_front() {
            let read = async {
                let place = self.place(&self.open.clone()).await?;
                let input = json!({"workspace":place,"taskRef":short.task_ref});
                let whole = self.call("get_task", input).await?;
                Ok::<Message, anyhow::Error>(serde_json::from_value(whole)?)
            };
            if let Ok(whole) = read.await {
                self.whole.insert(short.version(), whole);
                self.show("");
            }
            if self.missing.is_empty() {
                self.next = Instant::now() + EVERY;
            }
            return;
        }
        self.next = Instant::now() + EVERY;
        if self.lists && self.list_at <= Instant::now() {
            self.list_at = Instant::now() + LIST;
            self.list().await;
        }
        self.follow().await;
        if self.open.is_empty() || self.http.is_none() {
            return;
        }
        let to = self.open.clone();
        let read = async {
            let place = self.place(&to).await?;
            let input = json!({"workspace":place,"centurion":to,"limit":SHOWN});
            let mut list = self.call("list_tasks", input).await?;
            Ok::<Vec<Message>, anyhow::Error>(serde_json::from_value(list["tasks"].take())?)
        };
        match read.await {
            Ok(listed) => {
                self.missing = listed
                    .iter()
                    .filter(|m| m.cut() && !self.whole.contains_key(&m.version()))
                    .cloned()
                    .collect();
                if !self.missing.is_empty() {
                    self.next = Instant::now();
                }
                self.listed = listed;
                self.show("");
            }
            Err(e) => self.show(&e.to_string()),
        }
    }

    /// Tell the app which hosted agents this account can write to, in all its workspaces.
    async fn list(&mut self) {
        let read = async {
            let first = self.call("list_centurions", json!({})).await?;
            let mut lists = vec![first.clone()];
            for w in first["workspaces"].as_array().into_iter().flatten() {
                if w["ref"] != first["workspace"] {
                    let input = json!({"workspace":w["ref"]});
                    lists.push(self.call("list_centurions", input).await?);
                }
            }
            Ok::<_, anyhow::Error>(lists)
        };
        match read.await {
            Ok(lists) => {
                let mut agents: Vec<Value> = vec![];
                for list in &lists {
                    self.learn(list);
                    for a in list["centurions"].as_array().into_iter().flatten() {
                        // `place` sends to the first workspace that has the agent.
                        if !agents.iter().any(|b| b["centurion"] == a["centurion"]) {
                            agents.push(a.clone());
                        }
                    }
                }
                emit(json!({"event":"hosted","hosted":agents}));
                if std::mem::take(&mut self.unread) {
                    say("signedIn", "");
                }
            }
            // An ended sign-in has said so itself.
            Err(e) if self.http.is_some() => {
                self.unread = true;
                say("signedIn", &e.to_string());
            }
            Err(_) => {}
        }
    }

    /// The workspace that has this agent. Only an account in it can write to the agent.
    async fn place(&mut self, agent: &str) -> Result<String> {
        if let Some(place) = self.places.get(agent) {
            return Ok(place.clone());
        }
        let first = self.call("list_centurions", json!({})).await?;
        let more: Vec<String> = first["workspaces"]
            .as_array()
            .into_iter()
            .flatten()
            .filter(|w| w["ref"] != first["workspace"])
            .filter_map(|w| w["ref"].as_str().map(str::to_string))
            .collect();
        self.learn(&first);
        for place in more {
            if self.places.contains_key(agent) {
                break;
            }
            if let Ok(v) = self
                .call("list_centurions", json!({ "workspace": place }))
                .await
            {
                self.learn(&v);
            }
        }
        self.places
            .get(agent)
            .cloned()
            .context("登录的账号不能给这个 agent 发消息。请换成你在 Hive 中用的账号。")
    }
    fn learn(&mut self, list: &Value) {
        let Some(place) = list["workspace"].as_str() else {
            return;
        };
        for a in list["centurions"].as_array().into_iter().flatten() {
            if let Some(agent) = a["centurion"].as_str() {
                self.places
                    .entry(agent.into())
                    .or_insert_with(|| place.into());
            }
        }
    }

    async fn call(&mut self, tool: &'static str, input: Value) -> Result<Value> {
        let http = self.http.clone().context("请先登录。")?;
        // Ask first, so that an ended sign-in is not taken for a network problem.
        match timeout(CALL_TIME, http.get_access_token()).await {
            Ok(Ok(_)) => {}
            Ok(Err(e)) if ended(&e) => {
                self.sign_out("登录已过期，请重新登录。");
                bail!("登录已过期，请重新登录。");
            }
            _ => bail!("连不上 8i，请稍后重试。"),
        }
        let done = timeout(CALL_TIME, async {
            if self.service.as_ref().is_none_or(|s| s.is_closed()) {
                let to = StreamableHttpClientTransportConfig::with_uri(service()?);
                let transport = StreamableHttpClientTransport::with_client(http, to);
                self.service = Some(().serve(transport).await?);
            }
            let ask = CallToolRequestParams::new(tool)
                .with_arguments(input.as_object().cloned().unwrap_or_default());
            let peer = self.service.as_ref().context("no connection")?;
            Ok::<_, anyhow::Error>(peer.call_tool(ask).await?)
        })
        .await;
        let Ok(Ok(result)) = done else {
            self.service = None;
            bail!("连不上 8i，请稍后重试。");
        };
        let text = result
            .content
            .first()
            .and_then(|c| c.as_text())
            .map(|t| t.text.clone())
            .unwrap_or_default();
        ensure!(result.is_error != Some(true), "8i 没有接受：{text}");
        match result.structured_content {
            Some(v) => Ok(v),
            None => Ok(serde_json::from_str(&text)?),
        }
    }

    fn show(&mut self, message: &str) {
        if self.open.is_empty() {
            return;
        }
        // Oldest first, like a conversation. What is not sent yet comes last.
        let sent = self.listed.iter().rev().map(|m| {
            let m = self.whole.get(&m.version()).unwrap_or(m);
            json!({"id":m.task_ref,"state":m.state,"body":m.message,"reply":m.reply,
                "at":m.updated_at.as_ref().unwrap_or(&m.created_at)})
        });
        let unsent = self
            .outgoing
            .iter()
            .filter(|o| o.to == self.open)
            .map(|o| json!({"id":o.key,"state":o.state,"body":o.body,"reply":"","at":""}));
        let all: Vec<Value> = sent.chain(unsent).collect();
        let event = json!({"event":"cloudTasks","agent":self.open,"cloud":all,"message":message});
        if event != self.shown {
            emit(event.clone());
            self.shown = event;
        }
    }
}

fn service() -> Result<String> {
    crate::node::endpoint("EIGHTI_NODE_CLOUD", SERVICE)
}

/// Whether only a new sign-in can help.
fn ended(e: &AuthError) -> bool {
    matches!(
        e,
        AuthError::AuthorizationRequired | AuthError::TokenRefreshRejected(_)
    )
}

/// The sign-in for apps in RFC 8252: the browser shows the page, and the answer comes
/// back to a port that only this computer can reach.
async fn sign_in(
    client: Option<String>,
    events: mpsc::UnboundedSender<Event>,
    kept: Kept,
    done: Option<&str>,
) -> Result<Http> {
    ready();
    let port = match std::env::var("EIGHTI_NODE_CLOUD_PORT") {
        Ok(port) => port.parse()?,
        Err(_) => PORT,
    };
    let listener = TcpListener::bind(("127.0.0.1", port))
        .await
        .map_err(|e| anyhow::anyhow!(refused(port, &e)))?;
    let unreachable = |_| anyhow::anyhow!("连不上登录服务，请稍后重试。");
    let mut manager = AuthorizationManager::new(service()?.as_str())
        .await
        .map_err(unreachable)?;
    manager.set_credential_store(kept);
    let mut found = manager.resolve_metadata().await.map_err(unreachable)?;
    // Ask for what the page of the service names, and for a lasting sign-in if there is one.
    let offered = found.metadata.scopes_supported.unwrap_or_default();
    let lasting = offered.iter().any(|s| s == LASTING).then_some(LASTING);
    let scopes: Vec<String> = SCOPES
        .into_iter()
        .chain(lasting)
        .map(String::from)
        .collect();
    found.metadata.scopes_supported = Some(scopes.clone());
    manager.set_metadata(found.metadata);
    let back = format!("http://localhost:{port}/callback");
    let mut request = AuthorizationRequest::new(&back)
        .with_scopes(scopes)
        .with_client_name("8i for Mac");
    if let Some(client) = client {
        request = request.with_preregistered_client(client);
    }
    let session = AuthorizationSession::new(manager, request)
        .await
        .map_err(|(_, e)| unreachable(e))?;
    let page = reqwest::Url::parse(session.get_authorization_url())?;
    let expected = parameter(&page, "state").context("sign-in without a state")?;
    emit(json!({"event":"openUrl","url":page.as_str()}));
    let answer = wait_for_answer(&listener, &back, &expected, done).await?;
    ensure!(
        parameter(&answer, "error").is_none(),
        "没有完成授权，请重试。"
    );
    session
        .handle_callback_url(answer.as_str())
        .await
        .map_err(|_| anyhow::anyhow!("登录没有成功，请重试。"))?;
    let (id, _) = session.get_credentials().await?;
    let _ = events.send(Event::Client(id));
    Ok(AuthClient::new(plain()?, session.auth_manager))
}
/// Why the port for the sign-in did not open. A sandbox without the right refuses every port.
fn refused(port: u16, e: &std::io::Error) -> String {
    match e.kind() {
        std::io::ErrorKind::AddrInUse => format!("端口 {port} 被别的程序占用，无法登录。"),
        std::io::ErrorKind::PermissionDenied => {
            format!("macOS 不允许 8i 打开本机端口 {port}，无法登录。")
        }
        _ => format!("打不开本机端口 {port}，无法登录：{e}"),
    }
}
/// The process may already have a provider. Either way there is one afterwards.
/// `ring` is what the rest of this program already builds with.
fn ready() {
    #[allow(deprecated)]
    let _ = rustls::crypto::ring::default_provider().install_default();
}
fn plain() -> Result<reqwest13::Client> {
    Ok(reqwest13::Client::builder()
        .connect_timeout(Duration::from_secs(10))
        .user_agent(concat!("eighti-node/", env!("CARGO_PKG_VERSION")))
        .build()?)
}

/// Go on with a kept sign-in. A computer without a network keeps trying, because only the
/// service can say that a sign-in is over. None means that it is.
async fn restore(stored: StoredCredentials, kept: Kept) -> Option<Http> {
    ready();
    // Straight into memory: the app has this version already. Only once, because a renewal
    // replaces it.
    kept.now.save(stored).await.ok()?;
    let mut pause = 2;
    loop {
        let tried = async {
            let mut manager = AuthorizationManager::new(service()?.as_str()).await?;
            manager.set_credential_store(kept.clone());
            if !manager.initialize_from_store().await? {
                return Ok(None);
            }
            // Renew now, so that the app learns at the start whether the sign-in still counts.
            match manager.get_access_token().await {
                Ok(_) => Ok::<_, anyhow::Error>(Some(AuthClient::new(plain()?, manager))),
                Err(e) if ended(&e) => Ok(None),
                Err(e) => Err(e.into()),
            }
        };
        if let Ok(Ok(done)) = timeout(CALL_TIME, tried).await {
            return done;
        }
        tokio::time::sleep(Duration::from_secs(pause)).await;
        pause = (pause * 2).min(60);
    }
}

fn parameter(url: &reqwest::Url, name: &str) -> Option<String> {
    url.query_pairs()
        .find(|(k, _)| k == name)
        .map(|(_, v)| v.into_owned())
}

/// Wait for the browser. Anything without the right state is not the answer, so another
/// program or page cannot end the sign-in.
async fn wait_for_answer(
    listener: &TcpListener,
    back: &str,
    expected: &str,
    done: Option<&str>,
) -> Result<reqwest::Url> {
    let base = reqwest::Url::parse(back)?;
    loop {
        let (mut socket, _) = listener.accept().await?;
        let mut head = vec![0; 8192];
        let mut used = 0;
        // Browsers also open connections that they never use.
        while used < head.len() && !head[..used].contains(&b'\n') {
            match timeout(Duration::from_secs(2), socket.read(&mut head[used..])).await {
                Ok(Ok(n)) if n > 0 => used += n,
                _ => break,
            }
        }
        let line = String::from_utf8_lossy(&head[..used]);
        let answer = line
            .strip_prefix("GET ")
            .and_then(|l| l.split(' ').next())
            .and_then(|path| base.join(path).ok())
            .filter(|u| u.path() == base.path() && u.origin() == base.origin())
            .filter(|u| parameter(u, "state").as_deref() == Some(expected));
        let (code, text) = match &answer {
            None => ("404 Not Found", "Not found"),
            Some(u) if parameter(u, "error").is_some() => ("200 OK", "没有完成授权。请回到 8i。"),
            Some(_) => ("200 OK", "可以关闭这个页面，回到 8i 了。"),
        };
        let (code, onward) = match done.filter(|_| answer.is_some()) {
            Some(done) => ("302 Found", format!("Location: {done}\r\n")),
            None => (code, String::new()),
        };
        let page = format!("<!doctype html><meta charset=utf-8><meta name=color-scheme content=\"light dark\"><title>8i</title><p style=\"font:17px system-ui;text-align:center;margin-top:30vh\">{text}</p>");
        let reply = format!("HTTP/1.1 {code}\r\n{onward}Content-Type: text/html; charset=utf-8\r\nContent-Length: {}\r\nCache-Control: no-store\r\nReferrer-Policy: no-referrer\r\nConnection: close\r\n\r\n{page}", page.len());
        let _ = timeout(Duration::from_secs(2), socket.write_all(reply.as_bytes())).await;
        let _ = socket.shutdown().await;
        if let Some(answer) = answer {
            return Ok(answer);
        }
    }
}

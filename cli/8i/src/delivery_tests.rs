use super::*;
use std::sync::Arc;
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    sync::Mutex,
};
use tokio_rustls::{
    rustls::{
        self,
        pki_types::{PrivateKeyDer, PrivatePkcs8KeyDer},
    },
    TlsAcceptor,
};
struct State {
    token: String,
    source: String,
    blob: String,
    repo: String,
    attempt: u64,
    done: bool,
    slow: bool,
    conclusion: String,
    lost: bool,
    posts: Vec<Value>,
    receipt: Option<PathBuf>,
}
struct Fixture {
    client: Delivery,
    state: Arc<Mutex<State>>,
    folder: tempfile::TempDir,
    task: tokio::task::JoinHandle<()>,
}
impl Drop for Fixture {
    fn drop(&mut self) {
        self.task.abort();
    }
}
async fn fixture() -> Fixture {
    let _ = rustls::crypto::aws_lc_rs::default_provider().install_default();
    let certificate =
        rcgen::generate_simple_self_signed(vec!["localhost".into(), "127.0.0.1".into()]).unwrap();
    let key = PrivateKeyDer::Pkcs8(PrivatePkcs8KeyDer::from(
        certificate.key_pair.serialize_der(),
    ));
    let config = rustls::ServerConfig::builder()
        .with_no_client_auth()
        .with_single_cert(vec![certificate.cert.der().clone()], key)
        .unwrap();
    let accept = TlsAcceptor::from(Arc::new(config));
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let origin = format!(
        "https://127.0.0.1:{}",
        listener.local_addr().unwrap().port()
    );
    let state = Arc::new(Mutex::new(State {
        token: "fixture-one".into(),
        source: "a".repeat(40),
        blob: "b".repeat(40),
        repo: REPO.into(),
        attempt: 1,
        done: false,
        slow: false,
        conclusion: "success".into(),
        lost: false,
        posts: vec![],
        receipt: None,
    }));
    let shared = state.clone();
    let task = tokio::spawn(async move {
        loop {
            let (socket, _) = listener.accept().await.unwrap();
            let accept = accept.clone();
            let shared = shared.clone();
            tokio::spawn(async move {
                let mut socket = accept.accept(socket).await.unwrap();
                let mut bytes = vec![];
                let mut b = [0; 4096];
                let (header, size) = loop {
                    let n = socket.read(&mut b).await.unwrap();
                    if n == 0 {
                        return;
                    }
                    bytes.extend_from_slice(&b[..n]);
                    if let Some(end) = bytes.windows(4).position(|w| w == b"\r\n\r\n") {
                        let h = String::from_utf8(bytes[..end].to_vec()).unwrap();
                        let len = h
                            .lines()
                            .find_map(|l| {
                                l.to_lowercase()
                                    .strip_prefix("content-length:")
                                    .map(|n| n.trim().parse::<usize>().unwrap())
                            })
                            .unwrap_or(0);
                        if bytes.len() >= end + 4 + len {
                            break (h, end + 4 + len);
                        }
                    }
                };
                let first: Vec<_> = header.lines().next().unwrap().split_whitespace().collect();
                let (method, path) = (first[0], first[1]);
                let mut s = shared.lock().await;
                let auth = header
                    .lines()
                    .any(|l| l.eq_ignore_ascii_case(&format!("authorization: Bearer {}", s.token)));
                let mut code = 200;
                let value = if !auth {
                    code = 401;
                    json!({"message":"private-error-must-not-leak"})
                } else if path.ends_with("/git/ref/heads/main") {
                    json!({"object":{"sha":s.source}})
                } else if path.contains("/contents/") {
                    json!({"type":"file","path":CONTRACT,"sha":s.blob})
                } else if method == "POST" && path.ends_with("/dispatches") {
                    let start = bytes.windows(4).position(|w| w == b"\r\n\r\n").unwrap() + 4;
                    let body: Value = serde_json::from_slice(&bytes[start..size]).unwrap();
                    s.posts.push(body);
                    if let Some(p) = &s.receipt {
                        let r: Value = serde_json::from_slice(&std::fs::read(p).unwrap()).unwrap();
                        assert_eq!(r["state"], "DispatchUnknown");
                        assert!(r["runId"].is_null());
                    }
                    if s.lost {
                        return;
                    }
                    json!({"workflow_run_id":42,"run_url":format!("{API}/repos/{REPO}/actions/runs/42"),"html_url":format!("https://github.com/{REPO}/actions/runs/42")})
                } else if path.ends_with("/actions/runs/42") {
                    if s.slow {
                        tokio::time::sleep(Duration::from_secs(1)).await;
                    }
                    json!({"id":42,"repository":{"full_name":s.repo},"head_repository":{"full_name":s.repo},"path":format!(".github/workflows/{WORKFLOW}"),"head_branch":"main","head_sha":s.source,"event":"workflow_dispatch","run_attempt":s.attempt,"status":if s.done{"completed"}else{"in_progress"},"conclusion":if s.done{json!(s.conclusion)}else{Value::Null}})
                } else {
                    code = 404;
                    json!({})
                };
                drop(s);
                let data = serde_json::to_vec(&value).unwrap();
                let head=format!("HTTP/1.1 {code} Status\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",data.len());
                let _ = socket.write_all(head.as_bytes()).await;
                let _ = socket.write_all(&data).await;
                let _ = socket.shutdown().await;
            });
        }
    });
    let folder = tempfile::tempdir().unwrap();
    let token = folder.path().join("token");
    std::fs::write(&token, "fixture-one").unwrap();
    use std::os::unix::fs::PermissionsExt;
    std::fs::set_permissions(&token, std::fs::Permissions::from_mode(0o600)).unwrap();
    let client = Delivery::at(
        &origin,
        token,
        Some(reqwest::Certificate::from_pem(certificate.cert.pem().as_bytes()).unwrap()),
    )
    .unwrap();
    Fixture {
        client,
        state,
        folder,
        task,
    }
}
#[tokio::test]
async fn real_tls_dispatch_exact_status_and_terminal_receipt() {
    let f = fixture().await;
    let p = f.client.plan("preflight", None, None).await.unwrap();
    assert!(f.state.lock().await.posts.is_empty());
    let path = f.folder.path().join("receipt.json");
    f.state.lock().await.receipt = Some(path.clone());
    let receipt = f
        .client
        .dispatch(p.clone(), &p.digest().unwrap(), false, &path)
        .await
        .unwrap();
    assert_eq!(read_receipt(&path).unwrap().run_id, Some(42));
    let request = f.state.lock().await.posts[0].clone();
    assert_eq!(request["ref"], "main");
    assert_eq!(request["return_run_details"], true);
    assert_eq!(request["inputs"]["contract"], CONTRACT);
    assert_eq!(request["inputs"]["expected_source_commit"], "a".repeat(40));
    assert_eq!(request["inputs"]["dry_run"], "true");
    assert_eq!(request["inputs"]["execute"], "false");
    assert_eq!(request["inputs"]["force_takeover"], "false");
    assert_eq!(f.client.status(&receipt).await.unwrap()["state"], "Running");
    // Fresh credential read must honor rotation without rebuilding the client.
    std::fs::write(&f.client.credential, "fixture-two").unwrap();
    {
        let mut s = f.state.lock().await;
        s.token = "fixture-two".into();
        s.done = true;
    }
    let result = f
        .client
        .wait(&receipt, Duration::from_secs(1))
        .await
        .unwrap();
    assert_eq!(result["state"], "WorkflowSucceeded");
    assert_eq!(result["applicationVerified"], false);
    assert_eq!(result["businessVerified"], false);
    assert!(f
        .client
        .dispatch(p.clone(), &p.digest().unwrap(), false, &path)
        .await
        .is_err());
    assert_eq!(f.state.lock().await.posts.len(), 1);
}
#[tokio::test]
async fn real_tls_lost_dispatch_is_durable_unknown_and_never_reissued() {
    let f = fixture().await;
    f.state.lock().await.lost = true;
    let p = f.client.plan("preflight", None, None).await.unwrap();
    let path = f.folder.path().join("unknown.json");
    f.state.lock().await.receipt = Some(path.clone());
    assert!(f
        .client
        .dispatch(p.clone(), &p.digest().unwrap(), false, &path)
        .await
        .is_err());
    let r = read_receipt(&path).unwrap();
    assert_eq!(r.state, "DispatchUnknown");
    assert!(r.run_id.is_none());
    assert!(f.client.status(&r).await.is_err());
    assert!(f
        .client
        .dispatch(p.clone(), &p.digest().unwrap(), false, &path)
        .await
        .is_err());
    assert_eq!(f.state.lock().await.posts.len(), 1);
}
#[tokio::test]
async fn real_tls_apply_approval_source_and_attempt_fences() {
    let f = fixture().await;
    let digest = format!("sha256:{}", "c".repeat(64));
    let p = f
        .client
        .plan("apply", Some(digest.clone()), Some("d".repeat(40)))
        .await
        .unwrap();
    let path = f.folder.path().join("apply.json");
    assert!(f
        .client
        .dispatch(p.clone(), &p.digest().unwrap(), false, &path)
        .await
        .is_err());
    assert!(!path.exists());
    assert!(f
        .client
        .dispatch(p.clone(), "sha256:wrong", true, &path)
        .await
        .is_err());
    f.state.lock().await.source = "e".repeat(40);
    assert!(f
        .client
        .dispatch(p.clone(), &p.digest().unwrap(), true, &path)
        .await
        .is_err());
    assert!(!path.exists());
    f.state.lock().await.source = "a".repeat(40);
    let receipt = f
        .client
        .dispatch(p.clone(), &p.digest().unwrap(), true, &path)
        .await
        .unwrap();
    let body = f.state.lock().await.posts[0].clone();
    assert_eq!(body["inputs"]["reuse_digest"], digest);
    assert_eq!(body["inputs"]["reuse_source_commit"], "d".repeat(40));
    assert_eq!(body["inputs"]["execute"], "true");
    assert_eq!(body["inputs"]["dry_run"], "false");
    for mutation in ["attempt", "source", "repository"] {
        {
            let mut s = f.state.lock().await;
            s.attempt = 1;
            s.source = "a".repeat(40);
            s.repo = REPO.into();
            match mutation {
                "attempt" => s.attempt = 2,
                "source" => s.source = "f".repeat(40),
                _ => s.repo = "foreign/repository".into(),
            }
        };
        assert!(f.client.status(&receipt).await.is_err());
    }
    assert_eq!(f.state.lock().await.posts.len(), 1);
}
#[tokio::test]
async fn real_tls_failed_workflow_is_not_success_and_wait_never_redispatches() {
    let f = fixture().await;
    let p = f.client.plan("preflight", None, None).await.unwrap();
    let path = f.folder.path().join("pending.json");
    let r = f
        .client
        .dispatch(p.clone(), &p.digest().unwrap(), false, &path)
        .await
        .unwrap();
    assert!(f.client.wait(&r, Duration::from_millis(20)).await.is_err());
    assert_eq!(f.state.lock().await.posts.len(), 1);
    {
        let mut s = f.state.lock().await;
        s.done = true;
        s.conclusion = "failure".into();
    }
    let v = f.client.wait(&r, Duration::from_secs(1)).await.unwrap();
    assert_eq!(v["state"], "WorkflowFailed");
    assert_eq!(v["applicationVerified"], false);
}
#[tokio::test]
async fn closed_delivery_inputs_and_credentials_refuse() {
    let f = fixture().await;
    assert!(f.client.plan("reset", None, None).await.is_err());
    assert!(f.client.plan("apply", None, None).await.is_err());
    let mut p = f.client.plan("preflight", None, None).await.unwrap();
    p.repository = "foreign/repository".into();
    assert!(p.validate().is_err());
    use std::os::unix::fs::PermissionsExt;
    std::fs::set_permissions(&f.client.credential, std::fs::Permissions::from_mode(0o644)).unwrap();
    assert!(f.client.plan("preflight", None, None).await.is_err());
    assert!(f.state.lock().await.posts.is_empty());
}

#[tokio::test]
async fn real_tls_wait_budget_bounds_a_slow_read_without_resending() {
    let f = fixture().await;
    let p = f.client.plan("preflight", None, None).await.unwrap();
    let path = f.folder.path().join("slow.json");
    let r = f
        .client
        .dispatch(p.clone(), &p.digest().unwrap(), false, &path)
        .await
        .unwrap();
    f.state.lock().await.slow = true;
    let started = Instant::now();
    assert!(f.client.wait(&r, Duration::from_millis(25)).await.is_err());
    assert!(started.elapsed() < Duration::from_millis(500));
    assert_eq!(f.state.lock().await.posts.len(), 1);
}

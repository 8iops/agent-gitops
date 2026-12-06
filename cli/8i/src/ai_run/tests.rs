use super::*;
use std::{
    os::unix::fs::PermissionsExt,
    sync::{Arc, Mutex},
};
use tokio::io::{AsyncReadExt, AsyncWriteExt};
struct Fixture {
    _dir: tempfile::TempDir,
    origin: String,
    ca: String,
    token: String,
    calls: Arc<Mutex<Vec<(String, Value)>>>,
    task: tokio::task::JoinHandle<()>,
}
impl Drop for Fixture {
    fn drop(&mut self) {
        self.task.abort()
    }
}
fn private(path: &Path, raw: impl AsRef<[u8]>) {
    std::fs::write(path, raw).unwrap();
    std::fs::set_permissions(path, std::fs::Permissions::from_mode(0o600)).unwrap()
}
async fn fixture(mode: &'static str) -> Fixture {
    let _ = tokio_rustls::rustls::crypto::aws_lc_rs::default_provider().install_default();
    let dir = tempfile::tempdir().unwrap();
    let cert = rcgen::generate_simple_self_signed(vec!["localhost".into()]).unwrap();
    let ca = dir.path().join("ca.pem");
    private(&ca, cert.cert.pem());
    let token = dir.path().join("token");
    private(&token, "product-canary-secret");
    let config = tokio_rustls::rustls::ServerConfig::builder()
        .with_no_client_auth()
        .with_single_cert(
            vec![cert.cert.der().clone()],
            tokio_rustls::rustls::pki_types::PrivateKeyDer::Pkcs8(
                cert.key_pair.serialize_der().into(),
            ),
        )
        .unwrap();
    let acceptor = tokio_rustls::TlsAcceptor::from(Arc::new(config));
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let origin = format!(
        "https://localhost:{}",
        listener.local_addr().unwrap().port()
    );
    let calls = Arc::new(Mutex::new(Vec::new()));
    let saved = calls.clone();
    let task = tokio::spawn(async move {
        loop {
            let (socket, _) = listener.accept().await.unwrap();
            let acceptor = acceptor.clone();
            let saved = saved.clone();
            tokio::spawn(async move {
                let Ok(mut socket) = acceptor.accept(socket).await else {
                    return;
                };
                let mut bytes = Vec::new();
                let mut b = [0; 1024];
                let end = loop {
                    let n = socket.read(&mut b).await.unwrap_or(0);
                    if n == 0 {
                        return;
                    }
                    bytes.extend_from_slice(&b[..n]);
                    if let Some(i) = bytes.windows(4).position(|p| p == b"\r\n\r\n") {
                        break i + 4;
                    }
                    if bytes.len() > 100000 {
                        return;
                    }
                };
                let head = String::from_utf8_lossy(&bytes[..end]);
                let path = head.split_whitespace().nth(1).unwrap().to_owned();
                let auth = head
                    .lines()
                    .find_map(|line| {
                        line.split_once(':')
                            .filter(|(k, _)| k.eq_ignore_ascii_case("authorization"))
                            .map(|(_, v)| v.trim())
                    })
                    .unwrap_or("");
                let expected = if path == "/v1/chat/completions" {
                    "Bearer model-canary-secret"
                } else {
                    "Bearer product-canary-secret"
                };
                assert_eq!(auth, expected, "request used wrong endpoint custody");
                let length = head
                    .lines()
                    .find_map(|s| {
                        s.to_ascii_lowercase()
                            .strip_prefix("content-length:")
                            .and_then(|v| v.trim().parse::<usize>().ok())
                    })
                    .unwrap_or(0);
                while bytes.len() < end + length {
                    let n = socket.read(&mut b).await.unwrap_or(0);
                    if n == 0 {
                        return;
                    }
                    bytes.extend_from_slice(&b[..n]);
                }
                let body: Value =
                    serde_json::from_slice(&bytes[end..end + length]).unwrap_or(Value::Null);
                let prior = {
                    let mut c = saved.lock().unwrap();
                    let prior = c
                        .iter()
                        .filter(|(p, _)| p == "/v1/chat/completions")
                        .count();
                    c.push((path.clone(), body.clone()));
                    prior
                };
                let revision = format!("rev_{}", "a".repeat(64));
                let mut result = match path.as_str() {
                    "/v1/catalog" => {
                        json!({"operationId":"op_11111111111111111111111111111111","result":{"organizationRef":"customer","items":[{"serverRef":"safe","revision":revision,"toolName":"read","inputSchema":{"type":"object","properties":{"query":{"type":"string"}},"required":["query"],"additionalProperties":false}}]}})
                    }
                    "/v1/catalog/invoke" => {
                        json!({"operationId":"op_22222222222222222222222222222222","result":{"serverRef":"safe","revisionRef":revision,"toolName":"read","upstreamResult":{"content":[{"type":"text","text":"tool result"}]}}})
                    }
                    _ if prior == 0 || mode == "loop" => {
                        json!({"choices":[{"finish_reason":"tool_calls","message":{"role":"assistant","content":null,"tool_calls":[{"id":format!("call{prior}"),"type":"function","function":{"name":if mode=="unapproved"{"admin_delete"}else{"tool0"},"arguments":if mode=="badargs"{"{\"extra\":true}"}else{"{\"query\":\"local\"}"}}}]}}]})
                    }
                    _ => {
                        assert!(body["messages"]
                            .as_array()
                            .unwrap()
                            .iter()
                            .any(|v| v["role"] == "tool"));
                        json!({"choices":[{"finish_reason":"stop","message":{"role":"assistant","content":"Verified product-canary-secret model-canary-secret"}}]})
                    }
                };
                if mode == "oversizetranscript" && path == "/v1/chat/completions" {
                    result["choices"][0]["message"]["content"] = json!("x".repeat(MAX_TRANSCRIPT));
                }
                if mode == "mixedbatch" && path == "/v1/chat/completions" {
                    result["choices"][0]["message"]["tool_calls"].as_array_mut().unwrap().push(json!({"id":"other","type":"function","function":{"name":"notapproved","arguments":"{}"}}));
                }
                if mode == "toolerror" && path == "/v1/catalog/invoke" {
                    result["result"]["upstreamResult"]["isError"] = json!(true);
                }
                if mode == "lostack" && path == "/v1/catalog/invoke" {
                    return;
                }
                if mode == "remote_schema" && path == "/v1/catalog" {
                    result["result"]["items"][0]["inputSchema"] =
                        json!({"$dynamicRef":"https://evil.invalid/schema"})
                }
                let (status, body) = if mode == "redirect" {
                    ("302 Found", "ignored".to_owned())
                } else if mode == "oversize" {
                    ("200 OK", "x".repeat(MAX_RESPONSE + 1))
                } else {
                    ("200 OK", serde_json::to_string(&result).unwrap())
                };
                let id = if path == "/v1/chat/completions" {
                    "x-request-id: model-one\r\n"
                } else if path == "/v1/catalog/invoke" {
                    "x-operation-id: op_22222222222222222222222222222222\r\n"
                } else {
                    "x-operation-id: op_11111111111111111111111111111111\r\n"
                };
                let response=format!("HTTP/1.1 {status}\r\nContent-Type: application/json\r\nContent-Length: {}\r\n{id}Location: https://evil.invalid\r\nConnection: close\r\n\r\n{body}",body.len());
                let _ = socket.write_all(response.as_bytes()).await;
            });
        }
    });
    Fixture {
        _dir: dir,
        origin,
        ca: ca.to_str().unwrap().into(),
        token: token.to_str().unwrap().into(),
        calls,
        task,
    }
}
fn profile(f: &Fixture) -> Profile {
    let model_token = f._dir.path().join("model-token");
    private(&model_token, "model-canary-secret");
    serde_json::from_value(json!({"product":{"origin":f.origin,"caPemFile":f.ca,"tokenFile":f.token},"modelGateway":{"origin":f.origin,"caPemFile":f.ca,"tokenFile":model_token},"model":"canary","allowedTools":[{"serverRef":"safe","revisionRef":format!("rev_{}","a".repeat(64)),"toolName":"read","readOnly":true}],"maxRounds":3,"maxToolCalls":2})).unwrap()
}
#[tokio::test]
async fn actual_https_loop_and_redaction() {
    let f = fixture("ok").await;
    let out = AiRun::new(profile(&f))
        .unwrap()
        .run("read canary")
        .await
        .unwrap();
    assert_eq!(out["toolCalls"], 1);
    assert_eq!(out["modelRounds"], 2);
    assert_eq!(out["answer"], "Verified [REDACTED] [REDACTED]");
    assert_eq!(out["modelRequestIds"], json!(["model-one", "model-one"]));
    assert_eq!(
        out["operationIds"],
        json!([
            "op_11111111111111111111111111111111",
            "op_22222222222222222222222222222222"
        ])
    );
    assert_eq!(f.calls.lock().unwrap().len(), 4);
}
#[tokio::test]
async fn reject_model_unapproved_or_invalid_arguments_before_invoke() {
    for mode in ["unapproved", "badargs", "remote_schema", "mixedbatch"] {
        let f = fixture(mode).await;
        assert!(AiRun::new(profile(&f))
            .unwrap()
            .run("canary")
            .await
            .is_err());
        assert!(!f
            .calls
            .lock()
            .unwrap()
            .iter()
            .any(|(p, _)| p == "/v1/catalog/invoke"));
    }
}
#[tokio::test]
async fn bounded_no_retry_redirect_oversize_and_loop() {
    for mode in ["redirect", "oversize", "loop"] {
        let f = fixture(mode).await;
        let e = AiRun::new(profile(&f))
            .unwrap()
            .run("canary")
            .await
            .unwrap_err();
        assert!(!format!("{e:?}").contains("canary-secret"));
        let c = f.calls.lock().unwrap();
        if mode != "loop" {
            assert_eq!(c.len(), 1)
        } else {
            assert_eq!(
                c.iter().filter(|(p, _)| p == "/v1/catalog/invoke").count(),
                2
            )
        }
    }
}
#[tokio::test]
async fn exact_revision_and_customer_readonly_authority() {
    let f = fixture("ok").await;
    let mut p = profile(&f);
    p.allowed_tools[0].read_only = false;
    assert!(AiRun::new(p).is_err());
    let mut p = profile(&f);
    p.allowed_tools[0].revision_ref = format!("rev_{}", "b".repeat(64));
    assert!(AiRun::new(p).unwrap().run("canary").await.is_err());
    assert_eq!(f.calls.lock().unwrap().len(), 1);
}
#[test]
fn protected_fd_no_symlink_world_mode_or_unbounded_prompt() {
    let d = tempfile::tempdir().unwrap();
    let p = d.path().join("token");
    private(&p, "token");
    let alias = d.path().join("alias");
    std::os::unix::fs::symlink(&p, &alias).unwrap();
    assert!(bearer(alias.to_str().unwrap()).is_err());
    std::fs::set_permissions(&p, std::fs::Permissions::from_mode(0o644)).unwrap();
    assert!(bearer(p.to_str().unwrap()).is_err());
    private(&p, "a\nb");
    assert!(bearer(p.to_str().unwrap()).is_err());
    private(&p, "x".repeat(16385));
    assert!(AiRun::read_prompt(&p).is_err());
    assert!(!inline_schema(&json!({"$ref":"file:///etc/passwd"})));
    assert!(!inline_schema(
        &json!({"$dynamicRef":"https://evil.invalid"})
    ));
}

#[tokio::test]
async fn lost_ack_does_not_repeat_tool_request() {
    let f = fixture("lostack").await;
    let e = AiRun::new(profile(&f))
        .unwrap()
        .run("canary")
        .await
        .unwrap_err();
    assert!(e.to_string().contains("outcome unknown"));
    assert_eq!(
        f.calls
            .lock()
            .unwrap()
            .iter()
            .filter(|(p, _)| p == "/v1/catalog/invoke")
            .count(),
        1
    );
}

#[tokio::test]
async fn tool_error_stops_with_known_operation_receipt() {
    let f = fixture("toolerror").await;
    let e = AiRun::new(profile(&f))
        .unwrap()
        .run("canary")
        .await
        .unwrap_err();
    assert!(e
        .to_string()
        .contains("op_22222222222222222222222222222222"));
    assert!(!e.to_string().contains("product-canary-secret"));
    assert_eq!(
        f.calls
            .lock()
            .unwrap()
            .iter()
            .filter(|(p, _)| p == "/v1/chat/completions")
            .count(),
        1
    );
}

#[tokio::test]
async fn transcript_limit_rejects_before_first_tool_execution() {
    let f = fixture("oversizetranscript").await;
    let e = AiRun::new(profile(&f))
        .unwrap()
        .run("canary")
        .await
        .unwrap_err();
    assert!(e.to_string().contains("before tool execution"));
    assert!(!f
        .calls
        .lock()
        .unwrap()
        .iter()
        .any(|(p, _)| p == "/v1/catalog/invoke"));
}

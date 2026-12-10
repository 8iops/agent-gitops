//! Bounded customer-approved read-only AI loop over existing HTTPS interfaces.
use anyhow::{ensure, Context, Result};
use reqwest::{Client, Method, Url};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{io::Read, path::Path, time::Duration};
const MAX_RESPONSE: usize = 256 * 1024;
const MAX_TRANSCRIPT: usize = 64 * 1024;
#[derive(Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ReadOnlyTool {
    pub server_ref: String,
    pub revision_ref: String,
    pub tool_name: String,
    pub read_only: bool,
}
#[derive(Default, Deserialize, PartialEq)]
#[serde(rename_all = "kebab-case")]
pub enum ModelApi {
    #[default]
    ChatCompletions,
    Responses,
}
#[derive(Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct Profile {
    pub product: crate::client::Connection,
    pub model_gateway: crate::client::Connection,
    pub model: String,
    #[serde(default)]
    pub model_api: ModelApi,
    pub allowed_tools: Vec<ReadOnlyTool>,
    pub max_rounds: u8,
    pub max_tool_calls: u8,
}

// Normalize only the supported function-call/text subset. Unknown or incomplete
// provider output fails before any customer tool execution.
fn response_message(value: &Value) -> Result<Value> {
    ensure!(value["status"] == "completed", "model response incomplete");
    let output = value["output"].as_array().context("model output absent")?;
    let mut calls = Vec::new();
    let mut answer = String::new();
    let mut message_seen = false;
    for item in output {
        ensure!(
            item.get("status")
                .is_none_or(|s| s.is_null() || s == "completed"),
            "model output item incomplete"
        );
        match item["type"].as_str() {
            Some("reasoning") => {}
            Some("function_call") => {
                calls.push(json!({"type":"function","id":item["call_id"],"function":{"name":item["name"],"arguments":item["arguments"]}}));
            }
            Some("message") => {
                ensure!(item["role"] == "assistant", "model assistant role required");
                message_seen = true;
                for content in item["content"]
                    .as_array()
                    .context("model message content absent")?
                {
                    ensure!(
                        content["type"] == "output_text",
                        "unsupported model content"
                    );
                    answer.push_str(content["text"].as_str().context("model text absent")?);
                }
            }
            _ => anyhow::bail!("unsupported model output item"),
        }
    }
    if !calls.is_empty() {
        for item in output.iter().filter(|item| item["type"] == "reasoning") {
            ensure!(
                item["encrypted_content"]
                    .as_str()
                    .is_some_and(|text| !text.is_empty()),
                "stateless reasoning custody absent before tool execution"
            );
        }
    }
    ensure!(message_seen || !calls.is_empty(), "model answer absent");
    Ok(
        json!({"choices":[{"finish_reason":if calls.is_empty(){"stop"}else{"tool_calls"},"message":{"role":"assistant","content":answer,"tool_calls":calls}}]}),
    )
}

#[derive(Serialize)]
enum IdentifierSource {
    #[serde(rename = "response.header.x-request-id")]
    RequestHeader,
    #[serde(rename = "response.header.x-litellm-call-id")]
    GatewayHeader,
    #[serde(rename = "response.header.llm_provider-x-request-id")]
    ProviderHeader,
    #[serde(rename = "response.body.id")]
    CompletionBody,
}
#[derive(Serialize)]
struct SourcedIdentifier {
    value: String,
    source: IdentifierSource,
}
#[derive(Default, Serialize)]
#[serde(rename_all = "camelCase")]
struct ModelCall {
    sequence: usize,
    http_status: Option<u16>,
    request_id: Option<SourcedIdentifier>,
    gateway_call_id: Option<SourcedIdentifier>,
    provider_request_id: Option<SourcedIdentifier>,
    completion_id: Option<SourcedIdentifier>,
}
fn identifier(value: &str) -> Option<String> {
    bounded_identifier(value, 128)
}
fn response_identifier(value: &str) -> Option<String> {
    // LiteLLM Responses IDs encode routing metadata and exceed header ID sizes.
    bounded_identifier(value, 2048)
}
fn bounded_identifier(value: &str, limit: usize) -> Option<String> {
    (!value.is_empty()
        && value.len() <= limit
        && value
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || b"_-.:".contains(&c)))
    .then(|| value.to_owned())
}
fn header_identifier(
    headers: &reqwest::header::HeaderMap,
    name: &str,
    source: IdentifierSource,
) -> Option<SourcedIdentifier> {
    headers
        .get(name)
        .and_then(|v| v.to_str().ok())
        .and_then(identifier)
        .map(|value| SourcedIdentifier { value, source })
}
#[derive(Default)]
struct Trace {
    correlation: String,
    operation_ids: Vec<String>,
    model_ids: Vec<String>,
    model_calls: Vec<ModelCall>,
    secrets: Vec<String>,
}
pub struct AiRun {
    profile: Profile,
    product: Client,
    model: Client,
}
fn protected_bytes(path: &Path, max: usize, private: bool) -> Result<Vec<u8>> {
    use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
    let f = std::fs::OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK | libc::O_CLOEXEC)
        .open(path)
        .map_err(|_| anyhow::anyhow!("protected input unavailable"))?;
    let m = f.metadata()?;
    ensure!(
        m.is_file()
            && m.uid() == unsafe { libc::geteuid() }
            && m.mode() & 0o022 == 0
            && (!private || m.mode() & 0o777 == 0o600)
            && m.len() <= max as u64,
        "unsafe protected input"
    );
    let mut raw = Vec::new();
    f.take(max as u64 + 1).read_to_end(&mut raw)?;
    ensure!(raw.len() <= max, "protected input exceeds bounds");
    Ok(raw)
}
fn origin(c: &crate::client::Connection) -> Result<Url> {
    let u = Url::parse(&c.origin).map_err(|_| anyhow::anyhow!("invalid HTTPS connection"))?;
    ensure!(
        u.scheme() == "https"
            && u.host_str().is_some()
            && u.username().is_empty()
            && u.password().is_none()
            && u.query().is_none()
            && u.fragment().is_none()
            && u.path() == "/",
        "credential-free HTTPS origin required"
    );
    Ok(u)
}
fn client(c: &crate::client::Connection) -> Result<Client> {
    origin(c)?;
    let raw = protected_bytes(Path::new(&c.ca_pem_file), 1024 * 1024, false)?;
    let mut builder = Client::builder()
        .https_only(true)
        .tls_built_in_root_certs(false)
        .redirect(reqwest::redirect::Policy::none())
        .retry(reqwest::retry::never())
        .timeout(Duration::from_secs(30));
    let certs = reqwest::Certificate::from_pem_bundle(&raw)
        .map_err(|_| anyhow::anyhow!("invalid customer CA"))?;
    ensure!(!certs.is_empty(), "customer CA empty");
    for c in certs {
        builder = builder.add_root_certificate(c)
    }
    Ok(builder.build()?)
}
fn bearer(path: &str) -> Result<String> {
    let raw = protected_bytes(Path::new(path), 16384, true)?;
    let token = String::from_utf8(raw).map_err(|_| anyhow::anyhow!("invalid bearer encoding"))?;
    let token = token.trim();
    ensure!(
        !token.is_empty() && !token.contains(['\r', '\n', '\0']),
        "invalid bearer"
    );
    Ok(token.to_owned())
}
fn inline_schema(v: &Value) -> bool {
    match v {
        Value::Object(o) => o
            .iter()
            .all(|(k, v)| !k.starts_with('$') && inline_schema(v)),
        Value::Array(a) => a.iter().all(inline_schema),
        _ => true,
    }
}
fn scrub(v: &mut Value, secrets: &[String]) {
    match v {
        Value::String(s) => {
            for secret in secrets {
                if !secret.is_empty() {
                    *s = s.replace(secret, "[REDACTED]")
                }
            }
        }
        Value::Array(a) => {
            for v in a {
                scrub(v, secrets)
            }
        }
        Value::Object(o) => {
            let old = std::mem::take(o);
            for (mut k, mut v) in old {
                for secret in secrets {
                    if !secret.is_empty() {
                        k = k.replace(secret, "[REDACTED]")
                    }
                }
                scrub(&mut v, secrets);
                o.insert(k, v);
            }
        }
        _ => {}
    }
}
impl AiRun {
    pub fn read_prompt(path: &Path) -> Result<String> {
        String::from_utf8(protected_bytes(path, 16384, false)?)
            .map_err(|_| anyhow::anyhow!("invalid prompt encoding"))
    }

    pub fn from_file(path: &Path) -> Result<Self> {
        Self::new(
            serde_json::from_slice(&protected_bytes(path, MAX_TRANSCRIPT, true)?)
                .map_err(|_| anyhow::anyhow!("invalid AI launch profile"))?,
        )
    }
    pub fn new(profile: Profile) -> Result<Self> {
        ensure!(
            !profile.model.is_empty()
                && profile.model.len() <= 200
                && !profile.model.contains(['\r', '\n', '\0']),
            "invalid model"
        );
        ensure!(
            (1..=4).contains(&profile.max_rounds)
                && (1..=8).contains(&profile.max_tool_calls)
                && !profile.allowed_tools.is_empty()
                && profile.allowed_tools.len() <= 16,
            "bounded AI limits required"
        );
        let mut seen = std::collections::BTreeSet::new();
        for t in &profile.allowed_tools {
            ensure!(
                t.read_only
                    && !t.server_ref.is_empty()
                    && !t.tool_name.is_empty()
                    && t.server_ref.len() <= 64
                    && t.tool_name.len() <= 128
                    && t.server_ref
                        .bytes()
                        .all(|c| c.is_ascii_alphanumeric() || c == b'-')
                    && t.tool_name
                        .bytes()
                        .all(|c| c.is_ascii_alphanumeric() || b"_.-".contains(&c))
                    && t.revision_ref.len() == 68
                    && t.revision_ref.starts_with("rev_")
                    && t.revision_ref[4..].bytes().all(|c| c.is_ascii_hexdigit())
                    && seen.insert((&t.server_ref, &t.revision_ref, &t.tool_name)),
                "explicit unique read-only revision allowlist required"
            );
        }
        let product = client(&profile.product)?;
        let model = client(&profile.model_gateway)?;
        Ok(Self {
            profile,
            product,
            model,
        })
    }
    async fn request(
        &self,
        model: bool,
        method: Method,
        path: &str,
        body: Option<&Value>,
        secrets: &mut Vec<String>,
        trace: &mut Trace,
    ) -> Result<(Value, Option<String>)> {
        let (c, conn) = if model {
            (&self.model, &self.profile.model_gateway)
        } else {
            (&self.product, &self.profile.product)
        };
        let token = bearer(&conn.token_file)?;
        if !secrets.contains(&token) {
            secrets.push(token.clone())
        }
        for p in [
            &self.profile.product.token_file,
            &self.profile.model_gateway.token_file,
        ] {
            let t = bearer(p)?;
            if !secrets.contains(&t) {
                secrets.push(t)
            }
        }
        trace.secrets = secrets.clone();
        let mut auth = reqwest::header::HeaderValue::from_str(&format!("Bearer {token}"))
            .map_err(|_| anyhow::anyhow!("invalid bearer"))?;
        auth.set_sensitive(true);
        let mut req = c
            .request(method, origin(conn)?.join(path)?)
            .header(reqwest::header::AUTHORIZATION, auth)
            .header("X-8i-Run-Correlation", &trace.correlation);
        if let Some(b) = body {
            ensure!(
                serde_json::to_vec(b)?.len() <= MAX_TRANSCRIPT,
                "request exceeds transcript limit"
            );
            req = req.json(b)
        }
        let model_call_index = if model {
            let index = trace.model_calls.len();
            trace.model_calls.push(ModelCall {
                sequence: index + 1,
                ..Default::default()
            });
            Some(index)
        } else {
            None
        };
        let mut res = req
            .send()
            .await
            .map_err(|_| anyhow::anyhow!("AI transport outcome unknown; no retry"))?;
        if let Some(index) = model_call_index {
            let call = &mut trace.model_calls[index];
            call.http_status = Some(res.status().as_u16());
            call.request_id = header_identifier(
                res.headers(),
                "x-request-id",
                IdentifierSource::RequestHeader,
            );
            call.gateway_call_id = header_identifier(
                res.headers(),
                "x-litellm-call-id",
                IdentifierSource::GatewayHeader,
            );
            call.provider_request_id = header_identifier(
                res.headers(),
                "llm_provider-x-request-id",
                IdentifierSource::ProviderHeader,
            );
        }
        let id = res
            .headers()
            .get(if model {
                "x-request-id"
            } else {
                "x-operation-id"
            })
            .and_then(|v| v.to_str().ok())
            .and_then(identifier);
        if let Some(id) = &id {
            if model {
                trace.model_ids.push(id.clone());
            } else {
                trace.operation_ids.push(id.clone());
            }
        }
        ensure!(
            res.status().is_success(),
            "AI endpoint rejected request; response body not logged"
        );
        ensure!(
            res.content_length()
                .is_none_or(|n| n <= MAX_RESPONSE as u64),
            "AI response exceeds limit"
        );
        let mut raw = Vec::new();
        while let Some(chunk) = res
            .chunk()
            .await
            .map_err(|_| anyhow::anyhow!("AI response outcome unknown; no retry"))?
        {
            ensure!(
                chunk.len() <= MAX_RESPONSE - raw.len(),
                "AI response exceeds limit"
            );
            raw.extend_from_slice(&chunk)
        }
        let mut value: Value = serde_json::from_slice(&raw)
            .map_err(|_| anyhow::anyhow!("AI endpoint returned invalid JSON"))?;
        if let Some(index) = model_call_index {
            trace.model_calls[index].completion_id = value
                .get("id")
                .and_then(Value::as_str)
                .and_then(response_identifier)
                .map(|value| SourcedIdentifier {
                    value,
                    source: IdentifierSource::CompletionBody,
                });
        }
        scrub(&mut value, secrets);
        if !model {
            let op = id.as_ref().context("product operation ID absent")?;
            ensure!(
                op.len() == 35
                    && op.starts_with("op_")
                    && op[3..].bytes().all(|c| c.is_ascii_hexdigit())
                    && value["operationId"] == *op,
                "product operation linkage mismatch"
            );
        }
        Ok((value, id))
    }
    pub async fn run(&self, prompt: &str) -> Result<Value> {
        ensure!(
            !prompt.trim().is_empty() && prompt.len() <= 16384,
            "bounded nonempty prompt required"
        );
        let mut trace = Trace {
            correlation: uuid::Uuid::new_v4().to_string(),
            ..Default::default()
        };
        let outcome =
            tokio::time::timeout(Duration::from_secs(120), self.run_inner(prompt, &mut trace))
                .await;
        match outcome {
            Ok(Ok(value)) => Ok(value),
            other => {
                let reason = match other {
                    Ok(Err(e)) => e.to_string(),
                    _ => "AI run deadline; outcomes may be unknown; no retry".into(),
                };
                let mut receipt = json!({"runCorrelation":trace.correlation,"state":"Stopped","reason":reason,"outcomesMayBeUnknown":true,"operationIds":trace.operation_ids,"modelRequestIds":trace.model_ids,"modelCalls":trace.model_calls});
                scrub(&mut receipt, &trace.secrets);
                anyhow::bail!("AI run stopped; no automatic retry; receipt {}", receipt)
            }
        }
    }
    async fn run_inner(&self, prompt: &str, trace: &mut Trace) -> Result<Value> {
        let mut secrets = Vec::new();
        let (catalog, discovery) = self
            .request(false, Method::GET, "/v1/catalog", None, &mut secrets, trace)
            .await?;
        let entries = catalog["result"]["items"]
            .as_array()
            .context("invalid product catalog")?;
        let mut tools = Vec::new();
        let mut schemas = Vec::new();
        for (i, t) in self.profile.allowed_tools.iter().enumerate() {
            let matches: Vec<_> = entries
                .iter()
                .filter(|e| {
                    e["serverRef"] == t.server_ref
                        && e["revision"] == t.revision_ref
                        && e["toolName"] == t.tool_name
                })
                .collect();
            ensure!(
                matches.len() == 1,
                "approved publication is absent or ambiguous"
            );
            let schema = &matches[0]["inputSchema"];
            ensure!(
                schema.is_object() && inline_schema(schema),
                "unsupported inline tool schema"
            );
            let compiled = jsonschema::options()
                .build(schema)
                .map_err(|_| anyhow::anyhow!("invalid approved tool schema"))?;
            schemas.push(compiled);
            tools.push(if self.profile.model_api == ModelApi::Responses {
                json!({"type":"function","name":format!("tool{i}"),"description":format!("Customer-approved read-only tool {}",t.tool_name),"parameters":schema,"strict":false})
            } else {
                json!({"type":"function","function":{"name":format!("tool{i}"),"description":format!("Customer-approved read-only tool {}",t.tool_name),"parameters":schema}})
            });
        }
        let mut messages = vec![json!({"role":"user","content":prompt})];
        let mut calls = 0u8;
        let mut operation_ids = Vec::new();
        if let Some(id) = discovery {
            operation_ids.push(id)
        }
        let mut model_ids = Vec::new();
        let mut seen = std::collections::BTreeSet::new();
        let mut rounds = 0;
        for _ in 0..self.profile.max_rounds {
            rounds += 1;
            let responses = self.profile.model_api == ModelApi::Responses;
            let body = if responses {
                json!({"model":self.profile.model,"input":messages,"tools":tools,"tool_choice":"auto","max_output_tokens":1024,"stream":false,"store":false,"include":["reasoning.encrypted_content"]})
            } else {
                json!({"model":self.profile.model,"messages":messages,"tools":tools,"tool_choice":"auto","max_tokens":1024,"stream":false})
            };
            let (response, request_id) = self
                .request(
                    true,
                    Method::POST,
                    if responses {
                        "/v1/responses"
                    } else {
                        "/v1/chat/completions"
                    },
                    Some(&body),
                    &mut secrets,
                    trace,
                )
                .await?;
            if let Some(id) = request_id {
                model_ids.push(id)
            }
            let normalized;
            let model_reply = if responses {
                normalized = response_message(&response)?;
                &normalized
            } else {
                &response
            };
            let choices = model_reply["choices"]
                .as_array()
                .context("model choices absent")?;
            ensure!(choices.len() == 1, "one model choice required");
            let message = &choices[0]["message"];
            ensure!(
                message["role"] == "assistant",
                "model assistant role required"
            );
            ensure!(
                message
                    .get("tool_calls")
                    .is_none_or(|v| v.is_null() || v.is_array()),
                "invalid model tool call shape"
            );
            let tool_calls = message.get("tool_calls").and_then(Value::as_array);
            if tool_calls.is_none_or(|t| t.is_empty()) {
                ensure!(
                    choices[0]["finish_reason"] == "stop",
                    "model did not finish normally"
                );
                let answer = message["content"].as_str().context("model answer absent")?;
                ensure!(answer.len() <= 16384, "model output exceeds limit");
                let mut result = json!({"runCorrelation":trace.correlation,"answer":answer,"toolCalls":calls,"modelRounds":rounds,"modelRequestIds":model_ids,"modelCalls":trace.model_calls,"operationIds":operation_ids,"launchProfile":"customer-approved-read-only"});
                scrub(&mut result, &secrets);
                return Ok(result);
            }
            ensure!(
                choices[0]["finish_reason"] == "tool_calls",
                "invalid tool finish reason"
            );
            let batch = tool_calls.unwrap();
            ensure!(
                !batch.is_empty()
                    && batch.len() <= usize::from(self.profile.max_tool_calls - calls),
                "tool call budget exhausted"
            );
            let mut pending = Vec::new();
            for call in batch {
                ensure!(call["type"] == "function", "function tool required");
                let id = call["id"].as_str().context("tool call ID absent")?;
                ensure!(
                    !id.is_empty() && id.len() <= 128 && seen.insert(id.to_owned()),
                    "duplicate or oversized tool call ID"
                );
                let name = call["function"]["name"]
                    .as_str()
                    .context("tool name absent")?;
                let index = (0..tools.len())
                    .find(|i| name == format!("tool{i}"))
                    .context("model selected unapproved tool")?;
                let raw = call["function"]["arguments"]
                    .as_str()
                    .context("tool arguments absent")?;
                ensure!(raw.len() <= 16384, "tool arguments exceed limit");
                let args: Value = serde_json::from_str(raw)
                    .map_err(|_| anyhow::anyhow!("invalid model tool arguments"))?;
                ensure!(
                    args.is_object() && schemas[index].is_valid(&args),
                    "model tool arguments violate approved schema"
                );
                pending.push((id.to_owned(), index, args));
            }
            if responses {
                messages.extend(
                    response["output"]
                        .as_array()
                        .context("model output absent")?
                        .iter()
                        .cloned(),
                );
            } else {
                messages.push(json!({"role":"assistant","content":message.get("content").cloned().unwrap_or(Value::Null),"tool_calls":batch}));
            }
            ensure!(
                serde_json::to_vec(&messages)?.len() <= MAX_TRANSCRIPT,
                "transcript exceeds limit before tool execution"
            );
            for (id, index, args) in pending {
                let t = &self.profile.allowed_tools[index];
                let input = json!({"serverRef":t.server_ref,"revisionRef":t.revision_ref,"toolName":t.tool_name,"arguments":args});
                let (out, op) = self
                    .request(
                        false,
                        Method::POST,
                        "/v1/catalog/invoke",
                        Some(&input),
                        &mut secrets,
                        trace,
                    )
                    .await?;
                let op = op.context("product operation ID absent")?;
                ensure!(
                    out["operationId"] == op,
                    "product operation linkage mismatch"
                );
                operation_ids.push(op);
                calls += 1;
                let result = &out["result"];
                ensure!(
                    result["serverRef"] == t.server_ref
                        && result["revisionRef"] == t.revision_ref
                        && result["toolName"] == t.tool_name,
                    "product tool result binding mismatch"
                );
                let upstream = &result["upstreamResult"];
                ensure!(
                    upstream.is_object()
                        && upstream["isError"] != true
                        && (upstream["content"].is_array()
                            || upstream["structuredContent"].is_object()),
                    "upstream tool did not return successful content"
                );
                let content = serde_json::to_string(upstream)?;
                ensure!(content.len() <= 8192, "tool output exceeds limit");
                messages.push(if responses {
                    json!({"type":"function_call_output","call_id":id,"output":content})
                } else {
                    json!({"role":"tool","tool_call_id":id,"content":content})
                });
                ensure!(
                    serde_json::to_vec(&messages)?.len() <= MAX_TRANSCRIPT,
                    "transcript exceeds limit after tool result"
                );
            }
            ensure!(
                serde_json::to_vec(&messages)?.len() <= MAX_TRANSCRIPT,
                "transcript exceeds limit"
            );
        }
        anyhow::bail!("AI round limit reached; no retry")
    }
}
#[cfg(test)]
mod tests;

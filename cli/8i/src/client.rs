//! Product HTTP operations are selected from bundled canonical OpenAPI only.
use anyhow::{ensure, Context, Result};
use reqwest::{Client, Method};
use serde::Deserialize;
use serde_json::{json, Value};
use std::{
    io::Read,
    path::{Path, PathBuf},
    time::Duration,
};
#[cfg(unix)]
pub(crate) fn read_bearer(path: &Path) -> Result<String> {
    use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
    let file = std::fs::OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW)
        .open(path)
        .map_err(|_| anyhow::anyhow!("cannot securely open bearer file"))?;
    let meta = file
        .metadata()
        .map_err(|_| anyhow::anyhow!("cannot inspect bearer file"))?;
    ensure!(
        meta.is_file() && meta.mode() & 0o777 == 0o600 && meta.uid() == unsafe { libc::geteuid() },
        "bearer file must be caller-owned 0600 regular file"
    );
    let mut token = String::new();
    file.take(16385)
        .read_to_string(&mut token)
        .map_err(|_| anyhow::anyhow!("cannot read bearer file"))?;
    ensure!(
        !token.trim().is_empty() && token.len() <= 16384,
        "invalid bearer file size"
    );
    Ok(token.trim().into())
}
#[cfg(not(unix))]
pub(crate) fn read_bearer(_: &Path) -> Result<String> {
    anyhow::bail!("protected token files require a supported owner/ACL verifier")
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct Connection {
    pub origin: String,
    pub ca_pem_file: String,
    pub token_file: String,
}
pub struct ProductClient {
    client: Client,
    origin: reqwest::Url,
    document: Value,
    identity: bool,
    token_file: PathBuf,
}
fn no_remote_refs(v: &Value) -> bool {
    match v {
        Value::Object(m) => m.iter().all(|(k, v)| {
            (k != "$ref" || v.as_str().is_some_and(|s| s.starts_with("#/"))) && no_remote_refs(v)
        }),
        Value::Array(a) => a.iter().all(no_remote_refs),
        _ => true,
    }
}
impl ProductClient {
    pub fn document(service: &str) -> Result<Value> {
        let source = match service {
            "biziops" => include_str!("../spec/biziops.json"),
            "agent" => include_str!("../spec/agent.json"),
            "stalwart" => include_str!("../spec/stalwart.json"),
            _ => anyhow::bail!("unknown fixed product service"),
        };
        let doc: Value = serde_json::from_str(source)?;
        ensure!(no_remote_refs(&doc), "remote schema references forbidden");
        Ok(doc)
    }
    pub fn new(connection: Connection, service: &str) -> Result<Self> {
        let origin = reqwest::Url::parse(&connection.origin)?;
        ensure!(
            origin.scheme() == "https"
                && origin.username().is_empty()
                && origin.password().is_none()
                && origin.query().is_none()
                && origin.fragment().is_none()
                && origin.path() == "/",
            "credential-free HTTPS origin required"
        );
        let ca = std::fs::read(&connection.ca_pem_file).context("read customer TLS CA")?;
        read_bearer(Path::new(&connection.token_file))?;
        let mut builder = Client::builder()
            .https_only(true)
            .tls_built_in_root_certs(false)
            .redirect(reqwest::redirect::Policy::none())
            .timeout(Duration::from_secs(30));
        let certs = reqwest::Certificate::from_pem_bundle(&ca)?;
        ensure!(!certs.is_empty(), "customer CA empty");
        for ca in certs {
            builder = builder.add_root_certificate(ca);
        }
        Ok(Self {
            client: builder.build()?,
            origin,
            document: Self::document(service)?,
            identity: service == "biziops",
            token_file: PathBuf::from(connection.token_file),
        })
    }
    pub fn operations(service: &str) -> Result<Value> {
        let d = Self::document(service)?;
        let mut ops = vec![];
        for (path, methods) in d["paths"].as_object().context("paths missing")? {
            for (method, op) in methods.as_object().context("operation map malformed")? {
                if let Some(id) = op["operationId"].as_str() {
                    ops.push(json!({"operationId":id,"method":method,"path":path}));
                }
            }
        }
        Ok(json!(ops))
    }
    pub async fn call(&self, id: &str, input: &Value, approve: bool) -> Result<Value> {
        ensure!(
            input.as_object().is_some_and(|o| o
                .keys()
                .all(|k| ["path", "query", "body"].contains(&k.as_str()))),
            "only path/query/body inputs allowed"
        );
        let mut selected = vec![];
        for (path, methods) in self.document["paths"]
            .as_object()
            .context("paths missing")?
        {
            for (method, op) in methods.as_object().context("operation map malformed")? {
                if op["operationId"] == id {
                    selected.push((path, method, op));
                }
            }
        }
        ensure!(
            selected.len() == 1,
            "operationId must resolve uniquely in canonical product contract"
        );
        let (path, method, op) = selected[0];
        let method = Method::from_bytes(method.to_uppercase().as_bytes())?;
        if method != Method::GET {
            ensure!(approve, "explicit --approve required for non-GET operation")
        }
        let mut rendered = path.clone();
        let mut query = vec![];
        let mut used_path = std::collections::BTreeSet::new();
        let mut used_query = std::collections::BTreeSet::new();
        let mut parameters = vec![];
        for owner in [&self.document["paths"][path], op] {
            if let Some(a) = owner["parameters"].as_array() {
                parameters.extend(a);
            }
        }
        for parameter in parameters {
            let name = parameter["name"]
                .as_str()
                .context("parameter name missing")?;
            let kind = parameter["in"]
                .as_str()
                .context("parameter location missing")?;
            ensure!(
                kind == "path" || kind == "query",
                "unmanaged header/cookie parameter forbidden"
            );
            let value = &input[kind][name];
            if value.is_null() {
                ensure!(
                    parameter["required"] != true,
                    "required operation parameter absent"
                );
                continue;
            }
            let validator = jsonschema::validator_for(&parameter["schema"])
                .context("invalid parameter schema")?;
            ensure!(
                validator.is_valid(value),
                "operation parameter violates schema"
            );
            if kind == "path" {
                let value = value.as_str().context("path parameter must be string")?;
                ensure!(
                    !value.is_empty()
                        && !value.contains('/')
                        && !value.contains("..")
                        && !value.contains('?')
                        && !value.contains('#')
                        && !value.contains('%'),
                    "path parameter cannot change routing"
                );
                rendered = rendered.replace(&format!("{{{name}}}"), value);
                used_path.insert(name.to_string());
            } else {
                let encoded = match value {
                    Value::String(s) => s.clone(),
                    Value::Number(n) => n.to_string(),
                    Value::Bool(b) => b.to_string(),
                    _ => anyhow::bail!("query parameter must be scalar"),
                };
                query.push((name.to_string(), encoded));
                used_query.insert(name.to_string());
            }
        }
        for (kind, allowed) in [("path", &used_path), ("query", &used_query)] {
            if let Some(values) = input[kind].as_object() {
                ensure!(
                    values.keys().all(|k| allowed.contains(k)),
                    "undeclared route/query parameter"
                )
            } else {
                ensure!(input[kind].is_null(), "parameter input must be object")
            }
        }
        ensure!(
            !rendered.contains('{')
                && !rendered.contains('}')
                && if self.identity {
                    rendered == "/auth/v2/users" || rendered.starts_with("/auth/v2/users/")
                } else {
                    rendered.starts_with("/v1/")
                },
            "unresolved or non-product operation path"
        );
        let body = &input["body"];
        let body_spec = &op["requestBody"]["content"]["application/json"]["schema"];
        if !body_spec.is_null() {
            if body.is_null() {
                ensure!(
                    op["requestBody"]["required"] != true,
                    "required JSON body absent"
                )
            } else {
                let mut schema = body_spec.clone();
                schema["components"] = self.document["components"].clone();
                let validator =
                    jsonschema::validator_for(&schema).context("invalid canonical body schema")?;
                ensure!(
                    validator.is_valid(body),
                    "request body violates canonical schema"
                );
            }
        } else {
            ensure!(body.is_null(), "undeclared JSON body")
        }
        let mut url = self.origin.clone();
        url.set_path(&rendered);
        let token = read_bearer(&self.token_file)?;
        let mut bearer = reqwest::header::HeaderValue::from_str(&format!("Bearer {token}"))?;
        bearer.set_sensitive(true);
        let mut request = self
            .client
            .request(method, url)
            .query(&query)
            .header(reqwest::header::AUTHORIZATION, bearer);
        if !body.is_null() {
            request = request.json(body);
        }
        let mut response = request
            .send()
            .await
            .map_err(|_| anyhow::anyhow!("product transport outcome unknown; no retry"))?;
        let status = response.status();
        ensure!(!status.is_redirection(), "product redirect refused");
        const MAX: usize = 2 * 1024 * 1024;
        ensure!(
            response.content_length().is_none_or(|n| n <= MAX as u64),
            "product response exceeds 2 MiB"
        );
        let mut bytes = Vec::new();
        while let Some(chunk) = response
            .chunk()
            .await
            .map_err(|_| anyhow::anyhow!("product response outcome unknown"))?
        {
            ensure!(
                chunk.len() <= MAX - bytes.len(),
                "product response exceeds 2 MiB"
            );
            bytes.extend_from_slice(&chunk);
        }
        let value: Value =
            serde_json::from_slice(&bytes).context("product response is not JSON")?;
        if !status.is_success() {
            let code = value["error"]["code"]
                .as_str()
                .filter(|s| {
                    s.len() <= 80 && s.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'_')
                })
                .unwrap_or("request_failed");
            anyhow::bail!(
                "product request failed HTTP {} code {}; response body not logged",
                status.as_u16(),
                code
            )
        }
        Ok(value)
    }
    pub fn from_file(path: &Path, service: &str) -> Result<Self> {
        Self::new(serde_json::from_slice(&std::fs::read(path)?)?, service)
    }
}

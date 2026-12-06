//! Customer TLS + scoped JSON API. No shell, Python, kubectl or exec auth.
use anyhow::{bail, ensure, Context, Result};
use base64::{engine::general_purpose::STANDARD, Engine};
use reqwest::{Client, Method, StatusCode};
use serde_json::Value;
use std::{path::Path, time::Duration};

#[derive(Clone)]
pub struct Kube {
    client: Client,
    server: String,
}
impl Kube {
    pub fn load(path: &Path, context: &str) -> Result<Self> {
        let bytes = std::fs::read(path).context("read customer kubeconfig")?;
        let v: Value = serde_yaml::from_slice(&bytes).context("parse customer kubeconfig")?;
        let select = |key: &str, name: &str| -> Result<&Value> {
            v[key]
                .as_array()
                .context("kubeconfig list absent")?
                .iter()
                .find(|x| x["name"] == name)
                .context("named kubeconfig entry absent")
        };
        let ctx = &select("contexts", context)?["context"];
        let cluster = &select(
            "clusters",
            ctx["cluster"].as_str().context("cluster name absent")?,
        )?["cluster"];
        ensure!(
            cluster["insecure-skip-tls-verify"] != true,
            "insecure TLS forbidden"
        );
        let server = cluster["server"]
            .as_str()
            .context("server absent")?
            .trim_end_matches('/')
            .to_string();
        let url = reqwest::Url::parse(&server)?;
        ensure!(
            url.scheme() == "https"
                && url.username().is_empty()
                && url.password().is_none()
                && url.query().is_none()
                && url.fragment().is_none()
                && (url.path().is_empty() || url.path() == "/"),
            "credential-free HTTPS origin required"
        );
        let ca = STANDARD.decode(
            cluster["certificate-authority-data"]
                .as_str()
                .context("embedded customer CA required")?,
        )?;
        let mut builder = Client::builder()
            .https_only(true)
            .tls_built_in_root_certs(false)
            .redirect(reqwest::redirect::Policy::none())
            .timeout(Duration::from_secs(10));
        let roots = reqwest::Certificate::from_pem_bundle(&ca)?;
        ensure!(!roots.is_empty(), "CA bundle empty");
        for root in roots {
            builder = builder.add_root_certificate(root);
        }
        let user = &select("users", ctx["user"].as_str().context("user name absent")?)?["user"];
        ensure!(
            user.get("exec").is_none() && user.get("auth-provider").is_none(),
            "executable or ambient auth providers forbidden"
        );
        if let Some(token) = user["token"].as_str() {
            ensure!(!token.is_empty(), "empty token");
            let mut h = reqwest::header::HeaderMap::new();
            let mut auth = reqwest::header::HeaderValue::from_str(&format!("Bearer {token}"))?;
            auth.set_sensitive(true);
            h.insert(reqwest::header::AUTHORIZATION, auth);
            builder = builder.default_headers(h);
        } else {
            let mut pem = STANDARD.decode(
                user["client-certificate-data"]
                    .as_str()
                    .context("embedded token or client certificate required")?,
            )?;
            pem.extend(
                STANDARD.decode(
                    user["client-key-data"]
                        .as_str()
                        .context("embedded client key required")?,
                )?,
            );
            builder = builder.identity(reqwest::Identity::from_pem(&pem)?);
        }
        Ok(Self {
            client: builder.build()?,
            server,
        })
    }
    pub async fn call(
        &self,
        method: Method,
        path: &str,
        body: Option<&Value>,
        query: &[(&str, &str)],
    ) -> Result<Option<Value>> {
        self.call_typed(method, path, body, query, None).await
    }
    pub async fn merge(
        &self,
        path: &str,
        body: &Value,
        query: &[(&str, &str)],
    ) -> Result<Option<Value>> {
        self.call_typed(
            Method::PATCH,
            path,
            Some(body),
            query,
            Some("application/merge-patch+json"),
        )
        .await
    }
    async fn call_typed(
        &self,
        method: Method,
        path: &str,
        body: Option<&Value>,
        query: &[(&str, &str)],
        override_type: Option<&str>,
    ) -> Result<Option<Value>> {
        ensure!(
            path.starts_with('/') && !path.contains("..") && !path.contains('?'),
            "invalid exact resource path"
        );
        let mut req = self
            .client
            .request(method.clone(), format!("{}{path}", self.server))
            .query(query);
        if let Some(v) = body {
            let content_type = if let Some(t) = override_type {
                t
            } else if method == Method::PATCH {
                "application/apply-patch+yaml"
            } else {
                "application/json"
            };
            req = req
                .body(serde_json::to_vec(v)?)
                .header("Content-Type", content_type);
        }
        let response = req
            .send()
            .await
            .map_err(|_| anyhow::anyhow!("Kubernetes transport outcome unknown"))?;
        let status = response.status();
        if status == StatusCode::NOT_FOUND && method == Method::GET {
            return Ok(None);
        }
        if !status.is_success() {
            let error: Value = response.json().await.unwrap_or(Value::Null);
            let reason = error["reason"].as_str().unwrap_or("unknown");
            let finite_reason = if [
                "Conflict",
                "Invalid",
                "Forbidden",
                "Unauthorized",
                "NotFound",
                "UnsupportedMediaType",
            ]
            .contains(&reason)
            {
                reason
            } else {
                "unknown"
            };
            let fields: Vec<_> = error["details"]["causes"]
                .as_array()
                .into_iter()
                .flatten()
                .filter_map(|c| c["field"].as_str())
                .filter(|s| {
                    s.len() < 128
                        && s.bytes()
                            .all(|c| c.is_ascii_alphanumeric() || b".:_-[]/".contains(&c))
                })
                .collect();
            bail!(
                "Kubernetes {} rejected HTTP{} reason={} fields={:?}",
                method,
                status.as_u16(),
                finite_reason,
                fields
            )
        }
        let value = response
            .json()
            .await
            .map_err(|_| anyhow::anyhow!("invalid Kubernetes JSON response"))?;
        Ok(Some(value))
    }
    pub async fn get(&self, path: &str) -> Result<Option<Value>> {
        self.call(Method::GET, path, None, &[]).await
    }
}

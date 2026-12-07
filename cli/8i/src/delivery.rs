//! RE8CH delivery is an adapter to the existing sole Cloud SSA writer.
//! This client never opens a Kubernetes connection or executes a subprocess.
use crate::{client::read_bearer, commitment};
use anyhow::{ensure, Context, Result};
use reqwest::{Client, Method, StatusCode};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{
    collections::BTreeMap,
    io::{Read, Seek, SeekFrom, Write},
    path::{Path, PathBuf},
    time::{Duration, Instant},
};

const REPO: &str = "8iops/agent-gitops";
const WORKFLOW: &str = "static-release.yml";
const CONTRACT: &str = "contracts/agent-runtime-exact-eighti-runtime.yaml";
const API: &str = "https://api.github.com";
const LIMIT: usize = 2 * 1024 * 1024;
fn sha(s: &str, n: usize) -> bool {
    s.len() == n
        && s.bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
        && s.bytes().any(|b| b != b'0')
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct Plan {
    repository: String,
    workflow: String,
    reference: String,
    contract: String,
    source_revision: String,
    contract_blob_sha: String,
    mode: String,
    reuse_digest: Option<String>,
    reuse_source_revision: Option<String>,
}
impl Plan {
    fn validate(&self) -> Result<()> {
        ensure!(
            self.repository == REPO
                && self.workflow == WORKFLOW
                && self.reference == "main"
                && self.contract == CONTRACT,
            "delivery target is not the fixed reviewed profile"
        );
        ensure!(
            sha(&self.source_revision, 40) && sha(&self.contract_blob_sha, 40),
            "invalid reviewed source identity"
        );
        ensure!(
            self.mode == "preflight" || self.mode == "apply",
            "unsupported delivery mode"
        );
        ensure!(
            self.reuse_digest.is_some() == self.reuse_source_revision.is_some(),
            "bundle digest and original source must be supplied together"
        );
        if let Some(d) = &self.reuse_digest {
            ensure!(
                d.strip_prefix("sha256:").is_some_and(|v| sha(v, 64))
                    && self
                        .reuse_source_revision
                        .as_ref()
                        .is_some_and(|s| sha(s, 40)),
                "invalid immutable bundle identity"
            );
        }
        ensure!(self.mode!="apply" || self.reuse_digest.is_some(),"apply requires an already published reviewed bundle; never rebuild the preflight artifact");
        Ok(())
    }
    pub fn digest(&self) -> Result<String> {
        Ok(commitment(&serde_json::to_value(self)?))
    }
}
#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct Receipt {
    plan: Plan,
    plan_digest: String,
    run_id: Option<u64>,
    run_attempt: u64,
    state: String,
    workflow_conclusion: Option<String>,
    application_verified: bool,
    business_verified: bool,
}

pub struct Delivery {
    client: Client,
    origin: String,
    credential: PathBuf,
}
impl Delivery {
    pub fn new(credential: PathBuf) -> Result<Self> {
        Self::at(API, credential, None)
    }
    fn at(origin: &str, credential: PathBuf, ca: Option<reqwest::Certificate>) -> Result<Self> {
        read_bearer(&credential)?;
        let mut b = Client::builder()
            .https_only(true)
            .redirect(reqwest::redirect::Policy::none())
            .retry(reqwest::retry::never())
            .timeout(Duration::from_secs(15))
            .user_agent("eighti-native-delivery/1");
        if let Some(ca) = ca {
            b = b.tls_built_in_root_certs(false).add_root_certificate(ca);
        }
        Ok(Self {
            client: b.build()?,
            origin: origin.into(),
            credential,
        })
    }
    async fn request(
        &self,
        method: Method,
        path: &str,
        body: Option<&Value>,
    ) -> Result<(StatusCode, Value)> {
        let token = read_bearer(&self.credential)?;
        let mut request = self
            .client
            .request(method, format!("{}{path}", self.origin))
            .bearer_auth(token)
            .header("Accept", "application/vnd.github+json")
            .header("X-GitHub-Api-Version", "2022-11-28");
        if let Some(body) = body {
            request = request.json(body);
        }
        let mut response = request.send().await.map_err(|_| {
            anyhow::anyhow!("delivery transport outcome unknown; no automatic retry")
        })?;
        let status = response.status();
        ensure!(!status.is_redirection(), "delivery redirect refused");
        ensure!(
            response.content_length().is_none_or(|n| n <= LIMIT as u64),
            "delivery response exceeds budget"
        );
        let mut bytes = Vec::new();
        while let Some(c) = response
            .chunk()
            .await
            .map_err(|_| anyhow::anyhow!("delivery response outcome unknown"))?
        {
            ensure!(
                c.len() <= LIMIT - bytes.len(),
                "delivery response exceeds budget"
            );
            bytes.extend_from_slice(&c);
        }
        ensure!(
            status.is_success(),
            "delivery API rejected HTTP {}; provider body not logged",
            status.as_u16()
        );
        if bytes.is_empty() {
            return Ok((status, Value::Null));
        }
        Ok((
            status,
            serde_json::from_slice(&bytes).context("invalid delivery JSON response")?,
        ))
    }
    async fn source(&self) -> Result<(String, String)> {
        let (_, head) = self
            .request(
                Method::GET,
                &format!("/repos/{REPO}/git/ref/heads/main"),
                None,
            )
            .await?;
        let source = head["object"]["sha"]
            .as_str()
            .context("main source absent")?
            .to_string();
        ensure!(sha(&source, 40), "invalid main source");
        let (_, file) = self
            .request(
                Method::GET,
                &format!("/repos/{REPO}/contents/{CONTRACT}?ref={source}"),
                None,
            )
            .await?;
        ensure!(
            file["type"] == "file" && file["path"] == CONTRACT,
            "exact reviewed contract absent"
        );
        let blob = file["sha"]
            .as_str()
            .context("contract blob identity absent")?
            .to_string();
        ensure!(sha(&blob, 40), "invalid contract identity");
        Ok((source, blob))
    }
    pub async fn plan(
        &self,
        mode: &str,
        reuse_digest: Option<String>,
        reuse_source_revision: Option<String>,
    ) -> Result<Plan> {
        ensure!(
            mode == "preflight" || mode == "apply",
            "unsupported delivery mode"
        );
        let (source_revision, contract_blob_sha) = self.source().await?;
        let p = Plan {
            repository: REPO.into(),
            workflow: WORKFLOW.into(),
            reference: "main".into(),
            contract: CONTRACT.into(),
            source_revision,
            contract_blob_sha,
            mode: mode.into(),
            reuse_digest,
            reuse_source_revision,
        };
        p.validate()?;
        Ok(p)
    }
    pub async fn dispatch(
        &self,
        plan: Plan,
        expected: &str,
        approve: bool,
        path: &Path,
    ) -> Result<Receipt> {
        use std::os::unix::fs::OpenOptionsExt;
        plan.validate()?;
        ensure!(plan.digest()? == expected, "approved delivery plan differs");
        ensure!(
            plan.mode != "apply" || approve,
            "explicit --approve required for delivery apply"
        );
        let (source, blob) = self.source().await?;
        ensure!(
            source == plan.source_revision && blob == plan.contract_blob_sha,
            "main source changed; create and review a new plan"
        );
        // A new path is consumed BEFORE dispatch; crash/lost response cannot authorize
        // this invocation to POST again. The receipt contains no credential bytes.
        let mut file = std::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o600)
            .open(path)
            .map_err(|_| {
                anyhow::anyhow!(
                    "delivery receipt already exists or cannot be reserved; inspect before retry"
                )
            })?;
        let mut receipt = Receipt {
            plan: plan.clone(),
            plan_digest: expected.into(),
            run_id: None,
            run_attempt: 1,
            state: "DispatchUnknown".into(),
            workflow_conclusion: None,
            application_verified: false,
            business_verified: false,
        };
        persist(&mut file, &receipt)?;
        // A file fsync does not durably create its directory entry. Reserve the
        // consumed path across host crashes before sending any dispatch.
        let parent = path
            .parent()
            .filter(|p| !p.as_os_str().is_empty())
            .unwrap_or(Path::new("."));
        std::fs::File::open(parent)?.sync_all()?;
        let apply = plan.mode == "apply";
        let body = json!({"ref":"main","return_run_details":true,"inputs":{"contract":CONTRACT,"mode":"publish","dry_run":(!apply).to_string(),"execute":apply.to_string(),"force_takeover":"false","force_object":"","force_objects":"","inspect_native_auth":"false","reset_blocked":"false","expected_source_commit":plan.source_revision,"reuse_digest":plan.reuse_digest.unwrap_or_default(),"reuse_source_commit":plan.reuse_source_revision.unwrap_or_default()}});
        let (status, run) = self
            .request(
                Method::POST,
                &format!("/repos/{REPO}/actions/workflows/{WORKFLOW}/dispatches"),
                Some(&body),
            )
            .await?;
        ensure!(
            status == StatusCode::OK,
            "dispatch outcome unknown: no exact run receipt; never resend automatically"
        );
        let id = run["workflow_run_id"]
            .as_u64()
            .filter(|n| *n > 0)
            .context("dispatch outcome unknown: run ID absent")?;
        ensure!(
            run["run_url"] == format!("{API}/repos/{REPO}/actions/runs/{id}")
                && run["html_url"] == format!("https://github.com/{REPO}/actions/runs/{id}"),
            "dispatch outcome unknown: unexpected run identity"
        );
        receipt.run_id = Some(id);
        receipt.state = "Accepted".into();
        persist(&mut file, &receipt)?;
        Ok(receipt)
    }
    pub async fn status(&self, receipt: &Receipt) -> Result<Value> {
        receipt.plan.validate()?;
        ensure!(
            receipt.plan.digest()? == receipt.plan_digest && receipt.run_attempt == 1,
            "delivery receipt identity differs"
        );
        let id = receipt
            .run_id
            .context("dispatch outcome unknown: no run ID; do not redispatch")?;
        let (_, run) = self
            .request(
                Method::GET,
                &format!("/repos/{REPO}/actions/runs/{id}"),
                None,
            )
            .await?;
        ensure!(
            run["id"] == id
                && run["repository"]["full_name"] == REPO
                && run["head_repository"]["full_name"] == REPO
                && run["path"] == format!(".github/workflows/{WORKFLOW}")
                && run["head_branch"] == "main"
                && run["event"] == "workflow_dispatch"
                && run["head_sha"] == receipt.plan.source_revision
                && run["run_attempt"] == 1,
            "run source/workflow/attempt binding differs; result unverified"
        );
        let terminal = run["status"] == "completed";
        if terminal {
            ensure!(
                run["conclusion"].as_str().is_some_and(|s| [
                    "success",
                    "failure",
                    "neutral",
                    "cancelled",
                    "skipped",
                    "timed_out",
                    "action_required",
                    "stale",
                    "startup_failure"
                ]
                .contains(&s)),
                "terminal workflow conclusion is not recognized; result unverified"
            );
        }

        let state = if !terminal {
            "Running"
        } else if run["conclusion"] == "success" {
            "WorkflowSucceeded"
        } else {
            "WorkflowFailed"
        };
        Ok(
            json!({"state":state,"terminal":terminal,"repository":REPO,"workflow":WORKFLOW,"sourceRevision":receipt.plan.source_revision,"contract":CONTRACT,"planDigest":receipt.plan_digest,"runId":id,"runAttempt":1,"workflowConclusion":run["conclusion"],"workflowURL":format!("https://github.com/{REPO}/actions/runs/{id}"),"applicationVerified":false,"businessVerified":false,"readbackRequired":"Workflow receipt only; service readiness and authenticated customer acceptance require independent runtime evidence"}),
        )
    }
    pub async fn wait(&self, receipt: &Receipt, timeout: Duration) -> Result<Value> {
        ensure!(
            !timeout.is_zero() && timeout <= Duration::from_secs(900),
            "delivery wait budget must be 1..900 seconds"
        );
        let start = Instant::now();
        loop {
            let remaining = timeout.saturating_sub(start.elapsed());
            ensure!(!remaining.is_zero(), "delivery observation budget exhausted; resume status with the same receipt, never redispatch");
            let result = tokio::time::timeout(remaining,self.status(receipt)).await.map_err(|_|anyhow::anyhow!("delivery observation budget exhausted; resume status with the same receipt, never redispatch"))??;
            if result["terminal"] == true {
                return Ok(result);
            };
            ensure!(start.elapsed()<timeout,"delivery observation budget exhausted; resume status with the same receipt, never redispatch");
            tokio::time::sleep(Duration::from_secs(2).min(timeout.saturating_sub(start.elapsed())))
                .await;
        }
    }
}
fn persist(file: &mut std::fs::File, receipt: &Receipt) -> Result<()> {
    let bytes = serde_json::to_vec_pretty(receipt)?;
    file.seek(SeekFrom::Start(0))?;
    file.write_all(&bytes)?;
    file.set_len(bytes.len() as u64)?;
    file.sync_all()?;
    Ok(())
}
fn read_receipt(path: &Path) -> Result<Receipt> {
    use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
    let file = std::fs::OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW)
        .open(path)?;
    let m = file.metadata()?;
    ensure!(
        m.is_file()
            && m.mode() & 0o777 == 0o600
            && m.uid() == unsafe { libc::geteuid() }
            && m.len() <= 65536,
        "delivery receipt must be caller-owned 0600 bounded file"
    );
    let mut raw = String::new();
    file.take(65537).read_to_string(&mut raw)?;
    Ok(serde_json::from_str(&raw)?)
}
pub async fn cli(flags: &BTreeMap<String, String>) -> Result<Value> {
    let allowed = [
        "--action",
        "--mode",
        "--credential-file",
        "--reuse-digest",
        "--reuse-source",
        "--plan",
        "--receipt",
        "--expect-plan",
        "--approve",
        "--timeout-seconds",
    ];
    ensure!(
        flags.keys().all(|k| allowed.contains(&k.as_str())),
        "unrecognized delivery option"
    );
    let required = |k: &str| flags.get(k).context("required delivery option absent");
    let c = Delivery::new(PathBuf::from(required("--credential-file")?))?;
    match required("--action")?.as_str() {
        "plan" => {
            let p = c
                .plan(
                    required("--mode")?,
                    flags.get("--reuse-digest").cloned(),
                    flags.get("--reuse-source").cloned(),
                )
                .await?;
            Ok(json!({"planDigest":p.digest()?,"plan":p}))
        }
        mode @ ("preflight" | "apply") => {
            let input: Value = serde_json::from_slice(&std::fs::read(required("--plan")?)?)?;
            let p: Plan = serde_json::from_value(input.get("plan").unwrap_or(&input).clone())?;
            ensure!(p.mode == mode, "delivery command and plan mode differ");
            Ok(serde_json::to_value(
                c.dispatch(
                    p,
                    required("--expect-plan")?,
                    flags.contains_key("--approve"),
                    Path::new(required("--receipt")?),
                )
                .await?,
            )?)
        }
        "status" | "wait" => {
            let r = read_receipt(Path::new(required("--receipt")?))?;
            if required("--action")? == "wait" {
                let seconds = flags
                    .get("--timeout-seconds")
                    .map(|v| v.parse())
                    .transpose()?
                    .unwrap_or(300);
                c.wait(&r, Duration::from_secs(seconds)).await
            } else {
                c.status(&r).await
            }
        }
        _ => anyhow::bail!("unsupported fixed delivery action"),
    }
}

#[cfg(test)]
#[path = "delivery_tests.rs"]
mod tests;

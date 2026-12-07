//! UID-bound customer installation state machine. No implicit adoption or replay.
use crate::{commitment, kube::Kube};
use anyhow::{bail, ensure, Context, Result};
use reqwest::Method;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{collections::BTreeSet, time::Instant};
use uuid::Uuid;

// Preserve revoked identities before a later explicitly approved installation.
fn archive_revocation(state: &mut Value) -> Result<()> {
    let snapshot = json!({"uids":state["uids"],"objectsDigest":state["objectsDigest"],"componentOwners":state["componentOwners"]});
    if state.get("revocations").is_none() {
        state["revocations"] = json!([]);
    }
    let history = state["revocations"]
        .as_array_mut()
        .context("invalid revocation history")?;
    if history.last() != Some(&snapshot) {
        history.push(snapshot);
    }
    Ok(())
}

#[derive(Clone, Deserialize, Serialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct Target {
    pub namespace: String,
    #[serde(rename = "namespaceUID")]
    pub namespace_uid: String,
    #[serde(rename = "clusterUID")]
    pub cluster_uid: String,
    pub record_name: String,
    #[serde(rename = "recordUID")]
    pub record_uid: String,
    pub lease_name: String,
    #[serde(rename = "leaseUID")]
    pub lease_uid: String,
    pub installation_id: String,
    /// Optional customer invitation commitment; never a substitute for API authorization.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub grant_digest: Option<String>,
}
pub struct Installer {
    pub api: Kube,
    pub target: Target,
    pub package: Value,
    pub lock: Value,
    holder: String,
    acquired: Option<Instant>,
}
fn safe_name(s: &str) -> bool {
    !s.is_empty()
        && s.len() <= 253
        && s.bytes()
            .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'-' || c == b'.')
        && s.as_bytes()[0].is_ascii_alphanumeric()
}
fn text<'a>(v: &'a Value, k: &str) -> Result<&'a str> {
    v[k].as_str().context("required string field absent")
}
fn api_kind(kind: &str) -> Result<(&'static str, &'static str)> {
    Ok(match kind {
        "Deployment" => ("/apis/apps/v1", "deployments"),
        "StatefulSet" => ("/apis/apps/v1", "statefulsets"),
        "CronJob" => ("/apis/batch/v1", "cronjobs"),
        "Service" => ("/api/v1", "services"),
        "HTTPRoute" => ("/apis/gateway.networking.k8s.io/v1", "httproutes"),
        "TCPRoute" => ("/apis/gateway.networking.k8s.io/v1alpha2", "tcproutes"),
        "Ingress" => ("/apis/networking.k8s.io/v1", "ingresses"),
        _ => bail!("unsupported product runtime kind"),
    })
}
fn path(kind: &str, ns: &str, name: Option<&str>) -> Result<String> {
    let (api, plural) = api_kind(kind)?;
    Ok(format!(
        "{api}/namespaces/{ns}/{plural}{}",
        name.map(|n| format!("/{n}")).unwrap_or_default()
    ))
}
fn declared(live: &Value, wanted: &Value) -> bool {
    match wanted {
        Value::Object(map) => live.as_object().is_some_and(|l| {
            map.iter()
                .all(|(k, v)| l.get(k).is_some_and(|x| declared(x, v)))
        }),
        Value::Array(a) => live
            .as_array()
            .is_some_and(|b| a.len() == b.len() && a.iter().zip(b).all(|(x, y)| declared(y, x))),
        _ => live == wanted,
    }
}
fn owned_patch(old: &Value, new: &Value) -> Value {
    match (old, new) {
        (Value::Object(a), Value::Object(b)) => {
            let mut out = serde_json::Map::new();
            for k in a.keys() {
                if !b.contains_key(k) {
                    out.insert(k.clone(), Value::Null);
                }
            }
            for (k, v) in b {
                if a.get(k) != Some(v) {
                    out.insert(k.clone(), owned_patch(a.get(k).unwrap_or(&Value::Null), v));
                }
            }
            Value::Object(out)
        }
        _ => new.clone(),
    }
}
fn own_spec_only(live: &Value) -> Result<()> {
    ensure!(
        !live["metadata"]["managedFields"]
            .as_array()
            .into_iter()
            .flatten()
            .any(|m| m["manager"] != "8i-product-controller" && !m["fieldsV1"]["f:spec"].is_null()),
        "external spec owner blocks conditional update"
    );
    Ok(())
}
impl Installer {
    pub fn new(api: Kube, target: Target, package: Value, lock: Value) -> Result<Self> {
        for v in [
            &target.namespace,
            &target.record_name,
            &target.lease_name,
            &target.installation_id,
        ] {
            ensure!(safe_name(v), "invalid customer resource name")
        }
        for v in [
            &target.namespace_uid,
            &target.cluster_uid,
            &target.record_uid,
            &target.lease_uid,
        ] {
            ensure!(!v.is_empty(), "pinned customer UID required")
        }
        Ok(Self {
            api,
            target,
            package,
            lock,
            holder: format!("8i:{}", Uuid::new_v4()),
            acquired: None,
        })
    }
    fn record_path(&self) -> String {
        format!(
            "/api/v1/namespaces/{}/configmaps/{}",
            self.target.namespace, self.target.record_name
        )
    }
    fn lease_path(&self) -> String {
        format!(
            "/apis/coordination.k8s.io/v1/namespaces/{}/leases/{}",
            self.target.namespace, self.target.lease_name
        )
    }
    async fn target_check(&self) -> Result<()> {
        for (name, uid) in [
            ("kube-system", &self.target.cluster_uid),
            (&self.target.namespace, &self.target.namespace_uid),
        ] {
            let ns = self
                .api
                .get(&format!("/api/v1/namespaces/{name}"))
                .await?
                .context("customer namespace absent")?;
            ensure!(ns["metadata"]["uid"] == *uid, "customer target UID changed");
        }
        Ok(())
    }
    async fn record(&self) -> Result<Value> {
        let r = self
            .api
            .get(&self.record_path())
            .await?
            .context("precreated installation record absent")?;
        ensure!(
            r["metadata"]["uid"] == self.target.record_uid,
            "installation record UID changed"
        );
        Ok(r)
    }
    fn state(&self, record: &Value) -> Result<Value> {
        let state = if let Some(raw) = record["data"]["installation.json"].as_str() {
            serde_json::from_str(raw).context("malformed installation state")?
        } else {
            json!({"installationId":self.target.installation_id,"clusterUID":self.target.cluster_uid,"namespaceUID":self.target.namespace_uid,"uids":{},"phase":"New"})
        };
        ensure!(
            state["installationId"] == self.target.installation_id
                && state["clusterUID"] == self.target.cluster_uid
                && state["namespaceUID"] == self.target.namespace_uid,
            "foreign installation state"
        );
        Ok(state)
    }
    fn validate(&self) -> Result<()> {
        let install = &self.package["installation"];
        ensure!(
            install["activationPermitted"] == true,
            "unqualified package"
        );
        ensure!(
            !self.lock["runtimeArtifact"].is_null(),
            "independent runtime artifact is not qualified"
        );
        if self.lock["schemaVersion"] == 2 {
            let selected = self.package["binding"]["spec"]["installationProfile"]
                .as_str()
                .context("explicit installation profile required")?;
            ensure!(
                selected == "core" && install["installationProfile"] == selected,
                "optional feature profile remains closed"
            );
            let profile = &self.lock["installationProfiles"][selected];
            if self.package["binding"]["spec"]
                .get("integration")
                .is_some_and(|v| !v.is_null())
            {
                ensure!(
                    self.lock["runtimeInterface"]["custodySnapshotVersion"] == 1,
                    "integration requires a qualified custody snapshot runtime"
                );
            }

            let platform_value = &self.package["binding"]["spec"]["targetPlatform"];
            let platform = if platform_value.is_null() {
                "linux/amd64"
            } else {
                platform_value
                    .as_str()
                    .context("target platform must be a string")?
            };
            ensure!(
                ["linux/amd64", "linux/arm64"].contains(&platform),
                "unreviewed runtime target platform"
            );
            let supported = profile["supportedPlatforms"]
                .as_array()
                .context("qualified platform list absent")?;
            ensure!(
                !supported.is_empty()
                    && supported.iter().all(|p| p.as_str().is_some_and(|p| [
                        "linux/amd64",
                        "linux/arm64"
                    ]
                    .contains(&p)))
                    && supported
                        .iter()
                        .collect::<std::collections::HashSet<_>>()
                        .len()
                        == supported.len()
                    && supported.iter().any(|p| p == platform),
                "runtime target platform is not qualified"
            );
            if let Some(scope) = self.lock.get("candidateTarget") {
                ensure!(
                    scope["stage"] == "isolated-platform-acceptance"
                        && scope["clusterUID"] == self.target.cluster_uid
                        && scope["namespaceUID"] == self.target.namespace_uid
                        && scope["namespace"] == self.target.namespace,
                    "candidate lock is restricted to its exact isolated customer target"
                );
            }

            ensure!(
                profile["installPermitted"] == true
                    && profile["qualificationGaps"]
                        .as_array()
                        .is_some_and(|g| g.is_empty())
                    && profile["postInstallAcceptanceRequired"] == true,
                "core installation profile not qualified"
            );
            ensure!(
                install["businessVerified"] == false
                    && install["postInstallAcceptanceRequired"] == true,
                "installation cannot claim completed customer acceptance"
            );
            let proof = &self.lock["artifactVerification"];
            ensure!(
                proof["verified"] == true
                    && proof["sourceRevision"] == self.lock["runtimeArtifact"]["sourceRevision"]
                    && proof["subjectDigest"].as_str()
                        == self.lock["runtimeArtifact"]["image"]
                            .as_str()
                            .and_then(|s| s.split('@').nth(1)),
                "artifact provenance qualification differs"
            );
            ensure!(
                self.objects()?.len() == 2
                    && self
                        .objects()?
                        .iter()
                        .filter(|o| o["kind"] == "Deployment")
                        .count()
                        == 1
                    && self
                        .objects()?
                        .iter()
                        .filter(|o| o["kind"] == "Service")
                        .count()
                        == 1
                    && install["componentOwners"]
                        .as_object()
                        .is_some_and(|m| m.len() == 2 && m.values().all(|o| o == "8i-runtime")),
                "core profile cannot install optional components"
            );
            ensure!(
                self.package["binding"]["spec"]["components"]
                    .as_array()
                    .is_none_or(|a| a.is_empty()),
                "core profile cannot install optional components"
            );
            for o in self.objects()? {
                if o["kind"] == "Deployment" {
                    ensure!(
                        o["spec"]["template"]["spec"]["nodeSelector"]
                            == json!({"kubernetes.io/arch":platform.strip_prefix("linux/").context("invalid target platform")?}),
                        "runtime selector differs from the reviewed target platform"
                    );
                }
            }
        } else {
            ensure!(
                self.lock["schemaVersion"].is_null() || self.lock["schemaVersion"] == 1,
                "unsupported runtime lock schema version"
            );
            ensure!(
                self.lock["qualificationGaps"]
                    .as_array()
                    .is_some_and(|a| a.is_empty()),
                "legacy runtime artifact is not qualified"
            );
        }
        ensure!(
            self.lock["runtimeArtifact"] == install["runtimeArtifact"],
            "runtime artifact lock mismatch"
        );
        if let Some(digest) = &self.target.grant_digest {
            ensure!(
                digest.strip_prefix("sha256:").is_some_and(|v| v.len() == 64
                    && v.bytes()
                        .all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))),
                "invalid customer grant commitment"
            );
        }
        let image = text(&self.lock["runtimeArtifact"], "image")?;
        ensure!(
            image.contains("@sha256:") && !image.contains("tenant-mcp"),
            "shared host runtime forbidden"
        );
        ensure!(
            install["objectsDigest"] == commitment(&self.package["objects"]),
            "render digest differs"
        );
        ensure!(
            install["bindingDigest"] == commitment(&self.package["binding"]),
            "binding digest differs"
        );
        ensure!(
            install["installationId"] == self.target.installation_id,
            "installation binding differs"
        );
        let target_digest = format!(
            "sha256:{}",
            hex::encode(sha2::Sha256::digest(self.target.cluster_uid.as_bytes()))
        );
        ensure!(
            install["target"]["clusterIdentityDigest"] == target_digest,
            "cluster commitment differs"
        );
        let mut ids = BTreeSet::new();
        for o in self.objects()? {
            let kind = text(o, "kind")?;
            api_kind(kind)?;
            let n = text(&o["metadata"], "name")?;
            ensure!(
                safe_name(n) && o["metadata"]["namespace"] == self.target.namespace,
                "object scope differs"
            );
            ensure!(
                ![
                    "tenant-api",
                    "admin-api",
                    "tenant-control-controller",
                    "tenant-provider-reconciler",
                    "postgresql-provider"
                ]
                .contains(&n),
                "host control object forbidden"
            );
            let id = format!("{kind}/{n}");
            ensure!(ids.insert(id.clone()), "duplicate identity");
            ensure!(
                install["componentOwners"][&id].as_str().is_some_and(|v| [
                    "8i-runtime",
                    "stalwart",
                    "agenttown"
                ]
                .contains(&v)),
                "component owner absent"
            );
            if kind == "Service" {
                ensure!(
                    o["spec"]["type"].as_str().unwrap_or("ClusterIP") == "ClusterIP",
                    "external service forbidden"
                )
            }
            if ["Deployment", "StatefulSet", "CronJob"].contains(&kind) {
                let work = if kind == "CronJob" {
                    &o["spec"]["jobTemplate"]["spec"]
                } else {
                    &o["spec"]
                };
                let pod = &work["template"]["spec"];
                ensure!(
                    pod["automountServiceAccountToken"] == false,
                    "ambient workload token forbidden"
                );
                for k in ["hostNetwork", "hostPID", "hostIPC"] {
                    ensure!(pod[k] != true, "host namespace forbidden")
                }
                ensure!(
                    pod["serviceAccountName"].is_null(),
                    "customer service account not delegated"
                );
                ensure!(
                    o["spec"]["volumeClaimTemplates"].is_null(),
                    "implicit data allocation forbidden"
                );
                for vol in pod["volumes"].as_array().into_iter().flatten() {
                    ensure!(vol["hostPath"].is_null(), "hostPath forbidden")
                }
                for c in pod["containers"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .chain(pod["initContainers"].as_array().into_iter().flatten())
                {
                    ensure!(
                        text(c, "image")?.contains("@sha256:")
                            && c["securityContext"]["privileged"] != true,
                        "immutable unprivileged image required"
                    );
                }
            }
        }
        let base = format!("i8-{}", self.target.installation_id);
        ensure!(
            ids.contains(&format!("Deployment/{base}")) && ids.contains(&format!("Service/{base}")),
            "product core incomplete"
        );
        Ok(())
    }
    fn objects(&self) -> Result<&Vec<Value>> {
        self.package["objects"]
            .as_array()
            .context("objects array required")
    }
    pub async fn status(&self) -> Result<Value> {
        self.target_check().await?;
        let record = self.record().await?;
        let state = self.state(&record)?;
        let mut found = vec![];
        for (key, uid) in state["uids"].as_object().into_iter().flatten() {
            let (kind, name) = key.split_once('/').context("invalid saved inventory")?;
            ensure!(
                safe_name(name) && state["componentOwners"][key].is_string(),
                "saved inventory escapes scope"
            );
            let live = self
                .api
                .get(&path(kind, &self.target.namespace, Some(name))?)
                .await?;
            let status = match &live {
                None => "Absent",
                Some(v) if v["metadata"]["uid"] == *uid => "Present",
                _ => "UIDChanged",
            };
            found.push(json!({"resource":key,"status":status,"workloadStatus":live.as_ref().map(|v|&v["status"])}));
        }
        Ok(
            json!({"phase":state["phase"],"runtimeReceipt":state["runtimeReceipt"],"observations":found,"businessVerified":false,"mutated":false}),
        )
    }
    pub async fn plan(&self, action: &str) -> Result<Value> {
        ensure!(
            ["install", "reconcile", "revoke"].contains(&action),
            "invalid plan action"
        );
        self.validate()?;
        self.target_check().await?;
        let record = self.record().await?;
        let state = self.state(&record)?;
        ensure!(
            state["phase"] != "OutcomeUnknown" && state["phase"] != "Pending",
            "uncertain prior effect: status only; explicit recovery required"
        );
        let expected_ids: BTreeSet<String> = self
            .objects()?
            .iter()
            .map(|o| {
                format!(
                    "{}/{}",
                    o["kind"].as_str().unwrap_or(""),
                    o["metadata"]["name"].as_str().unwrap_or("")
                )
            })
            .collect();
        let recorded_ids: BTreeSet<String> = state["uids"]
            .as_object()
            .into_iter()
            .flatten()
            .map(|(k, _)| k.clone())
            .collect();
        ensure!(
            recorded_ids.is_empty() || recorded_ids == expected_ids,
            "inventory change requires separate reviewed migration"
        );
        let mut snapshot = vec![];
        for o in self.objects()? {
            let kind = text(o, "kind")?;
            let name = text(&o["metadata"], "name")?;
            let id = format!("{kind}/{name}");
            let live = self
                .api
                .get(&path(kind, &self.target.namespace, Some(name))?)
                .await?;
            let expected = &state["uids"][&id];
            match &live {
                Some(v) if !expected.is_null() => ensure!(
                    v["metadata"]["uid"] == *expected,
                    "recorded resource UID changed"
                ),
                Some(v) => {
                    let h = &self.package["installation"]["reviewedHandoffs"][&id];
                    ensure!(
                        v["metadata"]["uid"] == h["expectedUID"]
                            && commitment(&v["spec"]) == h["expectedSpecSha256"],
                        "existing object lacks exact approved handoff"
                    )
                }
                None if !expected.is_null() => ensure!(
                    state["phase"] == "Revoked" && ["install", "revoke"].contains(&action),
                    "recorded resource missing"
                ),
                _ => {}
            }
            snapshot.push(json!({"identity":id,"uid":live.as_ref().map(|v|&v["metadata"]["uid"]),"resourceVersion":live.as_ref().map(|v|&v["metadata"]["resourceVersion"]),"specSha256":live.as_ref().map(|v|commitment(&v["spec"]))}));
        }
        Ok(
            json!({"action":action,"target":self.target,"packageDigest":commitment(&self.package),"recordUID":self.target.record_uid,"recordVersion":record["metadata"]["resourceVersion"],"objects":snapshot,"dataDisposition":"retain"}),
        )
    }
    async fn acquire(&mut self) -> Result<()> {
        let mut lease = self
            .api
            .get(&self.lease_path())
            .await?
            .context("precreated lease absent")?;
        ensure!(
            lease["metadata"]["uid"] == self.target.lease_uid
                && lease["metadata"]["annotations"]["products.8iops.com/target-uid"]
                    == self.target.cluster_uid,
            "lease target changed"
        );
        ensure!(
            lease["spec"]["holderIdentity"]
                .as_str()
                .unwrap_or("")
                .is_empty(),
            "lease held; no automatic timeout takeover"
        );
        lease["spec"]["holderIdentity"] = json!(self.holder);
        lease["spec"]["leaseDurationSeconds"] = json!(60);
        self.api
            .call(Method::PUT, &self.lease_path(), Some(&lease), &[])
            .await?;
        self.acquired = Some(Instant::now());
        Ok(())
    }
    async fn fence(&self) -> Result<()> {
        ensure!(
            self.acquired.is_some_and(|t| t.elapsed().as_secs() < 40),
            "lease budget exhausted"
        );
        self.target_check().await?;
        let lease = self
            .api
            .get(&self.lease_path())
            .await?
            .context("lease absent")?;
        ensure!(
            lease["metadata"]["uid"] == self.target.lease_uid
                && lease["spec"]["holderIdentity"] == self.holder,
            "lease lost"
        );
        Ok(())
    }
    async fn save(&self, record: &mut Value, state: &Value) -> Result<()> {
        self.fence().await?;
        let now = self.record().await?;
        ensure!(
            now["metadata"]["resourceVersion"] == record["metadata"]["resourceVersion"],
            "state CAS changed"
        );
        record["data"]["installation.json"] = json!(serde_json::to_string(state)?);
        *record = self
            .api
            .call(Method::PUT, &self.record_path(), Some(record), &[])
            .await?
            .context("state response absent")?;
        Ok(())
    }
    pub async fn execute(&mut self, action: &str, approved_plan: &str) -> Result<Value> {
        let before = self.plan(action).await?;
        ensure!(
            commitment(&before) == approved_plan,
            "plan changed or not approved"
        );
        self.acquire().await?;
        let fresh = self.plan(action).await?;
        ensure!(
            commitment(&fresh) == approved_plan,
            "approved observations changed"
        );
        let mut record = self.record().await?;
        let mut state = self.state(&record)?;
        // The invoking revoke package is not evidence of the installed artifact.
        let prior_receipt = state["runtimeReceipt"].clone();
        if action == "install" && state["phase"] == "Revoked" {
            archive_revocation(&mut state)?;
        }
        if action != "revoke" {
            state["componentOwners"] = self.package["installation"]["componentOwners"].clone();
            state["retainedReferences"] =
                self.package["installation"]["retainedReferences"].clone();
        }
        let objects = self.objects()?.clone();
        for mut obj in objects {
            let kind = text(&obj, "kind")?.to_string();
            let name = text(&obj["metadata"], "name")?.to_string();
            let key = format!("{kind}/{name}");
            let resource = path(&kind, &self.target.namespace, Some(&name))?;
            self.fence().await?;
            let live = self.api.get(&resource).await?;
            if action == "revoke" && state["phase"] == "Revoked" && live.is_none() {
                continue;
            }
            let approved = before["objects"]
                .as_array()
                .context("plan snapshot missing")?
                .iter()
                .find(|x| x["identity"] == key)
                .context("approved resource absent")?;
            match &live {
                Some(v) => ensure!(
                    approved["uid"] == v["metadata"]["uid"]
                        && approved["specSha256"] == commitment(&v["spec"]),
                    "resource changed after approval; no adoption"
                ),
                None => ensure!(approved["uid"].is_null(), "approved resource disappeared"),
            }
            let uid = live.as_ref().map(|v| v["metadata"]["uid"].clone());
            let created_by_us = state["origins"][&key] == "Created";
            if created_by_us {
                if let Some(v) = &live {
                    own_spec_only(v)?;
                    ensure!(
                        declared(&v["spec"], &state["ownedSpecs"][&key]),
                        "owned baseline drift"
                    );
                }
            }
            state["phase"] = json!("OutcomeUnknown");
            state["pending"] = json!({"action":action,"resource":key,"approvedSpecSha256":approved["specSha256"],"desiredSpecSha256":commitment(&obj["spec"])});
            self.save(&mut record, &state).await?;
            self.fence().await?;
            // The durable pending write/lease checks can overlap status updates.
            // Refresh RV immediately before the effect, but accept no material drift.
            let live = self.api.get(&resource).await?;
            match &live {
                Some(v) => ensure!(
                    approved["uid"] == v["metadata"]["uid"]
                        && approved["specSha256"] == commitment(&v["spec"]),
                    "resource material identity changed before effect"
                ),
                None => ensure!(
                    approved["uid"].is_null(),
                    "resource disappeared before effect"
                ),
            }
            if action == "revoke" {
                if let Some(current) = live {
                    if kind == "StatefulSet" || kind == "CronJob" {
                        let field = if kind == "CronJob" {
                            "suspend"
                        } else {
                            "replicas"
                        };
                        let value = if kind == "CronJob" {
                            json!(true)
                        } else {
                            json!(0)
                        };
                        let change = json!({"metadata":{"uid":current["metadata"]["uid"],"resourceVersion":current["metadata"]["resourceVersion"]},"spec":{field:value}});
                        self.api
                            .merge(
                                &resource,
                                &change,
                                &[("fieldManager", "8i-product-controller"), ("dryRun", "All")],
                            )
                            .await?;
                        self.fence().await?;
                        self.api
                            .merge(
                                &resource,
                                &change,
                                &[("fieldManager", "8i-product-controller")],
                            )
                            .await?;
                        let after = self
                            .api
                            .get(&resource)
                            .await?
                            .context("retained workload absent")?;
                        let mut expected = current["spec"].clone();
                        expected[field] = value.clone();
                        ensure!(after["spec"] == expected, "stop changed non-target fields");
                        ensure!(
                            after["metadata"]["uid"] == current["metadata"]["uid"],
                            "retained UID changed"
                        );
                        ensure!(
                            if kind == "CronJob" {
                                after["spec"]["suspend"] == true
                            } else {
                                after["spec"]["replicas"] == 0
                            },
                            "workload not stopped"
                        );
                        // This controller's verified stop becomes its next owned baseline.
                        state["ownedSpecs"][&key][field] = value;
                    } else {
                        let options = json!({"apiVersion":"v1","kind":"DeleteOptions","preconditions":{"uid":current["metadata"]["uid"],"resourceVersion":current["metadata"]["resourceVersion"]}});
                        self.api
                            .call(Method::DELETE, &resource, Some(&options), &[])
                            .await?;
                        let mut absent = false;
                        for _ in 0..20 {
                            self.fence().await?;
                            if self.api.get(&resource).await?.is_none() {
                                absent = true;
                                break;
                            }
                            tokio::time::sleep(std::time::Duration::from_millis(100)).await;
                        }
                        ensure!(absent, "delete still pending; status required");
                    }
                }
            } else if created_by_us && live.is_some() {
                let current = live.as_ref().context("owned object absent")?;
                let change = json!({"metadata":{"uid":current["metadata"]["uid"],"resourceVersion":current["metadata"]["resourceVersion"]},"spec":owned_patch(&state["ownedSpecs"][&key],&obj["spec"])});
                self.api
                    .merge(
                        &resource,
                        &change,
                        &[("fieldManager", "8i-product-controller"), ("dryRun", "All")],
                    )
                    .await?;
                self.fence().await?;
                let written = self
                    .api
                    .merge(
                        &resource,
                        &change,
                        &[("fieldManager", "8i-product-controller")],
                    )
                    .await?
                    .context("conditional update response absent")?;
                let after = self
                    .api
                    .get(&resource)
                    .await?
                    .context("conditional update missing")?;
                ensure!(
                    after["metadata"]["uid"] == written["metadata"]["uid"]
                        && declared(&after["spec"], &obj["spec"]),
                    "conditional update observation differs"
                );
                state["ownedSpecs"][&key] = obj["spec"].clone();
            } else {
                let (method, url) = if let Some(current) = &live {
                    obj["metadata"]["uid"] = current["metadata"]["uid"].clone();
                    obj["metadata"]["resourceVersion"] =
                        current["metadata"]["resourceVersion"].clone();
                    (Method::PATCH, resource.clone())
                } else {
                    (Method::POST, path(&kind, &self.target.namespace, None)?)
                };
                let mut query = vec![("dryRun", "All"), ("fieldManager", "8i-product-controller")];
                if method == Method::PATCH {
                    query.push(("force", "false"));
                }
                self.api
                    .call(method.clone(), &url, Some(&obj), &query)
                    .await?;
                self.fence().await?;
                let query = if method == Method::PATCH {
                    vec![
                        ("fieldManager", "8i-product-controller"),
                        ("force", "false"),
                    ]
                } else {
                    vec![("fieldManager", "8i-product-controller")]
                };
                let written = self
                    .api
                    .call(method, &url, Some(&obj), &query)
                    .await?
                    .context("effect response absent")?;
                let after = self.api.get(&resource).await?.context("effect missing")?;
                ensure!(
                    after["metadata"]["uid"] == written["metadata"]["uid"]
                        && declared(&after["spec"], &obj["spec"]),
                    "effect observation differs"
                );
                state["uids"][&key] = after["metadata"]["uid"].clone();
                state["origins"][&key] = json!(if live.is_none() { "Created" } else { "Adopted" });
                state["ownedSpecs"][&key] = obj["spec"].clone();
            }
            if action == "revoke" {
                if let Some(uid) = uid {
                    state["uids"][&key] = uid;
                }
            }
            state["phase"] = json!("Applying");
            state
                .as_object_mut()
                .context("state object")?
                .remove("pending");
            self.save(&mut record, &state).await?;
        }
        state["phase"] = json!(if action == "revoke" {
            "Revoked"
        } else {
            "Applied"
        });
        if action != "revoke" {
            state["objectsDigest"] = self.package["installation"]["objectsDigest"].clone();
        }
        if action == "revoke" {
            archive_revocation(&mut state)?;
        }
        // A failed final CAS never publishes a fresh successful receipt. Keep the
        // prior receipt throughout Applying/OutcomeUnknown and GET-only status.
        let mut receipt = json!({"schemaVersion":1,"action":action,
            "outcome":if action=="revoke" {"revoked"} else {"applied"},
            "verification":"not_inferred", "installer":crate::build_info::build_info(),
            "runtimeArtifact":if action=="revoke" {prior_receipt["runtimeArtifact"].clone()} else {self.lock["runtimeArtifact"].clone()},
            "installationProfile":if action=="revoke" {prior_receipt["installationProfile"].as_str().unwrap_or("legacy")} else {self.package["installation"]["installationProfile"].as_str().unwrap_or("legacy")},
            "packageDigest":commitment(&self.package), "objectsDigest":state["objectsDigest"],
            "observedUnixHour":std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)?.as_secs()/3600});
        if let Some(digest) = &self.target.grant_digest {
            receipt["grantDigest"] = json!(digest);
        }
        state["runtimeReceipt"] = receipt;
        self.save(&mut record, &state).await?;
        self.fence().await?;
        let mut lease = self
            .api
            .get(&self.lease_path())
            .await?
            .context("lease absent")?;
        lease["spec"]["holderIdentity"] = json!("");
        self.api
            .call(Method::PUT, &self.lease_path(), Some(&lease), &[])
            .await?;
        Ok(state)
    }
}
use sha2::Digest;

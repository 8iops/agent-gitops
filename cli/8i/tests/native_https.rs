use base64::{engine::general_purpose::STANDARD, Engine};
use eighti::{
    commitment,
    installer::{Installer, Target},
    kube::Kube,
};
use serde_json::{json, Value};
use std::{collections::BTreeMap, sync::Arc};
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

fn merge_json(live: &mut Value, patch: &Value) {
    if let Some(map) = patch.as_object() {
        if !live.is_object() {
            *live = json!({});
        }
        for (k, v) in map {
            if v.is_null() {
                live.as_object_mut().unwrap().remove(k);
            } else {
                merge_json(&mut live[k], v);
            }
        }
    } else {
        *live = patch.clone();
    }
}
struct State {
    objects: BTreeMap<String, Value>,
    writes: Vec<(String, String)>,
    n: u64,
    fail: bool,
    lose: bool,
    token: String,
    product_mode: u8,
    reject_final: bool,
}
struct Fixture {
    state: Arc<Mutex<State>>,
    file: tempfile::NamedTempFile,
    task: tokio::task::JoinHandle<()>,
}
impl Drop for Fixture {
    fn drop(&mut self) {
        self.task.abort()
    }
}
async fn fixture() -> Fixture {
    let _ = rustls::crypto::aws_lc_rs::default_provider().install_default();
    let cert =
        rcgen::generate_simple_self_signed(vec!["localhost".into(), "127.0.0.1".into()]).unwrap();
    let key = PrivateKeyDer::Pkcs8(PrivatePkcs8KeyDer::from(cert.key_pair.serialize_der()));
    let server = rustls::ServerConfig::builder()
        .with_no_client_auth()
        .with_single_cert(vec![cert.cert.der().clone()], key)
        .unwrap();
    let accept = TlsAcceptor::from(Arc::new(server));
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let port = listener.local_addr().unwrap().port();
    let mut objects = BTreeMap::new();
    for (name, uid) in [("kube-system", "cluster-one"), ("customer-a-8i", "ns-one")] {
        objects.insert(
            format!("/api/v1/namespaces/{name}"),
            json!({"metadata":{"uid":uid,"resourceVersion":"1"}}),
        );
    }
    objects.insert(
        "/api/v1/namespaces/customer-a-8i/configmaps/installation".into(),
        json!({"metadata":{"uid":"record-one","resourceVersion":"1"},"data":{}}),
    );
    objects.insert("/apis/coordination.k8s.io/v1/namespaces/customer-a-8i/leases/product-lock".into(),json!({"metadata":{"uid":"lease-one","resourceVersion":"1","annotations":{"products.8iops.com/target-uid":"cluster-one"}},"spec":{}}));
    let state = Arc::new(Mutex::new(State {
        objects,
        writes: vec![],
        n: 1,
        fail: false,
        lose: false,
        token: "fixture-customer-token".into(),
        product_mode: 0,
        reject_final: false,
    }));
    let shared = state.clone();
    let task = tokio::spawn(async move {
        loop {
            let (stream, _) = listener.accept().await.unwrap();
            let accept = accept.clone();
            let shared = shared.clone();
            tokio::spawn(async move {
                let mut stream = accept.accept(stream).await.unwrap();
                let mut bytes = vec![];
                let mut buf = [0; 4096];
                let (head, size) = loop {
                    let n = stream.read(&mut buf).await.unwrap();
                    if n == 0 {
                        return;
                    }
                    bytes.extend_from_slice(&buf[..n]);
                    if let Some(pos) = bytes.windows(4).position(|x| x == b"\r\n\r\n") {
                        let text = String::from_utf8(bytes[..pos].to_vec()).unwrap();
                        let size = text
                            .lines()
                            .find_map(|l| {
                                l.to_lowercase()
                                    .strip_prefix("content-length:")
                                    .map(|s| s.trim().parse::<usize>().unwrap())
                            })
                            .unwrap_or(0);
                        break (text, pos + 4 + size);
                    }
                };
                while bytes.len() < size {
                    let n = stream.read(&mut buf).await.unwrap();
                    if n == 0 {
                        return;
                    }
                    bytes.extend_from_slice(&buf[..n]);
                }
                let first = head.lines().next().unwrap();
                let parts = first.split_whitespace().collect::<Vec<_>>();
                let method = parts[0];
                let uri = parts[1];
                let path = uri.split('?').next().unwrap().to_string();
                let body_start = bytes.windows(4).position(|x| x == b"\r\n\r\n").unwrap() + 4;
                let mut body: Value = if body_start == size {
                    Value::Null
                } else {
                    serde_json::from_slice(&bytes[body_start..size]).unwrap()
                };
                let mut s = shared.lock().await;
                let mut code = 200;
                let auth = head
                    .lines()
                    .any(|l| l.eq_ignore_ascii_case(&format!("authorization: Bearer {}", s.token)));
                let patch_content_types: Vec<_> = head
                    .lines()
                    .filter(|l| l.to_lowercase().starts_with("content-type:"))
                    .collect();
                let valid_patch = method != "PATCH"
                    || (patch_content_types.len() == 1
                        && (patch_content_types[0]
                            .eq_ignore_ascii_case("content-type: application/apply-patch+yaml")
                            || patch_content_types[0].eq_ignore_ascii_case(
                                "content-type: application/merge-patch+json",
                            )));
                if path == "/v1/agents" && auth && s.product_mode != 0 {
                    let mode = s.product_mode;
                    drop(s);
                    if mode == 1 {
                        let _=stream.write_all(b"HTTP/1.1 200 OK\r\nContent-Length: 2097153\r\nConnection: close\r\n\r\nx").await;
                    } else {
                        let _=stream.write_all(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n").await;
                        let chunk = vec![b'x'; 65536];
                        for _ in 0..33 {
                            if stream.write_all(b"10000\r\n").await.is_err()
                                || stream.write_all(&chunk).await.is_err()
                                || stream.write_all(b"\r\n").await.is_err()
                            {
                                break;
                            }
                        }
                        let _ = stream.write_all(b"0\r\n\r\n").await;
                    }
                    return;
                }
                let value = if !valid_patch {
                    code = 415;
                    json!({})
                } else if path == "/v1/agents" && auth {
                    json!({"operationId":"fixture-operation","result":{"agents":[]}})
                } else if !auth {
                    code = 401;
                    json!({})
                } else if s.product_mode == 9 {
                    s.writes.push((method.to_string(), path.clone()));
                    let uid = "062cb4e0-f1fb-4ccc-ad1c-5b4bdcb8bed5";
                    let email = "courier@example.test";
                    match path.as_str() {
                        "/v1/admin/read" if body["object"] == "Domain" => {
                            json!({"list":[{"id":"d","name":"example.test","enable":true}]})
                        }
                        "/v1/admin/read" => {
                            json!({"list":[{"id":"m","@type":"User","name":"courier","domainId":"d","emailAddress":email}]})
                        }
                        "/v1/admin/provision/plan" => {
                            json!({"operation":"admin.provision","connectionRef":"mail","planHash":"a".repeat(64),"arguments":body})
                        }
                        "/v1/admin/provision/apply" => json!({"status":"verified","id":"m"}),
                        "/auth/v2/users"
                            if body == json!({"email":email,"emailConfirmed":true}) =>
                        {
                            json!({"id":uid})
                        }
                        p if p == format!("/auth/v2/users/{uid}/bind-managed-email")
                            && body == json!({"mailboxRef":"m","expectedEmail":email}) =>
                        {
                            json!({"userId":uid,"verified":true,"bound":true,"email":email,"mailboxRef":"m"})
                        }
                        p if p == format!("/auth/v2/users/{uid}") => {
                            let bound = s.writes.iter().any(|(_, p)| {
                                p.ends_with("/users") || p.ends_with("bind-managed-email")
                            });
                            json!({"id":uid,"email":if bound{email}else{""},"emailConfirmed":bound,"deleted":false})
                        }
                        _ => {
                            code = 400;
                            json!({})
                        }
                    }
                } else if method == "GET" {
                    s.objects.get(&path).cloned().unwrap_or_else(|| {
                        code = 404;
                        json!({"code":404})
                    })
                } else if uri.contains("dryRun=All") {
                    s.writes.push(("DRY".into(), path.clone()));
                    if s.lose {
                        s.objects.get_mut("/apis/coordination.k8s.io/v1/namespaces/customer-a-8i/leases/product-lock").unwrap()["spec"]["holderIdentity"]=json!("other");
                    }
                    body
                } else {
                    s.writes.push((method.into(), path.clone()));
                    if s.fail && (method == "POST" || method == "PATCH") {
                        code = 503;
                        json!({})
                    } else if method == "PUT" {
                        let old = s.objects.get(&path).cloned().unwrap();
                        if (s.reject_final
                            && path.ends_with("/configmaps/installation")
                            && body["data"]["installation.json"]
                                .as_str()
                                .and_then(|v| serde_json::from_str::<Value>(v).ok())
                                .is_some_and(|v| v["phase"] == "Applied"))
                            || old["metadata"]["resourceVersion"]
                                != body["metadata"]["resourceVersion"]
                        {
                            code = 409;
                            json!({})
                        } else {
                            s.n += 1;
                            body["metadata"]["resourceVersion"] = json!(s.n.to_string());
                            s.objects.insert(path.clone(), body.clone());
                            body
                        }
                    } else if method == "POST" {
                        let dest =
                            format!("{}/{}", path, body["metadata"]["name"].as_str().unwrap());
                        if s.objects.contains_key(&dest) {
                            code = 409;
                            json!({})
                        } else {
                            s.n += 1;
                            body["metadata"]["uid"] = json!(format!("uid-{}", s.n));
                            body["metadata"]["resourceVersion"] = json!(s.n.to_string());
                            s.objects.insert(dest, body.clone());
                            body
                        }
                    } else if method == "PATCH" {
                        let old = s.objects.get(&path).unwrap();
                        if old["metadata"]["uid"] != body["metadata"]["uid"]
                            || old["metadata"]["resourceVersion"]
                                != body["metadata"]["resourceVersion"]
                        {
                            code = 409;
                            json!({})
                        } else {
                            if patch_content_types
                                .iter()
                                .any(|h| h.contains("merge-patch+json"))
                            {
                                let mut merged = s.objects[&path].clone();
                                merge_json(&mut merged, &body);
                                body = merged;
                            }
                            s.n += 1;
                            body["metadata"]["resourceVersion"] = json!(s.n.to_string());
                            s.objects.insert(path.clone(), body.clone());
                            body
                        }
                    } else if method == "DELETE" {
                        let old = s.objects.get(&path).unwrap();
                        if old["metadata"]["uid"] != body["preconditions"]["uid"]
                            || old["metadata"]["resourceVersion"]
                                != body["preconditions"]["resourceVersion"]
                        {
                            code = 409;
                            json!({})
                        } else {
                            s.objects.remove(&path);
                            json!({})
                        }
                    } else {
                        code = 405;
                        json!({})
                    }
                };
                drop(s);
                let data = serde_json::to_vec(&value).unwrap();
                let response=format!("HTTP/1.1 {code} Response\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",data.len());
                stream.write_all(response.as_bytes()).await.unwrap();
                stream.write_all(&data).await.unwrap();
                let _ = stream.shutdown().await;
            });
        }
    });
    let file = tempfile::NamedTempFile::new().unwrap();
    let config = json!({"apiVersion":"v1","kind":"Config","clusters":[{"name":"fixture","cluster":{"server":format!("https://127.0.0.1:{port}"),"certificate-authority-data":STANDARD.encode(cert.cert.pem())}}],"users":[{"name":"customer","user":{"token":"fixture-customer-token"}}],"contexts":[{"name":"customer","context":{"cluster":"fixture","user":"customer"}}]});
    std::fs::write(file.path(), serde_json::to_vec(&config).unwrap()).unwrap();
    Fixture { state, file, task }
}
fn identity() -> Target {
    serde_json::from_value(json!({"namespace":"customer-a-8i","namespaceUID":"ns-one","clusterUID":"cluster-one","recordName":"installation","recordUID":"record-one","leaseName":"product-lock","leaseUID":"lease-one","installationId":"workspace-a"})).unwrap()
}
fn package() -> (Value, Value) {
    use sha2::{Digest, Sha256};
    let artifact = json!({"image":format!("ghcr.io/8iops/8i-runtime@sha256:{}","a".repeat(64)),"producerRepository":"8iops/agent-gitops","sourceRevision":"a".repeat(40)});
    let binding = json!({"customer":"synthetic"});
    let mut objects = vec![
        json!({"apiVersion":"apps/v1","kind":"Deployment","metadata":{"namespace":"customer-a-8i","name":"i8-workspace-a"},"spec":{"replicas":1,"template":{"spec":{"automountServiceAccountToken":false,"containers":[{"name":"runtime","image":artifact["image"]}]}}}}),
        json!({"apiVersion":"v1","kind":"Service","metadata":{"namespace":"customer-a-8i","name":"i8-workspace-a"},"spec":{"type":"ClusterIP","ports":[{"port":8080}]}}),
    ];
    objects.push(json!({"apiVersion":"apps/v1","kind":"StatefulSet","metadata":{"namespace":"customer-a-8i","name":"stalwart-mail"},"spec":{"replicas":1,"template":{"spec":{"automountServiceAccountToken":false,"containers":[{"name":"mail","image":format!("ghcr.io/example/stalwart@sha256:{}","b".repeat(64))}]}}}}));
    let package = json!({"binding":binding,"objects":objects,"installation":{"activationPermitted":true,"installationId":"workspace-a","runtimeArtifact":artifact,"target":{"clusterIdentityDigest":format!("sha256:{}",hex::encode(Sha256::digest(b"cluster-one")))},"bindingDigest":commitment(&binding),"objectsDigest":commitment(&json!(objects)),"componentOwners":{"Deployment/i8-workspace-a":"8i-runtime","Service/i8-workspace-a":"8i-runtime","StatefulSet/stalwart-mail":"stalwart"},"reviewedHandoffs":{},"retainedReferences":[{"kind":"PersistentVolumeClaim","name":"mail-data","expectedUID":"data-one"}]}});
    (
        package,
        json!({"runtimeArtifact":artifact,"qualificationGaps":[]}),
    )
}
fn installer(f: &Fixture) -> Installer {
    let (p, l) = package();
    Installer::new(
        Kube::load(f.file.path(), "customer").unwrap(),
        identity(),
        p,
        l,
    )
    .unwrap()
}
#[tokio::test]
async fn native_https_lifecycle_plan_install_reconcile_status_revoke() {
    let f = fixture().await;
    let mut i = installer(&f);
    let plan = i.plan("install").await.unwrap();
    assert!(f.state.lock().await.writes.is_empty());
    let state = i.execute("install", &commitment(&plan)).await.unwrap();
    assert_eq!(state["phase"], "Applied");
    let ids = state["uids"].clone();
    let deployment_path = "/apis/apps/v1/namespaces/customer-a-8i/deployments/i8-workspace-a";
    let removed = f
        .state
        .lock()
        .await
        .objects
        .remove(deployment_path)
        .unwrap();
    assert!(installer(&f).plan("install").await.is_err());
    f.state
        .lock()
        .await
        .objects
        .insert(deployment_path.into(), removed);
    let mut i = installer(&f);
    let plan = i.plan("reconcile").await.unwrap();
    let state = i.execute("reconcile", &commitment(&plan)).await.unwrap();
    assert_eq!(state["uids"], ids);
    let before = f.state.lock().await.writes.len();
    assert_eq!(i.status().await.unwrap()["mutated"], false);
    assert_eq!(before, f.state.lock().await.writes.len());
    let mut i = installer(&f);
    let plan = i.plan("revoke").await.unwrap();
    let state = i.execute("revoke", &commitment(&plan)).await.unwrap();
    assert_eq!(state["phase"], "Revoked");
    let s = f.state.lock().await;
    assert_eq!(
        s.objects["/apis/apps/v1/namespaces/customer-a-8i/statefulsets/stalwart-mail"]["spec"]
            ["replicas"],
        0
    );
    assert!(!s
        .objects
        .contains_key("/apis/apps/v1/namespaces/customer-a-8i/deployments/i8-workspace-a"));
    assert!(!s
        .writes
        .iter()
        .any(|(_, p)| p.contains("persistentvolumeclaims") || p.contains("secrets")));
    drop(s);
    // Revoked is the only recovery boundary; reconcile cannot recreate missing objects.
    let mut i = installer(&f);
    assert!(i.plan("reconcile").await.is_err());
    f.state.lock().await.objects.insert(
        deployment_path.into(),
        json!({"metadata":{"uid":"foreign"},"spec":{}}),
    );
    assert!(i.plan("install").await.is_err());
    f.state.lock().await.objects.remove(deployment_path);
    let plan = i.plan("install").await.unwrap();
    let reinstalled = i.execute("install", &commitment(&plan)).await.unwrap();
    assert_eq!(reinstalled["phase"], "Applied");
    assert_ne!(
        reinstalled["uids"]["Deployment/i8-workspace-a"],
        ids["Deployment/i8-workspace-a"]
    );
    assert_eq!(reinstalled["revocations"][0]["uids"], ids);
    assert_eq!(reinstalled["revocations"].as_array().unwrap().len(), 1);
}
#[tokio::test]
async fn loss_after_dryrun_keeps_unknown_and_never_effects() {
    let f = fixture().await;
    let mut i = installer(&f);
    let plan = i.plan("install").await.unwrap();
    f.state.lock().await.lose = true;
    assert!(i.execute("install", &commitment(&plan)).await.is_err());
    let s = f.state.lock().await;
    assert!(!s.writes.iter().any(|(m, _)| m == "POST"));
    let raw = s.objects["/api/v1/namespaces/customer-a-8i/configmaps/installation"]["data"]
        ["installation.json"]
        .as_str()
        .unwrap();
    assert_eq!(
        serde_json::from_str::<Value>(raw).unwrap()["phase"],
        "OutcomeUnknown"
    );
}
#[tokio::test]
async fn unknown_restart_does_not_replay_and_scope_changed_rejected() {
    let f = fixture().await;
    let mut i = installer(&f);
    let plan = i.plan("install").await.unwrap();
    f.state.lock().await.fail = true;
    assert!(i.execute("install", &commitment(&plan)).await.is_err());
    let mut s = f.state.lock().await;
    s.objects
        .get_mut("/apis/coordination.k8s.io/v1/namespaces/customer-a-8i/leases/product-lock")
        .unwrap()["spec"]["holderIdentity"] = json!("");
    drop(s);
    assert!(installer(&f).plan("install").await.is_err());
    let f = fixture().await;
    let i = installer(&f);
    f.state
        .lock()
        .await
        .objects
        .get_mut("/api/v1/namespaces/kube-system")
        .unwrap()["metadata"]["uid"] = json!("foreign");
    assert!(i.plan("install").await.is_err());
}
#[tokio::test]
async fn foreign_object_and_changed_plan_refuse_without_adoption() {
    let f = fixture().await;
    let mut i = installer(&f);
    let plan = i.plan("install").await.unwrap();
    f.state.lock().await.objects.insert(
        "/apis/apps/v1/namespaces/customer-a-8i/deployments/i8-workspace-a".into(),
        json!({"metadata":{"uid":"foreign","resourceVersion":"1"},"spec":{}}),
    );
    assert!(i.execute("install", &commitment(&plan)).await.is_err());
    assert!(f.state.lock().await.writes.is_empty());
}

#[tokio::test]
#[ignore = "requires explicit isolated kind customer kubeconfig; never ambient context"]
async fn real_kind_native_lifecycle() {
    let kubeconfig = std::env::var("EIGHTI_KIND_KUBECONFIG").expect("explicit kind kubeconfig");
    let raw = std::fs::read_to_string(&kubeconfig).unwrap();
    let parsed: Value = serde_yaml::from_str(&raw).unwrap();
    assert_eq!(parsed["current-context"], "kind-eighti-customer-proof");
    assert!(parsed["clusters"][0]["cluster"]["server"]
        .as_str()
        .unwrap()
        .starts_with("https://127.0.0.1:"));
    let api = Kube::load(
        std::path::Path::new(&kubeconfig),
        "kind-eighti-customer-proof",
    )
    .unwrap();
    let ns = format!("eighti-proof-{}", uuid::Uuid::new_v4().simple());
    let nsobj = api
        .call(
            reqwest::Method::POST,
            "/api/v1/namespaces",
            Some(&json!({"apiVersion":"v1","kind":"Namespace","metadata":{"name":ns}})),
            &[],
        )
        .await
        .unwrap()
        .unwrap();
    let cluster = api
        .get("/api/v1/namespaces/kube-system")
        .await
        .unwrap()
        .unwrap();
    let cluster_uid = cluster["metadata"]["uid"].as_str().unwrap();
    let cm = api.call(reqwest::Method::POST, &format!("/api/v1/namespaces/{ns}/configmaps"), Some(&json!({"apiVersion":"v1","kind":"ConfigMap","metadata":{"name":"installation","namespace":ns},"data":{}})), &[]).await.unwrap().unwrap();
    let lease = api.call(reqwest::Method::POST, &format!("/apis/coordination.k8s.io/v1/namespaces/{ns}/leases"), Some(&json!({"apiVersion":"coordination.k8s.io/v1","kind":"Lease","metadata":{"name":"product-lock","namespace":ns,"annotations":{"products.8iops.com/target-uid":cluster_uid}},"spec":{}})), &[]).await.unwrap().unwrap();
    let mut target = identity();
    target.namespace = ns.clone();
    target.namespace_uid = nsobj["metadata"]["uid"].as_str().unwrap().into();
    target.cluster_uid = cluster_uid.into();
    target.record_uid = cm["metadata"]["uid"].as_str().unwrap().into();
    target.lease_uid = lease["metadata"]["uid"].as_str().unwrap().into();
    let (mut p, mut lock) = package();
    // Admission/SSA/controller transport fixture only, not a qualified 8i product:
    // actual immutable public pause image is explicitly supplied by the test runner.
    let image =
        std::env::var("EIGHTI_KIND_FIXTURE_IMAGE").expect("explicit immutable local test image");
    assert!(image.starts_with("registry.k8s.io/pause@sha256:"));
    p["installation"]["runtimeArtifact"]["image"] = json!(image);
    lock["runtimeArtifact"] = p["installation"]["runtimeArtifact"].clone();
    use sha2::{Digest, Sha256};
    p["installation"]["target"]["clusterIdentityDigest"] = json!(format!(
        "sha256:{}",
        hex::encode(Sha256::digest(cluster_uid.as_bytes()))
    ));
    for object in p["objects"].as_array_mut().unwrap() {
        object["metadata"]["namespace"] = json!(ns);
        if object["kind"] == "Service" {
            object["spec"] = json!({"type":"ClusterIP","selector":{"app":"eighti-proof"},"ports":[{"name":"app","port":8080,"targetPort":8080}]});
        } else {
            let stateful = object["kind"] == "StatefulSet";
            object["spec"] = json!({"replicas":1,"selector":{"matchLabels":{"app":if stateful{"mail-proof"}else{"eighti-proof"}}},
              "template":{"metadata":{"labels":{"app":if stateful{"mail-proof"}else{"eighti-proof"}}},"spec":{"automountServiceAccountToken":false,"containers":[{"name":"fixture","image":image}]}}});
            if stateful {
                object["spec"]["serviceName"] = json!("mail-fixture");
            }
        }
    }
    p["installation"]["objectsDigest"] = json!(commitment(&p["objects"]));
    let mut controller =
        Installer::new(api.clone(), target.clone(), p.clone(), lock.clone()).unwrap();
    let plan = controller.plan("install").await.unwrap();
    let initial = controller
        .execute("install", &commitment(&plan))
        .await
        .unwrap();
    assert_eq!(initial["phase"], "Applied");
    let initial_uids = initial["uids"].clone();
    // Wait for actual controller status to settle before planning an existing-
    // object update; status RV churn must never be hidden as successful CAS.
    for _ in 0..80 {
        let dep = api
            .get(&format!(
                "/apis/apps/v1/namespaces/{ns}/deployments/i8-workspace-a"
            ))
            .await
            .unwrap()
            .unwrap();
        if dep["status"]["observedGeneration"] == dep["metadata"]["generation"]
            && dep["status"]["availableReplicas"] == 1
        {
            break;
        }
        tokio::time::sleep(std::time::Duration::from_millis(250)).await;
    }
    // Genuine owned upgrade changes the immutable image reference and config.
    let changed_image = std::env::var("EIGHTI_KIND_UPGRADE_IMAGE")
        .expect("explicit verified platform child digest");
    assert!(changed_image.starts_with("registry.k8s.io/pause@sha256:"));
    p["installation"]["runtimeArtifact"]["image"] = json!(changed_image);
    lock["runtimeArtifact"] = p["installation"]["runtimeArtifact"].clone();
    for object in p["objects"].as_array_mut().unwrap() {
        if object["kind"] == "Deployment" {
            object["spec"]["template"]["spec"]["containers"][0]["image"] = json!(changed_image);
            object["spec"]["template"]["spec"]["containers"][0]["env"] =
                json!([{"name":"EIGHTI_TEST_CONFIG","value":"v2"}]);
        }
    }
    p["installation"]["objectsDigest"] = json!(commitment(&p["objects"]));
    // Status/readiness is separate; this fixture does not claim HTTP business health.
    let mut c = Installer::new(api.clone(), target.clone(), p.clone(), lock.clone()).unwrap();
    let plan = c.plan("reconcile").await.unwrap();
    let next = c.execute("reconcile", &commitment(&plan)).await.unwrap();
    assert_eq!(next["uids"], initial_uids);
    let upgraded = api
        .get(&format!(
            "/apis/apps/v1/namespaces/{ns}/deployments/i8-workspace-a"
        ))
        .await
        .unwrap()
        .unwrap();
    assert_eq!(
        upgraded["spec"]["template"]["spec"]["containers"][0]["image"],
        changed_image
    );
    assert_eq!(
        upgraded["spec"]["template"]["spec"]["containers"][0]["env"][0]["value"],
        "v2"
    );
    // Wait for a genuinely runnable replacement Pod from the changed template.
    let mut ready = false;
    for _ in 0..160 {
        let d = api
            .get(&format!(
                "/apis/apps/v1/namespaces/{ns}/deployments/i8-workspace-a"
            ))
            .await
            .unwrap()
            .unwrap();
        if d["status"]["observedGeneration"] == d["metadata"]["generation"]
            && d["status"]["updatedReplicas"] == 1
            && d["status"]["availableReplicas"] == 1
            && d["status"]["replicas"] == 1
        {
            ready = true;
            break;
        }
        tokio::time::sleep(std::time::Duration::from_millis(250)).await;
    }
    assert!(
        ready,
        "upgraded actual image/config must become current Ready"
    );
    let pods = api
        .get(&format!("/api/v1/namespaces/{ns}/pods"))
        .await
        .unwrap()
        .unwrap();
    assert!(pods["items"]
        .as_array()
        .unwrap()
        .iter()
        .any(|pod| pod["spec"]["containers"][0]["image"] == changed_image
            && pod["status"]["conditions"].as_array().is_some_and(|c| c
                .iter()
                .any(|c| c["type"] == "Ready" && c["status"] == "True"))));
    let status = c.status().await.unwrap();
    assert_eq!(status["mutated"], false);
    let mut c = Installer::new(api.clone(), target, p, lock).unwrap();
    let plan = c.plan("revoke").await.unwrap();
    let result = c.execute("revoke", &commitment(&plan)).await;
    assert_eq!(
        result.expect("real Kubernetes revoke must finish within bounded observation")["phase"],
        "Revoked"
    );
    // Explicit test-only cleanup of this newly created local namespace.
    let options = json!({"apiVersion":"v1","kind":"DeleteOptions","preconditions":{"uid":nsobj["metadata"]["uid"]}});
    api.call(
        reqwest::Method::DELETE,
        &format!("/api/v1/namespaces/{ns}"),
        Some(&options),
        &[],
    )
    .await
    .unwrap();
    println!("PASS real kind: scoped native TLS plan/install/SSA/status/revoke terminal; explicit local namespace cleanup requested");
}

#[tokio::test]
async fn product_https_token_rotation_and_schema_routes() {
    use eighti::client::{Connection, ProductClient};
    use std::os::unix::fs::PermissionsExt;
    let f = fixture().await;
    let config: Value = serde_json::from_slice(&std::fs::read(f.file.path()).unwrap()).unwrap();
    let ca = tempfile::NamedTempFile::new().unwrap();
    std::fs::write(
        ca.path(),
        STANDARD
            .decode(
                config["clusters"][0]["cluster"]["certificate-authority-data"]
                    .as_str()
                    .unwrap(),
            )
            .unwrap(),
    )
    .unwrap();
    let token = tempfile::NamedTempFile::new().unwrap();
    std::fs::set_permissions(token.path(), std::fs::Permissions::from_mode(0o600)).unwrap();
    std::fs::write(token.path(), "fixture-customer-token").unwrap();
    let client = ProductClient::new(
        Connection {
            origin: config["clusters"][0]["cluster"]["server"]
                .as_str()
                .unwrap()
                .into(),
            ca_pem_file: ca.path().to_str().unwrap().into(),
            token_file: token.path().to_str().unwrap().into(),
        },
        "agent",
    )
    .unwrap();
    assert!(client.call("listAgents", &json!({}), false).await.is_ok());
    std::fs::write(token.path(), "rotated-fixture-token").unwrap();
    f.state.lock().await.token = "rotated-fixture-token".into();
    assert!(client.call("listAgents", &json!({}), false).await.is_ok());
    assert!(client
        .call("arbitraryOperation", &json!({}), false)
        .await
        .is_err());
    assert!(client
        .call("createSession", &json!({}), false)
        .await
        .is_err());
    assert!(client
        .call("listAgents", &json!({"query":{"arbitrary":"x"}}), false)
        .await
        .is_err());
    std::fs::set_permissions(token.path(), std::fs::Permissions::from_mode(0o644)).unwrap();
    assert!(client.call("listAgents", &json!({}), false).await.is_err());
}
#[tokio::test]
async fn product_https_bounds_length_and_stream() {
    use eighti::client::{Connection, ProductClient};
    use std::os::unix::fs::PermissionsExt;
    let f = fixture().await;
    let config: Value = serde_json::from_slice(&std::fs::read(f.file.path()).unwrap()).unwrap();
    let ca = tempfile::NamedTempFile::new().unwrap();
    std::fs::write(
        ca.path(),
        STANDARD
            .decode(
                config["clusters"][0]["cluster"]["certificate-authority-data"]
                    .as_str()
                    .unwrap(),
            )
            .unwrap(),
    )
    .unwrap();
    let token = tempfile::NamedTempFile::new().unwrap();
    std::fs::set_permissions(token.path(), std::fs::Permissions::from_mode(0o600)).unwrap();
    std::fs::write(token.path(), "fixture-customer-token").unwrap();
    let client = ProductClient::new(
        Connection {
            origin: config["clusters"][0]["cluster"]["server"]
                .as_str()
                .unwrap()
                .into(),
            ca_pem_file: ca.path().to_str().unwrap().into(),
            token_file: token.path().to_str().unwrap().into(),
        },
        "agent",
    )
    .unwrap();
    for mode in [1, 2] {
        f.state.lock().await.product_mode = mode;
        let error = client
            .call("listAgents", &json!({}), false)
            .await
            .unwrap_err();
        assert!(error.to_string().contains("exceeds 2 MiB"));
    }
}

#[tokio::test]
async fn core_profile_v2_install_is_independent_from_optional_feature_acceptance() {
    let f = fixture().await;
    let lock: Value =
        serde_json::from_str(include_str!("../../../modules/8i/runtime.lock.json")).unwrap();
    assert!(!lock["qualificationGaps"].as_array().unwrap().is_empty());
    let (mut package, _) = package();
    package["objects"]
        .as_array_mut()
        .unwrap()
        .retain(|o| o["kind"] != "StatefulSet");
    package["objects"][0]["spec"]["template"]["spec"]["nodeSelector"] =
        json!({"kubernetes.io/arch":"amd64"});
    package["objects"][0]["spec"]["template"]["spec"]["containers"][0]["image"] =
        lock["runtimeArtifact"]["image"].clone();
    package["binding"] = json!({"spec":{"installationProfile":"core","components":[]}});
    package["installation"]["installationProfile"] = json!("core");
    package["installation"]["businessVerified"] = json!(false);
    package["installation"]["postInstallAcceptanceRequired"] = json!(true);
    package["installation"]["componentOwners"]
        .as_object_mut()
        .unwrap()
        .remove("StatefulSet/stalwart-mail");
    package["installation"]["runtimeArtifact"] = lock["runtimeArtifact"].clone();
    package["installation"]["bindingDigest"] = json!(commitment(&package["binding"]));
    package["installation"]["objectsDigest"] = json!(commitment(&package["objects"]));
    let mut c = Installer::new(
        Kube::load(f.file.path(), "customer").unwrap(),
        identity(),
        package.clone(),
        lock.clone(),
    )
    .unwrap();
    let plan = c.plan("install").await.unwrap();
    assert!(f.state.lock().await.writes.is_empty());
    assert_eq!(
        c.execute("install", &commitment(&plan)).await.unwrap()["phase"],
        "Applied"
    );
    let writes = f.state.lock().await.writes.len();
    for feature in ["stalwart", "agenttown"] {
        let mut bad = package.clone();
        bad["binding"]["spec"]["installationProfile"] = json!(feature);
        bad["installation"]["installationProfile"] = json!(feature);
        bad["installation"]["bindingDigest"] = json!(commitment(&bad["binding"]));
        let c = Installer::new(
            Kube::load(f.file.path(), "customer").unwrap(),
            identity(),
            bad,
            lock.clone(),
        )
        .unwrap();
        assert!(c.plan("reconcile").await.is_err());
    }
    // Customer integration must not mount credentials into an older artifact.
    let mut integration = package.clone();
    integration["binding"]["spec"]["integration"] = json!({"custodySecretRef":{"name":"customer-custody"},"fileKeys":["token"],"snapshotRevision":"v1"});
    integration["installation"]["bindingDigest"] = json!(commitment(&integration["binding"]));
    let mut legacy_custody = lock.clone();
    legacy_custody["runtimeInterface"]
        .as_object_mut()
        .unwrap()
        .remove("custodySnapshotVersion");
    let blocked = Installer::new(
        Kube::load(f.file.path(), "customer").unwrap(),
        identity(),
        integration,
        legacy_custody,
    )
    .unwrap();
    assert!(blocked
        .plan("reconcile")
        .await
        .unwrap_err()
        .to_string()
        .contains("custody snapshot"));
    let mut candidate = lock.clone();
    candidate["candidateTarget"] = json!({"stage":"isolated-platform-acceptance","clusterUID":"foreign","namespace":"customer","namespaceUID":"foreign"});
    let blocked = Installer::new(
        Kube::load(f.file.path(), "customer").unwrap(),
        identity(),
        package.clone(),
        candidate,
    )
    .unwrap();
    assert!(blocked
        .plan("reconcile")
        .await
        .unwrap_err()
        .to_string()
        .contains("exact isolated"));
    let mut arm = package.clone();
    arm["binding"]["spec"]["targetPlatform"] = json!("linux/arm64");
    arm["installation"]["bindingDigest"] = json!(commitment(&arm["binding"]));
    let mut amd64_only = lock.clone();
    amd64_only["installationProfiles"]["core"]["supportedPlatforms"] = json!(["linux/amd64"]);
    let blocked = Installer::new(
        Kube::load(f.file.path(), "customer").unwrap(),
        identity(),
        arm,
        amd64_only,
    )
    .unwrap();
    assert!(blocked
        .plan("reconcile")
        .await
        .unwrap_err()
        .to_string()
        .contains("not qualified"));
    let mut forged_lock = lock.clone();
    forged_lock["artifactVerification"]["sourceRevision"] = json!("0".repeat(40));
    let c = Installer::new(
        Kube::load(f.file.path(), "customer").unwrap(),
        identity(),
        package.clone(),
        forged_lock,
    )
    .unwrap();
    assert!(c.plan("reconcile").await.is_err());
    let mut missing = package.clone();
    missing["binding"]["spec"]
        .as_object_mut()
        .unwrap()
        .remove("installationProfile");
    missing["installation"]["bindingDigest"] = json!(commitment(&missing["binding"]));
    let c = Installer::new(
        Kube::load(f.file.path(), "customer").unwrap(),
        identity(),
        missing,
        lock.clone(),
    )
    .unwrap();
    assert!(c.plan("reconcile").await.is_err());
    let mut bad = package.clone();
    bad["objects"][0]["spec"]["template"]["spec"]["nodeSelector"] =
        json!({"kubernetes.io/arch":"arm64"});
    bad["installation"]["objectsDigest"] = json!(commitment(&bad["objects"]));
    let c = Installer::new(
        Kube::load(f.file.path(), "customer").unwrap(),
        identity(),
        bad,
        lock,
    )
    .unwrap();
    assert!(c.plan("reconcile").await.is_err());
    assert_eq!(writes, f.state.lock().await.writes.len());
}

#[tokio::test]
async fn native_receipts_bind_artifact_and_do_not_refresh_on_status_or_failure() {
    let f = fixture().await;
    let mut i = installer(&f);
    i.target.grant_digest = Some(format!("sha256:{}", "a".repeat(64)));
    let plan = i.plan("install").await.unwrap();
    let installed = i.execute("install", &commitment(&plan)).await.unwrap();
    let receipt = installed["runtimeReceipt"].clone();
    assert_eq!(receipt["outcome"], "applied");
    assert_eq!(receipt["verification"], "not_inferred");
    assert_eq!(receipt["runtimeArtifact"], i.lock["runtimeArtifact"]);
    assert_eq!(receipt["installer"], eighti::build_info::build_info());
    assert_eq!(
        receipt["grantDigest"],
        i.target.grant_digest.clone().unwrap()
    );
    assert!(receipt["observedUnixHour"].as_u64().unwrap() > 0);
    assert_eq!(i.status().await.unwrap()["runtimeReceipt"], receipt);
    // Fail final CAS after all effects. Only Applying with the previous receipt is committed.
    let plan = i.plan("reconcile").await.unwrap();
    f.state.lock().await.reject_final = true;
    assert!(i.execute("reconcile", &commitment(&plan)).await.is_err());
    let state: Value = serde_json::from_str(
        f.state.lock().await.objects["/api/v1/namespaces/customer-a-8i/configmaps/installation"]
            ["data"]["installation.json"]
            .as_str()
            .unwrap(),
    )
    .unwrap();
    assert_eq!(state["phase"], "Applying");
    assert_eq!(state["runtimeReceipt"], receipt);
    f.state.lock().await.reject_final = false;
    // Explicit fixture customer recovery releases the failed writer's Lease;
    // the product never steals or automatically retries it.
    f.state
        .lock()
        .await
        .objects
        .get_mut("/apis/coordination.k8s.io/v1/namespaces/customer-a-8i/leases/product-lock")
        .unwrap()["spec"]["holderIdentity"] = json!("");
    let mut i = installer(&f);
    let plan = i.plan("revoke").await.unwrap();
    let revoked = i.execute("revoke", &commitment(&plan)).await.unwrap();
    assert_eq!(revoked["runtimeReceipt"]["outcome"], "revoked");
    assert_eq!(revoked["runtimeReceipt"]["action"], "revoke");
    assert!(revoked["runtimeReceipt"].get("grantDigest").is_none());
}

#[tokio::test]
async fn revoke_with_new_package_preserves_installed_artifact_and_inventory_commitment() {
    let f = fixture().await;
    let mut a = installer(&f);
    let plan = a.plan("install").await.unwrap();
    let installed = a.execute("install", &commitment(&plan)).await.unwrap();
    let mut b = installer(&f);
    let artifact = json!({"image":format!("ghcr.io/8iops/8i-runtime@sha256:{}","c".repeat(64)),"producerRepository":"8iops/agent-gitops","sourceRevision":"c".repeat(40)});
    b.lock["runtimeArtifact"] = artifact.clone();
    b.package["installation"]["runtimeArtifact"] = artifact.clone();
    b.package["objects"][0]["spec"]["template"]["spec"]["containers"][0]["image"] =
        artifact["image"].clone();
    b.package["installation"]["objectsDigest"] = commitment(&b.package["objects"]).into();
    let plan = b.plan("revoke").await.unwrap();
    let revoked = b.execute("revoke", &commitment(&plan)).await.unwrap();
    assert_eq!(
        revoked["runtimeReceipt"]["runtimeArtifact"],
        installed["runtimeReceipt"]["runtimeArtifact"]
    );
    assert_ne!(revoked["runtimeReceipt"]["runtimeArtifact"], artifact);
    assert_eq!(revoked["objectsDigest"], installed["objectsDigest"]);
    assert_eq!(
        revoked["runtimeReceipt"]["packageDigest"],
        commitment(&b.package)
    );
}

#[tokio::test]
async fn legacy_revoke_does_not_invent_an_installed_artifact() {
    let f = fixture().await;
    let mut i = installer(&f);
    let plan = i.plan("install").await.unwrap();
    i.execute("install", &commitment(&plan)).await.unwrap();
    {
        let mut state = f.state.lock().await;
        let record = state
            .objects
            .get_mut("/api/v1/namespaces/customer-a-8i/configmaps/installation")
            .unwrap();
        let mut value: Value =
            serde_json::from_str(record["data"]["installation.json"].as_str().unwrap()).unwrap();
        value.as_object_mut().unwrap().remove("runtimeReceipt");
        record["data"]["installation.json"] = serde_json::to_string(&value).unwrap().into();
    }
    let plan = i.plan("revoke").await.unwrap();
    let revoked = i.execute("revoke", &commitment(&plan)).await.unwrap();
    assert!(revoked["runtimeReceipt"]["runtimeArtifact"].is_null());
}

#[tokio::test]
async fn mailbox_enrollment_tls() {
    use std::os::unix::fs::PermissionsExt;
    let f = fixture().await;
    let config: Value = serde_json::from_slice(&std::fs::read(f.file.path()).unwrap()).unwrap();
    let ca = tempfile::NamedTempFile::new().unwrap();
    std::fs::write(
        ca.path(),
        STANDARD
            .decode(
                config["clusters"][0]["cluster"]["certificate-authority-data"]
                    .as_str()
                    .unwrap(),
            )
            .unwrap(),
    )
    .unwrap();
    let token = tempfile::NamedTempFile::new().unwrap();
    std::fs::set_permissions(token.path(), std::fs::Permissions::from_mode(0o600)).unwrap();
    std::fs::write(token.path(), "fixture-customer-token").unwrap();

    let config_file = tempfile::NamedTempFile::new().unwrap();
    let path = config_file.path();
    std::fs::write(path,json!({"origin":config["clusters"][0]["cluster"]["server"],"caPemFile":ca.path(),"tokenFile":token.path()}).to_string()).unwrap();
    let uid = "062cb4e0-f1fb-4ccc-ad1c-5b4bdcb8bed5";
    f.state.lock().await.product_mode = 9;
    let mut input = json!({"uid":"new","email":"courier@example.test","connectionRef":"mail","domainId":"d","idempotencyKey":"case-one"});
    let created = eighti::mailbox::provision(path, path, input.clone())
        .await
        .unwrap();
    assert_eq!(created["userId"], uid);
    assert_eq!(created["loginVerified"], false);
    f.state.lock().await.writes.clear();
    input["uid"] = json!(uid);
    input["resumeMailboxRef"] = json!("m");
    let resumed = eighti::mailbox::provision(path, path, input.clone())
        .await
        .unwrap();
    assert_eq!(created, resumed);
    assert!(!f
        .state
        .lock()
        .await
        .writes
        .iter()
        .any(|(_, p)| p.contains("/provision/")));
    f.state.lock().await.writes.clear();
    input["resumeMailboxRef"] = json!("wrong");
    assert!(eighti::mailbox::provision(path, path, input).await.is_err());
    assert!(!f
        .state
        .lock()
        .await
        .writes
        .iter()
        .any(|(m, p)| m == "POST" && p.starts_with("/auth/")));
}

# 8i native customer CLI

The Rust binary owns customer plan/install/reconcile/status/revoke. It uses a typed HTTPS client and explicit named customer kubeconfig context, embedded CA and token or client certificate. It never shells out to Python, kubectl or a tenant API. External auth exec plugins and TLS bypass are refused.

Build: cargo build --locked --release --manifest-path cli/8i/Cargo.toml (Rust toolchain pinned in this directory).

The customer identity JSON pins installationId, clusterUID (kube-system Namespace), namespace and namespaceUID, recordName/recordUID and leaseName/leaseUID. The named installation ConfigMap and Lease are precreated by customer bootstrap, with the Lease annotation products.8iops.com/target-uid. No credential value belongs in identity/package/record. A qualified independently produced runtime artifact and customer rendered package are required; profile-v2 installation requires an explicit core binding and the reviewed amd64 selector; synthetic customer configuration is not business acceptance.

```
eighti plan --action install --kubeconfig customer.kubeconfig --context customer --identity identity.json --package package.json --runtime-lock runtime.lock.json
eighti install --kubeconfig customer.kubeconfig --context customer --identity identity.json --package package.json --runtime-lock runtime.lock.json --expect-plan sha256:REVIEWED_DIGEST --approve
eighti status --kubeconfig customer.kubeconfig --context customer --identity identity.json
```

Reconcile/revoke use the same plan then approval pattern. Plan performs GET only. The digest binds exact package, target, record UID/RV and observed object UIDs/RVs. Execution acquires a customer UID-bound CAS Lease then rechecks the same observations. No expiry stealing or automatic adoption occurs. Each effect first persists OutcomeUnknown in the CAS installation record. A timeout, loss of lease, unfinished deletion or interrupted create remains blocked for explicit recovery; status is read-only. A changed inventory cannot silently prune unrelated resources.

Absent objects use server dry-run then atomic POST; objects created by this installation use UID/RV-bound conditional merge patches restricted to their recorded declared fields, refusing external spec owners. Explicitly reviewed adopted objects use non-forced SSA. Revoke conditionally deletes recorded stateless resources/routes, stops retained StatefulSets and suspends CronJobs with UID/RV-bound minimal merge patches, checking all other spec fields remain equal. PVC/configuration/credential references and the customer record are retained. Suspending a CronJob does not prove previously running Jobs ended. Application readiness and authenticated business acceptance remain distinct from Applied.

Customer coordination is advisory, not admission-enforced distributed fencing: every effect checks a fresh owned Lease and a conservative local 40-second budget, with individual HTTP calls bounded to 10 seconds. Loss or expiry refuses further writes/finalization. Artifact signatures/provenance must be verified by delivery before accepting the local package/lock; a digest alone does not prove publisher identity.

This CLI is separate from the repository Go OCI transport client. The current Python renderer/controller remains a test/reference oracle, never invoked by the Rust binary. Production RE8CH release authority and the exact Stalwart lifecycle writer are not replaced by this customer CLI.

Product REST calls use `eighti api --service agent|stalwart --list`, then `--connection connection.json --operation operationId --input input.json`. Non-GET calls require `--approve`. Routes and body/parameter validation come exclusively from bundled canonical OpenAPI; input cannot supply arbitrary methods, endpoints, headers or redirects. Connection pins a credential-free HTTPS origin, CA file and caller-owned 0600 bearer file. The file is securely reopened for every call to honor rotation; response Content-Length and streamed chunks are bounded to 2 MiB. No automatic retry occurs. The producer-spec source lock must be updated with reviewed contract changes.

Local verification includes real TLS API fixtures and an opt-in independent Kind cluster with explicit loopback kubeconfig plus pinned initial/upgrade image references. A runnable pause image proves K8s transport, actual image/config rollout and terminal cleanup only, never 8i business readiness or artifact provenance. Test commands require `EIGHTI_KIND_KUBECONFIG`, `EIGHTI_KIND_FIXTURE_IMAGE`, and `EIGHTI_KIND_UPGRADE_IMAGE`; no ambient production context is used.

Profile-v2 reads the selected core installation qualification independently from global feature gaps. Core accepts exactly its Deployment and Service; optional Stalwart/Agenttown profiles stay closed. Applied and status never imply authenticated customer acceptance. Legacy v1 lock semantics remain supported for previously qualified packages.

The v2 artifactVerification object records reviewed release-time provenance evidence. Install checks that record against the locked image/source; it performs no online OCI attestation verification. Delivery must verify publisher evidence before approving lock updates.

Native final record CAS now persists `runtimeReceipt`: action/outcome, the
executable's compiled version/source/dirty marker, applied runtime artifact,
profile, package/object commitments and successful UTC Unix hour. It is not a
readiness or business-success assertion. `status` reads the existing receipt
without refreshing it. Failed final CAS leaves the prior receipt and current
Applying/unknown phase visible. A failed writer's Lease still requires explicit
customer recovery; reporting never retries or repairs installation.

An optional `grantDigest: "sha256:<64 lowercase hex>"` in the private identity
file commits to a reviewed customer invitation. It neither contains credentials
nor establishes RBAC permission. See
[the customer-native boundary](../../docs/CUSTOMER-NATIVE-BOUNDARY.md).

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
## RE8CH delivery adapter (separate from BYOC)

Existing RE8CH legacy contracts retain GitHub Actions plus their bounded Cloud
SSA executor until an explicitly reviewed customer-native handoff. Use the native `delivery` adapter, not direct-Kubernetes BYOC
commands against that customer. The adapter never shells out or invokes tenant
MCP; it only calls the fixed `8iops/agent-gitops` repository, `static-release.yml`,
`main` ref and `agent-runtime-exact-eighti-runtime` contract on api.github.com.

The operator supplies a caller-owned 0600 GitHub credential file with the
customer-approved repository Actions access. The CLI does not read the gh CLI
credential store, print a token, or reuse an Identity login as GitHub authority.
Every request securely rereads that file, honoring rotation. There are no CLI
options for alternate API endpoints, repositories, contracts, force or reset.

```
eighti delivery --action plan --mode preflight --credential-file github.token > preflight-plan.json
eighti delivery --action preflight --credential-file github.token --plan preflight-plan.json --expect-plan sha256:REVIEWED_PLAN --receipt preflight-request.json
eighti delivery --action wait --credential-file github.token --receipt preflight-request.json --timeout-seconds 900
```

Apply requires a new plan with `--mode apply --reuse-digest sha256:REVIEWED_BUNDLE
--reuse-source ORIGINAL_PUBLICATION_COMMIT`, followed by `--action apply` with
that plan/hash, a new receipt path and `--approve`. Apply never rebuilds a
preflight bundle. Obtain the reviewed immutable bundle identity through existing
signed release evidence; this adapter does not download artifact ZIPs or follow
cross-origin storage redirects. It does not claim an automatic preflight-to-apply
artifact-discovery closure.

The workflow checks `expected_source_commit` before publishing/signing/applying,
closing a main-ref movement between approval and dispatch. A source change
requires a newly reviewed plan. The GitHub API's documented
[`return_run_details`](https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event)
response supplies the exact run ID; the CLI does not guess a run by time.

A private receipt and its parent directory are synced before POST. A lost/missing response
leaves DispatchUnknown and consumes that path; no automatic resend or run search
occurs. Resume `status` or `wait` with a known run receipt. A missing run ID needs
explicit investigation. Status binds repository, workflow, main source, event and
attempt 1; an external rerun is a different attempt and is refused. Wait has a
bounded budget and never retries dispatch. A failed terminal workflow prints its
receipt then exits nonzero.

`WorkflowSucceeded` is a GitHub workflow receipt only. Both applicationVerified
and businessVerified remain false; Deployment/image readiness and authenticated
customer API acceptance require independent runtime read-back. The RE8CH adapter
has no production customer credential/deployment acceptance evidence merely
because its isolated real TLS fixtures pass.

For Sol/reasoning function-tool workflows, set `"modelApi": "responses"` in the
AI launch profile. The CLI uses `/v1/responses`, `max_output_tokens`, flattened
function definitions and `function_call_output`, preserving encrypted reasoning
items between calls with `store: false`. It rejects incomplete/unsupported
output and validates the complete approved tool batch before any invocation.
Existing profiles default to `chat-completions`; that route preserves
`max_tokens`. Chat text success does not qualify reasoning tools.
Do not silently disable reasoning to make a modern model fit the legacy route.

Responses IDs from the actual response body have a separate 2048-byte ASCII
bound so LiteLLM routing IDs remain linked. Header IDs retain their 128-byte
bound; the CLI never fabricates a request ID from a completion/response ID.

### Assign an agent mailbox

Run `eighti agent-mailbox --stalwart mail.json --idp identity.json --input enrollment.json --approve`
from an administrator workstation. Use two HTTPS connection files as described above.
The first targets the 8i Stalwart adapter with a domain-scoped management connection.
The second targets the BiziOps origin with a platform administrator session.
Keep both sessions outside the agent sandbox.

```json
{
  "uid": "new",
  "connectionRef": "tenant-mail-admin",
  "domainId": "domain-id",
  "email": "courier@example.test",
  "idempotencyKey": "courier-enrollment-01"
}
```

Use an existing UUID instead of `new` to attach the mailbox to an active account.
Serialize assignments for each UID. The CLI checks the domain, provisions an ordinary
Stalwart user, and reads back the exact account and address before asking the IdP
to confirm the address without OTP. The IdP trusts the platform administrator's
attestation. A different existing login address stops enrollment.

The two services commit independently. If provisioning succeeds and the IdP call
fails, inspect both services before retrying. Add the emitted `resumeMailboxRef`
to the input to recheck the existing mailbox without creating another one.
After an uncertain create, use the recovered UUID. The CLI never removes a
mailbox on failure. A verified address grants no mailbox password or delegated
session. Test login and delivery separately.

## Local node

`eighti node run --folder DIR` connects this computer to Hive. It finds the
Codex, Claude Code and agy CLIs that are already installed, shows a pairing code
when the computer is new, and then takes tasks from its owner only. Each task
waits for approval unless `--auto` is set. The CLI keeps its own sign-in, sandbox
and permission rules, and no flag that skips them is passed.

Events go to stdout and commands come from stdin, one JSON object per line:

```
{"do":"approve","taskRef":"..."}   {"do":"decline","taskRef":"..."}
{"do":"stop","taskRef":"..."}      {"do":"auto","value":true}
{"do":"fresh","agent":"codex"}
```

`eighti node leave` removes the computer. The private key and conversation ids
are in a 0600 file under `~/Library/Application Support/8i` on a Mac, or
`~/.local/share/8i` on Linux.

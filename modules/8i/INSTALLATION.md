# Customer installation renderer

8i is the product; RE8CH is one customer integration. This renderer consumes a
customer installation record, not a RE8CH namespace snapshot. The existing
host-binding validator and disabled legacy examples remain compatible.

```sh
python operations/modules/render_installation.py modules/8i/examples/installation-a.json --output /tmp/8i-customer-a
python operations/modules/render_installation.py modules/8i/examples/installation-b.json --output /tmp/8i-customer-b
```

The output is an exact Deployment + ClusterIP Service and a deterministic
installation record bound to product, immutable cluster identity, installation,
input digest and rendered inventory digest. It has no cluster client and does
not apply, create a namespace, allocate a database, expose a route, provision
credentials, change RBAC, or mark itself installed.

The customer supplies namespace, public origin, Identity endpoints, an existing
scoped application database Secret reference and resources. The host must
allocate and migrate that application database; PostgreSQL is the existing
producer's required state authority. Raw DSNs and secret values are rejected.
The runtime artifact must be the independently published 8i software. Profile v2 locks the verified core artifact and its source revision; it never installs the old shared tenant-mcp runtime. Artifact provenance does not prove customer configuration or business readiness. `artifactVerification` is a reviewed release-time verification record. The CLI checks its locked digest/source consistency locally; it does not fetch OCI attestations or verify them online on every install. Delivery must verify the publisher evidence before approving an updated lock. Registry access, existing namespace, scoped DB migration and trusted Identity configuration remain customer prerequisites.

## Core installation qualification and later acceptance

The input explicitly selects `installationProfile: core`. The reviewed core profile permits installing only the independent Deployment and ClusterIP Service on the reviewed `linux/amd64` and `linux/arm64` artifact platforms. The renderer pins the architecture selector. `--require-qualified` checks this selected installation profile, not whether a customer has already completed post-install acceptance.

Successful render remains `rendered-not-installed`; `activationPermitted=true` means installation may be attempted. It always records `businessVerified=false` and `postInstallAcceptanceRequired=true`. Neither readiness nor an Applied receipt marks the customer's authenticated business flow complete. The top-level product qualification gaps remain visible in `productQualificationGaps`.

Stalwart and Agenttown profiles remain closed, and the core profile rejects optional component recipes. They need separately reviewed configuration, credential lifecycle and data-preservation acceptance. Their incomplete qualification cannot prevent installing the core, and core installation cannot silently authorize them. The installation examples contain the real core artifact reference but synthetic customer configuration; they are not customer acceptance evidence.

The core profile does not install ToolHive/operator-generated children, model
gateway, sandbox, mail or database providers. Those remain optional integrations
requiring their own host capability bindings. Customer data disposal remains a
separate explicit operation; uninstall of the generated runtime inventory
cannot delete customer namespace, Secret or database.


## Executable customer controller

operations/modules/customer_controller.py implements customer-owned reconcile,
read-only observe and revoke with the official Kubernetes client. It takes an
explicit kubeconfig and context, not a RE8CH release token. The customer precreates
a named installation ConfigMap and Lease with locked UIDs; the Lease annotation
products.8iops.com/target-uid equals that customer's kube-system Namespace UID.
The identity file locks installationId, namespace, namespaceUID, clusterUID,
recordName, recordUID, leaseName and leaseUID. No secret value belongs in it.

The controller verifies the reviewed canonical package digest and exact renderer
output against the locked independent runtime. Install uses server dry-run then
atomic POST when absent; it refuses preexisting unrecorded objects. Later SSA
is non-forced and checks recorded UID and current resourceVersion. It never
copies host control-plane scope. The installation record is updated with CAS
and stores pending/OutcomeUnknown before each effect. A lost lease cannot apply
or finalize. A crash or uncertain effect blocks automatic replay, even after a
customer deliberately recovers the abandoned lease. observe is GET-only.

Lease ownership is advisory coordination, not a Kubernetes admission fence; the
controller checks ownership and a short local budget immediately before each
bounded operation. It does not steal an expired lease or run an unbounded loop.
Manual recovery after a failed run is explicit and separate; no retry can erase
an unknown pending record. Revoke uses UID/resourceVersion DeleteOptions only
for the two recorded runtime objects, retains the installation record and never
deletes customer Secret, DB, namespace or PVC. Resource deletion is not data
revocation or Stalwart account deletion; product-specific revoke hooks still
require separately qualified runtime APIs.

The repository Go CLI transports immutable OCI artifacts only. It is not the
SSA executor and cannot substitute for this customer controller. Delivery must
verify artifact signatures/provenance before supplying a reviewed package; the
controller does not claim a local digest alone proves publisher identity.

## Separate runtime and component scopes

The independent runtime consumes EIGHTI_DATABASE_URL, EIGHTI_OIDC_ISSUER,
EIGHTI_OIDC_AUDIENCE, EIGHTI_ORGANIZATION_RESOLVER and EIGHTI_LISTEN=:8080.
/livez is process health; /readyz is initialized database connectivity, never
business acceptance. The resolver must be trusted HTTPS and bind its subject
back to the independently verified OIDC token; the customer cannot select a
foreign organization through request headers.

The runtime owner is the 8i software producer. Agenttown and Stalwart are
separate named component owners in the customer recipe. Their workload/Service
and route inventory is explicit, not inferred from every object in a namespace.
The controller supports Deployment, StatefulSet, CronJob, Service, HTTPRoute,
TCPRoute and Ingress. It will not overwrite host tenant/admin/control/provider
objects. Retained PVC/configuration/cert/credential references are recorded as
retained, never read for secret values or written/deleted by this controller.
Customer storage is allocated separately; volumeClaimTemplates/hostPath and
privileged/host execution settings are refused in product components.

Each existing component adoption needs reviewedHandoff with exact expectedUID
and canonical expectedSpecSha256 in the approved package. No live existing
object is silently adopted. Revoke suspends CronJobs, scales StatefulSets to zero
while retaining their UID and data, removes stateless workloads and exposure,
and retains all declared data/configuration/credential references. Stopping a
CronJob does not revoke already-running Jobs; those require a separately
reviewed exact inventory and are not silently assumed removed.

This generic customer mechanism does not bootstrap or assume RE8CH production
permissions. The current production Stalwart lifecycle authority remains its own
exact reviewed inventory and writer. Nothing in these customer examples imports
or automatically executes that production inventory.

## Independent customer identity

Set identity.organizationResolverMode to json for a customer-owned HTTPS resolver
returning subject, organization and role after verifying membership. identity-rpc
retains the earlier array-shaped canonical Identity RPC contract; omitted mode
keeps that compatibility default. No Pillars or RE8CH endpoint is required.

An optional identity.caSecretRef names a pre-existing same-namespace Secret key
containing the customer trust bundle. It is mounted read-only and supplied through
SSL_CERT_FILE; certificate and hostname validation remain enabled. This bundle is
process trust configuration, so include every required customer root. The installer
does not create, export, rotate or remove the referenced Secret.

Set targetPlatform explicitly for the customer nodes. A platform absent from the
reviewed artifact profile remains unqualified even when its schema is supported.

## Promoted artifact and evidence scope

The runtime lock and both installation examples use the immutable image from
[release 51475950435](https://github.com/8iops/agent-gitops/actions/runs/51475950435),
built from `05202fd8796f34a4dd2818b892bc85dab3791b18`. The release records
the index digest and its Linux amd64 and arm64 children. The contract covers
31 core operations, 21 provider operations and custody snapshot version 1.

Verify actual execution and authenticated business behavior on the selected
platform after installation. This release has no customer execution evidence
for either child. The optional Stalwart and Agenttown installation profiles
remain disabled.

## Database prerequisites

Apply each pending migration in `runtime/8i/migrations` from 001 through 006,
in order, using the customer's migration identity. Record completed migrations
before upgrading because 004 creates tables without a replay guard. Keep DDL
and grant administration separate from the runtime role. Check inherited and
default privileges as well as direct grants.

| Migration | Runtime privileges on new tables | Installation authority |
| --- | --- | --- |
| 004_meta.sql | SELECT on `meta_instances`. SELECT, INSERT and UPDATE on `meta_objects`. | Provision the instance and its authorized Catalog binding before enabling Meta. |
| 005_activity.sql | SELECT and INSERT on `agent_activity_events`. | Keep the activity ledger append-only for the runtime. |
| 006_inbox.sql | SELECT on `inbox_routes` and `inbox_grants`. SELECT and INSERT on `inbox_messages`, with UPDATE restricted to `acked_at`. | Bind the tenant, recipient, agent, label and expiry to an immutable route. Grant each sender a separate expiry. |
| 007_delegated_reads.sql | SELECT on `active_read_grants`. INSERT only on `delegated_read_usage`. | Replace the deny-all view with an approved live projection before enabling delegated reads. RE8CH requires an identity-gitops Billing supplier Job for the projection. Keep billing grants separate. |
| 008_hive.sql | SELECT, INSERT and UPDATE on `hive_presence` and `hive_turns`. | Requires inbox routes and scoped sender grants. |
| 009_history.sql | SELECT and INSERT on `hive_events`. | Retains authorized task timelines. Agent routes and sender grants must remain valid. |
| 010_nodes.sql | SELECT, INSERT and UPDATE on `nodes` and `node_tasks`. | Needed only with `EIGHTI_NODE_AUTHORITY`. Identity must first release the node device tokens. |
| 011_hive_origin.sql | Existing table grants. | Apply after 006 and optional 010, then restart the runtime. Reapply if nodes are added later. Until then sends remain available without origin attribution. |
| 012_inbox_renewal.sql | EXECUTE on `renew_inbox(text,text)`. No new table privilege. | Set `renew_for` on routes and grants that should continue while their holder stays active. Leave it NULL for a fixed end date. Revoke through expiry as before: an expired row is never renewed. Restart the runtime after applying. |
| 013_usage.sql | Existing table grants. | Adds the subscription usage that a worker reports about itself. Restart the runtime after applying. Until then reports are refused and `list_capacity` lists cloud agents as unknown. |

Direct Agent routes use kind `agent` and an empty `thread_ref`. A `thread`
route requires a verified thread binding. Expire old routes before replacing
them. A reply requires an authorized route back to the sender. Verify a
recipient-only inbox read, acknowledgment and sender receipt in each customer
installation before relying on delivery. A receipt alone does not establish
that the recipient ran a model or completed work.

## Optional customer provider snapshot

`integration` binds a pre-existing customer custody Secret, an exact list of flat
file keys and `snapshotRevision`. Optional `stalwartOrigin` enables an external
Stalwart provider using `credential-files.json`; `upstreamBindings: true` uses
`upstream-bindings.json`. Mapping paths refer to `/var/run/eighti-custody/` files.
This configures provider adapters; it does not install or assume lifecycle
ownership of the provider. The complete provider trust bundle is supplied through
the customer CA reference above. No customer credential bytes belong in Git.

The same immutable runtime image prepares a bounded, pinned Secret generation in
an init container running as UID65532. Runtime reads credentials only from ordinary 0600 files in a
read-only memory emptyDir. Its O_NOFOLLOW and owner checks remain enabled. The
artifact must explicitly provide custodySnapshotVersion1 before this integration
qualifies; an older runtime image is refused.

With upstream bindings enabled, the renderer also mounts a separate read-only
projection of just `upstream-bindings.json` under `/var/run/eighti-catalog/`.
An updated runtime reads it before each catalog invocation. After kubelet
propagates a mapping update, tool names and identity assignments can change
without rebuilding or restarting the server. Use an empty object to revoke all
bindings. The customer controls this Secret. See the
[runtime credential mapping](../../runtime/8i/README.md) for per-subject tokens.

Credential changes are snapshot-restart: update the customer Secret and increment
snapshotRevision in an approved reconciliation. Verify the new Pod and provider
credential before retiring the old credential. A Secret update alone is not
reported as effective rotation. No automatic refresh or hot-snapshot guarantee is
provided. Revoke retains the Secret and all customer data.

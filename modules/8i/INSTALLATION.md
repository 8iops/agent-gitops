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
The runtime artifact must be the independent 8i software produced by this product. The old shared tenant-mcp image is forbidden. runtime.lock.json currently has no qualified artifact until the separate runtime implementation/build is complete. The artifact registry is producer provenance; it is not a
customer cluster, network or Identity binding. Registry pull access must be
supplied through a customer imagePullSecret if required.

## Actual producer blockers

This is a real deterministic render closure, **not yet a qualified portable
runtime**. The old shared producer is no longer an allowed product artifact. The independent runtime is being implemented separately; its actual digest/source and qualification results must enter runtime.lock.json before reconcile is enabled. Synthetic example zero digests are fixtures, never installable images.

`--require-qualified` therefore refuses the current artifact before writing
outputs. Until a real independent artifact is qualified, the installation record states activationPermitted=false and
rendered-not-installed. Do not apply the draft output to a customer environment
or label an anonymous health response as product acceptance.

Required next producer work: configurable canonical issuer and metadata,
explicit 8i registration profile without host/admin/provider tools, scoped
Identity RPC capability compatibility, and a reviewed initialization/migration
contract for the product DB. Then publish/sign the actual producer image,
update the lock, install on an independent compatible customer, verify an
authenticated user task, upgrade, and uninstall while retaining data. These
gates cannot be implemented by changing the module maturity label.

The minimal draft does not install ToolHive/operator-generated children, model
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

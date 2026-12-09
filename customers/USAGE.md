# Customer installation observations

8i runs as independent software with customer-issued scoped installation
credentials. Reporting is optional and uses a **different read-only identity**.
The product can install, reconcile and revoke without a reporting connection,
GitHub token in its cluster, tenant-mcp or a RE8CH backend.

The customer registry is an explicit disclosure/opt-in declaration. New customers
must default reporting off. RE8CH has authorized coarse product observations;
its declaration does not imply credentials, reader grants or a real installation
report already exist. Without actual data its page says **not reporting**.

## What is observed

Native CLI success persists a receipt atomically with its final record CAS:
compiled installer version/source/dirty state, applied runtime artifact/source,
installation profile, action/outcome and successful observation hour. This is
**applied**, not workload readiness or business acceptance. Failed/unknown
writes and GET-only observations do not refresh that success hour. A legacy
record without a native receipt cannot establish an installed product version.

The collector GETs only the exact installation ConfigMap and Deployment and
checks the operator-pinned record UID and recorded Deployment UID. After reading
readiness it re-reads the exact record and rejects a changed UID/resourceVersion;
these reads are not a cross-resource transaction. It reduces
raw data in memory to the strict `report.schema.json` allowlist. Public output
contains no namespaces, object names/UIDs, cluster IDs, endpoints, identities,
resource bodies, secret references/values, logs or exact event times. The
private grant digest is not published and does not prove API authorization.
Deployment readiness is an observation of replicas/generation, not an observed
running binary version. Actual API traffic and business verification stay
**not reporting / not verified** until separately implemented evidence exists;
REST operation counts do not cover all MCP activity.

## Opt in

Customer administration creates a dedicated short-lived reporting OIDC binding
and grants only exact `get` permissions for the two objects; the synthetic
`access/reader.example.yaml` is a template, not an applied grant. It grants no
nodes/Pods/Secrets or resource-list/write permissions. Before collecting, the
workflow probes positive reads and important negative permissions, including
create/update/patch/delete/deletecollection on the bound objects. These sampled
authorization checks do not replace reviewing the complete customer RBAC grant.

In the customer's reporting environment configure encrypted secrets:

- `CUSTOMER_KUBE_API_SERVER`: HTTPS API origin; `CUSTOMER_API_CA_PEM`: its CA.
- `CUSTOMER_REPORT_AUDIENCE`: the dedicated OIDC audience.
- `CUSTOMER_REPORT_BINDING`: private JSON with exactly `installationId`,
  `clusterUID`, `namespaceUID`, `recordUID`, `recordName`, `namespace`,
  `deploymentName`. Values identify only the approved product installation.

Keep transport and binding values private; the workflow creates mode-0600
files and emits only the allowlisted artifact. It runs on demand/every six hours,
independently of who reconciles the product. Native receipt time and observer
time remain separate. Only main-branch `customer-report` artifacts from this
repository are accepted by Pages, validated again before publication. Artifacts
expire after seven days; stale data is never turned into fresh success.

## Opt out and status

Remove the dedicated RoleBinding/Role and revoke the reporting OIDC trust, then
set reporting off in the registry. This neither uninstalls 8i nor changes its
separately authorized installation identity. There is no reporting agent or new
Secret installed in the customer's cluster.

The page distinguishes loading, reporting, stale, not reporting, off and error.
Missing, malformed, foreign or expired data cannot make a green installation or
usage claim. Product receipt age remains visible even when a fresh collector
reads an old record. No traffic counts or customer acceptance is inferred from
CI, a release, an Applied phase or ready replicas.

The initial observer supports only `scope: 8i-core` with an independently qualified
native core record. It does not apply that receipt to the customer's requested
optional components or observe another operator's Stalwart installation. Each
component needs its own qualified recipe, exact record/read scope and evidence
before claiming installation, revoke, readiness or usage for that component.

The reporting trust must constrain the producer repository, exact reporting
workflow, main ref and customer reporting environment. Never trust only a
caller-supplied audience or reuse the installation writer. Pages validates
producer provenance again; that is evidence validation, not customer RBAC.

Requested component choices come only from the canonical component selector
under `modules/8i/components`. RE8CH requests the five-module Agent environment;
Atlantic requests Stalwart only, a replaceable tool service. These are requests,
not installation or permission facts. No existing third-party hosting is
reported as installed or controlled by 8i. Component data/authority/revoke and
usage evidence must remain separate when future module recipes are qualified.

Revoking a legacy record without a prior artifact receipt leaves
`runtimeArtifact: null` and its prior version unverified. Only revoke may report
that absence; an applied installation without artifact evidence is rejected.
The execution package and the previously applied artifact are distinct facts.

Reporting accepts artifacts only from a successful reporting workflow run. A
failed matrix run is shown as an observation error rather than selecting an
older success and concealing the failure. No observation or failure refreshes
the previous native installation success hour.


Consent (`enabled`) and operational activation (`collectionEnabled`) are
separate. Initial collection is disabled for both declared customers. The
workflow matrix includes only customers with **both** flags enabled, so an
unconfigured customer creates no reporting job/environment and requests no
OIDC token. Enabling collection requires a separately completed customer reader
grant and private transport configuration; the declaration alone proves neither.
A consenting customer with no actual artifact remains **not reporting**.

# 8i product runtime

Independent Go module and executable. Build from repository root:

```
go -C runtime/8i build ./cmd/8i
docker build -f runtime/8i/Dockerfile .
```

No service-backend checkout, module, binary, Kubernetes token, kubectl, private
registry token, or RE8CH account is needed to build or start the product. The
workflow business methods were extracted from the recorded producer revision;
`tools.json` preserves its actual five-tool SDK schemas. Storage, identity,
sessions and HTTP startup are implemented inside this module.

Supply `EIGHTI_DATABASE_URL`, `EIGHTI_OIDC_ISSUER`, `EIGHTI_OIDC_AUDIENCE`, and
`EIGHTI_ORGANIZATION_RESOLVER`. `EIGHTI_LISTEN` defaults to `:8080`. The issuer
and trusted resolver must be HTTPS. Its default canonical Identity RPC response
is `[{tenant_ref,tenant_role,is_active}]`; exactly one active membership is
required. Roles are viewer/operator/admin; subject comes only from verified
OIDC. Customer extension mode `json` is explicit, documented below. No
client-supplied organization claim chooses the authorization boundary.

The customer's separate DDL identity applies `migrations/001_product.sql`.
Provision a runtime role with DML on the `eighti` product tables and schema USAGE;
never use a database owner as the runtime DSN. Startup refuses missing schemas
and never executes migrations. Existing workflow records are not silently
copied from the shared host schema; data transfer requires a separate reviewed
migration and acceptance.

`POST /mcp` registers only dynamic_skill_search, dynamic_skill_load,
dynamic_skill_submit, agent_directory_list and agent_session_describe. SDK
sessions are bound to verified subject, organization and role. Every tool call
refreshes bounded product-owned PostgreSQL presence. Display names and coarse
activities are stored for two minutes. `POST /v1/workflows/review` permits a
different organization administrator to publish/reject a draft. Workflow text
is data, never execution authority. `GET /v1/catalog` reads only the caller's
published audience from the separately provisioned Catalog SQL view. `/livez`
is process liveness; `/readyz` checks PostgreSQL reachability only.

Catalog invocation is implemented through the currently published audience and
exact revision/tool. Only an explicitly configured HTTPS endpoint with matching
bindingRef can execute. `EIGHTI_UPSTREAM_BINDINGS_FILE` names JSON mapping each
bindingRef to `{endpoint,tokenFile,caFile?}`. Token files must be private (0600 or
stricter); their bytes are read fresh, never inherited from the caller, printed,
or stored in operation receipts. Optional customer CA files add trust without
disabling hostname/certificate checks. Redirects are rejected. Only the existing
binding-reference auth mode is supported. Publication/approval/active-head writes
remain the existing versioned SQL protocol; no new unreviewed publication facade
or privileged base-table runtime grant is introduced. Notifications and automatic
MCP dynamic-tools projection remain separate follow-up coverage.

The canonical HTTP contract is served at `/api/openapi.json`; embedded Scalar is
served at `/docs/`, without remote assets, telemetry or stored authentication.
`POST /v1/skills`, `GET /v1/skills`, `/v1/skills/load`, workflow review, `/v1/agents`,
REST session create/describe/end, Catalog read/invoke and operation lookup share
the same product services as MCP where applicable. Authenticated REST requests
persist an operation before effects and retain terminal status including Unknown or leave Pending
for an uncertain outcome. Cross-subject/organization operation lookup is refused.
This does not establish idempotent replay for every core mutation or automatic
correlation for MCP transport; those are explicit coverage gaps.

The PostgreSQL MutationJournal backs the mounted Stalwart adapter. Atomic Claim
commits outcome_unknown before issuing exactly one write authority; the same key
cannot replay after restart. Provider 5xx/transport failure is recorded Unknown,
never a definitive rejection. Customer delivery remains separately verified.

Tests: `go test -race ./...` runs local SDK/HTTP and signed JWT rejection tests.
`python -m pip install -r qa/requirements.txt` followed by
`timeout 180s ./test-postgres.sh` starts exactly one disposable loopback-only,
digest-pinned PostgreSQL container and removes it on exit; it executes the real
five-tool MCP workflow, independent review, persistent reopen and organization
isolation cases. PostgreSQL tests explicitly skip without an opt-in DSN; a
release gate must invoke this script, not treat a default unit pass as database
acceptance. The tests are not production OAuth, deployment or user task proof.

## Optional Stalwart capability

The single binary mounts the independently versioned native adapter module.
Set `EIGHTI_STALWART_ORIGIN` to the explicit HTTPS customer provider origin and
`EIGHTI_STALWART_CREDENTIAL_FILES` to a JSON map of opaque credential reference
(`credential://stalwart/<org>/<32hex>`) to approved private projection files.
Every access reads fresh, rejects symlinks, non-owner files, permissions broader
than 0600 and files larger than 16 KiB. Projection shape is
`{credentialRef,tenant,subject,origin,accountId,expiresAt,credentialType,scopes,
accessToken?,username?,password?,managementDomains?}`. Supported modes are
`oauth-access-token` (fresh short bearer; automatic refresh is not implemented)
and `stalwart-app-password-v1` (username and app_ password). No Kubernetes API,
shared tenant-mcp binary, or remote collaboration resolver is used.

POST `/v1/connections` binds an approved credentialRef and scope subset into
8i-owned PostgreSQL metadata; GET lists safe metadata; POST
`/v1/connections/revoke` immediately denies subsequent provider access. Subject,
organization, origin, account, expiry and scope ceiling must match freshly on
every request. Existing opaque metadata migration requires separate approved
export; this runtime does not copy credential values.

OIDC validates issuer/audience/signature/expiry first. The default organization
resolver mode is the canonical Identity PostgREST RPC: POST `{}` with verified
bearer, response `[{tenant_ref,tenant_role,is_active}]`, exactly one active row.
Subject always comes from the verified token. Explicit mode `json` accepts the
customer extension `{subject,organization,role}` with exact subject equality.
No RE8CH endpoint is hardcoded.

Twenty adapter routes retain raw success responses and use X-Operation-ID;
errors share the product `{operationId,error:{code,message}}` shape. The product
projection `/api/stalwart/openapi.json` reflects that exact mounted boundary.
Credential rotation library routes are not mounted. Real customer custody,
Identity and provider deployment are not attested by synthetic fixtures.

Custody files must be ordinary files owned by the runtime UID (65532 in the
image), with mode 0600. Kubernetes Secret symlink mounts are deliberately not
read directly: approved customer custody may copy into a private emptyDir using
an init container and refresh it atomically through a custody sidecar, or use
a CSI provider that guarantees the same file ownership and layout. The runtime
remains nonroot and does not export Secret values.

Native Agent-town presence uses `POST /v1/presence/upsert` and `/end`. Apply the
additive `migrations/002_presence.sql` with the product migration identity before
starting this runtime revision; startup refuses a schema missing its columns.
No runtime auto-migration or elevated database credential is introduced. The
customer RE8CH upgrade wrapper is `operations/customers/re8ch/8i-presence.sql`,
generated with the existing bounded role checks and postconditions for data,
ACL/RLS, exact state types/defaults and enum constraint preservation. Legacy
Identity presence RPC writers must be stopped only after native consumer cutover
is verified. Federation, persistent registered Agent migration and private
runtime details remain compatibility gaps; this feature covers ephemeral session
presence and the native directory, not all historical Agent-town functionality.

Independent customer acceptance can use its own PostgreSQL, HTTPS OIDC issuer
(discovery/JWKS, configured audience) and HTTPS organization resolver. Set
`EIGHTI_ORGANIZATION_RESOLVER_MODE=json`; the resolver receives the original
bearer by POST and returns `{subject, organization, role}` after checking active
membership. The verified JWT subject must match the resolver subject; roles are
viewer/operator/admin. This mode does not call RE8CH or require a Supabase RPC.
Use a normally trusted CA (or `SSL_CERT_FILE` for a local customer test CA), not
TLS bypass. Local test identities, issuer keys and custody are disposable and
must not be represented as production customer authentication acceptance.

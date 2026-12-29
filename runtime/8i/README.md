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

The customer's separate DDL identity applies `migrations/001_product.sql`, then
`002_presence.sql` and `003_catalog.sql` in order.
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
published audience from its product-owned Catalog revision/head/audience tables. `/livez`
is process liveness; `/readyz` checks PostgreSQL reachability only.

Catalog invocation is implemented through the currently published audience and
exact revision/tool. Only an explicitly configured HTTPS endpoint with matching
bindingRef can execute. `EIGHTI_UPSTREAM_BINDINGS_FILE` names JSON mapping each
bindingRef to `{endpoint,ownerOrganization,allowedTools,minimumRole?,tokenFile,caFile?}`.
For delegated credentials, replace `tokenFile` with a `principalTokens` map indexed
first by authenticated organization, then by verified subject. Each value names
the private file for that identity. The caller cannot choose a token through tool
arguments. Missing identities have no fallback. The connector must independently
authorize the requested resource for that identity.

Replace the mapping atomically. Every catalog call checks the latest mapping.
An empty object revokes all bindings. A missing projection at startup leaves
other server routes available while the issuer provisions the mapping. Missing or malformed projections prevent
invocation until repaired. Only the operator controlling credential custody may
write this file because the mapping selects where a credential is presented.

Token files must be private (0600 or
stricter), owned by the runtime effective UID and opened as ordinary files
without following symlinks. Prepare Kubernetes projections into ordinary private
custody files before use. Their bytes are read fresh, never inherited from the caller, printed,
or stored in operation receipts. Optional customer CA files add trust without
disabling hostname/certificate checks. Redirects are rejected. Only the existing
binding-reference auth mode is supported. The binding owner must match the
published revision's verified owner organization. A nonempty exact upstream tool
allowlist independently bounds what a publisher can expose; metadata cannot expand
the installed credential's tool authority. `minimumRole` defaults to operator and
accepts viewer/operator/admin. Only an explicitly reviewed customer binding can
allow viewer calls; publisher metadata, arguments and provider readOnlyHint cannot
lower this threshold. External organization audiences must still meet the minimum
verified role. The generic native CLI invokes the same contract and cannot bypass
these customer-owned binding checks. Explicit audience grants share
approved invocation capability, never the credential itself. A second organization
cannot borrow a configured binding merely by copying its endpoint/reference.

Native Catalog management is `POST /v1/catalog/revisions`, `/audiences`, `/activate`
and `/revoke`, plus `GET /v1/catalog/publications` for the owner's state. Operators
publish immutable content-hashed revisions; audience replacement, activation and
revocation require the current expectedSequence. Audience changes take effect on
the next authorization read; revocation does not cancel an already authorized
in-flight upstream request. Revoked revisions cannot be reactivated. There is no
host schema, Identity migration or privileged legacy role requirement. Existing
RE8CH Catalog records are not implicitly imported or silently dual-written.

Tool schemas use the documented inline typed object/array/primitive subset in
OpenAPI, including properties/items/required/additionalProperties/description.
External schema resources, credentials in definitions, implicit authentication
forwarding, schema references/composition, provider-specific policy approval and
notification/dynamic MCP-tool projection are not claimed. Runtime validates tool
arguments before touching the bound provider. The private endpoint mapping and
fresh token files remain independently supplied customer configuration.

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


`qa/oidc_acceptance.py` runs against a deployed HTTPS binary and compares its live
OpenAPI to the runner contract before writing. It reads private 0600 bearer files
named owner/reviewer/viewer/foreign from a supplied custody directory. These must
be real, distinct authenticated subjects, with owner/operator and reviewer/admin
in one active organization and foreign/operator in another. Caller-controlled
claims or fake authenticators are not used. Refresh tokens once with the customer's
normal PKCE custody tool before running; this runner neither stores refresh tokens
nor automatically retries authentication failures. Runtime must have a matching
organization-owned upstream binding; its own HTTPS `/mcp` dynamic_skill_search can
be the real provider. A configured Stalwart credential reference is required for
full connection lifecycle; `--core-only` explicitly records that unverified gap.
The runner sends deterministic business flows and generated Schemathesis requests,
never prints token/body/header failures, and writes a private JSON report.

The real-OIDC acceptance runner explicitly configures every registered Schemathesis
check after loading OpenAPI. It reports invocation, applicable and non-applicable
counts separately; invoking fourteen checks is not fourteen effective assertions.
This runner has no framework creator-recorder or escalating peer-auth resource
pool, so the three automatic state/resource-ownership checks report N/A, while
actual session end, Catalog revoke and four-identity isolation are asserted in
its deterministic business flows. Missing-auth, unsupported-method and OPTIONS
probes carry honest coverage metadata and verify real backend Allow headers.
Generated positive and negative cases use the real custody auth provider through
`auth_storage`; intentionally invalid generated auth is retained, never replaced
with a valid bearer. There are no strategy filters, seed selection or automatic
refresh/retry on failure. A draft review rejects only a Pending draft; it is not
a published-workflow withdrawal API. A separate draft is used for reject tests.

Customer TLS frontends must preserve backend method dispatch and RFC Allow
headers. The tested standalone Nginx fixture delegates locally intercepted 405s
to a named proxy location with the original method and URI; it does not maintain
a second copied path/method inventory. Credential snapshots also remain explicit:
a short-lived upstream service bearer can expire while core APIs stay healthy;
renew the customer credential and reconcile a new snapshot before a safe retry.
The runtime does not impersonate an interactive user or silently refresh custody.

### External mail discovery

When Stalwart is configured, the authenticated `/mcp` endpoint adds
`stalwart_connections` and the mounted operations from
`/api/stalwart/openapi.json`. Names use `stalwart_` plus the exact OpenAPI
operationId. The input is the JSON request body. An operation returns its
operationId, HTTP status and response. The CLI wraps the same body in
`{"body": ...}` and requires `--approve` on POST.

Use this as a caller-authenticated Catalog endpoint. Require a verified user
subject, active organization and audience on every request. A shared service
token cannot represent the mailbox owner. Avoid publishing a second descriptor
under an existing tool name. Validate the chosen installation and audience
with a real consumer before activating a replacement. An unconfigured core
continues to expose only its five core tools.

| Surface | Operations | Required authority |
| --- | --- | --- |
| Instance lifecycle | Plan, create, update, suspend, resume, delete | Service Instance operator, outside the mailbox data API |
| Account and domain | Account query, metadata read, account provision and updates | Admin session, admin.manage connection, exact authorized domain |
| Connection | Register, list and revoke under /v1/connections | Caller-owned credential reference and granted scopes |
| Mail | Mailboxes, query, read, send plan and apply | mail.read or mail.send |
| Calendar | Calendars, query, read, RSVP plan and apply | calendar.read or calendar.respond |
| Contacts and files | Address books, queries, contact read, file list and read | contacts.read or files.read |

Keep management credentials separate from individual connections. Resolve
the active connection with `stalwart_connections` before each workflow.
The 8i reference is local to this installation. A Re8ch adoption receipt
must be verified independently by that user through the Re8ch connector.
Neither connector can import a credential by replaying the other's reference.

For acceptance, list tools as an ordinary user and an admin. Verify the
15 data tools and six admin-only tools against the published schemas.
Read a mailbox as its owner, reject another user and reject an ungranted
domain. Send a unique test message between dedicated accounts with an
approved plan and one idempotency key. Read the marker in the recipient
mailbox and check the reply in the sender mailbox. A submission ID alone
does not establish delivery. Check calendar, contact and file reads using
dedicated fixtures. For an isolated disposable connection, revoke, verify
that discovery removes it and check that a stale call is denied. Keep
the production mailboxes running. Record only operation IDs and outcomes.

### Instance and agent meta operations

Apply the optional additive migration `004_meta.sql` with the installation
authority. Give the runtime SELECT on `meta_instances` and SELECT, INSERT,
UPDATE on `meta_objects`. Only the installer may bind the verified service
subject, instance reference, Catalog owner and server to the active tenant.
Provision its matching instance object with a non-secret definition. The
current binding permits one instance per tenant in the product database.

`POST /v1/meta/operations` reads the active Catalog head and audience on every
request. Publish the exact instance binding under `integration.mcp.meta`.
Use protocol `local-openapi`, endpoint `/v1/meta/operations`, auth mode `caller` and identical tool and upstream names. External Catalog invocation rejects this class. The local handler never forwards the
caller token. Discovery returns only the active, authorized subset. The initial
implementation supports `agent.register` for an existing active account subject,
`definition.update` for the display name, and administrator `access.grant`
and `access.revoke` for nondelegable agent self-renames. Specify either an expiry
within 24 hours or explicit `lifetime: untilRevoked`. The latter survives
session loss and still requires the original tenant, instance, subject and
Catalog revision. Revocation invalidates pending changes.
Provider account creation and installation changes remain disabled.

Agent registration labels existing live sessions. It cannot create a heartbeat.
The task runtime and identity authority still own execution and authentication.
Plans expire in five minutes. Recheck the operation receipt before retrying an
ambiguous request. TestMetaHotReload exercises the real HTTP and PostgreSQL
path with a disposable issuer key and a local TLS identity resolver.

## Public Centurion directory

`GET /public/agents` is anonymous and does not exist unless the installation sets
`EIGHTI_PUBLIC_DIRECTORY`, for example
`{"organization":"re8ch","repositories":["8iops/agent-gitops"]}`. It returns each
Centurion's reference, name, whether it checked in within 10 minutes, and up to five
pull requests from the listed repositories that the activity ledger attributes to it.
List public repositories only. Messages, senders and exact check-in times are never
returned. Responses are cached for 30 seconds.

## Local nodes

A local node is a personal computer that runs an agent CLI for its owner. The
node program is `eighti node run` in `cli/8i`, and `apps/mac` wraps it as the
8i Mac app.

Apply migration 010, then set `EIGHTI_NODE_AUTHORITY`:

```json
{"endpoint":"https://api.re8ch.com/auth/v2/node","rpc":"https://db-rw.re8ch.com/identity/rest/v1/rpc"}
```

Without it, no node route exists and Hive hides the feature.

- Identity pairs the computer and issues its token. The token lasts one hour,
  names one node, one owner and one organization, and opens only `/v1/node/*`.
- Only the owner can list, dispatch to, cancel on or remove a node. An organization
  administrator cannot. This needs a signed-in Hive page or, except for pairing and
  removal, the plugin endpoint below.
- The computer opens outbound HTTPS only. `/v1/node/sync` is the heartbeat and
  waits up to 20 seconds for work, so any replica can answer it. The ingress
  must allow a 30 second response.
- A queued task expires after 24 hours. A task that had started is never sent
  to run again. The computer reports it as interrupted.
- Reports hold the reply, and the type, tool name, result and duration of each
  step. They hold no command line, path or output.
- `/v1/node/hive` lets the computer show the hosted agents its owner may message and the
  owner's other computers. It returns names, times and task counts. A CLI on that
  computer could use the node key, so it returns no message or reply and opens no
  dispatch.

## Plugin endpoint

`POST /plugin/mcp` gives Claude and other MCP clients the Hive capabilities.
It exists when `EIGHTI_PUBLIC_ORIGIN` is set, and signs users in through
`EIGHTI_OIDC_ISSUER`, which clients find in the protected resource metadata at
`/.well-known/oauth-protected-resource/plugin/mcp`. The Identity server must let
clients register themselves. The Claude plugin is in `plugins/8i`.

- Every tool calls an existing route in process with the caller's own bearer, so
  roles, audit records and redaction are the route's own.
- It keeps no session. Any replica can answer, and a release signs nobody out.
- A tool can name a workspace. The default is the one Hive opens. The account's
  active organization never changes.
- It is not a Hive page: device approval, and pairing or removing a local node, refuse it.
- It can list the caller's local nodes, dispatch to them and cancel. Each such task
  is marked, and the computer asks its owner before it runs, whatever its setting.
  A node program that does not send `X-8i-Node-Confirm: 1` never receives one.
- `get_task` can wait 20 seconds, so the ingress must allow a 30 second response.

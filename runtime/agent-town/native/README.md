# Centurion native runtime

The publisher renders with Python 3 and PyYAML. Run
`python render.py DIRECTORY BINDINGS IMAGE` from this directory. DIRECTORY is
the active re8ch Agent Directory response. Only names in the reviewed task
contract are eligible. BINDINGS is an authenticated inventory keyed by agentRef
with userId, runtimeUID, authorizationId, expiresAt and optional model. Do not infer an
account from a Cube alias. IMAGE is the attested agent-town-runtime digest that
contains native.py and verify.py. The renderer emits desired state only.

The platform owner must admit the exact objects through bounded SSA. The
dedicated re8ch-centurion namespace needs private image pulls, R640 scheduling,
rbd-r640 claims, restricted ingress and approved DNS/HTTPS egress. Provision
one broker-owned Secret named after each agent with suffix -model. Only the
relay sees model.json and session.json. These use the existing model custody
and session metadata shapes. Project agentRef and managedScope.models alongside
the exact scope IDs. Exclude UserHub bearer material. Rotate both files as a
single generation. A directory entry alone cannot grant access.

The init container checks stdio RPC, local Python bytecode compilation and
execution, storage readback. After Pod replacement, require the
same claim UID and readback without initialization. App health is local RPC.
Relay readiness is credential admission only. Before routing work, require a
real LiteLLM Responses turn, a task lease with no legacy holder and a durable
receipt. Do not publish the loopback event port, the model relay or App Server.

For isolated startup use `python render.py DIRECTORY --acceptance IMAGE`.
This mode does not mount credentials or run a relay and returns 403 for all POSTs.
The startup check uses --local for RPC, build and storage only. Check outbound
Git separately using git ls-remote through the configured Mihomo proxy.
Omitting model defaults to centurion-auto and still requires explicit permission
for the alias in managedScope.models and the upstream LiteLLM grant.

## Optional tenant tools

Leave toolOrganization absent for no MCP access. Native tenant calls follow
the account's current UserHub organization. Agents can list memberships and
select an organization with tenant_organization_context_select. The upstream
checks membership. Selection affects the account's other sessions as well.

Only the tenant-tools sidecar mounts the separate broker-owned <agentRef>-tools
Secret. Project session.json with the sealed agent session, agentRef and the
same managedScope userId, runtimeUID and authorizationId as the model binding.
An agent:identity ticket cannot replace a tenant session. The proxy reopens the
Secret projection per request. A local listener proves no upstream authorization.
Acceptance runs have neither a tools container nor a tools Secret.

For an enrolled agent, set deviceKeyId alongside toolOrganization. The private
tools projection must include device.seed (32 raw Ed25519 seed bytes) and its
own session.json. Never put key material in bindings or the workspace. The
proxy proves possession to UserHub at startup and on demand before lease
expiry. Rotation changes the Secret generation and invalidates the cache.
The identity proof is additional to the scoped GoTrue session. It cannot be
used as a tenant bearer or a LiteLLM credential.

For a tool-authorized binding, passwordLogin enables a USERHUB_PASSWORD
Secret key reference from <agentRef>-login on tenant-tools alone. The release
must provision this named Secret separately. An enrolled deviceKeyId suppresses
the password reference even if passwordLogin is true. Failed key verification
never enters password login. The device proof still needs an authorized tool
session. Password login requires the same unexpired session metadata and
authorization binding. It keeps the bearer in memory and signs in again near
expiry. Restart the tool container after rotating its environment secret.

The Centurion environment login workflow checks each 8i-<agent> environment
against its own UserHub subject and the published tenant MCP endpoint. This
read-only check neither provisions Kubernetes Secrets nor gives a model grant.

### Native Agy worker

Build the optional worker from runtime/agent-town with
`docker build --platform linux/amd64 -f Dockerfile.agy -t eighti-agy:local .`.
This image selects AGENT_TOWN_RUNTIME=agy and CENTURION_MODEL_SOURCE=agy-account.
The ordinary native image still defaults to Codex. Use a dedicated non-root
worker with its own persistent /state/agy (HOME) and /state/events
(checkpoints), writable by UID 10001. Provision an authorized Antigravity CLI
account in that home before dispatch. Set AGENT_TOWN_AGENT_REF and a finite
AGENT_TOWN_COLLEAGUE_EXPIRES_AT (ISO 8601 with timezone). Keep the existing
inbox forwarder on the same private loopback network. Permit the account's
approved Google endpoints and GitHub source reads through deployment policy.
Do not mount other accounts, relay grants, or control-plane credentials.
The existing Codex manifests and Cube guest are unchanged.

Only centurion-inbox and centurion-work are accepted. The worker runs a new
sandboxed CLI process for each attempt using the account's default model.
Completed receipts replay without inference. An interrupted attempt starts
a fresh conversation in the retained workspace. There is no provider fallback.
The health endpoint checks installation only. Verify account access with a
real accepted inbox event before routing traffic. Codex session history, MCP
onboarding and catalog lifecycle tasks are outside this worker's scope.

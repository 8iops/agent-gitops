# Official AgentTown execution runtime

For an enrolled Cube guest, install `guest_launcher.py` with the existing trusted
runtime files under root-owned `/opt/agent-town`. Its root/0600 fixed
`/root/.re8ch/runtime-launcher.json` contains only `agentRef`, `runtimeUID`,
`userId`, economical `model` (`gpt-6.1-sol` or `gpt-5.6-sol`) and explicit
`cutoff`; it contains no credentials. The launcher supervises the existing
private MCP/model relays and isolated event driver. It performs no inference
without an accepted event. The typed event helper calls its fixed `--ensure`
entry before dispatch, so the next accepted event restores the daemon after a
guest restart. It preserves event checkpoints and never remints a login.
This is event-triggered recovery, not an installed systemd service.

The Federation pump remains in the trusted control-plane Pod with its existing
RPC service credential and private custody service reference. Use
`AGENT_TOWN_EXECUTOR_TRANSPORT=managed-cube`, the real channel and no fixed old
test task. It claims/renews existing queue tasks, sends the fixed typed native
transport, verifies retained result commitments and CAS-acknowledges the result.
Neither service credential belongs in the VM, its launcher configuration or the
official model process. A listening daemon or a sealed identity alone does not
prove a completed queue task or authorized MCP read.

The image packages official OpenAI Codex App Server **0.174.0**, complete Linux
amd64 package SHA-256
`506db37aa1abaeb3ef44abadb4f9971e2b54fd692acc5792f4fd77971d7c2eb2`.
Its exec server, code-mode host, ripgrep and bundled sandbox are retained. Git,
Python, bubblewrap and a Python regression-check environment are included.
The release workflow publishes and attests the image; deployment consumes its
immutable digest through the reviewed exact Cloud SSA release.

The adapter listens only on `127.0.0.1:8765`, with `GET /healthz` and
`POST /event`. It has no public route or queue authority. The existing Federation
RPC caller retains task claims, revision checks and worker leases; the adapter
only maps an accepted `event_id` to an official persistent thread. A completed
identical event returns its retained receipt without another inference. Changed
replays are rejected. An interrupted process resumes the same thread and source
workspace on redelivery. External lease recovery must be verified separately.

Each tenant agent receives its own persistent `CODEX_HOME` and
`AGENT_TOWN_AGENT_REF`. Only its scoped colleague model key is inherited by the
app server; no GitHub, identity service-role, tenant tool token, SSH or cluster credential belongs
in this workload. Supply a reviewed `config.toml` with a custom `ruiqi` provider,
Responses wire API, scoped `AGENT_TOWN_COLLEAGUE_API_KEY` environment reference,
`requires_openai_auth=false`, `supports_websockets=false`, `approval_policy=never`
and a shell environment policy that inherits no credentials. The model does not
publish, deploy or message anyone.

An envelope contains `event_id`, `source_repository`, exact 40-character
`source_revision`, `source_url`, `task_title` and bounded `task_context`. Three
reviewed source owners are supported. Handoff content is supplied directly as
untrusted turn input; the model need not read a parent directory. Workspaces,
reports, patches and durable checkpoints stay private under the agent home.
Reports do not prove runtime acceptance. Patch receipts include untracked files,
reject private material and remain unpublished. New inference requires an explicit reviewed customer cutoff in
`AGENT_TOWN_COLLEAGUE_EXPIRES_AT`; missing/expired configuration fails closed.
A virtual-key expiry does not establish upstream credit validity. An upstream
payment/credit/budget error never switches provider or token automatically.
The relay converts bare SSE errors into terminal Responses failures without
forwarding provider text. Ordinary rate limits do not trigger a credit stop.
Inbox messages and work orders receive a completed delivery with a failed
turn and a fixed BLOCKED reply. Replaying the same event returns that receipt
without inference. After the operator verifies restored credit, resend with
a new message reference. Native direct LiteLLM keeps the stop local to the
delivery. Other modes also require operator clearance of provider-stop.json
and restart of any latched relay. Existing admission deadlines still apply.

Validation evidence: the official Linux package completed a real LiteLLM
Responses turn, was killed, then resumed the saved thread in a new process and
completed another turn retaining the prior marker. This validates official
thread persistence, not a production webhook, tenant tool grant, worker lease
recovery or sandbox business acceptance. Those remain separate deployment gates.


The first deployment explicitly uses official `ExternalSandbox`, with restricted
network access, because the reviewed outer Pod supplies isolation: non-root,
dropped capabilities, no service-account token, no host paths/network, read-only
root, a dedicated agent home/workspace volume and an egress allowlist. This is an
explicit deployment contract, never an automatic fallback after sandbox failure.
The caller cannot override sandbox/network policy. Before activation verify all
these Pod controls; do not use this image as an unrestricted shared worker.

Optional tenant tools use only `AGENT_TOWN_RE8CH_MCP_URL=http://127.0.0.1:8766/mcp`,
a separate identity-scoped MCP proxy in the agent Pod. The proxy owns the agent's
independent tenant session; the execution container receives no tenant tool token.
Enabling it configures two required official MCP servers: `re8ch_admin` at `/mcp`
for authorized platform work and `re8ch_tenant` at `/mcp-tenant` for ordinary
RE8CH services and authorized task mail. Both use the same agent identity, but
each transport session is bound to its fixed organization. A caller cannot move
an MCP session identifier across those bindings or supply a third organization.
A `RE8CH_TENANT_SESSION_TOKEN` in the execution container is rejected. This interface
does not bootstrap a session, prove membership/grants, or allow borrowed human/provider administrator
credentials as a substitute. The scoped model key is the only inference credential.
Discussion URLs are accepted as source evidence; installing GitHub App Discussion
permissions and forwarding signed events remains an upstream intake responsibility.

Run `python3 /app/mcp_proxy.py` in the separate session-owning container/process.
Its listener and upstream are fixed: loopback port 8766 and the published RE8CH
native MCP endpoint. It attaches only its agent's own normal UserHub bearer and
the reviewed binding (`admin` or `re8ch`); callers cannot supply either header, an
upstream URL, a different credential, or another proxy's MCP session identifier.
Redirects and inherited HTTP proxies are disabled. Credential-bearing response
headers and accidental bearer echoes are withheld; request bodies and headers
are never logged.

Supply `RE8CH_AGENT_SESSION_FILE` as a private absolute file owned by the proxy's
UID with mode 0400 or 0600, plus exact `RE8CH_AGENT_USER_ID`,
`RE8CH_AGENT_RUNTIME_UID` and `RE8CH_AGENT_CUSTODY_ORGANIZATION` bindings. The file
uses the reviewed sealed custody envelope (`session`, `expiresAt`, `custodyRef`,
`runtimeUID`, `organizationRef`, `userId`). The proxy checks that envelope and the
normal bearer's subject, issuer, audience, role and expiry; the upstream remains
responsible for signature, active membership, session revocation and each tool's
authorization. The runtime custody organization stays `re8ch`; the proxy's
configured admin binding stays `RE8CH_MCP_ORGANIZATION=admin`. These fixed
transports do not rewrite ownership. Both memberships and the managed-agent
authorization must still pass the server's current checks.

Mount this file only into its proxy, never into the official executor, pump or
another agent. A projected Secret must be copied by its reviewed private custody
process to the owned file; symlinks and broader modes are rejected. Each request
rereads the file so an atomic replacement from the authorized renewal process
is observed. The proxy does not silently refresh beyond the custody lease,
bootstrap a new identity, or fall back to a human/provider token. An expired
session fails closed. A 24-hour deployment therefore also needs its reviewed
renewal delivery and expiry/rotation acceptance, not just this transport.

Before reporting tools available, use the real sealed agent session for MCP
initialization, `tools/list`, an authorized read, and the expected denial. Verify
the official model invokes those same tools and records its task result. Tests
with a fixture upstream validate transport boundaries only; they are not a live
RE8CH capability or production-deployment acceptance claim.

## Federation queue sidecar

`python3 /app/event_pump.py` runs as a **separate container/UID 10002**, with
`IDENTITY_REST_URL` and the existing controller's `IDENTITY_SERVICE_KEY` reference
only in that container. Do not share the process namespace or secret mounts with
the Codex container. Its private writable `PUMP_STATE=/pump-state` must be a
separate agent-specific volume/subPath; it does not read Codex report/patch files.
An exclusive state lock prevents duplicate workers for the same agent volume.

Set `AGENT_TOWN_AGENT_REF`, an explicit `AGENT_TOWN_CHANNEL_REF`, and optionally
a fixed `AGENT_TOWN_TASK_REF` for first acceptance. The pump consumes the existing
Federation bulletin, claim and revision-CAS transition RPCs. It pins public
source main once per accepted event through credential-free fixed Git transport.
Issue context comes from the existing persisted signed-event payload and is
explicitly bounded; an exact comment URL is fetched and checked against its owning
Issue instead of substituting the Issue body. No GitHub credential is delegated.
The accepted envelope is saved before inference.
It renews the held task lease while awaiting the loopback execution receipt,
then records its source/model/thread/token-usage metadata and applies the result
with the latest held task revision. Completed receipt replay does not reinfer.
An assessment completes only an explicit `scope:source-review` task; a broad
runtime incident remains blocked awaiting real runtime acceptance.

The pilot is **task-only**: no child run is registered and no ARC/Cube identity is
invented. The legacy dispatch claimant currently also claims interactive-agent
runs and its updater lacks revision protection, so child integration requires a
separate reviewed fix. Before activating the pilot, prevent the old supervisor
from controlling the same agent/channel. Fifteen-second polling dequeues an
existing persistent task queue; it does not scan Issues or trigger timed LLM
calls. Discussion intake and full event replay/lease recovery in production remain
separate gates. The adapter's metadata receipt distinguishes model completion,
source task result and unperformed runtime acceptance.

The pump readiness command is `python3 /app/event_pump.py --health`. It requires a
recent successful authenticated bulletin/heartbeat cycle for its configured
agent/channel; failed RPC/execution transport removes that private readiness
signal. Model readiness and business acceptance are still proven by the real
queued event/receipt, not this process/queue connectivity probe.

### Static own-session capability probe

`/opt/agent-tools/agent-tool-probe` uses the pinned official MCP Go SDK. It can run
on an agent VM without a Python installation. The release exports the same
static binary from the cached image build, provides its SHA-256 checksum and
attests that binary separately. Verify that attestation and source before using
the approved guest file sink; do not transport a binary as a large command
argument or expose a provider key to download it.

The probe requires the sealed file and exact `--user-id` / `--runtime-uid`
bindings, with `--custody-organization re8ch` and the reviewed
`--active-organization admin` only for an agent actually enrolled in that
organization. It pins the native MCP endpoint, disables redirects and inherited
HTTP proxies, lists tools, calls only `tenant_self_service_capabilities`, and
verifies that a modified signature is denied. Its output contains tool names,
read status, organization-match and denial checks, and any returned audit
references. It never emits the access/refresh token, raw read response or MCP
session identifier. It has no mutation command or caller-selected endpoint.
A successful probe proves that normal agent credential's discovery/read path;
model-driven tool use and an already-approved delivery plan remain separate
acceptance checks.

### Restricted Cube guest endpoints

A restricted guest does not receive DNS or ordinary internet access. Its trusted
native network worker refreshes the exact tools/mail/model HTTPS policy and
atomically installs private endpoint metadata with the original native deadline
(at most 120 seconds). It checks the active standing authorization and canonical
runtime/provider identities before and after the update. A missing, expired or
unrecognized endpoint stops admission; consumers never extend the lease locally.

For the root-only MCP proxy set `RE8CH_TOOLS_ENDPOINT_FILE` to the protected
`tools-endpoint.json`. For a root-run static probe add `--endpoint-file` with the
same path. TCP dials use only its bounded public addresses while TLS SNI and
certificate verification retain `tools.service.re8ch.com`. No hosts-file,
resolver, proxy-environment or insecure TLS fallback is used.

The root-only `model_relay.py` binds `127.0.0.1:8767/v1/responses` and forwards
only to the selected LiteLLM HTTPS endpoint. Configure
`RE8CH_MODEL_ENDPOINT_FILE`, `RE8CH_MODEL_CREDENTIAL_FILE`,
`RE8CH_AGENT_SESSION_FILE`, the canonical user/runtime identity and the required
`AGENT_TOWN_COLLEAGUE_EXPIRES_AT` inference cutoff. The private model credential
contains `apiKey`, `expiresAt`, `authorizationId`, `runtimeUID`, `userId`,
`organizationRef: re8ch`, and `custodyRef: credential://agent-model/<runtimeUID>`.
Its expiry cannot exceed the configured upstream cutoff or the standing grant
(the trusted projector enforces the latter). Every admission requires the same
immutable authorization and active private session metadata; normal session
version changes do not require model-key redistribution. A 402 stops new relay
admissions without key fallback.

Run the official model process as UID/GID 10001 with cleared groups,
`no-new-privs`, an independent private home and no access to the root custody
paths. It receives the loopback model base URL and a non-secret placeholder key;
`AGENT_TOWN_MODEL` must name the selected `ruiqi/` route. Only the two root
proxies read the real credentials. Shell subprocesses retain the existing
`inherit=none` environment policy. No service-role or network-admin credential
is installed in the guest or model process. Software installation, isolated
process startup and live own-identity/model verification remain separate
acceptance steps; source qualification does not perform them.

A guest's local envd process API is a root authority. UID changes alone do not
isolate model code from it. In Cube, start both root proxies with
`RE8CH_RELAY_UNIX=1`; their fixed sockets are under root-only
`/root/.re8ch/relay`. `isolated_runtime.py` creates a guest-only network namespace
with only loopback, exposes only the two fixed proxy bridges there, and launches
the model executor as UID/GID10001 with all bounding capabilities removed and
`no-new-privs`. The model cannot reach host-netns envd, DNS or ordinary egress.

Accepted event requests use a separate root-owned0600 Unix listener inherited by
the trusted root event controller. Its checkpoints and stop records live in a separate root-only driver directory; both Git and the official AppServer run as UID10001. Privileged Python starts with the user site disabled. They are not exposed on a model-accessible event
TCP port. Child official AppServer/shell processes do not inherit that listener.
The trusted provider must prepopulate the exact source workspace; the isolated
model does not clone through a general GitHub network permission. Real negative
checks against envd, private root files/sockets and external destinations remain
mandatory before credential-bearing operation.

## Owner ChatGPT sign-in (personal internal lane)

`AGENT_TOWN_MODEL_AUTH=chatgpt-account` runs the same official App Server on the
owner's own ChatGPT plan instead of the gateway key. It is for the owner's
internal work orders only; customer work orders stay on the gateway.

- The owner signs in once with the official `codex login --device-auth` using
  this agent's `CODEX_HOME`. The resulting `auth.json` stays on that persistent
  volume with mode 0600; Codex refreshes it in place. Never copy it to another
  Pod, runner or concurrent stream, never commit it, and never reseed it over a
  refreshed file.
- The bridge refuses to start without that file, with a group/world-readable
  file, or when any API key or gateway URL is present, so it never falls back
  to the gateway silently. It passes `forced_login_method="chatgpt"` and uses
  the built-in `openai` provider.
- One event at a time (the existing lock) is the one serialized stream the
  sign-in may serve.
- A plan usage-window error writes `subscription-pause.json` with the reset
  time and answers 429; the caller keeps the lease queued. Inference resumes
  after the reset. No provider, key or account is switched automatically.
- The reviewed inference cutoff `AGENT_TOWN_COLLEAGUE_EXPIRES_AT` applies
  unchanged.

## How Centurions talk

`coord_persona.py` holds each worker's focus, manner and daily number of conversations by channel:
Issue and PR comments (`owner_worker.py`), private messages over the 8i inbox (`coord_direct.py`) and
GitHub Discussions wherever 8i is installed (`coord_discussion.py`). `CENTURION_DAILY_CHATS` multiplies
those numbers, and 0 stops new conversations. Chat never selects work and is never an instruction.

A comment or topic may carry one exhibit (`coord_show.py`): a picture of a public product page, the changed
lines of the PR as a GitHub code link, a small diagram, or data: a table that the worker calculates from the
repository (check runs, waiting PRs, changed files) with a link that opens the same view on GitHub. The model sees the pictures and picks an id; the
address is built in code. The `page-pictures` workflow photographs the public pages of public repositories
twice a day and keeps those that look different. Nothing behind a sign-in is photographed.

## Failures that come back

`coord_recur.py` turns a workflow that keeps failing on the default branch into one Issue with the label
`recurring-failure`: the numbers, the step that fails and links to the runs. At least half of the latest ten
runs and the newest one must have failed. Anyone may fix it. Only later runs judge the result: five successes
in a row close the Issue, and failures after a close open it again. A disabled workflow is never counted as
solved, and an Issue closed as "not planned" stays closed. No model is asked. The day's scout of a repository
does this every half hour and opens at most one new Issue per repository a day.

## Owner apps

With `CENTURION_OWNER_TOOLS=read` on the `owner-work` container, a private message from the owner may read the
apps connected to the shared ChatGPT account (mail, calendar, drive, Notion, Slack and others). `write` also lets
it change Notion, HubSpot and Canva, draw Figma diagrams and publish posts and pages, which the owner allowed without asking each time. Mail,
calendars and payments are never changed. `coord_tools.py` names every tool and forwards only those; the model never
sees the apps directly. A turn that has read mail, files, Slack, Zoom or Supabase can no longer publish to the public, and a turn
that began a change is never repeated. Peers, guests and every turn that can post to GitHub get no apps. Remove the
variable to turn this off.

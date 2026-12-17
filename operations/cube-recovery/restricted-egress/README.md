# Existing restricted Sandbox activation

Owner: #567. This is a one-time bounded activation contract, not a controller.
`release.json` pins the reviewed v0.6-compatible source, qualification and public
signed images. Component-specific `networkAgentRelease` records override the historical common source/qualification only for the network-agent artifact; proxy/net-helper locks retain their original provenance. The bounded Cloud SSA executor remains the only runtime writer.
Do not apply the full Helm release, delete a Pod, restart Cubelet, recreate a VM,
or change Eclipse's paused/running state to activate networking.

## Read-only plan

Read the exact existing Cube node Pod metadata and only container names/images,
container IDs/restart counts, readiness, network-agent configuration, and the
presence/names of ephemeral containers. Never read Secret values. Retain Pod UID,
RV and Cubelet container ID as guards; record Aurora/Eclipse provider IDs and
runtime UIDs. Validate the same isolated Pod netns, observed `cube-dev` gateway
and CIDR, absence of existing 8080/8443/9090 listeners, and that network-agent
uses `cube_egress_admin_url=http://127.0.0.1:9090`. Stop on an existing egress
service, unknown image/configuration, absent gateway or changed identities.

Run `snapshot.py --network-cidr OBSERVED --gateway OBSERVED` on the bounded
executor, streaming the exact Kubernetes Pod response into stdin without displaying
or retaining the full object. The extractor emits only the named metadata fields;
networkCIDR/gateway must come from the native read-only network configuration,
not user-created claims. Retain the first snapshot's Pod/controller UIDs and
Cubelet containerID/restart count as immutable acceptance baselines.

Provide that sanitized snapshot to `activation.py --snapshot FILE --stage STAGE`:

```json
{"metadata":{"namespace":"cube-trial","name":"cube-recovery-node-EXACT","uid":"OBSERVED","resourceVersion":"OBSERVED"},"hostNetwork":false,"controller":{"kind":"DaemonSet","name":"cube-recovery-node","uid":"OBSERVED","index":0},"cubelet":{"containerID":"OBSERVED","restartCount":0,"index":0},"containers":[{"name":"network-agent","image":"EXACT_CURRENT_IMAGE"},{"name":"cubelet","image":"EXACT_CURRENT_IMAGE"}],"ephemeralContainersFieldPresent":false,"ephemeralContainerNames":[],"networkCIDR":"OBSERVED_CIDR","gateway":"OBSERVED_GATEWAY"}
```

Container array order must match the real Pod; omit all other fields. No token,
key, credential env value, host topology dump or complete Pod export is input.

## Executor apply order

For **each** stage obtain a fresh snapshot and render the patch. Preserve the
Pod UID and Cubelet ID through all stages. Submit the exact patch first with
`Content-Type: application/json-patch+json` and `dryRun=All` to Kubernetes through
the published, authenticated bounded executor. A stale UID/RV is a hard failure:
read back and render a new plan; never remove a guard or force/replace a Pod.
Require successful server dry-run and review its only changed fields before
submitting the same guarded patch without `dryRun`. The executor must expose
these PATCH/subresource operations; SSA of a whole Pod is not a substitute.

1. `stage=network`: PATCH `/api/v1/namespaces/cube-trial/pods/{exact-name}`.
   Only `/spec/containers/{network-agent-index}/image` changes. Require the
   existing Pod UID and Cubelet ID/restart count unchanged, network-agent ready,
   its image digest equal to the release lock and persisted network handles
   unchanged. Its ordinary image restart stages only its own component.
2. `stage=proxy`: PATCH the same Pod's `/ephemeralcontainers` subresource. This
   appends the fixed proxy image in the existing netns, without hostPath,
   credentials, ports, volume changes or Pod recreation. The proxy drops all capabilities then adds only its native network/socket,
   CHOWN/SETUID/SETGID/DAC_READ_SEARCH set. It is not privileged and has no
   SYS_ADMIN. The net helper uses only NET_ADMIN/NET_RAW/SYS_MODULE. No other
   target or general-purpose command is permitted.
   `proxy-start.sh` generates a two-day CA entirely inside a root-only directory on existing `/dev/shm` tmpfs
   (verified filesystem type, no mount syscall);
   only file paths appear in the command. Never extract the key, run `set -x`,
   dump `/etc/cube/ca`, or put CA/key material into args/env/Pod fields/logs.
   Require loopback `/admin/v1/health` ready with `strict_https_port=true` and
   `bootstrap_status=ready` before proceeding. No policy means deny.
3. Before `stage=net`, check the existing private/proxy upstream routing still
   preserves original destinations and required DNS infrastructure. Do not
   change public/private CIDR allowlists. PATCH `/ephemeralcontainers` with the
   freshly guarded native helper. It uses only observed `cube-dev` gateway;
   check its TPROXY routes/rules against the native v0.6 helper contract.
   Reject broader rules, arbitrary port permits or private-range expansion.

Ephemeral containers cannot be removed or restarted as ordinary containers.
If one fails, stop and inspect redacted status; do not create another with a
new name or replace the Pod. The activation patch deliberately rejects duplicate
names. A future normal maintenance rollout may replace this bounded bootstrap
with regular sidecars and approved Secret-volume custody.

## Exact Aurora policy and trust

Keep both Sandbox instances restricted. Operate on Aurora's exact existing
provider ID `1ec5b2aff241444abfa0540eff315be1`, runtime UID
`43aafdd3-a1aa-4e90-9f65-9b0ae08eb436`; no Eclipse guest exec/state transition.
Get its network handle and policy hash from loopback `POST /v1/network/get`.
Use `policy.json` as `cubeNetworkConfig` in `POST /v1/network/reconcile` with
exact sandboxID, handle, current expectedPolicyHash, bounded idempotencyKey and
`dryRun=true`. Require successful preview, then apply exactly with dryRun=false.
Require `converged=true`, `restrictedHTTPS=true`, applied policyHash equal to
preview proposedPolicyHash, and follow-up get equality. Never put the domain
in ordinary `allowOut` (that bypasses L7).

Transfer **only** `/etc/cube/ca/cube-root-ca.crt` from the proxy directly through
the approved executor/envd private file sink into Aurora's root-owned trust
bundle. Verify its certificate fingerprint end to end and retain public system
CAs. Do not transfer either `.key`, disable TLS verification, or change the
mail service. The native proxy verifies the real upstream public certificate;
request/response audit is none and enabled-debug header dumps are suppressed.

## Acceptance and compensation

Run curl inside Aurora with verified TLS and bounded timeouts, discarding body:
`https://tools.service.re8ch.com/health` must complete an HTTP response (a route
404 is transport success; expected healthy route is confirmed by the owner).
Unrelated `https://example.com`, tools on port8443, plaintext tools, and direct
private/metadata destinations must fail without reaching those destinations.
Compare same Pod UID, Cubelet ID/restart count, Aurora handle/provider ID/runtime
UID, Eclipse phase/provider ID and memory state; none may change. Then proceed
to the normal CLI session/mail acceptance owned by the runtime writer.

On failure do not declare recovery: leave guests restricted and stop the native
net helper with TERM through exact ephemeral-container exec so its existing
trap removes **only its own** rules. Stop the proxy gracefully; its CA remains
private tmpfs until the container exits. Restore only network-agent's prior
locked image via a fresh UID/RV-guarded image PATCH and server dry-run. Never
remove ephemeral-container records, clear persisted state, restart Cubelet,
recreate a Pod or resume Eclipse. Verify unrelated/private traffic remains
denied and existing VM identities unchanged; otherwise report recovery_required
and escalate the exact owner, without weakening isolation.

## Existing helper with the wrong default gateway

The pinned script reads **`CUBE_SANDBOX_NETWORK_CIDR`**, assigns its own local
`SANDBOX_NETWORK_CIDR`, and derives TPROXY_ON_IP. Neither CUBE_TPROXY_ON_IP nor
an externally supplied SANDBOX_NETWORK_CIDR is an input. The helper supervisor
re-executes `/usr/local/bin/cube-proxy-iptables-init.sh up` every 30 seconds;
it has no mutable process-env or signal-based reload API.

For the already-running exact helper only, use `snapshot.py` to obtain a fresh
metadata-only snapshot including the helper name, and render `repair_net.py
--snapshot FILE`. Review the resulting target and command without executing it.
The sole bounded executor verifies the same Pod/controller UIDs, RV and Cubelet
ID/restarts immediately before its exact-container exec. There is no native
server dry-run for exec: do not claim otherwise or substitute an unguarded SSH
operation. Abort if any identity changed; verify again after execution.

The rendered operation SHA-checks the original immutable native script, saves
it unchanged inside the same ephemeral filesystem, and atomically installs a
thin wrapper exporting only the validated observed CIDR. A replay checks both
hashes; it refuses foreign or partly modified files. The wrapper invokes the
original **native `up` and `status`** commands. Existing supervisor iterations
then invoke the same wrapper, preserving configuration without restarting it.
No iptables command/rule is handwritten, no new controller/container/process
supervisor is introduced, and no Pod field/env is patched. If the original
script hash differs, stop and qualify the real image before any write.

Require two native status readbacks across at least one full 30-second supervisor
interval to show the observed cube-dev gateway for both transparent
ports, route table100 intact, proxy health ready, Pod/Cubelet IDs unchanged and
Eclipse memory/state unchanged. Then repeat Aurora's exact-tools positive and
unrelated/private/non443 negative probes. Native `down` through the wrapper
remains the existing bounded rollback path. Do not revert to the incorrect
gateway, remove rules outside native ownership, or create another helper.

## Native local-default route idempotency correction

Some iproute2 versions print `local 0.0.0.0/0 dev lo` as
`local default dev lo scope host`. The original native textual check therefore
tries to add an existing route and returns File exists on every supervisor
cycle. Native source PR Woomou/CubeSandbox#5 accepts those two exact spellings
on `lo`; neither a wrong device nor a different prefix matches.

After the CIDR wrapper is installed, render `repair_route.py --snapshot FILE`
from a fresh metadata-only snapshot. The sole executor applies the same
Pod/controller/Cubelet guards as the preceding repair. The command checks the
original script SHA, atomically replaces only its reviewed line115 and checks
the entire corrected file SHA before publication. It invokes the existing
wrapper's native up/status; replay accepts only the corrected full-file hash.
No raw firewall operation, route deletion, new helper or restart is introduced.
`repair_net.py` replay recognizes both reviewed native revisions. Require two
successful native up/status cycles separated by the existing 30s interval,
with correct observed gateway, unchanged VM/Cubelet identities and no reapply
warning. Counter observations must be taken within one short interval because
the original native up flushes/rebuilds its own chain and resets counters.

## Controlled public resolution

For delivery #572, update only the existing network-agent image through the
same `stage=network` guards. Keep the original proxy/helper, CA and VMs.
The native strict-host owner resolves only `tools.service.re8ch.com` on the
node. Its qualified response exposes `resolvedPublicIPs`,
`resolutionExpiresAt` and `resolutionHash`; no guest DNS permission is added.
Preview the same exact Aurora policy, review its public IP set and TTL, then
apply the same request with `expectedResolutionHash` equal to that preview.
A changed DNS set requires another preview. Require durable get readback of
the same policy and resolution commitment, restrictedHTTPS and convergence.

Run `resolution.py --response FILE` on that applied native response. It checks
exact Sandbox identity, policy commitment, canonical public IPv4 set, native
resolution commitment and unexpired deadline of at most 120 seconds. Transfer
only its public output to `/root/.re8ch/tools-endpoint.json` through the existing
private file sink. The CLI must dial those addresses only for the original
HTTPS hostname on port443, preserve that hostname for SNI/Host, verify TLS and
stop at the native deadline. Never add ordinary allowOut entries, open private
DNS, modify guest DNS/hosts, disable TLS verification or extend the deadline.

After the image change, first verify existing private envd file/process access
and original VM identities. Then test exact tools HTTPS, unrelated SNI on the
same resolved address, plaintext, other ports, and private destinations. All
negative traffic must remain denied. Normal Agent session and authorized mail
acceptance run only after those checks; renew native public metadata through
another reviewed native preview/apply when its short deadline expires.

After any controlled L7 seed is applied, **do not immediately downgrade to the
previous network-agent/BPF image**: its old ordinary-NAT behavior treats those
L7 entries as direct IP permission. Stop CLI/refresh, retain the corrected
image until the last native resolution deadline has passed (at most120s), and
confirm by native mapdump that the exact TAP has no unexpired L7 entries before
rendering a fresh guarded downgrade. Preserve proxy/helper/CA and all original
VM identities. Before any seed was applied, the ordinary prior-image rollback
remains available. Never weaken this expiry-and-map-readback fence.

## Managed maintenance bridge for the existing proxy (#750)

`renew-ca.sh` is the reviewed owner maintenance operation for the original
proxy. The exact release creates a dedicated, non-root Job and six-hourly
CronJob, whose service account can only get/exec the one named existing Pod.
Every invocation binds its observed Pod/controller/Cubelet identity before
and after maintenance and refuses an unknown controller or native signer hash.
It never recreates or restarts a Pod, container, Cubelet or VM.

The original private key stays in its original tmpfs. The operation renews a
30-day public CA when fewer than 14 days remain, verifies the same public key,
self-signature and validity, and uses native nginx configuration validation
and graceful reload. Certificate cache keys include CA generation so stale
leaves cannot survive the reload; policy shared dictionaries are retained.
Only public certificate metadata is logged. Expiry is not waived.

Every guest task must refresh this public CA into its system-preserving trust
bundle immediately before execution, verify the certificate fingerprint, and
fail closed if transfer or validity fails. This periodic bridge is confined to
the existing ephemeral boundary; normal sidecar/Secret custody and replacement
recovery remain a separate migration and must preserve original VM data.

The exact release access seed is reviewed alongside the release. It must be
delivered through the existing platform bootstrap Cloud SSA chain before the
static release; do not apply it using an alternate administrator identity.
Kubernetes RBAC cannot name-limit CREATE, so bootstrap admission must enforce
the exact release inventory and fixed maintenance role/subject rules.
The seed includes a fail-closed admission boundary for the release writer:
maintenance RBAC rules must exactly name the original Pod and dedicated SA,
and Jobs must use that SA with a zero-retry, 180-second execution deadline.
The initial admission/Role/RoleBinding/state seed is platform bootstrap, not
permission for the Agent task runtime to administer its cluster.

## Independent tenant resolution

Call `tenant_resolution.tenant_metadata` inside the trusted installation provider.
Supply its private `EIGHTI_MANAGED_PERMIT_SOCKET`, the installed namespace and
instance name, and the five managed-authority fields. Bind `read_instance(ns,
name)` to the current TenantServiceInstance GET, `list_sandboxes()` to the live
provider list, and `read_applied(sandbox)` to the authenticated native response
for that sandbox. Never take readers, socket paths or authority evidence from
event payloads or guest files. An exception denies projection. Discard any
previous records on failure. Default callers still receive tools and model records in
that order. For mailbox tasks, the trusted provider can pass
`include_jmap=True` to append a third record for `id.re8ch.com` under the
same applied policy and resolution commitment. Project only that record to
`/root/.re8ch/jmap-endpoint.json` through the private guest file sink.
Use each record only until its native expiry. A dial record grants no mail scope. This read-only adapter installs no network policy or credentials.
Aurora continues to use its separate fixed CLI.

## Replacement node review

For an unmodified recovery node, stream the named Pod GET into
`python3 recovery_preview.py` in the trusted executor. Retain only its hashed
baseline in private operator storage. Compare a second fresh GET with
`python3 recovery_preview.py --baseline FILE`. The report commits to a
single network-agent image delta and preserves the rest of the Pod spec.
It grants no authority, issues no requests and emits no patch. The older
single-use Job and its role remain tied to the previous Pod.

Before any activation, independently qualify the complete VM inventory,
native network state, listener compatibility, image provenance and rollback
availability. Require exact new authorization and compare the server dry-run
spec to the report. Stop on drift or an uncertain write. Network-agent
replacement affects every VM on that Pod. A separate proxy or helper addition
cannot be reversed by an image downgrade. This review excludes those Pods.

For rollback review, retain the trusted original preview and pass a fresh
upgraded Pod GET to `rollback`. Its installation-owned `read_drain` must
establish a continuing node-wide refresh fence, count at least 120 quiet
seconds on a monotonic clock and inspect every live TAP in native mapdump
after the wait. Bind complete inventory and zero active L7 entries to the
same snapshot. Never accept task-supplied evidence. Missing native evidence,
an unhealthy component or a changed Pod requires holding the image and
escalating recovery. Keep the fence through any separately authorized
rollback and post-change readback. There is no automatic rollback writer.

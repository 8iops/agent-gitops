# AgentTown official Codex delivery boundary

This bootstrap input does not install or start Codex. It is consumed by a
reviewed platform-root bounded release before an exact agent-runtime release.
The publisher must not grant its own access.

## Existing authority and required handoff

The current producer is `re8ch/service-backend`, chart templates
`agent-town-supervisor.tpl` and `agent-federation-controller.tpl`, with seed
`operations/releases/platform-root-seed/agent-town-runtime-bootstrap.yaml`.
Its existing supervisor grant is
`observability-chart-birfucate-metering-agent-town-supervisor`, bound to
`re8ch:release-executor:observability-metering`, with accepted state
`ssa-state-observability-chart-birfucate-metering-age-3384c4dc1f`.

Before the first product write, review and apply a handoff that removes the
supervisor Deployment and NetworkPolicy from the previous producer and prevents
its old release from reconciling them. Preserve the old accepted inventory and
receipt as evidence. Read back actual managed fields and authority before using
an exact force-conflict identity; never use blanket force/reset.

`agent-runtime-domain-tenant-infrastructure` is not this authority: its contract
and Role have neither supervisor names nor PVC resources. Do not reuse the
admin-api or PostgreSQL object names for Codex.

## Named bootstrap

`operations/releases/agent-town-codex-exact-release-access.yaml` seeds only one
20Gi RWO claim, one unprivileged ServiceAccount, a configuration ConfigMap,
accepted-state ConfigMap and exact Role/RoleBinding. Confirm the existing
customer storage class before bounded application. No Secret payload, create,
delete, cluster scope or exec permission is delegated to agent-runtime.

The exact release must use `requireExisting: true`, `prune: false`, and this
inventory only:

- Deployment `agent-town-supervisor`
- NetworkPolicy `agent-town-supervisor`
- PersistentVolumeClaim `agent-town-codex-home`
- ServiceAccount `agent-town-codex`
- ConfigMap `agent-town-codex-config`

The state ConfigMap is executor custody, not application inventory. The runtime
ServiceAccount has no RoleBinding and does not mount a Kubernetes API token.
Existing federation controller credentials and webhook routing stay separate.

## Runtime qualification before product publication

Use the official Linux amd64 App Server package, pinned by archive checksum,
and pin the containing image by digest after its build. Launch the official
`codex-app-server --listen stdio://` as a bridge child process; no service,
HTTPRoute, ingress or public WebSocket is needed. The bridge uses the existing
durable event/RPC contract and authenticated tenant identities.

First qualify one agent on the customer-selected worker. Persist its Codex home,
thread/session data and workspace on the claim. Verify an actual model turn,
correlated durable result and restart/resume before extending to ten isolated
processes/homes. Each process receives only its own scoped tenant credentials;
never provide identity service-role or GitHub administrator keys to Codex.
Neither a Ready pod nor a heartbeat establishes a completed model task.

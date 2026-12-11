# Agent GitOps repository

- Use signed commits and pull requests for every desired-state change.
- Never commit credentials or decrypted SOPS material.
- Pin images and OCI/Helm artifacts by digest.
- `clusters/re8ch` is the RE8CH customer desired-state root. The 8i product runtime, API, CLI and independent installation protocol are owned here.
- Keep product runtime Deployments excluded when their authority is `product-publisher` or `control-plane-direct`.
- Legacy RE8CH delivery contracts use their bounded cloud SSA writer. A separately reviewed customer-native invitation may authorize the independent 8i company to install/reconcile/revoke its exact inventory in RE8CH using customer-issued scoped credentials; this does not authorize reuse of legacy release credentials or bypass RBAC. Follow [the customer-native boundary](docs/CUSTOMER-NATIVE-BOUNDARY.md). Other customer environments follow their own explicit authorization policy.
- Pillars-infra is an optional infrastructure provider consumed through explicit customer bindings and standard interfaces. Do not require Pillars or tenant-mcp to run or qualify the 8i product.
- New services and missing tool descriptors must be resolved through their independently owned service and PostgreSQL Catalog publication, using PG Identity for authentication and domain/path routing for ingress. Do not publish or restore the shared tenant-api/tenant-mcp to add a tool or repair discovery. Its exact release is frozen in the executor and accepted-state selector. A legacy route is compatibility inventory, not the target architecture; replacing it requires real-consumer authentication and an explicit writer/accepted-state handoff.

- Before using RE8CH self-service or platform tools, read [docs/RE8CH-TOOLS.md](docs/RE8CH-TOOLS.md) and discover the current authenticated catalog.

## Shared developer context

- This repository is the desired-state authority for its own domain. The
  [service-backend developer-context declaration](https://github.com/re8ch/service-backend/blob/main/workspace/developer-context.yaml)
  supplies cross-repository navigation only and never overrides this file.
- Start every change from current `origin/main` in a task-specific `codex/*`
  worktree. Keep the base checkout clean; preserve dirty work before cleanup.
- A Codespace is an ephemeral developer machine, not a reconciliation
  controller. GitHub Actions and runtime read-back remain delivery evidence.
- Wiki, Projects and Gists are projections or task evidence. Stable context and
  desired state must be reviewed in Git; never place credentials in them.
- Public evidence follows the [shared privacy contract](https://github.com/re8ch/service-backend/blob/main/contracts/public-evidence-privacy/README.md).
  Public surfaces contain sanitized claims and commitments, never raw personal
  mappings, topology, telemetry, exact event timing or commitment nonces.
- Every change pull request must close an Issue. Every change Issue must belong
  to exactly one requirement Project declared in `governance/context.json`;
  use the `Others` Project when no narrower context applies.
- Keep permissions, dependencies, Code Quality and Dependabot configuration as
  static reviewed context. Put changing observations and investigation evidence
  in Discussions or the Observability Wiki, not in desired-state files.
- Run the validation suite once for each pull-request head. Do not repeat the
  same render, test or build after merging an already validated head.

## Supplier and customer data

Follow [the supplier/data boundary](docs/SUPPLIER-BOUNDARY.md). Product logic and
tests remain customer-neutral. Existing customer profiles are extraction backlog;
keep real customer records, identity mappings and credential values out of public
source and migration fixtures. Customer grants, data custody and acceptance remain
customer-owned. A migration declaration does not change the active writer.

## Agent presence (all runtimes)

Before editing any shared resource (Issue, pull request, branch, path or
cluster object), follow the
[agent presence protocol](https://github.com/re8ch/service-backend/blob/main/contracts/agent-presence/README.md):
list active `agent-claim` Issues on `re8ch/service-backend`, do not touch
anything another agent holds, claim what you will touch with a TTL, heartbeat
before every push or apply, and release with the outcome when done. This holds
for Claude, ChatGPT/Codex, Cursor, Gemini and in-cluster agents alike. With a
shell and token use
`python3 operations/agent-presence/presence.py` from `re8ch/service-backend`;
with GitHub tools only, use the Issue procedure in the protocol.

<!-- re8ch:agent-operating-rules:begin (managed by re8ch/service-backend agent-rules-sync; edit there) -->
## Owner approval model (all agents)

- The owner supervises after the fact and approves only in words. Never ask
  the owner to click Approve, Review deployments, Merge or Save, or to edit
  local settings files. A one-line verbal OK in the conversation is enough.
- Agent pull requests: once every check is green, the enterprise
  agent-merge-broker approves and merges with the Delivery App. Trigger it
  after CI turns green:
  `gh api -X POST repos/re8ch/service-backend/actions/workflows/agent-merge-broker.yml/dispatches -f ref=main`.
- Deployment Environments carry no human reviewer
  (`re8ch/service-backend` `operations/github-environment-gates/policy.json`);
  release workflows gate on their own validation, compile-sign and CI jobs.
- Nodes: use the Re8ch SSH Broker. Clusters: use the Re8ch Kubernetes tools and
  each cluster's own GitOps reconcile. Use the owner's computer or browser only
  when these cannot reach the target, and name the capability to add.
- A gate that still needs a person: automate it with an enterprise GitHub App
  and pin the mechanism in GitOps. If only the owner can do it (passkey,
  platform guardrail), state the gap and its permanent fix once.
- Ask first, in one line, only for irreversible or destructive steps: deleting
  production data or resources, force-pushing a default branch, revoking
  credentials, deleting customer-facing DNS.
- Safety comes from CI and pre-release verification: attach test or
  validation evidence to every change.

## RE8CH AI tool publication

- Public domain/path routing reaches independently owned services. PG Identity
  authenticates callers; the existing PostgreSQL Catalog owns service/tool
  registration, immutable revisions, audiences, bindings and discovery.
- Resolve missing tools through their owning service and Catalog publication.
  Do not add, publish or restore shared tenant-api/tenant-mcp, or start the same
  huge binary under a new name, to fix discovery or onboard another tool.
- Existing native/static adapters are migration debt. Preserve tool names,
  authorization and availability while moving their navigation/publication into
  the same database model. Protected management tools require a protected
  registration path; ordinary tenant submission must not publish or override
  them. Names such as platform_*, identity or OAuth do not justify permanent
  shared-process exceptions. Do not create a second active Catalog authority.
- A registered row or opaque binding format is not proof of callable authority.
  Verify the exact endpoint, active revision/audience, Ready binding and real
  caller delegation before invoking. Missing resolvers fail closed.
- Cutover includes route, metadata/callback, writer and accepted-state handoff.
  Prove real-consumer calls, denial and reconnection; keep independent-service
  failure isolated. A Ready Pod, HTTP 200 or passing CI does not complete it.
<!-- re8ch:agent-operating-rules:end -->

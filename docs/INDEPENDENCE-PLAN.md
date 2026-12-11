# Independence from the RE8CH cluster

Goal: agent-gitops is installable on any cluster and is installed on RE8CH the
same way any customer installs it, as pillars-infra/network-gitops already does.

## What pillars-infra does

- A product installer (Rust) plans and installs into a customer-owned cluster
  with the customer's own kubeconfig. No service-backend or RE8CH account.
- The customer holds a recipe and catalog pinned by SHA-256. An installation
  record lives in the target cluster (`kube-system/pillars-network-installation`).
- Each customer is promoted once from the legacy RE8CH SSA executor to this
  native steady-state mode. RE8CH is listed as a customer with a public native
  receipt badge.

## Where agent-gitops stands

The 8i Rust CLI (`cli/8i`) already does plan / install / reconcile / revoke with
a CAS installation record, and `modules/8i` renders a core profile. It is not
yet qualified on a real cluster, and RE8CH still receives everything through the
legacy SSA executor.

The bigger problem is scope. [independence.json](../contracts/independence.json)
classifies the 33 ReleaseContracts:

| Class | Count | Destination |
| --- | --- | --- |
| Town product (8i runtime, catalog runtime, AgentTown) | 5 | Stays; delivered by the native installer |
| Atlantic mail | 4 | Handoff thread |
| RE8CH host platform (tenant API, PG facade, ToolHive, LiteLLM, MCP registry, Cube, conformance, ...) | 24 | RE8CH-owned repository |

Most of this repository is RE8CH platform desired state, not the product.

## Steps

1. Qualify the 8i core profile with `eighti install` on a disposable cluster
   (kind), with synthetic OIDC and PostgreSQL: plan, install, upgrade, revoke
   with retained data.
2. Add AgentTown and catalog runtime as installer profiles.
3. Promote RE8CH: run `eighti plan` against RE8CH with a RE8CH-issued scoped
   credential, adopt the five town-product objects, retire their legacy
   contracts. Mail stays stable throughout because mail contracts are not
   touched here.
4. Move the 24 RE8CH host contracts, their releases and `clusters/re8ch` to the
   RE8CH-owned repository, one domain at a time, keeping the same executor so
   there is never a second writer.
5. Publish a RE8CH native receipt badge and usage report like pillars.

## RE8CH host migration order

Smallest and least coupled first, so each move proves the procedure before the
next. Contracts in the daily reconcile scope move last, together with
`operations/releases/scheduled-reconcile.yaml`.

| Wave | Contracts (object count) | Why this order |
| --- | --- | --- |
| 1 | gitops-system (1), doubao-auth (1), pg-re8ch-admin-ingress (1), auth (1) | One object each, not scheduled |
| 2 | cosyvoice (2), cube-egress-maintenance (2), cube-network-activation (2), credential-broker (3), llm-gateway (3) | Small, not scheduled |
| 3 | mcp-registry (7), pg-re8ch-mcp (7), api-conformance-system (9), ai-operations (13), tenant-infrastructure (15), cube-trial (25), toolhive-system (31), git-workspaces (59) | Larger domains |
| 4 | tenant-control-controller, tenant-provider-reconciler, tenant-crd-authority, api-conformance-runner-bootstrap, tenant-api-manager, toolhive-operator | Daily reconcile scope; move with the scope file |

`codex-archive` is held back: it stores agent conversations and may belong to
the town rather than RE8CH.

Per contract: copy contract, release and inventory to the destination with the
same field manager; the destination publishes a dry-run that shows no field
changes; then delete the contract here in the same review. The executor
identity is RE8CH's, so there is never a second writer.

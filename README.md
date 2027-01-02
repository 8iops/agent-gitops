# 8i

8i runs AI agents on your infrastructure. Each agent has an identity, a work queue and a receipt for each task.

[Website](https://8i.fyi/) · [Install 8i](modules/8i/INSTALLATION.md) · [Connect GitHub](https://github.com/apps/8i-agent/installations/new) · [RE8CH AgentTown](https://re8ch.github.io/agent-town/) · [Early access](mailto:business@re8ch.com?subject=8i%20onboarding)

## Customer deployments

| Customer | Install | Reconcile | Usage |
| --- | --- | --- | --- |
| RE8CH | [![RE8CH 8i Install](https://img.shields.io/endpoint?url=https%3A%2F%2F8i.fyi%2Fcustomer-status%2Fre8ch-8i-install.json)](https://github.com/8iops/agent-gitops/actions/workflows/static-release.yml?query=branch%3Amain) | [![RE8CH 8i Reconcile](https://img.shields.io/endpoint?url=https%3A%2F%2F8i.fyi%2Fcustomer-status%2Fre8ch-8i-reconcile.json)](https://github.com/8iops/agent-gitops/actions/workflows/static-release.yml?query=branch%3Amain) | [![RE8CH usage](https://img.shields.io/endpoint?url=https%3A%2F%2F8i.fyi%2Fcustomer-status%2Fre8ch-usage.json)](customers/USAGE.md) |

Install includes repairs. Reconcile replays an accepted artifact. [Usage](customers/USAGE.md) is opt-in.

## License

The 8i product source is licensed under [Apache-2.0](LICENSE). 8i is an early preview: the source is open, but installing it on your own is not ready yet.

- `clusters/` and `releases/` hold the RE8CH deployment. They are public for inspection and are not licensed for reuse.
- Third-party code keeps its own license: [Three.js](runtime/8i/cmd/8i/hive/THREE-LICENSE) (MIT), [CodexBar](https://github.com/steipete/CodexBar) (MIT, a submodule in `apps/mac/CodexBar`), [Scalar](runtime/8i/docs/SCALAR-LICENSE) (MIT) and [Cube Sandbox](operations/cube-recovery/vendor/LICENSE) (Apache-2.0 and listed components).
- The 8i, 8iops and RE8CH names and logos are not licensed.

<details>
<summary>Engineering guide</summary>

## Agent GitOps

This repository owns the 8i product runtime, OpenAPI/Scalar contracts, Rust CLI
and customer installation protocol. RE8CH is a customer deployment. Pillars-infra
may supply infrastructure through explicit customer bindings; independent 8i
operation and API acceptance do not require it.

## Supplier and customer-data boundary

8i operates as the supplier. Each customer controls its own data.
[Supplier declaration](contracts/supplier.json) · [Customer data boundary](docs/SUPPLIER-BOUNDARY.md).
Customer configuration extraction is planned; this does not activate new grants,
collection or a second writer.

## Requirement context

Every change closes an Issue in an allowed requirement Project. Use
[Others](https://github.com/orgs/8iops/projects/5) only when no narrower Project
applies. Cross-organization references use `owner/repository#number` or full
URLs. See [`docs/CONTEXT-MODEL.md`](docs/CONTEXT-MODEL.md).

## Authority

- `clusters/re8ch` is the RE8CH customer desired-state root. Its production
  writes use GitHub Actions and the bounded cloud SSA executor.
- Independent customers can use the native Rust installer with explicit scoped
  customer credentials and their own environment policy.
- Product-publisher and control-plane-direct workloads remain outside this
  repository's runtime ownership.
- Secret values, personal mappings, topology and raw runtime evidence do not
  belong in Git or another public collaboration surface.

## Delivery

Reviewed changes compile deterministic, signed artifacts. `publish` creates a
new artifact; `reconcile` verifies and replays an accepted digest without
rebuilding it. Missing objects, concurrent changes, undeclared inventory and
unauthorized field ownership fail closed.

Runtime contracts cannot write RBAC, bind, escalate or impersonate. Bootstrap,
credentials, one-shot Jobs and protected storage stay outside replay ownership.
An SSA result proves execution, not service health; read-only observation is a
separate result and never invents rollback authority.

## Product module boundary

See [8i installation](modules/8i/INSTALLATION.md), [native runtime](runtime/8i/README.md)
and [Rust CLI](cli/8i/README.md). Runtime readiness, complete API acceptance,
upgrade and revoke with retained data are separate evidence gates. Optional
Pillars infrastructure integration and RE8CH customer rollout are tracked
separately from product qualification.

## Evidence and current contracts

Public evidence follows the shared
[privacy contract](https://github.com/re8ch/service-backend/blob/main/contracts/public-evidence-privacy/README.md).
Only coarse signed claims and randomized commitments are public. Restricted
observations belong in the private
[Agent GitOps Observations Project](https://github.com/orgs/8iops/projects/2)
or an approved evidence system.

- [Reconcile boundary](docs/RECONCILE-BOUNDARY.md)
- [LiteLLM authority](operations/releases/LITELLM-AUTHORITY.md)
- [Model gateway agent keys](docs/MODEL-GATEWAY-AGENT-KEYS.md)
- [Cube recovery authority](operations/cube-recovery/README.md)
- [Cross-organization context](docs/CROSS-ORG-CONTEXT.md)
- [Dynamic tools](docs/RE8CH-TOOLS.md)
- [Tenant API contract, Scalar reference and Schemathesis scope](api/tenant/README.md)

</details>

<details>
<summary>GitHub App access and supported integrations</summary>

## Vendor and consumer coverage

| Metal vendor | DevOps consumer | Integration scope |
| --- | --- | --- |
| Re8ch | [pillars-infra](https://github.com/pillars-infra/network-gitops/issues/572#issuecomment-7673978020) | Selected repositories and an App-authored reply. [Hosted webhook acceptance](https://github.com/8iops/agent-gitops/issues/957) is separate. |
| Re8ch | re8ch | Read-only App integration. Hosting grants no write access. |

8iops offers managed installation and operations with subscription and usage pricing.

[Install or request 8i-Agent](https://github.com/apps/8i-agent/installations/new)
for your organization. Select only the repositories you want to share.
Your organization owner approves the installation. 8iops maintains one App
registration across installations. [Connect a consumer](product/github_apps/README.md#hosted-issue-trigger)
describes the separate identity and policy approval required before activation.

</details>

<details>
<summary>Capabilities and related repositories</summary>

<!-- 8iops-context:start -->
<!-- Generated by 8iops/.github context/render.py from .github/context.json. Do not edit by hand. -->

**8i** · product-source · for engineers, operators, agents

8i product source: Go runtime, OpenAPI contracts, native Rust CLI, customer installation protocol, Pages site and the GitOps delivery that runs RE8CH's self-hosted agents.

[Repository](https://github.com/8iops/agent-gitops) · [Pages](https://8iops.github.io/agent-gitops/) · [Wiki](https://github.com/8iops/agent-gitops/wiki) · [Project](https://github.com/orgs/8iops/projects/5) · [Organization](https://github.com/8iops)

| Related repository | Relation |
| --- | --- |
| [8iops/product-prd](https://github.com/8iops/product-prd) | product rationale, PRDs and ledger for 8i |
| [8iops/re8ch-plugin](https://github.com/8iops/re8ch-plugin) | client plugin for AI tools |
| [8iops/stalwart-agent-tools](https://github.com/8iops/stalwart-agent-tools) | mail and calendar tools deployed from here |
| [re8ch/agent-town](https://github.com/re8ch/agent-town) | RE8CH tenant showcase of self-hosted agents |
| [8iops/.github](https://github.com/8iops/.github) | organization profile and context workflow |

| Capability | State |
| --- | --- |
| `workflows` | independent implementation in progress |
| `catalog` | SQL custody and object ownership transferred; independent runtime incomplete |
| `agent-town` | source transfer prepared; live writer retirement pending |
| `stalwart` | Agent update authority verified; complete lifecycle and independent API adapter pending |
| `product-management` | implementation in progress |
| `identity-adapter` | independent OIDC verification tested; full customer lifecycle pending |
| `installation` | customer controller prepared; native Rust and real Kubernetes qualification pending |
| `lifecycle` | bounded component controller prepared; live cutover pending |

Merged pull requests in the last 7 days: **89** (first 100 checked).

Latest release: [8i-mac-v0.5.0](https://github.com/8iops/agent-gitops/releases/tag/untagged-5bfa8ace1b0a14a2c7c5) ().

<!-- 8iops-context:end -->

</details>

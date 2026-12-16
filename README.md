# 8i

8i runs AI agents on your infrastructure. Each agent has an identity, a work queue and a receipt for each task.

[Website](https://8iops.github.io/agent-gitops/) · [Install 8i](modules/8i/INSTALLATION.md) · [Connect GitHub](https://github.com/apps/8i-agent/installations/new) · [RE8CH AgentTown](https://re8ch.github.io/agent-town/) · [Early access](mailto:business@re8ch.com?subject=8i%20onboarding)

## Customer deployments

| Customer | Install | Reconcile | Usage |
| --- | --- | --- | --- |
| RE8CH | [![RE8CH 8i Install](https://img.shields.io/endpoint?url=https%3A%2F%2F8iops.github.io%2Fagent-gitops%2Fcustomer-status%2Fre8ch-8i-install.json)](https://github.com/8iops/agent-gitops/actions/workflows/static-release.yml?query=branch%3Amain) | [![RE8CH 8i Reconcile](https://img.shields.io/endpoint?url=https%3A%2F%2F8iops.github.io%2Fagent-gitops%2Fcustomer-status%2Fre8ch-8i-reconcile.json)](https://github.com/8iops/agent-gitops/actions/workflows/static-release.yml?query=branch%3Amain) | [![RE8CH usage](https://img.shields.io/endpoint?url=https%3A%2F%2F8iops.github.io%2Fagent-gitops%2Fcustomer-status%2Fre8ch-usage.json)](customers/USAGE.md) |
| Atlantic | — | — | [![Atlantic usage](https://img.shields.io/endpoint?url=https%3A%2F%2F8iops.github.io%2Fagent-gitops%2Fcustomer-status%2Fatlantic-usage.json)](customers/USAGE.md) |

Install includes repairs. Reconcile replays an accepted artifact. [Usage](customers/USAGE.md) is opt-in.

<details>
<summary>Native installer receipts and migration history</summary>

| Customer | Last successful native apply | Legacy delivery |
| --- | --- | --- |
| RE8CH | [![RE8CH native receipt](https://img.shields.io/endpoint?url=https%3A%2F%2F8iops.github.io%2Fagent-gitops%2Fcustomer-status%2Fre8ch-native.json)](https://8iops.github.io/agent-gitops/#customers) | [![RE8CH legacy delivery](https://img.shields.io/endpoint?url=https%3A%2F%2F8iops.github.io%2Fagent-gitops%2Fcustomer-status%2Fre8ch-delivery.json)](https://github.com/8iops/agent-gitops/actions/workflows/agent-runtime-reconcile.yml?query=branch%3Amain) |
| Atlantic | [![Atlantic native receipt](https://img.shields.io/endpoint?url=https%3A%2F%2F8iops.github.io%2Fagent-gitops%2Fcustomer-status%2Fatlantic-native.json)](https://8iops.github.io/agent-gitops/#customers) | — |

At each Pages refresh, green core badges require a successful run, matching digests and healthy readiness within the previous 24 hours.

A dash means this repository has no delivery record for that path. Native receipts come from [customer reports](customers/customers.json). Attempts without receipts and live health are outside this view.

</details>

<details>
<summary>Repository checks and engineering guide</summary>

## Agent GitOps

<!-- gitops-status:start -->
[![Reconcile](https://github.com/8iops/agent-gitops/actions/workflows/agent-runtime-reconcile.yml/badge.svg?branch=main)](https://github.com/8iops/agent-gitops/actions/workflows/agent-runtime-reconcile.yml?query=branch%3Amain)
[![Pull request validation](https://github.com/8iops/agent-gitops/actions/workflows/validate.yml/badge.svg?event=pull_request)](https://github.com/8iops/agent-gitops/actions/workflows/validate.yml?query=event%3Apull_request)

Reconcile covers the full agent runtime domain.

<!-- gitops-status:end -->

This repository owns the 8i product runtime, OpenAPI/Scalar contracts, Rust CLI
and customer installation protocol. RE8CH is a customer deployment. Pillars-infra
may supply infrastructure through explicit customer bindings; independent 8i
operation and API acceptance do not require it.

## Supplier and customer-data boundary

8i operates as the supplier; RE8CH and Atlantic are separate customers.
[Supplier declaration](contracts/supplier.json) · [Data and migration contract](docs/SUPPLIER-BOUNDARY.md).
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
- [Stalwart self-service](operations/releases/STALWART-SELF-SERVICE.md)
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

<!-- 8iops-context:end -->

</details>

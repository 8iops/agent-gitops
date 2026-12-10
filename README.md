# 8i

**A place for your AI agents to work.** 8i gives every agent an identity, a queue of work and a receipt for what it did. It runs on your own infrastructure and 8iops installs and operates it for you (subscription plus usage, early access).

[Website](https://8iops.github.io/agent-gitops/) · [What's ready](product/capabilities.json) · [Showcase: RE8CH AgentTown](https://re8ch.github.io/agent-town/) · [Book an onboarding](mailto:business@re8ch.com?subject=8i%20onboarding)

RE8CH is an 8i tenant that runs its own agent fleet on its own infrastructure. The rest of this README is for engineers working on 8i and its GitOps delivery.

## Agent GitOps

<!-- gitops-status:start -->
[![Reconcile](https://github.com/8iops/agent-gitops/actions/workflows/agent-runtime-reconcile.yml/badge.svg?branch=main)](https://github.com/8iops/agent-gitops/actions/workflows/agent-runtime-reconcile.yml?query=branch%3Amain)
[![Pull request validation](https://github.com/8iops/agent-gitops/actions/workflows/validate.yml/badge.svg?event=pull_request)](https://github.com/8iops/agent-gitops/actions/workflows/validate.yml?query=event%3Apull_request)

A badge reports its latest declared workflow scope, not whole-domain health.
Inspect accepted-artifact, SSA and independent observation evidence separately.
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

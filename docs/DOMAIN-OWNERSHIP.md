# Product, host and delivery boundaries

[api/ownership.json](../api/ownership.json) records the reviewed classification.
It changes no endpoint, database role, ReleaseContract, field manager, credential
custody, accepted state or runtime permission.

Business ownership means responsibility for behavior and data invariants.
Implementation ownership identifies executable Go/Python/SQL source. A delivery
writer is allowed to publish particular objects and fields. A host capability is
a service the product consumes. These roles must not be inferred from a namespace,
repository name, legacy field manager or one visible Role.

| Area | Business and data boundary | Current delivery / implementation |
| --- | --- | --- |
| Agent workflows, directory and session description | Agent product behavior; Identity derives the actor, organization and presence authorization | Five real tools in the shared service-backend Go producer; documented in api/agent |
| Catalog | Agent consumes published schemas; 8i MCP tool-catalog business protocol owns registration, revisions, audiences, outbox and active head | Agent catalog runtime; Agent SQL/RPC source and regression custody; scoped PostgreSQL credential projection |
| Tenant/admin API, control and provider reconcilers | Host control plane, including workload, exposure, provider and shared operation ledger semantics | Agent GitOps currently publishes exact/domain contracts; source remains service-backend |
| PG facade versus database | The facade is an adapter, not owner of all databases it reaches | Agent exact PG facade; mixed-domain DB schemas; pg-identity actor/role authority |
| Identity and credential custody | Host Identity capability: OIDC, membership, grants, session and credential custody | Identity and producer source; not an Agent product engine |
| Mail | Optional collaboration product/provider consumes Identity trust | Mail runtime writer was transferred to Agent; the retired Identity mail writer must stay retired |
| Agent auth package | Conformance result proxy, not the shared authentication gateway | Existing narrow Agent auth ReleaseContract |
| 8i module | Product/host capability contract only | Activation disabled; no portable runtime extraction or installation completed |

## Existing writers remain authoritative

The current exact tenant API contract retains its historical observability manager;
the exact tenant control contract retains its established manager; the mail
contract retains its historical Identity manager. These are compatibility
identities, not evidence of another active reconciler. Authority transfer requires
separate reviewed object/field handoff and accepted-state evidence.

The normal domain compiler excludes platform RBAC, bootstrap, credential
provisioning and controller-generated children. There is a specific existing
exception: the exact tenant-provider contract includes the named provider
ClusterRole and ClusterRoleBinding. Its reviewed access grants get/patch/update
for those names and bind/escalate only the same named ClusterRole. This is neither
a universal denial of RBAC nor permission to broaden it. Keep the existing
[exception regression](../tests/test_exact_tenant_provider_release.py).

A single Role is not the union of a runtime actor's effective rights. Reviewed
contract, protected workflow identity, bootstrap authorization and accepted state
must agree. This document is not live RBAC evidence.

## Compatibility and change routing

The shared producer entries below describe existing compatibility custody.
They do not prescribe adding services to tenant-api. Public domain/path routing
must reach independently owned services; PG Identity supplies authentication and
PostgreSQL Catalog supplies registration, revisions, audiences and discovery.
Missing discovery or a new service must not trigger a shared tenant-api image
publication. Its legacy exact release is frozen. A canonical cutover must prove
the independent target, same-identity consumer authentication and an explicit
route/writer/accepted-state handoff before removing compatibility routes.

- Keep the 38 tools in [api/tenant](../api/tenant/README.md) as the **host integration
  facade**. It still projects the existing MCP transport and producer schemas.
- [api/agent](../api/agent/README.md) selects five existing Agent tools. It is not
  a new Go runtime, new API route or claim that all product data moved here.
- Dynamic Catalog tool schemas are versioned database publications, not a
  fictional static catalog tool. Keep source schema hashes, audience, revision,
  active-head and outbox semantics. Do not add a parallel registry.
- `operation_get` remains the shared host ledger interface. Do not fork it into
  an Agent-owned operation store.
- Route product API/UX changes through Agent and the independently owned service.
  Treat existing shared producer references as compatibility custody only. Route
  membership/OIDC/custody/SQL-role changes through Identity/shared data review.
  Route namespace, RBAC, storage and execution trust through the host owner.
- Preserve existing tool names and authorization. An API/MCP adapter does not
  become the sole mandatory registration path: constrained database protocols
  remain the shared authority.

No live observations, secret material, personal mappings or production snapshots
belong in this stable classification. Current execution evidence belongs in the
linked work issues; source presence is not a production deployment or migration.


## Current custody versus business ownership

Catalog SQL and its self-contained PostgreSQL regressions are now under Agent operations/migrations. Their immutable origin remains recorded in source-custody.json; no sibling Identity checkout is needed. The MCP tool catalog/publication business contract belongs to 8iops/agent-gitops. Existing-object database owner/grant handoff and producer compatibility are verified separately in service-backend#4388; the mixed billing/commerce/runtime/catalog domains of pg-billing route individually. The Commerce product/price/order catalog is a different domain and is not part of the MCP tool catalog. Canonical identity remains pg-identity. These classifications do not transfer physical databases, migration rights or runtime writers. Identity implementation also includes the real cloud-functions gateway and producer adapters, not only this repository.

To change executable behavior, identify the owning independent service and change its source through a reviewed PR; update only that service's delivery contract and any required Catalog revision. A shared producer reference does not authorize a tenant-api rollout. Catalog registration is a database publication, not a reason to create per-tool Kubernetes objects. Editing a projected JSON document cannot create an interface or authorize a data operation.

## Catalog source custody and database handoff

Agent now owns the Catalog audience/registration/outbox/notification SQL source and mandatory disposable PostgreSQL regressions in operations/migrations. Existing v3 and notification schemas are already deployed; the retained resources.yaml files are historical source, not automatic Job execution. In particular v3 contains schema-wide REVOKE and must not be replayed online as a handoff.

The historical v2 fixture is test-only. Source custody and CI success do not prove a physical DB owner or runtime-role transfer. The separately reviewed operations/catalog-handoff path must target only existing Catalog objects and record actual owner/grant readback. Canonical identity remains pg-identity; other billing/Commerce/runtime data does not move merely because Catalog source moved.

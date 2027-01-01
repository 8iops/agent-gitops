# Agent reconcile boundary

The scheduled Agent reconcile is a control-plane liveness check, not a replay of
every application object ever compiled by the repository.

```text
reviewed contract + signed digest
              |
              v
scheduled core scope ----> bounded SSA replay ----> Kubernetes read-back

generated domain snapshot --(explicit release_id only)--> bounded SSA replay
```

## Scheduled scope

`operations/releases/scheduled-reconcile.yaml` is the reviewed allowlist for the
daily workflow and its badge. It contains stable Agent control-plane authorities.
Adding a release changes the meaning and runtime of the badge and therefore
requires review.

Generated `agent-runtime-domain-*` releases remain valid signed migration and
recovery artifacts, but product object churn does not automatically enqueue them
in the daily matrix. Operators can still target any trusted contract with the
workflow's exact `release_id` input.

## Authority boundaries

- Git holds reviewed contracts, exact authorization and immutable digests.
- GitHub Actions verifies and replays one accepted artifact.
- Kubernetes is runtime authority and supplies health read-back.
- Secret brokers and bootstrap procedures create credentials and first-instance
  seed objects; the replay workflow does not become a credential orchestrator.

This first reduction intentionally leaves accepted-state compatibility in place.
Removing legacy blocked and history fields is a separate schema migration so a
scope change cannot silently alter rollback or recovery semantics.

## Trade-offs

The badge becomes narrower and more honest, but generated domain drift no longer
surfaces as a red daily Agent badge. That drift must be reported by validation or
an explicit observation workflow. Revisit the allowlist only when a release is
stable enough to be a control-plane dependency rather than an application
snapshot.

## Explicit force subsets

The bounded static release accepts either the legacy `force_object` string or a
`force_objects` JSON array, together with `force_takeover=true`. The inputs are
mutually exclusive. An array must be nonempty and contain distinct exact identities
already in the selected contract's force allowlist. Global and contract-protected
kinds remain forbidden. Validation, server dry-run and execution use the same
selector; a selector failure stops before operation materialization.

For compatibility, leaving both selectors blank retains the existing behavior:
a force takeover selects the entire contract force allowlist. Use an explicit
single object or array whenever the review authorizes only a subset. A supplied
`[]` is rejected and never interpreted as the legacy blank default.

This selection changes the bounded operation, not the signed objects or their
certified build source. Existing exact `reuse_digest` / `reuse_source_commit`
checks still require the current flat source and contract to match that build.

## Exact PG facade ownership repair

The dedicated PG facade contract permits force conflicts only for
`apps/Deployment/tenant-infrastructure/pg-re8ch-mcp`. Its other ten inventory
objects use ordinary SSA. This changes neither RBAC nor the runtime object
bytes and introduces no new writer. The existing explicit selector must be
`force_object=apps/Deployment/tenant-infrastructure/pg-re8ch-mcp`, with
`force_takeover=true`; leave `force_objects` empty. Normal releases keep force
false.

Before execution, compare fresh UID, full spec and field owners with the reviewed
runtime intent. The observed legacy `kubectl-set` image ownership is the repair
trigger, not permission to adopt unrelated spec changes. Publish a new signed
bundle for the changed contract, then run the same explicit-object server dry-run
before applying that exact artifact. An older signed bundle with the former
empty allowlist cannot be reused under the new contract. No resource outside this
one Deployment may be forced, and protected-object exclusions remain intact.

## Exact tenant control controller

`agent-runtime-exact-tenant-control-controller` delivers only the existing
`tenant-control-controller` Deployment. Its image and Sentry release identify the
same reviewed Python source. The domain compiler reserves that Deployment and
removes it from the generated tenant-infrastructure package; other domain
objects and the historical handoff source remain unchanged. The exact package
keeps the stable field manager, has no force allowance and is not added to the
scheduled daily matrix.

`operations/releases/tenant-control-exact-release-access.yaml` is a separate
bootstrap prerequisite: an empty named accepted-state ConfigMap and a namespace
Role/Binding for that state and the already-authorized Deployment. It grants no
Secret access, creation wildcard, runtime ServiceAccount privileges or additional
workload scope. The ordinary static release cannot seed these missing objects.
Review and server-preview this precise bootstrap through the existing authority
before runtime execution; source presence does not establish live permission.
Publish and verify the immutable image once, then preview/execute the exact
contract. Gateway route status or Namespace readiness does not replace external
HTTP v1/v2, rejection and cleanup acceptance.

## Scheduled state reader

The [bootstrap manifest](../operations/releases/scheduled-state-read-access.yaml)
grants the existing RE8CH Agent executor group one named ConfigMap GET in each
of two namespaces. It creates no release state. The cluster owner must preview
the two Roles and bindings through the reviewed bootstrap path and check the
existing group mapping before applying them. Verify the resulting selector
under its own workflow identity. An absent state remains unaccepted. A valid
state still requires separate executor permissions before replay.

## Merge gate

The required `render` check runs `operations/releases/reconcile_gate.py`. It reads
the permissions that `agent-runtime-reconcile` must prove absent from the workflow
itself. It rejects a pull request when a manifest here gives one of them to the
shared executor group in a scheduled namespace, or when a scheduled release has no
declared read on its accepted state. `re8ch/service-backend` applies the same rule
to the Roles it declares, in `tests/test_agent_runtime_reconcile_access.py`.

The gate reads manifests, not the cluster. Access that was merged but not applied,
or changed in the cluster by hand, still appears only in the scheduled run.

# Catalog commit notifications — retained schema and regression

This notification extension is already present with the v3 Catalog model.
Agent now keeps its source and verification, with the immutable origin in
[../source-custody.json](../source-custody.json). This move does not dispatch the
retained ConfigMap/Job, replay v3 online, or change any database owner or grant.
Existing-object custody handoff uses the separately reviewed
`operations/catalog-handoff/` path.

Committed Catalog mutations send a tenant fingerprint on re8ch_mcp_catalog.
The signal contains neither tool definitions nor authority. Gateway replicas
must re-query the existing authority view for their matching active sessions.
Rollback sends no signal; duplicate notifications in one transaction coalesce.
Immutable revision rules, audience rows, registration approval/revocation,
outbox and active-head semantics are retained.

A listener requires a direct or session-pooled PostgreSQL connection; transaction
pooling cannot maintain LISTEN state. Notifications are not durable delivery:
the Go consumer still needs snapshot reconciliation and reconnect recovery.
This source-custody change is not a new zero-loss event system or proof of live
consumer acceptance.

## Disposable PostgreSQL regression

```sh
python -m pip install -r operations/migrations/requirements.txt
python operations/migrations/catalog-notifications-v1/verify_local.py
```

The verifier uses only its uniquely named local PostgreSQL 16 container with an
ephemeral loopback port and removes it in finally. It loads Agent's historical
v2 fixture, retained v3 SQL and notification SQL. It verifies repeat application
in that disposable baseline, commit-only broadcast to two listeners, rollback
silence, registration withdrawal and unchanged bounded runtime privileges.
It has no Identity checkout dependency.

CATALOG_NOTIFICATION_GO_ROOT may point to an explicitly selected matching
service-backend source to run the existing old-session integration test as an
additional local check. It is optional and is not required for the self-contained
SQL CI job. No production database URL or user credential is accepted by the
verifier. Live invocation/revocation and actor authorization acceptance remain
separate from this disposable schema test.


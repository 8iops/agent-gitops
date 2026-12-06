# Catalog database ownership handoff

`migration.sql` transfers the existing Catalog objects to `re8ch_catalog_owner`,
with `re8ch_catalog_migrator` as its only inheriting member. The governed
creator retains PostgreSQL's ADMIN-only automatic membership; temporary INHERIT/SET
authority is granted by, and revoked from, that same executor within the transaction. Both roles are NOLOGIN and have
no elevated cluster/database attributes. This is an actual PostgreSQL object
ownership change, not a database copy or a replay of the v2/v3 bootstrap.

The exact boundary is eight Catalog tables, the audience-filtered active view,
the outbox-owned sequence, twelve exact function signatures and the optional
existing Catalog audience trigger function. Index ownership follows its table.
Canonical identity, shared schema ownership and other billing/publication
objects remain with their existing owners. Runtime role grants, RPC signatures,
function bodies, trigger definitions, active audiences and data are preserved.
Schema CREATE is granted only during the transaction for ALTER OWNER, then
restored; the new role cannot create arbitrary objects in the shared schemas.
Existing host database/schema administrators remain administrators: this is not
an isolation claim against a superuser or a schema owner dropping its schema.

The migration requires the existing audience and notification structures. It
rejects unexpected owners, missing signatures and pre-existing role inheritance
or unrelated privileges. A single transaction locks the small Catalog tables,
compares data fingerprints, definitions, non-owner ACLs and unrelated objects,
and rolls everything back on a failed assertion. It never disables audiences,
recreates a completed Kubernetes Job, exports a credential or adds canary rows.

## Execution and acceptance

1. Run `python operations/catalog-handoff/verify_local.py` on disposable,
   digest-pinned PostgreSQL 18 (the live major version) and PostgreSQL 16.
   Both simulate the non-superuser `supabase_admin` executor and its real
   pre-existing billing-owner inheritance. The test covers rollback and repeated execution,
   prior publication/read/revocation, cross-organization denial, old migrator
   DDL denial, non-Catalog isolation, unexpected inherited access and mismatched
   function signatures. `validate / render` requires the real PostgreSQL job.
2. Merge the signed source PR and the Identity retirement PR. Confirm the old
   v2 executable payload is absent from Identity's current release, inventory
   and write authorization source; preserve unrelated billing objects.
3. Use `platform_database_governance_inventory`, then preview the **exact merged
   SQL** with `platform_postgres_admin_sql`, `database=re8ch_billing`,
   `readOnly=false`, `transactional=true`, current inventoryHash and a linked
   approvalId. Execute once with its exact planHash and a stable idempotencyKey.
   No local database credentials or direct cluster write path is used.
4. Read back owners, memberships, schema CREATE denial, runtime ACLs, view and
   function signatures/definitions. Compare protected fingerprints from before
   and after. Distinguish accepted source from actual executed SQL. Follow
   existing authenticated Catalog consumer acceptance separately; a metadata
   ownership result alone is not a fresh OAuth/session acceptance.

Identity's old Kubernetes v2 ConfigMap is historical state and is not deleted
or replayed. Its former release RBAC retirement requires independent live
readback; source removal alone cannot revoke an already-issued identity. Keep
that remaining authority handoff visible until verified.

For a failed transaction no rollback write is needed. After a successful change,
prefer forward repair. Reversing ownership requires a separately reviewed exact
ALTER OWNER transaction with the same invariant checks; do not replay v2/v3 or
revoke shared runtime grants to undo the handoff.

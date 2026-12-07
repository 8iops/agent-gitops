# RE8CH customer 8i database bootstrap

This customer-only transition grants the existing `mcp_catalog_runtime` login
membership in `eighti_runtime` with membership-level INHERIT TRUE, preserving
the customer login NOINHERIT attribute and its existing Catalog active-view
permissions. The password and `mcp-catalog-database` Secret remain unchanged and
are never read/exported by these scripts. The 8i Deployment may reference that
existing Secret DSN. This is a transitional customer credential, not the product
role model: stop the old Catalog tenant-mcp pod after validated cutover, then
rotate into separately approved independent runtime login custody.

`eighti_owner`, `eighti_migrator`, and `eighti_runtime` are NOLOGIN, non-super,
without CREATEDB/CREATEROLE/BYPASSRLS. Migrator can explicitly SET owner but does
not inherit it. Runtime has only schema USAGE and DML on the five exact product
tables; it cannot migrate. PostgreSQL's non-super creator ADMIN-only membership
is preserved; temporary executor SET/INHERIT membership is removed exactly by
grantor. Foreign role memberships/schema ownership fail closed.

The generated SQL pins the SHA256 of `runtime/8i/migrations/001_product.sql`.
`generate-database.py --check` requires exact producer bytes and compares the
whole generated output. No historical Catalog migration is replayed. Canonical
BEGIN/COMMIT are removed because the governance API supplies the sole enclosing
transaction. Schema creation is handled explicitly with temporary DB CREATE
for the target owner, revoked immediately; remaining product DDL is verbatim.
No SQL here changes canonical Identity, Catalog ownership, or its existing ACLs.

Before platform preview, use `prepare-plan.py --expected-sql-sha256 <reviewed
sha256>` to emit the exact reviewed bytes; a mismatch emits nothing and fails.
Apply must additionally bind the platform preview's planHash and current
resource revision. This helper never performs preview/apply or reads credentials.
Do not execute using unguarded psql in production or split the transaction.

`test-database.sh` provisions one digest-pinned, local disposable PostgreSQL18
container and runs actual non-super creator bootstrap twice, runtime DML,
forbidden DDL and owner SET, creator ADMIN-only checks, and foreign-membership
rejection. All Docker commands are bounded and cleanup failure fails the test.
This does not establish customer production migration or runtime readiness.

Catalog migration 003 uses `generate-catalog-plan.py`: a one-time additive plan
for the established five-table product baseline. It rejects a missing baseline
or any preexisting/partial Catalog instead of hiding drift with IF NOT EXISTS.
The governance API supplies the single enclosing transaction and idempotency
receipt. Replay that receipt for a lost acknowledgment; never rerun the SQL.
It locks existing product tables briefly against writes, changes no legacy rows,
checks their owner/ACL/RLS state, and grants runtime DML only on the three new
canonical Catalog tables. It retains the explicit transitional login boundary;
it does not claim independent credential handoff. Use --expected-sql-sha256 to
emit exact reviewed SQL; a mismatch emits nothing.

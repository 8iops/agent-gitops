# Catalog audience v3 — retained schema history and regression

The v3 audience/registration/outbox model and notification extension already
exist in the governed database. This directory transfers their source custody
to Agent from the immutable Identity revision recorded in
[../source-custody.json](../source-custody.json); it does not introduce an
undeployed schema or apply anything online.

**Do not replay this v3 SQL against production as a custody handoff.** It contains
schema-wide REVOKE statements needed by the original upgrade. Re-running it can
remove rights outside the Catalog object set. Its ConfigMap/Job is retained
source history, not an instruction to enqueue a Job or add it to a release
cohort. Moving files, merging a PR or passing the local regression does not
change database owners, roles, runtime credentials or migration authority.

The actual existing-object database ownership/privilege handoff is separate,
narrowly reviewed under `operations/catalog-handoff/`. It must preserve the
existing Catalog rows, immutable revisions, audience checks, outbox and active
head. Do not substitute this upgrade script for that exact-object operation.

## Disposable local upgrade regression

```sh
python -m pip install -r operations/migrations/requirements.txt
python operations/migrations/catalog-audience-v3/verify_local.py
```

Docker is required. The verifier creates its own uniquely named local
PostgreSQL 16 container and removes it in finally. It loads the self-contained
[historical v2 fixture](../fixtures/catalog-v2.sql), upgrades twice, publishes
a sealed revision, checks exact-audience and cross-organization exclusion,
revokes it, repeats the historical upgrade, and checks that the runtime cannot
read the audience base table. No sibling Identity checkout, provider credential
or production endpoint is used. Repetition here is deliberately limited to an
isolated historical-upgrade test and is not online replay approval.

SQL bytes in migration.sql and resources.yaml remain identical to the original
reviewed source. The mandatory catalog-migrations CI job checks this equality
and runs the real PostgreSQL regression; a schema hash check alone is not the
database test.

The MCP tool/publication Catalog business contract belongs to Agent. Its
current physical location, data owner, migration executor and canonical
pg-identity actor authority are distinct roles. Commerce product/price/order
Catalog is not this model. Runtime Go behavior remains in service-backend.


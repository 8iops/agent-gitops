-- Product-owned Catalog. Apply with migration authority before runtime upgrade.
BEGIN;
CREATE TABLE IF NOT EXISTS eighti.catalog_revisions (
 owner_org TEXT NOT NULL CHECK(owner_org ~ '^[a-z0-9][a-z0-9_-]{0,127}$'),server_ref TEXT NOT NULL CHECK(server_ref ~ '^[a-z][a-z0-9-]{1,63}$'),revision_ref TEXT NOT NULL CHECK(revision_ref ~ '^rev_[a-f0-9]{64}$'),
 definition JSONB NOT NULL CHECK(jsonb_typeof(definition)='object'),tools JSONB NOT NULL CHECK(jsonb_typeof(tools)='array' AND jsonb_array_length(tools) BETWEEN 1 AND 64),created_by TEXT NOT NULL CHECK(length(created_by)>0),
 revoked BOOLEAN NOT NULL DEFAULT false,created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 PRIMARY KEY(owner_org,server_ref,revision_ref));
CREATE TABLE IF NOT EXISTS eighti.catalog_heads (
 owner_org TEXT NOT NULL,server_ref TEXT NOT NULL,revision_ref TEXT,
 sequence BIGINT NOT NULL DEFAULT 0 CHECK(sequence BETWEEN 0 AND 9007199254740991),active BOOLEAN NOT NULL DEFAULT false,
 CHECK(NOT active OR revision_ref IS NOT NULL),
 PRIMARY KEY(owner_org,server_ref),
 FOREIGN KEY(owner_org,server_ref,revision_ref) REFERENCES eighti.catalog_revisions(owner_org,server_ref,revision_ref));
CREATE TABLE IF NOT EXISTS eighti.catalog_audiences (
 owner_org TEXT NOT NULL,server_ref TEXT NOT NULL,revision_ref TEXT NOT NULL,audience_org TEXT NOT NULL,
 PRIMARY KEY(owner_org,server_ref,revision_ref,audience_org),
 FOREIGN KEY(owner_org,server_ref,revision_ref) REFERENCES eighti.catalog_revisions(owner_org,server_ref,revision_ref));
COMMIT;

BEGIN;
-- Only the installation authority supplies instance identity and its Catalog owner.
CREATE TABLE eighti.meta_instances (
 tenant text PRIMARY KEY, instance_ref text NOT NULL, service_subject text NOT NULL,
 owner_org text NOT NULL, server_ref text NOT NULL,
 UNIQUE (tenant,instance_ref)
);
CREATE TABLE eighti.meta_objects (
 tenant text NOT NULL, instance_ref text NOT NULL,
 kind text NOT NULL CHECK(kind IN ('instance','agent','grant','binding','account')),
 ref text NOT NULL, subject text, revision bigint NOT NULL DEFAULT 1,
 definition jsonb NOT NULL CHECK(jsonb_typeof(definition)='object'),
 expires_at timestamptz, revoked boolean NOT NULL DEFAULT false,
 PRIMARY KEY(tenant,instance_ref,kind,ref),
 FOREIGN KEY(tenant,instance_ref) REFERENCES eighti.meta_instances(tenant,instance_ref)
);
CREATE UNIQUE INDEX meta_agent_owner ON eighti.meta_objects(tenant,instance_ref,subject)
 WHERE kind='agent' AND NOT revoked;
COMMIT;

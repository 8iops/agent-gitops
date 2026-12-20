-- Run only under the reviewed installation authority with access to the
-- audience-filtered projection. No general Billing privileges for the runtime.
BEGIN;
CREATE OR REPLACE VIEW eighti.active_read_grants AS
SELECT '8iops'::text AS tenant, owner_org_ref::text AS owner_org, binding_ref::text,
       tool_ref::text, audience::text, scopes->>0 AS scope, revision_ref::text
FROM bifurcate_api.active_openapi_operations('8iops')
WHERE owner_org_ref='8iops' AND audience='https://eighti.service.re8ch.com'
 AND method='get' AND
 ((tool_ref='tool://8iops/agent-directory' AND path='/v1/agents' AND scopes='["agents.read"]'::jsonb)
 OR (tool_ref='tool://8iops/tool-catalog' AND path='/v1/catalog' AND scopes='["catalog.read"]'::jsonb));
GRANT SELECT ON eighti.active_read_grants TO eighti_runtime;
GRANT INSERT ON eighti.delegated_read_usage TO eighti_runtime;
COMMIT;

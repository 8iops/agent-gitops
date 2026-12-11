# Independent Catalog read adapter

Build `runtime/8i/Dockerfile.catalog-adapter` with the repository as context.
The command exposes authenticated `GET /internal/mcp/catalog` and process-only
`/livez`. It reads only the existing `bifurcate.active_mcp_catalog` view, using a
read-only transaction and a connection limited to that view. No table creation,
publication, shared outbox acknowledgement or legacy Catalog fallback runs.

Supply `CATALOG_DATABASE_URL` through reviewed custody projection;
`CATALOG_OIDC_ISSUER`, `CATALOG_OIDC_AUDIENCE`, and
`CATALOG_ORGANIZATION_RESOLVER` pin PG Identity. Every request verifies the bearer
and fresh active organization. `X-RE8CH-Tenant` can detect a mismatch and cannot
select another audience. Snapshot hashes cover the complete visible descriptors,
revision, binding and organization. There is no application cache or stale read.

This is a read projection, not an upstream invocation resolver. Binding references
and tool names are preserved; registering a row does not prove its endpoint or
caller delegation. Existing protected/static tools remain on their current
execution path until the same Bifurcate model has a protected publication lane
and each replacement passes real consumer acceptance. This adapter rejects an
unexpected protected entry rather than silently reclassifying it as integration.

Deployment and ConnecTool origin switching require a separately reviewed exact
release, scoped database projection, independent ServiceAccount and production
consumer evidence. This source change does not switch a live route or publish
the legacy shared binary.

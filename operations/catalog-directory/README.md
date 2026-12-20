# Live Directory provider revision

From the repository root, run python3 operations/catalog-directory/revision.py "$AUDIENCE" with the verified 8i supplier HTTPS origin. Review the generated document with the Catalog publisher. Use PostgreSQL jsonb digest computation and the fixed no-argument GET input schema (object with additionalProperties false). The Catalog tool is oas_list_agents. Its native operation is listAgents.

Require a valid audience-bound delegation and current organization membership at the provider. The caller cannot supply an organization. Publish only after validating the exact service binding, independent approval, tenant isolation and expiration with the live runtime. This command never writes Catalog state or issues credentials.

For a separate read-only tool catalog, add `--catalog` to the generator.
The resulting `oas_list_catalog` operation requires `catalog.read` and
`tool://8iops/tool-catalog`. Assign its distinct approved binding to
`CatalogBinding` in the existing customer-managed `EIGHTI_DIRECTORY_AUTHORITY`.
Omitting this field keeps delegated catalog access disabled. Native OIDC reads
remain unchanged. No publication, invocation or mutation route is delegated.

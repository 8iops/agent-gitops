# Live Directory provider revision

From the repository root, run python3 operations/catalog-directory/revision.py "$AUDIENCE" with the verified 8i supplier HTTPS origin. Review the generated document with the Catalog publisher. Use PostgreSQL jsonb digest computation and the fixed no-argument GET input schema (object with additionalProperties false). The Catalog tool is oas_list_agents. Its native operation is listAgents.

Require a valid audience-bound delegation and current organization membership at the provider. The caller cannot supply an organization. Publish only after validating the exact service binding, independent approval, tenant isolation and expiration with the live runtime. This command never writes Catalog state or issues credentials.

For a separate read-only tool catalog, add `--catalog` to the generator.
The resulting `oas_list_catalog` operation requires `catalog.read` and
`tool://8iops/tool-catalog`. Assign its distinct approved binding to
`CatalogBinding` in the existing customer-managed `EIGHTI_DIRECTORY_AUTHORITY`.
Omitting this field keeps delegated catalog access disabled. Native OIDC reads
remain unchanged. No publication, invocation or mutation route is delegated.

## Additional consumer organizations

An installation operator can optionally add a `Consumers` array to
`EIGHTI_DIRECTORY_AUTHORITY` for the 8iops provider. The default is empty.
Use one entry per approved active organization. Set `Tenant` to its exact
organization reference. Set `Binding` for the agent directory or
`CatalogBinding` for the tool catalog, or supply both distinct approved
bindings. Omit the field for a read the customer has not authorized.
Catalog reads also require the installation's existing catalog configuration.

Keep the primary tenant, owner, signing keys, audience and issuer unchanged.
Each binding must be unique across the entire installation, including the
owner's metadata operations. Consumer entries cannot enable metadata writes.
The shadow listener still requires the primary installation tenant and owner
to be 8iops.

Before rollout, verify each consumer's independent binding and revision in
`eighti.active_read_grants`. An owner-only projection cannot serve consumers.
The runtime checks the signed active organization, exact tool, binding, scope,
owner and audience against a single live grant, then checks the same revision
again when recording usage. Revoke the live grant to stop reads immediately.
Remove its configuration entry on the next deployment. Configuration alone
does not publish a tool, create an entitlement, or grant access.

## Installed providers

From the reviewed and signed deployment checkout, run
`python3 operations/catalog-directory/project_installation.py`. The resulting
single ConfigMap is published through the existing installation operator's
resource preview and apply operation. Confirm the returned SHA-256 and the
consumer's catalog before invoking anything. Projecting an empty array withdraws
all installed entries. Tenant-managed SQL publications remain independent.

The installation map is mounted as an optional directory. Every request
reopens the file. No restart or image replacement is needed for changes to
approved provider metadata. Scope approval, short-lived invocation issuance,
and provider credential custody stay outside this ConfigMap.

# RE8CH tools for GitOps agents

This is navigation guidance, not a grant or a snapshot of available tools. Read
`AGENTS.md` first. Tool schemas, deployment versions and authorization must be
verified in the current authenticated session.

For shared SSH, network-provider and remote-device navigation, follow
[the remote tool procedures](REMOTE-TOOL-PROCEDURES.md). Those procedures do not
contain credentials or replace live identity, target and authorization checks.

## Discover before operating

1. Use `tenant_organization_context_list` to identify the existing active
   organization. Re8CH Admin is the infrastructure organization; Re8ch is the
   application tenant. The selected organization is account-wide: do not switch
   it merely to make an operation succeed or assume another chat is unaffected.
2. Start ordinary tenant resource work with `tenant_self_service_capabilities`.
   Check supported operations, Ready namespaces and provider status. A grant is
   permission, not provider readiness or a completed instance.
3. Use the currently exposed **typed** administrator tools and their actual input
   schemas. For resource inventory use `platform_kubernetes_resource_read`; for
   database work first use `platform_database_governance_inventory`, then the
   bounded `platform_postgres_admin_sql` plan/read/apply protocol. The retired
   `platform_tool_catalog` / `platform_tool_call` bridge is not required and must
   not be invented when absent from the current tool catalog.
4. For a reviewed procedure outside those operations, use `dynamic_skill_search`
   and `dynamic_skill_load`. A workflow is guidance, not additional authorization.
5. Inspect complete operation results and audit references. A transport success,
   a Ready Pod or a declared tool name is not business acceptance.

## Preserve the delivery boundary

Static cluster changes follow this repository's reviewed GitHub Actions and
bounded Cloud SSA path. Generic Kubernetes apply, kubectl execution, SSH and
local kubeconfig are not alternative writers for a missing release permission.
Database writes use their exact reviewed SQL, inventoryHash, approvalId,
planHash and idempotencyKey; never export database credentials. Preserve the
existing source, object/field owner and accepted-state handoff requirements.

The live metadata may expose `platform_kubectl_exec` with an `argv` array. Use its
current schema for bounded named reads; presence does not authorize arbitrary
writes or impersonation. Never substitute an unlisted tool, another organization
or raw credentials when an authorized operation is unavailable.

## Verify tool updates end to end

Resolve a missing descriptor to its independent service owner, authenticated
endpoint and active PostgreSQL Catalog registration/revision/audience. Do not
turn a missing tool into a shared tenant-api/tenant-mcp image rollout or restore
that implementation as a fallback. PG Identity authenticates the caller; Catalog
publishes the service interface. Existing static platform tools retain their
reviewed owners and permissions. The legacy exact tenant-api release is frozen;
independent service delivery and read-only diagnosis remain separate paths.

Distinguish reviewed implementation, signed artifact, running image and the
current consumer's discovered schema. After a tool update, verify the actual
MCP `tools/list` result and a real authorized call, including the expected denial
when an installation binding or permission is missing. Do not call a deployment
complete from image readiness alone or diagnose a missing descriptor as a cache
problem without a fresh same-identity discovery response.

For example, the network product interfaces
`platform_network_product_capabilities` and `platform_network_product_delivery`
can be used only when exposed by the current session. Their deployed source does
not make them callable in a stale or incomplete consumer catalog. Report that
specific discovery gap and preserve existing installation/write guards rather
than bypassing the product interface.

Keep changing observations and private raw evidence in the linked work issues
and approved evidence stores. Update this guidance through signed PRs when the
actual discovery or delivery protocol changes; editing this page cannot enable
a tool or grant access.

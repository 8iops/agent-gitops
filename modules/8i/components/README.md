# Explicit component selection

This catalog describes requested composition, not installed software or authority.
The agent-environment preset groups LiteLLM, Agent-town, Sandbox, ConnecTool and
ToolHive. A preset never adds hidden dependencies: every member's mode must be
explicitly present. Stalwart belongs to the replaceable-service family.

The confirmed declarations are RE8CH's five managed agent-environment components
and Atlantic's managed Stalwart only. Atlantic's declaration contains no implicit
core, Agent-town, LiteLLM, Sandbox, ConnecTool or ToolHive installation. These files
do not authorize production writes, mail migration or adoption of existing services.

`managed` requests a product-managed module, `external` only references a service
and opaque authorization reference, and `disabled` requests no desired module.
Omitted components are also unselected. External components receive no resource,
write, delete or grant requests. Existing customer-managed/shared instances are
never adopted by changing the selection JSON.

No selected module has a qualified independent managed recipe in this catalog yet.
Its plan says `not-installable`, with no inventory or requested permissions. Recipe
qualification requires a reviewed implementation; editing a catalog flag or pointing
to a JSON path cannot make one executable. The existing qualified core installation
protocol and native exact-inventory guard are unchanged and not implicitly included.

Each managed module receives separate logical installation, record and Lease names;
its target identity and actual scoped authority remain required for a future real
module plan. The selection plan does not share a mutable inventory across modules.
When a previously managed module is omitted, disabled or made external, its record
and resource UIDs are preserved in a non-executable `review-retained-revoke` candidate.
A separate reviewed module revoke is required. This is never silent pruning. Changing
an installed module identity likewise requires a separate reviewed migration.

```sh
python operations/modules/selection.py modules/8i/components/customers/re8ch.json
python operations/modules/selection.py modules/8i/components/customers/atlantic.json
python operations/modules/selection.py customer-selection.json \
  --installed private-module-records.json --output NEW-PRIVATE-PLAN.json
```

The Python API is `resolve(selection, installed=None)`. Output is deterministic and
performs no network, credential, Kubernetes or delivery calls. File output is new-only
and mode0600 because prior installed identities and external references can be private.
Public pages must allowlist requested component/mode/status metadata, never publish
external endpoint/auth references or prior resource identities. Reporting installed,
Ready, business-verified or usage state requires separate real evidence.

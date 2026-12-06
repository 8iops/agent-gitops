# Agent-town source and authority handoff

8i owns Agent-town presence, session descriptions, directory, federation channels,
child-run dispatch and their SQL model. This package preserves the exact former
Identity migration source in ordered, hash-locked form. It is historical source,
not a request to replay already-applied bootstrap SQL or completed Jobs.

Canonical users, organizations, memberships, active organization and session
validation remain Identity capabilities. Existing compatibility RPCs still use
those canonical references; copying Identity users or removing authorization
checks is not an allowed way to make this product independent.

The ten former ConfigMap/Job objects leave Identity's current root, generated
release and write authorization. Shared namespace support and all other Identity
objects stay intact. `retired-identity-objects.json` lists only the retired names;
its rules are a read-only slice, never a replacement for the whole existing Role.
The authorized bootstrap writer must remove these names from old live write
rules and prove old writer denial before activating the new product writer.
Source removal by itself does not revoke live RBAC or an accepted old bundle.

No production DDL, role grant, writer activation or successful deployment is
asserted by these files. The current runtime extraction owns its independent
product schema and API; migrating existing rows or compatibility RPC ownership
requires exact reviewed live readback and a bounded transactional handoff.

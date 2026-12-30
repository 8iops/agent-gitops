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

### Incremental runtime image

The official release defaults to a full build. For changes limited to Python
sources copied to /app after the final RUN, use the protected main workflow.

```sh
gh workflow run agent-town-runtime-release.yml --ref main -f build_mode=python-only
```

The workflow verifies the parent image attestation against its signed source,
checks the signed descendant and reads Git blobs directly. It appends one
deterministic archive to the fixed parent. The candidate must preserve every
parent layer and runtime configuration and match the archive byte for byte before
receiving the commit tag. The runtime-image.json receipt records the parent,
compressed layer and source hashes. Release attestation and probe export still
run. Nodes without cached parent layers may still need a full download.

A refusal requires investigation. Run the default full build for dependencies,
earlier COPY stages, removals, official package upgrades or runtime configuration
changes. Import checks cover static module roots only. Continue normal tests
and cluster acceptance. To rotate the parent, review the accepted full image,
its signed source, recipe hash and COPY inputs together in python_layer.py.

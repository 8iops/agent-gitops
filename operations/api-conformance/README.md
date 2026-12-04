# API conformance release-projection consumer

The autonomous `agent-runtime-domain-api-conformance-system` bundle owns the
existing controller Deployment and its sealed code ConfigMap. The reviewed source
commit and source-file hashes are pinned in `release-projection-source.json`.
No local checkout of service-backend participates in runtime execution.

The platform-owned prerequisites are declared in
`release-projection-bootstrap.yaml`: the exact APIConformanceRun CRD schema, new
content-addressed code ConfigMap, and generated update-only domain Role. They must
be seeded through the existing bounded platform bootstrap before the original
require-existing domain release can execute. The consumer reader identity is a
separate prerequisite owned by service-backend's fixed bootstrap profile.

The native release entry is `.github/workflows/static-release.yml`, with contract
`contracts/agent-runtime-domain-api-conformance-system.yaml`. A new reviewed
revision is published once; any prerequisite-only retry reuses its certified OCI
digest and source commit. No executor widening, second controller, direct cluster
write, or automatic production trigger is introduced here.

A real post-apply consumer verification needs a fresh APIConformanceRun in the
fixed probe mode. Completion requires the controller to validate exact Job-owned
termination evidence; Deployment Ready and stored code alone do not prove the
consumer passed.

The bootstrap payload remains the reviewed initial handoff snapshot. Subsequent
controller-only releases use `fileSourceOverrides` to pin their source and byte
hash, and update the existing ConfigMap through the bounded domain release.
The controller source hash on the Deployment triggers rollout; the historical
bootstrap must not be replayed as an upgrade. Other source files and the pinned
v1 runner remain at their existing reviewed versions.

The v1 controller upgrade preserves the sealed runner protocol. Passing receipt
publication is run-qualified historical/advisory evidence and cannot recover a
shared current-target regression. Its first fresh end-to-end read requires the
separate auth-owned OIDC consumer policy to match the merged receiver workflow
revision; controller Ready alone does not establish result delivery.

The controller entrypoint uses a required content-addressed key in the existing
ConfigMap, explicitly mapped to `/app/controller.py`. The seven other source paths
remain unchanged. The original `controller.py` key is retained at its prior bytes;
only the versioned alias supplies the new Pod entrypoint. If Deployment reconciliation
precedes ConfigMap reconciliation, a Pod observing the previous ConfigMap cannot
mount its required alias and cannot start with the legacy entrypoint. This prevents
Ready from falsely identifying an old process as the new code; result delivery still
requires a fresh end-to-end run. The source lock records the legacy key independently
from the alias's original upstream source path. Historical bootstrap remains unchanged.

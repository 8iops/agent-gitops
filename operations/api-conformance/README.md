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

The next v1 diagnostic delivery maps both controller and contract through required
content-addressed keys. Either missing key prevents Pod startup; all eight legacy
keys and the prior controller alias remain unchanged in the same ConfigMap. The
sealed isolated runner keeps its existing image and source; only the controller
uses the new contract. This enables durable legacy early-error classification
without activating A2 or changing the external v1 result/receiver contract.

The controller's publication proxy egress is restricted to the reviewed ordinary
Pod identity and TCP port. Historical URLError records without a proven pre-dispatch
stage do not become retryable. Delivery completion requires both mounted code
hashes and a real result/receipt path; Ready alone proves neither diagnostics nor
publication. The source override must identify the actual merged upstream commit
before bounded release, with its controller/contract bytes verified unchanged.

The anonymous Identity target follows the observed Gateway image and its binary
source, independently of the delivery-workflow revision. The schema file is pinned
from that exact product source; the same schema bytes were reviewed in the earlier
anonymous contract check. Only its source, image and schema pins advance. Its two
read operations, request budget and disabled mutations remain unchanged; other
targets and authenticated lifecycle acceptance are outside this delivery.

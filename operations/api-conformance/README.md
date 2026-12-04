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

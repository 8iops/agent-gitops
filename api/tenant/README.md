# Host integration facade — existing tenant API

The 38 existing tools stay compatible. This is the host integration facade, not an independent Agent product API. The producer remains `re8ch/service-backend`. This directory projects its reviewed
input schemas onto the existing `POST /mcp` JSON-RPC transport, with embedded
Scalar documentation. It does not introduce REST resource endpoints or another
cluster writer. Active organization, authentication, grants and backend policy
remain authoritative; a listed tool is not a grant.

## Read and validate

```sh
python3 api/tenant/generate.py --check
python3 -m http.server 7861 --bind 127.0.0.1 --directory api/tenant
# Open http://127.0.0.1:7861/ in local Chrome.
```

Scalar is vendored at the exact reviewed Pillars-Infra version and byte hashes.
No hosted proxy, telemetry, external fonts or persisted authentication is used.
The reference's server is loopback only. Interactive calls require the actual
producer and its CORS policy; this static documentation is not an API gateway.
Keep production credentials out of this local QA process.

`source-lock.json` identifies the producer commit and source-file hashes.
`source-tools.json` preserves the producer's exact schema input; only the selected
38 tools are exposed in this document. The source-credential tool has a separate
inline schema in the producer, projected without changing its restrictions.
An intentional producer upgrade must refresh these inputs and the lock together,
regenerate OpenAPI and rerun verification. A lock is a reviewed snapshot, not a
claim that the deployed image runs that revision.

## Schemathesis scope

`qa/test_denial.py` runs real Schemathesis requests against a locally built,
exact-source producer process with no credentials. It verifies anonymous denial
before any tool effect; it never runs against a production URL. The runner
asserts the source commit and sets hermetic SQLite mode in a temporary directory.
This is not authenticated business testing or PostgreSQL migration validation.

```sh
uv venv /tmp/agent-api-qa
uv pip install --python /tmp/agent-api-qa/bin/python -r api/tenant/qa/requirements.txt
TENANT_API_SOURCE=/absolute/path/to/exact/producer \
  /tmp/agent-api-qa/bin/python -m pytest api/tenant/qa -q
```

The current transport contract covers `tools/call` input variants, not the entire
MCP session/streaming protocol. Tool business outputs are not yet typed by the
producer. HTTP 200 can contain a JSON-RPC error or `result.isError=true`; neither
means an allocation succeeded. These limitations must not be hidden by a green
anonymous-denial report.

## Required business acceptance

Use the existing records to correlate actor/organization and authorization →
request/idempotency identity → persisted record/native UID and version → actual
effect → observed terminal state and cleanup. A command receipt alone is not
durable operation lookup or proof of consumer success.

| Capability | Required lifecycle |
| --- | --- |
| Namespace and claims | preview where supported, create, observe current generation, renew/cancel or delete, confirm terminal absence |
| Workload and Service | preview without effect, apply, current generation/Ready/imageID/Endpoint, update, Pod replacement, deny unsafe and cross-tenant requests, delete |
| Public exposure | route and policy reconciliation, real TLS consumer response, update, revoke and verify public removal |
| Storage | persist marker, stop workload, recover original marker without rewriting, delete PVC and verify PV/quota policy; distinguish Retain from Delete |
| Registry and private build | exact source revision and opaque reference, immutable digest, SBOM/scan/signature/provenance, tenant pull, replay/conflict, source cleanup |
| Operations and audit | tenant isolation, durable query through completion, actor/parent/child references, uncertain effects, retry safety and compensation |

Runtime evidence and current failures belong in
[service-backend #4281](https://github.com/re8ch/service-backend/issues/4281) and
the real consumer acceptance in
[#4364](https://github.com/re8ch/service-backend/issues/4364).
Ordinary workload and local-path serial acceptance do not qualify Ceph,
cross-node recovery, private build, complete OAuth lifecycle, every provider,
concurrency, every schema operation or service SLOs. The reference's
`x-verification.gaps` makes outstanding contract/traceability coverage explicit.

# 8i module ↔ host platform contract

8i is the product module produced by `8iops/agent-gitops`.
`re8ch/service-backend` is the reference host platform. Another host can implement
the same capability and execution binding without copying the reference cluster.

This version is **contract-only**. These JSON documents are review/validation
inputs, not installed Kubernetes CRDs, an installer, a rendered portable release
or authorization to move existing workloads. Activation is deliberately disabled.

## Two repositories and one writer per object/field

The product repository owns product intent, feature requirements, versioned
interfaces and a reproducible module package. The host repository selects and
locks that version, supplies cluster-specific bindings, and owns execution trust,
bootstrap and integration with its other platform domains.

The host must not edit the product's source to add a cluster. The product must not
copy an entire host namespace or embed production identities, credentials,
topology, endpoint addresses or live object snapshots in its portable base.

ToolHive owns the children it generates from MCPServer / VirtualMCPServer intent.
A module release must not also replay those child Deployments or StatefulSets.
Shared tenant/admin control-plane objects remain host-owned. Existing shared pod
fields need an explicit handoff; moving a whole Deployment is not implied by one
container or annotation having an Agent release manager.

## Product profiles

The proposed core is tool runtime, catalog and a separate product API/gateway.
Splitting product API duties from the shared host tenant API is an implementation
gate, not a completed change.

Optional profiles are model gateway, sandbox, collaboration, Git workspaces,
voice, scoped database tools and API conformance. Enable them only when their
extra host capabilities and image/runtime compatibility are qualified. Identity
integration uses an OIDC capability; it does not require installing a particular
mail server. Cluster networking, identity custody, storage, credential brokers,
observability and shared platform controllers remain host capabilities.

## Versioned exchange

1. Product publishes a reviewed module version and compatibility/permission contract.
2. Host locks producer revision, contract/schema digests and eventually the signed
   module artifact. It binds an immutable cluster identity and installation ID.
3. Host resolves opaque capability references into cluster-local namespace,
   Secret, storage, routing and trust bindings. Secret values stay out of Git.
4. Rendered configuration is a distinct locked artifact: bind module digest,
   configuration digest, target cluster identity, installation and exact write set.
5. Host verifies provenance and reviewed authority before execution; accepted state
   is keyed by module + cluster identity + installation, not a global release name.
6. Readback and a real authorized user task supply acceptance.

A new target changes its host binding, not the module source or a hardcoded list
of production endpoints. The existing production `profile.py` target allowlist
remains authoritative until a reviewed replacement and ownership handoff exist.

## Lifecycle

Host bootstrap establishes shared APIs, CRDs, namespaces, credentials, storage
and exact RBAC. Product installation follows; host registration and route/grant
activation occur after readiness and user-task verification. Resolve cycles
before activation: a provider must not require the tenant API that requires that
same provider to bootstrap.

Upgrade requires compatibility checks, backup, field-ownership handoff and a
locked target-specific render. Uninstall revokes routes/grants first, stops
product runtime, and retains data, shared CRDs and host bootstrap. Destructive
data disposal is a separate explicit operation.

## Checks

```console
python operations/modules/validate_8i.py modules/8i/examples/host-a.json
python operations/modules/validate_8i.py modules/8i/examples/host-b.json
python operations/modules/audit_portability.py
```

The examples are synthetic, disabled host bindings. Their zero source revisions
are fixture values. Consumer locks must use the actual immutable producer
revision. `--require-deployable` refuses this contract-only stage;
`audit_portability.py --require-portable` also refuses a portability claim.

## Implementation and qualification still required

- Extract cluster-neutral component bases and an explicit optional-feature graph.
- Replace node placement, storage, DNS, URLs, registry access and identity snapshot
  data with host bindings; retain stable vendor API groups and provenance identity.
- Separate shared host controllers and generated children from product intent.
- Split bootstrap/create from existing-object replay; namespace snapshots with
  `requireExisting` are not a fresh-cluster installation method.
- Replace named target profiles with reviewed host execution/trust bindings.
- Produce and sign target-specific renders and scope accepted state per installation.
- Test fresh install, upgrade, uninstall/retention and real user operations on an
  independent compatible cluster. API version, image architecture and privileged
  sandbox requirements must be checked before claiming a profile is supported.

The producer contract is [module.json](module.json); the consumer shape is
[host-binding.schema.json](host-binding.schema.json). The host keeps a digest
locked copy of these reviewed files to validate its side without mutable imports.

## Customer renderer implementation

The additive [installation renderer](INSTALLATION.md) now produces deterministic customer-bound runtime manifests and an installation record without copying the reference host snapshot. Existing contract-only validation remains compatible. The profile-v2 lock permits installing the verified independent core artifact on linux/amd64, while customer business acceptance remains a post-install gate. Stalwart and Agenttown remain separately closed; the top-level product gaps are preserved. RE8CH is a customer integration, not the product definition.

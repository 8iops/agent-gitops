# Cube recovery and qualification

The active runtime authority is this repository. Upstream source is pinned to
CubeSandbox commit `8721dd151971ce3c2966482bbd32904ad98f378e` and vendored with its
license under `vendor/chart`. `images.lock.json` pins every deployed image.

All control-plane images must remain compatible with that v0.6.0 baseline. Do
not promote a custom CubeOps image built from a newer upstream `master`: its
database and internal API contracts can diverge while the remaining v0.6.0
services still appear healthy. Rebase any future SSO customization onto the
pinned source and qualify it as a complete control-plane artifact set first.

`render.py` compiles the reviewed values into `clusters/re8ch/cube-recovery-resources.yaml`
and `platform-seed.yaml`. The existing domain compiler packages runtime objects
into `agent-runtime-domain-cube-trial`. The existing static-release workflow
builds/signs one immutable bundle and the bounded executor adopts/reconciles it.
No new runtime controller or polling service is introduced.

## Native capability gap

Upstream Helm renders plaintext credentials and random test certificates; GitHub
Secrets cannot provision an in-cluster Secret without transporting those values.
A one-shot platform Job instead generates credentials inside the cluster. Its
Role can only get/patch the two pre-created, exact Secret names. No create/list,
other Secrets, GitHub credential sync, or secret logging is granted. Replay
preserves credentials; partial/malformed state fails closed. Managed certificates
use a namespace-local cert-manager Issuer. Credentials must be rotated with the
corresponding databases, never by clearing the credential seed.

## Isolation

Recovery uses new PVC names on `cephfs-r640` and host storage under
`/data/cube-recovery`; it does not reuse old database or guest state. Fixed guest
paths are mapped to the isolated host paths. The host containerd socket is never
mounted. KVM was verified by the merged service-backend PR #2493 preflight.
PVM host installation, module loading, KVM chmod, udev changes, cluster DNS
rewrites, public Ingress and node eviction are disabled. Node initialization
creates a dedicated XFS loopback mount and fstab entry; it does not reformat an
existing device. Kernel/runtime images stay at the qualified v0.6.0 version.
The prior route-aware Cube startup patch is reused within the Pod network namespace.

The node identity can read node inventory and patch only R640; leases are limited
to cube-trial. The recovery control plane accepts ingress only from its namespace.
Existing public OAuth and route resources remain unchanged during qualification.

## Component warehouse S3

The component warehouse uses a Cube-owned MinIO service with a 20 GiB
`cephfs-r640` volume. It is cluster-internal only and does not reuse another
application's MinIO instance or root credentials. CubeOps creates the `cube-ops`
bucket through the S3 API and uses path-style addressing.

Credentials are supplied by the `cube-warehouse-s3` Secret with the exact keys
`access-key-id` and `secret-access-key`; their values must never be committed to
Git. Bootstrap that Secret through the approved platform Secret broker first,
then create the reviewed PVC, Service, Deployment and NetworkPolicy through Cloud
Platform before applying the static release. The release contract intentionally
requires those objects to exist and must not be weakened to bypass platform
authorization.

## Reviewed deployment order

1. Pass render/credential/isolation tests, server dry-run, signed PR and Actions.
2. Through Cloud Platform, apply the reviewed platform seed (excluding its Jobs)
   and the recovery ConfigMaps. Do not reapply empty Secret seeds after provisioning.
3. Run the credential and CIDR preflight Jobs. Require both to complete and the
   proxy Certificate to be Ready before starting runtime workloads.
4. Apply the exact reviewed recovery runtime through Cloud Platform for initial
   bootstrap. Apply only the cube-trial slice of generated domain-access.yaml.
5. Run the existing static-release workflow for the cube-trial contract. Reuse
   its signed digest for any retry. Runtime acceptance requires healthy control
   plane plus a real sandbox create/exec/write/pause/resume/read/delete test.
6. Deploy the persistent CompoCV test runtime and separate database only after
   that acceptance. Run synthetic mail -> private Issue/Project -> improvement
   PR verification and check production endpoints/configurations are unchanged.

Old Cube volumes may be retired under the owner's authorization after replacement
acceptance. Do not delete unrelated Secrets, storage or namespace resources.

## Recovery runtime bounds

Proxy workers are bounded to two instead of upstream's twelve within its 512 MiB
limit. Generated hexadecimal admin credentials are read by awk from the environment;
health checks feed curl headers over stdin and MySQL passwords through MYSQL_PWD,
never process arguments. Cubelet's multi-command readiness probe has a five-second
budget; the original one-second budget timed out although each readiness condition
passed during direct inspection.

The recovery master uses HTTP/1.1 for outbound Go HTTP clients. The qualification
image pull failed with an upstream HTTP/2 PROTOCOL_ERROR mid-layer; TLS verification
and immutable digest validation stay enabled. This is scoped to the recovery
master and does not alter host networking or other platform services.

## Online growth of the dedicated XFS pool

The reviewed node pool is 88 GiB. For an existing 76 GiB pool, use
`grow_node_xfs.py` on its owning host through the bounded operator SSH path.
First run without `--apply` and record the backing file, loop capacity, XFS
geometry and parent-filesystem bytes in restricted operator evidence. Confirm project quota has no
separate hard limit (`xfs_quota -x -c 'report -h -p' /data/cube-recovery/cubelet`).

The one-shot guard accepts only the exact existing backing file, `/dev/loop0`
mount and 76→88 GiB transition, leaving at least 46 GiB available on the parent
filesystem. `--apply` allocates only the new tail, refreshes the loop device and
runs online `xfs_growfs`; it never truncates, reformats, unmounts or removes data.
Capture the returned before/after sizes and `df`/`xfs_info` readback. An unexpected
or partially completed state requires reviewed continuation; do not shrink the
backing file as compensation. Completed growth is an idempotent no-op.

Cube checkpoints, template volumes and manual recovery archives are protected.
Container runtime GC on another filesystem cannot free this dedicated pool.

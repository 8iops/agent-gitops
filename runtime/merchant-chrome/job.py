"""Render only the R640 Agent 001 maintenance job. Execution requires independent offline checks."""
import re

PREFIX = "catalog-662f6c7993fb8e3fe5802b98"


def render(image, phase, *, current=None, backup=None, candidate=None):
    if not re.fullmatch(r"ghcr.io/8iops/merchant-guest-upgrade@sha256:[0-9a-f]{64}", image):
        raise ValueError("approved guest upgrade image required")
    if phase not in ("diagnose", "diagnose-after", "prepare", "verify", "apply", "verify-after", "restore", "verify-restored", "verify-recovery"):
        raise ValueError("unknown phase")
    args = [phase.split("-", 1)[0]]
    writing = phase in ("apply", "restore")
    for field, value in (("current", current), ("backup", backup), ("candidate", candidate)):
        if writing:
            if not re.fullmatch("[0-9a-f]{64}", value or ""):
                raise ValueError("all three checked digests required")
            args.extend(["--" + field, value])
        elif value is not None:
            raise ValueError("unexpected digest")
    if phase == "apply" and current != backup:
        raise ValueError("original disk must match the verified backup")
    mounts, volumes = [], []
    for name, suffix, readonly in (("original", "linux", not writing), ("work", "upgrade-v2", phase != "prepare")):
        if name == "work" and args[0] == "diagnose":
            continue
        mounts.append({"name": name, "mountPath": "/" + name, "readOnly": readonly})
        volumes.append({"name": name, "persistentVolumeClaim": {"claimName": PREFIX + "-" + suffix, "readOnly": readonly}})
    mounts.append({"name": "tmp", "mountPath": "/tmp"})
    volumes.append({"name": "tmp", "emptyDir": {"sizeLimit": "2Gi"}})
    container = {"name": "upgrade", "image": image, "args": args, "volumeMounts": mounts,
                 "resources": {"requests": {"cpu": "500m", "memory": "2Gi"}, "limits": {"cpu": "2", "memory": "4Gi"}},
                 "securityContext": {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True,
                                     "capabilities": {"drop": ["ALL"]}}}
    pod = {"restartPolicy": "Never", "automountServiceAccountToken": False, "enableServiceLinks": False,
           "nodeSelector": {"kubernetes.io/hostname": "r640"}, "containers": [container], "volumes": volumes,
           "securityContext": {"runAsNonRoot": True, "runAsUser": 107, "runAsGroup": 107, "fsGroup": 107,
                               "fsGroupChangePolicy": "OnRootMismatch",
                               "seccompProfile": {"type": "RuntimeDefault"}}}
    labels = {"app": "merchant-guest-upgrade", "tenancy.re8ch.com/tenant": "re8ch"}
    return {"apiVersion": "batch/v1", "kind": "Job",
            "metadata": {"name": "merchant-guest-" + phase + "-v2", "namespace": "re8ch-desktop", "labels": labels},
            "spec": {"backoffLimit": 0, "activeDeadlineSeconds": 3600,
                     "template": {"metadata": {"labels": labels.copy()}, "spec": pod}}}

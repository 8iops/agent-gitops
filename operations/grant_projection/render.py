"""Render the custodian as Kubernetes resources, without credentials or subject IDs in source."""

import hashlib
import json
import re
import sys
import uuid
from pathlib import Path

NAME = "collaboration-projection"
NS = "tenant-infrastructure"
RBAC = "rbac.authorization.k8s.io"
IMAGE = "registry.re8ch.com/image/re8ch-ai-operations@sha256:0ec41ae120ef12cd2e93dcd3c3560f49eae9e5c7691dfdecbbec7b66168493c1"


def obj(api, kind, ns, **kwargs):
    return dict(
        apiVersion=api, kind=kind, metadata={"namespace": ns, "name": NAME}, **kwargs
    )


def render(targets):
    rules = {
        NS: [
            {
                "apiGroups": [""],
                "resources": ["secrets"],
                "verbs": ["get", "patch", "create"],
                "resourceNames": ["stalwart-agent-bindings"],
            }
        ]
    }
    seen = set()
    for target in targets:
        tenant, uid, ns = target["tenant"], target["uid"], target["namespace"]
        assert all(
            re.fullmatch("[a-z0-9][a-z0-9-]*", v)
            for v in (target["instance"], tenant, ns)
        )
        assert (
            str(uuid.UUID(uid)) == uid
            and str(uuid.UUID(target["subject"])) == target["subject"]
        )
        key = tenant, target["subject"]
        assert key not in seen
        seen.add(key)
        uidref = uuid.uuid5(
            uuid.NAMESPACE_URL, f"stalwart:{tenant}:{uid}:app-password"
        ).hex
        assert target["source"] == "stalwart-app-" + uidref
        rules.setdefault(ns, []).append(
            {
                "apiGroups": ["tenancy.re8ch.com"],
                "resources": ["tenantserviceinstances"],
                "verbs": ["get"],
                "resourceNames": [target["instance"]],
            }
        )
        rules.setdefault("credential-broker", []).append(
            {
                "apiGroups": [""],
                "resources": ["secrets"],
                "verbs": ["get", "patch"],
                "resourceNames": [target["source"]],
            }
        )
    yield obj("v1", "ServiceAccount", NS, automountServiceAccountToken=False)
    for ns, permissions in rules.items():
        yield obj(RBAC + "/v1", "Role", ns, rules=permissions)
        yield obj(
            RBAC + "/v1",
            "RoleBinding",
            ns,
            roleRef={"apiGroup": RBAC, "kind": "Role", "name": NAME},
            subjects=[{"kind": "ServiceAccount", "name": NAME, "namespace": NS}],
        )
    src = Path(__file__).with_name("project.py").read_text()
    code = obj("v1", "ConfigMap", NS, data={"project.py": src}, immutable=True)
    code_name = NAME + "-" + hashlib.sha256(src.encode()).hexdigest()[:12]
    code["metadata"]["name"] = code_name
    yield code
    yield obj(
        "v1",
        "ConfigMap",
        NS,
        data={"targets.json": json.dumps(targets, sort_keys=True)},
    )
    volumes = [
        {
            "name": "projection",
            "projected": {
                "sources": [
                    {"configMap": {"name": code_name}},
                    {
                        "configMap": {
                            "name": NAME,
                            "items": [{"key": "targets.json", "path": "targets.json"}],
                        }
                    },
                ]
            },
        },
        {
            "name": "authority",
            "secret": {
                "secretName": "tenant-invocation-authority",
                "defaultMode": 288,
                "items": [
                    {
                        "key": "BINDING_AUTHORITY_TOKEN",
                        "path": "BINDING_AUTHORITY_TOKEN",
                    }
                ],
            },
        },
    ]
    container = {
        "name": "project",
        "image": IMAGE,
        "imagePullPolicy": "IfNotPresent",
        "command": ["python3", "-I", "-B", "-u", "/projection/project.py"],
        "resources": {
            "requests": {"cpu": "10m", "memory": "32Mi"},
            "limits": {"cpu": "200m", "memory": "128Mi"},
        },
        "securityContext": {
            "allowPrivilegeEscalation": False,
            "readOnlyRootFilesystem": True,
            "capabilities": {"drop": ["ALL"]},
        },
        "volumeMounts": [
            {"name": v["name"], "mountPath": "/" + v["name"], "readOnly": True}
            for v in volumes
        ],
    }
    pod = {
        "serviceAccountName": NAME,
        "automountServiceAccountToken": True,
        "restartPolicy": "Never",
        "securityContext": {
            "runAsNonRoot": True,
            "runAsUser": 65532,
            "runAsGroup": 65532,
            "fsGroup": 65532,
            "seccompProfile": {"type": "RuntimeDefault"},
        },
        "nodeSelector": {"kubernetes.io/hostname": "r640"},
        "containers": [container],
        "volumes": volumes,
        "imagePullSecrets": [{"name": "harbor-registry-pull"}],
    }
    labels = {"app.kubernetes.io/name": NAME}
    yield obj(
        "networking.k8s.io/v1",
        "NetworkPolicy",
        "supabase-billing",
        spec={
            "podSelector": {
                "matchLabels": {"app.kubernetes.io/component": "invocation-rest"}
            },
            "policyTypes": ["Ingress"],
            "ingress": [
                {
                    "from": [
                        {
                            "namespaceSelector": {
                                "matchLabels": {"kubernetes.io/metadata.name": NS}
                            },
                            "podSelector": {"matchLabels": labels},
                        }
                    ],
                    "ports": [{"port": 3000, "protocol": "TCP"}],
                }
            ],
        },
    )
    yield obj(
        "batch/v1",
        "CronJob",
        NS,
        spec={
            "schedule": "* * * * *",
            "concurrencyPolicy": "Forbid",
            "failedJobsHistoryLimit": 2,
            "successfulJobsHistoryLimit": 2,
            "jobTemplate": {
                "spec": {
                    "backoffLimit": 0,
                    "activeDeadlineSeconds": 90,
                    "template": {"metadata": {"labels": labels}, "spec": pod},
                }
            },
        },
    )


if __name__ == "__main__":
    print(json.dumps(list(render(json.loads(Path(sys.argv[1]).read_text())))))

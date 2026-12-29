"""Read a centurion-zenith StatefulSet via stdin. Emit only this actor's workflow."""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).parent
NS = "re8ch-centurion"
OWNER = "centurion-zenith"
NAME = OWNER + "-directory"


def render(owner):
    if owner["metadata"]["name"] != OWNER or owner["metadata"]["namespace"] != NS:
        raise ValueError("owner")
    pod = owner["spec"]["template"]["spec"]
    (container,) = [c for c in pod["containers"] if c["name"] == "userhub-tools"]
    image = container["image"]
    if (
        not re.fullmatch(r"ghcr.io/8iops/agent-town-runtime@sha256:[0-9a-f]{64}", image)
        or pod["serviceAccountName"] != OWNER
    ):
        raise ValueError("unexpected owner workload")
    env = {v["name"]: v for v in container["env"]}
    keys = [
        "CENTURION_NATIVE",
        "AGENT_TOWN_AGENT_REF",
        "RE8CH_AGENT_USER_ID",
        "RE8CH_AGENT_RUNTIME_UID",
        "AGENT_TOWN_TENANT_ONLY",
        "CENTURION_TOOL_SERVICE",
        "CENTURION_TOOL_ORGANIZATION",
        "CENTURION_LOGIN_SOURCE",
    ]
    values = {k: env[k]["value"] for k in keys}
    if (
        values["AGENT_TOWN_AGENT_REF"] != OWNER
        or values["CENTURION_TOOL_ORGANIZATION"] != "re8ch"
    ):
        raise ValueError("identity")
    login = {
        "name": "USERHUB_PASSWORD",
        "valueFrom": {
            "secretKeyRef": {"name": OWNER + "-login", "key": "USERHUB_PASSWORD"}
        },
    }
    ref = env["USERHUB_PASSWORD"]["valueFrom"]["secretKeyRef"]
    if {"name": ref["name"], "key": ref["key"]} != login["valueFrom"]["secretKeyRef"]:
        raise ValueError("custody")
    meta = {"namespace": NS, "name": NAME}
    config = {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": meta,
        "data": {f: (ROOT / f).read_text() for f in ["consumer.py", "policy.json"]},
    }
    jobpod = {
        "serviceAccountName": OWNER,
        "automountServiceAccountToken": False,
        "restartPolicy": "Never",
        "nodeSelector": {"kubernetes.io/hostname": "r640"},
        "securityContext": {
            "runAsNonRoot": True,
            "runAsUser": 65532,
            "seccompProfile": {"type": "RuntimeDefault"},
        },
        "volumes": [{"name": "workflow", "configMap": {"name": NAME}}],
        "containers": [
            {
                "name": "owner",
                "image": image,
                "imagePullPolicy": "IfNotPresent",
                "command": ["python3", "-I", "-B", "/workflow/consumer.py"],
                "env": [{"name": k, "value": v} for k, v in values.items()] + [login],
                "volumeMounts": [
                    {"name": "workflow", "mountPath": "/workflow", "readOnly": True}
                ],
                "securityContext": {
                    "allowPrivilegeEscalation": False,
                    "readOnlyRootFilesystem": True,
                    "capabilities": {"drop": ["ALL"]},
                },
                "resources": {
                    "requests": {"cpu": "5m", "memory": "24Mi"},
                    "limits": {"cpu": "250m", "memory": "96Mi"},
                },
            }
        ],
    }
    job = {
        "apiVersion": "batch/v1",
        "kind": "CronJob",
        "metadata": meta,
        "spec": {
            "schedule": "*/15 * * * *",
            "concurrencyPolicy": "Forbid",
            "successfulJobsHistoryLimit": 2,
            "failedJobsHistoryLimit": 2,
            "startingDeadlineSeconds": 90,
            "jobTemplate": {
                "spec": {
                    "activeDeadlineSeconds": 240,
                    "backoffLimit": 0,
                    "template": {"spec": jobpod},
                }
            },
        },
    }
    return [config, job]


if __name__ == "__main__":
    print(json.dumps(render(json.load(sys.stdin))))

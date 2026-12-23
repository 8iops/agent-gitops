"""Render reviewed inputs only. No cluster writes or credential material."""
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys

import yaml

HERE = Path(__file__).resolve().parent
NS = "re8ch-centurion"
IMAGE = "ghcr.io/8iops/agent-town-runtime@sha256:"
PROXY = "http://mihomos-node-cn-local.egress-fabric.svc.cluster.local:17891"
DEFAULT_MODEL = "centurion-auto"
MODELS = {DEFAULT_MODEL, "deepseek-v4-flash", "kimi-k2-5"}


def members(directory):
    if directory["organizationRef"] != "re8ch":
        raise ValueError("incorrect directory organization")
    contract = (HERE.parents[2] / "operations/agent-runtime/task-contract.mjs").read_text()
    approved = set(json.loads(re.search(r"const agents=new Set\((\[.*?\])\)", contract)[1]))
    refs = [a["agentRef"] for a in directory["agents"] if a["agentRef"] in approved]
    if not refs or len(set(refs)) != len(refs):
        raise ValueError("empty or ambiguous directory")
    return sorted(refs)


def manifest(kind, name, **fields):
    return dict(apiVersion="apps/v1" if kind == "StatefulSet" else "v1",
                kind=kind, metadata=dict(namespace=NS, name=name), **fields)


def render(directory, bindings, image, *, acceptance=False):
    names = members(directory)
    if not re.fullmatch(re.escape(IMAGE) + "[a-f0-9]{64}", image):
        raise ValueError("immutable runtime image required")
    if set(bindings) != (set() if acceptance else set(names)):
        raise ValueError("every active account needs its own binding")
    seen = set()
    objects = []
    for name in names:
        tools = None
        if not acceptance:
            b = {"model": DEFAULT_MODEL, **bindings[name]}
            tools = b.pop("toolOrganization", None)
            service = b.pop("toolService", "tenant")
            if service not in ("tenant", "eighti", "product") or (service != "tenant" and tools != "re8ch"):
                raise ValueError("invalid directory service")
            password = b.pop("passwordLogin", False)
            if type(password) is not bool or (password and not tools):
                raise ValueError("password login requires authorized tools")
            device = b.pop("deviceKeyId", None)
            if device is not None:
                if (not tools or not isinstance(device, str) or device in seen
                        or not re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", device)):
                    raise ValueError("invalid UserHub key binding")
                seen.add(device)
            if tools not in (None, "re8ch", "personal"):
                raise ValueError("invalid tool organization")
            if set(b) != {"userId", "runtimeUID", "authorizationId", "model", "expiresAt"}:
                raise ValueError("only non-secret binding metadata accepted")
            for key in ("userId", "runtimeUID", "authorizationId"):
                value = b[key]
                if not re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", value) or value in seen:
                    raise ValueError("missing or reused identity")
                seen.add(value)
            expires = datetime.fromisoformat(b["expiresAt"].replace("Z", "+00:00"))
            if not expires.tzinfo or expires <= datetime.now(timezone.utc) or b["model"] not in MODELS:
                raise ValueError("active model authorization required")
        labels = {"app.kubernetes.io/name": name}
        objects.append(manifest("ServiceAccount", name, automountServiceAccountToken=False))
        objects.append(manifest("Service", name, spec=dict(
            clusterIP="None", selector=labels, ports=[dict(name="identity", port=8765)])))
        common = dict(image=image, securityContext=dict(
            runAsNonRoot=True, runAsUser=10001, allowPrivilegeEscalation=False,
            readOnlyRootFilesystem=True, capabilities={"drop": ["ALL"]}),
            resources=dict(requests=dict(cpu="200m", memory="512Mi"),
                           limits=dict(cpu="2", memory="2Gi")))
        mounts = [dict(name="home", mountPath="/state"), dict(name="tmp", mountPath="/tmp")]
        env = dict(CENTURION_NATIVE="1", HOME="/state", CODEX_HOME="/state/codex", AGENT_TOWN_AGENT_REF=name,
                   AGENT_TOWN_TENANT_ONLY="1", HTTPS_PROXY=PROXY, https_proxy=PROXY,
                   NO_PROXY="localhost,127.0.0.1,.svc,.cluster.local,.re8ch.com")
        if not acceptance:
            env.update(AGENT_TOWN_MODEL=b["model"], AGENT_TOWN_COLLEAGUE_EXPIRES_AT=b["expiresAt"],
                       RE8CH_AGENT_USER_ID=b["userId"], RE8CH_AGENT_RUNTIME_UID=b["runtimeUID"],
                       RE8CH_AUTHORIZATION_ID=b["authorizationId"])
        env["CENTURION_IMAGE_DIGEST"] = image.split("@")[1]
        if tools:
            env["CENTURION_TOOL_ORGANIZATION"] = tools
            env["CENTURION_TOOL_SERVICE"] = service
        verify = dict(common, name="acceptance", volumeMounts=mounts, workingDir="/state",
                      env=[dict(name="CENTURION_CHECK_CONTAINER", value="1")],
                      command=["python3", "/app/verify.py", "/state", "--local"])
        probe = {"exec": {"command": ["curl", "-fsS", "--max-time", "2",
                                       "http://127.0.0.1:8765/healthz"]},
                 "timeoutSeconds": 3, "periodSeconds": 15}
        app = dict(common, name="codex", volumeMounts=mounts,
                   command=["python3", "/app/native.py", "acceptance" if acceptance else "app"],
                   env=[dict(name=k, value=v) for k, v in env.items()],
                   readinessProbe=probe, livenessProbe=dict(probe, failureThreshold=5))
        relay = dict(common, name="litellm", command=["python3", "/app/native.py", "relay"],
                     readinessProbe={"exec": {"command": ["python3", "/app/native.py", "check"]},
                                     "periodSeconds": 30, "timeoutSeconds": 5},
                     env=app["env"], volumeMounts=[dict(name="grant", mountPath="/grant", readOnly=True)])
        pod = dict(serviceAccountName=name, automountServiceAccountToken=False,
                   enableServiceLinks=False, nodeSelector={"kubernetes.io/hostname": "r640"},
                   securityContext=dict(fsGroup=10001, seccompProfile={"type": "RuntimeDefault"}),
                   volumes=[dict(name="tmp", emptyDir={"sizeLimit": "512Mi"}),
                            dict(name="grant", secret=dict(secretName=name+"-model", defaultMode=0o440,
                                 items=[dict(key=k, path=k) for k in ("session.json", "model.json")]))],
                   initContainers=[verify], containers=[app, relay])
        if tools:
            pod["volumes"].append(dict(name="tools", secret=dict(secretName=name+"-tools",
                defaultMode=0o440, items=[dict(key="session.json", path="session.json")])))
            keys = {"CENTURION_NATIVE", "CENTURION_TOOL_SERVICE", "CENTURION_TOOL_ORGANIZATION", "AGENT_TOWN_AGENT_REF",
                    "AGENT_TOWN_TENANT_ONLY", "RE8CH_AGENT_USER_ID", "RE8CH_AGENT_RUNTIME_UID",
                    "RE8CH_AUTHORIZATION_ID"}
            pod["containers"].append(dict(common, name="tenant-tools",
                command=["python3", "/app/mcp_proxy.py"],
                env=[e for e in app["env"] if e["name"] in keys],
                volumeMounts=[dict(name="tools", mountPath="/tools", readOnly=True)],
                readinessProbe={"exec": {"command": ["python3", "-c",
                    "import socket; socket.create_connection(('127.0.0.1',8766),2).close()"]},
                    "periodSeconds": 10, "timeoutSeconds": 4}))
            if device:
                pod["volumes"][-1]["secret"]["items"].append(dict(key="device.seed", path="device.seed"))
                pod["containers"][-1]["env"].append(dict(name="CENTURION_DEVICE_KEY_ID", value=device))
            elif password:
                pod["containers"][-1]["env"].append(dict(name="USERHUB_PASSWORD",
                    valueFrom=dict(secretKeyRef=dict(name=name+"-login", key="USERHUB_PASSWORD"))))
        if acceptance:
            pod["containers"] = [app]
            pod["volumes"] = [v for v in pod["volumes"] if v["name"] != "grant"]
        claim = dict(metadata=dict(name="home"), spec=dict(storageClassName="rbd-r640",
                     accessModes=["ReadWriteOncePod"], resources={"requests": {"storage": "5Gi"}}))
        objects.append(manifest("StatefulSet", name, spec=dict(
            replicas=1, serviceName=name, selector={"matchLabels": labels},
            template=dict(metadata={"labels": labels}, spec=pod), volumeClaimTemplates=[claim],
            persistentVolumeClaimRetentionPolicy={"whenDeleted": "Retain", "whenScaled": "Retain"})))
    return objects


if __name__ == "__main__":
    directory, bindings, image = sys.argv[1:]
    acceptance = bindings == "--acceptance"
    docs = render(json.loads(Path(directory).read_text()),
                  {} if acceptance else json.loads(Path(bindings).read_text()), image, acceptance=acceptance)
    print(yaml.safe_dump_all(docs, sort_keys=False))

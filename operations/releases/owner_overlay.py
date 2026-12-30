"""Offline rendering for review. Never submits Kubernetes objects."""
import copy
import datetime as dt
import re

PROXY = "http://mihomos-node-cn-local.egress-fabric.svc.cluster.local:17891"
NAME = "centurion-zenith"
MODEL = {"gpt-5.6-sol", "gpt-6.1-sol", "gpt-6.2-sol", "gpt-6.2-astra"}


START = """import os, stat
fd = os.open('/owner/auth.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
info = os.fstat(fd)
if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
    raise SystemExit('unexpected account file identity')
os.fchmod(fd, 0o600)
os.close(fd)
os.execvp('python3', ['python3', '/app/native.py', 'owner-work'])"""


def render(items, image, model, cutoff, now, *, solaris=False):
    if not re.fullmatch(r"ghcr.io/8iops/agent-town-runtime@sha256:[0-9a-f]{64}", image):
        raise ValueError("expected reviewed runtime digest")
    until = dt.datetime.fromisoformat(cutoff.replace("Z", "+00:00"))
    if model not in MODEL or until.tzinfo is None or until <= now:
        raise ValueError("reviewed model and future cutoff required")
    docs = copy.deepcopy(items)
    candidates = [o for o in docs if o["metadata"]["name"] == NAME]
    if len(candidates) != 1:
        raise ValueError("exactly one Zenith required")
    sts = candidates[0]
    attach(sts, image, model, cutoff)
    if solaris:
        tools = next(c for c in sts["spec"]["template"]["spec"]["containers"] if c["name"] == "userhub-tools")
        peers = [o for o in docs if o["metadata"]["name"] == "centurion-solaris"]
        if len(peers) != 1:
            raise ValueError("missing Solaris")
        peer = peers[0]
        peer_tools = next(c for c in peer["spec"]["template"]["spec"]["containers"] if c["name"] == "userhub-tools")
        if any(e["name"] == "CENTURION_WORK_SENDER_SHA256" for e in peer_tools["env"]):
            raise ValueError("existing Solaris owner binding")
        peer_tools["env"].append(copy.deepcopy(next(e for e in tools["env"] if e["name"] == "CENTURION_WORK_SENDER_SHA256")))
        attach(peer, image, model, cutoff)
    return docs


def attach(sts, image, model, cutoff):
    if (sts["kind"] != "StatefulSet" or sts["metadata"]["namespace"] != "re8ch-centurion"
            or sts["spec"]["replicas"] != 1):
        raise ValueError("one isolated replica required")
    pod = sts["spec"]["template"]["spec"]
    if pod["nodeSelector"] != {"kubernetes.io/hostname": "r640"}:
        raise ValueError("unexpected target")
    containers = {c["name"]: c for c in pod["containers"]}
    if set(containers) != {"codex", "litellm", "userhub-tools"}:
        raise ValueError("unexpected container inventory")
    tools = containers["userhub-tools"]
    if not any(e["name"] == "CENTURION_WORK_SENDER_SHA256" and re.fullmatch("[0-9a-f]{64}", e.get("value","")) for e in tools["env"]):
        raise ValueError("missing owner binding")
    for c in pod["containers"] + pod["initContainers"]:
        if c["image"] == image:
            raise ValueError("require a new runtime with the owner protocol")
        c["image"] = image
        for e in c.get("env", []):
            if e["name"] == "CENTURION_IMAGE_DIGEST":
                e["value"] = image.split("@")[1]
    # Mask the owner subtree from processes that already mount the entire PVC.
    for c in [containers["codex"], *pod["initContainers"]]:
        c.setdefault("volumeMounts", []).append(dict(name="owner-mask", mountPath="/state/owner-codex", readOnly=True))
    for name in ["owner-mask", "owner-socket", "owner-tmp"]:
        pod["volumes"].append(dict(name=name, emptyDir=dict(sizeLimit="512Mi" if name=="owner-tmp" else "1Mi")))
    tools["env"].append(dict(name="CENTURION_OWNER_WORK", value="chatgpt-account"))
    tools["volumeMounts"].append(dict(name="owner-socket", mountPath="/run/owner-work"))
    env = dict(HOME="/owner", CODEX_HOME="/owner", CENTURION_NATIVE="1", AGENT_TOWN_AGENT_REF=sts["metadata"]["name"],
               AGENT_TOWN_MODEL=model, CENTURION_MODEL_SOURCE="chatgpt-account",
               AGENT_TOWN_COLLEAGUE_EXPIRES_AT=cutoff, HTTPS_PROXY=PROXY, https_proxy=PROXY,
               NO_PROXY="localhost,127.0.0.1", CENTURION_IMAGE_DIGEST=image.split("@")[1])
    pod["containers"].append(dict(name="owner-work", image=image, command=["python3","-c",START],
        env=[dict(name=k,value=v) for k,v in env.items()],
        securityContext=dict(runAsUser=10001, runAsNonRoot=True, allowPrivilegeEscalation=False,
                             readOnlyRootFilesystem=True, capabilities=dict(drop=["ALL"])),
        volumeMounts=[dict(name="home", subPath="owner-codex", mountPath="/owner"),
                      dict(name="owner-socket", mountPath="/run/owner-work"),dict(name="owner-tmp",mountPath="/tmp")],
        resources=dict(requests=dict(cpu="100m",memory="256Mi"),limits=dict(cpu="2",memory="2Gi"))))

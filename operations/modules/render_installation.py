#!/usr/bin/env python3
"""Deterministic customer installation renderer. No cluster or credential client."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
from urllib.parse import urlparse

import jsonschema

ROOT = Path(__file__).resolve().parents[2]
PRODUCT = ROOT / "modules/8i"

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()

def digest(value):
    return "sha256:" + hashlib.sha256(canonical(value)).hexdigest()

def installation_gate(lock, spec):
    """Install qualification is distinct from post-install business acceptance."""
    if lock.get("schemaVersion") not in (None, 1, 2):
        raise ValueError("unsupported runtime lock schema version")
    if lock.get("schemaVersion") != 2:
        blocked=list(lock.get("qualificationGaps", []))
        if spec.get("integration") and lock.get("runtimeInterface", {}).get("custodySnapshotVersion") != 1:
            blocked.append("artifact does not provide the reviewed custody snapshot command")
        return blocked, None
    selected = spec.get("installationProfile")
    profile = lock.get("installationProfiles", {}).get(selected)
    if not isinstance(profile, dict):
        raise ValueError("unknown explicit installation profile")
    if selected == "core" and spec.get("components"):
        raise ValueError("core installation profile cannot install optional components")
    blocked = list(profile.get("qualificationGaps", []))
    if profile.get("installPermitted") is not True:
        blocked.append("selected feature profile is not installable")
    proof = lock.get("artifactVerification", {})
    artifact = lock.get("runtimeArtifact") or {}
    if proof.get("verified") is not True or proof.get("subjectDigest") != artifact.get("image", "").split("@")[-1] or proof.get("sourceRevision") != artifact.get("sourceRevision"):
        blocked.append("artifact provenance qualification is missing or inconsistent")
    if spec.get("integration") and lock.get("runtimeInterface", {}).get("custodySnapshotVersion") != 1:
        blocked.append("artifact does not provide the reviewed custody snapshot command")
    if selected == "core" and spec.get("targetPlatform", "linux/amd64") not in profile.get("supportedPlatforms", []):
        blocked.append("core artifact platform qualification differs")
    return blocked, profile

def render(binding):
    binding = copy.deepcopy(binding)
    schema = json.loads((PRODUCT / "installation.schema.json").read_text())
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.validate(binding, schema)
    lock = json.loads((PRODUCT / "runtime.lock.json").read_text())
    spec = binding["spec"]
    qualified = lock["runtimeArtifact"] is not None and spec["runtimeArtifact"] == lock["runtimeArtifact"]
    if lock["runtimeArtifact"] is not None and not qualified:
        raise ValueError("runtime artifact must match the reviewed immutable producer lock")
    for endpoint in (spec["identity"]["issuer"], spec["identity"]["organizationResolver"]):
        parsed = urlparse(endpoint)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("Identity bindings must be credential-free HTTPS endpoints")
    parsed = urlparse(spec["publicOrigin"])
    if parsed.scheme != "https" or not parsed.hostname or parsed.path not in ("", "/") or parsed.query or parsed.fragment or parsed.username or parsed.password:
        raise ValueError("publicOrigin must be a credential-free HTTPS origin")
    name = "i8-" + spec["installationId"]
    ns = spec["namespace"]
    labels = {"app.kubernetes.io/name": "8i", "app.kubernetes.io/instance": spec["installationId"]}
    env = [
        {"name":"EIGHTI_LISTEN","value":":8080"},
        {"name":"EIGHTI_OIDC_ISSUER","value":spec["identity"]["issuer"]},
        {"name":"EIGHTI_OIDC_AUDIENCE","value":spec["identity"]["audience"]},
        {"name":"EIGHTI_ORGANIZATION_RESOLVER","value":spec["identity"]["organizationResolver"]},
        {"name":"EIGHTI_DATABASE_URL","valueFrom":{"secretKeyRef":spec["databaseSecretRef"]}},
    ]
    env.append({"name":"EIGHTI_ORGANIZATION_RESOLVER_MODE","value":spec["identity"].get("organizationResolverMode","identity-rpc")})
    # No legacy host controllers, kube token, broker secrets or default platform
    # DSN are copied. A customer allocates and migrates the isolated application DB.
    pod = {"automountServiceAccountToken": False,
           "containers": [{"name": "runtime", "image": spec["runtimeArtifact"]["image"],
                           "ports": [{"name": "mcp", "containerPort": 8080}],
                           "env": env, "resources": spec["resources"],
                           "readinessProbe": {"httpGet": {"path": "/readyz", "port": "mcp"}},
                           "livenessProbe": {"httpGet": {"path": "/livez", "port": "mcp"}}}]}
    if spec.get("imagePullSecret"):
        pod["imagePullSecrets"] = [{"name": spec["imagePullSecret"]}]
    if spec["identity"].get("caSecretRef"):
        ca = spec["identity"]["caSecretRef"]
        env.append({"name":"SSL_CERT_FILE","value":"/etc/8i/customer-trust/ca.crt"})
        pod["volumes"]=[{"name":"identity-trust","secret":{"secretName":ca["name"],"items":[{"key":ca["key"],"path":"ca.crt"}]}}]
        pod["containers"][0]["volumeMounts"]=[{"name":"identity-trust","mountPath":"/etc/8i/customer-trust","readOnly":True}]
    integration=spec.get("integration")
    if integration:
        keys=integration["fileKeys"]
        if any(".." in key for key in keys):
            raise ValueError("custody file keys must be flat")
        if integration.get("stalwartOrigin"):
            origin=urlparse(integration["stalwartOrigin"])
            if origin.scheme!="https" or not origin.hostname or origin.username or origin.password or origin.path not in ("","/") or origin.query or origin.fragment:
                raise ValueError("Stalwart requires a credential-free HTTPS origin")
            if "credential-files.json" not in keys:
                raise ValueError("Stalwart credential mapping file is required")
            env.extend([{"name":"EIGHTI_STALWART_ORIGIN","value":integration["stalwartOrigin"]},{"name":"EIGHTI_STALWART_CREDENTIAL_FILES","value":"/var/run/eighti-custody/credential-files.json"}])
        if integration.get("upstreamBindings"):
            if "upstream-bindings.json" not in keys:
                raise ValueError("upstream binding file is required")
            # Project only the non-credential binding map, without subPath, so
            # kubelet can rotate it independently of the private token snapshot.
            binding_file = "upstream-bindings.json"
            pod.setdefault("volumes", []).append({
                "name": "catalog-bindings", "secret": {
                    "secretName": integration["custodySecretRef"]["name"], "defaultMode": 0o440,
                    "items": [{"key": binding_file, "path": binding_file}],
                },
            })
            pod["containers"][0].setdefault("volumeMounts", []).append({
                "name": "catalog-bindings", "mountPath": "/var/run/eighti-catalog", "readOnly": True,
            })
            env.append({"name": "EIGHTI_UPSTREAM_BINDINGS_FILE", "value": "/var/run/eighti-catalog/" + binding_file})
        pod["securityContext"]={"runAsNonRoot":True,"runAsUser":65532,"runAsGroup":65532,"fsGroup":65532,"seccompProfile":{"type":"RuntimeDefault"}}
        pod.setdefault("volumes",[]).extend([{"name":"custody-input","secret":{"secretName":integration["custodySecretRef"]["name"],"defaultMode":288,"items":[{"key":key,"path":key} for key in keys]}},{"name":"custody-output","emptyDir":{"medium":"Memory","sizeLimit":"2Mi"}}])
        secure={"allowPrivilegeEscalation":False,"readOnlyRootFilesystem":True,"capabilities":{"drop":["ALL"]}}
        pod["initContainers"]=[{"name":"prepare-custody","image":spec["runtimeArtifact"]["image"],"args":["prepare-custody","--source","/var/run/eighti-input","--destination","/var/run/eighti-custody","--files",",".join(keys)],"securityContext":secure,"resources":{"requests":{"cpu":"10m","memory":"16Mi"},"limits":{"cpu":"100m","memory":"64Mi"}},"volumeMounts":[{"name":"custody-input","mountPath":"/var/run/eighti-input","readOnly":True},{"name":"custody-output","mountPath":"/var/run/eighti-custody"}]}]
        pod["containers"][0]["securityContext"]=secure
        pod["containers"][0].setdefault("volumeMounts",[]).append({"name":"custody-output","mountPath":"/var/run/eighti-custody","readOnly":True})
    if lock.get("schemaVersion") == 2:
        pod["nodeSelector"] = {"kubernetes.io/arch": spec.get("targetPlatform", "linux/amd64").split("/")[1]}
    objects = [
        {"apiVersion": "apps/v1", "kind": "Deployment",
         "metadata": {"name": name, "namespace": ns, "labels": labels},
         "spec": {"replicas": 1, "selector": {"matchLabels": labels},
                  "template": {"metadata": {"labels": labels}, "spec": pod}}},
        {"apiVersion": "v1", "kind": "Service",
         "metadata": {"name": name, "namespace": ns, "labels": labels},
         "spec": {"type": "ClusterIP", "selector": labels,
                  "ports": [{"name": "mcp", "port": 8080, "targetPort": "mcp"}]}}
    ]
    if integration:
        objects[0]["spec"]["template"]["metadata"]["annotations"]={"products.8iops.com/custody-snapshot":integration["snapshotRevision"]}
    component_owners = {"Deployment/"+name:"8i-runtime", "Service/"+name:"8i-runtime"}
    adoptions = {}
    for component in spec.get("components",[]):
        obj = component["object"]
        meta = obj["metadata"]
        if meta.get("namespace") != ns or not __import__("re").fullmatch(r"[a-z0-9][a-z0-9.-]{0,252}", meta.get("name","")) or meta["name"] in {"tenant-api","admin-api","tenant-control-controller","tenant-provider-reconciler","postgresql-provider"}:
            raise ValueError("component escapes exact installation owner prefix")
        key=obj["kind"]+"/"+meta["name"]
        if key in component_owners: raise ValueError("duplicate component identity")
        if obj["kind"] in {"Deployment","StatefulSet","CronJob"}:
            workload=obj["spec"].get("jobTemplate",{}).get("spec",{}) if obj["kind"]=="CronJob" else obj["spec"]
            podspec=workload.get("template",{}).get("spec",{})
            if any(podspec.get(k) for k in ("hostNetwork","hostPID","hostIPC","serviceAccountName")):
                raise ValueError("component cannot acquire host execution scope")
            if any("hostPath" in x for x in podspec.get("volumes",[])) or obj["spec"].get("volumeClaimTemplates"):
                raise ValueError("customer allocates retained data; no host paths or implicit PVC allocation")
            for container in podspec.get("containers",[])+podspec.get("initContainers",[]):
                if "@sha256:" not in container.get("image","") or container.get("securityContext",{}).get("privileged"):
                    raise ValueError("component image must be immutable and unprivileged")
            podspec["automountServiceAccountToken"]=False
        elif obj["kind"]=="Service" and obj["spec"].get("type","ClusterIP") != "ClusterIP":
            raise ValueError("public exposure is a separate customer-approved binding")
        objects.append(obj)
        component_owners[key]=component["owner"]
        if component.get("reviewedHandoff"): adoptions[key]=component["reviewedHandoff"]
    retained=spec.get("retainedReferences",[])
    if any(r["namespace"]!=ns for r in retained):raise ValueError("retained reference crosses installation namespace")
    blocked, profile = installation_gate(lock, spec)
    if not qualified and not blocked:
        blocked.append("runtime artifact is not qualified")
    record = {
        "apiVersion": "products.8iops.com/v1alpha1", "kind": "InstallationRender",
        "installationId": spec["installationId"],
        "target": spec["target"],
        "acceptedStateKey": ["8i", spec["target"]["clusterIdentityDigest"], spec["installationId"]],
        "runtimeArtifact": spec["runtimeArtifact"],
        "installationProfile": spec["installationProfile"],
        "businessVerified": False, "postInstallAcceptanceRequired": True,
        "productQualificationGaps": list(lock.get("qualificationGaps", [])),
        "bindingDigest": digest(binding), "objectsDigest": digest(objects),
        "componentOwners": component_owners, "reviewedHandoffs": adoptions, "retainedReferences": retained,
        "inventory": [{"kind": o["kind"], "namespace": ns, "name": o["metadata"]["name"], "revokeDisposition":"stop-and-retain" if o["kind"]=="StatefulSet" else "delete-runtime"} for o in objects],
        "activationPermitted": qualified and not blocked, "qualificationGaps": blocked,
        "dataDisposition": "retain; uninstall must not delete host namespace, DB, Secret or persistent data",
        "status": "rendered-not-installed"}
    return {"binding": binding, "objects": objects, "installation": record}

def main():
    p = argparse.ArgumentParser()
    p.add_argument("binding", type=Path)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--require-qualified", action="store_true")
    args = p.parse_args()
    result = render(json.loads(args.binding.read_text()))
    if args.require_qualified and result["installation"]["qualificationGaps"]:
        raise SystemExit("Producer qualification incomplete: " + "; ".join(result["installation"]["qualificationGaps"]))
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "package.json").write_text(json.dumps(result, indent=2) + "\n")
    (args.output / "objects.json").write_text(json.dumps({"apiVersion": "v1", "kind": "List", "items": result["objects"]}, indent=2) + "\n")
    (args.output / "installation.json").write_text(json.dumps(result["installation"], indent=2) + "\n")
    print(json.dumps({"output": str(args.output), "objectsDigest": result["installation"]["objectsDigest"],
                      "activationPermitted": result["installation"]["activationPermitted"]}))

if __name__ == "__main__":
    main()


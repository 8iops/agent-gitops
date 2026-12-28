"""Single-runtime delivery boundary for the managed Exposure controller fix."""
import hashlib
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).parents[1]
RID = "agent-runtime-exact-tenant-control-controller"
IDENTITY = "apps/Deployment/tenant-infrastructure/tenant-control-controller"
SOURCE = "323b191b14fc22e418a3b715bd8781c9d34f5f98"
IMAGE = "registry.re8ch.com/image/re8ch-ai-operations@sha256:7f28adf7fc8b1895ee2368b4e1e069c5b0729026ff01ea5bec3709225f1ad51b"


def docs(path):
    return [x for x in yaml.safe_load_all((ROOT / path).read_text()) if x]


def test_exact_controller_limits_changes_to_approved_image_env_and_scoped_tls_listener():
    deployment, = docs(f"releases/{RID}/tenant-control-controller.yaml")
    assert (deployment["apiVersion"], deployment["kind"], deployment["metadata"]) == (
        "apps/v1", "Deployment", {"name": "tenant-control-controller", "namespace": "tenant-infrastructure"})
    expected = next(x for x in docs("clusters/re8ch/tenant-runtime-authority-resources.yaml")
                    if x["kind"] == "Deployment" and x["metadata"]["name"] == "tenant-control-controller")
    container = expected["spec"]["template"]["spec"]["containers"][0]
    container["image"] = IMAGE
    sentry = [e for e in deployment["spec"]["template"]["spec"]["containers"][0]["env"]
              if e["name"].startswith("SENTRY_")]
    assert {e["name"] for e in sentry} == {"SENTRY_ENVIRONMENT", "SENTRY_RELEASE"}
    assert next(e for e in sentry if e["name"] == "SENTRY_RELEASE")["value"] == "tenant-control@" + SOURCE
    provisioners = {"admin": ["tenant-infrastructure"], "artchais": ["artchais"], "re8ch": ["ledger"]}
    container["env"][:0] = sentry + [
        {"name": "PROVISIONER_BINDINGS", "value": json.dumps(provisioners, separators=(",", ":"))}
    ]
    container["env"] = [
        {"name": "KUBERNETES_SERVICE_HOST", "valueFrom": {"fieldRef": {"apiVersion": "v1", "fieldPath": "status.hostIP"}}},
        {"name": "KUBERNETES_SERVICE_PORT", "value": "6443"},
        {"name": "KUBERNETES_SERVICE_PORT_HTTPS", "value": "6443"},
    ] + container["env"]
    for entry in container["env"]:
        if entry["name"] in ("POD_NAME", "POD_NAMESPACE"):
            entry["valueFrom"]["fieldRef"]["apiVersion"] = "v1"
    tls = "eighti-invocation-tls"
    mount = "/var/run/" + tls
    index = next(i for i, e in enumerate(container["env"]) if e["name"] == "LISTEN_PORT")
    container["env"].insert(index, {"name": "EIGHTI_INVOCATION_TLS_DIR", "value": mount})
    customer = json.loads((ROOT / "operations/catalog-directory/re8ch-bindings.json").read_text())["Consumers"]
    assert len(customer) == 1 and customer[0]["Tenant"] == "re8ch"
    pins = [{"tenant": "re8ch", "tool": "tool://8iops/" + tool, "binding": customer[0][key]}
            for tool, key in [("agent-directory", "Binding"), ("tool-catalog", "CatalogBinding")]]
    container["env"].insert(index, {"name": "EIGHTI_CONSUMER_READ_BINDINGS",
                                    "value": json.dumps(pins, separators=(",", ":"))})
    container["ports"].append({"name": "eighti-tls", "containerPort": 19451})
    container["volumeMounts"].append({"name": tls, "mountPath": mount, "readOnly": True})
    expected["spec"]["template"]["spec"]["volumes"].insert(0, {
        "name": tls, "secret": {"secretName": tls,
                               "items": [{"key": key, "path": key} for key in ("tls.crt", "tls.key")]}})
    assert deployment == expected
    assert docs(f"releases/{RID}/kustomization.yaml")[0]["resources"] == ["tenant-control-controller.yaml"]


def test_contract_has_one_existing_deployment_same_manager_and_no_force():
    contract, = docs(f"contracts/{RID}.yaml")
    authorization = contract["spec"]["authorization"]
    assert authorization == {
        "fieldManager": "re8ch-release/agent-runtime-exact-tenant-api",
        "resources": ["apps/Deployment"], "objectNames": ["tenant-control-controller"],
        "allowClusterScoped": False, "requireExisting": True, "forceConflictObjects": [],
    }
    assert contract["spec"]["inventory"]["digest"] == "sha256:30fa6605d15964704d8cd67ab6ee6d40eb0ce69919e6ec06d956126e56c11ddf"
    assert contract["spec"]["lifecycle"]["prune"] is False
    assert contract["spec"]["lifecycle"]["deletionAllowlist"] == []
    scheduled, = docs("operations/releases/scheduled-reconcile.yaml")
    assert RID not in scheduled["spec"]["releases"]


def test_generated_domain_excludes_only_controller_and_keeps_other_objects():
    path = "releases/agent-runtime-domain-tenant-infrastructure/resources.yaml"
    # Reinsert the separately owned route to retain the original approved byte commitment.
    # Only ownership moves; every object payload must remain exactly equal.
    remaining = docs(path)
    # New independently initialized instances are adopted after this historical
    # handoff. Exclude only their exact identities from its old byte commitment.
    additions = docs('clusters/re8ch/independent-runtime-database-instances.yaml')
    added_ids = {(x['apiVersion'], x['kind'], x['metadata']['namespace'], x['metadata']['name']) for x in additions}
    added = [x for x in remaining if (x['apiVersion'],x['kind'],x['metadata']['namespace'],x['metadata']['name']) in added_ids]
    assert len(added) == 2
    remaining = [x for x in remaining if (x['apiVersion'],x['kind'],x['metadata']['namespace'],x['metadata']['name']) not in added_ids]
    assert not any(x["kind"] == "Deployment" and x["metadata"]["name"] == "tenant-control-controller" for x in remaining)
    policy = next(x for x in docs("clusters/re8ch/tenant-runtime-authority-resources.yaml")
                  if x["kind"] == "NetworkPolicy" and x["metadata"]["name"] == "tenant-api")
    route, = docs("releases/agent-runtime-exact-agent-custody-route/resources.yaml")
    # Remove only the post-handoff independent enrollment selector.
    independent, legacy = route["spec"]["rules"]
    assert independent["backendRefs"] == [{"name": "session-custody", "port": 80}]
    route["spec"]["rules"] = [legacy]
    assert not any(x["kind"] == "HTTPRoute" and x["metadata"]["name"] == "agent-session-custody" for x in remaining)
    # The independent provider image has a subsequent reviewed overlay. Restore
    # its historical image only while reconstructing the original handoff bytes.
    provider = next(x for x in remaining if x["kind"] == "Deployment" and x["metadata"]["name"] == "postgresql-provider")
    historical = next(x for x in docs("clusters/re8ch/tenant-runtime-authority-resources.yaml")
                      if x["kind"] == "Deployment" and x["metadata"]["name"] == "postgresql-provider")
    provider["spec"]["template"]["spec"]["containers"][0]["image"] = historical["spec"]["template"]["spec"]["containers"][0]["image"]
    # Reconstruct the original ACL without the subsequent private database caller.
    provider_acl, = [x for x in remaining if x["kind"] == "NetworkPolicy" and x["metadata"]["name"] == "postgresql-provider"]
    provider_acl["spec"]["ingress"].remove({
        "from": [{"podSelector": {"matchLabels": {"app": "workload-executor"}}}],
        "ports": [{"port": 8080, "protocol": "TCP"}],
    })
    original = sorted(remaining + [policy, route], key=lambda x: "/".join([x["apiVersion"].split("/")[0] if "/" in x["apiVersion"] else "core", x["kind"], x["metadata"].get("namespace", "_"), x["metadata"]["name"]]))
    raw = json.dumps(original, sort_keys=True, separators=(",", ":")).encode()
    assert hashlib.sha256(raw).hexdigest() == "015331ce940fffa1b416265dd1de9028ca68805658ebce8fae6d6e19df2c7c2c"
    domain, = docs("contracts/agent-runtime-domain-tenant-infrastructure.yaml")
    assert IDENTITY not in domain["spec"]["authorization"]["forceConflictObjects"]
    cohort = json.loads((ROOT / "operations/releases/domain-cohort.json").read_text())
    assert {"identity": IDENTITY, "reason": "existing-release-contract"} in cohort["deferred"]
    # Historical source bytes and accepted handoff identity remain pinned.
    transfer = json.loads((ROOT / "operations/releases/authority-transfers.json").read_text())["tenant-infrastructure"]
    assert transfer["sourceDigest"] == "sha256:41d7d09ebad4066d0ab49caae5ed0d2c74c37886a47450ecf2c7d2f58649d569"
    assert transfer["previousAcceptedDigest"] == "sha256:41da942d273cdf8126b2d13621648a1d5bec1e6e2e1ae97e11a1f42469b8fc7a"
    assert IDENTITY not in transfer["forceConflictObjects"]


def test_bootstrap_access_adds_only_named_state_and_existing_deployment():
    state, role, binding = docs("operations/releases/tenant-control-exact-release-access.yaml")
    assert state["kind"] == "ConfigMap" and state["metadata"]["name"] == "ssa-state-" + RID
    assert not state.get("data") and state["metadata"]["namespace"] == "tenant-infrastructure"
    assert role["kind"] == "Role" and role["rules"] == [
        {"apiGroups": [""], "resources": ["configmaps"], "resourceNames": ["ssa-state-" + RID], "verbs": ["get", "patch", "update"]},
        {"apiGroups": ["apps"], "resources": ["deployments"], "resourceNames": ["tenant-control-controller"], "verbs": ["get", "patch", "update"]},
    ]
    assert binding["roleRef"] == {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": RID}
    assert binding["subjects"] == [{"apiGroup": "rbac.authorization.k8s.io", "kind": "Group", "name": "re8ch:release-executor:agent-runtime"}]


def test_old_exact_release_cannot_render_or_schedule_another_controller_writer():
    assert not (ROOT / "contracts/agent-runtime-exact-tenant-api.yaml").exists()
    scheduled, = docs("operations/releases/scheduled-reconcile.yaml")
    assert "agent-runtime-exact-tenant-api" not in scheduled["spec"]["releases"]
    assert RID not in scheduled["spec"]["releases"]

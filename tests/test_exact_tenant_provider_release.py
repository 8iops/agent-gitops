from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
RELEASE_ID = "agent-runtime-exact-tenant-provider-reconciler"
IMAGE = (
    "registry.re8ch.com/image/re8ch-ai-operations@sha256:"
    "ff3a6bb2439b5bac3b646a58cd2b53fee299323c1e53cf061b253f0ab5236e62"
)


def documents(path):
    return [item for item in yaml.safe_load_all((ROOT / path).read_text()) if item]


def test_exact_provider_release_preserves_the_live_digest_pinned_deployment():
    release = documents(
        "releases/agent-runtime-exact-tenant-provider-reconciler/tenant-provider-reconciler.yaml"
    )
    assert len(release) == 1
    deployment = release[0]
    assert (deployment["apiVersion"], deployment["kind"]) == ("apps/v1", "Deployment")
    assert deployment["metadata"] == {
        "name": "tenant-provider-reconciler",
        "namespace": "tenant-infrastructure",
    }
    assert deployment["spec"]["template"]["spec"]["containers"][0]["image"] == IMAGE
    env = deployment["spec"]["template"]["spec"]["containers"][0]["env"]
    assert next(item["value"] for item in env if item["name"] == "CUBE_TEMPLATE_ID") == (
        "tpl-78dc15ba4e8a43ff8078f848"
    )
    pod_spec = deployment["spec"]["template"]["spec"]
    assert pod_spec["imagePullSecrets"] == [{"name": "harbor-registry-pull"}]
    assert next(item for item in env if item["name"] == "KUBERNETES_SERVICE_HOST")["valueFrom"]["fieldRef"]["fieldPath"] == "status.hostIP"
    terms = pod_spec["affinity"]["nodeAffinity"]["requiredDuringSchedulingIgnoredDuringExecution"]["nodeSelectorTerms"]
    assert terms[0]["matchExpressions"][0]["values"] == ["r640"]
    assert pod_spec["volumes"][0]["image"]["reference"] == (
        "ghcr.io/stalwartlabs/cli@sha256:"
        "5b70732cb69cdab3ff0894c501544cf0bfa180fa75bcd0eeba4eebe04c1064e1"
    )


def test_exact_provider_contract_and_access_are_bounded_to_provider_objects():
    kustomization = yaml.safe_load(
        (ROOT / f"releases/{RELEASE_ID}/kustomization.yaml").read_text()
    )
    assert kustomization["resources"] == [
        "tenant-provider-reconciler.yaml",
        "tenant-provider-rbac.yaml",
    ]

    contract = yaml.safe_load((ROOT / f"contracts/{RELEASE_ID}.yaml").read_text())
    authorization = contract["spec"]["authorization"]
    assert authorization["resources"] == [
        "apps/Deployment",
        "rbac.authorization.k8s.io/ClusterRole",
        "rbac.authorization.k8s.io/ClusterRoleBinding",
    ]
    assert authorization["objectNames"] == ["tenant-provider-reconciler"]
    assert authorization["forceConflictObjects"] == [
        "apps/Deployment/tenant-infrastructure/tenant-provider-reconciler",
        "rbac.authorization.k8s.io/ClusterRole/_/tenant-provider-reconciler",
        "rbac.authorization.k8s.io/ClusterRoleBinding/_/tenant-provider-reconciler",
    ]
    assert authorization["requireExisting"] is True

    release = documents(
        "releases/agent-runtime-exact-tenant-provider-reconciler/tenant-provider-rbac.yaml"
    )
    assert [item["kind"] for item in release] == ["ClusterRole", "ClusterRoleBinding"]
    service_rule = next(
        rule for rule in release[0]["rules"] if rule["resources"] == ["services", "endpoints"]
    )
    assert service_rule == {
        "apiGroups": [""],
        "resources": ["services", "endpoints"],
        "resourceNames": [
            "ledger-api-gateway-local",
            "pg-re8ch-primary",
            "supabase-studio",
            "supabase-identity-studio",
            "supabase-billing-studio",
            "cube-trial-api",
            "cube-trial-ops",
            "cube-trial-proxy",
        ],
        "verbs": ["get"],
    }
    secret_rule = next(rule for rule in release[0]["rules"] if rule["resources"] == ["secrets"])
    assert secret_rule == {
        "apiGroups": [""], "resources": ["secrets"],
        "resourceNames": ["cube-recovery-secret"], "verbs": ["get"],
    }

    access = documents("operations/releases/tenant-provider-exact-release-access.yaml")
    assert [item["kind"] for item in access] == [
        "ConfigMap", "Role", "RoleBinding", "ClusterRole", "ClusterRoleBinding",
    ]
    role = access[1]
    assert role["metadata"]["name"] == RELEASE_ID
    assert role["rules"] == [
        {
            "apiGroups": [""],
            "resources": ["configmaps"],
            "resourceNames": [f"ssa-state-{RELEASE_ID}"],
            "verbs": ["get", "patch", "update"],
        },
        {
            "apiGroups": ["apps"],
            "resources": ["deployments"],
            "resourceNames": ["tenant-provider-reconciler"],
            "verbs": ["get", "patch", "update"],
        },
    ]
    cluster_role = access[3]
    assert cluster_role["metadata"]["name"] == RELEASE_ID
    assert cluster_role["rules"] == [
        {
            "apiGroups": ["rbac.authorization.k8s.io"],
            "resources": ["clusterroles", "clusterrolebindings"],
            "resourceNames": ["tenant-provider-reconciler"],
            "verbs": ["get", "patch", "update"],
        },
        {
            "apiGroups": ["rbac.authorization.k8s.io"],
            "resources": ["clusterroles"],
            "resourceNames": ["tenant-provider-reconciler"],
            "verbs": ["bind", "escalate"],
        },
    ]
    assert access[4]["subjects"] == [{
        "apiGroup": "rbac.authorization.k8s.io",
        "kind": "Group",
        "name": "re8ch:release-executor:agent-runtime",
    }]

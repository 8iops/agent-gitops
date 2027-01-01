#!/usr/bin/env python3
"""Reject declared executor access that would stop agent-runtime-reconcile.

Every agent-runtime release shares one Kubernetes group. The reconcile job proves
that this group lacks some permissions, and its selector must read the accepted
state of every scheduled release. This check answers the same questions from the
manifests in this repository. It does not read the cluster, so a manifest that
was merged but never applied still shows up only in the scheduled run.
"""
from __future__ import annotations

from pathlib import Path
import re
import shlex
import sys

import yaml

from operation_materialize import state_configmap_name
from profile import GROUP, REPLAY_WORKFLOW, ROOT, scheduled_replay_matrix

LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
# The access for this release is declared in re8ch/service-backend, in
# clusters/re8ch/components/ops/github-actions-agent-runtime-executor-rbac.yaml.
DECLARED_ELSEWHERE = {"agent-runtime-toolhive-operator"}


def denied_permissions(workflow: str) -> list[tuple[str, str, str]]:
    """Read the `expected no` reviews from the reconcile job itself."""
    result = []
    for label, arguments in re.findall(r"^\s*check_access (\S+) no (.+)$", workflow, re.M):
        words = shlex.split(arguments)
        subresource = next((w.split("=", 1)[1] for w in words if w.startswith("--subresource=")), "")
        verb, resource = words[0], words[1]
        result.append((label, verb, f"{resource}/{subresource}" if subresource else resource))
    if not result:
        raise ValueError("the reconcile workflow declares no denied permissions")
    return result


def allows(rule: dict, verb: str, resource: str, name: str = "") -> bool:
    """Kubernetes RBAC semantics for core resources, which are all this gate reviews."""
    names = rule.get("resourceNames") or []
    if names and name not in names:
        return False
    wildcard = "*/" + resource.split("/", 1)[1] if "/" in resource else resource
    return (bool({"", "*"} & set(rule.get("apiGroups") or []))
            and bool({verb, "*"} & set(rule.get("verbs") or []))
            and bool({resource, wildcard, "*"} & set(rule.get("resources") or [])))


def objects(root: Path):
    for path in sorted([*root.rglob("*.yaml"), *root.rglob("*.yml")]):
        text = path.read_text()
        if "rbac.authorization.k8s.io" not in text:
            continue
        try:
            documents = list(yaml.load_all(text, Loader=LOADER))
        except yaml.YAMLError:
            # Chart templates are not plain YAML. None may name the executor group,
            # because its access could not be reviewed here.
            if GROUP in text:
                raise ValueError(f"cannot review executor access in {path}") from None
            continue
        for document in documents:
            if not isinstance(document, dict):
                continue
            items = document["items"] if str(document.get("kind")).endswith("List") else [document]
            yield from ((path, item) for item in items if isinstance(item, dict))


def group_rules(root: Path) -> list[tuple[str | None, str, dict]]:
    """Return (namespace or None for the cluster, source, rule) for the executor group."""
    roles, bindings = {}, []
    for path, item in objects(root):
        kind = item.get("kind")
        namespace = (item.get("metadata") or {}).get("namespace")
        if kind in {"Role", "ClusterRole"}:
            key = (kind, namespace if kind == "Role" else None, item["metadata"]["name"])
            roles.setdefault(key, []).append((path, item))
        elif kind in {"RoleBinding", "ClusterRoleBinding"}:
            if any(s.get("kind") == "Group" and s.get("name") == GROUP for s in item.get("subjects") or []):
                bindings.append((kind, namespace, item["roleRef"]))
    result = []
    for kind, namespace, ref in bindings:
        scope = namespace if kind == "RoleBinding" else None
        for path, role in roles.get((ref["kind"], namespace if ref["kind"] == "Role" else None, ref["name"]), []):
            source = f"{path.relative_to(root)} ({role['metadata']['name']})"
            result += [(scope, source, rule) for rule in role.get("rules") or []]
    return result


def check(root: Path, workflow: str, scheduled: list[dict[str, str]]) -> list[str]:
    rules, errors = group_rules(root), set()
    denied = denied_permissions(workflow)
    for entry in scheduled:
        release, namespace = entry["release-id"], entry["namespace"]
        effective = [(source, rule) for scope, source, rule in rules if scope in {None, namespace}]
        for label, verb, resource in denied:
            errors.update(f"{source} grants {verb} {resource} in {namespace}; {label} must stay denied"
                          for source, rule in effective if allows(rule, verb, resource))
        state = state_configmap_name(release)
        if release not in DECLARED_ELSEWHERE and not any(
                allows(rule, "get", "configmaps", state) for _, rule in effective):
            errors.add(f"{release} is scheduled, but no manifest lets the executor read configmap/{state} in {namespace}")
    return sorted(errors)


def main() -> int:
    errors = check(ROOT, (ROOT / REPLAY_WORKFLOW).read_text(), scheduled_replay_matrix())
    for error in errors:
        print(f"::error title=agent-runtime-reconcile would fail::{error}")
    if not errors:
        print("declared executor access lets agent-runtime-reconcile run")
    return bool(errors)


if __name__ == "__main__":
    sys.exit(main())

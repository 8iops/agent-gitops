#!/usr/bin/env python3
"""Audit declared source coupling; never infer runtime ownership from a snapshot."""
import argparse
import ast
import json
from collections import Counter
from pathlib import Path

import yaml


def audit(root):
    root = Path(root)
    contracts = [yaml.safe_load(p.read_text()) for p in (root / "contracts").glob("agent-runtime-*.yaml")]
    findings = {}
    def record(category, path):
        findings.setdefault(category, set()).add(str(path.relative_to(root)))
    def walk(value, path):
        if isinstance(value, dict):
            for key, child in value.items():
                if key == "hostPath":
                    record("node-filesystem", path)
                elif key == "storageClassName" and isinstance(child, str) and child:
                    record("storage-provider", path)
                elif key == "nameservers" and child:
                    record("cluster-dns", path)
                elif key == "nodeSelectorTerms" and child:
                    record("node-placement", path)
                elif key == "name" and isinstance(child, str) and child.endswith("BINDINGS_JSON") and value.get("value"):
                    record("runtime-identity-snapshot", path)
                elif key == "value" and isinstance(child, str) and child.startswith(("http://", "https://")):
                    record("service-endpoint", path)
                elif key == "image" and isinstance(child, str) and "registry.re8ch.com/" in child:
                    record("artifact-access-binding", path)
                walk(child, path)
        elif isinstance(value, list):
            for child in value:
                walk(child, path)
    for directory in ("clusters", "releases"):
        for path in (root / directory).rglob("*.yaml"):
            try:
                for value in yaml.safe_load_all(path.read_text()):
                    walk(value, path)
            except yaml.YAMLError as error:
                raise ValueError(f"cannot audit YAML: {path.relative_to(root)}") from error
    source = root / "operations/releases/profile.py"
    profiles = []
    for node in ast.parse(source.read_text()).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "EXECUTION_PROFILES" for t in node.targets):
            profiles = [key.value for key in node.value.keys if isinstance(key, ast.Constant)]
    return {"sourceOnly": True, "portableQualified": False,
            "releaseContracts": len(contracts), "reviewedExecutionProfiles": profiles,
            "targetCounts": dict(Counter(c["spec"]["target"]["cluster"] for c in contracts)),
            "requireExistingContracts": sum(bool(c["spec"].get("authorization", {}).get("requireExisting")) for c in contracts),
            "clusterScopedContracts": sum(bool(c["spec"].get("authorization", {}).get("allowClusterScoped")) for c in contracts),
            "bindingCategories": {key: {"files": len(paths), "examples": sorted(paths)[:3]} for key, paths in sorted(findings.items())},
            "qualificationNote": "Source coupling inventory is not a rendered installer or a second-cluster deployment."}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--require-portable", action="store_true")
    args = parser.parse_args()
    result = audit(args.root)
    print(json.dumps(result, indent=2))
    return 1 if args.require_portable and not result["portableQualified"] else 0


if __name__ == "__main__":
    raise SystemExit(main())

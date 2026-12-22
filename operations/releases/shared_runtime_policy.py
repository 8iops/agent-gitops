"""Prevent the retired shared-runtime delivery path from being reused."""
import argparse
from pathlib import Path
import subprocess

import yaml


FROZEN_RELEASE = "agent-runtime-exact-tenant-api-manager"
SHARED_IMAGE_REPOSITORIES = {"re8ch-tenant-mcp", "service-backend-tenant-mcp"}
WORKLOAD_KINDS = {
    "Deployment", "StatefulSet", "DaemonSet", "ReplicaSet", "ReplicationController",
    "Job", "CronJob", "Pod", "PodTemplate", "MCPServer", "VirtualMCPServer",
}
REASON = (
    "legacy shared tenant-api delivery is frozen; repair the independently owned "
    "service and Catalog publication instead. A canonical cutover requires a "
    "reviewed route, authentication and accepted-state ownership handoff."
)


class SharedRuntimeFrozen(ValueError):
    pass


def is_frozen(release_id: str) -> bool:
    return release_id == FROZEN_RELEASE


def require_write_allowed(release_id: str) -> None:
    if is_frozen(release_id):
        raise SharedRuntimeFrozen(REASON)


def contains_shared_image(value) -> bool:
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "image" and isinstance(item, str):
                repository = item.split("@", 1)[0].rsplit("/", 1)[-1].split(":", 1)[0]
                if repository.lower() in SHARED_IMAGE_REPOSITORIES:
                    return True
            if contains_shared_image(item):
                return True
    elif isinstance(value, list):
        return any(contains_shared_image(item) for item in value)
    return False


def is_shared_workload(item: dict) -> bool:
    metadata = item.get("metadata", {})
    # These objects remain live after retirement. No new writer may adopt them.
    if metadata.get("namespace") == "tenant-infrastructure" and (
        item.get("apiVersion", "").split("/", 1)[0], item.get("kind"), metadata.get("name")
    ) in {
        ("apps", "Deployment", "tenant-api"),
        ("v1", "PersistentVolumeClaim", "tenant-platform-state"),
        ("networking.k8s.io", "NetworkPolicy", "tenant-api"),
    }:
        return True
    return (item.get("kind") in WORKLOAD_KINDS
            and (contains_shared_image(item.get("spec", {}))
                 or contains_shared_image(item.get("template", {}))))


def require_payload_allowed(objects: list[dict]) -> None:
    if any(is_shared_workload(item) for item in objects):
        raise SharedRuntimeFrozen(REASON)


def require_contract_write_allowed(contract_path: Path, root: Path | None = None) -> None:
    contract = yaml.safe_load(contract_path.read_text())
    require_write_allowed(contract.get("metadata", {}).get("name", ""))
    source = contract.get("spec", {}).get("source", {})
    if not source.get("path"):
        return
    root = (root or Path(__file__).resolve().parents[2]).resolve()
    path = (root / source["path"]).resolve()
    if root not in path.parents or source.get("renderer") != "kustomize":
        raise ValueError("shared-runtime policy requires the reviewed local Kustomize source")
    rendered = subprocess.check_output(["kubectl", "kustomize", str(path)], text=True,
                                       stderr=subprocess.PIPE, timeout=60)
    require_payload_allowed([item for item in yaml.safe_load_all(rendered) if item])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--contract", type=Path, required=True)
    args = parser.parse_args()
    require_contract_write_allowed(args.contract)

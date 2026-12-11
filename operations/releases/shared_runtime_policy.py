"""Prevent the retired shared-runtime delivery path from being reused."""
import argparse
from pathlib import Path

import yaml


FROZEN_RELEASE = "agent-runtime-exact-tenant-api-manager"
REASON = (
    "legacy shared tenant-api delivery is frozen; repair the independently owned "
    "service and Catalog publication instead. A canonical cutover requires a "
    "reviewed route, authentication and accepted-state ownership handoff."
)


def is_frozen(release_id: str) -> bool:
    return release_id == FROZEN_RELEASE


def require_write_allowed(release_id: str) -> None:
    if is_frozen(release_id):
        raise ValueError(REASON)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--contract", type=Path, required=True)
    args = parser.parse_args()
    require_write_allowed(yaml.safe_load(args.contract.read_text())["metadata"]["name"])

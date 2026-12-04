#!/usr/bin/env python3
"""Select reviewed force objects identically before validation, dry-run and apply."""
import argparse
import json
import os
from pathlib import Path
import re

import yaml
from ssa_executor import PROTECTED_KINDS


def select(contract, enabled, single="", multiple=""):
    if not isinstance(single, str) or not isinstance(multiple, str):
        raise ValueError("force selection inputs must be strings")
    if type(enabled) is not bool:
        raise ValueError("force takeover must be a boolean")
    if single and multiple:
        raise ValueError("single and array force selections are mutually exclusive")
    if not enabled:
        if single or multiple:
            raise ValueError("explicit force selection requires reviewed force takeover")
        return []
    allowed = contract["spec"]["authorization"].get("forceConflictObjects", [])
    pattern = r"[a-z0-9_.-]+/[A-Za-z][A-Za-z0-9]*/(?:_|[a-z0-9][a-z0-9-]*)/[a-z0-9][a-z0-9_.-]*"
    if (not isinstance(allowed, list) or any(not isinstance(x, str) or not re.fullmatch(pattern, x) for x in allowed)
            or len(set(allowed)) != len(allowed)):
        raise ValueError("invalid contract force allowlist")
    if multiple:
        try:
            selected = json.loads(multiple)
        except ValueError:
            raise ValueError("force objects must be a JSON array") from None
        if (not isinstance(selected, list) or not selected or any(not isinstance(x, str) for x in selected)
                or len(set(selected)) != len(selected)):
            raise ValueError("force objects must be a nonempty array of distinct object identities")
    else:
        # Retain the historical blank-input behavior for existing dispatches.
        # New callers wanting a subset must provide the single or array input.
        selected = [single] if single else allowed
    if not set(selected).issubset(allowed):
        raise ValueError("force selection is outside the existing contract allowlist")
    protected = PROTECTED_KINDS | set(contract["spec"]["lifecycle"].get("protectedKinds", []))
    if any(item.split("/")[1] in protected for item in selected):
        raise ValueError("protected objects cannot use force conflicts")
    return sorted(selected)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--contract", type=Path, required=True)
    parser.add_argument("--enabled", choices=["true", "false"], required=True)
    args = parser.parse_args()
    try:
        selected = select(yaml.safe_load(args.contract.read_text()), args.enabled == "true",
                          os.environ.get("REVIEWED_FORCE_OBJECT", ""),
                          os.environ.get("REVIEWED_FORCE_OBJECTS", ""))
    except (ValueError, TypeError, KeyError) as error:
        raise SystemExit(str(error)) from None
    for identity in selected:
        print(identity)


if __name__ == "__main__":
    main()

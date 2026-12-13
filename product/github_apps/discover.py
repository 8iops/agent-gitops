"""Observe consumer App capabilities without acquiring or changing their grants."""
import argparse
import json
import re

from product.github_apps.inspect_consumer import github


def discover(org, read=github):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", org):
        raise ValueError("invalid organization")
    result = []
    seen = set()
    for page in range(1, 101):
        data = read(f"orgs/{org}/installations?per_page=100&page={page}")
        for app in data["installations"]:
            if (app["target_type"] != "Organization"
                    or app["account"]["login"].lower() != org.lower()
                    or app["id"] in seen):
                raise ValueError("inconsistent organization inventory")
            seen.add(app["id"])
            permissions = app["permissions"]
            events = set(app["events"])
            candidates = []
            if app["suspended_at"] is None:
                for event in ("issues", "pull_request", "discussion", "issue_comment"):
                    if event in events:
                        candidates.append("event:" + event)
                for key in ("issues", "discussions", "pull_requests", "organization_projects"):
                    if permissions.get(key) in ("write", "admin"):
                        candidates.append("write:" + key)
                if permissions.get("administration") in ("read", "write", "admin"):
                    candidates.append("read:branch_policy")
            result.append({"app": app["app_slug"], "app_id": app["app_id"],
                           "selection": app["repository_selection"], "permissions": dict(permissions),
                           "suspended": app["suspended_at"] is not None,
                           "candidates": candidates})
        if len(seen) == data["total_count"]:
            return sorted(result, key=lambda row: row["app"])
        if not data["installations"]:
            break
    raise ValueError("incomplete installation inventory")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("organization")
    print(json.dumps(discover(parser.parse_args().organization), indent=2))

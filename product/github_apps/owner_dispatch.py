"""Trusted Actions bridge. Write result.json only for a matched bot receipt."""
import argparse
import json
import os
from pathlib import Path
import re

from . import owner_queue as q

ORDER = "8i-order-v1\n"
RESULT = "8i-result-v1\n"
PATHS = ("runtime/agent-town/bridge.py", "tests/test_centurion_native.py")
OUTPUT = Path("result.json")


def parse(text):
    if not isinstance(text, str) or len(text) > 60000:
        return None
    try:
        obj = json.loads(text)
    except (ValueError, RecursionError):
        return None
    return obj if isinstance(obj, dict) else None


def spec(api, item, working=False):
    if item["project"] != "project:runtime":
        return None
    issue = api("GET", f'{q.ROOT}/issues/{item["issue"]}', None)
    labels = {x["name"] for x in issue["labels"]}
    if ("pull_request" in issue or issue["state"] != "open" or issue["html_url"] != item["url"]
            or issue["user"]["login"] != "Woomou" or issue["user"]["type"] != "User"
            or issue["assignees"] or q.READY not in labels or labels & q.projects() != {"project:runtime"}
            or ("agent:working" in labels) != working):
        return None
    body = parse(issue["body"])
    if (not body or set(body) != {"path", "first", "last", "description"} or body["path"] not in PATHS
            or type(body["first"]) is not int or type(body["last"]) is not int
            or not 1 <= body["first"] <= body["last"] <= 1000000
            or not isinstance(body["description"], str) or not body["description"].strip()
            or len(body["description"]) > 4000):
        return None
    return body


def order_for(state, data):
    return {key: state[key] for key in ("issue", "agent", "fence", "revision")} | data


def pending(api, agent):
    refs = api("GET", q.ROOT + "/git/matching-refs/heads/8i-claims/", None)
    q.require(isinstance(refs, list))
    for row in refs:
        match = re.fullmatch("refs/heads/8i-claims/issue-([1-9][0-9]*)", row["ref"])
        if match:
            state = q.status(api, int(match[1]))
            if state and state["agent"] == agent and state["state"] == "unconfirmed":
                return state
    return None


def collect(api, state):
    number = state["issue"]
    data = spec(api, state, working=True)
    if not data:
        return {"blocked": True, "issue": number}
    current = q.eligible(api, number, working=True)
    if not current or any(state[key] != value for key, value in current.items()):
        return {"blocked": True, "issue": number}
    order = order_for(state, data)
    sent = False
    for comment in q.pages(api, f"/issues/{number}/comments"):
        user = comment["user"]
        body = comment.get("body") or ""
        if user["type"] != "Bot" or comment["created_at"] != comment["updated_at"]:
            continue
        if user["login"] == "github-actions[bot]" and body.startswith(ORDER):
            if parse(body[len(ORDER):]) == order:
                sent = True
        elif sent and user["login"] == "8i-agent[bot]" and body.startswith(RESULT):
            reply = parse(body[len(RESULT):])
            if (reply and set(reply) == {"issue", "agent", "fence", "edit"}
                    and type(reply["issue"]) is int and isinstance(reply["edit"], dict)
                    and reply["edit"].get("agent") == "centurion-" + order["agent"]
                    and all(reply[k] == order[k] for k in ("issue", "agent", "fence"))):
                with OUTPUT.open("x", encoding="utf-8") as file:
                    json.dump(dict(order=order, edit=reply["edit"]), file)
                return {"received": True, "issue": number}
    return {"waiting": sent, "issue": number}


def dispatch(api, agent):
    q.require(agent in q.AGENTS and not OUTPUT.exists() and not OUTPUT.is_symlink())
    old = pending(api, agent)
    if old:
        return collect(api, old)
    for item, _ in q.scan(api):
        data = spec(api, item)
        if not data:
            continue
        issue = item["issue"]
        state = q.claim(api, agent, issue)
        if not state["claimed"] or data != spec(api, state):
            continue
        saved = q.reserve(api, agent, issue, state["fence"])
        if not saved["reserved"]:
            continue
        path = f"{q.ROOT}/issues/{issue}"
        api("POST", path + "/labels", {"labels": ["agent:working"]})
        if data != spec(api, saved, working=True):
            return {"blocked": True, "issue": issue}
        body = ORDER + json.dumps(order_for(saved, data), ensure_ascii=False, separators=(",", ":"))
        comment = api("POST", path + "/comments", {"body": body})
        q.require(comment["user"]["login"] == "github-actions[bot]" and comment["body"] == body)
        return {"sent": True, "issue": issue}
    return {"sent": False}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("agent", choices=q.AGENTS)
    args = parser.parse_args()
    q.require_trusted_workflow()
    print(json.dumps(dispatch(q.github_api(os.environ["GH_TOKEN"]), args.agent)))


if __name__ == "__main__":
    main()

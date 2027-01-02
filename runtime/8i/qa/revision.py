"""Reuse only a completed product run for the same source and trust boundary."""
import json
import os
import subprocess
from urllib.parse import urlencode

STEP = "Run the 8i product scenarios"
JOBS = {"workflow_dispatch": ("8i-runtime-release.yml", "release")}


def prior_success(fetch, repo, event, sha, run_id, attempt):
    workflow, job = JOBS[event]
    query = urlencode({"event": event, "head_sha": sha, "per_page": 30})
    runs = fetch(f"actions/workflows/{workflow}/runs?{query}")["workflow_runs"]
    for run in runs:
        if (run["head_sha"] != sha or run["event"] != event
                or run["path"] != ".github/workflows/" + workflow
                or (run.get("head_repository") or {}).get("full_name") != repo):
            continue
        if run["head_branch"] != "main":
            continue
        previous = attempt - 1 if run["id"] == run_id else run["run_attempt"]
        if previous < 1 or run["id"] > run_id:
            continue
        for entry in fetch(f"actions/runs/{run['id']}/attempts/{previous}/jobs?per_page=100")["jobs"]:
            if (entry["name"] == job and entry["head_sha"] == sha and entry["conclusion"] == "success"
                    and any(s["name"] == STEP and s["conclusion"] == "success" for s in entry["steps"])):
                return entry["html_url"]
    return None


if __name__ == "__main__":
    repo = os.environ["GITHUB_REPOSITORY"]
    event = os.environ["GITHUB_EVENT_NAME"]

    def fetch(path):
        return json.loads(subprocess.check_output(["gh", "api", f"repos/{repo}/{path}"], timeout=15))

    try:
        proof = prior_success(fetch, repo, event, os.environ["GITHUB_SHA"],
                              int(os.environ["GITHUB_RUN_ID"]), int(os.environ["GITHUB_RUN_ATTEMPT"]))
    except (KeyError, TypeError, ValueError, subprocess.SubprocessError, OSError):
        proof = None
    print("Reusing " + proof if proof else "No matching proof. Running product scenarios.")
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        print("reuse=" + ("yes" if proof else "no"), file=output)

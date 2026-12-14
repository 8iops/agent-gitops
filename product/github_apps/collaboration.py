"""Bound issue handoff. Only signed workload claims can select a role."""
import json
import os
import re
from urllib.parse import urlencode
from urllib.request import Request, build_opener

from .installer import NoRedirect, require

REPO = "pillars-infra/network-gitops"
ROOT = "/repos/" + REPO
ISSUE = ROOT + "/issues/499"
AUD = "https://auth.re8ch.com/auth/v1/job-decision"
MARK = "<!-- eighti:AT-007b927-05:580:v1 -->"
PULSAR = "8i-pulsar[bot]"
RED = "8i-redshift[bot]"


def authorize(slug, binding):
    require(slug in ("8i-pulsar", "8i-redshift"))
    require(binding["org"] == "pillars-infra" and binding["repo"] == "network-gitops")
    require(binding["repo_id"] == 1435935851 and binding["org_id"] == 334604858)
    require(os.environ["GITHUB_REF"] == "refs/heads/main")
    actor = os.environ["GITHUB_ACTOR"]
    wake = actor == "Woomou"
    delivery = os.environ.get("DELIVERY", "")
    if wake:
        require(slug == "8i-pulsar" and not delivery)
    else:
        require(actor == "re8ch-enterprise-delivery[bot]" and
                os.environ["GITHUB_WORKFLOW_REF"] == "8iops/agent-gitops/.github/workflows/agent-town-task.yml@refs/heads/main" and
                re.fullmatch(r"(?:product-unit-[0-9a-f]{32}|collaboration-[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})", delivery))
    opener = build_opener(NoRedirect())
    url = os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"]
    require(url.startswith("https://"))
    request = Request(url + ("&" if "?" in url else "?") + urlencode({"audience": AUD}),
                      headers={"Authorization": "Bearer " + os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]})
    with opener.open(request, timeout=15) as response:
        token = json.load(response)["value"]
    with opener.open(Request(AUD, data=b"", headers={"Authorization": "Bearer " + token}), timeout=15) as response:
        grant = json.load(response)
    require(grant == {"environment": slug, "run": os.environ["GITHUB_RUN_ID"],
                      "sha": os.environ["GITHUB_SHA"], "consumer": "pillars-infra",
                      "repository": REPO, "issue": "6836746671", "app": str(binding["app_id"]),
                      "operation": "wake" if wake else "reply"})
    return "wake" if wake else "reply"


def handoff(api, slug, mode):
    issue = api("GET", ISSUE, None)
    require(issue["id"] == 6836746671 and issue["state"] == "open" and "pull_request" not in issue)
    require("AT-007b927-05" in issue["body"])
    labels = {v["name"] for v in issue["labels"]}
    if mode == "wake":
        require(slug == "8i-pulsar" and "agent:working" not in labels)
        result = api("POST", ISSUE + "/labels", {"labels": ["agent:working"]})
        require(any(v["name"] == "agent:working" for v in result))
        return {"task": "wake", "issue": 499}
    require(mode == "reply" and "agent:working" in labels)
    require(issue["comments"] < 100)
    rows = api("GET", ISSUE + "/comments?per_page=100", None)
    require(len(rows) < 100)
    def find(actor):
        found = [v for v in rows if v["user"]["login"] == actor and v["body"].endswith(MARK)]
        require(len(found) <= 1)
        return found[0] if found else None
    prior = find(slug + "[bot]")
    if prior:
        return {"task": "already-replied", "comment": prior["id"]}
    def read(path):
        with build_opener(NoRedirect()).open(Request("https://api.github.com" + ROOT + path,
                 headers={"Accept": "application/vnd.github+json"}), timeout=15) as result:
            return json.load(result)
    pr = read("/pulls/580")
    require(pr["base"]["repo"]["full_name"] == REPO and pr["base"]["ref"] == "main")
    sha = pr["head"]["sha"]
    require(re.fullmatch("[0-9a-f]{40}", sha))
    files = {f["filename"] for f in read("/pulls/580/files?per_page=100")}
    require("installer/src/customer_recipe_schema.rs" in files and
            "installer/release/prepare_publicedge_api.py" in files)
    if slug == "8i-pulsar":
        body = (f"AT-007b927-05 · 已核对 #580 的 `{sha[:12]}`。改动覆盖客户配方校验和 PublicEdge API 升级准备。"
                "请 Redshift 复核同一提交的原生构建、测试及客户验收边界。来源 #498。")
    else:
        previous = find(PULSAR)
        require(slug == "8i-redshift" and previous and sha[:12] in previous["body"])
        checks = read("/commits/" + sha + "/check-runs?per_page=100")["check_runs"]
        relevant = [c for c in checks if c["name"] in ("rust","render") or c["name"].startswith("native (")]
        require(relevant)
        passed = sum(c["conclusion"] == "success" for c in relevant)
        body = (f"AT-007b927-05 · 复核 [Pulsar 的交接](https://github.com/{REPO}/issues/499#issuecomment-{previous['id']})。"
                f"#580 `{sha[:12]}` 的原生构建、Rust 和渲染检查中，{passed}/{len(relevant)} 项通过。"
                "生产验收还需客户升级回执、权威 DNS 和公网 HTTPS 探测，暂不标记完成。")
    body += "\n\n" + MARK
    created = api("POST", ISSUE + "/comments", {"body": body})
    row = api("GET", ROOT + "/issues/comments/" + str(created["id"]), None)
    require(row["body"] == body and row["user"]["login"] == slug + "[bot]" and
            row["issue_url"] == "https://api.github.com" + ISSUE)
    return {"task": "reply", "comment": row["id"], "source": sha}

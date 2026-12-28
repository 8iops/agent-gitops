"""Project per-agent encrypted login envelopes only into their existing Secrets."""
import base64
import json
import os
import re
from pathlib import Path
import subprocess
import ssl
import sys
from urllib.parse import urlsplit

import yaml

from kube_endpoint import ENDPOINTS


AGENTS = "aurora eclipse magnetar nebula pulsar quasar redshift solaris supernova zenith".split()


def agent_signer(item, record, agent):
    # Only pods explicitly configured for this rollout receive a writer key.
    pod = item["spec"]["template"]["spec"]
    entries = [(c["name"], e) for c in pod["containers"] + pod.get("initContainers", [])
               for e in c.get("env", []) if e["name"] == "GITHUB_AGENT_SIGNING_PEM"]
    if not entries:
        return None
    name = "centurion-" + agent
    expected = {"name": name + "-login", "key": "GITHUB_AGENT_SIGNING_PEM"}
    if (item["metadata"]["name"] != name or len(entries) != 1 or entries[0][0] != "userhub-tools"
            or entries[0][1]["valueFrom"]["secretKeyRef"] != expected or not record.get("agentPem")):
        raise SystemExit("invalid independent signer binding")
    # The existing GitHub App JWT path keeps the key off disk and out of the command line.
    from product.github_apps.centurion import writer_slug, CATALOG, github_api, assertion
    slug = writer_slug(name)
    app_id = CATALOG["apps"][slug]["id"]
    actual = github_api(assertion(record["agentPem"], app_id))("GET", "/app", None)
    if actual["id"] != app_id or actual["slug"] != slug:
        raise SystemExit("unexpected independent signer identity")
    return record["agentPem"]


def project():
    import urllib3
    directory = Path(os.environ["RUNNER_TEMP"]) / "sealed"
    manifests = Path("releases/agent-runtime-exact-centurion/resources.yaml")
    workloads = {x["metadata"]["name"]: x for x in yaml.safe_load_all(manifests.read_text())}
    accounts = {name: item["metadata"]["annotations"]["catalog.re8ch.com/account-ref"]
                for name, item in workloads.items()}
    agent_keys = {}
    signer = json.loads(subprocess.run(
        ["sops", "decrypt", str(directory / "github.enc.json")], capture_output=True, check=True
    ).stdout)
    if (signer["run"] != os.environ["GITHUB_RUN_ID"] or not signer["pem"]
            or not re.fullmatch(r"[1-9]\d*(,[1-9]\d*)*", signer["orgs"])):
        raise SystemExit("invalid GitHub App envelope")
    models = {}
    passwords = {}
    for agent in AGENTS:
        result = subprocess.run(["sops", "decrypt", str(directory / f"{agent}.enc.json")], capture_output=True, check=True)
        record = json.loads(result.stdout)
        if record["agent"] != agent or record["run"] != os.environ["GITHUB_RUN_ID"] or not record["password"]:
            raise SystemExit("invalid login envelope")
        model = record["model"]
        if (model["agentRef"] != "centurion-" + agent or model["userId"] != accounts[model["agentRef"]]
                or model["model"] != "centurion-auto" or not model["apiKey"].startswith("sk-")):
            raise SystemExit("invalid model binding")
        agent_keys[agent] = agent_signer(workloads[model["agentRef"]], record, agent)
        models[agent] = model
        passwords[agent] = record["password"]
    if len({m["apiKey"] for m in models.values()}) != len(AGENTS):
        raise SystemExit("duplicate model material")
    if len(set(passwords.values())) != len(AGENTS):
        raise SystemExit("duplicate login material")
    config = yaml.safe_load(Path(os.environ["KUBECONFIG"]).read_text())
    cluster = config["clusters"][0]["cluster"]
    if cluster["server"] not in ENDPOINTS["re8ch"]:
        raise SystemExit("unexpected cluster endpoint")
    endpoint = urlsplit(cluster["server"])
    ca = base64.b64decode(cluster["certificate-authority-data"]).decode()
    with urllib3.HTTPSConnectionPool(
        endpoint.hostname, endpoint.port or 443,
        ssl_context=ssl.create_default_context(cadata=ca),
        server_hostname=cluster.get("tls-server-name", endpoint.hostname),
        timeout=20, retries=False,
    ) as pool:
        for agent, password in passwords.items():
            response = pool.request(
                "PATCH", f"/api/v1/namespaces/re8ch-centurion/secrets/centurion-{agent}-login",
                headers={"Authorization": "Bearer " + config["users"][0]["user"]["token"],
                         "Content-Type": "application/merge-patch+json"},
                body=json.dumps({"stringData": {
                    "GITHUB_APP_SIGNING_PEM": signer["pem"],
                    "GITHUB_APP_ORG_IDS": signer["orgs"],
                    **({"GITHUB_AGENT_SIGNING_PEM": agent_keys[agent]} if agent_keys[agent] else {}),
                    "USERHUB_PASSWORD": password, "model.json": json.dumps(models[agent])}}).encode(), redirect=False, preload_content=False,
            )
            response.close()
            if response.status != 200:
                raise SystemExit(f"login projection failed (HTTP {response.status})")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    project()

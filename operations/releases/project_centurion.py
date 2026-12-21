"""Project per-agent encrypted login envelopes only into their existing Secrets."""
import base64
import json
import os
from pathlib import Path
import subprocess
import ssl
from urllib.parse import urlsplit

import urllib3
import yaml

from kube_endpoint import ENDPOINTS


AGENTS = "aurora eclipse magnetar nebula pulsar quasar redshift solaris supernova zenith".split()


def project():
    directory = Path(os.environ["RUNNER_TEMP"]) / "sealed"
    passwords = {}
    for agent in AGENTS:
        result = subprocess.run(["sops", "decrypt", str(directory / f"{agent}.enc.json")], capture_output=True, check=True)
        record = json.loads(result.stdout)
        if record["agent"] != agent or record["run"] != os.environ["GITHUB_RUN_ID"] or not record["password"]:
            raise SystemExit("invalid login envelope")
        passwords[agent] = record["password"]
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
                body=json.dumps({"stringData": {"USERHUB_PASSWORD": password}}).encode(), redirect=False, preload_content=False,
            )
            response.close()
            if response.status != 200:
                raise SystemExit(f"login projection failed (HTTP {response.status})")


if __name__ == "__main__":
    project()

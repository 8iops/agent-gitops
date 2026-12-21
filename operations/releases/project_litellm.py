"""Patch only the named provider Secret without requiring read permission."""
import base64
import json
import os
from pathlib import Path
import re
import ssl
from urllib.parse import urlsplit

import urllib3
import yaml

from kube_endpoint import ENDPOINTS


def project():
    values = {
        "OPENAI_API_KEY_PRIMARY": os.environ["OPENAI_API_KEY_PRIMARY"],
        "OPENAI_API_KEY_SECONDARY": os.environ["OPENAI_API_KEY_SECONDARY"],
    }
    pattern = re.compile(r"sk-proj-[A-Za-z0-9_-]{100,240}")
    if any(value != value.strip() or not pattern.fullmatch(value) for value in values.values()):
        raise SystemExit("OpenAI project key contract rejected")
    if len(set(values.values())) != 2:
        raise SystemExit("two distinct OpenAI project keys are required")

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
        response = pool.request(
            "PATCH", "/api/v1/namespaces/llm-gateway/secrets/litellm-openai-provider-credentials",
            headers={"Authorization": "Bearer " + config["users"][0]["user"]["token"],
                     "Content-Type": "application/merge-patch+json"},
            body=json.dumps({"stringData": values}).encode(), redirect=False, preload_content=False,
        )
        response.close()
        if response.status != 200:
            raise SystemExit(f"provider projection failed (HTTP {response.status})")


if __name__ == "__main__":
    project()

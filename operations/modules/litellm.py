"""Render a review-only LiteLLM candidate for a dedicated customer namespace."""
import argparse
import hashlib
import json
import jsonschema
import re
from pathlib import Path

if __package__:
    from .selection import resolve
else:
    from selection import resolve

IMAGE = "ghcr.io/berriai/litellm@sha256:28b10a635296730007097390939b55f8696ece548530d4ddda3e31c708b4dc81"


def render(selection, namespace, model):
    plan = resolve(selection)
    module = next((m for m in plan["modules"] if m["component"] == "litellm"), None)
    if not module or module["mode"] != "managed":
        raise ValueError("explicit managed LiteLLM selection required")
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,61}[a-z0-9]|[a-z]", namespace):
        raise ValueError("invalid namespace")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}", model):
        raise ValueError("expected an OpenAI model name")
    customer = hashlib.sha256(selection["customerId"].encode()).hexdigest()[:16]
    name = f"eighti-{customer}-" + module["installationId"]
    labels = {"app.kubernetes.io/instance": name}
    selector = {"matchLabels": labels}

    def resource(api, kind, **fields):
        return dict(apiVersion=api, kind=kind,
                    metadata=dict(name=name, namespace=namespace, labels=labels), **fields)

    config = {
        "model_list": [{"model_name": model, "litellm_params": {
            "model": "openai/" + model, "api_key": "os.environ/OPENAI_API_KEY"}}],
        "general_settings": {"master_key": "os.environ/LITELLM_MASTER_KEY",
                             "database_url": "os.environ/DATABASE_URL"},
        "litellm_settings": {"turn_off_message_logging": True},
    }
    binding = name + "-binding"
    env = [{"name": var, "valueFrom": {"secretKeyRef": {"name": binding, "key": var}}}
           for var in ("LITELLM_MASTER_KEY", "DATABASE_URL", "OPENAI_API_KEY")]
    container = dict(
        name="gateway", image=IMAGE, env=env,
        args=["--config", "/etc/eighti/config.yaml", "--port", "4000"],
        ports=[dict(name="http", containerPort=4000)],
        volumeMounts=[dict(name="config", mountPath="/etc/eighti", readOnly=True)],
        securityContext=dict(allowPrivilegeEscalation=False, capabilities={"drop": ["ALL"]}),
        readinessProbe=dict(httpGet=dict(path="/health/readiness", port="http")),
        livenessProbe=dict(httpGet=dict(path="/health/liveliness", port="http"),
                           initialDelaySeconds=90),
    )
    pod = dict(automountServiceAccountToken=False, containers=[container],
               volumes=[dict(name="config", configMap=dict(name=name))])
    policy = resource("networking.k8s.io/v1", "NetworkPolicy", spec=dict(
        podSelector=selector, policyTypes=["Ingress"],
        ingress=[{"from": [{"podSelector": {"matchLabels": {"eighti-client": name}}}],
                  "ports": [{"protocol": "TCP", "port": 4000}]}]))
    items = [
        policy,
        resource("v1", "ConfigMap", data={"config.yaml": json.dumps(config, sort_keys=True)}),
        resource("apps/v1", "Deployment", spec=dict(
            replicas=1, selector=selector,
            template=dict(metadata=dict(labels=labels, annotations={"eightiops.com/model": model}),
                          spec=pod))),
        resource("v1", "Service", spec=dict(type="ClusterIP", selector=labels,
                                            ports=[dict(port=4000, targetPort="http")])),
    ]
    return dict(customerId=selection["customerId"], installationId=module["installationId"],
                executionAllowed=False, requiredBinding=binding, inventory=items)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("selection", type=Path)
    parser.add_argument("--namespace", required=True)
    parser.add_argument("--model", required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(render(json.loads(args.selection.read_text()), args.namespace,
                                args.model), indent=2))
    except (ValueError, OSError, jsonschema.ValidationError):
        parser.error("invalid installation input")

from pathlib import Path
import yaml

here = Path(__file__).resolve().parent
ns = "toolhive-system"
name = "catalog-session"
image = "docker.io/library/python@sha256:ee1a30c36c5cf43df939eb664489fb167e1bbe07cd884ea694054f6aff4dd9d9"
meta = dict(name=name, namespace=ns)


def resource(kind, **spec):
    return dict(
        apiVersion="toolhive.stacklok.dev/v1beta1",
        kind=kind,
        metadata=meta.copy(),
        spec=spec,
    )


items = [
    dict(
        apiVersion="v1",
        kind="ConfigMap",
        metadata=meta.copy(),
        data={"session.py": (here / "session.py").read_text()},
    ),
    resource("MCPGroup", description="Native Catalog session only"),
    resource(
        "MCPExternalAuthConfig",
        type="tokenExchange",
        tokenExchange=dict(
            tokenUrl="http://catalog-session.toolhive-system.svc.cluster.local:18449/token",
            audience="urn:re8ch:catalog:session",
            subjectTokenType="access_token",
        ),
    ),
]
sidecar = dict(
    name=name,
    image=image,
    command=["python3", "-I", "-B", "/opt/session/session.py"],
    resources=dict(
        requests=dict(cpu="10m", memory="32Mi"), limits=dict(cpu="500m", memory="128Mi")
    ),
    securityContext=dict(
        allowPrivilegeEscalation=False,
        readOnlyRootFilesystem=True,
        runAsNonRoot=True,
        runAsUser=1000,
        capabilities=dict(drop=["ALL"]),
        seccompProfile=dict(type="RuntimeDefault"),
    ),
    volumeMounts=[dict(name=name, mountPath="/opt/session", readOnly=True)],
)
volume = dict(name=name, configMap=dict(name=name))
labels = {"app": name}
items[0:0] = [
    dict(
        apiVersion="networking.k8s.io/v1",
        kind="NetworkPolicy",
        metadata=meta.copy(),
        spec=dict(
            podSelector=dict(matchLabels=labels),
            policyTypes=["Ingress"],
            ingress=[
                {
                    "from": [
                        {
                            "podSelector": {
                                "matchLabels": {
                                    "toolhive-name": "re8ch-native",
                                    "app": "virtualmcpserver",
                                }
                            }
                        },
                        {"podSelector": {"matchLabels": {"toolhive-name": name}}},
                    ],
                    "ports": [
                        dict(protocol="TCP", port=18449),
                        dict(protocol="TCP", port=8080),
                    ],
                }
            ],
        ),
    ),
    dict(
        apiVersion="v1",
        kind="Service",
        metadata=meta.copy(),
        spec=dict(selector=labels, ports=[dict(port=18449, targetPort=18449)]),
    ),
]
sidecar["name"] = "mcp"
items.append(
    resource(
        "MCPServer",
        image=image,
        groupRef=dict(name=name),
        transport="streamable-http",
        mcpPort=18449,
        proxyPort=8080,
        replicas=1,
        backendReplicas=1,
        resources=sidecar["resources"],
        podTemplateSpec=dict(
            spec=dict(
                automountServiceAccountToken=False,
                containers=[sidecar],
                volumes=[volume],
                nodeSelector={"kubernetes.io/hostname": "r640"},
            )
        ),
    )
)
(here.parents[1] / "clusters/re8ch/catalog-session.yaml").write_text(
    yaml.safe_dump_all(items, sort_keys=False)
)

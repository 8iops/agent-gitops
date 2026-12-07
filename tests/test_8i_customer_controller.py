import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"operations/modules"))
import render_installation as render
import customer_controller as control

class API:
    def __init__(self):
        self.objects={}
        self.writes=[]
        self.counter=1
        self.fail_effect=False
        self.lose_lease=False
    def request(self,method,path,body=None,query=None):
        if method=="GET": return copy.deepcopy(self.objects.get(path))
        if query and query.get("dryRun")=="All":
            self.writes.append(("dry",path))
            if self.lose_lease:
                self.objects["/apis/coordination.k8s.io/v1/namespaces/customer-a-8i/leases/product-lock"]["spec"]["holderIdentity"]="other"
            return copy.deepcopy(body)
        self.writes.append((method,path))
        if method=="PUT":
            old=self.objects[path]
            if body["metadata"]["resourceVersion"]!=old["metadata"]["resourceVersion"]:raise control.Refused("CAS conflict")
            self.counter+=1;body=copy.deepcopy(body);body["metadata"]["resourceVersion"]=str(self.counter);self.objects[path]=body;return copy.deepcopy(body)
        if self.fail_effect:raise control.Refused("injected transport unknown")
        if method=="POST":
            dest=path+"/"+body["metadata"]["name"]
            if dest in self.objects:raise control.Refused("create conflict")
            self.counter+=1;v=copy.deepcopy(body);v["metadata"].update(uid="uid-"+str(self.counter),resourceVersion=str(self.counter));self.objects[dest]=v;return copy.deepcopy(v)
        if method=="PATCH":
            old=self.objects[path]
            if old["metadata"]["uid"]!=body["metadata"]["uid"] or old["metadata"]["resourceVersion"]!=body["metadata"]["resourceVersion"]:raise control.Refused("fenced")
            self.counter+=1;v=copy.deepcopy(body);v["metadata"]["resourceVersion"]=str(self.counter);self.objects[path]=v;return copy.deepcopy(v)
        if method=="DELETE":
            old=self.objects[path]
            assert body["preconditions"]=={k:old["metadata"][k] for k in ("uid","resourceVersion")}
            del self.objects[path];return {}

@pytest.fixture
def scenario(tmp_path,monkeypatch):
    product=tmp_path/"product";product.mkdir()
    source=ROOT/"modules/8i"
    binding=json.loads((source/"examples/installation-a.json").read_text())
    binding["spec"]["target"]["clusterIdentityDigest"]="sha256:"+hashlib.sha256(b"cluster-one").hexdigest()
    lock={"runtimeArtifact":binding["spec"]["runtimeArtifact"],"qualificationGaps":[]}
    (product/"runtime.lock.json").write_text(json.dumps(lock))
    (product/"installation.schema.json").write_bytes((source/"installation.schema.json").read_bytes())
    monkeypatch.setattr(render,"PRODUCT",product)
    api=API()
    identity={"namespace":"customer-a-8i","namespaceUID":"ns-one","clusterUID":"cluster-one","recordName":"installation","recordUID":"record-one","leaseName":"product-lock","leaseUID":"lease-one","installationId":"workspace-a"}
    for name,uid in [("kube-system","cluster-one"),("customer-a-8i","ns-one")]:
        api.objects["/api/v1/namespaces/"+name]={"metadata":{"uid":uid,"resourceVersion":"1"}}
    record="/api/v1/namespaces/customer-a-8i/configmaps/installation"
    lease="/apis/coordination.k8s.io/v1/namespaces/customer-a-8i/leases/product-lock"
    api.objects[record]={"metadata":{"name":"installation","uid":"record-one","resourceVersion":"1"},"data":{}}
    api.objects[lease]={"metadata":{"uid":"lease-one","resourceVersion":"1","annotations":{control.TARGET:"cluster-one"}},"spec":{}}
    package=render.render(binding)
    return api,identity,package,record,lease

def test_actual_scoped_actions_and_revoke_retains_host_data(scenario):
    api,identity,p,record,lease=scenario
    receipt=control.Controller(api,identity).run(p,"reconcile",render.digest(p))
    assert receipt["phase"]=="Applied" and len(receipt["uids"])==2
    again=control.Controller(api,identity).run(p,"reconcile",render.digest(p))
    assert again["uids"]==receipt["uids"]
    revoked=control.Controller(api,identity).run(p,"revoke",render.digest(p))
    assert revoked["phase"]=="Revoked"
    assert all("secrets" not in path and "persistentvolumeclaims" not in path for method,path in api.writes)
    assert record in api.objects and lease in api.objects
    assert not any("/deployments/" in k or "/services/" in k for k in api.objects)

def test_lease_loss_after_dryrun_cannot_apply_or_finalize(scenario):
    api,identity,p,record,lease=scenario;api.lose_lease=True
    with pytest.raises(control.Refused,match="lease lost"):
        control.Controller(api,identity).run(p,"reconcile",render.digest(p))
    state=json.loads(api.objects[record]["data"]["installation.json"])
    assert state["phase"]=="OutcomeUnknown"
    assert not any(method=="POST" for method,path in api.writes)

def test_uncertain_effect_restart_never_blindly_replays(scenario):
    api,identity,p,record,lease=scenario;api.fail_effect=True
    with pytest.raises(control.Refused):
        control.Controller(api,identity).run(p,"reconcile",render.digest(p))
    assert json.loads(api.objects[record]["data"]["installation.json"])["phase"]=="OutcomeUnknown"
    # Explicit fixture release simulates operator ownership recovery; pending DB
    # record still prevents replay. The controller never releases uncertainty.
    api.objects[lease]["spec"]["holderIdentity"]=""
    with pytest.raises(control.Refused,match="uncertain"):
        control.Controller(api,identity).run(p,"reconcile",render.digest(p))

@pytest.mark.parametrize("mutation",["cluster","record","foreign","digest","image"])
def test_wrong_identity_or_unsigned_render_rejected(scenario,mutation):
    api,identity,p,record,lease=scenario
    expected=render.digest(p)
    if mutation=="cluster":api.objects["/api/v1/namespaces/kube-system"]["metadata"]["uid"]="other"
    if mutation=="record":api.objects[record]["metadata"]["uid"]="other"
    if mutation=="foreign":
        path=control.resource_path("Deployment",identity["namespace"],"i8-workspace-a")
        api.objects[path]={"metadata":{"uid":"foreign","resourceVersion":"2"}}
    if mutation=="digest":expected="sha256:"+"f"*64
    if mutation=="image":p["objects"][0]["spec"]["template"]["spec"]["containers"][0]["image"]="tenant-mcp:latest"
    with pytest.raises(control.Refused):
        control.Controller(api,identity).run(p,"reconcile",expected)


def test_official_kubeconfig_client_real_http_scoped_lifecycle(scenario, tmp_path):
    """Real SDK/auth/HTTP, fake apiserver semantics; not a Kubernetes admission test."""
    import http.server
    import threading
    import urllib.parse
    api,identity,package,record,lease=scenario
    requests=[]
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def handle_request(self):
            assert self.headers.get("Authorization")=="Bearer fixture-customer-token"
            parsed=urllib.parse.urlparse(self.path)
            raw=self.rfile.read(int(self.headers.get("Content-Length","0")))
            body=json.loads(raw) if raw else None
            query={k:v[0] for k,v in urllib.parse.parse_qs(parsed.query).items()}
            requests.append({"method":self.command,"path":parsed.path,"query":query})
            value=api.request(self.command,parsed.path,body,query)
            self.send_response(404 if value is None else 200)
            self.send_header("Content-Type","application/json");self.end_headers()
            self.wfile.write(json.dumps(value if value is not None else {"kind":"Status","code":404}).encode())
        do_GET=handle_request
        do_POST=handle_request
        do_PUT=handle_request
        do_PATCH=handle_request
        do_DELETE=handle_request
    server=http.server.ThreadingHTTPServer(("127.0.0.1",0),Handler)
    worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
    path=tmp_path/"fixture.kubeconfig"
    path.write_text(json.dumps({"apiVersion":"v1","kind":"Config","clusters":[{"name":"fixture","cluster":{"server":f"http://127.0.0.1:{server.server_port}"}}],
       "users":[{"name":"customer","user":{"token":"fixture-customer-token"}}],
       "contexts":[{"name":"customer","context":{"cluster":"fixture","user":"customer"}}],"current-context":"customer"}))
    try:
        client=control.Kubernetes(path,"customer")
        assert control.Controller(client,identity).run(package,"reconcile",render.digest(package))["phase"]=="Applied"
        assert control.Controller(client,identity).run(package,"reconcile",render.digest(package))["phase"]=="Applied"
        before=len(api.writes)
        assert control.Controller(client,identity).observe()["mutated"] is False
        assert len(api.writes)==before
        assert control.Controller(client,identity).run(package,"revoke",render.digest(package))["phase"]=="Revoked"
        assert any(r["method"]=="PATCH" and r["query"].get("force")=="false" for r in requests)
        assert any(r["query"].get("dryRun")=="All" for r in requests)
        assert any(r["method"]=="DELETE" for r in requests)
    finally:
        server.shutdown();server.server_close();worker.join(timeout=5)


def test_stalwart_components_stop_retain_and_explicit_uid_handoff(scenario):
    api,identity,p,record,lease=scenario
    binding=copy.deepcopy(p["binding"]);ns=identity["namespace"]
    pod={"containers":[{"name":"mail","image":"ghcr.io/example/stalwart@sha256:"+"a"*64}]}
    stateful={"apiVersion":"apps/v1","kind":"StatefulSet","metadata":{"namespace":ns,"name":"stalwart-mail"},
              "spec":{"replicas":1,"selector":{"matchLabels":{"app":"mail"}},"serviceName":"mail",
                      "template":{"metadata":{"labels":{"app":"mail"}},"spec":pod}}}
    cron={"apiVersion":"batch/v1","kind":"CronJob","metadata":{"namespace":ns,"name":"stalwart-sync"},
          "spec":{"schedule":"0 * * * *","jobTemplate":{"spec":{"template":{"spec":copy.deepcopy(pod)}}}}}
    route={"apiVersion":"gateway.networking.k8s.io/v1","kind":"HTTPRoute","metadata":{"namespace":ns,"name":"mail-public"},
           "spec":{"parentRefs":[{"name":"customer-gateway"}],"rules":[]}}
    binding["spec"]["components"]=[{"owner":"stalwart","object":x} for x in [stateful,cron,route]]
    binding["spec"]["retainedReferences"]=[{"owner":"stalwart","kind":"PersistentVolumeClaim","namespace":ns,"name":"mail-data","expectedUID":"data-one"},
                                           {"owner":"stalwart","kind":"Secret","namespace":ns,"name":"mail-auth","expectedUID":"secret-one"}]
    # Unrecorded live mail workload is not adopted unless its exact UID/spec
    # commitment appears in the approved immutable customer package.
    live=copy.deepcopy(stateful);live["metadata"].update(uid="mail-one",resourceVersion="1")
    path=control.resource_path("StatefulSet",ns,"stalwart-mail");api.objects[path]=live
    binding["spec"]["components"][0]["reviewedHandoff"]={"expectedUID":"mail-one","expectedSpecSha256":render.digest(live["spec"])}
    package=render.render(binding)
    result=control.Controller(api,identity).run(package,"reconcile",render.digest(package))
    assert result["uids"]["StatefulSet/stalwart-mail"]=="mail-one"
    result=control.Controller(api,identity).run(package,"revoke",render.digest(package))
    assert result["phase"]=="Revoked"
    assert api.objects[path]["spec"]["replicas"]==0
    cronpath=control.resource_path("CronJob",ns,"stalwart-sync")
    assert api.objects[cronpath]["spec"]["suspend"] is True
    assert control.resource_path("HTTPRoute",ns,"mail-public") not in api.objects
    assert result["retainedReferences"]==binding["spec"]["retainedReferences"]
    assert all("secrets" not in path and "persistentvolumeclaims" not in path for _,path in api.writes)


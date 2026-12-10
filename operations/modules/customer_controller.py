#!/usr/bin/env python3
"""Customer-scoped controller, using customer kubeconfig; never a RE8CH writer."""
import argparse
import copy
import datetime as dt
import json
import uuid
import re
import hashlib
from pathlib import Path

class Refused(RuntimeError):
    pass

KINDS = {"Deployment": ("apps/v1", "deployments"), "Service": ("v1", "services"), "StatefulSet": ("apps/v1", "statefulsets"), "CronJob":("batch/v1","cronjobs"), "HTTPRoute":("gateway.networking.k8s.io/v1","httproutes"), "TCPRoute":("gateway.networking.k8s.io/v1alpha2","tcproutes"), "Ingress":("networking.k8s.io/v1","ingresses")}
OWNER = "products.8iops.com/installation"
TARGET = "products.8iops.com/target-uid"

class Kubernetes:
    def __init__(self, kubeconfig, context):
        from kubernetes import client, config
        config.load_kube_config(config_file=str(kubeconfig), context=context,
                                persist_config=False)
        self.client = client.ApiClient()

    def request(self, method, path, body=None, query=None):
        from kubernetes.client.exceptions import ApiException
        try:
            result = self.client.call_api(path, method, body=body,
                query_params=list((query or {}).items()),
                header_params={"Content-Type": "application/apply-patch+yaml" if method == "PATCH" else "application/json"},
                response_type="object", auth_settings=["BearerToken"],
                _return_http_data_only=True, _request_timeout=(5, 15))
            return result
        except ApiException as error:
            if error.status == 404 and method == "GET":
                return None
            # No broad server error body or credentials in receipts.
            raise Refused("Kubernetes request refused or outcome unknown: " + str(error.status)) from None
        except Exception:
            raise Refused("Kubernetes transport outcome unknown") from None

def resource_path(kind, namespace, name=None):
    if kind not in KINDS:
        raise Refused("only product workload and Service inventory are writable")
    api, plural = KINDS[kind]
    prefix = "/api/v1" if api == "v1" else "/apis/" + api
    return prefix + "/namespaces/" + namespace + "/" + plural + ("/" + name if name else "")

def same_declared(live, wanted):
    if isinstance(wanted, dict):
        return isinstance(live, dict) and all(k in live and same_declared(live[k], v) for k,v in wanted.items())
    if isinstance(wanted, list):
        return isinstance(live, list) and len(live) == len(wanted) and all(same_declared(a,b) for a,b in zip(live,wanted))
    return live == wanted

class Controller:
    def __init__(self, api, identity):
        required = {"namespace","namespaceUID","clusterUID","recordName","recordUID","leaseName","leaseUID","installationId"}
        if set(identity) != required or any(not isinstance(v,str) or not v for v in identity.values()):
            raise Refused("exact customer identity fields required")
        for key in ("namespace","recordName","leaseName","installationId"):
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,49}",identity[key]):
                raise Refused("invalid scoped customer identity")
        self.api, self.id = api, identity
        self.holder = "8i-controller:" + str(uuid.uuid4())
        self.state = None

    def fixed(self, resource):
        ns = self.id["namespace"]
        if resource == "record":
            return "/api/v1/namespaces/" + ns + "/configmaps/" + self.id["recordName"]
        return "/apis/coordination.k8s.io/v1/namespaces/" + ns + "/leases/" + self.id["leaseName"]

    def target(self):
        for name, expected in [("kube-system",self.id["clusterUID"]), (self.id["namespace"],self.id["namespaceUID"])]:
            value = self.api.request("GET", "/api/v1/namespaces/" + name)
            if not value or value["metadata"]["uid"] != expected:
                raise Refused("customer target UID changed")

    def save(self, state):
        self.fence()
        current = self.api.request("GET", self.fixed("record"))
        if not current or current["metadata"]["uid"] != self.id["recordUID"]:
            raise Refused("installation record UID changed")
        if self.state is not None and current["metadata"]["resourceVersion"] != self.state["metadata"]["resourceVersion"]:
            raise Refused("installation record concurrently changed")
        body = copy.deepcopy(current)
        body.setdefault("data", {})["installation.json"] = json.dumps(state,sort_keys=True,separators=(",",":"))
        self.state = self.api.request("PUT", self.fixed("record"), body)

    def acquire(self):
        self.target()
        self.state = self.api.request("GET", self.fixed("record"))
        if not self.state or self.state["metadata"]["uid"] != self.id["recordUID"]:
            raise Refused("precreated installation record missing or replaced")
        lease = self.api.request("GET", self.fixed("lease"))
        if not lease or lease["metadata"]["uid"] != self.id["leaseUID"]:
            raise Refused("precreated customer lease missing or replaced")
        if lease.get("metadata",{}).get("annotations",{}).get(TARGET) != self.id["clusterUID"]:
            raise Refused("lease is not bound to this customer")
        if lease.get("spec",{}).get("holderIdentity"):
            raise Refused("lease held; no timeout stealing or automatic recovery")
        lease["spec"] = {"holderIdentity":self.holder,"leaseDurationSeconds":60,
                         "renewTime":dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00","Z")}
        self.lease = self.api.request("PUT", self.fixed("lease"), lease)
        self.acquired = dt.datetime.now(dt.timezone.utc)

    def fence(self):
        self.target()
        if (dt.datetime.now(dt.timezone.utc)-self.acquired).total_seconds() > 40:
            raise Refused("local lease budget exhausted; no terminal write")
        lease = self.api.request("GET", self.fixed("lease"))
        if not lease or lease["metadata"]["uid"] != self.id["leaseUID"] or lease.get("spec",{}).get("holderIdentity") != self.holder:
            raise Refused("lease lost; no effect or terminal write")

    def observe(self):
        self.target()
        current=self.api.request("GET",self.fixed("record"))
        if not current or current["metadata"]["uid"]!=self.id["recordUID"]:
            raise Refused("installation record UID changed")
        raw=current.get("data",{}).get("installation.json")
        record=json.loads(raw) if raw else {}
        if record and any(record.get(k)!=self.id[k] for k in ("installationId","clusterUID","namespaceUID")):
            raise Refused("foreign installation record")
        observations=[]
        for key,uid in record.get("uids",{}).items():
            kind,name=key.split("/",1)
            if key not in record.get("componentOwners",{}):raise Refused("record inventory out of scope")
            live=self.api.request("GET",resource_path(kind,self.id["namespace"],name))
            status="Absent" if live is None else "UIDChanged" if live["metadata"]["uid"]!=uid else "Present"
            observations.append({"resource":key,"status":status,"generation":live.get("metadata",{}).get("generation") if live else None,"workloadStatus":live.get("status") if live and kind=="Deployment" else None})
        return {"recordPhase":record.get("phase","New"),"observations":observations,"businessVerified":False,"mutated":False}

    def run(self, package, action, expected_digest):
        from render_installation import digest, render, PRODUCT, installation_gate
        if digest(package) != expected_digest:
            raise Refused("reviewed package commitment differs")
        lock=json.loads((PRODUCT / "runtime.lock.json").read_text())
        if not lock.get("runtimeArtifact") or installation_gate(lock, package.get("binding",{}).get("spec",{}))[0] or package.get("installation",{}).get("runtimeArtifact") != lock["runtimeArtifact"]:
            raise Refused("own runtime artifact is not locked and qualified")
        if render(package.get("binding",{})) != package:
            raise Refused("package does not match canonical product renderer")
        objects = copy.deepcopy(package["objects"])
        installation = package["installation"]
        if not installation.get("activationPermitted"):
            raise Refused("runtime artifact is not qualified")
        if installation["objectsDigest"] != digest(objects):
            raise Refused("render inventory commitment differs")
        if installation["installationId"] != self.id["installationId"]:
            raise Refused("installation binding differs")
        if installation["target"]["clusterIdentityDigest"] != "sha256:" + __import__("hashlib").sha256(self.id["clusterUID"].encode()).hexdigest():
            raise Refused("cluster identity commitment differs")
        if action not in ("reconcile","revoke"):
            raise Refused("unknown action")
        names = set()
        for obj in objects:
            meta = obj["metadata"]
            if obj["kind"] not in KINDS or meta["namespace"] != self.id["namespace"] or obj["kind"]+"/"+meta["name"] not in installation.get("componentOwners",{}):
                raise Refused("render escapes exact product scope")
            key = obj["kind"] + "/" + meta["name"]
            if key in names: raise Refused("duplicate inventory")
            names.add(key)
        if not {"Deployment/i8-"+self.id["installationId"], "Service/i8-"+self.id["installationId"]} <= names:
            raise Refused("incomplete product closure")
        self.acquire()
        raw = self.state.get("data",{}).get("installation.json")
        record = json.loads(raw) if raw else {"installationId":self.id["installationId"],"clusterUID":self.id["clusterUID"],"namespaceUID":self.id["namespaceUID"],"uids":{},"phase":"New"}
        if any(record.get(k) != self.id[k] for k in ("installationId","clusterUID","namespaceUID")):
            raise Refused("foreign installation record")
        if record["phase"] in ("OutcomeUnknown","Pending"):
            raise Refused("previous uncertain operation; observe only, no automatic replay")
        if record.get("uids") and set(record["uids"]) != names:
            raise Refused("inventory change requires separate reviewed migration")
        record["componentOwners"]=installation["componentOwners"]
        record["retainedReferences"]=installation.get("retainedReferences",[])
        for obj in objects:
            meta=obj["metadata"];key=obj["kind"]+"/"+meta["name"];path=resource_path(obj["kind"],meta["namespace"],meta["name"])
            self.fence();live=self.api.request("GET",path);expected=record["uids"].get(key)
            if expected:
                if action=="revoke" and record["phase"]=="Revoked" and live is None:
                    continue
                if not live or live["metadata"]["uid"] != expected:
                    raise Refused("recorded resource UID missing or changed")
            elif live:
                handoff=installation.get("reviewedHandoffs",{}).get(key)
                if not handoff or live["metadata"]["uid"]!=handoff["expectedUID"] or digest(live["spec"])!=handoff["expectedSpecSha256"]:
                    raise Refused("unrecorded existing object; no reviewed exact handoff")
                expected=live["metadata"]["uid"]
                record["uids"][key]=expected
            obj["metadata"].setdefault("labels",{})[OWNER]=self.id["installationId"]
            record["phase"]="OutcomeUnknown";record["pending"]={"action":action,"resource":key}
            self.save(record)
            self.fence()
            if action=="revoke" and obj["kind"] in {"StatefulSet","CronJob"}:
                if live:
                    stopped=copy.deepcopy(obj)
                    stopped["metadata"].update(uid=expected,resourceVersion=live["metadata"]["resourceVersion"])
                    if obj["kind"]=="CronJob": stopped["spec"]["suspend"]=True
                    else: stopped["spec"]["replicas"]=0
                    self.api.request("PATCH",path,stopped,{"fieldManager":"8i-product-controller","force":"false","dryRun":"All"})
                    self.fence()
                    self.api.request("PATCH",path,stopped,{"fieldManager":"8i-product-controller","force":"false"})
                    seen=self.api.request("GET",path)
                    if not seen or seen["metadata"]["uid"]!=expected or (seen["spec"].get("suspend") is not True if obj["kind"]=="CronJob" else seen["spec"].get("replicas")!=0):
                        raise Refused("retained StatefulSet stop not confirmed")
            elif action=="revoke":
                if live:
                    self.api.request("DELETE",path,{"apiVersion":"v1","kind":"DeleteOptions","preconditions":{"uid":expected,"resourceVersion":live["metadata"]["resourceVersion"]}})
                if self.api.request("GET",path) is not None:
                    raise Refused("deletion still pending; retained unknown")
            else:
                if live:
                    obj["metadata"]["uid"]=expected
                    obj["metadata"]["resourceVersion"]=live["metadata"]["resourceVersion"]
                    self.api.request("PATCH",path,obj,{"fieldManager":"8i-product-controller","force":"false","dryRun":"All"})
                    self.fence()
                    written=self.api.request("PATCH",path,obj,{"fieldManager":"8i-product-controller","force":"false"})
                else:
                    self.api.request("POST",resource_path(obj["kind"],meta["namespace"]),obj,{"dryRun":"All"})
                    self.fence()
                    written=self.api.request("POST",resource_path(obj["kind"],meta["namespace"]),obj)
                seen=self.api.request("GET",path)
                if not seen or seen["metadata"]["uid"] != written["metadata"]["uid"] or not same_declared(seen["spec"],obj["spec"]):
                    raise Refused("effect readback differs; retained unknown")
                record["uids"][key]=seen["metadata"]["uid"]
            record["phase"]="Applying";record.pop("pending",None);self.save(record)
        record["phase"]="Revoked" if action=="revoke" else "Applied"
        record["objectsDigest"]=installation["objectsDigest"];self.save(record)
        self.fence()
        lease=self.api.request("GET",self.fixed("lease"));lease["spec"]["holderIdentity"]=""
        self.api.request("PUT",self.fixed("lease"),lease)
        return record

def main():
    p=argparse.ArgumentParser()
    p.add_argument("action",choices=["observe","reconcile","revoke"])
    p.add_argument("--package",type=Path)
    p.add_argument("--identity",required=True,type=Path)
    p.add_argument("--kubeconfig",required=True,type=Path)
    p.add_argument("--context",required=True)
    p.add_argument("--approve",action="store_true")
    p.add_argument("--expect-digest")
    a=p.parse_args()
    identity=json.loads(a.identity.read_text())
    controller=Controller(Kubernetes(a.kubeconfig,a.context),identity)
    if a.action=="observe":
        result=controller.observe()
    else:
        if not a.approve or not a.package or not a.expect_digest:raise SystemExit("explicit --approve, --package and --expect-digest required")
        result=controller.run(json.loads(a.package.read_text()),a.action,a.expect_digest)
    print(json.dumps(result,sort_keys=True))
if __name__=="__main__":
    main()


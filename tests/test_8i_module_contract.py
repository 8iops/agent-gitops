import copy
import importlib.util
import json
from pathlib import Path

import jsonschema
import pytest

ROOT = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("module_contract", ROOT / "operations/modules/validate_8i.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def binding():
    return json.loads((ROOT / "modules/8i/examples/host-a.json").read_text())


def test_two_distinct_host_bindings_validate_without_changing_product_source():
    a = module.validate(binding())
    b = module.validate(json.loads((ROOT / "modules/8i/examples/host-b.json").read_text()))
    assert a["acceptedStateKey"] != b["acceptedStateKey"]
    assert not a["activationPermitted"] and not b["activationPermitted"]


@pytest.mark.parametrize("mutation", ["digest", "revision", "missing", "feature", "raw-secret", "activate", "delete-data"])
def test_invalid_or_unsafe_host_binding_is_rejected(mutation):
    value = binding()
    s = value["spec"]
    if mutation == "digest":
        s["module"]["contractDigest"] = "sha256:" + "f" * 64
    elif mutation == "revision":
        s["module"]["sourceRevision"] = "main"
    elif mutation == "missing":
        s["capabilities"].pop("identity.oidc")
    elif mutation == "feature":
        s["features"] = ["sandbox"]
    elif mutation == "raw-secret":
        s["capabilities"]["secrets.references"] = {"password": "not-a-binding"}
    elif mutation == "activate":
        s["execution"]["activation"] = "enabled"
    else:
        s["uninstall"]["retainPersistentData"] = False
    with pytest.raises((ValueError, jsonschema.ValidationError)):
        module.validate(value)


@pytest.mark.parametrize("kind,name,namespace,generated", [
    ("ClusterRole", "module", "reference-a-8i", False),
    ("Secret", "module", "reference-a-8i", False),
    ("Deployment", "tenant-api", "reference-a-8i", False),
    ("Deployment", "module", "outside", False),
    ("Deployment", "module", "reference-a-8i", True),
])
def test_host_objects_and_controller_children_are_excluded(kind, name, namespace, generated):
    value = binding()
    value["spec"]["writeSet"] = [{"kind": kind, "name": name, "namespace": namespace,
                                  "owner": "product", "controllerGenerated": generated}]
    with pytest.raises(ValueError):
        module.validate(value)


def test_contract_validation_cannot_be_claimed_as_a_deployable_release():
    with pytest.raises(ValueError, match="contract-only"):
        module.validate(binding(), require_deployable=True)


def test_optional_features_require_their_own_host_capabilities():
    value = binding()
    value["spec"]["features"] = ["model-gateway"]
    value["spec"]["capabilities"]["database.postgresql"] = "binding://reference-a/postgres"
    assert module.validate(value)["valid"]

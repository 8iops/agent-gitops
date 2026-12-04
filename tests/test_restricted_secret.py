import base64
import copy
import json
import subprocess

import pytest
import yaml

from restricted_configmap import bind_source, RestrictedConfigError
from restricted_secret import decrypt_secret, validate_envelope
from test_ssa_release_executor import canonical, compile_bundle, contract, digest


def envelope():
    return bind_source({
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {"name": "auth", "namespace": "demo"},
        "type": "Opaque",
        "stringData": {
            "app-secret": "ENC[AES256_GCM,data:fixture,type:str]",
            "token-encryption-key": "ENC[AES256_GCM,data:fixture,type:str]",
        },
        "sops": {
            "age": [{"recipient": "age-public-fixture", "enc": "encrypted-key"}],
            "mac": "ENC[AES256_GCM,data:mac,type:str]",
        },
    })


def plaintext():
    value = envelope()
    value.pop("_re8chSopsSource")
    value.pop("sops")
    value["stringData"] = {"app-secret": "secret-value", "token-encryption-key": "key-value"}
    return value


def test_bundle_accepts_only_authenticated_fully_encrypted_secret():
    value = contract()
    identity = "core/Secret/demo/auth"
    value["spec"]["authorization"].update(resources=["core/Secret"], objectNames=["auth"])
    value["spec"]["inventory"]["digest"] = digest(canonical([identity]))
    archive, manifest = compile_bundle(value, yaml.safe_dump(envelope()).encode())
    assert archive and manifest["inventoryDigest"] == value["spec"]["inventory"]["digest"]

    for mutation in ("plaintext", "missing-sops", "mixed-fields"):
        item = envelope()
        if mutation == "plaintext":
            item["stringData"]["app-secret"] = "exposed"
        elif mutation == "missing-sops":
            item.pop("sops")
        else:
            item["data"] = {"other": "ENC[AES256_GCM,data:fixture,type:str]"}
        with pytest.raises((ValueError, RestrictedConfigError)):
            compile_bundle(value, yaml.safe_dump(item).encode())


@pytest.mark.parametrize("mutation", ["identity", "keys", "empty"])
def test_decrypted_secret_identity_and_key_parity_cannot_change(mutation):
    plain = plaintext()
    if mutation == "identity":
        plain["metadata"]["name"] = "other"
    elif mutation == "keys":
        plain["stringData"]["extra"] = "value"
    else:
        plain["stringData"]["app-secret"] = ""
    with pytest.raises(RestrictedConfigError):
        decrypt_secret(
            envelope(),
            lambda *args, **kwargs: subprocess.CompletedProcess([], 0, json.dumps(plain), ""),
        )


def test_decrypted_string_data_is_normalized_for_server_side_apply():
    result = decrypt_secret(
        envelope(),
        lambda *args, **kwargs: subprocess.CompletedProcess([], 0, json.dumps(plaintext()), ""),
    )

    assert "stringData" not in result
    assert result["data"] == {
        "app-secret": base64.b64encode(b"secret-value").decode(),
        "token-encryption-key": base64.b64encode(b"key-value").decode(),
    }


def test_doubao_release_is_exact_and_contains_no_plaintext():
    root = __import__("pathlib").Path(__file__).resolve().parents[1]
    item = yaml.safe_load((root / "releases/agent-runtime-exact-doubao-auth/tenant-doubao-auth.sops.yaml").read_text())
    assert validate_envelope(item) == ("stringData", {"app-secret", "token-encryption-key"})
    assert "secret-value" not in json.dumps(item)
    release = yaml.safe_load((root / "contracts/agent-runtime-exact-doubao-auth.yaml").read_text())
    assert release["spec"]["authorization"] == {
        "fieldManager": "re8ch-release/agent-runtime-exact-doubao-auth",
        "resources": ["core/Secret"],
        "objectNames": ["tenant-doubao-auth"],
        "allowClusterScoped": False,
        "requireExisting": True,
        "forceConflictObjects": ["core/Secret/tenant-infrastructure/tenant-doubao-auth"],
    }
    assert release["spec"]["lifecycle"]["prune"] is False

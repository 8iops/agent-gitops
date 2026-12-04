"""Decrypt authenticated Secret envelopes in memory after artifact verification."""
import base64
import json

from restricted_configmap import bind_source, SOURCE_FIELD, RestrictedConfigError


def validate_envelope(item):
    if item.get("apiVersion") != "v1" or item.get("kind") != "Secret":
        raise RestrictedConfigError("only Secret envelopes are supported")
    sops = item.get("sops", {})
    if not sops.get("age") or not str(sops.get("mac", "")).startswith("ENC[AES256_GCM,"):
        raise RestrictedConfigError("authenticated age envelope is required")
    populated = [field for field in ("data", "stringData") if item.get(field)]
    if len(populated) != 1:
        raise RestrictedConfigError("exactly one encrypted Secret payload field is required")
    field = populated[0]
    values = item[field]
    if not isinstance(values, dict) or not values or not all(
        isinstance(value, str) and value.startswith("ENC[AES256_GCM,") for value in values.values()
    ):
        raise RestrictedConfigError("every Secret value must be SOPS encrypted")
    return field, set(values)


def decrypt_secret(item, command):
    field, keys = validate_envelope(item)
    if SOURCE_FIELD not in item:
        raise RestrictedConfigError("ordered SOPS source is required")
    item = bind_source(item)
    source = item.pop(SOURCE_FIELD)
    result = command(
        ["sops", "--decrypt", "--input-type", "json", "--output-type", "json", "/dev/stdin"],
        source,
        timeout=60,
        redact=True,
    )
    try:
        if len(result.stdout) > 1024 * 1024:
            raise ValueError()
        plain = json.loads(result.stdout)
        original = {key: value for key, value in item.items() if key not in {field, "sops"}}
        observed = {key: value for key, value in plain.items() if key != field}
        if original != observed or set(plain[field]) != keys:
            raise ValueError()
        if not all(isinstance(value, str) and value for value in plain[field].values()):
            raise ValueError()
        if field == "stringData":
            plain["data"] = {
                key: base64.b64encode(value.encode()).decode()
                for key, value in plain.pop("stringData").items()
            }
        return plain
    except (ValueError, KeyError, TypeError, AttributeError):
        raise RestrictedConfigError("decrypted Secret identity or key parity mismatch") from None

from pathlib import Path

import pytest
import yaml
from jsonschema import Draft202012Validator, FormatChecker

SPEC = yaml.safe_load(Path(__file__).with_name("meta.openapi.yaml").read_text())
PROFILE = SPEC["x-meta-profile"]["operations"]
REQUEST = SPEC["paths"]["/v1/meta/operations"]["post"]["requestBody"]["content"]["application/json"]["schema"]


def accepts(schema, value):
    return Draft202012Validator(
        {**schema, "components": SPEC["components"]}, format_checker=FormatChecker()
    ).is_valid(value)


def test_only_authenticated_entry():
    assert SPEC["security"] == [{"bearerAuth": []}]
    assert list(SPEC["paths"]) == ["/v1/meta/operations"]
    assert set(SPEC["paths"]["/v1/meta/operations"]) == {"post"}
    assert "security" not in SPEC["paths"]["/v1/meta/operations"]["post"]
    assert set(PROFILE["definition.update"]["targets"]) == {"agent", "instance"}
    for operation in PROFILE.values():
        Draft202012Validator.check_schema(SPEC["components"]["schemas"][operation["arguments"].split("/")[-1]])


def test_self_and_explicit_target():
    operation = dict(serverRef="product", revisionRef="rev_" + "a"*64, toolName="definition.update")
    for target in ["self", {"kind": "agent", "ref": "peer"}, {"kind": "instance", "ref": "service"}]:
        assert accepts(REQUEST, dict(phase="describe", target=target))
        plan = dict(phase="plan", target=target, expectedRevision="v1", operation=operation,
                    arguments={"displayName": "Reader"})
        assert accepts(REQUEST, plan)
        assert not accepts(REQUEST, dict(plan, operation=dict(operation, revisionRef="latest")))
        for field in ("subject", "organization", "actor", "admin", "endpoint", "approved"):
            assert not accepts(REQUEST, {**plan, field: "override"})


def test_apply_cannot_change_planned_input():
    apply = dict(phase="apply", planHash="a"*64, idempotencyKey="operation-01")
    assert accepts(REQUEST, apply)
    for key in ("target", "operation", "arguments", "approved"):
        assert not accepts(REQUEST, {**apply, key: "override"})
    for key in ("planHash", "idempotencyKey"):
        assert not accepts(REQUEST, {k: v for k, v in apply.items() if k != key})


@pytest.mark.parametrize("name,valid,invalid", [
    ("definition.update", {"displayName": "Reader"}, {"role": "admin"}),
    ("agent.register", {"accountRef": "a", "runtimeRef": "r", "definition": {"bindingRefs": []}},
     {"accountRef": "a", "runtimeRef": "r", "definition": {"grants": ["all"]}}),
    ("account.create", {"displayName": "Reader", "identityProviderRef": "issuer"}, {"password": "x"}),
    ("binding.attach", {"provider": "mail", "mailboxRef": "m", "connectionRef": "c"},
     {"provider": "mail", "mailboxRef": "m", "token": "x"}),
    ("binding.attach", {"provider": "github", "appRef": "a", "installationRef": "i", "repositoryRef": "r"},
     {"provider": "github", "appRef": "a", "repositoryRef": "r"}),
    ("agent.verify", {"checks": ["mailRead", "githubRead"]}, {"checks": ["mailSend"]}),
    ("access.revoke", {}, {"actor": "other"}),
    ("binding.detach", {}, {"force": True}),
    ("access.grant", {"grantee": {"kind": "agent", "ref": "reader"},
                      "resource": {"kind": "binding", "ref": "inbox"},
                      "operation": {"serverRef": "mail", "revisionRef": "rev_"+"a"*64, "toolName": "mail_read"},
                      "expiresAt": "2030-01-01T00:00:00Z"}, {"scope": "*"}),
])
def test_profile_arguments(name, valid, invalid):
    schema = {"$ref": PROFILE[name]["arguments"]}
    assert accepts(schema, valid)
    assert not accepts(schema, invalid)

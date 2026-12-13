from dataclasses import replace
import hashlib
import json
from unittest.mock import Mock

import pytest

from product.github_apps.consumer_policy import Binding, Principal, Read
from product.github_apps.consumer_read import Services, expected_digest, read_file

B = Binding(1, 2, "https://id.example.org", "client", "tenant", 3, "a"*40, "policy.json")
TARGET = Read(4, "b"*40, "src/file")
ENTRY = dict(vars(TARGET), sha256=hashlib.sha256(b"ok").hexdigest())


def policy(entries):
    return json.dumps(dict(version=1, default="deny", read=entries)).encode()


@pytest.fixture
def services():
    service = Mock(spec=Services)
    service.authenticate.return_value = Principal(B.issuer, B.audience, B.tenant, "user", 4102444800)
    service.github_read.return_value = True
    service.fetch.side_effect = [policy([ENTRY]), b"ok"]
    return service


def test_authorized_content(services):
    assert read_file(B, TARGET, services) == b"ok"
    assert services.fetch.call_args_list[0].args == (B, Read(3, "a"*40, "policy.json"))


@pytest.mark.parametrize("change", [{"path": "other"}, {"revision": "c"*40}, {"repository_id": 5}])
def test_outside_policy(services, change):
    with pytest.raises(PermissionError):
        read_file(B, replace(TARGET, **change), services)
    assert services.fetch.call_count == 1


@pytest.mark.parametrize("grants", [[False], [True, False]])
def test_both_repositories_must_be_selected(services, grants):
    services.github_read.side_effect = grants
    with pytest.raises(PermissionError):
        read_file(B, TARGET, services)
    services.fetch.assert_not_called()


def test_tampered(services):
    services.fetch.side_effect = [policy([ENTRY]), b"changed"]
    with pytest.raises(PermissionError):
        read_file(B, TARGET, services)


def test_ambiguous_policy():
    assert expected_digest(policy([ENTRY, ENTRY]), TARGET) is None
    with pytest.raises(ValueError):
        expected_digest(b'{"version":1,"version":2}', TARGET)

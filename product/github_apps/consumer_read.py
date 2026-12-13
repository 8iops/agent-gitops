"""Read a pinned file only after identity, installation and content checks."""
import hashlib
import json
import re
import time
from typing import Protocol

from .consumer_policy import Binding, Principal, Read, allows_read, exact_path


class Services(Protocol):
    def authenticate(self, binding: Binding) -> Principal | None:
        """Return a verified IdP principal with current tenant membership."""
        ...

    def github_read(self, binding: Binding, resource: Read) -> bool:
        """Check the live installation, owner, selection and contents grant."""
        ...

    def fetch(self, binding: Binding, resource: Read) -> bytes:
        """Fetch an exact regular file via the bound installation, without redirects."""
        ...


def unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate policy field")
    return result


def expected_digest(raw: bytes, target: Read) -> str | None:
    if len(raw) > 65536:
        return None
    policy = json.loads(raw, object_pairs_hook=unique_fields)
    if (not isinstance(policy, dict) or set(policy) != {"version", "default", "read"}
            or type(policy["version"]) is not int or policy["version"] != 1
            or policy["default"] != "deny" or not isinstance(policy["read"], list)):
        return None
    allowed = {}
    for entry in policy["read"]:
        if not isinstance(entry, dict) or set(entry) != {"repository_id", "revision", "path", "sha256"}:
            return None
        item = Read(entry["repository_id"], entry["revision"], entry["path"])
        if (type(item.repository_id) is not int or item.repository_id <= 0
                or not isinstance(item.path, str) or not exact_path(item.path)
                or not isinstance(item.revision, str) or not re.fullmatch("[a-f0-9]{40}", item.revision)
                or not isinstance(entry["sha256"], str) or not re.fullmatch("[a-f0-9]{64}", entry["sha256"])
                or item in allowed):
            return None
        allowed[item] = entry["sha256"]
    return allowed.get(target)


class _Request:
    def __init__(self, services: Services):
        self.authenticate = services.authenticate
        self.github_read = services.github_read
        self.fetch = services.fetch
        self.digest = None
        self.expiry = 0

    def policy_read(self, binding: Binding, principal: Principal, resource: Read) -> bool:
        policy = Read(binding.policy_repository_id, binding.policy_revision, binding.policy_path)
        if self.github_read(binding, policy) is not True:
            return False
        self.digest = expected_digest(self.fetch(binding, policy), resource)
        self.expiry = principal.expires_at
        return self.digest is not None


def read_file(binding: Binding, target: Read, services: Services) -> bytes:
    request = _Request(services)
    if not allows_read(binding, target, request) or time.time() >= request.expiry:
        raise PermissionError("consumer read denied")
    content = services.fetch(binding, target)
    if time.time() >= request.expiry or hashlib.sha256(content).hexdigest() != request.digest:
        raise PermissionError("expired principal or content mismatch")
    return content

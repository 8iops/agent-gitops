"""Read-only policy boundary. All three adapters are trusted server dependencies."""
from dataclasses import dataclass
import re
import time
from typing import Protocol


@dataclass(frozen=True)
class Binding:
    organization_id: int
    installation_id: int
    issuer: str
    audience: str
    tenant: str
    policy_repository_id: int
    policy_revision: str
    policy_path: str


@dataclass(frozen=True)
class Principal:
    issuer: str
    audience: str
    tenant: str
    subject: str
    expires_at: int


@dataclass(frozen=True)
class Read:
    repository_id: int
    revision: str
    path: str


class Authorities(Protocol):
    def authenticate(self, binding: Binding) -> Principal | None:
        """Verify request identity and current membership in this tenant."""
        ...

    def github_read(self, binding: Binding, resource: Read) -> bool:
        """Verify live 8i-Agent installation, owner, repository selection and contents read."""
        ...

    def policy_read(self, binding: Binding, principal: Principal, resource: Read) -> bool:
        """Require explicit approval in the consumer's reviewed policy at its pinned revision."""
        ...


def exact_path(path: str) -> bool:
    return all(part not in (".", "..") and re.fullmatch(r"[a-zA-Z0-9._-]+", part)
               for part in path.split("/"))


def allows_read(binding: Binding | None, resource: Read, authorities: Authorities) -> bool:
    if binding is None:
        return False
    ids = (binding.organization_id, binding.installation_id,
           binding.policy_repository_id, resource.repository_id)
    if not all(type(i) is int and i > 0 for i in ids):
        return False
    if not all(re.fullmatch(r"[0-9a-f]{40}", rev)
               for rev in (binding.policy_revision, resource.revision)):
        return False
    if not exact_path(binding.policy_path) or not exact_path(resource.path):
        return False
    if not all(s.strip() for s in (binding.issuer, binding.audience, binding.tenant)):
        return False
    user = authorities.authenticate(binding)
    return (user is not None and bool(user.subject.strip())
            and user.issuer == binding.issuer and user.audience == binding.audience
            and user.tenant == binding.tenant and user.expires_at > time.time()
            and authorities.github_read(binding, resource) is True
            and authorities.policy_read(binding, user, resource) is True)

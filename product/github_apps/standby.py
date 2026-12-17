"""Verify enrollment without minting any installation token."""
import os

from .inspect_consumer import public_slug
from .hosted import assertion
from .installer import CATALOG, github_api, require


def verify(slug, api):
    spec = CATALOG["apps"][slug]
    app = api("GET", "/app", None)
    require(app["owner"]["login"] == CATALOG["app_owner"])
    require((app["id"], app["slug"]) == (spec["id"], slug))
    require(app["permissions"] == spec["permissions"] and app["events"] == spec["events"])
    require(api("GET", "/app/installations?per_page=1", None) == [])
    print(slug, spec["id"], "signature verified, zero installations")


if __name__ == "__main__":
    name = public_slug(os.environ["APP_IDENTITY"])
    pem = os.environ.pop("APP_SIGNING_PEM")
    verify(name, github_api(assertion(pem, CATALOG["apps"][name]["id"])))

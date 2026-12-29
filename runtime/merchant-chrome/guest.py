"""Render the NoCloud seed for a private, single-identity Linux disk."""
import argparse
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
POLICY = "/etc/opt/chrome/policies/managed/merchant.json"


def files(identity):
    # Provisioning supplies a single primary identity. Do not accept caller regexes.
    if not re.fullmatch(r"[a-z0-9]+(?:[._-][a-z0-9]+)*@[a-z0-9]+(?:[.-][a-z0-9]+)*\.[a-z]{2,63}", identity):
        raise ValueError("expected one lowercase primary account")
    policy = json.loads((HERE.parent / "merchant-browser/policy.json").read_text())
    policy.update(
        RestrictSigninToPattern="^" + re.escape(identity) + "$",
        BrowserAddPersonEnabled=False,
        BrowserGuestModeEnabled=False,
        RemoteDebuggingAllowed=False,
        DownloadDirectory="${user_home}/Downloads",
    )
    return [
        {"path": POLICY, "owner": "root:root", "permissions": "0644",
         "content": json.dumps(policy, sort_keys=True) + "\n"},
        {"path": "/usr/local/bin/merchant-chrome", "owner": "root:root", "permissions": "0755",
         "content": (HERE / "launcher").read_text()},
        {"path": "/usr/local/share/applications/merchant-chrome.desktop",
         "owner": "root:root", "permissions": "0644",
         "content": "[Desktop Entry]\nType=Application\nName=Merchant Chrome\n"
                    "Exec=/usr/local/bin/merchant-chrome\nIcon=google-chrome\nCategories=Network;\n"},
    ]


def relay_file():
    return {
        "path": "/etc/opt/chrome/policies/managed/merchant-relay.json",
        "owner": "root:root", "permissions": "0644",
        "content": (HERE / "merchant-relay.json").read_text(),
    }


def build(identity, *, merchant_relay=False):
    seed = files(identity)
    if merchant_relay:
        seed.append(relay_file())
    seed.append({"path": "/run/provision.sh", "owner": "root:root", "permissions": "0700",
                 "content": (HERE / "provision.sh").read_text()})
    return {"users": [], "ssh_pwauth": False, "disable_root": True, "write_files": seed,
            "runcmd": [["bash", "/run/provision.sh"]]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--merchant-relay", action="store_true")
    args = parser.parse_args()
    config = build(sys.stdin.read().strip(), merchant_relay=args.merchant_relay)
    print("#cloud-config")
    print(json.dumps(config))

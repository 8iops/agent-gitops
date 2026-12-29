"""Render the NoCloud seed for a private, single-identity Linux disk."""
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


def build(identity):
    seed = files(identity)
    seed.append({"path": "/run/provision.sh", "owner": "root:root", "permissions": "0700",
                 "content": (HERE / "provision.sh").read_text()})
    return {"users": [], "ssh_pwauth": False, "disable_root": True, "write_files": seed,
            "runcmd": [["bash", "/run/provision.sh"]]}


if __name__ == "__main__":
    config = build(sys.stdin.read().strip())
    print("#cloud-config")
    print(json.dumps(config))

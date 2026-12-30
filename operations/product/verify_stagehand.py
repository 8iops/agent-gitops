"""Check the dependency and desktop payload before publishing a merchant runtime."""
import json
from pathlib import Path
from urllib.parse import urlsplit

root = Path(__file__).resolve().parents[2] / "runtime/merchant-stagehand"
manifest = json.loads((root / "package.json").read_text())
lock = json.loads((root / "package-lock.json").read_text())
if manifest.get("scripts") or lock.get("lockfileVersion") != 3:
    raise ValueError("a script-free manifest and npm v3 lock are required")
packages = lock["packages"]
if packages[""]["dependencies"] != manifest["dependencies"]:
    raise ValueError("dependency lock drift")
for key, item in packages.items():
    if not key:
        continue
    url = urlsplit(item["resolved"])
    if (url.scheme != "https" or url.netloc != "registry.npmjs.org" or
            url.query or url.fragment or not item["integrity"].startswith("sha512-")):
        raise ValueError("only integrity-pinned public npm archives are permitted")

if (root / ".dockerignore").read_text().splitlines() != [
    "*", "!Dockerfile", "!package.json", "!package-lock.json",
    "!desktop.mjs", "!bridge.mjs", "!health.mjs", "!tabs.mjs"
]:
    raise ValueError("unexpected build context")
copies = [line for line in (root / "Dockerfile").read_text().splitlines()
          if line.upper().startswith(("COPY ", "ADD "))]
if copies != ["COPY package.json package-lock.json ./",
              "COPY --from=dependencies /app/node_modules ./node_modules",
              "COPY desktop.mjs bridge.mjs health.mjs tabs.mjs ./"]:
    raise ValueError("unexpected runtime image inputs")

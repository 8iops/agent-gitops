"""Assemble the offline payload from a verified image export and pinned official CLI."""
import hashlib
import json
from pathlib import Path
import shutil
import tarfile
import sys

ROOT = Path(__file__).resolve().parent


def assemble(export, archive, out):
    lock = json.loads((ROOT / "../../../runtime/agent-town/official-cli.json").read_text())
    if hashlib.file_digest(archive.open("rb"), "sha256").hexdigest() != lock["archiveSHA256"]:
        raise ValueError("unreviewed CLI")
    with tarfile.open(archive) as tar:
        for line in (ROOT / "SHA256SUMS").read_text().splitlines():
            expected, name = line.split("  ")
            dest = out / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            if name.startswith("codex-cli-"):
                member, = [src for src, entry in lock["files"].items()
                           if name == f'codex-cli-{lock["version"]}/{entry["destination"]}']
                if not tar.getmember(member).isfile():
                    raise ValueError("CLI regular file required")
                with tar.extractfile(member) as source, dest.open("xb") as dst:
                    shutil.copyfileobj(source, dst)
            else:
                src = export / ("app/" + dest.name if name.startswith("agent-town/") else "probe")
                shutil.copyfile(src, dest)
            with dest.open("rb") as binary:
                if hashlib.file_digest(binary, "sha256").hexdigest() != expected:
                    raise ValueError("unreviewed payload")
    debs = out / "debs"
    debs.mkdir()
    for path in (export / "debs").glob("*.deb"):
        shutil.copyfile(path, debs / path.name)
    shutil.copyfile(export / "debs/SHA256SUMS", debs / "SHA256SUMS")


if __name__ == "__main__":
    assemble(*map(Path, sys.argv[1:]))

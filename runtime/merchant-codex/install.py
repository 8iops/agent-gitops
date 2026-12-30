"""Install the same locked, verified Linux x64 executables as Centurion."""
import hashlib
import json
from pathlib import Path
import shutil
import tarfile
import tempfile
from urllib.request import urlopen


def install(archive, lock, root):
    archive.seek(0)
    if hashlib.file_digest(archive, "sha256").hexdigest() != lock["archiveSHA256"]:
        raise ValueError("unreviewed archive")
    archive.seek(0)
    with tarfile.open(fileobj=archive) as package:
        for member, entry in lock["files"].items():
            info = package.getmember(member)
            target = root / entry["destination"]
            if not info.isfile() or info.size != entry["size"] or root not in target.resolve().parents:
                raise ValueError("invalid CLI payload")
            target.parent.mkdir(parents=True, exist_ok=True)
            with package.extractfile(member) as source, target.open("xb") as out:
                shutil.copyfileobj(source, out)
            with target.open("rb") as binary:
                if hashlib.file_digest(binary, "sha256").hexdigest() != entry["sha256"]:
                    raise ValueError("unreviewed executable")
            target.chmod(0o555)


if __name__ == "__main__":
    lock = json.loads(Path(__file__).with_name("official-cli.json").read_text())
    with tempfile.TemporaryFile() as archive, urlopen(lock["npmTarball"], timeout=120) as response:
        shutil.copyfileobj(response, archive)
        install(archive, lock, Path("/opt/codex-cli-" + lock["version"]))

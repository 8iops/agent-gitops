"""Package and install a verified, user-owned entry point for the fixed XFCE guest."""
import gzip
import hashlib
import os
from pathlib import Path
import pwd
import sys
import tempfile

PRIOR = "5f1da9319a0128013931120cb1e11a59d39fb553e276e4b5b9b9852f7044d04d"
SYSTEM = Path("/usr/local/bin/merchant-chrome")
MENU = Path("/usr/local/share/applications/merchant-chrome.desktop")
HOME = Path("/home/merchant")


def checked_file(path, uid):
    meta = path.lstat()
    if path.is_symlink() or not path.is_file() or meta.st_uid != uid or meta.st_mode & 0o022:
        raise ValueError("unexpected file")
    return path.read_bytes()


def install(home, uid, launcher, original):
    local = home / ".local"
    binary = local / "bin/merchant-chrome"
    desktop = home / "Desktop/merchant-chrome.desktop"
    menu = local / "share/applications/merchant-chrome.desktop"
    for directory in (home, home / "Desktop", local, binary.parent, local / "share", menu.parent):
        directory.mkdir(mode=0o700, exist_ok=True)
        meta = directory.lstat()
        if directory.is_symlink() or meta.st_uid != uid or meta.st_mode & 0o022:
            raise ValueError("unexpected desktop directory")
    command = b"\nExec=/usr/local/bin/merchant-chrome\n"
    if original.count(command) != 1:
        raise ValueError("unexpected system entry")
    entry = original.replace(command, b"\nExec=/home/merchant/.local/bin/merchant-chrome\n")
    files = [(binary, launcher, 0o700), (menu, entry, 0o600), (desktop, entry, 0o700)]
    for path, content, _ in files:
        if path.exists() or path.is_symlink():
            prior = checked_file(path, uid)
            if prior != content and not (path == desktop and prior == original):
                raise ValueError("unknown user entry")
    for path, content, mode in files:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            tmp.write(content)
            os.fchmod(tmp.fileno(), mode)
        os.replace(tmp.name, path)


def package():
    source = Path(__file__)
    payload = b"LAUNCHER = " + repr(source.with_name("launcher").read_bytes()).encode() + b"\n" + source.read_bytes()
    sys.stdout.buffer.write(gzip.compress(payload, mtime=0))


def main():
    if "LAUNCHER" not in globals():
        package()
        return
    uid = os.getuid()
    if not uid or pwd.getpwuid(uid).pw_name != "merchant" or Path.home() != HOME or HOME.resolve() != HOME:
        raise ValueError("merchant desktop required")
    if hashlib.sha256(checked_file(SYSTEM, 0)).hexdigest() != PRIOR:
        raise ValueError("unexpected system launcher")
    install(HOME, uid, LAUNCHER, checked_file(MENU, 0))
    print("Merchant Chrome installed")


if __name__ == "__main__":
    main()

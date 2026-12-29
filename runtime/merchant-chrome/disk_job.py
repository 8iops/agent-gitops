"""One offline operation per Job. Emit only SHA-256 receipts and fixed outcomes."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

from upgrade import digest, stage

STEP = "guards"

SOURCE = Path("/original/disk.img")
WORK = Path("/work/merchant-v1")
UID = GID = 107
SIZE = 12 << 30
BLOCK = 1 << 20


def require(condition):
    if not condition:
        raise ValueError("disk guard failed")


def verify_layout(path):
    meta = path.lstat()
    require(stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1 and meta.st_size == SIZE)


def receipt():
    paths = {"backup": WORK / "backup.img", "candidate": WORK / "disk.img", "current": SOURCE}
    require(not WORK.is_symlink() and WORK.stat().st_uid == UID and WORK.stat().st_gid == GID and WORK.stat().st_mode & 0o007 == 0)
    for path in paths.values():
        verify_layout(path)
    return {key: digest(path) for key, path in paths.items()}


def prepare():
    global STEP
    STEP = "backup"
    WORK.mkdir(mode=0o700)
    backup = WORK / "backup.img"
    subprocess.run(["cp", "--sparse=always", "--reflink=never", str(SOURCE), str(backup)], check=True)
    backup.chmod(0o600)
    with backup.open("rb") as stream:
        os.fsync(stream.fileno())
    approved = digest(SOURCE)
    require(digest(backup) == approved)
    STEP = "appliance"
    candidate = stage(backup, approved, WORK)
    with (WORK / "disk.img").open("rb") as stream:
        os.fsync(stream.fileno())
    directory = os.open(WORK, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
    STEP = "verify_candidate"
    result = receipt()
    require(result == {"current": approved, "backup": approved, "candidate": candidate})
    return result


def replace_blocks(target, source, expected):
    # The original volume has no space for a second 12 GiB image.
    with source.open("rb") as stream:
        for offset in range(0, SIZE, BLOCK):
            block = stream.read(BLOCK)
            require(len(block) == min(BLOCK, SIZE - offset))
            if os.pread(target, len(block), offset) != block:
                require(os.pwrite(target, block, offset) == len(block))
    os.fsync(target)
    require(digest(SOURCE) == expected)


def execute(phase, approved):
    global STEP
    STEP = "source"
    verify_layout(SOURCE)
    writing = phase in ("apply", "restore")
    mode = os.O_RDWR if writing else os.O_RDONLY
    fd = os.open(SOURCE, mode | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if phase == "prepare":
            return prepare()
        STEP = "verify_inputs"
        before = receipt()
        if phase == "verify":
            return before
        require(writing and before == approved)
        if phase == "apply":
            require(before["current"] == before["backup"])
            STEP = "write_candidate"
            try:
                replace_blocks(fd, WORK / "disk.img", before["candidate"])
            except Exception:
                STEP = "recover_original"
                replace_blocks(fd, WORK / "backup.img", before["backup"])
                STEP = "candidate_rejected_restored"
                raise RuntimeError("candidate rejected") from None
        else:
            STEP = "restore"
            replace_blocks(fd, WORK / "backup.img", before["backup"])
        return receipt()
    finally:
        os.close(fd)


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("phase", choices=["prepare", "verify", "apply", "restore"])
    for field in ("current", "backup", "candidate"):
        parser.add_argument("--" + field)
    args = vars(parser.parse_args())
    phase = args.pop("phase")
    os.umask(0o077)
    try:
        require(os.getuid() == os.getgid() == 107)
        if phase in ("apply", "restore"):
            require(all(re.fullmatch("[0-9a-f]{64}", value or "") for value in args.values()))
        else:
            require(not any(args.values()))
        # Keep third-party appliance diagnostics out of the Job logs.
        os.dup2(os.open(os.devnull, os.O_WRONLY), 2)
        result = execute(phase, args)
        print(json.dumps({"phase": phase, "bytes": SIZE, **result}, sort_keys=True))
    except Exception:
        print(json.dumps({"phase": phase, "step": STEP, "outcome": "failed"}))
        sys.exit(1)


if __name__ == "__main__":
    main()

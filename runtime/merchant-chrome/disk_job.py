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
WORK = Path("/work/merchant-v2")
UID = GID = 107
SIZE = 16_234_053_632
BLOCK = 1 << 20


def require(condition):
    if not condition:
        raise ValueError("disk guard failed")


def verify_layout(path):
    meta = path.lstat()
    require(stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1 and meta.st_size == SIZE)
    if path == SOURCE:
        require(meta.st_uid == UID and meta.st_gid == GID and stat.S_IMODE(meta.st_mode) == 0o660)


def partition_metadata(path):
    # KubeVirt may extend the file without moving the backup GPT. Inspect
    # only partition metadata and never ask a partition tool to repair it.
    with path.open("rb") as disk:
        first = disk.read(34 * 512)
        if first[512:520] != b"EFI PART":
            require(first[510:512] == b"\x55\xaa" and first[450] != 0xEE)
            return "mbr", first[:512], b""
        lba = int.from_bytes(first[544:552], "little")
        require(67 <= lba < SIZE // 512)
        disk.seek((lba - 32) * 512)
        backup = disk.read(33 * 512)
        require(backup[-512:-504] == b"EFI PART")
        require(int.from_bytes(backup[-488:-480], "little") == lba)
        require(int.from_bytes(backup[-480:-472], "little") == 1)
        return ("gpt-end" if lba == SIZE // 512 - 1 else "gpt-pre-expansion"), first, backup


def receipt():
    paths = {"backup": WORK / "backup.img", "candidate": WORK / "disk.img", "current": SOURCE}
    require(not WORK.is_symlink() and WORK.stat().st_uid == UID and WORK.stat().st_gid == GID and WORK.stat().st_mode & 0o007 == 0)
    for path in paths.values():
        verify_layout(path)
    require(partition_metadata(paths["backup"]) == partition_metadata(paths["candidate"]))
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
    STEP = "partition_metadata"
    partition_metadata(backup)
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
    # No space for a second expanded image on the original volume.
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
        if phase == "diagnose":
            from diagnose import inspect
            STEP = "diagnose"
            return inspect(SOURCE)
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
    parser.add_argument("phase", choices=["diagnose", "prepare", "verify", "apply", "restore"])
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
        if phase != "diagnose":
            result["partition"] = partition_metadata(WORK / "backup.img")[0]
        print(json.dumps({"phase": phase, "bytes": SIZE, **result}, sort_keys=True))
    except Exception:
        print(json.dumps({"phase": phase, "step": STEP, "outcome": "failed"}))
        sys.exit(1)


if __name__ == "__main__":
    main()

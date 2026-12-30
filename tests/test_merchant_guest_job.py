import json
import os
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime/merchant-chrome"))
import disk_job
from job import render

IMAGE = "ghcr.io/8iops/merchant-guest-upgrade@sha256:" + "0" * 64


@pytest.fixture
def disks(tmp_path, monkeypatch):
    source = tmp_path / "original.img"
    source.write_bytes(b"abcdefgh")
    source.chmod(0o660)
    monkeypatch.setattr(disk_job, "partition_metadata", lambda _: ("mock", b"", b""))
    monkeypatch.setattr(disk_job, "SOURCE", source)
    monkeypatch.setattr(disk_job, "WORK", tmp_path / "work")
    monkeypatch.setattr(disk_job, "SIZE", 8)
    monkeypatch.setattr(disk_job, "BLOCK", 4)
    monkeypatch.setattr(disk_job, "UID", os.getuid())
    monkeypatch.setattr(disk_job, "GID", os.getgid())

    def candidate(backup, expected, directory):
        assert disk_job.digest(backup) == expected
        path = directory / "disk.img"
        path.write_bytes(b"12345678")
        return disk_job.digest(path)

    monkeypatch.setattr(disk_job, "stage", candidate)
    monkeypatch.setattr(disk_job.subprocess, "run", lambda cmd, check: Path(cmd[-1]).write_bytes(source.read_bytes()))
    return source


def test_prepare_apply_restore(disks):
    initial = disk_job.execute("prepare", {})
    assert disks.read_bytes() == b"abcdefgh"
    assert initial == disk_job.execute("verify", {})
    with pytest.raises(FileExistsError):
        disk_job.execute("prepare", {})
    with pytest.raises(ValueError):
        disk_job.execute("apply", {**initial, "candidate": "0" * 64})
    assert disks.read_bytes() == b"abcdefgh"
    applied = disk_job.execute("apply", initial)
    assert disks.read_bytes() == b"12345678"
    assert applied["current"] == initial["candidate"]
    assert disk_job.execute("restore", applied) == initial
    assert disks.read_bytes() == b"abcdefgh"


def test_mid_write_failure_rolls_back(disks, monkeypatch):
    initial = disk_job.execute("prepare", {})
    write = os.pwrite
    calls = 0

    def fail_once(*args):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("synthetic write failure")
        return write(*args)

    monkeypatch.setattr(os, "pwrite", fail_once)
    with pytest.raises(RuntimeError):
        disk_job.execute("apply", initial)
    assert disks.read_bytes() == b"abcdefgh"


def test_interrupted_job_requires_fresh_approval(disks):
    initial = disk_job.execute("prepare", {})
    disks.write_bytes(b"1234efgh")
    with pytest.raises(ValueError):
        disk_job.execute("restore", initial)
    current = disk_job.execute("verify", {})
    assert disk_job.execute("restore", current) == initial


def test_bad_backup_never_written(disks):
    initial = disk_job.execute("prepare", {})
    (disk_job.WORK / "backup.img").write_bytes(b"00000000")
    with pytest.raises(ValueError):
        disk_job.execute("apply", initial)
    assert disks.read_bytes() == b"abcdefgh"


@pytest.mark.parametrize("phase", ["prepare", "verify", "apply", "verify-after", "restore", "verify-restored", "verify-recovery"])
def test_bounded_job(phase):
    writing = phase in ("apply", "restore")
    digests = dict(current="a"*64, backup="a"*64, candidate="b"*64) if writing else {}
    job = render(IMAGE, phase, **digests)
    assert job["metadata"]["namespace"] == "re8ch-desktop"
    assert job["metadata"]["name"] == "merchant-guest-" + phase + "-v2"
    assert job["spec"]["backoffLimit"] == 0
    pod = job["spec"]["template"]["spec"]
    if phase.startswith("verify"):
        assert pod["containers"][0]["args"] == ["verify"]
    assert pod["automountServiceAccountToken"] is False
    assert pod["securityContext"]["runAsUser"] == pod["securityContext"]["fsGroup"] == 107
    assert "hostPath" not in json.dumps(job)
    assert pod["containers"][0]["securityContext"]["capabilities"]["drop"] == ["ALL"]
    assert pod["volumes"][1]["persistentVolumeClaim"]["claimName"].endswith("-upgrade-v2")
    for i, readonly in enumerate((not writing, phase != "prepare")):
        assert pod["volumes"][i]["persistentVolumeClaim"]["readOnly"] == readonly
        assert pod["containers"][0]["volumeMounts"][i]["readOnly"] == readonly
    with pytest.raises(ValueError):
        render(IMAGE, "apply")
    with pytest.raises(ValueError):
        render("latest", phase, **digests)


@pytest.mark.parametrize("end", [(12 << 30) // 512 - 1, 16_234_053_632 // 512 - 1])
def test_expanded_gpt_position_without_repair(tmp_path, end):
    assert disk_job.SIZE == 16_234_053_632
    path = tmp_path / "disk.img"
    with path.open("wb") as image:
        image.truncate(disk_job.SIZE)
        image.seek(512)
        image.write(b"EFI PART")
        image.seek(544)
        image.write(end.to_bytes(8, "little"))
        image.seek(end * 512)
        image.write(b"EFI PART")
        image.seek(end * 512 + 24)
        image.write(end.to_bytes(8, "little") + (1).to_bytes(8, "little"))
    expected = "gpt-end" if end == disk_job.SIZE // 512 - 1 else "gpt-pre-expansion"
    assert disk_job.partition_metadata(path)[0] == expected
    assert path.stat().st_size == disk_job.SIZE
    with path.open("r+b") as image:
        image.seek(end * 512)
        image.write(b"bad")
    with pytest.raises(ValueError):
        disk_job.partition_metadata(path)


def test_verify_after_fsgroup_change(disks):
    initial = disk_job.execute("prepare", {})
    disk_job.WORK.chmod(0o2770)
    assert disk_job.execute("verify", {}) == initial
    disk_job.WORK.chmod(0o2777)
    with pytest.raises(ValueError):
        disk_job.execute("verify", {})

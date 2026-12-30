import json
from pathlib import Path
import sys
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime/merchant-chrome"))
import diagnose
from job import render


def test_diagnosis_never_mounts_work_volume():
    job = render("ghcr.io/8iops/merchant-guest-upgrade@sha256:" + "a" * 64, "diagnose")
    assert job["metadata"]["name"] == "merchant-guest-diagnose-v2"
    pod = job["spec"]["template"]["spec"]
    assert pod["containers"][0]["args"] == ["diagnose"]
    claims = [v["persistentVolumeClaim"] for v in pod["volumes"] if "persistentVolumeClaim" in v]
    assert claims == [{"claimName": "catalog-662f6c7993fb8e3fe5802b98-linux", "readOnly": True}]
    assert pod["containers"][0]["volumeMounts"][0]["readOnly"]


def test_system_only_readonly_classification():
    fake = MagicMock()
    guest = fake.GuestFS.return_value
    guest.statvfs.return_value = dict(bavail=3000000, frsize=4096, blocks=3500000, favail=120000, files=130000)
    guest.vfs_type.return_value = "ext4"
    guest.realpath.side_effect = lambda path: path
    guest.is_file.return_value = True
    guest.filesize.return_value = 100
    guest.is_symlink.return_value = True
    guest.readlink.return_value = "../run/systemd/resolve/stub-resolv.conf"
    guest.tail_n.return_value = ["SECRET Greeter connected", "Authentication failed SECRET",
                                 "Failed to start session", "Invalid MIT-MAGIC-COOKIE-1 key"]
    with patch.dict("sys.modules", {"guestfs": fake}):
        result = diagnose.inspect(Path("disk.img"))
    guest.set_network.assert_called_once_with(False)
    guest.add_drive_opts.assert_called_once_with("disk.img", format="raw", readonly=True)
    guest.mount_options.assert_called_once_with("ro,noload,nosuid,nodev,noexec", "/dev/sda1", "/")
    for call in guest.tail_n.call_args_list:
        assert call.args[1].startswith("/var/log/lightdm/")
    assert "/home" not in str(guest.mock_calls)
    assert "SECRET" not in json.dumps(result)
    assert result["rootSpaceLow"] is False and result["rootInodesLow"] is False
    assert "3000000" not in json.dumps(result)
    assert result["resolvedLink"] and result["resolvedEnabled"]
    assert set(result["lightdm"]["lightdm.log"]) == {
        "greeter", "authentication_failed", "session_error", "authorization_error"}
    guest.upload.assert_not_called()


def test_oversize_logs_and_symlinks_are_not_read():
    guest = MagicMock()
    guest.realpath.side_effect = lambda p: p if p.endswith(".old") else "/other"
    guest.is_file.return_value = True
    guest.statvfs.return_value = dict(bavail=1000, frsize=4096, blocks=3500000, favail=100, files=130000)
    guest.filesize.return_value = 4 << 20
    guest.is_symlink.return_value = False
    result = diagnose.classify(guest)
    assert result["rootSpaceLow"] is True and result["rootInodesLow"] is True
    assert result["lightdm"]["lightdm.log"] == ["unavailable"]
    assert result["lightdm"]["lightdm.log.old"] == ["oversize"]
    guest.tail_n.assert_not_called()

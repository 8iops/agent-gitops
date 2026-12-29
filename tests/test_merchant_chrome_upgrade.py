from hashlib import sha256
from pathlib import Path
import runpy
import shutil
from unittest.mock import MagicMock, call, patch

import pytest

CHROME = Path(__file__).resolve().parents[1] / "runtime/merchant-chrome"
upgrade = runpy.run_path(str(CHROME / "upgrade.py"))
launcher, relay = upgrade["LAUNCHER"], upgrade["RELAY"]


network = upgrade["NETPLAN"]
hostname = upgrade["HOSTNAME"]
empty = sha256(b"").hexdigest()


def guest_copy():
    guest = MagicMock()
    guest.realpath.side_effect = lambda path: path
    guest.exists.return_value = False
    guest.is_symlink.return_value = False
    guest.checksum.side_effect = [upgrade["ORIGINAL"], upgrade["BUILD_NETPLAN"], empty, upgrade["digest"](CHROME / "launcher"),
                                  upgrade["digest"](CHROME / "merchant-relay.json"), upgrade["digest"](CHROME / "virtio-net.yaml"),
                                  upgrade["digest"](CHROME / "guest-hostname")]
    return guest


def test_offline_update_touches_only_four_paths():
    guest = guest_copy()
    upgrade["update"](guest)
    assert guest.upload.call_args_list == [call(str(CHROME / "launcher"), launcher),
                                           call(str(CHROME / "merchant-relay.json"), relay),
                                           call(str(CHROME / "virtio-net.yaml"), network),
                                           call(str(CHROME / "guest-hostname"), hostname)]
    assert guest.chmod.call_args_list == [call(0o755, launcher), call(0o644, relay), call(0o600, network), call(0o644, hostname)]
    assert guest.chown.call_args_list == [call(0, 0, launcher), call(0, 0, relay), call(0, 0, network), call(0, 0, hostname)]
    assert guest.rm_f.call_args_list == [call(launcher), call(relay), call(network), call(hostname)]
    for method, args, _ in guest.mock_calls:
        # The upload source is a builder path, often under /home/runner.
        guest_args = args[1:] if method == "upload" else args
        assert not any(isinstance(value, str) and value.startswith("/home/") for value in guest_args)


@pytest.mark.parametrize("case", ["path", "launcher", "relay", "network", "hostname", "symlink"])
def test_reject_unexpected_guest(case):
    guest = guest_copy()
    if case == "path":
        guest.realpath.side_effect = lambda _: "/home/merchant"
    elif case == "launcher":
        guest.checksum.side_effect = ["changed"]
    elif case == "network":
        guest.checksum.side_effect = [upgrade["ORIGINAL"], "changed"]
    elif case == "hostname":
        guest.checksum.side_effect = [upgrade["PRIOR"], upgrade["PREVIOUS_NETPLAN"], "changed"]
    elif case == "relay":
        guest.exists.return_value = True
        guest.checksum.side_effect = [upgrade["ORIGINAL"], upgrade["BUILD_NETPLAN"], empty, "changed"]
    else:
        guest.is_symlink.return_value = True
    with pytest.raises(ValueError):
        upgrade["update"](guest)
    guest.upload.assert_not_called()
    guest.rm_f.assert_not_called()


def test_stage_never_overwrites_source_or_existing_output(tmp_path):
    source = tmp_path / "original"
    source.write_bytes(b"source")
    directory = tmp_path / "candidate"
    directory.mkdir(mode=0o700)
    stage = upgrade["stage"]
    original = sha256(b"source").hexdigest()

    def copy(command, check):
        assert check and command[:4] == ["cp", "--reflink=auto", "--sparse=always", "--"]
        shutil.copyfile(*command[4:])

    def modify(image):
        assert image != source and image.stat().st_ino != source.stat().st_ino
        image.write_bytes(b"candidate")

    with patch("subprocess.run", side_effect=copy), patch.dict(stage.__globals__, {"patch_copy": modify}):
        with pytest.raises(ValueError):
            stage(source, "0" * 64, directory)
        assert not list(directory.iterdir())
        assert stage(source, original, directory) == sha256(b"candidate").hexdigest()
        with pytest.raises(FileExistsError):
            stage(source, original, directory)
    assert (directory / "disk.img").read_bytes() == b"candidate"
    assert (directory / "disk.img").stat().st_mode & 0o777 == 0o600
    assert source.read_bytes() == b"source"


def test_appliance_is_offline_and_staging_is_atomic(tmp_path):
    fake = MagicMock()
    guest = fake.GuestFS.return_value
    guest.vfs_type.return_value = "ext4"
    guest.cat.return_value = "13.0"
    guest.is_file.return_value = False
    image = tmp_path / "copy.img"
    with patch.dict("sys.modules", {"guestfs": fake}), pytest.raises(ValueError):
        upgrade["patch_copy"](image)
    guest.set_network.assert_called_once_with(False)
    guest.add_drive_opts.assert_called_once_with(str(image), format="raw", readonly=False)
    guest.close.assert_called_once_with()
    guest.inspect_os.assert_not_called()
    guest.mount_options.assert_called_once_with("nosuid,nodev,noexec", "/dev/sda1", "/")
    guest.upload.assert_not_called()


def test_single_virtio_dhcp4_policy():
    import yaml
    settings = yaml.safe_load((CHROME / "virtio-net.yaml").read_text())["network"]
    assert settings == {"version": 2, "renderer": "networkd", "ethernets": {
        "merchant": {"match": {"driver": "virtio_net"}, "dhcp4": True,
                     "dhcp4-overrides": {"use-hostname": False, "send-hostname": False}, "dhcp6": False, "accept-ra": False}}}

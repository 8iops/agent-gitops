from hashlib import sha256
from pathlib import Path
import runpy
import shutil
from unittest.mock import MagicMock, call, patch

import pytest

CHROME = Path(__file__).resolve().parents[1] / "runtime/merchant-chrome"
upgrade = runpy.run_path(str(CHROME / "upgrade.py"))
launcher, relay = upgrade["LAUNCHER"], upgrade["RELAY"]


def guest_copy():
    guest = MagicMock()
    guest.realpath.side_effect = lambda path: path
    guest.exists.return_value = False
    guest.is_symlink.return_value = False
    guest.checksum.side_effect = [upgrade["ORIGINAL"], upgrade["digest"](CHROME / "launcher"),
                                  upgrade["digest"](CHROME / "merchant-relay.json")]
    return guest


def test_offline_update_touches_only_two_paths():
    guest = guest_copy()
    upgrade["update"](guest)
    assert guest.upload.call_args_list == [call(str(CHROME / "launcher"), launcher),
                                           call(str(CHROME / "merchant-relay.json"), relay)]
    assert guest.chmod.call_args_list == [call(0o755, launcher), call(0o644, relay)]
    assert guest.chown.call_args_list == [call(0, 0, launcher), call(0, 0, relay)]
    assert guest.rm_f.call_args_list == [call(launcher), call(relay)]
    for method, args, _ in guest.mock_calls:
        # The upload source is a builder path, often under /home/runner.
        guest_args = args[1:] if method == "upload" else args
        assert not any(isinstance(value, str) and value.startswith("/home/") for value in guest_args)


@pytest.mark.parametrize("case", ["path", "launcher", "relay", "symlink"])
def test_reject_unexpected_guest(case):
    guest = guest_copy()
    if case == "path":
        guest.realpath.side_effect = lambda _: "/home/merchant"
    elif case == "launcher":
        guest.checksum.side_effect = ["changed"]
    elif case == "relay":
        guest.exists.return_value = True
        guest.checksum.side_effect = [upgrade["ORIGINAL"], "changed"]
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
    guest.inspect_os.return_value = ["/dev/sda1"]
    guest.inspect_get_distro.return_value = "debian"
    guest.inspect_get_major_version.return_value = 13
    guest.is_file.return_value = False
    image = tmp_path / "copy.img"
    with patch.dict("sys.modules", {"guestfs": fake}), pytest.raises(ValueError):
        upgrade["patch_copy"](image)
    guest.set_network.assert_called_once_with(False)
    guest.add_drive_opts.assert_called_once_with(str(image), format="raw", readonly=False)
    guest.close.assert_called_once_with()
    guest.upload.assert_not_called()

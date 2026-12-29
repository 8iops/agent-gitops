"""Return a fixed vocabulary only. No shell, user files, login names or log excerpts."""
from pathlib import Path
import re

LOGS = ("lightdm.log", "lightdm.log.old", "x-0.log", "x-0.log.old")
EVENTS = {
    "autologin": r"lightdm-autologin|starting auto.?login",
    "authentication_failed": r"authentication (?:failure|failed)|pam_authenticate.*fail|failed to authenticate",
    "authentication_passed": r"authentication complete.*success",
    "authorization_error": r"failed.*xauthority|xauthority.*(?:denied|fail)|authorization required|invalid mit-magic-cookie|no protocol specified",
    "display_error": r"cannot open display|failed to start x server|fatal server error|failed to connect to display",
    "session_start": r"starting session|running command.*(?:xfce|xsession)",
    "session_error": r"failed to (?:start|open|find).*session|exited with return value [1-9]",
    "session_stop": r"session.*(?:stopped|exited)",
    "greeter": r"starting greeter|greeter connected",
    "hostname": r"host name|hostname",
}


def regular(guest, path):
    return guest.is_file(path) and guest.realpath(path) == path


def classify(guest):
    logs = {}
    for filename in LOGS:
        path = "/var/log/lightdm/" + filename
        events = set()
        if not regular(guest, path):
            events.add("unavailable")
        elif guest.filesize(path) > (2 << 20):
            events.add("oversize")
        else:
            for line in guest.tail_n(400, path):
                for label, pattern in EVENTS.items():
                    if re.search(pattern, line, re.IGNORECASE):
                        events.add(label)
        logs[filename] = sorted(events)
    service = "/etc/systemd/system/"
    resolver = "/etc/resolv.conf"
    usage = guest.statvfs("/")
    return {
        "rootSpaceLow": (usage["bavail"] * usage["frsize"] < 1 << 30 or
                         usage["bavail"] * 10 < usage["blocks"]),
        "rootInodesLow": usage["favail"] < 10000 or usage["favail"] * 20 < usage["files"],
        "lightdm": logs,
        "autologinPolicy": regular(guest, "/etc/lightdm/lightdm.conf.d/90-merchant.conf"),
        "hostnameEmpty": regular(guest, "/etc/hostname") and guest.filesize("/etc/hostname") == 0,
        "networkdEnabled": guest.is_symlink(service + "multi-user.target.wants/systemd-networkd.service"),
        "resolvedEnabled": guest.is_symlink(service + "sysinit.target.wants/systemd-resolved.service"),
        "resolvedLink": guest.is_symlink(resolver) and guest.readlink(resolver) in (
            "../run/systemd/resolve/stub-resolv.conf", "/run/systemd/resolve/stub-resolv.conf",
            "../run/systemd/resolve/resolv.conf", "/run/systemd/resolve/resolv.conf"),
        "netplanGenerator": regular(guest, "/usr/lib/systemd/system-generators/netplan")
            or guest.is_symlink("/usr/lib/systemd/system-generators/netplan"),
        "localHostnameResolver": regular(guest, "/usr/lib/x86_64-linux-gnu/libnss_myhostname.so.2"),
        "dbusSend": regular(guest, "/usr/bin/dbus-send"),
        "seahorse": regular(guest, "/usr/bin/seahorse"),
    }


def inspect(image: Path):
    import guestfs
    guest = guestfs.GuestFS(python_return_dict=True)
    try:
        guest.set_network(False)
        guest.add_drive_opts(str(image), format="raw", readonly=True)
        guest.launch()
        if guest.vfs_type("/dev/sda1") != "ext4":
            raise ValueError("expected Debian root")
        guest.mount_options("ro,noload,nosuid,nodev,noexec", "/dev/sda1", "/")
        result = classify(guest)
        guest.umount_all()
        guest.shutdown()
        return result
    finally:
        guest.close()

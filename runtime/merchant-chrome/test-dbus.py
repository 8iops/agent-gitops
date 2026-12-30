"""Only run under dbus-run-session with an empty synthetic session bus."""
import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib
from pathlib import Path
import runpy
from threading import Thread

DBusGMainLoop(set_as_default=True)
bus = dbus.SessionBus()
name = dbus.service.BusName("org.freedesktop.secrets", bus, do_not_queue=True)
login = "/org/freedesktop/secrets/collection/login"
state = runpy.run_path(str(Path(__file__).with_name("launcher")))["keyring_state"]


class Collection(dbus.service.Object):
    locked = True

    @dbus.service.method("org.freedesktop.DBus.Properties", in_signature="ss", out_signature="v")
    def Get(self, interface, key):
        assert interface == "org.freedesktop.Secret.Collection" and key == "Locked"
        return dbus.Boolean(self.locked, variant_level=1)


class Service(dbus.service.Object):
    path = "/"

    @dbus.service.method("org.freedesktop.Secret.Service", in_signature="s", out_signature="o")
    def ReadAlias(self, alias):
        assert alias == "default"
        return dbus.ObjectPath(self.path)


collection = Collection(name, login)
service = Service(name, "/org/freedesktop/secrets")
loop = GLib.MainLoop()
Thread(target=loop.run, daemon=True).start()
try:
    assert state() == "setup"
    service.path = login
    assert state() == "locked"
    collection.locked = False
    assert state() == "ready"
finally:
    loop.quit()

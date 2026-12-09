"""Private Unix listeners shared with only the trusted guest namespace bridge."""
import errno
import os
from pathlib import Path
import socket
import socketserver
import stat
import struct

DIRECTORY = Path('/root/.re8ch/relay')
PATHS = {name: str(DIRECTORY / (name + '.sock')) for name in ('mcp', 'model', 'event')}


class PrivateUnixHTTPServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    private_relay = True

    def verify_request(self, request, client_address):
        try:
            peer = request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i'))
            return struct.unpack('3i', peer)[1] == 0
        except (OSError, AttributeError, struct.error):
            return False


def root_directory():
    if os.geteuid() != 0:
        raise ValueError('root private relay authority required')
    for path in (DIRECTORY.parent, DIRECTORY):
        if not path.exists(): path.mkdir(mode=0o700)
        info = path.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError('private relay directory differs')


def listener(kind):
    root_directory()
    path = PATHS[kind]
    if os.path.lexists(path):
        info = os.lstat(path)
        if not stat.S_ISSOCK(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o600:
            raise ValueError('private relay socket differs')
        with socket.socket(socket.AF_UNIX) as probe:
            try:
                probe.connect(path)
            except OSError as e:
                if e.errno != errno.ECONNREFUSED: raise
            else:
                raise ValueError('private relay is already running')
        current = os.lstat(path)
        if (current.st_ino, current.st_dev) != (info.st_ino, info.st_dev):
            raise ValueError('private relay socket changed')
        os.unlink(path)
    sock = socket.socket(socket.AF_UNIX)
    old = os.umask(0o077)
    try: sock.bind(path)
    finally: os.umask(old)
    os.chmod(path, 0o600); sock.listen(16)
    return sock


def server_from_listener(sock, handler):
    server = PrivateUnixHTTPServer(sock.getsockname(), handler, bind_and_activate=False)
    server.socket.close(); server.socket = sock
    return server


def serve_root(kind, handler):
    with server_from_listener(listener(kind), handler) as server:
        server.serve_forever()


def event_server(handler):
    if os.geteuid() != 0:
        raise ValueError('trusted root event driver required')
    fd = int(os.environ['AGENT_TOWN_EVENT_SOCKET_FD'])
    sock = socket.socket(fileno=fd)
    info = os.fstat(fd)
    if (sock.family != socket.AF_UNIX or sock.getsockname() != PATHS['event']
            or not sock.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)
            or not stat.S_ISSOCK(info.st_mode) or info.st_uid != 0):
        raise ValueError('trusted event listener required')
    return server_from_listener(sock, handler)

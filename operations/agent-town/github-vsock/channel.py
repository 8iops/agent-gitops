"""One isolated process per end of one Cube GitHub installation channel."""
import http.client
import os
import re
import socket
import ssl
import stat
import struct
import sys
from pathlib import Path

PORT = 43879
GUEST = Path('/root/.re8ch/relay/github-installation.sock')
WORKER = Path('/run/8i-github/github-installation.sock')
VMM = Path('/run/8i-vmm') / f'cube.sock_{PORT}'
PATH = re.compile(rb'/repos/8iops/agent-gitops/issues/(?:999|comments/[1-9][0-9]{0,18})')
LIMIT = 1 << 20


def require(ok):
    if not ok:
        raise ValueError('private channel denied')


def context(root, host):
    for name in ('key.pem', 'cert.pem', 'peer.pem'):
        info = (root / name).lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                and info.st_uid == os.geteuid() and not info.st_mode & 0o077)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if host else ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_cert_chain(root / 'cert.pem', root / 'key.pem')
    ctx.load_verify_locations(cafile=str(root / 'peer.pem'))
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.options |= ssl.OP_NO_TICKET
    if host:
        ctx.num_tickets = 0
    return ctx


def request_path(stream):
    data = bytearray()
    while b'\r\n\r\n' not in data:
        block = stream.recv(4096)
        require(block and len(data) + len(block) <= 8192)
        data.extend(block)
    require(data.endswith(b'\r\n\r\n'))
    line, *headers = bytes(data[:-4]).split(b'\r\n')
    method, path, protocol = line.split(b' ')
    require(method == b'GET' and protocol == b'HTTP/1.1' and PATH.fullmatch(path))
    names = set()
    for header in headers:
        name, value = header.split(b':', 1)
        name = name.lower()
        require(name in (b'host', b'user-agent', b'accept-encoding', b'connection')
                and name not in names)
        names.add(name)
        if name == b'host':
            require(value.strip() == b'installation')
    require(b'host' in names)
    return path


def peer(sock, uid):
    credentials = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
    require(struct.unpack('3i', credentials)[1] == uid)


def forward(client, upstream):
    path = request_path(client)
    upstream.sendall(b'GET ' + path + b' HTTP/1.1\r\nHost: installation\r\nConnection: close\r\n\r\n')
    with http.client.HTTPResponse(upstream) as response:
        response.begin()
        require(response.status == 200)
        body = response.read(LIMIT + 1)
        require(0 < len(body) <= LIMIT)
        if response.length is not None:
            require(response.length == 0)
    client.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nCache-Control: no-store\r\n'
                   b'Connection: close\r\nContent-Length: ' + str(len(body)).encode() + b'\r\n\r\n' + body)


def serve(host):
    os.umask(0o177)
    root = Path('/run/8i-channel') if host else GUEST.parent / 'channel'
    info = root.lstat()
    require(stat.S_ISDIR(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o700
            and info.st_uid == os.geteuid())
    bind = VMM if host else GUEST
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(bind))
        info = bind.lstat()
        try:
            listener.listen(4)
            while True:
                client, _ = listener.accept()
                with client:
                    client.settimeout(12)
                    try:
                        if host:
                            with context(root, True).wrap_socket(client, server_side=True) as tls:
                                with socket.socket(socket.AF_UNIX) as worker:
                                    worker.settimeout(10)
                                    worker.connect(str(WORKER))
                                    peer(worker, 65532)
                                    forward(tls, worker)
                        else:
                            peer(client, 0)
                            with socket.socket(socket.AF_VSOCK) as vm:
                                vm.settimeout(10)
                                vm.connect((socket.VMADDR_CID_HOST, PORT))
                                with context(root, False).wrap_socket(vm, server_hostname='installation') as tls:
                                    forward(client, tls)
                    except (OSError, ValueError, http.client.HTTPException):
                        print('channel request denied', file=sys.stderr, flush=True)
        finally:
            if os.path.samestat(info, bind.lstat()):
                bind.unlink()


if __name__ == '__main__':
    require(sys.argv[1:] in (['host'], ['guest']))
    serve(sys.argv[1] == 'host')

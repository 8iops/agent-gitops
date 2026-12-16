import concurrent.futures
import os
import socket
import ssl
import subprocess
import tempfile
import unittest
from pathlib import Path

import channel

GET = b'GET /repos/8iops/agent-gitops/issues/999 HTTP/1.1\r\nHost: installation\r\n\r\n'


def key(root):
    root.mkdir(mode=0o700)
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                    '-days', '1', '-subj', '/CN=installation',
                    '-addext', 'subjectAltName=DNS:installation',
                    '-addext', 'basicConstraints=critical,CA:FALSE',
                    '-out', str(root / 'cert.pem'), '-keyout', str(root / 'key.pem')],
                   stderr=subprocess.DEVNULL, check=True)


def trust(root, peer):
    (root / 'peer.pem').write_bytes((peer / 'cert.pem').read_bytes())
    for item in root.iterdir():
        item.chmod(0o600)


class TestChannel(unittest.TestCase):
    def test_paths(self):
        for raw in (GET.replace(b'GET', b'POST'), GET.replace(b'999', b'1'),
                    GET.replace(b'999', b'999?x'), GET.replace(b'Host:', b'Cookie:'),
                    GET.replace(b'Host:', b'Authorization: no\r\nHost:'), GET + GET):
            a, b = socket.socketpair()
            with a, b, self.assertRaises(ValueError):
                a.sendall(raw)
                channel.request_path(b)

    def test_transport(self):
        with tempfile.TemporaryDirectory() as d:
            host, guest, other = [Path(d) / x for x in ('host', 'guest', 'other')]
            for root in (host, guest, other):
                key(root)
            trust(host, guest)
            trust(guest, host)
            trust(other, host)
            for caller in (guest, other):
                a, b = socket.socketpair()
                c, e = socket.socketpair()
                with a, b, c, e, concurrent.futures.ThreadPoolExecutor(1) as pool:
                    for sock in (a, b, c, e):
                        sock.settimeout(3)
                    if hasattr(socket, "SO_PEERCRED"):
                        channel.peer(a, os.geteuid())
                    def server():
                        with channel.context(host, True).wrap_socket(a, server_side=True) as tls:
                            channel.forward(tls, c)
                    e.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}')
                    future = pool.submit(server)
                    if caller == other:
                        with self.assertRaises((ssl.SSLError, ConnectionError)):
                            with channel.context(caller, False).wrap_socket(b, server_hostname='installation') as tls:
                                tls.sendall(GET)
                                tls.recv(1024)
                            future.result()
                        with self.assertRaises(ssl.SSLError):
                            future.result()
                        continue
                    with channel.context(caller, False).wrap_socket(b, server_hostname='installation') as tls:
                        tls.sendall(GET.replace(b'999', b'comments/7764686960'))
                        self.assertTrue(tls.recv(1024).endswith(b'\r\n\r\n{}'))
                    future.result()
                    self.assertIn(b'comments/7764686960 HTTP/1.1\r\nHost: installation', e.recv(4096))


class GuestPair(unittest.TestCase):
    def test_guest_admission_is_private_and_fail_closed(self):
        from unittest.mock import patch
        compile(channel.ADMISSION, 'preflight', 'exec')
        with patch.object(channel.subprocess, 'run') as run:
            run.return_value.returncode = 1
            with self.assertRaises(ValueError):
                channel.admit()
            self.assertEqual(run.call_args.kwargs['env'], {'PATH': '/usr/bin:/bin', 'HOME': '/root'})
            self.assertEqual(run.call_args.kwargs['stdout'], subprocess.DEVNULL)
            self.assertEqual(run.call_args.kwargs['stderr'], subprocess.DEVNULL)

    def test_no_host_pair_or_unprivileged_pair(self):
        from unittest.mock import patch
        with self.assertRaises(ValueError):
            channel.serve(True, True)
        with patch.object(channel.os, 'geteuid', return_value=1000):
            with self.assertRaises(ValueError):
                channel.serve(False, True)

    def test_lease_scope_and_cutoff(self):
        import types
        from unittest.mock import patch
        launcher = types.ModuleType("guest_launcher")
        proxy = types.ModuleType("mcp_proxy")
        value = {"agentRef": "town-test-host", "cutoff": "2100-01-01T00:00:00Z"}
        launcher.configuration = lambda: value
        launcher.environment = lambda _: {}
        proxy.sealed_session = lambda: (None, None, "re8ch")
        with patch.dict("sys.modules", guest_launcher=launcher, mcp_proxy=proxy), \
             patch.dict(os.environ, clear=True), patch("sys.path", []):
            exec(channel.ADMISSION, {})
            value["cutoff"] = "2000-01-01T00:00:00Z"
            with self.assertRaises(SystemExit):
                exec(channel.ADMISSION, {})
            value["cutoff"] = "2100-01-01T00:00:00Z"
            proxy.sealed_session = lambda: (None, None, "admin")
            with self.assertRaises(SystemExit):
                exec(channel.ADMISSION, {})

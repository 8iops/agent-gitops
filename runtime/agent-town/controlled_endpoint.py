"""Fixed-host TLS over short-lived native resolution, without guest DNS."""
import datetime as dt
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import stat
import threading
import urllib.request

TOOLS_HOST = 'tools.service.re8ch.com'
MODEL_HOST = 'litellm.service.re8ch.com'
MODEL_POLICY = '1151257d6ab554611f67eec555d4892c9f1907294f978b40a959107d8bffd1ca'
TOOLS_POLICY = 'dfd42002663580035a950c06cc8798c68941af5083728f3ad7a80aa9af9f4fb6'


def lease(filename, host, now=None):
    if os.geteuid() != 0:
        raise ValueError('root projection consumer required')
    return _lease(filename, host, now, owner_uid=0)


def _lease(filename, host, now=None, owner_uid=0):
    if host not in (TOOLS_HOST, MODEL_HOST) or not os.path.isabs(filename):
        raise ValueError('fixed endpoint binding required')
    fd = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != owner_uid or stat.S_IMODE(info.st_mode) not in (0o400, 0o600):
            raise ValueError('endpoint custody owner or mode differs')
        raw = file.read(8193)
    if len(raw) > 8192:
        raise ValueError('endpoint metadata exceeds boundary')
    value = json.loads(raw)
    if set(value) != {'hostname', 'port', 'addresses', 'expiresAt', 'policyHash', 'resolutionHash'}:
        raise ValueError('endpoint metadata shape differs')
    allowed = {MODEL_POLICY, TOOLS_POLICY} if host == TOOLS_HOST else {MODEL_POLICY}
    if value['hostname'] != host or type(value['port']) is not int or value['port'] != 443 or value['policyHash'] not in allowed:
        raise ValueError('endpoint policy or fixed TLS host differs')
    if not isinstance(value['resolutionHash'], str) or not re.fullmatch('[a-f0-9]{64}', value['resolutionHash']):
        raise ValueError('native resolution commitment required')
    ips = value['addresses']
    if not isinstance(ips, list) or not 1 <= len(ips) <= 4 or any(not isinstance(v, str) for v in ips) or ips != sorted(set(ips)):
        raise ValueError('bounded canonical public addresses required')
    for ip in ips:
        parsed = ipaddress.ip_address(ip)
        if parsed.version != 4 or not parsed.is_global or parsed.is_multicast or parsed.is_reserved:
            raise ValueError('only native public IPv4 may be dialed')
    now = now or dt.datetime.now(dt.timezone.utc)
    expiry = dt.datetime.fromisoformat(value['expiresAt'].replace('Z', '+00:00'))
    if expiry.tzinfo is None or not 0 < (expiry - now).total_seconds() <= 120:
        raise ValueError('native network lease expired or exceeds boundary')
    return value, expiry


def _deadline_socket(sock):
    # urllib closes its original socket owner after creating the response file.
    # An independent descriptor can still shutdown the live connection at the
    # original admission deadline while that response file is being consumed.
    return socket.socket(fileno=os.dup(sock.fileno()))


def connection(host, filename, admission=None, snapshot=None):
    class FixedTLS(http.client.HTTPSConnection):
        def connect(self):
            if self.host != host or self.port != 443 or self._tunnel_host:
                raise ValueError('unreviewed TLS destination')
            value, expiry = snapshot or lease(filename, host)
            if admission is not None:
                expiry = min(expiry, admission)
            self.controlled_expires_at = expiry
            def dial(_address, timeout=None, source_address=None):
                remaining = (expiry - dt.datetime.now(dt.timezone.utc)).total_seconds()
                if remaining <= 0:
                    raise ValueError('native network lease expired')
                for ip in value['addresses']:
                    remaining = (expiry - dt.datetime.now(dt.timezone.utc)).total_seconds()
                    if remaining <= 0: raise ValueError('native network lease expired')
                    try:
                        return socket.create_connection((ip, 443), min(10, remaining), source_address)
                    except OSError:
                        pass
                raise OSError('controlled endpoint unavailable')
            self._create_connection = dial
            # HTTPSConnection retains the original host for SNI and certificate
            # verification. Only its TCP address selection is replaced.
            super().connect()
            if self.sock is not None:
                remaining = (expiry - dt.datetime.now(dt.timezone.utc)).total_seconds()
                if remaining <= 0:
                    self.close(); raise ValueError('native admission expired')
                io_timeout = self.timeout if isinstance(self.timeout, (int, float)) else 120
                self.sock.settimeout(min(io_timeout, remaining))
                abort = _deadline_socket(self.sock)
                def expire():
                    try: abort.shutdown(socket.SHUT_RDWR)
                    except OSError: pass
                    abort.close()
                self.admission_abort = abort
                self.admission_timer = threading.Timer(remaining, expire)
                self.admission_timer.daemon = True
                self.admission_timer.start()

        def getresponse(self):
            response = super().getresponse()
            response.controlled_expires_at = self.controlled_expires_at
            close = response.close
            timer = getattr(self, 'admission_timer', None)
            def finish():
                if timer: timer.cancel()
                abort = getattr(self, 'admission_abort', None)
                if abort: abort.close()
                close()
            response.close = finish
            return response
    return FixedTLS


class FixedHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, host, filename):
        super().__init__(context=ssl.create_default_context())
        self.fixed_host, self.filename = host, filename

    def https_open(self, request):
        snapshot = lease(self.filename, self.fixed_host)
        return self.do_open(connection(self.fixed_host, self.filename, getattr(request, 'controlled_admission_deadline', None), snapshot), request, context=self._context)

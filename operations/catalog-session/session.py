"""Private vMCP session adapter. Catalog authenticates each original request."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.client import HTTPConnection
import json
import re
import time
import secrets
from threading import Lock
from urllib.parse import parse_qs

AUDIENCE = 'urn:re8ch:catalog:session'
UPSTREAM = 're8ch-catalog-runtime.tenant-infrastructure.svc.cluster.local'
TTL = 90
sessions = {}
lock = Lock()


class Session(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(65)

    def reply(self, code, data):
        body = json.dumps(data).encode()
        if self.command == 'POST':
            print('exchange' if self.path == '/token' else 'session', code, flush=True)
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def exchange(self, body):
        params = parse_qs(body.decode('ascii'), max_num_fields=12)
        token, = params.get('subject_token', [''])
        if (params.get('grant_type') != ['urn:ietf:params:oauth:grant-type:token-exchange']
                or params.get('audience') != [AUDIENCE]
                or params.get('subject_token_type') != ['urn:ietf:params:oauth:token-type:access_token']
                or not re.fullmatch(r'[A-Za-z0-9._~+/=-]{16,16384}', token)):
            return self.reply(400, {'error': 'invalid_request'})
        # Only the dedicated vMCP can obtain or redeem a handle. It confers no tool grant.
        now = time.monotonic()
        with lock:
            for key in [k for k, (_, expiry) in sessions.items() if expiry <= now]:
                del sessions[key]
            if len(sessions) >= 2048:
                return self.reply(503, {'error': 'temporarily_unavailable'})
            handle = secrets.token_urlsafe(32)
            sessions[handle] = token, now + TTL
        self.reply(200, {'access_token': handle, 'token_type': 'Bearer', 'expires_in': TTL,
                         'issued_token_type': 'urn:ietf:params:oauth:token-type:access_token'})

    def serve(self):
        length = self.headers.get('Content-Length', '0')
        if not length.isdigit() or len(length) > 8 or int(length) > 1048576 or self.headers.get('Transfer-Encoding'):
            return self.reply(400, {})
        body = self.rfile.read(int(length))
        if self.path == '/token' and self.command == 'POST':
            try:
                return self.exchange(body)
            except ValueError:
                return self.reply(400, {'error': 'invalid_request'})
        if self.path != '/mcp':
            return self.reply(404, {})
        auth = self.headers.get('Authorization', '')
        with lock:
            token, expiry = sessions.get(auth.removeprefix('Bearer '), ('', 0))
        rpc = {}
        if self.command == 'POST':
            try:
                rpc = json.loads(body)
            except ValueError:
                return self.reply(400, {})
            if not isinstance(rpc, dict):
                return self.reply(400, {})
        if not auth.startswith('Bearer ') or expiry <= time.monotonic():
            if not auth and rpc.get('method') == 'initialize':
                return self.reply(200, {'jsonrpc':'2.0','id':rpc.get('id'),
                    'result':{'protocolVersion':'2025-03-26','capabilities':{},
                              'serverInfo':{'name':'catalog-session','version':'1.0'}}})
            return self.reply(401, {})
        headers = {k: self.headers[k] for k in ('Mcp-Session-Id','Mcp-Protocol-Version','Mcp-Method','Mcp-Name',
                   'Last-Event-ID','Accept','Content-Type') if k in self.headers}
        if headers.get('Mcp-Protocol-Version') == '2026-07-28' and isinstance(rpc.get('method'), str) and re.fullmatch(r'[A-Za-z0-9_./-]+', rpc['method']):
            headers.setdefault('Mcp-Method', rpc['method'])
            if rpc['method'] == 'tools/call':
                name = rpc.get('params', {}).get('name', '')
                if isinstance(name, str) and re.fullmatch(r'[a-zA-Z0-9_.:-]{1,128}', name):
                    headers.setdefault('Mcp-Name', name)
        headers['Authorization'] = 'Bearer ' + token
        upstream = HTTPConnection(UPSTREAM, 19448, timeout=65)
        try:
            upstream.request(self.command, '/mcp', body=body, headers=headers)
            response = upstream.getresponse()
            if self.command == 'POST':
                try:
                    method = json.loads(body).get('method')
                except (ValueError, AttributeError):
                    method = None
                print(method if method in ('initialize','server/discover','notifications/initialized','tools/list','tools/call') else 'other', response.status, flush=True)
            self.send_response(response.status)
            for k in ('Content-Type','Mcp-Session-Id','Mcp-Protocol-Version','Mcp-Method','Mcp-Name','Content-Length'):
                if response.getheader(k):
                    self.send_header(k, response.getheader(k))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            while chunk := response.read1(65536):
                self.wfile.write(chunk)
        finally:
            upstream.close()

    do_GET = do_POST = do_DELETE = serve


class Local(ThreadingHTTPServer):
    def handle_error(self, *args):
        print('Catalog transport failure', flush=True)

    def service_actions(self):
        with lock:
            for key in [k for k, (_, expiry) in sessions.items() if expiry <= time.monotonic()]:
                del sessions[key]


Local(('0.0.0.0', 18449), Session).serve_forever()

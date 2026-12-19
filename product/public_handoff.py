"""Private stdin and fixed public HTTPS origins only."""
import base64
import http.client
import json
import sys
import time
import uuid
from contextlib import contextmanager
from functools import partial

from product.catalog_fixture import EchoRegistration
from product.tool_handoff import InvocationDenied, require

USER = ('db-rw.re8ch.com', '/auth/v1/user')
PLUGIN = ('tools.service.re8ch.com', '/tenant-plugin/mcp')
CONTEXT = ('api.re8ch.com', '/auth/v2/catalog-context')
CATALOG = ('api.re8ch.com', '/commerce/v1/catalog/tools')
VERSION = '2025-06-18'
LIMIT = 1 << 20


def exchange(target, token, body=None, session=None, key=None, close=False):
    host, path = target
    headers = {'Authorization': 'Bearer ' + token, 'Accept': 'application/json'}
    if target == USER and key:
        headers['apikey'] = key
    if target == PLUGIN:
        headers['Accept'] += ', text/event-stream'
        if session:
            headers.update({'Mcp-Session-Id': session, 'MCP-Protocol-Version': VERSION})
    if body is not None:
        headers['Content-Type'] = 'application/json'
    conn = http.client.HTTPSConnection(host, timeout=5)
    try:
        method = 'DELETE' if close else ('POST' if body is not None else 'GET')
        conn.request(method, path, json.dumps(body).encode() if body is not None else None, headers)
        response = conn.getresponse()
        sid = response.getheader('Mcp-Session-Id')
        if close:
            require(response.status in (200, 202, 204, 405), 'session termination')
            return None, sid
        if target == PLUGIN and 'id' not in body:
            require(response.status == 202, 'notification')
            return None, sid
        require(response.status == 200, 'HTTPS response')
        media = response.getheader('Content-Type', '').split(';')[0].strip()
        if target == PLUGIN and media == 'text/event-stream':
            return read_sse(response, body['id']), sid
        require(media == 'application/json', 'media type')
        raw = response.read(LIMIT + 1)
        require(len(raw) <= LIMIT, 'oversize response')
        return json.loads(raw), sid
    finally:
        conn.close()


def read_sse(response, request_id):
    deadline = time.monotonic() + 5
    remaining, data = LIMIT, []
    while remaining > 0 and time.monotonic() < deadline:
        line = response.readline(remaining)
        require(line, 'incomplete stream')
        remaining -= len(line)
        if line.startswith(b'data:'):
            data.append(line[5:].strip())
        elif not line.strip() and data:
            event = json.loads(b'\n'.join(data))
            if event.get('id') == request_id:
                return event
            data.clear()
    raise RuntimeError('SSE limit')


class Caller:
    def __init__(self, entry, key, agent):
        self.token, self.key = entry['pluginToken'], key
        self.identity_token = entry['identityToken']
        self.commerce = entry.get('commerceToken')
        require((agent == 'town-test-scout' and self.commerce is None) or
                (agent != 'town-test-scout' and self.commerce == self.identity_token),
                'explicit commerce delegation required')
        self.subject = str(uuid.UUID(entry['subject']))
        self.agent, self.sid = agent, None
        for token in (self.token, self.identity_token):
            require(token and not any(c.isspace() for c in token), 'token')
        # Only bind claims after the resource server accepts this bearer.
        # Never use an opaque bearer as evidence of the caller's subject.
        parts = self.token.split('.')
        require(len(parts) == 3 and parts[2], 'plugin subject unavailable')
        claims = json.loads(base64.urlsafe_b64decode(parts[1] + '==='))
        require(claims.get('sub') == self.subject and
                claims.get('iss') == 'https://db-rw.re8ch.com/auth/v1' and
                claims.get('exp', 0) > time.time(), 'plugin subject mismatch')

    def start(self):
        result = self.rpc('initialize', {'protocolVersion': VERSION, 'capabilities': {},
                          'clientInfo': {'name': '8i-handoff', 'version': '1'}})
        require(result.get('protocolVersion') == VERSION and self.sid, 'persistent session')
        exchange(PLUGIN, self.token, {'jsonrpc':'2.0','method':'notifications/initialized'}, self.sid)

    def rpc(self, method, params):
        req = {'jsonrpc':'2.0','id':uuid.uuid4().hex,'method':method,'params':params}
        msg, sid = exchange(PLUGIN, self.token, req, self.sid)
        require(msg.get('jsonrpc') == '2.0' and msg.get('id') == req['id'], 'RPC correlation')
        if method == 'initialize':
            self.sid = sid
        require(not sid or sid == self.sid, 'session drift')
        if 'error' in msg:
            data = msg['error'].get('data') or {}
            if (method == 'tools/call' and params['name'].startswith('hc_echo_')
                    and data.get('tool') == params['name']
                    and data.get('reason') in ('revoked', 'unauthorized')):
                raise InvocationDenied()
            raise RuntimeError('MCP request rejected')
        return msg['result']

    def tools(self):
        names, params = [], {}
        for _ in range(32):
            page = self.rpc('tools/list', params)
            names.extend(t['name'] for t in page['tools'])
            if not page.get('nextCursor'):
                require(len(names) == len(set(names)), 'ambiguous tool')
                return names
            params = {'cursor':page['nextCursor']}
        raise RuntimeError('too many pages')

    def call(self, name, args):
        if name == 'bifurcate_catalog_action':
            require(self.agent != 'town-test-scout', 'consumer mutation')
            context, _ = exchange(CONTEXT, self.commerce)
            require(context.get('userId') == self.subject and
                    context.get('activeTenantRef') == 're8ch', 'commerce identity drift')
            memberships = [m for m in context['memberships'] if m.get('tenantRef') == 're8ch']
            require(len(memberships) == 1 and memberships[0].get('status') == 'active'
                    and memberships[0].get('role') in ('owner', 'admin'), 'commerce grant')
            return exchange(CATALOG, self.commerce, args)[0]
        result = self.rpc('tools/call', {'name':name, 'arguments':args})
        require(result.get('isError', False) is False, 'tool failure')
        if 'structuredContent' in result:
            return result['structuredContent']
        return json.loads(result['content'][0]['text'])

    def identity(self):
        user, _ = exchange(USER, self.identity_token, key=self.key)
        require(user['id'] == self.subject, 'unexpected subject')
        caps = self.call('tenant_self_service_capabilities', {})
        require(caps['tenantRef'] == 're8ch' and self.sid, 'wrong organization')
        if self.agent:
            links = self.call('collaboration_connection', {'action':'list'})
            bound = [c['agentIdentityRef'] for c in links['connections']
                     if c.get('state') == 'Ready' and not c.get('refreshRequired')
                     and c.get('agentIdentityRef')]
            require(links.get('truncated') is False and bound == ['workload:'+self.agent],
                    'missing or ambiguous workload binding')
        return dict(agent=self.agent, subject=self.subject, organization='re8ch', session=self.sid)


@contextmanager
def sessions():
    require(not sys.stdin.isatty(), 'private pipe required')
    cfg = json.load(sys.stdin)
    callers = [Caller(cfg[k], cfg.get('apiKey'), a) for k,a in
               [('courier','town-test-courier'),('reviewer','town-test-host'),('scout','town-test-scout')]]
    require(len({c.token for c in callers}) == len({c.subject for c in callers}) == 3,
            'distinct callers')
    try:
        for c in callers:
            c.start()
        yield (*callers, partial(EchoRegistration, **cfg['binding']))
    finally:
        failed = False
        for c in callers:
            if c.sid:
                try:
                    exchange(PLUGIN, c.token, session=c.sid, close=True)
                except Exception:
                    failed = True
        require(not failed, 'session cleanup')

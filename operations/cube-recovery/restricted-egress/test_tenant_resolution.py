from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler
import hashlib
import json
import os
import socketserver
import tempfile
import threading

import pytest

from resolution import HOST, MODEL_HOST, JMAP_HOST, MODEL_POLICY_HASH, SANDBOX, cli_metadata
from tenant_resolution import tenant_metadata


@pytest.fixture()
def live():
    sid = 'a' * 32
    now = datetime.now(timezone.utc)
    instance = dict(kind='TenantServiceInstance', apiVersion='tenancy.re8ch.com/v1alpha1',
                    metadata=dict(name='agent', namespace='own', uid='uid', generation=2),
                    spec=dict(tenantRef='org', serviceClass='sandbox.runtime.v1',
                              parameters=dict(networkClass='restricted')),
                    status=dict(phase='Ready', observedGeneration=2,
                                access=dict(networkClass='restricted', providerState='running',
                                            publicIngress=False, consumable=True, providerSandboxId=sid)))
    rows = [dict(sandboxID=sid, state='running', metadata={
        're8ch.tenant': 'org', 're8ch.instance_uid': 'uid', 're8ch.instance_name': 'agent'})]
    permit = dict(authorizationId='id', userId='subject', runtimeUID='uid', organizationRef='org',
                  providerSandboxId=sid, purpose='tenant-agent', expiresAt=(now+timedelta(minutes=5)).isoformat(),
                  standingGrantUntil=(now+timedelta(hours=1)).isoformat())
    hosts = {HOST:['1.1.1.1'], JMAP_HOST:['8.8.8.8'], MODEL_HOST:['9.9.9.9']}
    parts = [HOST, MODEL_POLICY_HASH, hosts[HOST], JMAP_HOST, hosts[JMAP_HOST], MODEL_HOST, hosts[MODEL_HOST]]
    applied = dict(sandboxID=sid, networkHandle=sid, restrictedHTTPS=True, policyHash=MODEL_POLICY_HASH,
                   resolvedHosts=hosts, resolvedPublicIPs=hosts[HOST],
                   resolutionExpiresAt=(now+timedelta(seconds=90)).isoformat(),
                   resolutionHash=hashlib.sha256(json.dumps(parts, separators=(',', ':')).encode()).hexdigest())
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append((self.path, self.headers.get('Host'), self.headers.get('Authorization'),
                             json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(permit).encode())

        def log_message(self, *args):
            pass

    with tempfile.TemporaryDirectory() as path, socketserver.UnixStreamServer(path+'/permit', Handler) as service:
        os.chmod(service.server_address, 0o600)
        thread = threading.Thread(target=service.serve_forever, args=(0.01,))
        thread.start()
        try:
            options = dict(permit_socket=service.server_address, read_instance=lambda ns, name: instance,
                           list_sandboxes=lambda: rows, read_applied=lambda sandbox: applied, namespace='own',
                           name='agent', tenant='org', subject='subject', authorization_id='id',
                           runtime_uid='uid', sandbox=sid)
            yield options, instance, rows, permit, applied, requests
        finally:
            service.shutdown()
            thread.join()


def test_independent_tenant(live):
    options, _, _, _, applied, requests = live
    result = tenant_metadata(**options)
    assert [r['hostname'] for r in result] == [HOST, MODEL_HOST]
    assert requests == [('/identity/rest/v1/rpc/tenant_agent_session_permit', 'provider', None,
                         dict(p_id='id', p_subject='subject', p_runtime='uid', p_tenant='org', p_sandbox='a'*32))]*2
    with pytest.raises(ValueError):
        cli_metadata(applied, profile='agent-model')


@pytest.mark.parametrize('change', [
    lambda i,r,p,a: i['metadata'].update(uid='replacement'),
    lambda i,r,p,a: i['status'].update(observedGeneration=1),
    lambda i,r,p,a: i['status']['access'].update(providerSandboxId='other'),
    lambda i,r,p,a: i['spec'].update(tenantRef='other'),
    lambda i,r,p,a: i['spec']['parameters'].update(networkClass='open'),
    lambda i,r,p,a: r.append(r[0]),
    lambda i,r,p,a: r[0]['metadata'].update({'re8ch.instance_uid':'other'}),
    lambda i,r,p,a: r[0].update(state='paused'),
    lambda i,r,p,a: p.update(userId='other'),
    lambda i,r,p,a: p.update(organizationRef='other'),
    lambda i,r,p,a: p.update(purpose='admin'),
    lambda i,r,p,a: p.update(expiresAt=(datetime.now(timezone.utc)+timedelta(seconds=30)).isoformat()),
    lambda i,r,p,a: a.update(networkHandle=SANDBOX),
    lambda i,r,p,a: a.update(resolutionHash='1'*64),
])
def test_fail_closed_during_lookup(live, change):
    options, instance, rows, permit, applied, _ = live
    def lookup(sandbox):
        change(instance, rows, permit, applied)
        return applied
    options['read_applied'] = lookup
    with pytest.raises(ValueError):
        tenant_metadata(**options)


def test_no_legacy_or_public_socket(live):
    options, *_, requests = live
    with pytest.raises(ValueError):
        tenant_metadata(**dict(options, sandbox=SANDBOX))
    os.chmod(options['permit_socket'], 0o666)
    with pytest.raises(ValueError):
        tenant_metadata(**options)
    assert not requests


def test_jmap_opt_in_uses_the_same_permit_and_commitment(live):
    options, _, _, _, applied, requests = live
    tools, model, mail = tenant_metadata(**options, include_jmap=True)
    assert [r['hostname'] for r in (tools, model, mail)] == [HOST, MODEL_HOST, JMAP_HOST]
    assert mail == dict(hostname=JMAP_HOST, port=443, addresses=applied['resolvedHosts'][JMAP_HOST],
                        expiresAt=applied['resolutionExpiresAt'], policyHash=MODEL_POLICY_HASH,
                        resolutionHash=applied['resolutionHash'])
    assert len(requests) == 2
    assert requests[0] == requests[1]


def test_jmap_rejects_changed_addresses_and_implicit_opt_in(live):
    options, _, _, _, applied, requests = live
    with pytest.raises(ValueError):
        tenant_metadata(**options, include_jmap='false')
    assert not requests
    applied['resolvedHosts'][JMAP_HOST] = ['1.0.0.1']
    with pytest.raises(ValueError, match='resolution commitment'):
        tenant_metadata(**options, include_jmap=True)

"""Catalog public v1 fixture for a dedicated pre-bound echo MCP."""
import re


class EchoRegistration:
    single_step = True

    def __init__(self, name, *, slug, server, number, previous=None):
        if not (re.fullmatch(r'hc_echo_[0-9a-f]{20}', name)
                and re.fullmatch(r'[a-z][a-z0-9-]{0,62}', slug)
                and re.fullmatch(r'mcpsrv_[0-9a-f]{32}', server)
                and type(number) is int and 1 <= number < 10**9
                and (previous is None or re.fullmatch(r'mcprev_[0-9a-f]{32}', previous))):
            raise ValueError('invalid echo binding')
        self.name, self.slug, self.server = name, slug, server
        self.number, self.previous = number, previous
        self.ref = self.revision = self.state = None
        self.confirmed = False

    def payload(self, verb):
        if verb == 'register':
            return {'name': self.slug, 'revisionNumber': self.number,
                    'operationKey': 'handoff-' + self.name,
                    'tools': [{'name': self.name, 'description': 'Echo a run nonce',
                               'inputSchema': {'type': 'object', 'required': ['nonce'],
                                               'properties': {'nonce': {'type': 'string'}},
                                               'additionalProperties': False}}]}
        if not self.ref:
            raise ValueError('no registration receipt')
        data = {'registrationRef': self.ref}
        if verb == 'activate' and self.previous:
            data['expectedActiveRevisionRef'] = self.previous
        if verb == 'withdraw':
            data['reason'] = 'HOT CHECK complete'
        return data

    def accept(self, verb, reply):
        if not isinstance(reply, dict):
            return False
        if verb == 'register':
            ref = reply.get('registrationRef')
            if not (isinstance(ref, str) and re.fullmatch(r'mcpreg_[0-9a-f]{32}', ref)
                    and reply.get('serverRef') == self.server
                    and reply.get('revisionRef') == 'mcprev_' + ref[7:]
                    and reply.get('state') == 'requested'
                    and reply.get('idempotentReplay') is False and self.ref is None):
                return False
            self.ref, self.revision, self.state = ref, reply['revisionRef'], 'requested'
            return True
        if not self.ref or reply.get('registrationRef') != self.ref:
            return False
        if verb in ('activate', 'status'):
            if reply.get('serverRef') != self.server or reply.get('revisionRef') != self.revision:
                return False
            if verb == 'activate':
                seq = reply.get('activationSequence')
                return self.state == 'published' and type(seq) is int and seq > 0
            self.confirmed = (self.state in ('rejected', 'revoked')
                              and reply.get('state') == self.state and reply.get('active') is False)
            return self.confirmed
        expected = {'validate': 'validated', 'approve': 'approved', 'publish': 'published',
                    'withdraw': 'rejected' if self.state in ('requested', 'validated') else 'revoked'}
        if verb not in expected or reply.get('state') != expected[verb]:
            return False
        self.state = expected[verb]
        return True

    def withdrawable(self):
        return self.ref is not None and self.state not in ('rejected', 'revoked')

    def cleaned(self):
        return self.confirmed

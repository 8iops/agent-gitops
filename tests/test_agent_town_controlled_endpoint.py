import datetime as dt
import importlib.util
import json
import os
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('controlled_endpoint', ROOT / 'runtime/agent-town/controlled_endpoint.py')
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


def metadata(tmp_path, host=module.TOOLS_HOST):
    now = dt.datetime.now(dt.timezone.utc)
    value = {'hostname': host, 'port': 443, 'addresses': ['1.1.1.1'],
             'expiresAt': (now + dt.timedelta(seconds=90)).isoformat(),
             'policyHash': module.MODEL_POLICY, 'resolutionHash': 'a' * 64}
    file = tmp_path / 'endpoint.json'
    file.write_text(json.dumps(value)); file.chmod(0o600)
    return file, value, now


def test_endpoint_expiry_atomic_replacement_and_wrong_owner_mode(tmp_path):
    file, value, now = metadata(tmp_path)
    assert module._lease(str(file), module.TOOLS_HOST, now, owner_uid=os.geteuid())[0]['addresses'] == ['1.1.1.1']
    value['expiresAt'] = (now - dt.timedelta(seconds=1)).isoformat()
    newer = file.with_suffix('.next'); newer.write_text(json.dumps(value)); newer.chmod(0o600); newer.replace(file)
    with pytest.raises(ValueError): module._lease(str(file), module.TOOLS_HOST, now, owner_uid=os.geteuid())
    file, value, now = metadata(tmp_path); file.chmod(0o644)
    with pytest.raises(ValueError): module._lease(str(file), module.TOOLS_HOST, now, owner_uid=os.geteuid())
    file.chmod(0o600); alias = tmp_path / 'alias'; alias.symlink_to(file)
    with pytest.raises(OSError): module._lease(str(alias), module.TOOLS_HOST, now, owner_uid=os.geteuid())


@pytest.mark.parametrize('field,value', [('hostname', 'evil.test'), ('port', 80), ('addresses', ['127.0.0.1']),
    ('addresses', ['10.0.0.1']), ('addresses', ['169.254.169.254']), ('addresses', ['1.1.1.1', '1.1.1.1']),
    ('addresses', ['::1']), ('policyHash', '0' * 64), ('resolutionHash', 'bad')])
def test_endpoint_rejects_unreviewed_destinations(tmp_path, field, value):
    file, original, now = metadata(tmp_path); original[field] = value; file.write_text(json.dumps(original))
    with pytest.raises(ValueError): module._lease(str(file), module.TOOLS_HOST, now, owner_uid=os.geteuid())


def test_controlled_tls_changes_only_dial_address_and_keeps_original_host(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "lease", lambda f,h: module._lease(f,h,owner_uid=os.geteuid()))
    file, _, _ = metadata(tmp_path)
    observed = []
    def connect(self):
        observed.append(('tls-host', self.host))
        self._create_connection((self.host, self.port), self.timeout)
    with mock.patch('http.client.HTTPSConnection.connect', connect), mock.patch.object(module.socket, 'create_connection', side_effect=lambda addr, *_: observed.append(('tcp', addr))):
        module.connection(module.TOOLS_HOST, str(file))(module.TOOLS_HOST, 443).connect()
    assert observed == [('tls-host', module.TOOLS_HOST), ('tcp', ('1.1.1.1', 443))]


def test_model_endpoint_cannot_reuse_tools_only_policy(tmp_path):
    file, value, now = metadata(tmp_path, module.MODEL_HOST)
    assert module._lease(str(file), module.MODEL_HOST, now, owner_uid=os.geteuid())[0]['hostname'] == module.MODEL_HOST
    value['policyHash'] = module.TOOLS_POLICY; file.write_text(json.dumps(value))
    with pytest.raises(ValueError): module._lease(str(file), module.MODEL_HOST, now, owner_uid=os.geteuid())


def test_guest_python_package_layer_keeps_jammy_signature_proof():
    dockerfile = (ROOT / 'runtime/agent-town/Dockerfile').read_text()
    assert 'ubuntu:22.04@sha256:b000e69a50ff940390233025e7a337fb8469b509e2334fa4d018ac30f3e18cdb AS cube-python-packages' in dockerfile
    assert '--download-only --no-install-recommends' in dockerfile
    assert 'APT::Get::AllowUnauthenticated=false' in dockerfile and 'Acquire::AllowInsecureRepositories=false' in dockerfile
    assert 'gpgv --keyring' in dockerfile and 'sha256sum *.deb > SHA256SUMS' in dockerfile
    assert 'COPY --from=cube-python-packages /opt/guest-python-packages/' in dockerfile


def test_projection_reader_rejects_nonroot_launch(tmp_path):
    file, _, _ = metadata(tmp_path)
    if os.geteuid() != 0:
        with pytest.raises(ValueError): module.lease(str(file), module.TOOLS_HOST)


def test_connection_restores_io_timeout_and_captures_absolute_lease_deadline(monkeypatch):
    now = dt.datetime.now(dt.timezone.utc); native = now + dt.timedelta(seconds=90); grant = now + dt.timedelta(seconds=20)
    observed = []
    class Socket:
        def settimeout(self, value): observed.append(('io-timeout', value))
        def shutdown(self, value): observed.append(('shutdown', value))
        def close(self): observed.append(('close',))
    class Timer:
        def __init__(self, seconds, callback): self.seconds = seconds; self.callback = callback; observed.append(('deadline', seconds))
        def start(self): observed.append(('timer-start',))
    def connect(self): self.sock = Socket()
    monkeypatch.setattr(module.http.client.HTTPSConnection, 'connect', connect)
    monkeypatch.setattr(module.threading, 'Timer', Timer)
    monkeypatch.setattr(module, '_deadline_socket', lambda sock: sock)
    conn = module.connection(module.TOOLS_HOST, '/unused', grant, ({'addresses': ['1.1.1.1']}, native))(module.TOOLS_HOST, 443, timeout=120)
    conn.connect()
    assert conn.controlled_expires_at == grant
    assert 10 < observed[0][1] <= 20 and observed[1][0] == 'deadline' and observed[1][1] <= 20
    conn.admission_timer.callback()
    assert observed[-2:] == [('shutdown', module.socket.SHUT_RDWR), ('close',)]


def test_deadline_shutdown_survives_original_socket_owner_close():
    first, peer = module.socket.socketpair()
    abort = module._deadline_socket(first)
    try:
        first.close()
        abort.shutdown(module.socket.SHUT_RDWR)
        peer.settimeout(1)
        assert peer.recv(1) == b''
    finally:
        abort.close(); peer.close()

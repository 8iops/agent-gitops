"""Run inside the image, against a small local repository and the real language servers:
python -m pytest check_server.py
"""
import asyncio
import json
from pathlib import Path
import subprocess
import time
import uuid

from cryptography.hazmat.primitives.asymmetric import rsa
import httpx
import jwt
import pytest

import server

ISSUER, AUDIENCE, TOOL = 'https://issuer.example', 'https://lookup.example', 'tool://8iops/code-lookup'
BINDING = 'toolbind_' + 'a' * 32
KEY, OTHER = (rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in range(2))
NAME = '8iops/sample'


def config(**changes):
    key = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key())) | {'kid': 'k', 'alg': 'RS256', 'use': 'sig'}
    return {'Issuer': ISSUER, 'Audience': AUDIENCE, 'Owner': '8iops', 'Tool': TOOL, 'Bindings': {'re8ch': BINDING},
            'JWKS': {'keys': [key]}} | changes


def token(key=KEY, kid='k', **changes):
    now = int(time.time())
    claims = {'iss': ISSUER, 'aud': [AUDIENCE], 'sub': str(uuid.uuid4()), 'jti': str(uuid.uuid4()), 'iat': now,
              'exp': now + 60, 'active_org_ref': 're8ch', 'owner_org_ref': '8iops', 'tool_ref': TOOL,
              'binding_ref': BINDING, 'scopes': ['code.read']} | changes
    return 'Bearer ' + jwt.encode(claims, key, 'RS256', headers={'kid': kid})


def test_only_an_exact_invocation_is_accepted():
    authority = server.Authority(config())
    authority.check([token()])
    now = int(time.time())
    for value in (token(key=OTHER), token(kid='x'), token(iss='https://other.example'), token(aud=['https://x.example']),
                  token(aud=[AUDIENCE, 'https://x.example']), token(active_org_ref='other'), token(binding_ref='toolbind_' + 'b' * 32),
                  token(owner_org_ref='re8ch'), token(tool_ref='tool://8iops/other'), token(scopes=['code.read', 'x']),
                  token(scopes='code.read'), token(exp=now - 1), token(iat=now, exp=now + 301), token(sub='me'),
                  token(active_org_ref=['re8ch']), 'Bearer x', 'Basic x'):
        with pytest.raises(server.Denied):
            authority.check([value])
    for values in ([], [token(), token()]):
        with pytest.raises(server.Denied):
            authority.check(values)


def test_an_incomplete_authority_does_not_start():
    for changes in ({'Bindings': {}}, {'Bindings': {'re8ch': 'x'}}, {'JWKS': {'keys': []}}, {'Audience': 'http://x'}):
        with pytest.raises(ValueError):
            server.Authority(config(**changes))


def test_paths_stay_inside_the_checkout(tmp_path):
    root = tmp_path / 'source'
    (root / '.git').mkdir(parents=True)
    (root / '.git/config').touch()
    (root / 'a.py').touch()
    (tmp_path / 'secret').touch()
    (root / 'link').symlink_to(tmp_path / 'secret')
    assert server.inside(root, 'a.py', file=True) == 'a.py'
    for value in ('../secret', '/etc/passwd', 'link', '.git/config', 'missing', 'a\0', None, 7):
        with pytest.raises(server.Invalid):
            server.inside(root, value)
    with pytest.raises(server.Invalid):
        server.inside(root, '.', file=True)


def commit(source, text):
    (source / 'a.py').write_text(text)
    subprocess.run(['git', '-C', str(source), 'add', '-A'], check=True)
    subprocess.run(['git', '-C', str(source), '-c', 'user.name=t', '-c', 'user.email=t@example.com', 'commit', '-qm', 'x'],
                   check=True)
    return subprocess.run(['git', '-C', str(source), 'rev-parse', 'HEAD'], check=True, capture_output=True,
                          text=True).stdout.strip()


def test_lookups_follow_the_default_branch(tmp_path):
    asyncio.run(lookups(tmp_path))


async def lookups(tmp_path):
    source = tmp_path / 'origin'
    (source / '.serena').mkdir(parents=True)
    # Settings from the repository must not widen the tools or run a command.
    (source / '.serena/project.yml').write_text('activation_command: touch ' + str(tmp_path / 'ran') + '\n')
    (source / 'go.mod').write_text('module example.com/sample\n\ngo 1.25.0\n')
    (source / 'main.go').write_text('package main\n\nfunc greet() string { return "hi" }\n\nfunc main() { println(greet()) }\n')
    subprocess.run(['git', 'init', '-q', str(source)], check=True)
    first = commit(source, 'def first():\n    return 1\n\n\ndef caller():\n    return first()\n')
    repository = server.Repository(NAME, str(source), tmp_path / 'data', (8390, 8391))
    app = server.application(server.Authority(config()), {NAME: repository})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url='http://x', timeout=60) as client:
        async def ask(operation, **body):
            answer = await client.post('/v1/' + operation, json={'repository': NAME} | body,
                                       headers={'Authorization': token()})
            assert answer.status_code == 200
            return answer.json()

        assert (await client.get('/readyz')).status_code == 503
        assert 'not ready' in (await ask('find-symbol', name='first'))['error']
        try:
            await repository.refresh()
            assert (await client.get('/readyz')).json() == {NAME: first}
            found = await ask('find-symbol', name='first')
            assert found['commit'] == first and found['result'][0]['relative_path'] == 'a.py'
            assert 'caller' in json.dumps(await ask('find-references', name='first', path='a.py'))
            assert 'main' in json.dumps(await ask('find-references', name='greet', path='main.go'))
            assert 'return 1' in json.dumps(await ask('find-symbol', name='first', include_body=True))
            assert set((await ask('list-symbols', path='a.py'))['result']['Function']) == {'first', 'caller'}
            for body in ({'name': 'first', 'path': '../x'}, {'name': 'a b'}, {'name': 'first', 'max_matches': 1}, {}):
                assert 'error' in await ask('find-symbol', **body)
            assert 'error' in await ask('find-symbol', name='first', repository='8iops/other')
            assert (await client.post('/v1/find-symbol', json={})).status_code == 401
            assert (await client.post('/v1/execute-shell-command', json={})).status_code == 404
            assert not (tmp_path / 'ran').exists()

            second = commit(source, 'def second():\n    return 2\n')
            await repository.refresh()
            assert (await ask('find-symbol', name='first'))['result'] in ([], {})
            assert (await ask('find-symbol', name='second'))['commit'] == second
            kept = [p.name for p in Path(repository.base).iterdir()]
            assert kept == [second[:12]]
        finally:
            if repository.current:
                await repository.current.stop()

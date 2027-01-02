"""Read-only symbol lookup for Catalog callers.

Three fixed operations reach a Serena process per repository over loopback. Each process serves one
checkout of one commit, and its tool list is closed to the three query tools, so a caller cannot reach
a shell, an edit or another path. When the default branch moves, a new process is warmed and swapped in.
"""
import asyncio
import contextlib
import json
import logging
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import signal
import sys
import time

import jwt
import yaml
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

log = logging.getLogger('code-lookup')
SCOPE = 'code.read'
LANGUAGES = ('python', 'go')
TOOLS = ('find_symbol', 'find_referencing_symbols', 'get_symbols_overview')
UUID = re.compile(r'[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}')
BINDING = re.compile(r'toolbind_[0-9a-f]{32}')
NAME = re.compile(r'/?[A-Za-z_*(][\w.*()]*(/[A-Za-z_*(][\w.*()]*)*(\[\d+\])?')
MAX_BODY = 8192
MAX_ANSWER = 200_000
CALL_SECONDS = 25  # The Catalog gives up after 30 seconds.
WARM_SECONDS = 600


class Denied(Exception):
    pass


class Invalid(ValueError):
    pass


class Authority:
    """Public pins for the Catalog's invocation tokens, the same checks as the 8i directory provider."""

    def __init__(self, config):
        self.issuer, self.audience = config['Issuer'], config['Audience']
        self.owner, self.tool = config['Owner'], config['Tool']
        self.bindings = config['Bindings']  # organization: binding
        self.keys = {k['kid']: jwt.PyJWK(k, algorithm='RS256').key for k in config['JWKS']['keys']}
        if (not self.keys or not self.bindings or len(self.keys) != len(config['JWKS']['keys'])
                or not self.audience.startswith('https://') or not self.issuer.startswith('https://')
                or any(not BINDING.fullmatch(b) for b in self.bindings.values())
                or any(k.key_size < 2048 for k in self.keys.values())):
            raise ValueError('invalid invocation authority')

    def check(self, values):
        if len(values) != 1 or not values[0].startswith('Bearer ') or len(values[0]) > 16384:
            raise Denied
        raw = values[0][7:]
        try:
            key = self.keys[jwt.get_unverified_header(raw)['kid']]
            claims = jwt.decode(raw, key, algorithms=['RS256'], issuer=self.issuer, audience=self.audience,
                                options={'require': ['exp', 'iat', 'iss', 'aud', 'sub', 'jti']})
        except (jwt.PyJWTError, KeyError, TypeError):
            raise Denied from None
        tenant = claims.get('active_org_ref')
        if (claims['aud'] not in (self.audience, [self.audience])
                or not isinstance(tenant, str) or tenant not in self.bindings
                or claims.get('binding_ref') != self.bindings[tenant]
                or claims.get('owner_org_ref') != self.owner or claims.get('tool_ref') != self.tool
                or claims.get('scopes') != [SCOPE] or claims['exp'] - claims['iat'] > 300
                or not UUID.fullmatch(str(claims['sub'])) or not UUID.fullmatch(str(claims['jti']))):
            raise Denied


def inside(root, value, *, file=False):
    """A repository path that exists in this checkout, without leaving it through .. or a link."""
    path = PurePosixPath(value) if isinstance(value, str) and len(value) <= 512 and '\0' not in value else None
    if path is None or path.is_absolute() or '..' in path.parts or '.git' in path.parts:
        raise Invalid('path must be a relative path inside the repository')
    target = (root / path).resolve()
    if not target.is_relative_to(root.resolve()) or not target.exists():
        raise Invalid('path does not exist at this commit')
    if file and not target.is_file():
        raise Invalid('path must be a file')
    return '' if path == PurePosixPath('.') else str(path)


def symbol(value):
    if not isinstance(value, str) or len(value) > 256 or not NAME.fullmatch(value):
        raise Invalid('name must be a symbol name such as run or Class/method')
    return value


def fields(body, required, optional=()):
    if not isinstance(body, dict) or not set(required) <= set(body) <= set(required) | set(optional):
        raise Invalid('unexpected or missing field')
    for key in ('include_body', 'substring'):
        if not isinstance(body.get(key, False), bool):
            raise Invalid(key + ' must be true or false')
    return body


def find_symbol(root, body):
    body = fields(body, ('repository', 'name'), ('path', 'include_body', 'substring'))
    return 'find_symbol', {'name_path_pattern': symbol(body['name']),
                           'relative_path': inside(root, body.get('path', '.')),
                           'include_body': body.get('include_body', False),
                           'substring_matching': body.get('substring', False), 'max_answer_chars': MAX_ANSWER}


def find_references(root, body):
    body = fields(body, ('repository', 'name', 'path'))
    return 'find_referencing_symbols', {'name_path': symbol(body['name']),
                                        'relative_path': inside(root, body['path'], file=True),
                                        'max_answer_chars': MAX_ANSWER}


def list_symbols(root, body):
    body = fields(body, ('repository', 'path'))
    return 'get_symbols_overview', {'relative_path': inside(root, body['path'], file=True),
                                    'max_answer_chars': MAX_ANSWER}


OPERATIONS = {'find-symbol': find_symbol, 'find-references': find_references, 'list-symbols': list_symbols}


async def run(*command, seconds=300, cwd=None):
    process = await asyncio.create_subprocess_exec(*command, cwd=cwd, stdout=asyncio.subprocess.PIPE,
                                                   stderr=asyncio.subprocess.PIPE, start_new_session=True)
    try:
        out, err = await asyncio.wait_for(process.communicate(), seconds)
    except BaseException:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        raise
    if process.returncode:
        raise RuntimeError(command[0] + ' failed: ' + err.decode(errors='replace')[-300:])
    return out.decode().strip()


class Checkout:
    """One commit of one repository and the process that answers for it."""

    def __init__(self, root, commit, port, home):
        self.root, self.commit, self.port, self.home = root, commit, port, home
        self.process, self.users, self.retired = None, 0, False

    def configure(self):
        shutil.rmtree(self.home, ignore_errors=True)
        self.home.mkdir(parents=True)
        # A repository must not bring its own Serena settings.
        shutil.rmtree(self.root / '.serena', ignore_errors=True)
        settings = {'language_backend': 'LSP', 'agent_interface': 'tools', 'web_dashboard': False,
                    'gui_log_window': False, 'fixed_tools': list(TOOLS), 'projects': [],
                    'project_serena_folder_location': str(self.home / 'project'),
                    'ls_specific_settings': {'python': {'ls_path': shutil.which('pyright-langserver')}}}
        (self.home / 'serena_config.yml').write_text(yaml.safe_dump(settings))
        (self.home / 'project').mkdir()
        (self.home / 'project/project.yml').write_text(yaml.safe_dump({
            'project_name': self.root.parent.name, 'language_servers': list(LANGUAGES), 'encoding': 'utf-8',
            'read_only': True, 'ignore_all_files_in_gitignore': True}))

    async def start(self):
        self.configure()
        environment = {k: v for k, v in os.environ.items() if k != 'CODE_LOOKUP_AUTHORITY'}
        environment |= {'SERENA_HOME': str(self.home), 'SERENA_USAGE_REPORTING': 'false', 'CGO_ENABLED': '0'}
        self.process = await asyncio.create_subprocess_exec(
            'serena', 'start-mcp-server', '--transport', 'streamable-http', '--host', '127.0.0.1',
            '--port', str(self.port), '--project', str(self.root), '--context', 'agent',
            '--enable-web-dashboard', 'false', env=environment, start_new_session=True,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        deadline = time.monotonic() + WARM_SECONDS
        while True:
            if self.process.returncode is not None:
                raise RuntimeError('language server process exited')
            try:
                async with self.session() as session:
                    names = {t.name for t in (await session.list_tools()).tools}
                break
            except Exception:
                if time.monotonic() > deadline:
                    raise RuntimeError('language server process did not answer') from None
                await asyncio.sleep(1)
        if names != set(TOOLS):
            raise RuntimeError('unexpected tools: ' + ', '.join(sorted(names)))
        # The first query of each language loads its index, which takes longer than a caller waits.
        for suffix in ('.py', '.go'):
            sample = next((p for p in sorted(self.root.rglob('*' + suffix)) if '.git' not in p.parts), None)
            if sample:
                await self.call('get_symbols_overview', {'relative_path': str(sample.relative_to(self.root))},
                                WARM_SECONDS)
        await self.call('find_symbol', {'name_path_pattern': 'main', 'max_answer_chars': MAX_ANSWER}, WARM_SECONDS)

    @contextlib.asynccontextmanager
    async def session(self):
        async with streamable_http_client(f'http://127.0.0.1:{self.port}/mcp') as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                await session.initialize()
                yield session

    async def call(self, tool, arguments, seconds=CALL_SECONDS):
        async with asyncio.timeout(seconds):
            async with self.session() as session:
                result = await session.call_tool(tool, arguments)
        text = ''.join(getattr(c, 'text', '') for c in result.content)
        if result.is_error:
            raise Invalid(text[:300])
        return text

    async def stop(self):
        if self.process:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(self.process.pid, signal.SIGKILL)
            await self.process.wait()
        shutil.rmtree(self.root.parent, ignore_errors=True)


class Repository:
    def __init__(self, name, url, base, ports):
        self.name, self.url, self.base, self.ports = name, url, base / name.replace('/', '--'), ports
        self.current, self.turn, self.slots = None, 0, asyncio.Semaphore(4)

    async def refresh(self):
        line = await run('git', 'ls-remote', self.url, 'HEAD', seconds=60)
        commit = line.split()[0] if line else ''
        if not re.fullmatch(r'[a-f0-9]{40}', commit):
            raise RuntimeError('no default branch')
        alive = self.current and self.current.process.returncode is None
        if alive and self.current.commit == commit:
            return
        self.turn += 1
        root = self.base / commit[:12] / 'source'
        shutil.rmtree(root.parent, ignore_errors=True)
        root.mkdir(parents=True)
        await run('git', 'init', '-q', str(root))
        await run('git', '-C', str(root), 'fetch', '-q', '--depth=1', self.url, commit)
        await run('git', '-C', str(root), 'checkout', '-q', '--detach', commit)
        fresh = Checkout(root, commit, self.ports[self.turn % 2], root.parent / 'serena')
        try:
            await fresh.start()
        except BaseException:
            await fresh.stop()
            raise
        old, self.current = self.current, fresh
        log.info('%s now answers from %s', self.name, commit)
        if old:
            old.retired = True
            for _ in range(CALL_SECONDS * 2):
                if not old.users:
                    break
                await asyncio.sleep(1)
            await old.stop()

    async def follow(self, interval):
        while True:
            try:
                await self.refresh()
                wait = interval
            except Exception as error:
                log.warning('%s was not refreshed: %s', self.name, error)
                wait = min(60, interval)
            await asyncio.sleep(wait)

    async def answer(self, operation, body):
        checkout = self.current
        if checkout is None or checkout.process.returncode is not None:
            raise TimeoutError
        checkout.users += 1
        try:
            tool, arguments = OPERATIONS[operation](checkout.root, body)
            async with asyncio.timeout(CALL_SECONDS):
                async with self.slots:
                    text = await checkout.call(tool, arguments)
        finally:
            checkout.users -= 1
        try:
            result = json.loads(text)
        except ValueError:
            result = text
        return {'repository': self.name, 'commit': checkout.commit, 'result': result}


def application(authority, repositories, interval=600):
    def reply(status, value):
        return JSONResponse(value, status, headers={'Cache-Control': 'no-store'})

    async def operate(request):
        try:
            authority.check(request.headers.getlist('authorization'))
        except Denied:
            return reply(401, {'error': 'invocation rejected'})
        raw = b''
        async for part in request.stream():
            raw += part
            if len(raw) > MAX_BODY:
                return reply(413, {'error': 'request is too large'})
        try:
            body = json.loads(raw)
            repository = repositories.get(body.get('repository')) if isinstance(body, dict) else None
            if repository is None:
                raise Invalid('repository must be one of ' + ', '.join(repositories))
            value = await repository.answer(request.path_params['operation'], body)
        except Invalid as error:
            # The Catalog hides the body of a failed response, so a correctable mistake is an answer.
            return reply(200, {'error': str(error)})
        except (ValueError, RecursionError):
            return reply(400, {'error': 'JSON object required'})
        except TimeoutError:
            return reply(200, {'error': 'the index is not ready or the query took too long; try a narrower path'})
        except Exception as error:
            log.warning('query failed: %s', type(error).__name__)
            return reply(502, {'error': 'lookup failed'})
        return reply(200, value)

    async def operation(request):
        if request.path_params['operation'] not in OPERATIONS:
            return reply(404, {'error': 'unknown operation'})
        return await operate(request)

    async def live(_):
        return reply(200, {'ok': True})

    async def ready(_):
        commits = {n: r.current.commit for n, r in repositories.items()
                   if r.current and r.current.process.returncode is None}
        return reply(200 if commits else 503, commits)

    @contextlib.asynccontextmanager
    async def lifespan(_):
        tasks = [asyncio.create_task(r.follow(interval)) for r in repositories.values()]
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            for r in repositories.values():
                if r.current:
                    await r.current.stop()

    return Starlette(lifespan=lifespan, routes=[
        Route('/livez', live), Route('/readyz', ready),
        Route('/v1/{operation}', operation, methods=['POST'])])


def main():
    import uvicorn
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s', stream=sys.stdout)
    for name in ('httpx', 'httpx2', 'mcp'):
        logging.getLogger(name).setLevel(logging.WARNING)
    names = [n for n in os.environ['CODE_LOOKUP_REPOSITORIES'].split(',') if n]
    if not names or any(not re.fullmatch(r'[a-z0-9-]+/[a-z0-9-]+', n) for n in names):
        raise SystemExit('invalid repositories')
    base = Path(os.environ.get('CODE_LOOKUP_DATA', '/data'))
    repositories = {n: Repository(n, f'https://github.com/{n}.git', base, (8200 + 2 * i, 8201 + 2 * i))
                    for i, n in enumerate(names)}
    uvicorn.run(application(Authority(json.loads(os.environ['CODE_LOOKUP_AUTHORITY'])), repositories),
                host='0.0.0.0', port=8080, access_log=False, server_header=False)


if __name__ == '__main__':
    main()

"""One official model runtime in a guest-only loopback network namespace."""
import fcntl
import os
from pathlib import Path
import signal
import socket
import socketserver
import stat
import struct
import subprocess
import sys
import threading

from private_relay import PATHS, listener, root_directory

PORTS = {8766: PATHS['mcp'], 8767: PATHS['model']}
if os.getenv('AGENT_TOWN_AGENT_REF', '').startswith('town-test-'):
    PORTS[8768] = '/root/.re8ch/relay/github.sock'
CODE = Path('/opt/agent-town')
HOME = Path('/state/aurora')


def no_ipv4_routes(text):
    # The guest kernel can expose an entirely empty table before loopback is
    # raised; other kernels include only the conventional header.
    rows = [line.split() for line in text.splitlines() if line.strip()]
    return not rows or (len(rows) == 1 and rows[0][:2] == ['Iface', 'Destination'])


def check_socket(path):
    info = os.lstat(path)
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o600:
        raise ValueError('root-only fixed relay socket required')


def forward_handler(path):
    if path not in PORTS.values(): raise ValueError('fixed private relay required')
    class Forward(socketserver.BaseRequestHandler):
        def handle(self):
            check_socket(path)
            with socket.socket(socket.AF_UNIX) as upstream:
                upstream.connect(path)
                def copy(source, target):
                    try:
                        while True:
                            block = source.recv(65536)
                            if not block: break
                            target.sendall(block)
                    except OSError: pass
                    try: target.shutdown(socket.SHUT_WR)
                    except OSError: pass
                thread = threading.Thread(target=copy, args=(self.request, upstream), daemon=True)
                thread.start(); copy(upstream, self.request); thread.join(timeout=2)
    return Forward


class Bridge(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = True
    allow_reuse_address = False


def child_environment(event_fd):
    allowed = {'AGENT_TOWN_TENANT_ONLY', 'AGENT_TOWN_COLLEAGUE_EXPIRES_AT', 'AGENT_TOWN_AGENT_REF', 'AGENT_TOWN_MODEL', 'AGENT_TOWN_MODEL_ROUTE'}
    env = {k: v for k, v in os.environ.items() if k in allowed}
    if not env.get('AGENT_TOWN_COLLEAGUE_EXPIRES_AT'):
        raise ValueError('bounded inference cutoff required')
    env.update({'PATH':'/opt/codex-cli-0.174.0/bin:/opt/codex-cli-0.174.0/codex-path:/usr/bin:/bin', 'HOME':str(HOME),
        'CODEX_HOME':str(HOME), 'PYTHONDONTWRITEBYTECODE':'1', 'PYTHONNOUSERSITE':'1',
        'AGENT_TOWN_ISOLATED_GUEST':'1','AGENT_TOWN_DRIVER_HOME':'/root/.re8ch/driver', 'AGENT_TOWN_EVENT_SOCKET_FD':str(event_fd),
        'AGENT_TOWN_RE8CH_MCP_URL':'http://127.0.0.1:8766/mcp',
        'OPENAI_BASE_URL':'http://127.0.0.1:8767/v1', 'OPENAI_API_KEY':'local-relay-placeholder',
        'CODEX_APP_SERVER':'/opt/codex-cli-0.174.0/bin/codex', 'AGENT_TOWN_OFFICIAL_ENTRYPOINT':'npm-cli'})
    return env


def net_child():
    if os.readlink('/proc/self/ns/net') == os.environ['AGENT_TOWN_PARENT_NETNS']:
        raise ValueError('model must not share the envd network namespace')
    # A fresh netns has no external interface or route. Raise only loopback.
    interfaces = {line.split(':')[0].strip() for line in Path('/proc/net/dev').read_text().splitlines()[2:]}
    if not interfaces <= {'lo', 'sit0'} or not no_ipv4_routes(Path('/proc/net/route').read_text()):
        raise ValueError('isolated loopback-only namespace required')
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as control:
        value = fcntl.ioctl(control, 0x8913, struct.pack('16sH14x', b'lo', 0))
        flags = struct.unpack('16sH14x', value)[1]
        fcntl.ioctl(control, 0x8914, struct.pack('16sH14x', b'lo', flags | 1))
    event_fd = int(os.environ['AGENT_TOWN_EVENT_SOCKET_FD'])
    bridges = [Bridge(('127.0.0.1', port), forward_handler(path)) for port, path in PORTS.items()]
    for bridge in bridges: threading.Thread(target=bridge.serve_forever, daemon=True).start()
    command = ['/usr/bin/setpriv','--bounding-set=-all,+setpcap,+setuid,+setgid,+dac_read_search','--no-new-privs',
        '/usr/bin/python3','-s',str(CODE/'bridge.py')]
    process = subprocess.Popen(command, env=child_environment(event_fd), pass_fds=(event_fd,), cwd=HOME, start_new_session=True)
    signal.signal(signal.SIGTERM, lambda *_: process.terminate())
    signal.signal(signal.SIGINT, lambda *_: process.terminate())
    try: return process.wait()
    finally:
        try: os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError: pass
        for bridge in bridges: bridge.shutdown(); bridge.server_close()


def main():
    if os.geteuid() != 0: raise ValueError('trusted guest supervisor required')
    if sys.argv[1:] == ['--net-child']: return net_child()
    if sys.argv[1:]: raise ValueError('no caller-selected command or namespace')
    root_directory()
    for path in PORTS.values(): check_socket(path)
    for path in (CODE, HOME):
        info = path.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != (0 if path == CODE else 10001) or (path == HOME and stat.S_IMODE(info.st_mode) != 0o700) or (path == CODE and stat.S_IMODE(info.st_mode) & 0o022):
            raise ValueError('fixed trusted code and isolated model home required')
    lock = os.open('/root/.re8ch/isolated-runtime.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    info = os.fstat(lock)
    if info.st_uid != 0 or not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600:
        raise ValueError('private runtime lock differs')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    driver = Path('/root/.re8ch/driver')
    if not driver.exists(): driver.mkdir(mode=0o700)
    info = driver.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o700: raise ValueError('private trusted driver state required')
    event = listener('event')
    env = child_environment(event.fileno())
    env['HOME'] = '/root'
    env['AGENT_TOWN_PARENT_NETNS'] = os.readlink('/proc/self/ns/net')
    env['AGENT_TOWN_EVENT_SOCKET_FD'] = str(event.fileno())
    with event:
        process = subprocess.Popen(['/usr/bin/unshare','--net','/usr/bin/python3','-s',str(Path(__file__).resolve()),'--net-child'],
            env=env, pass_fds=(event.fileno(),lock))
        signal.signal(signal.SIGTERM, lambda *_: process.terminate())
        signal.signal(signal.SIGINT, lambda *_: process.terminate())
        try: return process.wait()
        finally:
            if process.poll() is None:
                process.terminate(); process.wait(timeout=10)


if __name__ == '__main__':
    try: sys.exit(main())
    except Exception:
        print('isolated runtime admission unavailable', file=sys.stderr); sys.exit(1)

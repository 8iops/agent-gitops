"""Execute the release gate: refuse partial, mislabeled or changed native assets."""
import hashlib
import os
import subprocess
import sys
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/'operations/product/check_cli_distribution.py'

@pytest.fixture
def assets(tmp_path):
    root=tmp_path/'dist';root.mkdir()
    for platform,machine in [('linux-amd64',62),('linux-arm64',183),('macos-arm64',0x0100000C)]:
        body=bytearray(64)
        if platform.startswith('linux'):
            body[:6]=b'\x7fELF\x02\x01';body[18:20]=machine.to_bytes(2,'little')
        else:
            body[:4]=b'\xcf\xfa\xed\xfe';body[4:8]=machine.to_bytes(4,'little')
        name='eighti-'+platform;(root/name).write_bytes(body)
        (root/(name+'.sha256')).write_bytes((hashlib.sha256(body).hexdigest()+'  '+name+'\n').encode())
    return root

def gate(root,optimize=False):
    env=dict(os.environ)
    if optimize:env['PYTHONOPTIMIZE']='1'
    return subprocess.run([sys.executable,str(SCRIPT),'--directory',str(root)],env=env,capture_output=True).returncode

def test_complete_native_release_accepts_exact_headers_and_checksums(assets):
    assert gate(assets)==0 and gate(assets,True)==0

@pytest.mark.parametrize('mutation',['missing','extra','checksum','crlf','architecture','symlink'])
@pytest.mark.parametrize('optimize',[False,True])
def test_native_release_rejects_partial_mislabeled_or_changed_bytes(assets,mutation,optimize):
    p=assets/'eighti-linux-arm64'
    if mutation=='missing':p.unlink()
    elif mutation=='extra':(assets/'unexpected').write_text('extra')
    elif mutation=='checksum':p.write_bytes(p.read_bytes()+b'changed')
    elif mutation=='crlf':
        q=assets/'eighti-linux-arm64.sha256';q.write_bytes(q.read_bytes().replace(b'\n',b'\r\n'))
    elif mutation=='architecture':
        p.write_bytes((assets/'eighti-linux-amd64').read_bytes());(assets/'eighti-linux-arm64.sha256').write_bytes((hashlib.sha256(p.read_bytes()).hexdigest()+'  '+p.name+'\n').encode())
    else:
        p.unlink();p.symlink_to(assets/'eighti-linux-amd64')
    assert gate(assets,optimize)!=0

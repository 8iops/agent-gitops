"""Exercise renewal, idempotency and failed-reload rollback with real OpenSSL."""
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).with_name('renew-ca.sh')

class RenewalTests(unittest.TestCase):
    def test_private_key_stays_same_and_failure_rolls_back(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); ca = root / 'ca'; ca.mkdir(); binaries = root / 'bin'; binaries.mkdir()
            lua = root / 'cert_signer.lua'; lua.write_text('reviewed signer fixture\n')
            (binaries / 'stat').write_text('#!/bin/sh\ncase "$*" in *%T*) echo tmpfs;; *) echo 600;; esac\n')
            (binaries / 'readlink').write_text('#!/bin/sh\necho /dev/shm/re8ch-egress-ca\n')
            nginx = binaries / 'nginx'; nginx.write_text('#!/bin/sh\nexit 0\n')
            for path in binaries.iterdir(): path.chmod(0o755)
            subprocess.run(['openssl','req','-x509','-newkey','ec','-pkeyopt','ec_paramgen_curve:prime256v1','-nodes','-days','1','-subj','/CN=RE8CH bounded sandbox egress bootstrap','-keyout',str(ca/'cube-root-ca.key'),'-out',str(ca/'cube-root-ca.crt')],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            key = (ca/'cube-root-ca.key').read_bytes(); original = (ca/'cube-root-ca.crt').read_bytes()
            script = SCRIPT.read_text().replace('ca=/etc/cube/ca',f'ca={ca}').replace('lua=/usr/local/openresty/nginx/lua/cert_signer.lua',f'lua={lua}').replace('nginx=/usr/local/openresty/nginx/sbin/nginx',f'nginx={nginx}')
            # Fixture represents an already upgraded signer; expiry/reload paths
            # execute unchanged, including actual OpenSSL and key continuity.
            fixture_hash = hashlib.sha256(lua.read_bytes()).hexdigest()
            script = script.replace('c2349a85219a8bfab92a44d39dd6522eef14a91b849376ad53d5d6a723b1b522',fixture_hash)
            env = dict(os.environ,PATH=str(binaries)+os.pathsep+os.environ['PATH'])
            def run(): return subprocess.run(['bash','-c',script],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            # Failed native validation restores the exact previous public root.
            nginx.write_text('#!/bin/sh\nexit 1\n'); self.assertNotEqual(run().returncode,0)
            self.assertEqual((ca/'cube-root-ca.crt').read_bytes(),original)
            self.assertEqual((ca/'cube-root-ca.key').read_bytes(),key)
            self.assertFalse((ca/'maintenance.lock').exists())
            nginx.write_text('#!/bin/sh\nexit 0\n'); result=run(); self.assertEqual(result.returncode,0,result.stderr)
            renewed=(ca/'cube-root-ca.crt').read_bytes(); self.assertNotEqual(renewed,original)
            self.assertEqual((ca/'cube-root-ca.key').read_bytes(),key)
            self.assertEqual(run().returncode,0)
            self.assertEqual((ca/'cube-root-ca.crt').read_bytes(),renewed)
            self.assertNotIn(b'PRIVATE KEY',result.stdout+result.stderr)

if __name__ == '__main__': unittest.main()

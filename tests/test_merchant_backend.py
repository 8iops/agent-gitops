from pathlib import Path
import sys
import base64
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'operations/merchant-backend'))
from render import render


class MerchantBackends(unittest.TestCase):
    def test_isolation(self):
        pair = list(render('00000000-0000-0000-0000-000000000001',
                           base64.b64encode(bytes([4])+bytes(64)).decode(),
                           'ghcr.io/8iops/merchant-mcp@sha256:'+'1'*64,
                           'ghcr.io/8iops/merchant-stagehand@sha256:'+'2'*64))
        self.assertEqual(len(pair), 2)
        for doc, slot, entry in zip(pair, 'ab', ['70a230eea603701676e42dd8','b0541a1dc6585839077440df']):
            self.assertEqual(doc['metadata']['namespace'], 're8ch-default')
            pod = doc['spec']['template']['spec']
            self.assertFalse(pod['automountServiceAccountToken'])
            mounts = {c['name']:{v['name'] for v in c['volumeMounts']} for c in pod['containers']}
            self.assertEqual(mounts, {'steel':{'profile','shm'},'console':{'ui','dispatch'},
                                      'merchant-mcp':{'dispatch','tls'}})
            volumes = {v['name']:v for v in pod['volumes']}
            self.assertEqual(volumes['profile']['persistentVolumeClaim']['claimName'], 'merchant-'+slot)
            self.assertEqual(volumes['tls']['secret']['secretName'], 'merchant-mcp-'+slot+'-tls')
            self.assertNotIn('LITELLM', str(pod))
            self.assertNotIn('ghcr-re8ch', str(pod))
            self.assertNotIn('ghcr.io/re8ch/', str(pod))
            self.assertIn('https://re8ch-catalog-'+entry+'.apps.re8ch.com', str(pod))

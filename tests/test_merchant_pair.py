from pathlib import Path
import unittest
import yaml


class MerchantPair(unittest.TestCase):
    def test_existing_pair_only(self):
        root = Path(__file__).resolve().parents[1]
        name = 'agent-runtime-exact-merchant-pair'
        contract = yaml.safe_load((root / 'contracts' / (name + '.yaml')).read_text())
        auth = contract['spec']['authorization']
        self.assertTrue(auth['requireExisting'])
        self.assertFalse(contract['spec']['lifecycle']['prune'])
        self.assertEqual(auth['resources'], ['apps/Deployment'])
        docs = list(yaml.safe_load_all((root / 'releases' / name / 'resources.yaml').read_text()))
        self.assertEqual([d['metadata']['name'] for d in docs], ['merchant-a', 'merchant-b'])
        self.assertEqual(auth['forceConflictObjects'], [
            'apps/Deployment/ai-operations/' + d['metadata']['name'] for d in docs])
        for d in docs:
            pod = d['spec']['template']['spec']
            self.assertEqual(pod['imagePullSecrets'], [{'name': 'ghcr-re8ch'}])
            self.assertEqual([v['persistentVolumeClaim']['claimName'] for v in pod['volumes']
                              if 'persistentVolumeClaim' in v], [d['metadata']['name']])
            console = next(c for c in pod['containers'] if c['name'] == 'console')
            key = next(e for e in console['env'] if e['name'] == 'LITELLM_API_KEY')
            self.assertEqual(key['valueFrom']['secretKeyRef'], {
                'name': 'merchant-retired-5967-no-input', 'key': 'disabled', 'optional': True})

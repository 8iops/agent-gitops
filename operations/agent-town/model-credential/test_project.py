"""Fixed target, no-read response, identity and leak rejection checks."""
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch

SPEC=importlib.util.spec_from_file_location('model_credential_project',Path(__file__).with_name('project.py'))
MODULE=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(MODULE)

class Response:
    status=200
    def __init__(self, payload=None): self.payload=payload
    def __enter__(self): return self
    def __exit__(self,*args): return False
    def read(self,*args):
        if self.payload is None: raise AssertionError('Secret response must not be read')
        return self.payload

class ProjectionTests(unittest.TestCase):
    def environment(self):
        return {'GITHUB_REF':'refs/heads/main','GITHUB_WORKFLOW_REF':MODULE.WORKFLOW,'AGENT_TOWN_COLLEAGUE_API_KEY':'sk-fixture-colleague-value-123456','KUBE_API_CA_PEM':'fixture-ca','ACTIONS_ID_TOKEN_REQUEST_URL':'https://oidc.actions.githubusercontent.com/fixture?existing=true','ACTIONS_ID_TOKEN_REQUEST_TOKEN':'fixture-request-token'}
    def test_fixed_patch_no_secret_response_or_receipt_material(self):
        calls=[]
        def opener(request,**kwargs):
            calls.append(request)
            return Response(json.dumps({'value':'fixture-jwt'}).encode()) if len(calls)==1 else Response()
        with patch.object(MODULE.ssl,'create_default_context',return_value=object()): result=MODULE.project(self.environment(),opener)
        self.assertEqual(len(calls),2); self.assertEqual(calls[1].full_url,MODULE.TARGET)
        self.assertEqual(calls[1].method,'PATCH')
        self.assertEqual(json.loads(calls[1].data),{'stringData':{'api-key':self.environment()['AGENT_TOWN_COLLEAGUE_API_KEY']}})
        self.assertNotIn('sk-',json.dumps(result));self.assertNotIn('fixture-jwt',json.dumps(result))
    def test_identity_and_key_fail_before_network(self):
        for field,value in [('GITHUB_REF','refs/heads/other'),('GITHUB_WORKFLOW_REF','other'),('AGENT_TOWN_COLLEAGUE_API_KEY','sk-value\n'),('KUBE_API_CA_PEM','')]:
            env=self.environment();env[field]=value
            with self.subTest(field=field),self.assertRaises(ValueError): MODULE.project(env,lambda *a,**k:self.fail('network contacted'))
    def test_redirect_is_never_followed(self):
        request=MODULE.Request(MODULE.TARGET)
        with self.assertRaises(MODULE.HTTPError): MODULE.NoRedirect().redirect_request(request,None,302,'redirect',{},'https://other.invalid')

if __name__=='__main__':unittest.main()

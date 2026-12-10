"""Fixed target, no-read response, identity and leak rejection checks."""
import importlib.util
import base64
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
        for field,value in [('GITHUB_REF','refs/heads/other'),('GITHUB_WORKFLOW_REF','other'),('AGENT_TOWN_COLLEAGUE_API_KEY','sk-value\n')]:
            env=self.environment();env[field]=value
            with self.subTest(field=field),self.assertRaises(ValueError): MODULE.project(env,lambda *a,**k:self.fail('network contacted'))
    def test_redirect_is_never_followed(self):
        request=MODULE.Request(MODULE.TARGET)
        with self.assertRaises(MODULE.HTTPError): MODULE.NoRedirect().redirect_request(request,None,302,'redirect',{},'https://other.invalid')
    def test_http_rejection_identifies_stage_without_material(self):
        private='fixture-private-material-must-not-escape'
        for failing_stage in (1,2):
            calls=[]
            def opener(request,**kwargs):
                calls.append(request)
                if len(calls)==failing_stage:
                    raise MODULE.HTTPError(request.full_url,401,private,{'Authorization':private},None)
                return Response(json.dumps({'value':'fixture-jwt'}).encode())
            with self.subTest(stage=failing_stage),patch.object(MODULE.ssl,'create_default_context',return_value=object()):
                with self.assertRaises(MODULE.ProjectionHTTPError) as raised:
                    MODULE.project(self.environment(),opener)
                evidence=raised.exception.evidence()
                self.assertEqual(evidence['stage'],'github-oidc' if failing_stage==1 else 'kubernetes-secret-patch')
                self.assertEqual(evidence['status'],401)
                self.assertNotIn(private,json.dumps(evidence))
                self.assertNotIn('fixture-jwt',json.dumps(evidence))
                self.assertNotIn('sk-',json.dumps(evidence))
    def test_exact_immutable_subject_is_required_without_weakening_other_claims(self):
        claims={'aud':MODULE.AUDIENCE,'repository_visibility':'public','repository_id':'1435935941',
            'repository_owner_id':'334604670','repository':'8iops/agent-gitops','iss':'https://token.actions.githubusercontent.com',
            'ref':'refs/heads/main','runner_environment':'github-hosted','workflow_ref':MODULE.WORKFLOW,
            'environment':'re8ch-agent-town','sub':'repo:8iops@334604670/agent-gitops@1435935941:environment:re8ch-agent-town',
            'event_name':'workflow_dispatch'}
        def token(value):
            return 'fixture.'+base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip('=')+'.fixture'
        self.assertTrue(all(MODULE.claim_checks(token(claims)).values()))
        for field in claims:
            bad={**claims,field:'wrong'}
            evidence=MODULE.claim_checks(token(bad))
            self.assertFalse(evidence[field])
            self.assertEqual(sum(evidence.values()),len(claims)-1)
        claims['sub']='repo:8iops/agent-gitops:environment:re8ch-agent-town'
        self.assertFalse(MODULE.claim_checks(token(claims))['sub'])
    def test_claim_evidence_is_boolean_and_not_authorization(self):
        claims={'aud':MODULE.AUDIENCE,'sub':'fixture-unexpected-private-subject','environment':'re8ch-agent-town'}
        payload=base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip('=')
        checks=MODULE.claim_checks('fixture.'+payload+'.not-a-signature')
        self.assertIs(checks['aud'],True);self.assertIs(checks['environment'],True);self.assertIs(checks['sub'],False)
        self.assertTrue(all(type(value) is bool for value in checks.values()))
        self.assertNotIn(claims['sub'],json.dumps(checks))
        self.assertEqual(MODULE.claim_checks('invalid'),{'payloadDecoded':False})

if __name__=='__main__':unittest.main()

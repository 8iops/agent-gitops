import base64
import datetime as dt
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

REPO=Path(__file__).resolve().parents[1]
SPEC=importlib.util.spec_from_file_location('event_transport',REPO/'runtime/agent-town/event_transport.py')
t=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(t)


class PureBoundary(unittest.TestCase):
 def test_tenant_proof_requires_both_tools(self):
  ids=dict(runtimeUID='fixture',userId='one')
  result=dict(readStatus='succeeded',organizationMatched=True,negativeAuthRejected=True)
  for name in ['town-test-courier','town-test-host','town-test-scout']:
   self.assertEqual(t.probe_scope(dict(ids,agentRef=name),ids),name)
   with self.assertRaises(t.Rejected):t.checked_probe(result,name)
   t.checked_probe(dict(result,sharedTools='mail_query+fetch_issue'),name)
  with self.assertRaises(t.Rejected):t.probe_scope(dict(ids,agentRef='town-test-extra'),ids)
  with self.assertRaises(t.Rejected):t.probe_scope(dict(ids,agentRef='town-test-host',userId='two'),ids)
  self.assertEqual(t.probe_scope(dict(ids,agentRef='centurion-aurora'),ids),'')
  scope=t.probe_scope(dict(ids,agentRef='centurion-pulsar',tenantOnly=True),ids)
  self.assertEqual(scope,'centurion-pulsar')
  t.checked_probe(dict(readStatus='succeeded',organizationMatched=True,negativeAuthRejected=True),scope)
  with self.assertRaises(t.Rejected):t.probe_scope(dict(ids,agentRef='centurion-pulsar',tenantOnly=False),ids)
 def test_usage_cannot_embed_text_or_credential_fields(self):
  self.assertEqual(t.usage({'total':{'inputTokens':3},'modelContextWindow':None}),{'total':{'inputTokens':3},'modelContextWindow':None})
  for value in ('private-text',{'x':'private-text'},{'x':-1},{'x':float('inf')}):
   with self.assertRaises(t.Rejected):t.usage(value)
 def test_source_environment_has_no_credentials_or_proxy(self):
  with mock.patch.dict(os.environ,{'OPENAI_API_KEY':'must-not-inherit','IDENTITY_SERVICE_KEY':'must-not-inherit','HTTP_PROXY':'must-not-inherit'}):
   e=t.worker_env();self.assertNotIn('must-not-inherit',e.values());self.assertEqual(e['GIT_CONFIG_GLOBAL'],'/dev/null');self.assertEqual(e['GIT_ALLOW_PROTOCOL'],'file')
 def test_source_launcher_and_worker_drop_authority_before_git(self):
  s=(REPO/'runtime/agent-town/event_transport.py').read_text()
  for text in ('os.memfd_create','F_SEAL_WRITE','F_SEAL_GROW','F_SEAL_SHRINK','F_SEAL_SEAL',"'/usr/bin/unshare','--net'",'--reuid=10001','--no-new-privs','CapBnd','os.O_NOFOLLOW','GIT_CONFIG_NOSYSTEM'):
   self.assertIn(text,s)
  self.assertNotIn('shell=True',s)


@unittest.skipUnless(os.geteuid()==0,'real private sink requires Linux root fixture')
class PrivateEvent(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)/'.re8ch';self.root.mkdir(mode=0o700)
  self.patch=mock.patch.object(t,'ROOT',self.root);self.patch.start()
  self.now=dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
  self.event='codex-'+'a'*40;self.key=t.sha(self.event.encode());self.dir=self.root/'events'/self.key;self.dir.mkdir(mode=0o700,parents=True);(self.root/'events').chmod(0o700)
  self.uid='10000000-0000-4000-8000-000000000001';self.user='20000000-0000-4000-8000-000000000002';self.auth='30000000-0000-4000-8000-000000000003';self.sid='40000000-0000-4000-8000-000000000004'
  self.e=dict(event_id=self.event,source_repository='re8ch/service-backend',source_revision='b'*40,source_url='https://github.com/re8ch/service-backend/issues/4281',task_title='Fixture',task_context='Untrusted public summary',task_ref='fixture-task')
  raw=json.dumps(self.e).encode();self.bundle=b'# v2 git bundle\npublic fixture bytes\n'
  self.m=dict(schemaVersion=1,providerContract='re8ch-managed-event-v1',eventId=self.event,eventSHA=self.key,envelopeSHA=t.sha(raw),bundleSHA=t.sha(self.bundle),sourceRepository=self.e['source_repository'],sourceRevision='b'*40,shallowBoundary='b'*40,taskRef='fixture-task',claimRevision=7,authorizationId=self.auth,runtimeUID=self.uid,userId=self.user,providerSandboxId='fixture-provider',custodyRef='credential://agent-session/'+self.uid,sessionId=self.sid,runtimeGeneration='1',expiresAt=(self.now+dt.timedelta(minutes=10)).isoformat())
  self.write(self.dir/'envelope.json',raw);self.write(self.dir/'manifest.json',json.dumps(self.m).encode());self.write(self.dir/'bundle.git',self.bundle);self.session()
 def tearDown(self):self.patch.stop();self.temp.cleanup()
 def write(self,path,raw):path.write_bytes(raw);path.chmod(0o600)
 def session(self,sid=None):
  expiry=self.now+dt.timedelta(minutes=20)
  claims=dict(iss='https://db-rw.re8ch.com/auth/v1',aud='authenticated',role='authenticated',sub=self.user,session_id=sid or self.sid,exp=int(expiry.timestamp()))
  token='fixture.'+base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip('=')+'.unused'
  value=dict(runtimeUID=self.uid,userId=self.user,organizationRef='re8ch',custodyRef=self.m['custodyRef'],expiresAt=expiry.isoformat(),session={'access_token':token},managedScope={k:self.m[k] for k in ('authorizationId','runtimeUID','userId','providerSandboxId','custodyRef')},managedRuntimeGeneration='1')
  self.write(self.root/'session.json',json.dumps(value).encode())
 def opened(self):return t.load(self.key)
 def test_manifest_and_session_bind_complete_scope_and_allow_normal_refresh(self):
  root,fd,m,e,_=self.opened()
  try:
   t.session(root,m,True);self.session('50000000-0000-4000-8000-000000000005');t.session(root,m,True)
   m['authorizationId']='60000000-0000-4000-8000-000000000006'
   with self.assertRaises(t.Rejected):t.session(root,m)
  finally:os.close(root);os.close(fd)
 def test_cutoff_stops_start_but_not_identity_or_result_inspection(self):
  root,fd,m,e,_=self.opened();m['expiresAt']=(self.now-dt.timedelta(seconds=1)).isoformat()
  try:
   t.session(root,m)
   with self.assertRaises(t.Rejected):t.session(root,m,True)
  finally:os.close(root);os.close(fd)
 def test_tombstone_and_pending_refuse_authorization(self):
  root,fd,m,e,_=self.opened()
  try:
   for name in ('managed-revoked-'+t.sha(self.auth.encode()),'session.managed-pending','managed-session.lock'):
    self.write(self.root/name,b'fixture')
    with self.assertRaises(t.Rejected):t.session(root,m)
    (self.root/name).unlink()
  finally:os.close(root);os.close(fd)
 def test_custody_lock_created_during_read_refuses_dispatch(self):
  root,fd,m,e,_=self.opened();original=t.read_at
  def raced(parent,name,limit,owner=0):
   raw=original(parent,name,limit,owner)
   if name=='session.json':(self.root/'managed-session.lock').mkdir(mode=0o700)
   return raw
  try:
   with mock.patch.object(t,'read_at',side_effect=raced):
    with self.assertRaises(t.Rejected):t.session(root,m,True)
  finally:os.close(root);os.close(fd)
 def test_known_predispatch_failure_blocks_without_replaying_source_or_model(self):
  root,fd,m,e,_=self.opened();gl=t.lock(root,'event-agent.lock');el=t.lock(fd,'run.lock');os.close(root);os.close(fd)
  with mock.patch.object(t,'prepare_source',side_effect=t.Rejected('fixed rejection')):
   with self.assertRaises(t.Rejected):t.execute_worker(self.key,gl,el)
  expected=t.base_reply(m,'blocked',False)
  self.assertEqual(json.loads((self.dir/'transport-receipt.json').read_text()),expected)
  with mock.patch.object(t.subprocess,'Popen',side_effect=AssertionError('must not replay')):
   t.action(self.key,'status');t.action(self.key,'submit')
  self.assertFalse((self.dir/'dispatch.json').exists())
 def test_untrusted_paths_symlinks_and_hardlinks_are_rejected(self):
  for event in ('../escape','0'*63,'g'*64):
   with self.assertRaises(t.Rejected):t.load(event)
  original=self.dir/'envelope.json';saved=original.read_bytes();original.unlink();original.symlink_to(self.root/'session.json')
  with self.assertRaises(OSError):t.load(self.key)
  original.unlink();self.write(original,saved);os.link(original,self.dir/'alias')
  with self.assertRaises(t.Rejected):t.load(self.key)
 def test_bundle_passes_only_as_readonly_fully_sealed_memfd(self):
  root,fd,m,e,_=self.opened()
  try:
   b=t.memfd_bundle(fd,m)
   try:
    self.assertEqual(os.read(b,4096),self.bundle)
    for mutation in (lambda:os.write(b,b'x'),lambda:os.ftruncate(b,0),lambda:fcntl.fcntl(b,fcntl.F_ADD_SEALS,0)):
     with self.assertRaises(OSError):mutation()
   finally:os.close(b)
   m['bundleSHA']='0'*64
   with self.assertRaises(t.Rejected):t.memfd_bundle(fd,m)
  finally:os.close(root);os.close(fd)
 def test_dispatch_marker_is_never_replayed_as_new_turn(self):
  self.write(self.dir/'dispatch.json',b'{}')
  with mock.patch.object(t.subprocess,'Popen') as process:
   t.action(self.key,'submit');process.assert_not_called()
  reply=json.loads((self.dir/'transport-receipt.json').read_text());self.assertEqual(reply['state'],'unknown')
 def test_completed_checkpoint_matches_and_filters_nonmetadata(self):
  records=self.root/'driver/event-checkpoints';records.mkdir(mode=0o700,parents=True);records.parent.chmod(0o700)
  report=b'RESULT: READY\n';patch=b''
  self.write(records/(self.key+'.report.md'),report);self.write(records/(self.key+'.patch'),patch)
  row=dict(event_id=self.event,task_ref=self.m['taskRef'],source_repository=self.e['source_repository'],source_revision=self.e['source_revision'],source_url=self.e['source_url'],fingerprint=t.sha(json.dumps(self.e,sort_keys=True).encode()),status='completed',task_result='READY',report_sha256=t.sha(report),patch_sha256=t.sha(patch),access_token='must-not-return',token_usage={'total':{'inputTokens':2}})
  self.write(self.root/'runtime-launcher.json',json.dumps(dict(userId=self.m['userId'],runtimeUID=self.m['runtimeUID'],agentRef='centurion-aurora')).encode())
  proof={**t.proof_binding(self.m),'manifestSHA256':t.sha((self.dir/'manifest.json').read_bytes()),'capturedProbe':{'readStatus':'succeeded','organizationMatched':True,'negativeAuthRejected':True}}
  self.write(self.dir/'tool-probe.json',json.dumps(proof).encode())
  self.write(records/(self.key+'.json'),json.dumps(row).encode());t.action(self.key,'result')
  result=json.loads((self.dir/'transport-receipt.json').read_text())
  self.assertEqual(result['state'],'completed');self.assertNotIn('access_token',result['receipt']);self.assertNotIn('must-not-return',json.dumps(result));self.assertEqual(result['claimRevision'],7)
  row['source_revision']='c'*40;self.write(records/(self.key+'.json'),json.dumps(row).encode())
  with self.assertRaises(t.Rejected):t.action(self.key,'result')


@unittest.skipUnless(os.geteuid()==0 and os.getenv('EVENT_TRANSPORT_REAL_SOURCE')=='1','explicit isolated source-prep fixture required')
class RealSource(unittest.TestCase):
 def test_git_runs_as_model_uid_in_fresh_namespace_from_sealed_bundle(self):
  self.assertTrue(Path('/usr/bin/unshare').exists() and Path('/usr/bin/setpriv').exists())
  temp=tempfile.TemporaryDirectory();root=Path(temp.name);source=root/'source';source.mkdir(mode=0o700)
  def git(path,*args):
   cp=subprocess.run(['/usr/bin/git','-c','core.hooksPath=/dev/null','-C',str(path),*args],env={**os.environ,'GIT_CONFIG_NOSYSTEM':'1','GIT_CONFIG_GLOBAL':'/dev/null','GIT_AUTHOR_NAME':'Fixture','GIT_AUTHOR_EMAIL':'fixture@example.test','GIT_COMMITTER_NAME':'Fixture','GIT_COMMITTER_EMAIL':'fixture@example.test'},capture_output=True)
   self.assertEqual(cp.returncode,0,'public fixture Git failed');return cp.stdout.decode().strip()
  try:
   git(source,'init','.');(source/'regular.txt').write_text('first\n');git(source,'add','regular.txt');git(source,'-c','commit.gpgsign=false','commit','-m','first')
   (source/'regular.txt').write_text('next\n');git(source,'add','regular.txt');git(source,'-c','commit.gpgsign=false','commit','-m','next');revision=git(source,'rev-parse','HEAD')
   bare=root/'bare';git(root,'clone','--bare','--depth=1','file://'+str(source),str(bare));git(bare,'update-ref','refs/heads/provider-source',revision)
   bundle=root/'bundle.git';git(bare,'bundle','create',str(bundle),'refs/heads/provider-source');bundle.chmod(0o600)
   event=t.sha(('public-fixture-'+revision).encode());fd=t.directory(root)
   m={'eventSHA':event,'sourceRevision':revision,'bundleSHA':t.sha(bundle.read_bytes())}
   t.prepare_source(fd,m);os.close(fd)
   path=Path(t.HOME)/'workspaces'/event
   self.assertEqual((path/'regular.txt').read_text(),'next\n');self.assertEqual(path.stat().st_uid,10001)
   # A restart may inspect the exact prepared base; it never rewrites .git as root.
   fd=t.directory(root);t.prepare_source(fd,m);os.close(fd)
   # Source-side hooks/config must not be trusted even after a first checkout.
   cp=subprocess.run(['/usr/bin/setpriv','--reuid=10001','--regid=10001','--clear-groups','/usr/bin/python3','-I','-c',
      'from pathlib import Path; p=Path(__import__("sys").argv[1]); p.write_bytes(p.read_bytes()+b"[include]\\n\\tpath=/tmp/untrusted\\n")',str(path/'.git/config')],capture_output=True)
   self.assertEqual(cp.returncode,0)
   fd=t.directory(root)
   try:
    with self.assertRaises(t.Rejected):t.prepare_source(fd,m)
   finally:os.close(fd)
   # A tracked symlink is explicitly unsupported, never dereferenced by root.
   (source/'link').symlink_to('/root/.re8ch/session.json');git(source,'add','link');git(source,'-c','commit.gpgsign=false','commit','-m','unsupported symlink')
   revision=git(source,'rev-parse','HEAD');bad=root/'bad';git(root,'clone','--bare','--depth=1','file://'+str(source),str(bad));git(bad,'update-ref','refs/heads/provider-source',revision)
   bundle.unlink();git(bad,'bundle','create',str(bundle),'refs/heads/provider-source');bundle.chmod(0o600)
   fd=t.directory(root)
   try:
    with self.assertRaises(t.Rejected):t.prepare_source(fd,{'eventSHA':t.sha(('bad-'+revision).encode()),'sourceRevision':revision,'bundleSHA':t.sha(bundle.read_bytes())})
   finally:os.close(fd)
  finally:temp.cleanup()

if __name__=='__main__':unittest.main()

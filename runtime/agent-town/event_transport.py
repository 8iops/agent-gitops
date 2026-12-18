"""Provider-only event handoff to the existing root-private driver.

No caller-selected path, URL or command and no provider credentials cross this
boundary. Source Git runs as UID10001 in a fresh route-free network namespace.
The durable dispatch marker is written before the UDS request; an uncertain
request is inspected, never replayed as a second model turn.
"""
import argparse
import base64
import datetime as dt
import fcntl
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import re
import signal
import socket
import stat
import subprocess
import sys
import threading
import time

ROOT=Path('/root/.re8ch')
SCRIPT=Path('/opt/agent-town/event_transport.py')
HOME='/state/aurora'
UID=10001
OWNERS={'re8ch/service-backend','strata-silica/storage-gitops','siren-observer/observability-gitops'}
HEX=re.compile('[a-f0-9]{64}')
SHA=re.compile('[a-f0-9]{40}')
UUID=re.compile('[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}')
EVENT=re.compile('codex-[a-f0-9]{40}')
MAX_BUNDLE=64*1024*1024
MAX_FILE=8*1024*1024
MANIFEST_KEYS=set('schemaVersion providerContract eventId eventSHA envelopeSHA bundleSHA sourceRepository sourceRevision shallowBoundary taskRef claimRevision authorizationId runtimeUID userId providerSandboxId custodyRef sessionId runtimeGeneration expiresAt'.split())
ENVELOPE_KEYS=set('event_id source_repository source_revision source_url task_title task_context task_ref'.split())
CONFIG=b'[core]\n\trepositoryformatversion = 0\n\tfilemode = true\n\tbare = false\n\tlogallrefupdates = true\n'


class Rejected(ValueError):pass

def need(value):
 if not value:raise Rejected('fixed private event boundary rejected')

def sha(raw):return hashlib.sha256(raw).hexdigest()
def now():return dt.datetime.now(dt.timezone.utc)
def stamp(text):
 value=dt.datetime.fromisoformat(text.replace('Z','+00:00'));need(value.tzinfo is not None);return value

def directory(path,owner=0,mode=0o700,dir_fd=None):
 fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=dir_fd)
 s=os.fstat(fd)
 if s.st_uid!=owner or stat.S_IMODE(s.st_mode)!=mode:os.close(fd);raise Rejected('fixed private directory rejected')
 return fd

def read_at(fd,name,limit,owner=0):
 need('/' not in name and name not in ('','.','..'))
 f=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
 with os.fdopen(f,'rb') as stream:
  s=os.fstat(stream.fileno());need(stat.S_ISREG(s.st_mode) and s.st_uid==owner and stat.S_IMODE(s.st_mode)==0o600 and s.st_nlink==1 and s.st_size<=limit)
  raw=stream.read(limit+1);need(len(raw)<=limit);return raw

def exists(fd,name):
 try:os.stat(name,dir_fd=fd,follow_symlinks=False);return True
 except FileNotFoundError:return False

def atomic(fd,name,value):
 need('/' not in name)
 if exists(fd,name):read_at(fd,name,64000)
 temp='.event-'+os.urandom(12).hex()
 f=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=fd)
 try:
  with os.fdopen(f,'wb') as out:
   out.write(json.dumps(value,sort_keys=True,separators=(',',':')).encode());out.flush();os.fsync(out.fileno())
  os.rename(temp,name,src_dir_fd=fd,dst_dir_fd=fd);os.fsync(fd)
 finally:
  if exists(fd,temp):os.unlink(temp,dir_fd=fd)

def load(event):
 need(HEX.fullmatch(event))
 root=directory(ROOT);events=directory('events',dir_fd=root);fd=directory(event,dir_fd=events)
 os.close(events)
 try:
  manifest_raw=read_at(fd,'manifest.json',16000);m=json.loads(manifest_raw)
  raw=read_at(fd,'envelope.json',48000);e=json.loads(raw)
  need(set(m)==MANIFEST_KEYS and set(e)==ENVELOPE_KEYS and m['schemaVersion']==1 and type(m['schemaVersion']) is int and m['providerContract']=='re8ch-managed-event-v1')
  need(m['eventSHA']==event==sha(m['eventId'].encode()) and EVENT.fullmatch(m['eventId']) and e['event_id']==m['eventId'] and sha(raw)==m['envelopeSHA'])
  need(HEX.fullmatch(m['bundleSHA']) and SHA.fullmatch(m['sourceRevision']) and m['sourceRevision']==m['shallowBoundary']==e['source_revision'])
  need(isinstance(m['sourceRepository'],str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}',m['sourceRepository']) and m['sourceRepository'].split('/')[1] not in {'.','..'} and e['source_repository']==m['sourceRepository'] and e['task_ref']==m['taskRef'])
  need(re.fullmatch(r'https://github\.com/'+re.escape(m['sourceRepository'])+'/(?:issues/[1-9][0-9]*(?:#issuecomment-[0-9]+)?|pull/[1-9][0-9]*(?:#(?:issuecomment-[0-9]+|discussion_r[0-9]+|pullrequestreview-[0-9]+))?|discussions/[1-9][0-9]*(?:#discussioncomment-[0-9]+)?)',e['source_url']))
  need(isinstance(e['task_title'],str) and len(e['task_title'])<=240 and isinstance(e['task_context'],str) and len(e['task_context'].encode())<=30000)
  need(type(m['claimRevision']) is int and m['claimRevision']>0 and UUID.fullmatch(m['authorizationId']) and UUID.fullmatch(m['sessionId']))
  need(UUID.fullmatch(m['runtimeUID']) and UUID.fullmatch(m['userId']) and re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}',m['providerSandboxId']) and m['custodyRef']=='credential://agent-session/'+m['runtimeUID'])
  need(re.fullmatch('[1-9][0-9]{0,18}',m['runtimeGeneration']))
  need(stamp(m['expiresAt'])<=now()+dt.timedelta(minutes=16))
  return root,fd,m,e,sha(manifest_raw)
 except Exception:
  os.close(fd);os.close(root);raise

def session(root,m,starting=False):
 need(not exists(root,'managed-revoked-'+sha(m['authorizationId'].encode())) and not exists(root,'session.managed-pending') and not exists(root,'managed-session.lock'))
 f=json.loads(read_at(root,'session.json',48000));s=f['managedScope']
 for key in ('authorizationId','runtimeUID','userId','providerSandboxId','custodyRef'):need(s[key]==m[key])
 need(f['runtimeUID']==m['runtimeUID'] and f['userId']==m['userId'] and f['organizationRef']=='re8ch' and f['custodyRef']==m['custodyRef'] and f['managedRuntimeGeneration']==m['runtimeGeneration'])
 lease=stamp(f['expiresAt']);need(lease>now())
 access=f['session']['access_token'];parts=access.split('.');need(len(parts)==3 and len(access)<=16384)
 c=json.loads(base64.urlsafe_b64decode(parts[1]+'='*(-len(parts[1])%4)))
 need(c['iss']=='https://db-rw.re8ch.com/auth/v1' and c['aud']=='authenticated' and c['role']=='authenticated' and c['sub']==m['userId'] and UUID.fullmatch(c['session_id']))
 need(type(c['exp']) in (int,float) and math.isfinite(c['exp']) and dt.datetime.fromtimestamp(c['exp'],dt.timezone.utc)>=lease)
 # This is an atomic custody read, not offline signature authorization. Native
 # validates the live SQL lease before/after every transport request, and the
 # relays validate this current normal identity on every model/tool request.
 if starting:need(now()<stamp(m['expiresAt'])<=lease)
 need(not exists(root,'managed-revoked-'+sha(m['authorizationId'].encode())) and not exists(root,'session.managed-pending') and not exists(root,'managed-session.lock'))

def lock(fd,name,block=False):
 f=os.open(name,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600,dir_fd=fd);s=os.fstat(f)
 need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o600 and s.st_nlink==1)
 try:fcntl.flock(f,fcntl.LOCK_EX|(0 if block else fcntl.LOCK_NB))
 except BlockingIOError:os.close(f);return None
 return f

def held(fd,name):
 f=lock(fd,name)
 if f is None:return True
 os.close(f);return False

def base_reply(m,state,ready=False):
 return dict(state=state,eventId=m['eventId'],eventSHA=m['eventSHA'],envelopeSHA=m['envelopeSHA'],sourceRevision=m['sourceRevision'],taskRef=m['taskRef'],claimRevision=m['claimRevision'],authorizationId=m['authorizationId'],runtimeUID=m['runtimeUID'],expiresAt=m['expiresAt'],sourceReady=ready)

def usage(value,depth=0):
 need(depth<=4)
 if value is None:return None
 if type(value) in (int,float):need(math.isfinite(value) and 0<=value<=10**12);return value
 need(isinstance(value,dict) and len(value)<=32)
 return {k:usage(v,depth+1) for k,v in value.items() if re.fullmatch('[A-Za-z][A-Za-z0-9_]{0,63}',k)}

ASSIGNMENT_COMMENT=7775398842
ASSIGNMENT_URL=f'https://github.com/8iops/agent-gitops/issues/999#issuecomment-{ASSIGNMENT_COMMENT}'

def assignment_scope(e,agent):
 if e['source_url']!=ASSIGNMENT_URL:return False
 need(agent in ('town-test-courier','town-test-host','town-test-scout'))
 return True

def verified_probe(result,agent,assignment):
 checked_probe(result,agent)
 if assignment:
  need(type(result.get('assignmentCommentId')) is int and result['assignmentCommentId']==ASSIGNMENT_COMMENT)
  need(isinstance(result.get('mailProof'),str) and HEX.fullmatch(result['mailProof']))

def proof_binding(m):
 return {k:m[k] for k in ('eventId','eventSHA','envelopeSHA','authorizationId','runtimeUID','userId','taskRef','sourceRepository','sourceRevision')}

def probe_scope(config,m):
 need(config.get('runtimeUID')==m['runtimeUID'] and config.get('userId')==m['userId'])
 name=config.get('agentRef','')
 if 'tenantOnly' in config:
  need(config['tenantOnly'] is True and re.fullmatch('centurion-[a-z]+',name))
  return name
 if name in ('town-test-courier','town-test-host','town-test-scout'):return name
 need(re.fullmatch('centurion-[a-z]+',name))
 return ''

def checked_probe(result,agent):
 need(result.get('readStatus')=='succeeded' and result.get('organizationMatched') is True and result.get('negativeAuthRejected') is True)
 if agent.startswith('town-test-'):need(result.get('sharedTools')=='mail_query+fetch_issue')

def owned_probe(fd,m,fingerprint,agent,assignment):
 binding=proof_binding(m);binding['manifestSHA256']=fingerprint;binding['testAgent']=agent
 if exists(fd,'tool-probe.json'):
  proof=json.loads(read_at(fd,'tool-probe.json',64000));need(all(proof.get(k)==v for k,v in binding.items()));verified_probe(proof['capturedProbe'],agent,assignment);return
 binary=Path('/opt/agent-tools/agent-tool-probe');s=binary.lstat()
 need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and not stat.S_IMODE(s.st_mode)&0o022)
 args=[str(binary),*(['--assignment-hc352'] if assignment else []),'--runtime-uid',m['runtimeUID'],'--user-id',m['userId'],'--custody-organization','re8ch',
  '--active-organization','re8ch' if agent else 'admin','--session-file',str(ROOT/'session.json'),'--endpoint-file',str(ROOT/'tools-endpoint.json')]
 if agent.startswith('town-test-'):args+=['--test-agent',agent]
 cp=subprocess.run(args,env={'PATH':'/usr/bin:/bin','HOME':'/root'},cwd='/',stdin=subprocess.DEVNULL,
  stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=125)
 need(cp.returncode==0 and len(cp.stdout)<=48000)
 result=json.loads(cp.stdout);verified_probe(result,agent,assignment)
 atomic(fd,'tool-probe.json',{**binding,'capturedProbe':result})

def probe_commitment(root,m,e):
 events=directory('events',dir_fd=root)
 try:
  event=directory(m['eventSHA'],dir_fd=events)
  try:
   raw=read_at(event,'tool-probe.json',64000);proof=json.loads(raw)
   need(all(proof.get(k)==v for k,v in proof_binding(m).items()))
   manifest=read_at(event,'manifest.json',16000);need(proof.get('manifestSHA256')==sha(manifest))
   agent=probe_scope(json.loads(read_at(root,'runtime-launcher.json',8192)),m)
   need(proof.get('testAgent','')==agent);verified_probe(proof['capturedProbe'],agent,assignment_scope(e,agent))
   return 'own-mcp-read:'+sha(raw)
  finally:os.close(event)
 finally:os.close(events)

def checkpoint(root,m,e):
 if not exists(root,'driver'):return None
 driver=directory('driver',dir_fd=root)
 try:
  if not exists(driver,'event-checkpoints'):return None
  records=directory('event-checkpoints',dir_fd=driver)
  try:
   name=m['eventSHA']+'.json'
   if not exists(records,name):return None
   raw=read_at(records,name,48000);r=json.loads(raw)
   need(r['event_id']==m['eventId'] and r['task_ref']==m['taskRef'] and r['source_repository']==m['sourceRepository'] and r['source_revision']==m['sourceRevision'] and r['source_url']==e['source_url'])
   need(r['fingerprint']==sha(json.dumps(e,sort_keys=True).encode()))
   strings={'event_id','task_ref','source_repository','source_revision','source_url','model','official_runtime','fingerprint','thread_id','status','turn_status','task_result','fixed_checks','sandbox_boundary','report_sha256','patch_sha256','publication','runtime_acceptance'}
   clean={k:v for k,v in r.items() if k in strings and isinstance(v,str) and len(v)<=1024}
   for k in ('provider_budget_stopped','has_changes'):
    if k in r:need(type(r[k]) is bool);clean[k]=r[k]
   if 'rest_seconds' in r:
    need(type(r['rest_seconds']) is int and 1<=r['rest_seconds']<=86400)
    clean['rest_seconds']=r['rest_seconds']
   if 'token_usage' in r:clean['token_usage']=usage(r['token_usage'])
   if r.get('status') in {'completed','failed'} and all(HEX.fullmatch(str(r.get(k,''))) for k in ('report_sha256','patch_sha256')):
    for suffix,k in (('.report.md','report_sha256'),('.patch','patch_sha256')):need(sha(read_at(records,m['eventSHA']+suffix,512*1024))==r[k])
    clean['runtime_acceptance']=probe_commitment(root,m,e)
    out=base_reply(m,'completed',True);out.update(receipt=clean,reportSHA256=r['report_sha256'],patchSHA256=r['patch_sha256']);return out
   out=base_reply(m,'running' if r.get('status')=='running' else 'unknown',True);out['receipt']=clean;return out
  finally:os.close(records)
 finally:os.close(driver)

def memfd_bundle(fd,m):
 source=os.open('bundle.git',os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd);s=os.fstat(source)
 need(s.st_uid==0 and stat.S_ISREG(s.st_mode) and stat.S_IMODE(s.st_mode)==0o600 and s.st_nlink==1 and 16<=s.st_size<=MAX_BUNDLE)
 target=os.memfd_create('agenttown-source',os.MFD_ALLOW_SEALING|os.MFD_CLOEXEC);h=hashlib.sha256();total=0
 try:
  while True:
   b=os.read(source,65536)
   if not b:break
   total+=len(b);need(total<=MAX_BUNDLE);h.update(b);view=memoryview(b)
   while view:view=view[os.write(target,view):]
  need(h.hexdigest()==m['bundleSHA']);os.lseek(target,0,os.SEEK_SET);os.fchmod(target,0o444)
  seals=fcntl.F_SEAL_WRITE|fcntl.F_SEAL_GROW|fcntl.F_SEAL_SHRINK|fcntl.F_SEAL_SEAL
  fcntl.fcntl(target,fcntl.F_ADD_SEALS,seals);return target
 except Exception:os.close(target);raise
 finally:os.close(source)

def worker_env():
 return {'PATH':'/usr/bin:/bin','HOME':HOME,'CODEX_HOME':HOME,'GIT_CONFIG_NOSYSTEM':'1','GIT_CONFIG_GLOBAL':'/dev/null','GIT_CONFIG_SYSTEM':'/dev/null','GIT_TERMINAL_PROMPT':'0','GIT_ATTR_NOSYSTEM':'1','GIT_NO_REPLACE_OBJECTS':'1','GIT_ALLOW_PROTOCOL':'file','PYTHONDONTWRITEBYTECODE':'1','PYTHONNOUSERSITE':'1'}

def prepare_source(fd,m):
 bundle=memfd_bundle(fd,m)
 try:
  command=['/usr/bin/unshare','--net','/usr/bin/setpriv','--reuid=10001','--regid=10001','--clear-groups','--bounding-set=-all','--inh-caps=-all','--ambient-caps=-all','--no-new-privs',
    '/usr/bin/python3','-I','-B',str(SCRIPT),'--source-worker','--event',m['eventSHA'],'--revision',m['sourceRevision'],'--bundle-fd',str(bundle),'--parent-netns',os.readlink('/proc/self/ns/net')]
  cp=subprocess.run(command,env=worker_env(),cwd='/',pass_fds=(bundle,),capture_output=True,timeout=120)
  need(cp.returncode==0 and cp.stdout==b'source-ready\n')
 finally:os.close(bundle)

def model_file(fd,name,raw):
 # All calls execute after UID/capability/netns checks, never as root.
 f=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW,0o600,dir_fd=fd)
 with os.fdopen(f,'wb') as out:
  s=os.fstat(out.fileno());need(s.st_uid==UID and stat.S_ISREG(s.st_mode) and s.st_nlink==1)
  os.fchmod(out.fileno(),0o600);out.truncate();out.write(raw);out.flush();os.fsync(out.fileno())

def source_worker(event,revision,bundle,parent):
 need(os.geteuid()==UID and os.getegid()==UID and not os.getgroups() and HEX.fullmatch(event) and SHA.fullmatch(revision))
 status=Path('/proc/self/status').read_text()
 need(all(re.search(r'^'+key+r':\s*0+$',status,re.M) for key in ('CapInh','CapPrm','CapEff','CapBnd','CapAmb')) and re.search(r'^NoNewPrivs:\s*1$',status,re.M))
 need(os.readlink('/proc/self/ns/net')!=parent)
 interfaces={line.split(':')[0].strip() for line in Path('/proc/net/dev').read_text().splitlines()[2:]};need(interfaces<={'lo','sit0'})
 routes=[line.split() for line in Path('/proc/net/route').read_text().splitlines() if line.strip()];need(not routes or (len(routes)==1 and routes[0][0]=='Iface'))
 seals=fcntl.F_SEAL_WRITE|fcntl.F_SEAL_GROW|fcntl.F_SEAL_SHRINK|fcntl.F_SEAL_SEAL
 need(fcntl.fcntl(bundle,fcntl.F_GET_SEALS)&seals==seals and stat.S_IMODE(os.fstat(bundle).st_mode)==0o444)
 os.umask(0o077);home=directory(HOME,UID)
 try:
  if not exists(home,'workspaces'):os.mkdir('workspaces',0o700,dir_fd=home)
  spaces=directory('workspaces',UID,dir_fd=home)
  try:
   fresh=not exists(spaces,event)
   if fresh:os.mkdir(event,0o700,dir_fd=spaces)
   work=directory(event,UID,dir_fd=spaces)
   try:
    path='/proc/self/fd/'+str(work)
    def git(args,limit=16*1024*1024,config=True):
     if config:
      g=directory('.git',UID,dir_fd=work)
      try:
       need(read_at(g,'config',4096,UID)==CONFIG and not exists(g,'commondir') and not exists(g,'config.worktree'))
      finally:os.close(g)
     argv=['/usr/bin/git','-c','core.hooksPath=/dev/null','-c','core.fsmonitor=false','-c','core.attributesFile=/dev/null','-c','core.autocrlf=false','-c','protocol.allow=never','-c','protocol.file.allow=always','-c','http.followRedirects=false','-C',path,*args]
     p=subprocess.Popen(argv,env=worker_env(),cwd=path,pass_fds=(work,bundle),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,start_new_session=True)
     def abort():
      try:os.killpg(p.pid,signal.SIGKILL)
      except ProcessLookupError:pass
     timer=threading.Timer(60,abort);timer.start()
     try:
      raw=p.stdout.read(limit+1)
      if len(raw)>limit:abort()
      need(p.wait(timeout=65)==0 and len(raw)<=limit);return raw
     finally:timer.cancel();p.stdout.close()
    if fresh:
     git(['init','--template=','.'],config=False)
     g=directory('.git',UID,dir_fd=work)
     try:model_file(g,'config',CONFIG);model_file(g,'shallow',(revision+'\n').encode())
     finally:os.close(g)
     file='/proc/self/fd/'+str(bundle)
     git(['bundle','verify',file]);need(git(['bundle','list-heads',file]).decode().strip()==revision+' refs/heads/provider-source')
     git(['fetch','--no-tags','--no-recurse-submodules',file,'refs/heads/provider-source'])
     tree=git(['ls-tree','-r','-z','-l',revision]);total=0;count=0
     for row in tree.split(b'\0'):
      if not row:continue
      meta,name=row.split(b'\t',1);fields=meta.split();parts=name.split(b'/')
      need(len(fields)==4 and all(p not in (b'',b'.',b'..') and p.lower()!=b'.git' for p in parts) and not any(c in name for c in (b'\\',b'\r',b'\n')))
      if fields[0]==b'160000':need(fields[1]==b'commit');continue
      need(fields[0] in (b'100644',b'100755') and fields[1]==b'blob');size=int(fields[3]);need(0<=size<=MAX_FILE);total+=size;count+=1;need(total<=MAX_BUNDLE and count<=20000)
     git(['checkout','--detach',revision])
    need(git(['rev-parse','HEAD']).decode().strip()==revision)
    git(['fsck','--full']);need(git(['log','--format=%H']).decode().strip()==revision)
    os.write(1,b'source-ready\n')
   finally:os.close(work)
  finally:os.close(spaces)
 finally:os.close(home)


def private_uds(envelope):
 path=str(ROOT/'relay/event.sock');s=os.lstat(path)
 need(stat.S_ISSOCK(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o600)
 connection=http.client.HTTPConnection('localhost',timeout=540)
 sock=socket.socket(socket.AF_UNIX);sock.settimeout(540);sock.connect(path);connection.sock=sock
 try:
  raw=json.dumps(envelope,ensure_ascii=False).encode();connection.request('POST','/event',raw,{'Content-Type':'application/json'})
  response=connection.getresponse();body=response.read(64001);need(response.status==200 and len(body)<=64000);return json.loads(body)
 finally:connection.close()

def execute_worker(event,global_lock,event_lock):
 root,fd,m,e,fingerprint=load(event)
 try:
  for f,parent,name in ((global_lock,root,'event-agent.lock'),(event_lock,fd,'run.lock')):
   info=os.fstat(f);expected=os.stat(name,dir_fd=parent,follow_symlinks=False);need(info.st_ino==expected.st_ino and info.st_dev==expected.st_dev and info.st_uid==0 and stat.S_IMODE(info.st_mode)==0o600)
  session(root,m,True)
  if exists(fd,'dispatch.json'):
   prior=checkpoint(root,m,e);atomic(fd,'transport-receipt.json',prior or base_reply(m,'unknown',exists(fd,'source-ready.json')));return
  if not exists(fd,'source-ready.json'):
   prepare_source(fd,m);atomic(fd,'source-ready.json',{'manifestSHA256':fingerprint,'revision':m['sourceRevision']})
  else:need(json.loads(read_at(fd,'source-ready.json',4096))=={'manifestSHA256':fingerprint,'revision':m['sourceRevision']})
  session(root,m,True)
  # The fixed trusted launcher validates this same own identity and fresh
  # private endpoint/model leases before opening the existing root event UDS.
  launcher=Path('/opt/agent-town/guest_launcher.py');code=launcher.lstat()
  need(stat.S_ISREG(code.st_mode) and code.st_uid==0 and not stat.S_IMODE(code.st_mode)&0o022)
  config=json.loads(read_at(root,'runtime-launcher.json',8192))
  need(config.get('runtimeUID')==m['runtimeUID'] and config.get('userId')==m['userId'] and config.get('model') in {'gpt-6.1-sol','gpt-5.6-sol'})
  agent=probe_scope(config,m);assignment=assignment_scope(e,agent)
  started=subprocess.run(['/usr/bin/python3','-s','-B',str(launcher),'--ensure'],
    env={'PATH':'/usr/bin:/bin','HOME':'/root'},cwd='/',stdin=subprocess.DEVNULL,
    stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=35)
  need(started.returncode==0)
  session(root,m,True)
  owned_probe(fd,m,fingerprint,agent,assignment)
  session(root,m,True)
  atomic(fd,'dispatch.json',{'manifestSHA256':fingerprint,'requestSHA256':m['envelopeSHA']})
  atomic(fd,'transport-receipt.json',base_reply(m,'running',True))
  private_uds(e)
  session(root,m)
  result=checkpoint(root,m,e);need(result is not None);atomic(fd,'transport-receipt.json',result)
 except Exception:
  if not exists(fd,'dispatch.json'):atomic(fd,'transport-receipt.json',base_reply(m,'blocked',exists(fd,'source-ready.json')))
  raise
 finally:os.close(fd);os.close(root);os.close(global_lock);os.close(event_lock)

def action(event,mode):
 root,fd,m,e,fingerprint=load(event)
 try:
  session(root,m,mode=='submit')
  result=checkpoint(root,m,e)
  if result and result['state']=='completed':atomic(fd,'transport-receipt.json',result);return
  ready=exists(fd,'source-ready.json')
  if not exists(fd,'dispatch.json') and exists(fd,'transport-receipt.json'):
   previous=json.loads(read_at(fd,'transport-receipt.json',48000))
   if previous.get('state')=='blocked':
    need(previous==base_reply(m,'blocked',ready));return
  if mode!='submit' or exists(fd,'dispatch.json'):
   state=result or base_reply(m,'running' if held(fd,'run.lock') else 'unknown',ready)
   atomic(fd,'transport-receipt.json',state);return
  global_lock=lock(root,'event-agent.lock');need(global_lock is not None)
  local_lock=lock(fd,'run.lock')
  if local_lock is None:os.close(global_lock);atomic(fd,'transport-receipt.json',result or base_reply(m,'running',ready));return
  try:
   atomic(fd,'transport-receipt.json',base_reply(m,'accepted',ready))
   env={'PATH':'/usr/bin:/bin','HOME':'/root','PYTHONDONTWRITEBYTECODE':'1','PYTHONNOUSERSITE':'1'}
   subprocess.Popen(['/usr/bin/python3','-I','-B',str(SCRIPT),'--internal-worker','--event',event,'--global-lock-fd',str(global_lock),'--event-lock-fd',str(local_lock)],
      cwd='/',env=env,pass_fds=(global_lock,local_lock),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
  finally:os.close(global_lock);os.close(local_lock)
 finally:os.close(fd);os.close(root)

def main():
 parser=argparse.ArgumentParser();parser.add_argument('--action',choices=('submit','status','result'));parser.add_argument('--event',required=True)
 parser.add_argument('--internal-worker',action='store_true');parser.add_argument('--source-worker',action='store_true');parser.add_argument('--revision');parser.add_argument('--bundle-fd',type=int);parser.add_argument('--parent-netns');parser.add_argument('--global-lock-fd',type=int);parser.add_argument('--event-lock-fd',type=int)
 a=parser.parse_args()
 need(HEX.fullmatch(a.event))
 if a.source_worker:
  need(not a.action and not a.internal_worker);source_worker(a.event,a.revision,a.bundle_fd,a.parent_netns);return
 need(os.geteuid()==0)
 code=os.lstat(SCRIPT);need(stat.S_ISREG(code.st_mode) and code.st_uid==0 and not stat.S_IMODE(code.st_mode)&0o022 and Path(__file__).resolve()==SCRIPT)
 if a.internal_worker:need(not a.action);execute_worker(a.event,a.global_lock_fd,a.event_lock_fd)
 else:need(a.action is not None);action(a.event,a.action)

if __name__=='__main__':
 try:main()
 except Exception:raise SystemExit(1) from None

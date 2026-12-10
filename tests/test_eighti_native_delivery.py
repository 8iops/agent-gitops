"""Execute the actual source precondition shell; do not simulate a workflow DAG."""
from pathlib import Path
import os
import subprocess
import yaml
import pytest
ROOT=Path(__file__).resolve().parents[1]

def workflow():return yaml.safe_load((ROOT/'.github/workflows/static-release.yml').read_text())

def test_source_guard_precedes_signing_and_cluster_jobs():
 w=workflow();steps=w['jobs']['validate']['steps'];i=next(i for i,s in enumerate(steps) if s.get('name')=='Enforce approved main source before publication')
 assert i < next(i for i,s in enumerate(steps) if s.get('name')=='Validate exact force selection')
 for job in ['compile-sign','runtime-dry-run','execute']:
  assert 'validate' in w['jobs'][job]['needs']
 assert w.get('on',w.get(True))['workflow_dispatch']['inputs']['expected_source_commit']['default']==''

@pytest.mark.parametrize('expected,actual,allowed',[
 ('a'*40,'a'*40,True),('','a'*40,True),('b'*40,'a'*40,False),('main','a'*40,False),('a'*40+'\n','a'*40,False),('$(touch /tmp/eighti-untrusted-input)','a'*40,False)])
def test_exact_source_precondition_real_shell(expected,actual,allowed):
 step=next(s for s in workflow()['jobs']['validate']['steps'] if s.get('name')=='Enforce approved main source before publication')
 result=subprocess.run(['bash','-c',step['run']],env={**os.environ,'EXPECTED_SOURCE_COMMIT':expected,'GITHUB_SHA':actual},capture_output=True,text=True)
 assert (result.returncode==0)==allowed

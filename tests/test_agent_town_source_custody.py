"""Exact source transfer; not evidence of live DDL or authority activation."""
import hashlib,json
from pathlib import Path
import yaml
ROOT=Path(__file__).resolve().parents[1]

def test_agent_town_source_is_ordered_complete_and_immutable():
 d=json.loads((ROOT/'operations/agent-town/source-custody.json').read_text())
 assert d['migrationSourceOwner']=='8iops/agent-gitops'
 assert [x['order'] for x in d['migrations']]==[1,2,3,4,5]
 for item in d['migrations']:
  raw=(ROOT/item['manifest']).read_bytes();sql=(ROOT/item['sql']).read_bytes()
  assert hashlib.sha256(raw).hexdigest()==item['manifestSHA256']
  assert hashlib.sha256(sql).hexdigest()==item['sqlSHA256']
  cm,job=list(yaml.safe_load_all(raw))
  assert cm['data']['migration.sql'].encode()==sql
  assert cm['metadata']['name']==job['metadata']['name']==item['objectName']
  assert job['spec']['template']['spec']['automountServiceAccountToken'] is False
  assert '@sha256:' in job['spec']['template']['spec']['containers'][0]['image']

def test_historical_sql_is_not_automatically_replayed():
 k=yaml.safe_load((ROOT/'clusters/re8ch/kustomization.yaml').read_text())
 assert not any('operations/agent-town' in p for p in k['resources'])
 for p in (ROOT/'contracts').rglob('*.yaml'):
  assert 'operations/agent-town/migrations' not in str(yaml.safe_load(p.read_text()).get('spec',{}).get('source',{}))

def test_identity_dependencies_and_retired_writer_scope_are_explicit():
 d=json.loads((ROOT/'operations/agent-town/source-custody.json').read_text())
 assert 'core.organizations' in d['canonicalIdentityDependencies']
 r=json.loads((ROOT/'operations/agent-town/retired-identity-objects.json').read_text())
 assert r['namespace']=='supabase-identity'
 assert len(r['retiredObjectNames'])==5
 assert all(rule['verbs']==['get'] for rule in r['readOnlyRules'])

def test_federation_and_session_privacy_guards_remain_in_actual_sql():
 base=ROOT/'operations/agent-town/migrations'
 dispatch=(base/'agent-federation-dispatch.sql').read_text()
 assert 'r.tenant_ref = v_tenant and r.parent_agent_ref = p_agent_ref' in dispatch
 assert 'order by r.created_at desc\n  limit 100' in dispatch
 assert "'dispatchToken'" not in dispatch.split('api.agent_child_runs_for_agent',1)[1]
 assert "'dispatchOwner'" not in dispatch.split('api.agent_child_runs_for_agent',1)[1]
 session=(base/'codex-session-presence.sql').read_text()
 for f in ['upsert_my_codex_session_agent','end_my_codex_session_agent','prune_expired_codex_session_agents']:
  assert 'api.'+f in session
 assert 'enable row level security' in session
 assert 'revoke all on core.ephemeral_agent_sessions' in session
 for value in ['prompt','command','tool_arguments','model_output','credential']:
  assert value not in session

import importlib.util,json,subprocess
from pathlib import Path
import yaml
ROOT=Path(__file__).resolve().parents[1]
HERE=ROOT/'operations/customers/re8ch/stalwart-lifecycle'
spec=importlib.util.spec_from_file_location('stalwart_authority',HERE/'generate.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
def test_exact_lifecycle_source_and_rbac():
 objects,lock=module.generate()
 assert (HERE/'bootstrap-candidate.yaml').read_text()==yaml.safe_dump_all(objects,sort_keys=False)
 assert json.loads((HERE/'inventory-lock.json').read_text())==lock
 assert len(lock['inventory'])==52 and len(lock['deleteAllowlist'])==28 and len(lock['retainedInventory'])==24
 role=next(o for o in objects if o['kind']=='Role')
 assert role['metadata']['namespace']=='mail-system'
 for rule in role['rules']:
  assert not set(rule['resources'])&{'secrets','namespaces','roles','rolebindings','*','pods/exec','serviceaccounts/token'}
  assert not set(rule['verbs'])&{'list','watch','impersonate','bind','escalate','deletecollection','*'}
  if rule['verbs']!=['create']:assert rule['resourceNames']
  if 'delete' in rule['verbs']:assert rule['resources'][0] not in {'persistentvolumeclaims','configmaps','serviceaccounts','certificates','issuers','referencegrants','vmservicescrapes'}
def test_actual_cel_lifecycle_gate():
 subprocess.run(['go','test','-race','-count=1','./...'],cwd=HERE/'cel',check=True,timeout=180)

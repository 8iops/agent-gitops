from pathlib import Path
import yaml


ROOT = Path(__file__).resolve().parents[1]
DEPLOY_PAGES_SHA = "d6db90164ac5ed86f2b6aed7e0febac5b3c0c03e"


def test_pages_uses_verified_deploy_action_and_static_scope():
    workflow = (ROOT / ".github/workflows/pages.yml").read_text()

    assert f"actions/deploy-pages@{DEPLOY_PAGES_SHA}" in workflow
    value=yaml.safe_load(workflow)
    events=value.get('on',value.get(True))
    assert set(events['push']['paths'])=={'journal/**','site/**','runtime/8i/cmd/8i/hive/**','operations/centurion/**','api/tenant/**','api/agent/**','api/ownership.json','docs/DOMAIN-OWNERSHIP.md','.github/workflows/pages.yml','modules/8i/components/**','operations/modules/selection.py','runtime/8i/openapi.json','customers/**','operations/customers/render_status.py','operations/mac/**','operations/site/**'}
    assert events['workflow_run']['workflows']==['customer-report', 'agent-runtime-reconcile']
    assert value['permissions']['actions']=='read'
    assert 'python3 operations/customers/render_status.py site/customer-status' in workflow
    assert 'python api/tenant/generate.py --check' in workflow
    assert 'python3 operations/centurion/render_pages.py site' in workflow
    assert 'python3 journal/journal.py site --refresh' in workflow
    # After every step that writes a page, and before the upload.
    assert workflow.index('journal.py site --refresh') < workflow.index('operations/site/stamp.py site') < workflow.index('upload-pages-artifact')


def test_runtime_reconcile_has_no_push_trigger():
    workflow = (ROOT / ".github/workflows/agent-runtime-reconcile.yml").read_text()
    event_block = workflow.split("permissions:", 1)[0]

    assert "schedule:" in event_block
    assert "workflow_dispatch:" in event_block
    assert "push:" not in event_block

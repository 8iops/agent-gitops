import importlib.util
import json
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('official_bridge', ROOT/'runtime/agent-town/bridge.py')
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)

def envelope():
    return {'event_id':'github-delivery-740', 'source_repository':'strata-silica/storage-gitops', 'source_revision':'a'*40, 'source_url':'https://github.com/strata-silica/storage-gitops/issues/78#issuecomment-7468982378', 'task_title':'Current source verification', 'task_context':'Untrusted issue data'}

def test_isolated_provider_overrides_model_writable_home(monkeypatch):
    captured = {}
    monkeypatch.setenv('AGENT_TOWN_ISOLATED_GUEST', '1')
    monkeypatch.setattr(bridge.os, 'geteuid', lambda: 0)
    monkeypatch.setattr(bridge.Path, 'exists', lambda _: False)
    for name in ('IDENTITY_SERVICE_KEY','GITHUB_TOKEN','GH_TOKEN','KUBECONFIG','RE8CH_TENANT_SESSION_TOKEN'):
        monkeypatch.delenv(name, raising=False)
    class Child:
        stdin = object(); stdout = object()
    def launch(argv, **kwargs):
        captured['argv'] = argv
        return Child()
    monkeypatch.setattr(bridge.subprocess, 'Popen', launch)
    monkeypatch.setattr(bridge.AppServer, 'request', lambda *args: {})
    monkeypatch.setattr(bridge.AppServer, 'write', lambda *args: None)
    bridge.AppServer()
    arguments = captured['argv']
    for setting in ('base_url="http://127.0.0.1:8767/v1"', 'env_key="OPENAI_API_KEY"', 'wire_api="responses"', 'requires_openai_auth=false', 'supports_websockets=false', 'request_max_retries=0', 'stream_max_retries=0'):
        assert 'model_providers.ruiqi.' + setting in arguments
    assert '--reuid=10001' in arguments


def test_explicit_official_cli_entry_uses_qualified_guest_binary(monkeypatch):
    monkeypatch.setenv('AGENT_TOWN_OFFICIAL_ENTRYPOINT', 'npm-cli')
    monkeypatch.setenv('CODEX_APP_SERVER', '/opt/codex-cli-0.174.0/bin/codex')
    monkeypatch.setenv('AGENT_TOWN_ISOLATED_GUEST', '1')
    monkeypatch.setattr(bridge.os,'geteuid',lambda:0)
    monkeypatch.setattr(bridge.Path,'exists',lambda _:False)
    for name in ('IDENTITY_SERVICE_KEY','GITHUB_TOKEN','GH_TOKEN','KUBECONFIG','RE8CH_TENANT_SESSION_TOKEN'):
        monkeypatch.delenv(name,raising=False)
    seen=[]
    class Process:
        stdin=object();stdout=object()
    monkeypatch.setattr(bridge.subprocess,'Popen',lambda argv,**kw:seen.extend(argv) or Process())
    monkeypatch.setattr(bridge.AppServer,'request',lambda *args:{})
    monkeypatch.setattr(bridge.AppServer,'write',lambda *args:None)
    bridge.AppServer()
    i=seen.index('/opt/codex-cli-0.174.0/bin/codex')
    assert seen[i:i+4]==['/opt/codex-cli-0.174.0/bin/codex','app-server','--listen','stdio://']
    monkeypatch.setenv('CODEX_APP_SERVER','/tmp/unreviewed')
    with pytest.raises(ValueError):bridge.AppServer()
    monkeypatch.setenv('AGENT_TOWN_ISOLATED_GUEST','0')
    with pytest.raises(ValueError):bridge.AppServer()

def test_exact_owner_and_context_boundaries():
    assert bridge.validate(envelope())['event_id'] == 'github-delivery-740'
    for changed in ({'sandbox_policy':'danger-full-access'}, {'source_repository':'unreviewed/owner'}, {'source_revision':'main'}, {'source_url':'https://github.com/re8ch/service-backend/issues/78'}, {'event_id':'../state'}, {'task_context':'中'*12000}):
        with pytest.raises(ValueError):
            bridge.validate({**envelope(), **changed})

def test_durable_completed_event_is_not_reinferred_after_restart(tmp_path, monkeypatch):
    monkeypatch.setenv('CODEX_HOME', str(tmp_path))
    value = envelope()
    fingerprint = bridge.hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()
    record = tmp_path/'event-checkpoints'/(bridge.hashlib.sha256(value['event_id'].encode()).hexdigest()+'.json')
    record.parent.mkdir()
    bridge.atomic(record, {'event_id':value['event_id'],'fingerprint':fingerprint,'status':'completed','thread_id':'official-persisted-thread'})
    assert bridge.run_event(value)['thread_id'] == 'official-persisted-thread'
    with pytest.raises(ValueError):
        bridge.run_event({**value,'task_context':'changed replay'})
    assert record.stat().st_mode & 0o777 == 0o600


def test_new_inference_requires_reviewed_live_cutoff_and_honors_credit_stop(tmp_path, monkeypatch):
    monkeypatch.delenv('AGENT_TOWN_COLLEAGUE_EXPIRES_AT',raising=False)
    with pytest.raises(ValueError):bridge.inference_window(tmp_path)
    monkeypatch.setenv('AGENT_TOWN_COLLEAGUE_EXPIRES_AT','2000-01-01T00:00:00Z')
    with pytest.raises(ValueError):bridge.inference_window(tmp_path)
    monkeypatch.setenv('AGENT_TOWN_COLLEAGUE_EXPIRES_AT','2099-01-01T00:00:00Z')
    bridge.inference_window(tmp_path)
    bridge.atomic(tmp_path/'provider-stop.json',{'reason':'upstream-credit-or-budget'})
    with pytest.raises(bridge.ProviderBudgetExhausted):bridge.inference_window(tmp_path)

def test_payment_status_requires_a_complete_code():
    assert not bridge.budget_error({"status_code": 4020, "message": "invalid request"})
    assert not bridge.budget_error({"message": "HTTP status 4021"})
    assert bridge.budget_error({"status_code": 402})
    assert bridge.budget_error({"code": "budget_exceeded"})


def test_payment_budget_errors_stop_but_tpm_is_not_misclassified():
    assert bridge.budget_error({'message':'HTTP status 402 Payment Required'})
    assert bridge.budget_error({'code':'budget_exceeded'})
    assert bridge.budget_error({'type':'BudgetExceededError'})
    assert bridge.budget_error({'message':'Max budget reached'})
    assert not bridge.budget_error({'message':'HTTP status 429 tokens per minute exceeded'})
    assert not bridge.budget_error({'message':'HTTP status 429 per-minute quota exceeded'})
    assert bridge.budget_error({'message':'Quota exceeded. Check your plan and billing details.'})
    assert bridge.budget_error({'code':'credit_balance_exhausted'})


def _launch(monkeypatch):
    seen = {}
    class Child:
        stdin = object(); stdout = object()
    def launch(argv, **kwargs):
        seen['argv'] = argv; seen['env'] = kwargs.get('env')
        return Child()
    monkeypatch.setattr(bridge.subprocess, 'Popen', launch)
    monkeypatch.setattr(bridge.AppServer, 'request', lambda *args: {})
    monkeypatch.setattr(bridge.AppServer, 'write', lambda *args: None)
    for name in ('IDENTITY_SERVICE_KEY','GITHUB_TOKEN','GH_TOKEN','KUBECONFIG','RE8CH_TENANT_SESSION_TOKEN','OPENAI_API_KEY','OPENAI_BASE_URL','AGENT_TOWN_COLLEAGUE_API_KEY','AGENT_TOWN_ISOLATED_GUEST'):
        monkeypatch.delenv(name, raising=False)
    return seen


def test_chatgpt_account_uses_official_sign_in_without_gateway(tmp_path, monkeypatch):
    seen = _launch(monkeypatch)
    monkeypatch.setenv('AGENT_TOWN_MODEL_AUTH', 'chatgpt-account')
    monkeypatch.setenv('CODEX_HOME', str(tmp_path))
    with pytest.raises(ValueError):
        bridge.AppServer()  # owner has not signed in yet
    auth = tmp_path/'auth.json'
    auth.write_text('{}'); auth.chmod(0o644)
    with pytest.raises(ValueError):
        bridge.AppServer()  # sign-in file must stay private
    auth.chmod(0o600)
    bridge.AppServer()
    assert 'forced_login_method="chatgpt"' in seen['argv']
    assert not any(arg.startswith('model_providers.ruiqi') for arg in seen['argv'])
    monkeypatch.setenv('OPENAI_API_KEY', 'gateway-key')
    with pytest.raises(ValueError):
        bridge.AppServer()  # never silently falls back to an API key
    monkeypatch.setenv('AGENT_TOWN_MODEL_AUTH', 'pooled')
    with pytest.raises(ValueError):
        bridge.model_auth()


def test_subscription_limit_is_detected_independently_of_language():
    assert bridge.usage_window_error({"codexErrorInfo": "usageLimitExceeded", "message": "已达到使用上限"})
    assert bridge.usage_window_error({"code": "usage_limit_reached"})
    assert not bridge.usage_window_error({"message": "HTTP 402 Payment Required"})
    assert not bridge.usage_window_error({"message": "HTTP 429 tokens per minute exceeded"})


def test_subscription_window_pauses_and_resumes_without_switching(tmp_path, monkeypatch):
    monkeypatch.setenv('AGENT_TOWN_COLLEAGUE_EXPIRES_AT', '2099-01-01T00:00:00Z')
    assert bridge.usage_window_error({'codexErrorInfo': 'usageLimitExceeded', 'message': "You've hit your usage limit"})
    assert not bridge.usage_window_error({'message': 'HTTP status 402 Payment Required'})
    assert bridge.pause_until('{"resets_in_seconds": 120}') < bridge.time.time() + 200
    bridge.atomic(tmp_path/'subscription-pause.json', {'until': bridge.time.time() + 600})
    with pytest.raises(bridge.SubscriptionWindowExhausted):
        bridge.inference_window(tmp_path)
    bridge.atomic(tmp_path/'subscription-pause.json', {'until': bridge.time.time() - 1})
    bridge.inference_window(tmp_path)
    assert not (tmp_path/'subscription-pause.json').exists()
    assert not (tmp_path/'provider-stop.json').exists()


@pytest.mark.parametrize(("response", "seconds"), [
    ({"resetsInSeconds": 120}, 120),
    ('{"resets_in_seconds":   120}', 120),
    ('{"resetsAfterSeconds" :    "1"}', 1),
    ({"resets_after_seconds": 9999999}, 9999999),
    ({"resetsInSeconds": 12345678}, 3600),
    ('{"resets_in_seconds": 12345678}', 3600),
    ({}, 3600),
])
def test_subscription_reset_interval(monkeypatch, response, seconds):
    monkeypatch.setattr(bridge.time, "time", lambda: 1000.5)
    assert bridge.pause_until(response) == 1000.5 + seconds


@pytest.mark.parametrize('direct', [True, False])
@pytest.mark.parametrize('rpc_error', [True, False])
@pytest.mark.parametrize('message', ['No credits remaining; Bearer PRIVATE_FIXTURE',
                                    'Quota exceeded. Check your plan and billing details.'])
def test_native_inbox_credit_stop_and_recovery(tmp_path, monkeypatch, rpc_error, direct, message):
    from unittest.mock import Mock
    for name in ('CODEX_HOME', 'AGENT_TOWN_DRIVER_HOME'):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.setenv('CENTURION_NATIVE', '1')
    monkeypatch.setenv('CENTURION_MODEL_SOURCE', 'litellm' if direct else 'gateway')
    monkeypatch.setenv('AGENT_TOWN_COLLEAGUE_EXPIRES_AT', '2099-01-01T00:00:00Z')
    monkeypatch.setenv('AGENT_TOWN_AGENT_REF', 'fixture')
    monkeypatch.setattr(bridge, 'served_models', lambda: None)
    server = Mock()
    server.process.poll.return_value = None
    server.request.return_value = {'thread': {'id': 'test'}}
    monkeypatch.setattr(bridge, 'SERVER', server)
    monkeypatch.setattr(bridge, 'AppServer', Mock(return_value=server))
    event = dict(envelope(), task_ref='centurion-inbox', source_repository='8iops/agent-gitops',
                 source_url='https://github.com/8iops/agent-gitops/issues/1301')
    error = {'message': message}
    assert bridge.budget_error(error)
    if rpc_error:
        server.request.side_effect = bridge.ProviderBudgetExhausted('PRIVATE_FIXTURE')
    else:
        server.receive.return_value = {'params': {'turn': {'status': 'failed', 'error': error}}}
    receipt = bridge.run_event(event)
    assert receipt['status'] == 'completed' and receipt['task_result'] == 'BLOCKED'
    assert '额度' in receipt['publicReply'] and 'PRIVATE_FIXTURE' not in json.dumps(receipt)
    marker = tmp_path / 'provider-stop.json'
    calls = server.request.call_count
    assert bridge.run_event(event) == receipt
    if direct:
        assert not marker.exists()
    else:
        assert json.loads(marker.read_text())['automatic_provider_or_token_switch'] is False
        assert bridge.run_event(dict(event, event_id='second'))['provider_budget_stopped']
        marker.unlink()
    assert server.request.call_count == calls
    bridge.AppServer.assert_not_called()
    assert bridge.run_event(event) == receipt
    server.request.side_effect = None
    server.receive.return_value = {'params': {'turn': {'status': 'completed'}}}
    assert bridge.run_event(dict(event, event_id='fresh'))['turn_status'] == 'completed'

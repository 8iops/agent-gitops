from pathlib import Path
import hashlib
import json
import runpy

events = runpy.run_path(str(Path(__file__).resolve().parents[1] / "runtime/agent-town/history.py"))["events"]


def test_retained_archive_excludes_private_items_and_marks_corrupt_records(tmp_path):
    records = tmp_path / 'event-checkpoints'
    records.mkdir()
    archive = tmp_path / 'archived_sessions'
    archive.mkdir()
    (records / (hashlib.sha256(b'task').hexdigest()+'.json')).write_text(json.dumps(
        dict(event_id='task', task_ref='centurion-onboarding', thread_id='thread', status='completed')))
    rows = [dict(type='session_meta', payload=dict(id='thread'))]
    for item in [dict(type='Reasoning',raw_content='private'),dict(type='McpToolCall',tool='lookup',arguments='private',result='private'),
                 dict(type='AgentMessage',phase='final_answer',content=[dict(text='ok'*7000)]),
                 dict(type='AgentMessage',phase='commentary',content=[dict(text='password: private')])]:
        rows.append(dict(type='event_msg', timestamp='2026-12-21T10:00:00Z',
                         payload=dict(type='item_completed',item=item,turn_id='turn')))
    (archive/'test.jsonl').write_text('\n'.join(map(json.dumps,rows))+'\ntruncated')
    output=list(events(tmp_path))
    assert output==list(events(tmp_path))
    assert 'private' not in json.dumps(output)
    assert output[0]['data']['tool']=='lookup'
    assert ''.join(row['data']['text'] for row in output if row['kind']=='final_answer')=='ok'*7000
    assert output[-1]['data']['unreadable']==1


def test_public_plan_and_installation_token():
    project = events.__globals__['project']
    item = dict(type='Plan', text='verify access')
    row = dict(type='event_msg', payload=dict(type='item_completed', item=item))
    assert project(row, 'centurion-onboarding')[1]['text'] == 'verify access'
    assert project(row, 'centurion-inbox') is None
    item['text'] = 'ghs_' + 'x'*40
    assert 'ghs_' not in str(project(row, 'centurion-onboarding'))


def test_only_explicit_final_outcome_counts():
    result = runpy.run_path(str(Path(__file__).resolve().parents[1] / "runtime/agent-town/bridge.py"))["final_result"]
    assert result("核验完成\n**RESULT：ready**") == 'READY'
    assert result("RESULT: READY\nRESULT: BLOCKED") == 'BLOCKED'
    assert result("RESULT: READY\n未能登录") == 'UNKNOWN'
    assert result("RESULT: 已切换") == 'UNKNOWN'
    assert result(None) == 'UNKNOWN'
    assert result("RESULT: NO_ACTION") == 'NO_ACTION'


def test_native_tool_duration_without_raw_failure():
    project = events.__globals__["project"]
    item = dict(type="McpToolCall", tool="dynamic_skill_search", status="failed",
                duration=dict(secs=1, nanos=551892383), error="private")
    row = dict(type="event_msg", payload=dict(type="item_completed", item=item))
    assert project(row, "centurion-onboarding") == ("tool", dict(
        type="McpToolCall", tool="dynamic_skill_search", status="failed", duration_ms=1551))


def test_checkpoint_names_the_deployments_and_image_only_when_recorded(tmp_path):
    records = tmp_path / 'event-checkpoints'
    records.mkdir()
    path = records / (hashlib.sha256(b'task').hexdigest() + '.json')
    value = dict(event_id='task', task_ref='centurion-work', status='completed')
    path.write_text(json.dumps(value))
    assert not {'image_digest', 'served_models'} & set(list(events(tmp_path))[-1]['data'])
    value.update(image_digest='sha256:' + 'a' * 64, served_models={'openai/b': 2, 'openai/a': 1, 'x y': 3})
    path.write_text(json.dumps(value))
    data = list(events(tmp_path))[-1]['data']
    assert data['image_digest'] == value['image_digest']
    assert data['served_models'] == 'openai/a:1,openai/b:2,unknown:3'

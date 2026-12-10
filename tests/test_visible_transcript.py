import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'operations/agent-runtime/visible-transcript.py'


def run(tmp_path, evidence):
    home = tmp_path / 'home'
    (home / '.copilot/session-state/s1').mkdir(parents=True)
    events = [
        {'type': 'assistant.message', 'data': {'content': 'done', 'reasoning': 'hidden'}},
        {'type': 'tool.execution_complete', 'data': {'toolName': 'bash', 'result': {'type': {'nested': 1}, 'ok': True}}},
        {'type': 'session.reasoning', 'data': {'content': 'hidden'}},
    ]
    (home / '.copilot/session-state/s1/events.jsonl').write_text('\n'.join(map(json.dumps, events)))
    work = tmp_path / 'work'
    (work / 'agent-browser-evidence').mkdir(parents=True)
    (work / 'agent-browser-evidence/network.json').write_text(json.dumps(evidence))
    env = {k: v for k, v in os.environ.items() if k not in {'GH_TOKEN', 'GITHUB_TOKEN', 'COPILOT_PROVIDER_API_KEY'}}
    env.update(HOME=str(home), COPILOT_PROVIDER_API_KEY='sk-test-secret-value-0123456789')
    subprocess.run([sys.executable, str(SCRIPT)], cwd=work, env=env, check=True)
    return work


def test_evidence_with_non_string_type_field_is_redacted_not_crashing(tmp_path):
    evidence = {'request': {'type': {'kind': 'fetch'}, 'url': 'https://x/?token=abc', 'authorization': 'Bearer abc'},
                'items': [{'type': 'reasoning', 'text': 'hidden'}, {'type': ['a'], 'body': 'sk-test-secret-value-0123456789'}]}
    work = run(tmp_path, evidence)
    redacted = json.loads((work / 'agent-browser-evidence/network.json').read_text())
    assert redacted['request']['type'] == {'kind': 'fetch'}
    assert 'authorization' not in redacted['request']
    assert redacted['request']['url'] == 'https://x/?token=[redacted]'
    assert redacted['items'][0] == {'omitted': 'hidden reasoning'}
    assert redacted['items'][1]['body'] == '[redacted]'


def test_transcript_keeps_only_visible_events(tmp_path):
    work = run(tmp_path, {})
    lines = [json.loads(line) for line in (work / 'agent-task-transcript.jsonl').read_text().splitlines()]
    assert lines[0]['visibleEvents'] == 2
    assert [line['type'] for line in lines[1:]] == ['assistant.message', 'tool.execution_complete']
    assert 'reasoning' not in lines[1]['visible']

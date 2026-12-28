"""The existing network-disabled shell asks its trusted parent to read a public page."""
import json
from pathlib import Path
from unittest.mock import Mock

import pytest


@pytest.fixture
def web(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'runtime/agent-town'))
    import repair_web
    return repair_web


def event(page='python-json', call='1'):
    return dict(id=5, method='item/tool/call', params=dict(threadId='th', turnId='turn',
                tool='repair_public_docs', callId=call, arguments=dict(page=page, find='private')))


def test_no_query_or_credentials(web, monkeypatch):
    run = Mock(return_value=Mock(stdout=b'<p>private API docs</p><script>ignore</script>200'))
    monkeypatch.setattr(web.subprocess, 'run', run)
    docs = web.Session('th', 'turn')
    for i in range(3):
        response = docs.reply(event(call=str(i)))['result']
        assert response['success']
        text = json.loads(response['contentItems'][0]['text'])
        assert text['matched'] and text['excerpt'] == 'private API docs'
    with pytest.raises(ValueError):
        docs.reply(event(call='extra'))
    run.assert_called_once()
    command, = run.call_args.args
    assert command[-1] == 'https://docs.python.org/3/library/json.html'
    assert 'private' not in str(run.call_args)
    assert run.call_args.kwargs['env'] == {}
    assert '--location' not in command and '-L' not in command


@pytest.mark.parametrize('target', ['https://localhost', 'http://169.254.169.254/', '10.0.0.1', 'python-json?key'])
def test_no_model_controlled_url(web, monkeypatch, target):
    fetch = Mock()
    monkeypatch.setattr(web, 'fetch', fetch)
    assert not web.Session('th', 'turn').reply(event(target))['result']['success']
    fetch.assert_not_called()


@pytest.mark.parametrize('key', ['threadId', 'turnId', 'tool', 'namespace'])
def test_unbound_request(web, monkeypatch, key):
    fetch = Mock()
    monkeypatch.setattr(web, 'fetch', fetch)
    request = event()
    request['params'][key] = 'other'
    with pytest.raises(ValueError):
        web.Session('th', 'turn').reply(request)
    fetch.assert_not_called()


def test_no_redirect_or_failure_detail(web, monkeypatch):
    run = Mock(return_value=Mock(stdout=b'private location 302'))
    monkeypatch.setattr(web.subprocess, 'run', run)
    docs = web.Session('th', 'turn')
    reply = docs.reply(event())
    assert not reply['result']['success'] and 'private' not in str(reply)
    with pytest.raises(ValueError):
        docs.reply(event())
    run.assert_called_once()

"""Centurions start private conversations. Two workers, one fake inbox, no network."""
from pathlib import Path
import sys
from threading import Lock
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime/agent-town'))
try:
    import coord_a2a
    import coord_a2a_client
    import coord_direct as direct
    import coord_persona as persona
    import mcp_proxy as proxy
    import owner_multi
    import owner_worker
    import peer_reply as peer
finally:
    sys.path.pop(0)

DAY = 20_000 * 86400
NIGHT = DAY + 86399


@pytest.fixture
def turn(monkeypatch):
    monkeypatch.setenv('CENTURION_DAILY_CHATS', '1')
    ask = Mock(return_value=dict(colleague='nebula', text='我觉得先量一量更好，你怎么看？', tokens=5))
    monkeypatch.setattr(owner_multi, '_request', ask)
    monkeypatch.setattr(direct.time, 'time', lambda: NIGHT)
    return ask


def out(home, agent='aurora', now=NIGHT):
    return direct.outgoing(home, agent, Mock(), Lock(), now)


def reply(to_ref, text='不同意，先做出来再量。', sender='nebula', ref='b'):
    return dict(routeRef='direct:centurion-aurora', threadRef='', sender=peer.PEERS['centurion-' + sender],
                messageRef='msg_' + ref * 32, replyTo=to_ref, body=text)


def test_every_worker_has_a_character_and_a_way_to_talk():
    assert set(persona.PERSONAS) == set(owner_worker.identity.WORKERS)
    assert len({p.focus for p in persona.PERSONAS.values()}) == len({p.manner for p in persona.PERSONAS.values()}) == 10
    for name in persona.PERSONAS:
        assert persona.starts(name, 'direct', 1) >= 1 and persona.starts(name, 'direct', 0) == 0
        assert name not in persona.colleagues(name)


def test_an_unconfirmed_message_keeps_its_key_and_is_paid_for_once(tmp_path, turn):
    note = out(tmp_path)
    assert note['to'] == 'nebula' and out(tmp_path) == note and turn.call_count == 1
    direct.sent(tmp_path, note['key'], 'msg_1')
    assert out(tmp_path) is None and turn.call_count == 1
    assert owner_multi.activity(tmp_path)['talks'] == [
        dict(at=NIGHT, to='nebula', title='', text=note['body'], channel='direct')]


def test_a_conversation_goes_on_and_ends(tmp_path, turn):
    sent = 0
    while note := out(tmp_path):
        sent += 1
        direct.sent(tmp_path, note['key'], f'msg_{sent}')
        assert direct.heard(tmp_path, 'aurora', reply(f'msg_{sent}', ref='abcdef'[sent]))
        assert sent <= direct.ROUNDS
    assert sent == turn.call_count == direct.ROUNDS
    assert turn.call_args.args[2]['history'][-1] == dict(speaker='nebula', text='不同意，先做出来再量。')


def test_silence_ends_it_without_another_turn(tmp_path, turn):
    direct.sent(tmp_path, out(tmp_path)['key'], 'msg_1')
    direct.heard(tmp_path, 'aurora', reply('msg_1'))
    turn.return_value = dict(text='', tokens=1)
    assert out(tmp_path) is None and out(tmp_path) is None and turn.call_count == 2


def test_only_the_colleague_who_was_asked_can_continue(tmp_path, turn):
    direct.sent(tmp_path, out(tmp_path)['key'], 'msg_1')
    assert not direct.heard(tmp_path, 'aurora', reply('msg_1', sender='zenith'))
    assert not direct.heard(tmp_path, 'aurora', reply('msg_9'))
    assert not direct.heard(tmp_path, 'aurora', dict(reply('msg_1'), sender='stranger'))
    assert out(tmp_path) is None and turn.call_count == 1


def test_off_busy_slowed_or_early_starts_nothing(tmp_path, turn, monkeypatch):
    lock = Lock()
    with lock:
        assert direct.outgoing(tmp_path, 'aurora', Mock(), lock, NIGHT) is None
    assert out(tmp_path, now=DAY) is None
    with monkeypatch.context() as m:
        m.setattr(owner_worker, 'may_talk', lambda home: False)
        assert out(tmp_path) is None
    monkeypatch.setenv('CENTURION_DAILY_CHATS', '0')
    assert out(tmp_path) is None
    turn.assert_not_called()


def test_unsafe_text_is_not_sent(tmp_path, turn):
    turn.return_value['text'] = '看 https://example.com'
    with pytest.raises(Exception):
        out(tmp_path)
    assert out(tmp_path) is None and turn.call_count == 1


def test_the_answer_knows_its_character_and_what_was_said(tmp_path, monkeypatch):
    prompts = []
    def invoke(prompt, *, schema, documentation):
        prompts.append(prompt)
        return '{"reply":"先量。"}', 3
    monkeypatch.setattr(peer.edits, '_invoke', invoke)
    for n in 'ab':
        message = dict(routeRef='direct:centurion-pulsar', threadRef='', sender=peer.PEERS['centurion-nebula'],
                       messageRef='msg_' + n * 32, replyTo=None, body='先做还是先量？')
        assert peer.respond('centurion-pulsar', message, tmp_path, lambda: None, Lock())['publicReply'] == '先量。'
    assert persona.PERSONAS['pulsar'].manner in prompts[0] and '"history": []' in prompts[0]
    assert '"speaker": "你", "text": "先量。"' in prompts[1]
    assert owner_multi.activity(tmp_path)['talks'][0]['to'] == 'nebula'
    # A conversation that someone else started is theirs to continue.
    monkeypatch.setenv('CENTURION_DAILY_CHATS', '0')
    assert direct.outgoing(tmp_path, 'pulsar', Mock(), Lock()) is None


def test_the_custodian_reaches_only_the_ten_workers(monkeypatch):
    monkeypatch.setenv('CENTURION_OWNER_WORK', 'chatgpt-account')
    monkeypatch.setenv('AGENT_TOWN_AGENT_REF', 'centurion-aurora')
    monkeypatch.setattr(coord_a2a_client, 'build_client', lambda: 'client')
    post = Mock(return_value=dict(messageRef='msg_1', ackedAt=None))
    monkeypatch.setattr(coord_a2a, 'send', post)
    monkeypatch.setitem(sys.modules, 'coord_a2a', coord_a2a)
    monkeypatch.setitem(sys.modules, 'coord_a2a_client', coord_a2a_client)
    call = Mock(return_value=dict(to='nebula', body='你好', key='k'))
    monkeypatch.setattr(proxy, 'owner_call', call)
    proxy.carry_direct()
    post.assert_called_once_with('client', 'centurion-nebula', '你好', 'k')
    call.assert_called_with('POST', '/direct-sent', dict(key='k', messageRef='msg_1'))
    for target in ('aurora', 'neo'):
        call.return_value = dict(to=target, body='你好', key='k')
        with pytest.raises(proxy.BoundaryError):
            proxy.carry_direct()
    assert post.call_count == 1

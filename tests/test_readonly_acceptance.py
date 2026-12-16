import importlib.util
from pathlib import Path

import pytest

path = Path(__file__).resolve().parents[1] / 'operations/agent-runtime/collaboration.py'
spec = importlib.util.spec_from_file_location('collaboration', path)
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def stream(cases=bench.CONTINUOUS):
    rows = []
    for n, subject in enumerate(bench.SUBJECTS, 1):
        for case, (observer, action, result) in cases.items():
            correlation = f'{len(rows):064x}'
            for role, fact in [('agent', action), (observer, result)]:
                rows.append(dict(run='trial', subject=subject, case=case, role=role,
                                 fact=fact, binding=f'{n:064x}', correlation=correlation,
                                 receipt=f'{len(rows):064x}', observedAt=(
                                     99 if case in bench.READ_ONLY else 86500 if case == 'soak' else 110),
                                 intervals=[[100, 200], [200, 86500]], coveredSeconds=86400,
                                 lost=0, duplicateEffects=0, idleTurns=0, unauthorized=0,
                                 sent=0, markedRead=0))
    return rows


def verify(rows):
    return bench.joint_score('trial', rows, 'read-only-24h')


def test_read_only_does_not_require_writes_or_claim_soak():
    rows = stream(bench.READ_ONLY)
    report = bench.joint_score('trial', rows, 'read-only')
    assert len(report) == 3
    assert all(len(r) == 6 and set(r.values()) == {'matched'} for r in report.values())
    assert verify(rows)['scout']['soak'] == 'missing'
    assert verify(rows[:-1])['scout']['directory-scout'] == 'missing'
    assert 'one-threaded-reply' in bench.CASES['mail']


def test_joint_success_and_wrong_fact():
    rows = stream()
    assert all(set(r.values()) == {'matched'} for r in verify(rows).values())
    rows[1]['fact'] = 'one-threaded-reply'
    assert verify(rows)['courier']['mail'] == 'failed'


@pytest.mark.parametrize('key,value', [
    ('binding', f'{2:064x}'), ('receipt', f'{1:064x}'),
    ('correlation', f'{2:064x}'), ('observedAt', 101),
])
def test_reject_replay_or_premature_start(key, value):
    rows = stream()
    rows[0][key] = value
    with pytest.raises(ValueError):
        verify(rows)


@pytest.mark.parametrize('field', ['sent', 'markedRead'])
def test_monitor_denies_side_effects(field):
    rows = stream()
    rows[-1][field] = 1
    with pytest.raises(ValueError):
        verify(rows)


def test_disjoint_monitor_and_stale_recovery():
    rows = stream()
    rows[-1].update(intervals=[[101, 86501]], observedAt=86501)
    assert all(r['soak'] == 'failed' for r in verify(rows).values())
    rows[-3]['observedAt'] = 98
    assert verify(rows)['scout']['recovery'] == 'failed'

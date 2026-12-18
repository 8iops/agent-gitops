import json
from pathlib import Path
import runpy
import subprocess
import sys

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / 'operations/agent-runtime/collaboration.py'
bench = runpy.run_path(str(SCRIPT))


def observations():
    rows = []
    for index, subject in enumerate(bench['HIVE_SUBJECTS'], 1):
        for case, (peer, action, result) in bench['HIVE'].items():
            correlation = f'{len(rows):064x}'
            for role, fact in [('agent', action), (peer, result)]:
                row = dict(run='trial', subject=subject, case=case, role=role,
                           binding=f'{index:064x}', receipt=f'{len(rows):064x}',
                           correlation=correlation, fact=fact,
                           observedAt=86500 if case == 'soak' else 150)
                if role == 'monitor':
                    row.update(intervals=[[100, 86500]], coveredSeconds=86400,
                               lost=0, duplicateEffects=0, idleTurns=0, unauthorized=0)
                rows.append(row)
    return rows


def report(rows):
    return bench['joint_score']('trial', rows, 'hive-24h')


def test_cli_requires_ten_complete_pairs_and_hides_private_receipts():
    rows = observations()
    for sample, expected in [(rows, 0), (rows[1:], 1),
                             ([r for r in rows if r['subject'] != 'agent-10'], 1)]:
        p = subprocess.run([sys.executable, str(SCRIPT), 'trial', '--profile', 'hive-24h'],
                           input=''.join(json.dumps(r) + '\n' for r in sample),
                           capture_output=True, text=True)
        assert p.returncode == expected
        assert len(json.loads(p.stdout)) == 10
        assert rows[0]['receipt'] not in p.stdout


@pytest.mark.parametrize('field', ['receipt', 'binding', 'correlation'])
def test_reused_evidence_rejected(field):
    rows = observations()
    rows[-1][field] = rows[0][field]
    with pytest.raises(ValueError):
        report(rows)


def test_joint_coverage_and_actual_exchange_required():
    rows = observations()
    rows[0]['observedAt'] = 99
    assert report(rows)['agent-01']['inbox'] == 'failed'
    rows[-1]['intervals'] = [[99, 86499]]
    assert all(r['soak'] == 'failed' for r in report(rows).values())


def test_monitor_cannot_attest_future_coverage_or_hide_replays():
    rows = observations()
    rows[-1]['duplicateEffects'] = 1
    assert report(rows)['agent-10']['soak'] == 'failed'
    rows[-1]['observedAt'] = 86499
    with pytest.raises(ValueError):
        report(rows)

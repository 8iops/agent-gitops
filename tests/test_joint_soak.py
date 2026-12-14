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
    for subject in ('courier', 'host', 'scout'):
        for i, (case, (peer, action, result)) in enumerate(bench['CASES'].items()):
            for role, fact in [('agent', action), (peer, result)]:
                row = dict(run='test', subject=subject, case=case, role=role,
                           fact=fact, receipt=f'{len(rows):064x}', correlation=f'{i:064x}')
                if role == 'monitor':
                    row.update(intervals=[[1, 100], [100, 86401]], coveredSeconds=86400,
                               lost=0, duplicateEffects=0, idleTurns=0, unauthorized=0)
                rows.append(row)
    return rows


def test_joint_cli():
    rows = observations()
    for sample, expected in [(rows, 0), (rows[:-1], 1), ([], 1)]:
        p = subprocess.run([sys.executable, str(SCRIPT), 'test'], capture_output=True,
                           input=''.join(json.dumps(r) + '\n' for r in sample), text=True)
        assert p.returncode == expected
        assert len(json.loads(p.stdout)) == 3


def test_individually_long_but_insufficient_overlap():
    rows = observations()
    rows[-1]['intervals'] = [[2, 86402]]
    assert all(v['soak'] == 'failed' for v in bench['joint_score']('test', rows).values())


@pytest.mark.parametrize('bad', [
    {'receipt': '0' * 64}, {'coveredSeconds': 86401}, {'intervals': []},
    {'intervals': [[1, 99], [100, 86401]]}, {'intervals': [[1, 101], [100, 86401]]},
    {'intervals': [[True, 86401]]}, {'intervals': [[10**12, 10**12 + 86400]]},
])
def test_invalid_monitor(bad):
    rows = observations()
    rows[-1].update(bad)
    with pytest.raises(ValueError):
        bench['joint_score']('test', rows)

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('cube_xfs_growth', ROOT / 'operations/cube-recovery/grow_node_xfs.py')
growth = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(growth)


def state():
    return dict(parentMount=['/', '/dev/mapper/ubuntu--vg-ubuntu--lv', 'ext4'], rootDevice=True, loopInodeMatches=True, regularFile=True, backingFile=str(growth.BACKING), mountSource=growth.LOOP,
                filesystem='xfs', fileBytes=growth.OLD, loopBytes=growth.OLD,
                filesystemBytes=growth.OLD, parentAvailableBytes=growth.PARENT_FLOOR + growth.TARGET - growth.OLD)


def test_growth_keeps_parent_floor_and_exact_target():
    result = growth.plan(state())
    assert result['growBytes'] == 12 * growth.GIB
    assert result['parentAvailableAfterBytes'] == growth.PARENT_FLOOR


@pytest.mark.parametrize('field,value', [
    ('parentMount', ['/', '/dev/sda2', 'ext4']), ('rootDevice', False), ('loopInodeMatches', False),
    ('regularFile', False), ('backingFile', '/data/some-other-image'),
    ('mountSource', '/dev/sda2'), ('filesystem', 'ext4'),
    ('fileBytes', growth.OLD - 1), ('loopBytes', growth.TARGET),
    ('filesystemBytes', growth.TARGET), ('parentAvailableBytes', growth.PARENT_FLOOR + growth.TARGET - growth.OLD - 1),
])
def test_unexpected_authority_partial_growth_or_insufficient_space_is_rejected(field, value):
    observed = state()
    observed[field] = value
    with pytest.raises(ValueError):
        growth.plan(observed)


def test_completed_growth_is_idempotent_without_commands(monkeypatch):
    observed = state()
    for field in ('fileBytes', 'loopBytes', 'filesystemBytes'):
        observed[field] = growth.TARGET
    monkeypatch.setattr(growth.subprocess, 'run', lambda *a, **k: pytest.fail('idempotent replay mutated storage'))
    approved = growth.plan(observed)
    assert approved['growBytes'] == 0
    assert growth.execute(observed, approved) is observed


def test_execution_only_allocates_tail_then_refreshes_loop_and_grows_xfs(monkeypatch):
    from types import SimpleNamespace
    before = state() | {'inode': [7, 11]}
    after = before | {'fileBytes': growth.TARGET, 'loopBytes': growth.TARGET,
                      'filesystemBytes': growth.TARGET, 'parentAvailableBytes': growth.PARENT_FLOOR}
    calls = []
    monkeypatch.setattr(type(growth.BACKING), 'stat', lambda self: SimpleNamespace(st_dev=7, st_ino=11, st_size=growth.TARGET))
    monkeypatch.setattr(growth.os, 'statvfs', lambda _: SimpleNamespace(f_bavail=growth.PARENT_FLOOR, f_frsize=1))
    monkeypatch.setattr(growth.subprocess, 'run', lambda args, **kwargs: calls.append(args))
    monkeypatch.setattr(growth, 'command', lambda *args: str(growth.TARGET))
    monkeypatch.setattr(growth, 'inspect', lambda: after)
    assert growth.execute(before, growth.plan(before)) == after
    assert calls == [
        ['fallocate', '--offset', str(growth.OLD), '--length', str(growth.TARGET - growth.OLD), str(growth.BACKING)],
        ['losetup', '-c', growth.LOOP], ['xfs_growfs', '-d', str(growth.MOUNT)],
    ]


def test_post_allocation_floor_failure_never_shrinks_or_grows_the_device(monkeypatch):
    from types import SimpleNamespace
    before = state() | {'inode': [7, 11]}
    calls = []
    monkeypatch.setattr(type(growth.BACKING), 'stat', lambda self: SimpleNamespace(st_dev=7, st_ino=11, st_size=growth.TARGET))
    monkeypatch.setattr(growth.os, 'statvfs', lambda _: SimpleNamespace(f_bavail=growth.PARENT_FLOOR - 1, f_frsize=1))
    monkeypatch.setattr(growth.subprocess, 'run', lambda args, **kwargs: calls.append(args))
    with pytest.raises(RuntimeError, match='preserve the expanded file'):
        growth.execute(before, growth.plan(before))
    assert len(calls) == 1 and calls[0][0] == 'fallocate'

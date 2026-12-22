import subprocess
from unittest.mock import patch

import pytest

from operations.ci_image import resolve

PIN = 'public.ecr.aws/docker/library/postgres@sha256:' + 'a' * 64


def result(code, output=''):
    return subprocess.CompletedProcess(['docker'], code, stdout=output)


@pytest.mark.parametrize('repo', ['postgres', 'golang:1.25.0-alpine'])
def test_rate_limit_preserves_repository_and_digest(repo):
    ref = PIN.replace('postgres', repo)
    mirror = ref.replace('public.ecr.aws/docker/', 'docker.io/')
    with patch('subprocess.run', side_effect=[result(1), result(1, 'HTTP 429'), result(0)]) as run:
        assert resolve(ref) == mirror
        assert [call.args[0] for call in run.call_args_list] == [
            ['docker', 'image', 'inspect', ref], ['docker', 'pull', ref], ['docker', 'pull', mirror],
        ]
        assert run.call_args.kwargs['check']


def test_non_throttle_failure_propagates():
    with patch('subprocess.run', side_effect=[result(1), result(1, 'digest mismatch')]) as run:
        with pytest.raises(subprocess.CalledProcessError):
            resolve(PIN)
        assert run.call_count == 2


def test_no_fallback_for_cached_or_successful_image():
    for attempts in ([result(0)], [result(1), result(0)]):
        with patch('subprocess.run', side_effect=attempts):
            assert resolve(PIN) == PIN


def test_unpinned_rejected_before_docker():
    with pytest.raises(ValueError):
        resolve('public.ecr.aws/docker/library/postgres:latest')

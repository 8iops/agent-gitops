#!/usr/bin/env python3
"""Select healthy accepted releases using only exact state ConfigMap GETs.

This snapshot reduces empty jobs; execution must re-read and authorize its state.
"""
import argparse
import concurrent.futures
import json
from pathlib import Path
import subprocess
import tempfile
import time
import jsonschema
from unified_bundle import validate_schema

from kube_transport import transient_failure
from operation_materialize import accepted_bundle, state_configmap_name
from profile import ROOT, replay_matrix, scheduled_replay_matrix
from shared_runtime_policy import is_frozen, require_contract_write_allowed, SharedRuntimeFrozen


def read_failure(stderr):
    """Only fixed categories can enter the public job summary."""
    message = (stderr or '').lower()
    for marker, reason in (
        ('x509:', 'state-read-tls'),
        ('unauthorized', 'state-read-unauthenticated'),
        ('forbidden', 'state-read-forbidden'),
    ):
        if marker in message:
            return reason
    return 'state-read-failed'


def check_state_patch(entries, runner=subprocess.run):
    """Preflight the same named state permission the executor rechecks."""
    allowed, invalid = [], []
    for entry in entries:
        release = entry['release-id']
        argv = ['kubectl', 'auth', 'can-i', 'patch',
                'configmap/' + state_configmap_name(release), '-n', entry['namespace']]
        try:
            result = runner(argv, capture_output=True, text=True, timeout=10)
        except (subprocess.TimeoutExpired, OSError):
            invalid.append((release, 'state-patch-check-unavailable'))
            continue
        if result.returncode == 0 and result.stdout.strip() == 'yes':
            allowed.append(entry)
        elif result.returncode == 1 and result.stdout.strip() == 'no':
            invalid.append((release, 'state-patch-denied'))
        else:
            invalid.append((release, 'state-patch-check-unavailable'))
    return allowed, invalid


def read_state(argv, runner, sleeper):
    for attempt in range(3):
        try:
            result=runner(argv,capture_output=True,text=True,timeout=10)
        except subprocess.TimeoutExpired:
            if attempt == 2:raise
        else:
            if not result.returncode or not transient_failure(result.stdout,result.stderr) or attempt == 2:
                return result
        sleeper(2 ** attempt)
    raise AssertionError('bounded state read exhausted without a result')


def select(matrix, root=ROOT, runner=subprocess.run, sleeper=time.sleep):
    selected, skipped, invalid = [], [], []
    with tempfile.TemporaryDirectory(prefix='accepted-selector-') as directory:
        def inspect(entry):
            release=entry['release-id']
            if is_frozen(release):
                return 'skipped',release,'legacy-shared-runtime-frozen',entry
            path=Path(directory)/(release+'.json')
            try:
                require_contract_write_allowed(root/entry['contract'], root=root)
                result=read_state(['kubectl','get','configmap',state_configmap_name(release),'--namespace',entry['namespace'],
                                  '--ignore-not-found','-o','json'],runner,sleeper)
                if result.returncode:
                    return 'invalid',release,read_failure(result.stderr),entry
                if not result.stdout.strip():
                    return 'skipped',release,'no-accepted-state',entry
                cm=json.loads(result.stdout)
                if not isinstance(cm,dict):raise ValueError('invalid state envelope')
                raw=cm.get('data',{}).get('accepted-state.json')
                if not raw:
                    return 'skipped',release,'no-accepted-state',entry
                state=json.loads(raw)
                validate_schema(state,"release-accepted-state.schema.json")
                if state.get('blocked') or state.get('suspended'):
                    return 'skipped',release,'blocked-or-suspended',entry
                if not state.get('acceptedDigest',state.get('healthyDigest')) or state.get('acceptedDigest',state.get('healthyDigest'))!=state.get('appliedDigest'):
                    return 'skipped',release,'not-healthy-accepted',entry
                path.write_text(json.dumps(cm))
                accepted_bundle(path,root/entry['contract'])
                return 'selected',release,'',entry
            except subprocess.TimeoutExpired:
                return 'invalid',release,'state-read-timeout',entry
            except SharedRuntimeFrozen:
                return 'skipped',release,'legacy-shared-runtime-frozen',entry
            except (subprocess.CalledProcessError, OSError):
                return 'invalid',release,'candidate-policy-read-failed',entry
            except (ValueError,KeyError,TypeError,jsonschema.ValidationError):
                return 'invalid',release,'invalid-or-changed-acceptance',entry
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4,max(1,len(matrix)))) as pool:
            results=list(pool.map(inspect,matrix))
        for kind,release,reason,entry in results:
            if kind=='selected':selected.append(entry)
            elif kind=='skipped':skipped.append((release,reason))
            else:invalid.append((release,reason))
    return selected,skipped,invalid


def scope_matrix(matrix, release_id):
    if not release_id:
        return matrix
    selected = [entry for entry in matrix if entry["release-id"] == release_id]
    if not selected:
        raise ValueError("release_id is not in the trusted replay matrix")
    return selected


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--github-output',type=Path,required=True)
    parser.add_argument('--summary',type=Path,required=True)
    parser.add_argument('--release-id', default='')
    args=parser.parse_args()
    matrix = replay_matrix()
    matrix = scope_matrix(matrix, args.release_id) if args.release_id else scheduled_replay_matrix(matrix)
    selected,skipped,invalid=select(matrix)
    selected, denied = check_state_patch(selected)
    invalid.extend(denied)
    with args.github_output.open('a') as output:
        output.write('matrix='+json.dumps({'include':selected},separators=(',',':'))+'\n')
        output.write('has-accepted='+('true' if selected else 'false')+'\n')
        output.write(f'invalid={len(invalid)}\n')
    with args.summary.open('a') as summary:
        summary.write(f'Accepted agent-runtime selection: {len(selected)} eligible, {len(skipped)} skipped, {len(invalid)} invalid.\n\n')
        for release,reason in skipped+invalid:
            summary.write(f'- `{release}`: {reason}\n')
    for release,reason in invalid:
        print(f'::warning title=Agent runtime acceptance selection::{release}: {reason}')


if __name__=='__main__':
    main()

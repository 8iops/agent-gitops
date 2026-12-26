import test from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {validateTask} from '../operations/agent-runtime/task-contract.mjs';
import {createCorrelator} from '../operations/agent-runtime/task-correlation.mjs';

const hash = text => createHash('sha256').update(text).digest('hex');
const scope = {tenant:'tenant-A', revision:'a'.repeat(40), scenario:'s-013', run:'r-07'};
const task = {repository:'8iops/agent-gitops', revision:scope.revision,
  agent:'centurion-pulsar', sourceUrl:'https://github.com/8iops/agent-gitops/issues/1364'};
function fixture(fields = {}) {
  const raw = JSON.stringify({...validateTask(task), patchSHA256:hash(''), hasChanges:false,
    publication:'not-published', runtimeAcceptance:'not-performed',
    fixedPythonChecks:'not-run', collectorDiagnostics:[], collectorAcceptance:'accepted', ...fields});
  const taskSHA256 = hash(raw);
  const observer = 'customer-reader';
  const effectSHA256 = hash('persisted-fixture');
  return [{...scope, task, observer, taskSHA256, effectSHA256}, [
    {...scope, kind:'task', sequence:1, status:'success', raw},
    {...scope, kind:'readback', sequence:2, status:'success', observer,
      taskSHA256, receipt:hash('observation'), effectSHA256},
  ]];
}

for (const key of Object.keys(scope)) {
  for (const index of [0, 1]) test(`exact ${key} on event ${index}`, () => {
    const [expected, events] = fixture();
    events[index][key] += 'x';
    assert.equal(createCorrelator()(expected, events), key + '-mismatch');
  });
}

for (const [reason, change] of [
  ['unverified', rows => rows.splice(0)],
  ['missing-readback', rows => rows.pop()],
  ['out-of-order', rows => rows.reverse()],
  ['out-of-order', rows => rows[1].sequence = 1],
  ['duplicate', rows => rows.unshift(rows[0])],
  ['duplicate', rows => rows.push(rows[1])],
  ['task-failed', rows => rows[0].status = 'failed'],
  ['unverified', rows => rows[0].status = 'pending'],
  ['artifact-mismatch', rows => rows[0].raw += ' '],
  ['unbound-readback', rows => rows[1].observer = task.agent],
  ['unbound-readback', rows => rows[1].taskSHA256 = hash('other')],
  ['unbound-readback', rows => rows[1].receipt = rows[1].taskSHA256],
  ['readback-failed', rows => rows[1].status = 'failed'],
  ['unverified', rows => delete rows[1].effectSHA256],
  ['effect-mismatch', rows => rows[1].effectSHA256 = hash('absent')],
]) test(reason + ' ' + change, () => {
  const [expected, events] = fixture();
  change(events);
  assert.equal(createCorrelator()(expected, events), reason);
});

test('native source and collector verdict survive an outer success', () => {
  assert.equal(createCorrelator()(...fixture({revision:'b'.repeat(40)})), 'source-mismatch');
  assert.equal(createCorrelator()(...fixture({collectorAcceptance:'rejected'})), 'task-failed');
  assert.equal(createCorrelator()(...fixture({collectorAcceptance:null})), 'unverified');
});

test('only complete matches consume IDs, including across restored captures', () => {
  const seen = new Set();
  const check = createCorrelator(seen);
  const [expected, events] = fixture();
  assert.equal(check(expected, events.slice(0, 1)), 'missing-readback');
  assert.equal(seen.size, 0);
  assert.equal(check(expected, events), 'matched');
  assert.equal(check(expected, events), 'replay');
  for (const id of seen) {
    assert.equal(createCorrelator(new Set([id]))(expected, events), 'replay');
  }
  assert.equal(seen.size, 3);
});

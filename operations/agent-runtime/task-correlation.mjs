import {createHash} from 'node:crypto';
import {validateTask} from './task-contract.mjs';

const dimensions = ['tenant', 'revision', 'scenario', 'run'];
const digest = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
const token = value => typeof value === 'string' && /^[A-Za-z0-9_.:-]{1,128}$/.test(value);
const sha = text => createHash('sha256').update(text).digest('hex');

// One complete ordered capture per call. The trusted capture adapter supplies
// the expected artifact digest and scope (absent from the native receipt).
// Keep this instance across captures or restore prior accepted IDs via seen.
// No dispatch, retries, raw evidence in reports, or runtime qualification.
export function createCorrelator(seen = new Set()) {
  return function correlate(expected, events) {
    if (!dimensions.every(key => token(expected?.[key])) ||
        !digest(expected.taskSHA256) || !digest(expected.effectSHA256) ||
        !token(expected.observer) || !Array.isArray(events)) return 'invalid-input';

    let source;
    try {
      source = validateTask(expected.task);
    } catch {
      return 'invalid-source';
    }
    if (source.revision !== expected.revision) return 'revision-mismatch';
    if (source.agent === expected.observer) return 'same-observer';

    const scope = JSON.stringify(dimensions.map(key => expected[key]));
    const ids = [scope, expected.taskSHA256];
    for (const [index, event] of events.entries()) {
      if (!['task', 'readback'].includes(event?.kind)) return 'invalid-event';
      for (const key of dimensions) {
        if (event[key] !== expected[key]) return key + '-mismatch';
      }
      if (index === 0 && event.kind !== 'task') return 'out-of-order';
      if (index > 1 || (index === 1 && event.kind === 'task')) return 'duplicate';
      if (!Number.isSafeInteger(event.sequence) || event.sequence < 0) return 'invalid-sequence';
      if (index && event.sequence <= events[0].sequence) return 'out-of-order';
    }

    if (!events.length) return 'unverified';
    const [task, read] = events;
    if (typeof task.raw !== 'string' || sha(task.raw) !== expected.taskSHA256)
      return 'artifact-mismatch';
    let receipt;
    try {
      receipt = JSON.parse(task.raw);
    } catch {
      return 'invalid-receipt';
    }
    if (!Object.keys(source).every(key => receipt?.[key] === source[key]))
      return 'source-mismatch';
    if (task.status === 'failed' || receipt.collectorAcceptance === 'rejected')
      return 'task-failed';
    if (task.status !== 'success' || receipt.collectorAcceptance !== 'accepted' ||
        !digest(receipt.patchSHA256) || typeof receipt.hasChanges !== 'boolean')
      return 'unverified';
    if (!read) return 'missing-readback';
    if (read.observer !== expected.observer || read.taskSHA256 !== expected.taskSHA256 ||
        !digest(read.receipt) || read.receipt === read.taskSHA256) return 'unbound-readback';
    if (read.status === 'failed') return 'readback-failed';
    if (read.status !== 'success' || !digest(read.effectSHA256)) return 'unverified';
    if (read.effectSHA256 !== expected.effectSHA256) return 'effect-mismatch';

    ids.push(read.receipt);
    if (ids.some(id => seen.has(id))) return 'replay';
    for (const id of ids) seen.add(id);
    return 'matched';
  };
}

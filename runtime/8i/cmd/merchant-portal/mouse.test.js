import { test } from 'node:test';
import assert from 'node:assert/strict';
import { normalizeButtons } from './mouse.js';

function edge(type, button, buttons, localName = 'canvas') {
  const event = Object.assign(Object.create({get buttons() { return buttons; }}),
    {type, button, target: {localName}});
  normalizeButtons(event);
  return event;
}

test('repair only the transitioning button, including chords', () => {
  for (const [index, bit] of [1, 4, 2, 8, 16].entries()) {
    for (let mask = 0; mask < 32; mask++) {
      const down = edge('mousedown', index, mask);
      const up = edge('mouseup', index, mask);
      assert.equal(down.buttons, mask | bit);
      assert.equal(up.buttons, mask & ~bit);
      assert.equal(Object.hasOwn(down, 'buttons'), !(mask & bit));
      assert.equal(Object.hasOwn(up, 'buttons'), !!(mask & bit));
    }
  }
  assert.equal(edge('mousedown', 0, undefined).buttons, 1);
  assert.equal(edge('mouseup', 0, undefined).buttons, 0);
});

test('leave other targets and unknown buttons untouched', () => {
  assert.equal(edge('mousedown', 0, 0, 'button').buttons, 0);
  assert.equal(edge('mouseup', 0, 1, 'input').buttons, 1);
  assert.equal(edge('mousedown', 5, 0).buttons, 0);
});

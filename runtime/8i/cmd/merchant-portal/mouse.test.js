import { test } from 'node:test';
import assert from 'node:assert/strict';
import { normalizeButtons, positionTablet } from './mouse.js';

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

test('tablet positioning leaves releases, drag moves, chords and other targets untouched', () => {
  for (const event of [edge('mouseup', 0, 0), edge('mousedown', 0, 3),
    edge('mousedown', 0, 1, 'button'), edge('mousedown', 2, 2),
    {type: 'mousemove', target: {localName: 'canvas'}, button: 0, buttons: 1}]) {
    event.target.dispatchEvent = () => assert.fail('unexpected synthetic event');
    positionTablet(event);
  }
});

test('noVNC emits position, primary press and release at the same scaled tablet location', async () => {
  // Minimal DOM for the pinned client. Use its real mouse/timer and wire encoders.
  globalThis.document = {documentElement: {}, body: {appendChild() {}},
    createElement() { return {style: {}, appendChild() {}, parentNode: {removeChild() {}}}; }};
  globalThis.window = new EventTarget();
  globalThis.MutationObserver = class {};
  globalThis.MouseEvent = class extends Event {
    constructor(type, init) { super(type); Object.assign(this, init); }
  };
  const { default: RFB } = await import('@novnc/novnc');
  const frames = [];
  let frame = [];
  const canvas = Object.assign(new EventTarget(), {
    localName: 'canvas', setCapture() {},
    getBoundingClientRect: () => ({left: 100, top: 50, right: 900, bottom: 650}),
  });
  const rfb = Object.assign(Object.create(RFB.prototype), {
    _canvas: canvas, _rfbConnectionState: 'connected', _mouseButtonMask: 0,
    _mouseMoveTimer: null, _mouseLastMoveTime: 0,
    _display: {absX: x => 2 * x, absY: y => 2 * y},
    _sock: {sQpush8: n => frame.push(n), sQpush16: n => frame.push(n),
      flush() { frames.push(frame); frame = []; }},
  });
  canvas.addEventListener('mousedown', normalizeButtons);
  canvas.addEventListener('mouseup', normalizeButtons);
  canvas.addEventListener('mousedown', positionTablet);
  for (const type of ['mousedown', 'mouseup', 'mousemove']) {
    canvas.addEventListener(type, e => rfb._handleMouse(e));
  }
  for (const queued of [false, true]) {
    if (queued) {
      rfb._mouseLastMoveTime = Date.now();
      canvas.dispatchEvent(new MouseEvent('mousemove', {clientX: 550, clientY: 520, buttons: 0}));
    }
    for (const type of ['mousedown', 'mouseup']) {
      canvas.dispatchEvent(new MouseEvent(type, {clientX: 309, clientY: 303,
        button: 0, buttons: type === 'mousedown' ? 0 : 1}));
    }
    assert.deepEqual(frames.splice(0), [[5, 0, 418, 506], [5, 1, 418, 506], [5, 0, 418, 506]]);
    assert.equal(rfb._mouseMoveTimer, null);
  }
});

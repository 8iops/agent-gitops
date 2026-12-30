import { test } from 'node:test';
import assert from 'node:assert/strict';
import { normalizeButtons, positionTablet, discretePointer } from './mouse.js';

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

async function tablet() {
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
    localName: 'canvas', setCapture() {}, focus() {},
    getBoundingClientRect: () => ({left: 100, top: 50, right: 900, bottom: 650, width: 800, height: 600}),
  });
  const rfb = Object.assign(Object.create(RFB.prototype), {
    _canvas: canvas, _rfbConnectionState: 'connected', _mouseButtonMask: 0,
    _mouseMoveTimer: null, _mouseLastMoveTime: 0,
    _display: {absX: x => 2 * x, absY: y => 2 * y},
    _sock: {sQpush8: n => frame.push(n), sQpush16: n => frame.push(n),
      flush() { frames.push(frame); frame = []; }},
  });
  return {frames, canvas, rfb};
}

test('noVNC emits position, primary press and release at the same scaled tablet location', async () => {
  const {frames, canvas, rfb} = await tablet();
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

async function pilot() {
  const {frames, canvas, rfb} = await tablet();
  const timers = new Map();
  const {handle, cancel} = discretePointer(rfb, (fn,ms) => {
    assert.ok(ms > 0);
    timers.set(fn, ms);
    return fn;
  }, fn => timers.delete(fn));
  const tick = () => {
    const fn = timers.keys().next().value;
    timers.delete(fn);
    fn();
  };
  const send = (type, init={}) => {
    let stopped = false;
    handle({type, target: canvas, clientX: 309, clientY: 303, button: 0, buttons: 0,
      stopImmediatePropagation(){stopped=true;}, preventDefault(){}, ...init});
    return stopped;
  };
  return {frames, send, tick, cancel, timers};
}

test('only final click coordinates drive timed noVNC position, press and release', async () => {
  const {frames, send, tick, timers} = await pilot();
  assert.ok(send('mousedown', {clientX:130,buttons:1}));
  assert.ok(send('mousemove', {clientX:180,buttons:1}));
  assert.ok(send('mouseup', {clientX:240}));
  assert.deepEqual(frames, []);
  send('click');
  assert.deepEqual(frames.splice(0), [[5, 0, 418, 506]]);
  tick();
  assert.ok(send('mousemove', {clientX:140}));
  assert.deepEqual(frames.splice(0), [[5, 1, 418, 506]]);
  tick();
  assert.deepEqual(frames, [[5, 0, 418, 506]]);
  assert.equal(timers.size, 0);
});

test('double click sends two cycles and no extra dblclick press', async () => {
  const {frames, send, tick, timers} = await pilot();
  send('click');
  send('click', {clientY:304, detail:2});
  send('dblclick', {detail:2});
  for(let i=0;i<4;i++) tick();
  assert.deepEqual(frames, [506,508].flatMap(y => [0,1,0].map(m => [5,m,418,y])));
  assert.equal(timers.size, 0);
});

test('blur, mode change or disconnect drops queued presses and releases a held button', async () => {
  const {frames, send, tick, cancel, timers} = await pilot();
  send('click');
  cancel();
  assert.deepEqual(frames.splice(0), [[5,0,418,506]]);
  send('click');tick();send('click');cancel();cancel();
  assert.deepEqual(frames, [0,1,0].map(m => [5,m,418,506]));
  assert.equal(timers.size, 0);
});

test('leave right, ctrl-click, touch and non-canvas events to their native handlers', async () => {
  const {frames, send} = await pilot();
  for (const init of [{button:2,buttons:2},{ctrlKey:true},{button:1},{pointerType:'touch'},{target:{}}]) {
    assert.equal(send('mousedown',init),false);
    assert.equal(send('click',init),false);
  }
  for (const clientX of [99,900,NaN]) send('click',{clientX});
  assert.deepEqual(frames,[]);
});

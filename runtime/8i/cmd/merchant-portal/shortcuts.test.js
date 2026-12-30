import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {sendShortcut, shortcuts, sendPaste} from './shortcuts.js';

function events(name, fail = false) {
  const result = [];
  const rfb = {
    sendKey(key, code, down) {
      if (fail && down === undefined) throw Error('disconnected');
      result.push([key, code, down]);
    },
    focus() { result.push('focus'); },
  };
  const run = () => sendShortcut(rfb, shortcuts.find(s => s[0] === name));
  if (fail) assert.throws(run, /disconnected/);
  else run();
  return result;
}

test('desktop and browser restore send the Openbox chords', () => {
  for (const [name, key, code] of [['显示桌面',100,'KeyD'],['恢复浏览器',98,'KeyB']]) {
    assert.deepEqual(events(name), [
      [65507,'ControlLeft',true],[65513,'AltLeft',true],[key,code,undefined],
      [65513,'AltLeft',false],[65507,'ControlLeft',false],'focus',
    ]);
  }
});
test('window and tab switching are distinct', () => {
  assert.equal(events('切换窗口')[0][1], 'AltLeft');
  assert.equal(events('下一标签')[0][1], 'ControlLeft');
  assert.equal(events('上一窗口')[1][1], 'ShiftLeft');
  assert.equal(events('刷新').length, 2);
});
test('release modifiers on interrupted sends and ignore disconnected controls', () => {
  for (const shortcut of shortcuts) {
    sendShortcut(null, shortcut);
    const out = events(shortcut[0], true);
    assert.deepEqual(out.filter(x => x[2]).map(x => x[1]).reverse(),
                     out.filter(x => !x[2]).map(x => x[1]));
  }
});

test('manual paste clears before sending printable Unicode exactly once', () => {
  const field = {value:'a\n\t中😀'};
  const keys = [];
  const desktop = {
    sendKey(key) { assert.equal(field.value, ''); keys.push(key); },
    focus() { keys.push('focus'); },
  };
  sendPaste(desktop, field);
  sendPaste(desktop, field);
  assert.deepEqual(keys, [97, 0x1004e2d, 0x101f600, 'focus']);
});

test('offline, view-only and interrupted paste cannot retain input', () => {
  const field = {value:'test'};
  sendPaste(null, field);
  assert.equal(field.value, '');
  field.value = 'test';
  sendPaste({viewOnly:true}, field);
  assert.equal(field.value, '');
  field.value = 'test';
  assert.throws(() => sendPaste({sendKey(){throw Error('offline');}}, field), /offline/);
  assert.equal(field.value, '');
});

test('manual entry starts masked and read-only without autocomplete', () => {
  const html = readFileSync(new URL('./index.html', import.meta.url), 'utf8');
  const field = html.match(/<input [^>]*id="paste"[^>]*>/)[0];
  assert.match(field, /type="password"/);
  assert.match(field, /autocomplete="off"/);
  assert.match(field, /\breadonly\b/);
});

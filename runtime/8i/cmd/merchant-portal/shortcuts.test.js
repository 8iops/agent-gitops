import {test} from 'node:test';
import assert from 'node:assert/strict';
import {sendShortcut, shortcuts} from './shortcuts.js';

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

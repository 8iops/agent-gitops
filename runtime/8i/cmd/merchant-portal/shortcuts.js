const modifiers = {
  Ctrl: [0xffe3, 'ControlLeft'],
  Alt: [0xffe9, 'AltLeft'],
  Shift: [0xffe1, 'ShiftLeft'],
};

export const shortcuts = [
  ['显示桌面', 100, 'KeyD', 'Ctrl', 'Alt'],
  ['恢复浏览器', 98, 'KeyB', 'Ctrl', 'Alt'],
  ['切换窗口', 0xff09, 'Tab', 'Alt'],
  ['上一窗口', 0xff09, 'Tab', 'Alt', 'Shift'],
  ['退出弹窗', 0xff1b, 'Escape'],
  ['地址栏', 108, 'KeyL', 'Ctrl'],
  ['新标签', 116, 'KeyT', 'Ctrl'],
  ['关闭标签', 119, 'KeyW', 'Ctrl'],
  ['下一标签', 0xff09, 'Tab', 'Ctrl'],
  ['上一标签', 0xff09, 'Tab', 'Ctrl', 'Shift'],
  ['后退', 0xff51, 'ArrowLeft', 'Alt'],
  ['前进', 0xff53, 'ArrowRight', 'Alt'],
  ['下载', 106, 'KeyJ', 'Ctrl'],
  ['刷新', 0xffc2, 'F5'],
];

export function sendShortcut(rfb, [, key, code, ...mods]) {
  if (!rfb) return;
  const held = [];
  try {
    for (const mod of mods) {
      rfb.sendKey(...modifiers[mod], true);
      held.push(mod);
    }
    rfb.sendKey(key, code);
  } finally {
    for (const mod of held.reverse()) rfb.sendKey(...modifiers[mod], false);
  }
  rfb.focus();
}

export function sendPaste(rfb, field) {
  const text = field.value;
  field.value = '';
  if (!rfb || rfb.viewOnly || !text) return;
  for (const ch of text) {
    const n = ch.codePointAt(0);
    if (n >= 32 && !(n >= 127 && n < 160)) {
      rfb.sendKey(n <= 255 ? n : 0x01000000 | n, 'Unidentified');
    }
  }
  rfb.focus();
}

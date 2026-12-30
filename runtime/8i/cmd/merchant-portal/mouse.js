// MouseEvent.button indexes and the buttons bitmask swap middle and right.
// Safari can deliver a stale mask at the edge. Keep the original event so
// noVNC's pointer capture, focus and coordinate handling run exactly once.
const bits = [1, 4, 2, 8, 16];

export function normalizeButtons(event) {
  if (event.target?.localName !== 'canvas') return;
  const bit = bits[event.button];
  if (!bit) return;
  const mask = event.buttons ?? 0;
  const next = event.type === 'mousedown' ? mask | bit : mask & ~bit;
  if (event.buttons !== next) {
    Object.defineProperty(event, 'buttons', {value: next, configurable: true});
  }
}

// noVNC sends a separate position before a press only for queued moves.
// A direct click can otherwise move QEMU's tablet with the button already down.
export function positionTablet(event) {
  if (event.type !== 'mousedown' || event.target?.localName !== 'canvas' ||
      event.button !== 0 || event.buttons !== 1) return;
  event.target.dispatchEvent(new MouseEvent('mousemove', {
    clientX: event.clientX, clientY: event.clientY, buttons: 0,
  }));
}

// The tablet must receive a neutral position before the press, in separate
// updates. Never hold a physical browser button across a remote movement.
// noVNC 1.7.0's button path also flushes any pending move at this position
// and applies viewport scaling. Calling it directly avoids DOM recapture.
export function discretePointer(rfb, schedule = setTimeout, unschedule = clearTimeout) {
  let timer, active, next, pressed = false;
  function cancel() {
    unschedule(timer);
    if (pressed) rfb._handleMouseButton(active.x, active.y, 0);
    pressed = false;
    active = next = timer = undefined;
  }
  function start(point) {
    active = point;
    const {x, y} = point;
    rfb._handleMouseButton(x, y, 0);
    timer = schedule(() => {
      if (active !== point) return;
      pressed = true;
      rfb._handleMouseButton(x, y, 1);
      timer = schedule(() => {
        if (active !== point) return;
        const follow = next;
        cancel();
        if (follow) start(follow);
      }, 36);
    }, 64);
  }
  function handle(event) {
    if (event.target !== rfb._canvas || event.pointerType === 'touch') return;
    if (event.type === 'mousemove') {
      if (!active && !(event.buttons & 1)) return;
    } else if (event.button !== 0 || event.ctrlKey || (event.buttons & ~1)) {
      // Let noVNC handle secondary buttons, including Safari control-click.
      cancel();
      return;
    }
    event.stopImmediatePropagation();
    event.preventDefault();
    if (event.type !== 'click') return;
    const rect = event.target.getBoundingClientRect();
    const x = event.clientX - rect.left;
    const y = event.clientY - rect.top;
    if (!(x >= 0 && y >= 0 && x < rect.width && y < rect.height)) return;
    rfb.focus({preventScroll: true});
    // Two click events already represent a double click. Never replay dblclick.
    if (active) next = {x, y};
    else start({x, y});
  }
  return {handle, cancel};
}

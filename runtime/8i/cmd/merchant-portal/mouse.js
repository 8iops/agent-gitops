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

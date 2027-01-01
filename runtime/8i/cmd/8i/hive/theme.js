'use strict';
// Runs before the first paint, so a light page never flashes dark. The RE8CH navigator
// owns the switch on the hosted page and keeps the choice under this key; in the Mac app
// the window's appearance decides. Both arrive here as one attribute that the CSS reads.
(() => {
  const light = matchMedia('(prefers-color-scheme: light)');
  const root = document.documentElement;
  const apply = () => {
    let kept = '';
    try { kept = localStorage.getItem('re8ch-product-theme') || ''; } catch {}
    root.dataset.themePreference = ['light','dark'].includes(kept) ? kept : 'auto';
    root.dataset.theme = ['light', 'dark'].includes(kept) ? kept : light.matches ? 'light' : 'dark';
  };
  apply();
  light.addEventListener('change', () => {
    if (root.dataset.themePreference === 'auto') root.dataset.theme = light.matches ? 'light' : 'dark';
  });
})();

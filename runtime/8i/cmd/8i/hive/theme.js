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
  // The navigator crops a 62px mark to 30px, which suits padded marks. The 8i mark has no padding.
  customElements.whenDefined('re8ch-navigator').then(() => {
    const fit = new CSSStyleSheet();
    fit.replaceSync('.re8ch-nav .re8ch-nav__mark{width:30px}.re8ch-nav .re8ch-nav__mark img{width:26px;height:26px}');
    for (const nav of document.querySelectorAll('re8ch-navigator')) if (nav.shadowRoot) nav.shadowRoot.adoptedStyleSheets = [...nav.shadowRoot.adoptedStyleSheets, fit];
  });
})();

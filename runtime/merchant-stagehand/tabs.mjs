// Only the explicitly nominated account can route multiple platform labels.
export function routes(profile, {PLATFORM, ACCOUNT, MERCHANT_SHARED_PROFILE: shared}) {
  const base = profile(PLATFORM, ACCOUNT);
  if (shared !== undefined && !(shared === 'a' && ACCOUNT === 'a' && PLATFORM === 'meta'))
    throw Error('invalid shared profile');
  return (action, args) => {
    const allowed = action === 'open' ? ['page'] : [];
    if (shared && ['open','home','observe'].includes(action)) allowed.push('platform');
    if (Object.keys(args).some(key => !allowed.includes(key))) throw Error('unsupported argument');
    let route = base;
    if (Object.hasOwn(args, 'platform')) {
      if (typeof args.platform !== 'string') throw Error('invalid platform');
      route = profile(args.platform, ACCOUNT);
    }
    if (action === 'open') route.address(args.page);
    return route;
  };
}

function sameOrigin(href, origin) {
  try {
    const url = new URL(href);
    return url.protocol === 'https:' && !url.username && !url.password && url.origin === origin;
  } catch { return false; }
}

// Resolve live tabs afresh after manual navigation, tab closure or controller restart.
// Never repurpose an unrelated tab, including a Google sign-in in progress.
export async function sharedTask(context, route, action, key, observe) {
  const {platform,workspace,address,classify} = route;
  const target = action === 'open' && key !== undefined ? key : 'home';
  const url = address(target);
  const origin = new URL(url).origin;
  const candidates = context.pages().filter(page => sameOrigin(page.url(), origin));
  const existing = candidates.find(page => classify(page.url()) === target);
  if (action === 'observe') {
    const page = existing ?? candidates[0];
    const unknown = {platform,workspace,page:'launcher',ready:'complete',health:'unknown'};
    if (!page) return unknown;
    const state = await observe(page, classify);
    return sameOrigin(page.url(), origin) ? {platform,workspace,...state} : unknown;
  }
  if (existing) {
    await existing.sendCDP('Page.bringToFront');
    return {platform,workspace,page:target,ready:await existing.evaluate(() => document.readyState)};
  }
  const page = await context.newPage();
  const result = await page.sendCDP('Page.navigate',{url});
  if (result.errorText) throw Error('navigation failed');
  return {platform,workspace,page:target,ready:'loading'};
}

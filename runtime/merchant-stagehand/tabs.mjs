// Virtual destinations on the nominated shared desktop only. They never
// produce standalone profile claims or accept operator-provided URLs.
const shortcuts = {
  x: {home:'https://x.com/compose/articles'},
  linkedin: {home:'https://www.linkedin.com/feed/'},
  threads: {home:'https://www.threads.com/'},
  shopify: {home:'https://admin.shopify.com/'},
  tiktokshop: {home:'https://seller-us.tiktok.com/'},
  etsy: {home:'https://www.etsy.com/your/shops/me/dashboard'},
  walmart: {home:'https://seller.walmart.com/'},
  '1688': {home:'https://work.1688.com/'},
  pdd: {home:'https://mms.pinduoduo.com/'},
  pinterest: {home:'https://www.pinterest.com/business/hub/'},
  googlemerchant: {home:'https://merchants.google.com/mc/overview'},
  googleads: {home:'https://ads.google.com/aw/overview'},
  ga4: {home:'https://analytics.google.com/analytics/web/'},
  searchconsole: {home:'https://search.google.com/search-console'},
  impact: {home:'https://app.impact.com/'},
  awin: {home:'https://ui.awin.com/'},
};

function shortcutRoute(platform) {
  const home = new URL(shortcuts[platform].home);
  return {
    platform, workspace:'A',
    address(key='home') {
      if (key!=='home') throw Error('unknown shortcut');
      return home.href;
    },
    classify(href) {
      if (href==='about:blank') return 'launcher';
      const url=new URL(href);
      return !url.username && !url.password && url.origin===home.origin &&
        url.pathname===home.pathname ? 'home' : 'private';
    },
  };
}

// Only the explicitly nominated account can route multiple platform labels.
export function routes(profile, {PLATFORM, ACCOUNT, MERCHANT_SHARED_PROFILE: shared}) {
  const base = profile(PLATFORM, ACCOUNT);
  if (shared !== undefined && !(shared === 'a' && ACCOUNT === 'a' && PLATFORM === 'meta'))
    throw Error('invalid shared profile');
  return (action, args) => {
    if(action==='focus' && (!shared || !Object.hasOwn(args,'platform'))) throw Error('shared profile required');
    const allowed = action === 'open' ? ['page'] : [];
    if (shared && ['open','home','observe','focus'].includes(action)) allowed.push('platform');
    if (Object.keys(args).some(key => !allowed.includes(key))) throw Error('unsupported argument');
    let route = base;
    if (Object.hasOwn(args, 'platform')) {
      if (typeof args.platform !== 'string') throw Error('invalid platform');
      route = Object.hasOwn(shortcuts,args.platform) ? shortcutRoute(args.platform) : profile(args.platform, ACCOUNT);
    }
    if (action === 'open') route.address(args.page);
    return route;
  };
}

// Only exact HTTPS origins may recover platform identity after a controller restart.
// Shared sign-in services (e.g. Google) cannot identify a window by themselves.
function originOwners(destinations) {
  const owners = new Map();
  for (const [platform, pages] of Object.entries(destinations)) {
    for (const href of Object.values(pages)) owners.set(new URL(href).origin, platform);
  }
  for (const [host, platform] of Object.entries({
    'passport.jd.com':'jd', 'passport.shop.jd.com':'jd', 'login.taobao.com':'taobao',
    'signin.ebay.com':'ebay', 'www.facebook.com':'meta', 'admitad.com':'admitad',
    'account.admitad.com':'admitad', 'www.admitad.com':'admitad',
    'id.awin.com':'awin', 'accounts.shopify.com':'shopify', 'login.1688.com':'1688',
  })) if (Object.hasOwn(destinations,platform)) owners.set('https://'+host,platform);
  return href => {
    try {
      const url = new URL(href);
      if (url.username || url.password || url.protocol!=='https:') return;
      if (url.origin==='https://business.google.com' && /^\/(?:[a-z-]+\/)?merchant-center(?:\/|$)/.test(url.pathname))
        return 'googlemerchant';
      // 1688 authenticates on Taobao. Inspect the callback only for window
      // recovery; navigation still uses the fixed platform destinations.
      if (url.origin==='https://login.taobao.com') {
        const callbacks=url.searchParams.getAll('redirect_url');
        if (callbacks.length===1 && URL.canParse(callbacks[0])) {
          const callback=new URL(callbacks[0]);
          if (callback.protocol==='https:' && callback.origin==='https://login.1688.com' &&
              !callback.username && !callback.password && callback.pathname==='/member/jump.htm')
            return '1688';
        }
      }
      return owners.get(url.origin);
    } catch {}
  };
}

export function platformWindows(context, destinations) {
  const owner = originOwners({...destinations,...shortcuts});
  const assigned = new Map();
  const selected = new Map();
  const mixed = new Set();
  const send = (method, params) => context.conn.send(method,params);
  const locate = targetId => send('Browser.getWindowForTarget',{targetId});

  async function inventory() {
    const groups = new Map();
    const pages = context.pages();
    const bounds = await Promise.all(pages.map(page => locate(page.targetId()).catch(()=>null)));
    for (const [i,page] of pages.entries()) {
      if (!bounds[i]) continue; // tab closed during enumeration
      const {windowId} = bounds[i];
      if (!groups.has(windowId)) groups.set(windowId,[]);
      groups.get(windowId).push(page);
    }
    // Chrome restores targets incrementally. Recheck every claim, including
    // windows provisionally identified when only their first tab was visible.
    for (const id of mixed) if (!groups.has(id)) mixed.delete(id);
    const matches=new Map();
    for (const [id,tabs] of groups) {
      const known=tabs.map(page=>owner(page.url())).filter(Boolean);
      const owners=new Set(known);
      if (owners.size>1) mixed.add(id);
      if (mixed.has(id) || owners.size!==1) continue;
      const [platform]=owners;
      // A lone recovered origin among many unresolved tabs is not a reliable
      // identity for an old migration window. Do not adopt it on first contact.
      if (known.length===1 && tabs.length>2 && !selected.has(id)) continue;
      const previous=matches.get(platform);
      if (!previous || tabs.length<groups.get(previous).length ||
          (tabs.length===groups.get(previous).length && assigned.get(platform)===id))
        matches.set(platform,id);
    }
    for (const [key,id] of assigned) {
      const tabs=groups.get(id);
      if (!tabs || mixed.has(id) || tabs.some(tab=>owner(tab.url())))
        assigned.delete(key);
    }
    // Keep a live redirect in its own window. For recovered matches, prefer
    // the dedicated single tab over a partially restored mixed window.
    for (const [platform,id] of matches) {
      if (!assigned.has(platform)) assigned.set(platform,id);
    }
    for (const [id,targetId] of selected) {
      if (![...assigned.values()].includes(id) ||
          !groups.get(id)?.some(tab=>tab.targetId()===targetId)) selected.delete(id);
    }
    return groups;
  }

  async function restore(targetId, windowId) {
    const win = await locate(targetId);
    if (win.windowId!==windowId) throw Error('window changed');
    const state = win.bounds.windowState;
    const set = windowState => send('Browser.setWindowBounds',{windowId,bounds:{windowState}});
    if (state==='minimized') {
      await set('normal');
      for (let i=0; i<20 && (await locate(targetId)).bounds.windowState==='minimized'; i++)
        await new Promise(resolve=>setTimeout(resolve,25));
    }
    if (state!=='maximized' && state!=='fullscreen') await set('maximized');
  }

  async function visibleTab(tabs) {
    const visible=await Promise.all(tabs.map(page=>
      page.evaluate(()=>document.visibilityState==='visible').catch(()=>false)));
    return tabs[visible.indexOf(true)];
  }

  async function activate(targetId, windowId) {
    await restore(targetId,windowId);
    await send('Target.activateTarget',{targetId});
    selected.set(windowId,targetId);
  }

  return async (route, action, key, observe) => {
    const {platform,workspace,address,classify}=route;
    const groups=await inventory();
    let windowId=assigned.get(platform);
    const tabs=groups.get(windowId)??[];
    const target=action==='open' && key!==undefined ? key : 'home';
    const url=address(target);
    const candidates=tabs.filter(page=>owner(page.url())===platform);
    const exact=candidates.find(page=>classify(page.url())===target);
    const state={platform,workspace,...(tabs.length?{windowId,tabCount:tabs.length}:{})};
    if (action==='observe') {
      const page=exact??candidates[0];
      const unknown={...state,page:'launcher',ready:'complete',health:'unknown'};
      if (!page) return unknown;
      const info=await observe(page,classify);
      return owner(page.url())===platform ? {...state,...info} : unknown;
    }

    // Once covered by a maximized window Chrome can mark all its tabs hidden.
    // Remember manual selection before raising a different platform.
    await Promise.all([...assigned.values()].map(async id=>{
      const pages=groups.get(id);
      if (id===windowId || pages.length<2) return;
      const active=await visibleTab(pages);
      if (active) selected.set(id,active.targetId());
    }));

    // Focus preserves a redirect or ongoing sign-in. Explicit open/home target a preset.
    let existing=exact;
    if (action==='focus' && tabs.length) {
      existing=candidates[0]??tabs[0];
      if (tabs.length>1) {
        // A minimized window reports every tab hidden. Restore before looking for
        // the selected tab, which can be a third-party authorization surface.
        await restore(existing.targetId(),windowId);
        existing=await visibleTab(tabs)??tabs.find(tab=>tab.targetId()===selected.get(windowId))??existing;
      }
    }
    if (existing) {
      await activate(existing.targetId(),windowId);
      const page=owner(existing.url())===platform ? classify(existing.url()) : 'private';
      const ready=owner(existing.url())===platform
        ? await existing.evaluate(()=>document.readyState).catch(()=>'loading') : 'loading';
      return {...state,page,ready};
    }

    const newWindow=!tabs.length;
    if (!newWindow) await activate(tabs[0].targetId(),windowId);
    // Chrome places new tabs in the last active window. Verify placement before navigation.
    const {targetId}=await send('Target.createTarget',{url:'about:blank',newWindow});
    const created=await locate(targetId);
    if (newWindow ? groups.has(created.windowId) : created.windowId!==windowId)
      throw Error('unexpected window placement');
    windowId=created.windowId;
    assigned.set(platform,windowId);
    await activate(targetId,windowId);
    const deadline=Date.now()+5000;
    let page;
    do {
      page=context.pages().find(item=>item.targetId()===targetId);
      if (page) break;
      await new Promise(resolve=>setTimeout(resolve,25));
    } while (Date.now()<deadline);
    if (!page || page.url()!=='about:blank' || (await locate(targetId)).windowId!==windowId)
      throw Error('new tab unavailable');
    const result=await page.sendCDP('Page.navigate',{url});
    if (result.errorText) throw Error('navigation failed');
    return {platform,workspace,windowId,tabCount:tabs.length+1,page:target,ready:'loading'};
  };
}

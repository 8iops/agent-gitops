// Stagehand serializes this function into the page. Keep text, form values,
// query strings and fragments inside the browser.
export function snapshot(){
  const ready=document.readyState;
  const route=location.href==='about:blank'?'about:blank':
    location.protocol==='https:'&&!location.username&&!location.password?
      location.origin+location.pathname:'about:invalid';
  const result=health=>({route,ready,health});
  const visible=el=>el.checkVisibility({opacityProperty:true,visibilityProperty:true})&&
    el.getClientRects().length>0;
  const has=selector=>Array.from(document.querySelectorAll(selector)).some(visible);
  const text=document.body?.innerText.slice(0,32768)??'';
  const paths=[location.pathname,location.hash.replace(/^#!?/,'').split('?')[0]];
  const matches=re=>paths.some(path=>re.test(path));
  if(document.documentURI.startsWith('chrome-error:')||location.protocol==='chrome-error:'||
     has('#main-frame-error, #neterror')||
     /\b(?:ERR_(?:CONNECTION|NAME|NETWORK|PROXY|TUNNEL|CERT|SSL|INTERNET|TIMED_OUT|FAILED)\w*|DNS_PROBE_\w+)\b/.test(text)||
     /无法访问此网站|网络连接失败|网络连接已断开|this site can.t be reached/i.test(text))
    return result('network_error');
  if(matches(/(?:^|\/)(?:challenge|captcha|checkpoint|security-check|two-factor|mfa|ap\/cvf)(?:[./_-]|$)/i)||
     has('iframe[src*="captcha" i], input[autocomplete="one-time-code"]')||
     /人机验证|安全验证|请完成验证|滑动验证|拖动滑块|验证您的身份|verify (?:your identity|you are human)|security check|enter (?:the )?verification code/i.test(text))
    return result('challenge');
  const controls=Array.from(document.querySelectorAll('a,button,[role="menuitem"],[role="button"]'));
  const shown=pattern=>controls.some(el=>visible(el)&&pattern.test(el.innerText?.trim()??''));
  if(matches(/(?:^|\/)(?:login|log-in|signin|sign-in|passport|auth\/login)(?:[./_-]|$)/i)||
     has('input[type="password"]')||shown(/^(?:登录|立即登录|sign in|log in)$/i)||
     /扫码登录|账号登录|验证码登录|请先登录|登录后继续|sign in to continue|log in to continue/i.test(text))
    return result('login');
  if(ready!=='complete'||has('main[aria-busy="true"], body[aria-busy="true"]')||
     /^(?:加载中|正在加载|loading)[.…\s]*$/i.test(text.trim()))
    return result('loading');
  const logout=shown(/^(?:退出登录|退出登陆|注销登录|sign out|log out|logout)$/i);
  return result(logout?'ready':'unknown');
}

export async function observe(browserPage,classify){
  const {route,ready,health}=await browserPage.evaluate(snapshot);
  const page=classify(route);
  const known=['network_error','challenge','login','loading','unknown','ready'].includes(health);
  const trusted=page!=='launcher'&&page!=='private'&&page!=='login';
  return {page,ready,health:known&&(health!=='ready'||trusted)?health:'unknown'};
}

// Keep the existing ownership gate through brief discovery failures. Only
// the original browser instance can make the controller available again.
export function browserHealth(expected) {
  let misses = 0;
  let stopped = false;
  return {
    available: () => !stopped && misses === 0,
    update(endpoint) {
      if (stopped) return 'restart';
      if (endpoint === expected) {
        misses = 0;
        return 'online';
      }
      if (endpoint !== null || ++misses >= 3) {
        stopped = true;
        return 'restart';
      }
      return 'paused';
    },
  };
}

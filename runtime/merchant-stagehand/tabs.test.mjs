import test from 'node:test';
import assert from 'node:assert/strict';
import {routes,platformWindows} from './tabs.mjs';

const env={PLATFORM:'meta',ACCOUNT:'a',MERCHANT_SHARED_PROFILE:'a'};
function profile(platform,account){
  if(!['meta','instagram','wed2c'].includes(platform))throw Error('invalid platform');
  const address=(key='home')=>{
    if(key!=='home' && !(platform==='wed2c'&&key==='orders'))throw Error('invalid page');
    return 'https://'+platform+'.test/'+key;
  };
  return {platform,workspace:account.toUpperCase(),address,classify:url=>new URL(url).pathname.slice(1)};
}
test('only the designated profile accepts routed actions',()=>{
  const route=routes(profile,env);
  assert.equal(route('home',{}).platform,'meta');
  assert.equal(route('observe',{platform:'instagram'}).workspace,'A');
  assert.equal(route('open',{platform:'wed2c',page:'orders'}).platform,'wed2c');
  for(const [action,args] of [
    ['home',{platform:'instagram',url:'https://elsewhere.test'}],['open',{page:'orders'}],
    ['observe',{platform:'unlisted'}],['observe',{platform:['meta']}],
    ['resume',{platform:'meta'}],['take',{account:'b'}]
  ])assert.throws(()=>route(action,args));
  for(const patch of [{ACCOUNT:'b'},{PLATFORM:'instagram'},{MERCHANT_SHARED_PROFILE:'b'}])
    assert.throws(()=>routes(profile,{...env,...patch}));
  const legacy=routes(profile,{PLATFORM:'instagram',ACCOUNT:'b'});
  assert.throws(()=>legacy('observe',{platform:'meta'}));
  assert.equal(legacy('open',{}).workspace,'B');
});

const sites=Object.fromEntries(['instagram','meta','wed2c'].map(name=>[name,{home:profile(name,'a').address()}]));
function browser() {
  const calls=[],tabs=[];
  let next=100,active;
  function add(windowId,url){
    const id="target-"+next++;
    const page={windowId,href:url,targetId:()=>id,url:()=>page.href,evaluate:async()=>'complete',
      sendCDP:async(method,params)=>{
        assert.equal(method,'Page.navigate');
        assert.equal(page.href,'about:blank');
        calls.push(method);
        page.href=params.url;
        return {};
      }};
    tabs.push(page);
    return page;
  }
  const conn={async send(method,{targetId,url,newWindow,bounds,windowId}){
    const page=tabs.find(item=>item.targetId()===targetId);
    if(method==='Browser.getWindowForTarget')
      return {windowId:page.windowId,bounds:{windowState:page.state??'minimized'}};
    if(method==='Browser.setWindowBounds'){
      for(const item of tabs)if(item.windowId===windowId)item.state=bounds.windowState;
      calls.push(bounds.windowState);
    }
    else if(method==='Target.activateTarget'){active=page.windowId;page.activated=true;calls.push(method)}
    else if(method==='Target.createTarget'){
      calls.push(method);
      return {targetId:add(newWindow?next++:active,url).targetId()};
    } else assert.fail(method);
    return {};
  }};
  return {add,conn,calls,pages:()=>tabs};
}
test('focus is scoped to explicit shared platforms',()=>{
  assert.throws(()=>routes(profile,env)('focus',{}));
  assert.throws(()=>routes(profile,env)('focus',{platform:'meta',windowId:3}));
  assert.throws(()=>routes(profile,{PLATFORM:'meta',ACCOUNT:'a'})('focus',{platform:'meta'}));
  assert.equal(routes(profile,env)('focus',{platform:'instagram'}).platform,'instagram');
});
test('focus restores existing windows, preserves mixed tabs, and observes without navigation',async()=>{
  const ctx=browser();
  ctx.add(1,sites.meta.home);
  ctx.add(1,sites.instagram.home);
  const manual=ctx.add(1,'https://accounts.google.test/signin');
  ctx.add(2,'https://instagram.test.evil.test/home');
  const task=platformWindows(ctx,sites);
  const route=profile('instagram','a');
  assert.equal((await task(route,'observe')).health,'unknown');
  assert.deepEqual(ctx.calls,[]);
  const first=await task(route,'focus');
  assert.ok(first.windowId>2);
  assert.equal(first.tabCount,1);
  assert.equal((await task(profile('meta','a'),'focus')).windowId!==first.windowId,true);
  const old=ctx.pages().find(p=>p.windowId===first.windowId);
  old.href='https://instagram.test/login';old.state='minimized';
  const state=await task(route,'focus');
  assert.equal(state.windowId,first.windowId);
  assert.equal(old.href,'https://instagram.test/login');
  assert.deepEqual(ctx.calls.slice(-3),['normal','maximized','Target.activateTarget']);
  const before=ctx.calls.length;
  assert.equal((await task(route,'observe',undefined,async()=>({health:'login'}))).health,'login');
  assert.equal(ctx.calls.length,before);
  assert.equal(manual.url(),'https://accounts.google.test/signin');
  assert.equal(ctx.calls.filter(c=>c==='Page.navigate').length,2);
});
test('WED2C presets target one window, survive controller restart and recover window closure',async()=>{
  const ctx=browser();
  const route=profile('wed2c','a');
  let task=platformWindows(ctx,sites);
  const main=await task(route,'home');
  const orders=await task(route,'open','orders');
  assert.equal(orders.windowId,main.windowId);
  assert.equal(orders.tabCount,2);
  task=platformWindows(ctx,sites);
  assert.equal((await task(route,'open','orders')).windowId,main.windowId);
  assert.equal(ctx.pages().length,2);
  ctx.pages().splice(0);
  assert.notEqual((await task(route,'focus')).windowId,main.windowId);
});
test('restore precedes selection and keeps a visible third-party login active',async()=>{
  const ctx=browser();
  const home=ctx.add(28,sites.instagram.home);
  const login=ctx.add(28,'https://accounts.google.test/login');
  home.evaluate=async()=>false;
  login.evaluate=async()=>login.state==='maximized';
  const result=await platformWindows(ctx,sites)(profile('instagram','a'),'focus');
  assert.equal(result.page,'private');
  assert.equal(result.tabCount,2);
  assert.equal(login.activated,true);
  assert.equal(home.activated,undefined);
  assert.equal(ctx.calls.includes('Page.navigate'),false);
});
test('social shortcuts restore separate windows and preserve article drafts',async()=>{
  const ctx=browser(), resolve=routes(profile,env);
  const draft=ctx.add(38,'https://x.com/compose/articles/edit/123');
  const task=platformWindows(ctx,sites);
  const x=resolve('focus',{platform:'x'});
  assert.equal((await task(x,'focus')).windowId,38);
  assert.equal(draft.href,'https://x.com/compose/articles/edit/123');
  assert.equal(x.classify(draft.href),'private');
  assert.equal(x.address(),'https://x.com/compose/articles');
  assert.throws(()=>resolve('open',{platform:'x',page:'https://example.test/'}));
  const windows=new Set([38]);
  for (const platform of ['linkedin','threads']) {
    const route=resolve('focus',{platform});
    const win=await task(route,'focus');
    windows.add(win.windowId);
    assert.equal((await platformWindows(ctx,sites)(route,'focus')).windowId,win.windowId);
  }
  assert.equal(windows.size,3);
  assert.equal(ctx.pages().length,3);
});
test('occluded focus remembers manual selection across switching, opening, creating and closing tabs',async()=>{
  const ctx=browser(), task=platformWindows(ctx,sites);
  const wed=profile('wed2c','a'), ig=profile('instagram','a');
  const home=ctx.add(31,wed.address('home'));
  const orders=ctx.add(31,wed.address('orders'));
  let visible;
  for(const page of [home,orders])page.evaluate=async fn=>
    fn.toString().includes('visibilityState')?visible===page:'complete';
  await task(wed,'focus');
  for(const action of ['focus','open','home']){
    visible=orders;
    await task(ig,action);
    visible=undefined;
    assert.equal((await task(wed,'focus')).page,'orders');
    await task(wed,'home');
    assert.equal((await task(wed,'focus')).page,'home');
  }
  await task(wed,'open','orders');
  await task(ig,'focus');
  assert.equal((await task(wed,'focus')).page,'orders');
  ctx.pages().splice(ctx.pages().indexOf(orders),1);
  assert.equal((await task(wed,'focus')).page,'home');
});
test('incremental restore rechecks mixed windows and prefers dedicated tabs',async()=>{
  const ctx=browser(), task=platformWindows(ctx,sites);
  const route=profile('instagram','a');
  ctx.add(1,sites.instagram.home);
  assert.equal((await task(route,'focus')).windowId,1);
  ctx.add(1,sites.meta.home);
  ctx.add(2,sites.instagram.home);
  ctx.add(2,'https://accounts.google.test/signin');
  ctx.add(3,sites.instagram.home);
  assert.equal((await task(route,'focus')).windowId,3);
  assert.equal((await task(profile('meta','a'),'focus')).windowId!==1,true);
  assert.equal(ctx.pages().filter(page=>page.windowId===1).length,2);
});
test('a partial recovery with one recognized tab among nine is never adopted',async()=>{
  const ctx=browser(), task=platformWindows(ctx,sites);
  ctx.add(9,sites.instagram.home);
  for(let i=0;i<8;i++) ctx.add(9,'about:blank');
  const result=await task(profile('instagram','a'),'focus');
  assert.notEqual(result.windowId,9);
  assert.equal(result.tabCount,1);
  assert.equal(ctx.pages().filter(page=>page.windowId===9).length,9);
});
test('merchant shortcuts are fixed, shared-only and allocate distinct windows on demand',async()=>{
  const ctx=browser(),task=platformWindows(ctx,sites),resolve=routes(profile,env);
  const legacy=routes(profile,{PLATFORM:'meta',ACCOUNT:'b'});
  const names='shopify tiktokshop etsy walmart 1688 pdd pinterest googlemerchant googleads ga4 searchconsole impact awin'.split(' ');
  const windows=new Set();
  for(const platform of names) {
    const route=resolve('focus',{platform});
    assert.equal(route.workspace,'A');
    assert.equal(route.platform,platform);
    assert.equal(new URL(route.address()).protocol,'https:');
    assert.throws(()=>legacy('open',{platform}));
    assert.throws(()=>resolve('open',{platform,page:'orders'}));
    assert.throws(()=>resolve('focus',{platform,url:'https://example.test/'}));
    assert.equal((await task(route,'observe')).windowId,undefined);
    const first=await task(route,'focus');
    assert.equal((await task(route,'open','home')).windowId,first.windowId);
    assert.equal(first.tabCount,1);
    windows.add(first.windowId);
  }
  assert.equal(windows.size,13);
  assert.equal(ctx.pages().length,13);
});
test('merchant redirects recover only their own windows and never claim shared Google sign-in',async()=>{
  const ctx=browser(),task=platformWindows(ctx,sites),resolve=routes(profile,env);
  ctx.add(31,'https://accounts.google.com/ServiceLogin');
  ctx.add(32,'https://business.google.com/us/merchant-center/');
  ctx.add(33,'https://id.awin.com/u/login/identifier');
  ctx.add(34,'https://business.google.com/other');
  assert.equal((await task(resolve('focus',{platform:'googlemerchant'}),'focus')).windowId,32);
  assert.equal((await task(resolve('focus',{platform:'awin'}),'focus')).windowId,33);
  assert.equal((await task(resolve('observe',{platform:'googleads'}),'observe')).windowId,undefined);
  assert.equal(ctx.calls.includes('Page.navigate'),false);
});
test('1688 handoff stays distinct from Taobao through focus and restart',async()=>{
  const ctx=browser(),destinations={...sites,taobao:{home:'https://qn.taobao.com/'}};
  const seller=routes(profile,env)('focus',{platform:'1688'});
  const taobao={...seller,platform:'taobao',address:()=>destinations.taobao.home};
  const login='https://login.taobao.com/?redirect_url=';
  const handoff=login+encodeURIComponent('https://login.1688.com/member/jump.htm?target=https%3A%2F%2Fwork.1688.com');
  const page=ctx.add(1,seller.address());
  ctx.add(2,login+encodeURIComponent(destinations.taobao.home));
  let task=platformWindows(ctx,destinations);
  assert.equal((await task(seller,'focus')).windowId,1);
  page.href=handoff;
  assert.equal((await task(seller,'focus')).windowId,1);
  task=platformWindows(ctx,destinations);
  assert.equal((await task(taobao,'focus')).windowId,2);
  assert.equal((await task(seller,'observe',undefined,async()=>({health:'login'}))).windowId,1);
  assert.equal(ctx.calls.includes('Page.navigate'),false);
  ctx.add(1,destinations.taobao.home);
  assert.notEqual((await task(seller,'focus')).windowId,1);
  assert.equal(page.href,handoff);
});
test('only an unambiguous HTTPS 1688 login callback identifies a seller window',async()=>{
  const ctx=browser(),task=platformWindows(ctx,sites);
  const seller=routes(profile,env)('observe',{platform:'1688'});
  for(const [i,target] of ['http://login.1688.com/member/jump.htm','https://login.1688.com.evil.test/member/jump.htm',
    'https://user@login.1688.com/member/jump.htm','https://login.1688.com/other',
    'https://login.1688.com/member/jump.htm&redirect_url=x'].entries())
    ctx.add(i+1,'https://login.taobao.com/?redirect_url='+target);
  ctx.add(6,'https://login.taobao.com/?redirectURL=https%3A%2F%2Flogin.1688.com%2Fmember%2Fjump.htm');
  assert.equal((await task(seller,'observe')).windowId,undefined);
});

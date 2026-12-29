import test from 'node:test';
import assert from 'node:assert/strict';
import {routes,sharedTask} from './tabs.mjs';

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

test('observe has no navigation, open focuses a matching tab, never replacing a manual tab',async()=>{
  const tabs=[],calls=[];
  function add(url){
    const tab={url:()=>url,evaluate:async()=>'complete',sendCDP:async(method,params)=>{
      calls.push(method);
      if(params)url=params.url;
      return {};
    }};
    tabs.push(tab);
    return tab;
  }
  const manual=add('https://accounts.google.test/signin');
  add('https://instagram.test.evil.test/home');
  add('https://meta.test/home');
  const context={pages:()=>tabs,newPage:async()=>add('about:blank')};
  const task=(action,observer)=>sharedTask(context,profile('instagram','a'),action,undefined,observer);
  assert.equal((await task('observe')).health,'unknown');
  assert.equal(tabs.length,3);
  assert.equal((await task('open')).ready,'loading');
  assert.equal((await task('home')).ready,'complete');
  assert.equal((await task('observe',async page=>{
    assert.equal(page.url(),'https://instagram.test/home');
    return {health:'ready'};
  })).health,'ready');
  assert.deepEqual(calls,['Page.navigate','Page.bringToFront']);
  tabs.pop();
  assert.equal((await task('observe')).health,'unknown');
  assert.equal(manual.url(),'https://accounts.google.test/signin');
});

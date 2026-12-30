import test from 'node:test';
import assert from 'node:assert/strict';
import {runInNewContext} from 'node:vm';
import {observe,browserHealth} from './health.mjs';

async function read({path='/',uri='',text='',ready='complete',button='',hidden=false,selector=''}={}){
  const location=new URL(path,'https://shop.test/');
  const document={readyState:ready,documentURI:uri||location.href,body:{innerText:text},
    querySelectorAll(query){
      const control=button&&query.startsWith('a,button');
      return control||selector&&query.includes(selector)?[{
        checkVisibility:()=>!hidden,getClientRects:()=>[{}],innerText:button
      }]:[];
    }};
  const page={evaluate:fn=>runInNewContext('('+fn.toString()+')()',{location,document})};
  return observe(page,route=>route==='https://shop.test/'?'home':'private');
}

test('network and challenge signals take precedence over login and account controls',async()=>{
  for(const args of [{uri:'chrome-error://chromewebdata/'},{text:'ERR_CONNECTION_RESET'},{selector:'#main-frame-error'}])
    assert.equal((await read({path:'/login',...args})).health,'network_error');
  for(const args of [{path:'/checkpoint/'},{path:'/login',text:'请完成安全验证'},{selector:'one-time-code'}])
    assert.equal((await read({button:'Sign out',...args})).health,'challenge');
});

test('login, loading and indeterminate pages are not authenticated',async()=>{
  for(const args of [{path:'/ap/signin'},{path:'/#/login?token=hidden'},{text:'扫码登录'},{button:'Sign in'},{selector:'password'}])
    assert.equal((await read(args)).health,'login');
  for(const args of [{ready:'loading'},{ready:'interactive'},{text:'加载中…'},{selector:'aria-busy'}])
    assert.equal((await read(args)).health,'loading');
  for(const args of [{},{button:'Log out',hidden:true},{button:'退出登录',path:'https://other.test/'},{text:'Sign out'}])
    assert.equal((await read(args)).health,'unknown');
});

test('only a visible signed-in control on a known page yields ready, content stays private',async()=>{
  const result=await read({path:'/?token=secret#account',text:'customer details',button:'退出登录'});
  assert.deepEqual(result,{page:'home',ready:'complete',health:'ready'});
});

test('transient misses pause actions and only the same browser restores availability',()=>{
  const health=browserHealth('original');
  assert.equal(health.available(),true);
  for(let i=0;i<2;i++){
    assert.equal(health.update(null),'paused');
    assert.equal(health.available(),false);
  }
  assert.equal(health.update('original'),'online');
  assert.equal(health.available(),true);
  assert.equal(health.update(null),'paused');
});
test('identity change or three consecutive failures requires a fresh paused controller',()=>{
  for(const events of [['other'],[null,'other'],[null,null,null]]){
    const health=browserHealth('original');
    assert.equal(events.map(value=>health.update(value)).at(-1),'restart');
    assert.equal(health.available(),false);
    assert.equal(health.update('original'),'restart');
  }
});

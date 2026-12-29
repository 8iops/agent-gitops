import {shortcuts,sendShortcut} from './shortcuts.js';
import RFB from '@novnc/novnc';
import {normalizeButtons,positionTablet,discretePointer} from './mouse.js';
const el=id=>document.getElementById(id);
const platform=el('platform'),account=el('account'),screen=el('view');
for(const type of ['mousedown','mouseup'])screen.addEventListener(type,normalizeButtons,true);
const names={owner:'Codex 云端登录',chrome:'Chrome 独立桌面',wed2c:'WED2C',ebay:'eBay',amazon:'Amazon',jd:'京东',taobao:'淘宝',metricool:'Metricool',meta:'Meta',youtube:'YouTube',tiktok:'TikTok',instagram:'Instagram',cj:'CJ',admitad:'Admitad',hypersku:'HyperSKU',wiio:'Wiio',eprolo:'EPROLO',sourcinbox:'SourcinBox',litcommerce:'LitCommerce',channable:'Channable'};
let labels=[],epoch=0,manual=false,desktop,pending=Promise.resolve();
let retries=0;
const pointerMode=el('pointerMode');
let pointer;
function cancelPointer(){pointer?.cancel();}
function resetPointer(){
 cancelPointer();pointer=null;
 pointerMode.hidden=true;pointerMode.value='click';
}
for(const type of ['mousedown','mouseup','mousemove','click','dblclick']){
 screen.addEventListener(type,event=>{
  if(!manual||!pointer)return;
  if(pointerMode.value==='click')pointer.handle(event);
  else positionTablet(event);
 },true);
}
pointerMode.onchange=()=>{cancelPointer();desktop?.focus();};
for(const type of ['blur','resize','pagehide','pointercancel'])window.addEventListener(type,cancelPointer);
screen.addEventListener('focusout',cancelPointer);
for(const shortcut of shortcuts){
 const [name,,code,...mods]=shortcut;
 const b=document.createElement('button');
 b.textContent=name;
 b.title=[...mods,code.replace('Key','')].join('+');
 if(code==='KeyB')b.id='restoreBrowser';
 b.onclick=()=>{if(manual)sendShortcut(desktop,shortcut)};
 el('keys').append(b);
}
el('send').onclick=()=>{
 const text=el('paste').value;
 el('paste').value='';
 if(!desktop||!text)return;
 el('error').textContent='';
 for(const ch of text){
  const n=ch.codePointAt(0);
  if(n>=32 && !(n>=127&&n<160))desktop.sendKey(n<=255?n:0x01000000|n,'Unidentified');
 }
 desktop.focus();
};
const desk=el('desk');
function fullLabel(){
 el('expand').textContent=document.fullscreenElement||document.webkitFullscreenElement||desk.classList.contains('expanded')?'退出全屏':'全屏';
}
document.addEventListener('fullscreenchange',fullLabel);
document.addEventListener('webkitfullscreenchange',fullLabel);
el('expand').onclick=async()=>{
 try{
  if(document.fullscreenElement)await document.exitFullscreen();
  else if(document.webkitFullscreenElement)document.webkitExitFullscreen();
  else if(desk.classList.contains('expanded'))desk.classList.remove('expanded');
  else if(desk.requestFullscreen)await desk.requestFullscreen();
  else if(desk.webkitRequestFullscreen)desk.webkitRequestFullscreen();
  else desk.classList.add('expanded');
 }catch{desk.classList.toggle('expanded');}
 fullLabel();
};
const current=()=>platform.value+':'+account.value;
function clear(){
 epoch++; manual=false; retries=0;disconnect();
 if(el('expand').textContent==='退出全屏')el('expand').click();
 screen.removeAttribute('src'); screen.hidden=true; el('tip').hidden=false;
 el('resume').disabled=true;el('take').disabled=false;
 el('status').textContent='未接管';el('error').textContent='';
 for(const b of el('pages').children)b.disabled=true;
}
function signedOut(){
 clear(); el('desk').hidden=el('logout').hidden=true;el('login').hidden=false;
}
async function call(action,payload){
 const response=await fetch('/operator/'+action,{method:'POST',headers:{'Content-Type':'application/json','X-Merchant-UI':'1'},body:JSON.stringify(payload),redirect:'error',cache:'no-store'});
 if(response.status===401){signedOut();throw Error('请重新登录。')}
 if(response.status===409)throw Error('工作台正忙或已被其他会话接管。');
 if(!response.ok)throw Error('操作未完成，请检查工作台状态。');
 return response.status===204?null:response.json();
}
function report(err){el('error').textContent=err.message;}
const humanOnly=()=>platform.value==='chrome'||platform.value==='owner';
function choose(){
 clear();el('pages').replaceChildren();
 const human=humanOnly();
 el('resume').textContent=human?'断开桌面':'交还 Agent';
 el('tip').textContent=human?'点击「人工接管」打开独立桌面，仅供本人登录。':'点击「人工接管」后显示远程画面。接管期间 Agent 暂停操作。';
 el('restoreBrowser').hidden=el('paste').parentElement.hidden=el('send').hidden=human;
 if(human)return;
 for(const [page,name] of Object.entries({home:'平台首页',orders:'订单',share:'推广',store:'店铺'})){
  if(platform.value!=='wed2c'&&page!=='home')continue;
  const b=document.createElement('button');b.textContent=name;b.disabled=true;
  b.onclick=()=>input('open',{page});el('pages').append(b);
 }
}
function accounts(){
 account.replaceChildren();
 for(const label of labels){
  const [key,slot]=label.split(':');
  if(key===platform.value)account.add(new Option(slot.toUpperCase(),slot));
 }
 choose();
}
platform.onchange=accounts;account.onchange=choose;
function disconnect(){
 resetPointer();
 el('paste').value='';el('tools').hidden=true;
 const old=desktop;
 desktop=null;
 old?.disconnect();
 screen.replaceChildren();
}
function connect(){
 if(!manual||desktop||document.hidden)return;
 const url=new URL('/operator/desktop',location.href);
 url.protocol='wss:';
 url.searchParams.set('workspace',current());
 screen.hidden=false;el('tip').hidden=true;
 el('status').textContent='正在连接远程桌面…';
 const rfb=new RFB(screen,url.href,{wsProtocols:['binary']});
 desktop=rfb;
 rfb.scaleViewport=true;
 rfb.resizeSession=false;
 rfb.addEventListener('connect',()=>{
  if(desktop!==rfb)return;
  if(current()==='chrome:agent001'){
   pointer=discretePointer(rfb);pointerMode.hidden=false;
  }
  el('tools').hidden=false;el('error').textContent='';el('take').disabled=true;
  el('status').textContent='人工控制 · '+names[platform.value]+' '+account.value.toUpperCase();
 });
 rfb.addEventListener('credentialsrequired',()=>rfb.disconnect());
 rfb.addEventListener('disconnect',()=>{
  if(desktop!==rfb)return;
  resetPointer();desktop=null;screen.hidden=true;el('tools').hidden=true;el('paste').value='';el('tip').hidden=false;
  if(manual&&!document.hidden&&retries<2){
   const version=epoch;
   el('status').textContent='正在重连…';
   setTimeout(()=>{if(version===epoch)connect();},1000*++retries);
   return;
  }
  el('take').disabled=false;
  el('status').textContent='连接已断开';
  report(Error(humanOnly()?'请重新接管独立桌面。':'请重新接管，或点击「交还 Agent」。'));
 });
}
async function control(action){
 const version=epoch,workspace=current();
 el('take').disabled=el('resume').disabled=platform.disabled=account.disabled=true;
 try{
  await pending;
  if(version!==epoch)return;
  await call(action,{workspace});
  if(version!==epoch)return;
  clear();
  if(action==='take'){
   manual=true;el('take').disabled=true;el('resume').disabled=false;
   for(const b of el('pages').children)b.disabled=false;
   connect();
  }else{el('status').textContent=humanOnly()?'桌面已断开':'已交还 Agent';}
 }catch(err){clear();report(err);}
 finally{platform.disabled=account.disabled=false;}
}
el('take').onclick=()=>control('take');
el('resume').onclick=()=>control('resume');
el('logout').onclick=async()=>{signedOut();try{await call('logout',{});}catch{report(Error('退出请求失败，请重新登录后再退出。'));}};
document.addEventListener('visibilitychange',()=>{
 if(!manual)return;
 if(document.hidden){disconnect();screen.hidden=true;}
 else connect();
});
function input(action,params){
 if(!manual)return;
 const version=epoch,workspace=current();
 pending=pending.then(()=>{if(version===epoch&&manual)return call(action,{workspace,...params});}).catch(err=>{if(version===epoch)report(err);});
}
call('list',{}).then(items=>{
 labels=items;
 for(const name of new Set(labels.map(item=>item.split(':')[0])))platform.add(new Option(names[name]||name,name));
 accounts();el('desk').hidden=el('logout').hidden=false;
}).catch(err=>{signedOut();report(err);});

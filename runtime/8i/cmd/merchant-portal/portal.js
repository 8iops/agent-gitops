import {shortcuts,sendShortcut,sendPaste} from './shortcuts.js';
import {profileMenu,sharedTarget,switchInPlace} from './profiles.js';
import RFB from '@novnc/novnc';
import {normalizeButtons,positionTablet,discretePointer} from './mouse.js';
const el=id=>document.getElementById(id);
const platform=el('platform'),account=el('account'),screen=el('view');
for(const type of ['mousedown','mouseup'])screen.addEventListener(type,normalizeButtons,true);
const names={owner:'Codex 云端登录',chrome:'Chrome 独立桌面',wed2c:'WED2C',ebay:'eBay',amazon:'Amazon',jd:'京东',taobao:'淘宝',metricool:'Metricool',meta:'Meta',youtube:'YouTube',tiktok:'TikTok',instagram:'Instagram',x:'X',linkedin:'LinkedIn',threads:'Threads',
 shopify:'Shopify',tiktokshop:'TikTok Shop',etsy:'Etsy',walmart:'Walmart','1688':'1688',pdd:'拼多多',
 pinterest:'Pinterest',googlemerchant:'Google Merchant Center',googleads:'Google Ads',ga4:'Google Analytics 4',searchconsole:'Google Search Console',impact:'impact.com',awin:'Awin',
 cj:'CJ',admitad:'Admitad',hypersku:'HyperSKU',wiio:'Wiio',eprolo:'EPROLO',sourcinbox:'SourcinBox',litcommerce:'LitCommerce',channable:'Channable'};
let menu,selected,epoch=0,manual=false,desktop,pending=Promise.resolve();
let retries=0,focusing=false;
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
const paste=el('paste');
const clearPaste=()=>{paste.value='';};
paste.onfocus=()=>{paste.readOnly=false;};
paste.onblur=()=>{paste.readOnly=true;};
window.addEventListener('pagehide',clearPaste);
for(const shortcut of shortcuts){
 const [name,,code,...mods]=shortcut;
 const b=document.createElement('button');
 b.textContent=name;
 b.title=[...mods,code.replace('Key','')].join('+');
 if(code==='KeyB')b.id='restoreBrowser';
 b.onclick=()=>{clearPaste();if(manual)sendShortcut(desktop,shortcut)};
 el('keys').append(b);
}
el('send').onclick=()=>{
 if(!manual||focusing||humanOnly()||el('tools').hidden){clearPaste();return;}
 el('error').textContent='';
 sendPaste(desktop,paste);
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
const humanOnly=()=>platform.value==='chrome'||platform.value==='owner'||account.value==='legacy-a';
const shared=()=>sharedTarget(menu,platform.value,account.value);
const statusText=()=>shared()?'人工控制 · '+names[platform.value]+' 窗口 · A':'人工控制 · '+names[platform.value]+' '+account.selectedOptions[0].text;
const selectionKey='merchant.selection';
function choose(){
 clearPaste();
 const next=current();
 const sameDesktop=manual&&switchInPlace(menu,selected,next);
 selected=next;
 try{sessionStorage.setItem(selectionKey,next);}catch{}
 if(!sameDesktop)clear();
 el('pages').replaceChildren();
 const human=humanOnly();
 el('resume').textContent=human?'断开桌面':shared()?'将账号 A 交还 Agent':'交还 Agent';
 el('tip').textContent=account.value==='legacy-a'?'仅用于找回原平台资料，独立于共享账号 A。':
  human?'点击「人工接管」打开独立桌面，仅供本人登录。':
  shared()?'接管后进入所选平台窗口。每个平台保留自己的标签页，账号 A 的所有平台暂停 Agent 操作。':
  '点击「人工接管」后显示远程画面。接管期间 Agent 暂停操作。';
 el('restoreBrowser').hidden=paste.parentElement.hidden=el('send').hidden=human;
 if(human)return;
 for(const [page,name] of Object.entries({home:'平台首页',orders:'订单',share:'推广',store:'店铺'})){
  if(platform.value!=='wed2c'&&page!=='home')continue;
  const b=document.createElement('button');b.textContent=name;b.disabled=!manual;
  b.onclick=()=>input('open',{page});el('pages').append(b);
 }
 if(sameDesktop){
  el('error').textContent='';
  focusWindow();
 }
}
function platforms(preferred){
 platform.replaceChildren();
 const options=menu.accounts.get(account.value);
 for(const key of options)platform.add(new Option(names[key]||key,key));
 if(options.includes(preferred))platform.value=preferred;
 else if(account.value==='a'&&options.includes('meta'))platform.value='meta';
 choose();
}
account.onchange=()=>platforms();
platform.onchange=choose;
function disconnect(){
 resetPointer();
 clearPaste();el('tools').hidden=true;
 const old=desktop;
 desktop=null;
 old?.disconnect();
 screen.replaceChildren();
}
// Wait for the controller to confirm the selected window before accepting input.
async function focusWindow(){
 if(focusing)return;
 focusing=true;
 const version=epoch,workspace=current(),rfb=desktop;
 if(rfb)rfb.viewOnly=true;
 el('tools').hidden=true;
 el('status').textContent='正在切换到 '+names[platform.value]+'…';
 platform.disabled=account.disabled=el('resume').disabled=true;
 for(const b of el('pages').children)b.disabled=true;
 try{
  await pending;
  if(version!==epoch||!manual)return;
  await call('focus',{workspace});
  if(version!==epoch||!manual)return;
  if(rfb&&desktop===rfb){
   rfb.viewOnly=false;
   el('tools').hidden=false;
   el('status').textContent=statusText();
  }else connect();
 }catch(err){
  if(version!==epoch)return;
  clear();
  el('resume').disabled=false;
  el('status').textContent='窗口切换失败，Agent 已暂停';
  report(err);
 }finally{
  focusing=false;
  platform.disabled=account.disabled=false;
  if(version===epoch&&manual){
   el('resume').disabled=false;
   for(const b of el('pages').children)b.disabled=false;
  }
 }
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
  el('status').textContent=statusText();
 });
 rfb.addEventListener('credentialsrequired',()=>rfb.disconnect());
 rfb.addEventListener('disconnect',()=>{
  if(desktop!==rfb)return;
  resetPointer();desktop=null;screen.hidden=true;el('tools').hidden=true;clearPaste();el('tip').hidden=false;
  if(manual&&!document.hidden&&retries<2){
   const version=epoch;
   el('status').textContent='正在重连…';
   setTimeout(()=>{if(version===epoch)reconnect();},1000*++retries);
   return;
  }
  el('take').disabled=false;
  el('status').textContent='连接已断开';
  report(Error(humanOnly()?'请重新接管独立桌面。':'请重新接管，或点击「交还 Agent」。'));
 });
}
async function control(action){
 clearPaste();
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
   if(shared())await focusWindow();else connect();
  }else{el('status').textContent=humanOnly()?'桌面已断开':shared()?'账号 A 已交还 Agent':'已交还 Agent';}
 }catch(err){clear();report(err);}
 finally{platform.disabled=account.disabled=false;}
}
el('take').onclick=()=>control('take');
el('resume').onclick=()=>control('resume');
el('logout').onclick=async()=>{try{sessionStorage.removeItem(selectionKey);}catch{}signedOut();try{await call('logout',{});}catch{report(Error('退出请求失败，请重新登录后再退出。'));}};
function reconnect(){
 if(!manual||desktop||document.hidden)return;
 if(shared())focusWindow();else connect();
}
document.addEventListener('visibilitychange',()=>{
 if(!manual)return;
 if(document.hidden){disconnect();screen.hidden=true;}
 else reconnect();
});
function input(action,params){
 clearPaste();
 if(!manual)return;
 const version=epoch,workspace=current();
 pending=pending.then(()=>{if(version===epoch&&manual)return call(action,{workspace,...params});}).catch(err=>{if(version===epoch)report(err);});
}
call('list',{}).then(items=>{
 let previous;
 try{previous=sessionStorage.getItem(selectionKey);}catch{}
 menu=profileMenu(items,previous);
 if(!menu.initial)throw Error('此身份暂无可用工作台。');
 for(const key of menu.accounts.keys()){
  const name=key==='legacy-a'?'原平台资料 A':key==='a'&&menu.shared?'A · 共享 Chrome':key.toUpperCase();
  account.add(new Option(name,key));
 }
 const [preferred,slot]=menu.initial.split(':');
 account.value=slot;
 platforms(preferred);el('desk').hidden=el('logout').hidden=false;
}).catch(err=>{signedOut();report(err);});

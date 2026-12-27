'use strict';
const el=id=>document.getElementById(id);
const platform=el('platform'),account=el('account'),screen=el('view');
const names={wed2c:'WED2C',ebay:'eBay',amazon:'Amazon',jd:'京东',taobao:'淘宝',metricool:'Metricool',meta:'Meta',youtube:'YouTube',tiktok:'TikTok',instagram:'Instagram',cj:'CJ',admitad:'Admitad',hypersku:'HyperSKU',wiio:'Wiio',eprolo:'EPROLO',sourcinbox:'SourcinBox',litcommerce:'LitCommerce',channable:'Channable'};
let labels=[],epoch=0,manual=false,frame,pending=Promise.resolve();
const current=()=>platform.value+':'+account.value;
function clear(){
 epoch++; manual=false; frame=null;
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
function choose(){
 clear();el('pages').replaceChildren();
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
async function refresh(version){
 if(version!==epoch||!manual||document.hidden)return;
 try{
  const result=await call('view',{workspace:current()});
  if(version!==epoch||!manual||document.hidden)return;
  if(result.workspace!==current())throw Error('工作台不匹配。');
  frame=result;screen.src='data:image/jpeg;base64,'+result.data;screen.hidden=false;el('tip').hidden=true;
  el('status').textContent='人工控制 · '+(result.site||'起始页');
 }catch(err){
  if(version===epoch){clear();report(err);}
  return;
 }
 setTimeout(()=>refresh(version),900);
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
   refresh(epoch);
  }else{el('status').textContent='已交还 Agent';}
 }catch(err){clear();report(err);}
 finally{platform.disabled=account.disabled=false;}
}
el('take').onclick=()=>control('take');
el('resume').onclick=()=>control('resume');
el('logout').onclick=async()=>{signedOut();try{await call('logout',{});}catch{report(Error('退出请求失败，请重新登录后再退出。'));}};
document.addEventListener('visibilitychange',()=>{
 if(!manual)return;
 epoch++;frame=null;screen.hidden=true;screen.removeAttribute('src');
 if(!document.hidden)refresh(epoch);
});
function input(action,params){
 if(!manual)return;
 const version=epoch,workspace=current();
 pending=pending.then(()=>{if(version===epoch&&manual)return call(action,{workspace,...params});}).catch(err=>{if(version===epoch)report(err);});
}
function at(e){
 const r=screen.getBoundingClientRect();
 return {x:Math.floor((e.clientX-r.left)*frame.w/r.width),y:Math.floor((e.clientY-r.top)*frame.h/r.height)};
}
screen.onclick=e=>{screen.focus();if(frame)input('click',at(e));};
screen.onwheel=e=>{if(frame){e.preventDefault();input('scroll',{...at(e),dy:Math.max(-2000,Math.min(2000,e.deltaY))});}};
screen.onkeydown=e=>{
 if(e.ctrlKey||e.metaKey||e.altKey||!frame)return;
 e.preventDefault();
 if(e.key.length===1)input('text',{text:e.key});
 else if(['Backspace','Enter','Tab','ArrowLeft','ArrowRight','Escape','Delete'].includes(e.key))input('key',{key:e.key});
};
screen.onpaste=e=>{
 if(!frame)return;
 e.preventDefault();input('text',{text:e.clipboardData.getData('text/plain')});
};
call('list',{}).then(items=>{
 labels=items;
 for(const name of new Set(labels.map(item=>item.split(':')[0])))platform.add(new Option(names[name]||name,name));
 accounts();el('desk').hidden=el('logout').hidden=false;
}).catch(err=>{signedOut();report(err);});

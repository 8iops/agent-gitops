'use strict';
const $ = id => document.getElementById(id);
const el = (tag, cls, value) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (value !== undefined) node.textContent = value;
  return node;
};
const origin = 'https://eighti.service.re8ch.com';
const preview = location.hostname === '8i.fyi' || location.hostname === 'www.8i.fyi';
// Keep the session on its first-party origin, including in Safari.
if(preview)location.replace(origin+'/hive/');
const entry = origin + '/login/hive?fresh=1';
let workspace=history.state?.hiveWorkspace || '';
function updateWorkspace(){
  const nav=$('navigator'), fallback=$('workspace');
  const orgs=data?.organizations || [];
  const ready=typeof nav.setWorkspaceDirectory==='function';
  if(ready)nav.setWorkspaceDirectory(data?{selected:data.organizationRef,organizations:orgs}:null);
  fallback.hidden=!orgs.length||(ready&&!matchMedia('(max-width:740px)').matches);
  fallback.replaceChildren(...orgs.map(o=>new Option(o.label||o.ref,o.ref,false,o.ref===data.organizationRef)));
}
function chooseWorkspace(ref){
  if(!data?.organizations?.some(o=>o.ref===ref)||ref===data.organizationRef||sending)return;
  if($('body').value&&!confirm('切换本页组织会清空未发送的草稿，继续吗？')){updateWorkspace();return}
  workspace=ref;
  history.replaceState({...history.state,hiveWorkspace:ref},'');
  clear();
  refresh();
}
$('navigator').addEventListener('re8ch-workspace-change',e=>chooseWorkspace(e.detail.ref));
$('workspace').onchange=e=>chooseWorkspace(e.target.value);
customElements.whenDefined('re8ch-navigator').then(updateWorkspace);
matchMedia('(max-width:740px)').addEventListener('change',updateWorkspace);
const roster = 'Aurora Eclipse Magnetar Nebula Pulsar Quasar Redshift Solaris Supernova Zenith'.split(' ');
const states = {working:'处理中',deferred:'等待重试',queued:'已排队',received:'已确认收取',completed:'已回复'};
const labels = {map:'Centurion',directory:'实时目录',catalog:'工具目录'};
let portraits = {}, selected = new Set(['Aurora']), view = 'map', tab = 'talk', multi = false;
let data = null, directory = null, catalog = null, busy = false, sending = false, failed = [], epoch = 0;
const stamp = v => v ? new Date(v).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'}) : '—';
const route = n => data?.routes.find(r => r.agentRef === 'centurion-'+n.toLowerCase() && r.routeRef === 'direct:'+r.agentRef);
const enabled = n => data?.organizationRef === 're8ch' && Date.parse(route(n)?.expiresAt)>Date.now();
const nameFor = ref => roster.find(n=>route(n)?.routeRef===ref);
function icon(n,url) {
  const img = el('img');
  img.alt = '';
  img.src = portraits[n] || (url?.startsWith('data:image/') ? url : portraits.Aurora);
  return img;
}
function state(n){
  const r=route(n);
  if(!r)return '';
  if(data.messages.some(m=>m.routeRef===r.routeRef && m.state==='working' && Date.now()-Date.parse(m.updatedAt)<600000))return 'work';
  return Date.now()-Date.parse(r.seenAt)<420000 ? 'on' : '';
}
function dot(n) {
  const d=el('i','dot '+state(n));
  d.title = route(n)?.seenAt ? '最近签到 '+stamp(route(n).seenAt) : '尚无签到记录';
  return d;
}
function choose(name,add) {
  if(sending)return;
  if(multi || add){
    multi=true;
    if(selected.has(name))selected.delete(name);else selected.add(name);
  }else selected=new Set([name]);
  $('notice').textContent='';
  render();
}
function build(){
  for(const n of roster){
    for(const group of ['roster','comb']){
      const b=el('button', group==='comb'?'cell':'person');
      b.dataset.name=n;
      const inside=group==='comb'?el('span','inside'):b;
      inside.append(icon(n),el(group==='comb'?'b':'span','',n),dot(n));
      if(inside!==b)b.append(inside);
      b.onclick=e=>choose(n,e.shiftKey||e.metaKey||e.ctrlKey);
      $(group).append(b);
    }
  }
}
function render(){
  $('multi').setAttribute('aria-pressed',multi);
  $('multi').textContent=multi?'结束多选':'多选';
  $('all').textContent=selected.size>1?'清空选择':'全选';
  $('all').disabled=sending;
  $('multi').disabled=sending;
  updateWorkspace();
  $('login').hidden=!!data || typeof $('navigator').setWorkspaceDirectory==='function';
  $('devices').hidden=!data?.deviceReview;
  if(!data?.deviceReview && $('deviceReview').open)$('deviceReview').close();
  $('logout').hidden=!data;
  $('org').textContent=data?.organizationRef || 'Centurion';
  $('stat').textContent=data ? roster.filter(enabled).length+' / 10 可发消息':'';
  for(const b of document.querySelectorAll('[data-name]')){
    const n=b.dataset.name;
    b.classList.toggle('active',selected.has(n));
    b.setAttribute('aria-pressed',selected.has(n));
    b.querySelector('.dot').replaceWith(dot(n));
  }
  const n=[...selected][0];
  $('openHistory').disabled=selected.size!==1||!enabled(n);
  const topic=$('topic');topic.replaceChildren();
  if(selected.size===1) topic.append(icon(n),el('span','',n),el('small','',!data?'未登录':!enabled(n)?'未获授权':state(n)==='work'?'处理中':state(n)==='on'?'已签到':'未确认'));
  else topic.append(el('span','',selected.size?'群发 · '+selected.size+' 位':'选择成员'));
  $('recipients').textContent=selected.size>1?[...selected].join(' · '):route(n||'')?.seenAt?'最近签到 '+stamp(route(n).seenAt):'';
  $('body').disabled=!data || sending || !selected.size || ![...selected].every(enabled);
  $('send').disabled=$('body').disabled || !$('body').value.trim();
  $('send').textContent=sending?'发送中…':selected.size>1?'群发 ↑':'发送 ↑';
  $('hint').textContent=$('body').disabled&&!sending?'仅限已授权的收件人':'⌘ / Ctrl + Enter';
  renderFeed();
  if(view!=='map')renderList();
}
function explain(parent,heading,text,login=false){
  const blank=el('div','empty');
  if(parent===$('feed') && selected.size===1)blank.append(icon([...selected][0]));
  blank.append(el('strong','',heading),el('div','',text));
  if(login){const a=el('a','gold','通过 Re8ch 登录 ↗');a.href=entry;blank.append(a)}
  parent.append(blank);
}
function renderFeed(){
  const f=$('feed'), bottom=f.scrollHeight-f.scrollTop-f.clientHeight<36, old=f.scrollTop;
  const key=tab+[...selected].join();
  f.replaceChildren();
  if(!data) return explain(f,'连接你的工作空间','通过 Re8ch Identity Federation 登录，查看实时目录、发起对话和追踪回复。',true);
  if(data.organizationRef!=='re8ch'){
    explain(f,'切换至 re8ch','你当前在 '+data.organizationRef+'。Centurion 的对话需要 re8ch 成员身份。');
    if(data.organizations?.some(o=>o.ref==='re8ch')){
      const button=el('button','gold','仅本页切换到 re8ch');
      button.onclick=()=>chooseWorkspace('re8ch');
      f.firstChild.append(button);
    }
    return;
  }
  if(!selected.size)return explain(f,'选择收件人','点击左侧成员或蜂格。');
  if(![...selected].every(enabled))return explain(f,'当前组织没有完整发送权限','请检查 Re8ch 当前组织和收件箱授权。仅已授权成员可接收消息。');
  const msgs=data.messages.filter(m=>selected.has(nameFor(m.routeRef)));
  if(tab==='activity'){
    const events=[];
    for(const name of selected){
      const r=route(name);
      if(r?.seenAt)events.push([r.seenAt,name,'收件箱签到']);
    }
    for(const m of msgs){
      const name=nameFor(m.routeRef);
      events.push([m.createdAt,name,'消息已进入收件箱']);
      if(m.updatedAt||m.ackedAt)events.push([m.updatedAt||m.ackedAt,name,[states[m.state],...(m.tools||[])].join(' · ')]);
    }
    for(const [time,name,title] of events.sort((a,b)=>Date.parse(a[0])-Date.parse(b[0]))){
      const row=el('div','bubble'); row.append(el('small','',stamp(time)+' · '+name),document.createTextNode(title));f.append(row);
    }
    if(!events.length)explain(f,'等待首次签到','有消息或签到后会在这里显示。');
  }else{
    for(const m of msgs){
      const name=nameFor(m.routeRef);
      const b=el('div','bubble mine');
      b.append(el('small','',stamp(m.createdAt)+' → '+name+' · '+(states[m.state]||m.state)),document.createTextNode(m.body));f.append(b);
      if(m.reply){
        const a=el('div','bubble');
        a.append(el('small','',name+' · '+stamp(m.updatedAt)),document.createTextNode(m.reply));f.append(a);
      }
    }
    if(!msgs.length)explain(f,'开始对话','点击「任务历史」查看已有的执行记录。每位成员约每 5 分钟检查一次收件箱。你发出的消息与回复只在自己的对话中显示。');
  }
  f.scrollTop=bottom||f.dataset.key!==key ? f.scrollHeight : old;f.dataset.key=key;
}
function renderList(){
  const list=$('records');list.replaceChildren();
  if(!data)return explain(list,'登录后查看'+labels[view],'目录按当前组织的访问权限加载。',true);
  const items=view==='catalog'?catalog?.items:directory?.agents;
  if(!items)return explain(list,'目录暂不可用','请刷新，或检查组织权限。');
  const q=$('filter').value.toLowerCase();
  const rows=items.map(a=>{
    const name=roster.find(n=>[n.toLowerCase(),'centurion-'+n.toLowerCase()].includes((a.displayName||a.agentRef||'').toLowerCase()));
    return view==='catalog'?[a.toolName,a.serverRef+' · '+a.ownerOrganization,null,null]:
      [a.displayName||a.agentRef,[a.state,a.activityCategory,stamp(a.heartbeatAt)].filter(Boolean).join(' · '),name,a.avatarUrl];
  });
  if(view==='directory'){
    for(const n of roster)if(route(n)&&!rows.some(row=>row[2]===n))rows.push([n,'Centurion · 最近签到 '+stamp(route(n).seenAt),n]);
    for(const row of rows){if(row[2]&&state(row[2]))row[1]='收件箱已签到 · '+stamp(route(row[2]).seenAt)}
    if(directory.directoryPartial)list.append(el('p','','部分目录源暂时不可用'));
  }
  for(const [title,subtitle,n,url] of rows){
    if(!(title+' '+subtitle).toLowerCase().includes(q))continue;
    const row=el(n?'button':'div','row'), info=el('div');
    if(n||url)row.append(icon(n||title,url));
    info.append(el('b','',title),el('small','',subtitle));row.append(info);
    if(n){row.onclick=()=>choose(n,false);row.append(dot(n))}
    list.append(row);
  }
  if(!list.children.length)explain(list,'没有匹配项','尝试其他名称或检查当前组织。');
}
function clear(){
  $('archive').close();resetHistory();
  epoch++;data=directory=catalog=null;failed=[];$('body').value='';$('notice').textContent='';$('confirm').close();
  $('records').replaceChildren();$('preview').textContent='';$('sync').textContent='公开预览 · 登录后查看实时状态';render();
}
async function api(action,body){
  const res=await fetch('/hive/api/'+action,{method:body?'POST':'GET',headers:{'X-8i-Hive':'1',...(workspace?{'X-8i-Workspace':workspace}:{}),'Content-Type':'application/json'},
    body:body?JSON.stringify(body):undefined,cache:'no-store',signal:AbortSignal.timeout(20000)});
  if(res.status===401){
    if(action==='context' && workspace){
      workspace='';history.replaceState({...history.state,hiveWorkspace:''},'');clear();
      return api('context');
    }
    if(data)clear();throw Error('请登录')
  }
  if(!res.ok)throw Error('HTTP '+res.status);
  return res.status===204?null:(await res.json()).result;
}
async function refresh(){
  if(preview||busy||document.hidden)return;
  busy=true;
  const rev=epoch;
  try{
    const ctx=await api('context');
    if(rev!==epoch)return;
    if(data && data.organizationRef!==ctx.organizationRef){clear();return}
    data=ctx;workspace=ctx.organizationRef;
    $('sync').textContent='最近 100 条对话 · '+new Date().toLocaleTimeString('zh-CN')+' 更新';
    if(view!=='map'){
      const mode=view;
      const result=await api(mode);
      if(rev!==epoch)return;
      if(result.organizationRef && result.organizationRef!==data.organizationRef){clear();return}
      if(mode==='catalog')catalog=result;else directory=result;
    }
    render();
    if(!$('archive').open)restoreTask();
    else if(!enabled(archiveAgent))$('archive').close();
  }catch(e){if(e.message!=='请登录')$('sync').textContent='刷新失败 · '+e.message}
  finally{busy=false;if(rev!==epoch&&!data&&workspace)refresh()}
}
function switchView(v){
  view=v;
  document.querySelectorAll('[data-view]').forEach(b=>b.classList.toggle('active',b.dataset.view===v));
  $('title').textContent=labels[v];$('kicker').textContent={map:'01 / SWARM',directory:'01 / LIVE DIRECTORY',catalog:'01 / CATALOG'}[v];
  $('field').hidden=v!=='map';$('explore').hidden=v==='map';$('filter').value='';render();refresh();
}
async function dispatch(list){
  if(sending||!data)return;
  sending=true;
  const rev=epoch;
  $('notice').textContent='投递中…';render();
  const results=await Promise.allSettled(list.map(item=>api('send',item)));
  sending=false;
  if(epoch!==rev){render();return}
  failed=list.filter((_,i)=>results[i].status==='rejected');
  $('notice').textContent='已投递 '+(list.length-failed.length)+' / '+list.length;
  if(failed.length){
    $('notice').append(document.createTextNode(' · 失败 '+failed.map(x=>nameFor(x.routeRef)).join('、')));
    const retry=el('button','','重试失败项');retry.onclick=()=>dispatch(failed);$('notice').append(retry);
  }else $('body').value='';
  render();refresh();
}
function send(){
  const text=$('body').value.trim();
  if(!text||$('body').disabled||sending)return;
  if(new TextEncoder().encode(text).length>8192){$('notice').textContent='消息超过 8192 字节';return}
  const list=[...selected].map(n=>({routeRef:route(n).routeRef,requestKey:crypto.randomUUID(),body:text}));
  if(list.length===1)return dispatch(list);
  $('confirmtext').textContent='分别发送给 '+list.length+' 位成员：'+[...selected].join('、');
  $('preview').textContent=text;
  $('accept').onclick=()=>{$('confirm').close();dispatch(list)};
  $('confirm').showModal();
}
$('cancel').onclick=()=>$('confirm').close();
$('send').onclick=send;
$('body').oninput=()=>{$('send').disabled=!$('body').value.trim()};
$('body').onkeydown=e=>{if(e.key==='Enter'&&(e.metaKey||e.ctrlKey))send()};
$('logout').onclick=async()=>{try{await api('logout',{});workspace='';history.replaceState({...history.state,hiveWorkspace:''},'');clear()}catch(e){$('notice').textContent='退出失败，请重试'}};
$('all').onclick=()=>{multi=true;selected=selected.size>1?new Set():new Set(roster.filter(n=>!data||enabled(n)));render()};
$('multi').onclick=()=>{multi=!multi;if(!multi)selected=new Set([[...selected][0]||'Aurora']);render()};
$('filter').oninput=renderList;
$('refresh').onclick=()=>preview?location.reload():refresh();
document.querySelectorAll('[data-view]').forEach(b=>b.onclick=()=>switchView(b.dataset.view));
document.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>{tab=b.dataset.tab;document.querySelectorAll('[data-tab]').forEach(x=>x.classList.toggle('active',x===b));renderFeed()});
fetch('/hive/portraits.json').then(r=>r.json()).then(p=>{
  portraits=p;build();render();refresh();
  if(!preview){setInterval(()=>{if(data)refresh()},20000);document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh()})}
});

let historyEpoch=0, archiveEvents=[], activeTask='', archiveAgent='';
const eventLabels={message:'你的消息',request:'任务请求',task_started:'开始执行',commentary:'进度更新',final_answer:'最终回复',tool:'工具',usage:'模型用量',task_complete:'执行结束',turn_aborted:'执行中断',checkpoint:'任务状态'};
const taskTitle=t=>({'centurion-inbox':'收件箱对话','centurion-onboarding':'身份与工具接入'}[t]||t);
const fullTime=t=>new Date(t).toLocaleString('zh-CN',{hour12:false});
function resetHistory(){
  renderedTask='';historyEpoch++;archiveEvents=[];activeTask='';
  $('taskIndex').replaceChildren();$('timeline').replaceChildren();
  $('historyQuery').value='';$('historyCount').textContent='';$('exportHistory').disabled=true;
}
let renderedTask='', searchTimer;
const searchText=new WeakMap();
function searchable(e){
  if(!searchText.has(e))searchText.set(e,JSON.stringify(e).toLowerCase());
  return searchText.get(e);
}
function historyIndex(){
  const tasks=new Map(), query=$('historyQuery').value.trim().toLowerCase();
  for(const e of archiveEvents){
    if(!tasks.has(e.event))tasks.set(e.event,[]);
    tasks.get(e.event).push(e);
  }
  const matches=[...tasks].filter(([,items])=>!query||taskTitle(items[0].task).includes(query)||items.some(e=>searchable(e).includes(query)));
  $('historyCount').textContent=matches.length+' / '+tasks.size+' 项任务 · '+archiveEvents.length+' 条记录';
  if(!matches.some(([id])=>id===activeTask))activeTask=matches[0]?.[0]||'';
  const list=$('taskIndex');list.replaceChildren();
  const panel=$('timeline'), redraw=!activeTask||renderedTask!==activeTask;
  if(redraw){panel.replaceChildren();panel.scrollTop=0}
  renderedTask=activeTask;
  if(activeTask)history.replaceState(history.state,'','#thread/'+archiveAgent+'/'+encodeURIComponent(activeTask));
  if(!matches.length)panel.append(el('p','empty',query?'没有匹配的历史记录':'尚无可见任务。历史记录随收件检查同步。'));
  for(const [id,items] of matches){
    const first=items[0], cp=items.find(e=>e.kind==='checkpoint')?.data;
    const title=taskTitle(first.task),status=[cp?.turn_status||cp?.status,cp?.task_result==='UNKNOWN'?'未标注结果':cp?.task_result].filter(Boolean).join(' · ')||items.find(e=>e.kind==='message')?.data.state||eventLabels[first.kind];
    const b=el('button','taskLink');
    b.setAttribute('aria-pressed',String(id===activeTask));
    b.append(el('b','',title),el('small','',stamp(first.at)+' · '+status),el('span','',items.find(x=>['request','message'].includes(x.kind))?.data.text||id));
    b.onclick=()=>{activeTask=id;historyIndex()};list.append(b);
    if(id!==activeTask||!redraw)continue;
    const rows=[...items].sort((a,b)=>Date.parse(a.at)-Date.parse(b.at)||a.seq-b.seq||a.part-b.part);
    const thread=items.find(x=>x.thread);
    const usage=items.filter(x=>x.kind==='usage').reduce((n,x)=>n+(x.data.total_tokens||0),0);
    panel.append(el('div','mono eyebrow',fullTime(rows[0].at)),el('h2','',title+' · '+status),
      el('p','metrics',[thread?.model,items.filter(x=>x.kind==='tool').length+' 次工具调用',usage.toLocaleString()+' tokens'].filter(Boolean).join('   /   ')));
    const meta=el('details','meta');
    meta.append(el('summary','','任务标识与校验信息'),el('pre','',JSON.stringify({event:id,thread:thread?.thread,checkpoint:cp},null,2)));panel.append(meta);
    if(cp?.missingRollout||cp?.unreadable)panel.append(el('p','warning','部分源记录缺失或无法读取，详见校验信息。'));
    for(const e of rows){
      const d=e.data;
      const compact=['usage','tool','checkpoint'].includes(e.kind);
      const row=el(compact?'details':'section','historyItem '+e.kind);
      let label=eventLabels[e.kind]||e.kind;
      if(e.kind==='tool')label=[d.server,d.tool||d.type,d.status,d.exitCode!=null?'exit '+d.exitCode:'',d.duration_ms!=null?d.duration_ms+' ms':''].filter(Boolean).join(' · ');
      if(e.kind==='usage')label+=' · '+d.total_tokens+' tokens';
      if(e.kind==='checkpoint')label+=' · '+[d.status,d.task_result].filter(Boolean).join(' / ');
      if(e.kind==='task_complete'&&d.duration_ms!=null)label+=' · '+(d.duration_ms/1000).toFixed(1)+' s';
      row.append(el(compact?'summary':'small','',fullTime(e.at)+'   '+label));
      if(compact){
        if(d.type==='Plan'&&d.text){row.append(el('p','',d.text));row.open=true}
        row.ontoggle=()=>{
          if(row.open&&!row.querySelector('pre'))row.append(el('pre','',JSON.stringify({turn:e.turn,...d},null,2)));
        };
      }
      else if(d.text)row.append(el('p','',d.text));
      if(e.kind==='message'&&d.reply&&!items.some(x=>x.kind==='final_answer'))row.append(el('p','',d.reply));
      panel.append(row);
    }
  }
}
async function loadHistory(target='',scroll=0){
  const ref=route(archiveAgent)?.routeRef;
  if(!ref)return;
  resetHistory();
  activeTask=target;
  const version=historyEpoch;
  $('archiveTitle').textContent=archiveAgent+' / 工作台';
  $('historyCount').textContent='正在读取历史…';
  let next=null;
  try{
    do{
      const page=await api('history',{route:ref,...next});
      if(version!==historyEpoch)return;
      archiveEvents.push(...page.events);
      next=page.next;
      if(next&&!target&&!renderedTask&&archiveEvents.length)historyIndex();
      $('historyCount').textContent='已读取 '+archiveEvents.length+' 条记录…';
    }while(next);
    if(target&&!archiveEvents.some(e=>e.event===target)){
      $('historyCount').textContent='当前工作空间中找不到该任务';
      $('timeline').append(el('p','warning','请检查链接或选择其他成员。'));
      return;
    }
    renderedTask='';
    const position=target?scroll:$('timeline').scrollTop;
    historyIndex();
    if(!target||target===activeTask)$('timeline').scrollTop=position;
    $('taskIndex').querySelector('[aria-pressed=true]')?.scrollIntoView({block:'nearest'});
    $('exportHistory').disabled=!archiveEvents.length;
  }catch(e){if(version===historyEpoch)$('historyCount').textContent='加载未完成，请刷新重试 · '+e.message}
}
const editor=document.querySelector('.composer'), notice=$('notice');
function openDesk(agent,target=''){
  if(!roster.includes(agent)||!enabled(agent)||sending)return;
  archiveAgent=agent;
  multi=false;selected=new Set([agent]);render();
  $('agentPicker').replaceChildren(...roster.filter(enabled).map(n=>new Option(n,n,false,n===agent)));
  $('writeTask').append(notice,editor);
  $('body').placeholder='向 '+agent+' 发送新任务（独立会话）';
  if(!$('archive').open)$('archive').showModal();
  loadHistory(target);
}
function restoreTask(){
  const [,agent,id]=location.hash.match(/^#thread\/([A-Za-z]+)\/([^/]+)$/)||[];
  if(agent&&!$('body').value){
    try{openDesk(agent,decodeURIComponent(id))}catch{}
  }
}
$('agentPicker').onchange=e=>{
  if(sending||$('body').value){e.target.value=archiveAgent;notice.textContent='请先完成当前消息';return}
  notice.textContent='';openDesk(e.target.value);
};
$('openHistory').onclick=()=>openDesk([...selected][0]);
$('reloadHistory').onclick=()=>loadHistory(activeTask,$('timeline').scrollTop);
$('closeHistory').onclick=()=>$('archive').close();
$('archive').onclose=()=>{
  document.querySelector('.panel').append(notice,editor);
  $('body').placeholder='输入消息…';
  if(location.hash.startsWith('#thread/'))history.replaceState(history.state,'',location.pathname+location.search);
  clearTimeout(searchTimer);resetHistory();
};
$('historyQuery').oninput=()=>{clearTimeout(searchTimer);searchTimer=setTimeout(historyIndex,150)};
$('exportHistory').onclick=()=>{
  const file=new Blob([JSON.stringify({organization:data.organizationRef,agent:archiveAgent,exportedAt:new Date().toISOString(),events:archiveEvents},null,2)],{type:'application/json'});
  const a=el('a');a.href=URL.createObjectURL(file);a.download=archiveAgent+'-history.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000);
};

let reviewVersion=0;
const reviewDialog=$('deviceReview');
reviewDialog.onclose=()=>{
  reviewVersion++;
  $('deviceList').replaceChildren();
  $('deviceNotice').textContent='';
};
$('closeDevices').onclick=()=>reviewDialog.close();
$('devices').onclick=()=>{reviewDialog.showModal();loadDevices()};
$('reloadDevices').onclick=()=>loadDevices();
async function loadDevices(){
  const version=++reviewVersion, list=$('deviceList'), note=$('deviceNotice');
  list.replaceChildren();
  note.textContent='正在获取申请…';
  try{
    const entries=await api('devices',{});
    if(version!==reviewVersion||!reviewDialog.open)return;
    note.textContent=entries.length?'待核对 · '+entries.length:'暂无有效申请。申请提交后 15 分钟内可以批准。';
    for(const {route:ref,ref:digest,device:d} of entries){
      const card=el('article'), title=nameFor(ref)||ref;
      const button=el('button','gold','批准此设备');
      const status=el('p');
      status.setAttribute('role','status');
      card.append(el('h3','',title),el('p','','审批截止 '+fullTime(d.approveBefore)+' · 有效至 '+fullTime(d.validUntil)));
      for(const [label,value] of [['账号',d.subjectId],['运行实例',d.runtimeUID],['设备',d.keyId],['Ed25519 公钥',d.publicKey]]){
        card.append(el('small','',label),el('code','',value));
      }
      card.append(button,status);
      list.append(card);
      button.onclick=async()=>{
        if(!data?.deviceReview||version!==reviewVersion)return;
        if(Date.now()>=Date.parse(d.approveBefore)){
          button.disabled=true;status.textContent='申请已过期，请让 Agent 重新申请。';return;
        }
        if(!confirm('批准 '+title+' 的设备？\n公钥 '+d.publicKey+'\n有效至 '+fullTime(d.validUntil)))return;
        button.disabled=true;
        status.textContent='等待 UserHub 确认…';
        try{
          const result=await api('devices',{ref:digest});
          if(result.approved!==digest)throw Error();
          status.textContent='UserHub 已批准，等待 Agent 签名验证。';
          button.textContent='已批准';
        }catch(e){
          status.textContent=e.message==='HTTP 403'?'UserHub 未授权，请使用独立的组织所有者账号。':
            e.message==='HTTP 409'?'申请已变更或过期，请刷新。':'未确认审批结果，请先核对 UserHub 状态。';
        }
      };
    }
  }catch(e){if(version===reviewVersion)note.textContent='读取失败 · '+e.message}
}

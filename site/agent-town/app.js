"use strict";
const agents = ["aurora","eclipse","magnetar","nebula","pulsar","quasar","redshift","solaris","supernova","zenith"];
const sources = [{repo:"8iops/agent-gitops",workflow:"agent-town-task.yml"},{repo:"re8ch/service-backend",workflow:"agent-federation-task.yml"}];
const labels = {running:"执行中",queued:"排队",success:"成功",failure:"失败",cancelled:"已取消",unknown:"未完成 / 其他"};
let runs = [];
const $ = id => document.getElementById(id);
function state(run) { return run.status === "completed" ? (run.conclusion || "unknown") : run.status === "in_progress" ? "running" : "queued"; }
function identity(run) { return agents.find(a => new RegExp("(?:^|[^a-z])"+a+"(?:[^a-z]|$)","i").test(run.display_title || "")) || "unassigned"; }
function node(tag,text) { const el=document.createElement(tag); el.textContent=text; return el; }
function render() {
  const visible=runs.filter(r=>(!$("agent").value || identity(r)===$("agent").value)&&(!$("state").value || state(r)===$("state").value));
  $("counts").textContent=`${visible.length} 个任务 / 最近 ${runs.length} 个公开任务 · ${runs.filter(r=>state(r)==="running").length} 执行中 · ${runs.filter(r=>state(r)==="queued").length} 排队`;
  $("tasks").replaceChildren();
  for(const run of visible) { const card=node("article",""); card.append(node("p",`${identity(run)} · ${labels[state(run)] || state(run)}`),node("h3",run.display_title),node("p",`${run.repository.full_name} · #${run.run_number}`)); const link=node("a","查看运行、报告与补丁 ↗"); link.href=run.html_url; link.target="_blank"; link.rel="noopener"; card.append(link); $("tasks").append(card); }
  if(!visible.length) $("tasks").append(node("p","当前筛选没有任务。"));
  const query=new URLSearchParams(); if($("agent").value)query.set("agent",$("agent").value);if($("state").value)query.set("state",$("state").value);history.replaceState(null,"",location.pathname+(query.size?"?"+query:""));
}
async function recent({repo, workflow}) {
  const url = 'https://api.github.com/repos/'+repo+'/actions/workflows/'+workflow+'/runs?per_page=100';
  const response = await fetch(url, {cache:'no-store', credentials:'omit', signal:AbortSignal.timeout(15000)});
  if (!response.ok) throw Error(repo+' · HTTP '+response.status);
  const data = await response.json();
  return data.workflow_runs.filter(run =>
    run.repository?.full_name === repo &&
    run.html_url?.startsWith('https://github.com/'+repo+'/actions/runs/') &&
    (/^AgentTown /.test(run.display_title) || run.display_title?.includes('agenttown-'))
  );
}
let lastRead = 0;
async function refresh() {
  if ($("refresh").disabled) return;
  lastRead=Date.now();
  $("refresh").disabled=true;
  try {
    const results=await Promise.allSettled(sources.map(recent));
    const errors=results.flatMap((r,i)=>r.status==="rejected"?[sources[i].repo]:[]);
    runs=results.flatMap(r=>r.status==="fulfilled"?r.value:[]).sort((a,b)=>b.id-a.id);
    render();
    if (errors.length===sources.length) {
      $("counts").textContent="";
      $("tasks").replaceChildren();
      $("freshness").textContent="GitHub Actions 暂不可用，请查看任务调度页。";
    } else {
      $("freshness").textContent="GitHub Actions · "+new Date().toLocaleTimeString("zh-CN")+
        (errors.length?" · 未能读取 "+errors.join("、"):"");
    }
  } finally {$("refresh").disabled=false;}
}
for(const a of agents) {const option=node("option",a);option.value=a;$("agent").append(option);}
const params=new URLSearchParams(location.search);for(const field of ["agent","state"]){if([...$(field).options].some(o=>o.value===params.get(field)))$(field).value=params.get(field);$(field).addEventListener("change",render);}
$("clear").onclick=()=>{$("agent").value="";$("state").value="";render();};$("refresh").onclick=refresh;
function check() {
  if (!document.hidden && $("tasks").getClientRects().length && Date.now()-lastRead>=180000) refresh();
}
document.addEventListener("visibilitychange",check);
document.addEventListener("toggle",check,true);
setInterval(check,15000);
check();

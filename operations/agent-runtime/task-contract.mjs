import {createHash} from 'node:crypto';
import {readFileSync,writeFileSync,lstatSync} from 'node:fs';
import {spawnSync} from 'node:child_process';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const repositories=new Set(["8iops/agent-gitops","8iops/codex-cloud-tenant-plugins","8iops/qwen-tenant-marketplace","8iops/re8ch-plugin","8iops/stalwart-agent-tools","anysiteonearth/anysiteonearth","anysiteonearth/anysiteonearth-website","anysiteonearth/product-assets","anysiteonearth/product-prd","baozou-ppt-studio/baozou-ppt-studio","baozou-ppt-studio/director-engines","baozou-ppt-studio/product-assets","baozou-ppt-studio/product-prd","bifurcate-systems/bifurcate","biziops/brand-assets","biziops/hyperswitch","biziops/superposition","compocv/compocv","compocv/product-assets","compocv/product-prd","garageband-mcp/garageband-mcp","garageband-mcp/garageband-mcp-site","garageband-mcp/product-assets","garageband-mcp/product-prd","helio-logistics/space-mining-stage","lizhang-ledger/ledger","lizhang-ledger/ledger-dashboard","lizhang-ledger/ledger-website","lizhang-ledger/product-assets","lizhang-ledger/product-prd","motor-muscle-sim/motor-muscle-sim","pillars-infra/advanced-fabrics-api","pillars-infra/advanced-fabrics-community","pillars-infra/advanced-fabrics-community-profile","pillars-infra/advanced-fabrics-conformance","pillars-infra/advanced-fabrics-core","pillars-infra/advanced-fabrics-docs","pillars-infra/advanced-fabrics-examples","pillars-infra/advanced-fabrics-spec","pillars-infra/advanced-fabrics-website","pillars-infra/among-clusters","pillars-infra/among-clusters-community-profile","pillars-infra/among-clusters-website","pillars-infra/connectool","pillars-infra/headlamp-advanced-fabric","pillars-infra/headlamp-birfucate","pillars-infra/headlamp-mihomos-cluster","pillars-infra/headlamp-public-edge","pillars-infra/mihomos-cluster","pillars-infra/network-gitops","pillars-infra/public-edge-community-profile","pillars-infra/public-edge-manager","pillars-infra/public-edge-website","re8ch/Emprico","re8ch/access-edge-members","re8ch/agent-town","re8ch/headlamp-flux-static-github-ops","re8ch/identity-gitops","re8ch/service-backend","re8ch/tool-distribution","rover-apps/Rover","rover-apps/product-assets","rover-apps/product-prd","siren-observer/observability-gitops","siren-observer/secretary","strata-silica/storage-gitops"]);
const agents=new Set(["centurion-aurora","centurion-eclipse","centurion-magnetar","centurion-nebula","centurion-pulsar","centurion-quasar","centurion-redshift","centurion-solaris","centurion-supernova","centurion-zenith","centurion-orogeny","centurion-subduction","centurion-volcanism","centurion-seismicity","centurion-faulting","centurion-uplift","centurion-folding","centurion-karstification","centurion-erosion","centurion-sedimentation","centurion-cyclone","centurion-monsoon","centurion-blizzard","centurion-lightning","centurion-thunderstorm","centurion-rainbow","centurion-halo","centurion-virga","centurion-chinook","centurion-waterspout","centurion-upwelling","centurion-downwelling","centurion-springtide","centurion-neaptide","centurion-tsunami","centurion-thermocline","centurion-maelstrom","centurion-seiche","centurion-langmuir","centurion-ekman","centurion-bloom","centurion-succession","centurion-migration","centurion-germination","centurion-pollination","centurion-metamorphosis","centurion-symbiosis","centurion-bioluminescence","centurion-phototropism","centurion-mycorrhiza"]);
export function validateTask(input){
 const repository=input.repository||'re8ch/service-backend', revision=input.revision||input.callerRevision;
 if(!repositories.has(repository)||!agents.has(input.agent))throw Error('unreviewed task owner');
 if(!/^[a-f0-9]{40}$/.test(revision||''))throw Error('immutable source revision required');
 if(repository!=='re8ch/service-backend'&&!input.revision)throw Error('foreign source revision required');
 const mode=input.mode||'auto';if(!['auto','assess','patch'].includes(mode))throw Error('unsupported task mode');
 const choice=input.model||'ruiqi/gpt-6.1-sol';if(!['ruiqi/gpt-6.1-sol','ruiqi/gpt-5.6-sol'].includes(choice))throw Error('unreviewed task model');
 const model=mode==='assess'?'ruiqi/gpt-5.6-sol':choice;
 const context=input.context||'';if(Buffer.byteLength(context)>32768||context.includes('\0'))throw Error('task context exceeds boundary');
 const url=new URL(input.sourceUrl);if(url.protocol!=='https:'||url.hostname!=='github.com'||url.username||url.password||url.search)throw Error('source must belong to exact repository');
 if(!new RegExp('^/'+repository.replaceAll('.','\\.')+'/(?:issues|pull|discussions)/[1-9][0-9]*$').test(url.pathname)|| (url.hash&&!/^#(?:issuecomment-|discussioncomment-|discussion_r)[0-9]+$/.test(url.hash)))throw Error('unsupported task source URL');
 return {repository,revision,agent:input.agent,mode,model,sourceUrl:url.href,contextSHA256:createHash('sha256').update(context).digest('hex')};
}
function git(root,args){const p=spawnSync('git',['-C',root,...args],{encoding:'utf8',maxBuffer:2*1024*1024});if(p.status!==0)throw Error('fixed source check failed');return p.stdout;}
function collectCandidate(root){
 const untracked=git(root,['ls-files','--others','--exclude-standard','-z']).split('\0').filter(Boolean);
 if(untracked.length>64)throw Error('too many new task files');
 for(const name of untracked){if(!lstatSync(resolve(root,name)).isFile()||/(^|\/)(\.env(?:\.|$)|[^/]*\.(?:pem|key)$)/i.test(name))throw Error('unreviewed task file');}
 if(untracked.length)git(root,['add','-N','--',...untracked]);
 const patch=git(root,['diff','--binary','HEAD','--']);
 if(Buffer.byteLength(patch)>512*1024||/-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----|\bsk-[a-zA-Z0-9_-]{24,}/.test(patch))throw Error('patch exceeds artifact privacy boundary');
 const checked=spawnSync('git',['-C',root,'diff','--check'],{encoding:'utf8',maxBuffer:2*1024*1024});
 const diagnostics=(checked.stdout||'').split('\n').map(line=>line.match(/^(.+?):([0-9]+): (trailing whitespace\.|new blank line at EOF\.|space before tab in indent\.)$/)).filter(Boolean).map(m=>({path:m[1],line:Number(m[2]),reason:m[3]}));
 return {patch,accepted:checked.status===0,diagnostics};
}
export function collectPatch(root){const value=collectCandidate(root);if(!value.accepted)throw Error('source whitespace check rejected');return value.patch;}

if(process.argv[1]&&import.meta.url===pathToFileURL(resolve(process.argv[1])).href){
 const action=process.argv[2];
 if(action==='prepare'){
  const context=process.env.AGENT_TASK_CONTEXT||'';
  const value=validateTask({repository:process.env.AGENT_SOURCE_REPOSITORY,revision:process.env.AGENT_SOURCE_REVISION,callerRevision:process.env.GITHUB_SHA,agent:process.env.FEDERATION_AGENT_REF,mode:process.env.AGENT_TASK_MODE,model:process.env.AGENT_TASK_MODEL,sourceUrl:process.env.FEDERATION_SOURCE_URL,context});
  writeFileSync('agent-task-context.md',context,{mode:0o600});writeFileSync('agent-task-source.json',JSON.stringify(value,null,2));
  if(process.env.GITHUB_OUTPUT)writeFileSync(process.env.GITHUB_OUTPUT,`repository=${value.repository}\nrevision=${value.revision}\nmode=${value.mode}\n`,{flag:'a'});
 }else if(action==='collect'){
  const source=JSON.parse(readFileSync('agent-task-source.json','utf8')),root=resolve('task-source');
  if(git(root,['rev-parse','HEAD']).trim()!==source.revision)throw Error('task source revision changed');
  const candidate=collectCandidate(root),patch=candidate.patch;if(source.mode==='assess'&&patch)throw Error('read-only task modified source');
  writeFileSync('agent-task.patch',patch);writeFileSync('agent-task-receipt.json',JSON.stringify({...source,patchSHA256:createHash('sha256').update(patch).digest('hex'),hasChanges:!!patch,fixedPythonChecks:process.env.AGENT_FIXED_CHECKS||'not-run',publication:'not-published',runtimeAcceptance:'not-performed',collectorAcceptance:candidate.accepted?'accepted':'rejected',collectorDiagnostics:candidate.diagnostics},null,2));
  if(!candidate.accepted){writeFileSync('agent-task-rejected.patch',patch);if(candidate.diagnostics.length)writeFileSync('agent-task-recovery.json',JSON.stringify({repository:source.repository,revision:source.revision,patchSHA256:createHash('sha256').update(patch).digest('hex'),diagnostics:candidate.diagnostics,accepted:false},null,2));throw Error('source whitespace check rejected; recovery artifact retained');}
 }else throw Error('unsupported fixed supervisor action');
}

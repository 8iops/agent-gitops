'use strict';
const box=document.getElementById('customer-status');
function exact(value,keys){return value&&typeof value==='object'&&!Array.isArray(value)&&Object.keys(value).length===keys.length&&keys.every(k=>Object.hasOwn(value,k));}
// Validate the fetched canonical allowlist, not a second hand-maintained report shape.
function valid(value,s){
 if(s.oneOf)return s.oneOf.filter(candidate=>valid(value,candidate)).length===1;
 if(Object.hasOwn(s,'const')&&value!==s.const)return false;
 if(s.enum&&!s.enum.includes(value))return false;
 if(s.type==='null')return value===null;
 if(s.type==='object'){if(!value||typeof value!=='object'||Array.isArray(value))return false;if((s.required||[]).some(k=>!Object.hasOwn(value,k)))return false;return Object.entries(value).every(([k,v])=>Object.hasOwn(s.properties||{},k)?valid(v,s.properties[k]):s.additionalProperties!==false);}
 if(s.type==='array')return Array.isArray(value)&&(!s.maxItems||value.length<=s.maxItems)&&value.every(v=>valid(v,s.items));
 if(s.type==='string')return typeof value==='string'&&(!s.minLength||value.length>=s.minLength)&&(!s.maxLength||value.length<=s.maxLength)&&(!s.pattern||new RegExp(s.pattern).test(value));
 if(s.type==='boolean')return typeof value==='boolean';
 if(s.type==='integer')return Number.isInteger(value)&&(s.minimum===undefined||value>=s.minimum)&&(s.maximum===undefined||value<=s.maximum);
 return !s.type;
}
function timestamp(hour){return typeof hour==='string'?Date.parse(hour.replace(':00Z',':00:00Z')):NaN;}
function age(hour,limit){const t=timestamp(hour);if(!Number.isFinite(t)||t>Date.now()+3600000)throw Error('Invalid observation hour');return Date.now()-t>(limit+1)*3600000;}
function render(data,schema){
 if(!exact(data,['schemaVersion','customers'])||data.schemaVersion!==1||!Array.isArray(data.customers)||data.customers.length>1000)throw Error('Invalid customer index');
 const fragment=document.createDocumentFragment();const seen=new Set();
 for(const c of data.customers){
  if(!exact(c,['id','name','relationship','requested','reporting','staleAfterHours','report','evidenceURL'])||!/^[a-z0-9][a-z0-9-]{0,62}$/.test(c.id)||seen.has(c.id)||typeof c.name!=='string'||!c.name||c.name.length>80||!['customer','design-partner'].includes(c.relationship)||!['off','not_reporting','reporting','stale','error'].includes(c.reporting)||!Number.isInteger(c.staleAfterHours)||c.staleAfterHours<1||c.staleAfterHours>168)throw Error('Invalid customer declaration');
  if(!exact(c.requested,['components','executionAllowed'])||c.requested.executionAllowed!==false||!Array.isArray(c.requested.components)||c.requested.components.length>6)throw Error('Invalid requested selection');
  const componentIDs=new Set();
  for(const m of c.requested.components){if(!exact(m,['component','label','family','mode','status','installable'])||!['litellm','agent-town','sandbox','connectool','toolhive','stalwart'].includes(m.component)||componentIDs.has(m.component)||typeof m.label!=='string'||!m.label||m.label.length>80||!['agent-environment','replaceable-service'].includes(m.family)||!['managed','external'].includes(m.mode)||!['not-installable','external-reference-only'].includes(m.status)||m.installable!==false)throw Error('Invalid component declaration');componentIDs.add(m.component);}
  seen.add(c.id);if(c.report!==null&&(!valid(c.report,schema)||c.report.customer!==c.id))throw Error('Invalid customer report');
  if(c.report?.receipt){const r=c.report,t=r.receipt;if((t.runtimeArtifact===null&&t.action!=='revoke')||(t.installationProfile!=='core'&&!(t.installationProfile==='legacy'&&t.action==='revoke'&&t.runtimeArtifact===null)))throw Error('Artifact evidence missing');if(t.outcome!==(t.action==='revoke'?'revoked':'applied')||r.phase==='New'||(['Applied','Revoked'].includes(r.phase)&&t.outcome!==(r.phase==='Revoked'?'revoked':'applied')))throw Error('Receipt outcome mismatch');}
  if(c.evidenceURL!==null&&!(typeof c.evidenceURL==='string'&&/^https:\/\/github\.com\/8iops\/agent-gitops\/actions\/runs\/[0-9]+$/.test(c.evidenceURL)))throw Error('Untrusted evidence link');
  let state=c.reporting;const r=c.report;
  if(['reporting','stale'].includes(state)&&!r)throw Error('Report missing');
  if(r){age(r.observedHour,c.staleAfterHours);if(r.receipt)age(r.receipt.observedHour,c.staleAfterHours);}
  if(state==='reporting'&&age(r.observedHour,c.staleAfterHours))state='stale';
  const card=document.createElement('article');card.className='customer';card.dataset.state=state;
  const head=document.createElement('header'),name=document.createElement('h3'),badge=document.createElement('span');name.textContent=c.name;badge.className='badge';badge.textContent=state.replaceAll('_',' ');head.append(name,badge);card.append(head);
  const dl=document.createElement('dl');const row=(label,text)=>{const dt=document.createElement('dt'),dd=document.createElement('dd');dt.textContent=label;dd.textContent=text;dl.append(dt,dd);};
  row('Relationship',c.relationship.replaceAll('-',' '));
  const selection=document.createElement('div');selection.className='selection';
  const title=document.createElement('h4');title.textContent='Requested components';selection.append(title);
  const table=document.createElement('table'),thead=document.createElement('thead'),tr=document.createElement('tr');
  for(const text of ['Component','Requested mode','Installed by 8i','Ready','Business','Usage']){const th=document.createElement('th');th.scope='col';th.textContent=text;tr.append(th);}thead.append(tr);table.append(thead);
  const tbody=document.createElement('tbody');
  if(!c.requested.components.length){const row=document.createElement('tr'),cell=document.createElement('td');cell.colSpan=6;cell.textContent='No components requested.';row.append(cell);tbody.append(row);}
  for(const m of c.requested.components){const row=document.createElement('tr');for(const text of [m.label,m.mode,'not reported','unknown','not verified','not reporting']){const td=document.createElement('td');td.textContent=text;row.append(td);}tbody.append(row);}table.append(tbody);selection.append(table);
  const note=document.createElement('p');note.className='note';note.textContent='Requests only. Module installation recipes are not yet qualified. No unselected dependency or existing hosting is taken over automatically.';selection.append(note);
  card.append(selection);

  if(r&&state!=='off'&&state!=='error'){
   row('8i core phase',r.phase);
   const receipt=r.receipt;
   if(receipt){
    row('8i core receipt',receipt.outcome+(age(receipt.observedHour,c.staleAfterHours)?' · stale':''));
    row(receipt.outcome==='revoked'?'Prior applied artifact':'Applied artifact',receipt.runtimeArtifact?receipt.runtimeArtifact.sourceRevision.slice(0,12)+' · '+receipt.installationProfile:'not verified — no prior artifact receipt');
    row('Installer',receipt.installer.version+' · '+receipt.installer.sourceRevision.slice(0,12)+(receipt.installer.dirty?' · development build':''));
    row('Receipt hour',receipt.observedHour);
   }else row('8i core receipt','not reporting — no native receipt');
   row('Workload observation',r.workloadReadiness.replaceAll('_',' ')+(state==='stale'?' · stale observation':''));row('Observer hour',r.observedHour);
  }else row('8i core receipt',state==='off'?'reporting off':'not reporting');
  row('Business verification','not verified');row('Live API usage','not reporting');card.append(dl);
  if(c.evidenceURL&&r&&state!=='off'&&state!=='error'){const link=document.createElement('a');link.href=c.evidenceURL;link.textContent='Observation evidence ↗';card.append(link);}
  fragment.append(card);
 }
 box.replaceChildren(fragment);box.dataset.state='loaded';
 if(!data.customers.length)box.textContent='No opted-in customer declarations.';
}
Promise.all(['/customer-status/index.json','/customer-status/report.schema.json'].map(path=>fetch(path,{cache:'no-store'}).then(r=>{if(!r.ok)throw Error('Customer reports unavailable');return r.json();}))).then(([data,schema])=>{if(schema.$schema!=='https://json-schema.org/draft/2020-12/schema'||schema.properties?.schemaVersion?.const!==1)throw Error('Unsupported report schema');render(data,schema);}).catch(()=>{box.dataset.state='error';box.textContent='Customer observations unavailable. No installed state, readiness or live usage is inferred.';});

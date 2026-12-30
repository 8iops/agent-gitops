import https from 'node:https';
import {readFileSync} from 'node:fs';
import {Stagehand} from '@browserbasehq/stagehand';
import {profile,gate} from './merchant/profile.mjs';
import {observe,browserHealth} from './health.mjs';
import {bridge} from './bridge.mjs';

import {routes,platformWindows} from './tabs.mjs';
const resolveRoute=routes(profile,process.env);
const endpoint='http://127.0.0.1:9222/json/version';
class InvalidEndpoint extends Error {}
async function browser(){
  const res=await fetch(endpoint,{redirect:'error',signal:AbortSignal.timeout(2500)});
  const url=(await res.json()).webSocketDebuggerUrl;
  if(!/^ws:\/\/127\.0\.0\.1:9222\/devtools\/browser\/[a-f0-9-]+$/.test(url))throw new InvalidEndpoint('Invalid local endpoint');
  return url;
}
let cdpUrl;
for(let i=0;i<60&&!cdpUrl;i++){
  try{cdpUrl=await browser()}catch{await new Promise(resolve=>setTimeout(resolve,1000))}
}
if(!cdpUrl)process.exit(1);
const agent=new Stagehand({env:'LOCAL',disableAPI:true,verbose:0,disablePino:true,
  localBrowserLaunchOptions:{cdpUrl,connectTimeoutMs:10000}});
await agent.init();
const health=browserHealth(cdpUrl);
const sharedTask=process.env.MERCHANT_SHARED_PROFILE
  ? platformWindows(agent.context,JSON.parse(readFileSync(new URL('./merchant/destinations.json',import.meta.url))))
  : null;
async function probe(){
  let endpoint;
  try{endpoint=await browser()}
  catch(error){endpoint=error instanceof InvalidEndpoint?'invalid':null}
  const wasOnline=health.available();
  const state=health.update(endpoint);
  if(state==='restart'){
    console.error(endpoint===null?'browser discovery unavailable':'browser identity changed');
    process.exit(1);
  }
  if(wasOnline!==health.available())console.warn('browser discovery',state);
  setTimeout(probe,10000).unref();
}
setTimeout(probe,10000).unref();
const gated=gate();
async function task(action,q,route){
  if(sharedTask)return sharedTask(route,action,q.page,observe);
  const {platform,workspace,address,classify}=route;
  const page=agent.context.activePage();
  if(action==='observe'){
    return {platform,workspace,...await observe(page,classify)};
  }
  const url=address(action==='home'?'home':q.page);
  const result=await page.sendCDP('Page.navigate',{url});
  if(result.errorText)throw Error('navigation failed');
  return {platform,workspace,page:classify(url),ready:'loading'};
}
function credentials(){const read=name=>readFileSync('/run/tls/'+name);return {key:read('tls.key'),cert:read('tls.crt'),ca:read('ca.crt')}}
const server=https.createServer({...credentials(),requestCert:true,rejectUnauthorized:true,requestTimeout:15000},async(req,res)=>{
  const reply=(code,body={})=>{res.writeHead(code,{'Content-Type':'application/json','Cache-Control':'no-store'});res.end(JSON.stringify(body))};
  if(!req.socket.authorized||req.socket.getPeerCertificate().subject.CN!=='merchant-portal')return reply(403);
  const m=/^\/(agent\/(?:observe|home|open|focus)|operator\/(?:take|resume|open|focus))$/.exec(req.url);
  if(req.method!=='POST'||!m)return reply(404);
  try{
    let raw='';req.setEncoding('utf8');
    for await(const part of req){raw+=part;if(raw.length>8192)return reply(413)}
    const q=JSON.parse(raw||'{}'),[,action]=m[1].split('/');
    if(!q||typeof q!=='object'||Array.isArray(q))return reply(400);
    const route=resolveRoute(action,q);
    if(!health.available() && action!=='take')return reply(503);
    if(action==='resume')disconnect();
    const result=await gated(['take','resume'].includes(action)?action:m[1],()=>task(action,q,route));
    return result===409?reply(409):reply(200,result);
  }catch{return reply(400)}
});
const disconnect=bridge(server,gated);
server.listen(8787);
setInterval(()=>server.setSecureContext(credentials()),3600000).unref();

import https from 'node:https';
import {readFileSync} from 'node:fs';
import {Stagehand} from '@browserbasehq/stagehand';
import {profile,gate} from './merchant/profile.mjs';
import {bridge} from './bridge.mjs';

const {platform,workspace,address,classify}=profile(process.env.PLATFORM,process.env.ACCOUNT);
const endpoint='http://127.0.0.1:9222/json/version';
async function browser(){
  const res=await fetch(endpoint,{redirect:'error',signal:AbortSignal.timeout(2500)});
  const url=(await res.json()).webSocketDebuggerUrl;
  if(!/^ws:\/\/127\.0\.0\.1:9222\/devtools\/browser\/[a-f0-9-]+$/.test(url))throw Error('Invalid local endpoint');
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
setInterval(async()=>{if(await browser().catch(()=>null)!==cdpUrl)process.exit(1)},10000).unref();
const gated=gate();
async function task(action,q){
  const page=agent.context.activePage();
  if(action==='observe'){
    const {href,ready}=await page.evaluate(()=>({href:location.href,ready:document.readyState}));
    return {platform,workspace,page:classify(href),ready};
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
  const m=/^\/(agent\/(?:observe|home|open)|operator\/(?:take|resume|open))$/.exec(req.url);
  if(req.method!=='POST'||!m)return reply(404);
  try{
    let raw='';req.setEncoding('utf8');
    for await(const part of req){raw+=part;if(raw.length>8192)return reply(413)}
    const q=JSON.parse(raw||'{}'),[role,action]=m[1].split('/');
    if(!q||typeof q!=='object'||Array.isArray(q))return reply(400);
    if(role==='agent'&&Object.keys(q).some(k=>action!=='open'||k!=='page'))return reply(400);
    if(action==='open')address(q.page);
    if(action==='resume')disconnect();
    const result=await gated(['take','resume'].includes(action)?action:m[1],()=>task(action,q));
    return result===409?reply(409):reply(200,result);
  }catch{return reply(400)}
});
const disconnect=bridge(server,gated);
server.listen(8787);
setInterval(()=>server.setSecureContext(credentials()),3600000).unref();

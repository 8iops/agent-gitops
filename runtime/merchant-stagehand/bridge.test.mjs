import test from 'node:test';
import assert from 'node:assert/strict';
import {once} from 'node:events';
import {WebSocket} from 'ws';
import {createServer} from 'node:http';
import {PassThrough} from 'node:stream';
import {bridge} from './bridge.mjs';

test('reject unauthorized, automated and duplicate connections; disconnect on release',{timeout:5000},async t=>{
 const server=createServer();
 let trusted=false,manual=false;
 server.on('connection',socket=>{
   socket.authorized=trusted;
   socket.getPeerCertificate=()=>({subject:{CN:'merchant-portal'}});
 });
 const stop=bridge(server,(_,fn)=>manual?fn():409,()=>new PassThrough());
 t.after(()=>{stop();server.close()});
 server.listen(0,'127.0.0.1');
 await once(server,'listening');
 const open=()=>new WebSocket('ws://127.0.0.1:'+server.address().port+'/operator/desktop','binary');
 const rejected=async()=>assert.rejects(once(open(),'open'));
 await rejected();trusted=true;
 await rejected();manual=true;
 const ws=open();
 await once(ws,'open');
 await rejected();
 ws.send(Buffer.from('RFB 003.008\n'));
 const [data,binary]=await once(ws,'message');
 assert.equal(binary,true);
 assert.equal(data.toString(),'RFB 003.008\n');
 stop();
 await once(ws,'close');
});

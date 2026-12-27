import {connect} from 'node:net';
import {WebSocketServer,createWebSocketStream} from 'ws';

export function bridge(server,gate,dial=()=>connect(5900,'127.0.0.1')){
  const wss=new WebSocketServer({noServer:true,perMessageDeflate:false,maxPayload:4*1024*1024});
  let current;
  server.on('upgrade',async(req,socket,head)=>{
    socket.on('error',()=>socket.destroy());
    if(req.method!=='GET'||req.url!=='/operator/desktop'||req.headers.origin||
        !socket.authorized||socket.getPeerCertificate().subject.CN!=='merchant-portal'){
      socket.destroy();return;
    }
    try{
      const result=await gate('operator/desktop',()=>{
        if(current)return 409;
        wss.handleUpgrade(req,socket,head,ws=>{
          const desktop=dial();
          const stream=createWebSocketStream(ws);
          const stop=()=>{
            if(current===stop)current=undefined;
            desktop.destroy();
            ws.terminate();
          };
          current=stop;
          for(const channel of [desktop,stream,ws]){
            channel.once('close',stop);
            channel.on('error',stop);
          }
          desktop.pipe(stream).pipe(desktop);
        });
      });
      if(result===409)socket.destroy();
    }catch{socket.destroy()}
  });
  return ()=>current?.();
}

import {AppBridge} from "@modelcontextprotocol/ext-apps/app-bridge";
import {PostMessageTransport} from "@modelcontextprotocol/ext-apps";
const frame=document.getElementById("view"), verdict=document.getElementById("verdict");
let calls=0, step=0, started=0, refreshed=false;
const bridge=new AppBridge(null,{name:"TMCP synthetic console host",version:"1.0.0"},{serverTools:{}});
bridge.oncalltool=async p=>{
 if(p.name==="ssh_profiles")return {content:[{type:"text",text:"Synthetic profiles"}],structuredContent:{profiles:[{name:"fixture"}]}};
 if(p.name==="terminal_run"){
  calls++;
  if(p.arguments.session!=="term_fixture"||p.arguments.cmd!=="printf fixture"||p.arguments.confirmed)throw Error("unexpected command");
  return await new Promise(resolve=>setTimeout(()=>resolve({content:[{type:"text",text:"Late fixture result"}]}),20000));
 }
 if(p.name==="terminal_read"){refreshed=true;return {content:[{type:"text",text:"Verified original operation"}]};}
 throw Error("Unexpected synthetic call");
};
bridge.oninitialized=async()=>{
 await bridge.sendToolResult({content:[{type:"text",text:"Synthetic terminal"}],structuredContent:{session:"term_fixture",screen:"fixture $"}});
};
async function run(){
 await bridge.connect(new PostMessageTransport(frame.contentWindow,frame.contentWindow));
 frame.src="terminal-v8.html";
 const tick=setInterval(()=>{
  try{
   const d=frame.contentDocument;
   const el=id=>d?.getElementById(id);
   if(step===0&&el("session")?.textContent==="Connected"&&el("host").options.length===2){
    el("command").value="printf fixture";el("command").dispatchEvent(new Event("input"));
    if(el("run").disabled)return;
    el("command-form").requestSubmit();started=Date.now();step=1;
   }else if(step===1&&!el("ack")?.hidden&&el("status").textContent.includes("No response")){
    if(Date.now()-started<14500||calls!==1||!el("run").disabled||el("refresh").disabled)throw Error("timeout or recovery state wrong");
    el("refresh").click();step=2;
   }else if(step===2&&refreshed&&el("output-preview").textContent==="Verified original operation"&&!el("ack").disabled){
    el("ack").click();step=3;
   }else if(step===3&&el("ack").hidden&&el("command").value===""){
    verdict.textContent="PASS console SDK, 15-second deadline, status recovery and no command replay";clearInterval(tick);
   }
  }catch(e){verdict.textContent="FAIL "+e.message;clearInterval(tick);}
 },100);
 setTimeout(()=>{if(!verdict.textContent.startsWith("PASS"))verdict.textContent="FAIL console step="+step+" calls="+calls},26000);
}
void run();

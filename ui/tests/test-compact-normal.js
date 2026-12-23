import {AppBridge} from "@modelcontextprotocol/ext-apps/app-bridge";
import {PostMessageTransport} from "@modelcontextprotocol/ext-apps";
const frame=document.getElementById("view"), verdict=document.getElementById("verdict");
const id="0123456789abcdef0123456789abcdef";
let polls=0, initialized=false, formSeen=false;
const bridge=new AppBridge(null,{name:"TMCP test host",version:"1.0.0"},{serverTools:{}});
bridge.oncalltool=async params=>{
  if(params.name!=="ssh_sudo_poll"||params.arguments.request_id!==id)throw Error("Unexpected request");
  polls++;
  const status=polls===1?"pending_auth":polls===2?"running":"done";
  return {content:[{type:"text",text:status}],structuredContent:{request_id:id,status,auth_consumed:status!=="pending_auth",expires_in_seconds:600,output:status==="done"?"0":"",returncode:status==="done"?0:null}};
};
bridge.oninitialized=async()=>{
 initialized=true;
 await bridge.sendToolInput({arguments:{profile:"test-host",command:"id -u",confirmed:true}});
 await bridge.sendToolResult({content:[{type:"text",text:"Synthetic test"}],structuredContent:{request_id:id,profile:"test-host",status:"pending_auth",auth_required:true,expires_in_seconds:600,expires_at_ms:Date.now()+600000},_meta:{"termux/sudoAuth":{url:"https://tmcp.example.invalid/sudo-auth",token:"synthetic-test-only-not-a-real-credential",command:"id -u",request_id:id}}});
};
async function run(){
 await bridge.connect(new PostMessageTransport(frame.contentWindow,frame.contentWindow));
 frame.src="sudo-v9.html";
 const tick=setInterval(()=>{
  try{
   const doc=frame.contentDocument;
   if(doc && !doc.getElementById("formwrap")?.hidden && !doc.getElementById("submit")?.disabled) formSeen=doc.getElementById("command-display").textContent==="id -u" && !doc.getElementById("command-box").hidden;
   if(initialized&&formSeen&&doc?.getElementById("status")?.textContent==="Completed"&&doc.getElementById("output").textContent==="0"&&doc.getElementById("formwrap").hidden&&!doc.getElementById("continue").hidden&&doc.getElementById("check").hidden&&polls===3){
    verdict.textContent="PASS standard SDK handshake, form rendering, automatic polling, terminal result";
    clearInterval(tick);
   }
  }catch{}
 },200);
 setTimeout(()=>{if(!verdict.textContent.startsWith("PASS"))verdict.textContent="FAIL initialized="+initialized+" polls="+polls},22000);
}
void run();

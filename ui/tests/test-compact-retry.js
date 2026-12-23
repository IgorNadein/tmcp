import {AppBridge} from "@modelcontextprotocol/ext-apps/app-bridge";
import {PostMessageTransport} from "@modelcontextprotocol/ext-apps";
const frame=document.getElementById("view"), verdict=document.getElementById("verdict");
const id="0123456789abcdef0123456789abcdef";
let polls=0, initialized=false, formSeen=false;
const bridge=new AppBridge(null,{name:"TMCP test host",version:"1.0.0"},{serverTools:{}});
const newId="abcdef0123456789abcdef0123456789";
let retries=0;
bridge.oncalltool=async p=>{
 if(p.name==="ssh_sudo_poll"){
  if(p.arguments.request_id===id)return {content:[{type:"text",text:"Incorrect password"}],structuredContent:{request_id:id,status:"auth_failed",auth_consumed:true,retry_available:true,output:"sudo: 1 incorrect password attempt"}};
  if(p.arguments.request_id===newId)return {content:[{type:"text",text:"Pending"}],structuredContent:{request_id:newId,status:"pending_auth",auth_consumed:false,retry_available:true,expires_in_seconds:600}};
 }
 if(p.name==="ssh_sudo_retry"&&p.arguments.request_id===id&&p.arguments.confirmed===true){
  retries++;
  return {content:[{type:"text",text:"New form"}],structuredContent:{request_id:newId,status:"pending_auth",auth_required:true,expires_in_seconds:600,expires_at_ms:Date.now()+600000},_meta:{"termux/sudoAuth":{url:"https://tmcp.example.invalid/sudo-auth",token:"fixture-replacement-not-a-real-credential",command:"id -u",request_id:newId}}};
 }
 throw Error("Unexpected synthetic tool");
};
bridge.oninitialized=async()=>{
 initialized=true;
 await bridge.sendToolInput({arguments:{profile:"test-host",command:"id -u",confirmed:true}});
 await bridge.sendToolResult({content:[{type:"text",text:"Synthetic test"}],structuredContent:{request_id:id,profile:"test-host",status:"pending_auth",auth_required:true,expires_in_seconds:600,expires_at_ms:Date.now()+600000},_meta:{"termux/sudoAuth":{url:"https://tmcp.example.invalid/sudo-auth",token:"synthetic-test-only-not-a-real-credential",command:"id -u",request_id:id}}});
};
async function run(){
 await bridge.connect(new PostMessageTransport(frame.contentWindow,frame.contentWindow));
 frame.src="sudo-v9.html";
 let clicked=false;
 const tick=setInterval(()=>{
  try{
   const d=frame.contentDocument,e=id=>d?.getElementById(id);
   if(!clicked&&e("status")?.textContent==="Incorrect password. Try again."&&!e("renew").hidden&&!e("renew").disabled){
    if(!e("formwrap").hidden||e("renew").textContent!=="Try again")throw Error("wrong failure state");
    e("renew").click();clicked=true;
   }
   if(clicked&&retries===1&&!e("formwrap")?.hidden&&!e("submit")?.disabled&&e("renew").hidden){
    if(e("pw").value||e("command-display").textContent!=="id -u")throw Error("unsafe retry form");
    verdict.textContent="PASS incorrect password, fresh inline form, no repeated execution";clearInterval(tick);
   }
  }catch(e){verdict.textContent="FAIL "+e.message;clearInterval(tick)}
 },100);
 setTimeout(()=>{if(!verdict.textContent.startsWith("PASS"))verdict.textContent="FAIL retry timeout"},16000);
}
void run();

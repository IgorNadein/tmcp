import {AppBridge} from "@modelcontextprotocol/ext-apps/app-bridge";
import {PostMessageTransport} from "@modelcontextprotocol/ext-apps";
const frame=document.getElementById("view"), verdict=document.getElementById("verdict");
const id="0123456789abcdef0123456789abcdef";
let polls=0, initialized=false, formSeen=false;
const bridge=new AppBridge(null,{name:"TMCP test host",version:"1.0.0"},{serverTools:{}});
let cancels=0;
bridge.oncalltool=async params=>{
 if(params.arguments.request_id!==id)throw Error("Unexpected request");
 if(params.name==="ssh_sudo_poll")return {content:[{type:"text",text:"pending"}],structuredContent:{request_id:id,status:"pending_auth",auth_consumed:false,expires_in_seconds:600}};
 if(params.name==="ssh_sudo_cancel"&&params.arguments.confirmed===true&&params.arguments.pending_only===true){
  cancels++;return {content:[{type:"text",text:"cancelled"}],structuredContent:{request_id:id,status:"cancelled"}};
 }
 throw Error("Unexpected tool");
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
   if(!clicked&&!e("formwrap")?.hidden&&!e("cancel")?.disabled&&e("command-display")?.textContent==="id -u"){
    e("reveal").click();if(e("pw").type!=="text")throw Error("reveal");
    e("reveal").click();if(e("pw").type!=="password")throw Error("hide");
    e("cancel").click();clicked=true;
   }
   if(clicked&&e("status")?.textContent==="Cancelled"&&e("formwrap").hidden&&cancels===1){
    verdict.textContent="PASS sudo command preview, visibility toggle, pending-only cancel";clearInterval(tick);
   }
  }catch(e){verdict.textContent="FAIL "+e.message;clearInterval(tick)}
 },100);
 setTimeout(()=>{if(!verdict.textContent.startsWith("PASS"))verdict.textContent="FAIL cancel timeout"},12000);
}
void run();

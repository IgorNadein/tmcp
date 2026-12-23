import {AppBridge} from "@modelcontextprotocol/ext-apps/app-bridge";
import {PostMessageTransport} from "@modelcontextprotocol/ext-apps";
const frame=document.getElementById("view"), verdict=document.getElementById("verdict");
const id="0123456789abcdef0123456789abcdef";
let polls=0, initialized=false, formSeen=false;
const bridge=new AppBridge(null,{name:"TMCP test host",version:"1.0.0"},{serverTools:{}});
const command=Array.from({length:60},(_,i)=>"echo command "+i+" "+"x".repeat(90)).join("\n");
const output=Array.from({length:80},(_,i)=>"output "+i+" "+"y".repeat(90)).join("\n");
let phase="pending_auth";
bridge.oncalltool=async p=>{
 if(p.name!=="ssh_sudo_poll"||p.arguments.request_id!==id)throw Error("unexpected call");
 return {content:[{type:"text",text:phase}],structuredContent:{request_id:id,status:phase,phase:phase==="running"?"running":phase,auth_consumed:phase!=="pending_auth",expires_in_seconds:600,output:phase==="running"?output:phase==="done"?output+"\nfinished":"",returncode:phase==="done"?0:null}};
};
bridge.oninitialized=async()=>{
 initialized=true;
 await bridge.sendToolInput({arguments:{profile:"test-host",command:command,confirmed:true}});
 await bridge.sendToolResult({content:[{type:"text",text:"Synthetic test"}],structuredContent:{request_id:id,profile:"test-host",status:"pending_auth",auth_required:true,expires_in_seconds:600,expires_at_ms:Date.now()+600000},_meta:{"termux/sudoAuth":{url:"https://tmcp.example.invalid/sudo-auth",token:"synthetic-test-only-not-a-real-credential",command:command,request_id:id}}});
};
async function run(){
 await bridge.connect(new PostMessageTransport(frame.contentWindow,frame.contentWindow));
 frame.src="sudo-v9.html";
 let step=0;
 const tick=setInterval(()=>{
  try{
   const d=frame.contentDocument,e=id=>d?.getElementById(id);
   if(step===0&&!e("formwrap")?.hidden&&!e("submit")?.disabled){
    if(e("command-full").textContent!==command||e("command-details").hidden||e("command-details").open)throw Error("command disclosure missing");
    const h=e("command-display").getBoundingClientRect().height,lh=parseFloat(getComputedStyle(e("command-display")).lineHeight);
    if(h>lh*5+2)throw Error("command exceeds five visible lines");
    e("command-details").querySelector("summary").click();
    if(!e("command-details").open||e("command-full").getBoundingClientRect().height<=h)throw Error("full command cannot expand");
    e("command-details").querySelector("summary").click();
    phase="running";e("check").click();step=1;
   }else if(step===1&&e("status")?.textContent==="Running…"&&!e("check").disabled){
    const st=getComputedStyle(e("status")),dot=getComputedStyle(e("status"),"::before");
    if(st.fontSize!=="13px"||st.fontWeight!=="550"||dot.width!=="7px"||e("status").dataset.tone!=="neutral")throw Error("running style mismatch");
    if(!e("command-box").hidden||!e("output-box").hidden||!e("formwrap").hidden||e("minimize").textContent!=="Expand")throw Error("automatic compact mode failed");
    e("minimize").click();
    if(e("command-box").hidden||e("output-box").hidden||e("sudo-output-full").textContent!==output||e("sudo-output-details").hidden)throw Error("expand output failed");
    const h=e("output").getBoundingClientRect().height,lh=parseFloat(getComputedStyle(e("output")).lineHeight);
    if(h>8*lh+2)throw Error("output exceeds eight visible lines");
    e("sudo-output-details").querySelector("summary").click();
    if(!e("sudo-output-details").open)throw Error("full output cannot expand");
    e("minimize").click();if(!e("output-box").hidden)throw Error("collapse failed");
    phase="done";e("check").click();step=2;
   }else if(step===2&&e("status")?.textContent==="Completed"){
    if(e("status").dataset.tone!=="success")throw Error("completed tone mismatch");
    if(!e("output-box").hidden||e("continue").hidden||e("minimize").textContent!=="Expand")throw Error("compact final state failed");
    e("minimize").click();
    if(e("sudo-output-full").textContent!==output+"\nfinished"||e("output-box").hidden)throw Error("final output not preserved");
    verdict.textContent="PASS long command (5 visible lines), long output (8 visible lines), auto collapse, manual expand, live polling and final result";clearInterval(tick);
   }
  }catch(err){verdict.textContent="FAIL "+err.message+" step="+step;clearInterval(tick);}
 },100);
 setTimeout(()=>{if(!verdict.textContent.startsWith("PASS"))verdict.textContent="FAIL compact timeout step="+step},20000);
}
void run();

import {AppBridge} from "@modelcontextprotocol/ext-apps/app-bridge";
import {PostMessageTransport} from "@modelcontextprotocol/ext-apps";
const frame=document.getElementById("view"), verdict=document.getElementById("verdict");
const first="0123456789abcdef0123456789abcdef", second="abcdef0123456789abcdef0123456789", third="fedcba9876543210fedcba9876543210";
let starts=0,retries=0,cancels=0,fetches=0,step=0,remote=0;
const bridge=new AppBridge(null,{name:"TMCP inline sudo fixture",version:"1.0.0"},{serverTools:{}});
const pending=(id)=>({content:[{type:"text",text:"Fixture only"}],structuredContent:{profile:"fixture",request_id:id,status:"pending_auth",auth_required:true,expires_in_seconds:600,expires_at_ms:Date.now()+600000},_meta:{"termux/sudoAuth":{url:"https://tmcp.example.invalid/sudo-auth",token:"fixture-"+id,command:"id -u",request_id:id}}});
const state=(id,status,output="")=>({content:[{type:"text",text:status}],structuredContent:{profile:"fixture",request_id:id,status,output,auth_consumed:["done","auth_failed"].includes(status),retry_available:status==="auth_failed"||status==="pending_auth",expires_in_seconds:600,returncode:status==="done"?0:null}});
bridge.oncalltool=async p=>{
 const a=p.arguments||{};
 if(JSON.stringify(a).includes("fixture-dummy-password"))throw Error("Password leaked to MCP arguments");
 if(p.name==="ssh_profiles")return {content:[{type:"text",text:"Fixture"}],structuredContent:{profiles:[{name:"fixture"}]}};
 if(p.name==="ssh_run"){
  if(a.profile!=="fixture"||a.command!=="printf normal"||a.confirmed)throw Error("wrong normal SSH call");
  remote++;
  return {content:[{type:"text",text:"normal"}],structuredContent:{output:"normal",returncode:0}};
 }
 if(p.name==="ssh_sudo_start"){
  if(a.profile!=="fixture"||a.command!=="id -u"||a.confirmed!==true)throw Error("wrong sudo routing");
  starts++;
  if(starts===1)return pending(first);
  if(starts===2)return pending(third);
  if(starts===3)return {content:[{type:"text",text:"0"}],structuredContent:{profile:"fixture",status:"done",auth_required:false,output:"0",returncode:0}};
  throw Error("duplicate sudo execution");
 }
 if(p.name==="ssh_sudo_poll"){
  if(a.request_id===first)return state(first,fetches>=1?"auth_failed":"pending_auth",fetches>=1?"sudo: incorrect password":"");
  if(a.request_id===second)return state(second,fetches>=2?"done":"pending_auth",fetches>=2?"0":"");
  if(a.request_id===third)return state(third,"pending_auth");
 }
 if(p.name==="ssh_sudo_retry"&&a.request_id===first&&a.confirmed===true){retries++;return pending(second);}
 if(p.name==="ssh_sudo_cancel"&&a.request_id===third&&a.confirmed===true&&a.pending_only===true){cancels++;return state(third,"cancelled");}
 throw Error("Unexpected synthetic tool "+p.name);
};
bridge.oninitialized=async()=>bridge.sendToolResult({content:[{type:"text",text:"Synthetic terminal"}],structuredContent:{session:"term_fixture",screen:"fixture $"}});
async function run(){
 await bridge.connect(new PostMessageTransport(frame.contentWindow,frame.contentWindow));
 frame.src="terminal-v8.html";
 const tick=setInterval(()=>{
  try{
   const d=frame.contentDocument,e=id=>d?.getElementById(id);
   const p=id=>e("sudo-host")?.firstElementChild?.shadowRoot?.querySelector("#"+id);
   const enter=cmd=>{e("command").value=cmd;e("command").dispatchEvent(new Event("input"));e("command-form").requestSubmit();};
   if(step===0&&e("session")?.textContent==="Connected"&&e("host").options.length===2){
    enter("sudo id -u");
    if(starts||!e("status").textContent.includes("SSH targets"))throw Error("local sudo not rejected");
    e("host").value="fixture";e("host").dispatchEvent(new Event("change"));
    enter("sudo id -u; id");
    if(starts||!e("status").textContent.includes("direct sudo command"))throw Error("compound sudo accepted");
    enter("sudo -u nobody id");
    if(starts||!e("status").textContent.includes("direct sudo command"))throw Error("sudo options silently rewritten");
    enter("printf normal");step=1;
   }else if(step===1&&remote===1&&e("output-preview").textContent==="normal"&&!e("command").disabled){
    enter("sudo id -u");
    if(starts||e("confirmrow").hidden)throw Error("no explicit confirmation");
    e("reject").click();
    if(starts||!e("confirmrow").hidden)throw Error("confirmation cancel failed");
    enter("sudo id -u");
    e("confirm").click();step=2;
   }else if(step===2&&starts===1&&p("pw")&&!p("submit").disabled){
    if(!e("command-form").hidden||!e("host").disabled||p("command-display").textContent!=="id -u")throw Error("inline form invalid");
    // Intercept the request locally. No real network call or real credential.
    frame.contentWindow.fetch=async(url,init)=>{
     const id=fetches===0?first:second;
     if(url!=="https://tmcp.example.invalid/sudo-auth"||init.method!=="POST"||init.body!=="fixture-"+id+"\nfixture-dummy-password"||init.credentials!=="omit"||init.redirect!=="error")throw Error("secret transport changed");
     fetches++;return {ok:true,json:async()=>({ok:true})};
    };
    p("pw").value="fixture-dummy-password";p("submit").click();step=3;
   }else if(step===3&&p("status")?.textContent==="Incorrect password. Try again."&&!p("renew").disabled){
    if(fetches!==1||starts!==1||p("pw").value)throw Error("unexpected first attempt state");
    p("renew").click();step=4;
   }else if(step===4&&retries===1&&p("pw")&&!p("submit").disabled&&!p("formwrap").hidden){
    if(p("pw").value)throw Error("old password retained");
    p("pw").value="fixture-dummy-password";p("submit").click();step=5;
   }else if(step===5&&e("sudo-host").hidden&&e("output-preview").textContent==="0"&&!e("command").disabled){
    if(fetches!==2||retries!==1||starts!==1||e("command-form").hidden)throw Error("retry or return to terminal failed");
    enter("sudo id -u");e("confirm").click();step=6;
   }else if(step===6&&starts===2&&p("cancel")&&!p("cancel").disabled){
    p("cancel").click();step=7;
   }else if(step===7&&cancels===1&&e("sudo-host").hidden&&!e("command").disabled){
    if(fetches!==2||e("status").textContent!=="Cancelled")throw Error("cancel did not return");
    enter("sudo id -u");e("confirm").click();step=8;
   }else if(step===8&&starts===3&&e("sudo-host").hidden&&e("output-preview").textContent==="0"&&!e("command").disabled){
    if(fetches!==2||!e("status").textContent.startsWith("Completed"))throw Error("passwordless result failed");
    verdict.textContent="PASS local guard, direct sudo parsing, SSH, explicit confirmation, inline auth, wrong password retry, cancel, passwordless result, no secret in MCP args";clearInterval(tick);
   }
  }catch(err){verdict.textContent="FAIL "+err.message+" step="+step;clearInterval(tick);}
 },100);
 setTimeout(()=>{if(!verdict.textContent.startsWith("PASS"))verdict.textContent="FAIL inline step="+step+" starts="+starts+" fetches="+fetches},30000);
}
void run();

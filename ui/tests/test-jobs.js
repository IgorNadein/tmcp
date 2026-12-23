import {AppBridge} from "@modelcontextprotocol/ext-apps/app-bridge";
import {PostMessageTransport} from "@modelcontextprotocol/ext-apps";
const frame=document.getElementById("view"), verdict=document.getElementById("verdict");
const id="0123456789abcdef0123456789abcdef";
let phase="running",calls=0;
const bridge=new AppBridge(null,{name:"TMCP status test",version:"1.0.0"},{serverTools:{}});
const sc=()=>({job_id:id,target:"fixture",status:phase,command:"printf fixture",elapsed_seconds:2,returncode:phase==="done"?0:null,output:"fixture output",output_truncated:false,detail:""});
bridge.oninitialized=async()=>bridge.sendToolResult({content:[{type:"text",text:"Fixture"}],structuredContent:sc()});
bridge.oncalltool=async p=>{
 if(p.name!=="job_poll"||p.arguments.job_id!==id)throw Error("unexpected operation");
 calls++;return {content:[{type:"text",text:phase}],structuredContent:sc()};
};
async function run(){
 await bridge.connect(new PostMessageTransport(frame.contentWindow,frame.contentWindow));
 frame.src="jobs-v2.html";
 let step=0;
 const t=setInterval(()=>{
  try{
   const d=frame.contentDocument,e=id=>d?.getElementById(id);
   if(step===0&&e("status-text")?.textContent==="Running…"&&!e("check").disabled){
    const s=getComputedStyle(e("status")),dot=getComputedStyle(e("status"),"::before");
    if(s.fontSize!=="13px"||s.fontWeight!=="550"||dot.width!=="7px"||e("status").dataset.tone!=="neutral")throw Error("running style");
    e("collapse").click();
    if(!e("command-box").hidden||!e("output-box").hidden)throw Error("collapse");
    phase="done";step=1;
   }else if(step===1&&e("status-text")?.textContent==="Completed"){
    if(!calls||e("status").dataset.tone!=="success"||e("continue").hidden||!e("command-box").hidden)throw Error("completion style");
    e("collapse").click();if(e("output-box").hidden)throw Error("expand");
    verdict.textContent="PASS Jobs common status style, polling, collapsed completion";clearInterval(t);
   }
  }catch(err){verdict.textContent="FAIL "+err.message+" step="+step;clearInterval(t);}
 },100);
 setTimeout(()=>{if(!verdict.textContent.startsWith("PASS"))verdict.textContent="FAIL timeout step="+step},15000);
}
void run();

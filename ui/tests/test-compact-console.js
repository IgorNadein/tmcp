import {AppBridge} from "@modelcontextprotocol/ext-apps/app-bridge";
import {PostMessageTransport} from "@modelcontextprotocol/ext-apps";
const frame=document.getElementById("view"), verdict=document.getElementById("verdict");
const output=Array.from({length:60},(_,i)=>"Line "+i+" "+"x".repeat(120)).join("\n");
const bridge=new AppBridge(null,{name:"Synthetic compact console host",version:"1.0.0"},{serverTools:{}});
bridge.oncalltool=async p=>{if(p.name==="ssh_profiles")return {content:[{type:"text",text:"Fixture"}],structuredContent:{profiles:[]}};throw Error("Unexpected call")};
bridge.oninitialized=async()=>{await bridge.sendToolResult({content:[{type:"text",text:"Fixture"}],structuredContent:{session:"term_fixture",screen:output}})};
async function run(){
 await bridge.connect(new PostMessageTransport(frame.contentWindow,frame.contentWindow));
 frame.src="terminal-v8.html";
 const tick=setInterval(()=>{
  try{
   const d=frame.contentDocument,details=d?.getElementById("output-details"),full=d?.getElementById("screen"),preview=d?.getElementById("output-preview");
   if(full?.textContent!==output)return;
   if(details.hidden||details.open||preview.textContent.length>722||!preview.textContent.endsWith(output.slice(-720)))throw Error("invalid compact preview");
   if(d.getElementById("command").tagName!=="INPUT"||d.getElementById("command").type!=="text"||d.querySelector("textarea"))throw Error("command is not a single line");
   if(d.documentElement.scrollWidth>frame.clientWidth+1)throw Error("mobile overflow");
   const before=preview.getBoundingClientRect().height;
   details.querySelector("summary").click();
   if(!details.open||frame.contentWindow.getComputedStyle(preview).display!=="none"||full.textContent!==output||full.getBoundingClientRect().height<=before||full.scrollWidth>full.clientWidth+1||frame.contentWindow.getComputedStyle(full).overflowY!=="visible")throw Error("full output disclosure failed");
   details.querySelector("summary").click();
   if(details.open||preview.getBoundingClientRect().height!==before)throw Error("collapse failed");
   verdict.textContent="PASS compact preview, full output retained, native expand/collapse, no inner scroll";clearInterval(tick);
  }catch(e){verdict.textContent="FAIL "+e.message;clearInterval(tick)}
 },100);
 setTimeout(()=>{if(!verdict.textContent.startsWith("PASS"))verdict.textContent="FAIL timeout"},12000);
}
void run();
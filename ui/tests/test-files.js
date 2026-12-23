import {AppBridge} from "@modelcontextprotocol/ext-apps/app-bridge";
import {PostMessageTransport} from "@modelcontextprotocol/ext-apps";
const frame=document.getElementById("view"), verdict=document.getElementById("verdict");
const bridge=new AppBridge(null,{name:"TMCP files fixture",version:"1.0.0"},{serverTools:{}});
let step=0, mutations=0, listCalls=0, previews=0, renamed=false;
const text="<script>document.body.dataset.injected='yes'</script>\n"+"fixture\n".repeat(40);
function result(sc){return {content:[{type:"text",text:"Fixture"}],structuredContent:sc};}
function entry(name,path,kind){return {name,path,kind,size:120,modified:0,expected:"fixture-stamp"};}
function listing(path="",query="",offset=0){
 let entries=path==="Docs"?[entry(renamed?"renamed.txt":"hello.txt",renamed?"Docs/renamed.txt":"Docs/hello.txt","file")]:[entry("Docs","Docs","folder"),...Array.from({length:15},(_,i)=>entry("item-"+i,"item-"+i,"file")),entry("link","link","link")];
 entries=entries.filter(x=>x.name.toLowerCase().includes(query.toLowerCase()));
 return {path,parent:path?"":null,entries:entries.slice(offset,offset+10),total:entries.length,offset,page_size:10};
}
bridge.oncalltool=async p=>{
 const a=p.arguments||{};
 if(p.name==="fm_list"){listCalls++;return result(listing(a.path,a.query,a.offset));}
 if(p.name==="fm_preview"){
  if(a.path!=="Docs/hello.txt"||a.expected!=="fixture-stamp")throw Error("unexpected preview");
  previews++;return result({path:a.path,text,binary:false,size:120,truncated:false});
 }
 if(p.name==="fm_mutate"){
  if(a.confirmed!==true||a.action!=="rename"||a.path!=="Docs/hello.txt"||a.destination!=="Docs/renamed.txt"||a.expected!=="fixture-stamp")throw Error("wrong confirmation args");
  mutations++;renamed=true;return result({action:"rename",path:"Docs/renamed.txt"});
 }
 throw Error("Unexpected "+p.name);
};
bridge.oninitialized=async()=>bridge.sendToolResult(result(listing()));
async function run(){
 await bridge.connect(new PostMessageTransport(frame.contentWindow,frame.contentWindow));
 frame.src="files-v2.html";
 const tick=setInterval(()=>{
  try{
   const d=frame.contentDocument,e=id=>d?.getElementById(id);
   if(step===0&&e("entries")?.querySelectorAll(".entry").length===10&&!e("home").disabled){
    if(e("page-info").textContent!=="1–10 / 17")throw Error("pagination");
    if(d.documentElement.scrollWidth>frame.clientWidth+1)throw Error("mobile overflow");
    e("next").click();step=1;
   }else if(step===1&&e("page-info")?.textContent==="11–17 / 17"&&!e("prev").disabled){
    if(!e("entries").querySelector('[data-inert="true"]')?.disabled)throw Error("symlink not inert");
    e("search").value="Docs";e("search-form").requestSubmit();step=2;
   }else if(step===2&&e("entries")?.querySelectorAll(".entry").length===1&&!e("home").disabled){
    e("entries").querySelector(".entry button").click();step=3;
   }else if(step===3&&e("path")?.textContent==="~/Docs"&&!e("home").disabled){
    e("entries").querySelector(".entry button").click();
    if(e("detail").hidden||!e("entries").hidden)throw Error("compact selection");
    e("view").click();step=4;
   }else if(step===4&&previews===1&&!e("preview-box")?.hidden&&!e("rename").disabled){
    if(e("preview-full").textContent!==text||d.body.dataset.injected||e("preview-details").hidden)throw Error("preview integrity");
    e("rename").click();
    if(e("operation").hidden||mutations)throw Error("missing confirmation");
    e("cancel").click();
    if(mutations||!e("operation").hidden)throw Error("cancel");
    e("rename").click();e("destination").value="renamed.txt";e("operation").requestSubmit();step=5;
   }else if(step===5&&mutations===1&&e("entries")?.textContent.includes("renamed.txt")&&!e("home").disabled){
    if(!e("detail").hidden||!e("operation").hidden||e("entries").hidden||listCalls!==4)throw Error("refresh after rename");
    verdict.textContent="PASS mobile list, paging, search, folder navigation, compact selection, safe text preview, cancel, confirmed rename and refresh";clearInterval(tick);
   }
  }catch(err){verdict.textContent="FAIL "+err.message+" step="+step;clearInterval(tick);}
 },100);
 setTimeout(()=>{if(!verdict.textContent.startsWith("PASS"))verdict.textContent="FAIL step="+step+" lists="+listCalls+" mutations="+mutations},18000);
}
void run();

"""Separate terminal UI using existing authenticated, risk-checked MCP tools."""
from pathlib import Path

TERMINAL_UI_LEGACY_URI = "ui://termux/terminal/v1.html"
TERMINAL_UI_V2_URI = "ui://termux/terminal/v2.html"
TERMINAL_UI_V3_URI = "ui://termux/terminal/v3.html"
TERMINAL_UI_V4_URI = "ui://termux/terminal/v4.html"
TERMINAL_UI_V5_URI = "ui://termux/terminal/v5.html"
TERMINAL_UI_V6_URI = "ui://termux/terminal/v6.html"
TERMINAL_UI_V7_URI = "ui://termux/terminal/v7.html"
TERMINAL_UI_URI = "ui://termux/terminal/v8.html"

HTML = r"""<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<style>
:root{color-scheme:light dark;font:14px system-ui,sans-serif}
*{box-sizing:border-box}body{margin:0;padding:12px}
.card{border:1px solid color-mix(in srgb,currentColor 18%,transparent);border-radius:14px;padding:14px;max-width:760px}
h3{margin:0 0 12px;font-size:16px}label{display:block;font-size:12px;margin:12px 0 5px}
select,textarea,button{font:inherit;border:1px solid color-mix(in srgb,currentColor 24%,transparent);border-radius:8px;padding:10px;background:Canvas;color:CanvasText}
select,textarea{width:100%}textarea{font-family:monospace;resize:vertical;min-height:74px}
button{cursor:pointer}button:disabled{opacity:.5;cursor:default}
.primary{background:#237a43;color:white;border:0}.row{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}
pre{min-height:100px;max-height:300px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere;background:#101418;color:#e5e7eb;padding:12px;border-radius:8px;font-size:12px}
.note{font-size:12px;opacity:.72;margin-top:8px;line-height:1.4}
#status{white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px;margin-top:10px}
[hidden]{display:none!important}.warning{color:#d97706}
</style></head>
<body><div class="card">
<h3>Termux · Command console</h3>
<label for="host">Target</label>
<select id="host"><option value="">Termux · local PTY</option></select>
<div id="session" class="note">Waiting for terminal session…</div>
<pre id="screen" aria-live="polite"></pre>
<label for="command">Command (not passwords or tokens)</label>
<textarea id="command" spellcheck="false" autocomplete="off" placeholder="pwd"></textarea>
<div class="row">
<button id="run" class="primary">Run</button>
<button id="refresh">Refresh output</button>
<button id="interrupt">Ctrl+C</button>
<button id="close">Close local PTY</button>
</div>
<div class="row" id="confirmrow" hidden><button id="confirm" class="primary">Confirm this exact command</button><button id="reject">Cancel</button></div>
<div id="status" role="status"></div>
<div class="note">Local commands use the existing shared PTY. SSH profiles use one command per request, not a persistent remote shell. Existing safety checks still apply. Use the separate secure sudo form for privileged SSH operations. Do not enter credentials here.</div>
</div><script>
(function(){
"use strict";
const $=id=>document.getElementById(id);
const api=()=>window.openai||{};
let session=null, busy=false, pending=null, profilesLoaded=false, closed=false;
function status(s){$("status").textContent=s;}
function render(){
  const local=!$("host").value;
  $("run").disabled=busy||!$("command").value.trim()||(local&&(!session||closed));
  $("refresh").disabled=busy||!local||!session||closed;
  $("interrupt").disabled=busy||!local||!session||closed;
  $("close").disabled=busy||!session||closed;
  $("confirmrow").hidden=!pending;
  $("confirm").disabled=busy||!pending;
  $("host").disabled=busy;
  $("command").disabled=busy;
}
function textOf(result){
  return (result&&result.content||[]).filter(x=>x.type==="text").map(x=>x.text).join("\n");
}
function sync(){
 const out=api().toolOutput||{};
 if(!session&&typeof out.session==="string"&&out.session){
   session=out.session;
   $("session").textContent="Local PTY: "+session;
   $("screen").textContent=out.screen||"";
 }
 render();
 if(!profilesLoaded&&typeof api().callTool==="function"){
   profilesLoaded=true;void profiles();
 }
}
async function profiles(){
 try{
  const result=await api().callTool("ssh_profiles",{});
  for(const p of (result.structuredContent||{}).profiles||[]){
    if(typeof p.name!=="string"||!p.name)continue;
    const o=document.createElement("option");o.value=p.name;o.textContent=p.name;$("host").appendChild(o);
  }
 }catch(_){status("SSH profiles unavailable. Local PTY is still available.");}
}
async function call(name,args){
 if(typeof api().callTool!=="function")throw new Error("Tool bridge is not available in this client.");
 return await api().callTool(name,args);
}
function clearPending(){pending=null;render();}
async function execute(target,confirmed){
 if(busy)return;
 busy=true;pending=null;render();status("Running…");
 try{
  const result=target.host
   ? await call("ssh_run",{profile:target.host,command:target.cmd,confirmed})
   : await call("terminal_run",{session:target.session,cmd:target.cmd,confirmed});
  const sc=result.structuredContent||{};
  if(sc.requires_confirmation===true&&!confirmed){
    pending=target;
    status(textOf(result)||"Confirmation required.");
  }else{
    $("screen").textContent=typeof sc.output==="string"?sc.output:textOf(result);
    status(result.isError?"Command failed or was blocked.":("returncode" in sc?"Exit code: "+sc.returncode:"Command sent to PTY."));
  }
 }catch(e){status(String(e.message||e));}
 finally{busy=false;render();}
}
$("run").addEventListener("click",()=>{
 const cmd=$("command").value.trim(),host=$("host").value;
 if(!cmd||busy||(!host&&(!session||closed)))return;
 void execute({cmd,host,session},false);
});
$("confirm").addEventListener("click",()=>{
 if(!pending||busy||pending.cmd!==$("command").value.trim()||pending.host!==$("host").value||pending.session!==session){clearPending();return;}
 void execute(pending,true);
});
$("reject").addEventListener("click",()=>{clearPending();status("Cancelled before execution.");});
$("command").addEventListener("input",clearPending);
$("host").addEventListener("change",()=>{clearPending();$("screen").textContent="";status($("host").value?"SSH · one command per request":"Local PTY");});
async function localAction(name,args){
 if(busy||!session||closed)return;
 busy=true;pending=null;render();
 try{
   const r=await call(name,{session,...args});
   if(name==="terminal_read")$("screen").textContent=textOf(r);
   if(name==="terminal_close"&&!r.isError){closed=true;$("session").textContent="Local PTY closed.";}
   status(textOf(r));
 }catch(e){status(String(e.message||e));}
 finally{busy=false;render();}
}
$("refresh").addEventListener("click",()=>localAction("terminal_read",{max_bytes:12000}));
$("interrupt").addEventListener("click",()=>localAction("terminal_send",{data:"\u0003"}));
$("close").addEventListener("click",()=>localAction("terminal_close",{}));
window.addEventListener("openai:set_globals",sync);
sync();
let attempts=0;const timer=setInterval(()=>{sync();if(session||++attempts>50)clearInterval(timer);},200);
})();
</script></body></html>"""

def terminal_resource_info():
    return {
        "uri": TERMINAL_UI_URI,
        "name": "Termux command console",
        "description": "User-operated console for existing local PTY and SSH tools.",
        "mimeType": "text/html;profile=mcp-app",
    }

def terminal_resource(uri=TERMINAL_UI_URI):
    if uri not in {TERMINAL_UI_URI, TERMINAL_UI_V7_URI, TERMINAL_UI_V6_URI, TERMINAL_UI_V5_URI, TERMINAL_UI_V4_URI, TERMINAL_UI_V3_URI, TERMINAL_UI_V2_URI, TERMINAL_UI_LEGACY_URI}:
        raise KeyError(uri)
    return {"contents": [{
        "uri": uri,
        "mimeType": "text/html;profile=mcp-app",
        "text": Path(__file__).with_name({TERMINAL_UI_URI: "terminal-v8.html", TERMINAL_UI_V7_URI: "terminal-v7.html", TERMINAL_UI_V6_URI: "terminal-v6.html", TERMINAL_UI_V5_URI: "terminal-v5.html", TERMINAL_UI_V4_URI: "terminal-v4.html", TERMINAL_UI_V3_URI: "terminal-v3.html", TERMINAL_UI_V2_URI: "terminal-v2.html"}[uri]).read_text(encoding="utf-8") if uri in {TERMINAL_UI_URI, TERMINAL_UI_V7_URI, TERMINAL_UI_V6_URI, TERMINAL_UI_V5_URI, TERMINAL_UI_V4_URI, TERMINAL_UI_V3_URI, TERMINAL_UI_V2_URI} else HTML,
        "_meta": {
            "ui": {"prefersBorder": uri == TERMINAL_UI_LEGACY_URI,
                   "csp": {"connectDomains": ["https://tmcp.example.invalid"] if uri in {TERMINAL_UI_URI,TERMINAL_UI_V7_URI,TERMINAL_UI_V6_URI} else [], "resourceDomains": []}},
            "openai/widgetDescription": "Command console using existing risk-checked terminal and SSH tools. Never enter passwords here.",
            "openai/widgetPrefersBorder": uri == TERMINAL_UI_LEGACY_URI,
            "openai/widgetCSP": {"connect_domains": ["https://tmcp.example.invalid"] if uri in {TERMINAL_UI_URI,TERMINAL_UI_V7_URI,TERMINAL_UI_V6_URI} else [], "resource_domains": []},
        },
    }]}

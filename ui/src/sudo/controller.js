function mountSudo(root, api, options = {}) {
  const $ = id => root.querySelector("#" + id);
  const embedded = !!options.embedded;
  let latest = null, minimized = false, autoMinimized = false, commandText = "", outputText = "";
  let auth = null, requestId = null, busy = false, consumed = false;
  let deadline = 0, closed = false, state = "unknown", polled = false;
  let mayRenew = false, checking = false, disposed = false, notified = false, lastPoll = 0;
  const terminal = new Set(["done","failed","auth_failed","auth_uncertain","expired","cancelled"]);
  let fallbackId = null, pollFailures = 0;


  function findAuth(obj, depth = 0) {
    if (!obj || typeof obj !== "object" || depth > 8) return null;
    if (obj["termux/sudoAuth"]) return obj["termux/sudoAuth"];
    for (const v of Object.values(obj)) {
      if (v && typeof v === "object") {
        const found = findAuth(v, depth + 1);
        if (found) return found;
      }
    }
    return null;
  }

  function setCommand(value){
    const text=typeof value==="string"?value:"";
    if(text===commandText)return;
    commandText=text;
    const lines=text.split("\n"), head=lines.slice(0,5).join("\n").slice(0,360);
    $("command-full").textContent=text;
    $("command-display").textContent=head+(head!==text?"…":"");
    $("command-details").hidden=head===text && text.length<=100;
    $("command-details").open=false;
    $("command-summary").textContent="Full command ("+lines.length+" lines)";
  }
  function setOutput(value){
    const text=typeof value==="string"?value:"";
    if(text===outputText)return;
    outputText=text;
    const lines=text.split("\n"), tail=lines.slice(-8).join("\n").slice(-560);
    $("sudo-output-full").textContent=text;
    $("output").textContent=(tail!==text?"…\n":"")+tail;
    $("sudo-output-details").hidden=tail===text && text.length<=100;
    if($("sudo-output-details").hidden)$("sudo-output-details").open=false;
    $("sudo-output-summary").textContent="Full output ("+lines.length+" lines)";
  }
  function setMinimized(value){
    minimized=value;
    if(minimized){$("command-details").open=false;$("sudo-output-details").open=false;}
    options.onMinimized?.(minimized);
    render();
  }

  function render() {
    const seconds = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
    const valid = !!auth && !!api().ready && !closed && !consumed && seconds > 0;
    $("command-box").hidden = !commandText || minimized;
    $("output-box").hidden = !outputText || minimized;
    $("minimize").hidden = (!closed && !consumed) || (!commandText && !outputText);
    $("minimize").textContent=minimized?"Expand":"Collapse";
    $("minimize").setAttribute("aria-expanded",String(!minimized));
    $("formwrap").hidden = !valid && !(busy && !!auth && !closed);
    $("continue").hidden = !requestId || !terminal.has(state) || notified;
    if(embedded)$("continue").textContent="Back to terminal";
    $("submit").disabled = busy || checking || !valid;
    $("pw").disabled = busy || !valid;
    $("countdown").textContent = valid
      ? Math.floor(seconds/60) + ":" + String(seconds%60).padStart(2,"0")
      : "";
    $("cancel").disabled = busy || checking || !valid;
    $("reveal").disabled = busy || !valid;
    if (!valid) {$("pw").type="password";$("reveal").setAttribute("aria-label","Show password");$("reveal").setAttribute("aria-pressed","false");}
    $("renew").hidden = !mayRenew && !fallbackId;
    $("renew").disabled = busy || checking || !api().ready;
    $("renew").textContent = fallbackId ? "Open new form" : state === "auth_failed" ? "Try again" : "New request";
    $("check").hidden = !requestId || terminal.has(state);
    $("check").disabled = busy || checking || !requestId || !api().ready;
  }

  function setStatus(message, tone = "neutral") {
    $("status").textContent = message;
    $("status").dataset.tone = tone;
  }

  function outputState() {
    const out = api().toolOutput || {};
    const candidate = findAuth(api().toolResponseMetadata || {});
    if (disposed) return;
    if (out.profile) $("subtitle").textContent=out.profile;
    const rid = out.request_id || (candidate && candidate.request_id);
    if (requestId && rid && rid !== requestId) return;
    if (rid && !requestId) {
      requestId = rid;
      deadline = Number(out.expires_at_ms) || Date.now() + 1000 * Number(out.expires_in_seconds || 0);
    }
    if (out.auth_required === false) {
      state=out.status;
      latest=out;
      closed = true;
      $("formwrap").hidden = true;
      setStatus(out.status === "failed" ? "Failed" : "Completed", out.status === "failed" ? "error" : "success");
      setOutput(out.output || "");
      if(embedded && terminal.has(state)){options.onFinish?.(out);return;}
    }
    if (candidate && candidate.url === "https://tmcp.example.invalid/sudo-auth" && candidate.request_id === requestId && !consumed && !closed) {
      // Do not restore a consumed token from an old host metadata event.
      auth = {url: candidate.url, token: candidate.token, request_id: requestId};
      $("subtitle").textContent = out.profile || "SSH";
      if(typeof candidate.command==="string" && candidate.command){
        setCommand(candidate.command);
      }
    }
    if (rid && !candidate && !auth && !consumed && out.auth_required === true && !polled) {
      closed=true;fallbackId=rid;setStatus("Open secure form.","warning");
    }
    render();
    if (requestId && !polled && api().ready && typeof api().callTool === "function") {
      polled = true;
      void pollResult();
    }
  }

  async function pollResult() {
    if (disposed || !requestId || checking || busy || terminal.has(state) || typeof api().callTool !== "function") return;
    checking = true; lastPoll = Date.now();
    render();
    try {
      const res = await api().callTool("ssh_sudo_poll", {request_id: requestId});
      if (disposed || busy) return;
      const sc = res && res.structuredContent;
      if (!sc || sc.request_id !== requestId) {
        setStatus("Status unavailable. Check the original request.", "warning");
        return;
      }
      state = sc.status;
      latest = sc;
      pollFailures = 0;
      if (sc.auth_consumed) consumed = true;
      if (state === "pending_auth" && !closed && !consumed) {
        deadline = Date.now() + 1000 * Number(sc.expires_in_seconds || 0);
      } else {
        closed = true;
        auth = null;
        $("pw").value = "";
      }
      mayRenew = sc.retry_available === true && (closed || terminal.has(state));
      if(sc.replacement_id){fallbackId=sc.replacement_id;mayRenew=false;}
      setOutput(embedded && state==="running" ? "" : sc.output || "");
      if(embedded && state==="running")options.onProgress?.(sc);
      if(state==="running" && !autoMinimized){autoMinimized=true;setMinimized(true);}
      if(["auth_failed","auth_uncertain","failed","expired","cancelled"].includes(state))setMinimized(false);
      const labels={pending_auth:closed?"Request not submitted. Open a new form.":"",running:sc.phase==="authorizing"?"Authorizing…":"Running…",done:"Completed",failed:"Failed",auth_failed:sc.retry_available===true?"Incorrect password. Try again.":sc.replacement_id?"Incorrect password. Open new form.":"Incorrect password. Retry unavailable.",auth_uncertain:"Authorization timed out. Verify the original operation; do not repeat.",expired:"Expired",cancelled:"Cancelled"};
      setStatus(labels[state] ?? state, state === "done" ? "success" :
        ["failed","auth_failed"].includes(state) ? "error" :
        ["auth_uncertain","expired","pending_auth"].includes(state) ? "warning" :
        state === "cancelled" ? "muted" : "neutral");
      if (consumed || terminal.has(state)) $("formwrap").hidden = true;
      if (embedded && (state==="done" || state==="cancelled" || state==="failed")) {
        options.onFinish?.(sc);
      }
    } catch (_) {
      pollFailures++;
      setStatus("No response. Check status; do not repeat.", "warning");
    } finally {
      checking = false;
      lastPoll = Date.now();
      render();
    }
  }

  async function submit() {
    if (busy || checking || closed || consumed || !auth || Date.now() >= deadline) return;
    const input = $("pw");
    const password = input.value;
    if (!password) return;
    input.value = "";
    const target = auth;
    busy = true;
    render();
    setStatus("Authorizing…");
    try {
      const resp = await fetch(target.url, {
        method: "POST",
        headers: {"Content-Type": "text/plain;charset=UTF-8"},
        body: target.token + "\n" + password,
        cache: "no-store",
        credentials: "omit",
        referrerPolicy: "no-referrer",
        redirect: "error",
        signal: AbortSignal.timeout(api().waitMs)
      });
      const data = await resp.json().catch(() => ({}));
      if(disposed)return;
      if (!resp.ok || !data.ok) {
        closed = true;
        auth = null;
        setStatus("Authorization unavailable. Checking…", "warning");
        return;
      }
      consumed = true;
      closed = true;
      auth = null;
      $("formwrap").hidden = true;
      autoMinimized=true;setMinimized(true);
      setStatus("Authorizing…");

    } catch (_) {
      // A transport failure can mean the server consumed the token already.
      // Never submit the same secret again automatically.
      closed = true;
      auth = null;
      setStatus("Delivery uncertain. Check status.", "warning");
    } finally {
      busy = false;
      render();
      if (!disposed) void pollResult();
    }
  }

  $("reveal").addEventListener("click",()=>{
    if($("reveal").disabled)return;
    const show=$("pw").type==="password";
    $("pw").type=show?"text":"password";
    $("reveal").setAttribute("aria-label",show?"Hide password":"Show password");
    $("reveal").setAttribute("aria-pressed",String(show));
  });
  $("cancel").addEventListener("click",async()=>{
    if(busy||checking||closed||consumed||!auth||!requestId||disposed)return;
    busy=true;closed=true;auth=null;$("pw").value="";
    render();setStatus("Cancelling…");
    try{
      const result=await api().callTool("ssh_sudo_cancel",{request_id:requestId,confirmed:true,pending_only:true});
      if(disposed)return;
      const sc=result?.structuredContent;
      if(sc?.request_id===requestId&&sc.status==="cancelled"&&!result.isError){
        state="cancelled";latest=sc;setStatus("Cancelled","muted");mayRenew=true;
        if(embedded)options.onFinish?.(sc);
      }else setStatus("Check status before continuing.","warning");
    }catch{setStatus("Cancellation uncertain. Check status.","warning")}
    finally{busy=false;render();if(!disposed&&!terminal.has(state))void pollResult();}
  });
  $("submit").addEventListener("click", submit);
  $("pw").addEventListener("keydown", e => { if (e.key === "Enter") submit(); });
  $("check").addEventListener("click", pollResult);
  $("minimize").addEventListener("click",()=>setMinimized(!minimized));
  $("continue").addEventListener("click", async () => {
    if (!requestId || !terminal.has(state) || notified) return;
    if(embedded){options.onFinish?.(latest||{status:state});return;}
    if(typeof api().sendFollowUpMessage !== "function")return;
    notified = true; render();
    try {
      await api().sendFollowUpMessage({prompt:"Check the final result of SSH sudo request " + requestId + " with ssh_sudo_poll. Do not replay the command."});
    } catch (_) {
      notified = false; render();
    }
  });
  $("renew").addEventListener("click", async () => {
    if (busy || checking || disposed || (!mayRenew && !fallbackId) || !requestId || !api().ready) return;
    busy=true;render();
    try {
      if(fallbackId){
        await api().sendFollowUpMessage({
          prompt:"Open a fresh secure sudo form using ssh_sudo_retry with request_id "+fallbackId+
            " and confirmed:true. Only prepare the form; do not run the original command."
        });
        setStatus("New form requested.");
        if(embedded)options.onFinish?.({status:"delegated",output:"Secure form requested in chat."});
        return;
      }
      const result=await api().callTool("ssh_sudo_retry",{request_id:requestId,confirmed:true});
      if(disposed)return;
      const sc=result?.structuredContent;
      const candidate=findAuth(result?._meta||{});
      if(sc?.replacement_id){
        fallbackId=sc.replacement_id;
        setStatus("Open the replacement form.");
        return;
      }
      if(!sc||sc.status!=="pending_auth"||!sc.request_id||sc.request_id===requestId){
        setStatus("Cannot renew. Check the original request.","warning");
        return;
      }
      requestId=sc.request_id;
      latest=sc;
      state="pending_auth";consumed=false;closed=true;auth=null;notified=false;
      deadline=Number(sc.expires_at_ms)||Date.now()+1000*Number(sc.expires_in_seconds||0);
      $("pw").value="";$("pw").type="password";setOutput("");
      autoMinimized=false;setMinimized(false);
      mayRenew=false;fallbackId=null;
      if(candidate?.url==="https://tmcp.example.invalid/sudo-auth"&&candidate.request_id===requestId&&typeof candidate.token==="string"){
        auth={url:candidate.url,token:candidate.token,request_id:requestId};
        closed=false;setStatus("");
      }else{
        fallbackId=requestId;
        setStatus("Open the new form in chat.");
      }
      lastPoll=Date.now();
    }catch(_){
      setStatus("No response. Try requesting the form again.","warning");
    }finally{
      busy=false;render();
    }
  });
  const tick = setInterval(() => {
    if (disposed) return;
    if (!closed && auth && Date.now() >= deadline) {
      closed = true; auth = null;
      setStatus("Expired. Check status.", "warning");
      void pollResult();
    }
    render();
  }, 1000);
  const autoPoll = setInterval(() => {
    if (!disposed && !busy && requestId && !terminal.has(state) && api().ready && Date.now()-lastPoll >= (pollFailures ? Math.min(30000,6000*2**Math.min(pollFailures-1,3)) : state === "pending_auth" ? 6000 : 1500)) void pollResult();
  }, 1000);
  const unavailable=()=>setStatus("Connection unavailable. Check in chat.", "warning");
  function destroy(){
    if(disposed)return;
    disposed=true;clearInterval(tick);clearInterval(autoPoll);
    auth=null;latest=null;$("pw").value="";
    window.removeEventListener("tmcp:result",outputState);
    window.removeEventListener("tmcp:unavailable",unavailable);
    window.removeEventListener("tmcp:teardown",destroy);
  }
  if(!embedded){
    window.addEventListener("tmcp:result",outputState);
    window.addEventListener("tmcp:unavailable",unavailable);
  }
  window.addEventListener("tmcp:teardown",destroy);
  outputState();
  return {destroy};
}

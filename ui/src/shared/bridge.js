import { App, applyDocumentTheme, applyHostStyleVariables } from "@modelcontextprotocol/ext-apps";

import { bounded, WAIT_MS } from "./operations.js";
const app = new App({name: document.querySelector('meta[name="tmcp-app"]')?.content || "Termux", version:"1.0.0"});
const bridge = { toolOutput: null, toolResponseMetadata: null, ready: false, bounded, waitMs: WAIT_MS };
let mode = "connecting";
let disposed = false;
window.tmcpBridge = bridge;
const notify = () => window.dispatchEvent(new Event("tmcp:result"));
function theme(ctx) {
  if (ctx?.theme) applyDocumentTheme(ctx.theme);
  if (ctx?.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
  if (ctx?.locale) document.documentElement.lang = ctx.locale;
}
app.ontoolresult = result => {
  if (disposed || mode === "legacy") return;
  bridge.toolOutput = result.structuredContent || {};
  bridge.toolResponseMetadata = result._meta || {};
  notify();
};
app.onhostcontextchanged = ctx => theme(ctx);
app.onteardown = async () => {
  disposed = true;
  bridge.ready = false;
  bridge.toolResponseMetadata = null;
  window.dispatchEvent(new Event("tmcp:teardown"));
  return {};
};
function legacyFallback() {
  const legacy = window.openai;
  if (!legacy || typeof legacy.callTool !== "function") {
    window.dispatchEvent(new Event("tmcp:unavailable"));
    return;
  }
  mode = "legacy";
  bridge.callTool = (name, args) => bounded(()=>legacy.callTool(name, args));
  bridge.sendFollowUpMessage = ({prompt}) => bounded(()=>legacy.sendFollowUpMessage({prompt}));
  const sync = () => {
    if (disposed) return;
    bridge.toolOutput = legacy.toolOutput || {};
    bridge.toolResponseMetadata = legacy.toolResponseMetadata || {};
    theme({theme: legacy.theme, locale: legacy.locale});
    notify();
  };
  bridge.ready = true;
  window.addEventListener("openai:set_globals", sync);
  sync();
  if (typeof legacy.notifyIntrinsicHeight === "function" && typeof ResizeObserver === "function") {
    new ResizeObserver(() => legacy.notifyIntrinsicHeight(document.body.scrollHeight)).observe(document.body);
  }
}
async function initialize() {
  try {
    await app.connect(undefined, { timeout: 5000 });
    if (disposed) return;
    mode = "standard";
    bridge.callTool = (name,args) => bounded(()=>app.callServerTool({name, arguments: args}));
    bridge.sendFollowUpMessage = ({prompt}) => bounded(()=>app.sendMessage({role:"user", content:[{type:"text",text:prompt}]}));
    bridge.ready = true;
    theme(app.getHostContext());
    notify();
  } catch {
    if (!disposed) legacyFallback();
  }
}
window.addEventListener("DOMContentLoaded", () => void initialize(), {once:true});

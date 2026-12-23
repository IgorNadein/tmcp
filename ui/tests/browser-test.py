"""Test the official MCP Apps host handshake against a local, synthetic iframe."""
from pathlib import Path
import sys, functools, http.server, json, os, signal, subprocess, tempfile, threading, time, urllib.request
import websocket
root=Path(__file__).resolve().parent
class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self,*args):pass
server=http.server.ThreadingHTTPServer(("127.0.0.1",0),functools.partial(Quiet,directory=str(root)))
threading.Thread(target=server.serve_forever,daemon=True).start()
with tempfile.TemporaryDirectory(prefix="tmcp-v3-test-",dir=root) as profile:
    logpath=Path(profile)/"browser.log"
    with logpath.open("w") as log:
        proc=subprocess.Popen([os.environ.get("CHROMIUM_BIN","chromium"),"--headless=new","--no-sandbox","--disable-gpu","--disable-dev-shm-usage","--disable-background-networking","--no-first-run","--remote-debugging-port=0","--remote-debugging-address=127.0.0.1","--user-data-dir="+profile,"about:blank"],stdout=log,stderr=log,start_new_session=True)
        try:
            active=Path(profile)/"DevToolsActivePort"
            for _ in range(60):
                if active.exists():break
                if proc.poll() is not None:raise RuntimeError("isolated Chromium exited")
                time.sleep(.2)
            else:raise RuntimeError("CDP not ready")
            port=active.read_text().splitlines()[0]
            pages=json.load(urllib.request.urlopen("http://127.0.0.1:"+port+"/json/list",timeout=5))
            ws=websocket.create_connection(next(x["webSocketDebuggerUrl"] for x in pages if x["type"]=="page"),timeout=10,suppress_origin=True)
            count=0
            def call(method,params=None):
                global count
                count+=1
                ws.send(json.dumps({"id":count,"method":method,"params":params or {}}))
                while True:
                    msg=json.loads(ws.recv())
                    if msg.get("id")==count:
                        if "error" in msg:raise RuntimeError(msg["error"])
                        return msg["result"]
            call("Page.navigate",{"url":f"http://127.0.0.1:{server.server_port}/{sys.argv[1] if len(sys.argv)>1 else 'test-host.html'}"})
            for _ in range(160):
                r=call("Runtime.evaluate",{"expression":"document.getElementById('verdict')?.textContent || 'WAIT'","returnByValue":True})
                verdict=r["result"].get("value","WAIT")
                if verdict.startswith(("PASS","FAIL")):break
                time.sleep(.25)
            print(verdict,flush=True)
            if not verdict.startswith("PASS"):
                detail=call("Runtime.evaluate",{"expression":"document.getElementById('view')?.contentDocument?.getElementById('status')?.textContent || 'not ready'","returnByValue":True})
                print("Widget state:",detail["result"].get("value","unknown"))
                raise RuntimeError("MCP Apps UI test failed")
            ws.close()
        finally:
            try:os.killpg(proc.pid,signal.SIGTERM)
            except ProcessLookupError:pass
            try:proc.wait(timeout=5)
            except subprocess.TimeoutExpired:os.killpg(proc.pid,signal.SIGKILL);proc.wait()
server.shutdown()

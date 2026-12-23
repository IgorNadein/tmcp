"""Build standalone MCP Apps resources from the shared, pinned source."""
from pathlib import Path
import os,subprocess,re,json,hashlib
root=Path(__file__).resolve().parent
deps=Path(os.environ.get("TMCP_UI_NODE_MODULES",str(root/"node_modules"))).resolve()
esbuild=deps/".bin/esbuild"
if not esbuild.is_file():
    raise SystemExit("Install pinned dependencies with npm ci, or set TMCP_UI_NODE_MODULES")
env=dict(os.environ,NODE_PATH=str(deps))
dist=root/"dist"
dist.mkdir(exist_ok=True)
bundle=dist/"bridge.js"
subprocess.run([str(esbuild),str(root/"src/shared/bridge.js"),"--bundle","--platform=browser","--format=iife","--target=es2022","--minify","--outfile="+str(bundle)],check=True,env=env)
js=bundle.read_text()
assert "</script" not in js.lower()
css=(root/"src/shared/styles.css").read_text()
manifest={}
for app,name in (("sudo","sudo-v9.html"),("terminal","terminal-v8.html"),("files","files-v2.html"),("jobs","jobs-v2.html")):
    html=(root/"src"/app/"template.html").read_text()
    assert html.count("/* SDK_BUNDLE */")==html.count("/* SHARED_STYLE */")==1
    html=html.replace("/* SDK_BUNDLE */",js).replace("/* SHARED_STYLE */",css)
    panel=root/"src/sudo"
    html=html.replace("/* SUDO_STYLE */",(panel/"panel.css").read_text())
    html=html.replace("<!-- SUDO_PANEL -->",(panel/"panel.html").read_text())
    html=html.replace("/* SUDO_CONTROLLER */",(panel/"controller.js").read_text())
    html=html.replace("/* SHARED_STYLE_SUDO */",css.replace(":root{",":host{",1))

    for i,script in enumerate(re.findall(r"<script>(.*?)</script>",html,re.S)):
        path=dist/(app+"-script-"+str(i)+".js");path.write_text(script)
        subprocess.run(["node","--check",str(path)],check=True)
    path=dist/name;path.write_text(html)
    manifest[name]={"bytes":path.stat().st_size,"sha256":hashlib.sha256(path.read_bytes()).hexdigest()}
(dist/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
print(json.dumps(manifest,indent=2))

"""ChatGPT file import for Termux native MCP. No shell, no overwrite."""
import hashlib
import http.client
import ipaddress
import os
import socket
import ssl
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit, urljoin

class TransferError(ValueError):
    pass

ROOT = Path.home() / ".termux-mcp" / "inbox"
LIMIT = 100 * 1024 * 1024
FILE = {"type":"object","properties":{k:{"type":"string"} for k in
        ("download_url","file_id","mime_type","file_name")},
        "required":["download_url","file_id"],"additionalProperties":False}
RESULT = {"type":"object","properties":{"path":{"type":"string"},"size_bytes":{"type":"integer"},"sha256":{"type":"string"}},"required":["path","size_bytes","sha256"]}
DEFS = [
    {"name":"upload_file","description":"Import a ChatGPT attachment or authorized Library file into the private Termux inbox. Uses the original bytes, never overwrites an existing file. Return local path, byte count and SHA-256.",
     "inputSchema":{"type":"object","properties":{"file":FILE},"required":["file"],"additionalProperties":False},
     "outputSchema":RESULT,"annotations":{"readOnlyHint":False,"destructiveHint":False,"openWorldHint":True,"idempotentHint":False},
     "_meta":{"openai/fileParams":["file"]}},
    {"name":"file_checksum","description":"Calculate SHA-256 and byte count for a local file in the private Termux attachment inbox.",
     "inputSchema":{"type":"object","properties":{"path":{"type":"string"}},"required":["path"],"additionalProperties":False},
     "outputSchema":RESULT,"annotations":{"readOnlyHint":True,"destructiveHint":False,"openWorldHint":False,"idempotentHint":True}}
]
NAMES = frozenset(x["name"] for x in DEFS)

def _safe_name(value):
    if not isinstance(value,str) or not value or value in (".","..") or "/" in value or "\\" in value or any(ord(c)<32 or ord(c)==127 for c in value) or len(value.encode("utf-8"))>240:
        raise TransferError("Invalid attachment filename")
    return value

def _root():
    ROOT.mkdir(mode=0o700,parents=True,exist_ok=True)
    if ROOT.is_symlink() or ROOT.resolve()!=ROOT.absolute() or ROOT.stat().st_mode & 0o077:
        raise TransferError("Inbox must be private and not a symlink")
    return ROOT

def _public_addresses(host,port):
    addresses = list(dict.fromkeys(i[4][0] for i in socket.getaddrinfo(host,port,type=socket.SOCK_STREAM)))
    if not addresses or any((not ipaddress.ip_address(a).is_global or ipaddress.ip_address(a).is_multicast or ipaddress.ip_address(a).is_reserved) for a in addresses):
        raise TransferError("Non-public download destination rejected")
    return addresses

def _url_parts(url):
    u=urlsplit(url)
    if u.scheme!="https" or not u.hostname or u.username or u.password or u.port not in (None,443) or u.fragment:
        raise TransferError("Only HTTPS public file URLs are allowed")
    return u

def _fetch(url, out, limit=LIMIT):
    deadline=time.monotonic()+120
    for _ in range(5):
        u=_url_parts(url)
        addresses=_public_addresses(u.hostname,443)
        conn=http.client.HTTPSConnection(u.hostname,443,timeout=20,context=ssl.create_default_context())
        # Pin the connection to a validated public IP; TLS still verifies hostname.
        def dial(addr,timeout=None,source_address=None):
            return socket.create_connection((addresses[0],443),timeout,source_address)
        conn._create_connection=dial
        try:
            conn.request("GET",(u.path or "/")+("?" + u.query if u.query else ""),headers={"Accept-Encoding":"identity"})
            resp=conn.getresponse()
            if resp.status in (301,302,303,307,308):
                loc=resp.getheader("Location")
                if not loc:raise TransferError("Invalid redirect")
                url=urljoin(url,loc)
                continue
            if resp.status!=200:raise TransferError("Attachment download HTTP "+str(resp.status))
            length=resp.getheader("Content-Length")
            if length is not None and int(length)>limit:raise TransferError("File exceeds size limit")
            if resp.getheader("Content-Encoding","identity").lower()!="identity":raise TransferError("Unexpected content encoding")
            h=hashlib.sha256();n=0
            while True:
                if time.monotonic()>deadline:raise TransferError("Download timed out")
                chunk=resp.read(256*1024)
                if not chunk:break
                n+=len(chunk)
                if n>limit:raise TransferError("File exceeds size limit")
                h.update(chunk);out.write(chunk)
            if length is not None and n!=int(length):raise TransferError("Incomplete attachment")
            return n,h.hexdigest()
        finally:conn.close()
    raise TransferError("Too many redirects")

def _result(path,n,h):
    import json
    d={"path":str(path),"size_bytes":n,"sha256":h}
    return {"text":json.dumps(d,ensure_ascii=False),"structuredContent":d}

def _import(file):
    if not isinstance(file,dict) or not isinstance(file.get("file_id"),str) or not file["file_id"] or not isinstance(file.get("download_url"),str):
        raise TransferError("Missing authorized file reference")
    root=_root()
    name=_safe_name(file.get("file_name") or file["file_id"])
    folder=Path(tempfile.mkdtemp(prefix="file-",dir=root))
    fd,tmp=tempfile.mkstemp(prefix=".incoming-",dir=folder)
    try:
        with os.fdopen(fd,"wb") as out:
            n,h=_fetch(file["download_url"],out)
            out.flush();os.fsync(out.fileno())
        # Each import owns a unique private directory.
        target=folder/name
        os.rename(tmp,target)
        return _result(target,n,h)
    finally:
        Path(tmp).unlink(missing_ok=True)
        if not any(folder.iterdir()):folder.rmdir()

def _checksum(path):
    root=_root();p=Path(path)
    if not p.is_absolute():p=root/p
    if p.parent.parent!=root or p.parent.is_symlink() or p.parent.resolve()!=p.parent or not p.parent.name.startswith("file-") or p.is_symlink() or not p.is_file():
        raise TransferError("Only regular inbox files are allowed")
    with os.fdopen(os.open(p,os.O_RDONLY|os.O_NOFOLLOW),"rb") as f:
        h=hashlib.sha256();n=0
        for chunk in iter(lambda:f.read(256*1024),b""):
            h.update(chunk);n+=len(chunk)
    return _result(p,n,h.hexdigest())

def run(name,params):
    try:
        if name=="upload_file":return _import(params.get("file"))
        if name=="file_checksum":return _checksum(params.get("path",""))
        raise TransferError("Unknown file tool")
    except TransferError as e:
        return {"text":str(e),"is_error":True}
    except Exception:
        # Never expose temporary signed URLs or network exception details.
        return {"text":"Attachment operation failed; check access, network and local storage.","is_error":True}

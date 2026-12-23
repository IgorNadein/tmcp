"""Local file manager: scoped paths, bounded reads and no-clobber mutations.

No shell execution. This is a deliberately restricted UI surface, not a
sandbox for the other existing Termux MCP tools.
"""
import ctypes
import errno
import json
import os
import stat
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path

HOME = Path.home()
URI_V1 = "ui://termux/files/v1.html"
URI = "ui://termux/files/v2.html"
MAX_ENTRIES = 5000
PAGE_SIZE = 10
PREVIEW_BYTES = 24 * 1024
COPY_LIMIT = 8 * 1024 * 1024
LOCK = threading.RLock()
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
PROTECTED = {"termuxGPT", "storage"}
STR = {"type": "string", "maxLength": 4096}
APP = {"ui": {"visibility": ["app", "model"]}, "openai/widgetAccessible": True}


def tool(name, description, properties, required=(), readonly=True, meta=None):
    return {"name": name, "description": description,
            "inputSchema": {"type": "object", "properties": properties,
                            "required": list(required), "additionalProperties": False},
            "annotations": {"readOnlyHint": readonly, "destructiveHint": not readonly,
                            "openWorldHint": False},
            "_meta": meta or APP}


LIST_PROPS = {"path": STR, "query": {"type": "string", "maxLength": 256},
              "offset": {"type": "integer", "minimum": 0, "maximum": MAX_ENTRIES}}
DEFS = [
    tool("file_manager_open", "Open the interactive local Termux file manager. Paths are relative to home; hidden and protected locations are excluded.",
         {"path": STR}, meta={"ui": {"resourceUri": URI}, "openai/outputTemplate": URI}),
    tool("fm_list", "List a page of visible entries in a local home directory.", LIST_PROPS),
    tool("fm_preview", "Preview an explicitly selected regular UTF-8 text file, up to 24 KiB.",
         {"path": STR, "expected": STR}, ("path", "expected")),
    tool("fm_mutate", "Perform one explicitly confirmed local file operation. No overwrites; trash is recoverable. Copy supports regular files up to 8 MiB.",
         {"action": {"type": "string", "enum": ["mkdir", "rename", "move", "copy", "trash"]},
          "path": STR, "destination": STR, "expected": STR,
          "confirmed": {"type": "boolean", "default": False}},
         ("action", "path", "confirmed"), readonly=False)
]
NAMES = frozenset(t["name"] for t in DEFS)


def resource_info():
    return {"uri": URI, "name": "Termux Files", "description": "Local file manager",
            "mimeType": "text/html;profile=mcp-app"}


def resource(uri):
    if uri not in {URI, URI_V1}:
        raise KeyError(uri)
    return {"contents": [{"uri": uri, "mimeType": "text/html;profile=mcp-app",
                          "text": Path(__file__).with_name("files-v2.html" if uri == URI else "files-v1.html").read_text(encoding="utf-8"),
                          "_meta": {"ui": {"prefersBorder": False, "csp": {"connectDomains": [], "resourceDomains": []}},
                                    "openai/widgetPrefersBorder": False,
                                    "openai/widgetCSP": {"connect_domains": [], "resource_domains": []}}}]}


class FileError(ValueError):
    pass


def parts(path):
    if not isinstance(path, str) or len(path) > 4096:
        raise FileError("Invalid path.")
    if path in ("", "."):
        return []
    out = path.split("/")
    for name in out:
        if (not name or name.startswith(".") or name in PROTECTED
                or "\\" in name or any(ord(c) < 32 or ord(c) == 127 for c in name)
                or any(0xD800 <= ord(c) <= 0xDFFF for c in name)
                or len(os.fsencode(name)) > 255):
            raise FileError("Hidden, protected or invalid path.")
    return out


@contextmanager
def directory(names):
    fd = os.open(HOME, DIR_FLAGS)
    try:
        for name in names:
            new = os.open(name, DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = new
        yield fd
    finally:
        os.close(fd)


@contextmanager
def parent(path):
    names = parts(path)
    if not names:
        raise FileError("Home cannot be changed.")
    with directory(names[:-1]) as fd:
        yield fd, names[-1]


def kind(st):
    return "folder" if stat.S_ISDIR(st.st_mode) else "file" if stat.S_ISREG(st.st_mode) else "link" if stat.S_ISLNK(st.st_mode) else "special"


def stamp(st):
    return ":".join(str(v) for v in (st.st_dev, st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns))


def check(fd, name, expected):
    st = os.stat(name, dir_fd=fd, follow_symlinks=False)
    if kind(st) not in ("file", "folder"):
        raise FileError("Links and special files are not supported.")
    if not expected or stamp(st) != expected:
        raise FileError("Entry changed. Refresh and select it again.")
    return st


def no_replace(srcfd, src, dstfd, dst):
    """Linux/Android atomic no-clobber rename. Never fall back to overwrite."""
    libc = ctypes.CDLL(None, use_errno=True)
    fn = getattr(libc, "renameat2", None)
    if fn is None:
        raise FileError("Safe rename is unavailable on this device.")
    fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    fn.restype = ctypes.c_int
    if fn(srcfd, os.fsencode(src), dstfd, os.fsencode(dst), 1) != 0:
        e = ctypes.get_errno()
        raise OSError(e, os.strerror(e))


def listing(path="", query="", offset=0):
    names = parts(path)
    if not isinstance(query, str) or len(query) > 256 or type(offset) is not int or not 0 <= offset <= MAX_ENTRIES:
        raise FileError("Invalid filter or page.")
    entries = []
    with directory(names) as fd, os.scandir(fd) as items:
        for i, item in enumerate(items):
            if i >= MAX_ENTRIES:
                raise FileError("Directory exceeds 5,000 entries.")
            try:
                parts(item.name)
                if query.casefold() not in item.name.casefold():
                    continue
                st = item.stat(follow_symlinks=False)
            except (OSError, FileError, UnicodeError):
                continue
            entries.append({"name": item.name, "path": "/".join(names + [item.name]),
                            "kind": kind(st), "size": st.st_size, "modified": int(st.st_mtime),
                            "expected": stamp(st)})
    entries.sort(key=lambda x: (x["kind"] != "folder", x["name"].casefold(), x["name"]))
    return {"path": "/".join(names), "parent": "/".join(names[:-1]) if names else None,
            "entries": entries[offset:offset+PAGE_SIZE], "total": len(entries),
            "offset": offset, "page_size": PAGE_SIZE}


def preview(path, expected):
    with parent(path) as (fd, name):
        st = check(fd, name, expected)
        if kind(st) != "file":
            raise FileError("Select a regular file.")
        with os.fdopen(os.open(name, FILE_FLAGS, dir_fd=fd), "rb") as f:
            if stamp(os.fstat(f.fileno())) != expected:
                raise FileError("File changed. Refresh first.")
            raw = f.read(PREVIEW_BYTES + 1)
            if stamp(os.fstat(f.fileno())) != expected:
                raise FileError("File changed during preview.")
    data = raw[:PREVIEW_BYTES]
    # Do not interpret file content as HTML or execute it.
    if b"\0" in data:
        return {"path": path, "binary": True, "size": st.st_size}
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        if len(raw) > PREVIEW_BYTES and exc.end == len(data) and exc.reason == "unexpected end of data":
            text = data[:exc.start].decode("utf-8")
        else:
            return {"path": path, "binary": True, "size": st.st_size}
    return {"path": path, "binary": False, "text": text, "size": st.st_size,
            "truncated": len(raw) > PREVIEW_BYTES}


def copy_file(srcfd, name, expected, dstfd, dest, st):
    if kind(st) != "file" or st.st_size > COPY_LIMIT:
        raise FileError("Copy supports regular files up to 8 MiB.")
    temp = ".tmcp-copy-" + uuid.uuid4().hex
    with os.fdopen(os.open(name, FILE_FLAGS, dir_fd=srcfd), "rb") as inp:
        if stamp(os.fstat(inp.fileno())) != expected:
            raise FileError("Source changed. Refresh first.")
        outfd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=dstfd)
        try:
            with os.fdopen(outfd, "wb") as out:
                remaining = COPY_LIMIT
                while True:
                    chunk = inp.read(min(65536, remaining + 1))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    if remaining < 0:
                        raise FileError("File exceeds copy limit.")
                    out.write(chunk)
                if stamp(os.fstat(inp.fileno())) != expected:
                    raise FileError("Source changed during copy.")
                out.flush()
                os.fsync(out.fileno())
            no_replace(dstfd, temp, dstfd, dest)
        finally:
            try:
                os.unlink(temp, dir_fd=dstfd)
            except FileNotFoundError:
                pass


def trash(srcfd, name, path):
    # Reuse the existing recovery area, without permanent deletion or pruning.
    with directory([]) as homefd:
        for part in ("termuxGPT",):
            try:
                os.mkdir(part, 0o700, dir_fd=homefd)
            except FileExistsError:
                pass
        recovery = os.open("termuxGPT", DIR_FLAGS, dir_fd=homefd)
        try:
            try:
                os.mkdir("trash", 0o700, dir_fd=recovery)
            except FileExistsError:
                pass
            trashfd = os.open("trash", DIR_FLAGS, dir_fd=recovery)
            try:
                slot = "fm-" + uuid.uuid4().hex
                os.mkdir(slot, 0o700, dir_fd=trashfd)
                slotfd = os.open(slot, DIR_FLAGS, dir_fd=trashfd)
                try:
                    meta = {"original": path, "stored_name": "item", "version": 1}
                    with os.fdopen(os.open("restore.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=slotfd), "w") as f:
                        json.dump(meta, f, ensure_ascii=True)
                        f.flush()
                        os.fsync(f.fileno())
                    no_replace(srcfd, name, slotfd, "item")
                    return "termuxGPT/trash/" + slot + "/item"
                finally:
                    os.close(slotfd)
            finally:
                os.close(trashfd)
        finally:
            os.close(recovery)


def mutate(p):
    if p.get("confirmed") is not True:
        raise FileError("Explicit confirmation required.")
    action = p.get("action")
    path = p.get("path", "")
    expected = p.get("expected")
    with LOCK:
        if action == "mkdir":
            with parent(path) as (fd, name):
                os.mkdir(name, 0o700, dir_fd=fd)
            return {"action": action, "path": path}
        with parent(path) as (srcfd, name):
            st = check(srcfd, name, expected)
            if action == "trash":
                return {"action": action, "path": path, "trash_path": trash(srcfd, name, path)}
            if action not in ("rename", "move", "copy"):
                raise FileError("Unknown action.")
            dest = p.get("destination", "")
            srcparts, dstparts = parts(path), parts(dest)
            if action == "rename" and srcparts[:-1] != dstparts[:-1]:
                raise FileError("Rename stays in the same directory.")
            if dstparts == srcparts or (kind(st) == "folder" and dstparts[:len(srcparts)] == srcparts):
                raise FileError("Invalid destination.")
            with parent(dest) as (dstfd, dst):
                check(srcfd, name, expected)
                if action == "copy":
                    copy_file(srcfd, name, expected, dstfd, dst, st)
                else:
                    no_replace(srcfd, name, dstfd, dst)
            return {"action": action, "path": dest}


def run(name, params):
    try:
        if name in ("file_manager_open", "fm_list"):
            result = listing(params.get("path", ""), params.get("query", ""), params.get("offset", 0))
        elif name == "fm_preview":
            result = preview(params.get("path", ""), params.get("expected", ""))
        elif name == "fm_mutate":
            result = mutate(params)
        else:
            raise FileError("Unknown file manager tool.")
        return {"text": "File manager operation complete.", "structuredContent": result}
    except FileError as exc:
        message = str(exc)
    except OSError as exc:
        message = {errno.EEXIST: "Destination already exists.", errno.ENOENT: "Entry not found. Refresh.",
                   errno.ELOOP: "Symbolic links are not supported.", errno.ENOTDIR: "Not a regular directory.",
                   errno.EXDEV: "Cross-filesystem moves are not supported.", errno.EACCES: "Access denied.",
                   errno.ENOSYS: "Safe rename is unavailable."}.get(exc.errno, "File operation failed.")
    except (TypeError, ValueError, UnicodeError):
        message = "Invalid file operation."
    return {"text": message, "is_error": True, "structuredContent": {"error": message}}

"""Monitored, non-interactive commands with bounded output and explicit results.

Reuses the local command preparation and configured SSH transport. A monitor
never sends stdin, starts a command, or retries a failed command.
The registry belongs to the existing single-user TMCP process.
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import selectors
import threading
import time
import uuid
from pathlib import Path

from . import mcp_config, mcp_bridge, ssh_tools
from .config import HOME, COMMAND_TIMEOUT
from .security import get_risk_assessment
from .terminal import interactive_program
from .shell import preprocess
from .safety import snapshot_targets_from_command
from .utils import kill_process_group

URI_V1 = "ui://termux/jobs/v1.html"
URI = "ui://termux/jobs/v2.html"
MAX_RUNNING = 4
MAX_JOBS = 64
OUTPUT_LIMIT = 48 * 1024
RESULT_TTL = 24 * 3600
MAX_COMMAND = 16384
LOCK = threading.RLock()
JOBS = {}
REQUESTS = {}
REQUEST_RE = re.compile(r"^[A-Za-z0-9_-]{16,80}$")
ID_RE = re.compile(r"^[0-9a-f]{32}$")
STRING = {"type": "string", "maxLength": 16384}
ID = {"type": "string", "pattern": "^[0-9a-f]{32}$"}
WIDGET = {"ui": {"resourceUri": URI}, "openai/outputTemplate": URI}


def tool(name, desc, props, required, read_only, meta=None):
    out = {"name": name, "description": desc,
           "inputSchema": {"type": "object", "properties": props,
                           "required": required, "additionalProperties": False},
           "annotations": {"readOnlyHint": read_only, "destructiveHint": not read_only,
                           "openWorldHint": not read_only}}
    if meta:
        out["_meta"] = meta
    return out


DEFS = [
    tool("job_start",
         "Start ONE long, non-interactive foreground command and show its live "
         "monitor in chat. Prefer this over run, ssh_run or tmux session_run "
         "for tests, builds, deployment and other long operations. Use a fresh "
         "request_id for each intentional execution and reuse it only to recover "
         "the same launch. Never include credentials; use ssh_sudo_start for "
         "sudo and terminal_open for interactive tasks. Do not repeatedly poll "
         "in chat when the monitor can follow the operation.",
         {"request_id": {"type": "string", "pattern": "^[A-Za-z0-9_-]{16,80}$"},
          "command": STRING,
          "profile": {"type": "string", "maxLength": 64,
                      "description": "Configured SSH profile, or empty for Termux."},
          "cwd": {"type": "string", "maxLength": 4096,
                  "description": "Optional absolute LOCAL working directory."},
          "confirmed": {"type": "boolean", "default": False}},
         ["request_id", "command"], False, WIDGET),
    tool("job_open", "Reopen the monitor for an existing job without executing it again.",
         {"job_id": ID}, ["job_id"], True, WIDGET),
    tool("job_poll", "Read the current status, actual exit code and retained output of a monitored job. Never executes it again.",
         {"job_id": ID}, ["job_id"], True,
         {"ui": {"visibility": ["model", "app"]}, "openai/widgetAccessible": True}),
    tool("job_list", "List active and recently completed monitored jobs and their IDs. Does not launch anything.",
         {}, [], True),
]
NAMES = frozenset(d["name"] for d in DEFS)


def resource_info():
    return {"uri": URI, "name": "Command monitor", "description": "Live command status and output",
            "mimeType": "text/html;profile=mcp-app"}


def resource(uri):
    if uri not in {URI, URI_V1}:
        raise KeyError(uri)
    return {"contents": [{"uri": uri, "mimeType": "text/html;profile=mcp-app",
                          "text": Path(__file__).with_name("jobs-v2.html" if uri == URI else "jobs-v1.html").read_text(encoding="utf-8"),
                          "_meta": {"ui": {"prefersBorder": False, "csp": {"connectDomains": [], "resourceDomains": []}},
                                    "openai/widgetPrefersBorder": False,
                                    "openai/widgetCSP": {"connect_domains": [], "resource_domains": []}}}]}


class JobError(ValueError):
    pass


def result(data, error=False):
    message = data.get("error") or ("Monitored job " + data["job_id"] + ": " + data["status"]
                                     if "job_id" in data else "Monitored jobs.")
    return {"text": message, "structuredContent": data, **({"is_error": True} if error else {})}


def prune(now):
    for jid, j in list(JOBS.items()):
        if j["ended"] is not None and now - j["ended"] > RESULT_TTL:
            del JOBS[jid]
            REQUESTS.pop(j["request_id"], None)


def view(j, summary=False):
    elapsed = max(0, int((j["ended"] if j["ended"] is not None else time.monotonic()) - j["started"]))
    state = {"job_id": j["id"], "target": j["target"], "status": j["status"],
             "command": j["command"], "elapsed_seconds": elapsed,
             "returncode": j["returncode"]}
    if not summary:
        state.update(output=bytes(j["output"]).decode("utf-8", errors="replace"),
                     output_truncated=j["truncated"], detail=j["detail"])
    else:
        state["command"] = state["command"][:160]
    return state


def prepare(p, default_cwd):
    cmd = p.get("command")
    rid = p.get("request_id")
    profile = p.get("profile", "")
    confirmed = p.get("confirmed", False)
    cwd = p.get("cwd", "")
    if not isinstance(cmd, str) or not cmd.strip() or len(cmd.encode()) > MAX_COMMAND or "\0" in cmd:
        raise JobError("Invalid command.")
    if not isinstance(rid, str) or not REQUEST_RE.fullmatch(rid):
        raise JobError("A unique request_id is required.")
    if not isinstance(profile, str) or len(profile) > 64 or type(confirmed) is not bool or not isinstance(cwd, str):
        raise JobError("Invalid launch parameters.")
    # This is not a shell sandbox; the existing risk gate remains authoritative.
    # Do not route ordinary sudo or interactive programs through this monitor.
    if re.search(r"(?<![\w/.-])(?:[\w/.-]*/)?sudo(?=\s|$|[;&|])", cmd):
        raise JobError("Use the existing secure sudo tool for privileged commands.")
    if interactive_program(cmd):
        raise JobError("Interactive programs need terminal_open, not the command monitor.")
    risk = get_risk_assessment(cmd)
    if risk["blocked"]:
        raise JobError(risk["message"])
    if risk["requires_confirmation"] and not confirmed:
        raise JobError("Command requires confirmation. Ask the user first.")
    # Keep configured tool filters authoritative for the underlying operation.
    if not mcp_bridge.tool_name_allowed("ssh_run" if profile else "run", mcp_config.tools_filter()):
        raise JobError("The underlying execution tool is disabled.")
    if profile:
        if cwd:
            raise JobError("Use an explicit remote cd in the command, not the local cwd argument.")
        config = ssh_tools._profile(profile)
        # Profile require_tty describes sudo authentication. A non-interactive
        # monitor uses an explicitly non-PTY key-based SSH channel.
        argv = ssh_tools._ssh_args(dict(config, require_tty=False))
        argv.insert(-1, "-T")
        argv.append(cmd)
        launch = {"args": argv}
        actual_cwd = ""
    else:
        actual_cwd = cwd or default_cwd or HOME
        if not os.path.isabs(actual_cwd) or not os.path.isdir(actual_cwd):
            raise JobError("Working directory must be an existing absolute local directory.")
        actual_cwd = os.path.realpath(actual_cwd)
        launch = {"args": "export PAGER=cat; " + preprocess(cmd), "shell": True, "cwd": actual_cwd}
    fingerprint = hashlib.sha256(repr((cmd, profile, actual_cwd, confirmed)).encode()).hexdigest()
    return rid, cmd, profile, actual_cwd, fingerprint, launch


def append(j, data):
    j["output"].extend(data)
    if len(j["output"]) > OUTPUT_LIMIT:
        j["truncated"] = True
        del j["output"][:-OUTPUT_LIMIT]


def monitor(j, proc):
    rc = None
    status = "unknown"
    detail = "Monitor lost the result; verify the original operation before retrying."
    try:
        # Drain bytes without requiring newline characters. An inherited pipe
        # must not turn an exited foreground process into perpetual Running.
        with proc.stdout as stream, selectors.DefaultSelector() as selector:
            os.set_blocking(stream.fileno(), False)
            selector.register(stream, selectors.EVENT_READ)
            eof = False
            exit_seen = None
            timed_out = False
            while True:
                rc = proc.poll()
                now = time.monotonic()
                if rc is not None and exit_seen is None:
                    exit_seen = now
                if rc is not None and eof:
                    break
                if exit_seen is not None and now - exit_seen >= 2:
                    detail = "Process exited but output is still open; detached work may remain."
                    return
                if not j["remote"] and COMMAND_TIMEOUT > 0 and rc is None and now-j["started"] >= COMMAND_TIMEOUT:
                    timed_out = True
                    kill_process_group(proc)
                if eof:
                    time.sleep(.15)
                    continue
                for key, _ in selector.select(.2):
                    try:
                        block = os.read(key.fd, 8192)
                    except BlockingIOError:
                        continue
                    if not block:
                        eof = True
                        selector.unregister(stream)
                    else:
                        with LOCK:
                            append(j, block)
            rc = proc.wait()
        if timed_out:
            status, detail = "failed", "Configured local command timeout reached."
        elif j["remote"] and (rc == 255 or rc < 0):
            detail = "SSH connection failed or closed; remote completion is unverified."
        elif rc == 0:
            status, detail = "done", ""
        else:
            status, detail = "failed", ""
    except Exception:
        pass
    finally:
        with LOCK:
            j.update(status=status, returncode=rc, detail=detail, ended=time.monotonic())


def start(p, default_cwd):
    rid, cmd, profile, cwd, fingerprint, launch = prepare(p, default_cwd)
    with LOCK:
        prune(time.monotonic())
        if rid in REQUESTS:
            j = JOBS[REQUESTS[rid]]
            if j["fingerprint"] != fingerprint:
                raise JobError("Request ID already belongs to a different launch.")
            return view(j)
        if len(JOBS) >= MAX_JOBS or sum(j["ended"] is None for j in JOBS.values()) >= MAX_RUNNING:
            raise JobError("Job capacity reached. Check the existing jobs first.")
        # Reserve the launch before spawning: a lost response must not trigger
        # a second execution under the same request ID.
        j = {"id": uuid.uuid4().hex, "request_id": rid, "fingerprint": fingerprint,
             "target": profile or "Termux", "remote": bool(profile),
             "command": cmd, "status": "running", "started": time.monotonic(),
             "ended": None, "returncode": None, "detail": "", "output": bytearray(),
             "truncated": False}
        JOBS[j["id"]] = j
        REQUESTS[rid] = j["id"]
        proc = None
        try:
            if not profile:
                snaps = snapshot_targets_from_command(cmd, cwd=cwd)
                if snaps:
                    append(j, ("Snapshots: " + "; ".join(snaps) + "\n").encode())
            proc = subprocess.Popen(**launch, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    start_new_session=True)
            threading.Thread(target=monitor, args=(j, proc), daemon=True,
                             name="tmcp-job-" + j["id"][:8]).start()
        except Exception:
            j.update(status="unknown" if proc else "failed",
                     detail="Launch result uncertain. Verify before retrying." if proc else "Command could not be started.",
                     ended=time.monotonic())
        return view(j)


def run(name, params, cwd=HOME):
    try:
        if name == "job_start":
            return result(start(params, cwd))
        with LOCK:
            prune(time.monotonic())
            if name == "job_list":
                return result({"jobs": [view(j, True) for j in reversed(list(JOBS.values()))]})
            jid = params.get("job_id", "")
            if not isinstance(jid, str) or not ID_RE.fullmatch(jid) or jid not in JOBS:
                raise JobError("Job not found or expired. Do not rerun without checking.")
            return result(view(JOBS[jid]))
    except (ValueError, OSError) as exc:
        return result({"error": str(exc)}, True)

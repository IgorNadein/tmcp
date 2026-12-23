"""SSH profiles and secure sudo broker for Termux MCP.

Design goals:
- SSH authentication is key-only (BatchMode, password/kbd-interactive disabled).
- sudo passwords never travel through MCP tool arguments or model-visible content.
- A one-time random token is returned only in hidden MCP result _meta for the UI.
- The widget POSTs the password directly to /sudo-auth; the password is never logged
  by this module and is kept only long enough to write it to sudo stdin.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shlex
import signal
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .security import get_risk_assessment

HOME = Path.home()
CONFIG_DIR = HOME / ".config" / "termux-mcp"
PROFILES_FILE = CONFIG_DIR / "ssh_profiles.json"
SUDO_UI_V2_URI = "ui://termux/ssh-sudo-auth/v2.html"
SUDO_UI_V3_URI = "ui://termux/ssh-sudo-auth/v3.html"
SUDO_UI_V4_URI = "ui://termux/ssh-sudo-auth/v4.html"
SUDO_UI_V5_URI = "ui://termux/ssh-sudo-auth/v5.html"
SUDO_UI_V6_URI = "ui://termux/ssh-sudo-auth/v6.html"
SUDO_UI_V7_URI = "ui://termux/ssh-sudo-auth/v7.html"
SUDO_UI_V8_URI = "ui://termux/ssh-sudo-auth/v8.html"
SUDO_UI_URI = "ui://termux/ssh-sudo-auth/v9.html"
SUDO_UI_LEGACY_URI = "ui://termux/ssh-sudo-auth/v1.html"
PUBLIC_AUTH_URL = "https://tmcp.example.invalid/sudo-auth"

_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_JOBS: dict[str, dict[str, Any]] = {}
_TOKEN_TO_JOB: dict[str, str] = {}
_LOCK = threading.RLock()
_MAX_OUTPUT = 64 * 1024
_AUTH_TTL = 600.0
_RESULT_TTL = 900.0


def _tool(name, description, properties=None, required=None, *, annotations=None, meta=None):
    out = {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": properties or {},
        },
    }
    if required:
        out["inputSchema"]["required"] = required
    if annotations:
        out["annotations"] = annotations
    if meta:
        out["_meta"] = meta
    return out


SSH_TOOL_DEFS = [
    _tool(
        "ssh_profiles",
        "List configured SSH computer profiles. Authentication is key-only; "
        "this tool never stores or accepts SSH passwords.",
        annotations={"readOnlyHint": True, "destructiveHint": False},
    ),
    _tool(
        "ssh_profile_add",
        "Add or update a named SSH computer profile. Uses OpenSSH public-key "
        "authentication only. The remote host key must already be trusted.",
        {
            "name": {"type": "string", "description": "Profile name, e.g. home-pc"},
            "host": {"type": "string", "description": "Hostname or IP address"},
            "user": {"type": "string", "description": "Remote user; optional"},
            "port": {"type": "integer", "minimum": 1, "maximum": 65535, "default": 22},
            "identity_file": {
                "type": "string",
                "description": "Optional private-key path on Termux, e.g. ~/.ssh/id_ed25519",
            },
            "require_tty": {
                "type": "boolean",
                "description": "Allocate a TTY for sudo on hosts that require it",
                "default": False,
            },
        },
        ["name", "host"],
        annotations={"readOnlyHint": False, "destructiveHint": False},
    ),
    _tool(
        "ssh_profile_remove",
        "Remove a saved SSH computer profile. Does not delete SSH keys or known_hosts.",
        {
            "name": {"type": "string"},
            "confirmed": {"type": "boolean", "default": False},
        },
        ["name"],
        annotations={"readOnlyHint": False, "destructiveHint": True},
    ),
    _tool(
        "ssh_test",
        "Test key-based SSH connectivity to a configured profile without changing "
        "the remote computer.",
        {
            "profile": {"type": "string"},
            "timeout": {"type": "integer", "minimum": 2, "maximum": 30, "default": 8},
        },
        ["profile"],
        annotations={"readOnlyHint": True, "destructiveHint": False},
    ),
    _tool(
        "ssh_run",
        "Run a non-interactive command on a configured SSH computer. SSH password "
        "authentication is disabled. Potentially risky commands require confirmed:true.",
        {
            "profile": {"type": "string"},
            "command": {"type": "string"},
            "timeout": {"type": "integer", "minimum": 1, "maximum": 300, "default": 60},
            "confirmed": {"type": "boolean", "default": False},
        },
        ["profile", "command"],
        annotations={"readOnlyHint": False, "destructiveHint": False},
    ),
    _tool(
        "ssh_sudo_start",
        "Run a command as root over SSH. Always requires confirmed:true. If sudo "
        "needs a password, render the secure password widget. Never ask the user "
        "to type the sudo password into chat and never pass it as a tool argument.",
        {
            "profile": {"type": "string"},
            "command": {
                "type": "string",
                "description": "Command to run as root, without a leading sudo",
            },
            "confirmed": {"type": "boolean", "default": False},
        },
        ["profile", "command"],
        annotations={"readOnlyHint": False, "destructiveHint": True},
        meta={
            "ui": {"resourceUri": SUDO_UI_URI, "visibility":["model","app"]},
            "openai/widgetAccessible": True,
            "openai/outputTemplate": SUDO_UI_URI,
            "openai/toolInvocation/invoking": "Preparing secure sudo authentication…",
            "openai/toolInvocation/invoked": "Sudo request prepared.",
        },
    ),
    _tool(
        "ssh_sudo_poll",
        "Read status/output of a sudo SSH request after the secure password form "
        "was submitted. This tool never handles a password.",
        {"request_id": {"type": "string"}},
        ["request_id"],
        annotations={"readOnlyHint": True, "destructiveHint": False},
        meta={"ui": {"visibility": ["model", "app"]}, "openai/widgetAccessible": True},
    ),
    _tool(
        "ssh_sudo_retry",
        "Prepare a fresh secure password form for the same SSH sudo operation. "
        "Only unused or positively rejected authentication requests are eligible. "
        "Never executes a command by itself.",
        {"request_id":{"type":"string"}, "confirmed":{"type":"boolean","default":False}},
        ["request_id"],
        annotations={"readOnlyHint":False,"destructiveHint":False},
        meta={"ui":{"resourceUri":SUDO_UI_URI,"visibility":["model","app"]},
              "openai/outputTemplate":SUDO_UI_URI,"openai/widgetAccessible":True},
    ),
    _tool(
        "ssh_sudo_cancel",
        "Cancel a pending or running sudo SSH request.",
        {
            "request_id": {"type": "string"},
            "confirmed": {"type": "boolean", "default": False},
            "pending_only": {"type": "boolean", "default": False, "description": "Cancel only if authorization is still pending and unused."},
        },
        ["request_id"],
        annotations={"readOnlyHint": False, "destructiveHint": True},
        meta={"ui": {"visibility": ["model", "app"]}, "openai/widgetAccessible": True},
    ),
]
SSH_TOOLS = frozenset(d["name"] for d in SSH_TOOL_DEFS)


def _ensure_config() -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(CONFIG_DIR, 0o700)
    except OSError:
        pass


def _load_profiles() -> dict[str, dict[str, Any]]:
    _ensure_config()
    if not PROFILES_FILE.exists():
        return {}
    try:
        data = json.loads(PROFILES_FILE.read_text(encoding="utf-8"))
        profiles = data.get("profiles", data) if isinstance(data, dict) else {}
        return profiles if isinstance(profiles, dict) else {}
    except Exception:
        return {}


def _save_profiles(profiles: dict[str, dict[str, Any]]) -> None:
    _ensure_config()
    tmp = PROFILES_FILE.with_suffix(".tmp")
    tmp.write_text(
        json.dumps({"profiles": profiles}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.chmod(tmp, 0o600)
    tmp.replace(PROFILES_FILE)
    os.chmod(PROFILES_FILE, 0o600)


def _profile(name: str) -> dict[str, Any]:
    profiles = _load_profiles()
    p = profiles.get(name)
    if not isinstance(p, dict):
        raise ValueError(f"Unknown SSH profile: {name}")
    return p


def _ssh_args(p: dict[str, Any], *, tty: bool = False) -> list[str]:
    args = [
        "ssh",
        "-o", "BatchMode=yes",
        "-o", "PasswordAuthentication=no",
        "-o", "KbdInteractiveAuthentication=no",
        "-o", "StrictHostKeyChecking=yes",
        "-o", "ConnectTimeout=8",
        "-o", "ServerAliveInterval=15",
        "-o", "ServerAliveCountMax=2",
    ]
    port = int(p.get("port") or 22)
    args += ["-p", str(port)]
    ident = str(p.get("identity_file") or "").strip()
    if ident:
        path = os.path.expanduser(ident)
        args += ["-i", path, "-o", "IdentitiesOnly=yes"]
    if tty or bool(p.get("require_tty")):
        args.append("-tt")
    host = str(p.get("host") or "").strip()
    user = str(p.get("user") or "").strip()
    args.append(f"{user}@{host}" if user else host)
    return args


def _run_ssh(p: dict[str, Any], command: str, timeout: int) -> subprocess.CompletedProcess:
    return subprocess.run(
        _ssh_args(p) + [command],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=timeout,
        check=False,
    )


def _decode(data: bytes | bytearray | None) -> str:
    if not data:
        return ""
    return bytes(data).decode("utf-8", errors="replace").strip()


def _clip(text: str, limit: int = _MAX_OUTPUT) -> str:
    raw = text.encode("utf-8", errors="replace")
    if len(raw) <= limit:
        return text
    return "[output truncated]\n" + raw[-limit:].decode("utf-8", errors="replace")


def _result(text: str, *, error=False, structured=None, meta=None) -> dict[str, Any]:
    out: dict[str, Any] = {"text": text, "is_error": bool(error)}
    if structured is not None:
        out["structuredContent"] = structured
    if meta is not None:
        out["_meta"] = meta
    return out


def _risk_check(command: str, confirmed: bool, *, sudo: bool = False):
    risk = get_risk_assessment(command)
    if risk.get("blocked"):
        return _result(risk.get("message") or "Command blocked.", error=True)
    if sudo and not confirmed:
        return _result(
            "This command would run with sudo on a remote computer. "
            "Re-invoke with confirmed:true after the user approves.",
            structured={"requires_confirmation": True},
        )
    if risk.get("requires_confirmation") and not confirmed:
        return _result(
            (risk.get("message") or "Confirmation required.")
            + "\n\nRe-invoke with confirmed:true to proceed.",
            structured={"requires_confirmation": True},
        )
    return None


def _remote_root_command(command: str, *, noninteractive: bool) -> str:
    payload = "sh -lc " + shlex.quote(command)
    if noninteractive:
        return "sudo -n -- " + payload
    return "sudo -S -p '' -- " + payload


def _append_job_output(job: dict[str, Any], chunk: bytes) -> None:
    if not chunk:
        return
    with _LOCK:
        buf: bytearray = job["output"]
        buf.extend(chunk)
        marker = job.get("entry_marker")
        if marker and marker in buf:
            job["command_started"] = True
            buf[:] = buf.replace(marker, b"")
        if len(buf) > _MAX_OUTPUT:
            job["output_truncated"] = True
            del buf[:-_MAX_OUTPUT]


def _monitor_job(request_id: str) -> None:
    with _LOCK:
        job = _JOBS.get(request_id)
        if not job:
            return
        proc: subprocess.Popen = job["proc"]
        stream = proc.stdout
    try:
        if stream is not None:
            while True:
                chunk = stream.read1(4096)
                if not chunk:
                    break
                _append_job_output(job, chunk)
        rc = proc.wait()
    except Exception as exc:
        _append_job_output(job, f"\nmonitor error: {exc}\n".encode())
        rc = -1
    with _LOCK:
        current = _JOBS.get(request_id)
        if current is not job:
            return
        job["returncode"] = rc
        job["finished_at"] = time.monotonic()
        if job.get("status") in {"cancelled", "expired", "auth_uncertain"}:
            return
        job["status"] = "done" if rc == 0 else "failed"
        # Only a complete, explicit sudo password rejection before the guarded
        # command entry is eligible for a new form. Never infer from exit code alone.
        if _password_rejected(job, rc):
            job["status"] = "auth_failed"
        token_hash = job.pop("token_hash", None)
        if token_hash:
            _TOKEN_TO_JOB.pop(token_hash, None)


def _kill_job(job: dict[str, Any]) -> None:
    proc: subprocess.Popen | None = job.get("proc")
    if not proc or proc.poll() is not None:
        return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except Exception:
        try:
            proc.terminate()
        except Exception:
            pass


def _expire_authorization(job,now):
    if (job.get("status") == "running" and not job.get("command_started")
            and now > job.get("auth_deadline",float("inf"))):
        # The command entry marker may have been lost. Treat this as unknown,
        # not as a confirmed password rejection or permission to replay.
        job["status"]="auth_uncertain"
        job["finished_at"]=now
        _kill_job(job)
        return True
    return False


def _reaper() -> None:
    while True:
        time.sleep(10)
        now = time.monotonic()
        remove: list[str] = []
        with _LOCK:
            for rid, job in list(_JOBS.items()):
                if job.get("status") == "pending_auth" and now > job.get("auth_expires", 0):
                    job["status"] = "expired"
                    token_hash = job.pop("token_hash", None)
                    if token_hash:
                        _TOKEN_TO_JOB.pop(token_hash, None)
                    _kill_job(job)
                    job["finished_at"] = now
                _expire_authorization(job,now)
                finished = job.get("finished_at")
                if finished and now - finished > _RESULT_TTL:
                    remove.append(rid)
            for rid in remove:
                _JOBS.pop(rid, None)


threading.Thread(target=_reaper, name="ssh-sudo-reaper", daemon=True).start()


def submit_sudo_secret(token: str, password: bytes) -> tuple[int, dict[str, Any]]:
    if not isinstance(token, str) or len(token) < 32:
        return 404, {"ok": False, "error": "invalid_or_expired"}
    if not password or len(password) > 1024:
        return 400, {"ok": False, "error": "invalid_password_length"}

    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    with _LOCK:
        rid = _TOKEN_TO_JOB.get(token_hash)
        job = _JOBS.get(rid) if rid else None
        if not job or job.get("token_hash") != token_hash:
            return 404, {"ok": False, "error": "invalid_or_expired"}
        if job.get("status") != "pending_auth":
            return 409, {"ok": False, "error": "not_waiting_for_auth"}
        if time.monotonic() > job.get("auth_expires", 0):
            job["status"] = "expired"
            job["finished_at"] = time.monotonic()
            _TOKEN_TO_JOB.pop(token_hash, None)
            job.pop("token_hash", None)
            _kill_job(job)
            return 410, {"ok": False, "error": "expired"}
        # Consume the one-time token before starting the fixed, approved command.
        # Keep launch under the lock so cancellation cannot race process creation.
        _TOKEN_TO_JOB.pop(token_hash, None)
        job.pop("token_hash", None)
        job["auth_consumed"] = True
        job["status"] = "running"
        job["auth_deadline"] = time.monotonic()+35
        try:
            proc = subprocess.Popen(
                job.pop("argv"),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            job["proc"] = proc
            stdin = proc.stdin
            if stdin is None:
                raise RuntimeError("Missing stdin")
            threading.Thread(
                target=_monitor_job,
                args=(rid,),
                name=f"ssh-sudo-{rid[:8]}",
                daemon=True,
            ).start()
        except Exception:
            job["status"] = "failed"
            job["finished_at"] = time.monotonic()
            _kill_job(job)
            return 500, {"ok": False, "error": "could_not_start_command"}

    secret = bytearray(password)
    try:
        stdin.write(secret)
        stdin.write(b"\n")
        stdin.flush()
        stdin.close()
    except Exception:
        with _LOCK:
            if job["status"] == "running":
                job["status"] = "failed"
                job["finished_at"] = time.monotonic()
                _kill_job(job)
        return 500, {"ok": False, "error": "could_not_deliver_secret"}
    finally:
        for i in range(len(secret)):
            secret[i] = 0

    return 200, {"ok": True, "request_id": rid, "status": "running"}


def parse_public_auth_body(raw: bytes) -> tuple[int, dict[str, Any]]:
    if not raw or len(raw) > 4096:
        return 400, {"ok": False, "error": "invalid_request"}
    try:
        token_raw, password = raw.split(b"\n", 1)
        token = token_raw.decode("ascii")
        if not token or not password:
            raise ValueError
    except Exception:
        return 400, {"ok": False, "error": "invalid_request"}
    # Keep the password as bytes all the way from the HTTP body to sudo stdin.
    return submit_sudo_secret(token, password)


def _password_rejected(job: dict[str, Any], rc: int) -> bool:
    if rc != 1 or not job.get("entry_marker") or job.get("command_started") or job.get("output_truncated") or not job.get("auth_consumed"):
        return False
    # Sudo diagnostics are localized. Unknown diagnostics remain ordinary failures.
    text = _decode(job.get("output"))
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    while lines and re.fullmatch(r"Connection to .+ closed\.?",lines[-1],re.IGNORECASE):
        lines.pop()
    return bool(lines and re.fullmatch(
        r"sudo: (?:[1-9][0-9]* incorrect password attempts?|[1-9][0-9]* неправильн\w* попыт\w* ввода пароля)",
        lines[-1], re.IGNORECASE
    ))


def _retry_available(job: dict[str, Any]) -> bool:
    if job.get("command_started") or job.get("attempt",1) >= 3:
        return False
    if job.get("status") == "auth_failed":
        return True
    return not job.get("auth_consumed") and job.get("status") in {"pending_auth","expired","cancelled"}


def _prepare_sudo_form(profile_name, command, argv_prefix, *, attempt=1, job=None):
    """Create an unused, one-time authorization for a fixed command; never execute it."""
    request_id = uuid.uuid4().hex
    marker_text = "__TMCP_ENTRY_" + uuid.uuid4().hex + "__"
    # The existing sudo shell first reports entry. If writing the marker fails,
    # do not execute the command. No extra sudo invocation or timestamp changes.
    guarded = "printf '%s\\n' " + shlex.quote(marker_text) + " || exit 125\n" + command
    now = time.monotonic()
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    new_job = {
        "request_id":request_id, "profile":profile_name, "command":command,
        "argv_prefix":list(argv_prefix), "argv":list(argv_prefix)+[_remote_root_command(guarded,noninteractive=False)],
        "proc":None, "output":bytearray(), "status":"pending_auth", "auth_consumed":False,
        "created":now, "auth_expires":now+_AUTH_TTL, "token_hash":token_hash, "returncode":None,
        "entry_marker":marker_text.encode(), "command_started":False, "attempt":attempt,
    }
    with _LOCK:
        if job is not None:
            if not _retry_available(job) or job.get("replacement_id"):
                return _result("Request cannot be renewed. Check its status.",error=True,structured=_job_view(job))
            old_hash = job.pop("token_hash",None)
            if old_hash:_TOKEN_TO_JOB.pop(old_hash,None)
            if job["status"] == "pending_auth":
                job["status"]="cancelled"
                job["finished_at"]=now
            job["replacement_id"]=request_id
        _JOBS[request_id]=new_job
        _TOKEN_TO_JOB[token_hash]=request_id
    visible={"status":"pending_auth","profile":profile_name,"request_id":request_id,
             "auth_required":True,"expires_in_seconds":int(_AUTH_TTL),
             "expires_at_ms":int((time.time()+_AUTH_TTL)*1000),"attempt":attempt}
    hidden={"termux/sudoAuth":{"url":PUBLIC_AUTH_URL,"token":token,"command":command,
                             "request_id":request_id,"expires_in_seconds":int(_AUTH_TTL)}}
    return _result(f"{profile_name} requires sudo authentication. Use the secure password form. Do not type the password into chat.",structured=visible,meta=hidden)


def _job_view(job: dict[str, Any]) -> dict[str, Any]:
    return {
        "request_id": job["request_id"],
        "profile": job["profile"],
        "status": job["status"],
        "returncode": job.get("returncode"),
        "auth_consumed": bool(job.get("auth_consumed")),
        "retry_available": _retry_available(job) and not bool(job.get("replacement_id")),
        "command_started": bool(job.get("command_started")),
        "phase": "authorizing" if job["status"]=="running" and not job.get("command_started") else job["status"],
        "replacement_id": job.get("replacement_id"),
        "attempt": job.get("attempt",1),
        "expires_in_seconds": max(0, int(job.get("auth_expires", 0) - time.monotonic() + 0.999)) if job["status"] == "pending_auth" else 0,
        "output": _clip(_decode(job.get("output"))),
    }


def run_ssh_tool(name: str, params: dict[str, Any]) -> dict[str, Any]:
    p = params or {}

    if name == "ssh_profiles":
        profiles = _load_profiles()
        rows = []
        for n, cfg in sorted(profiles.items()):
            rows.append({
                "name": n,
                "host": cfg.get("host"),
                "user": cfg.get("user") or None,
                "port": int(cfg.get("port") or 22),
                "identity_file": cfg.get("identity_file") or None,
                "require_tty": bool(cfg.get("require_tty")),
            })
        text = "No SSH profiles configured." if not rows else "\n".join(
            f"{r['name']}: {r['user'] + '@' if r['user'] else ''}{r['host']}:{r['port']}"
            for r in rows
        )
        return _result(text, structured={"profiles": rows})

    if name == "ssh_profile_add":
        profile_name = str(p.get("name") or "").strip()
        host = str(p.get("host") or "").strip()
        if not _NAME_RE.fullmatch(profile_name):
            return _result("Invalid profile name.", error=True)
        if not host or host.startswith("-") or any(ch.isspace() for ch in host):
            return _result("Invalid host.", error=True)
        user = str(p.get("user") or "").strip()
        if user and (user.startswith("-") or not re.fullmatch(r"[A-Za-z0-9._-]+", user)):
            return _result("Invalid SSH user.", error=True)
        port = int(p.get("port") or 22)
        if not (1 <= port <= 65535):
            return _result("Invalid port.", error=True)
        identity = str(p.get("identity_file") or "").strip()
        if identity:
            full = Path(os.path.expanduser(identity))
            if not full.exists():
                return _result(f"Identity file does not exist: {full}", error=True)
        profiles = _load_profiles()
        profiles[profile_name] = {
            "host": host,
            "user": user,
            "port": port,
            "identity_file": identity,
            "require_tty": bool(p.get("require_tty", False)),
        }
        _save_profiles(profiles)
        return _result(
            f"SSH profile '{profile_name}' saved. SSH password authentication is disabled.",
            structured={"profile": profile_name, "saved": True},
        )

    if name == "ssh_profile_remove":
        profile_name = str(p.get("name") or "").strip()
        if not p.get("confirmed"):
            return _result(
                "Removing an SSH profile requires confirmed:true.",
                structured={"requires_confirmation": True},
            )
        profiles = _load_profiles()
        if profile_name not in profiles:
            return _result(f"Unknown SSH profile: {profile_name}", error=True)
        profiles.pop(profile_name)
        _save_profiles(profiles)
        return _result(
            f"SSH profile '{profile_name}' removed. SSH keys and known_hosts were untouched.",
            structured={"profile": profile_name, "removed": True},
        )

    if name == "ssh_test":
        profile_name = str(p.get("profile") or "")
        try:
            cfg = _profile(profile_name)
            timeout = max(2, min(30, int(p.get("timeout") or 8)))
            cp = _run_ssh(cfg, "printf '__TERMUX_SSH_OK__\\n'", timeout)
        except subprocess.TimeoutExpired:
            return _result("SSH test timed out.", error=True)
        except Exception as exc:
            return _result(str(exc), error=True)
        output = _decode(cp.stdout)
        ok = cp.returncode == 0 and "__TERMUX_SSH_OK__" in output
        return _result(
            output or ("SSH connection OK." if ok else f"SSH exit {cp.returncode}"),
            error=not ok,
            structured={"profile": profile_name, "ok": ok, "returncode": cp.returncode},
        )

    if name == "ssh_run":
        profile_name = str(p.get("profile") or "")
        command = str(p.get("command") or "").strip()
        if not command:
            return _result("Missing command.", error=True)
        guard = _risk_check(command, bool(p.get("confirmed")))
        if guard:
            return guard
        try:
            cfg = _profile(profile_name)
            timeout = max(1, min(300, int(p.get("timeout") or 60)))
            cp = _run_ssh(cfg, command, timeout)
        except subprocess.TimeoutExpired as exc:
            return _result(_decode(exc.stdout) + "\nSSH command timed out.", error=True)
        except Exception as exc:
            return _result(str(exc), error=True)
        output = _clip(_decode(cp.stdout))
        return _result(
            output or f"SSH command exited {cp.returncode}.",
            error=cp.returncode != 0,
            structured={
                "profile": profile_name,
                "returncode": cp.returncode,
                "output": output,
            },
        )

    if name == "ssh_sudo_start":
        profile_name = str(p.get("profile") or "")
        command = str(p.get("command") or "").strip()
        if not command:
            return _result("Missing command.", error=True)
        if re.match(r"^\s*sudo(?:\s|$)", command):
            return _result("Pass the command without a leading sudo.", error=True)
        guard = _risk_check(command, bool(p.get("confirmed")), sudo=True)
        if guard:
            return guard
        try:
            cfg = _profile(profile_name)
        except Exception as exc:
            return _result(str(exc), error=True)

        # If sudo already has a valid timestamp/NOPASSWD rule, no secret is needed.
        try:
            probe = _run_ssh(cfg, "sudo -n true", 12)
        except Exception as exc:
            return _result(f"SSH/sudo probe failed: {exc}", error=True)

        probe_text = _decode(probe.stdout)
        if probe.returncode == 0:
            try:
                cp = _run_ssh(cfg, _remote_root_command(command, noninteractive=True), 300)
            except subprocess.TimeoutExpired as exc:
                return _result(_decode(exc.stdout) + "\nRemote sudo command timed out.", error=True)
            output = _clip(_decode(cp.stdout))
            state = {
                "status": "done" if cp.returncode == 0 else "failed",
                "profile": profile_name,
                "request_id": None,
                "returncode": cp.returncode,
                "output": output,
                "auth_required": False,
            }
            return _result(
                output or f"sudo command exited {cp.returncode}; no password was required.",
                error=cp.returncode != 0,
                structured=state,
            )

        low = probe_text.lower()
        if "sudo" in low and ("not found" in low or "unknown command" in low):
            return _result(probe_text or "sudo is not available on the remote host.", error=True)

        return _prepare_sudo_form(profile_name,command,_ssh_args(cfg,tty=bool(cfg.get("require_tty"))))

    if name == "ssh_sudo_retry":
        request_id = str(p.get("request_id") or "").strip()
        if not p.get("confirmed"):
            return _result("Preparing another authorization requires confirmation.", structured={"requires_confirmation":True})
        with _LOCK:
            job = _JOBS.get(request_id)
            if not job:
                return _result("Unknown or expired sudo request.",error=True)
            if job.get("replacement_id"):
                return _result("A replacement form already exists. Check that request.",structured=_job_view(job))
            if not _retry_available(job) or not job.get("argv_prefix"):
                return _result("Cannot safely retry this operation. Check the original result.",error=True,structured=_job_view(job))
            guard = _risk_check(job["command"],True,sudo=True)
            if guard:return guard
            return _prepare_sudo_form(job["profile"],job["command"],job["argv_prefix"],
                                      attempt=job.get("attempt",1)+(1 if job["status"]=="auth_failed" else 0),job=job)

    if name == "ssh_sudo_poll":
        request_id = str(p.get("request_id") or "").strip()
        with _LOCK:
            job = _JOBS.get(request_id)
            if not job:
                return _result("Unknown or expired sudo request.", error=True)
            view = _job_view(job)
        text = (
            f"status: {view['status']}\n"
            + (view["output"] or "(no output yet)")
        )
        return _result(
            text,
            # Reading a failed operation's state is itself a successful tool call.
            structured=view,
        )

    if name == "ssh_sudo_cancel":
        request_id = str(p.get("request_id") or "").strip()
        if not p.get("confirmed"):
            return _result(
                "Cancelling this sudo request requires confirmed:true.",
                structured={"requires_confirmation": True},
            )
        with _LOCK:
            job = _JOBS.get(request_id)
            if not job:
                return _result("Unknown or expired sudo request.", error=True)
            if p.get("pending_only") and (job.get("status") != "pending_auth" or job.get("auth_consumed")):
                return _result("Request is no longer pending.", error=True, structured=_job_view(job))
            job["status"] = "cancelled"
            job["finished_at"] = time.monotonic()
            token_hash = job.pop("token_hash", None)
            if token_hash:
                _TOKEN_TO_JOB.pop(token_hash, None)
            _kill_job(job)
        return _result(
            f"Cancelled sudo request {request_id}.",
            structured={"request_id": request_id, "status": "cancelled"},
        )

    return _result(f"Unknown SSH tool: {name}", error=True)


WIDGET_HTML = r"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
  :root { color-scheme: light dark; font-family: ui-sans-serif, system-ui, -apple-system, sans-serif; }
  * { box-sizing: border-box; }
  body { margin: 0; padding: 12px; background: transparent; }
  .card { border: 1px solid color-mix(in srgb, currentColor 18%, transparent); border-radius: 14px;
          padding: 14px; max-width: 520px; background: color-mix(in srgb, Canvas 94%, transparent); }
  .row { display: flex; align-items: center; gap: 10px; }
  .icon { width: 34px; height: 34px; border-radius: 9px; display: grid; place-items: center;
          background: #101410; color: #70ff59; font-family: ui-monospace, monospace; font-weight: 800; }
  h3 { margin: 0; font-size: 15px; }
  .sub { opacity: .72; font-size: 12px; margin-top: 2px; }
  label { display: block; font-size: 12px; margin: 14px 0 6px; opacity: .8; }
  input { width: 100%; padding: 11px 12px; border-radius: 9px; border: 1px solid color-mix(in srgb, currentColor 24%, transparent);
          background: Canvas; color: CanvasText; font: inherit; }
  button { margin-top: 10px; width: 100%; padding: 10px 12px; border: 0; border-radius: 9px;
           background: #34a853; color: white; font-weight: 650; cursor: pointer; }
  [hidden] { display: none !important; }
  button:disabled { opacity: .55; cursor: default; }
  .status { margin-top: 10px; font-size: 12px; white-space: pre-wrap; }
  .safe { margin-top: 10px; font-size: 11px; opacity: .65; line-height: 1.4; }
  .ok { color: #34a853; }
  .err { color: #e55757; }
  pre { font-size: 11px; overflow: auto; max-height: 180px; white-space: pre-wrap; }
</style>
</head>
<body>
<div class="card">
  <div class="row">
    <div class="icon">&gt;_</div>
    <div><h3>Secure sudo authentication</h3><div class="sub" id="subtitle">Waiting for request metadata…</div></div>
  </div>
  <div id="formwrap">
    <label for="pw">sudo password</label>
    <input id="pw" type="password" autocomplete="current-password" spellcheck="false">
    <button id="submit">Authorize once</button>
    <div class="sub" id="countdown" role="status"></div>
    <div class="safe">The password is sent directly to the one-time Termux endpoint over HTTPS.
    It is not passed as an MCP tool argument and is not added to the chat.</div>
  </div>
  <div class="status" id="status"></div>
  <pre id="output"></pre>
  <button id="check" type="button" style="background:#475569">Check request status</button>
  <button id="renew" type="button" hidden>Request a new form</button>
</div>
<script>
(function () {
  const $ = id => document.getElementById(id);
  const api = () => window.openai || {};
  let auth = null, requestId = null, busy = false, consumed = false;
  let deadline = 0, closed = false, state = "unknown", polled = false;
  let mayRenew = false, checking = false;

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

  function render() {
    const seconds = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
    const valid = !!auth && !closed && !consumed && seconds > 0;
    $("submit").disabled = busy || !valid;
    $("pw").disabled = busy || !valid;
    $("countdown").textContent = valid
      ? "Form expires in " + Math.floor(seconds/60) + ":" + String(seconds%60).padStart(2,"0")
      : (consumed ? "One-time authorization already submitted." : "Check the request status.");
    $("renew").hidden = !mayRenew || consumed || busy;
    $("check").disabled = checking || !requestId;
  }

  function setStatus(message, kind = "") {
    $("status").textContent = message;
    $("status").className = "status " + kind;
  }

  function outputState() {
    const out = api().toolOutput || {};
    const candidate = findAuth(api().toolResponseMetadata || {});
    const rid = out.request_id || (candidate && candidate.request_id);
    if (rid && !requestId) {
      requestId = rid;
      deadline = Number(out.expires_at_ms) || Date.now() + 1000 * Number(out.expires_in_seconds || 0);
    }
    if (out.auth_required === false) {
      closed = true;
      $("formwrap").hidden = true;
      setStatus("No password was required.", "ok");
      $("output").textContent = out.output || "";
    }
    if (candidate && candidate.request_id === requestId && !consumed && !closed) {
      // Do not restore a consumed token from an old host metadata event.
      auth = {url: candidate.url, token: candidate.token, request_id: requestId};
      $("subtitle").textContent = (out.profile || "SSH host") + " · password requested";
    }
    render();
    if (requestId && !polled && typeof api().callTool === "function") {
      polled = true;
      void pollResult();
    }
  }

  async function pollResult() {
    if (!requestId || checking || typeof api().callTool !== "function") return;
    checking = true;
    render();
    try {
      const res = await api().callTool("ssh_sudo_poll", {request_id: requestId});
      const sc = res && res.structuredContent;
      if (!sc || sc.request_id !== requestId) {
        setStatus("Status unavailable. Ask ChatGPT to verify the original request.", "err");
        return;
      }
      state = sc.status;
      if (sc.auth_consumed) consumed = true;
      if (state === "pending_auth" && !closed && !consumed) {
        deadline = Date.now() + 1000 * Number(sc.expires_in_seconds || 0);
      } else {
        closed = true;
        auth = null;
        $("pw").value = "";
      }
      mayRenew = !consumed && ["expired", "failed", "cancelled"].includes(state);
      $("output").textContent = sc.output || "";
      setStatus("Status: " + state, state === "done" || state === "running" ? "ok" :
        ["expired","failed","cancelled"].includes(state) ? "err" : "");
      if (consumed) $("formwrap").hidden = true;
    } catch (_) {
      setStatus("Could not check status. Do not retry an uncertain authorization.", "err");
    } finally {
      checking = false;
      render();
    }
  }

  async function submit() {
    if (busy || closed || consumed || !auth || Date.now() >= deadline) return;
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
        referrerPolicy: "no-referrer"
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || !data.ok) {
        closed = true;
        auth = null;
        setStatus("Authorization unavailable. Checking the original request.", "err");
        await pollResult();
        return;
      }
      consumed = true;
      closed = true;
      auth = null;
      $("formwrap").hidden = true;
      setStatus("Password delivered. Checking command status…", "ok");
      await pollResult();
      if (typeof api().sendFollowUpMessage === "function") {
        await api().sendFollowUpMessage({
          prompt: "Secure sudo authentication completed for SSH request " + requestId +
            ". Continue by checking ssh_sudo_poll. Do not ask me for the password.",
          scrollToBottom: true
        });
      }
    } catch (_) {
      // A transport failure can mean the server consumed the token already.
      // Never submit the same secret again automatically.
      closed = true;
      auth = null;
      setStatus("Delivery status uncertain. Check the original request.", "err");
      await pollResult();
    } finally {
      busy = false;
      render();
    }
  }

  $("submit").addEventListener("click", submit);
  $("pw").addEventListener("keydown", e => { if (e.key === "Enter") submit(); });
  $("check").addEventListener("click", pollResult);
  $("renew").addEventListener("click", async () => {
    if (!mayRenew || consumed || !requestId || typeof api().sendFollowUpMessage !== "function") return;
    $("renew").disabled = true;
    await api().sendFollowUpMessage({
      prompt: "Please verify SSH sudo request " + requestId +
        " and, only if authorization was never consumed and the command did not run, issue a fresh form for the same approved operation. Do not replay an executed command.",
      scrollToBottom: true
    });
  });
  setInterval(() => {
    if (!closed && auth && Date.now() >= deadline) {
      closed = true; auth = null;
      setStatus("Form expired. Check whether the original command ran.", "err");
      void pollResult();
    }
    render();
  }, 1000);
  outputState();
  let attempts = 0;
  const initTimer = setInterval(() => {
    outputState();
    if (auth || closed || ++attempts > 50) clearInterval(initTimer);
  }, 200);
  window.addEventListener("openai:set_globals", outputState);
})();
</script>
</body>
</html>"""


def list_ssh_resources() -> dict[str, Any]:
    return {
        "resources": [{
            "uri": SUDO_UI_URI,
            "name": "Termux secure sudo authentication",
            "description": "Inline password form that sends sudo credentials directly to Termux.",
            "mimeType": "text/html;profile=mcp-app",
        }]
    }


def read_ssh_resource(uri: str) -> dict[str, Any]:
    if uri not in {SUDO_UI_URI, SUDO_UI_V8_URI, SUDO_UI_V7_URI, SUDO_UI_V6_URI, SUDO_UI_V5_URI, SUDO_UI_V4_URI, SUDO_UI_V3_URI, SUDO_UI_V2_URI, SUDO_UI_LEGACY_URI}:
        raise KeyError(uri)
    return {
        "contents": [{
            "uri": uri,
            "mimeType": "text/html;profile=mcp-app",
            "text": Path(__file__).with_name({SUDO_UI_URI:"sudo-v9.html",SUDO_UI_V8_URI:"sudo-v8.html",SUDO_UI_V7_URI:"sudo-v7.html",SUDO_UI_V6_URI:"sudo-v6.html",SUDO_UI_V5_URI:"sudo-v5.html",SUDO_UI_V4_URI:"sudo-v4.html",SUDO_UI_V3_URI:"sudo-v3.html"}[uri]).read_text(encoding="utf-8") if uri in {SUDO_UI_URI, SUDO_UI_V8_URI, SUDO_UI_V7_URI, SUDO_UI_V6_URI, SUDO_UI_V5_URI, SUDO_UI_V4_URI, SUDO_UI_V3_URI} else WIDGET_HTML,
            "_meta": {
                "ui": {
                    "prefersBorder": uri not in {SUDO_UI_URI, SUDO_UI_V8_URI, SUDO_UI_V7_URI, SUDO_UI_V6_URI, SUDO_UI_V5_URI, SUDO_UI_V4_URI, SUDO_UI_V3_URI},
                    "csp": {
                        "connectDomains": ["https://tmcp.example.invalid"],
                        "resourceDomains": [],
                    },
                },
                "openai/widgetDescription": (
                    "Secure one-time sudo password form. Passwords are posted directly "
                    "to Termux and are not sent through MCP tool arguments."
                ),
                "openai/widgetPrefersBorder": uri not in {SUDO_UI_URI, SUDO_UI_V8_URI, SUDO_UI_V7_URI, SUDO_UI_V6_URI, SUDO_UI_V5_URI, SUDO_UI_V4_URI, SUDO_UI_V3_URI},
                "openai/widgetCSP": {
                    "connect_domains": ["https://tmcp.example.invalid"],
                    "resource_domains": [],
                },
            },
        }]
    }

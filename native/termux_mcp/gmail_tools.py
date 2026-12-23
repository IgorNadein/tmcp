"""Gmail MCP tools backed by the local multi-account Gmail API server.

OAuth/account setup is intentionally handled by the human-facing
`chatgpt-gmail` command because the OAuth callback listener must remain in one
process until the browser returns. Operational tools are stateless and can be
proxied one call at a time; account registry and refresh tokens persist on disk.
"""
from __future__ import annotations

import json
import os
import select
import subprocess
import time
from pathlib import Path
from typing import Any

HOME = Path.home()
SCHEMA_FILE = HOME / ".local" / "lib" / "termux-mcp" / "gmail_mcp_tools.json"
COMMAND = "chatgpt-gmail"

# Account/setup operations need a long-lived browser callback process or are
# better done explicitly by the user in a terminal. Do not expose them through
# the one-shot proxy.
_EXCLUDED = frozenset({
    "gmail_setup_status",
    "gmail_configure_oauth_client",
    "gmail_connect_account",
    "gmail_connection_status",
    "gmail_disconnect_account",
})

def _load_defs() -> list[dict[str, Any]]:
    try:
        raw = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []
    out: list[dict[str, Any]] = []
    for tool in raw:
        name = tool.get("name")
        if not isinstance(name, str) or name in _EXCLUDED:
            continue
        out.append({
            "name": name,
            "description": tool.get("description", ""),
            "inputSchema": tool.get(
                "inputSchema", {"type": "object", "properties": {}}
            ),
        })
    return out

GMAIL_TOOL_DEFS = _load_defs()
GMAIL_TOOLS = frozenset(d["name"] for d in GMAIL_TOOL_DEFS)

def _read_response(
    proc: subprocess.Popen[str], request_id: int, deadline: float
) -> dict[str, Any]:
    assert proc.stdout is not None
    while time.monotonic() < deadline:
        timeout = max(0.0, min(0.5, deadline - time.monotonic()))
        ready, _, _ = select.select([proc.stdout], [], [], timeout)
        if not ready:
            continue
        line = proc.stdout.readline()
        if not line:
            break
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if msg.get("id") == request_id:
            return msg
    raise TimeoutError(f"Gmail MCP request {request_id} timed out")

def _send(proc: subprocess.Popen[str], payload: dict[str, Any]) -> None:
    assert proc.stdin is not None
    proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
    proc.stdin.flush()

def _invoke_mcp(name: str, params: dict[str, Any]) -> dict[str, Any]:
    env = os.environ.copy()
    # Wrapper sets these too, but explicit values make persistence semantics
    # independent of caller environment.
    env.setdefault("GMAIL_MCP_HOME", str(HOME / ".config" / "chatgpt-gmail"))
    env.setdefault("GMAIL_MCP_FORCE_FILE_STORE", "1")
    env.setdefault("GMAIL_MCP_CONFIRM_MODE", "inline")

    try:
        proc = subprocess.Popen(
            [COMMAND, "serve"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            env=env,
        )
    except Exception as exc:
        return {"text": f"Could not start Gmail MCP: {exc}", "is_error": True}

    try:
        deadline = time.monotonic() + 45.0
        _send(proc, {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "termux-native-mcp", "version": "1"},
            },
        })
        init = _read_response(proc, 1, deadline)
        if "error" in init:
            return {
                "text": json.dumps(init["error"], ensure_ascii=False),
                "is_error": True,
            }
        _send(proc, {
            "jsonrpc": "2.0",
            "method": "notifications/initialized",
            "params": {},
        })
        _send(proc, {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": name, "arguments": params or {}},
        })
        msg = _read_response(proc, 2, deadline)
        if "error" in msg:
            return {
                "text": json.dumps(msg["error"], ensure_ascii=False),
                "is_error": True,
            }

        result = msg.get("result") or {}
        parts = []
        for item in result.get("content") or []:
            if item.get("type") == "text":
                parts.append(str(item.get("text", "")))
            else:
                parts.append(json.dumps(item, ensure_ascii=False))
        text = "\n".join(p for p in parts if p)
        if not text:
            text = json.dumps(result, ensure_ascii=False, indent=2)
        return {"text": text, "is_error": bool(result.get("isError"))}
    except TimeoutError as exc:
        return {"text": str(exc), "is_error": True}
    except Exception as exc:
        return {"text": f"Gmail MCP bridge failed: {exc}", "is_error": True}
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=2)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

def run_gmail_tool(name: str, params: dict) -> dict:
    if name not in GMAIL_TOOLS:
        return {"text": f"Unknown Gmail tool: {name}", "is_error": True}
    return _invoke_mcp(name, params or {})

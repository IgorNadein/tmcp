# Command monitor v1

Use job_start for new long-running, non-interactive foreground commands.
Provide a unique request_id for every intentional launch. The initial result
opens an MCP App; job_open reopens a known job, job_poll only reads status,
and job_list lists active and recently completed jobs.

## Interface

The same shared theme and compact visual conventions as Sudo. No estimated
percentage or progress bar. Displays target, elapsed time, actual exit code,
command preview (five lines) and output preview (eight lines). Both previews
can expand; the whole monitor can collapse. While the app is mounted it
automatically polls every two seconds, with backoff on failed reads.
Closing the UI does not intentionally cancel the job. Continue sends an
explicit user-initiated chat message referring to the original job ID.
The widget cannot launch commands or send stdin. It never retries a command.

## Execution

Local commands reuse command preparation, risk checks and best-effort
snapshots with the chosen local cwd. Configured SSH profiles reuse key-only
authentication and host-key checking, using a non-PTY channel. Privileged
commands should use the existing secure sudo tool; interactive programs
should use terminal_open. Existing tool filters still gate underlying
execution. Existing run, SSH, tmux and sudo paths remain available.

The process exit code determines completion, not the command's printed text.
SSH exit 255 or a lost transport is uncertain, not a success or permission to
replay. A process that exits while descendants retain its output pipe also
has an uncertain result. Logs retain only the latest 48 KiB. No command
cancellation is exposed by this widget in v1.

## Scope and limitations

Registry in the native MCP process: up to four concurrent launches and
64 retained jobs; completed jobs expire after 24 hours. An identical request_id
is deduplicated within that registry and retention period. After restart or
expiry, always verify an old operation before another execution. Existing
legacy tmux sessions and previously launched untracked commands cannot be
automatically attached to this monitor. Foreground commands only; an external
daemon or detached process is not tracked. The existing deployment is
single-user; this is not multi-tenant isolation or a shell sandbox.
No credentials should be placed in command arguments or output.

The client refreshes while the widget is active, not as a guaranteed
background notification service. On reopening, job_open can recover the
latest retained state while the original server registry still exists.

## Verification

- 17 native tests passed (9 Files tests, 8 job tests).
- 3 shared JS tests passed.
- Rebuilt all four resources; existing Terminal, Sudo, and Files unchanged.
- Exact Jobs template and shared stylesheet verified in Chromium at 340px
  using a synthetic MCP bridge: previews, collapse, automatic polling,
  transient error, successful exit, one explicit Continue handoff, no replay.
- SSH argument handling and unknown exit state tested using simulated SSH.
  Real SSH, the full MCP host handshake, and actual Android chat UI still
  need live verification after activation.

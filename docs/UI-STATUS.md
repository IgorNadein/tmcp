# Shared operation status styling

All four current MCP Apps use the common .status rules in
ui/src/shared/styles.css, including the shadow-root Sudo panel in Terminal.
The status is a 13px, medium-weight line with a 7px circular marker. The
semantic data-tone attribute controls the color. Fallback colors are
adapted to light/dark mode; host theme variables take precedence.

- Running / Authorizing / Loading: neutral foreground.
- Completed: success green.
- Failed / incorrect password: error red.
- Confirmation / timeout / uncertain delivery: warning amber.
- Cancelled / closed: muted foreground.

Completion uses the same label, Completed, where the execution result is
known. Sending input into an interactive terminal is not treated as command
completion. File-manager messages continue to show operation-specific details.
An uncertain result must never be treated as a successful operation.

Current resource versions: Sudo v9, Terminal v8, Jobs v2, Files v2.
Previous resource URIs retain their exact prior content and metadata.
No changes to the authentication transport, process execution or file
operations are introduced in this styling release.

Validation: 17 Python tests, 3 shared JS tests and 10 isolated Chromium
MCP Apps host fixtures passed. Old 17 resource payloads and metadata
matched the installed release. All 104 tools are retained.
Live Android rendering still needs a check after activation.

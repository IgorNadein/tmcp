# TMCP UI

Independent source tree for MCP Apps. Each app owns its presentation and
operations; shared modules supply the MCP Apps SDK adapter, legacy ChatGPT
compatibility, host-aware styling and a 15-second UI response deadline.

## Build and test

```sh
npm ci
npm test
npm run build
```

For the first migration, the existing pinned dependencies may be reused with
`TMCP_UI_NODE_MODULES`. Outputs are self-contained HTML resources in `dist/`.
No runtime CDN dependency.

## Safety and lifecycle

A UI timeout means the outcome is uncertain, not that the server cancelled
the command. Never automatically repeat a mutation or a password submission.
Read status/output for the original operation. Long commands may outlive
the UI wait. For SSH sudo the existing private HTTPS path is retained.
Secrets must never be supplied to MCP tool arguments or chat.

Older resource versions remain readable during client cache refreshes.
The UI is separate from authentication policy and the SSH/PTY implementation.

# TMCP

A portable, self-hosted MCP stack for Android/Termux. It combines a native Python MCP server, an OAuth proxy written in Go, and an optional Cloudflare tunnel managed by the deployment owner.

**Status:** headless pilot; tested locally on Android/Termux. Not yet validated end-to-end on a second phone or all MCP clients.

## Installation

Read [PORTABLE.md](PORTABLE.md). Never share account-level Cloudflare credentials or OAuth data. The device owner chooses their own password and controls authorization.

## Source
- `native/`: modified Termux-MCP 0.11.4 source, GNU AGPL v3; [license](native/LICENSE), [provenance](native/PROVENANCE.md).
- `auth-proxy/`: modified MCP Auth Proxy, MIT; [license](auth-proxy/LICENSE), [provenance](docs/AUTH-PROXY.md).
- `ui/`: versioned MCP App sources.
- `cli/portable-tmcp`: headless pilot service manager.

The legacy deployment-specific CLI is not distributed. Full X11/Chromium provisioning and seamless upgrades are not included in this pilot.

Authorized MCP clients can perform actions with the Termux app's permissions. Only authorize clients you trust.

## Licensing

See [LICENSES.md](LICENSES.md) for component licenses, provenance and outstanding distribution review. TMCP is not distributed under one blanket license.

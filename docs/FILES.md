# Files v1

Local file manager MCP App. Open via file_manager_open. Built from
ui/src/files/template.html with the existing pinned shared UI bridge.

## Scope

Visible home-relative directories and regular files; 10 entries per page;
case-insensitive name filtering; UTF-8 preview capped at 24 KiB.
Links and special files cannot be opened or mutated. Hidden entries,
storage links, and the recovery area are excluded. This restriction is
specific to Files, not a sandbox for other MCP tools.

Mutations require explicit confirmation. Create folders, rename/move files
and folders within the same filesystem, copy regular files up to 8 MiB.
Atomic Linux renameat2 RENAME_NOREPLACE prevents overwrites; unsupported
platforms fail closed. Directory traversal uses no-follow directory handles.
Entry stamps reject stale selections, but concurrent external changes are
not a complete filesystem transaction. Copies are content copies, not
full metadata-preserving clones.

Trash moves an entry to ~/termuxGPT/trash/fm-<id>/item and records its
original home-relative path in restore.json. Manual recovery is possible;
no permanent deletion or automatic pruning is introduced by Files.
Restore UI, recursive copy, shared Android storage, SSH file management,
binary preview, file editing and chat upload/download integration are
future work. Copy/move destinations are currently typed as relative paths.

## Verification

- Nine native tests passed on temporary test files.
- MCP dispatch/resource smoke check: 100 tools, structured listing/preview.
- Three shared JS unit tests passed.
- Exact UI template tested in Chromium at 340px using a mock tool bridge:
  paging, filter, folder navigation, selection, inert text preview,
  cancellation, confirmed rename, refresh and no horizontal overflow.
- Full MCP Apps host browser fixture is in ui/tests/test-files.js.
  It could not complete on the current device: Kali SSH was unavailable
  and native Chromium CDP timed out. Live Android UI remains unverified.
- Terminal v7 and Sudo v8 build hashes unchanged.

## Build

From repository root:
    PYTHONPATH=native python -m unittest discover -s native/tests -v
    cd ui
    npm ci
    npm test
    npm run build

The existing release resources are kept in native/termux_mcp/. New changes
must be built and verified before deployment. No new UI dependencies.

#!/usr/bin/env bash
set -euo pipefail
umask 077
: "${PREFIX:?Run in Termux}"
root="$(cd "$(dirname "$0")" && pwd)"
base="$HOME/.local/share/tmcp"
conf="$HOME/.config/tmcp"
bin="$PREFIX/bin/tmcp"
if [ -e "$base" ] || [ -e "$conf" ] || [ -e "$bin" ]; then
  echo "Fresh installation only; existing TMCP was not changed." >&2; exit 1
fi
read -r -p 'Public hostname (without https://): ' host
read -r -p 'Tunnel UUID: ' uuid
read -r -p 'Path to the dedicated tunnel credentials JSON: ' credential
[[ "$host" =~ ^[a-zA-Z0-9]([a-zA-Z0-9.-]*[a-zA-Z0-9])?$ && "$host" == *.* && "$host" != *..* ]] || { echo "Invalid hostname"; exit 1; }
[[ "$uuid" =~ ^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$ ]] || { echo "Invalid UUID"; exit 1; }
[ -f "$credential" ] || { echo "Credentials file missing"; exit 1; }
pkg install -y python golang cloudflared curl
python - "$credential" "$uuid" <<'PY'
import json,sys
try:
    data=json.load(open(sys.argv[1]))
    assert data['TunnelID']==sys.argv[2] and data['TunnelSecret'] and data['AccountTag']
except Exception:
    raise SystemExit("Invalid credentials or mismatched tunnel")
PY
mkdir -p "$base/native" "$conf"
chmod 700 "$base" "$conf"
cp -R "$root/native/termux_mcp" "$base/native/"
cp "$root/native/launch.py" "$base/native/"
python - "$base/native" "$host" <<'PY'
import pathlib,sys
for p in pathlib.Path(sys.argv[1]).rglob('*'):
    if p.is_file() and p.suffix in ('.py','.html','.js'):
        s=p.read_text()
        if 'tmcp.example.invalid' in s:
            p.write_text(s.replace('tmcp.example.invalid',sys.argv[2]))
PY
(cd "$root/auth-proxy" && go build -o "$base/mcp-auth-proxy" .)
install -m 600 "$credential" "$conf/tunnel.json"
printf '%s\n' "$host" > "$conf/hostname"
printf 'tunnel: %s\ncredentials-file: "%s"\ningress:\n  - hostname: %s\n    service: http://127.0.0.1:8082\n  - service: http_status:404\n' "$uuid" "$conf/tunnel.json" "$host" > "$conf/tunnel.yml"
printf '{"enabled":false,"password_hash":""}\n' > "$conf/auth-policy.json"
python -c 'import secrets; print(secrets.token_urlsafe(32))' > "$conf/native-token"
{ printf '#!%s/bin/bash\n' "$PREFIX"; tail -n +2 "$root/cli/portable-tmcp"; } > "$bin"
chmod 700 "$bin"
echo "Installed. Run tmcp --auth-password, then tmcp."

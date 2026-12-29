#!/bin/bash
set -eu
umask 077
cd "$(dirname "$0")"
root="$HOME/.local/share/mailaudit"
mkdir -p "$root"
if [[ ! -f "$root/credentials.json" ]]; then
    if [[ ! -f "$HOME/Downloads/credentials.json" ]]; then
        python3 MailAudit-0.5.py --setup
        exit 1
    fi
    install -m 600 "$HOME/Downloads/credentials.json" "$root/credentials.json"
fi
if [[ ! -x "$root/venv/bin/python" ]] || ! "$root/venv/bin/python" -m pip --version >/dev/null 2>&1; then
    python3 -m venv "$root/venv" || { echo "Install python3-venv and rerun."; exit 1; }
fi
py="$root/venv/bin/python"
if ! "$py" -c 'import google_auth_oauthlib' 2>/dev/null; then
    "$py" -m pip install 'google-auth-oauthlib>=1.2,<2'
fi
exec "$py" MailAudit-0.5.py --account ask "$@"

#!/bin/bash
set -eu
umask 077
py="$HOME/.local/share/mailaudit/venv/bin/python"
if ! test -x "$py"; then py=python3; fi
exec "$py" -u "$(dirname "$0")/Files.py" "$@"

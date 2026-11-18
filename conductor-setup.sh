#!/bin/zsh
# Runs in each new Conductor workspace: bring in secrets and set up Python.
set -e
[ -f "$CONDUCTOR_ROOT_PATH/.env" ] && cp "$CONDUCTOR_ROOT_PATH/.env" .env
python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt

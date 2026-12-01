#!/usr/bin/env bash
# Start the Real-Time Document Assistant and open the dashboard (http://127.0.0.1:8765).
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  echo "Not installed yet: see README.md (Installation)." >&2
  exit 1
fi
if [ ! -f frontend/.output/public/index.html ]; then
  echo "Building the dashboard (once)..."
  (cd frontend && npm install --no-fund --no-audit && npm run generate)
fi
PORT="${RTDA_PORT:-8765}"
.venv/bin/python -m rtda &
SERVER=$!
trap 'kill $SERVER 2>/dev/null' INT TERM
for _ in $(seq 1 90); do
  if curl -s -o /dev/null "http://127.0.0.1:${PORT}/api/health"; then
    xdg-open "http://127.0.0.1:${PORT}" >/dev/null 2>&1 || true
    break
  fi
  sleep 1
done
wait $SERVER

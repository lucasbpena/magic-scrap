#!/usr/bin/env bash
# Start the deckbuilder: FastAPI backend + Vite/React frontend. Ctrl+C stops both.
#   app/start.sh            # http://127.0.0.1:5173
#   BACKEND_PORT=9000 FRONTEND_PORT=3000 app/start.sh
#   app/start.sh --sync     # refresh the Scryfall card database first
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$APP_DIR")"
export BACKEND_PORT="${BACKEND_PORT:-8765}"
export FRONTEND_PORT="${FRONTEND_PORT:-5173}"

command -v uv >/dev/null || { echo "uv is required: https://docs.astral.sh/uv/" >&2; exit 1; }
command -v npm >/dev/null || { echo "Node.js/npm is required" >&2; exit 1; }

# Something already listening on 127.0.0.1:<port>?
port_busy() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }

if port_busy "$BACKEND_PORT" || port_busy "$FRONTEND_PORT"; then
  if command -v curl >/dev/null && curl -sf -m 2 "http://127.0.0.1:${FRONTEND_PORT}/api/status" >/dev/null; then
    echo "The deckbuilder is already running: http://127.0.0.1:${FRONTEND_PORT}"
    echo "Stop it with Ctrl+C in the terminal that started it (or: pkill -f 'uvicorn app.backend.server'; pkill -f 'node_modules/.bin/vite')."
    exit 0
  fi
  for port in "$BACKEND_PORT" "$FRONTEND_PORT"; do
    if port_busy "$port"; then
      owner="$(ss -Hltnp "sport = :$port" 2>/dev/null | grep -o 'users:(([^)]*))' | head -1)"
      echo "Port $port is already in use${owner:+ by $owner}." >&2
    fi
  done
  echo "Stop that process, or pick free ports: BACKEND_PORT=8766 FRONTEND_PORT=5174 app/start.sh" >&2
  exit 1
fi

cd "$ROOT"
if [[ "${1:-}" == "--sync" ]] || [[ ! -f data/scryfall.sqlite ]]; then
  echo "==> Syncing the Scryfall card database (Oracle Cards bulk, symbols, role tags)"
  uv run _shared/scryfall.py sync || echo "Sync failed; the app will fall back to online Scryfall search." >&2
fi

if [[ ! -d "$APP_DIR/frontend/node_modules" ]]; then
  echo "==> Installing frontend dependencies"
  (cd "$APP_DIR/frontend" && npm install --no-fund --no-audit)
fi

cleanup() {
  trap - INT TERM EXIT
  echo
  echo "==> Stopping"
  kill $(jobs -p) 2>/dev/null || true
  wait 2>/dev/null || true
}
trap cleanup INT TERM EXIT

echo "==> Backend  http://127.0.0.1:${BACKEND_PORT}/api/status"
uv run --group app uvicorn app.backend.server:app \
  --host 127.0.0.1 --port "$BACKEND_PORT" \
  --reload --reload-dir app/backend --reload-dir _shared --log-level warning &

echo "==> Frontend http://127.0.0.1:${FRONTEND_PORT}"
(cd "$APP_DIR/frontend" && exec ./node_modules/.bin/vite --clearScreen false) &

# Exit (and stop the other one) as soon as either process dies.
wait -n

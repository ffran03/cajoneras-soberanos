#!/usr/bin/env bash
# Instala dependencias (la primera vez), compila el frontend y levanta la app.
#   ./iniciar.sh         solo en esta compu:            http://localhost:8000
#   ./iniciar.sh --red   también desde otras compus de la misma red
set -euo pipefail
HOST="127.0.0.1"
[ "${1:-}" = "--red" ] && HOST="0.0.0.0"
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT/backend"
PY="python3"; command -v python3 >/dev/null || PY="python"
if [ ! -d .venv ]; then
  $PY -m venv .venv
  VPY=".venv/bin/python"; [ -x "$VPY" ] || VPY=".venv/Scripts/python"
  "$VPY" -m pip install --upgrade pip
  "$VPY" -m pip install -r requirements.txt
fi
VPY=".venv/bin/python"; [ -x "$VPY" ] || VPY=".venv/Scripts/python"
[ -f .env ] || cp .env.example .env
cd "$ROOT/frontend"
[ -d node_modules ] || npm install
npm run build
cd "$ROOT/backend"
echo "App en http://localhost:8000  (Ctrl+C para detener)"
if [ "$HOST" = "0.0.0.0" ]; then
  echo "Desde otra compu de la misma red: http://<IP de esta compu>:8000"
fi
exec "$VPY" -m uvicorn app.main:app --host "$HOST" --port 8000

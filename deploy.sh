#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HOST="${LIVEFILE_HOST:-}"
PORT="${LIVEFILE_PORT:-5191}"
PUBLIC_URL="${LIVEFILE_PUBLIC_URL:-}"
STATE_DIR="${LIVEFILE_STATE_DIR:-$HOME/.local/state/lan-document-delivery}"
PYTHON_BIN="${PYTHON_BIN:-python3.10}"
FOREGROUND=0
STOP=0
STATUS=0
SKILLS=0
NO_INSTALL=0
PIDFILE="$STATE_DIR/server.pid"
LOGFILE="$STATE_DIR/server.log"
DB="$STATE_DIR/hub.sqlite3"

usage() {
  cat <<'EOF'
Usage: ./deploy.sh [options]

Options:
  --host HOST        Bind address. Required unless LIVEFILE_HOST is set.
  --port PORT        TCP port. Default: 5191.
  --foreground       Run in foreground instead of nohup background.
  --skills           Install skills symlinks for OpenCode, Qoder, Claude, Copilot, Agents, Cline.
  --no-install       Skip venv / pip install.
  --stop             Stop the process recorded in server.pid.
  --status           Print process and HTTP status.
  -h, --help         Show this help.

Environment:
  LIVEFILE_HOST, LIVEFILE_PORT, LIVEFILE_PUBLIC_URL, LIVEFILE_STATE_DIR, PYTHON_BIN
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --host)
      HOST="${2:?--host needs a value}"; shift 2 ;;
    --port)
      PORT="${2:?--port needs a value}"; shift 2 ;;
    --foreground)
      FOREGROUND=1; shift ;;
    --skills)
      SKILLS=1; shift ;;
    --no-install)
      NO_INSTALL=1; shift ;;
    --stop)
      STOP=1; shift ;;
    --status)
      STATUS=1; shift ;;
    -h|--help)
      usage; exit 0 ;;
    *)
      echo "unknown option: $1" >&2
      usage >&2
      exit 2 ;;
  esac
done

if [[ "$STOP" == "1" ]]; then
  if [[ -f "$PIDFILE" ]]; then
    pid="$(cat "$PIDFILE" 2>/dev/null || true)"
    if [[ -n "${pid:-}" ]] && kill -0 "$pid" 2>/dev/null; then
      kill "$pid"
      for _ in $(seq 1 30); do
        kill -0 "$pid" 2>/dev/null || break
        sleep 0.2
      done
      echo "stopped pid $pid"
    else
      echo "no running pid in $PIDFILE"
    fi
    rm -f "$PIDFILE"
  else
    echo "no pidfile: $PIDFILE"
  fi
  exit 0
fi

if [[ "$STATUS" == "1" ]]; then
  if [[ -f "$PIDFILE" ]] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
    echo "process: running (pid $(cat "$PIDFILE"))"
  else
    echo "process: stopped"
  fi
  if command -v curl >/dev/null 2>&1; then
    code="$(curl -s -o /dev/null -w '%{http_code}' "${PUBLIC_URL:-http://${HOST:-127.0.0.1}:$PORT}/" || true)"
    echo "http: $code"
  else
    echo "http: curl not installed"
  fi
  exit 0
fi

if [[ -z "$HOST" ]]; then
  HOST="$(hostname -I 2>/dev/null | awk '{print $1}')"
fi
if [[ -z "$HOST" ]]; then
  echo "error: cannot detect a LAN address; pass --host" >&2
  exit 2
fi
if [[ "$HOST" == "0.0.0.0" ]]; then
  echo "error: bind a specific LAN interface, not 0.0.0.0" >&2
  exit 2
fi

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "error: $PYTHON_BIN not found; install Python 3.10 or set PYTHON_BIN" >&2
  exit 2
fi

mkdir -p "$STATE_DIR"

if [[ "$NO_INSTALL" != "1" ]]; then
  if [[ ! -x "$ROOT/.venv/bin/pip" ]]; then
    rm -rf "$ROOT/.venv"
    if command -v virtualenv >/dev/null 2>&1; then
      virtualenv -p "$PYTHON_BIN" "$ROOT/.venv"
    else
      "$PYTHON_BIN" -m venv "$ROOT/.venv"
    fi
  fi
  "$ROOT/.venv/bin/python" -m pip install --upgrade pip >/dev/null
  if [[ -f "$ROOT/requirements.lock.txt" ]]; then
    "$ROOT/.venv/bin/pip" install -r "$ROOT/requirements.lock.txt"
  else
    "$ROOT/.venv/bin/pip" install -r "$ROOT/requirements.txt"
  fi
fi

if [[ ! -x "$ROOT/.venv/bin/python" ]]; then
  echo "error: .venv is missing; rerun without --no-install" >&2
  exit 2
fi

if [[ "$SKILLS" == "1" ]]; then
  "$ROOT/install-skills.sh" --all
fi

if [[ -f "$PIDFILE" ]]; then
  oldpid="$(cat "$PIDFILE" 2>/dev/null || true)"
  if [[ -n "${oldpid:-}" ]] && kill -0 "$oldpid" 2>/dev/null; then
    echo "error: already running (pid $oldpid). Use --stop first." >&2
    exit 1
  fi
  rm -f "$PIDFILE"
fi

if command -v ss >/dev/null 2>&1 && ss -ltn "sport = :$PORT" 2>/dev/null | grep -q LISTEN; then
  echo "error: port $PORT is already in use" >&2
  exit 1
fi

CMD=("$ROOT/.venv/bin/python" "$ROOT/server.py" --db "$DB" serve --host "$HOST" --port "$PORT")
[[ -n "$PUBLIC_URL" ]] && CMD+=(--public-url "$PUBLIC_URL")

if [[ "$FOREGROUND" == "1" ]]; then
  echo "serving ${PUBLIC_URL:-http://$HOST:$PORT/} (foreground)"
  exec "${CMD[@]}"
fi

nohup "${CMD[@]}" >>"$LOGFILE" 2>&1 &
pid=$!
echo "$pid" >"$PIDFILE"

for _ in $(seq 1 30); do
  if ! kill -0 "$pid" 2>/dev/null; then
    echo "error: server exited; last log lines:" >&2
    tail -30 "$LOGFILE" >&2 || true
    rm -f "$PIDFILE"
    exit 1
  fi
  if command -v curl >/dev/null 2>&1 && curl -sf "http://$HOST:$PORT/" >/dev/null 2>&1; then
    echo "livefile running: ${PUBLIC_URL:-http://$HOST:$PORT/}"
    echo "pid: $pid"
    echo "log: $LOGFILE"
    exit 0
  fi
  sleep 0.3
done

echo "started pid $pid, but HTTP check did not pass yet" >&2
echo "log: $LOGFILE" >&2
exit 1


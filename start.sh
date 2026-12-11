#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-18092}"

cd "$DIR"
exec python3 -u server.py --host "$HOST" --port "$PORT" "$@"

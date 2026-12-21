#!/usr/bin/env bash
# Run h2spec 2.6.0 against the library-driven h2c server.
# Requires an h2spec binary (H2SPEC=/path/to/h2spec or on PATH).
set -euo pipefail
cd "$(dirname "$0")/.."
H2SPEC="${H2SPEC:-$(command -v h2spec || true)}"
if [ -z "$H2SPEC" ] || [ ! -x "$H2SPEC" ]; then
  echo "h2spec-test: skipped (set H2SPEC=/path/to/h2spec)"
  exit 0
fi
PORT="${H2SPEC_PORT:-18082}"
python3 tests/h2spec_server.py "$PORT" >/tmp/anhttp2_h2spec_server.out 2>&1 &
SRV=$!
trap 'kill $SRV 2>/dev/null || true' EXIT
sleep 0.5
"$H2SPEC" -h 127.0.0.1 -p "$PORT" -o 2

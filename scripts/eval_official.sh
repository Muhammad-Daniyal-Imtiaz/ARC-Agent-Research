#!/usr/bin/env bash
# usage: ARC_BENCH_REPO=/path/ARC-Bench-Lite-Research ./scripts/eval_official.sh <workspace> [port] [REQ-2.1]
set -euo pipefail
APP="${1:?workspace dir}"; PORT="${2:-3000}"; REQ="${3:-}"
BENCH="${ARC_BENCH_REPO:?set ARC_BENCH_REPO to the ARC-Bench-Lite-Research checkout}"
mkdir -p "$APP/.arc"
( cd "$APP/backend" && npm run start >"$APP/.arc/backend.log" 2>&1 & echo $! >"$APP/.arc/backend.pid" )
for _ in $(seq 1 60); do
  curl -fsS "http://127.0.0.1:$PORT/" >/dev/null 2>&1 && break
  sleep 1
done
EXTRA=(); [ -n "$REQ" ] && EXTRA=(--grep "$REQ")
set +e
( cd "$BENCH" && npx playwright install chromium chromium-headless-shell >/dev/null 2>&1 || true
  npm test -- "$BENCH/arc-bench/keep/tests" "http://127.0.0.1:$PORT" ${EXTRA[@]+"${EXTRA[@]}"} )
CODE=$?
set -e
kill "$(cat "$APP/.arc/backend.pid")" 2>/dev/null || true
exit $CODE

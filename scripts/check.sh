#!/usr/bin/env bash
# Runs lint, types and the test suites side by side. Exits non-zero if any part fails.
set -u
cd "$(dirname "$0")/.."
PY=${PY:-.venv/bin/python}
out=$(mktemp -d)
files=$(git ls-files "*.py")
names=()
pids=()

start() {
    local name=$1
    shift
    "$@" >"$out/$name.log" 2>&1 &
    names+=("$name")
    pids+=($!)
}

start ruff "$PY" -m ruff check $files
start format "$PY" -m ruff format --check $files
start mypy "$PY" -m mypy services/
for svc in ingestion prediction rag llm shared; do
    [ -d "services/$svc/tests" ] && start "$svc" "$PY" -m pytest "services/$svc" -q
done
start infra "$PY" -m pytest infra -q
start integration "$PY" -m pytest tests/integration -q

status=0
for i in "${!pids[@]}"; do
    if wait "${pids[$i]}"; then
        echo "ok    ${names[$i]}: $(grep -E 'passed|Success|formatted|All checks' "$out/${names[$i]}.log" | tail -1)"
    else
        echo "FAIL  ${names[$i]}"
        tail -40 "$out/${names[$i]}.log"
        status=1
    fi
done
rm -rf "$out"
exit $status

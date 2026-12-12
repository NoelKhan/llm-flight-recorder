#!/usr/bin/env bash
# shellcheck disable=SC2329  # stage_* functions are called indirectly
# llm-flight-recorder local CI. Usage: ci/run.sh [--fast]   (STAGES=a,b to pick stages)
#   full : preflight, static, unit, ui, e2e, live (live skips when Ollama is not running)
#   fast : preflight, static, unit, ui, e2e; no models, no ports
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
FAST=0
for a in "$@"; do
  case "$a" in
    --fast) FAST=1 ;;
    -h|--help) sed -n 2,5p "$0"; exit 0 ;;
    *) echo "unknown option: $a" >&2; exit 64 ;;
  esac
done
if [ -n "${STAGES:-}" ]; then
  IFS=',' read -r -a RUN_STAGES <<<"$STAGES"
elif [ "$FAST" = 1 ]; then
  RUN_STAGES=(preflight static unit ui e2e)
else
  RUN_STAGES=(preflight static unit ui e2e live)
fi

RUN_ID="$(date +%Y%m%d-%H%M%S)"
OUT="$ROOT/.data/ci/$RUN_ID"
mkdir -p "$OUT"
PY="${FLIGHT_RECORDER_PYTHON:-$ROOT/.venv/bin/python}"
BASE_PY="${FLIGHT_RECORDER_BASE_PYTHON:-}"
if [ -z "$BASE_PY" ]; then
  if [ -x /usr/local/bin/python3.13 ]; then BASE_PY=/usr/local/bin/python3.13; else BASE_PY=python3; fi
fi
export PYTHONPYCACHEPREFIX="$ROOT/.data/pycache"
export PIP_CACHE_DIR="$ROOT/.data/pip-cache"
export npm_config_cache="$ROOT/.data/npm-cache"
OLLAMA="${OLLAMA_HOST:-http://127.0.0.1:11434}"
LIVE_MODELS=("hf.co/bartowski/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M" "mistral:7b-instruct")
LRA_TRACE=e2523ead8b979539
RESULTS=()
FAILED=0

stage_preflight() {
  if [ ! -x "$PY" ]; then
    echo "creating .venv from $BASE_PY"
    "$BASE_PY" -m venv "$ROOT/.venv" || return 1
    PY="$ROOT/.venv/bin/python"
  fi
  "$PY" -c 'import sys; assert sys.version_info >= (3, 10), sys.version; print(sys.version)' || return 1
  if ! "$PY" -c 'import fastapi, uvicorn, duckdb, google.protobuf, opentelemetry.proto, httpx, pytest, ruff' 2>/dev/null; then
    "$PY" -m pip install -q -r requirements.txt || return 1
  fi
  "$PY" -c 'import duckdb; print("duckdb", duckdb.__version__)'
  if command -v npm >/dev/null; then echo "node $(node -v)"; else echo "npm missing: ui stage will skip"; fi
}

stage_static() {
  "$PY" -m ruff check src tests examples || return 1
  "$PY" -m ruff format --check src tests examples || return 1
  "$PY" -m compileall -q src tests examples || return 1
  if command -v shellcheck >/dev/null; then shellcheck ci/*.sh bin/flight-recorder; else echo "shellcheck not installed; skipped"; fi
}

stage_unit() {
  "$PY" -m pytest -q -p no:cacheprovider
}

stage_ui() {
  if ! command -v npm >/dev/null; then echo "SKIP: npm not installed"; return 0; fi
  cd ui || return 1
  if [ ! -d node_modules ]; then npm ci --no-audit --no-fund || return 1; fi
  npx tsc --noEmit || return 1
  npx eslint . || return 1
  npx prettier --check . || return 1
  npx vite build
}

stage_e2e() {
  local home="$OUT/e2e"
  export FLIGHT_RECORDER_HOME="$home"
  local fr=(env FLIGHT_RECORDER_PYTHON="$PY" bin/flight-recorder)
  "${fr[@]}" ingest tests/fixtures/lra_traces.jsonl tests/fixtures/gateway_export_0.pb tests/fixtures/gateway_export_1.pb || return 1
  "${fr[@]}" traces | tee "$home/traces.txt" || return 1
  [ "$(grep -c 'lra.ask' "$home/traces.txt")" = 3 ] || { echo "expected 3 lra traces"; return 1; }
  grep -q 'gateway.chat' "$home/traces.txt" || { echo "gateway trace missing"; return 1; }
  "${fr[@]}" flag "$LRA_TRACE" --note "ci: retry answer" || return 1
  local gw
  gw=$("${fr[@]}" traces --json | "$PY" -c 'import json,sys; print(next(t["trace_id"] for t in json.load(sys.stdin) if t["root_name"]=="gateway.chat"))') || return 1
  if "${fr[@]}" flag "$gw" 2>/dev/null; then echo "gateway trace has no prompts; flag should fail"; return 1; fi
  "${fr[@]}" replay --model stub -o "$home/replay-stub.html" || return 1
  grep -q "case-${LRA_TRACE:0:12}" "$home/replay-stub.html" || { echo "case missing from report"; return 1; }
  test -s "$home/replay-stub.json"
}

stage_live() {
  if ! curl -sf -m 3 "$OLLAMA/api/version" >/dev/null; then echo "SKIP: Ollama not reachable at $OLLAMA"; return 0; fi
  local home="$OUT/live" tags ran=0
  export FLIGHT_RECORDER_HOME="$home"
  local fr=(env FLIGHT_RECORDER_PYTHON="$PY" bin/flight-recorder)
  tags=$(curl -sf -m 5 "$OLLAMA/api/tags") || return 1
  "${fr[@]}" ingest tests/fixtures/lra_traces.jsonl >/dev/null || return 1
  "${fr[@]}" flag "$LRA_TRACE" --note "ci live" >/dev/null || return 1
  for m in "${LIVE_MODELS[@]}"; do
    if ! grep -qF "\"$m\"" <<<"$tags"; then echo "model $m not pulled; skipped"; continue; fi
    "${fr[@]}" replay --model "$m" -o "$home/replay-${m//[\/:]/_}.html" || return 1
    ran=$((ran + 1))
  done
  if [ "$ran" = 0 ]; then echo "SKIP: none of the live models are pulled"; fi
}

export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
for s in "${RUN_STAGES[@]}"; do
  if ! declare -F "stage_$s" >/dev/null; then echo "unknown stage: $s" >&2; exit 64; fi
  printf '== %s\n' "$s"
  start=$(date +%s)
  (stage_"$s") >"$OUT/$s.log" 2>&1
  rc=$?
  dur=$(( $(date +%s) - start ))
  status=pass
  if [ $rc -eq 0 ] && grep -q '^SKIP:' "$OUT/$s.log"; then status=skip; fi
  if [ $rc -ne 0 ]; then status=fail; FAILED=1; fi
  tail -n 3 "$OUT/$s.log" | sed 's/^/   /'
  printf '   -> %s (%ss)\n' "$status" "$dur"
  RESULTS+=("$s|$status|$dur")
  [ $rc -ne 0 ] && break
  if [ "$s" = preflight ] && [ -x "$ROOT/.venv/bin/python" ] && [ -z "${FLIGHT_RECORDER_PYTHON:-}" ]; then PY="$ROOT/.venv/bin/python"; fi
done

{
  echo "# llm-flight-recorder CI $RUN_ID"
  echo
  echo "| stage | result | seconds |"
  echo "|---|---|---|"
  for r in "${RESULTS[@]}"; do IFS='|' read -r n st d <<<"$r"; echo "| $n | $st | $d |"; done
} >"$OUT/report.md"
{
  printf '{"run":"%s","ok":%s,"stages":[' "$RUN_ID" "$([ $FAILED = 0 ] && echo true || echo false)"
  sep=""
  for r in "${RESULTS[@]}"; do IFS='|' read -r n st d <<<"$r"; printf '%s{"name":"%s","result":"%s","seconds":%s}' "$sep" "$n" "$st" "$d"; sep=","; done
  printf ']}\n'
} >"$OUT/report.json"
echo "report: $OUT/report.md"
exit $FAILED

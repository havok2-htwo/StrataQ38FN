#!/usr/bin/env bash
# Benchmark window: upstream v0.2.28 (stock + merged with our series) vs production l6, Qwen3.8-Flash-Next and Qwen4-35B-A3B.
# Owner 2026-12-05 ~22:35: "Ab 23 Uhr ist der Server freiwild ... sinnvolle Vergleichsbenchmarks fahren".
#
#   window-228.sh [--out DIR] LABEL:CONFIG:SERVERTREE [LABEL:CONFIG:SERVERTREE ...]
#   window-228.sh --restore            start production again (and drop the restore timer)
#
# - refuses to run before 23:00 or after 08:30 (the 3090s run at the 280 W night limit the whole time: one power level
#   for every arm; power.limit is logged per arm)
# - stops production (strata.service) if it runs and arms a fallback timer that starts it again at 07:30
# - each arm: its own server on 127.0.0.1:8091 (never 8090) in a scope with ManagedOOMPreference=none, then
#   warm, short sweep 1/2/4/8/16 users x2, long 16 x2, multiturn 16x3 (8K doc), upstream strata_bench.py (2 runs,
#   16 clients, 32K long); all greedy, thinking off, presence_penalty pinned to 0 (BENCH_EXTRA_BODY)
# - production is NOT restarted at the end (more arms may follow); --restore or the 07:30 timer does that
set -uo pipefail
L=/media/raid0/StrataQ38FN/linux
PY=/media/raid0/StrataQ38FN/Strata/.venv/bin/python
UPB=/media/raid0/StrataQ38FN/Strata-228/terminal/tools/strata_bench.py
TPORT=8091; TURL=http://127.0.0.1:$TPORT
BOOT_CAP=${BOOT_CAP:-1500}
export BENCH_EXTRA_BODY="${W228_EXTRA:-{\"presence_penalty\": 0\}}"   # W228_EXTRA overrides (e.g. thinking level for the quality set)

restore() {
    systemctl --user start strata.service
    for _ in $(seq 1 120); do curl -sf -m 5 http://127.0.0.1:8090/health > /dev/null && break; sleep 5; done
    curl -s -m 5 http://127.0.0.1:8090/health; echo
    systemctl --user stop strata228-restore.timer strata228-restore2.timer 2> /dev/null || true
}
if [ "${1:-}" = --restore ]; then restore; exit 0; fi

OUT=$L/results/w228-$(date +%Y%m%d-%H%M%S)
if [ "${1:-}" = --out ]; then OUT=$2; shift 2; fi
mkdir -p "$OUT"
log() { echo "$(date '+%F %T') $*" | tee -a "$OUT/window.log"; }

h=$(date +%H)
if ! { [ "$h" -ge 23 ] || [ "$h" -lt 8 ] || { [ "$h" = 08 ] && [ "$(date +%M)" -lt 30 ]; }; }; then
    [ "${FORCE_TIME:-0}" = 1 ] || { echo "not inside 23:00-08:30 (power limit): refusing" >&2; exit 2; }; fi
[ $# -ge 1 ] || { echo "no arms" >&2; exit 2; }

if systemctl --user is-active -q strata.service; then
    log "stopping production strata.service"
    systemctl --user stop strata.service
fi
if ! systemctl --user is-active -q strata228-restore.timer && ! systemctl --user is-active -q strata228-restore2.timer; then
    systemd-run --user --quiet --unit=strata228-restore --on-calendar="$(date -d 'tomorrow' +%F) 07:30:00" \
        --timer-property=AccuracySec=1s systemctl --user start strata.service \
        || systemd-run --user --quiet --unit=strata228-restore --on-calendar="$(date +%F) 07:30:00" systemctl --user start strata.service
    log "fallback: strata228-restore timer starts production"
fi

stop_srv() { systemctl --user stop "w228-srv.scope" 2> /dev/null; systemctl --user reset-failed "w228-srv.scope" 2> /dev/null   # a stop that ran into its timeout leaves the unit "failed": the next arm could not reuse the name
    for _ in $(seq 1 60); do
    ss -ltn "sport = :$TPORT" | grep -q LISTEN || break; sleep 1; done; sleep 3; }
vram() { nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | tr '\n' ' '; }
plim() { nvidia-smi --query-gpu=power.limit --format=csv,noheader,nounits | tr '\n' ' '; }

step() { local name=$1 cap=$2; shift 2; log "  step $name (cap ${cap}s)"
    timeout -s INT -k 30 "$cap" "$@" > "$OUT/$name.txt" 2>&1 < /dev/null; local rc=$?
    log "  step $name: rc $rc $(grep -a -E '^(==>|agg|level|users)' "$OUT/$name.txt" | tail -3 | tr '\n' ' ' | cut -c1-300)"
    return $rc; }

run_arm() { local lab=$1 cfg=$2 tree=$3 sdir srv t0
    if [ -f "$tree/serve/server.py" ]; then sdir=$tree; else sdir=$tree/terminal; fi
    srv=$sdir/serve/server.py
    [ -f "$cfg" ] || { log "arm $lab: config $cfg missing: SKIP"; return 1; }
    local exe; exe=$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['exe'])" "$cfg")
    [ -x "$exe" ] || { log "arm $lab: engine $exe missing: SKIP"; return 1; }
    stop_srv
    log "arm $lab: cfg $(basename "$cfg") exe $(basename "$exe") server $(git -C "$tree" rev-parse --short=8 HEAD 2>/dev/null) power.limit [$(plim)]"
    cp "$cfg" "$OUT/cfg-$lab.json"
    local senv=(); [ -f "${cfg%.json}.env" ] && mapfile -t senv < <(grep -v -E '^\s*(#|$)' "${cfg%.json}.env")
    log "arm $lab: server env [${senv[*]:-none}]"
    ( cd "$sdir" && exec env "${senv[@]}" systemd-run --user --scope --quiet --unit=w228-srv -p ManagedOOMPreference=none \
        "$PY" "$srv" --engine strata --config "$cfg" --port "$TPORT" --host 127.0.0.1 ) > "$OUT/server-$lab.out" 2>&1 < /dev/null &
    t0=$(date +%s); sleep 10
    until curl -sf -m 5 "$TURL/health" > /dev/null || curl -sf -m 5 "$TURL/v1/models" > /dev/null; do
        systemctl --user is-active -q w228-srv.scope || { log "arm $lab: server died at start FAIL"; tail -8 "$OUT/server-$lab.out" | tee -a "$OUT/window.log"; return 1; }
        [ $(( $(date +%s) - t0 )) -gt "$BOOT_CAP" ] && { log "arm $lab: start timeout FAIL"; stop_srv; return 1; }
        sleep 5; done
    log "arm $lab: ready after $(( $(date +%s) - t0 )) s; VRAM used [$(vram)]"
    curl -s -m 10 "$TURL/health" > "$OUT/health-$lab.json"
    local B="$PY -I -B $L/bench_concurrency.py --url $TURL --temperature 0"
    if [ "${W228_EVAL:-0}" = 1 ]; then
        step "$lab-eval" "${W228_EVAL_CAP:-2400}" env -C "$L/eval" "$PY" -I -B "$L/eval/quick_eval.py" --url "$TURL" --label "w228-$lab${W228_LABEL:-}" --workers 12 --max-tokens "${W228_MAXTOK:-2048}"
        log "arm $lab: eval $(tail -1 "$L/eval/eval_results.jsonl" | cut -c1-200)"; stop_srv; return 0; fi
    step "$lab-warm" 300 $B --label "w228-$lab-warm" --levels 1 --rounds 1 --max-tok 16 --prompt-tok 100 --out "$OUT/warm.jsonl"
    if [ "${W228_STEPS:-}" = det ]; then   # reproducibility probe: levels 8,16 x1, reply texts kept (det.texts.jsonl)
        step "$lab-det" 600 env BENCH_TEXT_OUT="$OUT/det.texts.jsonl" $PY -I -B $L/bench_concurrency_text.py --url $TURL \
            --temperature 0 --label "w228-$lab-det" --levels 8,16 --rounds 1 --max-tok 512 --prompt-tok 100 --out "$OUT/det.jsonl"
        [ "${W228_DET2:-0}" = 1 ] && step "$lab-det2" 600 env BENCH_TEXT_OUT="$OUT/det.texts.jsonl" $PY -I -B $L/bench_concurrency_text.py \
            --url $TURL --temperature 0 --label "w228-$lab-det2" --levels 16,16 --rounds 1 --max-tok 512 --prompt-tok 100 \
            --uid-offset 7000000 --out "$OUT/det.jsonl"
        log "arm $lab: det done; engine errors: $(grep -a -c -i -E 'cuda error|illegal|nan detected|abort' "$OUT/server-$lab.out" 2>/dev/null)"
        stop_srv; return 0; fi
    step "$lab-short" 1200 $B --label "w228-$lab-short" --levels 1,2,4,8,16 --rounds 2 --max-tok 512 --prompt-tok 100 --out "$OUT/sweep.jsonl"
    step "$lab-long" 900 $B --label "w228-$lab-long" --levels 16 --rounds 2 --max-tok 512 --warmup 0 --out "$OUT/sweep.jsonl"
    step "$lab-mt" 1200 "$PY" -I -B "$L/bench_multiturn.py" --url "$TURL" --users 16 --turns 3 --doc 8000 --temperature 0 \
        --label "w228-$lab-mt" --out "$OUT/multiturn.jsonl"
    step "$lab-std" 2400 "$PY" -B "$UPB" --url "$TURL" --config "$cfg" --runs 2 --clients 16 --long --out "$OUT/std-$lab"
    log "arm $lab: done; VRAM used [$(vram)] power.limit [$(plim)]; engine errors: $(grep -a -c -i -E 'cuda error|illegal|nan detected|abort' "$OUT/server-$lab.out" 2>/dev/null)"
    stop_srv
}

log "window-228 start; out $OUT; arms: $*"
for spec in "$@"; do
    IFS=: read -r lab cfg tree <<< "$spec"
    run_arm "$lab" "$cfg" "$tree" || log "arm $lab: not completed"
done
stop_srv
log "window-228 end (production stays stopped: window-228.sh --restore, or the 07:30 timer)"

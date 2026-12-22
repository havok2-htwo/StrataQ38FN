#!/usr/bin/env bash
# First NemoChonk window on Galactica: does it run on 2x 3090, how fast, does NCX_PEER_SUM help, does 262K context hold.
# Production (strata.service) is stopped for the measurement and ALWAYS started again: by the exit trap, and, should this script
# itself be killed, by the transient timer strata-nc-restore.
#   systemd-run --user --unit=strata-window-nc1 --collect <this script>      results: linux/results/nemochonk-win1-<ts>/
# BUDGET = seconds between "production stopped" and the last measurement; a step that no longer fits is skipped and logged.
set -uo pipefail
R=/media/raid0/StrataQ38FN; L=$R/linux; NC=$L/nemochonk
PACKS=$R/Strata-data/packs/NemoChonk-Nano-95B-A7B-Strata
ULTRA=$PACKS/NemoChonk-Nano-95B-A7B-Ultra.strata
BASE=${BASE:-$R/Strata/engine/strata-nemochonk-ncx}
SUM=${SUM:?path of the engine with NCX_PEER_SUM}
PROMPTS=${PROMPTS:?prompts.json for ncx bench}
CTX=${CTX:-262144}; BUDGET=${BUDGET:-900}; RAMGIB=${RAMGIB:-12}
PY=$R/Strata-236/.venv/bin/python
OUT=$L/results/nemochonk-win1-$(date +%Y%m%d-%H%M%S); mkdir -p "$OUT"
LOG=$OUT/window.log
log() { echo "$(date '+%F %T') $*" | tee -a "$LOG"; }
health() { curl -sf -m 5 "http://127.0.0.1:$1/health"; }
export CUDA_DEVICE_ORDER=PCI_BUS_ID LD_LIBRARY_PATH=/usr/local/cuda-13.0/lib64 NCX_PEER_STRICT=1
PIDS=(); SMI=; T0=0; STOPPED=0

for f in "$BASE" "$SUM" "$ULTRA" "$PROMPTS" "$PY" "$PACKS/NemoChonk-Nano-95B-A7B-DMTP5.strata" "$PACKS/NemoChonk-Nano-95B-A7B-Vision.strata"; do
    [ -s "$f" ] || { log "missing: $f; production not touched"; exit 2; }
done
[ "$(stat -c %s "$ULTRA")" = 50699124736 ] || { log "Ultra pack has the wrong size; production not touched"; exit 2; }
health 8090 | grep -q '"loaded": true' || { log "production is not healthy before the window; not starting"; exit 2; }

finish() {
    trap - EXIT INT TERM
    for p in "${PIDS[@]}"; do kill -TERM "$p" 2> /dev/null; done
    sleep 3
    for p in "${PIDS[@]}"; do kill -KILL "$p" 2> /dev/null; done
    [ -n "$SMI" ] && kill "$SMI" 2> /dev/null
    systemctl --user stop strata-nemochonk@a.service strata-nemochonk@lsplit.service strata-nemochonk@pipe4.service 2> /dev/null
    if [ "$STOPPED" = 1 ]; then
        log "starting production"
        systemctl --user start strata.service
        for _ in $(seq 1 120); do health 8090 | grep -q '"loaded": true' && break; sleep 5; done
        log "production: $(health 8090 || echo 'NOT UP after 10 min') | out for $(( $(date +%s) - T0 )) s"
        health 8090 > /dev/null && systemctl --user stop strata-nc-restore.timer 2> /dev/null
    fi
    log "window done"
}
trap finish EXIT; trap 'exit 1' INT TERM

left() { echo $(( BUDGET - ( $(date +%s) - T0 ) )); }
room() { [ "$(left)" -ge "$1" ] && return 0; log "SKIP $2: needs $1 s, $(left) s left"; return 1; }

bench() {  # label gpus exe sizes gen tmax [ENV=VALUE...]      (background; caller waits)
    local lab=$1 gpus=$2 exe=$3 sizes=$4 gen=$5 tmax=$6; shift 6
    log "bench $lab: gpus $gpus, $(basename "$(realpath "$exe")"), sizes $sizes, tmax $tmax, $*"
    env CUDA_VISIBLE_DEVICES="$gpus" "$@" timeout -k 5 240 "$exe" bench --model "$ULTRA" --peer-device 1 --peer-pool --ctx "$CTX" \
        --ram-gib "$RAMGIB" --tmax "$tmax" --prompts "$PROMPTS" --ids "$sizes" --gen "$gen" --out "$OUT/$lab.json" > "$OUT/$lab.log" 2>&1 &
    PIDS+=($!); LAST=$!
}
show() {
    wait "$2"; local rc=$?
    log "  $1 rc=$rc"
    grep -E '^\[bench\]|PLAN|PEER|\[pp-pool\]|partial sums|clamping|auto-selected|error|Error|alone' "$OUT/$1.log" | cut -c1-260 | sed 's/^/    /' | tee -a "$LOG"
    return $rc
}

log "power.limit [$(nvidia-smi --query-gpu=power.limit --format=csv,noheader,nounits | tr '\n' ' ')] ctx $CTX ram-gib $RAMGIB budget $BUDGET s"
systemctl --user reset-failed strata-nc-restore.timer strata-nc-restore.service 2> /dev/null
systemd-run --user --quiet --collect --unit=strata-nc-restore --on-active=$(( BUDGET + 510 )) --timer-property=AccuracySec=1s \
    systemctl --user start strata.service || { log "no fallback timer; production not touched"; exit 2; }
busy() { curl -s -m 3 http://127.0.0.1:8090/metrics | python3 -c 'import json,sys; l=json.load(sys.stdin)["live"]; print((l.get("running") or 0) + (l.get("queued") or 0))' 2> /dev/null || echo 0; }
for _ in $(seq 1 45); do [ "$(busy)" = 0 ] && break; sleep 2; done   # a gap in the traffic, at most 90 s
log "stopping production ($(busy) requests in flight)"
T0=$(date +%s); STOPPED=1
systemctl --user stop strata.service
for _ in $(seq 1 30); do [ -z "$(nvidia-smi --query-compute-apps=pid --format=csv,noheader)" ] && break; sleep 1; done
log "production stopped, compute processes left: [$(nvidia-smi --query-compute-apps=pid,name --format=csv,noheader | tr '\n' ' ')]"
nvidia-smi --query-gpu=timestamp,index,memory.used,utilization.gpu,power.draw,temperature.gpu,clocks.mem,pcie.link.gen.current --format=csv,noheader -l 2 > "$OUT/smi.csv" & SMI=$!

# 1. does it run at all: one pair, plain engine. A failure here ends the window (production comes back at once).
bench A-base 0,1 "$BASE" 4096,4096,32768 200 2048
show A-base "$LAST" || { log "the plain engine does not run on the pair: window over"; exit 1; }

# 2. the same with the peer's partial sums
room 150 A-sum && { bench A-sum 0,1 "$SUM" 4096,4096,32768 200 2048 NCX_PEER_SUM=1; show A-sum "$LAST"; }

# 4. the real servers: A = peer pool (GPU 0+1), lsplit = upstream PR #10694, whole blocks per card (GPU 2+3). Loaded together, measured
#    one after the other; the ~200K-token prompt last, on both at once.
http() {  # url label args...
    local url=$1 lab=$2 cap; shift 2; cap=$(left); [ "$cap" -lt 40 ] && { log "SKIP http $lab: $cap s left"; return 1; }
    log "http $lab"
    timeout -k 5 "$cap" "$PY" "$NC/first_http.py" --url "$url" --out "$OUT/http-$lab.jsonl" "$@" 2>&1 | sed "s/^/  [$lab]/" | tee -a "$LOG"
}
# 3. one engine over all four cards: whole blocks per card, every expert in VRAM (our extension of PR #10694)
room 200 pipe4 && {
    systemctl --user start --no-block strata-nemochonk@pipe4.service
    t=$(date +%s); up=0
    while [ $(( $(date +%s) - t )) -lt 150 ]; do health 8091 | grep -q '"loaded": true' && { up=1; break; }; systemctl --user is-active -q strata-nemochonk@pipe4 || [ $(( $(date +%s) - t )) -lt 5 ] || break; sleep 2; done
    log "  pipe4 up=$up after $(( $(date +%s) - t )) s"
    nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv,noheader | tee -a "$LOG"
    if [ $up = 1 ]; then http http://127.0.0.1:8091 pipe4 --model nemochonk-pipe4 --no-vision; http http://127.0.0.1:8091 pipe4-long --part long --model nemochonk-pipe4
    else journalctl --user -u strata-nemochonk@pipe4 -n 15 --no-pager | tee -a "$LOG"; fi
    cp "$R/Strata/strata-nemochonk-pipe4.log" "$OUT/" 2> /dev/null
    systemctl --user stop strata-nemochonk@pipe4.service
}

room 150 http && {
    systemctl --user start --no-block strata-nemochonk@a.service strata-nemochonk@lsplit.service
    t=$(date +%s); ua=0; ul=0
    while [ $(( $(date +%s) - t )) -lt 150 ] && [ "$ua$ul" != 11 ]; do
        [ $ua = 0 ] && health 8093 | grep -q '"loaded": true' && { ua=1; log "  A up after $(( $(date +%s) - t )) s"; }
        [ $ul = 0 ] && health 8094 | grep -q '"loaded": true' && { ul=1; log "  lsplit up after $(( $(date +%s) - t )) s"; }
        sleep 2
    done
    [ $ua = 1 ] || { log "  A did not come up"; journalctl --user -u strata-nemochonk@a -n 15 --no-pager | tee -a "$LOG"; }
    [ $ul = 1 ] || { log "  lsplit did not come up"; journalctl --user -u strata-nemochonk@lsplit -n 15 --no-pager | tee -a "$LOG"; }
    nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv,noheader | tee -a "$LOG"; free -g | head -2 | tee -a "$LOG"
    [ $ua = 1 ] && http http://127.0.0.1:8093 A
    [ $ul = 1 ] && http http://127.0.0.1:8094 lsplit --model nemochonk-lsplit --no-vision
    lp=()   # wait for these only: a bare "wait" would also wait for the endless nvidia-smi logger
    [ $ua = 1 ] && { http http://127.0.0.1:8093 A-long --part long & lp+=($!); }
    [ $ul = 1 ] && { http http://127.0.0.1:8094 lsplit-long --part long --model nemochonk-lsplit & lp+=($!); }
    [ ${#lp[@]} -gt 0 ] && wait "${lp[@]}"
    cp "$R"/Strata/strata-nemochonk-{a,lsplit}.log "$OUT/" 2> /dev/null
    systemctl --user stop strata-nemochonk@a.service strata-nemochonk@lsplit.service
}

# 5. both pairs at once = the two channels
room 160 AB && {
    bench AB-a 0,1 "$SUM" 4096,32768 200 2048 NCX_PEER_SUM=1; p1=$LAST
    bench AB-b 2,3 "$SUM" 4096,32768 200 2048 NCX_PEER_SUM=1; p2=$LAST
    show AB-a "$p1"; show AB-b "$p2"; }

# 6. where the time goes (the profiler synchronises every phase, so its tok/s do not count) + larger chunks on the other pair
room 160 prof && {
    bench prof-sum 0,1 "$SUM" 32768 32 2048 NCX_PEER_SUM=1 NCX_PROF=1; p1=$LAST
    bench B-tmax4096 2,3 "$SUM" 4096,32768 200 4096 NCX_PEER_SUM=1; p2=$LAST
    show prof-sum "$p1"; show B-tmax4096 "$p2"; }

log "measurements over, $(left) s of the budget left"

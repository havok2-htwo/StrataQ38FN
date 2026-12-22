#!/usr/bin/env bash
# Second NemoChonk window: the four-card pipeline with the conversation cache (RAM + SSD tier) and vision on the GPU.
# Production (strata.service) is stopped for the measurement and ALWAYS started again: by the exit trap, and, should this script
# itself be killed, by the transient timer strata-nc-restore.
#   systemd-run --user --unit=strata-window-nc2 --collect <this script>      results: linux/results/nemochonk-win2-<ts>/
# BUDGET = seconds between "production stopped" and the last measurement; a step that no longer fits is skipped and logged.
set -uo pipefail
R=/media/raid0/StrataQ38FN; L=$R/linux; NC=$L/nemochonk
PACKS=$R/Strata-data/packs/NemoChonk-Nano-95B-A7B-Strata
ULTRA=$PACKS/NemoChonk-Nano-95B-A7B-Ultra.strata
BASE=$R/Strata/engine/strata-nemochonk-pipe4
BUDGET=${BUDGET:-480}
PY=$R/Strata-236/.venv/bin/python
OUT=$L/results/nemochonk-win2-$(date +%Y%m%d-%H%M%S); mkdir -p "$OUT"
LOG=$OUT/window.log
log() { echo "$(date '+%F %T') $*" | tee -a "$LOG"; }
health() { curl -sf -m 5 "http://127.0.0.1:$1/health"; }
export CUDA_DEVICE_ORDER=PCI_BUS_ID LD_LIBRARY_PATH=/usr/local/cuda-13.0/lib64
PIDS=(); SMI=; T0=0; STOPPED=0

for f in "$BASE" "$ULTRA" "$PY" "$PACKS/NemoChonk-Nano-95B-A7B-DMTP5.strata" "$PACKS/NemoChonk-Nano-95B-A7B-Vision.strata"; do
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
    systemctl --user stop strata-nemochonk@pipe4.service strata-nemochonk@pipe4t.service 2> /dev/null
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

log "power.limit [$(nvidia-smi --query-gpu=power.limit --format=csv,noheader,nounits | tr '\n' ' ')] engine $(basename "$(realpath "$BASE")") budget $BUDGET s"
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

http() {  # label args...
    local lab=$1 cap; shift; cap=$(left); [ "$cap" -lt 30 ] && { log "SKIP http $lab: $cap s left"; return 1; }
    log "http $lab"
    timeout -k 5 "$cap" "$PY" "$NC/first_http.py" --url http://127.0.0.1:8091 "$@" 2>&1 | sed "s/^/  [$lab]/" | tee -a "$LOG"
}
up() {  # instance
    local t; t=$(date +%s)
    systemctl --user start --no-block "strata-nemochonk@$1.service"
    while [ $(( $(date +%s) - t )) -lt 120 ]; do
        health 8091 | grep -q '"loaded": true' && { log "$1 up after $(( $(date +%s) - t )) s: $(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | tr '\n' ' ')MiB"; return 0; }
        systemctl --user is-active -q "strata-nemochonk@$1" || [ $(( $(date +%s) - t )) -lt 5 ] || break
        sleep 1
    done
    log "$1 did not come up"; journalctl --user -u "strata-nemochonk@$1" -n 25 --no-pager | tee -a "$LOG"; return 1
}
down() { local t; t=$(date +%s); systemctl --user stop "strata-nemochonk@$1.service"; log "$1 stopped in $(( $(date +%s) - t )) s"; cp "$R/Strata/strata-nemochonk-$1.log" "$OUT/$1-$2.log" 2> /dev/null; }

# 1. speed + vision, 2. cache in RAM, 3. ~200K prompt, 4. restart: the same conversations from the SSD, 5. prefill chunk 4096 (own cache folder)
up pipe4 || exit 1
http short --part short --model nemochonk-pipe4 --out "$OUT/short.jsonl"
http cache-ram --part cache1 --model nemochonk-pipe4 --out "$OUT/cache.jsonl"
http long --part long --model nemochonk-pipe4 --out "$OUT/long.jsonl"
down pipe4 run1
room 90 restart && up pipe4 && { http cache-ssd --part cache2 --model nemochonk-pipe4 --out "$OUT/cache.jsonl"; down pipe4 run2; }
room 80 tmax4096 && up pipe4t && { http short-t4096 --part short --model nemochonk-pipe4 --out "$OUT/short-t.jsonl"; room 45 long-t4096 && http long-t4096 --part long --model nemochonk-pipe4 --out "$OUT/long-t.jsonl"; down pipe4t run; }
grep -hE 'conversation (cache|tier)|spec sampled' "$OUT"/pipe4*-run*.log | cut -c1-230 | sed 's/^/    /' | tee -a "$LOG"
log "measurements over, $(left) s of the budget left"

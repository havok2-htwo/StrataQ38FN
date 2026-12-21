#!/usr/bin/env bash
# NemoChonk test window on Galactica: production (strata.service, Flash-Next on all four cards) out, NemoChonk instances in, and back.
#   window-nemochonk.sh up [a b | replicas | gguf-a | ...]   default: a b  (A on GPU 0+1 :8093, then B on GPU 2+3 :8094)
#   window-nemochonk.sh down                                  stop every strata-nemochonk@*, start production, wait for :8090
#   window-nemochonk.sh status                                units, health, VRAM, power limits, RAM
# - "up" stops production if it runs and arms the fallback timer strata-nc-restore (starts production at RESTORE_AT, default the next
#   07:30; NO_RESTORE=1: no timer, e.g. when NemoChonk stays for days). Starting production stops the NemoChonk units (Conflicts=).
# - instances start ONE AFTER THE OTHER: the second waits for the first's /health, so serve's free-RAM reading for --ram-gib (and the
#   engine's own pinned/pageable sizing) never counts the same free RAM twice.
# - the units come from install-units.sh; the engine logs are the configs' "log" (Strata/strata-nemochonk-<i>.log), the server's
#   output is in the journal: journalctl --user -u strata-nemochonk@a -f
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
L=/media/raid0/StrataQ38FN/linux
BOOT_CAP=${BOOT_CAP:-1800}
LOG=$L/results/nemochonk-window.log
mkdir -p "$L/results"
log() { echo "$(date '+%F %T') $*" | tee -a "$LOG"; }
port_of() { grep -E '^PORT=' "$HERE/configs/nemochonk-$1.env" | cut -d= -f2; }
health() { curl -sf -m 5 "http://127.0.0.1:$1/health"; }
plim() { nvidia-smi --query-gpu=power.limit --format=csv,noheader,nounits | tr '\n' ' '; }

wait_up() {  # instance
    local i=$1 p t0; p=$(port_of "$i"); t0=$(date +%s)
    until health "$p" > /dev/null; do
        systemctl --user is-active -q "strata-nemochonk@$i" || { log "  $i: unit not active: FAIL"; journalctl --user -u "strata-nemochonk@$i" -n 15 --no-pager | tee -a "$LOG"; return 1; }
        [ $(( $(date +%s) - t0 )) -gt "$BOOT_CAP" ] && { log "  $i: no /health on :$p after ${BOOT_CAP}s: FAIL"; return 1; }
        sleep 5
    done
    log "  $i: up on :$p after $(( $(date +%s) - t0 ))s: $(health "$p")"
}

case "${1:-}" in
up)
    shift; inst=("$@"); [ ${#inst[@]} -gt 0 ] || inst=(a b)
    for i in "${inst[@]}"; do [ -f "$HERE/configs/nemochonk-$i.json" ] && [ -f "$HERE/configs/nemochonk-$i.env" ] || { echo "no configs/nemochonk-$i.json/.env" >&2; exit 2; }; done
    if systemctl --user is-active -q strata.service; then log "stopping production strata.service"; systemctl --user stop strata.service; fi
    if [ "${NO_RESTORE:-0}" != 1 ] && ! systemctl --user is-active -q strata-nc-restore.timer; then
        at=${RESTORE_AT:-"$(date -d 'tomorrow' +%F) 07:30:00"}; [ "$(date +%H)" -lt 7 ] && at=${RESTORE_AT:-"$(date +%F) 07:30:00"}
        # a fired or failed transient restore unit of an earlier window would block the name: clear it; --collect lets it go after it ran
        systemctl --user stop strata-nc-restore.timer 2> /dev/null; systemctl --user reset-failed strata-nc-restore.timer strata-nc-restore.service 2> /dev/null
        systemd-run --user --quiet --collect --unit=strata-nc-restore --on-calendar="$at" --timer-property=AccuracySec=1s systemctl --user start strata.service \
            && log "fallback: strata-nc-restore starts production at $at (NO_RESTORE=1 to skip; cancel: systemctl --user stop strata-nc-restore.timer)"
    fi
    log "up: ${inst[*]} | power.limit [$(plim)] | MemAvailable $(awk '/MemAvailable/{print int($2/1048576)}' /proc/meminfo) GiB"
    for i in "${inst[@]}"; do
        log "  start strata-nemochonk@$i ($(python3 -c "import json,sys;c=json.load(open(sys.argv[1]));print('gpu', c.get('gpu'), 'exe', __import__('os').path.realpath(c['exe']))" "$HERE/configs/nemochonk-$i.json"))"
        systemctl --user start --no-block "strata-nemochonk@$i"
        wait_up "$i" || { log "up: $i failed; production stays stopped (down = back to production)"; exit 1; }
    done
    nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv,noheader | tee -a "$LOG"
    ;;
down)
    log "down: stopping $(systemctl --user list-units 'strata-nemochonk@*' --no-legend --plain | awk '{print $1}' | tr '\n' ' ')"
    systemctl --user stop 'strata-nemochonk@*'
    systemctl --user start strata.service
    for _ in $(seq 1 180); do health 8090 > /dev/null && break; sleep 5; done
    log "production: $(health 8090 || echo 'NOT UP after 15 min')"
    systemctl --user stop strata-nc-restore.timer 2> /dev/null || true
    ;;
status)
    systemctl --user list-units 'strata-nemochonk@*' strata.service --no-pager --all
    for f in "$HERE"/configs/nemochonk-*.env; do i=$(basename "$f" .env); i=${i#nemochonk-}; p=$(port_of "$i"); echo "$i :$p $(health "$p" || echo down)"; done
    echo "production :8090 $(health 8090 || echo down)"
    nvidia-smi --query-gpu=index,memory.used,memory.total,power.draw,power.limit,pcie.link.gen.current,pcie.link.width.current --format=csv
    free -g | head -2
    systemctl --user list-timers strata-nc-restore.timer --no-pager 2> /dev/null | head -3
    ;;
*) sed -n 2,12p "$0"; exit 2 ;;
esac

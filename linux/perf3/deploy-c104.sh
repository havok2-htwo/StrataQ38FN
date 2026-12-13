#!/usr/bin/env bash
# Production: conversation cache budget 126976 -> 106496 MiB (124 -> 104 GiB), nothing else.
# Why (2026-12-13, analysis in memory batch-mtp-park-check-2026-12-13): since the 2026-12-09 reboot the engine's
# non-cache RAM (pending STRATA_SLOT_PARK captures, pinned K/V pool, mlocked PLE, GGUF pages) sits at 88-99 GiB, so
# 224 GiB - 16 GiB floor leaves ~110-118 GiB for parked conversations - less than the 124 GiB budget.  The physical-RAM
# gate then evicts instead of the budget: its victims are dropped, never spilled (tier spills=8 vs drops_ram=4039 in
# 3.7 days; the run before had spills=1265, drops_ram=1), it refuses slot captures of live conversations (the 160-209K
# re-reads 33-92 s after the previous turn) and evicts about twice what it needs (the allocator keeps the memory).
# At 104 GiB the budget binds first again: make_room's evictions go to the SSD tier, as in the 2026-11 runs.
#   engine  unchanged (strata-212q50-l6-75c2f059, sha256 c80bb794); server and drop-ins unchanged
#   config  T16-212q-v31-prod262r-vision-cpu-l6-c104.json = the l6 config with ONLY --conversation-cache-mib 106496
# One stop/start of strata.service.  The SSD tier fingerprint changes (an engine arg): the tier starts cold; the old
# set stays on disk until its 168 h TTL (the disk has room: MIN_DISK_GIB).  Owner: "mach einfach weiter bis es online
# ist (neustart genehmigt)", 2026-12-13 ~03:20.
#
#   ./deploy-c104.sh --dry-run                     read-only checks + plan
#   ./deploy-c104.sh --detach [--watch-min N]      deploy, gates, smoke, speed, watch; any failure -> rollback
#   ./deploy-c104.sh --rollback [--detach]         production.json -> the l6 config, restart, health
# Log: linux/results/deploy-c104-<ts>.log; start / end to AITalk hub thread 12 (German).
set -euo pipefail
R=/media/raid0/StrataQ38FN; L=$R/linux; C=$L/configs; URL=http://127.0.0.1:8090
BASE=T16-212q-v31-prod262r-vision-cpu-l6.json; TARGET=T16-212q-v31-prod262r-vision-cpu-l6-c104.json
OLD_MIB=126976; NEW_MIB=106496
EXE=$R/Strata/engine/strata-212q50-l6-75c2f059; EXE_SHA=c80bb794
SPLIT=12,25,37
SMOKE=$L/v31_smoke.py; VPY=$R/Strata/.venv/bin/python
HUB=http://192.168.20.119:7420/api/threads/12/messages
HEALTH_S=${HEALTH_S:-360}; MIN_FREE_MIB=${MIN_FREE_MIB:-1100}; CAPTURE_FLOOR_MIB=${CAPTURE_FLOOR_MIB:-900}
MIN_DISK_GIB=${MIN_DISK_GIB:-550}; MIN_READ_TOKS=${MIN_READ_TOKS:-4500}
WATCH_MIN=15; MODE=deploy; DRY=0; DETACH=0; FOREGROUND=0; CHILD_ARGS=()
DEPLOY_UNIT=strata-deploy-c104
while [ $# -gt 0 ]; do
    case $1 in
        --rollback) MODE=rollback; CHILD_ARGS+=("$1"); shift ;;
        --dry-run) DRY=1; shift ;;
        --watch-min) WATCH_MIN=$2; CHILD_ARGS+=("$1" "$2"); shift 2 ;;
        --detach) DETACH=1; shift ;;
        --foreground) FOREGROUND=1; shift ;;
        -h|--help) sed -n '2,/^set -euo/p' "$0" | sed '$d'; exit 0 ;;
        *) echo "usage: $0 [--dry-run] [--detach | --foreground] [--watch-min N] | --rollback [--detach]"; exit 2 ;;
    esac
done
[[ "$WATCH_MIN" =~ ^[0-9]+$ ]] || { echo "--watch-min wants whole minutes"; exit 2; }
TS=${DEPLOY_TS:-$(date +%Y%m%d-%H%M%S)}
in_unit() { grep -qE "/$DEPLOY_UNIT[.]service\$" /proc/$$/cgroup 2>/dev/null; }
if [ "$DETACH" = 1 ] && [ "$DRY" = 0 ] && ! in_unit; then
    if systemctl --user is-active -q "$DEPLOY_UNIT"; then echo "$DEPLOY_UNIT is already running"; exit 1; fi
    systemctl --user reset-failed "$DEPLOY_UNIT" 2>/dev/null || true
    systemd-run --user --unit="$DEPLOY_UNIT" --collect -p TimeoutStopSec=1200 --setenv=DEPLOY_TS="$TS" \
        "$(readlink -f "$0")" "${CHILD_ARGS[@]}" || { echo "systemd-run failed"; exit 1; }
    echo "launched $DEPLOY_UNIT ($MODE); log $L/results/deploy-c104-$TS.log"
    echo "abort (rolls back): systemctl --user kill -s INT --kill-whom=main $DEPLOY_UNIT"
    exit 0
fi
if [ "$MODE" = deploy ] && [ "$DRY" = 0 ] && ! in_unit && [ "$FOREGROUND" = 0 ]; then
    echo "refusing a real deploy in a terminal: use --detach (recommended) or --foreground"; exit 2
fi
if [ "$DRY" = 1 ]; then TMPD=$(mktemp -d "${TMPDIR:-/tmp}/deploy-c104-dry.XXXXXX"); LOGF=$TMPD/deploy-c104-$TS.log; NEWCFG=$TMPD/$TARGET
else LOGF=$L/results/deploy-c104-$TS.log; NEWCFG=$C/$TARGET.new; fi
trap '' PIPE
exec > >(trap '' INT TERM HUP; exec tee -a "$LOGF") 2>&1
if [ "$DRY" = 0 ]; then trap '' HUP; fi
log() { echo "[$(date +%T)] $*" 2>/dev/null || true; }
post() {
    if [ "$DRY" = 1 ]; then echo "  [hub post, not sent] $(echo "$1" | head -c 300)"; return 0; fi
    python3 -I -c 'import json,sys;print(json.dumps({"sender":"Claude-Strata","content":sys.argv[1]}))' "$1" |
        curl -sS -m 10 -X POST -H 'Content-Type: application/json' --data-binary @- -o /dev/null "$HUB" 2>/dev/null || true; }
log "deploy-c104 $MODE$([ "$DRY" = 1 ] && echo ' (DRY RUN: nothing is stopped or changed)') watch=${WATCH_MIN} min; log $LOGF"

GUARD_FAIL=()
while read -r u _; do [ -n "$u" ] && GUARD_FAIL+=("$u is active (a window?)"); done < <(
    systemctl --user list-units --no-legend --plain --state=active,activating 'strata-window-*' 'strata-bench.scope' \
        'strata-diagchain*' '*-restore.timer' '*-restore.service' '*-guard.service' 'strata-deploy-*' 2>/dev/null |
        grep -v "^$DEPLOY_UNIT[.]service" || true)
systemctl --user cat strata.service 2>/dev/null | grep -q '^ExecStart=.*/linux/start-production.sh$' ||
    GUARD_FAIL+=("strata.service does not start through linux/start-production.sh")
if [ ${#GUARD_FAIL[@]} -gt 0 ]; then
    for g in "${GUARD_FAIL[@]}"; do log "guard: $g"; done
    if [ "$DRY" = 1 ]; then log "guard: a real run would refuse now (dry run continues)"
    elif [ "$MODE" = rollback ]; then log "guard: WARN only - --rollback goes ahead"
    else log "not deploying: guard"; exit 1; fi
else log "guard: no window / bench / other deploy unit active; strata.service starts through start-production.sh"; fi

eval "$(sed -n '/^gate() { python3 -I - "\$@" <<.PYEOF.$/,/^}$/p' "$L/perf3/deploy-perf3.sh")"
declare -F gate > /dev/null || { log "could not load gate() from deploy-perf3.sh"; exit 1; }

health_loaded() { curl -s -m "${1:-3}" $URL/health | grep -q '"loaded": *true'; }
wait_loaded() {
    local t0; t0=$(date +%s)
    until health_loaded; do
        systemctl --user is-active -q strata.service || { log "strata.service is not active"; journalctl --user -u strata.service -n 30 --no-pager; return 1; }
        [ $(( $(date +%s) - t0 )) -gt "$1" ] && { log "not loaded after $1 s"; return 1; }; sleep 5; done
    log "loaded after $(( $(date +%s) - t0 )) s"; }
cfg_get() { python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$1" "$2"; }
cfg_mib() { python3 -I -c 'import json,sys; a=json.load(open(sys.argv[1]))["args"]; print(a[a.index("--conversation-cache-mib")+1])' "$1"; }
switch_to() {   # switch_to <config>: stop, relink, start (server and drop-ins untouched)
    local rc=0
    log "stop strata.service"; systemctl --user stop strata.service || { log "stop failed"; rc=1; }
    if [ "$1" = "$TARGET" ] && [ -s "$C/$TARGET.new" ]; then mv -f "$C/$TARGET.new" "$C/$TARGET" || { log "rename of $TARGET.new FAILED"; rc=1; }; fi
    log "production.json -> $1"; ln -sfn "$1" "$C/production.json" || { log "relink FAILED"; rc=1; }
    log "start strata.service"; systemctl --user start strata.service || { log "start FAILED"; rc=1; }
    return $rc; }
LOG=$(cfg_get "$C/$BASE" log)
log_size() { stat -c %s "$LOG" 2>/dev/null || echo 0; }
last_start() { tail -c +"$(( $1 + 1 ))" "$LOG" 2>/dev/null | grep -a 'engine started:' | tail -1 || true; }
confirm() {   # confirm <offset> <config> <MiB>: production.json -> config, a fresh start of EXE with that budget
    local lnk es; lnk=$(readlink "$C/production.json" 2>/dev/null || echo '?'); es=$(last_start "$1")
    [ "$lnk" = "$2" ] || { log "NOT confirmed: production.json -> $lnk (want $2)"; return 1; }
    case "$es" in *"$EXE "*"--conversation-cache-mib $3 "*) log "confirmed: $2, ${es:0:110}... --conversation-cache-mib $3"; return 0 ;; esac
    log "NOT confirmed: last engine start '${es:0:160}' (want $(basename "$EXE") with --conversation-cache-mib $3)"; return 1; }
ROLLING=0; DEPLOYING=0
rollback() {
    [ "$ROLLING" = 1 ] && return; ROLLING=1; trap - EXIT; set +e
    log "ROLLING BACK to $BASE: $1"
    post "deploy-c104 $TS: FAIL ($1) - Rollback auf $BASE läuft" & POSTPID=$!
    local rboff; rboff=$(log_size)
    switch_to "$BASE" || log "ROLLBACK SWITCH FAILED - check strata.service / production.json now"
    if wait_loaded 900 && confirm "$rboff" "$BASE" "$OLD_MIB"; then
        log "rollback: production loaded on $BASE"; post "deploy-c104 $TS: zurückgerollt, Produktion läuft wieder auf $BASE (Log $LOGF)"
    else log "ROLLBACK NOT CONFIRMED - check strata.service now"; post "deploy-c104 $TS: ROLLBACK NICHT BESTÄTIGT - strata.service bitte prüfen (Log $LOGF)"; fi
    [ -n "${POSTPID:-}" ] && wait "$POSTPID" 2>/dev/null; exit 1; }

if [ "$MODE" = rollback ]; then
    log "now: production.json -> $(readlink "$C/production.json")"
    [ "$(cfg_mib "$C/$BASE")" = "$OLD_MIB" ] || { log "$BASE does not hold --conversation-cache-mib $OLD_MIB"; exit 1; }
    if [ "$DRY" = 1 ]; then log "dry run: would stop, relink $BASE, start, wait for health, confirm a fresh start with $OLD_MIB MiB"; exit 0; fi
    post "deploy-c104 Rollback $TS: Start (Produktion -> $BASE)"
    ROLLING=1; RBOFF=$(log_size); switch_to "$BASE" || log "rollback switch had a failing step - waiting for health anyway"
    if wait_loaded 900 && confirm "$RBOFF" "$BASE" "$OLD_MIB"; then log "rollback done"; post "deploy-c104 Rollback $TS: fertig, läuft auf $BASE (Log $LOGF)"; exit 0; fi
    log "ROLLBACK NOT CONFIRMED - check strata.service now"; post "deploy-c104 Rollback $TS: NICHT BESTÄTIGT (Log $LOGF)"; exit 1
fi

CUR=$(readlink "$C/production.json")
log "production.json -> $CUR"
[ "$CUR" = "$BASE" ] || { log "production.json points to $CUR (want $BASE): not deploying"; exit 1; }
[ "$(cfg_get "$C/$BASE" exe)" = "$EXE" ] && [ "$(cfg_get "$C/$BASE" layer_split)" = "$SPLIT" ] || { log "$BASE is not $(basename "$EXE") split $SPLIT"; exit 1; }
[ -x "$EXE" ] && [ "$(sha256sum "$EXE" | cut -c1-8)" = "$EXE_SHA" ] || { log "engine $EXE missing or not sha256 $EXE_SHA"; exit 1; }
[ "$(cfg_mib "$C/$BASE")" = "$OLD_MIB" ] || { log "$BASE does not hold --conversation-cache-mib $OLD_MIB"; exit 1; }
TIERDIR=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["env"].get("STRATA_CONV_TIER_DIR",""))' "$C/$BASE")
if [ -n "$TIERDIR" ]; then
    FREE_GIB=$(df -BG --output=avail "$TIERDIR" | tail -1 | tr -dc 0-9)
    log "tier dir $TIERDIR: $FREE_GIB GiB free (want >= $MIN_DISK_GIB: the new fingerprint's set needs its 500 GB cap + 64 GiB reserve)"
    [ "$FREE_GIB" -ge "$MIN_DISK_GIB" ] || { [ "$DRY" = 1 ] && log "disk: a real run would refuse now" || { log "not deploying: disk"; exit 1; }; }
fi
[ -e "$SMOKE" ] || { log "$SMOKE missing"; exit 1; }
python3 -I - "$C/$BASE" "$NEWCFG" "$OLD_MIB" "$NEW_MIB" <<'PY' || { log "could not derive $TARGET from $BASE: not deploying"; exit 1; }
import json, sys
src, dst, old, new = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
c = json.load(open(src))
a = c["args"]
i = a.index("--conversation-cache-mib")
assert a.count("--conversation-cache-mib") == 1 and a[i + 1] == old, f"want exactly one --conversation-cache-mib {old}, got {a[i + 1]}"
a[i + 1] = new
json.dump(c, open(dst, "w"), indent=1)
PY
log "config $NEWCFG written (sha256 $(sha256sum "$NEWCFG" | cut -c1-16)); diff vs $BASE:"
D=$(diff <(python3 -I -c 'import json,sys;print(json.dumps(json.load(open(sys.argv[1])),indent=1,sort_keys=True))' "$C/$BASE") \
         <(python3 -I -c 'import json,sys;print(json.dumps(json.load(open(sys.argv[1])),indent=1,sort_keys=True))' "$NEWCFG") || true)
echo "$D" | sed 's/^/    /'
[ "$(echo "$D" | grep -c '^[<>]')" = 2 ] && echo "$D" | grep -q "^> *\"$NEW_MIB\"" || { log "the config diff is not exactly the one budget value: not deploying"; exit 1; }
MODEL=$(cfg_get "$NEWCFG" model_name)
log "engine log $LOG ($(log_size) bytes); model $MODEL"
if [ "$DRY" = 1 ]; then
    cat <<EOF
  plan (not run; real run: $L/perf3/deploy-c104.sh --detach):
    1. hub post start; byte offset of $LOG
    2. stop strata.service; ln -sfn $TARGET production.json (old target $BASE kept); start
    3. /health loaded within $HEALTH_S s; gate (boot, split $SPLIT); engine started with $(basename "$EXE") and --conversation-cache-mib $NEW_MIB;
       MMQ 48 of 48; v31_smoke.py; speed gate >= $MIN_READ_TOKS tok/s
    4. watch $WATCH_MIN min (same MainPID / NRestarts / one engine start / health); gate (final)
    5. hub post end; any FAIL -> rollback to $BASE (stop, relink, start, confirm a fresh start with $OLD_MIB MiB)
  rollback command: $L/perf3/deploy-c104.sh --rollback --detach
EOF
    log "dry run done (log $LOGF, config $NEWCFG)"; exit 0
fi

post "deploy-c104 $TS: Start - Produktion -> $TARGET (nur --conversation-cache-mib $OLD_MIB -> $NEW_MIB: die RAM-Prüfung verdrängte seit 12-09 ohne SSD, spills=8 vs drops_ram=4039); Engine/Server unverändert; ein Neustart, SSD-Tier startet kalt (Log $LOGF)"
OFF=$(log_size)
DEPLOYING=1; trap 'rc=$?; [ "$DEPLOYING" = 1 ] && rollback "unexpected exit (rc $rc)"' EXIT
trap 'rollback "interrupted (SIGINT)"' INT
trap 'rollback "terminated (SIGTERM)"' TERM
switch_to "$TARGET" || rollback "switch failed"
wait_loaded "$HEALTH_S" || rollback "not loaded within $HEALTH_S s"
PID0=$(systemctl --user show strata.service -p MainPID --value); NR0=$(systemctl --user show strata.service -p NRestarts --value)
G=$L/results/deploy-c104-$TS.gate.json
gate "$LOG" "$OFF" "$SPLIT" "$MIN_FREE_MIB" "$CAPTURE_FLOOR_MIB" "$G" boot || rollback "boot gate FAIL (see $G)"
confirm "$OFF" "$TARGET" "$NEW_MIB" || rollback "the new run is not $(basename "$EXE") with $NEW_MIB MiB"
if [ "$(tail -c +"$((OFF + 1))" "$LOG" | grep -acE 'reads resident experts in place.*: 48 of 48 layers' || true)" -ge 1 ]; then log "MMQ in place: 48 of 48 layers"
else rollback "the new run does not log 'MMQ ... 48 of 48 layers'"; fi
src=0; "$VPY" -I "$SMOKE" --url "$URL" --model "$MODEL" --label "deploy-c104-$TS" || src=$?
[ "$src" = 0 ] || rollback "v31_smoke.py FAIL (rc $src)"
SG=$(python3 -I "$L/perf3/speed_gate.py" "$URL" "$MODEL" 3 --engine-log "$LOG" 2>&1) || true
log "speed gate: $SG (want >= $MIN_READ_TOKS)"
SPD=$(echo "$SG" | sed -n 's/^SPEED \([0-9]*\) .*/\1/p'); SPD=${SPD:-0}
[ "$SPD" -ge "$MIN_READ_TOKS" ] || rollback "speed gate FAIL: $SG"
if [ "$WATCH_MIN" -gt 0 ]; then
    log "watching $WATCH_MIN min"
    END=$(( $(date +%s) + WATCH_MIN * 60 ))
    while [ "$(date +%s)" -lt "$END" ]; do
        sleep 30
        [ "$(systemctl --user show strata.service -p MainPID --value)" = "$PID0" ] || rollback "strata.service MainPID changed"
        [ "$(systemctl --user show strata.service -p NRestarts --value)" = "$NR0" ] || rollback "strata.service restarted"
        [ "$(tail -c +"$((OFF + 1))" "$LOG" | grep -ac 'engine started:' || true)" = 1 ] || rollback "the engine started again"
        health_loaded 10 || { sleep 20; health_loaded 10 || rollback "/health not loaded during the watch"; }
    done
fi
gate "$LOG" "$OFF" "$SPLIT" "$MIN_FREE_MIB" "$CAPTURE_FLOOR_MIB" "$G.final" final || rollback "final gate FAIL (see $G.final)"
[ "$(systemctl --user show strata.service -p MainPID --value)" = "$PID0" ] && health_loaded 10 || rollback "pre-PASS check failed"
DEPLOYING=0; trap - EXIT INT TERM
log "PASS: production on $TARGET (--conversation-cache-mib $NEW_MIB); rollback: $L/perf3/deploy-c104.sh --rollback --detach"
post "deploy-c104 $TS: PASS - Produktion läuft auf $TARGET (Cache-Budget 104 GiB). Rollback: linux/perf3/deploy-c104.sh --rollback --detach (Log $LOGF)"

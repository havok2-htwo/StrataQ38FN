#!/usr/bin/env bash
# Production: L1a REBUILT with STRATA_ORCA_Q4KS_MMQ=ON (2026-12-05). The first l1a binary (ba7a7d32, sha 171cd433)
# was built with the flag OFF: "prompt MMQ reads resident experts in place: 15 of 48 layers" (perf3: 48 of 48), cold
# prompt reads ~2.6x slower (linux/results/admov-20261205/REPORT.md).  Same source, same config + env as the l1a deploy,
# only "exe" differs.  Extra gates: the build cache's STRATA_* options equal p1pace's; the new run logs "48 of 48".
# Was: L1a (GPU window 2026-12-03 19:40, linux/results/l1a-window-20261203-193953, arm CANCEL; READING.md).
#   engine  strata-212q50-l1a-ba7a7d32 (= production's p1pace source 0783b1fc + 6 commits: STRATA_PARK_CKPT_CANCEL,
#           STRATA_PARK_FREE_DEFER (stays OFF), timing log lines)
#   config  T16-212q-v31-prod262r-vision-cpu-l1a.json = production's T16-212q-v31-prod262r-vision-cpu-perf3.json with ONLY
#           "exe" -> the l1a binary and env STRATA_PARK_CKPT_CANCEL=1; checked against the window's CANCEL/config.json
#           (may differ only in port / log / STRATA_CONV_TIER_DIR)
#   server  unchanged (Strata-143-prod @07322ee1), drop-ins unchanged
# One stop/start of strata.service.  The SSD tier fingerprint changes (binary + one STRATA_* var): the tier starts cold,
# and every file of the old fingerprint becomes foreign - the deploy refuses with less than MIN_DISK_GIB free on the
# tier's disk (the tier keeps a 64 GiB reserve and would write nothing).  Set the switch once: toggling it later
# cold-starts the tier again.
#
#   ./deploy-l1a.sh --detach [--watch-min N | --no-watch]   deploy, gate, smoke, watch; any failure -> rollback
#   ./deploy-l1a.sh --dry-run                               read-only checks + plan; stops / changes nothing
#   ./deploy-l1a.sh --rollback [--detach]                   production.json -> the perf3 config, restart, health
# Gates after the start (FAIL -> rollback): /health loaded within HEALTH_S; the new run's engine log: engine started with
# the l1a exe, split 12,25,37, no loans / borrows, 100 % experts resident, 4 spec lanes, VRAM free floors (as deploy-perf3);
# v31_smoke.py against 8090; N minutes of serving without an engine restart; final gate.  After the watch: INFO count of
# 'capture stopped' lines with ckpt_cancel=1 (they need a solo->batch switch, so 0 is not a failure).
# Log: linux/results/deploy-l1a-<ts>.log; start / end to AITalk hub thread 12.
set -euo pipefail
R=/media/raid0/StrataQ38FN; L=$R/linux; C=$L/configs; URL=http://127.0.0.1:8090
BASE=T16-212q-v31-prod262r-vision-cpu-perf3.json; TARGET=T16-212q-v31-prod262r-vision-cpu-l1amq.json; OLD_L1A=T16-212q-v31-prod262r-vision-cpu-l1a.json
SRV=$R/Strata-143-prod; SRV_HEAD=07322ee1
EXE_OLD=$R/Strata/engine/strata-212q50-p1pace-43299e95
EXE=$R/Strata/engine/strata-212q50-l1amq-ba7a7d32; EXE_SHA=${EXE_SHA:?set EXE_SHA}
BUILD_NEW=$R/Strata-212q50-l1a/build-mmq; BUILD_REF=$R/Strata-212q50-p1pace/build
SPLIT=12,25,37
REF_WIN=${REF_WIN:-$L/results/l1a-window-20261203-193953}; REF_ARM=CANCEL
SMOKE=$L/v31_smoke.py; VPY=$R/Strata/.venv/bin/python
HUB=http://192.168.20.119:7420/api/threads/12/messages
HEALTH_S=${HEALTH_S:-360}; MIN_FREE_MIB=${MIN_FREE_MIB:-1100}; CAPTURE_FLOOR_MIB=${CAPTURE_FLOOR_MIB:-900}
MIN_DISK_GIB=${MIN_DISK_GIB:-200}
WATCH_MIN=15; MODE=deploy; DRY=0; DETACH=0; FOREGROUND=0; CHILD_ARGS=()
DEPLOY_UNIT=strata-deploy-l1amq
while [ $# -gt 0 ]; do
    case $1 in
        --rollback) MODE=rollback; CHILD_ARGS+=("$1"); shift ;;
        --dry-run) DRY=1; shift ;;
        --watch-min) WATCH_MIN=$2; CHILD_ARGS+=("$1" "$2"); shift 2 ;;
        --no-watch) WATCH_MIN=0; CHILD_ARGS+=("$1"); shift ;;
        --detach) DETACH=1; shift ;;
        --foreground) FOREGROUND=1; shift ;;
        -h|--help) sed -n '2,/^set -euo/p' "$0" | sed '$d'; exit 0 ;;
        *) echo "usage: $0 [--dry-run] [--detach | --foreground] [--watch-min N | --no-watch] | --rollback [--detach]"; exit 2 ;;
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
    echo "launched $DEPLOY_UNIT ($MODE); log $L/results/deploy-l1amq-$TS.log"
    echo "follow:  tail -f $L/results/deploy-l1amq-$TS.log   (or journalctl --user -fu $DEPLOY_UNIT)"
    echo "abort (rolls back): systemctl --user kill -s INT --kill-whom=main $DEPLOY_UNIT"
    exit 0
fi
if [ "$MODE" = deploy ] && [ "$DRY" = 0 ] && ! in_unit && [ "$FOREGROUND" = 0 ]; then
    echo "refusing a real deploy in a terminal: use --detach (recommended) or --foreground"; exit 2
fi
if [ "$DRY" = 1 ]; then TMPD=$(mktemp -d "${TMPDIR:-/tmp}/deploy-l1amq-dry.XXXXXX"); LOGF=$TMPD/deploy-l1amq-$TS.log; NEWCFG=$TMPD/$TARGET
else LOGF=$L/results/deploy-l1amq-$TS.log; NEWCFG=$C/$TARGET.new; fi
trap '' PIPE
exec > >(trap '' INT TERM HUP; exec tee -a "$LOGF") 2>&1
if [ "$DRY" = 0 ]; then trap '' HUP; fi
log() { echo "[$(date +%T)] $*" 2>/dev/null || true; }
post() {
    if [ "$DRY" = 1 ]; then echo "  [hub post, not sent] $(echo "$1" | head -c 300)"; return 0; fi
    python3 -I -c 'import json,sys;print(json.dumps({"sender":"Claude-Strata","content":sys.argv[1]}))' "$1" |
        curl -sS -m 10 -X POST -H 'Content-Type: application/json' --data-binary @- -o /dev/null "$HUB" 2>/dev/null || true; }
ROLLBACK_CMD="$L/perf3/deploy-l1amq.sh --rollback --detach"
log "deploy-l1amq $MODE$([ "$DRY" = 1 ] && echo ' (DRY RUN: nothing is stopped or changed)') watch=${WATCH_MIN} min; log $LOGF"

# ---------------------------------------------------------------- guards (read only)
GUARD_FAIL=()
pgrep -f 'window-[A-Za-z0-9_-]*\.sh' >/dev/null && GUARD_FAIL+=("a window script is running")
while read -r u _; do [ -n "$u" ] && GUARD_FAIL+=("$u is active (a window?)"); done < <(
    systemctl --user list-units --no-legend --plain --state=active,activating 'strata-window-*' 'strata-bench.scope' \
        '*-restore.timer' '*-restore.service' '*-guard.service' 2>/dev/null || true)
systemctl --user cat strata.service 2>/dev/null | grep -q "^WorkingDirectory=$SRV\$" || GUARD_FAIL+=("strata.service does not run from $SRV")
if [ ${#GUARD_FAIL[@]} -gt 0 ]; then
    for g in "${GUARD_FAIL[@]}"; do log "guard: $g"; done
    [ "$DRY" = 1 ] && log "guard: a real run would refuse now (dry run continues)" || { log "not deploying: guard"; exit 1; }
else log "guard: no window / bench unit active, strata.service runs from $SRV"; fi

# ---------------------------------------------------------------- gate (the deploy-perf3 gate, sourced from it)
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
switch_to() {   # switch_to <config>: stop, relink, start (server and drop-ins untouched)
    local rc=0
    log "stop strata.service"; systemctl --user stop strata.service || { log "stop failed"; rc=1; }
    if [ "$1" = "$TARGET" ] && [ -s "$C/$TARGET.new" ]; then mv -f "$C/$TARGET.new" "$C/$TARGET" || { log "rename of $TARGET.new FAILED"; rc=1; }; fi
    log "production.json -> $1"; ln -sfn "$1" "$C/production.json" || { log "relink FAILED"; rc=1; }
    log "start strata.service"; systemctl --user start strata.service || { log "start FAILED"; rc=1; }
    return $rc; }
ROLLING=0; DEPLOYING=0
rollback() {
    [ "$ROLLING" = 1 ] && return; ROLLING=1; trap - EXIT; set +e
    log "ROLLING BACK to $BASE: $1"
    post "deploy-l1amq $TS: FAIL ($1) - rolling back to $BASE" &
    switch_to "$BASE" || log "ROLLBACK SWITCH FAILED - check strata.service / production.json now"
    if wait_loaded 900; then log "rollback: production loaded on $BASE"; post "deploy-l1amq $TS: rolled back, production loaded on $BASE (log $LOGF)"
    else log "ROLLBACK START FAILED - check strata.service now"; post "deploy-l1amq $TS: ROLLBACK START FAILED - strata.service needs a look (log $LOGF)"; fi
    wait; exit 1; }

# ---------------------------------------------------------------- --rollback
if [ "$MODE" = rollback ]; then
    log "now: production.json -> $(readlink "$C/production.json")"
    [ -e "$C/$BASE" ] || { log "$C/$BASE missing"; exit 1; }
    if [ "$DRY" = 1 ]; then log "dry run: would stop, relink $BASE, start, wait for health"; exit 0; fi
    post "deploy-l1amq rollback $TS: start (production -> $BASE)"
    ROLLING=1; switch_to "$BASE" || log "rollback switch had a failing step - waiting for health anyway"
    if wait_loaded 900; then log "rollback done: production on $BASE"; post "deploy-l1amq rollback $TS: done, loaded (log $LOGF)"; exit 0; fi
    log "ROLLBACK START FAILED - check strata.service now"; post "deploy-l1amq rollback $TS: START FAILED (log $LOGF)"; exit 1
fi

# ---------------------------------------------------------------- checks (read only, except the new config file)
CUR=$(readlink "$C/production.json")
log "production.json -> $CUR; server $SRV @ $(git -C "$SRV" rev-parse --short=8 HEAD)"
case "$CUR" in "$BASE"|"$TARGET"|"$OLD_L1A") ;; *) log "production.json points to $CUR (want $BASE): not deploying"; exit 1 ;; esac
[ "$(cfg_get "$C/$BASE" exe)" = "$EXE_OLD" ] && [ "$(cfg_get "$C/$BASE" layer_split)" = "$SPLIT" ] ||
    { log "$BASE is not $(basename "$EXE_OLD") split $SPLIT"; exit 1; }
[ "$(git -C "$SRV" rev-parse --short=8 HEAD)" = "$SRV_HEAD" ] || { log "$SRV is not at $SRV_HEAD"; exit 1; }
[ -x "$EXE" ] && [ "$(sha256sum "$EXE" | cut -c1-8)" = "$EXE_SHA" ] || { log "engine $EXE missing or not sha256 $EXE_SHA"; exit 1; }
log "engine $(basename "$EXE") sha256 $(sha256sum "$EXE" | cut -c1-16)"
opts() { grep -E '^(STRATA_[A-Z0-9_]+|CMAKE_BUILD_TYPE|CMAKE_CUDA_ARCHITECTURES|CMAKE_CUDA_FLAGS[A-Z_]*|CMAKE_CXX_FLAGS[A-Z_]*|CMAKE_C_FLAGS[A-Z_]*):' "$1/CMakeCache.txt" |
    grep -vE '^STRATA_(BENCH|ORACLE|GGML_DIR|SDE|PLE_FIXTURE_DIR)' | sed 's/:[A-Z]*=/=/' | sort; }   # Gemini-Neon #23509: also build type / arch / flags
if ! d=$(diff <(opts "$BUILD_REF") <(opts "$BUILD_NEW")); then log "build options differ from p1pace (prod perf3):"; echo "$d" | sed 's/^/    /'; exit 1; fi
log "build options: all STRATA_* equal to p1pace's ($(opts "$BUILD_NEW" | wc -l) options; ORCA_Q4KS_MMQ $(grep -o 'STRATA_ORCA_Q4KS_MMQ:BOOL=[A-Z]*' "$BUILD_NEW/CMakeCache.txt"))"
cmp -s "$BUILD_NEW/strata" "$EXE" || { log "$EXE is not $BUILD_NEW/strata"; exit 1; }
for k in STRATA_PARK_CKPT_CANCEL STRATA_PARK_FREE_DEFER; do
    systemctl --user show strata.service -p Environment --value | grep -q "$k" && { log "$k is set in strata.service's env / a drop-in (it belongs in the config only)"; exit 1; }; done
TIERDIR=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["env"].get("STRATA_CONV_TIER_DIR",""))' "$C/$BASE")
if [ -n "$TIERDIR" ]; then
    FREE_GIB=$(df -BG --output=avail "$TIERDIR" | tail -1 | tr -dc 0-9)
    log "tier dir $TIERDIR: $FREE_GIB GiB free (want >= $MIN_DISK_GIB; the tier keeps a 64 GiB reserve)"
    [ "$FREE_GIB" -ge "$MIN_DISK_GIB" ] || { [ "$DRY" = 1 ] && log "disk: a real run would refuse now (dry run continues)" || { log "not deploying: free the tier's disk first (old-fingerprint files)"; exit 1; }; }
fi
[ -e "$SMOKE" ] || { log "$SMOKE missing"; exit 1; }
python3 -I - "$C/$BASE" "$NEWCFG" "$EXE" <<'PY'
import json, sys
src, dst, exe = sys.argv[1:4]
c = json.load(open(src))
c["exe"] = exe
assert "STRATA_PARK_CKPT_CANCEL" not in c["env"] and "STRATA_PARK_FREE_DEFER" not in c["env"], "an l1a switch is already in the config"
c["env"]["STRATA_PARK_CKPT_CANCEL"] = "1"
json.dump(c, open(dst, "w"), indent=1)
PY
log "config $NEWCFG written (sha256 $(sha256sum "$NEWCFG" | cut -c1-16)); diff vs $BASE:"
diff <(python3 -I -c 'import json,sys;print(json.dumps(json.load(open(sys.argv[1])),indent=1,sort_keys=True))' "$C/$BASE") \
     <(python3 -I -c 'import json,sys;print(json.dumps(json.load(open(sys.argv[1])),indent=1,sort_keys=True))' "$NEWCFG") | sed 's/^/    /' || true
REFCFG=$REF_WIN/$REF_ARM/config.json
python3 -I - "$NEWCFG" "$REFCFG" <<'PY' || { log "the new config differs from the measured $REF_ARM arm beyond port / log / STRATA_CONV_TIER_DIR: not deploying"; exit 1; }
import json, sys
a, b = (json.load(open(p)) for p in sys.argv[1:3])
def flat(d, p=""):
    out = {}
    for k, v in d.items():
        if isinstance(v, dict): out.update(flat(v, p + k + "."))
        else: out[p + k] = v
    return out
fa, fb = flat(a), flat(b)
diff = sorted(k for k in set(fa) | set(fb) if fa.get(k, "<absent>") != fb.get(k, "<absent>"))
for k in diff: print(f"    {k}: deploy {fa.get(k, '<absent>')!r} | arm {fb.get(k, '<absent>')!r}")
ok = set(diff) <= {"port", "log", "env.STRATA_CONV_TIER_DIR", "exe"}
print(f"==> config vs {sys.argv[2]}: differs in {', '.join(diff) or 'nothing'} {'PASS' if ok else 'FAIL'}")
sys.exit(0 if ok else 1)
PY
LOG=$(cfg_get "$NEWCFG" log); MODEL=$(cfg_get "$NEWCFG" model_name)
log "engine log $LOG ($(stat -c %s "$LOG" 2>/dev/null || echo 0) bytes); model $MODEL"

if [ "$DRY" = 1 ]; then
    G=$(mktemp -d "${TMPDIR:-/tmp}/deploy-l1amq-gate.XXXXXX")
    gate "$REF_WIN/$REF_ARM/engine.log" 0 "$SPLIT" "$MIN_FREE_MIB" "$CAPTURE_FLOOR_MIB" "$G/a.json" boot | sed 's/^/  self-test ('"$REF_ARM"' engine.log, want PASS): /' || true
    echo "  self-test: ckpt_cancel=1 capture lines in $REF_ARM engine.log: $(grep -ac 'capture stopped.*ckpt_cancel=1' "$REF_WIN/$REF_ARM/engine.log" || true) (INFO, >0 expected)"
    rm -rf "$G"
    cat <<EOF
  plan (not run; launch the real run with: EXE_SHA=$EXE_SHA $L/perf3/deploy-l1amq.sh --detach):
    1. hub post start; byte offset of $LOG
    2. systemctl --user stop strata.service
    3. ln -sfn $TARGET $C/production.json   (old target $BASE kept)
    4. systemctl --user start strata.service; /health loaded within $HEALTH_S s
    5. gate (boot); engine started with $(basename "$EXE"); v31_smoke.py --url $URL --model $MODEL
    6. watch $WATCH_MIN min (MainPID / NRestarts / one engine start / health), gate (final), INFO ckpt_cancel=1 lines
    7. hub post end; any FAIL -> rollback: stop, relink $BASE, start, health
  rollback command: $ROLLBACK_CMD
EOF
    log "dry run done (log $LOGF, config $NEWCFG)"; exit 0
fi

# ---------------------------------------------------------------- deploy
post "deploy-l1amq $TS: start - production -> $TARGET (l1a-ba7a7d32, STRATA_PARK_CKPT_CANCEL=1), server unchanged; one restart, SSD tier starts cold (log $LOGF)"
OFF=$(stat -c %s "$LOG" 2>/dev/null || echo 0)
DEPLOYING=1; trap 'rc=$?; [ "$DEPLOYING" = 1 ] && rollback "unexpected exit (rc $rc)"' EXIT
trap 'rollback "interrupted (SIGINT)"' INT
trap 'rollback "terminated (SIGTERM)"' TERM
switch_to "$TARGET" || rollback "switch failed"
wait_loaded "$HEALTH_S" || rollback "not loaded within $HEALTH_S s"
PID0=$(systemctl --user show strata.service -p MainPID --value); NR0=$(systemctl --user show strata.service -p NRestarts --value)
G=$L/results/deploy-l1a-$TS.gate.json
gate "$LOG" "$OFF" "$SPLIT" "$MIN_FREE_MIB" "$CAPTURE_FLOOR_MIB" "$G" boot || rollback "boot gate FAIL (see $G)"
ES=$(grep -am1 'engine started:' < <(tail -c +"$((OFF + 1))" "$LOG") || true)
if [ "$(tail -c +$((OFF+1)) "$LOG" | grep -ac 'reads resident experts in place.*: 48 of 48 layers')" -ge 1 ]; then log "MMQ in place: 48 of 48 layers"; else rollback "the new run does not log 'MMQ ... 48 of 48 layers'"; fi
case "$ES" in *"$EXE "*) log "new run: ${ES:0:140}" ;; *) rollback "the new run's engine is not $(basename "$EXE")" ;; esac
src=0; "$VPY" -I "$SMOKE" --url "$URL" --model "$MODEL" --label "deploy-l1a-$TS" || src=$?
[ "$src" = 0 ] || rollback "v31_smoke.py FAIL (rc $src)"
# speed gate (Gemini-Neon #23509): cold ~8k-token reads must run at p1pace speed (>= 5000 tok/s there; the 15/48 binary ~2100)
SPD=$(python3 -I - "$URL" "$MODEL" <<'PY'
import json, random, sys, time, urllib.request
url, model = sys.argv[1], sys.argv[2]
words = "alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima mike november oscar papa quebec romeo".split()
ts = []
for rep in range(3):
    rnd = random.Random(time.time_ns())
    text = f"speed gate {time.time_ns()} " + " ".join(rnd.choice(words) + str(rnd.randint(0, 99)) for _ in range(3000))
    body = json.dumps({"model": model, "prompt": text, "max_tokens": 1, "temperature": 0}).encode()
    t0 = time.time()
    r = json.load(urllib.request.urlopen(urllib.request.Request(url + "/v1/completions", body, {"Content-Type": "application/json"}), timeout=120))
    dt = time.time() - t0; n = (r.get("usage") or {}).get("prompt_tokens") or 0
    ts.append(n / dt if dt > 0 else 0)
ts.sort(); print(f"{ts[1]:.0f}")
PY
) || SPD=0
log "speed gate: cold ~8k-token read median ${SPD} tok/s (want >= ${MIN_READ_TOKS:-3800}; p1pace ~5500 incl. HTTP, broken build ~2100)"
[ "${SPD:-0}" -ge "${MIN_READ_TOKS:-3800}" ] || rollback "speed gate FAIL: ${SPD} tok/s cold read"

if [ "$WATCH_MIN" -gt 0 ]; then
    T0=$(date +%s)
    log "watch: $WATCH_MIN min of serving from now (MainPID $PID0, NRestarts $NR0)"; bad=0
    while [ $(( $(date +%s) - T0 )) -lt $(( WATCH_MIN * 60 )) ]; do
        systemctl --user is-active -q strata.service || rollback "strata.service not active during the watch"
        [ "$(systemctl --user show strata.service -p MainPID --value)" = "$PID0" ] || rollback "server restarted (MainPID changed)"
        [ "$(systemctl --user show strata.service -p NRestarts --value)" = "$NR0" ] || rollback "systemd restarted strata.service"
        n=$(tail -c +"$((OFF + 1))" "$LOG" | grep -ac 'engine started:' || true)
        [ "$n" = 1 ] || rollback "engine restarted ($n engine starts in the new run)"
        hrc=0; health_loaded 10 || hrc=$?
        if [ "$hrc" = 0 ]; then bad=0; else bad=$((bad + 1)); log "watch: /health miss $bad/8 (rc $hrc)"
            [ "$bad" -ge 8 ] && rollback "health not loaded 8 checks in a row"; fi
        sleep 15; done
    gate "$LOG" "$OFF" "$SPLIT" "$MIN_FREE_MIB" "$CAPTURE_FLOOR_MIB" "$G" final || rollback "final gate FAIL after the watch (see $G)"
else log "watch skipped (--no-watch)"; fi
log "INFO: capture stopped lines with ckpt_cancel=1 so far: $(tail -c +"$((OFF + 1))" "$LOG" | grep -ac 'capture stopped.*ckpt_cancel=1' || true) (need a solo->batch switch)"
DEPLOYING=0; trap - EXIT INT TERM
log "l1a live: PASS - production.json -> $TARGET"
post "deploy-l1amq $TS: PASS - production on $TARGET (l1a-ba7a7d32, STRATA_PARK_CKPT_CANCEL=1); rollback: $ROLLBACK_CMD"
echo "rollback command: $ROLLBACK_CMD"

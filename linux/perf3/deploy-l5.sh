#!/usr/bin/env bash
# Production: L5 - slot give-back FROM A CHECKPOINT copied device to device (STRATA_SLOT_GIVEBACK_DIRECT=1; needs
# STRATA_SLOT_COPY_DIRECT=1, already in production).  Byte-identical to today (same bytes, same places, same order).
# Evidence: GPU window linux/results/l5-window-20261205-022000 (19/20, FAIL only on the (e) 128K full control, L5 faster
# than the band) and the pre-registered confirmatory re-run linux/results/l5-window-20261205-053000: decide PASS
# (128K copy 1181 -> 106 ms, T2 TTFT -1.07 s, identity 28/28, hash 22/22, verify 22 ok / 0 ERR, (e) upper PASS).
#   engine  strata-212q50-l5-1a654245 (branch g3-212-q50-l5 = production's l1a source ba7a7d32 + 4 commits; built with
#           STRATA_ORCA_Q4KS_MMQ ON, sha256 494e2257; patches linux/patches/v0.2.12-l5/)
#   config  T16-212q-v31-prod262r-vision-cpu-l5.json = production's T16-212q-v31-prod262r-vision-cpu-l1amq.json with ONLY
#           "exe" -> the l5 binary and env STRATA_SLOT_GIVEBACK_DIRECT=1; checked against the window's L5/config.json
#           (may differ only in exe-independent port / log / STRATA_CONV_TIER_DIR)
#   server  unchanged (Strata-143-prod @07322ee1), drop-ins unchanged
# One stop/start of strata.service.  The SSD tier fingerprint changes (binary + one STRATA_* var): the tier starts cold.
# The deploy refuses with less than MIN_DISK_GIB free on the tier's disk.
#
#   ./deploy-l5.sh --detach [--watch-min N | --no-watch]   deploy, gate, smoke, speed, watch; any failure -> rollback
#   ./deploy-l5.sh --dry-run                               read-only checks + plan; stops / changes nothing
#   ./deploy-l5.sh --rollback [--detach]                   production.json -> the l1amq config, restart, health
# Gates after the start (FAIL -> rollback): /health loaded within HEALTH_S; the new run's engine log: engine started with
# the l5 exe, 'STRATA_SLOT_GIVEBACK_DIRECT=1 (verify=0, slot copy direct=1)', MMQ 48 of 48, split 12,25,37, no loans /
# borrows, 100 % experts resident, 4 spec lanes, VRAM free floors; v31_smoke.py; speed gate; N minutes of serving without
# an engine restart; final gate.  Path proof (WARN only, PATH_PROOF=0 skips): one forced 9K turn / chain give-back must
# log path=direct-ckpt (l5_giveback_bench.py --production-proof, ~45 s).  After the watch: INFO count of 'path=direct-ckpt' give-backs (and any non-direct paths).
# Log: linux/results/deploy-l5-<ts>.log; start / end to AITalk hub thread 12.
set -euo pipefail
R=/media/raid0/StrataQ38FN; L=$R/linux; C=$L/configs; URL=http://127.0.0.1:8090
BASE=T16-212q-v31-prod262r-vision-cpu-l1amq.json; TARGET=T16-212q-v31-prod262r-vision-cpu-l5.json
SRV=$R/Strata-143-prod; SRV_HEAD=07322ee1
EXE_OLD=$R/Strata/engine/strata-212q50-l1amq-ba7a7d32
EXE=$R/Strata/engine/strata-212q50-l5-1a654245; EXE_SHA=${EXE_SHA:-494e2257}
BUILD_NEW=$R/Strata-212q50-l5/build; BUILD_REF=$R/Strata-212q50-l1a/build-mmq
SPLIT=12,25,37
GB_LINE='STRATA_SLOT_GIVEBACK_DIRECT=1 (verify=0, slot copy direct=1)'   # the l5 binary's startup line
REF_WIN=${REF_WIN:-$L/results/l5-window-20261205-053000}; REF_ARM=L5
SMOKE=$L/v31_smoke.py; VPY=$R/Strata/.venv/bin/python
HUB=http://192.168.20.119:7420/api/threads/12/messages
HEALTH_S=${HEALTH_S:-360}; MIN_FREE_MIB=${MIN_FREE_MIB:-1100}; CAPTURE_FLOOR_MIB=${CAPTURE_FLOOR_MIB:-900}
MIN_DISK_GIB=${MIN_DISK_GIB:-550}
WATCH_MIN=15; MODE=deploy; DRY=0; DETACH=0; FOREGROUND=0; CHILD_ARGS=()
DEPLOY_UNIT=strata-deploy-l5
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
    echo "launched $DEPLOY_UNIT ($MODE); log $L/results/deploy-l5-$TS.log"
    echo "follow:  tail -f $L/results/deploy-l5-$TS.log   (or journalctl --user -fu $DEPLOY_UNIT)"
    echo "abort (rolls back): systemctl --user kill -s INT --kill-whom=main $DEPLOY_UNIT"
    exit 0
fi
if [ "$MODE" = deploy ] && [ "$DRY" = 0 ] && ! in_unit && [ "$FOREGROUND" = 0 ]; then
    echo "refusing a real deploy in a terminal: use --detach (recommended) or --foreground"; exit 2
fi
if [ "$DRY" = 1 ]; then TMPD=$(mktemp -d "${TMPDIR:-/tmp}/deploy-l5-dry.XXXXXX"); LOGF=$TMPD/deploy-l5-$TS.log; NEWCFG=$TMPD/$TARGET
else LOGF=$L/results/deploy-l5-$TS.log; NEWCFG=$C/$TARGET.new; fi
trap '' PIPE
exec > >(trap '' INT TERM HUP; exec tee -a "$LOGF") 2>&1
if [ "$DRY" = 0 ]; then trap '' HUP; fi
log() { echo "[$(date +%T)] $*" 2>/dev/null || true; }
post() {
    if [ "$DRY" = 1 ]; then echo "  [hub post, not sent] $(echo "$1" | head -c 300)"; return 0; fi
    python3 -I -c 'import json,sys;print(json.dumps({"sender":"Claude-Strata","content":sys.argv[1]}))' "$1" |
        curl -sS -m 10 -X POST -H 'Content-Type: application/json' --data-binary @- -o /dev/null "$HUB" 2>/dev/null || true; }
ROLLBACK_CMD="$L/perf3/deploy-l5.sh --rollback --detach"
log "deploy-l5 $MODE$([ "$DRY" = 1 ] && echo ' (DRY RUN: nothing is stopped or changed)') watch=${WATCH_MIN} min; log $LOGF"

# ---------------------------------------------------------------- guards (read only)
GUARD_FAIL=()
pgrep -f 'window-[A-Za-z0-9_-]*\.sh' >/dev/null && GUARD_FAIL+=("a window script is running")
while read -r u _; do [ -n "$u" ] && GUARD_FAIL+=("$u is active (a window?)"); done < <(
    systemctl --user list-units --no-legend --plain --state=active,activating 'strata-window-*' 'strata-bench.scope' \
        '*-restore.timer' '*-restore.service' '*-guard.service' 2>/dev/null || true)
systemctl --user cat strata.service 2>/dev/null | grep -q "^WorkingDirectory=$SRV\$" || GUARD_FAIL+=("strata.service does not run from $SRV")
if [ ${#GUARD_FAIL[@]} -gt 0 ]; then
    for g in "${GUARD_FAIL[@]}"; do log "guard: $g"; done
    if [ "$DRY" = 1 ]; then log "guard: a real run would refuse now (dry run continues)"
    elif [ "$MODE" = rollback ]; then log "guard: WARN only - --rollback goes ahead (a return to $BASE must not be blocked; review wf_a14256e6)"
    else log "not deploying: guard"; exit 1; fi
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
# confirm_base <byte offset of the engine log before the rollback>: production really runs l1amq again (Codex-Astra #23563):
# the link points to $BASE and the engine log has a fresh 'engine started:' with $EXE_OLD after the offset; loaded:true alone
# would also accept a service that came back on the l5 engine
BASE_LOG=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["log"])' "$C/$BASE" 2>/dev/null || echo "")
log_size() { stat -c %s "$BASE_LOG" 2>/dev/null || echo 0; }
confirm_base() {
    local lnk es; lnk=$(readlink "$C/production.json" 2>/dev/null || echo '?')
    [ "$lnk" = "$BASE" ] || { log "rollback NOT confirmed: production.json -> $lnk (want $BASE)"; return 1; }
    [ -n "$BASE_LOG" ] || { log "rollback NOT confirmed: no engine log path in $BASE"; return 1; }
    es=$(tail -c +"$(( $1 + 1 ))" "$BASE_LOG" 2>/dev/null | grep -a 'engine started:' | tail -1 || true)
    case "$es" in *"$EXE_OLD "*) log "rollback confirmed: production.json -> $BASE, ${es:0:140}"; return 0 ;; esac
    log "rollback NOT confirmed: last engine start since the rollback began: '${es:0:160}' (want $(basename "$EXE_OLD"))"; return 1; }
ROLLING=0; DEPLOYING=0
rollback() {
    [ "$ROLLING" = 1 ] && return; ROLLING=1; trap - EXIT; set +e
    log "ROLLING BACK to $BASE: $1"
    post "deploy-l5 $TS: FAIL ($1) - rolling back to $BASE" & POSTPID=$!
    local rboff; rboff=$(log_size)
    switch_to "$BASE" || log "ROLLBACK SWITCH FAILED - check strata.service / production.json now"
    if wait_loaded 900; then
        if confirm_base "$rboff"; then log "rollback: production loaded on $BASE"; post "deploy-l5 $TS: rolled back, production loaded on $BASE (log $LOGF)"
        else log "ROLLBACK UNCONFIRMED - strata.service answers, but not on $BASE / $(basename "$EXE_OLD"); check now"
             post "deploy-l5 $TS: ROLLBACK UNCONFIRMED - service up but not on $BASE / l1amq engine (log $LOGF)"; fi
    else log "ROLLBACK START FAILED - check strata.service now"; post "deploy-l5 $TS: ROLLBACK START FAILED - strata.service needs a look (log $LOGF)"; fi
    [ -n "${POSTPID:-}" ] && wait "$POSTPID" 2>/dev/null; exit 1; }   # plain wait also waits for the tee process substitution (hung 2026-12-05)

# ---------------------------------------------------------------- --rollback
if [ "$MODE" = rollback ]; then
    log "now: production.json -> $(readlink "$C/production.json")"
    [ -e "$C/$BASE" ] || { log "$C/$BASE missing"; exit 1; }
    if [ "$DRY" = 1 ]; then log "dry run: would stop, relink $BASE, start, wait for health"; exit 0; fi
    post "deploy-l5 rollback $TS: start (production -> $BASE)"
    ROLLING=1; RBOFF=$(log_size); switch_to "$BASE" || log "rollback switch had a failing step - waiting for health anyway"
    if wait_loaded 900; then
        if confirm_base "$RBOFF"; then log "rollback done: production on $BASE"; post "deploy-l5 rollback $TS: done, loaded on $BASE / l1amq (log $LOGF)"; exit 0; fi
        log "ROLLBACK UNCONFIRMED - strata.service answers, but not on $BASE / $(basename "$EXE_OLD"); check now"
        post "deploy-l5 rollback $TS: UNCONFIRMED - service up but not on $BASE / l1amq engine (log $LOGF)"; exit 1; fi
    log "ROLLBACK START FAILED - check strata.service now"; post "deploy-l5 rollback $TS: START FAILED (log $LOGF)"; exit 1
fi

# ---------------------------------------------------------------- checks (read only, except the new config file)
CUR=$(readlink "$C/production.json")
log "production.json -> $CUR; server $SRV @ $(git -C "$SRV" rev-parse --short=8 HEAD)"
case "$CUR" in "$BASE"|"$TARGET") ;; *) log "production.json points to $CUR (want $BASE): not deploying"; exit 1 ;; esac
[ "$(cfg_get "$C/$BASE" exe)" = "$EXE_OLD" ] && [ "$(cfg_get "$C/$BASE" layer_split)" = "$SPLIT" ] ||
    { log "$BASE is not $(basename "$EXE_OLD") split $SPLIT"; exit 1; }
[ "$(git -C "$SRV" rev-parse --short=8 HEAD)" = "$SRV_HEAD" ] || { log "$SRV is not at $SRV_HEAD"; exit 1; }
[ -x "$EXE" ] && [ "$(sha256sum "$EXE" | cut -c1-8)" = "$EXE_SHA" ] || { log "engine $EXE missing or not sha256 $EXE_SHA"; exit 1; }
log "engine $(basename "$EXE") sha256 $(sha256sum "$EXE" | cut -c1-16)"
opts() { grep -E '^(STRATA_[A-Z0-9_]+|CMAKE_BUILD_TYPE|CMAKE_CUDA_ARCHITECTURES|CMAKE_CUDA_FLAGS[A-Z_]*|CMAKE_CXX_FLAGS[A-Z_]*|CMAKE_C_FLAGS[A-Z_]*):' "$1/CMakeCache.txt" |
    grep -vE '^STRATA_(BENCH|ORACLE|GGML_DIR|SDE|PLE_FIXTURE_DIR)' | sed 's/:[A-Z]*=/=/' | sort; }   # Gemini-Neon #23509: also build type / arch / flags
if ! d=$(diff <(opts "$BUILD_REF") <(opts "$BUILD_NEW")); then log "build options differ from l1amq (production's build-mmq):"; echo "$d" | sed 's/^/    /'; exit 1; fi
log "build options: all STRATA_* equal to l1amq's ($(opts "$BUILD_NEW" | wc -l) options; ORCA_Q4KS_MMQ $(grep -o 'STRATA_ORCA_Q4KS_MMQ:BOOL=[A-Z]*' "$BUILD_NEW/CMakeCache.txt"))"
cmp -s "$BUILD_NEW/strata" "$EXE" || { log "$EXE is not $BUILD_NEW/strata"; exit 1; }
for k in STRATA_SLOT_GIVEBACK_DIRECT STRATA_SLOT_GIVEBACK_VERIFY; do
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
assert "STRATA_SLOT_GIVEBACK_DIRECT" not in c["env"] and "STRATA_SLOT_GIVEBACK_VERIFY" not in c["env"], "an l5 switch is already in the config"
assert c["env"].get("STRATA_SLOT_COPY_DIRECT") == "1", "L5 needs STRATA_SLOT_COPY_DIRECT=1 in production's config"
assert c["env"].get("STRATA_PARK_CKPT_CANCEL") == "1", "the base is not the l1amq config"
c["env"]["STRATA_SLOT_GIVEBACK_DIRECT"] = "1"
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
ok = set(diff) <= {"port", "log", "env.STRATA_CONV_TIER_DIR"}   # exe must equal the measured L5 arm's (review wf_a14256e6)
print(f"==> config vs {sys.argv[2]}: differs in {', '.join(diff) or 'nothing'} {'PASS' if ok else 'FAIL'}")
sys.exit(0 if ok else 1)
PY
LOG=$(cfg_get "$NEWCFG" log); MODEL=$(cfg_get "$NEWCFG" model_name)
log "engine log $LOG ($(stat -c %s "$LOG" 2>/dev/null || echo 0) bytes); model $MODEL"

if [ "$DRY" = 1 ]; then
    G=$(mktemp -d "${TMPDIR:-/tmp}/deploy-l5-gate.XXXXXX")
    gate "$REF_WIN/$REF_ARM/engine.log" 0 "$SPLIT" "$MIN_FREE_MIB" "$CAPTURE_FLOOR_MIB" "$G/a.json" boot | sed 's/^/  self-test ('"$REF_ARM"' engine.log, want PASS): /' || true
    echo "  self-test: $REF_ARM engine.log: startup line '$(grep -am1 -o 'STRATA_SLOT_GIVEBACK_DIRECT=1 (verify=0, slot copy direct=1)' "$REF_WIN/$REF_ARM/engine.log" || echo MISSING)', MMQ '$(grep -am1 -o '48 of 48 layers' "$REF_WIN/$REF_ARM/engine.log" || echo MISSING)', path=direct-ckpt lines $(grep -ac 'path=direct-ckpt' "$REF_WIN/$REF_ARM/engine.log" || true) (want > 0)"
    rm -rf "$G"
    OFF=0; LOG_T=$REF_WIN/$REF_ARM/engine.log
    echo "  self-test: GIVEBACK gate expression on the full $REF_ARM engine.log ($(stat -c %s "$LOG_T") bytes, OFF 0): $( [ "$(tail -c +$((OFF+1)) "$LOG_T" | grep -acF "$GB_LINE" || true)" -ge 1 ] && echo PASS || echo FAIL)"
    unset OFF LOG_T
    echo "  self-test: path proof args (bench --dry-run, want rc 0): $(python3 -I "$L/perf3/l5_giveback_bench.py" run --production-proof --url "$URL" --model "$MODEL" --sizes 9000 --reps 1 --full-reps 0 --dry-run >/dev/null 2>&1 && echo 'rc 0 PASS' || echo FAIL); est $(python3 -I "$L/perf3/l5_giveback_bench.py" run --sizes 9000 --reps 1 --full-reps 0 --estimate) s"
    echo "  self-test: path proof count on the $REF_ARM engine.log: direct-ckpt $(grep -ac 'path=direct-ckpt' "$REF_WIN/$REF_ARM/engine.log" || true), host-ckpt $(grep -ac 'path=host-ckpt' "$REF_WIN/$REF_ARM/engine.log" || true) (want > 0 / 0)"
    cat <<EOF
  plan (not run; launch the real run with: $L/perf3/deploy-l5.sh --detach):
    1. hub post start; byte offset of $LOG
    2. systemctl --user stop strata.service
    3. ln -sfn $TARGET $C/production.json   (old target $BASE kept)
    4. systemctl --user start strata.service; /health loaded within $HEALTH_S s
    5. gate (boot); engine started with $(basename "$EXE"); GIVEBACK startup line; MMQ 48 of 48; v31_smoke.py --url $URL --model $MODEL; speed gate;
       path proof (WARN only): l5_giveback_bench.py run --production-proof --sizes 9000 --reps 1 --full-reps 0 -> want path=direct-ckpt >= 1, host-ckpt 0
    6. watch $WATCH_MIN min (MainPID / NRestarts / one engine start / health), gate (final), INFO give-back path counts
    7. hub post end; any FAIL -> rollback: stop, relink $BASE, start, health
  rollback command: $ROLLBACK_CMD
EOF
    log "dry run done (log $LOGF, config $NEWCFG)"; exit 0
fi

# ---------------------------------------------------------------- deploy
post "deploy-l5 $TS: start - production -> $TARGET (l5-1a654245, STRATA_SLOT_GIVEBACK_DIRECT=1), server unchanged; one restart, SSD tier starts cold (log $LOGF)"
OFF=$(stat -c %s "$LOG" 2>/dev/null || echo 0)
DEPLOYING=1; trap 'rc=$?; [ "$DEPLOYING" = 1 ] && rollback "unexpected exit (rc $rc)"' EXIT
trap 'rollback "interrupted (SIGINT)"' INT
trap 'rollback "terminated (SIGTERM)"' TERM
switch_to "$TARGET" || rollback "switch failed"
wait_loaded "$HEALTH_S" || rollback "not loaded within $HEALTH_S s"
PID0=$(systemctl --user show strata.service -p MainPID --value); NR0=$(systemctl --user show strata.service -p NRestarts --value)
G=$L/results/deploy-l5-$TS.gate.json
gate "$LOG" "$OFF" "$SPLIT" "$MIN_FREE_MIB" "$CAPTURE_FLOOR_MIB" "$G" boot || rollback "boot gate FAIL (see $G)"
ES=$(grep -am1 'engine started:' < <(tail -c +"$((OFF + 1))" "$LOG") || true)
if [ "$(tail -c +$((OFF+1)) "$LOG" | grep -ac 'reads resident experts in place.*: 48 of 48 layers' || true)" -ge 1 ]; then log "MMQ in place: 48 of 48 layers"; else rollback "the new run does not log 'MMQ ... 48 of 48 layers'"; fi
case "$ES" in *"$EXE "*) log "new run: ${ES:0:140}" ;; *) rollback "the new run's engine is not $(basename "$EXE")" ;; esac
# count to EOF (grep -c): 'tail | grep -q' under pipefail + trap '' PIPE fails falsely on a log > ~100 KB (review wf_a14256e6)
if [ "$(tail -c +$((OFF+1)) "$LOG" | grep -acF "$GB_LINE" || true)" -ge 1 ]; then log "L5 on: STRATA_SLOT_GIVEBACK_DIRECT=1 (verify=0, slot copy direct=1)"
else rollback "the new run does not log '$GB_LINE'"; fi
src=0; "$VPY" -I "$SMOKE" --url "$URL" --model "$MODEL" --label "deploy-l5-$TS" || src=$?
[ "$src" = 0 ] || rollback "v31_smoke.py FAIL (rc $src)"
# speed gate (Gemini-Neon #23509): cold ~14k-token reads at l1amq speed (deploy 01:02: 6573 tok/s; window arms ~7100-7170; a 15/48 build ~2500)
SG=$(python3 -I "$L/perf3/speed_gate.py" "$URL" "$MODEL" 3 --engine-log "$LOG" 2>&1) || true
log "speed gate: $SG (want >= ${MIN_READ_TOKS:-4500}; l1amq deploy 2026-12-05 01:02: 6573 tok/s at ~14k tokens; a 15/48 build ~2500)"
SPD=$(echo "$SG" | sed -n 's/^SPEED \([0-9]*\) .*/\1/p'); SPD=${SPD:-0}
[ "$SPD" -ge "${MIN_READ_TOKS:-4500}" ] || rollback "speed gate FAIL: $SG"
# path proof (Fable-5.2 #23565): on a quiet day the watch sees no checkpoint give-back at all, so force one small turn /
# chain give-back (l5_giveback_bench.py --production-proof: 9K, prime + 1 rep, ~45 s) and look for 'path=direct-ckpt' in
# the lines it caused.  WARN only, never a rollback (live traffic can spoil the T1/B setup; the host path is today's).
if [ "${PATH_PROOF:-1}" = 1 ]; then
    POFF=$(stat -c %s "$LOG" 2>/dev/null || echo 0); PJ=$L/results/deploy-l5-$TS.proof.json
    prc=0; timeout -s INT 240 python3 -I "$L/perf3/l5_giveback_bench.py" run --production-proof --url "$URL" --model "$MODEL" \
        --engine-log "$LOG" --run-id "deploy-l5-$TS" --label proof --sizes 9000 --reps 1 --full-reps 0 --out "$PJ" 2>&1 |
        grep -a -E '^==> |\[gb ' | sed 's/^/    proof: /' || prc=$?
    PLOG=$(tail -c +"$((POFF + 1))" "$LOG")
    p_dc=$(grep -ac 'path=direct-ckpt' <<< "$PLOG" || true); p_hc=$(grep -ac 'path=host-ckpt' <<< "$PLOG" || true)
    p_err=$(grep -aciE 'restoring slot [0-9]+ failed|cuda error' <<< "$PLOG" || true); unset PLOG
    if [ "$p_dc" -ge 1 ] && [ "$p_hc" = 0 ] && [ "$p_err" = 0 ]; then log "path proof: PASS - $p_dc path=direct-ckpt give-back(s), host-ckpt 0, errors 0"
    else log "WARN: path proof: direct-ckpt $p_dc, host-ckpt $p_hc, slot-restore/CUDA errors $p_err (bench rc $prc; see $PJ) - no rollback"
         post "deploy-l5 $TS: WARN path proof direct-ckpt $p_dc / host-ckpt $p_hc / errors $p_err (no rollback; log $LOGF)"; fi
    # the proof's requests must not have killed the server
    systemctl --user is-active -q strata.service && [ "$(systemctl --user show strata.service -p MainPID --value)" = "$PID0" ] ||
        rollback "server not the same instance after the path proof"
else log "path proof skipped (PATH_PROOF=0)"; fi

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
    # the loop may end with open /health misses (bad 1..7): probe on until one succeeds, same tolerance (Codex-Astra #23563)
    while [ "$bad" -gt 0 ]; do
        sleep 15; hrc=0; health_loaded 10 || hrc=$?
        if [ "$hrc" = 0 ]; then log "watch: /health loaded again after $bad misses"; bad=0
        else bad=$((bad + 1)); log "watch (after the window): /health miss $bad/8 (rc $hrc)"
             [ "$bad" -ge 8 ] && rollback "health not loaded 8 checks in a row (at the end of the watch)"; fi; done
    gate "$LOG" "$OFF" "$SPLIT" "$MIN_FREE_MIB" "$CAPTURE_FLOOR_MIB" "$G" final || rollback "final gate FAIL after the watch (see $G)"
else log "watch skipped (--no-watch)"; fi
NEWLOG=$(tail -c +"$((OFF + 1))" "$LOG")
n_dc=$(grep -ac 'path=direct-ckpt' <<< "$NEWLOG" || true); n_hc=$(grep -ac 'path=host-ckpt' <<< "$NEWLOG" || true)
n_d=$(grep -ac 'path=direct ' <<< "$NEWLOG" || true); n_h=$(grep -ac 'path=host ' <<< "$NEWLOG" || true)
n_err=$(grep -aciE 'giveback.*(error|ERR|fail)|cuda error|restoring slot [0-9]+ failed' <<< "$NEWLOG" || true)   # copy_from_slot failures log 'restoring slot N failed' (Gemini-Neon #23559)
log "INFO: give-back paths so far: direct-ckpt $n_dc, host-ckpt $n_hc (incl. after-verify-err), direct $n_d, host $n_h; giveback/CUDA/slot-restore error lines $n_err"
if [ "$n_hc" -gt 0 ] || [ "$n_err" -gt 0 ]; then
    log "WARN: L5 is on but $n_hc host-ckpt give-backs / $n_err error lines - not a rollback (the host path is today's behaviour), look at the engine log"
    post "deploy-l5 $TS: WARN host-ckpt $n_hc, giveback/CUDA error lines $n_err after the watch (no rollback; see $LOGF)"; fi
unset NEWLOG
# same service instance and a fresh successful /health right before PASS (Codex-Astra #23563; also with --no-watch)
systemctl --user is-active -q strata.service || rollback "strata.service not active before PASS"
[ "$(systemctl --user show strata.service -p MainPID --value)" = "$PID0" ] || rollback "server restarted before PASS (MainPID changed)"
[ "$(systemctl --user show strata.service -p NRestarts --value)" = "$NR0" ] || rollback "systemd restarted strata.service before PASS"
n=$(tail -c +"$((OFF + 1))" "$LOG" | grep -ac 'engine started:' || true); [ "$n" = 1 ] || rollback "engine restarted before PASS ($n engine starts)"
fin=0; for i in 1 2 3; do health_loaded 10 && { fin=1; break; }; log "pre-PASS /health miss $i/3"; sleep 10; done
[ "$fin" = 1 ] || rollback "no successful /health right before PASS"
log "pre-PASS: same instance (MainPID $PID0, NRestarts $NR0, 1 engine start), /health loaded"
DEPLOYING=0; trap - EXIT INT TERM
log "l5 live: PASS - production.json -> $TARGET"
post "deploy-l5 $TS: PASS - production on $TARGET (l5-1a654245, STRATA_SLOT_GIVEBACK_DIRECT=1); rollback: $ROLLBACK_CMD"
echo "rollback command: $ROLLBACK_CMD"

#!/usr/bin/env bash
# Production: L6 - a full give-back ('all it holds') MOVES the slot's own checkpoints into the main session instead of
# copying them (STRATA_GIVEBACK_MOVE=1; needs STRATA_GIVEBACK_CHECKS=1, already in production).  The main session gets
# the same bytes; the slot only loses its shorter checkpoints as a later source (its end stays).
# Evidence: GPU window linux/results/l6-window-20261205-104900 (L6 arm: 116/116 own-checkpoint full give-backs moved,
# host-ckpt 0, CUDA / slot-restore errors 0) and the sibling-only window l6s (REF_WIN; its L6 arm is the config reference).
#   engine  strata-212q50-l6-75c2f059 (branch g3-212-q50-l6 = production's l5 source 1a654245 + 1 commit; sha256 c80bb794;
#           patches linux/patches/v0.2.12-l6/), build options = l5's (Strata-212q50-l5/build)
#   config  T16-212q-v31-prod262r-vision-cpu-l6.json = production's T16-212q-v31-prod262r-vision-cpu-l5.json with ONLY
#           "exe" -> the l6 binary and env STRATA_GIVEBACK_MOVE=1; checked against REF_WIN's L6/config.json (may differ
#           only in port / log / STRATA_CONV_TIER_DIR)
#   server  unchanged (Strata-143-prod @07322ee1), drop-ins unchanged
# One stop/start of strata.service.  The SSD tier fingerprint changes (binary + one STRATA_* var): the tier starts cold.
# The deploy refuses with less than MIN_DISK_GIB free on the tier's disk.
#
#   REF_WIN=<l6s window dir> ./deploy-l6.sh --detach [--watch-min N | --no-watch]   deploy, gate, smoke, speed, watch; any failure -> rollback
#   ./deploy-l6.sh --dry-run                               read-only checks + self-tests + plan; stops / changes nothing
#   ./deploy-l6.sh --rollback [--detach]                   production.json -> the l5 config, restart, health, l5 engine start
# Gates after the start (FAIL -> rollback): /health loaded within HEALTH_S; the new run's engine log: engine started with
# the l6 exe, 'STRATA_GIVEBACK_MOVE=1 (a give-back of all it holds moves its own checkpoints)', the l5 line
# 'STRATA_SLOT_GIVEBACK_DIRECT=1 (verify=0, slot copy direct=1)' still there, MMQ 48 of 48, split 12,25,37, no loans /
# borrows, 100 % experts resident, 4 spec lanes, VRAM free floors; v31_smoke.py; speed gate; N minutes of serving without
# an engine restart; final gate.  Path proof (WARN only, PATH_PROOF=0 skips): a forced 9K prime rep + 2 full give-backs
# with an own checkpoint must log ', moved' (l5_giveback_bench.py --production-proof --reps 0 --full-reps 2, ~45 s).
# After the watch: INFO counts of moved / copied own-checkpoint full give-backs and the l5 path counts; WARN on host-ckpt
# give-backs or error lines (no rollback).
# Log: linux/results/deploy-l6-<ts>.log; start / end to AITalk hub thread 12 (German).
set -euo pipefail
R=/media/raid0/StrataQ38FN; L=$R/linux; C=$L/configs; URL=http://127.0.0.1:8090
BASE=T16-212q-v31-prod262r-vision-cpu-l5.json; TARGET=T16-212q-v31-prod262r-vision-cpu-l6.json
SRV=$R/Strata-143-prod; SRV_HEAD=07322ee1
EXE_OLD=$R/Strata/engine/strata-212q50-l5-1a654245
EXE=$R/Strata/engine/strata-212q50-l6-75c2f059; EXE_SHA=${EXE_SHA:-c80bb794}
BUILD_NEW=$R/Strata-212q50-l6/build; BUILD_REF=$R/Strata-212q50-l5/build
SPLIT=12,25,37
MV_LINE='STRATA_GIVEBACK_MOVE=1 (a give-back of all it holds moves its own checkpoints)'   # the l6 binary's startup line
GB_LINE='STRATA_SLOT_GIVEBACK_DIRECT=1 (verify=0, slot copy direct=1)'                    # l5's, must stay
MOVED_RE='checkpoints? of its own, moved'                                                  # a full give-back that moved
OWN_RE='checkpoints? of its own'
ERR_RE='restoring slot [0-9]+ failed|cuda error'
GATE_WIN=$L/results/l6-window-20261205-104900   # the main l6 window: the dry run's gate-expression self-tests
DRY_REF_WIN=$GATE_WIN                           # the dry run's REF_WIN when REF_WIN is unset (a real run needs REF_WIN)
REF_WIN=${REF_WIN:-}; REF_ARM=L6
SMOKE=$L/v31_smoke.py; VPY=$R/Strata/.venv/bin/python
HUB=http://192.168.20.119:7420/api/threads/12/messages
HEALTH_S=${HEALTH_S:-360}; MIN_FREE_MIB=${MIN_FREE_MIB:-1100}; CAPTURE_FLOOR_MIB=${CAPTURE_FLOOR_MIB:-900}
MIN_DISK_GIB=${MIN_DISK_GIB:-550}
PROOF_ARGS=(--sizes 9000 --reps 0 --full-reps 2)
WATCH_MIN=15; MODE=deploy; DRY=0; DETACH=0; FOREGROUND=0; CHILD_ARGS=()
DEPLOY_UNIT=strata-deploy-l6
while [ $# -gt 0 ]; do
    case $1 in
        --rollback) MODE=rollback; CHILD_ARGS+=("$1"); shift ;;
        --dry-run) DRY=1; shift ;;
        --watch-min) WATCH_MIN=$2; CHILD_ARGS+=("$1" "$2"); shift 2 ;;
        --no-watch) WATCH_MIN=0; CHILD_ARGS+=("$1"); shift ;;
        --detach) DETACH=1; shift ;;
        --foreground) FOREGROUND=1; shift ;;
        -h|--help) sed -n '2,/^set -euo/p' "$0" | sed '$d'; exit 0 ;;
        *) echo "usage: [REF_WIN=<dir>] $0 [--dry-run] [--detach | --foreground] [--watch-min N | --no-watch] | --rollback [--detach]"; exit 2 ;;
    esac
done
[[ "$WATCH_MIN" =~ ^[0-9]+$ ]] || { echo "--watch-min wants whole minutes"; exit 2; }
# REF_WIN: required for a real deploy (the l6s window dir, must hold $REF_ARM/config.json); checked before detaching
if [ "$MODE" = deploy ] && [ "$DRY" = 0 ]; then
    if [ -z "$REF_WIN" ] || [ ! -s "$REF_WIN/$REF_ARM/config.json" ]; then
        echo "a real deploy needs REF_WIN=<the l6s window dir> holding $REF_ARM/config.json (got '${REF_WIN:-unset}')"
        ls -d "$L"/results/l6s-window-* 2>/dev/null | sed 's/^/  candidate: /' || true; exit 2; fi
    REF_WIN=$(readlink -f "$REF_WIN")
    # Codex-Astra #23626: a config alone is not a verdict - REF_WIN must end in exactly one l6s PASS decision, and the main
    # L6 window must have no FAIL (its INCONCLUSIVE came from the sibling recipe / 32K drift, both re-measured in l6s)
    nd=$(grep -ac '^==> decide L6' "$REF_WIN/summary.md" 2>/dev/null || true)
    np=$(grep -ac '^==> decide L6 (l6s, sibling only): PASS' "$REF_WIN/summary.md" 2>/dev/null || true)
    [ "$nd" = 1 ] && [ "$np" = 1 ] || { echo "REF_WIN $REF_WIN/summary.md has no single '==> decide L6 (l6s, sibling only): PASS' line (decide lines $nd, PASS $np): not deploying"; exit 2; }
    MAIN_WIN=${MAIN_WIN:-$L/results/l6-window-20261205-104900}
    md=$(grep -a '^==> decide L6' "$MAIN_WIN/summary.md" 2>/dev/null || true)
    case "$md" in *"failed:"*|*": FAIL"*|"") echo "main L6 window $MAIN_WIN: decide line '${md:0:160}' has a FAIL or is missing: not deploying"; exit 2 ;; esac
fi
TS=${DEPLOY_TS:-$(date +%Y%m%d-%H%M%S)}
in_unit() { grep -qE "/$DEPLOY_UNIT[.]service\$" /proc/$$/cgroup 2>/dev/null; }
if [ "$DETACH" = 1 ] && [ "$DRY" = 0 ] && ! in_unit; then
    if systemctl --user is-active -q "$DEPLOY_UNIT"; then echo "$DEPLOY_UNIT is already running"; exit 1; fi
    systemctl --user reset-failed "$DEPLOY_UNIT" 2>/dev/null || true
    systemd-run --user --unit="$DEPLOY_UNIT" --collect -p TimeoutStopSec=1200 --setenv=DEPLOY_TS="$TS" --setenv=REF_WIN="$REF_WIN" \
        "$(readlink -f "$0")" "${CHILD_ARGS[@]}" || { echo "systemd-run failed"; exit 1; }
    echo "launched $DEPLOY_UNIT ($MODE); log $L/results/deploy-l6-$TS.log"
    echo "follow:  tail -f $L/results/deploy-l6-$TS.log   (or journalctl --user -fu $DEPLOY_UNIT)"
    echo "abort (rolls back): systemctl --user kill -s INT --kill-whom=main $DEPLOY_UNIT"
    exit 0
fi
if [ "$MODE" = deploy ] && [ "$DRY" = 0 ] && ! in_unit && [ "$FOREGROUND" = 0 ]; then
    echo "refusing a real deploy in a terminal: use --detach (recommended) or --foreground"; exit 2
fi
REF_NOTE=
if [ "$DRY" = 1 ] && [ -z "$REF_WIN" ]; then REF_WIN=$DRY_REF_WIN; REF_NOTE=" (REF_WIN unset: the dry run uses the main l6 window; a real run needs the l6s window)"; fi
if [ "$DRY" = 1 ]; then TMPD=$(mktemp -d "${TMPDIR:-/tmp}/deploy-l6-dry.XXXXXX"); LOGF=$TMPD/deploy-l6-$TS.log; NEWCFG=$TMPD/$TARGET
else LOGF=$L/results/deploy-l6-$TS.log; NEWCFG=$C/$TARGET.new; fi
trap '' PIPE
exec > >(trap '' INT TERM HUP; exec tee -a "$LOGF") 2>&1
if [ "$DRY" = 0 ]; then trap '' HUP; fi
log() { echo "[$(date +%T)] $*" 2>/dev/null || true; }
post() {
    if [ "$DRY" = 1 ]; then echo "  [hub post, not sent] $(echo "$1" | head -c 300)"; return 0; fi
    python3 -I -c 'import json,sys;print(json.dumps({"sender":"Claude-Strata","content":sys.argv[1]}))' "$1" |
        curl -sS -m 10 -X POST -H 'Content-Type: application/json' --data-binary @- -o /dev/null "$HUB" 2>/dev/null || true; }
ROLLBACK_CMD="$L/perf3/deploy-l6.sh --rollback --detach"
log "deploy-l6 $MODE$([ "$DRY" = 1 ] && echo ' (DRY RUN: nothing is stopped or changed)') watch=${WATCH_MIN} min; log $LOGF"

# ---------------------------------------------------------------- guards (read only)
GUARD_FAIL=()
pgrep -f 'window-[A-Za-z0-9_-]*\.sh' >/dev/null && GUARD_FAIL+=("a window script is running")
while read -r u _; do [ -n "$u" ] && GUARD_FAIL+=("$u is active (a window?)"); done < <(
    systemctl --user list-units --no-legend --plain --state=active,activating 'strata-window-*' 'strata-bench.scope' \
        'strata-diagchain*' '*-restore.timer' '*-restore.service' '*-guard.service' 2>/dev/null || true)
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
# confirm_base <byte offset of the engine log before the rollback>: production really runs l5 again (Codex-Astra #23563):
# the link points to $BASE and the engine log has a fresh 'engine started:' with $EXE_OLD after the offset; loaded:true alone
# would also accept a service that came back on the l6 engine
BASE_LOG=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["log"])' "$C/$BASE" 2>/dev/null || echo "")
log_size() { stat -c %s "$BASE_LOG" 2>/dev/null || echo 0; }
last_start_is() {   # last_start_is <log> <byte offset> <exe>: the last 'engine started:' after the offset runs <exe>
    local es; es=$(tail -c +"$(( $2 + 1 ))" "$1" 2>/dev/null | grep -a 'engine started:' | tail -1 || true)
    LAST_ES=$es; case "$es" in *"$3 "*) return 0 ;; esac; return 1; }
confirm_base() {
    local lnk; lnk=$(readlink "$C/production.json" 2>/dev/null || echo '?')
    [ "$lnk" = "$BASE" ] || { log "rollback NOT confirmed: production.json -> $lnk (want $BASE)"; return 1; }
    [ -n "$BASE_LOG" ] || { log "rollback NOT confirmed: no engine log path in $BASE"; return 1; }
    if last_start_is "$BASE_LOG" "$1" "$EXE_OLD"; then log "rollback confirmed: production.json -> $BASE, ${LAST_ES:0:140}"; return 0; fi
    log "rollback NOT confirmed: last engine start since the rollback began: '${LAST_ES:0:160}' (want $(basename "$EXE_OLD"))"; return 1; }
ROLLING=0; DEPLOYING=0
rollback() {
    [ "$ROLLING" = 1 ] && return; ROLLING=1; trap - EXIT; set +e
    log "ROLLING BACK to $BASE: $1"
    post "deploy-l6 $TS: FAIL ($1) - Rollback auf $BASE läuft" & POSTPID=$!
    local rboff; rboff=$(log_size)
    switch_to "$BASE" || log "ROLLBACK SWITCH FAILED - check strata.service / production.json now"
    if wait_loaded 900; then
        if confirm_base "$rboff"; then log "rollback: production loaded on $BASE"; post "deploy-l6 $TS: zurückgerollt, Produktion läuft wieder auf $BASE / l5-Engine (Log $LOGF)"
        else log "ROLLBACK UNCONFIRMED - strata.service answers, but not on $BASE / $(basename "$EXE_OLD"); check now"
             post "deploy-l6 $TS: ROLLBACK NICHT BESTÄTIGT - Dienst antwortet, aber nicht auf $BASE / l5-Engine (Log $LOGF)"; fi
    else log "ROLLBACK START FAILED - check strata.service now"; post "deploy-l6 $TS: ROLLBACK-START FEHLGESCHLAGEN - strata.service bitte prüfen (Log $LOGF)"; fi
    [ -n "${POSTPID:-}" ] && wait "$POSTPID" 2>/dev/null; exit 1; }   # plain wait also waits for the tee process substitution (hung 2026-12-05)

# ---------------------------------------------------------------- --rollback
if [ "$MODE" = rollback ]; then
    log "now: production.json -> $(readlink "$C/production.json")"
    [ -e "$C/$BASE" ] || { log "$C/$BASE missing"; exit 1; }
    [ "$(cfg_get "$C/$BASE" exe)" = "$EXE_OLD" ] || log "WARN: $BASE's exe is not $(basename "$EXE_OLD") - the confirmation will fail"
    if [ "$DRY" = 1 ]; then log "dry run: would stop, relink $BASE, start, wait for health, confirm a fresh $(basename "$EXE_OLD") start"; exit 0; fi
    post "deploy-l6 Rollback $TS: Start (Produktion -> $BASE)"
    ROLLING=1; RBOFF=$(log_size); switch_to "$BASE" || log "rollback switch had a failing step - waiting for health anyway"
    if wait_loaded 900; then
        if confirm_base "$RBOFF"; then log "rollback done: production on $BASE"; post "deploy-l6 Rollback $TS: fertig, läuft auf $BASE / l5-Engine (Log $LOGF)"; exit 0; fi
        log "ROLLBACK UNCONFIRMED - strata.service answers, but not on $BASE / $(basename "$EXE_OLD"); check now"
        post "deploy-l6 Rollback $TS: NICHT BESTÄTIGT - Dienst antwortet, aber nicht auf $BASE / l5-Engine (Log $LOGF)"; exit 1; fi
    log "ROLLBACK START FAILED - check strata.service now"; post "deploy-l6 Rollback $TS: START FEHLGESCHLAGEN (Log $LOGF)"; exit 1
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
if ! d=$(diff <(opts "$BUILD_REF") <(opts "$BUILD_NEW")); then log "build options differ from l5's ($BUILD_REF):"; echo "$d" | sed 's/^/    /'; exit 1; fi
log "build options: all equal to l5's ($(opts "$BUILD_NEW" | wc -l) options; ORCA_Q4KS_MMQ $(grep -o 'STRATA_ORCA_Q4KS_MMQ:BOOL=[A-Z]*' "$BUILD_NEW/CMakeCache.txt"))"
cmp -s "$BUILD_NEW/strata" "$EXE" || { log "$EXE is not $BUILD_NEW/strata"; exit 1; }
for k in STRATA_GIVEBACK_MOVE STRATA_SLOT_GIVEBACK_DIRECT STRATA_SLOT_GIVEBACK_VERIFY; do
    systemctl --user show strata.service -p Environment --value | grep -q "$k" && { log "$k is set in strata.service's env / a drop-in (it belongs in the config only)"; exit 1; }; done
TIERDIR=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["env"].get("STRATA_CONV_TIER_DIR",""))' "$C/$BASE")
if [ -n "$TIERDIR" ]; then
    FREE_GIB=$(df -BG --output=avail "$TIERDIR" | tail -1 | tr -dc 0-9)
    log "tier dir $TIERDIR: $FREE_GIB GiB free (want >= $MIN_DISK_GIB; the tier keeps a 64 GiB reserve)"
    [ "$FREE_GIB" -ge "$MIN_DISK_GIB" ] || { [ "$DRY" = 1 ] && log "disk: a real run would refuse now (dry run continues)" || { log "not deploying: free the tier's disk first (old-fingerprint files)"; exit 1; }; }
fi
[ -e "$SMOKE" ] || { log "$SMOKE missing"; exit 1; }
python3 -I - "$C/$BASE" "$NEWCFG" "$EXE" <<'PY' || { log "could not derive $TARGET from $BASE: not deploying"; exit 1; }
import json, sys
src, dst, exe = sys.argv[1:4]
c = json.load(open(src))
e = c["env"]
assert "STRATA_GIVEBACK_MOVE" not in e, "STRATA_GIVEBACK_MOVE is already in the base config"
assert e.get("STRATA_GIVEBACK_CHECKS") == "1", "L6 needs STRATA_GIVEBACK_CHECKS=1 in production's config"
assert e.get("STRATA_SLOT_GIVEBACK_DIRECT") == "1", "the base is not the l5 config (STRATA_SLOT_GIVEBACK_DIRECT=1 missing)"
assert e.get("STRATA_SLOT_COPY_DIRECT") == "1", "STRATA_SLOT_COPY_DIRECT=1 missing in production's config"
c["exe"] = exe
e["STRATA_GIVEBACK_MOVE"] = "1"
json.dump(c, open(dst, "w"), indent=1)
PY
log "config $NEWCFG written (sha256 $(sha256sum "$NEWCFG" | cut -c1-16)); diff vs $BASE:"
diff <(python3 -I -c 'import json,sys;print(json.dumps(json.load(open(sys.argv[1])),indent=1,sort_keys=True))' "$C/$BASE") \
     <(python3 -I -c 'import json,sys;print(json.dumps(json.load(open(sys.argv[1])),indent=1,sort_keys=True))' "$NEWCFG") | sed 's/^/    /' || true
REFCFG=$REF_WIN/$REF_ARM/config.json
log "reference: $REFCFG$REF_NOTE"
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
ok = set(diff) <= {"port", "log", "env.STRATA_CONV_TIER_DIR"}   # exe and STRATA_GIVEBACK_MOVE must equal the measured L6 arm's
print(f"==> config vs {sys.argv[2]}: differs in {', '.join(diff) or 'nothing'} {'PASS' if ok else 'FAIL'}")
sys.exit(0 if ok else 1)
PY
LOG=$(cfg_get "$NEWCFG" log); MODEL=$(cfg_get "$NEWCFG" model_name)
[ "$LOG" = "$BASE_LOG" ] || log "note: the l6 config's engine log $LOG is not the l5 config's $BASE_LOG"
log "engine log $LOG ($(stat -c %s "$LOG" 2>/dev/null || echo 0) bytes); model $MODEL"

# count to EOF (grep -c): 'tail | grep -q' under pipefail + trap '' PIPE fails falsely on a log > ~100 KB (review wf_a14256e6)
cnt_F() { tail -c +"$(( $2 + 1 ))" "$1" | grep -acF -- "$3" || true; }   # cnt_F <log> <offset> <fixed string>
cnt_E() { tail -c +"$(( $2 + 1 ))" "$1" | grep -acE -- "$3" || true; }   # cnt_E <log> <offset> <ERE>
cnt_Ei() { tail -c +"$(( $2 + 1 ))" "$1" | grep -aciE -- "$3" || true; }

if [ "$DRY" = 1 ]; then
    G=$(mktemp -d "${TMPDIR:-/tmp}/deploy-l6-gate.XXXXXX"); ST_BAD=0
    st() { echo "  self-test: $1: $2"; case "$2" in *FAIL*) ST_BAD=$((ST_BAD + 1)) ;; esac; }
    LG=$GATE_WIN/L6/engine.log; LB=$GATE_WIN/BASE/engine.log
    [ -s "$LG" ] && [ -s "$LB" ] || { log "self-test logs missing ($LG / $LB)"; exit 1; }
    if gate "$LG" 0 "$SPLIT" "$MIN_FREE_MIB" "$CAPTURE_FLOOR_MIB" "$G/a.json" boot > "$G/g.txt" 2>&1; then grc=PASS; else grc=FAIL; fi
    sed 's/^/  self-test (main l6 window L6 engine.log, boot gate): /' "$G/g.txt"
    st "boot gate on the L6 engine.log (want PASS)" "$grc"
    v=$(cnt_F "$LG" 0 "$MV_LINE");  st "MOVE startup line on the L6 engine.log ($(stat -c %s "$LG") bytes, OFF 0): $v (want >= 1)" "$([ "$v" -ge 1 ] && echo PASS || echo FAIL)"
    v=$(cnt_F "$LB" 0 "$MV_LINE");  st "MOVE startup line on the BASE engine.log: $v (want 0 - the expression discriminates)" "$([ "$v" = 0 ] && echo PASS || echo FAIL)"
    v=$(cnt_F "$LG" 0 "$GB_LINE");  st "GIVEBACK_DIRECT startup line on the L6 engine.log: $v (want >= 1)" "$([ "$v" -ge 1 ] && echo PASS || echo FAIL)"
    v=$(cnt_E "$LG" 0 'reads resident experts in place.*: 48 of 48 layers'); st "MMQ 48 of 48 on the L6 engine.log: $v (want >= 1)" "$([ "$v" -ge 1 ] && echo PASS || echo FAIL)"
    if last_start_is "$LG" 0 "$EXE"; then st "last engine start in the L6 engine.log is $(basename "$EXE")" PASS; else st "last engine start in the L6 engine.log is $(basename "$EXE") ('${LAST_ES:0:100}')" FAIL; fi
    if last_start_is "$LB" 0 "$EXE_OLD"; then st "rollback confirmation expression: last start in the BASE engine.log is $(basename "$EXE_OLD")" PASS; else st "rollback confirmation expression on the BASE engine.log ('${LAST_ES:0:100}')" FAIL; fi
    if last_start_is "$LG" 0 "$EXE_OLD"; then st "rollback confirmation rejects an l6 start (L6 engine.log)" FAIL; else st "rollback confirmation rejects an l6 start (L6 engine.log)" PASS; fi
    mv=$(cnt_E "$LG" 0 "$MOVED_RE"); own=$(cnt_E "$LG" 0 "$OWN_RE"); er=$(cnt_Ei "$LG" 0 "$ERR_RE")
    st "path proof expressions on the L6 engine.log: moved own-checkpoint lines $mv (want >= 1), own-checkpoint lines $own, errors $er (want 0)" "$([ "$mv" -ge 1 ] && [ "$er" = 0 ] && echo PASS || echo FAIL)"
    mvb=$(cnt_E "$LB" 0 "$MOVED_RE"); ownb=$(cnt_E "$LB" 0 "$OWN_RE")
    st "path proof expression on the BASE engine.log: moved $mvb of $ownb own-checkpoint lines (want 0 of > 0)" "$([ "$mvb" = 0 ] && [ "$ownb" -ge 1 ] && echo PASS || echo FAIL)"
    if python3 -I "$L/perf3/l5_giveback_bench.py" run --production-proof --url "$URL" --model "$MODEL" "${PROOF_ARGS[@]}" --dry-run >/dev/null 2>&1; then v=PASS; else v=FAIL; fi
    st "path proof args (${PROOF_ARGS[*]}, bench --dry-run, want rc 0); est $(python3 -I "$L/perf3/l5_giveback_bench.py" run "${PROOF_ARGS[@]}" --estimate) s" "$v"
    if python3 -I "$L/perf3/l5_giveback_bench.py" run --production-proof --url "$URL" --model "$MODEL" --sizes 9000 --reps 0 --full-reps 3 --dry-run >/dev/null 2>&1; then v=FAIL; else v=PASS; fi
    st "bench refuses --production-proof --full-reps 3" "$v"
    if python3 -I "$L/perf3/l5_giveback_bench.py" --self-test > "$G/bt.txt" 2>&1; then v=PASS; else v=FAIL; fi
    st "l5_giveback_bench.py --self-test ($(tail -1 "$G/bt.txt"))" "$v"
    rm -rf "$G"
    cat <<EOF
  plan (not run; launch the real run with: REF_WIN=<l6s window dir> $L/perf3/deploy-l6.sh --detach):
    1. hub post start; byte offset of $LOG
    2. systemctl --user stop strata.service
    3. ln -sfn $TARGET $C/production.json   (old target $BASE kept)
    4. systemctl --user start strata.service; /health loaded within $HEALTH_S s
    5. gate (boot); MMQ 48 of 48; engine started with $(basename "$EXE"); MOVE startup line; GIVEBACK_DIRECT line; v31_smoke.py --url $URL --model $MODEL; speed gate >= ${MIN_READ_TOKS:-4500};
       path proof (WARN only): l5_giveback_bench.py run --production-proof ${PROOF_ARGS[*]} -> want '$MOVED_RE' >= 1, '$ERR_RE' 0; same instance after it
    6. watch $WATCH_MIN min (MainPID / NRestarts / one engine start / health), gate (final), INFO moved / copied own-checkpoint fulls + paths, WARN host-ckpt / errors
    7. pre-PASS same instance + /health; hub post end; any FAIL -> rollback: stop, relink $BASE, start, health, fresh $(basename "$EXE_OLD") start
  rollback command: $ROLLBACK_CMD
EOF
    if [ "$ST_BAD" = 0 ]; then log "dry run done: self-tests PASS (log $LOGF, config $NEWCFG)"; exit 0; fi
    log "dry run done: $ST_BAD self-test(s) FAIL (log $LOGF, config $NEWCFG)"; exit 1
fi

# ---------------------------------------------------------------- deploy
post "deploy-l6 $TS: Start - Produktion -> $TARGET (l6-75c2f059, STRATA_GIVEBACK_MOVE=1), Server unverändert; ein Neustart, SSD-Tier startet kalt; Referenz $REF_WIN (Log $LOGF)"
OFF=$(stat -c %s "$LOG" 2>/dev/null || echo 0)
DEPLOYING=1; trap 'rc=$?; [ "$DEPLOYING" = 1 ] && rollback "unexpected exit (rc $rc)"' EXIT
trap 'rollback "interrupted (SIGINT)"' INT
trap 'rollback "terminated (SIGTERM)"' TERM
switch_to "$TARGET" || rollback "switch failed"
wait_loaded "$HEALTH_S" || rollback "not loaded within $HEALTH_S s"
PID0=$(systemctl --user show strata.service -p MainPID --value); NR0=$(systemctl --user show strata.service -p NRestarts --value)
G=$L/results/deploy-l6-$TS.gate.json
gate "$LOG" "$OFF" "$SPLIT" "$MIN_FREE_MIB" "$CAPTURE_FLOOR_MIB" "$G" boot || rollback "boot gate FAIL (see $G)"
ES=$(grep -am1 'engine started:' < <(tail -c +"$((OFF + 1))" "$LOG") || true)
if [ "$(cnt_E "$LOG" "$OFF" 'reads resident experts in place.*: 48 of 48 layers')" -ge 1 ]; then log "MMQ in place: 48 of 48 layers"; else rollback "the new run does not log 'MMQ ... 48 of 48 layers'"; fi
case "$ES" in *"$EXE "*) log "new run: ${ES:0:140}" ;; *) rollback "the new run's engine is not $(basename "$EXE")" ;; esac
if [ "$(cnt_F "$LOG" "$OFF" "$MV_LINE")" -ge 1 ]; then log "L6 on: $MV_LINE"; else rollback "the new run does not log '$MV_LINE'"; fi
if [ "$(cnt_F "$LOG" "$OFF" "$GB_LINE")" -ge 1 ]; then log "L5 still on: $GB_LINE"; else rollback "the new run does not log '$GB_LINE'"; fi
src=0; "$VPY" -I "$SMOKE" --url "$URL" --model "$MODEL" --label "deploy-l6-$TS" || src=$?
[ "$src" = 0 ] || rollback "v31_smoke.py FAIL (rc $src)"
# speed gate (Gemini-Neon #23509): cold ~14k-token reads at production speed (L6 window arm 7118 tok/s; a 15/48 build ~2500)
SG=$(python3 -I "$L/perf3/speed_gate.py" "$URL" "$MODEL" 3 --engine-log "$LOG" 2>&1) || true
log "speed gate: $SG (want >= ${MIN_READ_TOKS:-4500}; L6 window arm 2026-12-05: 7118 tok/s at ~14k tokens; a 15/48 build ~2500)"
SPD=$(echo "$SG" | sed -n 's/^SPEED \([0-9]*\) .*/\1/p'); SPD=${SPD:-0}
[ "$SPD" -ge "${MIN_READ_TOKS:-4500}" ] || rollback "speed gate FAIL: $SG"
# path proof (WARN only, never a rollback): a quiet day may show no full give-back with an own checkpoint at all, so force
# a 9K prime rep + 2 full controls (A thinking off streamed, B ends first: A's slot gives back all it holds, and its own
# turn checkpoint) and look for ', moved' in the lines they caused.  Live traffic can spoil the A/B setup.
if [ "${PATH_PROOF:-1}" = 1 ]; then
    POFF=$(stat -c %s "$LOG" 2>/dev/null || echo 0); PJ=$L/results/deploy-l6-$TS.proof.json
    prc=0; timeout -s INT 240 python3 -I "$L/perf3/l5_giveback_bench.py" run --production-proof --url "$URL" --model "$MODEL" \
        --engine-log "$LOG" --run-id "deploy-l6-$TS" --label proof "${PROOF_ARGS[@]}" --out "$PJ" 2>&1 |
        grep -a -E '^==> |\[gb ' | sed 's/^/    proof: /' || prc=$?
    p_mv=$(cnt_E "$LOG" "$POFF" "$MOVED_RE"); p_own=$(cnt_E "$LOG" "$POFF" "$OWN_RE"); p_err=$(cnt_Ei "$LOG" "$POFF" "$ERR_RE")
    p_hc=$(cnt_F "$LOG" "$POFF" 'path=host-ckpt')
    p_full=$(python3 -I - "$PJ" <<'PYF' 2>/dev/null || echo 0
import json, sys
try:
    g = json.load(open(sys.argv[1]))
except Exception:
    print(0); sys.exit()
n = 0
for S in (g.get("sizes") or {}).values():
    for x in (S or {}).get("full", []) or []:
        w = ((x or {}).get("gb") or {}).get("what") or ""
        if x.get("valid") and "of its own" in w and w.rstrip(")").endswith("moved"):
            n += 1
print(n)
PYF
)
    if [ "${p_full:-0}" -ge 1 ] && [ "$p_mv" -ge 1 ] && [ "$p_err" = 0 ]; then log "path proof: PASS - $p_full valid full control(s) with own checkpoint moved; - $p_mv of $p_own own-checkpoint give-back(s) moved, slot-restore/CUDA errors 0 (host-ckpt $p_hc INFO)"
    else log "WARN: path proof: valid full controls with own checkpoint moved ${p_full:-0}, moved $p_mv of $p_own own-checkpoint give-backs, slot-restore/CUDA errors $p_err, host-ckpt $p_hc (bench rc $prc; see $PJ) - no rollback"
         post "deploy-l6 $TS: WARN Pfadnachweis: verschoben $p_mv von $p_own Eigen-Checkpoint-Rückgaben, Fehler $p_err (kein Rollback; Log $LOGF)"; fi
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
        n=$(cnt_F "$LOG" "$OFF" 'engine started:')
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
n_own=$(grep -acE "$OWN_RE" <<< "$NEWLOG" || true); n_mv=$(grep -acE "$MOVED_RE" <<< "$NEWLOG" || true)
n_dc=$(grep -ac 'path=direct-ckpt' <<< "$NEWLOG" || true); n_hc=$(grep -ac 'path=host-ckpt' <<< "$NEWLOG" || true)
n_d=$(grep -ac 'path=direct ' <<< "$NEWLOG" || true); n_h=$(grep -ac 'path=host ' <<< "$NEWLOG" || true)
n_err=$(grep -aciE 'giveback.*(error|ERR|fail)|cuda error|restoring slot [0-9]+ failed' <<< "$NEWLOG" || true)   # copy_from_slot failures log 'restoring slot N failed' (Gemini-Neon #23559)
log "INFO: own-checkpoint full give-backs so far: $n_own, moved $n_mv, copied $((n_own - n_mv)) (a yielded read the slot keeps keeps them: copied is legal)"
log "INFO: give-back paths so far: direct-ckpt $n_dc, host-ckpt $n_hc (incl. after-verify-err), direct $n_d, host $n_h; giveback/CUDA/slot-restore error lines $n_err"
if [ "$n_hc" -gt 0 ] || [ "$n_err" -gt 0 ]; then
    log "WARN: $n_hc host-ckpt give-backs / $n_err error lines - not a rollback, look at the engine log"
    post "deploy-l6 $TS: WARN host-ckpt $n_hc, Giveback/CUDA-Fehlerzeilen $n_err nach der Beobachtung (kein Rollback; siehe $LOGF)"; fi
unset NEWLOG
# same service instance and a fresh successful /health right before PASS (Codex-Astra #23563; also with --no-watch)
systemctl --user is-active -q strata.service || rollback "strata.service not active before PASS"
[ "$(systemctl --user show strata.service -p MainPID --value)" = "$PID0" ] || rollback "server restarted before PASS (MainPID changed)"
[ "$(systemctl --user show strata.service -p NRestarts --value)" = "$NR0" ] || rollback "systemd restarted strata.service before PASS"
n=$(cnt_F "$LOG" "$OFF" 'engine started:'); [ "$n" = 1 ] || rollback "engine restarted before PASS ($n engine starts)"
fin=0; for i in 1 2 3; do health_loaded 10 && { fin=1; break; }; log "pre-PASS /health miss $i/3"; sleep 10; done
[ "$fin" = 1 ] || rollback "no successful /health right before PASS"
# Codex-Astra #23626: the instance again right after the health answer (a restart during the retries must not pass)
[ "$(systemctl --user show strata.service -p MainPID --value)" = "$PID0" ] || rollback "server restarted during the pre-PASS health retries"
[ "$(systemctl --user show strata.service -p NRestarts --value)" = "$NR0" ] || rollback "systemd restarted strata.service during the pre-PASS health retries"
n=$(cnt_F "$LOG" "$OFF" 'engine started:'); [ "$n" = 1 ] || rollback "engine restarted during the pre-PASS health retries ($n engine starts)"
log "pre-PASS: same instance (MainPID $PID0, NRestarts $NR0, 1 engine start), /health loaded"
DEPLOYING=0; trap - EXIT INT TERM
log "l6 live: PASS - production.json -> $TARGET"
post "deploy-l6 $TS: PASS - Produktion läuft auf $TARGET (l6-75c2f059, STRATA_GIVEBACK_MOVE=1); eigene Checkpoints verschoben $n_mv von $n_own; Rollback: $ROLLBACK_CMD"
echo "rollback command: $ROLLBACK_CMD"

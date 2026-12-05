#!/usr/bin/env bash
# Production: L6I - the LOG-ONLY build of production's l6 engine: two log lines, no computation change.
#   'strata serve: read cuts: n=.. resume=.. parts=.. [<from>-<to> <batched|windows> <kind> ck=<ok|skip|fail> ms=.. ck_ms=..]...'
#       once per prompt read with an internal cut
#   'strata batch: slot S give-back split: tokens=.. total_ms=.. copy_ms=.. lane_ms=.. lane_give=.. discard_ms=.. rest_ms=..'
#       right after each (unchanged) give-back line
# Evidence: the GPU window l6i (REF_WIN = linux/results/l6i-window-<ts>; README-l6i.md): its summary must hold exactly one
# '==> decide L6I (l6i, log-only): PASS' line (and no other 'decide L6I' line); its L6I arm's config is the reference.
#   engine  strata-212q50-l6i-067269c0 (branch g3-212-q50-l6i = production's l6 source 75c2f059 + 1 commit; sha256 a3dfdecb;
#           patch linux/patches/v0.2.12-l6i/), build options = l6's (Strata-212q50-l6/build)
#   config  T16-212q-v31-prod262r-vision-cpu-l6i.json = production's T16-212q-v31-prod262r-vision-cpu-l6.json with ONLY "exe"
#           -> the l6i binary (no env change: STRATA_GIVEBACK_MOVE=1 etc. stay); checked against REF_WIN's L6I/config.json
#           (may differ only in port / log / STRATA_CONV_TIER_DIR)
#   server  unchanged (Strata-143-prod @07322ee1), drop-ins unchanged
# One stop/start of strata.service.  The SSD tier fingerprint changes (binary): the tier starts cold.
# The deploy refuses with less than MIN_DISK_GIB free on the tier's disk.
#
#   REF_WIN=<l6i window dir> ./deploy-l6i.sh --detach [--watch-min N | --no-watch]   deploy, gate, smoke, speed, watch; any failure -> rollback
#   ./deploy-l6i.sh --dry-run                              read-only checks + self-tests + plan; stops / changes nothing
#   ./deploy-l6i.sh --rollback [--detach]                  production.json -> the l6 config, restart, health, fresh l6 engine start
# Gates after the start (FAIL -> rollback): /health loaded within HEALTH_S; the new run's engine log: engine started with
# the l6i exe, 'STRATA_GIVEBACK_MOVE=1 (a give-back of all it holds moves its own checkpoints)' and 'STRATA_SLOT_GIVEBACK_DIRECT=1
# (verify=0, slot copy direct=1)' still there, MMQ 48 of 48, split 12,25,37, no loans / borrows, 100 % experts resident,
# 4 spec lanes, VRAM free floors (the boot gate); v31_smoke.py; speed gate (speed_gate.py --engine-log: the engine's own
# read rate per probe); WATCH_MIN (15) minutes of serving without an engine restart; final gate; the same instance (MainPID,
# NRestarts, one engine start) right before PASS, also after the pre-PASS health retries.
# Log gate (INFO only, never a rollback): the 'give-back split' / 'read cuts' lines of the new run (counts; lines that do not
# parse with l6i_summary.py's parser are a WARN) - live traffic decides whether any appears within the watch: zero lines of
# either kind (also 0 read cuts beside split lines, or split lines not yet paired) is INFO, never a WARN.
# Log: linux/results/deploy-l6i-<ts>.log; start / end to AITalk hub thread 12 (German).
set -euo pipefail
R=/media/raid0/StrataQ38FN; L=$R/linux; C=$L/configs; URL=http://127.0.0.1:8090
BASE=T16-212q-v31-prod262r-vision-cpu-l6.json; TARGET=T16-212q-v31-prod262r-vision-cpu-l6i.json
SRV=$R/Strata-143-prod; SRV_HEAD=07322ee1
EXE_OLD=$R/Strata/engine/strata-212q50-l6-75c2f059; EXE_OLD_SHA=c80bb794
EXE=$R/Strata/engine/strata-212q50-l6i-067269c0; EXE_SHA=${EXE_SHA:-a3dfdecb}
BUILD_NEW=$R/Strata-212q50-l6i/build; BUILD_REF=$R/Strata-212q50-l6/build
SPLIT=12,25,37
MV_LINE='STRATA_GIVEBACK_MOVE=1 (a give-back of all it holds moves its own checkpoints)'   # l6's startup line, must stay
GB_LINE='STRATA_SLOT_GIVEBACK_DIRECT=1 (verify=0, slot copy direct=1)'                    # l5's startup line (in l6's binary too), must stay
SPLIT_RE='give-back split: tokens='                                                        # the l6i lines (log gate, INFO)
CUTS_RE='strata serve: read cuts: '
ERR_RE='restoring slot [0-9]+ failed|cuda error'
GATE_WIN=$L/results/l6s-window-20261205-124939  # an l6 window (its L6 arm ran production's l6 binary): the dry run's expression self-tests
REF_WIN=${REF_WIN:-}; REF_ARM=L6I
SUMPY=$L/perf3/l6i_summary.py
SMOKE=$L/v31_smoke.py; VPY=$R/Strata/.venv/bin/python
HUB=http://192.168.20.119:7420/api/threads/12/messages
HEALTH_S=${HEALTH_S:-360}; MIN_FREE_MIB=${MIN_FREE_MIB:-1100}; CAPTURE_FLOOR_MIB=${CAPTURE_FLOOR_MIB:-900}
MIN_DISK_GIB=${MIN_DISK_GIB:-550}
WATCH_MIN=15; MODE=deploy; DRY=0; DETACH=0; FOREGROUND=0; CHILD_ARGS=()
DEPLOY_UNIT=strata-deploy-l6i
while [ $# -gt 0 ]; do
    case $1 in
        --rollback) MODE=rollback; CHILD_ARGS+=("$1"); shift ;;
        --dry-run) DRY=1; shift ;;
        --watch-min) WATCH_MIN=$2; CHILD_ARGS+=("$1" "$2"); shift 2 ;;
        --no-watch) WATCH_MIN=0; CHILD_ARGS+=("$1"); shift ;;
        --detach) DETACH=1; shift ;;
        --foreground) FOREGROUND=1; shift ;;
        -h|--help) sed -n '2,/^set -euo/p' "$0" | sed '$d'; exit 0 ;;
        *) echo "usage: [REF_WIN=<l6i window dir>] $0 [--dry-run] [--detach | --foreground] [--watch-min N | --no-watch] | --rollback [--detach]"; exit 2 ;;
    esac
done
[[ "$WATCH_MIN" =~ ^[0-9]+$ ]] || { echo "--watch-min wants whole minutes"; exit 2; }
# ref_verdict <summary.md>: 0 when it holds exactly one 'decide L6I' line and that line is the l6i PASS line (Codex-Astra
# #23626 for deploy-l6: a config alone is not a verdict)
ref_verdict() {
    local nd np; nd=$(grep -ac '^==> decide L6I' "$1" 2>/dev/null || true); np=$(grep -ac '^==> decide L6I (l6i, log-only): PASS' "$1" 2>/dev/null || true)
    REF_WHY="decide L6I lines $nd, PASS $np"; [ "$nd" = 1 ] && [ "$np" = 1 ]; }
# REF_WIN: required for a real deploy (the l6i window dir, must hold $REF_ARM/config.json and the PASS verdict); checked before detaching
if [ "$MODE" = deploy ] && [ "$DRY" = 0 ]; then
    if [ -z "$REF_WIN" ] || [ ! -s "$REF_WIN/$REF_ARM/config.json" ]; then
        echo "a real deploy needs REF_WIN=<the l6i window dir> holding $REF_ARM/config.json (got '${REF_WIN:-unset}')"
        ls -d "$L"/results/l6i-window-* 2>/dev/null | sed 's/^/  candidate: /' || true; exit 2; fi
    REF_WIN=$(readlink -f "$REF_WIN")
    ref_verdict "$REF_WIN/summary.md" || { echo "REF_WIN $REF_WIN/summary.md has no single '==> decide L6I (l6i, log-only): PASS' line ($REF_WHY): not deploying"; exit 2; }
fi
TS=${DEPLOY_TS:-$(date +%Y%m%d-%H%M%S)}
in_unit() { grep -qE "/$DEPLOY_UNIT[.]service\$" /proc/$$/cgroup 2>/dev/null; }
if [ "$DETACH" = 1 ] && [ "$DRY" = 0 ] && ! in_unit; then
    if systemctl --user is-active -q "$DEPLOY_UNIT"; then echo "$DEPLOY_UNIT is already running"; exit 1; fi
    systemctl --user reset-failed "$DEPLOY_UNIT" 2>/dev/null || true
    systemd-run --user --unit="$DEPLOY_UNIT" --collect -p TimeoutStopSec=1200 --setenv=DEPLOY_TS="$TS" --setenv=REF_WIN="$REF_WIN" \
        "$(readlink -f "$0")" "${CHILD_ARGS[@]}" || { echo "systemd-run failed"; exit 1; }
    echo "launched $DEPLOY_UNIT ($MODE); log $L/results/deploy-l6i-$TS.log"
    echo "follow:  tail -f $L/results/deploy-l6i-$TS.log   (or journalctl --user -fu $DEPLOY_UNIT)"
    echo "abort (rolls back): systemctl --user kill -s INT --kill-whom=main $DEPLOY_UNIT"
    exit 0
fi
if [ "$MODE" = deploy ] && [ "$DRY" = 0 ] && ! in_unit && [ "$FOREGROUND" = 0 ]; then
    echo "refusing a real deploy in a terminal: use --detach (recommended) or --foreground"; exit 2
fi
REF_NOTE=
if [ "$DRY" = 1 ]; then TMPD=$(mktemp -d "${TMPDIR:-/tmp}/deploy-l6i-dry.XXXXXX"); LOGF=$TMPD/deploy-l6i-$TS.log; NEWCFG=$TMPD/$TARGET
else LOGF=$L/results/deploy-l6i-$TS.log; NEWCFG=$C/$TARGET.new; fi
trap '' PIPE
exec > >(trap '' INT TERM HUP; exec tee -a "$LOGF") 2>&1
if [ "$DRY" = 0 ]; then trap '' HUP; fi
log() { echo "[$(date +%T)] $*" 2>/dev/null || true; }
post() {
    if [ "$DRY" = 1 ]; then echo "  [hub post, not sent] $(echo "$1" | head -c 300)"; return 0; fi
    python3 -I -c 'import json,sys;print(json.dumps({"sender":"Claude-Strata","content":sys.argv[1]}))' "$1" |
        curl -sS -m 10 -X POST -H 'Content-Type: application/json' --data-binary @- -o /dev/null "$HUB" 2>/dev/null || true; }
ROLLBACK_CMD="$L/perf3/deploy-l6i.sh --rollback --detach"
log "deploy-l6i $MODE$([ "$DRY" = 1 ] && echo ' (DRY RUN: nothing is stopped or changed)') watch=${WATCH_MIN} min; log $LOGF"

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
# confirm_base <byte offset of the engine log before the rollback>: production really runs l6 again (Codex-Astra #23563):
# the link points to $BASE and the engine log has a fresh 'engine started:' with $EXE_OLD after the offset; loaded:true alone
# would also accept a service that came back on the l6i engine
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
    post "deploy-l6i $TS: FAIL ($1) - Rollback auf $BASE läuft" & POSTPID=$!
    local rboff; rboff=$(log_size)
    switch_to "$BASE" || log "ROLLBACK SWITCH FAILED - check strata.service / production.json now"
    if wait_loaded 900; then
        if confirm_base "$rboff"; then log "rollback: production loaded on $BASE"; post "deploy-l6i $TS: zurückgerollt, Produktion läuft wieder auf $BASE / l6-Engine (Log $LOGF)"
        else log "ROLLBACK UNCONFIRMED - strata.service answers, but not on $BASE / $(basename "$EXE_OLD"); check now"
             post "deploy-l6i $TS: ROLLBACK NICHT BESTÄTIGT - Dienst antwortet, aber nicht auf $BASE / l6-Engine (Log $LOGF)"; fi
    else log "ROLLBACK START FAILED - check strata.service now"; post "deploy-l6i $TS: ROLLBACK-START FEHLGESCHLAGEN - strata.service bitte prüfen (Log $LOGF)"; fi
    [ -n "${POSTPID:-}" ] && wait "$POSTPID" 2>/dev/null; exit 1; }   # plain wait also waits for the tee process substitution (hung 2026-12-05)

# ---------------------------------------------------------------- --rollback
if [ "$MODE" = rollback ]; then
    log "now: production.json -> $(readlink "$C/production.json")"
    [ -e "$C/$BASE" ] || { log "$C/$BASE missing"; exit 1; }
    [ "$(cfg_get "$C/$BASE" exe)" = "$EXE_OLD" ] || log "WARN: $BASE's exe is not $(basename "$EXE_OLD") - the confirmation will fail"
    if [ "$DRY" = 1 ]; then log "dry run: would stop, relink $BASE, start, wait for health, confirm a fresh $(basename "$EXE_OLD") start"; exit 0; fi
    post "deploy-l6i Rollback $TS: Start (Produktion -> $BASE)"
    ROLLING=1; RBOFF=$(log_size); switch_to "$BASE" || log "rollback switch had a failing step - waiting for health anyway"
    if wait_loaded 900; then
        if confirm_base "$RBOFF"; then log "rollback done: production on $BASE"; post "deploy-l6i Rollback $TS: fertig, läuft auf $BASE / l6-Engine (Log $LOGF)"; exit 0; fi
        log "ROLLBACK UNCONFIRMED - strata.service answers, but not on $BASE / $(basename "$EXE_OLD"); check now"
        post "deploy-l6i Rollback $TS: NICHT BESTÄTIGT - Dienst antwortet, aber nicht auf $BASE / l6-Engine (Log $LOGF)"; exit 1; fi
    log "ROLLBACK START FAILED - check strata.service now"; post "deploy-l6i Rollback $TS: START FEHLGESCHLAGEN (Log $LOGF)"; exit 1
fi

# ---------------------------------------------------------------- checks (read only, except the new config file)
CUR=$(readlink "$C/production.json")
log "production.json -> $CUR; server $SRV @ $(git -C "$SRV" rev-parse --short=8 HEAD)"
case "$CUR" in "$BASE"|"$TARGET") ;; *) log "production.json points to $CUR (want $BASE): not deploying"; exit 1 ;; esac
[ "$(cfg_get "$C/$BASE" exe)" = "$EXE_OLD" ] && [ "$(cfg_get "$C/$BASE" layer_split)" = "$SPLIT" ] ||
    { log "$BASE is not $(basename "$EXE_OLD") split $SPLIT"; exit 1; }
[ -x "$EXE_OLD" ] && [ "$(sha256sum "$EXE_OLD" | cut -c1-8)" = "$EXE_OLD_SHA" ] || { log "rollback engine $EXE_OLD missing or not sha256 $EXE_OLD_SHA"; exit 1; }
[ "$(git -C "$SRV" rev-parse --short=8 HEAD)" = "$SRV_HEAD" ] || { log "$SRV is not at $SRV_HEAD"; exit 1; }
[ -x "$EXE" ] && [ "$(sha256sum "$EXE" | cut -c1-8)" = "$EXE_SHA" ] || { log "engine $EXE missing or not sha256 $EXE_SHA"; exit 1; }
log "engine $(basename "$EXE") sha256 $(sha256sum "$EXE" | cut -c1-16); rollback engine $(basename "$EXE_OLD") sha256 $(sha256sum "$EXE_OLD" | cut -c1-16)"
opts() { grep -E '^(STRATA_[A-Z0-9_]+|CMAKE_BUILD_TYPE|CMAKE_CUDA_ARCHITECTURES|CMAKE_CUDA_FLAGS[A-Z_]*|CMAKE_CXX_FLAGS[A-Z_]*|CMAKE_C_FLAGS[A-Z_]*):' "$1/CMakeCache.txt" |
    grep -vE '^STRATA_(BENCH|ORACLE|GGML_DIR|SDE|PLE_FIXTURE_DIR)' | sed 's/:[A-Z]*=/=/' | sort; }   # Gemini-Neon #23509: also build type / arch / flags
if ! d=$(diff <(opts "$BUILD_REF") <(opts "$BUILD_NEW")); then log "build options differ from l6's ($BUILD_REF):"; echo "$d" | sed 's/^/    /'; exit 1; fi
log "build options: all equal to l6's ($(opts "$BUILD_NEW" | wc -l) options; ORCA_Q4KS_MMQ $(grep -o 'STRATA_ORCA_Q4KS_MMQ:BOOL=[A-Z]*' "$BUILD_NEW/CMakeCache.txt"))"
cmp -s "$BUILD_NEW/strata" "$EXE" || { log "$EXE is not $BUILD_NEW/strata"; exit 1; }
cmp -s "$BUILD_REF/strata" "$EXE_OLD" || log "note: $BUILD_REF/strata is not $EXE_OLD (rebuilt since? the option comparison still holds)"
# the l6i binary must carry both new format strings and the l6 / l5 startup lines' formats; the rollback target (l6) neither new one
for k in "a give-back of all it holds moves its own checkpoints" "STRATA_SLOT_GIVEBACK_DIRECT=%d (verify=%d, slot copy direct=%d)" \
         "give-back split: tokens=%lld total_ms=%.1f copy_ms=%.1f lane_ms=%.1f lane_give=%lld discard_ms=%.1f rest_ms=%.1f" \
         "strata serve: read cuts: n=%lld resume=%lld parts=%zu"; do
    grep -qaF -- "$k" "$EXE" || { log "$EXE lacks '$k'"; exit 1; }; done
grep -qaF -- "give-back split: tokens=" "$EXE_OLD" && { log "$EXE_OLD already logs 'give-back split': not the l6 binary"; exit 1; }
for k in STRATA_GIVEBACK_MOVE STRATA_SLOT_GIVEBACK_DIRECT STRATA_SLOT_GIVEBACK_VERIFY STRATA_STATE_HASH; do
    systemctl --user show strata.service -p Environment --value | grep -q "$k" && { log "$k is set in strata.service's env / a drop-in (it belongs in the config only)"; exit 1; }; done
TIERDIR=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["env"].get("STRATA_CONV_TIER_DIR",""))' "$C/$BASE")
if [ -n "$TIERDIR" ]; then
    FREE_GIB=$(df -BG --output=avail "$TIERDIR" | tail -1 | tr -dc 0-9)
    log "tier dir $TIERDIR: $FREE_GIB GiB free (want >= $MIN_DISK_GIB; the tier keeps a 64 GiB reserve)"
    [ "$FREE_GIB" -ge "$MIN_DISK_GIB" ] || { [ "$DRY" = 1 ] && log "disk: a real run would refuse now (dry run continues)" || { log "not deploying: free the tier's disk first (old-fingerprint files)"; exit 1; }; }
fi
[ -e "$SMOKE" ] || { log "$SMOKE missing"; exit 1; }
[ -e "$SUMPY" ] || { log "$SUMPY missing (the log gate's parser)"; exit 1; }
python3 -I - "$C/$BASE" "$NEWCFG" "$EXE" <<'PY' || { log "could not derive $TARGET from $BASE: not deploying"; exit 1; }
import json, sys
src, dst, exe = sys.argv[1:4]
c = json.load(open(src))
e = c["env"]
assert e.get("STRATA_GIVEBACK_MOVE") == "1", "the base is not the l6 config (STRATA_GIVEBACK_MOVE=1 missing)"
assert e.get("STRATA_GIVEBACK_CHECKS") == "1", "STRATA_GIVEBACK_CHECKS=1 missing in production's config"
assert e.get("STRATA_SLOT_GIVEBACK_DIRECT") == "1", "STRATA_SLOT_GIVEBACK_DIRECT=1 missing in production's config"
assert e.get("STRATA_SLOT_COPY_DIRECT") == "1", "STRATA_SLOT_COPY_DIRECT=1 missing in production's config"
assert "STRATA_STATE_HASH" not in e and "STRATA_SLOT_GIVEBACK_VERIFY" not in e, "a debug variable in production's config"
c["exe"] = exe                                   # the only change: no env change
json.dump(c, open(dst, "w"), indent=1)
PY
log "config $NEWCFG written (sha256 $(sha256sum "$NEWCFG" | cut -c1-16)); diff vs $BASE:"
diff <(python3 -I -c 'import json,sys;print(json.dumps(json.load(open(sys.argv[1])),indent=1,sort_keys=True))' "$C/$BASE") \
     <(python3 -I -c 'import json,sys;print(json.dumps(json.load(open(sys.argv[1])),indent=1,sort_keys=True))' "$NEWCFG") | sed 's/^/    /' || true
# cfg_vs_ref <new config> <reference config>: they may differ only in port / log / STRATA_CONV_TIER_DIR
cfg_vs_ref() { python3 -I - "$1" "$2" <<'PY'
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
ok = set(diff) <= {"port", "log", "env.STRATA_CONV_TIER_DIR"}   # exe and the whole env must equal the measured L6I arm's
print(f"==> config vs {sys.argv[2]}: differs in {', '.join(diff) or 'nothing'} {'PASS' if ok else 'FAIL'}")
sys.exit(0 if ok else 1)
PY
}
if [ "$DRY" = 1 ] && [ -z "$REF_WIN" ]; then
    # no l6i window yet: the dry run builds the reference the window's L6I arm will have - the l6s window's L6 arm config
    # (= production's l6 config + port / log / tier dir) with exe -> the l6i binary
    REF_WIN=$TMPD/refwin; mkdir -p "$REF_WIN/$REF_ARM"
    python3 -I -c 'import json,sys; c=json.load(open(sys.argv[1])); c["exe"]=sys.argv[2]; json.dump(c, open(sys.argv[3], "w"), indent=1)' \
        "$GATE_WIN/L6/config.json" "$EXE" "$REF_WIN/$REF_ARM/config.json"
    REF_NOTE=" (REF_WIN unset: a stand-in built from $GATE_WIN/L6/config.json with exe -> $(basename "$EXE"); a real run needs the l6i window)"
fi
REFCFG=$REF_WIN/$REF_ARM/config.json
log "reference: $REFCFG$REF_NOTE"
cfg_vs_ref "$NEWCFG" "$REFCFG" || { log "the new config differs from the measured $REF_ARM arm beyond port / log / STRATA_CONV_TIER_DIR: not deploying"; exit 1; }
LOG=$(cfg_get "$NEWCFG" log); MODEL=$(cfg_get "$NEWCFG" model_name)
[ "$LOG" = "$BASE_LOG" ] || log "note: the l6i config's engine log $LOG is not the l6 config's $BASE_LOG"
log "engine log $LOG ($(stat -c %s "$LOG" 2>/dev/null || echo 0) bytes); model $MODEL"

# count to EOF (grep -c): 'tail | grep -q' under pipefail + trap '' PIPE fails falsely on a log > ~100 KB (review wf_a14256e6)
cnt_F() { tail -c +"$(( $2 + 1 ))" "$1" | grep -acF -- "$3" || true; }   # cnt_F <log> <offset> <fixed string>
cnt_E() { tail -c +"$(( $2 + 1 ))" "$1" | grep -acE -- "$3" || true; }   # cnt_E <log> <offset> <ERE>
cnt_Ei() { tail -c +"$(( $2 + 1 ))" "$1" | grep -aciE -- "$3" || true; }
# log_gate <log> <offset> <label>: INFO only - the l6i lines of the new run, parsed by l6i_summary.py (the window's (log)
# parser): counts; a line that does not parse (the scan's bad split / read cuts lines), or a give-back line GB_RE misses, is a
# WARN; never a rollback.  The scan's overall status is not used: in a short live watch 0 read cuts lines (no cut read in the
# traffic) or a split line still to come are normal, so they are INFO (amended before any data, 2026-12-05)
log_gate() {
    local seg ns nc out bs bc; seg=$(mktemp "${TMPDIR:-/tmp}/deploy-l6i-seg.XXXXXX")
    tail -c +"$(( $2 + 1 ))" "$1" > "$seg" 2>/dev/null || true
    ns=$(grep -acF -- "$SPLIT_RE" "$seg" || true); nc=$(grep -acF -- "$CUTS_RE" "$seg" || true)
    out=$("$VPY" -I -B "$SUMPY" --scan "$seg" --l6i 2>&1 | tail -1 || true); rm -f -- "$seg"
    bs=$(echo "$out" | sed -n 's/.*bad lines: split \([0-9]*\) read cuts \([0-9]*\) .*/\1/p'); bc=$(echo "$out" | sed -n 's/.*bad lines: split \([0-9]*\) read cuts \([0-9]*\) .*/\2/p')
    LG_N=$(( ns + nc ))
    if [ "$LG_N" -ge 1 ]; then log "log gate ($3): INFO - give-back split $ns, read cuts $nc line(s) in the new run$([ "$nc" = 0 ] && echo " (0 read cuts: no cut read in the traffic so far, INFO)"); parser: ${out:0:400}"
    else log "log gate ($3): INFO - no 'give-back split' / 'read cuts' line yet (no give-back / no cut read in the live traffic so far); parser: ${out:0:300}"; fi
    case "$out" in *"GB_RE misses 0"*) ;; *) log "WARN: log gate ($3): a give-back line GB_RE does not match - not a rollback, look at the engine log" ;; esac
    if [ -z "$bs" ] || [ -z "$bc" ]; then log "WARN: log gate ($3): l6i_summary's scan gave no 'bad lines' counts ('${out:0:200}') - not a rollback"
    elif [ "$bs" != 0 ] || [ "$bc" != 0 ]; then log "WARN: log gate ($3): l6i_summary's parser flags $bs split / $bc read cuts line(s) that do not parse (see above) - not a rollback, look at the engine log"; fi; }

if [ "$DRY" = 1 ]; then
    G=$(mktemp -d "${TMPDIR:-/tmp}/deploy-l6i-gate.XXXXXX"); ST_BAD=0
    st() { echo "  self-test: $1: $2"; case "$2" in *FAIL*) ST_BAD=$((ST_BAD + 1)) ;; esac; }
    LG=$GATE_WIN/L6/engine.log; LB=$GATE_WIN/BASE/engine.log
    [ -s "$LG" ] && [ -s "$LB" ] || { log "self-test logs missing ($LG / $LB)"; exit 1; }
    if gate "$LG" 0 "$SPLIT" "$MIN_FREE_MIB" "$CAPTURE_FLOOR_MIB" "$G/a.json" boot > "$G/g.txt" 2>&1; then grc=PASS; else grc=FAIL; fi
    sed 's/^/  self-test (l6s window L6 engine.log = the l6 binary, boot gate): /' "$G/g.txt"
    st "boot gate on the l6 engine.log (want PASS)" "$grc"
    v=$(cnt_F "$LG" 0 "$MV_LINE");  st "MOVE startup line on the l6 engine.log ($(stat -c %s "$LG") bytes, OFF 0): $v (want >= 1)" "$([ "$v" -ge 1 ] && echo PASS || echo FAIL)"
    v=$(cnt_F "$LB" 0 "$MV_LINE");  st "MOVE startup line on the l6s BASE (l5) engine.log: $v (want 0 - the expression discriminates)" "$([ "$v" = 0 ] && echo PASS || echo FAIL)"
    v=$(cnt_F "$LG" 0 "$GB_LINE");  st "GIVEBACK_DIRECT startup line on the l6 engine.log: $v (want >= 1)" "$([ "$v" -ge 1 ] && echo PASS || echo FAIL)"
    v=$(cnt_E "$LG" 0 'reads resident experts in place.*: 48 of 48 layers'); st "MMQ 48 of 48 on the l6 engine.log: $v (want >= 1)" "$([ "$v" -ge 1 ] && echo PASS || echo FAIL)"
    # an engine log of the l6i binary (synthetic: the l6 log with its engine start rewritten to the l6i exe + l6i lines)
    LI=$G/l6i.log
    # (as the l6i binary logs: each give-back line followed by its split line - the split lines are made from the l6 log's own
    # give-back lines with l6i_summary's GB_RE)
    { sed "s#engine started: $EXE_OLD #engine started: $EXE #" "$LG" | "$VPY" -I -B -c 'import importlib.util,sys
s=importlib.util.spec_from_file_location("l6i", sys.argv[1]); m=importlib.util.module_from_spec(s); s.loader.exec_module(m)
for x in sys.stdin:
    sys.stdout.write(x); g=m.GB.GB_RE.search(x)
    if g and "gave back" in x:
        t, c = float(g.group(4)), float(g.group(6) or 0.0)
        print(f"strata batch: slot {g.group(1)} give-back split: tokens={g.group(2)} total_ms={t:.1f} copy_ms={c:.1f} lane_ms=0.5 lane_give=0 discard_ms=0.1 rest_ms={t - c - 0.6:.1f}")' "$SUMPY"
      echo "strata batch: slot 3 gave back 131072 tokens of this conversation (all it holds, and 1 checkpoint of its own, moved) in 101.5 ms path=direct copy_ms=80.2"
      echo "strata batch: slot 3 give-back split: tokens=131072 total_ms=101.5 copy_ms=80.2 lane_ms=12.0 lane_give=131072 discard_ms=0.0 rest_ms=9.3"
      echo "strata serve: read cuts: n=32100 resume=100 parts=2 [100-32093 batched message+turn ck=ok ms=900.0 ck_ms=12.5] [32093-32099 windows end ck=skip ms=40.0 ck_ms=0.0]"; } > "$LI"
    NGB=$(grep -ac 'gave back .* tokens of this conversation' "$LI" || true)
    if last_start_is "$LI" 0 "$EXE"; then st "the deploy's engine check: last engine start in an l6i log is $(basename "$EXE")" PASS; else st "engine check on the l6i log ('${LAST_ES:0:100}')" FAIL; fi
    if last_start_is "$LG" 0 "$EXE"; then st "the deploy's engine check rejects an l6 start (l6 log)" FAIL; else st "the deploy's engine check rejects an l6 start (l6 log)" PASS; fi
    if last_start_is "$LG" 0 "$EXE_OLD"; then st "rollback confirmation expression: last start in the l6 engine.log is $(basename "$EXE_OLD")" PASS; else st "rollback confirmation expression on the l6 engine.log ('${LAST_ES:0:100}')" FAIL; fi
    if last_start_is "$LI" 0 "$EXE_OLD"; then st "rollback confirmation rejects an l6i start" FAIL; else st "rollback confirmation rejects an l6i start" PASS; fi
    v=$(cnt_F "$LI" 0 "$MV_LINE"); w=$(cnt_F "$LI" 0 "$GB_LINE"); st "MOVE / GIVEBACK_DIRECT lines on the l6i log: $v / $w (want >= 1 each)" "$([ "$v" -ge 1 ] && [ "$w" -ge 1 ] && echo PASS || echo FAIL)"
    LG_N=0; log_gate "$LI" 0 "self-test, l6i log" > "$G/lg1.txt"; n1=$LG_N; LG_N=0; log_gate "$LG" 0 "self-test, l6 log" > "$G/lg2.txt"; n2=$LG_N
    sed 's/^/    /' "$G/lg1.txt" "$G/lg2.txt"
    st "log gate (INFO only): l6i log $n1 line(s) (want $(( NGB + 1 )): a split per give-back line + 1 read cuts), l6 log $n2 (want 0); the parser reports PASS (every give-back line paired), no WARN" \
       "$([ "$n1" = $(( NGB + 1 )) ] && [ "$NGB" -ge 2 ] && [ "$n2" = 0 ] && grep -q "paired $NGB of $NGB" "$G/lg1.txt" && grep -q ' PASS$' "$G/lg1.txt" && ! grep -q WARN "$G/lg1.txt" "$G/lg2.txt" && echo PASS || echo FAIL)"
    # a short live watch: split lines but 0 read cuts (and one give-back line without its split yet) -> INFO, no WARN
    grep -av 'strata serve: read cuts:' "$LI" > "$G/l6i-nocut.log"
    echo "strata batch: slot 5 gave back 9000 tokens of this conversation (its turn checkpoint) in 20.0 ms path=direct-ckpt copy_ms=10.0" >> "$G/l6i-nocut.log"
    rc=0; LG_N=0; log_gate "$G/l6i-nocut.log" 0 "self-test, 0 read cuts" > "$G/lg4.txt" || rc=$?
    sed 's/^/    /' "$G/lg4.txt"
    st "log gate on split lines with 0 read cuts lines and an unpaired give-back line (the scan's status FAIL is not used): INFO, no WARN, rc 0" \
       "$([ "$rc" = 0 ] && grep -q '0 read cuts: no cut read in the traffic so far, INFO' "$G/lg4.txt" && grep -q 'followed by their split line' "$G/lg4.txt" && ! grep -q WARN "$G/lg4.txt" && echo PASS || echo FAIL)"
    echo "strata batch: slot 3 give-back split: tokens=9 total_ms=1.0 copy_ms=1.0" >> "$LI"
    echo "strata serve: read cuts: n=100 resume=0 parts=0" >> "$LI"       # (parts=0: a bad line, no parser crash)
    rc=0; log_gate "$LI" 0 "self-test, bad line" > "$G/lg3.txt" || rc=$?
    sed 's/^/    /' "$G/lg3.txt"
    st "log gate on an unparsable split line + a parts=0 read cuts line: WARN (1 split / 1 read cuts), rc 0 (no rollback)" \
       "$([ "$rc" = 0 ] && grep -q 'WARN: log gate (self-test, bad line): l6i_summary.s parser flags 1 split / 1 read cuts line' "$G/lg3.txt" && echo PASS || echo FAIL)"
    mv=$(cnt_Ei "$LG" 0 "$ERR_RE"); st "error expression on the l6 engine.log: $mv (want 0)" "$([ "$mv" = 0 ] && echo PASS || echo FAIL)"
    # REF_WIN's verdict check
    mkdir -p "$G/r1" "$G/r2" "$G/r3" "$G/r4"
    echo "==> decide L6I (l6i, log-only): PASS (32 criteria passed)" > "$G/r1/summary.md"
    printf '%s\n' "==> decide L6I (l6i, log-only): PASS (32 criteria passed)" "==> decide L6I (l6i, log-only): FAIL - failed: x" > "$G/r2/summary.md"
    echo "==> decide L6I (l6i, log-only): INCONCLUSIVE - inconclusive: (b') x (31 criteria passed)" > "$G/r3/summary.md"
    echo "==> decide L6 (l6s, sibling only): PASS (21 criteria passed)" > "$G/r4/summary.md"
    r=""; for x in r1 r2 r3 r4; do if ref_verdict "$G/$x/summary.md"; then r="${r}1"; else r="${r}0"; fi; done
    st "REF_WIN verdict check: one L6I PASS line accepted; two decide lines / INCONCLUSIVE / an l6s PASS refused ($r, want 1000)" "$([ "$r" = 1000 ] && echo PASS || echo FAIL)"
    # the config comparison discriminates: the stand-in reference passes (above), the l6 arm's own config (exe l6) fails
    if cfg_vs_ref "$NEWCFG" "$GATE_WIN/L6/config.json" > "$G/c.txt" 2>&1; then v=FAIL; else v=PASS; fi
    st "config check refuses the l6 arm's config as reference ($(grep -o 'differs in [^ ]*' "$G/c.txt" | head -1))" "$v"
    v=$(python3 -I -c 'import json,sys; a=json.load(open(sys.argv[1])); b=json.load(open(sys.argv[2])); d=[k for k in set(a)|set(b) if a.get(k)!=b.get(k)]; print(",".join(sorted(d)))' "$C/$BASE" "$NEWCFG")
    st "the l6i config differs from $BASE in: '$v' (want 'exe' only)" "$([ "$v" = exe ] && echo PASS || echo FAIL)"
    if python3 -I -c 'import ast,sys; ast.parse(open(sys.argv[1]).read())' "$L/perf3/speed_gate.py" && grep -q -- '--engine-log' "$L/perf3/speed_gate.py"; then v=PASS; else v=FAIL; fi
    st "speed_gate.py parses and takes --engine-log" "$v"
    if "$VPY" -I -B "$SUMPY" --self-test > "$G/st.txt" 2>&1; then v=PASS; else v=FAIL; fi
    st "l6i_summary.py --self-test ($(tail -1 "$G/st.txt"))" "$v"
    # the pre-PASS instance checks are wired after the health retries
    if grep -q 'rollback "server restarted during the pre-PASS health retries' "$0" && grep -q 'rollback "engine restarted during the pre-PASS health retries' "$0"; then
        st "pre-PASS: MainPID / NRestarts / engine starts re-checked after the health retries" PASS; else st "pre-PASS instance checks not wired" FAIL; fi
    rm -rf "$G"
    cat <<PLAN
  plan (not run; launch the real run with: REF_WIN=<l6i window dir> $L/perf3/deploy-l6i.sh --detach):
    1. hub post start; byte offset of $LOG
    2. systemctl --user stop strata.service
    3. ln -sfn $TARGET $C/production.json   (old target $BASE kept)
    4. systemctl --user start strata.service; /health loaded within $HEALTH_S s
    5. gate (boot); MMQ 48 of 48; engine started with $(basename "$EXE"); MOVE startup line; GIVEBACK_DIRECT line; v31_smoke.py --url $URL --model $MODEL;
       speed gate: speed_gate.py $URL $MODEL 3 --engine-log $LOG >= ${MIN_READ_TOKS:-4500}; log gate (INFO); same instance
    6. watch $WATCH_MIN min (MainPID / NRestarts / one engine start / health), gate (final), log gate (INFO), INFO give-back paths, WARN host-ckpt / errors
    7. pre-PASS same instance + /health (+ the instance again after the retries); hub post end; any FAIL -> rollback: stop, relink $BASE, start, health, fresh $(basename "$EXE_OLD") start
  rollback command: $ROLLBACK_CMD
PLAN
    if [ "$ST_BAD" = 0 ]; then log "dry run done: self-tests PASS (log $LOGF, config $NEWCFG)"; exit 0; fi
    log "dry run done: $ST_BAD self-test(s) FAIL (log $LOGF, config $NEWCFG)"; exit 1
fi

# ---------------------------------------------------------------- deploy
post "deploy-l6i $TS: Start - Produktion -> $TARGET (l6i-067269c0: nur zwei neue Logzeilen 'read cuts' / 'give-back split', keine Rechenänderung), Server unverändert; ein Neustart, SSD-Tier startet kalt; Referenz $REF_WIN (Log $LOGF)"
OFF=$(stat -c %s "$LOG" 2>/dev/null || echo 0)
DEPLOYING=1; trap 'rc=$?; [ "$DEPLOYING" = 1 ] && rollback "unexpected exit (rc $rc)"' EXIT
trap 'rollback "interrupted (SIGINT)"' INT
trap 'rollback "terminated (SIGTERM)"' TERM
switch_to "$TARGET" || rollback "switch failed"
wait_loaded "$HEALTH_S" || rollback "not loaded within $HEALTH_S s"
PID0=$(systemctl --user show strata.service -p MainPID --value); NR0=$(systemctl --user show strata.service -p NRestarts --value)
G=$L/results/deploy-l6i-$TS.gate.json
gate "$LOG" "$OFF" "$SPLIT" "$MIN_FREE_MIB" "$CAPTURE_FLOOR_MIB" "$G" boot || rollback "boot gate FAIL (see $G)"
ES=$(grep -am1 'engine started:' < <(tail -c +"$((OFF + 1))" "$LOG") || true)
if [ "$(cnt_E "$LOG" "$OFF" 'reads resident experts in place.*: 48 of 48 layers')" -ge 1 ]; then log "MMQ in place: 48 of 48 layers"; else rollback "the new run does not log 'MMQ ... 48 of 48 layers'"; fi
case "$ES" in *"$EXE "*) log "new run: ${ES:0:140}" ;; *) rollback "the new run's engine is not $(basename "$EXE")" ;; esac
if [ "$(cnt_F "$LOG" "$OFF" "$MV_LINE")" -ge 1 ]; then log "L6 still on: $MV_LINE"; else rollback "the new run does not log '$MV_LINE'"; fi
if [ "$(cnt_F "$LOG" "$OFF" "$GB_LINE")" -ge 1 ]; then log "L5 still on: $GB_LINE"; else rollback "the new run does not log '$GB_LINE'"; fi
src=0; "$VPY" -I "$SMOKE" --url "$URL" --model "$MODEL" --label "deploy-l6i-$TS" || src=$?
[ "$src" = 0 ] || rollback "v31_smoke.py FAIL (rc $src)"
# speed gate (Gemini-Neon #23509; Fable-5.2 #23658: the engine's own read rate per probe, not the HTTP wall)
SG=$(python3 -I "$L/perf3/speed_gate.py" "$URL" "$MODEL" 3 --engine-log "$LOG" 2>&1) || true
log "speed gate: $SG (want >= ${MIN_READ_TOKS:-4500}; deploy-l6 2026-12-05: engine 5387-6935 tok/s under live traffic; a 15/48 build ~2500)"
SPD=$(echo "$SG" | sed -n 's/^SPEED \([0-9]*\) .*/\1/p'); SPD=${SPD:-0}
[ "$SPD" -ge "${MIN_READ_TOKS:-4500}" ] || rollback "speed gate FAIL: $SG"
LG_N=0; log_gate "$LOG" "$OFF" "after smoke + speed"
systemctl --user is-active -q strata.service && [ "$(systemctl --user show strata.service -p MainPID --value)" = "$PID0" ] ||
    rollback "server not the same instance after smoke / speed"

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
LG_N=0; log_gate "$LOG" "$OFF" "after the watch"
NEWLOG=$(tail -c +"$((OFF + 1))" "$LOG")
n_own=$(grep -acE 'checkpoints? of its own' <<< "$NEWLOG" || true); n_mv=$(grep -acE 'checkpoints? of its own, moved' <<< "$NEWLOG" || true)
n_dc=$(grep -ac 'path=direct-ckpt' <<< "$NEWLOG" || true); n_hc=$(grep -ac 'path=host-ckpt' <<< "$NEWLOG" || true)
n_d=$(grep -ac 'path=direct ' <<< "$NEWLOG" || true); n_h=$(grep -ac 'path=host ' <<< "$NEWLOG" || true)
n_err=$(grep -aciE 'giveback.*(error|ERR|fail)|cuda error|restoring slot [0-9]+ failed' <<< "$NEWLOG" || true)   # copy_from_slot failures log 'restoring slot N failed' (Gemini-Neon #23559)
log "INFO: own-checkpoint full give-backs so far: $n_own, moved $n_mv (L6 unchanged)"
log "INFO: give-back paths so far: direct-ckpt $n_dc, host-ckpt $n_hc (incl. after-verify-err), direct $n_d, host $n_h; giveback/CUDA/slot-restore error lines $n_err"
if [ "$n_hc" -gt 0 ] || [ "$n_err" -gt 0 ]; then
    log "WARN: $n_hc host-ckpt give-backs / $n_err error lines - not a rollback, look at the engine log"
    post "deploy-l6i $TS: WARN host-ckpt $n_hc, Giveback/CUDA-Fehlerzeilen $n_err nach der Beobachtung (kein Rollback; siehe $LOGF)"; fi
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
log "l6i live: PASS - production.json -> $TARGET"
post "deploy-l6i $TS: PASS - Produktion läuft auf $TARGET (l6i-067269c0, Log-only); neue Zeilen bisher: $LG_N ('give-back split' / 'read cuts'); Rollback: $ROLLBACK_CMD"
echo "rollback command: $ROLLBACK_CMD"

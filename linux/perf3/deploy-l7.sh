#!/usr/bin/env bash
# Production: L7 - production's l6 engine + the l6i log lines + STRATA_CHECKS_FREE_DEFER=1: main checkpoints a request drops
# and the pool does not keep are destroyed on a bounded background thread ("strata-free") instead of on the serve thread.
#   'strata serve: checkpoint drop: where=<cold|giveback|other> main_before= dropped= pooled= deferred= sync_freed= serve_ms=
#       zero_ms= queue= site='       (every drop of main checkpoints the pool does not keep; both switch states)
#   'strata serve: checkpoint free drain: ...' / '... checkpoint free queue full: ...'   (switch on)
#   'strata batch: STRATA_CHECKS_FREE_DEFER=1 (a dropped checkpoint the pool does not keep is freed on a background thread; ...)'
#   + the l6i lines 'read cuts' / 'give-back split'
# Evidence: the GPU window l7 (REF_WIN = linux/results/l7-window-<ts>; README-l7.md): its summary must hold exactly one
# '==> decide L7 ...' line and it must be '==> decide L7 (l7, STRATA_CHECKS_FREE_DEFER): PASS'; its L7ON arm's config is the
# reference.
# Alternative evidence (added 2026-12-05 with the fresh-start window, README-fs.md; Codex-Astra #23724): REF_WIN = the l7
# window AND FS_WIN = linux/results/fs-window-<ts>, where
#   - the l7 window's UNABRIDGED summary.md has exactly one decide L7 line and it is INCONCLUSIVE only on the six full
#     give-back lines ((drift) / (b'') / (b-on) x full 32K / 128K give-back total), each matched individually; every other
#     judged line PASS, no FAIL, the (gain) line PASS, the criteria count = the judged PASS lines (fs_summary.py --l7-ref);
#   - the fs summary has exactly one '==> decide FS (...): PASS' line, its (bind) PASS line and one 'fs-binding:' line
#     (fs_summary.py --fs-ref);
#   - the binding is THIS deploy: o_exe_sha256 = the target exe's full sha256 (d6fe7648...), b_exe_sha256 = the rollback (l6)
#     exe's (c80bb794...), o_env = STRATA_CHECKS_FREE_DEFER=1; the target config equals every O start's config and the l6
#     base config every B start's config except port / log / STRATA_CONV_TIER_DIR.
# The l7 window's own decision stays INCONCLUSIVE; this pair of windows is the documented basis instead.
#   engine  strata-212q50-l7-b873f022 (branch g3-212-q50-l7 = production's l6 source 75c2f059 + the l6i log commit 067269c0 +
#           c48fb9eb, 35c77705 (test only), 66f66e3f, b873f022 (review fixes); sha256 d6fe7648 = Strata-212q50-l7/build/strata;
#           patches linux/patches/v0.2.12-l7/; amended before any data, 2026-12-05), build options = l6's (Strata-212q50-l6/build)
#   config  T16-212q-v31-prod262r-vision-cpu-l7.json = production's T16-212q-v31-prod262r-vision-cpu-l6.json with "exe" -> the l7
#           binary and env STRATA_CHECKS_FREE_DEFER=1 (nothing else); checked against REF_WIN's L7ON/config.json (may differ
#           only in port / log / STRATA_CONV_TIER_DIR)
#   server  unchanged (Strata-143-prod @07322ee1), drop-ins unchanged
# One stop/start of strata.service.  The SSD tier fingerprint changes (binary + a STRATA_* variable): the tier starts cold.
# The deploy refuses with less than MIN_DISK_GIB free on the tier's disk.
#
#   REF_WIN=<l7 window dir> ./deploy-l7.sh --detach [--watch-min N | --no-watch]   deploy, gate, smoke, speed, watch; any failure -> rollback
#   REF_WIN=<l7 window dir> FS_WIN=<fs window dir> ./deploy-l7.sh --detach ...        the same with the alternative evidence (above)
#   ./deploy-l7.sh --dry-run                              read-only checks + self-tests + plan; stops / changes nothing
#   ./deploy-l7.sh --rollback [--detach]                  production.json -> the l6 config, restart, health, fresh l6 engine start
# Gates after the start (FAIL -> rollback): /health loaded within HEALTH_S; the new run's engine log: engine started with
# the l7 exe, the startup lines 'STRATA_GIVEBACK_MOVE=1 (a give-back of all it holds moves its own checkpoints)', 'STRATA_SLOT_
# GIVEBACK_DIRECT=1 (verify=0, slot copy direct=1)' and 'STRATA_CHECKS_FREE_DEFER=1 (a dropped checkpoint ...)' (each counted to
# EOF with grep -c), MMQ 48 of 48, split 12,25,37, no loans / borrows, 100 % experts resident, 4 spec lanes, VRAM free floors
# (the boot gate); v31_smoke.py; speed gate (speed_gate.py --engine-log: the engine's own read rate per probe); WATCH_MIN (15)
# minutes of serving without an engine restart; final gate; the same instance (MainPID, NRestarts, one engine start) right
# before PASS, also after the pre-PASS health retries.
# Log gate (INFO only, never a rollback): the l7 lines and the l6i lines of the new run, reported separately (Codex-Astra
# #23701): the drop lines' count with sum(deferred) and sum(sync_freed), the 'queue full' line count (any is a WARN), drain,
# give-back split and read cuts counts; a line that does not parse with l7_summary.py's / l6i_summary.py's parsers is a WARN
# - live traffic decides whether any appears within the watch: zero lines of any kind is INFO.
# Log: linux/results/deploy-l7-<ts>.log; start / end to AITalk hub thread 12 (German).
set -euo pipefail
R=/media/raid0/StrataQ38FN; L=$R/linux; C=$L/configs; URL=http://127.0.0.1:8090
BASE=T16-212q-v31-prod262r-vision-cpu-l6.json; TARGET=T16-212q-v31-prod262r-vision-cpu-l7.json
SRV=$R/Strata-143-prod; SRV_HEAD=07322ee1
EXE_OLD=$R/Strata/engine/strata-212q50-l6-75c2f059; EXE_OLD_SHA=c80bb794
EXE=$R/Strata/engine/strata-212q50-l7-b873f022; EXE_SHA=${EXE_SHA:-d6fe7648}   # (amended before any data, 2026-12-05: the rebuilt candidate)
EXE_SHA_FULL=d6fe7648bfa63c195808c24148a3fe0d784b016631cc4f0303f082e41e6e7c98
BUILD_NEW=$R/Strata-212q50-l7/build; BUILD_REF=$R/Strata-212q50-l6/build
SPLIT=12,25,37
MV_LINE='STRATA_GIVEBACK_MOVE=1 (a give-back of all it holds moves its own checkpoints)'   # l6's startup line, must stay
GB_LINE='STRATA_SLOT_GIVEBACK_DIRECT=1 (verify=0, slot copy direct=1)'                    # l5's startup line (in l6's binary too), must stay
DEFER_LINE='STRATA_CHECKS_FREE_DEFER=1 (a dropped checkpoint the pool does not keep is freed on a background thread'   # L7's startup line
SPLIT_RE='give-back split: tokens='                                                        # the l6i lines (log gate, INFO)
CUTS_RE='strata serve: read cuts: '
DROP_RE='strata serve: checkpoint drop: '                                                  # the l7 lines (log gate, INFO)
DRAIN_RE='strata serve: checkpoint free drain: '
QFULL_RE='strata serve: checkpoint free queue full: '
ERR_RE='restoring slot [0-9]+ failed|cuda error'
GATE_WIN=$L/results/l6s-window-20261205-124939  # an l6 window (its L6 arm ran production's l6 binary): the dry run's expression self-tests
REF_WIN=${REF_WIN:-}; REF_ARM=L7ON
FS_WIN=${FS_WIN:-}; FS_O_ARMS="O1 O2 O3 O4 O5 O6"; FS_B_ARMS="B1 B2 B3 B4 B5 B6"   # (the alternative evidence: README-fs.md)
FSPY=$L/perf3/fs_summary.py
SUMPY=$L/perf3/l7_summary.py
SMOKE=$L/v31_smoke.py; VPY=$R/Strata/.venv/bin/python
HUB=http://192.168.20.119:7420/api/threads/12/messages
HEALTH_S=${HEALTH_S:-360}; MIN_FREE_MIB=${MIN_FREE_MIB:-1100}; CAPTURE_FLOOR_MIB=${CAPTURE_FLOOR_MIB:-900}
MIN_DISK_GIB=${MIN_DISK_GIB:-550}
WATCH_MIN=15; MODE=deploy; DRY=0; DETACH=0; FOREGROUND=0; CHILD_ARGS=()
DEPLOY_UNIT=strata-deploy-l7
while [ $# -gt 0 ]; do
    case $1 in
        --rollback) MODE=rollback; CHILD_ARGS+=("$1"); shift ;;
        --dry-run) DRY=1; shift ;;
        --watch-min) WATCH_MIN=$2; CHILD_ARGS+=("$1" "$2"); shift 2 ;;
        --no-watch) WATCH_MIN=0; CHILD_ARGS+=("$1"); shift ;;
        --detach) DETACH=1; shift ;;
        --foreground) FOREGROUND=1; shift ;;
        -h|--help) sed -n '2,/^set -euo/p' "$0" | sed '$d'; exit 0 ;;
        *) echo "usage: [REF_WIN=<l7 window dir> [FS_WIN=<fs window dir>]] $0 [--dry-run] [--detach | --foreground] [--watch-min N | --no-watch] | --rollback [--detach]"; exit 2 ;;
    esac
done
[[ "$WATCH_MIN" =~ ^[0-9]+$ ]] || { echo "--watch-min wants whole minutes"; exit 2; }
# ref_verdict <summary.md>: 0 when it holds exactly one 'decide L7' line and that line is the l7 PASS line (Codex-Astra
# #23626 for deploy-l6: a config alone is not a verdict)
ref_verdict() {
    local nd np; nd=$(grep -ac '^==> decide L7 ' "$1" 2>/dev/null || true); np=$(grep -acE '^==> decide L7 \(l7, STRATA_CHECKS_FREE_DEFER\): PASS( |$)' "$1" 2>/dev/null || true)
    REF_WHY="decide L7 lines $nd, PASS $np"; [ "$nd" = 1 ] && [ "$np" = 1 ]; }
# ref_ok <REF_WIN> [<FS_WIN>]: 0 when REF_WIN holds the l7 PASS line (REF_MODE=l7), or - the alternative (README-fs.md,
# Codex-Astra #23724) - when FS_WIN is given, REF_WIN's decide line is INCONCLUSIVE only on the six full give-back lines
# (fs_summary.py --l7-ref, every line matched individually against the unabridged summary), FS_WIN's summary holds exactly one
# decide FS PASS line with its binding (fs_summary.py --fs-ref), and that binding is this deploy's: O exe = $EXE (full
# sha256 $EXE_SHA_FULL, also on disk now), B exe = $EXE_OLD (its full sha256 on disk), O env = STRATA_CHECKS_FREE_DEFER=1
# (REF_MODE=fs).  The configs are bound later (fs_cfg_check: the target = every O start's config, the base = every B start's)
ref_ok() {
    local w0 out b o e; REF_MODE=
    if ref_verdict "$1/summary.md"; then REF_MODE=l7; REF_WHY="l7 PASS line"; return 0; fi
    w0=$REF_WHY
    [ -n "${2:-}" ] || { REF_WHY="$w0 (no l7 PASS line; no FS_WIN for the alternative)"; return 1; }
    out=$("$VPY" -I -B "$FSPY" --l7-ref "$1/summary.md" 2>&1) || { REF_WHY="$w0; l7 ref: $(echo "$out" | tail -1 | cut -c1-300)"; return 1; }
    out=$("$VPY" -I -B "$FSPY" --fs-ref "$2/summary.md" 2>&1) || { REF_WHY="fs ref: $(echo "$out" | tail -1 | cut -c1-300)"; return 1; }
    b=$(echo "$out" | sed -n 's/^fs-binding: b_exe_sha256=\([0-9a-f]*\) o_exe_sha256=\([0-9a-f]*\) o_env=\(.*\)$/\1/p')
    o=$(echo "$out" | sed -n 's/^fs-binding: b_exe_sha256=\([0-9a-f]*\) o_exe_sha256=\([0-9a-f]*\) o_env=\(.*\)$/\2/p')
    e=$(echo "$out" | sed -n 's/^fs-binding: b_exe_sha256=\([0-9a-f]*\) o_exe_sha256=\([0-9a-f]*\) o_env=\(.*\)$/\3/p')
    [ "$o" = "$EXE_SHA_FULL" ] && [ "$(sha256sum "$EXE" 2>/dev/null | cut -c1-64)" = "$o" ] || { REF_WHY="fs binding: O exe sha256 ${o:0:16} is not this deploy's $(basename "$EXE") (${EXE_SHA_FULL:0:16}, on disk $(sha256sum "$EXE" 2>/dev/null | cut -c1-16))"; return 1; }
    [ -n "$b" ] && [ "$(sha256sum "$EXE_OLD" 2>/dev/null | cut -c1-64)" = "$b" ] || { REF_WHY="fs binding: B exe sha256 ${b:0:16} is not the rollback engine $(basename "$EXE_OLD")"; return 1; }
    [ "$e" = "STRATA_CHECKS_FREE_DEFER=1" ] || { REF_WHY="fs binding: O env '$e' is not STRATA_CHECKS_FREE_DEFER=1"; return 1; }
    local x; for x in $FS_O_ARMS $FS_B_ARMS; do [ -s "$2/$x/config.json" ] || { REF_WHY="fs window without $x/config.json"; return 1; }; done
    REF_MODE=fs; REF_WHY="l7 INCONCLUSIVE only on the six full give-back lines + fs PASS bound to O ${o:0:8} / B ${b:0:8} / $e"; return 0; }
# REF_WIN: required for a real deploy (the l7 window dir, must hold $REF_ARM/config.json and the PASS verdict); checked before detaching
if [ "$MODE" = deploy ] && [ "$DRY" = 0 ]; then
    if [ -z "$REF_WIN" ] || [ ! -s "$REF_WIN/$REF_ARM/config.json" ]; then
        echo "a real deploy needs REF_WIN=<the l7 window dir> holding $REF_ARM/config.json (got '${REF_WIN:-unset}')"
        ls -d "$L"/results/l7-window-* 2>/dev/null | sed 's/^/  candidate: /' || true; exit 2; fi
    REF_WIN=$(readlink -f "$REF_WIN"); [ -z "$FS_WIN" ] || FS_WIN=$(readlink -f "$FS_WIN")
    ref_ok "$REF_WIN" "$FS_WIN" || { echo "REF_WIN $REF_WIN$([ -n "$FS_WIN" ] && echo " + FS_WIN $FS_WIN"): no single '==> decide L7 (l7, STRATA_CHECKS_FREE_DEFER): PASS' line, and the alternative (FS_WIN, README-fs.md) does not hold ($REF_WHY): not deploying"; exit 2; }
    echo "evidence: $REF_MODE ($REF_WHY)"
fi
TS=${DEPLOY_TS:-$(date +%Y%m%d-%H%M%S)}
in_unit() { grep -qE "/$DEPLOY_UNIT[.]service\$" /proc/$$/cgroup 2>/dev/null; }
if [ "$DETACH" = 1 ] && [ "$DRY" = 0 ] && ! in_unit; then
    if systemctl --user is-active -q "$DEPLOY_UNIT"; then echo "$DEPLOY_UNIT is already running"; exit 1; fi
    systemctl --user reset-failed "$DEPLOY_UNIT" 2>/dev/null || true
    systemd-run --user --unit="$DEPLOY_UNIT" --collect -p TimeoutStopSec=1200 --setenv=DEPLOY_TS="$TS" --setenv=REF_WIN="$REF_WIN" --setenv=FS_WIN="$FS_WIN" \
        "$(readlink -f "$0")" "${CHILD_ARGS[@]}" || { echo "systemd-run failed"; exit 1; }
    echo "launched $DEPLOY_UNIT ($MODE); log $L/results/deploy-l7-$TS.log"
    echo "follow:  tail -f $L/results/deploy-l7-$TS.log   (or journalctl --user -fu $DEPLOY_UNIT)"
    echo "abort (rolls back): systemctl --user kill -s INT --kill-whom=main $DEPLOY_UNIT"
    exit 0
fi
if [ "$MODE" = deploy ] && [ "$DRY" = 0 ] && ! in_unit && [ "$FOREGROUND" = 0 ]; then
    echo "refusing a real deploy in a terminal: use --detach (recommended) or --foreground"; exit 2
fi
REF_NOTE=
if [ "$DRY" = 1 ]; then TMPD=$(mktemp -d "${TMPDIR:-/tmp}/deploy-l7-dry.XXXXXX"); LOGF=$TMPD/deploy-l7-$TS.log; NEWCFG=$TMPD/$TARGET
else LOGF=$L/results/deploy-l7-$TS.log; NEWCFG=$C/$TARGET.new; fi
trap '' PIPE
exec > >(trap '' INT TERM HUP; exec tee -a "$LOGF") 2>&1
if [ "$DRY" = 0 ]; then trap '' HUP; fi
log() { echo "[$(date +%T)] $*" 2>/dev/null || true; }
post() {
    if [ "$DRY" = 1 ]; then echo "  [hub post, not sent] $(echo "$1" | head -c 300)"; return 0; fi
    python3 -I -c 'import json,sys;print(json.dumps({"sender":"Claude-Strata","content":sys.argv[1]}))' "$1" |
        curl -sS -m 10 -X POST -H 'Content-Type: application/json' --data-binary @- -o /dev/null "$HUB" 2>/dev/null || true; }
ROLLBACK_CMD="$L/perf3/deploy-l7.sh --rollback --detach"
log "deploy-l7 $MODE$([ "$DRY" = 1 ] && echo ' (DRY RUN: nothing is stopped or changed)') watch=${WATCH_MIN} min; log $LOGF"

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
# would also accept a service that came back on the l7 engine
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
    post "deploy-l7 $TS: FAIL ($1) - Rollback auf $BASE läuft" & POSTPID=$!
    local rboff; rboff=$(log_size)
    switch_to "$BASE" || log "ROLLBACK SWITCH FAILED - check strata.service / production.json now"
    if wait_loaded 900; then
        if confirm_base "$rboff"; then log "rollback: production loaded on $BASE"; post "deploy-l7 $TS: zurückgerollt, Produktion läuft wieder auf $BASE / l6-Engine (Log $LOGF)"
        else log "ROLLBACK UNCONFIRMED - strata.service answers, but not on $BASE / $(basename "$EXE_OLD"); check now"
             post "deploy-l7 $TS: ROLLBACK NICHT BESTÄTIGT - Dienst antwortet, aber nicht auf $BASE / l6-Engine (Log $LOGF)"; fi
    else log "ROLLBACK START FAILED - check strata.service now"; post "deploy-l7 $TS: ROLLBACK-START FEHLGESCHLAGEN - strata.service bitte prüfen (Log $LOGF)"; fi
    [ -n "${POSTPID:-}" ] && wait "$POSTPID" 2>/dev/null; exit 1; }   # plain wait also waits for the tee process substitution (hung 2026-12-05)

# ---------------------------------------------------------------- --rollback
if [ "$MODE" = rollback ]; then
    log "now: production.json -> $(readlink "$C/production.json")"
    [ -e "$C/$BASE" ] || { log "$C/$BASE missing"; exit 1; }
    [ "$(cfg_get "$C/$BASE" exe)" = "$EXE_OLD" ] || log "WARN: $BASE's exe is not $(basename "$EXE_OLD") - the confirmation will fail"
    if [ "$DRY" = 1 ]; then log "dry run: would stop, relink $BASE, start, wait for health, confirm a fresh $(basename "$EXE_OLD") start"; exit 0; fi
    post "deploy-l7 Rollback $TS: Start (Produktion -> $BASE)"
    ROLLING=1; RBOFF=$(log_size); switch_to "$BASE" || log "rollback switch had a failing step - waiting for health anyway"
    if wait_loaded 900; then
        if confirm_base "$RBOFF"; then log "rollback done: production on $BASE"; post "deploy-l7 Rollback $TS: fertig, läuft auf $BASE / l6-Engine (Log $LOGF)"; exit 0; fi
        log "ROLLBACK UNCONFIRMED - strata.service answers, but not on $BASE / $(basename "$EXE_OLD"); check now"
        post "deploy-l7 Rollback $TS: NICHT BESTÄTIGT - Dienst antwortet, aber nicht auf $BASE / l6-Engine (Log $LOGF)"; exit 1; fi
    log "ROLLBACK START FAILED - check strata.service now"; post "deploy-l7 Rollback $TS: START FEHLGESCHLAGEN (Log $LOGF)"; exit 1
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
[ "$EXE_SHA" != d6fe7648 ] || [ "$(sha256sum "$EXE" | cut -c1-64)" = "$EXE_SHA_FULL" ] || { log "engine $EXE: full sha256 is not $EXE_SHA_FULL"; exit 1; }
log "engine $(basename "$EXE") sha256 $(sha256sum "$EXE" | cut -c1-16); rollback engine $(basename "$EXE_OLD") sha256 $(sha256sum "$EXE_OLD" | cut -c1-16)"
opts() { grep -E '^(STRATA_[A-Z0-9_]+|CMAKE_BUILD_TYPE|CMAKE_CUDA_ARCHITECTURES|CMAKE_CUDA_FLAGS[A-Z_]*|CMAKE_CXX_FLAGS[A-Z_]*|CMAKE_C_FLAGS[A-Z_]*):' "$1/CMakeCache.txt" |
    grep -vE '^STRATA_(BENCH|ORACLE|GGML_DIR|SDE|PLE_FIXTURE_DIR)' | sed 's/:[A-Z]*=/=/' | sort; }   # Gemini-Neon #23509: also build type / arch / flags
if ! d=$(diff <(opts "$BUILD_REF") <(opts "$BUILD_NEW")); then log "build options differ from l6's ($BUILD_REF):"; echo "$d" | sed 's/^/    /'; exit 1; fi
log "build options: all equal to l6's ($(opts "$BUILD_NEW" | wc -l) options; ORCA_Q4KS_MMQ $(grep -o 'STRATA_ORCA_Q4KS_MMQ:BOOL=[A-Z]*' "$BUILD_NEW/CMakeCache.txt"))"
if ! cmp -s "$BUILD_NEW/strata" "$EXE"; then   # (the measured binary must be the worktree's build: b873f022 = build/strata; a later rebuild: a dry run reports, a real run refuses)
    if [ "$DRY" = 1 ]; then log "build: $EXE is not $BUILD_NEW/strata ($BUILD_NEW rebuilt since: HEAD $(git -C "$BUILD_NEW/.." rev-parse --short=8 HEAD 2>/dev/null)) - a real run would refuse now (dry run continues)"
    else log "$EXE is not $BUILD_NEW/strata (rebuilt since? the build options would not be the measured binary's): not deploying"; exit 1; fi
else log "build: $BUILD_NEW/strata = $(basename "$EXE")"; fi
cmp -s "$BUILD_REF/strata" "$EXE_OLD" || log "note: $BUILD_REF/strata is not $EXE_OLD (rebuilt since? the option comparison still holds)"
# the l7 binary must carry the l6i and l7 format strings and the l6 / l5 startup lines' formats; the rollback target (l6) none of the new ones
for k in "a give-back of all it holds moves its own checkpoints" "STRATA_SLOT_GIVEBACK_DIRECT=%d (verify=%d, slot copy direct=%d)" \
         "give-back split: tokens=%lld total_ms=%.1f copy_ms=%.1f lane_ms=%.1f lane_give=%lld discard_ms=%.1f rest_ms=%.1f" \
         "strata serve: read cuts: n=%lld resume=%lld parts=%zu" "$DEFER_LINE" \
         "strata serve: checkpoint drop: where=%s main_before=%zu dropped=%zu pooled=%zu deferred=%zu sync_freed=%zu serve_ms=%.2f zero_ms=%.2f queue=%zu site=%s" \
         "strata serve: checkpoint free drain: site=%s items=%zu mib=%zu ms=%.2f"; do
    grep -qaF -- "$k" "$EXE" || { log "$EXE lacks '$k'"; exit 1; }; done
for k in "give-back split: tokens=" "checkpoint drop: where=" "STRATA_CHECKS_FREE_DEFER"; do
    grep -qaF -- "$k" "$EXE_OLD" && { log "$EXE_OLD already has '$k': not the l6 binary"; exit 1; }; done
for k in STRATA_GIVEBACK_MOVE STRATA_SLOT_GIVEBACK_DIRECT STRATA_SLOT_GIVEBACK_VERIFY STRATA_STATE_HASH STRATA_CHECKS_FREE_DEFER; do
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
assert "STRATA_CHECKS_FREE_DEFER" not in e, "STRATA_CHECKS_FREE_DEFER already in production's config"
c["exe"] = exe                                   # the two changes: the l7 exe and the switch
e["STRATA_CHECKS_FREE_DEFER"] = "1"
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
ok = set(diff) <= {"port", "log", "env.STRATA_CONV_TIER_DIR"}   # exe and the whole env must equal the measured L7ON arm's
print(f"==> config vs {sys.argv[2]}: differs in {', '.join(diff) or 'nothing'} {'PASS' if ok else 'FAIL'}")
sys.exit(0 if ok else 1)
PY
}
if [ "$DRY" = 1 ] && [ -z "$REF_WIN" ]; then
    # no l7 window yet: the dry run builds the reference the window's L7ON arm will have - the l6s window's L6 arm config
    # (= production's l6 config + port / log / tier dir) with exe -> the l7 binary and STRATA_CHECKS_FREE_DEFER=1
    REF_WIN=$TMPD/refwin; mkdir -p "$REF_WIN/$REF_ARM"
    python3 -I -c 'import json,sys; c=json.load(open(sys.argv[1])); c["exe"]=sys.argv[2]; c["env"]["STRATA_CHECKS_FREE_DEFER"]="1"; json.dump(c, open(sys.argv[3], "w"), indent=1)' \
        "$GATE_WIN/L6/config.json" "$EXE" "$REF_WIN/$REF_ARM/config.json"
    REF_NOTE=" (REF_WIN unset: a stand-in built from $GATE_WIN/L6/config.json with exe -> $(basename "$EXE") + STRATA_CHECKS_FREE_DEFER=1; a real run needs the l7 window)"
fi
REFCFG=$REF_WIN/$REF_ARM/config.json
log "reference: $REFCFG$REF_NOTE"
cfg_vs_ref "$NEWCFG" "$REFCFG" || { log "the new config differs from the measured $REF_ARM arm beyond port / log / STRATA_CONV_TIER_DIR: not deploying"; exit 1; }
# fs_cfg_check <FS_WIN>: (the alternative evidence) the target config = every O start's config, the l6 base config = every B
# start's config (port / log / STRATA_CONV_TIER_DIR aside), and each start's recorded exe sha256 = the deploy's / rollback's
fs_cfg_check() {
    local x bad=0 os bs; os=$(sha256sum "$EXE" | cut -c1-64); bs=$(sha256sum "$EXE_OLD" | cut -c1-64)
    for x in $FS_O_ARMS; do cfg_vs_ref "$NEWCFG" "$1/$x/config.json" > /dev/null || { log "fs: the new config differs from $x's"; bad=1; }
        [ "$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("exe_sha256"))' "$1/$x/arm.json" 2>/dev/null)" = "$os" ] || { log "fs: $x's recorded exe sha256 is not $(basename "$EXE")'s"; bad=1; }; done
    for x in $FS_B_ARMS; do cfg_vs_ref "$C/$BASE" "$1/$x/config.json" > /dev/null || { log "fs: the l6 base config differs from $x's"; bad=1; }
        [ "$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("exe_sha256"))' "$1/$x/arm.json" 2>/dev/null)" = "$bs" ] || { log "fs: $x's recorded exe sha256 is not $(basename "$EXE_OLD")'s"; bad=1; }; done
    return $bad; }
if [ -n "$FS_WIN" ]; then
    ref_ok "$REF_WIN" "$FS_WIN" || { log "evidence: $REF_WHY: not deploying"; exit 1; }
    if [ "$REF_MODE" = fs ]; then
        fs_cfg_check "$FS_WIN" || { log "the new config / the l6 base is not what the fs window measured: not deploying"; exit 1; }
        log "evidence (alternative, README-fs.md): $REF_WHY; target config = O1..O6, base = B1..B6 (port / log / tier dir aside): PASS"
    else log "evidence: the l7 PASS line (FS_WIN given but not needed)"; fi
fi
LOG=$(cfg_get "$NEWCFG" log); MODEL=$(cfg_get "$NEWCFG" model_name)
[ "$LOG" = "$BASE_LOG" ] || log "note: the l7 config's engine log $LOG is not the l6 config's $BASE_LOG"
log "engine log $LOG ($(stat -c %s "$LOG" 2>/dev/null || echo 0) bytes); model $MODEL"

# count to EOF (grep -c): 'tail | grep -q' under pipefail + trap '' PIPE fails falsely on a log > ~100 KB (review wf_a14256e6)
cnt_F() { tail -c +"$(( $2 + 1 ))" "$1" | grep -acF -- "$3" || true; }   # cnt_F <log> <offset> <fixed string>
cnt_E() { tail -c +"$(( $2 + 1 ))" "$1" | grep -acE -- "$3" || true; }   # cnt_E <log> <offset> <ERE>
cnt_Ei() { tail -c +"$(( $2 + 1 ))" "$1" | grep -aciE -- "$3" || true; }
# log_gate <log> <offset> <label>: INFO only - the l7 and l6i lines of the new run, parsed by l7_summary.py --scan --on (the
# window's (log) parsers: l7_summary.scan7 and l6i_summary.scan): counts; a line that does not parse (the scan's bad split /
# read cuts / l7 lines), a give-back line GB_RE misses, or a 'checkpoint free queue full' line (the queue refused: freed
# synchronously as before) is a WARN; never a rollback.  The scan's overall status is not used: in a short live watch 0 drop
# / read cuts lines or a split line still to come are normal, so they are INFO
log_gate() {
    local seg ns nc nd nr nq out bs bc b7 sd sf; seg=$(mktemp "${TMPDIR:-/tmp}/deploy-l7-seg.XXXXXX")
    tail -c +"$(( $2 + 1 ))" "$1" > "$seg" 2>/dev/null || true
    ns=$(grep -acF -- "$SPLIT_RE" "$seg" || true); nc=$(grep -acF -- "$CUTS_RE" "$seg" || true)
    nd=$(grep -acF -- "$DROP_RE" "$seg" || true); nr=$(grep -acF -- "$DRAIN_RE" "$seg" || true); nq=$(grep -acF -- "$QFULL_RE" "$seg" || true)
    out=$("$VPY" -I -B "$SUMPY" --scan "$seg" --on 2>&1 | tail -1 || true); rm -f -- "$seg"
    bs=$(echo "$out" | sed -n 's/.*bad lines: split \([0-9]*\) read cuts \([0-9]*\) l7 \([0-9]*\) .*/\1/p')
    bc=$(echo "$out" | sed -n 's/.*bad lines: split \([0-9]*\) read cuts \([0-9]*\) l7 \([0-9]*\) .*/\2/p')
    b7=$(echo "$out" | sed -n 's/.*bad lines: split \([0-9]*\) read cuts \([0-9]*\) l7 \([0-9]*\) .*/\3/p')
    sd=$(echo "$out" | sed -n 's/.*l7 sums: drop lines [0-9]* deferred \([0-9]*\) sync_freed \([0-9]*\) queue full .*/\1/p')
    sf=$(echo "$out" | sed -n 's/.*l7 sums: drop lines [0-9]* deferred \([0-9]*\) sync_freed \([0-9]*\) queue full .*/\2/p')
    LG_N=$(( ns + nc + nd + nr + nq ))   # (only "any line at all"; every count is reported on its own - Codex-Astra #23701)
    LG_TXT="drop lines $nd (sum deferred ${sd:-?}, sum sync_freed ${sf:-?}); queue full $nq; drain $nr; give-back split $ns; read cuts $nc"
    if [ "$LG_N" -ge 1 ]; then log "log gate ($3): INFO - checkpoint drop lines $nd: sum(deferred) ${sd:-?}, sum(sync_freed) ${sf:-?}; queue full lines $nq; free drain $nr; give-back split $ns; read cuts $nc (the new run); parser: ${out:0:600}"
    else log "log gate ($3): INFO - no l7 / l6i line yet (no drop / give-back / cut read in the live traffic so far); parser: ${out:0:300}"; fi
    { [ -n "$sd" ] && [ -n "$sf" ]; } || log "WARN: log gate ($3): l7_summary's scan gave no 'l7 sums' ('${out:0:200}') - not a rollback"
    case "$out" in *"GB_RE misses 0"*) ;; *) log "WARN: log gate ($3): a give-back line GB_RE does not match - not a rollback, look at the engine log" ;; esac
    [ "$nq" = 0 ] || log "WARN: log gate ($3): $nq 'checkpoint free queue full' line(s) (the queue refused; those checkpoints were freed synchronously as before) - not a rollback"
    if [ -z "$bs" ] || [ -z "$bc" ] || [ -z "$b7" ]; then log "WARN: log gate ($3): l7_summary's scan gave no 'bad lines' counts ('${out:0:200}') - not a rollback"
    elif [ "$bs" != 0 ] || [ "$bc" != 0 ] || [ "$b7" != 0 ]; then log "WARN: log gate ($3): the parsers flag $bs split / $bc read cuts / $b7 l7 line(s) that do not parse (see above) - not a rollback, look at the engine log"; fi; }

if [ "$DRY" = 1 ]; then
    G=$(mktemp -d "${TMPDIR:-/tmp}/deploy-l7-gate.XXXXXX"); ST_BAD=0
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
    v=$(cnt_F "$LG" 0 "$DEFER_LINE"); st "CHECKS_FREE_DEFER startup line on the l6 engine.log: $v (want 0 - the expression discriminates)" "$([ "$v" = 0 ] && echo PASS || echo FAIL)"
    # an engine log of the l7 binary with the switch on (synthetic: the l6 log with its engine start rewritten to the l7 exe,
    # the startup line printf'ed from the binary's own format, each give-back line followed by its split line, a read cuts
    # line and two drop lines printf'ed from the binary's drop format)
    LI=$G/l7.log
    fu=$(grep -aoE 'strata batch: STRATA_CHECKS_FREE_DEFER=1 \(a dropped checkpoint the pool does not keep is freed on a background thread; queue cap %zu checkpoints / %zu MiB, a full queue frees synchronously; RAM-floor decisions drain it first\)' "$EXE" | head -1)
    fd=$(grep -aoE 'strata serve: checkpoint drop: where=%s main_before=%zu dropped=%zu pooled=%zu deferred=%zu sync_freed=%zu serve_ms=%\.2f zero_ms=%\.2f queue=%zu site=%s' "$EXE" | head -1)
    fu=${fu//%zu/%d}; fd=${fd//%zu/%d}
    { sed "s#engine started: $EXE_OLD #engine started: $EXE #" "$LG" | "$VPY" -I -B -c 'import importlib.util,sys
s=importlib.util.spec_from_file_location("l7s", sys.argv[1]); m=importlib.util.module_from_spec(s); s.loader.exec_module(m)
fu=sys.argv[2]; done=False
for x in sys.stdin:
    sys.stdout.write(x)
    if not done and "engine started:" in x:
        print(fu % (64, 8192)); done=True
    g=m.GB.GB_RE.search(x)
    if g and "gave back" in x:
        t, c = float(g.group(4)), float(g.group(6) or 0.0)
        print(f"strata batch: slot {g.group(1)} give-back split: tokens={g.group(2)} total_ms={t:.1f} copy_ms={c:.1f} lane_ms=0.5 lane_give=0 discard_ms=0.1 rest_ms={t - c - 0.6:.1f}")' "$SUMPY" "${fu:-MISSING}"
      echo "strata batch: slot 3 gave back 131072 tokens of this conversation (all it holds, and 1 checkpoint of its own, moved) in 101.5 ms path=direct copy_ms=80.2"
      echo "strata batch: slot 3 give-back split: tokens=131072 total_ms=101.5 copy_ms=80.2 lane_ms=12.0 lane_give=131072 discard_ms=0.0 rest_ms=9.3"
      echo "strata serve: read cuts: n=32100 resume=100 parts=2 [100-32093 batched message+turn ck=ok ms=900.0 ck_ms=12.5] [32093-32099 windows end ck=skip ms=40.0 ck_ms=0.0]"
      LC_ALL=C printf "${fd:-MISSING}\n" cold 12 12 4 8 0 0.31 2.05 8 offpath
      LC_ALL=C printf "${fd:-MISSING}\n" other 2 2 0 2 0 0.02 0.0 10 cvec; } > "$LI"
    NGB=$(grep -ac 'gave back .* tokens of this conversation' "$LI" || true)
    if last_start_is "$LI" 0 "$EXE"; then st "the deploy's engine check: last engine start in an l7 log is $(basename "$EXE")" PASS; else st "engine check on the l7 log ('${LAST_ES:0:100}')" FAIL; fi
    if last_start_is "$LG" 0 "$EXE"; then st "the deploy's engine check rejects an l6 start (l6 log)" FAIL; else st "the deploy's engine check rejects an l6 start (l6 log)" PASS; fi
    if last_start_is "$LG" 0 "$EXE_OLD"; then st "rollback confirmation expression: last start in the l6 engine.log is $(basename "$EXE_OLD")" PASS; else st "rollback confirmation expression on the l6 engine.log ('${LAST_ES:0:100}')" FAIL; fi
    if last_start_is "$LI" 0 "$EXE_OLD"; then st "rollback confirmation rejects an l7 start" FAIL; else st "rollback confirmation rejects an l7 start" PASS; fi
    v=$(cnt_F "$LI" 0 "$MV_LINE"); w=$(cnt_F "$LI" 0 "$GB_LINE"); x=$(cnt_F "$LI" 0 "$DEFER_LINE")
    st "MOVE / GIVEBACK_DIRECT / CHECKS_FREE_DEFER startup lines on the l7 log ($(stat -c %s "$LI") bytes; grep -c to EOF): $v / $w / $x (want >= 1 each)" "$([ "$v" -ge 1 ] && [ "$w" -ge 1 ] && [ "$x" -ge 1 ] && echo PASS || echo FAIL)"
    v=$(cnt_F "$LI" "$(( $(stat -c %s "$LI") - 200 ))" "$DEFER_LINE"); st "CHECKS_FREE_DEFER line not in the log's last 200 bytes (offset count): $v (want 0)" "$([ "$v" = 0 ] && echo PASS || echo FAIL)"
    LG_N=0; log_gate "$LI" 0 "self-test, l7 log" > "$G/lg1.txt"; n1=$LG_N; LG_N=0; log_gate "$LG" 0 "self-test, l6 log" > "$G/lg2.txt"; n2=$LG_N
    sed 's/^/    /' "$G/lg1.txt" "$G/lg2.txt"
    st "log gate (INFO only): l7 log $n1 line(s) (want $(( NGB + 3 )): a split per give-back line + 1 read cuts + 2 drop lines), l6 log $n2 (want 0); the parser pairs every give-back line; drop lines reported with sum(deferred) 10 / sum(sync_freed) 0 and queue full 0 separately; no WARN" \
       "$([ "$n1" = $(( NGB + 3 )) ] && [ "$NGB" -ge 2 ] && [ "$n2" = 0 ] && grep -q "paired $NGB of $NGB" "$G/lg1.txt" && grep -q 'l7: L7ON: startup 1, drop lines 2 (deferred >= 1: 2)' "$G/lg1.txt" && grep -q 'checkpoint drop lines 2: sum(deferred) 10, sum(sync_freed) 0; queue full lines 0' "$G/lg1.txt" && ! grep -q WARN "$G/lg1.txt" "$G/lg2.txt" && echo PASS || echo FAIL)"
    # a short live watch: split lines but 0 read cuts and 0 drop lines (and one give-back line without its split yet) -> INFO, no WARN
    grep -avE 'strata serve: read cuts:|checkpoint drop:' "$LI" > "$G/l7-nocut.log"
    echo "strata batch: slot 5 gave back 9000 tokens of this conversation (its turn checkpoint) in 20.0 ms path=direct-ckpt copy_ms=10.0" >> "$G/l7-nocut.log"
    rc=0; LG_N=0; log_gate "$G/l7-nocut.log" 0 "self-test, 0 read cuts" > "$G/lg4.txt" || rc=$?
    sed 's/^/    /' "$G/lg4.txt"
    st "log gate on split lines with 0 read cuts / drop lines and an unpaired give-back line (the scan's status FAIL is not used): INFO, no WARN, rc 0" \
       "$([ "$rc" = 0 ] && grep -q 'checkpoint drop lines 0: sum(deferred) 0, sum(sync_freed) 0; queue full lines 0; free drain 0' "$G/lg4.txt" && grep -q 'followed by their split line' "$G/lg4.txt" && ! grep -q WARN "$G/lg4.txt" && echo PASS || echo FAIL)"
    echo "strata batch: slot 3 give-back split: tokens=9 total_ms=1.0 copy_ms=1.0" >> "$LI"
    echo "strata serve: read cuts: n=100 resume=0 parts=0" >> "$LI"       # (parts=0: a bad line, no parser crash)
    echo "strata serve: checkpoint drop: where=cold main_before=3" >> "$LI"
    echo "strata serve: checkpoint free queue full: site=offpath sync_freed=2 queue=64 queue_mib=8190" >> "$LI"
    rc=0; log_gate "$LI" 0 "self-test, bad line" > "$G/lg3.txt" || rc=$?
    sed 's/^/    /' "$G/lg3.txt"
    st "log gate on an unparsable split line + a parts=0 read cuts line + a cut drop line + a queue full line: WARN (1 split / 1 read cuts / 1 l7; queue full), rc 0 (no rollback)" \
       "$([ "$rc" = 0 ] && grep -q 'WARN: log gate (self-test, bad line): the parsers flag 1 split / 1 read cuts / 1 l7 line' "$G/lg3.txt" && grep -q "WARN: log gate (self-test, bad line): 1 'checkpoint free queue full'" "$G/lg3.txt" && grep -q 'checkpoint drop lines 3: sum(deferred) 10, sum(sync_freed) 0; queue full lines 1' "$G/lg3.txt" && echo PASS || echo FAIL)"
    mv=$(cnt_Ei "$LG" 0 "$ERR_RE"); st "error expression on the l6 engine.log: $mv (want 0)" "$([ "$mv" = 0 ] && echo PASS || echo FAIL)"
    # REF_WIN's verdict check
    mkdir -p "$G/r1" "$G/r2" "$G/r3" "$G/r4" "$G/r5"
    echo "==> decide L7 (l7, STRATA_CHECKS_FREE_DEFER): PASS (91 criteria passed)" > "$G/r1/summary.md"
    printf '%s\n' "==> decide L7 (l7, STRATA_CHECKS_FREE_DEFER): PASS (91 criteria passed)" "==> decide L7 (l7, STRATA_CHECKS_FREE_DEFER): FAIL - failed: x" > "$G/r2/summary.md"
    echo "==> decide L7 (l7, STRATA_CHECKS_FREE_DEFER): INCONCLUSIVE - inconclusive: (gain) cold after many checkpoints (90 criteria passed)" > "$G/r3/summary.md"
    echo "==> decide L6I (l6i, log-only): PASS (32 criteria passed)" > "$G/r4/summary.md"
    echo "==> decide L7 (l7, STRATA_CHECKS_FREE_DEFER): PASSED?" > "$G/r5/summary.md"
    r=""; for x in r1 r2 r3 r4 r5; do if ref_verdict "$G/$x/summary.md"; then r="${r}1"; else r="${r}0"; fi; done
    st "REF_WIN verdict check: one L7 PASS line accepted; two decide lines / INCONCLUSIVE / an l6i PASS / a malformed PASS refused ($r, want 10000)" "$([ "$r" = 10000 ] && echo PASS || echo FAIL)"
    # the config comparison discriminates: the stand-in reference passes (above); the l6 arm's own config (exe l6, no switch)
    # fails; an L7OFF-like reference (exe l7, no switch) fails
    if cfg_vs_ref "$NEWCFG" "$GATE_WIN/L6/config.json" > "$G/c.txt" 2>&1; then v=FAIL; else v=PASS; fi
    st "config check refuses the l6 arm's config as reference ($(grep -o 'differs in [^ ]*' "$G/c.txt" | head -1))" "$v"
    python3 -I -c 'import json,sys; c=json.load(open(sys.argv[1])); c["exe"]=sys.argv[2]; json.dump(c, open(sys.argv[3], "w"), indent=1)' "$GATE_WIN/L6/config.json" "$EXE" "$G/off.json"
    if cfg_vs_ref "$NEWCFG" "$G/off.json" > "$G/c2.txt" 2>&1; then v=FAIL; else v=PASS; fi
    st "config check refuses a switch-off (L7OFF-like) reference ($(grep -o 'differs in [^ ]*' "$G/c2.txt" | head -1))" "$v"
    v=$(python3 -I -c 'import json,sys; a=json.load(open(sys.argv[1])); b=json.load(open(sys.argv[2])); d=[k for k in set(a)|set(b) if a.get(k)!=b.get(k)]; e=sorted(f"{k}={b["env"].get(k)}" for k in set(a["env"])|set(b["env"]) if a["env"].get(k)!=b["env"].get(k)); print(",".join(sorted(d)) + " / " + ",".join(e))' "$C/$BASE" "$NEWCFG")
    st "the l7 config differs from $BASE in: '$v' (want 'env,exe / STRATA_CHECKS_FREE_DEFER=1')" "$([ "$v" = "env,exe / STRATA_CHECKS_FREE_DEFER=1" ] && echo PASS || echo FAIL)"
    v=$(cfg_get "$NEWCFG" exe); st "the l7 config's exe: $(basename "$v") (want $(basename "$EXE"))" "$([ "$v" = "$EXE" ] && echo PASS || echo FAIL)"
    if python3 -I -c 'import ast,sys; ast.parse(open(sys.argv[1]).read())' "$L/perf3/speed_gate.py" && grep -q -- '--engine-log' "$L/perf3/speed_gate.py"; then v=PASS; else v=FAIL; fi
    st "speed_gate.py parses and takes --engine-log" "$v"
    if "$VPY" -I -B "$SUMPY" --self-test > "$G/st.txt" 2>&1; then v=PASS; else v=FAIL; fi
    st "l7_summary.py --self-test ($(tail -1 "$G/st.txt"))" "$v"
    # the pre-PASS instance checks are wired after the health retries; the CHECKS_FREE_DEFER gate is wired after the start
    if grep -q 'rollback "server restarted during the pre-PASS health retries' "$0" && grep -q 'rollback "engine restarted during the pre-PASS health retries' "$0"; then
        st "pre-PASS: MainPID / NRestarts / engine starts re-checked after the health retries" PASS; else st "pre-PASS instance checks not wired" FAIL; fi
    if grep -qF 'if [ "$(cnt_F "$LOG" "$OFF" "$DEFER_LINE")" -ge 1 ]; then' "$0"; then st "the CHECKS_FREE_DEFER startup gate is wired (grep -c to EOF after the start offset)" PASS; else st "CHECKS_FREE_DEFER startup gate not wired" FAIL; fi
    # the alternative evidence (README-fs.md): REF_WIN = the l7 window (INCONCLUSIVE only on the six full give-back lines) +
    # FS_WIN (one decide FS PASS line, bound to this deploy's binaries / profile / configs)
    if "$VPY" -I -B "$FSPY" --self-test > "$G/fst.txt" 2>&1; then v=PASS; else v=FAIL; fi
    st "fs_summary.py --self-test ($(tail -1 "$G/fst.txt"))" "$v"
    L7W=$L/results/l7-window-20261205-153600
    if [ -s "$L7W/summary.md" ]; then
        # synthetic fs windows: fs_summary's own generator (B / O starts with this deploy's shas), summarized by fs_summary
        mkfsw() { "$VPY" -I -B -c 'import importlib.util,sys,json,argparse,io,contextlib
s=importlib.util.spec_from_file_location("fss", sys.argv[1]); m=importlib.util.module_from_spec(s); s.loader.exec_module(m)
spec=json.loads(sys.argv[3]); m._mkwin(sys.argv[2], {k: {a: ({int(x): y for x, y in b.items()} if a == "nvalid" else b) for a, b in v.items()} for k, v in spec.items()})
buf=io.StringIO()
with contextlib.redirect_stdout(buf):
    m.summary(argparse.Namespace(dir=sys.argv[2], arms=" ".join(m.ARMS_FIXED), planned=None, tag="selftest"))
open(sys.argv[2] + "/summary.md", "w").write(buf.getvalue())' "$FSPY" "$1" "$2"; }
        mkfsw "$G/fs1" '{}' || true; mkfsw "$G/fs2" '{"O4": {"nvalid": {"128000": 4}}}' || true
        mkfsw "$G/fs3" '{"O1": {"m128": 400.0}, "O2": {"m128": 400.0}, "O3": {"m128": 400.0}, "O4": {"m128": 400.0}}' || true
        mkdir -p "$G/fs4"; cp -r "$G/fs1/." "$G/fs4/"; sed -i "s/^fs-binding: \(b_exe_sha256=[0-9a-f]*\) o_exe_sha256=[0-9a-f]*/fs-binding: \1 o_exe_sha256=$(printf '0%.0s' $(seq 64))/" "$G/fs4/summary.md"
        mkdir -p "$G/l7x"; sed 's/^\(==> (drift) T2 32K turn ttft: .*\) PASS$/\1 INCONCLUSIVE/' "$L7W/summary.md" > "$G/l7x/summary.md"
        mkdir -p "$G/l7f"; sed 's/^\(==> (b-on) full 128K give-back total: .*\) INCONCLUSIVE$/\1 FAIL/' "$L7W/summary.md" > "$G/l7f/summary.md"
        mkdir -p "$G/l7p"; echo "==> decide L7 (l7, STRATA_CHECKS_FREE_DEFER): PASS (91 criteria passed)" > "$G/l7p/summary.md"
        r=""; for c in "$L7W:" "$L7W:$G/fs1" "$L7W:$G/fs2" "$L7W:$G/fs3" "$L7W:$G/fs4" "$G/l7x:$G/fs1" "$G/l7f:$G/fs1" "$G/l7p:" "$G/r3:$G/fs1"; do
            if ref_ok "${c%%:*}" "${c#*:}"; then r="$r ${REF_MODE}"; else r="$r -"; fi; done
        st "alternative evidence: the real l7 window alone refused; + an fs PASS (bound to $(basename "$EXE") / $(basename "$EXE_OLD") / STRATA_CHECKS_FREE_DEFER=1) accepted; + fs INCONCLUSIVE / FAIL / another O sha refused; an l7 summary with one more INCONCLUSIVE line / a full give-back line FAIL + fs PASS refused; an l7 PASS line alone accepted; an l7 INCONCLUSIVE on (gain) + fs PASS refused ($r; want ' - fs - - - - - l7 -')" \
           "$([ "$r" = " - fs - - - - - l7 -" ] && echo PASS || echo FAIL)"
        # the configs: O starts built as the window builds them (the l6 config + exe + switch + port / log / tier) pass;
        # one O start with another env, or a B start on the l7 exe, is refused
        for x in $FS_O_ARMS $FS_B_ARMS; do mkdir -p "$G/fsc/$x"
            case $x in O*) xe=$EXE; xd=1 ;; *) xe=$EXE_OLD; xd=0 ;; esac
            python3 -I -c 'import json,sys; c=json.load(open(sys.argv[1])); c["exe"]=sys.argv[2]; c["port"]=8091; c["log"]="/x/engine.log"; c["env"]["STRATA_CONV_TIER_DIR"]="/media/raid0/strata-kvspill-bench/fs/" + sys.argv[5]
if sys.argv[3] == "1": c["env"]["STRATA_CHECKS_FREE_DEFER"]="1"
json.dump(c, open(sys.argv[4] + "/config.json", "w"), indent=1)' "$C/$BASE" "$xe" "$xd" "$G/fsc/$x" "$x"
            python3 -I -c 'import json,sys; json.dump({"exe_sha256": sys.argv[1]}, open(sys.argv[2] + "/arm.json", "w"))' "$(sha256sum "$xe" | cut -c1-64)" "$G/fsc/$x"; done
        if fs_cfg_check "$G/fsc" > "$G/fc1.txt" 2>&1; then v1=1; else v1=0; fi
        python3 -I -c 'import json,sys; p=sys.argv[1]; c=json.load(open(p)); c["env"]["STRATA_STATE_HASH"]="1"; json.dump(c, open(p, "w"))' "$G/fsc/O5/config.json"
        if fs_cfg_check "$G/fsc" > "$G/fc2.txt" 2>&1; then v2=1; else v2=0; fi
        python3 -I -c 'import json,sys; p=sys.argv[1]; c=json.load(open(p)); c["env"].pop("STRATA_STATE_HASH"); json.dump(c, open(p, "w"))' "$G/fsc/O5/config.json"
        python3 -I -c 'import json,sys; p=sys.argv[1]; c=json.load(open(p)); c["exe"]=sys.argv[2]; json.dump(c, open(p, "w"))' "$G/fsc/B3/config.json" "$EXE"
        if fs_cfg_check "$G/fsc" > "$G/fc3.txt" 2>&1; then v3=1; else v3=0; fi
        st "fs config binding: target = O1..O6 and l6 base = B1..B6 configs (port / log / tier aside) with their recorded sha256 accepted; an O start with STRATA_STATE_HASH / a B start on the l7 exe refused ($v1$v2$v3, want 100)" "$([ "$v1$v2$v3" = 100 ] && echo PASS || echo FAIL)"
        grep -qF 'ref_ok "$REF_WIN" "$FS_WIN" ||' "$0" && grep -qF 'fs_cfg_check "$FS_WIN" ||' "$0" && grep -qF -- '--setenv=FS_WIN="$FS_WIN"' "$0" \
            && st "the alternative is wired: before detaching (ref_ok), after the config is written (ref_ok + fs_cfg_check), FS_WIN passed to the unit" PASS || st "alternative evidence not wired" FAIL
    else st "the l7 window's summary $L7W/summary.md is missing: alternative-evidence self-tests not run" FAIL; fi
    rm -rf "$G"
    cat <<PLAN
  plan (not run; launch the real run with: REF_WIN=<l7 window dir> [FS_WIN=<fs window dir>] $L/perf3/deploy-l7.sh --detach; needs "deploy ja"):
    1. hub post start; byte offset of $LOG
    2. systemctl --user stop strata.service
    3. ln -sfn $TARGET $C/production.json   (old target $BASE kept)
    4. systemctl --user start strata.service; /health loaded within $HEALTH_S s
    5. gate (boot); MMQ 48 of 48; engine started with $(basename "$EXE"); MOVE / GIVEBACK_DIRECT / CHECKS_FREE_DEFER startup lines (grep -c to EOF); v31_smoke.py --url $URL --model $MODEL;
       speed gate: speed_gate.py $URL $MODEL 3 --engine-log $LOG >= ${MIN_READ_TOKS:-4500}; log gate (INFO); same instance
    6. watch $WATCH_MIN min (MainPID / NRestarts / one engine start / health), gate (final), log gate (INFO), INFO give-back paths, WARN host-ckpt / errors
    7. pre-PASS same instance + /health (+ the instance again after the retries); hub post end; any FAIL -> rollback: stop, relink $BASE, start, health, fresh $(basename "$EXE_OLD") start
  rollback command: $ROLLBACK_CMD
PLAN
    if [ "$ST_BAD" = 0 ]; then log "dry run done: self-tests PASS (log $LOGF, config $NEWCFG)"; exit 0; fi
    log "dry run done: $ST_BAD self-test(s) FAIL (log $LOGF, config $NEWCFG)"; exit 1
fi

# ---------------------------------------------------------------- deploy
post "deploy-l7 $TS: Start - Produktion -> $TARGET (l7-b873f022 + STRATA_CHECKS_FREE_DEFER=1: verworfene Checkpoints, die der Pool nicht behält, gibt ein Hintergrund-Thread frei; dazu die l6i-Logzeilen), Server unverändert; ein Neustart, SSD-Tier startet kalt; Referenz $REF_WIN$([ -n "$FS_WIN" ] && echo " + Frischstart-Fenster $FS_WIN") (Log $LOGF)"
OFF=$(stat -c %s "$LOG" 2>/dev/null || echo 0)
DEPLOYING=1; trap 'rc=$?; [ "$DEPLOYING" = 1 ] && rollback "unexpected exit (rc $rc)"' EXIT
trap 'rollback "interrupted (SIGINT)"' INT
trap 'rollback "terminated (SIGTERM)"' TERM
switch_to "$TARGET" || rollback "switch failed"
wait_loaded "$HEALTH_S" || rollback "not loaded within $HEALTH_S s"
PID0=$(systemctl --user show strata.service -p MainPID --value); NR0=$(systemctl --user show strata.service -p NRestarts --value)
G=$L/results/deploy-l7-$TS.gate.json
gate "$LOG" "$OFF" "$SPLIT" "$MIN_FREE_MIB" "$CAPTURE_FLOOR_MIB" "$G" boot || rollback "boot gate FAIL (see $G)"
ES=$(grep -am1 'engine started:' < <(tail -c +"$((OFF + 1))" "$LOG") || true)
if [ "$(cnt_E "$LOG" "$OFF" 'reads resident experts in place.*: 48 of 48 layers')" -ge 1 ]; then log "MMQ in place: 48 of 48 layers"; else rollback "the new run does not log 'MMQ ... 48 of 48 layers'"; fi
case "$ES" in *"$EXE "*) log "new run: ${ES:0:140}" ;; *) rollback "the new run's engine is not $(basename "$EXE")" ;; esac
if [ "$(cnt_F "$LOG" "$OFF" "$MV_LINE")" -ge 1 ]; then log "L6 still on: $MV_LINE"; else rollback "the new run does not log '$MV_LINE'"; fi
if [ "$(cnt_F "$LOG" "$OFF" "$GB_LINE")" -ge 1 ]; then log "L5 still on: $GB_LINE"; else rollback "the new run does not log '$GB_LINE'"; fi
if [ "$(cnt_F "$LOG" "$OFF" "$DEFER_LINE")" -ge 1 ]; then log "L7 on: $DEFER_LINE ..."; else rollback "the new run does not log '$DEFER_LINE ...'"; fi
src=0; "$VPY" -I "$SMOKE" --url "$URL" --model "$MODEL" --label "deploy-l7-$TS" || src=$?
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
    post "deploy-l7 $TS: WARN host-ckpt $n_hc, Giveback/CUDA-Fehlerzeilen $n_err nach der Beobachtung (kein Rollback; siehe $LOGF)"; fi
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
log "l7 live: PASS - production.json -> $TARGET"
post "deploy-l7 $TS: PASS - Produktion läuft auf $TARGET (l7-b873f022, STRATA_CHECKS_FREE_DEFER=1); neue Zeilen bisher: ${LG_TXT:-keine}; Rollback: $ROLLBACK_CMD"
echo "rollback command: $ROLLBACK_CMD"

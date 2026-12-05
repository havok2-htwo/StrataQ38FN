#!/usr/bin/env bash
# Production: Performance3.0 (decision window 2, 2026-12-03, arm SPLIT; arm PRIO1S with --prio1).
#   engine  strata-212q50-p1pace-43299e95 (production's 212q50 + P1 pacing; STRATA_OVERLAP_DECODE_FLOOR* NOT set)
#   server  Strata-143-prod checked out (detached) at 07322ee1 (was c724ec81): park-slot rotation, STRATA_READ_RR_Q
#           (opt-in, stays off), BDROP, STRATA_YIELD_BY_EST
#   config  T16-212q-v31-prod262r-vision-cpu-perf3.json = production's T16-212q-v31-prod262r-vision-cpu.json with ONLY
#           "exe" -> the p1pace binary and "layer_split" -> 12,25,37 (+ env STRATA_PIPE_OVERLAP_PRIO=1 with --prio1);
#           checked against the window arm's config.json (may differ only in port / log / STRATA_CONV_TIER_DIR)
#   env     drop-in ~/.config/systemd/user/strata.service.d/perf3.conf (copy of linux/systemd/perf3.conf):
#           STRATA_YIELD_BY_EST=1
# One stop/start of strata.service (the SSD tier fingerprint changes with the binary anyway).
#
#   ./deploy-perf3.sh --detach [--prio1] [--watch-min N | --no-watch]
#                    deploy, gate, smoke, watch; any failure -> rollback.  --detach re-launches the script as the
#                    transient user unit strata-deploy-perf3 (systemd-run), so a closed terminal / dropped SSH cannot
#                    hit it; follow with  tail -f linux/results/deploy-perf3-<ts>.log  or  journalctl --user -fu strata-deploy-perf3
#                    A real deploy refuses to run in a terminal (no INVOCATION_ID) unless --foreground is given.
#   ./deploy-perf3.sh --dry-run [--prio1]                      read-only checks + plan; stops / changes nothing
#   ./deploy-perf3.sh --rollback [--detach]                    production.json -> v3.1 config, server c724ec81,
#                                                              perf3.conf removed, restart, health (ignores SIGHUP)
# Gates after the start (FAIL -> automatic rollback): /health loaded within HEALTH_S (360 s); the new run's engine log
# (from the byte offset before the start): split 12,25,37, every card "keeps its own prompt buffers ... no loan" and
# no "prompt path borrows", 100 % of the experts resident / 24576 on the hit path, 4 spec lanes, "VRAM free with
# everything loaded" >= MIN_FREE_MIB (1100) per card, lowest graph-capture line >= CAPTURE_FLOOR_MIB (900) at boot and
# again after the watch, drop_park INFO if the log has it (it goes over the protocol pipe: normally skipped), then
# v31_smoke.py against 8090, then N minutes of serving counted from AFTER the smoke with no engine restart (MainPID,
# NRestarts, one "engine started:" line, /health: 8 misses in a row of a 10 s probe fail).  SIGINT / SIGTERM roll
# back; SIGHUP is ignored (SIG_IGN, inherited by every child: the run carries on).  The logger (tee) ignores INT/TERM/HUP and the
# script ignores SIGPIPE, so a group Ctrl-C cannot kill the logger and with it the rollback.
# Log: linux/results/deploy-perf3-<ts>.log; start / end to AITalk hub thread 12.
# Refuses beside a running window (window-*.sh, strata-window-*, strata-bench.scope, *-restore.timer, *-guard.service)
# and when Strata-143-win (the measured window server) is not clean at 07322ee1.
set -euo pipefail
R=/media/raid0/StrataQ38FN; L=$R/linux; C=$L/configs; URL=http://127.0.0.1:8090
BASE=T16-212q-v31-prod262r-vision-cpu.json; TARGET=T16-212q-v31-prod262r-vision-cpu-perf3.json
SRV=$R/Strata-143-prod; SRV_OLD=c724ec81; SRV_NEW=07322ee1
EXE_OLD=$R/Strata/engine/strata-212q50-8b46bbdf
EXE=$R/Strata/engine/strata-212q50-p1pace-43299e95; EXE_SHA=43299e95
SPLIT_OLD=14,26,37; SPLIT=12,25,37
DROPIN_DIR=$HOME/.config/systemd/user/strata.service.d; DROPIN=$DROPIN_DIR/perf3.conf; DROPIN_SRC=$L/systemd/perf3.conf
REF_WIN=${REF_WIN:-$L/results/decide2-window-20261203-031250}
SMOKE=$L/v31_smoke.py; VPY=$R/Strata/.venv/bin/python
HUB=http://192.168.20.119:7420/api/threads/12/messages
HEALTH_S=${HEALTH_S:-360}; MIN_FREE_MIB=${MIN_FREE_MIB:-1100}; CAPTURE_FLOOR_MIB=${CAPTURE_FLOOR_MIB:-900}
WATCH_MIN=15; MODE=deploy; PRIO1=0; DRY=0; DETACH=0; FOREGROUND=0; CHILD_ARGS=()
DEPLOY_UNIT=strata-deploy-perf3
while [ $# -gt 0 ]; do
    case $1 in
        --rollback) MODE=rollback; CHILD_ARGS+=("$1"); shift ;;
        --dry-run) DRY=1; shift ;;
        --prio1) PRIO1=1; CHILD_ARGS+=("$1"); shift ;;
        --watch-min) WATCH_MIN=$2; CHILD_ARGS+=("$1" "$2"); shift 2 ;;
        --no-watch) WATCH_MIN=0; CHILD_ARGS+=("$1"); shift ;;
        --detach) DETACH=1; shift ;;
        --foreground) FOREGROUND=1; shift ;;
        -h|--help) sed -n '2,/^set -euo/p' "$0" | sed '$d'; exit 0 ;;
        *) echo "usage: $0 [--dry-run] [--detach | --foreground] [--prio1] [--watch-min N | --no-watch] | --rollback [--detach]"; exit 2 ;;
    esac
done
[[ "$WATCH_MIN" =~ ^[0-9]+$ ]] || { echo "--watch-min wants whole minutes"; exit 2; }
REF_ARM=SPLIT; [ "$PRIO1" = 1 ] && REF_ARM=PRIO1S
TS=${DEPLOY_TS:-$(date +%Y%m%d-%H%M%S)}
# --detach: re-launch as a transient user unit (no terminal, no SIGHUP); TimeoutStopSec covers a 900 s rollback load
in_unit() { grep -qE "/$DEPLOY_UNIT[.]service\$" /proc/$$/cgroup 2>/dev/null; }   # INVOCATION_ID is set in IDE shells too (Fable-5.2)
if [ "$DETACH" = 1 ] && [ "$DRY" = 0 ] && ! in_unit; then
    if systemctl --user is-active -q "$DEPLOY_UNIT"; then echo "$DEPLOY_UNIT is already running"; exit 1; fi
    systemctl --user reset-failed "$DEPLOY_UNIT" 2>/dev/null || true
    systemd-run --user --unit="$DEPLOY_UNIT" --collect -p TimeoutStopSec=1200 --setenv=DEPLOY_TS="$TS" \
        "$(readlink -f "$0")" "${CHILD_ARGS[@]}" || { echo "systemd-run failed"; exit 1; }
    echo "launched $DEPLOY_UNIT ($MODE); log $L/results/deploy-perf3-$TS.log"
    echo "follow:  tail -f $L/results/deploy-perf3-$TS.log   (or journalctl --user -fu $DEPLOY_UNIT)"
    echo "abort (rolls back): systemctl --user kill -s INT --kill-whom=main $DEPLOY_UNIT"
    exit 0
fi
if [ "$MODE" = deploy ] && [ "$DRY" = 0 ] && ! in_unit && [ "$FOREGROUND" = 0 ]; then
    echo "refusing a real deploy in a terminal: use --detach (recommended) or --foreground (the run then"
    echo "ignores SIGHUP, but Ctrl-C rolls back)"; exit 2
fi
if [ "$DRY" = 1 ]; then TMPD=$(mktemp -d "${TMPDIR:-/tmp}/deploy-perf3-dry.XXXXXX"); LOGF=$TMPD/deploy-perf3-$TS.log; NEWCFG=$TMPD/$TARGET
else LOGF=$L/results/deploy-perf3-$TS.log; NEWCFG=$C/$TARGET.new; fi   # renamed onto $TARGET only at the switch
# the logger must survive a group Ctrl-C / HUP / TERM, or the rollback dies on its first log line (SIGPIPE)
trap '' PIPE
exec > >(trap '' INT TERM HUP; exec tee -a "$LOGF") 2>&1
# SIGHUP ignored outright (not a handler): a handler would let HUP kill the running child (sleep, curl, systemctl) and
# set -e would turn that into a rollback of a working deploy; SIG_IGN is inherited, so nothing dies on a dropped session
if [ "$DRY" = 0 ]; then trap '' HUP; fi
log() { echo "[$(date +%T)] $*" 2>/dev/null || true; }
post() {   # AITalk hub thread 12, best effort (dry run: printed only)
    if [ "$DRY" = 1 ]; then echo "  [hub post, not sent] $(echo "$1" | head -c 300)"; return 0; fi
    python3 -I -c 'import json,sys;print(json.dumps({"sender":"Claude-Strata","content":sys.argv[1]}))' "$1" |
        curl -sS -m 10 -X POST -H 'Content-Type: application/json' --data-binary @- -o /dev/null "$HUB" 2>/dev/null || true; }
ROLLBACK_CMD="$L/perf3/deploy-perf3.sh --rollback --detach"
log "deploy-perf3 $MODE$([ "$DRY" = 1 ] && echo ' (DRY RUN: nothing is stopped or changed)') prio1=$PRIO1 watch=${WATCH_MIN} min; log $LOGF"

# ---------------------------------------------------------------- guards (read only)
GUARD_FAIL=()
pgrep -f 'window-[A-Za-z0-9_-]*\.sh' >/dev/null && GUARD_FAIL+=("a window script is running ($(pgrep -af 'window-[A-Za-z0-9_-]*\.sh' | head -2 | cut -c1-120 | tr '\n' ';'))")
while read -r u _; do [ -n "$u" ] && GUARD_FAIL+=("$u is active (a window?)"); done < <(
    systemctl --user list-units --no-legend --plain --state=active,activating 'strata-window-*' 'strata-bench.scope' \
        '*-restore.timer' '*-restore.service' '*-guard.service' 2>/dev/null || true)
systemctl --user cat strata.service 2>/dev/null | grep -q "^WorkingDirectory=$SRV\$" || GUARD_FAIL+=("strata.service does not run from $SRV")
if [ ${#GUARD_FAIL[@]} -gt 0 ]; then
    for g in "${GUARD_FAIL[@]}"; do log "guard: $g"; done
    log "guard: see  systemctl --user list-units 'strata-window-*' 'strata-bench.scope' '*-restore.*' '*-guard.service'"
    log "guard: once the window is confirmed finished, a leftover unit can be cleared with  systemctl --user stop <unit>"
    [ "$DRY" = 1 ] && log "guard: a real run would refuse now (dry run continues)" || { log "not deploying: guard"; exit 1; }
else log "guard: no window / bench unit active, strata.service runs from $SRV"; fi

# ---------------------------------------------------------------- gate parser (engine log from a byte offset)
# gate <log> <offset> <split> <min free MiB> <capture floor MiB> <out json> <phase boot|final>: exit 0 PASS, 1 FAIL
gate() { python3 -I - "$@" <<'PYEOF'
import json, re, sys
log, off, want, min_free, cfloor, out, phase = sys.argv[1], int(sys.argv[2]), sys.argv[3], int(sys.argv[4]), int(sys.argv[5]), sys.argv[6], sys.argv[7]
NO_LOAN = re.compile(r"CUDA(\d) keeps its own prompt buffers \(([\d.]+) GiB of ([\d.]+) GiB free\): no loan")
BORROW = re.compile(r"prompt path borrows \d+ of")
SPLIT = re.compile(r"layer split across \d+ GPUs: .*?\(split ([0-9,]+)\)")
RESIDENT = re.compile(r"layer split: (\d+)% of the experts resident")
HIT = re.compile(r"token graph hit path: (\d+) resident experts")
LOADED = re.compile(r"^strata serve: (?:CUDA(\d): )?(\d+) MiB of VRAM free with everything loaded", re.M)
CAPTURE = re.compile(r"capturing the \d+-token window \((\d+) MiB of VRAM free\)")
LANES = re.compile(r"STRATA_SPEC_LANES=(\d+): lanes on slots (\d+(?:,\d+)*)")
STARTED = "engine started:"
with open(log, "rb") as fh:
    fh.seek(0, 2); size = fh.tell()
    fh.seek(off if off <= size else 0); txt = fh.read().decode(errors="replace")   # (a recreated log: from 0)
i = txt.find(STARTED)
if i < 0:
    print(f"==> gate ({phase}): no 'engine started:' line after byte {off} FAIL")
    json.dump({"verdict": "FAIL", "why": ["no engine start in the log"]}, open(out, "w"), indent=1); sys.exit(1)
run = txt[i:]; starts = run.count(STARTED)
boot = run[:run.find(STARTED, len(STARTED))] if starts > 1 else run
g = {"phase": phase, "split_want": want, "starts": starts}
m = SPLIT.search(boot); g["split"] = m.group(1) if m else None
g["no_loan"] = {int(x.group(1)): [float(x.group(2)), float(x.group(3))] for x in NO_LOAN.finditer(boot)}
g["borrow_lines"] = len(BORROW.findall(run))
m = RESIDENT.search(boot); g["resident_pct"] = int(m.group(1)) if m else None
m = HIT.search(boot); g["hit_experts"] = int(m.group(1)) if m else None
free, k = {}, 0
for x in LOADED.finditer(boot):                         # CUDA0's line has no "CUDA0: " prefix
    j = int(x.group(1)) if x.group(1) is not None else k
    free[j] = int(x.group(2)); k = j + 1
g["free_loaded"] = [free.get(j) for j in range(4)]
cap = [int(x) for x in CAPTURE.findall(run)]            # the whole run: graphs are also captured after the boot
g["capture_min"] = min(cap) if cap else None; g["capture_lines"] = len(cap)
m = LANES.search(boot); g["lanes"] = [int(m.group(1)), m.group(2)] if m else None
g["drop_park_lines"] = run.count("drop_park")
why, warn = [], []
if starts != 1:
    why.append(f"{starts} engine starts in this run (an engine restart)")
if g["split"] != want:
    why.append(f"split {g['split']} != {want}")
miss = [j for j in range(4) if j not in g["no_loan"]]
if miss:
    why.append("no 'no loan' line for CUDA" + ",".join(map(str, miss)) + " (the card lends cache slots)")
if g["borrow_lines"]:
    why.append(f"{g['borrow_lines']} 'prompt path borrows' lines (a card lends expert cache slots)")
if g["resident_pct"] != 100:
    why.append(f"experts resident {g['resident_pct']} %")
if g["hit_experts"] != 24576:
    why.append(f"hit path {g['hit_experts']} resident experts (want 24576)")
low = [f"CUDA{j} {v}" for j, v in enumerate(g["free_loaded"]) if v is None or v < min_free]
if low:
    why.append(f"free with everything loaded below {min_free} MiB: {', '.join(low)}")
if not g["lanes"] or g["lanes"][0] != 4:
    why.append(f"spec lanes {g['lanes']} (want 4)")
if g["capture_min"] is None:
    warn.append("no graph-capture line")
elif g["capture_min"] < cfloor:
    why.append(f"lowest graph-capture line {g['capture_min']} MiB < {cfloor}")
dp = "INFO drop_park in the log" if g["drop_park_lines"] else "drop_park not logged (protocol INFO only): skipped"
g["why"], g["warn"] = why, warn; g["verdict"] = "PASS" if not why else "FAIL"
json.dump(g, open(out, "w"), indent=1)
nl = " ".join(f"CUDA{j} {v[1]:.2f}" for j, v in sorted(g["no_loan"].items()))
print(f"==> gate ({phase}): split {g['split']} (want {want}); no-loan GiB free {nl or '-'}; borrow lines {g['borrow_lines']}; "
      f"experts resident {g['resident_pct']} % / hit path {g['hit_experts']}; lanes {g['lanes']}; MiB free loaded "
      f"{'/'.join(str(v) for v in g['free_loaded'])} (floor {min_free}); lowest capture {g['capture_min']} MiB "
      f"({g['capture_lines']} lines, floor {cfloor}); engine starts {starts}; {dp}"
      f"{'; ' + '; '.join(why) if why else ''}{'; WARN ' + '; '.join(warn) if warn else ''} {g['verdict']}")
sys.exit(0 if not why else 1)
PYEOF
}

# ---------------------------------------------------------------- service helpers
health_loaded() { curl -s -m "${1:-3}" $URL/health | grep -q '"loaded": *true'; }
wait_loaded() {   # wait_loaded <s>: 0 loaded, 1 died / timeout
    local t0; t0=$(date +%s)
    until health_loaded; do
        systemctl --user is-active -q strata.service || { log "strata.service is not active"; journalctl --user -u strata.service -n 30 --no-pager; return 1; }
        [ $(( $(date +%s) - t0 )) -gt "$1" ] && { log "not loaded after $1 s"; return 1; }; sleep 5; done
    log "loaded after $(( $(date +%s) - t0 )) s"; }
cfg_get() { python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$1" "$2"; }
switch_to() {   # switch_to <commit> <config> <dropin 0|1>: stop, checkout, relink, drop-in, daemon-reload, start;
    local rc=0     # every step runs (a rollback must still relink and start); 1 when any step failed
    log "stop strata.service"; systemctl --user stop strata.service || { log "stop failed"; rc=1; }
    log "server $SRV: checkout --detach $1"; git -C "$SRV" checkout -q --detach "$1" || { log "checkout $1 FAILED"; rc=1; }
    if [ "$2" = "$TARGET" ] && [ -s "$C/$TARGET.new" ]; then mv -f "$C/$TARGET.new" "$C/$TARGET" || { log "rename of $TARGET.new FAILED"; rc=1; }; fi
    log "production.json -> $2"; ln -sfn "$2" "$C/production.json" || { log "relink FAILED"; rc=1; }
    if [ "$3" = 1 ]; then install -m 0644 "$DROPIN_SRC" "$DROPIN" || { log "drop-in install FAILED"; rc=1; }
        log "drop-in $DROPIN: $(grep -h '^Environment=' "$DROPIN" 2>/dev/null | tr '\n' ' ')"
    else rm -f "$DROPIN" || rc=1; log "drop-in $DROPIN removed"; fi
    systemctl --user daemon-reload || { log "daemon-reload FAILED"; rc=1; }
    log "unit env now: $(systemctl --user show strata.service -p Environment --value)"
    if [ "$3" = 1 ]; then systemctl --user show strata.service -p Environment --value | grep -qw 'STRATA_YIELD_BY_EST=1' \
        || { log "GATE: STRATA_YIELD_BY_EST=1 is not in the unit env after daemon-reload"; rc=1; }; fi
    log "start strata.service"; systemctl --user start strata.service || { log "start FAILED"; rc=1; }
    return $rc; }
ROLLING=0; DEPLOYING=0
rollback() {   # rollback <why>: back to v3.1 / c724ec81 / no perf3.conf; exits 1
    [ "$ROLLING" = 1 ] && return; ROLLING=1; trap - EXIT; set +e   # every step runs, whatever fails
    log "ROLLING BACK to $BASE @ $SRV_OLD: $1"
    post "deploy-perf3 $TS: FAIL ($1) - rolling back to $BASE, server $SRV_OLD" & POSTPID=$!
    switch_to "$SRV_OLD" "$BASE" 0 || log "ROLLBACK SWITCH FAILED - check strata.service / $SRV / production.json now"
    if wait_loaded 900; then log "rollback: production loaded on $BASE"; post "deploy-perf3 $TS: rolled back, production loaded on $BASE @ $SRV_OLD (log $LOGF)"
    else log "ROLLBACK START FAILED - check strata.service now"; post "deploy-perf3 $TS: ROLLBACK START FAILED - strata.service needs a look (log $LOGF)"; fi
    [ -n "${POSTPID:-}" ] && wait "$POSTPID" 2>/dev/null; exit 1; }   # plain wait also waits for the tee process substitution (hung 2026-12-05)

# ---------------------------------------------------------------- --rollback
if [ "$MODE" = rollback ]; then
    log "now: production.json -> $(readlink "$C/production.json"), server $(git -C "$SRV" rev-parse --short=8 HEAD), drop-in $([ -e "$DROPIN" ] && echo present || echo absent)"
    [ -e "$C/$BASE" ] || { log "$C/$BASE missing"; exit 1; }
    git -C "$SRV" cat-file -e "$SRV_OLD^{commit}" || { log "$SRV_OLD unknown in $SRV"; exit 1; }
    [ -z "$(git -C "$SRV" status --porcelain)" ] || { log "$SRV has uncommitted changes: not checking out"; git -C "$SRV" status --short | head; exit 1; }
    if [ "$DRY" = 1 ]; then log "dry run: would stop, checkout $SRV_OLD, relink $BASE, remove $DROPIN, daemon-reload, start, wait for health"; exit 0; fi
    post "deploy-perf3 rollback $TS: start (production -> $BASE @ $SRV_OLD, perf3.conf removed)"
    ROLLING=1; switch_to "$SRV_OLD" "$BASE" 0 || log "rollback switch had a failing step (see above) - waiting for health anyway"
    if wait_loaded 900; then log "rollback done: production on $BASE @ $SRV_OLD"; post "deploy-perf3 rollback $TS: done, loaded (log $LOGF)"; exit 0; fi
    log "ROLLBACK START FAILED - check strata.service now"; post "deploy-perf3 rollback $TS: START FAILED (log $LOGF)"; exit 1
fi

# ---------------------------------------------------------------- checks (read only, except the new config file)
CUR=$(readlink "$C/production.json")
log "production.json -> $CUR; server $SRV @ $(git -C "$SRV" rev-parse --short=8 HEAD)"
case "$CUR" in "$BASE"|"$TARGET") ;; *) log "production.json points to $CUR (want $BASE): not deploying"; exit 1 ;; esac
[ "$(cfg_get "$C/$BASE" exe)" = "$EXE_OLD" ] && [ "$(cfg_get "$C/$BASE" layer_split)" = "$SPLIT_OLD" ] ||
    { log "$BASE is not v3.1 on $(basename "$EXE_OLD") split $SPLIT_OLD"; exit 1; }
[ -x "$EXE" ] && [ "$(sha256sum "$EXE" | cut -c1-8)" = "$EXE_SHA" ] || { log "engine $EXE missing or not sha256 $EXE_SHA"; exit 1; }
log "engine $(basename "$EXE") sha256 $(sha256sum "$EXE" | cut -c1-16)"
if systemctl --user show strata.service -p Environment --value | grep -q STRATA_OVERLAP_DECODE_FLOOR ||
   grep -qs STRATA_OVERLAP_DECODE_FLOOR "$DROPIN_DIR"/*.conf "$DROPIN_SRC"; then log "STRATA_OVERLAP_DECODE_FLOOR* set in strata.service's env / a drop-in (the floor stays off)"; exit 1; fi
[ -z "$(git -C "$SRV" status --porcelain)" ] || { log "$SRV is not clean: not deploying"; git -C "$SRV" status --short | head; exit 1; }
HEAD_NOW=$(git -C "$SRV" rev-parse HEAD); NEW_FULL=$(git -C "$SRV" rev-parse "$SRV_NEW^{commit}"); OLD_FULL=$(git -C "$SRV" rev-parse "$SRV_OLD^{commit}")
[ "$HEAD_NOW" = "$OLD_FULL" ] || [ "$HEAD_NOW" = "$NEW_FULL" ] || { log "$SRV is at $HEAD_NOW (want $SRV_OLD or $SRV_NEW)"; exit 1; }
git -C "$SRV" merge-base --is-ancestor "$OLD_FULL" "$NEW_FULL" || { log "$SRV_OLD is not an ancestor of $SRV_NEW"; exit 1; }
log "server: $SRV clean, $SRV_OLD is an ancestor of $SRV_NEW; $(git -C "$SRV" rev-list --count "$OLD_FULL..$NEW_FULL") commits:"
git -C "$SRV" log --oneline "$OLD_FULL..$NEW_FULL" | cut -c1-140 | sed 's/^/    /'
git -C "$SRV" diff --stat "$OLD_FULL" "$NEW_FULL" | tail -1 | sed 's/^/    /'
WIN_SRV=$R/Strata-143-win
[ -d "$WIN_SRV" ] || { log "$WIN_SRV (the measured window server) missing: not deploying"; exit 1; }
[ "$(git -C "$WIN_SRV" rev-parse HEAD)" = "$NEW_FULL" ] || { log "$WIN_SRV is at $(git -C "$WIN_SRV" rev-parse --short=8 HEAD), not the measured $SRV_NEW: not deploying"; exit 1; }
[ -z "$(git -C "$WIN_SRV" status --porcelain --untracked-files=no)" ] || { log "$WIN_SRV has tracked changes (the measured server was not $SRV_NEW as committed): not deploying"; git -C "$WIN_SRV" status --short --untracked-files=no | head; exit 1; }
log "server: $SRV_NEW = the window's Strata-143-win HEAD, no tracked changes there"
PYC=$(mktemp -d "${TMPDIR:-/tmp}/deploy-perf3-pyc.XXXXXX")
for f in server.py admit_est.py; do git -C "$SRV" show "$NEW_FULL:serve/$f" > "$PYC/$f"; done
"$VPY" -I -c 'import py_compile,sys; [py_compile.compile(f, doraise=True) for f in sys.argv[1:]]' "$PYC"/*.py ||
    { log "server: $SRV_NEW serve/server.py / admit_est.py do NOT compile: not deploying"; rm -rf "$PYC"; exit 1; }
rm -rf "$PYC"; log "server: $SRV_NEW serve/server.py + admit_est.py compile"
grep -q 'STRATA_YIELD_BY_EST' <(git -C "$SRV" show "$NEW_FULL:serve/server.py") || { log "$SRV_NEW server.py lacks STRATA_YIELD_BY_EST"; exit 1; }
[ -s "$DROPIN_SRC" ] && grep -qx 'Environment=STRATA_YIELD_BY_EST=1' "$DROPIN_SRC" || { log "$DROPIN_SRC missing or without STRATA_YIELD_BY_EST=1"; exit 1; }
log "drop-in source $DROPIN_SRC: $(grep -h '^Environment=' "$DROPIN_SRC" | tr '\n' ' ')"
[ -e "$SMOKE" ] || { log "$SMOKE missing"; exit 1; }

# the new config: production's v3.1 config with exe / layer_split (+ PRIO=1); checked against the window arm's
python3 -I - "$C/$BASE" "$NEWCFG" "$EXE" "$SPLIT" "$PRIO1" <<'PY'
import json, sys
src, dst, exe, split, prio1 = sys.argv[1:6]
c = json.load(open(src)); before = json.loads(json.dumps(c))
c["exe"] = exe; c["layer_split"] = split
if prio1 == "1":
    assert c["env"].get("STRATA_PIPE_OVERLAP_PRIO") == "0", "production's env has no STRATA_PIPE_OVERLAP_PRIO=0"
    c["env"]["STRATA_PIPE_OVERLAP_PRIO"] = "1"
assert not any(k.startswith("STRATA_OVERLAP_DECODE_FLOOR") for k in c["env"]), "a floor env in the config"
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
ok = set(diff) <= {"port", "log", "env.STRATA_CONV_TIER_DIR"}
print(f"==> config vs {sys.argv[2]}: differs in {', '.join(diff) or 'nothing'} {'PASS' if ok else 'FAIL'}")
sys.exit(0 if ok else 1)
PY
LOG=$(cfg_get "$NEWCFG" log); MODEL=$(cfg_get "$NEWCFG" model_name)
log "engine log $LOG ($(stat -c %s "$LOG" 2>/dev/null || echo 0) bytes); model $MODEL"

# dry run: self-test the gate on the window's engine logs, print the plan, stop
if [ "$DRY" = 1 ]; then
    G=$(mktemp -d "${TMPDIR:-/tmp}/deploy-perf3-gate.XXXXXX")
    [ -e "$REF_WIN/$REF_ARM/engine.log" ] && { gate "$REF_WIN/$REF_ARM/engine.log" 0 "$SPLIT" "$MIN_FREE_MIB" "$CAPTURE_FLOOR_MIB" "$G/a.json" boot | sed 's/^/  self-test ('"$REF_ARM"' engine.log, want PASS): /' || true; }
    [ -e "$REF_WIN/NEW/engine.log" ] && { gate "$REF_WIN/NEW/engine.log" 0 "$SPLIT" "$MIN_FREE_MIB" "$CAPTURE_FLOOR_MIB" "$G/b.json" boot > "$G/b.txt" && echo "  self-test: the gate passed NEW (split $SPLIT_OLD) FAIL" || echo "  self-test: the gate refuses NEW's split $SPLIT_OLD: $(grep -o "split [0-9,]* != $SPLIT" "$G/b.txt") PASS"; }
    rm -rf "$G"
    cat <<EOF
  plan (not run; launch the real run with: $L/perf3/deploy-perf3.sh --detach$([ "$PRIO1" = 1 ] && echo " --prio1")):
    1. hub post start; byte offset of $LOG
    2. systemctl --user stop strata.service
    3. git -C $SRV checkout --detach $SRV_NEW
    4. ln -sfn $TARGET $C/production.json   (old target $BASE kept)
    5. install $DROPIN_SRC -> $DROPIN; systemctl --user daemon-reload
    6. systemctl --user start strata.service; /health loaded within $HEALTH_S s
    7. gate (boot) on the new run's engine log; v31_smoke.py --url $URL --model $MODEL --label deploy-perf3-$TS
    8. watch $WATCH_MIN min of serving after the smoke (MainPID / NRestarts / one engine start / health, 8 misses), gate (final)
    9. hub post end; any FAIL -> rollback: stop, checkout $SRV_OLD, relink $BASE, rm $DROPIN, daemon-reload, start, health
  rollback command: $ROLLBACK_CMD
EOF
    log "dry run done (log $LOGF, config $NEWCFG)"; exit 0
fi

# ---------------------------------------------------------------- deploy
post "deploy-perf3 $TS: start - production -> $TARGET (p1pace-43299e95, split $SPLIT$([ "$PRIO1" = 1 ] && echo ', PRIO=1')), server $SRV_NEW, STRATA_YIELD_BY_EST=1; one restart (log $LOGF)"
OFF=$(stat -c %s "$LOG" 2>/dev/null || echo 0)
DEPLOYING=1; trap 'rc=$?; [ "$DEPLOYING" = 1 ] && rollback "unexpected exit (rc $rc)"' EXIT
trap 'rollback "interrupted (SIGINT)"' INT
trap 'rollback "terminated (SIGTERM)"' TERM
switch_to "$SRV_NEW" "$TARGET" 1 || rollback "switch failed"
wait_loaded "$HEALTH_S" || rollback "not loaded within $HEALTH_S s"
PID0=$(systemctl --user show strata.service -p MainPID --value); NR0=$(systemctl --user show strata.service -p NRestarts --value)
G=$L/results/deploy-perf3-$TS.gate.json
gate "$LOG" "$OFF" "$SPLIT" "$MIN_FREE_MIB" "$CAPTURE_FLOOR_MIB" "$G" boot || rollback "boot gate FAIL (see $G)"
ES=$(grep -am1 'engine started:' < <(tail -c +"$((OFF + 1))" "$LOG") || true)
case "$ES" in *"$EXE "*) log "new run: ${ES:0:140}" ;; *) rollback "the new run's engine is not $(basename "$EXE")" ;; esac
src=0; "$VPY" -I "$SMOKE" --url "$URL" --model "$MODEL" --label "deploy-perf3-$TS" || src=$?
[ "$src" = 0 ] || rollback "v31_smoke.py FAIL (rc $src)"
if [ "$WATCH_MIN" -gt 0 ]; then
    T0=$(date +%s)   # the watch counts serving time: from after the smoke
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
DEPLOYING=0; trap - EXIT INT TERM
log "perf3 live: PASS - production.json -> $TARGET, server $SRV @ $(git -C "$SRV" rev-parse --short=8 HEAD), $DROPIN"
post "deploy-perf3 $TS: PASS - production on $TARGET (split $SPLIT$([ "$PRIO1" = 1 ] && echo ', PRIO=1')), server $SRV_NEW, STRATA_YIELD_BY_EST=1; rollback: $ROLLBACK_CMD"
echo "rollback command: $ROLLBACK_CMD"

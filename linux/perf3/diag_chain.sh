#!/usr/bin/env bash
# diag_chain.sh - start the diag window right after the L6 window (README-diag.md "Chaining").  Runs as the transient
# unit strata-diagchain (NOT strata-window-*: the L6 window's conflict check, run again right before it stops production,
# refuses while any other strata-window* unit is active), and nothing in its command line names a window / deploy script
# (that check also refuses on a process whose command line has a window-<x>.sh / deploy-<x>.sh name).  So it can be
# started while L6 is still in its prep.  It
#   1. makes / checks LINK, a symlink to the diag window script whose own name has no window- / deploy- pattern;
#   2. requires the L6 unit (L6_UNIT, default strata-window-l6; .service or .timer) to be active / activating at its
#      start or within SEE_S (600 s) - else it exits without starting anything (L6_ALREADY_DONE=1 skips this; it needs
#      REQUIRE_L6_RAN=0 as well: an L6 that ended before this chain started has no window.log newer than the chain);
#   3. waits while the L6 unit is active / activating / deactivating (at most MAX_WAIT_S, default 4 h);
#   4. requires the newest l6-window-*/window.log (last written after this chain started) to show production stopped AND its
#      health check PASS ('[prod] ==> ... PASS'); REQUIRE_L6_RAN=0 lets a refused L6 (production never stopped) pass;
#      'PRODUCTION DID NOT COME BACK' always stops the chain;
#   5. waits up to 900 s for production (8090/health) to report loaded;
#   6. execs LINK (the diag window, in this unit's cgroup: its detached check accepts strata-diagchain*.service; its own
#      conflict check waits up to CONFLICT_WAIT_S for l6-restore.timer / l6-guard.service etc. to be gone).
# Environment set with systemd-run --setenv (EARLIEST_START, LATEST_END, ARMS, ...) reaches the diag window unchanged.
#   diag_chain.sh [LINK]          default LINK: ${XDG_RUNTIME_DIR:-/run/user/UID}/strata-diag/diag-go.sh
#   diag_chain.sh --dry-run [LINK]  checks + what it would wait for; starts nothing
set -u
P3=/media/raid0/StrataQ38FN/linux/perf3; RES=/media/raid0/StrataQ38FN/linux/results
TARGET=$P3/window-diag.sh
L6_UNIT=${L6_UNIT:-strata-window-l6}; SEE_S=${SEE_S:-600}; MAX_WAIT_S=${MAX_WAIT_S:-14400}; REQUIRE_L6_RAN=${REQUIRE_L6_RAN:-1}
DRY=0; [ "${1:-}" = --dry-run ] && { DRY=1; shift; }
LINK=${1:-${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/strata-diag/diag-go.sh}
say() { echo "[$(date +%T)] diag_chain: $*"; }
echo "$LINK" | grep -qE '(window|deploy)-[A-Za-z0-9_-]+[.]sh|/(window|deploy)-[^/]*$' && { say "LINK $LINK: its path must not match a window- / deploy- script name (the windows' process check)"; exit 2; }
[ -x "$TARGET" ] || { say "$TARGET missing / not executable"; exit 1; }
if [ "$(readlink -f "$LINK" 2>/dev/null)" != "$(readlink -f "$TARGET")" ]; then
    [ "$DRY" = 1 ] && say "would create the symlink $LINK -> the diag window script" \
        || { mkdir -p "$(dirname "$LINK")" && ln -sfn "$TARGET" "$LINK" || { say "cannot create $LINK"; exit 1; }; say "symlink $LINK created"; }
fi
st() { local u s; for u in "$L6_UNIT.service" "$L6_UNIT.timer"; do s=$(systemctl --user is-active "$u" 2>/dev/null)
        case $s in active|activating|deactivating|reloading) echo "$u $s"; return 0 ;; esac; done; return 1; }
T_START=$(date +%s)
[ "${L6_ALREADY_DONE:-0}" = 1 ] && [ "$REQUIRE_L6_RAN" = 1 ] && \
    say "WARN: L6_ALREADY_DONE=1 with REQUIRE_L6_RAN=1: step 4 will refuse (no L6 window.log newer than this chain); set REQUIRE_L6_RAN=0"
if [ "${L6_ALREADY_DONE:-0}" != 1 ]; then
    if [ "$DRY" = 1 ]; then say "dry run: L6 unit now: $(st || echo "not active") (a real run needs it active within ${SEE_S} s)"
    else
        until st > /dev/null; do [ $(( $(date +%s) - T_START )) -ge "$SEE_S" ] && { say "$L6_UNIT was not active within ${SEE_S} s: not starting the diag window"; exit 1; }; sleep 10; done
        say "L6 seen: $(st)"
    fi
fi
if [ "$DRY" != 1 ]; then
    while st > /dev/null; do [ $(( $(date +%s) - T_START )) -ge "$MAX_WAIT_S" ] && { say "$L6_UNIT still active after ${MAX_WAIT_S} s: giving up"; exit 1; }; sleep 20; done
    say "$L6_UNIT ended"
fi
W=$(ls -1dt "$RES"/l6-window-*/ 2>/dev/null | head -1); WL=${W:+${W}window.log}
if [ "$DRY" = 1 ]; then say "dry run: newest L6 window dir ${W:-none} (a real run reads only one newer than its own start)"
else
    [ -n "$WL" ] && [ "$(stat -c %Y "$WL" 2>/dev/null || echo 0)" -ge "$T_START" ] || WL=   # (L6 writes its log to the end)
    if [ -n "$WL" ] && grep -q 'PRODUCTION DID NOT COME BACK' "$WL"; then say "L6 says PRODUCTION DID NOT COME BACK ($WL): not starting"; exit 1; fi
    if [ "$REQUIRE_L6_RAN" = 1 ]; then
        { [ -n "$WL" ] && grep -q 'strata.service stopped' "$WL" && grep -qE '\[prod\] ==> .*: PASS$' "$WL"; } \
            || { say "L6 did not run through with a PASS health check (${WL:-no window.log newer than this chain}): not starting (REQUIRE_L6_RAN=0 overrides; L6_ALREADY_DONE=1 needs REQUIRE_L6_RAN=0)"; exit 1; }
    fi
fi
t0=$(date +%s)
if [ "$DRY" = 1 ]; then say "dry run: production loaded now: $(curl -s -m 3 http://127.0.0.1:8090/health | grep -q '"loaded": *true' && echo yes || echo no)"
else
    until curl -s -m 3 http://127.0.0.1:8090/health | grep -q '"loaded": *true'; do
        [ $(( $(date +%s) - t0 )) -ge 900 ] && { say "production not loaded 900 s after L6: not starting"; exit 1; }; sleep 10; done
fi
if [ "$DRY" = 1 ]; then say "dry run: would exec $LINK (-> $(readlink -f "$LINK" 2>/dev/null || echo "$TARGET"))"; exit 0; fi
say "production loaded; exec $LINK"
exec "$LINK"

#!/usr/bin/env bash
# w200k_chain.sh - starts the w200k window (README-w200k.md) only after the l6i window and a deploy-l6i that follows it are
# over and production is loaded and steady.  Never stops or starts strata.service itself; reads unit states, the l6i window's
# summary.md, the deploy-l6i log files and 8090/health (read only).  Its own command line and unit name (strata-w200k-chain)
# match no peer pattern ('(window|deploy)-<x>.sh', 'strata-window*', 'strata-deploy*', '*-restore*', '*-guard*'), so it blocks
# neither the l6i window nor deploy-l6i while it waits.
# Rules (every 30 s, until GIVEUP):
#   1 strata-window-l6i.{service,timer}, strata-deploy-l6i.service, l6i-restore.timer, l6i-guard.service and every other
#     strata-window* / strata-deploy* unit: inactive
#   2 the newest linux/results/l6i-window-*/summary.md exists; exactly one '==> decide L6I ...: PASS' line -> a deploy is
#     expected (l6i-after starts deploy-l6i --detach): wait for a linux/results/deploy-l6i-*.log newer than summary.md, the
#     deploy unit inactive and the log quiet for 60 s; no such log within DEPLOY_APPEAR_S (900) of summary.md -> go on (WARN)
#     no PASS line -> no deploy follows
#   3 strata.service active, 8090/health loaded, the same MainPID for SETTLE_S (180) s
#   then: systemctl --user reset-failed strata-window-w200k; systemd-run ... /run/user/1000/strata-w200k/w200k-go.sh (the
#   window itself checks everything again: conflicts, power, time gate 09:00-22:30, production's exe)
#   --dry-run   one evaluation: prints the state and what a real run would do now; launches nothing
# Launch (needs the user's GPU-window approval):
#   systemd-run --user --unit=strata-w200k-chain --collect /bin/bash /media/raid0/StrataQ38FN/linux/perf3/w200k_chain.sh
#   journalctl --user -fu strata-w200k-chain
set -u
R=/media/raid0/StrataQ38FN; RES=$R/linux/results
LNK=/run/user/1000/strata-w200k/w200k-go.sh
GIVEUP=${GIVEUP:-21:40}                 # no launch after this (40-min window + its own checks before LATEST_END 22:30)
SETTLE_S=${SETTLE_S:-180}; DEPLOY_APPEAR_S=${DEPLOY_APPEAR_S:-900}; QUIET_S=${QUIET_S:-60}
DRY=0; [ "${1:-}" = --dry-run ] && DRY=1
say() { echo "[$(date +%T)] $*"; }
act() { local s; s=$(systemctl --user is-active "$1" 2>/dev/null); case $s in active|activating|reloading|deactivating) return 0 ;; esac; return 1; }
other_units() { systemctl --user list-units --state=active,activating --plain --no-legend 'strata-window*' 'strata-deploy*' '*-restore.timer' '*-restore.service' '*-guard.service' 2>/dev/null | awk '{print $1}' | tr '\n' ' '; }
loaded() { curl -s -m 3 http://127.0.0.1:8090/health | grep -q '"loaded": *true'; }
mtime() { stat -c %Y "$1" 2>/dev/null || echo 0; }
[ -L "$LNK" ] || { say "the neutral symlink $LNK is missing (README-w200k.md 'Commands')"; exit 1; }
PID0=; T_PID=0
check() {   # -> 0 = go now; prints why not
    local u lw sumf np nd dl now
    u=$(other_units); [ -n "$u" ] && { WHY="units active: $u"; return 1; }
    act strata-window-l6i.timer && { WHY="strata-window-l6i.timer active"; return 1; }
    lw=$(ls -dt "$RES"/l6i-window-2* 2>/dev/null | head -1); sumf=$lw/summary.md
    now=$(date +%s)
    if [ -z "$lw" ] || [ ! -s "$sumf" ]; then   # (a window that never stopped production writes no summary: no deploy follows)
        [ -n "$lw" ] && [ $(( now - $(mtime "$lw/window.log") )) -lt 600 ] && { WHY="no l6i window summary yet ($lw)"; return 1; }
        np=0; nd=0
    else np=$(grep -ac '^==> decide L6I .*: PASS' "$sumf"); nd=$(grep -ac '^==> decide L6I' "$sumf"); fi
    if [ "$np" = 1 ] && [ "$nd" = 1 ]; then
        dl=$(for f in "$RES"/deploy-l6i-*.log; do [ -f "$f" ] && [ "$(mtime "$f")" -ge "$(mtime "$sumf")" ] && echo "$f"; done | tail -1)
        if [ -z "$dl" ]; then
            if [ $(( now - $(mtime "$sumf") )) -lt "$DEPLOY_APPEAR_S" ]; then WHY="l6i PASS: waiting for deploy-l6i to start ($(( now - $(mtime "$sumf") )) of $DEPLOY_APPEAR_S s)"; return 1; fi
            DEPLOY_NOTE="l6i PASS but no deploy-l6i log within $DEPLOY_APPEAR_S s WARN"
        else
            [ $(( now - $(mtime "$dl") )) -ge "$QUIET_S" ] || { WHY="deploy log $(basename "$dl") still written"; return 1; }
            DEPLOY_NOTE="deploy-l6i done ($(basename "$dl"): $(grep -aE 'PASS|FAIL|rollback|ROLLBACK' "$dl" | tail -1 | cut -c1-160))"
        fi
    else DEPLOY_NOTE="l6i decide lines $nd, PASS $np: no deploy follows"; fi
    act strata.service && loaded || { WHY="production not loaded"; PID0=; return 1; }
    local p; p=$(systemctl --user show -p MainPID --value strata.service)
    if [ "$p" != "$PID0" ]; then PID0=$p; T_PID=$now; fi
    [ $(( now - T_PID )) -ge "$SETTLE_S" ] || { WHY="production loaded, MainPID $p steady for $(( now - T_PID )) of $SETTLE_S s"; return 1; }
    WHY="go: $DEPLOY_NOTE; production loaded, MainPID $p steady $(( now - T_PID )) s; production.json -> $(readlink "$R/linux/configs/production.json")"; return 0; }
if [ "$DRY" = 1 ]; then
    WHY=; DEPLOY_NOTE=; SETTLE_S=0
    if check; then say "dry run: a real run would launch now ($WHY)"; else say "dry run: a real run would wait: $WHY"; fi
    say "dry run: launch line: systemd-run --user --unit=strata-window-w200k --collect -p KillMode=mixed -p TimeoutStopSec=1200 -p Environment=PATH=/usr/local/cuda-13.0/bin:/usr/local/bin:/usr/bin:/bin --setenv=EARLIEST_START=09:00 --setenv=LATEST_END=22:30 $LNK"
    exit 0
fi
last=
while :; do
    [ "$(date +%s)" -lt "$(date -d "$(date +%F) $GIVEUP" +%s)" ] || { say "GIVEUP $GIVEUP reached: the w200k window is not launched today"; exit 1; }
    WHY=; DEPLOY_NOTE=
    if check; then break; fi
    [ "$WHY" != "$last" ] && say "waiting: $WHY"; last=$WHY
    sleep 30
done
say "$WHY"
systemctl --user reset-failed strata-window-w200k 2>/dev/null
systemd-run --user --unit=strata-window-w200k --collect -p KillMode=mixed -p TimeoutStopSec=1200 \
    -p Environment=PATH=/usr/local/cuda-13.0/bin:/usr/local/bin:/usr/bin:/bin \
    --setenv=EARLIEST_START=09:00 --setenv=LATEST_END=22:30 "$LNK" && say "strata-window-w200k started (journalctl --user -fu strata-window-w200k)"

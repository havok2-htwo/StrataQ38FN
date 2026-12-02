#!/usr/bin/env bash
# p0-capture.sh - one nsys capture of the P0 window (window-p0.sh), fired by perf3_bench.py s2's --hook-alone /
# --hook-read: waits <delay>, `nsys start`s the session the test engine was launched in (engine-nsys.sh: nsys launch
# --session-new=<session>), waits <dur>, `nsys stop`s it (the report is written there, before the scope ends).
#   p0-capture.sh <nsys> <tmpdir> <session> <outprefix> <alone_delay> <alone_dur> <read_delay> <read_dur> <event>
# event 'alone' / 'read' (perf3_bench appends it): report <outprefix>-<event>.nsys-rep.  <tmpdir> must be the TMPDIR the
# engine's nsys launch got (nsys finds its sessions there; a start on a session it cannot see returns 0 and does nothing,
# so the session is checked first and the state after the start).  INT / TERM (perf3_bench's timeout) stop the
# collection so the report is still written.  Exit: 0 report written, 3 no session, 4 start failed, 5 no report,
# 6 the session did not get back to 'Launched' (a previous capture still stopping) within P0_CAP_WAIT s (default 120).
# The real start time is logged ('started'), and how long the wait and each stop took.
set -u
export LC_ALL=C   # (awk prints the waits with a decimal point, not the locale's comma)
[ $# -eq 9 ] || { echo "usage: $0 <nsys> <tmpdir> <session> <outprefix> <alone_delay> <alone_dur> <read_delay> <read_dur> <event>"; exit 2; }
NSYS=$1; export TMPDIR=$2; SES=$3; OUTP=$4; EV=$9
case $EV in
    alone) DL=$5; DU=$6 ;;
    read)  DL=$7; DU=$8 ;;
    *) echo "unknown event $EV"; exit 2 ;;
esac
REP=$OUTP-$EV
ts() { date +%T.%3N; }
state() { "$NSYS" sessions list 2>/dev/null | awk -v s="$SES" '$NF == s {print $(NF-2)}' | head -1; }
STARTED=0; STOPPED=0
stop_now() {
    [ "$STARTED" = 1 ] && [ "$STOPPED" = 0 ] || return 0
    STOPPED=1; echo "[$(ts)] nsys stop --session=$SES"; local t0; t0=$(date +%s.%N)
    "$NSYS" stop --session="$SES" 2>&1 | tr '\r' '\n' | grep -av '^\[' | tail -5
    echo "[$(ts)] stop done after $(awk -v a="$t0" -v b="$(date +%s.%N)" 'BEGIN{printf "%.1f", b - a}') s"; }
trap 'echo "[$(ts)] signal: stopping the collection"; stop_now; exit 130' INT TERM
echo "[$(ts)] $EV capture: delay ${DL} s, duration ${DU} s, session $SES, report $REP.nsys-rep (TMPDIR $TMPDIR)"
sleep "$DL" & wait $!
st=$(state)
[ -n "$st" ] || { echo "[$(ts)] no nsys session '$SES' visible (TMPDIR $TMPDIR): nothing captured"; "$NSYS" sessions list 2>&1 | head -5; exit 3; }
# the previous capture of this session (the alone one, or the last variant's read) may still be stopping / writing its
# report: wait (up to P0_CAP_WAIT s) until the session is back to 'Launched' - a start meanwhile fails or does nothing
W0=$(date +%s.%N); WMAX=${P0_CAP_WAIT:-120}
while [ "$st" != Launched ]; do
    awk -v a="$W0" -v b="$(date +%s.%N)" -v m="$WMAX" 'BEGIN{exit !(b - a >= m)}' && break
    sleep 0.5; st=$(state)
    [ -n "$st" ] || { echo "[$(ts)] nsys session '$SES' gone while waiting for 'Launched'"; exit 3; }
done
WAITED=$(awk -v a="$W0" -v b="$(date +%s.%N)" 'BEGIN{printf "%.1f", b - a}')
[ "$st" = Launched ] || { echo "[$(ts)] session state '$st' still not 'Launched' after ${WAITED} s: not starting"; exit 6; }
echo "[$(ts)] session Launched (waited ${WAITED} s for it); starting"
"$NSYS" start --session="$SES" --sample=none --cpuctxsw=none -o "$REP" --force-overwrite=true 2>&1 | tail -3
STARTED=1; st=$(state)
echo "[$(ts)] started at $(date +%s.%N) (state '$st')"
[ "$st" = Collection ] || { echo "[$(ts)] the session is not collecting after the start"; stop_now; exit 4; }
sleep "$DU" & wait $!
stop_now
if [ -s "$REP.nsys-rep" ]; then echo "[$(ts)] report $REP.nsys-rep $(du -h "$REP.nsys-rep" | cut -f1)"; exit 0; fi
echo "[$(ts)] no report at $REP.nsys-rep"; exit 5

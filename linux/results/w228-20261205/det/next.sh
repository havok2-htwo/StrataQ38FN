#!/usr/bin/env bash
# next.sh NAME...: wait until no window-228 run is active, then probe.sh NAME... and print cmp for each
D=/media/raid0/StrataQ38FN/linux/results/w228-20261205/det
while pgrep -f "linux/window-228.sh" > /dev/null || pgrep -f "det/probe.sh" > /dev/null; do sleep 3; done
"$D/probe.sh" "$@" > "$D/run-$(date +%H%M%S).out" 2>&1
for n in "$@"; do python3 "$D/cmp.py" "$n-a" "$n-b" | head -4; done

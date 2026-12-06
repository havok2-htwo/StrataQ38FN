#!/usr/bin/env bash
# sweep.sh: full window-228 run (normal mode) of W228-M2S twice (two fresh starts) into det/sweep
D=/media/raid0/StrataQ38FN/linux/results/w228-20261205/det; L=/media/raid0/StrataQ38FN/linux
while pgrep -f "next.sh" >/dev/null || pgrep -f "/linux/window[-]228" >/dev/null; do sleep 3; done
cd $L && ./window-228.sh --out $D/sweep M2S:$L/configs/W228-M2S.json:/media/raid0/StrataQ38FN/Strata-228m2 \
    M2Sb:$L/configs/W228-M2S.json:/media/raid0/StrataQ38FN/Strata-228m2 > $D/sweep.out 2>&1
tail -3 $D/sweep/window.log

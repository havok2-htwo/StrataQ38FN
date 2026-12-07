#!/usr/bin/env bash
# 2026-12-07 03:25 (owner): quality set at thinking levels medium and high, max 16384 tokens, Flash-Next (W228-A, prod l6)
# vs Qwen4-35B Q8 (W228-Q8M2, merged engine). Every arm is a fresh start on :8091. Hard end 07:35: production is restored
# by window-228.sh --restore at the end (also stops strata228-restore timers so they cannot start prod mid-window).
set -uo pipefail
L=/media/raid0/StrataQ38FN/linux; C=$L/configs; TM=/media/raid0/StrataQ38FN/Strata-143-prod; T2=/media/raid0/StrataQ38FN/Strata-228m2
OUT=$L/results/w228-levels-20261207; mkdir -p "$OUT"
export W228_EVAL=1 W228_MAXTOK=16384
END=$(date -d "2026-12-07 07:35" +%s)
stop_timers() { systemctl --user stop strata228-restore.timer strata228-restore2.timer 2>/dev/null || true; }
stop_timers
arm() { local lab=$1 cfg=$2 tree=$3 eff=$4 now left
    now=$(date +%s); left=$(( END - now ))
    if [ "$left" -lt 900 ]; then echo "$(date -Is) skip $lab: less than 15 min left" >> "$OUT/run.log"; return; fi
    echo "$(date -Is) start $lab effort=$eff cap=$left" >> "$OUT/run.log"
    W228_LABEL="-$eff" W228_EVAL_CAP=$(( left - 300 )) W228_EXTRA="{\"presence_penalty\":0,\"reasoning_effort\":\"$eff\"}" \
        "$L/window-228.sh" --out "$OUT" "$lab:$cfg:$tree" >> "$OUT/run.log" 2>&1
    echo "$(date -Is) done $lab" >> "$OUT/run.log"; }
for eff in medium high; do
    arm FLASH$eff "$C/W228-A.json" "$TM" "$eff"
    arm Q8$eff "$C/W228-Q8M2.json" "$T2" "$eff"
done
"$L/window-228.sh" --restore >> "$OUT/run.log" 2>&1
echo "$(date -Is) end" >> "$OUT/run.log"

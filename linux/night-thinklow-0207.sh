#!/usr/bin/env bash
# 2026-12-07 02:00: quality set with thinking level LOW, Flash-Next (prod l6) vs Qwen4-35B Q8 (merged engine).
# Arms run one after the other on :8091 (never :8090); window-228.sh restores production (= current Qwen4 Q8 prod) at the end.
set -uo pipefail
L=/media/raid0/StrataQ38FN/linux; C=$L/configs; T=/media/raid0/StrataQ38FN/Strata-228m2; TP=/media/raid0/StrataQ38FN/Strata-143-prod
OUT=$L/results/w228-thinklow-20261207; mkdir -p "$OUT"
export W228_EVAL=1 W228_LABEL=-low W228_MAXTOK=8192
EX='{"presence_penalty":0,"reasoning_effort":"low"}'
echo "$(date -Is) start" >> "$OUT/run.log"
W228_EXTRA="$EX" "$L/window-228.sh" --out "$OUT" FLASHlow:$C/W228-A.json:$TP  >> "$OUT/run.log" 2>&1
W228_EXTRA="$EX" "$L/window-228.sh" --out "$OUT" Q8low:$C/W228-Q8M2.json:$T  >> "$OUT/run.log" 2>&1
echo "$(date -Is) end" >> "$OUT/run.log"

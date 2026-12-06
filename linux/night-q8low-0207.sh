#!/usr/bin/env bash
# 2026-12-07 02:00: only the Qwen4 Q8 quality-set arm, thinking low (Flash-Next arm of 2026-12-06 23:20 is saved).
# window-228.sh restores production at the end (production.json = Flash-Next l6 since 2026-12-06 23:42).
set -uo pipefail
L=/media/raid0/StrataQ38FN/linux; C=$L/configs; T=/media/raid0/StrataQ38FN/Strata-228m2
OUT=$L/results/w228-thinklow-20261207; mkdir -p "$OUT"
export W228_EVAL=1 W228_LABEL=-low W228_MAXTOK=8192
W228_EXTRA='{"presence_penalty":0,"reasoning_effort":"low"}' "$L/window-228.sh" --out "$OUT" Q8low:$C/W228-Q8M2.json:$T >> "$OUT/run-q8.log" 2>&1
echo "$(date -Is) end" >> "$OUT/run-q8.log"

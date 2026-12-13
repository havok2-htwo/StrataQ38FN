#!/usr/bin/env bash
# Windows port of linux/prep-qwen4.sh: prepare Qwen4-35B-A3B (UD-Q4_K_XL) for the merge-228 q4_lite engine. CPU only, idempotent.
# Steps (docs/QWEN4_35B.md): trunk view, pack (+ tokenizer), MTP runtime from Unsloth's sidecar, uniform 40x256 expert profile.
set -euo pipefail
T="X:/dev/StrataQ38FN/Strata-228m/terminal"
PY="X:/dev/StrataQ38FN/Strata/.venv/Scripts/python.exe"
G="C:/StrataQ38FN-models/unsloth-Qwen4-35B-A3B-GGUF"
V=${VARIANT:-UD-Q4_K_XL}; v=$(echo "$V" | tr 'A-Z' 'a-z')
S1="$G/$V/Qwen4-35B-A3B-$V-00001-of-00002.gguf"
MTP="$G/MTP/mtp-Qwen4-35B-A3B-Q8_0.gguf"
PREP="C:/StrataQ38FN-models/strata-data/models/qwen4-35b-a3b/prepared/$V"
PACK="C:/StrataQ38FN-models/strata-data/packs/qwen4-35b-a3b-$v"
say() { echo "== $(date -Is) $*"; }
mkdir -p "$PREP" "$(dirname "$PACK")"
cd "$T"

TRUNK="$PREP/trunk40.gguf"
if [[ -s $TRUNK && $TRUNK -nt $S1 ]]; then say "trunk view present"; else
  say "writing trunk view"; rm -f "$TRUNK.tmp"
  "$PY" tools/qwen4_split_gguf.py --gguf "$S1" --out "$TRUNK.tmp"
  mv "$TRUNK.tmp" "$TRUNK"
fi

if [[ -f $PACK/native_experts.txt && -f $PACK/tokenizer/vocab.json ]]; then say "pack present"; else
  say "writing pack"; "$PY" tools/iq_pack.py --gguf "$TRUNK" --out "$PACK" --compat-bf16
fi

if [[ -f $PREP/mtp-rt/dense.bin && -f $PREP/mtp-rt/experts.bin ]]; then say "MTP runtime present"; else
  say "writing MTP runtime"; rm -rf "$PREP/mtp-rt.tmp"
  "$PY" tools/mtp_qwen4_rt.py --gguf "$MTP" --out "$PREP/mtp-rt.tmp"
  mv "$PREP/mtp-rt.tmp" "$PREP/mtp-rt"
fi

if [[ $(stat -c %s "$PREP/expert-profile-40x256.bin" 2>/dev/null || echo 0) == 81944 ]]; then say "profile present"; else
  "$PY" -c "import sys; sys.path.insert(0, r'$T'); from strata_control import qwen4_family as q; q.write_uniform_profile(r'$PREP/expert-profile-40x256.bin')"
fi
say "ready: trunk $(stat -c %s "$TRUNK") B, pack $(du -sh "$PACK" | cut -f1), mtp-rt $(du -sh "$PREP/mtp-rt" | cut -f1)"
echo PREP_DONE

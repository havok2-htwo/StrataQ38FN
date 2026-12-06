#!/usr/bin/env bash
# Prepare Qwen4-35B-A3B UD-Q4_K_XL for the v0.2.28 q4_lite engine (W228-Q4S / W228-Q4M), CPU only, idempotent.
# Steps (docs/QWEN4_35B.md + terminal/setup.py qwen4_gguf_prepare of v0.2.28):
#   1. wait until both shards are complete (pinned sizes from strata_control/qwen4_family.py)
#   2. trunk view  tools/qwen4_split_gguf.py  -> $PREP/trunk40.gguf          (+ .prepared.json stamp)
#   3. pack        tools/iq_pack.py --compat-bf16 -> $PACK (+ tokenizer/)     (+ .strata-prepared.json stamp)
#   4. MTP runtime tools/mtp_qwen4_rt.py on Unsloth's MTP sidecar -> $PREP/mtp-rt   (done 2026-12-05 22:47)
#   5. uniform 40x256 expert profile -> $PREP/expert-profile-40x256.bin             (done 2026-12-05 22:48)
# Usage: prep-qwen4.sh [--wait]   (--wait: poll every 60 s until the download is complete; else exit 3 if incomplete)
# VERIFY=1 also checks the shards' SHA-256 (about 2-3 minutes). Never touches GPUs, production or the download itself.
set -euo pipefail
T=/media/raid0/StrataQ38FN/Strata-228/terminal
PY=/media/raid0/StrataQ38FN/Strata/.venv/bin/python
G=/media/raid0/Models/Strata-GGUF/Qwen4-35B-A3B-GGUF
V=${VARIANT:-UD-Q4_K_XL}; v=$(echo "$V" | tr 'A-Z' 'a-z')
S1=$G/$V/Qwen4-35B-A3B-$V-00001-of-00002.gguf; S2=$G/$V/Qwen4-35B-A3B-$V-00002-of-00002.gguf
case $V in
  UD-Q4_K_XL) S1_SIZE=24719106144; S2_SIZE=11520258240
     S1_SHA=c70ce391c1a6bb464837e52c5c5648292cb48b7ab38fb01b2238ed0676b97cb8; S2_SHA=419b93856e79a6f2338160d98d3b6b75042c57786af92c3010405b7b808dc4b4 ;;
  UD-Q8_K_XL) S1_SIZE=40530169952; S2_SIZE=21760487616; S1_SHA=-; S2_SHA=- ;;
  *) echo "unknown VARIANT $V" >&2; exit 2 ;;
esac
MTP=$G/MTP/mtp-Qwen4-35B-A3B-Q8_0.gguf; MTP_SIZE=2006805984
PREP=/media/raid0/StrataQ38FN/Strata-data/models/qwen4-35b-a3b/prepared/$V
PACK=/media/raid0/StrataQ38FN/Strata-data/packs/qwen4-35b-a3b-$v
LOG=/media/raid0/StrataQ38FN/linux/results/prep-qwen4.log
# a bounded, low-priority CPU job next to production (MemoryMax, never MemoryHigh: oomd note)
run() { systemd-run --user --scope --quiet -p MemoryMax=${MEMMAX:-24G} -p MemorySwapMax=0 nice -n 19 taskset -c 0-63 "$@"; }
say() { echo "== $(date -Is) $*" | tee -a "$LOG"; }
size() { stat -c %s "$1" 2>/dev/null || echo 0; }

complete() { [[ $(size "$S1") == "$S1_SIZE" && $(size "$S2") == "$S2_SIZE" ]]; }
if ! complete; then
  if [[ ${1:-} == --wait ]]; then
    say "waiting for the download (shard1 $(size "$S1")/$S1_SIZE, shard2 $(size "$S2")/$S2_SIZE)"
    until complete; do sleep 60; done
  else
    echo "download incomplete: shard1 $(size "$S1")/$S1_SIZE, shard2 $(size "$S2")/$S2_SIZE (use --wait)" >&2; exit 3
  fi
fi
say "shards complete"
if [[ ${VERIFY:-0} == 1 ]]; then
  echo "$S1_SHA  $S1" | sha256sum -c - | tee -a "$LOG"
  echo "$S2_SHA  $S2" | sha256sum -c - | tee -a "$LOG"
fi
mkdir -p "$PREP" "$(dirname "$PACK")"
cd "$T"

# 2. trunk view (redone when missing, empty, or older than shard 1 - setup's own rule)
TRUNK=$PREP/trunk40.gguf
if [[ -s $TRUNK && $TRUNK -nt $S1 ]]; then say "trunk view present: $TRUNK"; else
  say "writing trunk view"
  rm -f "$TRUNK.tmp"
  run "$PY" tools/qwen4_split_gguf.py --gguf "$S1" --out "$TRUNK.tmp" 2>&1 | tee -a "$LOG"
  mv "$TRUNK.tmp" "$TRUNK"
  printf '{"tool": "qwen4_split_gguf", "version": 1, "at": "%s"}' "$(date +%Y-%m-%dT%H:%M:%S)" > "$TRUNK.prepared.json"
fi

# 3. pack (experts as the GGUF stores them + tokenizer)
if [[ -f $PACK/native_experts.txt && -f $PACK/tokenizer/vocab.json ]]; then say "pack present: $PACK"; else
  say "writing pack"
  run "$PY" tools/iq_pack.py --gguf "$TRUNK" --out "$PACK" --compat-bf16 2>&1 | tee -a "$LOG"
  printf '{"tool": "iq_pack", "version": 1, "at": "%s"}' "$(date +%Y-%m-%dT%H:%M:%S)" > "$PACK/.strata-prepared.json"
fi

# 4. MTP runtime from Unsloth's sidecar (setup 0.2.28 would instead fetch the BF16 mtp.* tensors from Qwen's repo: no download here)
if [[ -f $PREP/mtp-rt/dense.bin && -f $PREP/mtp-rt/experts.bin ]]; then say "MTP runtime present"; else
  [[ $(size "$MTP") == "$MTP_SIZE" ]] || { say "MTP sidecar incomplete: skipping (Q4 configs then start without MTP)"; }
  if [[ $(size "$MTP") == "$MTP_SIZE" ]]; then
    rm -rf "$PREP/mtp-rt.tmp"
    run "$PY" tools/mtp_qwen4_rt.py --gguf "$MTP" --out "$PREP/mtp-rt.tmp" 2>&1 | tee -a "$LOG"
    mv "$PREP/mtp-rt.tmp" "$PREP/mtp-rt"
  fi
fi

# 5. uniform expert profile (the same bytes as setup's write_uniform_profile, 81,944 B)
if [[ $(size "$PREP/expert-profile-40x256.bin") == 81944 ]]; then say "profile present"; else
  "$PY" -c "import sys; sys.path.insert(0, '$T'); from strata_control import qwen4_family as q; q.write_uniform_profile('$PREP/expert-profile-40x256.bin')"
fi

say "ready: $(ls -la "$TRUNK" | awk '{print $5}') B trunk, pack $(du -sh "$PACK" | cut -f1), mtp-rt $(du -sh "$PREP/mtp-rt" 2>/dev/null | cut -f1)"
# optional engine self-check (header only, no GPU): the server runs the same probe at start
for E in /media/raid0/StrataQ38FN/Strata/engine/strata-228-q4lite /media/raid0/StrataQ38FN/Strata/engine/strata-228m-q4lite; do
  [[ -x $E ]] && { echo "--info $(basename "$E"):"; LD_LIBRARY_PATH=/usr/local/cuda-13.0/lib64 timeout 60 "$E" --info "$TRUNK" --kv 2>&1 | tail -2 | tee -a "$LOG"; } || true
done

#!/usr/bin/env bash
# Build a v0.2.28-layout engine (CMake root = <worktree>/engine) next to production.
#   build-228.sh <worktree> <binary name under Strata/engine/> <builddir name> [extra cmake args...]
# CUDA 13.0, sm_86, tests built. Guard: MemoryMax (never MemoryHigh, oomd note), nice 19, CPUs 0-63.
set -euo pipefail
WT=$(realpath "$1"); NAME=$2; BDIR=$3; shift 3
JOBS=${JOBS:-8}; MEMMAX=${MEMMAX:-24G}
OUT=/media/raid0/StrataQ38FN/Strata/engine/$NAME
BUILD=$WT/$BDIR
LOG=/media/raid0/StrataQ38FN/linux/results/build-$NAME.log
avail=$(awk '/MemAvailable/{print int($2/1048576)}' /proc/meminfo)
if (( avail < ${MINAVAIL:-22} )); then echo "MemAvailable ${avail} GiB < ${MINAVAIL:-22} GiB: not building next to production" >&2; exit 2; fi
run() { systemd-run --user --scope --quiet -p MemoryMax="$MEMMAX" -p MemorySwapMax=0 nice -n 19 taskset -c 0-63 "$@"; }
{
  echo "== $(date -Is) build $NAME from $WT @ $(git -C "$WT" rev-parse --short HEAD) (jobs $JOBS, MemoryMax $MEMMAX) args: $*"
  run cmake -S "$WT/engine" -B "$BUILD" -DCMAKE_BUILD_TYPE=Release -DSTRATA_ENABLE_CUDA=ON \
    -DCMAKE_CUDA_COMPILER=/usr/local/cuda-13.0/bin/nvcc -DCUDAToolkit_ROOT=/usr/local/cuda-13.0 \
    -DCMAKE_CUDA_ARCHITECTURES=86 -DSTRATA_NATIVE_EXPERTS=ON -DSTRATA_Q6K_EXPERTS=ON \
    -DSTRATA_BUILD_TESTS=OFF -DCMAKE_EXPORT_COMPILE_COMMANDS=ON "$@"
  run cmake --build "$BUILD" --target strata -j "$JOBS"
  install -m 755 "$BUILD/strata" "$OUT"
  sha256sum "$OUT"
  # K-quant MMQ library (STRATA_MMQ_KQUANTS=ON): the engine dlopens <its folder>/libstrata_kq.so only when STRATA_MMQ_KQ=1. That folder is
  # production's engine folder, and production's l6 (also KQUANTS=ON) runs without the file (STRATA_MMQ_KQ=0), so it is NOT installed
  # there; say so instead of leaving it silent. KQ_INSTALL_DIR=<dir> copies engine + library into a folder of their own.
  if [[ -f "$BUILD/libstrata_kq.so" ]]; then
    if [[ -n "${KQ_INSTALL_DIR:-}" ]]; then
      mkdir -p "$KQ_INSTALL_DIR"; install -m 755 "$BUILD/strata" "$KQ_INSTALL_DIR/$NAME"; install -m 644 "$BUILD/libstrata_kq.so" "$KQ_INSTALL_DIR/"
      sha256sum "$KQ_INSTALL_DIR/$NAME" "$KQ_INSTALL_DIR/libstrata_kq.so"
    else
      echo "NOTE: libstrata_kq.so built ($(sha256sum < "$BUILD/libstrata_kq.so" | cut -c1-16)) but not installed next to $OUT (production's folder; like production: STRATA_MMQ_KQ=1 would fall back to the FP16 prompt path)"
    fi
  fi
  echo "== $(date -Is) done"
} 2>&1 | tee "$LOG"

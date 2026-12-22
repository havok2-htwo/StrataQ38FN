#!/usr/bin/env bash
# NemoChonk-Nano-95B-A7B engines (Strata v0.2.36.1 + our series, engine/src/nemochonk standalone) for the RTX 3090 (sm_86), CUDA 13.0.
# Linux twin of windows/build-nemochonk-sm120.bat; guard pattern of linux/build-228.sh (MemoryMax, never MemoryHigh; nice 19; CPUs 0-63;
# refuses when MemAvailable is low), so it can run next to production.
#   build-nemochonk-sm86.sh [worktree] [extra cmake args...]      default worktree: /media/raid0/StrataQ38FN/Strata-236
# Builds: ncx (the .strata pack runtime: Ultra / Compact / DMTP5 / Vision, our RAM parking + SSD tier), strata-nemochonk (PR #10138 GGUF
# engine), ncx_vision_test, ncx_cpu_expert_test, ncx_convtier_test (+ runs the last one: SSD-tier unit test, no GPU).
# Installs Strata/engine/strata-nemochonk-ncx-<sha8> and strata-nemochonk-pr-<sha8> and points the symlinks strata-nemochonk-ncx /
# strata-nemochonk-pr (what the configs name) at them; NO_LINK=1 leaves the symlinks alone. Serve recognises the engine by the
# name prefix "strata-nemochonk" (serve/nemochonk_kind.py EXE_PREFIX), so keep that prefix.
# sm_86 only: the arch table's AMPERE row (ncx_arch.hpp) turns on dp4a decode experts, INT8 mma grouped prefill experts and the X8 trunk GEMM.
set -euo pipefail
R=/media/raid0/StrataQ38FN
WT=$(realpath "${1:-$R/Strata-236}"); [ $# -gt 0 ] && shift
JOBS=${JOBS:-8}; MEMMAX=${MEMMAX:-24G}
SRC=$WT/engine/src/nemochonk
BUILD=$WT/build-nemochonk-sm86
ENG=$R/Strata/engine
CUDA=/usr/local/cuda-13.0
[ -f "$SRC/CMakeLists.txt" ] || { echo "no $SRC/CMakeLists.txt (run setup-236.sh first)" >&2; exit 2; }
CMAKE=cmake; NINJA=ninja
# CMake >= 3.24 is needed (CMakeLists.txt:4); prefer the venv's pip CMake/Ninja (setup-236.sh installs them)
[ -x "$WT/.venv/bin/cmake" ] && CMAKE=$WT/.venv/bin/cmake
[ -x "$WT/.venv/bin/ninja" ] && NINJA=$WT/.venv/bin/ninja
SHA=$(git -C "$WT" rev-parse --short=8 HEAD); git -C "$WT" diff --quiet HEAD -- engine/src/nemochonk || SHA=$SHA-dirty
LOG=$R/linux/results/build-nemochonk-sm86-$SHA.log
mkdir -p "$R/linux/results"
avail=$(awk '/MemAvailable/{print int($2/1048576)}' /proc/meminfo)
if (( avail < ${MINAVAIL:-22} )); then echo "MemAvailable ${avail} GiB < ${MINAVAIL:-22} GiB: not building next to production" >&2; exit 2; fi
run() { systemd-run --user --scope --quiet -p MemoryMax="$MEMMAX" -p MemorySwapMax=0 nice -n 19 taskset -c 0-63 "$@"; }
{
  echo "== $(date -Is) build nemochonk sm_86 from $WT @ $SHA (jobs $JOBS, MemoryMax $MEMMAX, $("$CMAKE" --version | head -1)) args: $*"
  rm -f "$BUILD/CMakeCache.txt"; rm -rf "$BUILD/CMakeFiles"
  run "$CMAKE" -S "$SRC" -B "$BUILD" -G Ninja -DCMAKE_MAKE_PROGRAM="$NINJA" -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_CUDA_COMPILER=$CUDA/bin/nvcc -DCUDAToolkit_ROOT=$CUDA \
    -DCMAKE_CUDA_ARCHITECTURES=86 -DCMAKE_EXPORT_COMPILE_COMMANDS=ON "$@"
  run "$CMAKE" --build "$BUILD" --target ncx strata-nemochonk ncx_vision_test ncx_cpu_expert_test ncx_convtier_test ncx_sample_test -j "$JOBS"
  # on the RAID the tier really writes to (without an argument the test uses /tmp, another file system); the test empties the folder first
  CT=${CONVTIER_TEST_DIR:-/media/raid0/strata-kvspill-convtier-test}
  echo "== ncx_convtier_test $CT (SSD tier, POSIX path: fsync + rename)"
  ( cd "$BUILD" && ./ncx_convtier_test "$CT" ) || echo "WARN: ncx_convtier_test failed: the SSD tier is not safe on this box yet"
  rm -rf "$CT"
  echo "== ncx_sample_test (exact speculative sampling, CPU)"
  # five independent parts side by side (seed 0, the same checks and sample size as one run without a part number; an engine tree
  # whose test does not know part 4 runs everything there)
  ( cd "$BUILD"; pids=(); for part in 0 1 2 3 4; do ./ncx_sample_test 200000 0 $part > sample-test-$part.log 2>&1 & pids+=($!); done
    rc=0; for p in "${pids[@]}"; do wait "$p" || rc=1; done; grep -hE 'FAIL|passed' sample-test-[0-4].log; exit $rc ) || echo "WARN: ncx_sample_test failed"
  install -m 755 "$BUILD/ncx" "$ENG/strata-nemochonk-ncx-$SHA"
  install -m 755 "$BUILD/strata-nemochonk" "$ENG/strata-nemochonk-pr-$SHA"
  sha256sum "$ENG/strata-nemochonk-ncx-$SHA" "$ENG/strata-nemochonk-pr-$SHA"
  if [ "${NO_LINK:-0}" != 1 ]; then
    ln -sfn "strata-nemochonk-ncx-$SHA" "$ENG/strata-nemochonk-ncx"
    ln -sfn "strata-nemochonk-pr-$SHA" "$ENG/strata-nemochonk-pr"
    echo "symlinks: $(readlink "$ENG/strata-nemochonk-ncx") $(readlink "$ENG/strata-nemochonk-pr")"
  fi
  # the CUDA runtime is linked statically by nvcc's default; anything dynamic beyond libcuda / libc shows here
  ldd "$ENG/strata-nemochonk-ncx-$SHA" | grep -vE 'linux-vdso|ld-linux|libc\.so|libm\.so|libgcc|libstdc|libpthread|libdl|librt' || true
  echo "== $(date -Is) done"
} 2>&1 | tee "$LOG"

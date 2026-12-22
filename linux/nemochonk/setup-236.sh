#!/usr/bin/env bash
# Strata v0.2.36.1 tree for NemoChonk on Galactica: worktree Strata-236 (branch nemochonk-strataq38) at the tag, our patch series
# (windows/patches/nemochonk/*.patch, the same series the 5090 runs), its own Python venv (0.2.36 pins numpy 2.5.3 / pillow 13 /
# zstandard; production's Strata/.venv belongs to the older trees and stays untouched) and CMake + Ninja in that venv.
#   setup-236.sh                 create everything that is missing (idempotent: an existing worktree is left as it is)
#   PATCHES=<dir> setup-236.sh   another patch folder
# CPU only, safe next to production.
set -euo pipefail
R=/media/raid0/StrataQ38FN
WT=$R/Strata-236
PATCHES=${PATCHES:-$R/windows/patches/nemochonk}
TAG=v0.2.36.1

# 1. the tag in the upstream clone (AUF DER BOX PRUEFEN: the remote that carries upstream tags is "origin" in Strata/)
git -C "$R/Strata" rev-parse -q --verify "refs/tags/$TAG" > /dev/null || git -C "$R/Strata" fetch --tags origin
git -C "$R/Strata" rev-parse -q --verify "refs/tags/$TAG" > /dev/null || { echo "tag $TAG not found in $R/Strata" >&2; exit 2; }

# 2. worktree + patch series
if [ ! -d "$WT/.git" ] && [ ! -f "$WT/.git" ]; then
    ls "$PATCHES"/*.patch > /dev/null 2>&1 || { echo "no patch series in $PATCHES (made on Windows with: git -C Strata-236 format-patch $TAG..nemochonk-strataq38 -o ../windows/patches/nemochonk; git pull first)" >&2; exit 2; }
    git -C "$R/Strata" worktree add "$WT" -b nemochonk-strataq38 "$TAG"
    git -C "$WT" am --3way "$PATCHES"/*.patch
    echo "applied $(ls "$PATCHES"/*.patch | wc -l) patches: $(git -C "$WT" log --oneline "$TAG"..HEAD | wc -l) commits on $TAG"
else
    echo "worktree $WT exists at $(git -C "$WT" rev-parse --short=8 HEAD) ($(git -C "$WT" log --oneline "$TAG"..HEAD | wc -l) commits on $TAG); not touched"
    echo "  new patches: git -C $WT am --3way $PATCHES/<new>.patch   (or rebuild the branch: git -C $WT reset --hard $TAG && git -C $WT am $PATCHES/*.patch)"
fi

# 3. venv (server) + build tools (CMake >= 3.24 for engine/src/nemochonk, Ninja)
if [ ! -x "$WT/.venv/bin/python" ]; then
    python3 -m venv "$WT/.venv"
fi
"$WT/.venv/bin/pip" install -q --upgrade pip
"$WT/.venv/bin/pip" install -q -r "$WT/terminal/requirements.txt"
if [ -f "$WT/terminal/requirements-build.txt" ]; then "$WT/.venv/bin/pip" install -q -r "$WT/terminal/requirements-build.txt"; else "$WT/.venv/bin/pip" install -q cmake ninja; fi
"$WT/.venv/bin/python" -c "import numpy, PIL, zstandard; print('venv ok: numpy', numpy.__version__, 'pillow', PIL.__version__)"
"$WT/.venv/bin/cmake" --version | head -1 || true
echo "next: linux/nemochonk/build-nemochonk-sm86.sh"

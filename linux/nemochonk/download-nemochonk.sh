#!/usr/bin/env bash
# NemoChonk-Nano-95B-A7B packs for Galactica, checked against the pins of Strata v0.2.36.1 (terminal/strata_control/nemochonk_family.py
# HF_REPO / HF_REVISION / FILES / TOKENIZER_FILES; copied below, and cross-checked against the tree when Strata-236 exists).
#   download-nemochonk.sh              Ultra + DMTP5 + Vision + tokenizer/ (all of TOKENIZER_FILES)
#   download-nemochonk.sh --compact    also the Compact build
#   download-nemochonk.sh --gguf       also the nc_main set: unsloth UD-Q4_K_XL shards + mtp-*Q8_0.gguf + mmproj-BF16.gguf (no pins upstream)
#   download-nemochonk.sh --verify     only check what is there
# Resumable (curl -C -), a file whose size + sha256 already match is skipped. HF_TOKEN=<token> if the repo ever needs one.
# Network + disk only: safe next to production (nice/ionice).
set -euo pipefail
R=/media/raid0/StrataQ38FN
PACKS=${PACKS:-$R/Strata-data/packs/NemoChonk-Nano-95B-A7B-Strata}
GGUF_DIR=${GGUF_DIR:-/media/raid0/Models/Strata-GGUF/NemoChonk-Nano-95B-A7B-UD-Q4_K_XL}
HF_REPO=strata-engine/NemoChonk-Nano-95B-A7B-Preview-Strata
HF_REVISION=d3b310494081437ae27c6617e733d733ce43a098
GGUF_REPO=unsloth/NemoChonk-Nano-95B-A7B-Preview-GGUF
COMPACT=0; GGUF=0; VERIFY=0
for a in "$@"; do case $a in --compact) COMPACT=1;; --gguf) GGUF=1;; --verify) VERIFY=1;; *) echo "unknown option $a" >&2; exit 2;; esac; done

# name size sha256 (nemochonk_family.py FILES)
PACK_PINS="
NemoChonk-Nano-95B-A7B-Ultra.strata 50699124736 ee07f145f15acf958082bae3028c328d13b88d1acc2140597dc1cffc2c84eb1c
NemoChonk-Nano-95B-A7B-DMTP5.strata 1075544064 af6e03223b72cf7533fee38bd378751f35c94bb081b6051ea75d68ab227aa86a
NemoChonk-Nano-95B-A7B-Vision.strata 1742110720 61441ddcea8bba6e78495407f3e85ce6b2d04b9c15a16012b664d32c4b7259bf"
COMPACT_PIN="NemoChonk-Nano-95B-A7B-Compact.strata 38153666560 27d479070590101277acbeed0efdc0c525b0ee06bbc5b14d464e208560a60812"
# tokenizer/<name> (nemochonk_family.py TOKENIZER_FILES)
TOK_PINS="
tekken.json 33528416 27aeaa4a09f008272de4fb4636d39e11822ac0fe6b6c7431344a191d8f1bb70c
tokenizer.json 22176222 d1a79d6979bfe8037c6ef5cb42812ce9e0740261cdcdcd3e42e6e0d7d81547e3
chat_template.jinja 3117 e4e23e1b23855c04f60e1b70371cf91e6d1f925e7e720b816a5df4ec5bcbf093
tokenizer_config.json 237 2d171e0b4de9e8064a80bd6a4e3b50e419d32dff0bc2b1a84581bfda941e9347
generation_config.json 168 cb53cc295b30798eca63e152db641fd89ef51bc06908fb1d99327d1a90998906
config.json 3408 3fd9a94bfee93cfed66adb442b2913a5d5e63e38f86b3abd17476aa395ce4ef6
params.json 3908 71eac6d54e6636845b090254b840e7950992e0be5ff4a0fe0ef5e8fa03b4a297
preprocessor_config.json 424 68d5667bc45bbb31d39b02bd73f6a566e16876c082246c10c9dda89b66da125e"

# the pins above against the tree's (a newer tree with other pins means: update this script, do not mix files)
FAM=$R/Strata-236/terminal/strata_control/nemochonk_family.py
if [ -f "$FAM" ]; then
    printf '%s\n%s\n%s\n' "$PACK_PINS" "$COMPACT_PIN" "$TOK_PINS" | python3 -c '
import ast, sys
tree = ast.parse(open(sys.argv[1], encoding="utf-8").read())
vals = {n.targets[0].id: ast.literal_eval(n.value) for n in tree.body
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
        and n.targets[0].id in ("HF_REVISION", "FILES", "TOKENIZER_FILES")}
want = {**vals.get("FILES", {}), **vals.get("TOKENIZER_FILES", {})}
mine = {f[0]: (int(f[1]), f[2]) for f in (l.split() for l in sys.stdin) if len(f) == 3}
bad = [k for k in want if mine.get(k) != tuple(want[k])] + ([] if vals.get("HF_REVISION") == sys.argv[2] else ["HF_REVISION"])
print("pins vs " + sys.argv[1] + ": " + ("match" if not bad else "DIFFER: " + ", ".join(bad)))
sys.exit(1 if bad else 0)
' "$FAM" "$HF_REVISION" || { echo "update the pins in this script from $FAM (do not mix files of two revisions)" >&2; exit 3; }
fi

auth=(); [ -n "${HF_TOKEN:-}" ] && auth=(-H "Authorization: Bearer $HF_TOKEN")
ok_file() {  # path size sha
    [ -f "$1" ] && [ "$(stat -c %s "$1")" = "$2" ] && [ "$(nice -n 19 sha256sum "$1" | cut -d' ' -f1)" = "$3" ]
}
fetch() {  # url dest size sha
    local url=$1 dst=$2 size=$3 sha=$4
    if ok_file "$dst" "$size" "$sha"; then echo "ok    $(basename "$dst")"; return 0; fi
    if [ "$VERIFY" = 1 ]; then echo "BAD   $dst (missing, wrong size or wrong sha256)"; return 1; fi
    mkdir -p "$(dirname "$dst")"
    echo "fetch $(basename "$dst") ($((size / 1048576)) MiB)"
    # a failed transfer keeps $dst.part for the next run's resume (set -e does not act inside a function called with ||)
    nice -n 19 ionice -c3 curl -fL --retry 5 --retry-delay 10 -C - "${auth[@]}" -o "$dst.part" "$url" || { echo "FAILED download: $url (partial file kept: $dst.part)" >&2; return 1; }
    mv -f "$dst.part" "$dst"
    ok_file "$dst" "$size" "$sha" || { echo "FAILED check: $dst (size $(stat -c %s "$dst"), expected $size / $sha)" >&2; mv -f "$dst" "$dst.bad"; return 1; }
    echo "ok    $(basename "$dst")"
}
base="https://huggingface.co/$HF_REPO/resolve/$HF_REVISION"
rc=0
pins=$PACK_PINS; [ "$COMPACT" = 1 ] && pins="$pins
$COMPACT_PIN"
while read -r name size sha; do [ -n "$name" ] || continue; fetch "$base/$name" "$PACKS/$name" "$size" "$sha" || rc=1; done <<< "$pins"
while read -r name size sha; do [ -n "$name" ] || continue; fetch "$base/tokenizer/$name" "$PACKS/tokenizer/$name" "$size" "$sha" || rc=1; done <<< "$TOK_PINS"

if [ "$GGUF" = 1 ]; then
    # No pins upstream for the GGUF set: the file list comes from the HF API (AUF DER BOX PRUEFEN: shard names; nc_main's --model takes the folder).
    echo "GGUF set from $GGUF_REPO -> $GGUF_DIR (no sha256 pins: HF's own LFS sha256 is printed for a manual check)"
    mkdir -p "$GGUF_DIR"
    curl -fsL "${auth[@]}" "https://huggingface.co/api/models/$GGUF_REPO/tree/main?recursive=1" > "$GGUF_DIR/.hf-tree.json"
    python3 - "$GGUF_DIR/.hf-tree.json" > "$GGUF_DIR/.want" <<'PY'
import json, sys
for e in json.load(open(sys.argv[1])):
    p = e.get("path", "")
    if not p.endswith(".gguf"):
        continue
    if "UD-Q4_K_XL" in p or (p.split("/")[-1].startswith("mtp-") and "Q8_0" in p) or p.split("/")[-1] == "mmproj-BF16.gguf":
        lfs = e.get("lfs") or {}
        print(p, e.get("size", 0), lfs.get("oid", "-"))
PY
    cat "$GGUF_DIR/.want"
    # nc_main reads every .gguf in the model folder (nc_gguf.hpp: sorted, the first one seeds the shard set): the companions go
    # straight to companions/ (moving them after the download made every later run fetch them again)
    mkdir -p "$GGUF_DIR/companions"
    while read -r p size sha; do
        b=$(basename "$p"); dst=$GGUF_DIR/$b
        case $b in mtp-*|mmproj-*) dst=$GGUF_DIR/companions/$b ;; esac
        if [ "$sha" != "-" ]; then fetch "https://huggingface.co/$GGUF_REPO/resolve/main/$p" "$dst" "$size" "$sha" || rc=1
        elif [ -s "$dst" ]; then echo "ok    $b (no sha256 from the Hub: present, not checked)"
        elif [ "$VERIFY" = 1 ]; then echo "BAD   $dst (missing)"; rc=1
        else nice -n 19 ionice -c3 curl -fL --retry 5 -C - "${auth[@]}" -o "$dst.part" "https://huggingface.co/$GGUF_REPO/resolve/main/$p" && mv -f "$dst.part" "$dst" || rc=1; fi
    done < "$GGUF_DIR/.want"
    ls -la "$GGUF_DIR" "$GGUF_DIR/companions"
fi
df -h "$PACKS" | tail -1
exit $rc

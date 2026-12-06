#!/usr/bin/env python3
"""cmp.py LABEL_X LABEL_Y: identical count over det.jsonl requests (uid by uid) + first diverging char per differing uid."""
import json, sys, os
D = os.path.dirname(os.path.abspath(__file__))
def load(lab):
    out = {}
    for line in open(f"{D}/det.requests.jsonl"):
        r = json.loads(line)
        if r["label"] not in (f"w228-{lab}-det", f"w228-{lab}-det2"): continue
        d2 = r["label"].endswith("det2")
        for rec in r["reqs"]:
            x = dict(zip(r["fields"], rec)); x["users"] = r["users"]
            if d2: x["users"] = "16b"; x["uid"] += 70000000
            out[x["uid"]] = x
    return out
texts = {}
for line in open(f"{D}/det.texts.jsonl"):
    r = json.loads(line); texts[r["sha256"]] = r["text"]
a, b = load(sys.argv[1]), load(sys.argv[2])
common = sorted(set(a) & set(b)); same = [u for u in common if a[u]["sha256"] == b[u]["sha256"] and not a[u]["err"]]
print(f"{sys.argv[1]} vs {sys.argv[2]}: {len(same)}/{len(common)} identical", end="")
for lv in (8, 16, "16b"):
    c = [u for u in common if a[u]["users"] == lv]; print(f"  [{lv}u: {sum(1 for u in c if u in same)}/{len(c)}]", end="")
print()
for u in common:
    if u in same: continue
    ta, tb = texts.get(a[u]["sha256"], ""), texts.get(b[u]["sha256"], "")
    i = next((k for k in range(min(len(ta), len(tb))) if ta[k] != tb[k]), min(len(ta), len(tb)))
    print(f"  uid {u} ({a[u]['users']}u): first diff at char {i}/{len(ta)}: ...{ta[max(0,i-30):i]!r} | {ta[i:i+20]!r} vs {tb[i:i+20]!r}")

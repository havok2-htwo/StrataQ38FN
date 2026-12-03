import json, sys, statistics as st
D = sys.argv[1]
def q(v, p):
    v = sorted(v); return v[min(len(v)-1, int(round(p*(len(v)-1))))]
def stall(r):
    t = r["a_t_rel_b"]; bt = r["b_ttft_s"]; s = 0.0
    pts = [0.0] + [x for x in t if 0 <= x <= bt] + [bt]
    prev = None
    # gaps between consecutive A chunks overlapping [0, bt]
    times = sorted(t)
    before = [x for x in times if x < 0]
    seq = ([before[-1]] if before else []) + [x for x in times if 0 <= x <= bt]
    after = [x for x in times if x > bt]
    seq += [after[0]] if after else []
    for a, b in zip(seq, seq[1:]):
        lo, hi = max(a, 0.0), min(b, bt)
        if b - a > 0.05 and hi > lo: s += hi - lo
    return s
res = {}
for arm in ("BASE", "CANCEL", "BASE2"):
    d = json.load(open(f"{D}/{arm}/switch.json"))
    for size, s in d["sizes"].items():
        for r in s.get("reps", []):
            if not r.get("valid"): continue
            res.setdefault((arm, int(size)), []).append((stall(r), r["b_ttft_s"]))
print("size arm n | stall p50 p90 min max | B ttft p50 p90 min max")
for size in sorted({k[1] for k in res}):
    for arm in ("BASE", "CANCEL", "BASE2"):
        v = res.get((arm, size), []); a = [x[0] for x in v]; b = [x[1] for x in v]
        if v: print(f"{size//1000}K {arm:6} {len(v):2} | {q(a,.5):.3f} {q(a,.9):.3f} {min(a):.3f} {max(a):.3f} | {q(b,.5):.3f} {q(b,.9):.3f} {min(b):.3f} {max(b):.3f}")
for arm in ("BASE", "CANCEL", "BASE2"):
    a = [x[0] for k, v in res.items() if k[0] == arm and k[1] >= 64000 for x in v]
    b = [x[1] for k, v in res.items() if k[0] == arm and k[1] >= 64000 for x in v]
    print(f">=64K {arm:6} n {len(a)} stall p50/p90 {q(a,.5):.3f}/{q(a,.9):.3f}  B ttft p50/p90 {q(b,.5):.3f}/{q(b,.9):.3f}")

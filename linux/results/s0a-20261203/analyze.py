import csv, sys, statistics as st
import numpy as np
rows = []
for fn in sys.argv[1:]:
    rows += list(csv.DictReader(open(fn)))
def fit(sel, name):
    x = np.array([float(r['tokens']) for r in sel]); y = np.array([float(r['ms']) for r in sel])
    if len(x) < 3: print(name, 'n', len(x)); return
    A = np.vstack([np.ones_like(x), x/1000]).T
    c, *_ = np.linalg.lstsq(A, y, rcond=None)
    res = y - A @ c
    # robust: median ratio and quantile regression-ish via binned medians
    print(f"{name}: n={len(x)} fit ms = {c[0]:.1f} + {c[1]:.3f}*ktok; resid sd {res.std():.1f} MAD {np.median(abs(res)):.1f} p95|res| {np.percentile(abs(res),95):.1f}; tok range {x.min():.0f}-{x.max():.0f}; ms p50 {np.median(y):.1f} p95 {np.percentile(y,95):.1f} max {y.max():.1f}")
    bins = [0, 4096, 16384, 32768, 65536, 131072, 300000]
    for a, b in zip(bins, bins[1:]):
        m = (x >= a) & (x < b)
        if m.sum(): print(f"   [{a//1024}k,{b//1024}k): n={m.sum()} ms p50 {np.median(y[m]):.1f} p90 {np.percentile(y[m],90):.1f} max {y[m].max():.1f}  ms/ktok p50 {np.median(y[m]/np.maximum(x[m],1)*1000):.2f}")
    return c
groups = {}
for r in rows:
    e = r['engine']
    fam = 'p1pace' if 'p1pace' in e else ('212' if '212' in e else 'old')
    groups.setdefault((r['kind'], fam), []).append(r)
for k in sorted(groups):
    if k[0] == 'overlap': continue
    fit(groups[k], f"{k[0]}/{k[1]}")

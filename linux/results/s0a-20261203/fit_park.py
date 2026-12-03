import csv, sys, numpy as np
rows = []
for fn in sys.argv[2:]:
    rows += [r for r in csv.DictReader(open(fn)) if r['kind'] == sys.argv[1]]
def fam(e): return 'p1pace' if 'p1pace' in e else ('212' if '212' in e else 'old')
for F in ['p1pace', '212', 'old']:
    sel = [r for r in rows if fam(r['engine']) == F]
    if len(sel) < 5: continue
    q = np.array([float(r['tokens']) for r in sel]); y = np.array([float(r['ms']) for r in sel])
    k = np.floor(q / 8192)
    for name, A in [('a+b*ktok', np.vstack([np.ones_like(q), q/1000]).T),
                    ('a+c*nck', np.vstack([np.ones_like(q), k]).T),
                    ('a+c*nck+b*ktok', np.vstack([np.ones_like(q), k, q/1000]).T)]:
        c, *_ = np.linalg.lstsq(A, y, rcond=None); res = y - A @ c
        print(f"{sys.argv[1]} {F} n={len(q)} {name}: coef {np.round(c,3)} resid sd {res.std():.1f} MAD {np.median(abs(res)):.1f} p90|r| {np.percentile(abs(res),90):.1f}")
    # robust: median by nck
    for kk in sorted(set(k.astype(int)))[:30]:
        m = k == kk
        print(f"   nck={kk:2d} n={m.sum():4d} ms p10 {np.percentile(y[m],10):6.1f} p50 {np.median(y[m]):6.1f} p90 {np.percentile(y[m],90):6.1f} ; p50/nck {np.median(y[m])/max(kk,1):.1f}")

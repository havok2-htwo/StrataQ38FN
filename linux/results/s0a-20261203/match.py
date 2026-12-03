import csv, sys, numpy as np, collections
rows = list(csv.DictReader(open(sys.argv[1])))
fam = lambda e: 'p1pace' if 'p1pace' in e else ('212' if '212' in e else 'old')
pend = {}; pairs = []; gb_other = collections.defaultdict(list)
for r in rows:
    key = (r['src'], r['engine'], r['slot'])
    if r['kind'] == 'park':
        pend[key] = r
    elif r['kind'] == 'giveback':
        p = pend.get(key)
        if p and p['tokens'] == r['tokens']:
            pairs.append((p, r)); del pend[key]
        else:
            gb_other[(fam(r['engine']), r['extra'][:30])].append((float(r['tokens']), float(r['ms'])))
print('resume givebacks matched to a park:', len(pairs), 'unmatched parks:', len(pend))
for F in ['p1pace', '212', 'old']:
    sel = [(float(g['tokens']), float(g['ms']), g['extra']) for p, g in pairs if fam(p['engine']) == F]
    if not sel: continue
    q = np.array([s[0] for s in sel]); y = np.array([s[1] for s in sel])
    A = np.vstack([np.ones_like(q), q/1000]).T; c, *_ = np.linalg.lstsq(A, y, rcond=None); res = y - A @ c
    print(f"resume giveback {F}: n={len(q)} ms = {c[0]:.1f} + {c[1]:.3f}*ktok resid sd {res.std():.1f} MAD {np.median(abs(res)):.1f}; p50 {np.median(y):.1f} p90 {np.percentile(y,90):.1f} max {y.max():.1f}; whats {collections.Counter(s[2] for s in sel).most_common(3)}")
    for lo, hi in [(0,8192),(8192,16384),(16384,32768),(32768,65536),(65536,300000)]:
        m = (q>=lo)&(q<hi)
        if m.sum(): print(f"    q in [{lo},{hi}) n={m.sum()} ms p50 {np.median(y[m]):.1f} max {y[m].max():.1f}")
for k, v in sorted(gb_other.items()):
    a = np.array(v)
    if len(a) >= 5:
        A = np.vstack([np.ones(len(a)), a[:,0]/1000]).T; c, *_ = np.linalg.lstsq(A, a[:,1], rcond=None)
        print(f"other giveback {k}: n={len(a)} ms = {c[0]:.1f} + {c[1]:.3f}*ktok; p50 {np.median(a[:,1]):.1f} p90 {np.percentile(a[:,1],90):.1f}")

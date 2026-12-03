import csv, sys, numpy as np, collections
rows = list(csv.DictReader(open(sys.argv[1])))
pend = {}; d = collections.defaultdict(lambda: collections.defaultdict(list)); order = []
for r in rows:
    e = r['engine']
    if e not in order: order.append(e)
    key = (r['engine'], r['slot'])
    if r['kind'] == 'park':
        pend[key] = r; q = float(r['tokens']); n = min(q // 8192, 12)
        d[e]['park_resid'].append(float(r['ms']) - (4.5 + 62 * n))
        if r['prev_ov_drain_ms']: d[e]['drain'].append(float(r['prev_ov_drain_ms']))
    elif r['kind'] == 'giveback':
        p = pend.pop(key, None)
        if p and p['tokens'] == r['tokens']: d[e]['resume'].append(float(r['ms']))
    elif r['kind'] == 'overlap':
        d[e]['ovdrain'].append(float(r['prev_ov_drain_ms']))
for e in order:
    x = d[e]
    if not x['park_resid'] and not x['resume']: continue
    f = lambda a: f"n={len(a)} p50 {np.median(a):.1f} p90 {np.percentile(a,90):.1f}" if a else 'n=0'
    print(f"{e[:40]:40s} park-model-resid {f(x['park_resid'])} | resume gb {f(x['resume'])} | drain@yield {f(x['drain'])} | all ov drains {f(x['ovdrain'])}")

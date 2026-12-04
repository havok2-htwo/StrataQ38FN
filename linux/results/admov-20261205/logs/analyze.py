#!/usr/bin/env python3
"""admov 2026-12-05 (logs angle): fixed per-admission overhead from the production logs (perf3 + L1a runs).
Input legs_j.csv, jreq_j.csv (match.py).  Output: printed tables (-> analysis.txt) and fits.csv, tiny.csv, hourly.csv.
Robust fit: Huber IRLS (k = 1.345 * MAD scale) and L1 (median) regression via scipy linprog; intercept CI from
400 bootstrap resamples of the Huber fit (percentile 2.5 / 97.5).
"""
import sys, numpy as np, pandas as pd
from scipy.optimize import linprog

rng = np.random.default_rng(20261205)
L = pd.read_csv('legs_j.csv')
J = pd.read_csv('jreq_j.csv')

def huber(X, y, it=50):
    w = np.ones(len(y)); b = np.linalg.lstsq(X, y, rcond=None)[0]
    for _ in range(it):
        r = y - X @ b; s = np.median(np.abs(r - np.median(r))) / 0.6745 + 1e-9
        u = np.abs(r) / (1.345 * s); w = np.where(u <= 1, 1.0, 1.0 / u)
        sw = np.sqrt(w); b2 = np.linalg.lstsq(X * sw[:, None], y * sw, rcond=None)[0]
        if np.allclose(b2, b, atol=1e-6): b = b2; break
        b = b2
    return b

def l1(X, y):
    n, p = X.shape
    if n > 4000:
        idx = rng.choice(n, 4000, replace=False); X, y = X[idx], y[idx]; n = 4000
    c = np.r_[np.zeros(p), np.ones(n), np.ones(n)]
    A = np.hstack([X, np.eye(n), -np.eye(n)])
    res = linprog(c, A_eq=A, b_eq=y, bounds=[(None, None)] * p + [(0, None)] * (2 * n), method='highs')
    return res.x[:p] if res.success else np.full(p, np.nan)

def fit(df, name, terms, out, boot=400):
    if len(df) < 15:
        return
    y = df.prompt_ms.to_numpy(float)
    X = np.column_stack([np.ones(len(df))] + [df[t].to_numpy(float) / 1000.0 for t in terms])
    bh = huber(X, y); bl = l1(X, y)
    bs = []
    for _ in range(boot):
        i = rng.integers(0, len(y), len(y)); bs.append(huber(X[i], y[i], it=30))
    bs = np.array(bs)
    lo, hi = np.percentile(bs, [2.5, 97.5], axis=0)
    row = dict(cls=name, n=len(df), terms='1+' + '+'.join(t + '/1k' for t in terms),
               a_huber=bh[0], a_lo=lo[0], a_hi=hi[0], a_l1=bl[0])
    for k, t in enumerate(terms, 1):
        row[f'{t}_ms_per_k_huber'] = bh[k]; row[f'{t}_lo'] = lo[k]; row[f'{t}_hi'] = hi[k]; row[f'{t}_l1'] = bl[k]
    row['p50_prompt_ms'] = np.median(y); row['N_p50'] = df.N.median(); row['R_p50'] = df.R.median()
    out.append(row)
    s = ' '.join(f'{t}:{bh[k]:.3f}[{lo[k]:.3f},{hi[k]:.3f}] L1 {bl[k]:.3f}' for k, t in enumerate(terms, 1))
    print(f'{name:42s} n={len(df):5d}  a={bh[0]:7.1f} [{lo[0]:7.1f},{hi[0]:7.1f}] L1 {bl[0]:7.1f}  {s}')

# ---------- classes ----------
L['conc'] = np.where(L.in_flight_before.isna(), np.nan, (L.in_flight_before > 0).astype(float))
def src(r):
    if r.R == 0: return 'cold'
    if isinstance(r.restore, str) and r.restore:
        if 'fromdisk' in r.restore: return 'ssd'
        if r.restore == 'borrow': return 'borrow'
        return 'ram_' + ('live' if 'live' in r.restore else 'ckpt')
    return 'warm_slot'   # reused from the live session / a slot chain, no restore line
L['src'] = L.apply(src, axis=1)
start = L[L.cls.isin(['read'])].copy()
start['img'] = start.img.fillna(-1)

print('=== leg counts (run x cls x mode) [M] ===')
print(L.groupby(['run', 'cls', 'mode']).size().to_string())
print('\n=== start legs: mode x in-flight-before>0 (matched only) [M] ===')
print(pd.crosstab(start['mode'], start['conc']).to_string())
print('\n=== start legs by source x mode [M] ===')
print(pd.crosstab(start['src'], start['mode']).to_string())

# ---------- tiny reads ----------
print('\n=== tiny reads (N <= 64), prompt_ms (and decode_ms = first window for batch, take_ms = slot copy) [M] ===')
tiny_rows = []
for (cls, mode, srcv), g in L[(L.N <= 64)].groupby(['cls', 'mode', 'src']):
    if len(g) < 5: continue
    q = g.prompt_ms.quantile([.1, .5, .9, .99]).values
    rb = pd.cut(g.R, [-1, 0, 16384, 32768, 65536, 131072, 1e7]).value_counts().sort_index()
    row = dict(cls=cls, mode=mode, src=srcv, n=len(g), R_p50=g.R.median(), p10=q[0], p50=q[1], p90=q[2], p99=q[3],
               mean=g.prompt_ms.mean(), dec_p50=g.decode_ms.median(),
               take_p50=pd.to_numeric(g.take_ms, errors='coerce').median())
    tiny_rows.append(row)
T = pd.DataFrame(tiny_rows); print(T.round(1).to_string(index=False)); T.to_csv('tiny.csv', index=False)

print('\n=== tiny reads (N<=64) prompt_ms p50 by R bucket, per cls/mode [M] ===')
tb = L[L.N <= 64].copy(); tb['Rb'] = pd.cut(tb.R, [-1, 0, 4096, 16384, 32768, 65536, 131072, 1e7],
                                            labels=['0', '<4k', '4-16k', '16-32k', '32-64k', '64-128k', '>=128k'])
print(tb.groupby(['cls', 'mode', 'Rb'], observed=True).prompt_ms.agg(['size', 'median', lambda s: s.quantile(.9)]).round(1).to_string())

print('\n=== tiny NEW-request reads (cls read, N<=64) by concurrency (in flight before admit) [M] ===')
ts_ = start[start.N <= 64]
print(ts_.groupby(['mode', 'conc', 'src']).prompt_ms.agg(['size', 'median', lambda s: s.quantile(.9), 'mean']).round(1).to_string())

# ---------- fits ----------
print('\n=== robust fits prompt_ms = a + b*N/1k (+ c*R/1k) [M-fit]; a with 95% bootstrap CI ===')
out = []
for run in ['perf3', 'l1a', 'both']:
    S = start if run == 'both' else start[start.run == run]
    print(f'-- {run}')
    for mode in ['solo', 'batch']:
        for srcv in ['cold', 'warm_slot', 'ram_ckpt', 'ram_live', 'borrow', 'ssd']:
            g = S[(S['mode'] == mode) & (S.src == srcv)]
            terms = ['N'] if srcv == 'cold' else ['N', 'R']
            fit(g, f'{run}/{mode}/{srcv}', terms, out, boot=200 if run == 'both' else 100)
    if run == 'both':
        for mode in ['solo', 'batch']:
            for c in [0.0, 1.0]:
                g = S[(S['mode'] == mode) & (S.conc == c)]
                fit(g, f'{run}/{mode}/conc{int(c)}/all-src', ['N', 'R'], out, boot=200)
        for lo_, hi_, nm in [(0, 2048, 'N<2k'), (2048, 8192, 'N2-8k'), (8192, 32768, 'N8-32k'), (32768, 1e7, 'N>=32k')]:
            g = S[(S.N >= lo_) & (S.N < hi_)]
            fit(g, f'both/all/{nm}', ['N', 'R'], out, boot=200)
        g = L[L.cls.isin(['ra1_switch'])]; fit(g, 'both/ra1_switch(1 read)', ['R'], out, boot=200)
        g = L[L.cls.isin(['ra1_handback'])]; fit(g, 'both/ra1_handback(1 read)', ['R'], out, boot=200)
        fit(S, 'both/all start legs', ['N', 'R'], out, boot=200)
pd.DataFrame(out).to_csv('fits.csv', index=False)

# ---------- pipeline time accounting ----------
print('\n=== engine-time accounting per hour (sum over legs) [M]/[M-fit] ===')
hours = {}
for run, pid in [('perf3', 1896644), ('l1a', 2395654)]:
    jj = J[J.pid == pid]
    t0 = jj[jj.ev.isin(['admit', 'image'])].ts.min(); t1 = jj[jj.ev == 'done'].ts.max()
    hours[run] = (t1 - t0) / 3600.0
    print(f'{run}: window {pd.to_datetime(t0, unit="s", utc=True).tz_convert("Europe/Berlin")} .. '
          f'{pd.to_datetime(t1, unit="s", utc=True).tz_convert("Europe/Berlin")} = {hours[run]:.2f} h; '
          f'admits {int((jj.ev=="admit").sum())} + images {int((jj.ev=="image").sum())} = '
          f'{(jj.ev.isin(["admit","image"])).sum()/hours[run]:.1f} req/h (S0a x1 = 813/h -> x{(jj.ev.isin(["admit","image"])).sum()/hours[run]/813:.3f})')
fa = pd.DataFrame(out).set_index('cls')
for run in ['perf3', 'l1a']:
    S = L[L.run == run]; h = hours[run]
    tot = S.prompt_ms.sum() / 1000 / h
    by = S.groupby('cls').prompt_ms.sum() / 1000 / h
    dec1 = S[S['mode'] == 'batch'].decode_ms.sum() / 1000 / h
    tk = pd.to_numeric(S.take_ms, errors='coerce').sum() / 1000 / h
    gv = pd.to_numeric(S.gave_ms, errors='coerce').sum() / 1000 / h
    # fixed part of start legs: intercept from the per-(mode,src) Huber fit of 'both'
    st = S[S.cls == 'read']; fixed = 0.0; tok = 0.0
    for (mode, srcv), g in st.groupby(['mode', 'src']):
        k = f'both/{mode}/{srcv}'
        if k in fa.index:
            a = fa.loc[k, 'a_huber']; b = fa.loc[k, 'N_ms_per_k_huber']
            c = fa.loc[k, 'R_ms_per_k_huber'] if 'R_ms_per_k_huber' in fa.columns and not np.isnan(fa.loc[k, 'R_ms_per_k_huber']) else 0
            fixed += len(g) * a + c * g.R.sum() / 1000; tok += b * g.N.sum() / 1000
    print(f'{run}: prompt_ms sum {tot:.1f} s/h; by cls ' + ', '.join(f'{k} {v:.1f}' for k, v in by.items()) +
          f'; batch first windows {dec1:.1f} s/h; slot copies (takes) {tk:.1f} s/h; give-backs {gv:.1f} s/h')
    print(f'      start legs: fixed (a + c*R) {fixed/1000/h:.1f} s/h vs token part (b*N) {tok/1000/h:.1f} s/h '
          f'(fixed share {fixed/(fixed+tok)*100:.0f} %) [M-fit]')
    print(f'      per request: prompt_ms {S.prompt_ms.sum()/max(1,(S.cls=="read").sum()):.0f} ms over all legs; '
          f'ra1 legs per start leg {S.cls.str.startswith("ra1").sum()/max(1,(S.cls=="read").sum()):.2f}')

# ---------- hourly ----------
J['hour'] = pd.to_datetime(J.ts, unit='s', utc=True).dt.tz_convert('Europe/Berlin').dt.floor('h')
H = J[J.ev.isin(['admit', 'image'])].groupby('hour').size().rename('req')
H.to_csv('hourly.csv')
print('\n=== requests per hour (admit + image lines) [M] ===')
print(H.describe().round(1).to_string()); print('top hours:', H.sort_values().tail(5).to_dict())

# ---------- server side ----------
print('\n=== server-side stations [M] (journal stamps: microseconds at receipt, prints flush=True) ===')
A = J[J.ev == 'admit']
print('waited (s, 0.1 s print resolution) by kind:'); print(A.groupby('kind').waited.describe(percentiles=[.5, .9, .99]).round(2).to_string())
print('waiting>0 at admit:', (A.waiting > 0).mean().round(4), '; in_flight_before distribution:',
      A.in_flight_before.value_counts().sort_index().to_dict())
# solo single-leg requests: admit line immediately followed by its own done line (no other event between), engine
# leg solo with G == done n
rows = []
Jv = J.reset_index(drop=True)
for i in range(len(Jv) - 1):
    r = Jv.iloc[i]
    if r.ev != 'admit' or r.in_flight_before != 0 or pd.isna(r.leg):
        continue
    nx = Jv.iloc[i + 1]
    if nx.ev != 'done':
        continue
    leg = L.loc[int(r.leg)]
    if leg['mode'] != 'solo' or leg.cls != 'read':
        continue
    # the request must be one leg: the next engine leg must not be its switch re-admission
    nxt = L.loc[int(r.leg) + 1] if int(r.leg) + 1 < len(L) else None
    if nxt is not None and nxt.cls.startswith('ra1') and nxt['T'] == leg['T'] + leg['G']:
        continue
    span = nx.ts - r.ts
    eng = (leg.prompt_ms + leg.decode_ms) / 1000.0
    pre = nx.el - span - r.waited      # started -> arrived_at (+ rounding of el to whole s)
    rows.append(dict(leg=int(r.leg), N=leg.N, R=leg.R, G=leg.G, n=nx.n, span_s=span, eng_s=eng, resid_ms=(span - eng) * 1000,
                     el=nx.el, pre_s=pre, waited=r.waited))
SV = pd.DataFrame(rows); SV.to_csv('server_resid.csv', index=False)
print(f'solo one-leg requests: n={len(SV)}; G==n share {(SV.G == SV.n).mean():.2f}')
print('residual (admit line -> done line) - (engine prompt_ms + decode_ms), ms:',
      SV.resid_ms.quantile([.05, .25, .5, .75, .9, .95]).round(1).to_dict(), 'mean', round(SV.resid_ms.mean(), 1))
for lo_, hi_ in [(0, 1000), (1000, 8192), (8192, 1e9)]:
    g = SV[(SV.N >= lo_) & (SV.N < hi_)]
    if len(g): print(f'   N in [{lo_},{hi_}): n={len(g)} resid p50 {g.resid_ms.median():.1f} p90 {g.resid_ms.quantile(.9):.1f}')
for lo_, hi_ in [(0, 50), (50, 500), (500, 1e9)]:
    g = SV[(SV.G >= lo_) & (SV.G < hi_)]
    if len(g): print(f'   G in [{lo_},{hi_}): n={len(g)} resid p50 {g.resid_ms.median():.1f} p90 {g.resid_ms.quantile(.9):.1f}')
print('pre-admit (HTTP start -> arrived_at; el rounded to 1 s, so per-request +-0.5 s): mean',
      round(SV.pre_s.mean(), 3), 's, sem', round(SV.pre_s.std() / np.sqrt(len(SV)), 3), '; median', SV.pre_s.median())

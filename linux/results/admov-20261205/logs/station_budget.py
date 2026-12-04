#!/usr/bin/env python3
"""admov: per-hour budget of admission stations (engine main-thread time) for the perf3 run, per request, and the
plain linear projection to x1..x4 (x1 = 813 req/h, S0a).  [M] sums of logged ms; [M-fit] intercept splits; [I] projection."""
import pandas as pd, numpy as np
L=pd.read_csv('legs_src.csv'); J=pd.read_csv('jreq_j.csv'); G=pd.read_csv('burst_gap.csv')
H={'perf3':24.555,'l1a':2.285}
for run in ['perf3','l1a']:
    S=L[L.run==run]; h=H[run]; nreq=((J.pid==(1896644 if run=='perf3' else 2395654))&J.ev.isin(['admit','image'])).sum()
    st=S[S.cls=='read']; num=lambda c: pd.to_numeric(S[c],errors='coerce')
    cold_a = 212.0; warm_a = 330.0   # perf3 Huber intercepts after token part and restore (ckpt_fit.txt), batch
    rms=pd.to_numeric(st.restore_ms,errors='coerce').fillna(0)
    tok=0.157*st.N
    fixed_cold=np.where(st.src=='cold', st.prompt_ms-tok, 0).clip(min=0)
    fixed_warm=np.where(st.src!='cold', st.prompt_ms-tok-rms, 0).clip(min=0)
    b={
     'S5 restore (RAM ckpt/live/borrow, logged)': rms.sum(),
     'S5b SSD tier read (logged disk_ms)': pd.to_numeric(st.disk_ms,errors='coerce').fillna(0).sum(),
     'S6 token part of start reads (0.157 ms/tok)': tok.sum(),
     'S7 cold read fixed rest (prompt - token part)': fixed_cold.sum(),
     'S8 warm read fixed rest (prompt - token - restore)': fixed_warm.sum(),
     'S9 first window of batch admissions': S[(S['mode']=='batch')&(S.cls=='read')].decode_ms.sum(),
     'S10 slot copy of new batch admissions (takes)': pd.to_numeric(st.take_ms,errors='coerce').fillna(0).sum(),
     'X1 solo->batch re-admission legs (prompt+window+copy)': (S[S.cls=='ra1_switch'].prompt_ms+S[S.cls=='ra1_switch'].decode_ms+pd.to_numeric(S[S.cls=='ra1_switch'].take_ms,errors='coerce').fillna(0)).sum(),
     'X2 batch->solo give-back copies': num('gave_ms').fillna(0).sum(),
     'X3 hand-back re-admission legs (prompt)': S[S.cls=='ra1_handback'].prompt_ms.sum(),
     'X4 yield parts + resumes (prompt)': S[S.cls.isin(['yield_part','yield_resume'])].prompt_ms.sum(),
    }
    if run=='perf3': b['S3/S4 inter-admission gap (19 ms p50 x requests, burst_gap)']=G.gap_ms.median()*nreq
    tot=sum(b.values())
    print(f'== {run}: {nreq} requests in {h:.2f} h = {nreq/h:.0f}/h (x{nreq/h/813:.3f} of S0a x1)')
    for k,v in b.items(): print(f'   {k:62s} {v/1000/h:7.1f} s/h  {v/nreq:7.1f} ms/req  {v/tot*100:5.1f} %')
    print(f'   {"total":62s} {tot/1000/h:7.1f} s/h  {tot/nreq:7.1f} ms/req   busy {tot/1000/h/36:.1f} % of the hour')
    if run=='perf3':
        fixed=tot-b['S6 token part of start reads (0.157 ms/tok)']-b['X4 yield parts + resumes (prompt)']
        print(f'   non-token share {fixed/tot*100:.0f} %;  per request: fixed {fixed/nreq:.0f} ms, token {b["S6 token part of start reads (0.157 ms/tok)"]/nreq:.0f} ms')
        for K in [1,2,3,4]:
            r=813*K
            print(f'   x{K}: {r}/h -> admission main-thread time {tot/nreq*r/1000:.0f} s/h = rho_adm {tot/nreq*r/3.6e6:.2f}; fixed part {fixed/nreq*r/1000:.0f} s/h [I: today\'s per-request mix held]')

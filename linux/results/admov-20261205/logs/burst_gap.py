#!/usr/bin/env python3
"""admov: back-to-back batch admissions under a queue.  For consecutive admit lines i -> i+1 (same run) where request
i+1 waited > 0 (it queued behind i; waited has 0.1 s print resolution) and both start legs are batch admissions with no
other leg between them, gap = ts(i+1) - ts(i) - (prompt_ms_i + firstwindow_i + slotcopy_i).  ts are journal receipt
stamps of the admit lines (printed as the BGEN is sent, server.py:3164-3178).  gap = what the admission costs beyond
the engine's logged stations: engine pre-r0 (BGEN parse, drain), BADM -> server, the server's control-line hand-over."""
import pandas as pd, numpy as np
L=pd.read_csv('legs_src.csv'); J=pd.read_csv('jreq_j.csv')
A=J[J.ev=='admit'].reset_index(drop=True)
rows=[]
for k in range(len(A)-1):
    a,b=A.iloc[k],A.iloc[k+1]
    if a.pid!=b.pid or pd.isna(a.leg) or pd.isna(b.leg) or not (b.waited>0): continue
    la,lb=L.loc[int(a.leg)],L.loc[int(b.leg)]
    if la['mode']!='batch' or lb['mode']!='batch' or int(b.leg)!=int(a.leg)+1: continue
    tk=float(la.take_ms) if not pd.isna(la.take_ms) else 0
    eng=(la.prompt_ms+la.decode_ms+tk)/1000
    rows.append(dict(run=la.run,N=la.N,R=la.R,src=la.src,dt=b.ts-a.ts,eng=eng,gap_ms=(b.ts-a.ts-eng)*1000,waited_b=b.waited))
D=pd.DataFrame(rows); D.to_csv('burst_gap.csv',index=False)
print('pairs',len(D)); print(D.groupby('run').gap_ms.describe(percentiles=[.1,.25,.5,.75,.9]).round(1).to_string())
print(D.groupby(pd.cut(D.N,[0,64,512,2048,8192,1e7])).gap_ms.agg(['size','median',lambda x:x.quantile(.9)]).round(1).to_string())

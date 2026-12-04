#!/usr/bin/env python3
"""admov: does the R-dependent 'fixed' part follow the checkpoint count?  resid2 = prompt_ms - 0.157*N - restore_ms
fitted on checkpoints carried (the prompt line's 'C checkpoints') and R/1k, Huber + bootstrap CI.  perf3 start legs."""
import pandas as pd, numpy as np
rng=np.random.default_rng(1)
L=pd.read_csv('legs_src.csv'); s=L[(L.run=='perf3')&(L.cls=='read')&(L.N>64)&(L.N<8192)].copy()
s['rms']=pd.to_numeric(s.restore_ms,errors='coerce').fillna(0)
s['y']=s.prompt_ms-0.157*s.N-s.rms
def huber(X,y,it=50):
    b=np.linalg.lstsq(X,y,rcond=None)[0]
    for _ in range(it):
        r=y-X@b; sc=np.median(np.abs(r-np.median(r)))/0.6745+1e-9; u=np.abs(r)/(1.345*sc); w=np.where(u<=1,1,1/u); sw=np.sqrt(w)
        b=np.linalg.lstsq(X*sw[:,None],y*sw,rcond=None)[0]
    return b
for (mode,src),g in s.groupby(['mode','src']):
    if len(g)<30: continue
    for nm,cols in [('a+k*ck',['ckpts']),('a+m*R',['R']),('a+k*ck+m*R',['ckpts','R'])]:
        X=np.column_stack([np.ones(len(g))]+[g[c].to_numpy(float)/(1000 if c=='R' else 1) for c in cols]); y=g.y.to_numpy(float)
        b=huber(X,y); bs=np.array([huber(X[i],y[i],20) for i in [rng.integers(0,len(y),len(y)) for _ in range(150)]])
        lo,hi=np.percentile(bs,[2.5,97.5],axis=0)
        print(f'{mode:5s} {src:9s} n={len(g):4d} {nm:11s} '+'  '.join(f'{c}={b[k]:.1f}[{lo[k]:.1f},{hi[k]:.1f}]' for k,c in enumerate(['a']+cols)))

#!/usr/bin/env python3
"""admov 2026-12-05: per-source station split of perf3 start legs (prompt_ms minus token part minus logged restore)."""
import pandas as pd, numpy as np
L=pd.read_csv('legs_j.csv')
def src(r):
    if r.R == 0: return 'cold'
    if isinstance(r.restore, str) and r.restore:
        if 'fromdisk' in r.restore: return 'ssd'
        if r.restore == 'borrow': return 'borrow'
        return 'ram_' + ('live' if 'live' in r.restore else 'ckpt')
    return 'warm_slot'
L['src']=L.apply(src,axis=1)
s=L[(L.run=='perf3')&(L.cls=='read')].copy()
s['rms']=pd.to_numeric(s.restore_ms,errors='coerce').fillna(0); s['dms']=pd.to_numeric(s.disk_ms,errors='coerce').fillna(0)
s['resid']=s.prompt_ms-0.157*s.N
s['resid2']=s.resid-s.rms
s['Rb']=pd.cut(s.R,[-1,0,8192,16384,32768,65536,131072,1e7])
print('perf3 start legs, N in (64, 8192): [M]; resid = prompt_ms - 0.157*N (cold slope); resid2 = resid - logged RAM restore_ms')
g=s[(s.N>64)&(s.N<8192)]
t=g.groupby(['mode','src','Rb'],observed=True).agg(n=('N','size'),N50=('N','median'),prompt50=('prompt_ms','median'),
  restore50=('rms','median'),disk50=('dms','median'),resid50=('resid','median'),resid2_50=('resid2','median'),resid2_p90=('resid2',lambda x:x.quantile(.9)),ck=('ckpts','median'))
print(t[t.n>=8].round(0).to_string())
print('\nrestore_ms by kind (all perf3 legs) [M]')
r=L[(L.run=='perf3')&(L.restore.notna())].copy(); r['rms']=pd.to_numeric(r.restore_ms,errors='coerce')
print(r.groupby('restore').rms.describe(percentiles=[.5,.9]).round(1).to_string())
d=pd.to_numeric(L[L.run=='perf3'].disk_ms,errors='coerce').dropna(); print('ssd disk_ms (tier read, before the RAM restore)', d.describe(percentiles=[.5,.9]).round(0).to_dict())
tk=L[(L.run=='perf3')]; tk=tk.assign(t=pd.to_numeric(tk.take_ms,errors='coerce'),gv=pd.to_numeric(tk.gave_ms,errors='coerce'))
print('slot copy (takes) ms by cls:'); print(tk.groupby('cls').t.describe(percentiles=[.5,.9]).round(1).to_string())
print('give-back ms (before ra1_handback):', tk.gv.describe(percentiles=[.5,.9]).round(1).to_dict())
print('first window decode_ms of batch admissions:'); print(tk[tk['mode']=='batch'].groupby('cls').decode_ms.describe(percentiles=[.5,.9]).round(1).to_string())
ov=tk.assign(o=pd.to_numeric(tk.ovl_ms,errors='coerce'),dr=pd.to_numeric(tk.ovl_drain,errors='coerce'),rw=pd.to_numeric(tk.ovl_rows,errors='coerce'))
ov=ov[ov.o.notna()]; print('overlapped reads (>=8192, beside decode):', len(ov), 'drain ms', ov.dr.describe(percentiles=[.5,.9]).round(1).to_dict(), 'rows decoded meanwhile per s', (ov.rw/ov.o*1000).describe(percentiles=[.5,.9]).round(1).to_dict())
L.to_csv('legs_src.csv',index=False)

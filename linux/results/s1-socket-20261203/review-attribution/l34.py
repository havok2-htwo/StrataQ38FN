import pandas as pd, numpy as np
p=pd.read_pickle('/tmp/claude-1000/-media-raid0-StrataQ38FN/df6f912b-85ff-4ff0-b40e-51d7d6e125ed/scratchpad/p.pkl')
d=p[(p.day=='2026-12-02')&(p.era=='8b46bbdf')].copy()
d['tk']=pd.to_numeric(d.takes_ms,errors='coerce')
g=d[d.giveback_ms>0].copy(); g['what']=g.giveback_what.str.replace(r'\d+','N',regex=True)
for w,s in g.groupby('what'):
    sm=s[s.giveback_tokens<16384]
    print(w[:55],'n',len(s),'<16k n',len(sm),'p50',round(sm.giveback_ms.median(),1) if len(sm) else None)
# L4 proper population
a=d[d.giveback_what.fillna('').str.contains('all it holds')&d.tk.notna()]
same=a[a.takes_slot.astype(str)==a.giveback_what.astype(str)]  # placeholder
print('L4 same-request takes after all-holds gb',len(a),'takes sum s',round(a.tk.sum()/1000),'0.75ms/ktok*reused s',round((0.75*a.reused/1000).sum()/1000))
sw=d[(d.new==1)&(d.prev_kind=='solo')]
print('switch BGEN takes n',sw.tk.notna().sum(),'sum s',round(sw.tk.sum()/1000),'p50',sw.tk.median())
# L3 base includes L5 types
print('L3 base 8897 includes L5 types n',g.what.str.contains('turn checkpoint|chain').sum())

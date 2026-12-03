import pandas as pd, numpy as np
p=pd.read_pickle('/tmp/claude-1000/-media-raid0-StrataQ38FN/df6f912b-85ff-4ff0-b40e-51d7d6e125ed/scratchpad/p.pkl')
p['ep']=pd.to_datetime(p.ts).astype('int64')//10**9
p['prev_ep']=p.ep.shift(1); p['prev_pm']=p.prompt_ms.shift(1); p['prev_dm']=p.decode_ms.shift(1); p['prev_src']=p.ts_src.shift(1)
p['gap']=p.ep-(p.prev_ep+(p.prev_pm+p.prev_dm)/1000)
e=p[(p.era=='8b46bbdf')&(p.cancelled==0)]
o=e[(e.new>=65)&(e.new<=2048)&(e.prev_kind=='solo')]
print('65-2048 after solo, all 8b era: n',len(o), 'sources',o.source.value_counts().to_dict())
both=o[(o.ts_src=='admit')&(o.prev_src=='admit')]
both=both.assign(gb=pd.cut(both.gap,[-1e9,1,3,10,60,1e9]))
for g,s in both.groupby('gb',observed=True):
    b=np.polyfit(s.ckpts,s.unlogged_ms,1)[0]
    print(g,len(s),'slope',round(b,1),'p50unl',s.unlogged_ms.median(),'park_ms p50',s.park_ms.median())
for src in ['live','ram','slot','cold']:
    s=o[o.source==src]
    if len(s)<50: continue
    s12=s[s.ckpts==12]
    print(src,len(s),'slope all',round(np.polyfit(s.ckpts,s.unlogged_ms,1)[0],1),
          '| ckpts==12 n',len(s12),'unl p50 by reused<100k/100-160k/>160k',
          [s12[(s12.reused>=a)&(s12.reused<b)].unlogged_ms.median() for a,b in [(0,1e5),(1e5,1.6e5),(1.6e5,1e7)]])
# multivariate fit for live 65-512 after solo: unl ~ new + reused + ckpts
for lo,hi in [(65,512),(513,2048)]:
  for pk in ['solo','batch']:
    s=e[(e.new>=lo)&(e.new<=hi)&(e.prev_kind==pk)&(e.source.isin(['live','ram','slot']))]
    A=np.vstack([np.ones(len(s)),s.new/1000,s.reused/1000,s.ckpts]).T
    c,*_=np.linalg.lstsq(A,s.unlogged_ms.values,rcond=None)
    print(lo,hi,pk,len(s),'unl = %.0f + %.0f*newk + %.2f*reusedk + %.1f*ckpts'%tuple(c))

import pandas as pd, numpy as np
p=pd.read_pickle('/tmp/claude-1000/-media-raid0-StrataQ38FN/df6f912b-85ff-4ff0-b40e-51d7d6e125ed/scratchpad/p.pkl')
p['prev_ck']=p.ckpts.shift(1)
for name,d in [('8b era',p[(p.era=='8b46bbdf')&(p.cancelled==0)]),('12-02',p[(p.day=='2026-12-02')&(p.era=='8b46bbdf')])]:
  print('==',name)
  for cs in [True,False]:
    for src in ['slot','ram','cold','live']:
        s=d[(d.prev_kind=='batch')&(d.chain_settle.notna()==cs)&(d.source==src)&(d.new<=8192)&(d.ovl_ms==0)]
        if len(s)<200: continue
        A=np.vstack([np.ones(len(s)),s.new/1000,s.reused/1000,s.ckpts,s.prev_ck]).T
        c,*_=np.linalg.lstsq(A,s.unlogged_ms.values,rcond=None)
        print(f'chain_settle={cs} src={src} n={len(s)} unl = {c[0]:.0f} + {c[1]:.0f}*newk + {c[2]:.2f}*reusedk + {c[3]:.1f}*ckpts + {c[4]:.1f}*prev_ckpts')
  s=d[(d.prev_kind=='batch')&(d.chain_settle.notna())]
  print('after-batch settle rows',len(s),'sum 10*prev_ck s',round(10*s.prev_ck.sum()/1000))

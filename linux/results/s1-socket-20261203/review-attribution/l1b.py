import pandas as pd, numpy as np
p=pd.read_pickle('/tmp/claude-1000/-media-raid0-StrataQ38FN/df6f912b-85ff-4ff0-b40e-51d7d6e125ed/scratchpad/p.pkl')
p['ep']=pd.to_datetime(p.ts).astype('int64')//10**9
p['gap']=p.ep-(p.ep.shift(1)+(p.prompt_ms.shift(1)+p.decode_ms.shift(1))/1000)
p['prev_src']=p.ts_src.shift(1); p['prev_ck']=p.ckpts.shift(1)
d=p[(p.day=='2026-12-02')&(p.era=='8b46bbdf')]
oth=d[(d.prev_kind=='solo')&(d.new!=1)]
print('other after solo by source',oth.source.value_counts().to_dict())
print('park_ms>0 share by source',oth.groupby('source').park_ms.apply(lambda v:(v>0).mean()).round(2).to_dict())
print('park_ms p50 where >0 by source',oth[oth.park_ms>0].groupby('source').park_ms.median().to_dict())
lv=oth[oth.source=='live']
print('live other after solo',len(lv),'13*ckpts s',round(13*lv.ckpts.sum()/1000))
# era-wide: live 65-2048 after solo, excess unlogged gap<=1 vs gap>3 within ckpt==12 and new bucket
e=p[(p.era=='8b46bbdf')&(p.cancelled==0)&(p.source=='live')&(p.prev_kind=='solo')&(p.new>=2)&(p.ts_src=='admit')&(p.prev_src=='admit')]
e=e.assign(nb=pd.cut(e.new,[1,64,512,2048,8192]),fast=e.gap<=1,slow=e.gap>3)
t=e[e.ckpts==12].groupby(['nb']).apply(lambda s: pd.Series({'n_fast':s.fast.sum(),'fast':s[s.fast].unlogged_ms.median(),'n_slow':s.slow.sum(),'slow':s[s.slow].unlogged_ms.median()}))
print(t.to_string())
# due=true parks after solo: capture_ms vs prev ckpts
pk=p[(p.era=='8b46bbdf')&(p.park_capture_ms>0)&(p.prev_kind=='solo')]
A=np.vstack([np.ones(len(pk)),pk.prev_ck,pk.n.shift(0)*0+pk['prev_n']/1000]).T
c,*_=np.linalg.lstsq(A,pk.park_capture_ms.values,rcond=None)
print('due=true capture_ms fit n=%d: %.0f + %.1f*prev_ckpts + %.2f*prev_ktok'%(len(pk),*c))
print(pk.groupby('prev_ck').park_capture_ms.median().to_dict())
print('wait_ms p50/p90',pk.park_wait_ms.median(),pk.park_wait_ms.quantile(.9))

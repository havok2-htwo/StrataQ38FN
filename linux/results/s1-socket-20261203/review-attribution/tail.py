import pandas as pd, numpy as np
p=pd.read_pickle('/tmp/claude-1000/-media-raid0-StrataQ38FN/df6f912b-85ff-4ff0-b40e-51d7d6e125ed/scratchpad/p.pkl')
p['prev_ck']=p.ckpts.shift(1); p['prev_new']=p.new.shift(1)
d=p[(p.day=='2026-12-02')&(p.era=='8b46bbdf')]
b=d[(d.prev_kind=='batch')&(d.chain_settle.notna())]
print('rows after a batch admission whose slot parks (chain_settle set):',len(b))
print(' unlogged>200ms:',(b.unlogged_ms>200).sum())
n1=d[(d.new==1)&(d.prev_kind=='batch')]
print('1tok after batch: n',len(n1),'unl p50/p90/p95',n1.unlogged_ms.quantile([.5,.9,.95]).round().tolist(),'sum(unl-20)>0 s',round((n1.unlogged_ms-20).clip(lower=0).sum()/1000),'n>200',(n1.unlogged_ms>200).sum())
print(n1.assign(pc=n1.prev_ck).groupby('pc').unlogged_ms.agg(['size','median',lambda x:x.quantile(.9)]).to_string())
# switch BGEN: unlogged vs ckpts on 12-02
sw=d[(d.new==1)&(d.prev_kind=='solo')]
print(sw.groupby('ckpts').unlogged_ms.agg(['size','median']).T.to_string())

import pandas as pd, numpy as np
p=pd.read_pickle('/tmp/claude-1000/-media-raid0-StrataQ38FN/df6f912b-85ff-4ff0-b40e-51d7d6e125ed/scratchpad/p.pkl')
e=p[(p.era=='8b46bbdf')&(p.cancelled==0)]
sw=e[(e.new==1)&(e.prev_kind=='solo')&(e.source=='live')]
print('1-token live after solo, by ckpts (all 8b era): n, p50 unlogged, p50 reused')
print(sw.groupby('ckpts').agg(n=('unlogged_ms','size'),unl=('unlogged_ms','median'),reused=('reused','median')).to_string())
s12=sw[sw.ckpts==12]
print('ckpts==12 by reused bucket')
s12=s12.assign(rb=pd.cut(s12.reused,[0,110e3,130e3,160e3,200e3,300e3]))
print(s12.groupby('rb',observed=True).agg(n=('unlogged_ms','size'),unl=('unlogged_ms','median'),p90=('unlogged_ms',lambda x:x.quantile(.9))).to_string())
# prev gen effect
s12=s12.assign(pg=pd.cut(s12.prev_gen,[-1,0,1,8,64,512,1e6]))
print(s12.groupby('pg',observed=True).agg(n=('unlogged_ms','size'),unl=('unlogged_ms','median')).to_string())
print('prev cancelled share', sw.prev_canc.mean())
# prev solo was same conversation?  prev_n + gen ~ n-1?
d=(sw.n - (sw.prev_n+sw.prev_gen))
print('n - (prev_n+prev_gen) distribution', d.describe().to_string())

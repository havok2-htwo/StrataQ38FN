import pandas as pd, numpy as np
p=pd.read_pickle('/tmp/claude-1000/-media-raid0-StrataQ38FN/df6f912b-85ff-4ff0-b40e-51d7d6e125ed/scratchpad/p.pkl')
p['prev_ck']=p.ckpts.shift(1)
q=p[p.era=='p1pace']
print('p1pace prod rows',len(q),'last line',q.line.max(), 'ts range',q.ts.min(),q.ts.max())
n1=q[q.new==1]
print('1-tok',len(n1),'by prev kind',n1.prev_kind.value_counts().to_dict())
sw=n1[n1.prev_kind=='solo']; print('switch BGEN unl by ckpts',sw.groupby('ckpts').unlogged_ms.median().to_dict())
d=p[(p.day=='2026-12-02')&(p.era=='8b46bbdf')]
print('12-02 share of 1-tok rows',round((d.new==1).mean(),3),'p1pace share',round((q.new==1).mean(),3))
# hour-of-day load: 12-02 switch share per hour
d=d.assign(h=d.ts.str[11:13])
print(d.groupby('h').apply(lambda s: pd.Series({'n':len(s),'sw':((s.new==1)&(s.prev_kind=='solo')).sum()})).T.to_string())

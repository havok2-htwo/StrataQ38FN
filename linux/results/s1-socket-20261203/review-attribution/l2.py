import pandas as pd, numpy as np
p=pd.read_pickle('/tmp/claude-1000/-media-raid0-StrataQ38FN/df6f912b-85ff-4ff0-b40e-51d7d6e125ed/scratchpad/p.pkl')
d=p[(p.day=='2026-12-02')&(p.era=='8b46bbdf')]
n1=d[d.new==1]
tk=pd.to_numeric(n1.takes_ms,errors='coerce').fillna(0)
print('7488 rows: prompt',round(n1.prompt_ms.sum()/1000),'of which giveback',round(n1.giveback_ms.sum()/1000),'restore',round(n1.restore_ms.sum()/1000),'park',round(n1.park_ms.sum()/1000),'unl',round(n1.unlogged_ms.sum()/1000),'takes',round(tk.sum()/1000))
print('check prompt>=giveback share', (n1.prompt_ms>=n1.giveback_ms).mean())
print('correct total prompt+takes',round((n1.prompt_ms.sum()+tk.sum())/1000))
# overlap of L2 with L3/L4/L5
g=n1[n1.giveback_ms>0]
print('1-tok give-backs',len(g),'sum',round(g.giveback_ms.sum()/1000),'types',g.giveback_what.str.replace(r'\d+','N',regex=True).value_counts().to_dict())
print('1-tok takes n',(tk>0).sum())

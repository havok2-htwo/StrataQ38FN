import pandas as pd, numpy as np
p=pd.read_pickle('/tmp/claude-1000/-media-raid0-StrataQ38FN/df6f912b-85ff-4ff0-b40e-51d7d6e125ed/scratchpad/p.pkl')
p['prev_ckpts']=p.ckpts.shift(1)
d=p[(p.day=='2026-12-02')&(p.era=='8b46bbdf')].copy()
d['takes']=pd.to_numeric(d.takes_ms,errors='coerce').fillna(0)
cs=d.chain_settle.notna()&(d.chain_settle.astype(str)!='')&(d.chain_settle.astype(str)!='nan')
def pop(r):
    pass
conds=[
 ('P1 1-Tok nach Solo (Switch solo->batch)', (d.new==1)&(d.prev_kind=='solo')),
 ('P2 1-Tok nach Batch (batch->solo)', (d.new==1)&(d.prev_kind=='batch')),
 ('P3 live, >1 neu, nach Solo', (d.new>1)&(d.prev_kind=='solo')&(d.source=='live')),
 ('P4 nicht-live nach Solo (due park)', (d.new>1)&(d.prev_kind=='solo')&(d.source!='live')),
 ('P5 nach Batch mit Settle', (d.new>1)&(d.prev_kind=='batch')&cs),
 ('P6 nach Batch ohne Settle', (d.new>1)&(d.prev_kind=='batch')&~cs),
]
used=pd.Series(False,index=d.index)
tot=d.prompt_ms.sum()/1000
print('rows',len(d),'sum prompt s',round(tot),'takes s',round(d.takes.sum()/1000))
for name,c in conds:
    c=c&~used; used|=c; x=d[c]
    print(f"{name}|{len(x)}|{x.prompt_ms.sum()/1000:.0f}|{x.giveback_ms.sum()/1000:.0f}|{x.restore_ms.sum()/1000:.0f}|{x.park_ms.sum()/1000:.0f}|{x.unlogged_ms.sum()/1000:.0f}|{x.takes.sum()/1000:.0f}|{x.unlogged_ms.median():.0f}|{x.prev_ckpts.median() if len(x) else 0}")
x=d[~used]; print('rest',len(x),round(x.prompt_ms.sum()/1000))

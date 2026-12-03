import pandas as pd, numpy as np
p=pd.read_pickle('/tmp/claude-1000/-media-raid0-StrataQ38FN/df6f912b-85ff-4ff0-b40e-51d7d6e125ed/scratchpad/p.pkl')
p['ep']=pd.to_datetime(p.ts).astype('int64')//10**9
p['gap']=p.ep-(p.ep.shift(1)+(p.prompt_ms.shift(1)+p.decode_ms.shift(1))/1000)
p['prev_src']=p.ts_src.shift(1)
d=p[(p.day=='2026-12-02')&(p.era=='8b46bbdf')]
print('12-02 all rows',len(d),'clean',(d.cancelled==0).sum(),'ts_src',d.ts_src.value_counts().to_dict())
for name,x in [('all',d),('clean',d[d.cancelled==0])]:
    print(name,'sum prompt s',round(x.prompt_ms.sum()/1000),'gb',round(x.giveback_ms.sum()/1000),'n gb',(x.giveback_ms>0).sum(),'restore',round(x.restore_ms.sum()/1000),'n',(x.restore_ms>0).sum(),'park',round(x.park_ms.sum()/1000),'takes',round(pd.to_numeric(x.takes_ms,errors='coerce').sum()/1000),'n takes',x.takes_ms.notna().sum(),'unl',round(x.unlogged_ms.sum()/1000))
x=d
sw=x[(x.new==1)&(x.prev_kind=='solo')]
print('1-tok after solo',len(sw),'src',sw.source.value_counts().to_dict(),'kind',sw.kind.value_counts().to_dict(),'unl p50',sw.unlogged_ms.median(),'sum(unl-20)',round((sw.unlogged_ms-20).sum()/1000))
bs=x[(x.new==1)&(x.prev_kind=='batch')]
print('1-tok after batch',len(bs),'src',bs.source.value_counts().to_dict(),'kind',bs.kind.value_counts().to_dict(),'unl p50',bs.unlogged_ms.median(),'gb p50',bs.giveback_ms.median())
n1=x[x.new==1]
print('1-tok total',len(n1),'prompt s',round(n1.prompt_ms.sum()/1000),'gb s',round(n1.giveback_ms.sum()/1000),'takes s',round(pd.to_numeric(n1.takes_ms,errors='coerce').sum()/1000))
oth=x[(x.prev_kind=='solo')&~((x.new==1))]
print('other after solo',len(oth),'sum 13*ckpts s',round(13*oth.ckpts.sum()/1000))
gk=oth[(oth.ts_src=='admit')&(oth.prev_src=='admit')]
print(' of those with admit ts both',len(gk),'gap<=1',(gk.gap<=1).sum(),'gap>1',(gk.gap>1).sum())
# give-back kinds
g=x[x.giveback_ms>0].copy()
g['what']=g.giveback_what.str.replace(r'\d+','N',regex=True)
t=g.groupby('what').agg(n=('giveback_ms','size'),p50=('giveback_ms','median'),s=('giveback_ms','sum'),takes=('takes_ms',lambda v:v.notna().sum()),kind_solo=('kind',lambda v:(v=='solo').sum()))
t['s']=(t.s/1000).round(); print(t.sort_values('n',ascending=False).to_string())
# give-back at small context
sm=g[g.giveback_tokens<8192]; print('gb <8k n',len(sm),'p50',sm.giveback_ms.median())
# fit per kind
for w,s in g.groupby('what'):
    if len(s)<100: continue
    c=np.polyfit(s.giveback_tokens/1000,s.giveback_ms,1); print('fit',w[:60],len(s),'a=%.0f b=%.2f'%(c[1],c[0]))
# L4 population
allh=g[g.giveback_what.str.contains('all it holds')]
print('all-it-holds gb',len(allh),'with takes',allh.takes_ms.notna().sum(),'takes p50 on those',pd.to_numeric(allh.takes_ms).median())

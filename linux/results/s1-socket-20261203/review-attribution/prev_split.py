import pandas as pd, numpy as np, sys
R='/media/raid0/StrataQ38FN/linux/results/s1-socket-20261203/requests.csv'
d=pd.read_csv(R,low_memory=False)
p=d[d.src=='prod'].copy().reset_index(drop=True)
p['prev_kind']=p.kind.shift(1); p['prev_n']=p.n.shift(1); p['prev_gen']=p.gen.shift(1)
p['prev_line']=p.line.shift(1); p['prev_engine']=p.engine.shift(1)
p['day']=p.ts.str[:10]
p['prev_canc']=p.cancelled.shift(1)
p.to_pickle('/tmp/claude-1000/-media-raid0-StrataQ38FN/df6f912b-85ff-4ff0-b40e-51d7d6e125ed/scratchpad/p.pkl')
def sub(x,name):
    print('==',name,len(x))
    for nl,lo,hi in [('1',1,1),('65-512',65,512),('513-2048',513,2048)]:
        for pk in ['solo','batch']:
            s=x[(x.new>=lo)&(x.new<=hi)&(x.prev_kind==pk)]
            if len(s)<5: continue
            b=np.polyfit(s.ckpts,s.unlogged_ms,1)[0] if s.ckpts.nunique()>1 else float('nan')
            print(f'{nl:9s} prev={pk:5s} n={len(s):6d} slope={b:6.1f} p50unl={s.unlogged_ms.median():6.0f} ckpt_p50={s.ckpts.median():4.0f} reused_p50={s.reused.median():7.0f} src={s.source.value_counts().to_dict()} kind={s.kind.value_counts().to_dict()}')
era8=p[p.era=='8b46bbdf']
w=era8[(era8.ts>='2026-11-26')&(era8.cancelled==0)]
sub(era8,'8b era all rows')
sub(w,'8b week clean all sources')
sub(w[w.source=='live'],'8b week clean live')
sub(era8[era8.source=='live'],'8b era live all')

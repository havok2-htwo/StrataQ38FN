import pandas as pd, numpy as np, subprocess
p=pd.read_pickle('/tmp/claude-1000/-media-raid0-StrataQ38FN/df6f912b-85ff-4ff0-b40e-51d7d6e125ed/scratchpad/p.pkl')
d=p[(p.day=='2026-12-02')&(p.era=='8b46bbdf')]
rng=np.random.default_rng(20261203)
groups=[('switch BGEN 1tok after solo',(d.new==1)&(d.prev_kind=='solo'),8),
        ('batch->solo 1tok',(d.new==1)&(d.prev_kind=='batch'),6),
        ('slot BGEN with takes',(d.source=='slot')&(d.kind=='batch')&(d.new>1),6),
        ('ram restore',(d.source=='ram'),4),
        ('live after solo new>1',(d.source=='live')&(d.prev_kind=='solo')&(d.new>1),3),
        ('cold/ckpt giveback',d.giveback_what.fillna('').str.contains('turn checkpoint|chain'),3)]
L='/media/raid0/StrataQ38FN/Strata/strata-unsloth-ud-iq4_xs.log'
out=open('sample30.txt','w'); rows=[]
for name,m,k in groups:
    s=d[m]; idx=rng.choice(len(s),k,replace=False)
    for i in idx:
        r=s.iloc[i]; rows.append((name,r))
cols=['line','prev_line','n','reused','new','prompt_ms','kind','source','ckpts','park_ms','slotpark_ms','giveback_ms','giveback_what','restore_ms','takes_ms','takes_park_ms','unlogged_ms','chain_settle','prev_kind','prev_n','prev_gen']
for j,(name,r) in enumerate(rows):
    a,b=int(r.prev_line),int(r.line)
    txt=subprocess.run(['sed','-n',f'{a},{b}p',L],capture_output=True,text=True).stdout.splitlines()
    out.write(f'\n=== #{j+1} {name}\nCSV: '+' '.join(f'{c}={r[c]}' for c in cols)+'\n')
    for q,t in enumerate(txt):
        if 'KV prefetch' in t or 'resident RAM' in t or 'expert tiers' in t or 'file tier I/O' in t: continue
        out.write(f'{a+q}: {t[:300]}\n')
out.close()

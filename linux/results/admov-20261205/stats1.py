import re,sys,statistics as st
f=sys.argv[1]
pats={'settle':r'settle_wait_ms=([\d.]+) age_ms=([\d.]+)','copied':r'takes (\d+) tokens \(copied in ([\d.]+) ms','restored':r'restored (\d+) of (\d+) tokens \((\w+)\) in ([\d.]+) ms','borrowed':r'borrowed (\d+) of .* in ([\d.]+) ms','gaveback':r'gave back (\d+) tokens .* in ([\d.]+) ms','parked':r'parked (\d+) tokens in ([\d.]+) ms.*capture_ms=([\d.]+) wait_ms=([\d.]+)','prompt':r'prompt (\d+) tokens = (\d+) reused \+ (\d+) read in (\d+) ms','capstop':r'cancel_wait_ms=([\d.]+)','olap':r'overlapped read of (\d+) tokens in (\d+) ms \(drain ([\d.]+) ms'}
d={k:[] for k in pats}
for line in open(f,errors='replace'):
    for k,p in pats.items():
        m=re.search(p,line)
        if m: d[k].append(m.groups())
def q(v):
    v=sorted(v); n=len(v)
    return f"n={n} p10={v[n//10]:.1f} p50={v[n//2]:.1f} p90={v[min(n-1,9*n//10)]:.1f} mean={sum(v)/n:.1f}" if n else "n=0"
print('settle_wait_ms',q([float(a) for a,b in d['settle']]))
print('settle age_ms',q([float(b) for a,b in d['settle']]))
print('copied ms',q([float(b) for a,b in d['copied']]))
print('copied ms <=4k tok',q([float(b) for a,b in d['copied'] if int(a)<=4096]))
print('copied ms >32k tok',q([float(b) for a,b in d['copied'] if int(a)>32768]))
print('restored ms',q([float(x[3]) for x in d['restored']]))
print('restored ms <8k',q([float(x[3]) for x in d['restored'] if int(x[0])<8192]))
print('borrowed ms',q([float(x[1]) for x in d['borrowed']]))
print('gaveback ms',q([float(x[1]) for x in d['gaveback']]))
print('park sync ms',q([float(x[1]) for x in d['parked']]))
print('park wait_ms',q([float(x[3]) for x in d['parked']]))
print('capstop cancel_wait',q([float(x[0]) for x in d['capstop']]))
pr=[(int(a),int(b),int(c),int(e)) for a,b,c,e in d['prompt']]
for lo,hi in [(1,16),(17,64),(65,256),(257,1024),(1025,4096)]:
    print(f'prompt_ms read {lo}-{hi}',q([x[3] for x in pr if lo<=x[2]<=hi]))
print('olap',d['olap'][:5])

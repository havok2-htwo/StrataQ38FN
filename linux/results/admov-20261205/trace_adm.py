import re,sys
import statistics as st
rx=re.compile(r'admission of slot (\d+): drain ([\d.]+), prompt ([\d.]+) \(read ([\d.]+), windows ([\d.]+), (\d+) checkpoint\(s\) ([\d.]+) = sync ([\d.]+) \+ save ([\d.]+) \+ evict ([\d.]+), rest (-?[\d.]+)\), first window ([\d.]+), slot copy ([\d.]+), slot freed ([\d.]+), checkpoint copy ([\d.]+)')
pp=re.compile(r'prompt (\d+) tokens = (\d+) reused \+ (\d+) read in (\d+) ms')
rows=[];last=None
for f in sys.argv[1:]:
  for line in open(f,errors='replace'):
    m=rx.search(line)
    if m: rows.append([float(x) for x in m.groups()])
names='slot drain prompt read windows nck ck sync save evict rest firstwin slotcopy slotfreed ckcopy'.split()
print('n',len(rows))
for i,nm in enumerate(names):
  if i==0: continue
  v=sorted(r[i] for r in rows); n=len(v)
  if n: print(f'{nm:10s} p10 {v[n//10]:8.1f} p50 {v[n//2]:8.1f} p90 {v[9*n//10]:8.1f} mean {sum(v)/n:8.1f}')

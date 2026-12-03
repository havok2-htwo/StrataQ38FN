#!/usr/bin/env python3
"""Fit per-admission read wall time from engine 'strata serve: prompt ...' lines (prod 8b46bbdf, 11-09..12-02).
usage: fit_serve.py serve-lines.txt"""
import re, sys, statistics as st
R = re.compile(r'prompt (\d+) tokens = (\d+) reused \+ (\d+) read in (\d+) ms .*?, (\d+) generated in (\d+) ms')
rows = []
for s in open(sys.argv[1], errors='replace'):
    m = R.search(s)
    if m: rows.append(tuple(int(x) for x in m.groups()))
print('n', len(rows))
def q(v, p): v = sorted(v); return v[min(len(v)-1, int(p*len(v)))]
nb = [(0,64),(64,512),(512,2048),(2048,8192),(8192,16384),(16384,32768),(32768,65536),(65536,131072),(131072,300000)]
rb = [(0,1),(1,16384),(16384,65536),(65536,131072),(131072,300000)]
print('read-N bin | reused bin | n | ms p50 | ms p90 | (ms - 0)/N p50 tok/s')
for a,b in nb:
    for c,d in rb:
        v = [(r[3], r[2]) for r in rows if a <= r[2] < b and c <= r[1] < d]
        if len(v) < 20: continue
        ms = [x[0] for x in v]
        rate = [x[1]/x[0]*1000 for x in v if x[0] > 0]
        print(f'{a}-{b} | {c}-{d} | {len(v)} | {q(ms,.5)} | {q(ms,.9)} | {q(rate,.5):.0f}')
# marginal rate: for N>=8192, slope (ms - base)/N with base from small reads at same reused
gen = [r[4] for r in rows]
print('generated per line p50/p90', q(gen,.5), q(gen,.9), 'share gen==1', sum(1 for g in gen if g == 1)/len(gen))

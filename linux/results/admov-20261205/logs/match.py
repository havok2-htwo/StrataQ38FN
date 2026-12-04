#!/usr/bin/env python3
"""admov 2026-12-05: join engine legs (legs.csv) to server requests (jreq.csv).

Request start legs (cls == 'read', not the resume of a yielded read) are matched to the admit / image line with the
same prompt length T == total, in order, per run (pid -> run by time).  Solo legs print at their END (generate.cpp:
24376 runs after decode for the solo path), batch legs at admission (after the first window + slot copy), so the
engine order is not the admit order; matching is by T within a window of +-60 legs around the expected position.
Then, for each request, the done line is found by walking forward: the first done line after the admit whose n
equals the summed G of the legs of that request is not knowable without ids, so the done line is NOT matched here;
the server-side residual is measured only for solo requests that ran in one leg (in flight 0 before admit and the
next event in the journal is their own done line) - see analyze.py.
Output: legs_j.csv = legs.csv + ts_admit, in_flight_before, waited, est_new, kind, img, req_id.
"""
import csv, sys
from collections import defaultdict, deque

legs = list(csv.DictReader(open(sys.argv[1])))
jr = list(csv.DictReader(open(sys.argv[2])))
PIDRUN = {'1896644': 'perf3', '2395654': 'l1a'}

# yield resumes: a 'read' leg with the same T as an earlier yield_part leg (same run) that is not yet resumed
open_y = defaultdict(int)
for L in legs:
    key = (L['run'], L['T'])
    if L['cls'] == 'yield_part':
        open_y[key] += 1
    elif L['cls'] == 'read' and open_y[key] > 0 and int(L['R']) > 0:
        L['cls'] = 'yield_resume'; open_y[key] -= 1

starts = defaultdict(lambda: defaultdict(deque))   # run -> T -> leg indices
for i, L in enumerate(legs):
    if L['cls'] in ('read', 'ra1_other') or L['cls'] == 'yield_part':
        # a yielded read's first part is the request's first leg too
        starts[L['run']][L['T']].append(i)
matched = 0; miss = 0
for j, r in enumerate(jr):
    if r['ev'] not in ('admit', 'image'):
        continue
    run = PIDRUN.get(r['pid'])
    q = starts[run].get(r['total'])
    if not q:
        miss += 1; r['leg'] = ''; continue
    i = q.popleft(); matched += 1
    r['leg'] = i
    L = legs[i]
    L['req'] = j; L['ts_admit'] = r['ts']; L['in_flight_before'] = r['in_flight_before']
    L['waited'] = r['waited']; L['est_new'] = r['est_new']; L['kind'] = r['kind']; L['img'] = int(r['ev'] == 'image')
    L['waiting'] = r['waiting']
print('matched', matched, 'unmatched admits/images', miss)
um = sum(1 for L in legs if L['cls'] in ('read', 'yield_part') and 'req' not in L)
print('start legs without an admit line', um)
fields = list(legs[0].keys()) + ['req', 'ts_admit', 'in_flight_before', 'waited', 'est_new', 'kind', 'img', 'waiting']
fields = list(dict.fromkeys(fields))
with open(sys.argv[3], 'w', newline='') as f:
    w = csv.DictWriter(f, fieldnames=fields, restval='')
    w.writeheader(); w.writerows(legs)
with open(sys.argv[4], 'w', newline='') as f:
    w = csv.DictWriter(f, fieldnames=list(jr[0].keys()) + ['leg'], restval='')
    w.writeheader(); w.writerows(jr)

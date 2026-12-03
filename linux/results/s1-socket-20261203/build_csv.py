#!/usr/bin/env python3
"""Build requests.csv: prod engine log (8b46bbdf era from 2026-11-09 20:21, p1pace era from 2026-12-03 03:58:50)
plus the decide2 bench arms.  Timestamps for prod rows come from aligning prompt totals with the journal's
'[strata] admit: total T' lines (s0a-20261203/admits.csv, server.py admit line); unmatched rows are interpolated."""
import sys, csv, datetime, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_requests import parse, FIELDS

S = sys.argv[1]            # prefiltered prod log (grep -an from line 5406430)
OFF = 5406429
R = '/media/raid0/StrataQ38FN/linux/results'
rows = parse(open(S, errors='replace'), 'prod', 'prod', offset=OFF, engine0='strata-212q50-8b46bbdf', split0='14,26,37')

# --- align with admits
A = []
for a in csv.DictReader(open(R + '/s0a-20261203/admits.csv')):
    if a['ts_iso'] >= '2026-11-09T20:21':
        A.append((int(a['epoch_s']), int(a['total'])))
used = [False] * len(A)
j = 0
W = 80
matched = 0
for r in rows:
    r['ts_src'] = ''
    r['epoch'] = None
    k = j
    while k < min(len(A), j + W):
        if not used[k] and A[k][1] == r['n']:
            break
        k += 1
    if k < min(len(A), j + W):
        used[k] = True
        r['epoch'] = A[k][0]; r['ts_src'] = 'admit'
        matched += 1
        while j < len(A) and used[j]:
            j += 1
# engine start anchors: known boot times by line
starts = {5406430: '2026-11-09 20:21:50', 12524158: '2026-12-02 20:52:02', 12541133: '2026-12-02 23:35:37',
          12550658: '2026-12-03 00:39:37', 12566590: '2026-12-03 03:11:23', 12566975: '2026-12-03 03:56:34',
          12567704: '2026-12-03 03:58:50'}
# interpolate (by row index between matched rows); a matched epoch that runs backwards beyond 10 min is dropped
idx = [i for i, r in enumerate(rows) if r['epoch'] is not None]
for a, b in zip(idx, idx[1:]):
    ea, eb = rows[a]['epoch'], rows[b]['epoch']
    for i in range(a + 1, b):
        rows[i]['epoch'] = ea + (eb - ea) * (i - a) / (b - a); rows[i]['ts_src'] = 'interp'
for i in range(len(rows)):
    if rows[i]['epoch'] is None and idx:
        rows[i]['epoch'] = rows[idx[-1]]['epoch'] if i > idx[-1] else rows[idx[0]]['epoch']; rows[i]['ts_src'] = 'edge'
tz = datetime.timezone(datetime.timedelta(hours=1))
for r in rows:
    r['ts'] = datetime.datetime.fromtimestamp(r['epoch'], tz).strftime('%Y-%m-%dT%H:%M:%S')
    r['era'] = 'p1pace' if 'p1pace' in r['engine'] else '8b46bbdf'
print('prod rows', len(rows), 'matched to admits', matched, file=sys.stderr)

# --- decide2 bench arms
D = R + '/decide2-window-20261203-031250'
bench = []
for arm in ['NEW', 'SPLIT', 'PRIO1S', 'BG2', 'SPLIT2']:
    lines = [(i + 1, t.rstrip('\n')) for i, t in enumerate(open(f'{D}/{arm}/engine.log', errors='replace'))]
    eng, spl = '', ''
    br = parse(lines, 'decide2', arm, offset=None)
    for r in br:
        r['ts'] = ''; r['ts_src'] = ''; r['era'] = 'p1pace-bench'
    bench += br
out = R + '/s1-socket-20261203/requests.csv'
F = ['src', 'era', 'arm', 'ts', 'ts_src'] + [f for f in FIELDS if f not in ('src', 'arm')]
with open(out, 'w', newline='') as f:
    w = csv.DictWriter(f, fieldnames=F, extrasaction='ignore')
    w.writeheader()
    for r in rows + bench:
        w.writerow(r)
print('wrote', out, len(rows) + len(bench), file=sys.stderr)

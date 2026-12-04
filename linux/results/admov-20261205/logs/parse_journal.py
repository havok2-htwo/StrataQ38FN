#!/usr/bin/env python3
"""admov 2026-12-05 (logs angle): server journal lines (journalctl -o short-iso-precise, microsecond receive stamps;
the server prints with flush=True, server.py:3177) -> jreq.csv (admit / image / done / yield events) with the number
of requests in flight at each event: in_flight = (admits + image requests) - dones seen before it  [I: a request
without a done line (error, client gone before DONE) would leave it one too high; drift is checked at the end].

admit line semantics (server.py:3164-3178): printed in admitted(), "once, as its first read is sent - its GEN / BGEN";
`waited` = monotonic from after the estimate (arrived_at, server.py:3156) to that moment.  Image requests have no
estimate (server.py:3142: est None with embeddings) and so no admit line; their "image request:" line is used instead.
"""
import re, sys, csv
from datetime import datetime

TS = re.compile(r'^(\S+) \S+ \S+\[(\d+)\]: (.*)$')
ADM = re.compile(r'\[strata\] admit: total (\d+), est\. new (\d+) \(cached ~(-?\d+)\), waited ([\d.]+) s, ([a-z, -]+), (\d+) waiting')
IMG = re.compile(r'\[strata\] image request: (\d+) picture\(s\).* (\d+) tokens\s*$')
DONE = re.compile(r'\[strata\] done: (\d+) tokens in (\d+) s \(([^)]*)\) \((\w+), cancel=(\w+)\)')
YLD = re.compile(r'\[strata\] read yield: gave way at ([\d,]+) tokens, slot (\d+)')
READY = re.compile(r'^ready: http')

def main(src, out):
    rows = []
    pid_run = {}
    with open(src, errors='replace') as f:
        for line in f:
            m = TS.match(line.rstrip('\n'))
            if not m:
                continue
            ts = datetime.fromisoformat(m.group(1)).timestamp()
            pid, msg = m.group(2), m.group(3)
            if (a := ADM.search(msg)):
                rows.append(dict(ts=ts, pid=pid, ev='admit', total=int(a.group(1)), est_new=int(a.group(2)),
                                 cached=int(a.group(3)), waited=float(a.group(4)), kind=a.group(5).strip(),
                                 waiting=int(a.group(6)), n='', el='', finish=''))
            elif (a := IMG.search(msg)):
                rows.append(dict(ts=ts, pid=pid, ev='image', total=int(a.group(2)), est_new='', cached='', waited='',
                                 kind='image', waiting='', n='', el='', finish=''))
            elif (a := DONE.search(msg)):
                rows.append(dict(ts=ts, pid=pid, ev='done', total='', est_new='', cached='', waited='', kind='',
                                 waiting='', n=int(a.group(1)), el=int(a.group(2)), finish=a.group(4)))
            elif (a := YLD.search(msg)):
                rows.append(dict(ts=ts, pid=pid, ev='yield', total=int(a.group(1).replace(',', '')), est_new='',
                                 cached='', waited='', kind='', waiting='', n='', el='', finish=''))
            elif READY.search(msg) or 'Started strata.service' in msg:
                rows.append(dict(ts=ts, pid=pid, ev='start', total='', est_new='', cached='', waited='', kind='',
                                 waiting='', n='', el='', finish=''))
    infl = 0
    for r in rows:
        if r['ev'] == 'start':
            infl = 0
        r['in_flight_before'] = infl
        if r['ev'] in ('admit', 'image'):
            infl += 1
        elif r['ev'] == 'done':
            infl = max(0, infl - 1)
        r['in_flight_after'] = infl
    with open(out, 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader(); w.writerows(rows)
    from collections import Counter
    print(Counter((r['pid'], r['ev']) for r in rows))
    print('in flight at the end:', infl)

if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])

#!/usr/bin/env python3
"""S0a: baseline 'today' rate (last 7 full days) + downtime from service-events.txt; appended to load-stats.md."""
import csv, sys
from datetime import datetime
from collections import defaultdict
D = sys.argv[1]
rows = [(int(r["epoch_s"]), int(r["est_new"]), r["cls"], float(r["waited_s"])) for r in csv.DictReader(open(f"{D}/admits.csv"))]
lo = datetime(2026, 11, 26).timestamp(); hi = datetime(2026, 12, 3).timestamp()
w = [r for r in rows if lo <= r[0] < hi]
H = (hi - lo) / 3600
n = len(w); new = sum(r[1] for r in w); L = [r for r in w if r[2] == "long"]; ln = sum(r[1] for r in L)
hr = defaultdict(lambda: [0, 0, 0, 0])
for ep, nw, c, wt in w:
    k = int(ep // 3600); hr[k][0] += 1; hr[k][1] += nw
    if c == "long": hr[k][2] += 1; hr[k][3] += nw
vals = sorted(hr.values(), key=lambda v: v[1])
p = lambda a, q: sorted(a)[min(len(a)-1, int(round(q/100*(len(a)-1))))]
o = ["\n## Baseline 'today' load (x1) for the S0a scaling question\n",
     "Window: 2026-11-26 00:00 .. 2026-12-03 00:00 local (7 full days; prod pid 427734 up to 12-02 20:51, then perf3 test "
     "restarts - see downtime below). Average over wall-clock hours (the box is busy 24/7 in this window).\n",
     "| quantity | x1 (7-day mean) | x1 busiest hour | x2 | x4 | x8 |", "|---|---|---|---|---|---|"]
pk = max(hr.values(), key=lambda v: v[1])
for name, a, b, sc, u in (("admits/h", n/H, pk[0], 1, ""), ("new tok/h", new/H, pk[1], 1e3, " k"),
                          ("new tok/s", new/H/3600, pk[1]/3600, 1, ""),
                          ("long admits/h", len(L)/H, pk[2], 1, ""), ("long new tok/h", ln/H, pk[3], 1e3, " k"),
                          ("long new tok/s", ln/H/3600, pk[3]/3600, 1, "")):
    o.append(f"| {name} | {a/sc:.0f}{u} | {b/sc:.0f}{u} | {2*a/sc:.0f}{u} | {4*a/sc:.0f}{u} | {8*a/sc:.0f}{u} |")
o.append(f"\nPer-hour spread in this window (new tok/h): p50 {p([v[1] for v in vals],50)/1e3:.0f} k, "
         f"p90 {p([v[1] for v in vals],90)/1e3:.0f} k, max {vals[-1][1]/1e3:.0f} k; long admits/h p50 "
         f"{p([v[2] for v in vals],50)}, p90 {p([v[2] for v in vals],90)}, max {max(v[2] for v in vals)}. "
         f"Mean long read size {ln/len(L):.0f} new tokens. Busiest hour (by new tokens) = "
         f"{datetime.fromtimestamp(max(hr, key=lambda k: hr[k][1])*3600):%Y-%m-%d %H:00}.")
# downtime
ev = []
for l in open(f"{D}/service-events.txt"):
    t = datetime.fromisoformat(l.split()[0]).timestamp()
    ev.append((t, "stop" if " Stopping " in l else "start" if " Started " in l else None, l.split()[0]))
first = rows[0][0]
o += ["\n## Service downtime (Stopping -> next Started) since the first admit line\n",
      "| stopping | started | down min |", "|---|---|---|"]
tot = 0; stop = None
for t, k, s in ev:
    if t < first: continue
    if k == "stop" and stop is None: stop = (t, s)
    elif k == "start" and stop is not None:
        o.append(f"| {stop[1]} | {s} | {(t-stop[0])/60:.1f} |"); tot += t - stop[0]; stop = None
o.append(f"\nTotal downtime {tot/3600:.1f} h over {(rows[-1][0]-first)/86400:.1f} days. Long downtimes on 12-02/12-03 are "
         "the perf3 bench windows (prod stopped). The admit stream is otherwise continuous; the only multi-hour admit "
         "gaps without a restart are 2026-10-18/10-20 (idle).")
o += ["\n## Read-yield lines\n",
      "yield-lines.txt holds all 13 `[strata] read yield: gave way at X tokens, slot N holds it` lines "
      "(server.py:2132); they exist only since the perf3 server (first 2026-12-02 20:56). 13 yields in ~9.5 h of "
      "service, slots 2/5/8/11 (park slots), gave-way points 2,048..137,728 tokens. No BDROP / 'engine did not take' lines."]
open(f"{D}/load-stats.md", "a").write("\n".join(o) + "\n")
print("\n".join(o))

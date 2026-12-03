#!/usr/bin/env python3
"""S0a: load stats from admits.csv + service-events.txt -> load-stats.md (own code)."""
import csv, sys, statistics as st
from collections import defaultdict, Counter
from datetime import datetime
D = sys.argv[1]
rows = []
with open(f"{D}/admits.csv") as f:
    for r in csv.DictReader(f):
        rows.append((int(r["epoch_s"]), r["ts_iso"], int(r["total"]), int(r["est_new"]), float(r["waited_s"]),
                     r["cls"], int(r["max_wait"]), int(r["waiting"]), r["pid"]))
rows.sort(key=lambda x: x[0])
def loc(ep): return datetime.fromtimestamp(ep)
def pct(a, p):
    if not a: return float("nan")
    a = sorted(a); k = min(len(a)-1, max(0, int(round(p/100*(len(a)-1))))); return a[k]
out = []
P = out.append
P("# S0a load stats - production admit stream (strata.service journal)\n")
P(f"Generated {datetime.now():%Y-%m-%d %H:%M} by tools/load_stats.py from admits.csv ({len(rows)} rows).\n")
P("Source line: Strata-143-prod/serve/server.py:3177 (`[strata] admit: ...`), printed by `admitted()` once, when the "
  "request's first read is sent - i.e. at ADMISSION time, not arrival. Estimated arrival = epoch_s - waited_s "
  "(1 s journal resolution + 0.1 s waited rounding). Only requests with an admit estimate are logged "
  "(STRATA_ADMIT_BY_NEW=1; embeddings requests and estimate failures are not in this stream; server.py:3140-3172). "
  "cls: short if est_new <= STRATA_ADMIT_SHORT_FIRST (8192 in the prod drop-in), 'long, max-wait' if waited >= "
  "STRATA_ADMIT_MAX_WAIT_S (default 45 s with BY_NEW, server.py:404).\n")
P(f"Time range: {rows[0][1]} .. {rows[-1][1]} (local time below = Europe/Berlin).\n")

# ---- per day
day = defaultdict(lambda: dict(n=0, new=0, tot=0, long=0, mw=0, lnew=0, hours=set(), w=[], pids=set()))
for ep, ts, tot, new, wt, cls, mw, wq, pid in rows:
    d = day[loc(ep).strftime("%Y-%m-%d")]
    d["n"] += 1; d["new"] += new; d["tot"] += tot; d["hours"].add(loc(ep).hour); d["w"].append(wt); d["pids"].add(pid)
    if cls == "long": d["long"] += 1; d["lnew"] += new
    d["mw"] += mw
P("## Per day\n")
P("active h = clock hours with >= 1 admit. /h columns divide by active hours (the box is idle at night on most days). "
  "new tok = est_new (prompt tokens to read after the prefix cache). long = est_new > 8192.\n")
P("| day | admits | active h | admits/h (active) | new tok | new tok/h (active) | total prompt tok | long | long new tok | max-wait | waited p50/p95/max s | server pids |")
P("|---|---|---|---|---|---|---|---|---|---|---|---|")
for k in sorted(day):
    d = day[k]; h = len(d["hours"])
    P(f"| {k} | {d['n']} | {h} | {d['n']/h:.0f} | {d['new']/1e6:.2f} M | {d['new']/h/1e3:.0f} k | {d['tot']/1e6:.1f} M | "
      f"{d['long']} | {d['lnew']/1e6:.2f} M | {d['mw']} | {pct(d['w'],50):.1f}/{pct(d['w'],95):.1f}/{max(d['w']):.1f} | {len(d['pids'])} |")

# ---- clock hours
hr = defaultdict(lambda: [0, 0, 0, 0, 0.0])  # n, new, long, lnew, max waited
for ep, ts, tot, new, wt, cls, mw, wq, pid in rows:
    k = loc(ep).strftime("%Y-%m-%d %H:00")
    h = hr[k]; h[0] += 1; h[1] += new; h[4] = max(h[4], wt)
    if cls == "long": h[2] += 1; h[3] += new
act = list(hr.values())
P("\n## Clock-hour distribution (active hours only)\n")
P(f"Active clock hours: {len(act)}.\n")
P("| metric | p50 | p90 | p99 | max |")
P("|---|---|---|---|---|")
for name, idx, sc, u in (("admits/h", 0, 1, ""), ("new tok/h", 1, 1e3, " k"), ("long admits/h", 2, 1, ""),
                         ("long new tok/h", 3, 1e3, " k")):
    a = [x[idx] for x in act]
    P(f"| {name} | {pct(a,50)/sc:.0f}{u} | {pct(a,90)/sc:.0f}{u} | {pct(a,99)/sc:.0f}{u} | {max(a)/sc:.0f}{u} |")
P("\n### Busiest 15 clock hours by new tokens\n")
P("| hour | admits | new tok | long | long new tok | max waited s |")
P("|---|---|---|---|---|---|")
for k, h in sorted(hr.items(), key=lambda kv: -kv[1][1])[:15]:
    P(f"| {k} | {h[0]} | {h[1]/1e3:.0f} k | {h[2]} | {h[3]/1e3:.0f} k | {h[4]:.1f} |")
P("\n### Busiest 10 clock hours by admits\n")
P("| hour | admits | new tok | long |")
P("|---|---|---|---|")
for k, h in sorted(hr.items(), key=lambda kv: -kv[1][0])[:10]:
    P(f"| {k} | {h[0]} | {h[1]/1e3:.0f} k | {h[2]} |")
# hour-of-day profile
hod = defaultdict(lambda: [0, 0, set()])
for ep, ts, tot, new, wt, cls, mw, wq, pid in rows:
    t = loc(ep); h = hod[t.hour]; h[0] += 1; h[1] += new; h[2].add(t.date())
P("\n### Hour-of-day profile (sum over all days / days with activity in that hour)\n")
P("| hour | admits | days active | admits per active day | new tok per active day |")
P("|---|---|---|---|---|")
for k in range(24):
    h = hod[k]
    if h[0]: P(f"| {k:02d} | {h[0]} | {len(h[2])} | {h[0]/len(h[2]):.0f} | {h[1]/len(h[2])/1e3:.0f} k |")

# ---- size distribution
news = [r[3] for r in rows]; tots = [r[2] for r in rows]
P("\n## Request size (est_new / total prompt tokens)\n")
P("| metric | p50 | p90 | p99 | p99.9 | max | mean |")
P("|---|---|---|---|---|---|---|")
for name, a in (("est_new", news), ("total", tots)):
    P(f"| {name} | {pct(a,50)} | {pct(a,90)} | {pct(a,99)} | {pct(a,99.9)} | {max(a)} | {st.mean(a):.0f} |")
bins = [0, 512, 2048, 8192, 16384, 32768, 65536, 131072, 10**9]
P("\n| est_new bin | admits | share | new tok share |")
P("|---|---|---|---|")
tn = sum(news)
for lo, hi in zip(bins, bins[1:]):
    s = [x for x in news if lo < x <= hi] if lo else [x for x in news if x <= hi]
    P(f"| ({lo}, {hi if hi < 10**9 else 'inf'}] | {len(s)} | {len(s)/len(news)*100:.1f} % | {sum(s)/tn*100:.1f} % |")
P(f"\nLong reads (est_new > 8192) are {sum(1 for x in news if x>8192)/len(news)*100:.1f} % of admits but "
  f"{sum(x for x in news if x>8192)/tn*100:.1f} % of new tokens.")

# ---- burst structure (estimated arrivals)
arr = sorted(ep - wt for ep, ts, tot, new, wt, cls, mw, wq, pid in rows)
# segments: split at service restarts (pid change) to avoid gaps polluting inter-arrival
ia = []
prev = None
for (ep, ts, tot, new, wt, cls, mw, wq, pid) in rows:
    pass
byp = defaultdict(list)
for r in rows: byp[r[8]].append(r[0] - r[4])
for p, a in byp.items():
    a.sort(); ia += [y - x for x, y in zip(a, a[1:])]
P("\n## Burst structure (estimated arrival = admit ts - waited)\n")
P(f"Inter-arrival times within one server process (n = {len(ia)}; 1 s resolution, so 0 means same second):\n")
P("| p10 | p25 | p50 | p75 | p90 | p99 | mean |")
P("|---|---|---|---|---|---|---|")
P(f"| {pct(ia,10):.1f} | {pct(ia,25):.1f} | {pct(ia,50):.1f} | {pct(ia,75):.1f} | {pct(ia,90):.1f} | {pct(ia,99):.0f} | {st.mean(ia):.1f} |")
P("\n| inter-arrival | share |")
P("|---|---|")
for lo, hi in ((-1, 0.5), (0.5, 1.5), (1.5, 5), (5, 10), (10, 30), (30, 60), (60, 300), (300, 3600), (3600, 1e12)):
    P(f"| ({lo}, {hi}] s | {sum(1 for x in ia if lo < x <= hi)/len(ia)*100:.1f} % |")
for W in (1, 10, 60):
    c = Counter(int(a // W) for a in arr)
    v = list(c.values())
    hist = Counter(min(x, 20) for x in v)
    inmulti = sum(x for x in v if x > 1)
    P(f"\n**{W} s windows** (fixed grid): non-empty windows {len(v)}, admits in windows holding >1: "
      f"{inmulti} ({inmulti/len(arr)*100:.1f} %), max per window {max(v)}, p99 per non-empty window {pct(v,99)}.  ")
    P("Admits-per-window histogram (non-empty windows; 20 = 20+): " +
      ", ".join(f"{k}:{hist[k]}" for k in sorted(hist)))
# long-read concurrency: long admits within 60 s / 300 s of another long
la = sorted(r[0] - r[4] for r in rows if r[5] == "long")
lia = [y - x for x, y in zip(la, la[1:])]
P(f"\n**Long reads only** (n = {len(la)}): inter-arrival p10/p50/p90 = {pct(lia,10):.0f}/{pct(lia,50):.0f}/{pct(lia,90):.0f} s; "
  f"share of long arrivals within 10 s of the previous long: {sum(1 for x in lia if x<=10)/len(lia)*100:.1f} %, "
  f"within 60 s: {sum(1 for x in lia if x<=60)/len(lia)*100:.1f} %, within 300 s: {sum(1 for x in lia if x<=300)/len(lia)*100:.1f} %.")
wq = [r[7] for r in rows]
P(f"\nQueue at admission ('N waiting'): p50 {pct(wq,50)}, p90 {pct(wq,90)}, p99 {pct(wq,99)}, max {max(wq)}; "
  f"admits with >0 waiting: {sum(1 for x in wq if x)/len(wq)*100:.1f} %.")
ws = [r[4] for r in rows]; wl = [r[4] for r in rows if r[5]=="long"]
P(f"Waited (all): p50 {pct(ws,50):.1f}, p90 {pct(ws,90):.1f}, p99 {pct(ws,99):.1f}, max {max(ws):.1f} s; "
  f"waited (long): p50 {pct(wl,50):.1f}, p90 {pct(wl,90):.1f}, p99 {pct(wl,99):.1f}, max {max(wl):.1f} s; "
  f"max-wait flagged: {sum(r[6] for r in rows)}.")

# ---- gaps / restarts
P("\n## Gaps and restarts\n")
ev = [l.split()[0] for l in open(f"{D}/service-events.txt") if " Started " in l]
P(f"service-events.txt: {sum(1 for l in open(f'{D}/service-events.txt') if ' Started ' in l)} 'Started' events, "
  f"{sum(1 for l in open(f'{D}/service-events.txt') if ' Stopped ' in l)} 'Stopped' events in the journal "
  f"(first event {open(f'{D}/service-events.txt').readline().split()[0]}). Distinct server pids in the admit stream: {len(byp)}. "
  "The first admit line is 2026-10-17 20:38 (the admit log line did not exist / BY_NEW was off before).\n")
P("Admit-stream gaps > 2 h (idle or down; check service-events.txt for restarts inside):\n")
P("| from | to | gap h | restart in gap |")
P("|---|---|---|---|")
sevs = [(datetime.fromisoformat(l.split()[0]).timestamp(), l) for l in open(f"{D}/service-events.txt") if " Started " in l]
for a, b in zip(rows, rows[1:]):
    if b[0] - a[0] > 7200:
        rs = sum(1 for t, _ in sevs if a[0] <= t <= b[0])
        P(f"| {a[1]} | {b[1]} | {(b[0]-a[0])/3600:.1f} | {rs} |")
P("\nPer server process (pid): admits and span\n")
P("| pid | first | last | admits |")
P("|---|---|---|---|")
for p, a in sorted(byp.items(), key=lambda kv: min(kv[1])):
    rr = [r for r in rows if r[8] == p]
    P(f"| {p} | {rr[0][1]} | {rr[-1][1]} | {len(rr)} |")
open(f"{D}/load-stats.md", "w").write("\n".join(out) + "\n")
print("ok", len(out))

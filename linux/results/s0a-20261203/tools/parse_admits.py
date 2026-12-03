#!/usr/bin/env python3
"""S0a: parse production admit lines (journal) -> admits.csv. Own code, no advisor scripts."""
import re, sys, csv
from datetime import datetime
D = sys.argv[1]
rx = re.compile(r'^(\S+) \S+ python\[(\d+)\]: \[strata\] admit: total (\d+), est\. new (\d+) \(cached ~(-?\d+)\), '
                r'waited ([\d.]+) s, (short|long)(, max-wait)?, (\d+) waiting')
n = bad = 0
with open(f"{D}/admit-lines.txt") as f, open(f"{D}/admits.csv", "w", newline="") as o:
    w = csv.writer(o)
    w.writerow(["ts_iso", "epoch_s", "total", "est_new", "cached", "waited_s", "cls", "max_wait", "waiting", "pid"])
    for line in f:
        m = rx.match(line)
        if not m:
            bad += 1; continue
        ts = m.group(1)
        ep = datetime.fromisoformat(ts).timestamp()
        w.writerow([ts, int(ep), m.group(3), m.group(4), m.group(5), m.group(6), m.group(7),
                    1 if m.group(8) else 0, m.group(9), m.group(2)])
        n += 1
print("rows", n, "unparsed", bad)

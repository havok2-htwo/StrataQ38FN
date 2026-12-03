#!/usr/bin/env python3
"""S0a switch costs: parse engine logs (read-only) into CSV rows of copy events.
usage: parse_switch.py OUT.csv LABEL=FILE [LABEL=FILE ...]"""
import re, sys, csv
R_ENG = re.compile(r'engine started: (\S+)')
R_GIVE = re.compile(r'gives way at (\d+) of (\d+) tokens; slot (\d+) holds it \(copied in ([\d.]+) ms(, STRATA_READ_YIELD)?\)')
R_BACK = re.compile(r'slot (\d+) gave back (\d+) tokens of this conversation \((.*?)\) in ([\d.]+) ms')
R_TAKE = re.compile(r'slot (\d+) takes (\d+) tokens \(copied in ([\d.]+) ms\)')
R_OV = re.compile(r'overlapped read of (\d+) tokens in (\d+) ms \(drain ([\d.]+) ms\); the slots decoded (\d+) rows meanwhile, D_ref ([\d.]+) rows/s, lost (n/a|-?\d+ ms)')
R_PARK = re.compile(r'conversation cache: (parked|skipped) (\d+) tokens in ([\d.]+) ms;.*capture=slot (\d+) capture_ms=([\d.]+) wait_ms=([\d.]+)')
out = csv.writer(open(sys.argv[1], 'w', newline=''))
out.writerow(['src', 'engine', 'line', 'kind', 'slot', 'tokens', 'of', 'ms', 'extra', 'prev_ov_drain_ms', 'prev_ov_tokens', 'prev_ov_ms', 'dref', 'park_put_ms', 'park_put_tokens'])
for arg in sys.argv[2:]:
    label, path = arg.split('=', 1)
    eng = ''
    last_ov = None; last_ov_line = -10; last_park = None; last_park_line = -10
    with open(path, 'rb') as f:
        for i, raw in enumerate(f, 1):
            s = raw.decode('utf-8', 'replace')
            if 'strata' not in s: continue
            m = R_ENG.search(s)
            if m: eng = m.group(1).rsplit('/', 1)[-1]; continue
            m = R_OV.search(s)
            if m:
                last_ov = m.groups(); last_ov_line = i
                out.writerow([label, eng, i, 'overlap', '', m.group(1), '', m.group(2), m.group(6), m.group(3), '', '', m.group(5), '', ''])
                continue
            m = R_PARK.search(s)
            if m: last_park = m.groups(); last_park_line = i; continue
            m = R_GIVE.search(s)
            if m:
                q, n, sl, ms, ry = m.groups()
                ov = last_ov if i - last_ov_line <= 3 else None
                pk = last_park if i - last_park_line <= 2 and last_park and last_park[3] == sl else None
                out.writerow([label, eng, i, 'park', sl, q, n, ms, 'RY' if ry else 'giveway',
                              ov[2] if ov else '', ov[0] if ov else '', ov[1] if ov else '', ov[4] if ov else '',
                              pk[2] if pk else '', pk[1] if pk else ''])
                continue
            m = R_BACK.search(s)
            if m:
                sl, t, what, ms = m.groups()
                out.writerow([label, eng, i, 'giveback', sl, t, '', ms, what, '', '', '', '', '', '']); continue
            m = R_TAKE.search(s)
            if m:
                sl, t, ms = m.groups()
                out.writerow([label, eng, i, 'take', sl, t, '', ms, '', '', '', '', '', '', ''])

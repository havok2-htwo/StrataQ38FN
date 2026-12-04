#!/usr/bin/env python3
"""admov 2026-12-05 (logs angle): one row per engine 'strata serve: prompt ...' line (a leg) of the perf3 + L1a
production runs, with the events printed since the previous prompt line that belong to it.

Read-only.  Input: the engine log slice from the perf3 start (2026-12-03 20:47:17) on.
Output: legs.csv

Line formats (generate.cpp, worktree Strata-212q50-l1a @ ba7a7d32):
  prompt line             generate.cpp:24376  (prompt_ms = r0 .. after the read, 19476 -> 22519)
  slot N takes T (copied) generate.cpp:24337  (batch admission: printed BEFORE its prompt line, after the first window)
  gave back               generate.cpp:20127  (batch -> solo hand-back)
  overlapped read of N    generate.cpp:21486
"""
import re, sys, csv

RUN_MARK = re.compile(r'^\[strata\] (\S+ \S+) engine started: (\S+)')
P = re.compile(r'strata serve: prompt (\d+) tokens = (\d+) reused \+ (\d+)(?: of (\d+))? read in (\d+) ms .*?, '
               r'(\d+) generated in (\d+) ms .*?, drafts accepted (\d+) of (\d+), (\d+) checkpoints( \(cancelled\))?')
TAKES = re.compile(r'strata batch: slot (\d+) takes (\d+) tokens \(copied in ([\d.]+) ms\)')
GAVE = re.compile(r'strata batch: slot (\d+) gave back (\d+) tokens of this conversation \(([^)]*)\) in ([\d.]+) ms')
RAMR = re.compile(r'conversation cache: restored (\d+) of (\d+) tokens \((checkpoint|live)\) in ([\d.]+) ms(.*)')
BORR = re.compile(r'conversation cache: borrowed (\d+) of a parked (\d+)-token conversation \((\w+)\)(?: in ([\d.]+) ms)?')
DISK = re.compile(r'conversation tier: restored (\d+) tokens from disk in ([\d.]+) ms')
OVL = re.compile(r'overlapped read of (\d+) tokens in (\d+) ms \(drain ([\d.]+) ms\); the slots decoded (\d+) rows')
GIVEWAY = re.compile(r'the prompt read gives way at (\d+) of (\d+) tokens; slot (\d+) holds it \(copied in ([\d.]+) ms')
PIPED = re.compile(r'strata batch \(pipelined, (\d+) groups of (\d+)\): (\d+) group-steps, (\d+) rows in (\d+) ms')
SETTLE = re.compile(r'slot chain: settle_wait_ms=([\d.]+)')
GWAIT = re.compile(r'STRATA_SLOT_PARK: (\d+) group starts? waited for a slot.s capture, ([\d.]+) ms')
ADAPT = re.compile(r'the request first waited (\d+) ms for the adaptive tier')
IMG = re.compile(r'overlapped read off: a picture')

def main(src, out):
    run, eng = None, None
    rows, pend = [], []
    idx = 0
    with open(src, errors='replace') as f:
        for line in f:
            m = RUN_MARK.match(line)
            if m:
                run = 'perf3' if 'p1pace' in m.group(2) else ('l1a' if 'l1a' in m.group(2) else m.group(2))
                pend = []
                continue
            if 'KV prefetch' in line:
                continue
            m = P.search(line)
            if not m:
                if line.startswith('strata'):
                    pend.append(line.rstrip('\n'))
                continue
            T, R, N, OF, pms, G, dms, acc, off, ck = (int(x) if x else None for x in m.groups()[:10])
            cancelled = m.group(11) is not None
            d = dict(idx=idx, run=run, T=T, R=R, N=N, N_of=OF if OF else '', prompt_ms=pms, G=G, decode_ms=dms,
                     ckpts=ck, cancelled=int(cancelled), mode='solo', take_ms='', take_slot='', gave_ms='', gave_kind='',
                     restore='', restore_ms='', restore_of='', disk_ms='', borrow='', ovl_tokens='', ovl_ms='',
                     ovl_drain='', ovl_rows='', giveway='', piped_rows='', settle_ms='', gstart_wait_ms='', img_hint=0)
            disk_pending = None
            for e in pend:
                if (mm := TAKES.search(e)) and int(mm.group(2)) == T:
                    d['mode'] = 'batch'; d['take_ms'] = float(mm.group(3)); d['take_slot'] = int(mm.group(1))
                elif (mm := GAVE.search(e)) and int(mm.group(2)) == R:
                    d['gave_ms'] = float(mm.group(4)); d['gave_kind'] = mm.group(3)[:30]
                elif (mm := DISK.search(e)):
                    disk_pending = (int(mm.group(1)), float(mm.group(2)))
                elif (mm := RAMR.search(e)) and int(mm.group(1)) == R:
                    d['restore'] = 'ram_' + mm.group(3) + ('_fromdisk' if 'from=disk' in mm.group(5) else '')
                    d['restore_ms'] = float(mm.group(4)); d['restore_of'] = int(mm.group(2))
                    if 'from=disk' in mm.group(5) and disk_pending and disk_pending[0] == int(mm.group(2)):
                        d['disk_ms'] = disk_pending[1]
                elif (mm := BORR.search(e)) and int(mm.group(1)) == R:
                    d['borrow'] = mm.group(3); d['restore'] = d['restore'] or 'borrow'
                    if mm.group(4): d['restore_ms'] = float(mm.group(4))
                elif (mm := OVL.search(e)):
                    d['ovl_tokens'] = int(mm.group(1)); d['ovl_ms'] = int(mm.group(2))
                    d['ovl_drain'] = float(mm.group(3)); d['ovl_rows'] = int(mm.group(4))
                elif (mm := GIVEWAY.search(e)):
                    d['giveway'] = int(mm.group(1))
                elif (mm := PIPED.search(e)):
                    d['piped_rows'] = int(mm.group(4))
                elif (mm := SETTLE.search(e)):
                    d['settle_ms'] = float(mm.group(1))
                elif (mm := GWAIT.search(e)):
                    d['gstart_wait_ms'] = float(mm.group(2))
                elif IMG.search(e):
                    d['img_hint'] = 1
            # class of the leg
            if N == 1 and R == T - 1 and d['mode'] == 'batch':
                cls = 'ra1_switch'          # solo -> batch re-admission (continued leg, 1 token read)
            elif N == 1 and R == T - 1 and d['gave_ms'] != '':
                cls = 'ra1_handback'        # batch -> solo hand-back
            elif N == 1 and R == T - 1:
                cls = 'ra1_other'
            elif cancelled:
                cls = 'yield_part'
            else:
                cls = 'read'
            d['cls'] = cls
            rows.append(d)
            pend = []
            idx += 1
    with open(out, 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader(); w.writerows(rows)
    from collections import Counter
    print(Counter((r['run'], r['cls'], r['mode']) for r in rows))

if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])

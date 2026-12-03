#!/usr/bin/env python3
"""Tables for decomposition.md from requests.csv (prints markdown to stdout)."""
import csv, sys, collections
import numpy as np

R = '/media/raid0/StrataQ38FN/linux/results/s1-socket-20261203'
rows = list(csv.DictReader(open(R + '/requests.csv')))
NUM = ['n', 'reused', 'new', 'read_n', 'cancelled', 'prompt_ms', 'gen', 'decode_ms', 'park_ms', 'park_wait_ms',
       'slotpark_ms', 'giveback_ms', 'giveback_tokens', 'restore_ms', 'restore_tokens', 'tier_ms', 'ovl_ms',
       'ovl_drain_ms', 'unlogged_ms', 'logged_in_prompt_ms']
for r in rows:
    for k in NUM:
        r[k] = float(r[k]) if r[k] not in ('', None) else 0.0
    r['takes'] = float(r['takes_ms']) if r['takes_ms'] != '' else None
    r['rest'] = r['restore_ms'] + r['tier_ms']

NB = [(1, 64, '1-64'), (65, 256, '65-256'), (257, 512, '257-512'), (513, 1024, '513-1024'), (1025, 2048, '1025-2048'),
      (2049, 8192, '2049-8192'), (8193, 10**9, '>8192')]
CB = [(0, 8191, '<8k'), (8192, 32767, '8-32k'), (32768, 65535, '32-64k'), (65536, 131071, '64-128k'),
      (131072, 10**9, '>=128k')]


def nb(x):
    for lo, hi, l in NB:
        if lo <= x <= hi: return l
    return '0'


def cb(x):
    for lo, hi, l in CB:
        if lo <= x <= hi: return l


def clean(r):   # whole, uncancelled reads
    return r['cancelled'] == 0 and r['new'] >= 1


def pct(v, q):
    return float(np.percentile(v, q)) if len(v) else float('nan')


def f(x):
    return '-' if x != x else (f'{x:.0f}' if abs(x) >= 10 else f'{x:.1f}')


COMP = [('prompt_ms', 'prompt'), ('park_ms', 'park(prev conv)'), ('slotpark_ms', 'slot park flush'),
        ('giveback_ms', 'slot->main'), ('rest', 'RAM/tier restore'), ('unlogged_ms', 'unlogged rest')]


def cell_table(sel, title):
    print(f'\n#### {title}\n')
    print('| new \\ reused | n | ' + ' | '.join(f'{lab} p50/p90' for _, lab in COMP) +
          ' | main->slot (after) p50/p90 [n] | mean prompt = park + slotpark + s->m + restore + unlogged |')
    print('|' + '---|' * (len(COMP) + 4))
    for lo, hi, nl in NB[:6]:
        for clo, chi, cl in CB:
            s = [r for r in sel if lo <= r['new'] <= hi and clo <= r['reused'] <= chi]
            if len(s) < 5: continue
            parts = []
            for k, _ in COMP:
                v = [r[k] for r in s]
                parts.append(f'{f(pct(v, 50))}/{f(pct(v, 90))}')
            tk = [r['takes'] for r in s if r['takes'] is not None]
            tks = f'{f(pct(tk, 50))}/{f(pct(tk, 90))} [{len(tk)}]' if tk else '-'
            m = {k: np.mean([r[k] for r in s]) for k, _ in COMP}
            dec = ' + '.join(f(m[k]) for k, _ in COMP[1:])
            print(f'| {nl} \\ {cl} | {len(s)} | ' + ' | '.join(parts) + f' | {tks} | {f(m["prompt_ms"])} = {dec} |')


def day_share(sel, title):
    print(f'\n#### {title}\n')
    print('| day | requests | sum prompt_ms (s) | park | slot park flush | slot->main | RAM/tier restore | logged total | '
          'unlogged | main->slot after (s, % of prompt) |')
    print('|---|---|---|---|---|---|---|---|---|---|')
    by = collections.defaultdict(list)
    for r in sel: by[r['ts'][:10]].append(r)
    for d in sorted(by):
        s = by[d]
        P = sum(r['prompt_ms'] for r in s)
        if P <= 0: continue
        sh = lambda k: f"{100 * sum(r[k] for r in s) / P:.1f}%"
        T = sum(r['takes'] for r in s if r['takes'] is not None)
        print(f"| {d} | {len(s)} | {P / 1000:.0f} | {sh('park_ms')} | {sh('slotpark_ms')} | {sh('giveback_ms')} | "
              f"{sh('rest')} | {sh('logged_in_prompt_ms')} | {sh('unlogged_ms')} | {T / 1000:.0f} ({100 * T / P:.1f}%) |")


def main():
    prod8 = [r for r in rows if r['era'] == '8b46bbdf' and clean(r)]
    week8 = [r for r in prod8 if r['ts'] >= '2026-11-26']
    prodp = [r for r in rows if r['era'] == 'p1pace' and clean(r)]
    b12 = [r for r in rows if r['era'] == 'p1pace-bench' and r['split'] == '12,25,37' and clean(r)]
    b14 = [r for r in rows if r['era'] == 'p1pace-bench' and r['split'] == '14,26,37' and clean(r)]
    print('## Populations\n')
    for name, s in [('8b46bbdf prod 11-26..12-03 03:58', week8), ('p1pace prod 12-03 03:58..', prodp),
                    ('p1pace bench split 12,25,37 (SPLIT, PRIO1S, SPLIT2)', b12),
                    ('p1pace bench split 14,26,37 (NEW, BG2)', b14)]:
        c = collections.Counter(r['source'] for r in s)
        k = collections.Counter(r['kind'] for r in s)
        print(f'- {name}: {len(s)} whole reads; source {dict(c)}; kind {dict(k)}')
    print('\n## Per cell (ms): p50/p90 of each component, inside prompt_ms unless marked "after"')
    cell_table(week8, '8b46bbdf era, prod, 2026-11-26 .. 2026-12-03 03:58 (split 14,26,37)')
    d2 = [r for r in week8 if r['ts'][:10] == '2026-12-02']
    cell_table(d2, '8b46bbdf era, prod, 2026-12-02 only (Fable\'s day)')
    cell_table(prodp, 'p1pace era, prod, 2026-12-03 03:58 .. (split 12,25,37; near-idle load)')
    cell_table(b12, 'p1pace bench decide2, split 12,25,37 (SPLIT + PRIO1S + SPLIT2, loaded)')
    cell_table(b14, 'p1pace bench decide2, split 14,26,37 (NEW + BG2)')
    print('\n## Share of total prompt_ms per component, per day (prod)')
    day_share([r for r in prod8 + prodp if r['ts'] >= '2026-11-26'], 'all whole reads')
    # slopes
    print('\n## Copy costs per 1k tokens (least squares ms = a + b * ktok), prod 8b46bbdf week / p1pace prod / bench 12,25,37')
    for name, s in [('8b week', week8), ('p1pace prod', prodp), ('bench 12,25,37', b12)]:
        for k, tk, lab in [('giveback_ms', 'giveback_tokens', 'slot->main (gave back)'),
                           ('restore_ms', 'restore_tokens', 'RAM restore'), ('takes', 'n', 'main->slot (takes, after)')]:
            pts = [(r[tk] / 1000, r[k]) for r in s if r[k] is not None and r[k] > 0 and r[tk] > 0]
            if len(pts) < 5: continue
            x = np.array([p[0] for p in pts]); y = np.array([p[1] for p in pts])
            A = np.vstack([np.ones_like(x), x]).T
            c, *_ = np.linalg.lstsq(A, y, rcond=None)
            print(f'- {name} {lab}: n={len(x)} ms = {c[0]:.1f} + {c[1]:.2f}/ktok; p50 {np.median(y):.0f} p90 {pct(y, 90):.0f}')
    # Fable check
    print('\n## Fable check: 2026-12-02, p50 prompt_ms by new x reused (<8k vs >=128k), and what the logged copies explain')
    print('\n| new | n <8k | prompt p50 <8k | n >=128k | prompt p50 >=128k | delta p50 | delta mean prompt | delta mean '
          'park | delta mean slot park | delta mean s->m | delta mean restore | delta mean unlogged | main->slot after p50 <8k / >=128k |')
    print('|---|---|---|---|---|---|---|---|---|---|---|---|---|')
    for lo, hi, nl in NB[:5]:
        a = [r for r in d2 if lo <= r['new'] <= hi and r['reused'] < 8192]
        b = [r for r in d2 if lo <= r['new'] <= hi and r['reused'] >= 131072]
        if not a or not b: continue
        m = lambda s, k: np.mean([r[k] for r in s])
        ta = [r['takes'] for r in a if r['takes'] is not None]; tb = [r['takes'] for r in b if r['takes'] is not None]
        print(f"| {nl} | {len(a)} | {f(pct([r['prompt_ms'] for r in a], 50))} | {len(b)} | "
              f"{f(pct([r['prompt_ms'] for r in b], 50))} | "
              f"{f(pct([r['prompt_ms'] for r in b], 50) - pct([r['prompt_ms'] for r in a], 50))} | "
              f"{f(m(b, 'prompt_ms') - m(a, 'prompt_ms'))} | {f(m(b, 'park_ms') - m(a, 'park_ms'))} | "
              f"{f(m(b, 'slotpark_ms') - m(a, 'slotpark_ms'))} | {f(m(b, 'giveback_ms') - m(a, 'giveback_ms'))} | "
              f"{f(m(b, 'rest') - m(a, 'rest'))} | {f(m(b, 'unlogged_ms') - m(a, 'unlogged_ms'))} | "
              f"{f(pct(ta, 50))} / {f(pct(tb, 50))} |")
    # by source for 1-64 new
    print('\n## 1-64 new tokens by source (8b week): p50 prompt and components')
    print('\n| source | reused | n | prompt p50/p90 | park p50 | s->m p50/p90 | restore p50/p90 | unlogged p50/p90 | main->slot after p50/p90 |')
    print('|---|---|---|---|---|---|---|---|---|')
    for src in ['cold', 'live', 'slot', 'ram', 'tier']:
        for clo, chi, cl in CB:
            s = [r for r in week8 if 1 <= r['new'] <= 64 and r['source'] == src and clo <= r['reused'] <= chi]
            if len(s) < 20: continue
            g = lambda k: [r[k] for r in s]
            tk = [r['takes'] for r in s if r['takes'] is not None]
            print(f"| {src} | {cl} | {len(s)} | {f(pct(g('prompt_ms'), 50))}/{f(pct(g('prompt_ms'), 90))} | "
                  f"{f(pct(g('park_ms'), 50))} | {f(pct(g('giveback_ms'), 50))}/{f(pct(g('giveback_ms'), 90))} | "
                  f"{f(pct(g('rest'), 50))}/{f(pct(g('rest'), 90))} | {f(pct(g('unlogged_ms'), 50))}/{f(pct(g('unlogged_ms'), 90))} | "
                  f"{f(pct(tk, 50))}/{f(pct(tk, 90))} |")
    # Gemini check: cold short reads
    print('\n## Gemini check: cold reads (reused 0), prompt_ms p50 / p90 [n]')
    print('\n| new | 8b prod week | 8b prod 12-02 | p1pace prod | bench 12,25,37 | bench 14,26,37 (p1pace) |')
    print('|---|---|---|---|---|---|')
    for lo, hi, nl in [(1, 64, '1-64'), (65, 512, '65-512'), (513, 2048, '513-2048'), (2049, 8192, '2049-8192')]:
        cells = []
        for s in [week8, d2, prodp, b12, b14]:
            v = [r['prompt_ms'] for r in s if r['reused'] == 0 and lo <= r['new'] <= hi]
            cells.append(f'{f(pct(v, 50))} / {f(pct(v, 90))} [{len(v)}]' if v else '-')
        print(f'| {nl} | ' + ' | '.join(cells) + ' |')
    print('\n## Gemini check 2: warm reads by new tokens (all sources, reused > 0), prompt_ms p50 [n] and unlogged p50')
    print('\n| new | reused | 8b week | p1pace prod | bench 12,25,37 |')
    print('|---|---|---|---|---|')
    for lo, hi, nl in NB[:6]:
        for clo, chi, cl in [(1, 65535, '<64k'), (65536, 131071, '64-128k'), (131072, 10**9, '>=128k')]:
            cells = []
            for s in [week8, prodp, b12]:
                ss = [r for r in s if lo <= r['new'] <= hi and clo <= r['reused'] <= chi]
                cells.append(f"{f(pct([r['prompt_ms'] for r in ss], 50))} (unl {f(pct([r['unlogged_ms'] for r in ss], 50))}) [{len(ss)}]" if ss else '-')
            print(f'| {nl} | {cl} | ' + ' | '.join(cells) + ' |')
    # unlogged regression (8b week, no overlapped read)
    print('\n## Unlogged rest regression (8b week, whole reads without an overlapped read, new <= 8192): '
          'unlogged_ms = a + b*new_ktok + c*reused_ktok + d*ckpts')
    s = [r for r in week8 if r['ovl_ms'] == 0 and r['new'] <= 8192]
    x1 = np.array([r['new'] / 1000 for r in s]); x2 = np.array([r['reused'] / 1000 for r in s])
    x3 = np.array([float(r['ckpts']) for r in s]); y = np.array([r['unlogged_ms'] for r in s])
    for name, sub in [('all', np.ones(len(s), bool)), ('new <= 64', x1 <= 0.064), ('new 65-512', (x1 > 0.064) & (x1 <= 0.512))]:
        A = np.vstack([np.ones(sub.sum()), x1[sub], x2[sub]]).T
        c, *_ = np.linalg.lstsq(A, y[sub], rcond=None)
        # robust: median per reused bucket
        print(f'- {name}: n={sub.sum()} unlogged = {c[0]:.0f} + {c[1]:.0f}*new_ktok + {c[2]:.2f}*reused_ktok')
    # overlapped
    ov = [r for r in week8 if r['ovl_ms'] > 0]
    print(f'\n- overlapped reads (8b week): {len(ov)} of {len(week8)} ({100 * len(ov) / len(week8):.1f}%), '
          f'new p50 {pct([r["new"] for r in ov], 50):.0f}; drain p50 {pct([r["ovl_drain_ms"] for r in ov], 50):.1f} ms '
          f'p90 {pct([r["ovl_drain_ms"] for r in ov], 90):.1f}')
    for name, s in [('8b week', week8), ('p1pace prod', prodp), ('bench 12,25,37', b12)]:
        k = [r for r in s if r['new'] > 0]
        for lo in [8192]:
            big = [r for r in k if r['new'] >= lo]
            o = [r for r in big if r['ovl_ms'] > 0]
            print(f'- {name}: reads with new >= {lo}: {len(big)}, overlapped {len(o)}; all reads overlapped '
                  f'{sum(1 for r in k if r["ovl_ms"] > 0)} of {len(k)}')


main()

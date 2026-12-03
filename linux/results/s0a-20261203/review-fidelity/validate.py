#!/usr/bin/env python3
"""Fidelity review of sim.py TODAY at K=1: per-request simulated admission wait vs measured `waited` (admits.csv).
Own code. usage: validate.py [POLICY] [variant-tag]  -> prints a report, writes waits-<tag>.csv"""
import sys, os, csv, math, importlib.util, json
HERE = os.path.dirname(os.path.abspath(__file__))
S0A = os.path.dirname(HERE)
spec = importlib.util.spec_from_file_location('sim', os.path.join(S0A, 'sim.py'))
sim = importlib.util.module_from_spec(spec); spec.loader.exec_module(sim)

pol = sys.argv[1] if len(sys.argv) > 1 else 'TODAY'
tag = sys.argv[2] if len(sys.argv) > 2 else pol
mods = sys.argv[3].split(',') if len(sys.argv) > 3 else []

# measured rows, same filter and order as sim.load_stream (stable sort by arrival)
rows = []
with open(os.path.join(S0A, 'admits.csv')) as f:
    for r in csv.DictReader(f):
        e = int(r['epoch_s'])
        if sim.T0 <= e < sim.T1 + 600:
            a = e - float(r['waited_s'])
            if sim.T0 <= a < sim.T1:
                rows.append((a - sim.T0, int(r['est_new']), int(r['cached']), float(r['waited_s']), r['cls'],
                             int(r['waiting']), r['ts_iso'], r['pid']))
rows.sort(key=lambda x: (x[0], x[1], x[2]))
reqs, outs = sim.load_stream()
assert len(reqs) == len(rows)

if 'solo' in mods or 'solo2' in mods:
    # variant: solo path (server.py:3295-3410). A request admitted while no slot is busy and nobody waits runs GEN
    # alone and HOLDS ctl while it decodes; the next arrival waits for its STOP and its promotion BGEN
    # (prompt + generated, reused) before it can read.  Promotion cost modelled with sim.base_s(reused, small).
    S = sim.Sim
    class SoloSim(S):
        def start_leg(s, r):
            solo = (not r.paused and r.first and len(s.free) == 12 and s.nwait_new + len(s.paused) == 1)
            S.start_leg(s, r)
            r.solo = solo
        def start_decode(s, r):
            S.start_decode(s, r)
            if getattr(r, 'solo', False):
                s.solo_r = r; s.solo_t = s.t
        def end_decode(s, r):
            if getattr(s, 'solo_r', None) is r:
                s.solo_r = None
            S.end_decode(s, r)
    sim.Req.__slots__  # (slots: add attribute via subclass dict)
    class R2(sim.Req):
        __slots__ = ('solo',)
    sim.Req = R2
    orig_add = SoloSim.add_wait
    def add_wait(s, r):
        orig_add(s, r)
        sr = getattr(s, 'solo_r', None)
        if sr is not None and s.state == 'idle':
            # promotion: the pipeline is busy for STOP + BGEN of (prompt + generated so far)
            gen = min(sr.out, int((s.t - s.solo_t) * 140))
            tot = sr.cached + sr.new + gen
            T = (0.40 + 0.055 * min(tot // 8192, 12)) if 'solo2' in mods else sim.base_s(tot, 1) + 0.05
            s.solo_r = None
            s.state = 'busy'; s.set_busy(True)
            s.push(s.t + T, 'free', None)
            s.solo_cost = getattr(s, 'solo_cost', 0.0) + T; s.solo_n = getattr(s, 'solo_n', 0) + 1
    SoloSim.add_wait = add_wait
    Cls = SoloSim
else:
    Cls = sim.Sim

if 'y2048' in mods or 'noyield' in mods:
    YS = 2048
    def tsw(s, excl=None):
        if 'noyield' in mods: return False
        for h in (s.wshort, s.wlong):
            for a, i in h:
                r = s.reqs[i]
                if not r.started and r.new <= YS: return True
        return any(p is not excl and p.rem() <= YS for p in s.paused)
    Cls.today_short_waiter = tsw
arr = sim.make_arrivals(reqs, 'compress', 1)
s = Cls(pol, arr, outs, 1.0)
res = s.run()
simw = [None] * len(rows)
for k, r in enumerate(s.reqs):
    simw[k] = r.adm - r.arr      # arrivals for K=1 are in reqs order (index k == i)

def pct(v, p):
    v = sorted(v); return v[min(len(v) - 1, int(math.ceil(p * len(v))) - 1)]

def summ(v):
    return dict(n=len(v), mean=sum(v) / len(v), p50=pct(v, .5), p90=pct(v, .9), p95=pct(v, .95), p99=pct(v, .99),
                max=max(v), gt0=sum(1 for x in v if x >= 0.1) / len(v), ge1=sum(1 for x in v if x >= 1) / len(v),
                ge5=sum(1 for x in v if x >= 5) / len(v), ge45=sum(1 for x in v if x >= 45))

out = {'policy': pol, 'tag': tag, 'mods': mods, 'switches': res['switches'],
       'solo_promotions': getattr(s, 'solo_n', 0), 'solo_cost_s': getattr(s, 'solo_cost', 0.0)}
for cname, sel in (('short(<8192, sim class)', lambda x: x[1] < 8192), ('long(>=8192)', lambda x: x[1] >= 8192),
                   ('prod-short(rank<=8192)', lambda x: x[1] <= 8192), ('all', lambda x: True)):
    idx = [i for i, x in enumerate(rows) if sel(x)]
    out[cname] = {'measured': summ([rows[i][3] for i in idx]), 'sim': summ([simw[i] for i in idx])}
# measured max-wait class
out['measured_cls'] = {}
for x in rows:
    out['measured_cls'][x[4]] = out['measured_cls'].get(x[4], 0) + 1
out['measured_waiting_gt0'] = sum(1 for x in rows if x[5] > 0)
# per-request agreement
both = sum(1 for i, x in enumerate(rows) if x[3] >= 1 and simw[i] >= 1)
mo = sum(1 for i, x in enumerate(rows) if x[3] >= 1)
so = sum(1 for i, x in enumerate(rows) if simw[i] >= 1)
out['agree_ge1'] = dict(measured=mo, sim=so, both=both)
with open(os.path.join(HERE, f'waits-{tag}.csv'), 'w') as f:
    f.write('ts_iso,pid,est_new,cached,measured_waited,sim_wait,measured_cls,measured_waiting\n')
    for i, x in enumerate(rows):
        f.write(f'{x[6]},{x[7]},{x[1]},{x[2]},{x[3]},{simw[i]:.2f},{x[4]},{x[5]}\n')
print(json.dumps(out, indent=1))

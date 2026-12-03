#!/usr/bin/env python3
"""Review sensitivity sweep for ../sim.py (imports it, does not change it).
Factors, one at a time around the base case:
  cs   switch-cost scale (copy park/resume and P4 drain alike): 0.5, 2
  tok  per-token read time scale: 1/1.15 (read rate +15 %), 1/0.85 (-15 %)
  pipe per-token AND fixed admission overhead scaled together: 1/1.15, 1/0.85
Load models: compress, superpose (sim.py), superday (new: K copies shifted by whole days j*86400 mod 7 d plus j*13 s,
which keeps the hour-of-day profile; superpose shifts by 7d/K and mixes day with night).
usage: sweep.py [--jobs N]  -> sweep.json"""
import sys, os, json, math
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import sim

A0, B0 = sim.A_US, sim.B_US
_orig_park, _orig_res, _orig_arr = sim.Sim.park_cost, sim.Sim.resume_cost, sim.make_arrivals


def make_arrivals(reqs, variant, K):
    if variant != 'superday':
        return _orig_arr(reqs, variant, K)
    arr = []
    for j in range(K):
        off = (j % 7) * 86400 + j * 13
        for i, (a, n, c) in enumerate(reqs):
            arr.append(((a + off) % sim.SPAN, n, c, i))
    arr.sort()
    return arr


def task(t):
    pol, var, K, name, cs, tok, bs = t
    sim.A_US, sim.B_US = A0 * tok, B0 * tok
    sim.Sim.park_cost = lambda s, r: _orig_park(s, r) * cs
    sim.Sim.resume_cost = lambda s, r: _orig_res(s, r) * cs
    sim.make_arrivals = make_arrivals
    reqs, outs = sim.load_stream()
    arr = make_arrivals(reqs, var, K)
    res = sim.Sim(pol, arr, outs, bs).run()
    res.update(policy=pol, variant=var, K=K, case=name, cs=cs, tok=tok, base_scale=bs,
               rho_offered=sim.offered(arr, bs))
    return res


CASES = [('base', 1, 1, 1), ('cost x0.5', .5, 1, 1), ('cost x2', 2, 1, 1),
         ('read +15%', 1, 1 / 1.15, 1), ('read -15%', 1, 1 / 0.85, 1),
         ('pipe +15%', 1, 1 / 1.15, 1 / 1.15), ('pipe -15%', 1, 1 / 0.85, 1 / 0.85)]
POLS = ['TODAY', 'SRV-SRPT', 'SRV-P4RULE', 'P4-PLAN']

if __name__ == '__main__':
    import multiprocessing as mp
    jobs = int(sys.argv[sys.argv.index('--jobs') + 1]) if '--jobs' in sys.argv else 30
    tasks = [(p, v, K, n, cs, tok, bs) for (n, cs, tok, bs) in CASES for v in ('compress', 'superpose', 'superday')
             for K in (1, 2, 3, 4) for p in POLS if not (K == 1 and v != 'compress')]
    tasks += [(p, v, 8, 'base', 1, 1, 1) for v in ('compress', 'superday') for p in ('SRV-P4RULE', 'P4-PLAN')]
    tasks.sort(key=lambda x: -x[2] * (x[2] if x[1] != 'compress' else 1))
    with mp.Pool(jobs) as pool:
        res = pool.map(task, tasks, chunksize=1)
    json.dump(res, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sweep.json'), 'w'), indent=1)
    print('wrote', len(res))

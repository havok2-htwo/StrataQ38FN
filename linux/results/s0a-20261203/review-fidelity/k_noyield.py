#!/usr/bin/env python3
"""TODAY with yields disabled (and optionally YIELD_SHORT=2048) at K>1; own code. usage: k_noyield.py VARIANT K MODE"""
import sys, os, json, importlib.util
S0A = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location('sim', os.path.join(S0A, 'sim.py'))
sim = importlib.util.module_from_spec(spec); spec.loader.exec_module(sim)
var, K, mode = sys.argv[1], int(sys.argv[2]), sys.argv[3]
if mode == 'noyield':
    sim.Sim.today_check = lambda s: None
reqs, outs = sim.load_stream()
arr = sim.make_arrivals(reqs, var, K)
r = sim.Sim('TODAY', arr, outs, 1.0).run()
out = {k: r[k] for k in ('switches', 'idle_with_waiters_s_per_h', 'stall_wall_s_per_h')}
for c in ('short', 'long'):
    out[c] = {k: round(r[c][k], 2) for k in ('mean', 'p95', 'p99', 'wait_p99')}
print(json.dumps(dict(variant=var, K=K, mode=mode, **out)))

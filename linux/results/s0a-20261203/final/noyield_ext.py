#!/usr/bin/env python3
"""Final S0a: TODAY without yields (server-only 'no switching' reference) at K=1,2,3,4,8, both load variants.
Own code; imports ../sim.py unchanged and disables only Sim.today_check. usage: noyield_ext.py VARIANT K"""
import sys, os, json, importlib.util
S0A = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location('sim', os.path.join(S0A, 'sim.py'))
sim = importlib.util.module_from_spec(spec); spec.loader.exec_module(sim)
var, K = sys.argv[1], int(sys.argv[2]); BS = float(sys.argv[3]) if len(sys.argv) > 3 else 1.0
sim.Sim.today_check = lambda s: None
reqs, outs = sim.load_stream()
r = sim.Sim('TODAY', sim.make_arrivals(reqs, var, K), outs, BS).run()
out = {k: r.get(k) for k in ('switches', 'idle_with_waiters_s_per_h', 'stall_wall_s_per_h')}
for c in ('short', 'long'):
    out[c] = {k: round(r[c][k], 2) for k in ('mean', 'p95', 'p99')}
print(json.dumps(dict(variant=var, K=K, policy="TODAY-NOYIELD", base_scale=BS, **out)))

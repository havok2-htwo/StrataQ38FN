import json,sys
R=json.load(open('sweep.json'))
B={(r['policy'],r['variant'],r['K'],r['case']):r for r in R}
O={(r['policy'],r['variant'],r['K']):r for r in json.load(open('../sim-results.json')) if r['base_scale']==1.0}
# check base reproduces
bad=[k for k,r in B.items() if k[3]=='base' and (k[0],k[1],k[2]) in O and abs(r['long']['mean']-O[k[:3]]['long']['mean'])>1e-6]
print('base mismatches vs sim-results.json:',bad)
def f(x): return f'{x:.1f}' if x<1000 else f'{x/3600:.1f}h'
cases=['base','cost x0.5','cost x2','read +15%','read -15%','pipe +15%','pipe -15%']
for v in ('compress','superpose','superday'):
  print(f'\n### {v}')
  print('| K | case | rho | TODAY long mean/p95 | SRV-SRPT long mean/p95 | SRV-P4RULE long mean/p95 | P4-PLAN long mean/p95 | P4 vs P4RULE long mean / p95 / p99 / short mean | P4 vs SRPT long p95 | P4RULE vs TODAY long p95 | G1 max (SRPT, P4RULE) |')
  print('|'+'---|'*11)
  for K in (1,2,3,4):
    for c in cases:
      g=lambda p:B.get((p,v,K,c))
      if g('P4-PLAN') is None: continue
      t,s,q,p=g('TODAY'),g('SRV-SRPT'),g('SRV-P4RULE'),g('P4-PLAN')
      d=lambda a,b:f'{100*(a/b-1):+.0f}%'
      G=lambda r:100*r['long']['swcost_per_req']/r['long']['p95']
      print(f"| {K} | {c} | {p['rho_offered']:.2f} | {f(t['long']['mean'])}/{f(t['long']['p95'])} | {f(s['long']['mean'])}/{f(s['long']['p95'])} | {f(q['long']['mean'])}/{f(q['long']['p95'])} | {f(p['long']['mean'])}/{f(p['long']['p95'])} | {d(p['long']['mean'],q['long']['mean'])} / {d(p['long']['p95'],q['long']['p95'])} / {d(p['long']['p99'],q['long']['p99'])} / {d(p['short']['mean'],q['short']['mean'])} | {d(p['long']['p95'],s['long']['p95'])} | {d(q['long']['p95'],t['long']['p95'])} | {G(s):.1f}%, {G(q):.1f}% |")
print('\n### K=8 base')
for v in ('compress','superday'):
  q,p=B[('SRV-P4RULE',v,8,'base')],B[('P4-PLAN',v,8,'base')]
  print(v, 'rho',round(p['rho_offered'],2),'P4RULE long mean',f(q['long']['mean']),'P4',f(p['long']['mean']), f"{100*(p['long']['mean']/q['long']['mean']-1):+.0f}%")

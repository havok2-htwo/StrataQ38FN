import json,os
D=os.path.dirname(os.path.abspath(__file__))
for l in open(f"{D}/det.jsonl"):
    r=json.loads(l); print(f"{r['label']:20s} {r['users']:3d}u agg {r['agg_out_tps']:6.1f} steady {r['agg_out_tps_steady'] or 0:6.1f} dec p50 {r['dec_tps_p50']:5.1f} ttft p50 {r['ttft_p50']:.2f}")

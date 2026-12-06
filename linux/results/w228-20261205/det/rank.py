import json, sys, os
D=os.path.dirname(os.path.abspath(__file__))
def bursts(lab):
    out={}
    for l in open(f"{D}/det.requests.jsonl"):
        r=json.loads(l)
        if r["label"] in (f"w228-{lab}-det", f"w228-{lab}-det2") and r["users"]==16:
            rows=[dict(zip(r["fields"],x)) for x in r["reqs"]]; rows.sort(key=lambda x:x["t_first"])
            key=(r["label"].endswith("det2"), rows[0]["uid"]//1000000)
            for i,x in enumerate(rows): out[(key, x["uid"])]=(i, x["sha256"])
    return out
a,b=bursts(sys.argv[1]),bursts(sys.argv[2])
for k in sorted(set(a)&set(b)):
    ra,rb=a[k],b[k]
    if ra[1]!=rb[1] or ra[0]==0 or rb[0]==0:
        print(k[1], "rank", ra[0], rb[0], "DIFF" if ra[1]!=rb[1] else "same")

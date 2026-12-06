#!/usr/bin/env python3
"""mkvar.py NAME KEY=VAL [KEY=VAL ...] [-KEY]: configs/W228-M2-det-NAME.json (+ .env copy) = W228-M2 with env changes
(KEY=VAL sets, -KEY removes) and its own tier dir."""
import json, shutil, sys
C = "/media/raid0/StrataQ38FN/linux/configs/"
name, ops = sys.argv[1], sys.argv[2:]
d = json.load(open(C + "W228-M2.json"))
for o in ops:
    if o.startswith("-"):
        d["env"].pop(o[1:], None)
    else:
        k, v = o.split("=", 1); d["env"][k] = v
d["env"]["STRATA_CONV_TIER_DIR"] = "/media/raid0/strata-kvspill-w228det"
json.dump(d, open(C + f"W228-M2-det-{name}.json", "w"), indent=1)
shutil.copy(C + "W228-M2.env", C + f"W228-M2-det-{name}.env")
print("wrote", C + f"W228-M2-det-{name}.json", ops)

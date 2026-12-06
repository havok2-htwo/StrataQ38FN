#!/usr/bin/env python3
"""bench_concurrency.py with reply texts: same arguments, plus env BENCH_TEXT_OUT=<file.jsonl> where every reply text
is appended as {"label","sha256","text"} (looked up by the sha256 in the .requests.jsonl sidecar), so two runs that
differ can be compared token by token (first diverging position).  Read-only wrapper: bench_concurrency is unchanged."""
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bench_concurrency as bc  # noqa: E402

_seen = {}


class _Shim:
    def __getattr__(self, k):
        return getattr(hashlib, k)

    @staticmethod
    def sha256(data=b""):
        h = hashlib.sha256(data)
        if len(data) > 40:
            _seen[h.hexdigest()] = data.decode("utf-8", "replace")
        return h


bc.hashlib = _Shim()
rc = 0
try:
    rc = bc.main()
finally:
    out = os.environ.get("BENCH_TEXT_OUT")
    if out:
        lab = sys.argv[sys.argv.index("--label") + 1] if "--label" in sys.argv else ""
        with open(out, "a") as f:
            for k, v in _seen.items():
                f.write(json.dumps({"label": lab, "sha256": k, "text": v}) + "\n")
sys.exit(rc)

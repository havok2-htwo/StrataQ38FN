"""Prefill probe over HTTP for NemoChonk (and any Strata server): long prompts, 1 output token, wall time = prefill.

usage:
  prefill_probe.py --url http://127.0.0.1:8093 [--sizes 4096,32768,100000] [--runs 2] [--label A-ultra-pool]
  prefill_probe.py --url http://127.0.0.1:8093 --url http://127.0.0.1:8094 --parallel --sizes 32768   (both channels at once)

Every prompt starts with a fresh random line, so no prefix cache / parked conversation / SSD tier can serve it: the number is the cold
prefill of N tokens. Sizes are in tokens: one calibration request measures the tokens per filler line (usage.prompt_tokens) first.
prefill tok/s = usage.prompt_tokens / wall time of a max_tokens=1 request (includes HTTP, tokenisation and the first token: at 32K+
that is noise). With --parallel the aggregate is the sum of the tokens over the longest wall time.
One JSON line per measurement -> linux/results/nemochonk-prefill.jsonl (--out). Standard library only.
API key: --api-key-file (default <repo>/api_key.txt if present; the Linux units run without one).
"""
import argparse
import json
import os
import random
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def line(i: int, rnd: random.Random) -> str:
    return (f"Record {i}: shard {rnd.randint(0, 999)} reported {rnd.randint(0, 99999)} reads, {rnd.randint(0, 9999)} writes and a "
            f"p99 latency of {rnd.randint(1, 500)} ms; the cache tier {rnd.choice('ABCDEFGH')} evicted {rnd.randint(0, 5000)} entries.")


def prompt(n_lines: int, seed: int) -> str:
    rnd = random.Random(seed)
    head = f"Session {seed:016x} {time.time_ns()}. The following is a machine log.\n"
    body = "\n".join(line(i, rnd) for i in range(n_lines))
    return head + body + "\n\nIn one word: which cache tier letter appears most often?"


def ask(url: str, model: str, text: str, key: str, timeout: float) -> dict:
    body = {"model": model, "messages": [{"role": "user", "content": text}], "max_tokens": 1, "temperature": 0,
            "stream": False, "reasoning_effort": "none"}
    req = urllib.request.Request(url.rstrip("/") + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {key}"} if key else {})})
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        j = json.loads(r.read())
    dt = time.perf_counter() - t0
    u = j.get("usage") or {}
    cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens")
    return {"url": url, "prompt_tokens": int(u.get("prompt_tokens") or 0), "cached_tokens": cached, "wall_s": round(dt, 3),
            "prefill_tps": round(int(u.get("prompt_tokens") or 0) / dt, 1) if dt > 0 else None}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", action="append", required=True)
    ap.add_argument("--sizes", default="4096,32768,100000", help="prompt sizes in tokens")
    ap.add_argument("--runs", type=int, default=2)
    ap.add_argument("--parallel", action="store_true", help="send each size to all --url at the same time")
    ap.add_argument("--model", default="nemochonk-ultra")
    ap.add_argument("--label", default="")
    ap.add_argument("--timeout", type=float, default=1800)
    ap.add_argument("--out", default=str(ROOT / "linux" / "results" / "nemochonk-prefill.jsonl"))
    ap.add_argument("--api-key-file", default=str(ROOT / "api_key.txt"))
    a = ap.parse_args()
    key = Path(a.api_key_file).read_text(encoding="utf-8").strip() if a.api_key_file and Path(a.api_key_file).exists() else ""
    sizes = [int(s) for s in a.sizes.split(",") if s.strip()]
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)

    # calibration (also warms every server): tokens per filler line
    cal_lines = 200
    per_line = None
    for u in a.url:
        r = ask(u, a.model, prompt(cal_lines, random.getrandbits(63)), key, a.timeout)
        per_line = per_line or max(1.0, (r["prompt_tokens"] - 30) / cal_lines)
        print(f"calibration {u}: {r['prompt_tokens']} tokens in {r['wall_s']} s ({per_line:.1f} tokens/line)", flush=True)

    for size in sizes:
        n_lines = max(1, int((size - 30) / per_line))
        for run in range(a.runs):
            texts = {u: prompt(n_lines, random.getrandbits(63)) for u in a.url}
            targets = a.url
            if a.parallel:
                res: dict = {}
                def one(u):
                    try:
                        res[u] = ask(u, a.model, texts[u], key, a.timeout)
                    except Exception as e:  # noqa: BLE001
                        res[u] = {"url": u, "error": str(e)}
                ts = [threading.Thread(target=one, args=(u,)) for u in targets]
                t0 = time.perf_counter()
                for t in ts:
                    t.start()
                for t in ts:
                    t.join()
                wall = time.perf_counter() - t0
                tok = sum(r.get("prompt_tokens", 0) for r in res.values())
                rec = {"label": a.label, "size": size, "run": run, "mode": "parallel", "per_url": list(res.values()),
                       "wall_s": round(wall, 3), "aggregate_tps": round(tok / wall, 1)}
                print(f"{size:>7} run {run}: aggregate {rec['aggregate_tps']} tok/s over {len(targets)} servers "
                      f"({', '.join(str(r.get('prefill_tps', r.get('error'))) for r in res.values())})", flush=True)
            else:
                for u in targets:
                    r = ask(u, a.model, texts[u], key, a.timeout)
                    rec = {"label": a.label, "size": size, "run": run, "mode": "single", **r}
                    print(f"{size:>7} run {run} {u}: {r['prompt_tokens']} tok, {r['wall_s']} s = {r['prefill_tps']} tok/s"
                          f"{'' if not r['cached_tokens'] else ' (cached ' + str(r['cached_tokens']) + ': NOT cold)'}", flush=True)
                    rec["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                    with out.open("a", encoding="utf-8") as f:
                        f.write(json.dumps(rec) + "\n")
                continue
            rec["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            with out.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec) + "\n")
    print(f"written: {out}")


if __name__ == "__main__":
    main()

"""Load test for one OpenAI-compatible server: N chats at once, the same prompts for every engine (Strata, vLLM/Merlin).

  bench_parallel.py --url http://127.0.0.1:8091 --out r.jsonl [--n 1,2,4,8] [--prompt-tokens 4000] [--max-tokens 400] [--alone] [--long 50000]

Per round: sum_of_streams (the streams' own decode rates added up, the figure Merlin's bench card gives), round_tps (all output tokens over
the whole round, reading included), tok/s per stream, first-token time, longest and p95 gap between two pieces of a stream.
all_decoding_s = how long all streams were decoding at the same time; close to 0 means that sum_of_streams says little.
--alone first runs every prompt by itself, twice (cold, then from the prefix cache, which is where the parallel rounds start from), and
compares the texts of the parallel rounds with the second run (greedy): "same" must equal the number of streams on an engine whose
answers do not depend on other requests. --long T adds one prompt of about T tokens that is read while the other streams are decoding. Prompts differ from their first line on, so no
prefix cache helps, and each round uses new ones unless --alone asks for a comparison.
"""
import argparse
import json
import random
import statistics
import threading
import time
import urllib.request

ap = argparse.ArgumentParser()
ap.add_argument("--url", required=True)
ap.add_argument("--out", required=True)
ap.add_argument("--n", default="1,2,4,8")
ap.add_argument("--prompt-tokens", type=int, default=4000)
ap.add_argument("--max-tokens", type=int, default=400)
ap.add_argument("--temperature", type=float, default=0.0)
ap.add_argument("--alone", action="store_true")
ap.add_argument("--long", type=int, default=0)
ap.add_argument("--timeout", type=int, default=240)
a = ap.parse_args()

WORDS = ("harbour engine winter ledger copper valley signal orchard bridge lantern granite meadow turbine archive compass ribbon "
         "kettle glacier anchor pepper marble falcon timber canyon velvet beacon saddle cobalt thunder willow").split()
TASKS = ("Write a Python module with a thread-safe LRU cache, a time-to-live per entry and unit tests.",
         "Explain in detail how a steam turbine works and where its losses come from.",
         "Write a long story about a lighthouse keeper who finds a map.",
         "Write a C++ class for a ring buffer with one producer and one consumer, with comments and a test program.",
         "Compare three ways to store time series data and recommend one, with reasons.",
         "Erkläre ausführlich, wie ein Containerschiff be- und entladen wird.",
         "Write a SQL schema for a library with loans and reservations and ten typical queries.",
         "Describe a week-long hiking tour through the Alps, day by day.")
model = json.load(urllib.request.urlopen(a.url + "/v1/models", timeout=10))["data"][0]["id"]


def prompt(seed, tokens):
    r = random.Random(seed)
    n = max(0, int(tokens / 1.35))      # about 1.35 tokens per word of this list; the real count is in the usage figures
    filler = " ".join(r.choice(WORDS) for _ in range(n))
    return f"Note {seed}. The following word list has no meaning, ignore it.\n{filler}\n\nTask: {TASKS[seed % len(TASKS)]} Answer in at least 600 words."


def ask(seed, tokens, max_tokens, res, key, started=None):
    body = {"model": model, "messages": [{"role": "user", "content": prompt(seed, tokens)}], "max_tokens": max_tokens,
            "temperature": a.temperature, "stream": True, "stream_options": {"include_usage": True}, "reasoning_effort": "none"}
    if a.temperature > 0:
        body["seed"] = seed
    req = urllib.request.Request(a.url + "/v1/chat/completions", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    t0, times, text, usage, err = time.perf_counter(), [], "", {}, None
    try:
        with urllib.request.urlopen(req, timeout=a.timeout) as r:
            for raw in r:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:") or line == "data: [DONE]":
                    continue
                j = json.loads(line[5:])
                err = str(j["error"])[:200] if j.get("error") else err
                usage = j.get("usage") or usage
                for c in j.get("choices") or []:
                    d = c.get("delta") or {}
                    piece = (d.get("content") or "") + (d.get("reasoning_content") or d.get("reasoning") or "")
                    if piece:
                        times.append(time.perf_counter())
                        text += piece
                        if started is not None and len(times) == 1:
                            started.release()
    except Exception as e:  # noqa: BLE001
        err = repr(e)
    if started is not None and not times:
        started.release()       # never leave the main thread waiting for a stream that failed
    n = int(usage.get("completion_tokens") or 0)
    gaps = sorted(b - x for x, b in zip(times, times[1:]))
    res[key] = {"seed": seed, "in": int(usage.get("prompt_tokens") or 0), "out": n, "t0": t0, "first": times[0] if times else None,
                "last": times[-1] if times else None, "gap_max": gaps[-1] if gaps else None, "gap_p95": gaps[int(len(gaps) * .95)] if gaps else None,
                "text": text, "error": err}


def round_(label, seeds, long_tokens=0):
    res, started = {}, threading.Semaphore(0)
    th = [threading.Thread(target=ask, args=(s, a.prompt_tokens, a.max_tokens, res, s, started)) for s in seeds]
    for t in th:
        t.start()
    if long_tokens:
        for _ in seeds:
            started.acquire()
        lt = threading.Thread(target=ask, args=(900 + len(seeds), long_tokens, 16, res, "long"))
        lt.start()
        th.append(lt)
    for t in th:
        t.join()
    long_r = res.pop("long", None)
    ok = [r for r in res.values() if r["first"] and r["out"] > 1 and not r["error"] and r["last"] > r["first"]]
    out = {"label": label, "streams": len(seeds), "ok": len(ok), "errors": [r["error"] for r in res.values() if r["error"]]}
    if ok:
        rate = [(r["out"] - 1) / (r["last"] - r["first"]) for r in ok]
        lo, hi = max(r["first"] for r in ok), min(r["last"] for r in ok)
        out.update(prompt_tokens=round(statistics.mean(r["in"] for r in ok)), out_tokens=sum(r["out"] for r in ok),
                   sum_of_streams=round(sum(rate), 1), per_stream=round(statistics.mean(rate), 1),
                   all_decoding_s=round(max(0, hi - lo), 2),
                   round_tps=round(sum(r["out"] for r in ok) / (max(r["last"] for r in ok) - min(r["t0"] for r in ok)), 1),
                   ttft_mean=round(statistics.mean(r["first"] - r["t0"] for r in ok), 3), ttft_max=round(max(r["first"] - r["t0"] for r in ok), 3),
                   gap_p95_ms=round(1000 * max(r["gap_p95"] or 0 for r in ok), 1), gap_max_ms=round(1000 * max(r["gap_max"] or 0 for r in ok), 1))
    if long_r:
        out["long"] = {"in": long_r["in"], "ttft": round(long_r["first"] - long_r["t0"], 3) if long_r["first"] else None, "error": long_r["error"]}
        if long_r["first"]:
            out["long"]["read_tps"] = round(long_r["in"] / (long_r["first"] - long_r["t0"]), 1)
    return out, res


def show(o):
    with open(a.out, "a", encoding="utf-8") as f:
        f.write(json.dumps(o, ensure_ascii=False) + "\n")
    print("  " + json.dumps({k: v for k, v in o.items() if k != "texts"}, ensure_ascii=False), flush=True)


ns = [int(x) for x in a.n.split(",")]
alone = {}
if a.alone:
    for s in range(max(ns)):
        _, cold = round_(f"cold-{s}", [s])
        o, r = round_(f"alone-{s}", [s])
        alone[s] = r[s]["text"]
        o["cold_ttft"] = round(cold[s]["first"] - cold[s]["t0"], 3) if cold[s]["first"] else None
        o["cold_same"] = cold[s]["text"] == alone[s]
        o["texts"] = {s: r[s]["text"][:400]}
        show(o)
for k, n in enumerate(ns):
    seeds = list(range(n)) if a.alone else [100 * (k + 1) + i for i in range(n)]
    o, r = round_(f"n{n}", seeds)
    if a.alone:
        o["same"] = sum(bool(r[s]["text"]) and r[s]["text"] == alone[s] for s in seeds)
        o["first_difference"] = {s: next((i for i, (x, y) in enumerate(zip(r[s]["text"], alone[s])) if x != y), min(len(r[s]["text"]), len(alone[s])))
                                 for s in seeds if r[s]["text"] != alone[s]}
    o["texts"] = {s: r[s]["text"][:400] for s in seeds}
    show(o)
if a.long:
    n = max(1, max(ns) - 1)
    o, r = round_(f"n{n}+read{a.long}", [700 + i for i in range(n)], a.long)
    show(o)

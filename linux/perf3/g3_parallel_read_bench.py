#!/usr/bin/env python3
"""Measure parallel prompt reading against the owner's criterion (Performance3.0).

Criterion: N cold reads at the same time each get about 1/N of the solo read speed, their SUM stays
near 100 % of a solo read, and slots that are answering keep decoding meanwhile.

Phases (each with fresh, never seen text, so every read is cold):
  1. decode alone      D answer streams, no read             -> decode tok/s per stream (reference)
  2. solo read         1 cold read of T tokens               -> solo read tok/s
  3. solo read + D     1 cold read beside D answer streams   -> read tok/s, decode tok/s during the read
  4. N reads + D       N cold reads beside D answer streams  -> each read's tok/s and share, the sum,
                                                                the finish order, decode tok/s during the reads

A read is a request with max_tokens 1; its time is the prompt read (plus one token).
Decode speed is counted from the streams inside the read window (characters, turned into tokens
with each stream's own completion_tokens; a stream that ends starts again).

Reading one after another ALSO gives "sum = 100 %" and "the last one at 1/N". Two more signs show
whether the reads really ran side by side: the FIRST read finishes late (near the end, not after
1/N of the time), and the server's /metrics shows several slots whose prompt_read grows at once.

Standard library only.  Example (test port):
  python g3_parallel_read_bench.py --url http://127.0.0.1:8091 --reads 4 --tokens 60000 --decoders 4
"""
import argparse
import json
import random
import sys
import threading
import time
import urllib.request

WORDS = ["apple", "river", "stone", "cloud", "garden", "window", "silver", "forest",
         "engine", "paper", "light", "mountain", "ocean", "table", "yellow", "bridge"]


def words(seed, n):
    rnd = random.Random(seed)
    return " ".join(rnd.choice(WORDS) for _ in range(max(1, n)))


def messages(seed, tokens):
    """A prompt of about `tokens` tokens as many 400-token messages (the last one from the user)."""
    out, left, i = [], tokens, 0
    while left > 0:
        size = min(400, left)
        out.append({"role": "user" if i % 2 == 0 else "assistant", "content": words(f"{seed}/{i}", max(1, size - 5))})
        left -= size
        i += 1
    out[-1]["role"] = "user"
    return out


def post(url, key, body, timeout, on_delta=None, holder=None):
    req = urllib.request.Request(url.rstrip("/") + "/v1/chat/completions", data=json.dumps(body).encode(), method="POST")
    req.add_header("Content-Type", "application/json")
    if key:
        req.add_header("Authorization", "Bearer " + key)
    res = {"start": time.time(), "end": None, "usage": None, "error": None}
    try:
        with urllib.request.urlopen(req, timeout=timeout) as f:
            if holder is not None:
                holder["resp"] = f
            for raw in f:
                if not raw.startswith(b"data: {"):
                    continue
                try:
                    j = json.loads(raw[6:])
                except ValueError:
                    continue
                for ch in j.get("choices") or []:
                    d = ch.get("delta") or {}
                    text = d.get("content") or d.get("reasoning_content")
                    if on_delta and text:
                        on_delta(time.time(), len(text))
                if j.get("usage"):
                    res["usage"] = j["usage"]
    except Exception as e:  # noqa: BLE001 - a benchmark records the failure and goes on
        res["error"] = f"{type(e).__name__}: {e}"
    res["end"] = time.time()
    return res


class Decoder(threading.Thread):
    """One answering slot. A stream that ends starts again, so the load stays the same until stop().

    The server packs several tokens into one data block, so deltas are counted in characters and
    turned into tokens with each finished stream's own figure (completion_tokens / characters)."""

    def __init__(self, args, tag):
        super().__init__(daemon=True)
        self.args, self.tag = args, tag
        self.streams = []            # one dict per request: {"stamps": [(time, chars)], "tokens": n or None}
        self.halt = threading.Event()
        self.holder = {}

    def run(self):
        n = 0
        while not self.halt.is_set():
            cur = {"stamps": [], "tokens": None}
            self.streams.append(cur)
            body = {"model": "bench", "stream": True, "stream_options": {"include_usage": True}, "temperature": 0.7,
                    "max_tokens": self.args.decode_tokens, "chat_template_kwargs": {"enable_thinking": False},
                    "messages": [{"role": "user", "content": f"({self.tag}/{n}) Write the numbers from 1 to 100000, one number per line, nothing else."}]}
            r = post(self.args.url, self.args.api_key, body, self.args.timeout, lambda t, c, cur=cur: cur["stamps"].append((t, c)), self.holder)
            if r["usage"]:
                cur["tokens"] = r["usage"].get("completion_tokens")
            n += 1
            if r["error"] and not self.halt.is_set():
                time.sleep(0.5)

    def produced(self):
        return sum(len(st["stamps"]) for st in self.streams)

    def stop(self):
        self.halt.set()
        try:
            self.holder["resp"].close()      # the client goes away: the server stops this answer
        except Exception:  # noqa: BLE001
            pass

    def rate(self, t0, t1):
        done = [(st["tokens"], sum(c for _, c in st["stamps"])) for st in self.streams if st["tokens"] and st["stamps"]]
        per_char = (sum(t for t, _ in done) / max(1, sum(c for _, c in done))) if done else 1.0
        tokens = 0.0
        for st in self.streams:
            chars = sum(c for _, c in st["stamps"])
            k = (st["tokens"] / chars) if st["tokens"] and chars else per_char
            tokens += k * sum(c for t, c in st["stamps"] if t0 <= t <= t1)
        return tokens / max(1e-6, t1 - t0)


class ReaderWatch(threading.Thread):
    """Polls Strata's /metrics: how many slots advance their prompt_read between two polls."""

    def __init__(self, url):
        super().__init__(daemon=True)
        self.url, self.halt, self.samples, self.seen = url.rstrip("/") + "/metrics", threading.Event(), [], {}

    def run(self):
        while not self.halt.is_set():
            try:
                m = json.load(urllib.request.urlopen(self.url, timeout=3))
                now, moving = {}, 0
                for sl in (m.get("live") or {}).get("slots") or []:
                    if sl.get("state") == "reading" and sl.get("prompt_read") is not None:
                        now[sl["slot"]] = sl["prompt_read"]
                        if sl["slot"] in self.seen and sl["prompt_read"] > self.seen[sl["slot"]]:
                            moving += 1
                if self.seen or now:
                    self.samples.append(moving)
                self.seen = now
            except Exception:  # noqa: BLE001 - optional: other servers have no /metrics
                pass
            self.halt.wait(0.5)

    def summary(self):
        return (max(self.samples), sum(self.samples) / len(self.samples)) if self.samples else (None, None)


def start_decoders(args, n, tag):
    ds = [Decoder(args, f"{tag}-{i}") for i in range(n)]
    for d in ds:
        d.start()
    # Let every stream produce output before the reads begin.
    limit = time.time() + 60
    while time.time() < limit and any(d.produced() < args.decode_lead for d in ds):
        time.sleep(0.1)
    return ds


def stop_decoders(ds):
    for d in ds:
        d.stop()
    for d in ds:
        d.join(10)
    if ds:
        time.sleep(2.0)                      # let the server take the cancelled answers down


def read(args, seed, out, index, delay=0.0):
    if delay > 0:
        time.sleep(delay)
    body = {"model": "bench", "stream": True, "stream_options": {"include_usage": True}, "temperature": 0.1, "max_tokens": 1,
            "chat_template_kwargs": {"enable_thinking": False}, "messages": messages(seed, args.tokens)}
    r = post(args.url, args.api_key, body, args.timeout)
    u = r["usage"] or {}
    out[index] = {"start": r["start"], "end": r["end"], "dur": r["end"] - r["start"], "error": r["error"],
                  "prompt": u.get("prompt_tokens"), "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens")}


def phase_reads(args, run_id, name, n_reads, n_dec):
    ds = start_decoders(args, n_dec, name) if n_dec else []
    out = [None] * n_reads
    watch = ReaderWatch(args.url)
    watch.start()
    ths = [threading.Thread(target=read, args=(args, f"{run_id}/{name}/{i}", out, i, i * args.stagger), daemon=True) for i in range(n_reads)]
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    watch.halt.set()
    t0, t1 = min(r["start"] for r in out), max(r["end"] for r in out)
    stop_decoders(ds)
    return {"name": name, "reads": out, "t0": t0, "t1": t1, "decode": [d.rate(t0, t1) for d in ds], "moving": watch.summary()}


def mean(values):
    return sum(values) / len(values) if values else 0.0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="http://127.0.0.1:8091")
    ap.add_argument("--api-key", default="")
    ap.add_argument("--reads", type=int, default=4, help="N cold reads at the same time")
    ap.add_argument("--tokens", type=int, default=60000, help="size of each cold read")
    ap.add_argument("--decoders", type=int, default=4, help="D answer streams beside the reads")
    ap.add_argument("--decode-tokens", type=int, default=4000, help="max_tokens of one answer; a stream that ends starts again")
    ap.add_argument("--decode-lead", type=int, default=20, help="data blocks every stream must have produced before the reads start")
    ap.add_argument("--stagger", type=float, default=0.0, help="seconds between the starts of the N reads")
    ap.add_argument("--timeout", type=float, default=1800.0)
    ap.add_argument("--pass-sum", type=float, default=0.90, help="criterion: sum of the N reads / solo read in the same setting")
    ap.add_argument("--pass-share", type=float, default=0.70, help="criterion: the slowest read's share of the fair share 1/N")
    ap.add_argument("--pass-first", type=float, default=0.80, help="criterion: the first read finishes no earlier than this share of the whole time (side by side, not one after another)")
    ap.add_argument("--pass-decode", type=float, default=0.0, help="criterion (optional): decode during the reads / decode alone, e.g. 0.4")
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    run_id = f"prb{int(time.time())}"
    report = {"run_id": run_id, "url": args.url, "reads": args.reads, "tokens": args.tokens, "decoders": args.decoders,
              "utc": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())}

    def tok(r):
        return (r["prompt"] or args.tokens) - (r["cached"] or 0)

    # 1. decode alone
    dec_alone = 0.0
    if args.decoders:
        ds = start_decoders(args, args.decoders, "ref")
        t0 = time.time()
        time.sleep(8)
        t1 = time.time()
        stop_decoders(ds)
        ref = [d.rate(t0, t1) for d in ds]
        dec_alone = mean(ref)
        print(f"1 decode alone: {args.decoders} streams, {dec_alone:.1f} tok/s each (sum {sum(ref):.0f})")
        report["decode_alone"] = ref

    # 2. solo read
    solo = phase_reads(args, run_id, "solo", 1, 0)
    r = solo["reads"][0]
    solo_rate = tok(r) / r["dur"]
    print(f"2 solo read: {tok(r)} new tokens in {r['dur']:.1f} s = {solo_rate:.0f} tok/s {r['error'] or ''}")
    report["solo"] = {"rate": solo_rate, "dur": r["dur"], "prompt": r["prompt"], "cached": r["cached"]}

    # 3. solo read beside D decoders
    base_rate = solo_rate
    if args.decoders:
        p = phase_reads(args, run_id, "solo+dec", 1, args.decoders)
        r = p["reads"][0]
        base_rate = tok(r) / r["dur"]
        d_mean = mean(p["decode"])
        print(f"3 solo read beside {args.decoders} streams: {base_rate:.0f} tok/s ({base_rate / solo_rate:.0%} of solo); "
              f"decode {d_mean:.1f} tok/s each ({d_mean / max(1e-6, dec_alone):.0%} of alone)")
        report["solo_dec"] = {"rate": base_rate, "decode": p["decode"]}

    # 4. N reads beside D decoders
    p = phase_reads(args, run_id, "par", args.reads, args.decoders)
    wall = p["t1"] - p["t0"]
    total_new = sum(tok(r) for r in p["reads"])
    sum_rate = total_new / wall
    print(f"4 {args.reads} reads at once" + (f" beside {args.decoders} streams" if args.decoders else "")
          + f": {total_new} new tokens in {wall:.1f} s = {sum_rate:.0f} tok/s in sum ({sum_rate / base_rate:.0%} of the solo read in the same setting)")
    order = sorted(range(args.reads), key=lambda i: p["reads"][i]["end"])
    shares = []
    for i in order:
        r = p["reads"][i]
        rate = tok(r) / r["dur"]
        shares.append(rate / (base_rate / args.reads))
        print(f"    read {i}: start +{r['start'] - p['t0']:.1f} s, done +{r['end'] - p['t0']:.1f} s, {rate:.0f} tok/s = {rate / base_rate:.0%} of solo "
              f"(fair share {1 / args.reads:.0%}), cached {r['cached']} {r['error'] or ''}")
    first, last = p["reads"][order[0]]["end"] - p["t0"], p["reads"][order[-1]]["end"] - p["t0"]
    print(f"    finish spread: first after {first:.1f} s, last after {last:.1f} s (one after another the first would be done after ~{wall / args.reads:.1f} s)")
    mv_max, mv_mean = p["moving"]
    if mv_max is not None:
        print(f"    /metrics: slots advancing their read at the same time: max {mv_max}, mean {mv_mean:.1f}")
    if args.decoders:
        d_mean = mean(p["decode"])
        print(f"    decode during the reads: {d_mean:.1f} tok/s each ({d_mean / max(1e-6, dec_alone):.0%} of alone)")
        report["par_decode"] = p["decode"]
    report["par"] = {"sum_rate": sum_rate, "wall": wall, "first_done": first, "moving": p["moving"],
                     "reads": [{k: r[k] for k in ("start", "end", "dur", "prompt", "cached", "error")} for r in p["reads"]]}

    ok_sum = sum_rate / base_rate >= args.pass_sum
    ok_share = min(shares) >= args.pass_share
    side_by_side = args.reads < 2 or args.stagger > 0 or first / wall >= args.pass_first
    # Where the server shows its slots: at least two of them must have advanced a read at once.
    seen_parallel = mv_max is None or args.reads < 2 or mv_max >= 2
    dec_share = (mean(p["decode"]) / max(1e-6, dec_alone)) if args.decoders else 1.0
    ok_decode = dec_share >= args.pass_decode
    errors = [r["error"] for r in p["reads"] if r["error"]]
    verdict = "PASS" if ok_sum and ok_share and side_by_side and seen_parallel and ok_decode and not errors else "FAIL"
    print()
    print(f"criterion: sum {sum_rate / base_rate:.0%} (needs >= {args.pass_sum:.0%}) | slowest read {min(shares):.0%} of its fair share (needs >= {args.pass_share:.0%}) | "
          f"first read done after {first / wall:.0%} of the time (side by side needs >= {args.pass_first:.0%}"
          + (", not judged with --stagger" if args.stagger > 0 else "") + ")"
          + ("" if mv_max is None else f" | slots reading at once: max {mv_max} (needs >= 2)")
          + (f" | decode {dec_share:.0%} of alone (needs >= {args.pass_decode:.0%})" if args.decoders and args.pass_decode > 0 else "")
          + f" | errors {len(errors)} -> {verdict}")
    report["verdict"] = verdict
    if args.out:
        json.dump(report, open(args.out, "w", encoding="utf-8"), indent=1, default=str)


if __name__ == "__main__":
    main()

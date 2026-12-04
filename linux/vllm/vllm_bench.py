#!/usr/bin/env python3
"""vllm_bench.py - small OpenAI-compatible bench client for the vLLM Qwen4 test window (window-vllm-qwen4.sh).

Standard library only (urllib, streaming SSE).  Talks to ONE test server, 127.0.0.1:8091 by default; any URL on port
8090 (production Strata) is refused with exit code 2.

  smoke    --url U --model M --out smoke.json
           three chat checks: German answer (thinking off), one tool call (get_weather, tool_choice auto, qwen4 tool
           parser), reasoning parser (thinking on: reasoning field filled, no <think> tags in content).
           exit 0 = all PASS, 1 = a check failed (the window logs it and measures anyway).
  decode   --url U --model M --levels 1,4,8 --max-tokens 512 --rounds 2 --out decode.json
           N concurrent streaming chat requests (distinct ~120-token prompts, thinking off, temperature 0,
           ignore_eos so every stream runs max_tokens), per level and round: aggregate out tok/s (sum of completion
           tokens / wall), per-stream decode tok/s ((tokens-1) / (last - first token)), TTFT.  /metrics before and
           after: speculative decoding accepted / drafted tokens (MTP acceptance) for the whole decode block.
  prefill  --url U --model M --sizes 8000,32000,100000 --reps 1 --out prefill.json
           one request at a time, a never-seen random-word prompt of ~size tokens (calibrated with POST /tokenize),
           max_tokens 1 on /v1/completions, streaming: TTFT and prompt tok/s (usage.prompt_tokens / TTFT); then the
           same prompt again (warm: prefix-cache hit TTFT).
  metrics  --url U --out metrics.txt     raw /metrics + one '==>' line (spec decode, prefix cache counters)
  summary  --dir RESULTS_DIR             summary.md from <arm>/{arm.json,smoke.json,decode.json,prefill.json,...}
  --self-test                            offline checks of the SSE parser, stats and the 8090 refusal

Every network subcommand takes --deadline EPOCH: work that would start after it is skipped (logged), so the window's
time cap holds.  Result lines start with '==>' (the window copies them into window.log).
"""
import argparse
import json
import os
import random
import re
import statistics
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

PROD_PORT = 8090
WORDS = ("time year people way day man thing woman life child world school state family student group country "
         "problem hand part place case week company system program question work government number night point home "
         "water room mother area money story fact month lot right study book eye job word business issue side kind "
         "head house service friend father power hour game line end member law car city community name president "
         "team minute idea kid body information back parent face others level office door health person art war "
         "history party result change morning reason research girl guy moment air teacher force education river "
         "mountain bridge garden window silver forest engine paper light ocean table yellow stone cloud apple music "
         "market winter summer letter garden island valley signal energy planet machine theory method answer").split()
TOPICS = ["the history of bridges", "how rivers shape valleys", "the economics of small bakeries", "glacier physics",
          "medieval trade routes", "the design of mechanical clocks", "coral reef ecology", "railway signalling",
          "the chemistry of bread", "volcanic islands", "early printing presses", "bird migration",
          "wind turbine engineering", "the life of honey bees", "lighthouse construction", "desert agriculture"]


def say(msg):
    print(msg, flush=True)


def check_url(url):
    u = urllib.parse.urlparse(url)
    port = u.port or (443 if u.scheme == "https" else 80)
    if port == PROD_PORT:
        say(f"==> refusing {url}: port {PROD_PORT} is production Strata FAIL")
        sys.exit(2)
    return url.rstrip("/")


def post_json(url, body, timeout=600):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def get_text(url, timeout=30):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read().decode(errors="replace")


def sse_events(lines):
    """Yield the JSON objects of an SSE stream (iterable of bytes / str lines); stops at [DONE]."""
    for raw in lines:
        line = raw.decode(errors="replace") if isinstance(raw, bytes) else raw
        line = line.strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            return
        try:
            yield json.loads(data)
        except ValueError:
            continue


def stream_request(url, body, timeout=900):
    """POST a streaming request; returns dict with t0, t_first, t_last, chunks, usage, text, reasoning, error."""
    body = dict(body, stream=True, stream_options={"include_usage": True})
    res = {"t0": time.time(), "t_first": None, "t_last": None, "chunks": 0, "usage": None, "text": "",
           "reasoning": "", "error": None, "finish": None}
    try:
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            for ev in sse_events(r):
                now = time.time()
                if ev.get("usage"):
                    res["usage"] = ev["usage"]
                for ch in ev.get("choices") or []:
                    piece = ch.get("text")
                    d = ch.get("delta") or {}
                    if piece is None:
                        piece = d.get("content")
                    rpiece = d.get("reasoning_content") or d.get("reasoning")
                    if piece or rpiece or d.get("tool_calls"):
                        if res["t_first"] is None:
                            res["t_first"] = now
                        res["t_last"] = now
                        res["chunks"] += 1
                        res["text"] += piece or ""
                        res["reasoning"] += rpiece or ""
                    if ch.get("finish_reason"):
                        res["finish"] = ch["finish_reason"]
    except (urllib.error.URLError, OSError, ValueError) as e:
        res["error"] = f"{type(e).__name__}: {e}"
    res["t_end"] = time.time()
    return res


def pct(v, q):
    if not v:
        return None
    s = sorted(v)
    k = (len(s) - 1) * q
    lo = int(k)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def r2(x, n=2):
    return None if x is None else round(x, n)


def past(deadline, need=0):
    return deadline and time.time() + need > deadline


# ---------------------------------------------------------------- smoke
def chat(base, model, messages, max_tokens, thinking=None, tools=None, timeout=600):
    body = {"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": 0}
    if thinking is not None:
        body["chat_template_kwargs"] = {"enable_thinking": thinking}
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"
    t0 = time.time()
    r = post_json(base + "/v1/chat/completions", body, timeout=timeout)
    return r, time.time() - t0


GERMAN = {"der", "die", "das", "und", "ist", "ein", "eine", "nicht", "mit", "von", "zu", "auf", "für", "sich", "dem",
          "den", "werden", "wird", "sind", "auch", "es", "im", "bei", "oder", "aus"}


def german_score(text):
    w = re.findall(r"[a-zäöüß]+", text.lower())
    return (sum(1 for x in w if x in GERMAN) / len(w)) if w else 0.0


def cmd_smoke(a):
    base = check_url(a.url)
    out = {"checks": {}}
    ok_all = True

    def run(name, fn):
        nonlocal ok_all
        if past(a.deadline, 30):
            say(f"==> smoke {name}: SKIP (deadline) WARN")
            out["checks"][name] = {"verdict": "SKIP"}
            ok_all = False
            return
        try:
            v = fn()
        except Exception as e:                                       # noqa: BLE001 - every failure is a FAIL line
            v = {"verdict": "FAIL", "why": f"{type(e).__name__}: {e}"[:400]}
        out["checks"][name] = v
        ok_all = ok_all and v["verdict"] == "PASS"
        say(f"==> smoke {name}: {v.get('note', v.get('why', ''))} {v['verdict']}")

    def german():
        r, dt = chat(base, a.model, [{"role": "user", "content": "Erkläre in zwei bis drei Sätzen auf Deutsch, was ein "
                                     "Mixture-of-Experts-Sprachmodell ist."}], 1500, thinking=False)
        m = r["choices"][0]["message"]
        txt = m.get("content") or ""
        g = german_score(txt)
        ok = len(txt.strip()) >= 40 and g >= 0.08 and "<think>" not in txt
        return {"verdict": "PASS" if ok else "FAIL", "seconds": r2(dt), "german_score": r2(g, 3), "content": txt[:1200],
                "usage": r.get("usage"), "note": f"{len(txt)} chars, German word share {g:.2f}, {dt:.1f} s: "
                f"{txt[:120]!r}", **({} if ok else {"why": f"content {txt[:200]!r} (German share {g:.2f})"})}

    def tool():
        tools = [{"type": "function", "function": {
            "name": "get_weather", "description": "Aktuelles Wetter für eine Stadt abrufen.",
            "parameters": {"type": "object", "properties": {"city": {"type": "string", "description": "Stadtname"}},
                           "required": ["city"]}}}]
        r, dt = chat(base, a.model, [{"role": "user", "content": "Wie ist das Wetter gerade in Leipzig? Benutze das Tool."}],
                     2048, tools=tools)
        m = r["choices"][0]["message"]
        calls = m.get("tool_calls") or []
        name = args = None
        if calls:
            f = calls[0].get("function") or {}
            name = f.get("name")
            try:
                args = json.loads(f.get("arguments") or "{}")
            except ValueError:
                args = f.get("arguments")
        ok = name == "get_weather" and isinstance(args, dict) and "leipzig" in str(args.get("city", "")).lower()
        return {"verdict": "PASS" if ok else "FAIL", "seconds": r2(dt), "tool_calls": calls,
                "finish_reason": r["choices"][0].get("finish_reason"), "content": (m.get("content") or "")[:600],
                "note": f"tool_calls {len(calls)}: {name}({json.dumps(args, ensure_ascii=False)}) finish "
                        f"{r['choices'][0].get('finish_reason')}, {dt:.1f} s",
                **({} if ok else {"why": f"tool_calls {calls!r:.300} content {(m.get('content') or '')[:200]!r}"})}

    def reasoning():
        r, dt = chat(base, a.model, [{"role": "user", "content": "Wie viele Buchstaben 'e' hat das Wort 'Erdbeere'? "
                                     "Denk kurz nach und antworte dann mit einer Zahl."}], 3072, thinking=True)
        m = r["choices"][0]["message"]
        rs = m.get("reasoning_content") or m.get("reasoning") or ""
        txt = m.get("content") or ""
        ok = len(rs.strip()) > 0 and "<think>" not in txt and "</think>" not in txt and len(txt.strip()) > 0
        return {"verdict": "PASS" if ok else "FAIL", "seconds": r2(dt), "reasoning_chars": len(rs), "content": txt[:600],
                "reasoning_head": rs[:400], "usage": r.get("usage"), "finish_reason": r["choices"][0].get("finish_reason"),
                "note": f"reasoning {len(rs)} chars, content {txt.strip()[:60]!r}, finish "
                        f"{r['choices'][0].get('finish_reason')}, {dt:.1f} s",
                **({} if ok else {"why": f"reasoning {len(rs)} chars, content {txt[:200]!r}"})}

    run("german", german)
    run("tool", tool)
    run("reasoning", reasoning)
    out["verdict"] = "PASS" if ok_all else "FAIL"
    json.dump(out, open(a.out, "w"), indent=1, ensure_ascii=False)
    say(f"==> smoke: {out['verdict']}")
    return 0 if ok_all else 1


# ---------------------------------------------------------------- metrics
METRIC_RE = re.compile(r"^([a-zA-Z_:][a-zA-Z0-9_:]*)(\{[^}]*\})?\s+([-+0-9.eE]+|NaN|\+Inf|-Inf)\s*$")


def parse_metrics(text):
    """Sum of every sample per metric name (labels dropped)."""
    out = {}
    for line in text.splitlines():
        if line.startswith("#"):
            continue
        m = METRIC_RE.match(line.strip())
        if not m:
            continue
        try:
            v = float(m.group(3))
        except ValueError:
            continue
        out[m.group(1)] = out.get(m.group(1), 0.0) + v
    return out


def pick(mx, *names):
    for n in names:
        if n in mx:
            return mx[n]
    return None


def spec_counts(mx):
    return {"accepted": pick(mx, "vllm:spec_decode_num_accepted_tokens_total", "vllm:spec_decode_num_accepted_tokens"),
            "drafted": pick(mx, "vllm:spec_decode_num_draft_tokens_total", "vllm:spec_decode_num_draft_tokens"),
            "drafts": pick(mx, "vllm:spec_decode_num_drafts_total", "vllm:spec_decode_num_drafts"),
            "prefix_hits": pick(mx, "vllm:prefix_cache_hits_total", "vllm:prefix_cache_hits"),
            "prefix_queries": pick(mx, "vllm:prefix_cache_queries_total", "vllm:prefix_cache_queries")}


def fetch_metrics(base):
    try:
        return parse_metrics(get_text(base + "/metrics", timeout=20))
    except (urllib.error.URLError, OSError):
        return {}


def spec_delta(m0, m1):
    a, b = spec_counts(m0), spec_counts(m1)
    d = {k: (b[k] - a[k]) if (a[k] is not None and b[k] is not None) else None for k in a}
    if d["accepted"] is not None and d["drafted"]:
        d["acceptance_rate"] = d["accepted"] / d["drafted"]
    if d["accepted"] is not None and d["drafts"]:
        d["mean_accepted_per_draft"] = d["accepted"] / d["drafts"]
        d["mean_acceptance_length"] = 1 + d["accepted"] / d["drafts"]
    return d


def cmd_metrics(a):
    base = check_url(a.url)
    try:
        txt = get_text(base + "/metrics", timeout=20)
    except (urllib.error.URLError, OSError) as e:
        say(f"==> metrics: not readable ({e}) WARN")
        return 1
    open(a.out, "w").write(txt)
    s = spec_counts(parse_metrics(txt))
    say("==> metrics: " + ", ".join(f"{k} {v:.0f}" for k, v in s.items() if v is not None) + " INFO")
    return 0


# ---------------------------------------------------------------- decode
def decode_prompt(i, level, rnd):
    t = TOPICS[(i + 3 * rnd) % len(TOPICS)]
    return (f"Request {level}-{rnd}-{i}. Write a long, detailed essay about {t}. Cover the background, the key ideas, "
            f"three concrete examples with numbers, common misconceptions, and open questions. Use full paragraphs, no "
            f"lists, and keep writing until you have covered every part in depth.")


def cmd_decode(a):
    base = check_url(a.url)
    url = base + "/v1/chat/completions"
    levels = [int(x) for x in a.levels.split(",") if x]
    out = {"levels": {}, "max_tokens": a.max_tokens, "rounds": a.rounds}

    def body(p):
        b = {"model": a.model, "messages": [{"role": "user", "content": p}], "max_tokens": a.max_tokens,
             "temperature": 0, "ignore_eos": True, "chat_template_kwargs": {"enable_thinking": False}}
        return b
    # warm-up (graphs / compile paths), not counted
    w = stream_request(url, dict(body("Warm-up. Say hello in one sentence."), max_tokens=32), timeout=300)
    say(f"==> decode warm-up: {'ok' if not w['error'] else w['error']} INFO")
    m0 = fetch_metrics(base)
    for lv in levels:
        rounds = []
        for rnd in range(a.rounds):
            if past(a.deadline, 20 + a.max_tokens / 20):
                say(f"==> decode c={lv} round {rnd + 1}: SKIP (deadline) WARN")
                break
            res = [None] * lv

            def worker(i):
                res[i] = stream_request(url, body(decode_prompt(i, lv, rnd)), timeout=a.timeout)
            ths = [threading.Thread(target=worker, args=(i,)) for i in range(lv)]
            t0 = time.time()
            for t in ths:
                t.start()
            for t in ths:
                t.join()
            wall = max(r["t_end"] for r in res) - t0
            errs = [r["error"] for r in res if r["error"]]
            toks, per, ttft = [], [], []
            for r in res:
                n = (r["usage"] or {}).get("completion_tokens") or r["chunks"]
                toks.append(n)
                if r["t_first"] is not None:
                    ttft.append(r["t_first"] - r["t0"])
                    if r["t_last"] and r["t_last"] > r["t_first"] and n > 1:
                        per.append((n - 1) / (r["t_last"] - r["t_first"]))
            rr = {"wall_s": r2(wall, 3), "errors": errs, "tokens": toks, "agg_tok_s": r2(sum(toks) / wall if wall else None),
                  "per_stream_tok_s_median": r2(statistics.median(per) if per else None),
                  "per_stream_tok_s_min": r2(min(per) if per else None),
                  "ttft_s_median": r2(statistics.median(ttft) if ttft else None, 3),
                  "ttft_s_max": r2(max(ttft) if ttft else None, 3),
                  "chunks_per_stream_median": statistics.median([r["chunks"] for r in res])}
            rounds.append(rr)
            say(f"==> decode c={lv} round {rnd + 1}: agg {rr['agg_tok_s']} tok/s, per stream median "
                f"{rr['per_stream_tok_s_median']} (min {rr['per_stream_tok_s_min']}) tok/s, TTFT median "
                f"{rr['ttft_s_median']} s, tokens {sum(toks)} in {rr['wall_s']} s"
                f"{', errors ' + str(len(errs)) + ': ' + errs[0][:120] if errs else ''} {'FAIL' if errs else 'INFO'}")
        if rounds:
            out["levels"][str(lv)] = {"rounds": rounds,
                                      "agg_tok_s": r2(statistics.mean(r["agg_tok_s"] for r in rounds if r["agg_tok_s"])
                                                      if any(r["agg_tok_s"] for r in rounds) else None),
                                      "per_stream_tok_s": r2(statistics.mean(r["per_stream_tok_s_median"] for r in rounds
                                                                             if r["per_stream_tok_s_median"])
                                                             if any(r["per_stream_tok_s_median"] for r in rounds) else None),
                                      "ttft_s": r2(statistics.median(r["ttft_s_median"] for r in rounds
                                                                     if r["ttft_s_median"] is not None)
                                                   if any(r["ttft_s_median"] is not None for r in rounds) else None, 3),
                                      "errors": sum(len(r["errors"]) for r in rounds)}
    m1 = fetch_metrics(base)
    out["spec"] = spec_delta(m0, m1)
    sp = out["spec"]
    say("==> decode spec-decode (whole block): " + (
        f"accepted {sp['accepted']:.0f} of {sp['drafted']:.0f} drafted ({100 * sp['acceptance_rate']:.1f} %), "
        f"mean acceptance length {sp.get('mean_acceptance_length', float('nan')):.2f} INFO"
        if sp.get("acceptance_rate") is not None else "no spec-decode counters (no MTP or not exported) INFO"))
    for lv, v in out["levels"].items():
        say(f"==> decode c={lv}: agg {v['agg_tok_s']} tok/s, per stream {v['per_stream_tok_s']} tok/s, TTFT {v['ttft_s']} s, "
            f"errors {v['errors']} {'FAIL' if v['errors'] else 'INFO'}")
    json.dump(out, open(a.out, "w"), indent=1)
    return 1 if any(v["errors"] for v in out["levels"].values()) else 0


# ---------------------------------------------------------------- prefill
def rand_text(seed, n_words):
    rnd = random.Random(seed)
    return " ".join(rnd.choice(WORDS) for _ in range(max(1, n_words)))


def tokens_per_word(base, model):
    sample = rand_text(12345, 3000)
    try:
        r = post_json(base + "/tokenize", {"model": model, "prompt": sample}, timeout=60)
        n = r.get("count") or len(r.get("tokens") or [])
        if n:
            return n / 3000.0, "tokenize"
    except (urllib.error.URLError, OSError, ValueError):
        pass
    return 1.15, "guess"


def cmd_prefill(a):
    base = check_url(a.url)
    url = base + "/v1/completions"
    sizes = [int(x) for x in a.sizes.split(",") if x]
    tpw, how = tokens_per_word(base, a.model)
    say(f"==> prefill: {tpw:.3f} tokens per word ({how}) INFO")
    out = {"tokens_per_word": tpw, "calibration": how, "sizes": {}}
    nonce = int(time.time() * 1000)
    bad = 0
    for size in sizes:
        reps = []
        for rep in range(a.reps):
            need = 15 + size / 2000.0                              # rough: >= 2k tok/s
            if past(a.deadline, need):
                say(f"==> prefill {size}: SKIP (deadline) WARN")
                break
            seed = nonce + size * 10 + rep
            text = f"[{seed}] " + rand_text(seed, int(size / tpw)) + "\n\nSummarize the text above in one word:"
            body = {"model": a.model, "prompt": text, "max_tokens": 1, "temperature": 0}
            cold = stream_request(url, body, timeout=a.timeout)
            warm = stream_request(url, body, timeout=a.timeout) if a.warm and not cold["error"] else None
            pt = (cold["usage"] or {}).get("prompt_tokens")
            ttft = (cold["t_first"] - cold["t0"]) if cold["t_first"] else None
            if ttft is None and not cold["error"] and cold["t_end"]:
                ttft = cold["t_end"] - cold["t0"]                  # (a 1-token reply may come only with the final chunk)
            wt = None
            if warm and not warm["error"]:
                wt = (warm["t_first"] or warm["t_end"]) - warm["t0"]
            r = {"prompt_tokens": pt, "ttft_s": r2(ttft, 3), "prompt_tok_s": r2(pt / ttft if pt and ttft else None, 1),
                 "warm_ttft_s": r2(wt, 3), "error": cold["error"] or (warm or {}).get("error")}
            bad += bool(r["error"])
            reps.append(r)
            say(f"==> prefill {size}: prompt {pt} tokens, TTFT {r['ttft_s']} s = {r['prompt_tok_s']} tok/s; warm "
                f"(prefix cache) TTFT {r['warm_ttft_s']} s{', error ' + r['error'][:160] if r['error'] else ''} "
                f"{'FAIL' if r['error'] else 'INFO'}")
        if reps:
            ok = [r for r in reps if r["prompt_tok_s"]]
            out["sizes"][str(size)] = {"reps": reps,
                                       "prompt_tokens": ok[0]["prompt_tokens"] if ok else None,
                                       "ttft_s": r2(statistics.median(r["ttft_s"] for r in ok), 3) if ok else None,
                                       "prompt_tok_s": r2(statistics.median(r["prompt_tok_s"] for r in ok), 1) if ok else None,
                                       "warm_ttft_s": r2(statistics.median(r["warm_ttft_s"] for r in ok
                                                                           if r["warm_ttft_s"] is not None), 3)
                                       if any(r["warm_ttft_s"] is not None for r in ok) else None}
    json.dump(out, open(a.out, "w"), indent=1)
    return 1 if bad else 0


# ---------------------------------------------------------------- summary
def load(p):
    try:
        return json.load(open(p))
    except (OSError, ValueError):
        return None


LOG_KEYS = [("kv_cache", re.compile(r"KV cache size: ([\d,]+) tokens")),
            ("max_conc", re.compile(r"Maximum concurrency for ([\d,]+) tokens per request: ([\d.]+)x")),
            ("kv_mem", re.compile(r"Available KV cache memory: ([\d.]+) GiB")),
            ("load", re.compile(r"Model loading took ([\d.]+) GiB(?: memory)? and ([\d.]+) seconds")),
            ("init", re.compile(r"init engine \(profile, create kv cache, warmup model\) took ([\d.]+) s")),
            ("oom", re.compile(r"CUDA out of memory|OutOfMemoryError|torch\.OutOfMemoryError")),
            ("accept", re.compile(r"Mean acceptance length: ([\d.]+)"))]


def scan_log(p):
    got = {}
    try:
        txt = open(p, errors="replace").read()
    except OSError:
        return got
    for k, rx in LOG_KEYS:
        found = rx.findall(txt)
        if found:
            got[k] = found
    return got


def cmd_summary(a):
    d = a.dir
    arms = load(os.path.join(d, "arms.json")) or sorted(x for x in os.listdir(d) if os.path.isfile(os.path.join(d, x, "arm.json")))
    L = [f"# vLLM Qwen4-35B-A3B-FP8 test window ({os.path.basename(d.rstrip('/'))})", ""]
    meta = load(os.path.join(d, "window.json")) or {}
    if meta:
        L += [f"- vLLM {meta.get('vllm_version')}, model {meta.get('model')} @ {meta.get('snapshot', '')[:12]}, "
              f"TP 4, max-model-len {meta.get('max_model_len')}, max-num-seqs {meta.get('max_num_seqs')}, "
              f"gpu-memory-utilization {meta.get('gpu_util')}, kv-cache-dtype auto",
              f"- power.limit at the start: {meta.get('power_limits')} W; window start {meta.get('start')}", ""]
    L += ["| arm | ready | eager | KV cache tokens | max conc @ len | smoke (de / tool / reasoning) | "
          "decode agg tok/s c=1 / 4 / 8 | per-stream tok/s c=1 / 4 / 8 | TTFT c=1 s | prefill tok/s (TTFT s) | MTP accept |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    notes = []
    for arm in arms:
        ad = os.path.join(d, arm)
        m = load(os.path.join(ad, "arm.json")) or {}
        lg = scan_log(os.path.join(ad, "vllm.log"))
        sm = load(os.path.join(ad, "smoke.json")) or {}
        de = load(os.path.join(ad, "decode.json")) or {}
        pf = load(os.path.join(ad, "prefill.json")) or {}
        kv = lg.get("kv_cache", ["?"])[-1]
        mc = lg.get("max_conc", [("?", "?")])[-1]
        ch = sm.get("checks", {})
        smk = " / ".join(ch.get(k, {}).get("verdict", "-") for k in ("german", "tool", "reasoning"))
        lv = de.get("levels", {})
        agg = " / ".join(str(lv.get(k, {}).get("agg_tok_s", "-")) for k in ("1", "4", "8"))
        per = " / ".join(str(lv.get(k, {}).get("per_stream_tok_s", "-")) for k in ("1", "4", "8"))
        ttft = lv.get("1", {}).get("ttft_s", "-")
        pfs = ", ".join(f"{int(k) // 1000}k {v.get('prompt_tok_s')} ({v.get('ttft_s')})" for k, v in pf.get("sizes", {}).items()) or "-"
        sp = de.get("spec") or {}
        acc = (f"{100 * sp['acceptance_rate']:.0f} %, len {sp.get('mean_acceptance_length', 0):.2f}"
               if sp.get("acceptance_rate") is not None else (lg.get("accept", ["-"])[-1]))
        ready = f"{m.get('ready_s')} s" if m.get("ready_s") is not None else f"no ({m.get('fail', '?')})"
        L.append(f"| {arm} | {ready} | {'yes' if m.get('eager') else 'no'} | {kv} | {mc[1]}x @ {mc[0]} | {smk} | {agg} | "
                 f"{per} | {ttft} | {pfs} | {acc} |")
        if lg.get("oom"):
            notes.append(f"- {arm}: {len(lg['oom'])} out-of-memory line(s) in {arm}/vllm.log")
        if lg.get("load"):
            notes.append(f"- {arm}: model loading {lg['load'][-1][0]} GiB in {lg['load'][-1][1]} s"
                         + (f"; init engine {lg['init'][-1]} s" if lg.get('init') else "")
                         + (f"; KV memory {lg['kv_mem'][-1]} GiB" if lg.get('kv_mem') else ""))
        for k in ("smi_ready", "smi_end"):
            if m.get(k):
                notes.append(f"- {arm} {k[4:]}: {m[k]}")
        if m.get("power"):
            notes.append(f"- {arm} power.limit per GPU at the arm start: {m['power']} W")
    rs = load(os.path.join(d, "restore.json")) or {}
    L += ["", "## Notes", ""] + notes + ["", "## Production restore", "",
                                          f"- {rs.get('line', 'no restore record (production was not stopped?)')}", ""]
    L += ["Method: decode = chat completions, thinking off, temperature 0, ignore_eos, max_tokens per stream as in "
          "decode.json; agg = sum of completion tokens / wall of the round; per-stream = (tokens-1) / (last-first token). "
          "Prefill = /v1/completions, one cold random-word prompt per size (never seen: no prefix-cache hit), "
          "max_tokens 1, TTFT; warm = the same prompt again. MTP acceptance from /metrics deltas over the decode block.", ""]
    open(os.path.join(d, "summary.md"), "w").write("\n".join(L))
    say("\n".join(L))
    return 0


# ---------------------------------------------------------------- self-test
def self_test():
    ok = True

    def chk(name, cond):
        nonlocal ok
        ok = ok and bool(cond)
        say(f"==> self-test {name}: {'PASS' if cond else 'FAIL'}")
    lines = [b"data: {\"choices\":[{\"delta\":{\"reasoning_content\":\"hm\"}}]}\n", b"\n",
             b"data: {\"choices\":[{\"delta\":{\"content\":\"Hallo\"}}]}\n", b": ping\n",
             b"data: {\"choices\":[],\"usage\":{\"completion_tokens\":2}}\n", b"data: [DONE]\n", b"data: {\"x\":1}\n"]
    ev = list(sse_events(lines))
    chk("sse parser (3 events, stops at [DONE])", len(ev) == 3 and ev[2]["usage"]["completion_tokens"] == 2)
    mx = parse_metrics('# HELP x\nvllm:spec_decode_num_accepted_tokens_total{engine="0"} 30\n'
                       'vllm:spec_decode_num_accepted_tokens_total{engine="1"} 10\nvllm:spec_decode_num_draft_tokens_total 60\n'
                       'vllm:spec_decode_num_drafts_total 20\n')
    d = spec_delta({}, mx)
    chk("metrics parse (labels summed)", spec_counts(mx)["accepted"] == 40.0)
    d = spec_delta({"vllm:spec_decode_num_accepted_tokens_total": 0, "vllm:spec_decode_num_draft_tokens_total": 0,
                    "vllm:spec_decode_num_drafts_total": 0}, mx)
    chk("spec delta (40/60, length 3.0)", abs(d["acceptance_rate"] - 40 / 60) < 1e-9 and abs(d["mean_acceptance_length"] - 3.0) < 1e-9)
    chk("pct", pct([1, 2, 3, 4], 0.5) == 2.5)
    chk("german score", german_score("Das ist ein Modell, das die Arbeit auf Experten verteilt und nicht alle nutzt.") > 0.2
        and german_score("This is an English sentence about models.") < 0.05)
    import subprocess
    r = subprocess.run([sys.executable, "-I", os.path.abspath(__file__), "metrics", "--url", "http://127.0.0.1:8090",
                        "--out", os.devnull], capture_output=True, text=True)
    chk("refuses port 8090 (rc 2)", r.returncode == 2)
    t = rand_text(1, 50)
    chk("random text deterministic", t == rand_text(1, 50) and t != rand_text(2, 50))
    return 0 if ok else 1


def main():
    if "--self-test" in sys.argv[1:]:
        sys.exit(self_test())
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(s, out=True):
        s.add_argument("--url", default="http://127.0.0.1:8091")
        s.add_argument("--model", default="qwen4-35b-a3b")
        s.add_argument("--deadline", type=float, default=0.0, help="epoch seconds; later work is skipped")
        s.add_argument("--timeout", type=float, default=900.0, help="per-request socket timeout (s)")
        if out:
            s.add_argument("--out", required=True)
    s = sub.add_parser("smoke")
    common(s)
    s = sub.add_parser("decode")
    common(s)
    s.add_argument("--levels", default="1,4,8")
    s.add_argument("--max-tokens", type=int, default=512)
    s.add_argument("--rounds", type=int, default=2)
    s = sub.add_parser("prefill")
    common(s)
    s.add_argument("--sizes", default="8000,32000,100000")
    s.add_argument("--reps", type=int, default=1)
    s.add_argument("--no-warm", dest="warm", action="store_false")
    s = sub.add_parser("metrics")
    common(s)
    s = sub.add_parser("summary")
    s.add_argument("--dir", required=True)
    a = p.parse_args()
    fn = {"smoke": cmd_smoke, "decode": cmd_decode, "prefill": cmd_prefill, "metrics": cmd_metrics,
          "summary": cmd_summary}[a.cmd]
    sys.exit(fn(a))


if __name__ == "__main__":
    main()

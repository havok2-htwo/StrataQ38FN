#!/usr/bin/env python3
"""vllm_kvbench.py - conversation-cache (KV offload RAM / SSD) bench for the vLLM KV window (window-vllm-kv.sh).

Standard library only.  Reuses vllm_bench.py (same directory, imported, never modified) for the HTTP / SSE helpers and
the 8090 refusal: any URL on port 8090 (production Strata) is refused with exit code 2.

The scenario mirrors what Strata's RAM conversation cache + SSD tier do in production: many conversations with long
histories (together far more than the GPU KV pool), users coming back to them later, and the question how fast the
first token of the returning turn arrives - recomputed (cold), from GPU prefix cache, from the RAM tier or from SSD.

  conv fill     --state S --n N --ctx CTX --out-tokens O --concurrency C --cold-control K --out fill.json
                N conversations (first turn: a ~CTX-token document + a short task, temperature 0), C at a time; then K
                more conversations one at a time (cold-control: sequential cold TTFT, and the strict correctness
                reference, since a batched first turn may differ from a sequential replay by bf16 batch variance).
                The state file keeps seeds + first answers + last-use order (documents are regenerated from seeds).
  conv revisit  --state S --phase P --order lru|recent:K --mode turn|probe [--limit M] [--ref-n R] --out P.json
                one request at a time, oldest-used first (lru) or the K most recently used (recent:K):
                  turn   history + first answer + a new question (the realistic returning user)
                  probe  the conversation's FIRST request again, byte-identical; compared with the first answer and,
                         for up to R conversations (kept in the state for later phases), with a cold recompute of the
                         same request under a random cache_salt (no prefix from any tier); EARLY DIVERGENCE from the
                         cold answer = FAIL (corrupted restored KV), a late DIFF can be prefill-chunking numerics
                Per request: TTFT, prompt tokens, and the /metrics deltas that say where the prefix came from:
                  vllm:prompt_tokens_cached_by_source{source=device|host|disk|external_unspecified} (exact per-tier
                  split), vllm:prefix_cache_hits / external_prefix_cache_hits, vllm:kv_offload_tiering_read_bytes /
                  _chunk_hits{tier!=primary} (cross-check), LMCache lmcache_mp l2_prefetch_load_completed (chunks
                  really loaded from L2; lookups / throughput are not counted) via --lmc-metrics URL.
                class: gpu / ram / ssd = that tier supplied >= 50 % of the prompt; mixed(-ssd) = the tiers together
                >= 50 % (-ssd: SSD >= 10 %); cold = else.
  conv storm    --state S --levels 4,8,16 --bg K --out storm.json
                per level, that many LRU conversations return AT ONCE (turn mode) while K background decode streams
                run: returning-user TTFT p50/p90/max, background inter-token gap median/p99/max before vs during the
                storm, the phase's aggregate per-tier token split
  summary       --dir RESULTS_DIR      summary.md over every arm (decode scaling, prefill, conv phases by class,
                                       probe matches, footprint, production restore)
  --self-test                          offline checks (classification, label-keeping metrics parser, LRU order,
                                       state round trip, 8090 refusal)

Every network subcommand takes --deadline EPOCH (work that would start after it is skipped).  Result lines start
with '==>' (the window copies them into window.log).
"""
import argparse
import json
import os
import re
import statistics
import sys
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vllm_bench as vb   # noqa: E402  (same directory; read-only reuse)

SYSTEM = "You are a careful assistant. Answer briefly and precisely."
TASK = ("\n\nTask: in two sentences, say what kind of text this is and name the five words that occur most often in "
        "it.")
QUESTION = ("Phase {phase}: list three words from the document above that start with the letter {letter}, and say "
            "in one sentence whether the text tells a story.")
METRIC_LINE = re.compile(r"^([a-zA-Z_:][a-zA-Z0-9_:]*)(\{([^}]*)\})?\s+([-+0-9.eE]+|NaN|\+Inf|-Inf)\s*$")
# LMCache 0.5.9 (OTel -> Prometheus; '.' -> '_', a unit suffix such as _chunks and _total may be appended):
#   lmcache_mp.l2_prefetch_load_completed  chunks really loaded from L2 (SSD) into L1  <- the SSD signal
#   lmcache_mp.l2_load_completed           L2 load tasks completed (requests, per adapter)  <- cross-check only
# NOT used: l2_prefetch_lookup(_objects) (submitted for every chunk missing in L1, incl. the uncached tail of every
# request), l2_*_throughput histograms, lookup_hit_l2 (a lookup, not a load).
LMC_L2_LOADED = re.compile(r"l2_prefetch_load_completed")
LMC_L2_LOAD_TASKS = re.compile(r"l2_load_completed")
SOURCES = ("device", "host", "disk", "p2p", "external_unspecified")
say = vb.say
r2 = vb.r2


# ---------------------------------------------------------------- metrics with labels
def parse_labeled(text):
    """{name: {labelstring: value}} for every sample (histogram _bucket lines dropped)."""
    out = {}
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        m = METRIC_LINE.match(line.strip())
        if not m or m.group(1).endswith("_bucket"):
            continue
        try:
            v = float(m.group(4))
        except ValueError:
            continue
        out.setdefault(m.group(1), {})[m.group(3) or ""] = v
    return out


def msum(mx, name, label_filter=None):
    """Sum over labels of NAME or NAME_total (prometheus_client exports counters with the _total suffix)."""
    tot = 0.0
    for n in (name, name + "_total"):
        for lab, v in (mx.get(n) or {}).items():
            if label_filter is None or label_filter(lab):
                tot += v
    return tot


def snapshot(base, lmc_url=None):
    snap = {}
    try:
        snap = parse_labeled(vb.get_text(base + "/metrics", timeout=20))
    except (urllib.error.URLError, OSError):
        snap = {}
    if lmc_url:
        try:
            for k, v in parse_labeled(vb.get_text(lmc_url, timeout=10)).items():
                snap["lmc|" + k] = v
        except (urllib.error.URLError, OSError):
            pass
    return snap


def not_primary(lab):
    return "primary" not in lab


def src_filter(src):
    tag = f'source="{src}"'
    return lambda lab: tag in lab


def deltas(m0, m1):
    """Counter deltas that matter for one sequential request."""
    def d(name, flt=None):
        return msum(m1, name, flt) - msum(m0, name, flt)
    out = {"gpu_hit": d("vllm:prefix_cache_hits"), "gpu_query": d("vllm:prefix_cache_queries"),
           "ext_hit": d("vllm:external_prefix_cache_hits"), "ext_query": d("vllm:external_prefix_cache_queries"),
           "ssd_read_bytes": d("vllm:kv_offload_tiering_read_bytes"),
           "ssd_chunk_hits": d("vllm:kv_offload_tiering_chunk_hits", not_primary),
           "offload_load_bytes": d("vllm:kv_offload_load_bytes"), "offload_store_bytes": d("vllm:kv_offload_store_bytes")}
    # exact per-request token split by tier (vLLM counts it at admission; sums to prefix + external prefix hits)
    out["by_source"] = {src: d("vllm:prompt_tokens_cached_by_source", src_filter(src)) for src in SOURCES}
    out["by_source_present"] = any(k.startswith("vllm:prompt_tokens_cached_by_source") for k in m1)
    l2 = 0.0
    l2_tasks = 0.0
    moved = {}
    for k in set(m0) | set(m1):
        if not k.startswith("lmc|") or k.endswith(("_sum", "_created", "_count")):
            continue
        dv = msum(m1, k) - msum(m0, k)
        if dv:
            moved[k[4:]] = dv
            if LMC_L2_LOADED.search(k) and "submitted" not in k:
                l2 += dv
            elif LMC_L2_LOAD_TASKS.search(k):
                l2_tasks += dv
    out["lmc_l2"] = l2            # chunks loaded from L2 (SSD)
    out["lmc_l2_tasks"] = l2_tasks
    if moved:
        out["lmc_moved"] = dict(sorted(moved.items())[:24])
    return out


def tier_tokens(dl, lmc_chunk_tokens=256):
    """{gpu, ram, ssd} cached-token estimate of one request (or one phase) from the deltas.

    by_source (vLLM nightly): device -> gpu, host -> ram, disk -> ssd.  external_unspecified (LMCache MP connector)
    is split with LMCache's L2-loaded chunks x chunk tokens as ssd (capped), the rest ram.  Without by_source (older
    vLLM): prefix hits -> gpu, external hits -> ram, or ssd when the native tier read bytes / non-primary chunk hits /
    LMCache L2 loads moved (the old any-byte rule, kept only as a fallback)."""
    bs = dl.get("by_source") or {}
    if dl.get("by_source_present") and sum(bs.values()) > 0:
        unspec = bs.get("external_unspecified", 0.0)
        lmc_ssd = min(unspec, dl.get("lmc_l2", 0.0) * lmc_chunk_tokens)
        return {"gpu": bs.get("device", 0.0), "ram": bs.get("host", 0.0) + bs.get("p2p", 0.0) + unspec - lmc_ssd,
                "ssd": bs.get("disk", 0.0) + lmc_ssd}
    gpu, ext = dl.get("gpu_hit", 0.0), dl.get("ext_hit", 0.0)
    ssd_any = dl.get("ssd_read_bytes", 0) > 0 or dl.get("ssd_chunk_hits", 0) > 0 or dl.get("lmc_l2", 0) > 0
    return {"gpu": gpu, "ram": 0.0 if ssd_any else ext, "ssd": ext if ssd_any else 0.0}


def classify(prompt_tokens, dl, lmc_chunk_tokens=256):
    """gpu / ram / ssd when that tier supplied >= 50 % of the prompt; mixed(-ssd) when the tiers together did (-ssd:
    the SSD supplied >= 10 % of the prompt); cold else."""
    p = prompt_tokens or 0
    if p <= 0:
        return "unknown"
    t = tier_tokens(dl, lmc_chunk_tokens)
    for k in ("ssd", "ram", "gpu"):
        if t[k] >= 0.5 * p:
            return k
    if sum(t.values()) >= 0.5 * p:
        return "mixed-ssd" if t["ssd"] >= 0.1 * p else "mixed"
    return "cold"


def shares(prompt_tokens, dl, lmc_chunk_tokens=256):
    p = prompt_tokens or 0
    t = tier_tokens(dl, lmc_chunk_tokens)
    return {k: (r2(v / p, 3) if p else None) for k, v in t.items()}


# ---------------------------------------------------------------- state
def load_state(p):
    with open(p) as f:
        return json.load(f)


def save_state(p, st):
    tmp = p + ".tmp"
    with open(tmp, "w") as f:
        json.dump(st, f, indent=1)
    os.replace(tmp, p)


def doc_text(st, conv):
    words = int(conv["ctx"] / st["tpw"])
    return f"[conversation {conv['id']} / seed {conv['seed']}] " + vb.rand_text(conv["seed"], words)


def first_messages(st, conv):
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": doc_text(st, conv) + TASK}]


def turn_messages(st, conv, phase):
    letter = "abcdefghilmnoprstw"[(conv["id"] + len(phase)) % 18]
    return first_messages(st, conv) + [{"role": "assistant", "content": conv.get("answer") or ""},
                                       {"role": "user", "content": QUESTION.format(phase=phase, letter=letter)}]


def body_for(model, messages, max_tokens):
    return {"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": 0,
            "chat_template_kwargs": {"enable_thinking": False}}


def lru_order(convs):
    return sorted(convs, key=lambda c: (c.get("last_used", 0), c["id"]))


def recent_order(convs, k):
    return sorted(convs, key=lambda c: (-c.get("last_used", 0), c["id"]))[:k]


def one(url, body, timeout):
    r = vb.stream_request(url, body, timeout=timeout)
    u = r["usage"] or {}
    ttft = (r["t_first"] - r["t0"]) if r["t_first"] else ((r["t_end"] - r["t0"]) if not r["error"] else None)
    return r, {"prompt_tokens": u.get("prompt_tokens"), "completion_tokens": u.get("completion_tokens"),
               "ttft_s": r2(ttft, 3), "e2e_s": r2(r["t_end"] - r["t0"], 3), "error": r["error"]}


def common_prefix(a, b):
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


# ---------------------------------------------------------------- conv fill
def cmd_fill(a):
    base = vb.check_url(a.url)
    lmc = vb.check_url(a.lmc_metrics) if a.lmc_metrics else None
    url = base + "/v1/chat/completions"
    tpw, how = vb.tokens_per_word(base, a.model)
    st = {"tag": a.tag, "model": a.model, "tpw": tpw, "tpw_how": how, "out_tokens": a.out_tokens, "convs": [],
          "fill_concurrency": a.concurrency, "created": time.time()}
    for i in range(a.n + a.cold_control):
        st["convs"].append({"id": i, "seed": a.seed + 7919 * i + (0 if a.tag == "main" else 104729), "ctx": a.ctx,
                            "sequential": i >= a.n, "answer": None, "last_used": 0})
    say(f"==> conv fill [{a.tag}]: {a.n} conversations x ~{a.ctx} tokens at concurrency {a.concurrency} + "
        f"{a.cold_control} sequential cold-control; {tpw:.3f} tokens/word ({how}) INFO")
    recs = []
    lock = threading.Lock()
    todo = list(range(a.n))
    stop = {"deadline": False}

    def worker():
        while True:
            with lock:
                if not todo:
                    return
                if vb.past(a.deadline, 20 + a.ctx / 3000.0):
                    stop["deadline"] = True
                    return
                i = todo.pop(0)
            c = st["convs"][i]
            r, rec = one(url, body_for(a.model, first_messages(st, c), a.out_tokens), a.timeout)
            with lock:
                c["answer"] = r["text"] if not r["error"] else None
                c["last_used"] = time.time()
                rec.update(conv=i, phase="fill", mode="first", cls="cold-batched")
                recs.append(rec)
    t0 = time.time()
    ths = [threading.Thread(target=worker) for _ in range(max(1, a.concurrency))]
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    wall = time.time() - t0
    ptoks = sum(r["prompt_tokens"] or 0 for r in recs)
    say(f"==> conv fill [{a.tag}] batched: {len(recs)} turns, {ptoks} prompt tokens in {wall:.1f} s "
        f"({ptoks / wall if wall else 0:.0f} prompt tok/s incl. decode), errors {sum(1 for r in recs if r['error'])}"
        f"{' (deadline: rest skipped)' if stop['deadline'] else ''} {'FAIL' if any(r['error'] for r in recs) else 'INFO'}")
    for i in range(a.n, a.n + a.cold_control):
        if vb.past(a.deadline, 20 + a.ctx / 3000.0):
            say(f"==> conv fill [{a.tag}] cold-control {i}: SKIP (deadline) WARN")
            break
        c = st["convs"][i]
        m0 = snapshot(base, lmc)
        r, rec = one(url, body_for(a.model, first_messages(st, c), a.out_tokens), a.timeout)
        time.sleep(a.settle)
        dl = deltas(m0, snapshot(base, lmc))
        c["answer"] = r["text"] if not r["error"] else None
        c["last_used"] = time.time()
        rec.update(conv=i, phase="fill", mode="first", cls=classify(rec["prompt_tokens"], dl, a.lmc_chunk_tokens), d=dl,
                   shares=shares(rec["prompt_tokens"], dl, a.lmc_chunk_tokens))
        recs.append(rec)
        say(f"==> conv fill [{a.tag}] cold-control conv {i}: prompt {rec['prompt_tokens']}, TTFT {rec['ttft_s']} s, "
            f"class {rec['cls']}{', error ' + rec['error'][:120] if rec['error'] else ''} "
            f"{'FAIL' if rec['error'] else 'INFO'}")
    st["fill_wall_s"] = r2(wall, 2)
    save_state(a.state, st)
    json.dump({"phase": "fill", "tag": a.tag, "records": recs, "wall_s": r2(wall, 2), "prompt_tokens": ptoks},
              open(a.out, "w"), indent=1)
    return 1 if any(r["error"] for r in recs) else 0


# ---------------------------------------------------------------- conv revisit
def cmd_revisit(a):
    base = vb.check_url(a.url)
    lmc = vb.check_url(a.lmc_metrics) if a.lmc_metrics else None
    url = base + "/v1/chat/completions"
    st = load_state(a.state)
    convs = [c for c in st["convs"] if c.get("answer") is not None]
    if a.order == "lru":
        sel = lru_order(convs)
    elif a.order.startswith("recent:"):
        sel = recent_order(convs, int(a.order.split(":", 1)[1]))
    else:
        say(f"==> revisit: unknown order {a.order} FAIL")
        return 2
    if a.limit:
        sel = sel[:a.limit]
    say(f"==> conv revisit [{st['tag']}] phase {a.phase}: {len(sel)} conversations, order {a.order}, mode {a.mode}"
        f"{f', cold cache_salt reference for up to {a.ref_n} new' if a.mode == 'probe' else ''} INFO")
    recs = []
    refs_made = 0
    for c in sel:
        if vb.past(a.deadline, 15 + c["ctx"] / 20000.0):
            say(f"==> conv {a.phase}: SKIP rest (deadline) WARN")
            break
        msgs = first_messages(st, c) if a.mode == "probe" else turn_messages(st, c, a.phase)
        m0 = snapshot(base, lmc)
        r, rec = one(url, body_for(a.model, msgs, st["out_tokens"]), a.timeout)
        time.sleep(a.settle)
        dl = deltas(m0, snapshot(base, lmc))
        c["last_used"] = time.time()
        rec.update(conv=c["id"], phase=a.phase, mode=a.mode, cls=classify(rec["prompt_tokens"], dl, a.lmc_chunk_tokens), d=dl,
                   shares=shares(rec["prompt_tokens"], dl, a.lmc_chunk_tokens), sequential_fill=c.get("sequential", False))
        bad = False
        if a.mode == "probe" and not r["error"]:
            ref = c.get("answer") or ""
            cp = common_prefix(ref, r["text"])
            rec.update(match=(r["text"] == ref), common_prefix_chars=cp, ref_chars=len(ref), out_chars=len(r["text"]))
            if r["text"] != ref:
                rec["diff_at"] = {"ref": ref[max(0, cp - 40):cp + 80], "got": r["text"][max(0, cp - 40):cp + 80]}
            # the stronger reference: the same request recomputed cold (random cache_salt = no prefix from any tier),
            # alone; made once per conversation (it also stores ~ctx tokens of salted KV in the tiers) and kept in
            # the state for later phases (after a restart the same weights / flags give the same cold answer)
            if c.get("ref_cold") is None and refs_made < a.ref_n and not vb.past(a.deadline, 15 + c["ctx"] / 3000.0):
                body = dict(body_for(a.model, msgs, st["out_tokens"]), cache_salt=f"kvref-{c['id']}-{os.urandom(6).hex()}")
                rr, rrec = one(url, body, a.timeout)
                if not rr["error"]:
                    c["ref_cold"] = rr["text"]
                    c["ref_cold_ttft_s"] = rrec["ttft_s"]
                    refs_made += 1
                    rec["ref_made"] = True
            if c.get("ref_cold") is not None:
                rc = c["ref_cold"]
                cpc = common_prefix(rc, r["text"])
                early = cpc < min(40, max(1, len(rc) // 4)) and r["text"] != rc
                rec.update(match_cold=(r["text"] == rc), common_prefix_cold=cpc, ref_cold_chars=len(rc),
                           early_diverge=early)
                if r["text"] != rc:
                    rec["diff_cold_at"] = {"cold": rc[max(0, cpc - 40):cpc + 80], "got": r["text"][max(0, cpc - 40):cpc + 80]}
                bad = early
        recs.append(rec)
        extra = ""
        if a.mode == "probe" and "match" in rec:
            extra = f", probe {'MATCH' if rec['match'] else 'DIFF at char ' + str(rec['common_prefix_chars']) + '/' + str(rec['ref_chars'])}"
            if "match_cold" in rec:
                extra += (f", vs cold-salted {'MATCH' if rec['match_cold'] else 'DIFF at char ' + str(rec['common_prefix_cold']) + '/' + str(rec['ref_cold_chars'])}"
                          f"{' EARLY-DIVERGENCE' if rec['early_diverge'] else ''}")
        sh = rec["shares"]
        say(f"==> conv {a.phase} conv {c['id']}: prompt {rec['prompt_tokens']}, TTFT {rec['ttft_s']} s, class {rec['cls']} "
            f"(shares gpu {sh['gpu']} ram {sh['ram']} ssd {sh['ssd']}; ext {dl['ext_hit']:.0f} ssd-bytes {dl['ssd_read_bytes']:.0f} "
            f"l2-chunks {dl['lmc_l2']:.0f})"
            f"{extra}{', error ' + rec['error'][:120] if rec['error'] else ''} {'FAIL' if rec['error'] or bad else 'INFO'}")
    save_state(a.state, st)
    summ = phase_summary(recs)
    for cls, v in summ["by_class"].items():
        say(f"==> conv {a.phase} [{st['tag']}] class {cls}: n {v['n']}, TTFT median {v['ttft_median']} s "
            f"(p90 {v['ttft_p90']}), prompt median {v['prompt_median']}"
            + (f", probe matches {v['match']}/{v['probed']}" if v.get("probed") else "") + " INFO")
    json.dump({"phase": a.phase, "tag": st["tag"], "order": a.order, "mode": a.mode, "records": recs, "summary": summ},
              open(a.out, "w"), indent=1)
    return 1 if any(r["error"] or r.get("early_diverge") for r in recs) else 0


# ---------------------------------------------------------------- conv storm
def stream_ts(url, body, timeout, stop=None):
    """Streaming request that keeps every content-chunk arrival time (for inter-token gaps); stop() ends it early."""
    body = dict(body, stream=True, stream_options={"include_usage": True})
    res = {"t0": time.time(), "ts": [], "error": None, "usage": None}
    try:
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            for ev in vb.sse_events(r):
                now = time.time()
                if ev.get("usage"):
                    res["usage"] = ev["usage"]
                for ch in ev.get("choices") or []:
                    d = ch.get("delta") or {}
                    if d.get("content") or d.get("reasoning_content") or d.get("reasoning"):
                        res["ts"].append(now)
                if stop is not None and stop():
                    break
    except (urllib.error.URLError, OSError, ValueError) as e:
        res["error"] = f"{type(e).__name__}: {e}"
    res["t_end"] = time.time()
    return res


def gap_stats(gaps):
    if not gaps:
        return {"n": 0, "median_ms": None, "p99_ms": None, "max_ms": None}
    return {"n": len(gaps), "median_ms": r2(1000 * statistics.median(gaps), 1), "p99_ms": r2(1000 * vb.pct(gaps, 0.99), 1),
            "max_ms": r2(1000 * max(gaps), 1)}


def cmd_storm(a):
    """C idle conversations return at the same moment (turn mode, LRU order: oldest first = most likely evicted from
    GPU / RAM) while --bg short decode streams run.  Per level: returning-user TTFT p50/p90/max, background
    inter-token gaps before vs during the storm (median / p99 / max = the stall the running users see), and the
    phase's aggregate by-source token deltas (per-request deltas cannot be attributed under concurrency)."""
    base = vb.check_url(a.url)
    lmc = vb.check_url(a.lmc_metrics) if a.lmc_metrics else None
    url = base + "/v1/chat/completions"
    st = load_state(a.state)
    levels = [int(x) for x in str(a.levels).split(",") if x.strip()]
    say(f"==> conv storm [{st['tag']}] phase {a.phase}: levels {levels}, {a.bg} background decode streams INFO")
    out = {"phase": a.phase, "tag": st["tag"], "levels": {}, "bg": a.bg}
    rc = 0
    for lvl in levels:
        convs = [c for c in st["convs"] if c.get("answer") is not None]
        sel = lru_order(convs)[:lvl]
        if len(sel) < lvl:
            say(f"==> storm {lvl}: only {len(sel)} conversations WARN")
        if not sel or vb.past(a.deadline, 60 + max(c["ctx"] for c in sel) / 2000.0):
            say(f"==> storm {lvl}: SKIP (deadline / no conversations) WARN")
            break
        stop = {"bg": False}
        bg_res = []
        lock = threading.Lock()

        def bg_worker(i):
            k = 0
            while not stop["bg"]:
                body = {"model": a.model, "messages": [{"role": "user", "content": vb.decode_prompt(i, lvl, k)}],
                        "max_tokens": a.bg_tokens, "temperature": 0, "ignore_eos": True,
                        "chat_template_kwargs": {"enable_thinking": False}}
                r = stream_ts(url, body, a.timeout, stop=lambda: stop["bg"])
                with lock:
                    bg_res.append(r)
                k += 1
                if r["error"]:
                    time.sleep(1)
        bths = [threading.Thread(target=bg_worker, args=(i,), daemon=True) for i in range(a.bg)]
        for t in bths:
            t.start()
        time.sleep(a.warm)
        m0 = snapshot(base, lmc)
        recs = []
        t_s = time.time()

        def ret_worker(c):
            r, rec = one(url, body_for(a.model, turn_messages(st, c, f"{a.phase}{lvl}"), st["out_tokens"]), a.timeout)
            with lock:
                c["last_used"] = time.time()
                rec.update(conv=c["id"], phase=f"{a.phase}{lvl}", mode="storm", t_first_rel=r2((r["t_first"] or r["t_end"]) - t_s, 3))
                recs.append(rec)
        rths = [threading.Thread(target=ret_worker, args=(c,)) for c in sel]
        for t in rths:
            t.start()
        for t in rths:
            t.join()
        t_e = time.time()
        time.sleep(a.settle)
        dl = deltas(m0, snapshot(base, lmc))
        stop["bg"] = True
        for t in bths:
            t.join(timeout=a.timeout)
        before, during = [], []
        bg_tok_during = 0
        for r in bg_res:
            ts = r["ts"]
            for x, y in zip(ts, ts[1:]):
                if y <= t_s:
                    before.append(y - x)
                elif x >= t_s and y <= t_e:
                    during.append(y - x)
                elif x < t_e and y > t_s:
                    during.append(y - x)       # a gap that spans the storm start / end counts as during
            bg_tok_during += sum(1 for x in ts if t_s <= x <= t_e)
        ttft = [r["ttft_s"] for r in recs if r["ttft_s"] is not None and not r["error"]]
        ptok = sum(r["prompt_tokens"] or 0 for r in recs)
        tt = tier_tokens(dl, a.lmc_chunk_tokens)
        lv = {"n": len(recs), "errors": sum(1 for r in recs if r["error"]), "wall_s": r2(t_e - t_s, 3),
              "ttft_p50": r2(statistics.median(ttft), 3) if ttft else None, "ttft_p90": r2(vb.pct(ttft, 0.9), 3) if ttft else None,
              "ttft_max": r2(max(ttft), 3) if ttft else None, "prompt_tokens": ptok,
              "tier_tokens": {k: int(v) for k, v in tt.items()},
              "tier_shares": {k: (r2(v / ptok, 3) if ptok else None) for k, v in tt.items()},
              "bg_gap_before": gap_stats(before), "bg_gap_during": gap_stats(during),
              "bg_tok_s_during": r2(bg_tok_during / (t_e - t_s), 1) if t_e > t_s else None,
              "bg_errors": sum(1 for r in bg_res if r["error"]), "d": dl, "records": recs}
        out["levels"][str(lvl)] = lv
        if lv["errors"]:
            rc = 1
        sh = lv["tier_shares"]
        say(f"==> storm {a.phase} {lvl} users at once [{st['tag']}]: TTFT p50 {lv['ttft_p50']} p90 {lv['ttft_p90']} max {lv['ttft_max']} s, "
            f"prompt {ptok} tok (gpu {sh['gpu']} ram {sh['ram']} ssd {sh['ssd']}); {a.bg} bg streams: gap median/p99/max "
            f"{lv['bg_gap_before']['median_ms']}/{lv['bg_gap_before']['p99_ms']}/{lv['bg_gap_before']['max_ms']} ms before -> "
            f"{lv['bg_gap_during']['median_ms']}/{lv['bg_gap_during']['p99_ms']}/{lv['bg_gap_during']['max_ms']} ms during, "
            f"{lv['bg_tok_s_during']} tok/s during; errors {lv['errors']} {'FAIL' if lv['errors'] else 'INFO'}")
        save_state(a.state, st)
    json.dump(out, open(a.out, "w"), indent=1)
    return rc


def phase_summary(recs):
    by = {}
    for r in recs:
        by.setdefault(r["cls"], []).append(r)
    out = {}
    for cls, rs in sorted(by.items()):
        t = [r["ttft_s"] for r in rs if r["ttft_s"] is not None and not r["error"]]
        p = [r["prompt_tokens"] for r in rs if r["prompt_tokens"]]
        pr = [r for r in rs if "match" in r]
        pc = [r for r in rs if "match_cold" in r]
        out[cls] = {"n": len(rs), "ttft_median": r2(statistics.median(t), 3) if t else None,
                    "probed_cold": len(pc), "match_cold": sum(1 for r in pc if r["match_cold"]),
                    "early_diverge": sum(1 for r in pc if r.get("early_diverge")),
                    "cp_cold_median": int(statistics.median(r["common_prefix_cold"] for r in pc)) if pc else None,
                    "share_median": {k: r2(statistics.median(r["shares"][k] for r in rs if r.get("shares") and r["shares"][k] is not None), 3)
                                     if any(r.get("shares") and r["shares"][k] is not None for r in rs) else None
                                     for k in ("gpu", "ram", "ssd")},
                    "ttft_p90": r2(vb.pct(t, 0.9), 3) if t else None, "prompt_median": int(statistics.median(p)) if p else None,
                    "probed": len(pr), "match": sum(1 for r in pr if r["match"]),
                    "probed_seqfill": sum(1 for r in pr if r.get("sequential_fill")),
                    "match_seqfill": sum(1 for r in pr if r.get("sequential_fill") and r["match"])}
    return {"by_class": out, "n": len(recs), "errors": sum(1 for r in recs if r["error"])}


# ---------------------------------------------------------------- summary
def cmd_summary(a):
    d = a.dir
    arms = vb.load(os.path.join(d, "arms.json")) or sorted(x for x in os.listdir(d) if os.path.isfile(os.path.join(d, x, "arm.json")))
    meta = vb.load(os.path.join(d, "window.json")) or {}
    L = [f"# vLLM KV-offload window ({os.path.basename(d.rstrip('/'))})", ""]
    if meta:
        L += [f"- vLLM {meta.get('vllm_version')} ({meta.get('venv')}), arms {meta.get('arms')}, power.limit at the start "
              f"{meta.get('power_limits')} W, window start {meta.get('start')}", ""]
    L += ["## Arms", "", "| arm | ready | KV cache tokens (GPU) | smoke de/tool/reas | decode agg tok/s c=1/2/4/8/16/32/64 | "
          "per-stream c=1 / c=64 | prefill tok/s (TTFT s) |", "|---|---|---|---|---|---|---|"]
    conv_rows = []
    storm_rows = []
    notes = []
    bl = a.baseline if getattr(a, "baseline", "") else ""
    bde = (vb.load(os.path.join(bl, "decode.json")) or {}).get("levels", {}) if bl else {}
    bpf = (vb.load(os.path.join(bl, "prefill.json")) or {}).get("sizes", {}) if bl else {}
    if bde or bpf:
        blg = vb.scan_log(os.path.join(bl, "vllm.log"))
        L.append(f"| baseline: Qwen4 no connector ({bl.rstrip('/').split('/')[-2]}/{os.path.basename(bl.rstrip('/'))}) | - | "
                 f"{blg.get('kv_cache', ['?'])[-1]} | - | "
                 + " / ".join(str(bde.get(k, {}).get("agg_tok_s", "-")) for k in ("1", "2", "4", "8", "16", "32", "64"))
                 + f" | {bde.get('1', {}).get('per_stream_tok_s', '-')} / {bde.get('64', {}).get('per_stream_tok_s', '-')} | "
                 + (", ".join(f"{int(k) // 1000}k {v.get('prompt_tok_s')} ({v.get('ttft_s')})" for k, v in bpf.items()) or "-") + " |")

    def pct_delta(x, y):
        try:
            return f"{100.0 * (float(x) / float(y) - 1):+.1f} %"
        except (TypeError, ValueError, ZeroDivisionError):
            return "-"
    for arm in arms:
        ad = os.path.join(d, arm)
        m = vb.load(os.path.join(ad, "arm.json")) or {}
        lg = vb.scan_log(os.path.join(ad, "vllm.log"))
        sm = (vb.load(os.path.join(ad, "smoke.json")) or {}).get("checks", {})
        de = (vb.load(os.path.join(ad, "decode.json")) or {}).get("levels", {})
        pf = (vb.load(os.path.join(ad, "prefill.json")) or {}).get("sizes", {})
        smk = " / ".join(sm.get(k, {}).get("verdict", "-") for k in ("german", "tool", "reasoning"))
        agg = " / ".join(str(de.get(k, {}).get("agg_tok_s", "-")) for k in ("1", "2", "4", "8", "16", "32", "64"))
        per = f"{de.get('1', {}).get('per_stream_tok_s', '-')} / {de.get('64', {}).get('per_stream_tok_s', '-')}"
        pfs = ", ".join(f"{int(k) // 1000}k {v.get('prompt_tok_s')} ({v.get('ttft_s')})" for k, v in pf.items()) or "-"
        ready = f"{m.get('ready_s')} s" if m.get("ready_s") is not None else f"no ({m.get('fail', '?')})"
        L.append(f"| {arm} | {ready} | {lg.get('kv_cache', ['?'])[-1]} | {smk} | {agg} | {per} | {pfs} |")
        if arm.startswith("q4-") and (bde or bpf):
            notes.append(f"- {arm} vs the no-connector baseline: decode agg c=1 {pct_delta(de.get('1', {}).get('agg_tok_s'), bde.get('1', {}).get('agg_tok_s'))}, "
                         f"c=8 {pct_delta(de.get('8', {}).get('agg_tok_s'), bde.get('8', {}).get('agg_tok_s'))}, "
                         f"c=64 {pct_delta(de.get('64', {}).get('agg_tok_s'), bde.get('64', {}).get('agg_tok_s'))}; prefill "
                         + ", ".join(f"{int(k) // 1000}k {pct_delta(v.get('prompt_tok_s'), (bpf.get(k) or {}).get('prompt_tok_s'))}" for k, v in pf.items())
                         + f"; GPU KV pool {lg.get('kv_cache', ['?'])[-1]} tokens vs {blg.get('kv_cache', ['?'])[-1] if (bde or bpf) else '?'} (an LMCache server on the GPUs shrinks it)")
        elif arm.startswith("q38fn"):
            notes.append(f"- {arm}: NO no-connector baseline for our model in this window (decode / prefill numbers include the "
                         "connector's store-on-compute; the October vLLM 0.29/0.31 runs are a different version)")
        if m.get("cmd"):
            notes.append(f"- {arm}: `{m['cmd'][:900]}`")
        for k in ("max_model_len", "eager", "restarts", "starts", "tier_dir", "footprint", "srv_vram_mib", "util_used",
                  "offload_log", "shm_used_mib_ready"):
            if m.get(k) not in (None, "", []):
                notes.append(f"- {arm} {k}: {m[k]}")
        if lg.get("oom"):
            notes.append(f"- {arm}: {len(lg['oom'])} out-of-memory line(s) in vllm.log")
        for f in sorted(os.listdir(ad)) if os.path.isdir(ad) else []:
            if not (f.startswith("conv-") and f.endswith(".json")) or f.startswith("conv-state"):
                continue
            j = vb.load(os.path.join(ad, f)) or {}
            if "levels" in j and "records" not in j:
                for lvl, v in j["levels"].items():
                    sh = v.get("tier_shares") or {}
                    gb, gd = v.get("bg_gap_before") or {}, v.get("bg_gap_during") or {}
                    storm_rows.append(f"| {arm} | {j.get('phase')} [{j.get('tag')}] | {lvl} | {v.get('ttft_p50')} | {v.get('ttft_p90')} | "
                                      f"{v.get('ttft_max')} | {sh.get('gpu')} / {sh.get('ram')} / {sh.get('ssd')} | "
                                      f"{gb.get('median_ms')} / {gb.get('p99_ms')} / {gb.get('max_ms')} | "
                                      f"{gd.get('median_ms')} / {gd.get('p99_ms')} / {gd.get('max_ms')} | {v.get('bg_tok_s_during')} | {v.get('errors')} |")
                continue
            if j.get("phase") == "fill":
                rs = j.get("records", [])
                cc = [r for r in rs if r.get("cls") != "cold-batched" and r.get("ttft_s") is not None]
                conv_rows.append(f"| {arm} | fill [{j.get('tag')}] | cold-control | {len(cc)} | "
                                 f"{r2(statistics.median(r['ttft_s'] for r in cc), 3) if cc else '-'} | - | "
                                 f"{int(statistics.median(r['prompt_tokens'] for r in cc if r['prompt_tokens'])) if cc else '-'} | - | - | - |")
                continue
            for cls, v in (j.get("summary") or {}).get("by_class", {}).items():
                pr = (f"{v['match']}/{v['probed']} (seq-filled {v['match_seqfill']}/{v['probed_seqfill']})"
                      if v.get("probed") else "-")
                pc = (f"{v['match_cold']}/{v['probed_cold']}, common prefix median {v['cp_cold_median']} chars"
                      f"{', EARLY DIVERGENCE ' + str(v['early_diverge']) if v.get('early_diverge') else ''}" if v.get("probed_cold") else "-")
                sm_ = v.get("share_median") or {}
                conv_rows.append(f"| {arm} | {j.get('phase')} [{j.get('tag')}] {j.get('mode')} | {cls} | {v['n']} | "
                                 f"{v['ttft_median']} | {v['ttft_p90']} | {v['prompt_median']} | "
                                 f"{sm_.get('gpu')} / {sm_.get('ram')} / {sm_.get('ssd')} | {pr} | {pc} |")
        fp = os.path.join(ad, "footprint.csv")
        if os.path.isfile(fp):
            notes.append(f"- {arm} footprint (phase, tier bytes, MemAvailable GiB, unit memory):")
            notes += ["    " + x for x in open(fp).read().splitlines()[-12:]]
    L += ["", "## Conversation cache (TTFT of the returning turn by where its prefix came from)", "",
          "| arm | phase | class | n | TTFT median s | TTFT p90 s | prompt tokens median | share gpu / ram / ssd (median) | "
          "probe == first answer | probe == cold cache_salt recompute |",
          "|---|---|---|---|---|---|---|---|---|---|"] + conv_rows
    L += ["", "## Returning users at once (conv storm) with background decode streams", "",
          "| arm | phase | users at once | TTFT p50 s | TTFT p90 s | TTFT max s | phase tokens gpu / ram / ssd | "
          "bg gap before median / p99 / max ms | bg gap during median / p99 / max ms | bg tok/s during | errors |",
          "|---|---|---|---|---|---|---|---|---|---|---|"] + (storm_rows or ["| - | no storm phase ran | | | | | | | | | |"])
    tl = os.path.join(d, "tier-left.txt")
    if os.path.isfile(tl):
        notes.append("- KEEP_TIER=1: tier directories LEFT ON /media/raid0 (delete them by hand): " + "; ".join(open(tl).read().split("\n")))
    rs = vb.load(os.path.join(d, "restore.json")) or {}
    L += ["", "## Notes", ""] + notes + ["", "## Production restore", "",
                                          f"- {rs.get('line', 'no restore record (production was not stopped?)')}", "",
          "Classes: from vllm:prompt_tokens_cached_by_source{source=device|host|disk} deltas (vLLM's exact per-tier "
          "token split): gpu / ram / ssd = that tier supplied >= 50 % of the prompt; mixed = the tiers together >= 50 % "
          "(mixed-ssd: SSD >= 10 %); cold = else. LMCache (source external_unspecified): ssd tokens = "
          "lmcache_mp l2_prefetch_load_completed chunks x chunk tokens (capped), the rest ram. Requests are sent one at a "
          "time in revisit phases, so the deltas belong to the request; storm phases use the phase's aggregate deltas. "
          "Probe = the conversation's first request again, byte-identical; its greedy output is compared with the first "
          "answer (seq-filled = computed alone) and with a cold recompute of the same request under a random cache_salt "
          "(no prefix from any tier). A restored prefix changes the prefill chunking, so a late DIFF can be numerics; "
          "EARLY DIVERGENCE (< 40 chars / 25 % in common with the cold answer) points at corrupted KV.", ""]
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
    t0 = ('vllm:prefix_cache_hits_total{engine="0"} 100\nvllm:external_prefix_cache_hits_total{engine="0"} 0\n'
          'vllm:kv_offload_tiering_read_bytes{tier="1:fs"} 0\nvllm:kv_offload_tiering_chunk_hits{tier="0:primary"} 5\n'
          'vllm:kv_offload_tiering_chunk_hits{tier="1:fs"} 0\nx_bucket{le="1"} 3\n')
    t1 = ('vllm:prefix_cache_hits_total{engine="0"} 150\nvllm:external_prefix_cache_hits_total{engine="0"} 30000\n'
          'vllm:kv_offload_tiering_read_bytes{tier="1:fs"} 4096\nvllm:kv_offload_tiering_chunk_hits{tier="0:primary"} 9\n'
          'vllm:kv_offload_tiering_chunk_hits{tier="1:fs"} 52\n')
    m0, m1 = parse_labeled(t0), parse_labeled(t1)
    # vLLM's prometheus client exports counters as *_total; the bench must read both spellings
    chk("labels kept, _bucket dropped", m0["vllm:kv_offload_tiering_chunk_hits"]['tier="0:primary"'] == 5 and "x_bucket" not in m0)
    dl = deltas(m0, m1)
    chk("deltas read *_total counters", dl["gpu_hit"] == 50 and dl["ext_hit"] == 30000)
    chk("ssd signal: read bytes + non-primary chunk hits", dl["ssd_read_bytes"] == 4096 and dl["ssd_chunk_hits"] == 52)
    chk("fallback (no by_source) classify ssd", classify(32200, dl) == "ssd")
    chk("fallback classify ram", classify(32200, {"gpu_hit": 0, "ext_hit": 31680}) == "ram")
    chk("fallback classify gpu", classify(32200, {"gpu_hit": 31680, "ext_hit": 0}) == "gpu")
    chk("fallback classify mixed", classify(32200, {"gpu_hit": 10000, "ext_hit": 9000}) == "mixed")
    chk("fallback classify cold", classify(32200, {"gpu_hit": 576, "ext_hit": 0}) == "cold")
    # vllm:prompt_tokens_cached_by_source (vLLM nightly): exact token split by tier
    lab = 'model_name="m",engine="0",source="{}"'
    b0 = "".join(f"vllm:prompt_tokens_cached_by_source_total{{{lab.format(x)}}} 0\n" for x in SOURCES)
    b1 = (f"vllm:prompt_tokens_cached_by_source_total{{{lab.format('device')}}} 576\n"
          f"vllm:prompt_tokens_cached_by_source_total{{{lab.format('host')}}} 30000\n"
          f"vllm:prompt_tokens_cached_by_source_total{{{lab.format('disk')}}} 1600\n"
          f"vllm:prompt_tokens_cached_by_source_total{{{lab.format('p2p')}}} 0\n"
          f"vllm:prompt_tokens_cached_by_source_total{{{lab.format('external_unspecified')}}} 0\n")
    db = deltas(parse_labeled(b0), parse_labeled(b1))
    chk("by_source deltas per label", db["by_source"] == {"device": 576, "host": 30000, "disk": 1600, "p2p": 0, "external_unspecified": 0})
    chk("95 % RAM + 5 % SSD is ram, not ssd", classify(32200, db) == "ram")
    db2 = dict(db, by_source={"device": 0, "host": 2000, "disk": 30000, "p2p": 0, "external_unspecified": 0})
    chk("mostly disk is ssd", classify(32200, db2) == "ssd")
    db3 = dict(db, by_source={"device": 9000, "host": 6000, "disk": 4000, "p2p": 0, "external_unspecified": 0})
    chk("tiers together >= 50 % with SSD >= 10 % is mixed-ssd", classify(32200, db3) == "mixed-ssd")
    chk("shares", shares(32200, db)["ram"] == round(30000 / 32200, 3))
    # LMCache 0.5.9 real metric names (OTel -> Prometheus): only chunks LOADED from L2 count as SSD
    names = ["lmcache_mp_l2_prefetch_lookup_total", "lmcache_mp_l2_prefetch_lookup_objects_chunks_total",
             "lmcache_mp_l2_prefetch_load_submitted_total", "lmcache_mp_l2_prefetch_load_submitted_objects_chunks_total",
             "lmcache_mp_l2_prefetch_load_completed_chunks_total", "lmcache_mp_l2_load_completed_requests_total",
             "lmcache_mp_lookup_hit_l2_total", "lmcache_mp_l1_read_total", "lmcache_mp_l2_load_throughput_sum",
             "lmcache_mp_l2_load_throughput_count"]
    l0 = parse_labeled("".join(f"{n} 0\n" for n in names))
    ram_only = parse_labeled("".join(f"{n} {125 if 'lookup' in n else (7 if 'l1_read' in n else 0)}\n" for n in names))
    dr = deltas({"lmc|" + k: v for k, v in l0.items()}, {"lmc|" + k: v for k, v in ram_only.items()})
    chk("LMCache: L1 hit + L2 prefetch LOOKUPS (uncached tail) is not SSD", dr["lmc_l2"] == 0)
    unspec = {"device": 0, "host": 0, "disk": 0, "p2p": 0, "external_unspecified": 31744}
    chk("LMCache L1 hit classed ram", classify(32200, dict(dr, by_source=unspec, by_source_present=True)) == "ram")
    l2 = parse_labeled("".join(f"{n} {120 if 'prefetch_load_completed' in n or 'prefetch_load_submitted_objects' in n else (3 if 'l2_load_completed' in n else 0)}\n" for n in names))
    ds = deltas({"lmc|" + k: v for k, v in l0.items()}, {"lmc|" + k: v for k, v in l2.items()})
    chk("LMCache: l2_prefetch_load_completed chunks counted, submitted / lookup / throughput not", ds["lmc_l2"] == 120 and ds["lmc_l2_tasks"] == 3)
    chk("LMCache L2 loads >= 50 % of the hit classed ssd", classify(32200, dict(ds, by_source=unspec, by_source_present=True)) == "ssd")
    chk("LMCache few L2 chunks classed ram / mixed-ssd, not ssd",
        classify(32200, dict(ds, lmc_l2=20, by_source=unspec, by_source_present=True)) in ("ram", "mixed-ssd"))
    chk("gap stats", gap_stats([0.01, 0.02, 0.5])["max_ms"] == 500.0 and gap_stats([])["n"] == 0)
    cs = [{"id": 0, "last_used": 30}, {"id": 1, "last_used": 10}, {"id": 2, "last_used": 20}]
    chk("lru order oldest first", [c["id"] for c in lru_order(cs)] == [1, 2, 0])
    chk("recent:2", [c["id"] for c in recent_order(cs, 2)] == [0, 2])
    st = {"tpw": 1.0, "convs": [], "tag": "main"}
    c = {"id": 3, "seed": 42, "ctx": 300, "answer": "A"}
    f1, f2 = first_messages(st, c), first_messages(st, dict(c))
    chk("first request byte-identical on replay", json.dumps(f1) == json.dumps(f2) and len(f1[1]["content"].split()) > 290)
    tm = turn_messages(st, c, "lru")
    chk("turn = first request + answer + question", tm[:2] == f1 and tm[2]["content"] == "A" and "Phase lru" in tm[3]["content"])
    chk("common prefix", common_prefix("abcdef", "abcxef") == 3)
    import subprocess
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "s.json")
        save_state(p, {"x": 1})
        chk("state round trip", load_state(p) == {"x": 1})
        r = subprocess.run([sys.executable, "-I", os.path.abspath(__file__), "conv", "revisit", "--url",
                            "http://127.0.0.1:8090", "--state", p, "--phase", "x", "--out", os.devnull],
                           capture_output=True, text=True)
        chk("refuses port 8090 (rc 2)", r.returncode == 2)
        r = subprocess.run([sys.executable, "-I", os.path.abspath(__file__), "conv", "fill", "--url",
                            "http://127.0.0.1:8091", "--lmc-metrics", "http://127.0.0.1:8090/metrics", "--state", p,
                            "--out", os.devnull], capture_output=True, text=True)
        chk("refuses an LMCache metrics URL on 8090 (rc 2)", r.returncode == 2)
    return 0 if ok else 1


def main():
    if "--self-test" in sys.argv[1:]:
        sys.exit(self_test())
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    conv = sub.add_parser("conv").add_subparsers(dest="sub", required=True)

    def common(s):
        s.add_argument("--url", default="http://127.0.0.1:8091")
        s.add_argument("--model", default="qwen4-35b-a3b")
        s.add_argument("--lmc-metrics", default="", help="LMCache server /metrics URL (optional)")
        s.add_argument("--deadline", type=float, default=0.0)
        s.add_argument("--timeout", type=float, default=1800.0)
        s.add_argument("--settle", type=float, default=1.0, help="s to wait before reading /metrics after a request")
        s.add_argument("--lmc-chunk-tokens", type=int, default=256,
                       help="tokens per LMCache chunk (server --chunk-size, default 256) for the L2 (SSD) token estimate")
        s.add_argument("--state", required=True)
        s.add_argument("--out", required=True)
    s = conv.add_parser("fill")
    common(s)
    s.add_argument("--tag", default="main")
    s.add_argument("--n", type=int, default=40)
    s.add_argument("--ctx", type=int, default=32000)
    s.add_argument("--out-tokens", type=int, default=256)
    s.add_argument("--concurrency", type=int, default=8)
    s.add_argument("--cold-control", type=int, default=4)
    s.add_argument("--seed", type=int, default=20261205)
    s = conv.add_parser("revisit")
    common(s)
    s.add_argument("--phase", required=True)
    s.add_argument("--order", default="lru")
    s.add_argument("--mode", choices=("turn", "probe"), default="turn")
    s.add_argument("--limit", type=int, default=0)
    s.add_argument("--ref-n", type=int, default=0, help="probe mode: make a cold cache_salt reference for up to N "
                   "conversations that have none yet")
    s = conv.add_parser("storm")
    common(s)
    s.add_argument("--phase", default="storm")
    s.add_argument("--levels", default="4,8,16", help="returning users at once, one level after the other")
    s.add_argument("--bg", type=int, default=8, help="background decode streams during each level")
    s.add_argument("--bg-tokens", type=int, default=256)
    s.add_argument("--warm", type=float, default=8.0, help="s of background decode before the users return")
    s = sub.add_parser("summary")
    s.add_argument("--dir", required=True)
    s.add_argument("--baseline", default="", help="results dir of a no-connector Qwen4 arm (decode.json, prefill.json)")
    a = p.parse_args()
    if a.cmd == "summary":
        sys.exit(cmd_summary(a))
    sys.exit({"fill": cmd_fill, "revisit": cmd_revisit, "storm": cmd_storm}[a.sub](a))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""w200k_bench.py - what production's engine does at ~200,000 prompt tokens (window-w200k.sh, README-w200k.md).  Pure
measurement for the owner's own system: no A/B, no pass/fail decision.  ONE test server (production's exe + config, port
8091, fresh tier dir), synthetic word text (perf3_bench.convo, keyed by --run-id), temperature 0, thinking OFF everywhere.

(0) warm-up  one UNTIMED cold read of a separate ~200K conversation (key '<run-id>/w200k/<size>/warmup', max_tokens 1)
               right after boot, so rep 0's cold read is not the engine's first 200K read (--no-warmup: off)
Per rep r (--reps, default 3; conversation X_r = convo('<run-id>/w200k/<size>/<r>', --size), never seen before):
  (1) cold     X_r + Q_DEC(r), max_tokens 1: TTFT, wall, the engine's prompt line
               'strata serve: prompt N tokens = R reused + X read in Y ms (..)' -> read rate X / Y;
               the previous conversation's (warm-up / rep r-1) asynchronous park lines from the pause before it to its end
               ('conversation cache: parked N tokens .. capture=async capture_ms=C wait_ms=W') are recorded: the cold read
               may overlap that capture;
               then a memory snapshot: VRAM per GPU (nvidia-smi), MemAvailable, the engine process's RSS (anon / file /
               shmem), the test server's cgroup (memory.current / memory.peak)
  Engine-line attribution (every step): a request's own 'strata serve: prompt' line must be UNAMBIGUOUS - inside its
  window (order: logged after its send), prompt count = usage.prompt_tokens, and when two lines match, generated count =
  usage.completion_tokens; else no engine line ('engine_src' = 'unknown: ..', the HTTP numbers are kept).
  Observed path per step ('path' vs 'path_want'): (1) cold = reused < 1024 and no give-back / cache line; (2) / (3)
  reuse = the cached prompt reused (re-read <= 1024 of what was cached), else 'reread' (from a periodic checkpoint),
  'restore' (give-back / cache line) or 'cold'; 'unknown' without an engine line.  A step whose path differs is kept
  and listed under its observed path; the summary leaves it out of that step's medians.
  (2) decode   the SAME messages again, max_tokens --dec-tokens (512): the prompt is reused, the reply is a word-list
               continuation (long by construction: the server has no ignore_eos, so the instruction asks for 900 words);
               the engine line's 'N generated in X ms (R tok/s), drafts accepted a of b' -> decode tok/s + MTP acceptance
  (3) warm     X_r + Q_DEC + (2)'s reply + a ~200-token user message, max_tokens --fu-tokens: TTFT + reused / read
  (4) return   a foreign ~2K-token request (its own key), then X_r's chat continued ((3)'s reply + a short user turn):
               TTFT, the source (a slot give-back line 'gave back .. path= copy_ms=', a conversation cache line
               'restored N[ of M] tokens (live|checkpoint)' / 'borrowed', the main session (reused >= 1024) or cold)
               and the engine prompt line
  (5) give-back  l6s_giveback_bench.one_full UNCHANGED with D = X_r (the l6 / l6s windows' full control: A = D + q_full
               thinking off, --a-tokens streamed, B (--fb-tokens) --b-after s after A's first text, B ends first, A's
               slot gives back 'all it holds, and K checkpoint(s) of its own[, moved]'): total ms, copy_ms, path, moved
After the reps:
  (6) concurrency  two DIFFERENT cached 200K conversations (X of the last two reps; with --reps 1 one extra untimed cold
               read) continued AT THE SAME TIME, --conc-tokens (512) each, --conc-reps (3) times.  The metric is the
               rate INSIDE the overlap window, where BOTH streams emit text: from each stream's text-delta timestamps,
               overlap = [max(first text), min(last text)] (a stream that only waits for usage / DONE after its last
               text is not streaming); per stream the tokens inside it (completion tokens x its text share inside the
               window) / the window; aggregate = their sum.  INFO: each stream's whole-life rate (completion - 1) /
               (last text - first text), the aggregate over the whole span, the usage/DONE wait after the last text.
               Engine evidence: 'STRATA_SPEC_LANES: lanes ran M ms ..: slot S: W windows, T tokens (R tok/s), ..'
               lines in the run's window; a line with >= 2 different slots generating (T > 0) shows both decoding in the
               same interval; per slot the token-weighted rate sum(T) / sum(M) over those lines.  A run is FLAGGED
               (listed, left out of the medians) when a stream's admission read > 1024 tokens, its engine line is
               unknown, or no lanes line shows two slots.
Standard library only (+ l6s_giveback_bench.py / perf3_bench.py, loaded by path).  Talks to 127.0.0.1:8091 only.
  run         the scenario; --deadline EPOCH: a step starts only while it fits; SIGINT keeps what is done ("partial")
  --estimate  the run's expected seconds          --dry-run  the plan (no network)
  --self-test the parser on REAL engine lines (linux/results/l6-window-20261205-104900/*/engine.log) + format strings
              printf'ed from --exe's own binary + the step bookkeeping (no network)
Output: --out JSON + '==> ' lines.
"""
import argparse, importlib.util, json, os, re, signal, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("l6s_giveback_bench", HERE / "l6s_giveback_bench.py")
GB = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(GB)
PB = GB.PB

REAL_LOGS = Path("/media/raid0/StrataQ38FN/linux/results/l6-window-20261205-104900")
# the engine's prompt line (two printf variants in production's binary):
#  'prompt %lld tokens = %lld reused + %s read in %.0f ms (%.1f tok/s), %lld generated in %.0f ms (%.1f tok/s), drafts accepted %lld of %lld, %zu checkpoints%s'
#  'prompt %zu tokens = %zu reused + %lld read in %.0f ms (%.1f tok/s), %lld generated in %.0f ms (%.1f tok/s), drafts accepted %lld of %lld (%s)'
PROMPT_RE = re.compile(r"strata serve: prompt (\d+) tokens = (\d+) reused \+ (\d+)(?: of (\d+))? read in (\d+) ms \(([\d.]+) tok/s\), "
                       r"(\d+) generated in (\d+) ms \(([\d.]+) tok/s\), drafts accepted (\d+) of (\d+)"
                       r"(?:, (\d+) checkpoints)?(.*)$")
SPROMPT_RE = re.compile(r"strata batch: slot (\d+) takes a prompt of (\d+) tokens = (\d+) reused \+ (\d+) read in (\d+) ms \(([\d.]+) tok/s\)")
SMTP_RE = re.compile(r"strata batch: slot (\d+): (\d+) of (\d+) MTP proposals accepted")
LANES_RE = re.compile(r"STRATA_SPEC_LANES: lanes ran (\d+) ms \(start (\d+)\): (.*?); drafter catch-ups")
LANE_SLOT_RE = re.compile(r"slot (\d+): (\d+) windows, (\d+) tokens \(([\d.]+) tok/s\), drafts (\d+) of (\d+)")
NOTPARKED_RE = re.compile(r"strata batch: slot (\d+)'s conversation is not parked \((.*)\)\s*$")
TIER_RE = re.compile(r"strata serve: conversation tier: (spilled|kept|restored) (\d+) tokens")
PARK_CAP_RE = re.compile(r"capture=(async|slot \d+|\w+) capture_ms=([\d.]+) wait_ms=([\d.]+)")
KEEP = GB.KEEP +("STRATA_SPEC_LANES", "takes a prompt", "MTP proposals accepted", "is not parked", "conversation tier:")
MAIN_MIN = 1024          # a return whose prompt line reused >= this without a give-back / cache line: the main session
LO = 0.05


def say(m):
    print(m, flush=True)


def parse(s):
    """one engine log line -> dict or None (the l6s bench's parser for give-back / cache / park / takes / hash / mmq,
    plus the full prompt line with the decode part, the slots' prompt / MTP lines, the lane lines, not-parked, tier)"""
    m = PROMPT_RE.search(s)
    if m:
        g = [m.group(i) for i in range(1, 14)]
        return {"kind": "prompt", "prompt": int(g[0]), "reused": int(g[1]), "read": int(g[2]),
                "read_of": int(g[3]) if g[3] else None, "read_ms": int(g[4]), "read_tps": float(g[5]),
                "gen": int(g[6]), "gen_ms": int(g[7]), "gen_tps": float(g[8]), "dr_acc": int(g[9]), "dr_all": int(g[10]),
                "checkpoints": int(g[11]) if g[11] else None, "cancelled": "cancelled" in (m.group(13) or "")}
    m = SPROMPT_RE.search(s)
    if m:
        return {"kind": "sprompt", "slot": int(m.group(1)), "prompt": int(m.group(2)), "reused": int(m.group(3)),
                "read": int(m.group(4)), "read_ms": int(m.group(5)), "read_tps": float(m.group(6))}
    m = SMTP_RE.search(s)
    if m:
        return {"kind": "smtp", "slot": int(m.group(1)), "acc": int(m.group(2)), "all": int(m.group(3))}
    m = LANES_RE.search(s)
    if m:
        sl = [{"slot": int(x[0]), "windows": int(x[1]), "tokens": int(x[2]), "tps": float(x[3]), "dr_acc": int(x[4]),
               "dr_all": int(x[5])} for x in LANE_SLOT_RE.findall(m.group(3))]
        return {"kind": "lanes", "ms": int(m.group(1)), "start": int(m.group(2)), "slots": sl}
    m = NOTPARKED_RE.search(s)
    if m:
        return {"kind": "notparked", "slot": int(m.group(1)), "why": m.group(2)[:200]}
    m = TIER_RE.search(s)
    if m:
        return {"kind": "tier", "op": m.group(1), "tokens": int(m.group(2))}
    if "cuda error" in s.lower():
        return {"kind": "err", "text": s.strip()[:300]}
    x = GB.parse_line(s)
    if x and x["kind"] == "park":
        m = PARK_CAP_RE.search(s)
        x["capture"] = m.group(1) if m else None
        x["capture_ms"] = float(m.group(2)) if m else None
        x["wait_ms"] = float(m.group(3)) if m else None
    return x


class Tail(GB.LogTail):
    """the l6s bench's timestamping tail with this bench's parser"""

    def feed(self, data, t):
        self.buf += data
        *done, self.buf = self.buf.split(b"\n")
        with self.lock:
            for raw in done:
                s = raw.decode(errors="replace")
                if any(k in s for k in KEEP) or "cuda error" in s.lower():
                    p = parse(s)
                    if p:
                        p["t"] = t
                        self.lines.append(p)


# ---- prompts (keyed by --run-id; --size 198800 -> 456 messages -> ~200,000 rendered tokens with Q_DEC) ----------------
def conv(run_id, size, r):
    return PB.convo(f"{run_id}/w200k/{size}/{r}", size)


def q_dec(r):
    return {"role": "user", "content": f"(w200k round {r}) Continue the word list above: write the next 900 words of it in "
                                       f"the same style, separated by spaces, without any other text."}


def fu200(run_id, r):
    k = f"{run_id}/w200k-fu/{r}"
    return {"role": "user", "content": f"[{k}] " + PB.rng_words(k, 150) + " Which of the words in this message also "
                                       "appear in the list above? Answer with one word."}


def fu_back(r):
    return {"role": "user", "content": f"(back {r}) Name the first word of your previous answer, nothing else."}


def foreign(run_id, r):
    k = f"{run_id}/w200k-foreign/{r}"
    return [{"role": "user", "content": f"[{k}] " + PB.rng_words(k, 1800) + " Summarize the words above in one sentence."}]


def q_conc(k, i):
    return {"role": "user", "content": f"(w200k parallel {k}/{i}) Continue the word list above: write the next 900 words of "
                                       f"it in the same style, separated by spaces, without any other text."}   # (> --conc-tokens: both run to length)


# ---- time model ----------------------------------------------------------------------------------------------------------
def cold_s(a):
    return 6.0 + a.size / 4000.0


def rep_s(a):
    """one rep as one_rep() runs it: cold + decode + warm + foreign + return + give-back + 5 pauses + 5 holds + snapshot"""
    return (cold_s(a) + 2.0 + a.dec_tokens / 50.0 + 3.0 + 2.0 + 3.0 + (GB.full_s(a, a.size) if a.gb else 0.0)
            + 5 * a.pause + 5 * a.hold + 2.0)


def conc_rep_s(a):
    return 6.0 + a.conc_tokens / 25.0 + a.pause + a.hold


def conc_s(a):
    if not a.conc_reps:
        return 0.0
    return (cold_s(a) + a.pause if a.reps < 2 else 0.0) + a.conc_reps * conc_rep_s(a)


def warmup_s(a):
    return cold_s(a) + a.pause if a.warmup else 0.0


def est(a):
    return int(warmup_s(a) + a.reps * rep_s(a) + conc_s(a) + 10)


def left(a):
    return float("inf") if not a.deadline else a.deadline - time.time()


# ---- helpers -------------------------------------------------------------------------------------------------------------
def strip_t(x):
    return {k: v for k, v in x.items() if k != "t"}


def own_prompt(lines, r):
    """the request's own engine prompt line, only when UNAMBIGUOUS -> (line or None, how).  Candidates: prompt lines of
    the request's window logged after its send (order), whose prompt count = usage.prompt_tokens; two or more such lines
    -> the one whose generated count = usage.completion_tokens; still none or several -> None ('unknown: ..'): never an
    arbitrary last line (Codex-Astra #23677)"""
    r = r or {}
    pr = [x for x in lines if x["kind"] == "prompt"]
    pt, ct, t0 = r.get("prompt_tokens"), r.get("completion_tokens"), r.get("t_send")
    if not pr:
        return None, "unknown: no engine prompt line in the request's window"
    if not pt:
        return None, f"unknown: no usage.prompt_tokens ({len(pr)} prompt line(s) in the window)"
    hit = [x for x in pr if x["prompt"] == pt and (t0 is None or x.get("t") is None or x["t"] >= t0 - LO)]
    if len(hit) == 1:
        return strip_t(hit[0]), "prompt tokens"
    if not hit:
        return None, f"unknown: no prompt line with {pt} tokens ({len(pr)} other)"
    h2 = [x for x in hit if ct and x.get("gen") == ct]
    if len(h2) == 1:
        return strip_t(h2[0]), "prompt tokens + generated count"
    return None, f"unknown: {len(hit)} prompt lines with {pt} tokens ({len(h2)} with {ct} generated)"


def source(lines, pl):
    """where a returning request's state came from -> (class, detail)"""
    gbs = [x for x in lines if x["kind"] == "gb"]
    if gbs:
        g = gbs[0]
        return "slot-give-back", (f"slot {g['slot']} ({g['what']}) {g['tokens']} tok in {g['total_ms']} ms path {g.get('path')} "
                                  f"copy_ms {g.get('copy_ms')}")
    ca = [x for x in lines if x["kind"] == "cache"]
    if ca:
        c = ca[0]
        return f"cache-{c['op']}-{c['src']}{'-disk' if c.get('disk') else ''}", \
            f"{c['op']} {c['tokens']}{'' if c.get('of') is None else ' of ' + str(c['of'])} tok ({c['src']}) in {c['ms']} ms"
    if pl:
        return ("main" if pl["reused"] >= MAIN_MIN else "cold"), f"prompt line reused {pl['reused']} of {pl['prompt']}"
    return "unknown", "no give-back, cache or prompt line"


def item(r, lines):
    pl, how = own_prompt(lines, r)
    keep = ("gb", "cache", "park", "takes", "sprompt", "smtp", "lanes", "notparked", "tier", "err")
    return {"req": PB.slim(r), "ttft_s": None if r.get("ttft") is None else round(r["ttft"], 4), "wall_s": round(r["dur"], 4),
            "prompt_tokens": r.get("prompt_tokens"), "completion_tokens": r.get("completion_tokens"), "finish": r.get("finish"),
            "err": r.get("err"), "prompt_line": pl, "engine_src": how,
            "lines": [strip_t(x) for x in lines if x["kind"] in keep]}


def path_of(step, it, want_reused=None):
    """the observed path of a step's request: 'cold' | 'reuse' | 'reread' (re-read > MAIN_MIN of the cached state, e.g.
    from a periodic checkpoint) | 'restore' (a give-back / cache line in its window) | 'unknown' (no unambiguous engine
    line).  step 'cold': reused < MAIN_MIN and no give-back / cache line = 'cold', else 'reuse' / 'restore'.  step
    'decode' / 'warm': want_reused = the tokens the cache should hold (decode: its own prompt; warm: the decode request's
    prompt)."""
    pl = it.get("prompt_line")
    if not pl:
        return "unknown"
    gbc = any(x.get("kind") in ("gb", "cache") for x in it.get("lines") or [])
    if step == "cold":
        return "restore" if gbc else ("cold" if pl["reused"] < MAIN_MIN else "reuse")
    if gbc:
        return "restore"
    if pl["reused"] < MAIN_MIN:
        return "cold"
    if want_reused and want_reused - pl["reused"] > MAIN_MIN:
        return "reread"
    return "reuse"


def set_path(it, step, want, want_reused=None):
    it["path"], it["path_want"] = path_of(step, it, want_reused), want
    it["path_ok"] = it["path"] in (want, "unknown")      # unknown: the HTTP numbers count, the engine numbers are missing
    return it


def send(a, m, tail, msgs, max_tokens, keep_text=False):
    ds = []
    r = PB.request(a.url, GB.body(m, msgs, max_tokens, False), 1200, keep_text=keep_text, on_delta=lambda t, n: ds.append((t, n)))
    r["t_last"] = ds[-1][0] if ds else None             # the last text (the usage / DONE wait after it is not decoding)
    hi = r["t_end"] + a.hold
    while time.time() < hi:      # the prompt line follows DONE
        time.sleep(0.02)
    return r, tail.since(r["t_send"] - LO, hi)


def sh(cmd, timeout=10):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def proc_status(pid):
    d = {}
    try:
        for ln in open(f"/proc/{pid}/status"):
            k, _, v = ln.partition(":")
            if k in ("VmRSS", "VmHWM", "RssAnon", "RssFile", "RssShmem"):
                d[k] = round(int(v.split()[0]) / 1048576.0, 2)       # kB -> GiB
    except (OSError, ValueError, IndexError):
        pass
    return d


def mem_snapshot(a):
    """VRAM per GPU, host RAM, the engine's RSS (every process running --exe), the test server cgroup"""
    snap = {"t": round(time.time(), 1), "gpus": [], "engine": [], "cgroup": None}
    for ln in sh(["nvidia-smi", "--query-gpu=index,memory.used,memory.total,memory.free", "--format=csv,noheader,nounits"]).splitlines():
        p = [x.strip() for x in ln.split(",")]
        if len(p) == 4 and all(x.isdigit() for x in p):
            snap["gpus"].append({"gpu": int(p[0]), "used_mib": int(p[1]), "total_mib": int(p[2]), "free_mib": int(p[3])})
    try:
        mi = {ln.split(":")[0]: int(ln.split()[1]) for ln in open("/proc/meminfo") if ln.split()[1:2] and ln.split()[1].isdigit()}
        snap["host"] = {k: round(mi[k] / 1048576.0, 2) for k in ("MemTotal", "MemAvailable", "Cached", "Shmem") if k in mi}
    except OSError:
        snap["host"] = {}
    if a.exe:
        want = os.path.realpath(a.exe)
        for p in os.listdir("/proc"):
            if p.isdigit():
                try:
                    if os.path.realpath(f"/proc/{p}/exe") == want:
                        snap["engine"].append(dict(pid=int(p), **proc_status(p)))
                except OSError:
                    pass
    if a.cgroup:
        cg = {}
        for k in ("memory.current", "memory.peak"):
            try:
                cg[k] = round(int(Path(a.cgroup, k).read_text().split()[0]) / 1073741824.0, 2)
            except (OSError, ValueError, IndexError):
                pass
        snap["cgroup"] = cg or None
    return snap


def mem_line(s):
    g = " ".join(f"G{x['gpu']} {x['used_mib']}/{x['total_mib']}" for x in s.get("gpus", []))
    e = "; ".join(f"pid {x['pid']} RSS {x.get('VmRSS')} (anon {x.get('RssAnon')} file {x.get('RssFile')} shmem {x.get('RssShmem')})"
                  for x in s.get("engine", []))
    return (f"VRAM MiB {g or '?'}; MemAvailable {s.get('host', {}).get('MemAvailable')} GiB; engine GiB {e or '?'}; "
            f"cgroup GiB {s.get('cgroup')}")


def overlap(streams):
    """streams: [{'completion_tokens', 't_end', 'deltas': [(t, chars)]}] -> the window where BOTH streams emit text,
    from the text-delta timestamps: [max(first text), min(last text)] (the usage / DONE wait after a stream's last text
    does not count as streaming; Codex-Astra #23677); per stream the tokens inside it (completion tokens x its text share
    inside the window) and its rate there; the aggregate (sum) in it.  INFO: per stream the whole-life rate (completion
    - 1) / (last - first text), the usage/DONE wait (t_end - last text), the aggregate over the whole text span."""
    res = {"overlap_s": 0.0, "tok_in_overlap": [], "tps_in_overlap": [], "agg_overlap_tps": None, "agg_span_tps": None,
           "life_tps": [], "done_wait_s": [], "first_text": [], "last_text": []}
    T = []
    for s in streams:
        d = [(t, n) for t, n in s.get("deltas") or [] if n > 0]
        T.append((d[0][0], d[-1][0], d) if d else None)
    res["first_text"] = [x and round(x[0], 3) for x in T]
    res["last_text"] = [x and round(x[1], 3) for x in T]
    res["life_tps"] = [stream_tps({"completion_tokens": s.get("completion_tokens"), "t_first": x[0], "t_last": x[1]}) if x else None
                       for s, x in zip(streams, T)]
    res["done_wait_s"] = [round(s["t_end"] - x[1], 3) if x and s.get("t_end") else None for s, x in zip(streams, T)]
    if not streams or any(x is None or not s.get("completion_tokens") for s, x in zip(streams, T)):
        return res
    lo, hi = max(x[0] for x in T), min(x[1] for x in T)
    span = max(x[1] for x in T) - min(x[0] for x in T)
    tot = sum(s["completion_tokens"] for s in streams)
    res["agg_span_tps"] = round(tot / span, 2) if span > 0 else None
    if hi <= lo:
        return res
    tin = []
    for s, (_, _, d) in zip(streams, T):
        ch = sum(n for _, n in d) or 1
        tin.append(s["completion_tokens"] * sum(n for t, n in d if lo <= t <= hi) / ch)
    res.update(overlap_s=round(hi - lo, 3), tok_in_overlap=[round(x, 1) for x in tin],
               tps_in_overlap=[round(x / (hi - lo), 2) for x in tin], agg_overlap_tps=round(sum(tin) / (hi - lo), 2))
    return res


def lanes_eval(lines):
    """the engine's lanes lines of a parallel run -> evidence that two slots generated in the same interval: the lines
    with >= 2 different slots at tokens > 0 ('both'), and per slot over those lines the token-weighted rate
    sum(tokens) / sum(lane ms) (not the median of the lines' rates)"""
    ln = [x for x in lines if x.get("kind") == "lanes"]
    both = [x for x in ln if len({s["slot"] for s in x["slots"] if s["tokens"] > 0}) >= 2]
    per = {}
    for x in both:
        for s in x["slots"]:
            if s["tokens"] > 0:
                p = per.setdefault(s["slot"], [0, 0])
                p[0] += s["tokens"]
                p[1] += x["ms"]
    return {"lanes_lines": len(ln), "both_lines": len(both), "both_ms": sum(x["ms"] for x in both), "evidence": bool(both),
            "slots": [{"slot": k, "tokens": t, "ms": ms, "tps": round(t * 1000.0 / ms, 2) if ms > 0 else None}
                      for k, (t, ms) in sorted(per.items())]}


def lane_txt(ev):
    return ("; ".join(f"slot {x['slot']} {x['tokens']} tok / {x['ms']} ms = {x['tps']} tok/s" for x in ev["slots"])
            + f" ({ev['both_lines']} of {ev['lanes_lines']} lanes lines with two slots)") if ev["slots"] else \
        f"no lanes line with two slots generating ({ev['lanes_lines']} lanes lines)"


def stream_tps(s):
    """(completion - 1) / (last text - first text); t_last falls back to t_end (which includes the usage / DONE wait)"""
    n, t0, t1 = s.get("completion_tokens"), s.get("t_first"), s.get("t_last") or s.get("t_end")
    return round((n - 1) / (t1 - t0), 2) if n and n > 1 and t0 and t1 and t1 > t0 else None


# ---- the steps -----------------------------------------------------------------------------------------------------------
def parks_near(a, tail, r):
    """the asynchronous park lines around a cold read: from the pause before its send to its end (the previous
    conversation's capture may overlap the read) -> [{tokens, capture, capture_ms, wait_ms, t_rel_s (vs the send)}]"""
    # only parks of the PREVIOUS conversation that were logged before this read's first token (they can overlap it);
    # the read's own park (its own prompt tokens, logged after it) is excluded (review of w200k-fix)
    own = (r.get("prompt_tokens") or -1)
    ttft = r.get("ttft") or r.get("ttft_s") or 0.0
    return [{"tokens": x.get("tokens"), "stored": x.get("stored"), "capture": x.get("capture"), "capture_ms": x.get("capture_ms"),
             "wait_ms": x.get("wait_ms"), "t_rel_s": round(x["t"] - r["t_send"], 3),
             "inside_ttft": r["t_send"] <= x["t"] <= r["t_send"] + ttft}
            for x in tail.since(r["t_send"] - a.pause - a.hold - LO, r["t_end"] + a.hold)
            if x["kind"] == "park" and x.get("tokens") != own and x["t"] - r["t_send"] < ttft]


def park_txt(ps):
    return "; ".join(f"{p['tokens']} tok capture={p['capture']} capture_ms {p['capture_ms']} wait_ms {p['wait_ms']} at "
                     f"{p['t_rel_s']:+.1f} s" for p in ps) or "none"


def one_rep(a, m, tail, r):
    X = conv(a.run_id, a.size, r)
    qd = q_dec(r)
    rec = {"rep": r}
    c, L = send(a, m, tail, X + [qd], 1)
    rec["cold"] = set_path(item(c, L), "cold", "cold")
    rec["cold"]["parks"] = parks_near(a, tail, c)
    rec["mem"] = mem_snapshot(a)
    pl = rec["cold"]["prompt_line"] or {}
    say(f"  [w200k rep {r}] cold: {c.get('prompt_tokens')} tok, TTFT {rec['cold']['ttft_s']} s, wall {rec['cold']['wall_s']} s, "
        f"engine {pl.get('read')} read in {pl.get('read_ms')} ms ({rec['cold']['engine_src']}), path {rec['cold']['path']}"
        f"{'' if rec['cold']['path_ok'] else ' (want cold: listed, not in the median)'}; parks around it: "
        f"{park_txt(rec['cold']['parks'])} {c.get('err') or ''}")
    say(f"  [w200k rep {r}] memory after the cold read: {mem_line(rec['mem'])}")
    time.sleep(a.pause)
    d, L = send(a, m, tail, X + [qd], a.dec_tokens, keep_text=True)
    rec["decode"] = set_path(item(d, L), "decode", "reuse", d.get("prompt_tokens"))
    rec["decode"]["client_tps"] = stream_tps(d)
    rec["decode"]["done_wait_s"] = round(d["t_end"] - d["t_last"], 3) if d.get("t_last") else None
    pl = rec["decode"]["prompt_line"] or {}
    say(f"  [w200k rep {r}] decode: {d.get('completion_tokens')} tok (finish {d.get('finish')}), engine {pl.get('gen')} in "
        f"{pl.get('gen_ms')} ms = {pl.get('gen_tps')} tok/s, drafts {pl.get('dr_acc')} of {pl.get('dr_all')} "
        f"({rec['decode']['engine_src']}); client {rec['decode']['client_tps']} tok/s; path {rec['decode']['path']} "
        f"{d.get('err') or ''}")
    time.sleep(a.pause)
    msgs3 = X + [qd, {"role": "assistant", "content": d.get("text") or ""}, fu200(a.run_id, r)]
    w, L = send(a, m, tail, msgs3, a.fu_tokens, keep_text=True)
    rec["warm"] = set_path(item(w, L), "warm", "reuse", (rec["decode"]["prompt_line"] or {}).get("prompt") or d.get("prompt_tokens"))
    pl = rec["warm"]["prompt_line"] or {}
    say(f"  [w200k rep {r}] warm: TTFT {rec['warm']['ttft_s']} s, engine {pl.get('reused')} reused + {pl.get('read')} read in "
        f"{pl.get('read_ms')} ms ({rec['warm']['engine_src']}), path {rec['warm']['path']}"
        f"{'' if rec['warm']['path_ok'] else ' (want reuse: listed, not in the median)'} {w.get('err') or ''}")
    time.sleep(a.pause)
    f, L = send(a, m, tail, foreign(a.run_id, r), a.fu_tokens)
    rec["foreign"] = item(f, L)
    time.sleep(a.pause)
    b, L = send(a, m, tail, msgs3 + [{"role": "assistant", "content": w.get("text") or ""}, fu_back(r)], a.fu_tokens)
    rec["back"] = item(b, L)
    pl = rec["back"]["prompt_line"]
    src, det = source(L, pl)
    if pl is None and src in ("main", "cold", "unknown"):
        src, det = "unknown", f"no unambiguous engine line ({rec['back']['engine_src']})"
    rec["back"]["source"], rec["back"]["source_detail"] = src, det
    rec["back"]["path"] = src + ("+reread" if pl and pl["read"] > MAIN_MIN else "")   # (a re-read > ~1K tokens is its own path)
    pl = pl or {}
    say(f"  [w200k rep {r}] return after a {f.get('prompt_tokens')}-token foreign request: TTFT {rec['back']['ttft_s']} s, "
        f"path {rec['back']['path']} ({rec['back']['source_detail']}), engine {pl.get('reused')} reused + {pl.get('read')} "
        f"read in {pl.get('read_ms')} ms {b.get('err') or ''}")
    time.sleep(a.pause)
    if a.gb:
        if left(a) < GB.full_s(a, a.size) + 10:
            rec["gb"] = {"skipped": True}
        else:
            fr = GB.one_full(a, m, tail, a.size, r, X)          # (the l6 / l6s windows' full control, unchanged)
            g = fr.get("gb") or {}
            rec["gb"] = {"valid": fr["valid"], "why": fr["why"], "tokens": g.get("tokens"), "total_ms": g.get("total_ms"),
                         "copy_ms": g.get("copy_ms"), "path": g.get("path"), "what": g.get("what"), "slot": g.get("slot"),
                         "moved": (", moved" in (g.get("what") or "")) if g else None, "a": fr.get("a"), "b": fr.get("b"),
                         "gb_all": fr.get("gb_all")}
            say(f"  [w200k rep {r}] give-back: {'ok' if fr['valid'] else fr['why']} ({g.get('tokens')} tok, {g.get('total_ms')} ms, "
                f"copy_ms {g.get('copy_ms')}, path {g.get('path')}, {g.get('what')})")
    return rec


def conc_flags(streams, ev):
    """why a parallel run is FLAGGED (listed, left out of the summary's medians): a stream's admission read > MAIN_MIN
    tokens (it re-read state instead of continuing the cached conversation), its engine line unknown, or no lanes line
    with two slots generating"""
    fl = []
    for i, s in enumerate(streams):
        pl = s.get("prompt_line")
        if s.get("err"):
            fl.append(f"stream {i}: {str(s['err'])[:80]}")
        if pl is None:
            fl.append(f"stream {i}: engine line {s.get('engine_src')}")
        elif pl["read"] > MAIN_MIN:
            fl.append(f"stream {i}: admission read {pl['read']} tokens (> {MAIN_MIN})")
    if not ev["evidence"]:
        fl.append(f"no lanes line with two slots generating ({ev['lanes_lines']} lanes lines)")
    return fl


def conc_rep(a, m, tail, k, XA, XB):
    deltas = ([], [])

    def cb(i):
        return lambda t, n: deltas[i].append((t, n))

    thr = []
    for i, X in enumerate((XA, XB)):
        thr.append(PB.run_bg(PB.request, a.url, GB.body(m, X + [q_conc(k, i)], a.conc_tokens, False), 1200, on_delta=cb(i)))
    for th, _ in thr:
        th.join()
    rs = [box.get("r") or {"err": "no result", "t_send": time.time(), "t_end": time.time(), "dur": 0.0} for _, box in thr]
    hi = max(r["t_end"] for r in rs) + a.hold
    while time.time() < hi:
        time.sleep(0.02)
    L = tail.since(min(r["t_send"] for r in rs) - LO, hi)
    st = [{"t_end": r.get("t_end"), "completion_tokens": r.get("completion_tokens"), "deltas": deltas[i]} for i, r in enumerate(rs)]
    ov = overlap(st)
    ev = lanes_eval(L)
    streams = []
    for i, r in enumerate(rs):
        pl, how = own_prompt(L, r)
        streams.append({"req": PB.slim(r), "tps_in_overlap": (ov["tps_in_overlap"] or [None, None])[i],
                        "life_tps": ov["life_tps"][i], "done_wait_s": ov["done_wait_s"][i], "finish": r.get("finish"),
                        "err": r.get("err"), "prompt_line": pl, "engine_src": how})
    rec = {"k": k, "streams": streams,
           "first_text_gap_s": (round(abs(rs[0]["t_first"] - rs[1]["t_first"]), 3) if rs[0].get("t_first") and rs[1].get("t_first") else None),
           **ov, "lanes": ev, "lines": [strip_t(x) for x in L if x["kind"] in ("lanes", "sprompt", "smtp", "prompt", "gb", "cache", "takes",
                                                                              "park", "notparked", "err")]}
    rec["flags"] = conc_flags(streams, ev)
    say(f"  [w200k parallel {k}] in the overlap ({ov['overlap_s']} s, both emitting text): streams "
        f"{' / '.join(str(x) for x in ov['tps_in_overlap']) or '-'} tok/s, aggregate {ov['agg_overlap_tps']} tok/s; INFO whole life "
        f"{' / '.join(str(x) for x in ov['life_tps'])} tok/s ({' / '.join(str(r.get('completion_tokens')) for r in rs)} tok), span "
        f"{ov['agg_span_tps']} tok/s, usage/DONE wait {' / '.join(str(x) for x in ov['done_wait_s'])} s; engine lanes {lane_txt(ev)}; "
        f"admission read {' / '.join(str((s['prompt_line'] or {}).get('read')) for s in streams)}"
        f"{'; FLAGGED: ' + '; '.join(rec['flags']) if rec['flags'] else ''}")
    return rec


def run(a, out):
    m = PB.model_of(a)
    tail = Tail(a.engine_log).start()
    res = {"label": a.label, "run_id": a.run_id, "args": vars(a), "model": m, "reps": [], "conc": [], "partial": False,
           "trimmed": [], "t_start": time.time()}

    def on_int(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGINT, on_int)
    try:
        if a.warmup and left(a) >= warmup_s(a) + rep_s(a) + 10:
            X = conv(a.run_id, a.size, "warmup")                          # (untimed: the engine's first 200K read after boot)
            w, L = send(a, m, tail, X + [q_dec("warmup")], 1)
            res["warmup"] = dict(item(w, L), mem=mem_snapshot(a))
            pl = res["warmup"]["prompt_line"] or {}
            say(f"  [w200k warm-up] untimed cold read: {w.get('prompt_tokens')} tok, TTFT {res['warmup']['ttft_s']} s, engine "
                f"{pl.get('read')} read in {pl.get('read_ms')} ms {w.get('err') or ''}")
            time.sleep(a.pause)
        elif a.warmup:
            res["trimmed"].append("warm-up")
        for r in range(a.reps):
            if left(a) < rep_s(a) + 10:
                say(f"==> w200k: deadline - {r} of {a.reps} reps done WARN")
                res["trimmed"].append(f"reps {r} of {a.reps}")
                break
            res["reps"].append(one_rep(a, m, tail, r))
        done = [x["rep"] for x in res["reps"] if (x.get("cold") or {}).get("prompt_tokens")]    # (read, by usage: HTTP ok)
        if a.conc_reps:
            if len(done) >= 2:
                XA, XB = conv(a.run_id, a.size, done[-1]), conv(a.run_id, a.size, done[-2])
            elif left(a) >= cold_s(a) + conc_rep_s(a) + 10:
                XA = conv(a.run_id, a.size, done[-1] if done else 0)
                XB = conv(a.run_id, a.size, 1000)                         # (an extra conversation, read cold, untimed)
                if not done:
                    PB.request(a.url, GB.body(m, XA + [q_dec(0)], 1, False), 1200)
                    time.sleep(a.pause)
                w = PB.request(a.url, GB.body(m, XB + [q_dec(1000)], 1, False), 1200)
                res["conc_prime"] = PB.slim(w)
                time.sleep(a.pause)
            else:
                XA = XB = None
            for k in range(a.conc_reps):
                if XA is None or left(a) < conc_rep_s(a) + 10:
                    say(f"==> w200k parallel: deadline - {k} of {a.conc_reps} done WARN")
                    res["trimmed"].append(f"parallel {k} of {a.conc_reps}")
                    break
                res["conc"].append(conc_rep(a, m, tail, k, XA, XB))
                time.sleep(a.pause)
    except KeyboardInterrupt:
        res["partial"] = True
        say("==> w200k: interrupted (the window's cap): partial results kept WARN")
    except Exception as e:  # noqa: BLE001 - a benchmark keeps what it has
        res["partial"] = True
        res["error"] = f"{type(e).__name__}: {e}"[:300]
        say(f"==> w200k: error {res['error']}: partial results kept WARN")
    finally:
        tail.close()
        res["mmq"] = [strip_t(x) for x in tail.kinds("mmq")][-1:]
        res["err_lines"] = [strip_t(x) for x in tail.kinds("err")][:20]
        res["notparked"] = [strip_t(x) for x in tail.kinds("notparked")][:20]
        res["t_end"] = time.time()
        Path(out).write_text(json.dumps(res, indent=1))
    say(f"==> w200k: done{' (partial)' if res['partial'] else ''}: {len(res['reps'])} of {a.reps} reps, {len(res['conc'])} of "
        f"{a.conc_reps} parallel reps in {res['t_end'] - res['t_start']:.0f} s (planned ~{est(a)} s); engine lines: CUDA error "
        f"{len(res['err_lines'])}, slot not parked {len(res['notparked'])} INFO")
    return 0


def plan(a):
    say(f"  [w200k] {a.reps} reps at ~{a.size} prompt tokens (conversation key {a.run_id}/w200k/{a.size}/<r>), thinking off, "
        f"temperature 0; pause {a.pause} s, hold {a.hold} s; expected ~{est(a)} s (rep ~{rep_s(a):.0f} s, parallel rep "
        f"~{conc_rep_s(a):.0f} s); engine log {a.engine_log}")
    say(f"  [w200k]   (0) " + (f"warm-up: one untimed cold read of a separate ~{a.size}-token conversation (~{warmup_s(a):.0f} s)"
                               if a.warmup else "warm-up: off (rep 0's cold read is the engine's first 200K read)"))
    say(f"  [w200k]   (1) cold read, max_tokens 1 (~{cold_s(a):.0f} s) + the previous conversation's async park lines "
        f"(capture_ms / wait_ms) + memory snapshot (VRAM per GPU, MemAvailable, engine RSS of {a.exe}, cgroup {a.cgroup})")
    say(f"  [w200k]   (2) decode {a.dec_tokens} tokens (same messages; word-list continuation)  (3) warm follow-up "
        f"(+ reply + ~200-token user turn, {a.fu_tokens} tok)  (4) foreign ~2K request, then the return ({a.fu_tokens} tok)")
    say(f"  [w200k]   (5) " + (f"give-back: l6s_giveback_bench.one_full at {a.size} (A {a.a_tokens} tok, B {a.fb_tokens} tok "
                               f"{a.b_after} s after A's first text)" if a.gb else "give-back: off"))
    say(f"  [w200k]   (6) parallel: {a.conc_reps} x two cached ~{a.size}-token conversations continued together, "
        f"{a.conc_tokens} tokens each; metric = per-stream rate inside the window where both emit text (text-delta "
        f"timestamps), engine lanes lines with two slots (token-weighted per slot); admission read > {MAIN_MIN} -> flagged")
    say(f"  [w200k]   engine lines: only unambiguous matches (prompt count = usage, order, generated count as tie-break); "
        f"a step on another path than wanted is listed under its observed path, outside the medians")


# ---- self-test -------------------------------------------------------------------------------------------------------------
def c_to_py(fmt):
    """a C printf format -> a Python %-format (enough for the engine's formats)"""
    return re.sub(r"%(ll|l|z)?([duxs])", lambda m: "%" + ("d" if m.group(2) in "du" else m.group(2)), fmt)


def self_test(exe=None):
    bad, notes = [], []

    def chk(c, why):
        if not c:
            bad.append(why)

    # (a) every relevant line of the REAL engine logs of the l6 window parses, and its numbers equal an independent count
    logs = sorted(REAL_LOGS.glob("*/engine.log"))
    chk(logs, f"no engine.log under {REAL_LOGS}")
    n = {"prompt": 0, "prompt_dec": 0, "gb": 0, "cache": 0, "park": 0, "park_capture": 0, "lanes": 0, "lanes_two": 0, "takes": 0}
    for p in logs:
        for s in p.read_text(errors="replace").splitlines():
            if "strata serve: prompt " in s and " generated in " in s:
                x = parse(s)
                nums = [int(v) for v in re.findall(r"(?<![\d.])(\d+)(?![\d.])", s.split("strata serve: prompt ", 1)[1])]
                ok = x and x["kind"] == "prompt" and [x["prompt"], x["reused"], x["read"]] == nums[:3] \
                    and x["read_ms"] == nums[3] and x["gen"] == nums[4] and x["gen_ms"] == nums[5] \
                    and (x["dr_acc"], x["dr_all"]) == tuple(int(v) for v in re.search(r"drafts accepted (\d+) of (\d+)", s).groups())
                chk(ok, f"prompt line does not parse: {s[:200]}")
                n["prompt"] += 1
                n["prompt_dec"] += bool(ok and x["gen"] > 1 and x["dr_all"] > 0)
            elif "gave back" in s:
                x = parse(s)
                chk(x and x["kind"] == "gb" and x["tokens"] == int(re.search(r"gave back (\d+)", s).group(1))
                    and (x["path"] is None) == (" path=" not in s), f"give-back line does not parse: {s[:200]}")
                n["gb"] += 1
            elif "conversation cache: restored" in s:
                x = parse(s)
                chk(x and x["kind"] == "cache" and x["src"] in ("live", "checkpoint"), f"restore line does not parse: {s[:200]}")
                n["cache"] += 1
            elif "conversation cache: parked" in s:
                x = parse(s)
                chk(x and x["kind"] == "park" and x["stored"], f"park line does not parse: {s[:200]}")
                if "capture_ms=" in s:
                    cm = re.search(r"capture_ms=([\d.]+) wait_ms=([\d.]+)", s)
                    chk(x and cm and x["capture_ms"] == float(cm.group(1)) and x["wait_ms"] == float(cm.group(2)) and x["capture"],
                        f"park capture_ms / wait_ms do not parse: {s[:200]}")
                    n["park_capture"] += 1
                n["park"] += 1
            elif "STRATA_SPEC_LANES: lanes ran" in s:
                x = parse(s)
                k = s.count("windows, ")
                chk(x and x["kind"] == "lanes" and len(x["slots"]) == k and k >= 1
                    and all(sl["tokens"] >= 0 and sl["tps"] >= 0 for sl in x["slots"]), f"lanes line does not parse: {s[:200]}")
                if x and len({sl["slot"] for sl in x["slots"] if sl["tokens"] > 0}) >= 2:
                    ev = lanes_eval([x])          # (one real line: the token-weighted rate = the line's own per-slot rate)
                    chk(ev["evidence"] and all(abs(e["tps"] - sl["tps"]) <= 0.15 * sl["tps"] + 1 for e, sl in
                                               zip(ev["slots"], sorted(x["slots"], key=lambda q: q["slot"])) if sl["tokens"] > 0),
                        f"lanes_eval on a real two-slot line: {ev} vs {s[:200]}")
                    n["lanes_two"] += 1
                n["lanes"] += 1
            elif " takes " in s and "copied in" in s:
                x = parse(s)
                chk(x and x["kind"] == "takes", f"takes line does not parse: {s[:200]}")
                n["takes"] += 1
    for k, v in n.items():
        chk(v >= 1, f"no real '{k}' line in {REAL_LOGS}")
    notes.append(f"real lines from {len(logs)} engine.log: " + ", ".join(f"{k} {v}" for k, v in n.items()))
    # (b) the binary's own format strings (production's exe), printf'ed with sample values, parse
    if exe:
        try:
            b = Path(exe).read_bytes()
        except OSError:
            b = b""
        chk(b, f"cannot read {exe}")

        def fmt(rx):
            m = re.search(rx.encode(), b)
            return m.group(0).decode() if m else None
        f1 = fmt(r"prompt %lld tokens = %lld reused \+ %s read in %\.0f ms \(%\.1f tok/s\), %lld generated in %\.0f ms \(%\.1f tok/s\), drafts accepted %lld of %lld, %zu checkpoints%s")
        f2 = fmt(r"prompt %zu tokens = %zu reused \+ %lld read in %\.0f ms \(%\.1f tok/s\), %lld generated in %\.0f ms \(%\.1f tok/s\), drafts accepted %lld of %lld \(%s\)")
        f3 = fmt(r"slot %d takes a prompt of %zu tokens = %zu reused \+ %lld read in %\.0f ms \(%\.1f tok/s\)%s")
        f4 = fmt(r"slot %d: %lld of %lld MTP proposals accepted")
        f5 = fmt(r"STRATA_SPEC_LANES: lanes ran %\.0f ms \(start %lld\): %s; drafter catch-ups from batch windows %s \(%s found a hole\)")
        f6 = fmt(r"slot %d: %lld windows, %lld tokens \(%\.1f tok/s\), drafts %lld of %lld \(%\.1f%%\)")
        f7 = fmt(r"slot %d gave back %lld tokens of this conversation \(%s\) in %\.1f ms%s")
        for nm, f in (("prompt", f1), ("prompt (2nd)", f2), ("slot prompt", f3), ("slot MTP", f4), ("lanes", f5), ("lane slot", f6),
                      ("give-back", f7)):
            chk(f, f"{exe} lacks the {nm} format")
        if all((f1, f2, f3, f4, f5, f6, f7)):
            P = c_to_py
            l1 = "strata serve: " + P(f1) % (201234, 0, "201234", 41000.4, 4908.1, 1, 36.0, 27.7, 0, 0, 13, "")
            l1b = "strata serve: " + P(f1) % (201260, 201233, "27", 400.2, 67.5, 512, 6100.0, 83.9, 300, 410, 14, " (cancelled)")
            l2 = "strata serve: " + P(f2) % (201300, 201299, 1, 20.0, 50.0, 256, 3000.0, 85.3, 100, 160, "x")
            sl = P(f6) % (0, 40, 120, 60.5, 50, 80, 62.5) + "; " + P(f6) % (3, 41, 118, 59.0, 49, 81, 60.5)
            l3 = "strata batch: " + P(f5) % (2000.0, 1, sl, "0 + 0 + 0 + 0", "0 + 0 + 0 + 0")
            l4 = "strata batch: " + P(f3) % (3, 201300, 201250, 50, 120.0, 416.7, "")
            l5 = "strata batch: " + P(f4) % (3, 90, 140)
            l6 = "strata batch: " + P(f7) % (3, 201250, "all it holds, and 2 checkpoints of its own, moved", 512.34, " path=direct copy_ms=300.1")
            x1, x1b, x2, x3, x4, x5, x6 = (parse(s) for s in (l1, l1b, l2, l3, l4, l5, l6))
            chk(x1 and x1["kind"] == "prompt" and x1["read"] == 201234 and x1["read_ms"] == 41000 and x1["checkpoints"] == 13
                and not x1["cancelled"], f"binary prompt format: {l1} -> {x1}")
            chk(x1b and x1b["gen"] == 512 and x1b["gen_ms"] == 6100 and x1b["dr_acc"] == 300 and x1b["dr_all"] == 410 and x1b["cancelled"],
                f"binary prompt format (decode, cancelled): {l1b} -> {x1b}")
            chk(x2 and x2["kind"] == "prompt" and x2["gen"] == 256 and x2["checkpoints"] is None, f"binary prompt format 2: {l2} -> {x2}")
            chk(x3 and x3["kind"] == "lanes" and [s["slot"] for s in x3["slots"]] == [0, 3] and x3["slots"][1]["tokens"] == 118
                and x3["slots"][0]["tps"] == 60.5, f"binary lanes format: {l3} -> {x3}")
            chk(x4 and x4["kind"] == "sprompt" and x4["slot"] == 3 and x4["reused"] == 201250 and x4["read"] == 50, f"binary slot prompt: {l4} -> {x4}")
            chk(x5 and x5["kind"] == "smtp" and (x5["acc"], x5["all"]) == (90, 140), f"binary slot MTP: {l5} -> {x5}")
            chk(x6 and x6["kind"] == "gb" and x6["copy_ms"] == 300.1 and x6["path"] == "direct" and x6["tokens"] == 201250,
                f"binary give-back: {l6} -> {x6}")
            notes.append(f"{Path(exe).name}: 7 format strings printf'ed and parsed")
    # (c) bookkeeping: source classes, the overlap window, the client rate, estimate, URL guard, prompts
    G = parse("strata batch: slot 5 gave back 201250 tokens of this conversation (its turn checkpoint) in 300.0 ms path=direct-ckpt copy_ms=120.5")
    Cl = parse("strata serve: conversation cache: restored 201200 of 201260 tokens (checkpoint) in 900.4 ms; parked=3 bytes=1")
    Cd = parse("strata serve: conversation cache: restored 201200 tokens (live) in 9900.4 ms; parked=3 bytes=1 from=disk")
    Pm = parse("strata serve: prompt 201300 tokens = 201250 reused + 50 read in 120 ms (416.7 tok/s), 16 generated in 200 ms (80.0 tok/s), drafts accepted 8 of 12, 13 checkpoints")
    Pc = dict(Pm, reused=0)
    chk(source([G, Pm], Pm)[0] == "slot-give-back" and "copy_ms 120.5" in source([G], None)[1], "source: give-back")
    chk(source([Cl, Pm], Pm)[0] == "cache-restored-checkpoint" and source([Cd], None)[0] == "cache-restored-live-disk", "source: cache")
    chk(source([Pm], Pm)[0] == "main" and source([Pc], Pc)[0] == "cold" and source([], None)[0] == "unknown", "source: main / cold")
    # own_prompt: unambiguous only (Codex-Astra #23677): never an arbitrary last line
    chk(own_prompt([dict(Pm, t=1), dict(Pc, prompt=999, t=2)], {"prompt_tokens": 201300, "t_send": 0.5})[0]["reused"] == 201250,
        "own_prompt by token count")
    x, how = own_prompt([dict(Pc, prompt=999, t=2)], {"prompt_tokens": 201300, "t_send": 0.5})
    chk(x is None and how.startswith("unknown: no prompt line with 201300"), f"own_prompt without a match -> unknown (not the last line): {how}")
    x, how = own_prompt([dict(Pm, t=1), dict(Pm, gen=99, t=2)], {"prompt_tokens": 201300, "completion_tokens": 16, "t_send": 0.5})
    chk(x and x["gen"] == 16 and how == "prompt tokens + generated count", f"own_prompt tie-break by generated count: {how}")
    x, how = own_prompt([dict(Pm, t=1), dict(Pm, t=2)], {"prompt_tokens": 201300, "completion_tokens": 16, "t_send": 0.5})
    chk(x is None and how.startswith("unknown: 2 prompt lines"), f"own_prompt with two equal lines -> unknown: {how}")
    x, how = own_prompt([dict(Pm, t=1)], {"prompt_tokens": 201300, "t_send": 5.0})
    chk(x is None, "own_prompt: a line logged before the send is not the request's (order)")
    chk(own_prompt([Pm], {})[0] is None and own_prompt([], {"prompt_tokens": 5})[1].startswith("unknown"), "own_prompt without usage / lines")
    # observed paths: cold / reuse / reread / restore / unknown; path_ok
    P = lambda reused, read: dict(Pm, prompt=reused + read, reused=reused, read=read)
    ck = {"prompt_line": P(0, 200100), "lines": []}
    chk(path_of("cold", ck) == "cold" and path_of("cold", dict(ck, prompt_line=P(150000, 50100))) == "reuse"
        and path_of("cold", dict(ck, lines=[Cl])) == "restore" and path_of("cold", dict(ck, prompt_line=None)) == "unknown", "path_of cold")
    chk(path_of("decode", {"prompt_line": P(200099, 1), "lines": []}, 200100) == "reuse"
        and path_of("decode", {"prompt_line": P(196000, 4100), "lines": []}, 200100) == "reread"
        and path_of("warm", {"prompt_line": P(200100, 800), "lines": []}, 200100) == "reuse"
        and path_of("warm", {"prompt_line": P(198000, 2900), "lines": []}, 200100) == "reread"
        and path_of("warm", {"prompt_line": P(10, 200890), "lines": []}, 200100) == "cold"
        and path_of("warm", {"prompt_line": P(200100, 800), "lines": [G]}, 200100) == "restore", "path_of decode / warm")
    chk(set_path({"prompt_line": P(196000, 4100), "lines": []}, "warm", "reuse", 200100)["path_ok"] is False
        and set_path({"prompt_line": None, "lines": []}, "warm", "reuse", 200100)["path_ok"] is True, "set_path / path_ok")
    # park lines: capture=async capture_ms / wait_ms
    pk = parse("strata serve: conversation cache: parked 200400 tokens in 1.7 ms; parked=4 bytes=5 evictions=0 snapshot_bytes=3 reused_kv_bytes=0 capture=async capture_ms=883.7 wait_ms=12.5")
    chk(pk and pk["kind"] == "park" and pk["capture"] == "async" and pk["capture_ms"] == 883.7 and pk["wait_ms"] == 12.5, f"park capture: {pk}")
    # the overlap window from TEXT deltas: s1 texts 10..20 s, but its usage / DONE arrives at 30 s (not streaming then)
    s1 = {"t_end": 30.0, "completion_tokens": 101, "deltas": [(round(10.0 + i * 0.1, 1), 4) for i in range(101)]}
    s2 = {"t_end": 25.5, "completion_tokens": 101, "deltas": [(round(15.0 + i * 0.1, 1), 4) for i in range(101)]}
    ov = overlap([s1, s2])
    chk(ov["overlap_s"] == 5.0 and ov["tok_in_overlap"] == [51.0, 51.0] and ov["tps_in_overlap"] == [10.2, 10.2]
        and ov["agg_overlap_tps"] == 20.4 and ov["agg_span_tps"] == round(202 / 15.0, 2) and ov["life_tps"] == [10.0, 10.0]
        and ov["done_wait_s"] == [10.0, 0.5], f"overlap: {ov}")
    ov2 = overlap([s1, dict(s2, deltas=[(round(21.0 + i * 0.1, 1), 4) for i in range(91)])])
    chk(ov2["overlap_s"] == 0.0 and ov2["agg_overlap_tps"] is None and ov2["tps_in_overlap"] == [], f"no overlap: {ov2}")
    chk(overlap([s1, dict(s2, completion_tokens=None)])["agg_span_tps"] is None and overlap([s1, dict(s2, deltas=[])])["agg_overlap_tps"] is None,
        "overlap with a failed stream")
    chk(stream_tps({"completion_tokens": 101, "t_first": 10.0, "t_last": 20.0, "t_end": 30.0}) == 10.0
        and stream_tps({"completion_tokens": 1, "t_first": 1, "t_end": 2}) is None, "stream_tps (last text, not DONE)")
    # lanes: two slots generating, per slot token-weighted (not the median of the lines' rates)
    l1 = parse("strata batch: STRATA_SPEC_LANES: lanes ran 1000 ms (start 1): slot 0: 40 windows, 100 tokens (100.0 tok/s), drafts 50 of 80 (62.5%); slot 3: 41 windows, 50 tokens (50.0 tok/s), drafts 20 of 40 (50.0%); drafter catch-ups from batch windows 0 + 0 + 0 + 0 (0 + 0 + 0 + 0 found a hole)")
    l2 = parse("strata batch: STRATA_SPEC_LANES: lanes ran 3000 ms (start 2): slot 0: 90 windows, 120 tokens (40.0 tok/s), drafts 50 of 80 (62.5%); slot 3: 91 windows, 150 tokens (50.0 tok/s), drafts 20 of 40 (50.0%); drafter catch-ups from batch windows 0 + 0 + 0 + 0 (0 + 0 + 0 + 0 found a hole)")
    l3 = parse("strata batch: STRATA_SPEC_LANES: lanes ran 500 ms (start 3): slot 0: 9 windows, 20 tokens (40.0 tok/s), drafts 5 of 8 (62.5%); drafter catch-ups from batch windows 0 + 0 + 0 + 0 (0 + 0 + 0 + 0 found a hole)")
    ev = lanes_eval([l1, l2, l3])
    chk(ev["evidence"] and ev["both_lines"] == 2 and ev["lanes_lines"] == 3 and ev["both_ms"] == 4000
        and [(e["slot"], e["tokens"], e["tps"]) for e in ev["slots"]] == [(0, 220, 55.0), (3, 200, 50.0)], f"lanes_eval: {ev}")
    chk(not lanes_eval([l3])["evidence"] and lanes_eval([l3])["slots"] == [], "lanes_eval: one slot is no evidence")
    good = [{"prompt_line": P(200400, 40), "engine_src": "prompt tokens"}, {"prompt_line": P(200300, 40), "engine_src": "prompt tokens"}]
    chk(conc_flags(good, ev) == [], "conc_flags: clean run")
    f1 = conc_flags([good[0], {"prompt_line": P(190000, 10440)}], ev)
    f2 = conc_flags([good[0], {"prompt_line": None, "engine_src": "unknown: x"}], lanes_eval([l3]))
    chk(len(f1) == 1 and "admission read 10440" in f1[0] and len(f2) == 2 and "unknown" in f2[0] and "no lanes line" in f2[1],
        f"conc_flags: {f1} / {f2}")
    ns = argparse.Namespace(size=198800, reps=3, dec_tokens=512, fu_tokens=16, conc_reps=3, conc_tokens=512, pause=2.0, hold=0.8,
                            gb=True, a_tokens=160, fb_tokens=16, b_after=0.1, warmup=True)
    e = est(ns)
    chk(400 <= e <= 520, f"estimate {e} s for the defaults (want 400-520)")
    chk(est(argparse.Namespace(**dict(vars(ns), warmup=False))) == int(e - warmup_s(ns)) or
        abs(est(argparse.Namespace(**dict(vars(ns), warmup=False))) - (e - warmup_s(ns))) <= 1, "estimate: the warm-up's share")
    notes.append(f"defaults' estimate {e} s (warm-up {warmup_s(ns):.0f} s, rep {rep_s(ns):.0f} s, parallel rep {conc_rep_s(ns):.0f} s)")
    chk(GB.check_url("http://127.0.0.1:8090") and not GB.check_url("http://127.0.0.1:8091"), "URL guard")
    X0, X1 = conv("t", 198800, 0), conv("t", 198800, 1)
    chk(X0 != X1 and X0[-1]["role"] == "assistant" and len(X0) == 456, "conversations (456 messages at --size 198800)")
    chk(len(foreign("t", 0)[0]["content"].split()) >= 1800 and fu200("t", 0) != fu200("t", 1) and q_conc(0, 0) != q_conc(0, 1),
        "foreign / follow-up prompts")
    chk(c_to_py("a %lld b %zu c %.1f d %s e %d%%") == "a %d b %d c %.1f d %s e %d%%", "c_to_py")
    # (d) production's own template + tokenizer (offline, l6s_giveback_bench.render_kit): the cold prompt is ~200K tokens,
    # the foreign request ~2K, the follow-up ~200; the longest chat of a rep stays far below max_context 262144
    try:
        enc, _ = GB.render_kit()
        nc = len(enc(X0 + [q_dec(0)], False))
        nf = len(enc(foreign("t", 0), False))
        nu = len(enc([fu200("t", 0)], False))
        nl = len(enc(X0 + [q_dec(0), {"role": "assistant", "content": PB.rng_words("t", 900)}, fu200("t", 0),
                           {"role": "assistant", "content": PB.rng_words("u", 16)}, fu_back(0)], False))
        chk(198000 <= nc <= 202000 and 1700 <= nf <= 2300 and 150 <= nu <= 260 and nl < 262144 - 4096,
            f"rendered sizes: cold {nc}, foreign {nf}, follow-up {nu}, longest {nl}")
        notes.append(f"production's template + tokenizer: cold prompt {nc} tokens, foreign {nf}, follow-up {nu}, longest chat {nl} (max_context 262144)")
    except Exception as e:  # noqa: BLE001
        bad.append(f"render check: {type(e).__name__}: {e}"[:200])
    for x in notes:
        say(f"  note: {x}")
    say(f"==> w200k_bench self-test: {'; '.join(bad[:6]) + ' FAIL' if bad else 'parser (real l6-window lines' + (', ' + Path(exe).name + ' formats' if exe else '') + '), sources, overlap, estimate, URL guard PASS'}")
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", choices=("run",))
    ap.add_argument("--url", default="http://127.0.0.1:8091")
    ap.add_argument("--model", default=None)
    ap.add_argument("--run-id", default="w200k")
    ap.add_argument("--label", default="PROD")
    ap.add_argument("--engine-log", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--deadline", type=float, default=None)
    ap.add_argument("--size", type=int, default=198800, help="perf3_bench.convo target; 198800 = 456 messages = ~200,000 rendered prompt tokens (checked in --self-test)")
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--dec-tokens", type=int, default=512)
    ap.add_argument("--fu-tokens", type=int, default=16)
    ap.add_argument("--conc-reps", type=int, default=3)
    ap.add_argument("--conc-tokens", type=int, default=512, help="per stream; 512 so the overlap window dominates (the prompt asks for 900 words)")
    ap.add_argument("--no-warmup", dest="warmup", action="store_false", help="skip step (0), the untimed 200K read after boot")
    ap.add_argument("--no-gb", dest="gb", action="store_false", help="skip step (5)")
    ap.add_argument("--a-tokens", type=int, default=160)
    ap.add_argument("--fb-tokens", type=int, default=16)
    ap.add_argument("--b-after", type=float, default=0.1)
    ap.add_argument("--pause", type=float, default=2.0)
    ap.add_argument("--hold", type=float, default=0.8)
    ap.add_argument("--exe", default=None, help="the engine binary (its processes' RSS; --self-test: its format strings)")
    ap.add_argument("--cgroup", default=None, help="the test server's cgroup dir (memory.current / memory.peak)")
    ap.add_argument("--estimate", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test(a.exe)
    try:
        assert 1000 <= a.size <= 250000 and 1 <= a.reps <= 10 and 1 <= a.dec_tokens <= 4096 and 1 <= a.fu_tokens <= 256
        assert 0 <= a.conc_reps <= 10 and 1 <= a.conc_tokens <= 4096 and a.fb_tokens < a.a_tokens and a.pause >= 0.5 and 0.3 <= a.hold <= 3
    except AssertionError:
        say("bad parameters: size 1000-250000, reps 1-10, dec-tokens 1-4096, fu-tokens 1-256, conc-reps 0-10, conc-tokens 1-4096, "
            "fb-tokens < a-tokens, pause >= 0.5, hold 0.3-3")
        return 2
    if a.estimate:
        print(est(a))
        return 0
    why = GB.check_url(a.url)
    if why:
        say(why)
        return 2
    if a.dry_run:
        plan(a)
        return 0
    if a.cmd != "run" or not a.out:
        say("run needs --out")
        return 2
    return run(a, a.out)


if __name__ == "__main__":
    sys.exit(main())

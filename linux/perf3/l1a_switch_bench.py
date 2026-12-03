#!/usr/bin/env python3
"""l1a_switch_bench.py - the solo -> batch switch scenario of the L1a window (window-l1a.sh): what a cancelled
background park capture (park_capture_take(due=false)) costs the streams when a second request joins a solo answer.

Standard library only (+ perf3_bench.py's request helpers, loaded from this directory by path).  Talks to ONE test
server: 127.0.0.1:8091 only (port 8090 = production and any other port / host are refused).  Prompts are synthetic word
text keyed by --run-id (the window passes one key per window, so every arm gets the same prompts, greedy).

  run        per context size (--sizes, tokens; default 64000,128000,160000 - the sizes the decision rests on; 32000
             can be appended): --convs conversations of that size are warmed (one cold read each, max_tokens 1,
             untimed), one untimed priming switch per conversation (not in the stats), then --reps switches (blocks of
             reps per conversation, or alternating with --order alt): A = conversation + a new user turn asking for a long word continuation (--a-tokens, greedy,
             streamed solo; the prompt is warm: only the new turn is read); --b-after s after A's first text a short cold
             request B (~100 tokens, --b-tokens) is sent, so the engine switches solo -> batch while A streams.
             Recorded per switch: A's per-chunk arrival times (median gap before B, worst gap from B's send to B's first
             text + 1 s), B's TTFT, A / B usage and reply sha256, and the engine log lines that appeared meanwhile
             (a tail thread timestamps every new line of --engine-log as it is written):
               'conversation cache: capture stopped; cancel_wait_ms=.. capture_ms=.. complete=C retain=R cut=a/b ckpt_cancel=Z'
               'slot chain: settle_wait_ms=.. slot=S', 'conversation cache: parked ..', 'prompt N tokens = ..., K checkpoints'
             classed pre (before B's send), switch (B's send - 50 ms .. B's first text + 300 ms) and post.
             Strict identity items (serialized, greedy, --fu-tokens, alone after --pause; the window compares their
             sha256 across arms): after a conversation's last switch a continuation of the switched chain (conversation
             + the last switch's A turn + a fixed assistant text + a fixed ask), after the size a fork follow-up per
             conversation (conversation + the fixed ask).
             A switch counts as valid when A still streamed at B's send, B delivered at least one text delta (B's
             first text) and A still streamed at B's first text (a B without text: invalid, no switch).
             Pauses of --pause s between requests let the capture a request leaves finish (no cancel_wait at A's start).
             --deadline EPOCH (the window: the scenario's cap): a size starts only when its warm-up + 12 switches fit;
             no warm-up / switch starts within --deadline-margin s (+ its own expected time) of it.
             Blocking waits per switch (switch_block_ms): cancel_wait + settle_wait + start_wait (every site) + drop_wait +
             a due park's wait_ms of the lines in the switch window (block_ms).
             Pause continuation (--pc-sizes, default 64K and 128K, after that size's switch block and follow-ups; --pc-reps
             pairs per pause of --pc-pauses, default 3 x 0.1 s, 0.2 s and 1.0 s, interleaved): a completed solo turn T1 of a warm
             conversation, the pause after its end, the next turn T2 of the same conversation (T1 + its reply + an ask).
             T2's start takes the background capture T1 left with due=false (from_live) at age ~ the pause: the !due takes
             of the 50-100 / 100-450 ms (0.1 s, a young running capture; Fable / Gemini #23058 / #23059), 100-450 ms
             (0.2 s) and > 600 ms (1.0 s) classes (the switch hits < 50 ms).  Per pair: T2's TTFT, take (!due / due /
             none), from_live, age_ms / class, cancel_wait, blocking waits, the joined lines; no concurrent stream (worst
             gap None).  A T2 that missed from_live (due park) is diagnosis only (see one_pause's comment).
             SIGINT (the window's timeout) and errors keep what is done ("partial").
  --dry-run  the plan (no network)
  --self-test  synthetic stream + log lines through the gap / line classification and the regexes (no network)
Output: --out JSON + '==> switch <size>: ...' lines.
"""
import argparse, importlib.util, json, os, re, signal, statistics, sys, threading, time, urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("perf3_bench", HERE / "perf3_bench.py")
PB = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(PB)

# (the l1a builds after c8548c2d - 469a9ef4 / 5349bfa3 / ba7a7d32, logging only - add age_ms to the cancel and settle
# lines and three more lines: start_wait_ms of ParkThreads::start, discard_ms of the discard job, capture dropped)
CANCEL_RE = re.compile(r"conversation cache: capture stopped; cancel_wait_ms=([\d.]+)(?: age_ms=([\d.-]+))? capture_ms=([\d.]+) "
                       r"complete=(\d+) retain=(\d+) cut=(\d+)/(\d+) ckpt_cancel=(\d+)")
SETTLE_RE = re.compile(r"slot chain: settle_wait_ms=([\d.]+)(?: age_ms=([\d.-]+))? slot=(-?\d+)")
START_RE = re.compile(r"park threads: start_wait_ms=([\d.]+) site=(\w+)")
DISCARD_RE = re.compile(r"conversation cache: discard_ms=([\d.]+) bytes=(\d+) ckpt_bytes=(\d+) reuse_bytes=(\d+)")
DROP_RE = re.compile(r"conversation cache: capture dropped; drop_wait_ms=([\d.]+) age_ms=([\d.-]+)")
PARKED_RE = re.compile(r"conversation cache: parked (\d+) tokens in ([\d.]+) ms;.*?capture=(\S+) capture_ms=([\d.]+) wait_ms=([\d.]+)")
PROMPT_RE = re.compile(r"strata serve: prompt (\d+) tokens = (\d+) reused \+ (\d+)(?: of \d+)? read in (\d+) ms.*?(\d+) checkpoints")
KEEP = ("capture stopped", "settle_wait_ms", "conversation cache: parked", "strata serve: prompt ", "park threads:",
        "discard_ms=", "capture dropped")
GEN_RE = re.compile(r"(\d+) generated in ")
# the age classes of a !due take (age_ms of 'capture stopped': the capture's age when the next request took it); the
# switch hits < 50 ms, the pause scenario ~50-450 ms (pause 0.1 s), 100-450 ms (0.2 s) and > 600 ms (1.0 s, a complete capture)
AGE_CLASSES = ((0.0, 50.0, "<50"), (50.0, 100.0, "50-100"), (100.0, 450.0, "100-450"), (450.0, 600.0, "450-600"),
               (600.0, float("inf"), ">600"))
MIN_REPS = 12                     # a size starts only when this many switches still fit (the summary's n floor)
SW_LO, SW_HI = 0.05, 0.3          # switch window: B's send - 50 ms .. B's first text (or end) + 300 ms
GAP_TAIL = 1.0                    # worst gap: from B's send to B's first text + 1 s


def say(m):
    print(m, flush=True)


def parse_line(s):
    """one engine log line -> dict (kind + fields) or None"""
    m = CANCEL_RE.search(s)
    if m:
        return {"kind": "cancel", "cancel_wait_ms": float(m.group(1)),
                "age_ms": None if m.group(2) is None else float(m.group(2)), "capture_ms": float(m.group(3)),
                "complete": int(m.group(4)), "retain": int(m.group(5)), "cut": int(m.group(6)), "stages": int(m.group(7)),
                "ckpt_cancel": int(m.group(8))}
    m = SETTLE_RE.search(s)
    if m:
        return {"kind": "settle", "settle_wait_ms": float(m.group(1)),
                "age_ms": None if m.group(2) is None else float(m.group(2)), "slot": int(m.group(3))}
    m = START_RE.search(s)
    if m:
        return {"kind": "start", "start_wait_ms": float(m.group(1)), "site": m.group(2)}
    m = DISCARD_RE.search(s)
    if m:
        return {"kind": "discard", "discard_ms": float(m.group(1)), "bytes": int(m.group(2)), "ckpt_bytes": int(m.group(3)),
                "reuse_bytes": int(m.group(4))}
    m = DROP_RE.search(s)
    if m:
        return {"kind": "drop", "drop_wait_ms": float(m.group(1)), "age_ms": float(m.group(2))}
    m = PARKED_RE.search(s)
    if m:
        return {"kind": "parked", "tokens": int(m.group(1)), "park_ms": float(m.group(2)), "capture": m.group(3),
                "capture_ms": float(m.group(4)), "wait_ms": float(m.group(5))}
    m = PROMPT_RE.search(s)
    if m:
        return {"kind": "prompt", "prompt": int(m.group(1)), "reused": int(m.group(2)), "read": int(m.group(3)),
                "read_ms": int(m.group(4)), "ckpts": int(m.group(5)), "cancelled": "(cancelled)" in s,
                "gen": int(GEN_RE.search(s).group(1)) if GEN_RE.search(s) else None}
    return None


def age_class(age):
    """the age class label of a cancel line's age_ms (None: a build without age_ms)"""
    if age is None:
        return None
    for lo, hi, name in AGE_CLASSES:
        if lo <= age < hi:
            return name
    return AGE_CLASSES[0][2] if age < 0 else None


def block_ms(lines):
    """the blocking waits a request / switch paid in these lines (the decode of every slot stands meanwhile):
    cancel_wait (a !due take) + settle_wait (slot chain) + start_wait (ParkThreads::start, every site) + drop_wait (a
    dropped capture) + wait_ms of a due park (capture=async).  0.0: no such line."""
    t = 0.0
    for x in lines:
        k = x.get("kind")
        t += (x.get("cancel_wait_ms") or 0.0) if k == "cancel" else (x.get("settle_wait_ms") or 0.0) if k == "settle" else \
            (x.get("start_wait_ms") or 0.0) if k == "start" else (x.get("drop_wait_ms") or 0.0) if k == "drop" else \
            (x.get("wait_ms") or 0.0) if k == "parked" and x.get("capture") == "async" else 0.0
    return round(t, 2)


class LogTail:
    """Timestamps every new line of the engine log as it appears (polls every 20 ms; only KEEP lines are stored)."""

    def __init__(self, path):
        self.path, self.lines, self.lock, self.stop = path, [], threading.Lock(), threading.Event()
        self.pos = os.path.getsize(path) if path and os.path.exists(path) else 0
        self.buf, self.th = b"", None

    def start(self):
        if self.path:
            self.th = threading.Thread(target=self._run, daemon=True)
            self.th.start()
        return self

    def _poll(self):
        try:
            with open(self.path, "rb") as f:
                f.seek(self.pos)
                data = f.read()
        except OSError:
            return
        if not data:
            return
        t = time.time()
        self.pos += len(data)
        self.buf += data
        *done, self.buf = self.buf.split(b"\n")
        with self.lock:
            for raw in done:
                s = raw.decode(errors="replace")
                if any(k in s for k in KEEP):
                    p = parse_line(s)
                    if p:
                        p["t"] = t
                        self.lines.append(p)

    def _run(self):
        while not self.stop.is_set():
            self._poll()
            time.sleep(0.02)

    def since(self, t0, t1=None):
        with self.lock:
            return [dict(x) for x in self.lines if x["t"] >= t0 and (t1 is None or x["t"] <= t1)]

    def close(self):
        self.stop.set()
        if self.th:
            self.th.join(timeout=2)
        if self.path:
            self._poll()


def pct(v, q):
    v = sorted(x for x in v if x is not None)
    if not v:
        return None
    if len(v) == 1:
        return v[0]
    k = (len(v) - 1) * q / 100.0
    lo = int(k)
    hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def gaps(times, b_send, b_first, a_end):
    """(median chunk gap of A before B's send, worst gap from B's send to B's first text + GAP_TAIL, ended early)."""
    t = sorted(times)
    pre = [b - a for a, b in zip(t, t[1:]) if b <= b_send]
    hi = (b_first if b_first is not None else b_send) + GAP_TAIL
    # every gap that ends after B's send and starts before hi (the gap spanning the send counts)
    sw = [b - a for a, b in zip(t, t[1:]) if b > b_send and a < hi]
    ended = a_end is not None and b_first is not None and (not t or t[-1] < b_first)
    return (statistics.median(pre) if pre else None, max(sw) if sw else None, ended)


def classify(lines, b_send, b_first, b_end):
    hi = (b_first if b_first is not None else (b_end if b_end is not None else b_send)) + SW_HI
    out = []
    for x in lines:
        x = dict(x)
        x["phase"] = "pre" if x["t"] < b_send - SW_LO else ("switch" if x["t"] <= hi else "post")
        x["t_rel_b"] = round(x["t"] - b_send, 3)
        out.append(x)
    return out


def check_url(url):
    u = urllib.parse.urlsplit(url)
    if u.port == 8090:
        return "refusing port 8090 (production): test servers run on 127.0.0.1:8091"
    if u.port != 8091 or u.hostname not in ("127.0.0.1", "localhost"):
        return f"refusing {url}: this bench talks to 127.0.0.1:8091 only"
    return None


def conv_msgs(run_id, size, c):
    return PB.convo(f"{run_id}/sw{size}/c{c}", size)


def ask_a(i):
    return {"role": "user", "content": f"(round {i}) Continue the word list above: write the next 600 words of it in the "
                                       f"same style, separated by spaces, without any other text."}


ASK_FU = {"role": "user", "content": "Name the three words that appear most often above, most frequent first. "
                                     "Then write two sentences about the text."}
ASK_WARM = {"role": "user", "content": "Reply with OK."}


def msg_b(run_id, size, i):
    return [{"role": "user", "content": f"[{run_id}/b{size}/{i}] " + PB.rng_words(f"{run_id}/b{size}/{i}", 80)
             + " Summarize the words above in one sentence."}]


def plan(a):
    sizes = [int(x) for x in a.sizes.split(",")]
    L = [f"switch: sizes {', '.join(f'{s // 1000}K' for s in sizes)}, {a.convs} conversation(s) each (warm-up: one cold "
         f"read each, max_tokens 1, untimed: {sum(sizes) * a.convs} tokens), {a.reps} switches per size ({a.order} order)",
         f"  each conversation first gets one untimed priming switch (the warm-up's max_tokens 1 takes the BGEN path, so "
         f"the first A would restore from a slot image / RAM, not from live like the later ones; first-touch costs)",
         f"  each: A = conversation + new turn, {a.a_tokens} tokens greedy streamed solo; B (~100-token cold prompt, "
         f"{a.b_tokens} tokens) {a.b_after} s after A's first text; pause {a.pause} s; engine log tail {a.engine_log or '-'}",
         f"  strict identity items ({a.fu_tokens} tokens, greedy, serialized): after a conversation's last switch one "
         f"continuation of the switched chain (conversation + its last switch's A turn + a fixed assistant text + "
         f"follow-up ask), after the size one fork follow-up per conversation (conversation + follow-up ask)",
         f"  pause continuation after the switch block of {', '.join(f'{z // 1000}K' for z in sizes if z in pc_sizes(a)) or 'no size'}: "
         f"{a.pc_reps} x per pause {', '.join(f'{p:g} s' for p in pc_pauses(a))} (interleaved): a solo turn T1 of conversation "
         f"0/1 ({a.pc_tokens} tokens), the pause after its end, the next turn T2 ({a.fu_tokens} tokens) - its start takes the "
         f"background capture T1 left with due=false (age ~ the pause: !due takes in the 50-100 / 100-450 / > 600 ms classes); "
         f"~{sum(pc_est(a, z) for z in sizes):.0f} s",
         f"  a size starts only when its warm-up + {MIN_REPS} switches fit before the deadline; every warm-up / switch "
         f"checks it; estimate ~{est(a)} s (~{per_switch(a):.1f} s per switch); deadline margin {a.deadline_margin} s"]
    return L


def per_switch(a):
    """seconds per switch: pause + A's warm TTFT / the stall / B / settle sleep (~1.5 s) + A's tokens at ~130 tok/s solo
    at long contexts"""
    return a.pause + 1.5 + a.a_tokens / 130


def warm_s(a, size):
    return a.convs * (size / 4500 + a.pause + 1)


def est(a):
    sizes = [int(x) for x in a.sizes.split(",")]
    return int(sum(warm_s(a, z) for z in sizes) + len(sizes) * (a.reps + a.convs) * per_switch(a)
               + len(sizes) * a.convs * 2 * (a.pause + 1.5) + sum(pc_est(a, z) for z in sizes) + 10)


def left(a):
    return None if not a.deadline else a.deadline - time.time()


def a_live_at(times, t):
    """A still streamed at t: a text delta of A arrived at or after t (None: no t)"""
    return None if t is None else bool(times) and max(times) >= t


def switch_why(a_streaming, times, b_first, ra, rb):
    """why a switch is not valid ([] = valid).  Valid only when A still streamed at B's send, B delivered at least one
    text delta (b_first; a B without one never joined the batch as a decoding stream: no switch happened) and A still
    streamed at B's first text (Codex-Astra #23057)."""
    why = []
    if not a_streaming:
        why.append("A ended before B was sent")
    if b_first is None:
        why.append("B gave no text delta")
    elif not a_live_at(times, b_first):
        why.append("A ended before B's first text")
    if ra.get("err") or rb.get("err"):
        why.append(f"error A {ra.get('err')} B {rb.get('err')}")
    return why


def one_switch(a, m, tail, size, c, i, msgs):
    times = []
    rec = {"size": size, "conv": c, "rep": i}
    t_rep = time.time()
    th_a, box_a = PB.run_bg(PB.request, a.url, PB.body(m, msgs + [ask_a(i)], a.a_tokens), 900,
                            lambda t, n: times.append(t))
    t_wait = time.time() + 600
    while not times and th_a.is_alive() and time.time() < t_wait:
        time.sleep(0.005)
    if not times:
        th_a.join()
        r = box_a.get("r") or {}
        rec.update(valid=False, why=f"A gave no text ({r.get('err')})", a=PB.slim(r))
        return rec
    while time.time() < times[0] + a.b_after and th_a.is_alive():
        time.sleep(0.005)
    a_streaming = th_a.is_alive()
    rb = PB.request(a.url, PB.body(m, msg_b(a.run_id, size, f"{c}-{i}"), a.b_tokens), 300)
    th_a.join()
    ra = box_a["r"]
    b_send, b_first = rb["t_send"], rb["t_first"]
    time.sleep(0.15)                                  # (the last lines of B / A in the log)
    med_pre, worst, ended = gaps(times, b_send, b_first, ra["t_end"])
    lines = classify(tail.since(t_rep - 0.01), b_send, b_first, rb["t_end"])
    sw = [x for x in lines if x["phase"] == "switch" and x["kind"] == "cancel"]
    swp = [x for x in lines if x["phase"] == "switch"]
    pr = [x for x in lines if x["kind"] == "prompt"]
    a_line = max(pr, key=lambda x: x["prompt"]) if pr else None
    why = switch_why(a_streaming, times, b_first, ra, rb)
    rec.update(valid=not why, why="; ".join(why), a=PB.slim(ra), b=PB.slim(rb), a_chunks=len(times),
               b_delta=b_first is not None, a_streaming_at_b_first=a_live_at(times, b_first),
               a_gap_med_pre_s=None if med_pre is None else round(med_pre, 4),
               worst_gap_s=None if worst is None else round(worst, 4),
               b_ttft_s=None if rb.get("ttft") is None else round(rb["ttft"], 4),
               switch_cancel_wait_ms=max((x["cancel_wait_ms"] for x in sw), default=None),
               switch_lines=len(sw), a_ckpts=a_line["ckpts"] if a_line else None,
               # the rest of the same stall: slot_chain_settle (A's BGEN admission started the slot chain, B's waits
               # for it), ParkThreads::start waits (a deferred free / discard), the discard job, a dropped capture
               switch_settle_wait_ms=max((x["settle_wait_ms"] for x in swp if x["kind"] == "settle"), default=None),
               switch_start_wait_ms=(round(sum(x["start_wait_ms"] for x in swp if x["kind"] == "start"), 2)
                                     if any(x["kind"] == "start" for x in swp) else None),
               switch_discard_ms=(round(sum(x["discard_ms"] for x in swp if x["kind"] == "discard"), 2)
                                  if any(x["kind"] == "discard" for x in swp) else None),
               switch_drop_wait_ms=max((x["drop_wait_ms"] for x in swp if x["kind"] == "drop"), default=None),
               switch_cancel_age_ms=max((x["age_ms"] for x in sw if x.get("age_ms") is not None), default=None),
               switch_block_ms=block_ms(swp),
               a_prompt_line=a_line, lines=[{k: v for k, v in x.items() if k != "t"} for x in lines],
               a_t_rel_b=[round(t - b_send, 4) for t in times])
    return rec


def size_line(size, reps):
    v = [r for r in reps if r.get("valid")]
    cw = [r["switch_cancel_wait_ms"] for r in v if r.get("switch_cancel_wait_ms") is not None]
    allc = [x for r in reps for x in r.get("lines") or [] if x["kind"] == "cancel"]
    cut = sum(1 for x in allc if x["cut"] > 0)
    wg = [r["worst_gap_s"] for r in v]
    bt = [r["b_ttft_s"] for r in v]
    ck = [r["a_ckpts"] for r in v if r.get("a_ckpts") is not None]
    st = [r.get("switch_settle_wait_ms") for r in v if r.get("switch_settle_wait_ms") is not None]
    sa = [r.get("switch_start_wait_ms") for r in v if r.get("switch_start_wait_ms") is not None]
    bk = [r.get("switch_block_ms") for r in v if r.get("switch_block_ms") is not None]

    def f(x, d=1):
        return "-" if x is None else f"{x:.{d}f}"
    return (f"==> switch {size // 1000}K: {len(reps)} switches, {len(v)} valid, {len(cw)} with a switch cancel line; "
            f"cancel_wait_ms p50/p90/p99 {f(pct(cw, 50))}/{f(pct(cw, 90))}/{f(pct(cw, 99))}; all cancel lines {len(allc)} "
            f"(cut {cut}); worst gap s p50/p90 {f(pct(wg, 50), 3)}/{f(pct(wg, 90), 3)}; B TTFT s p50/p90 "
            f"{f(pct(bt, 50), 3)}/{f(pct(bt, 90), 3)}; blocking waits ms p50/p90 {f(pct(bk, 50))}/{f(pct(bk, 90))}; switch settle_wait ms p50 {f(pct(st, 50))} (n {len(st)}), start_wait ms p50 "
            f"{f(pct(sa, 50))} (n {len(sa)}); A checkpoints median {f(statistics.median(ck) if ck else None, 0)} INFO")


# ---- the pause continuation (the !due takes of the other two age classes) ----------------------------------------------
# A completed solo turn T1 of a warm conversation (conversation + ask_p(i), --pc-tokens, greedy, streamed alone: the
# solo path GEN), then --pc-pauses s after its end the next turn T2 of the same conversation (T1's messages + T1's reply as
# the assistant turn + ASK_PC2), alone again.  The engine starts the background capture of the main sessions right after
# T1 (park_capture_start, generate.cpp G:24565); T2 continues the live conversation (from_live: the prompt starts with
# T1's prompt + reply tokens), so its start takes that capture with due=false (G:19960: due = !from_live || incoming ||
# slot_source >= 0) - a 'capture stopped' line with age_ms ~ the pause: running at 0.2 s (age ~100-450 ms at 64K-128K,
# capture_ms ~ 24 + 18 x checkpoints + 2 x ktok), complete at 1.0 s (> 600 ms).  from_live needs T2's rendered prompt to
# start with T1's tokens: the template renders every assistant turn as '<think>\n' + reasoning + '\n</think>\n\n' +
# content (preserve_thinking undefined), the same text as the generation prompt with enable_thinking false + T1's reply,
# so it holds when the reply text re-tokenizes to the generated ids (word text: expected).  Each T2 records which take it
# got (take = '!due' a cancel line, 'due' a due park, 'none') and from_live (the engine's reused >= T1's prompt +
# generated - 1): a T2 that missed from_live is a due park and is not counted in an age class (diagnosis only).
def ask_p(i):
    return {"role": "user", "content": f"(pause round {i}) Continue the word list above: write the next 200 words of it "
                                       f"in the same style, separated by spaces, without any other text."}


ASK_PC2 = {"role": "user", "content": "Now name the two words that appear most often in your list above."}


def pc_rep_s(a, p):
    """seconds per pause pair: T1 (warm TTFT ~1 s + tokens) + the pause + T2 (~1 s + tokens) + 2 x --pause"""
    return 2.0 + a.pc_tokens / 130 + p + a.fu_tokens / 130 + 2 * a.pause


def pc_est(a, size):
    if size not in pc_sizes(a):
        return 0.0
    return sum(a.pc_reps * pc_rep_s(a, p) for p in pc_pauses(a))


def pc_sizes(a):
    return [int(x) for x in (a.pc_sizes or "").split(",") if x.strip()] if a.pc_reps > 0 else []


def pc_pauses(a):
    return [float(x) for x in (a.pc_pauses or "").split(",") if x.strip()]


def one_pause(a, m, tail, size, c, i, msgs, p):
    rec = {"size": size, "conv": c, "rep": i, "pause_s": p, "concurrent": 0, "worst_gap_s": None}
    m1 = msgs + [ask_p(i)]
    r1 = PB.request(a.url, PB.body(m, m1, a.pc_tokens), 900, keep_text=True)
    t1_end = time.time()
    text = r1.get("text") or ""
    if r1.get("err") or not text.strip():
        rec.update(valid=False, why=f"T1 failed / empty ({r1.get('err')})", t1=PB.slim(r1))
        return rec
    while time.time() < t1_end + p:              # the pause after T1's end (the capture runs meanwhile)
        time.sleep(0.002)
    r2 = PB.request(a.url, PB.body(m, m1 + [{"role": "assistant", "content": text}, ASK_PC2], a.fu_tokens), 600)
    time.sleep(0.15)                              # (T2's prompt line is written at its end)
    first = r2["t_first"] if r2.get("t_first") is not None else r2["t_end"]
    L1 = classify(tail.since(r1["t_send"] - 0.01, r2["t_send"] - SW_LO), r1["t_send"], r1.get("t_first"), r1["t_end"])
    L2 = []
    for x in tail.since(r2["t_send"] - SW_LO):
        x = dict(x)
        x["phase"] = "take" if x["t"] <= first + SW_HI else "post"
        x["t_rel_t2"] = round(x["t"] - r2["t_send"], 3)
        L2.append(x)
    tk = [x for x in L2 if x["phase"] == "take"]
    canc = [x for x in tk if x["kind"] == "cancel"]
    due = [x for x in tk if x["kind"] == "parked" and x.get("capture") == "async"]
    p1 = max((x for x in L1 if x["kind"] == "prompt"), key=lambda x: x["prompt"], default=None)
    p2 = max((x for x in L2 if x["kind"] == "prompt"), key=lambda x: x["prompt"], default=None)
    live = None
    if p1 and p2 and p1.get("gen") is not None:
        live = p2["reused"] >= p1["prompt"] + p1["gen"] - 1
    take = "!due" if canc else ("due" if due else "none")
    age = max((x["age_ms"] for x in canc if x.get("age_ms") is not None), default=None)
    why = []
    if r2.get("err"):
        why.append(f"T2 error {r2.get('err')}")
    rec.update(valid=not why, why="; ".join(why), t1=PB.slim(r1), t2=PB.slim(r2), t1_chars=len(text),
               t2_ttft_s=None if r2.get("ttft") is None else round(r2["ttft"], 4),
               take=take, from_live=live, take_age_ms=age, age_class=age_class(age),
               take_cancel_wait_ms=max((x["cancel_wait_ms"] for x in canc), default=None),
               take_complete=max((x["complete"] for x in canc), default=None),
               take_due_wait_ms=max((x["wait_ms"] for x in due), default=None),
               take_block_ms=block_ms(tk), t1_prompt_line=p1, t2_prompt_line=p2,
               lines=[{k: v for k, v in x.items() if k != "t"} for x in L1 + L2])
    return rec


def pause_line(size, recs):
    def f(x, d=1):
        return "-" if x is None else f"{x:.{d}f}"
    out = []
    for p in sorted({r["pause_s"] for r in recs}):
        v = [r for r in recs if r["pause_s"] == p and r.get("valid")]
        nd = [r for r in v if r.get("take") == "!due"]
        cls = {}
        for r in nd:
            cls[r.get("age_class") or "?"] = cls.get(r.get("age_class") or "?", 0) + 1
        out.append(f"==> pause {size // 1000}K {p:g} s: {len([r for r in recs if r['pause_s'] == p])} pairs, {len(v)} valid; "
                   f"take !due {len(nd)} / due {sum(1 for r in v if r.get('take') == 'due')} / none "
                   f"{sum(1 for r in v if r.get('take') == 'none')}; from_live {sum(1 for r in v if r.get('from_live'))}; "
                   f"age classes {' '.join(f'{k}:{n}' for k, n in sorted(cls.items())) or '-'}; age ms p50 "
                   f"{f(pct([r.get('take_age_ms') for r in nd], 50))}; cancel_wait ms p50 "
                   f"{f(pct([r.get('take_cancel_wait_ms') for r in nd], 50))}; blocking waits ms p50 "
                   f"{f(pct([r.get('take_block_ms') for r in v], 50))}; T2 TTFT s p50/p90 "
                   f"{f(pct([r.get('t2_ttft_s') for r in v], 50), 3)}/{f(pct([r.get('t2_ttft_s') for r in v], 90), 3)} "
                   f"{'INFO' if nd else 'WARN (no !due take: diagnosis only)'}")
    return out


ASK_CONT_A = None                 # the fixed assistant turn of the continuation item (set from --run-id in run())


def cont_msgs(a, msgs, i_last):
    """the continuation item: the conversation + the A turn of its last switch + a fixed assistant text + the follow-up
    ask.  The prefix up to the end of ask_a(i_last) is the chain that went through the switches; A's own (timing
    dependent) reply is not part of it."""
    return msgs + [ask_a(i_last), {"role": "assistant", "content": ASK_CONT_A}, ASK_FU]


def run(a, out):
    global ASK_CONT_A
    m = a.model or PB.model_of(a)
    sizes = [int(x) for x in a.sizes.split(",")]
    ASK_CONT_A = PB.rng_words(f"{a.run_id}/cont", 60)
    out.update(model=m, sizes={}, all_lines=[])
    tail = LogTail(a.engine_log).start()
    out["_tail"] = tail
    ps = per_switch(a)
    try:
        for size in sizes:
            need = a.deadline_margin + 60 + warm_s(a, size) + MIN_REPS * ps
            if left(a) is not None and left(a) < need:
                say(f"==> switch {size // 1000}K: SKIP (deadline: {int(left(a))} s left, needs {int(need)} s for the warm-up "
                    f"+ {MIN_REPS} switches) WARN")
                out.setdefault("skipped", []).append(size)
                continue
            S = out["sizes"][str(size)] = {"warm": [], "prime": [], "reps": [], "followups": {}, "conts": {}}
            convs = [conv_msgs(a.run_id, size, c) for c in range(a.convs)]
            stop = None
            for c, msgs in enumerate(convs):            # warm-up: untimed cold read, then the capture settles
                if left(a) is not None and left(a) < a.deadline_margin + size / 3500 + 10:
                    stop = f"stopped in the warm-up ({int(left(a))} s left: deadline)"
                    break
                r = PB.request(a.url, PB.body(m, msgs + [ASK_WARM], 1), 900)
                S["warm"].append(PB.slim(r))
                if r.get("err"):
                    say(f"==> switch {size // 1000}K: warm-up of conversation {c} failed: {r['err']} FAIL")
                time.sleep(a.pause)
            order = ([(i % a.convs, i) for i in range(a.reps)] if a.order == "alt"
                     else [(c, i) for c in range(a.convs) for i in range(c * a.reps // a.convs, (c + 1) * a.reps // a.convs)])
            last = {}                                    # the planned last switch of each conversation (same in every arm)
            for c, i in order:
                last[c] = i
            primed = set()

            def cont(c):                                 # strict: continue the chain that went through the switches
                if c not in last or (left(a) is not None and left(a) < a.deadline_margin / 2):
                    return
                r = PB.request(a.url, PB.body(m, cont_msgs(a, convs[c], last[c]), a.fu_tokens), 600)
                S["conts"][f"cont{size // 1000}k-c{c}"] = PB.slim(r)
                time.sleep(a.pause)
            for k, (c, i) in enumerate(order if stop is None else []):
                if left(a) is not None and left(a) < a.deadline_margin + ps:
                    stop = f"stopped after {len(S['reps'])} switches (deadline)"
                    break
                if c not in primed:                      # one untimed priming switch per conversation (not in the stats)
                    primed.add(c)
                    if a.order == "alt":                 # (alt: every conversation primed before the first timed switch)
                        for c2 in range(a.convs):
                            primed.add(c2)
                            S["prime"].append(one_switch(a, m, tail, size, c2, -1 - c2, convs[c2]))
                            time.sleep(a.pause)
                    else:
                        S["prime"].append(one_switch(a, m, tail, size, c, -1 - c, convs[c]))
                        time.sleep(a.pause)
                S["reps"].append(one_switch(a, m, tail, size, c, i, convs[c]))
                time.sleep(a.pause)
                if a.order == "block" and (k + 1 == len(order) or order[k + 1][0] != c):
                    cont(c)                              # right after the conversation's block
            if stop:
                say(f"==> switch {size // 1000}K: {stop} WARN")
            if a.order == "alt" and stop is None:
                for c in range(a.convs):
                    cont(c)
            for c, msgs in enumerate(convs):            # strict identity: serialized warm fork follow-ups
                if left(a) is not None and left(a) < a.deadline_margin / 2:
                    break
                r = PB.request(a.url, PB.body(m, msgs + [ASK_FU], a.fu_tokens), 600)
                S["followups"][f"fu{size // 1000}k-c{c}"] = PB.slim(r)
                time.sleep(a.pause)
            say(size_line(size, S["reps"]))
            errs = [k for k, r in list(S["followups"].items()) + list(S["conts"].items()) if r.get("err")]
            say(f"==> switch {size // 1000}K strict items: {len(S['conts'])} continuations, {len(S['followups'])} fork "
                f"follow-ups, {len(errs)} errors; priming switches {len(S['prime'])} (not in the stats) "
                f"{'FAIL' if errs else 'INFO'}")
            if size in pc_sizes(a) and stop is None:     # the pause continuation, after the size's switch block
                S["pause"] = []
                plist = [(k, p) for k in range(a.pc_reps) for p in pc_pauses(a)]   # (pauses interleaved: drift)
                for k, p in plist:
                    if left(a) is not None and left(a) < a.deadline_margin / 2 + pc_rep_s(a, p):
                        say(f"==> pause {size // 1000}K: stopped after {len(S['pause'])} of {len(plist)} pairs (deadline) WARN")
                        break
                    S["pause"].append(one_pause(a, m, tail, size, k % a.convs, f"{k}-{p:g}", convs[k % a.convs], p))
                    time.sleep(a.pause)
                for ln in pause_line(size, S["pause"]):
                    say(ln)
    finally:
        tail.close()
        out["all_lines"] = [{k: (round(v, 3) if k == "t" else v) for k, v in x.items()} for x in tail.lines]
        out.pop("_tail", None)
    return out


def self_test():
    ok = True

    def chk(c, msg):
        nonlocal ok
        say(f"  {'PASS' if c else 'FAIL'}: {msg}")
        ok = ok and c
    p = parse_line("strata serve: conversation cache: capture stopped; cancel_wait_ms=312.45 capture_ms=290.1 complete=0 "
                   "retain=0 cut=3/4 ckpt_cancel=1")
    chk(p and p["kind"] == "cancel" and p["cancel_wait_ms"] == 312.45 and p["cut"] == 3 and p["stages"] == 4
        and p["ckpt_cancel"] == 1, "cancel line parsed")
    p = parse_line("strata serve: slot chain: settle_wait_ms=13.20 slot=5")
    chk(p and p["kind"] == "settle" and p["slot"] == 5, "settle line parsed")
    # the later l1a builds (469a9ef4 / 5349bfa3 / ba7a7d32): age_ms in both lines + three more lines
    p = parse_line("strata serve: conversation cache: capture stopped; cancel_wait_ms=312.45 age_ms=80.5 capture_ms=290.1 "
                   "complete=0 retain=0 cut=3/4 ckpt_cancel=1")
    chk(p and p["kind"] == "cancel" and p["cancel_wait_ms"] == 312.45 and p["age_ms"] == 80.5 and p["capture_ms"] == 290.1
        and p["cut"] == 3 and p["ckpt_cancel"] == 1, "cancel line with age_ms parsed")
    p = parse_line("strata serve: slot chain: settle_wait_ms=13.20 age_ms=4.1 slot=5")
    chk(p and p["kind"] == "settle" and p["settle_wait_ms"] == 13.2 and p["age_ms"] == 4.1 and p["slot"] == 5,
        "settle line with age_ms parsed")
    p = parse_line("strata serve: park threads: start_wait_ms=41.20 site=slot_chain")
    chk(p and p["kind"] == "start" and p["start_wait_ms"] == 41.2 and p["site"] == "slot_chain", "start_wait line parsed")
    p = parse_line("strata serve: conversation cache: discard_ms=38.50 bytes=123 ckpt_bytes=100 reuse_bytes=23")
    chk(p and p["kind"] == "discard" and p["discard_ms"] == 38.5 and p["ckpt_bytes"] == 100, "discard line parsed")
    p = parse_line("strata serve: conversation cache: capture dropped; drop_wait_ms=7.00 age_ms=12.0")
    chk(p and p["kind"] == "drop" and p["drop_wait_ms"] == 7.0, "capture dropped line parsed")
    p = parse_line("strata serve: prompt 113721 tokens = 0 reused + 27104 of 113721 read in 5687 ms (4765.8 tok/s), 0 "
                   "generated in 0 ms (0.0 tok/s), drafts accepted 0 of 0, 4 checkpoints (cancelled)")
    chk(p and p["kind"] == "prompt" and p["read"] == 27104 and p["ckpts"] == 4 and p["cancelled"], "prompt line (cut read)")
    p = parse_line("strata serve: prompt 912 tokens = 0 reused + 912 read in 433 ms (2105.1 tok/s), 171 generated in "
                   "578 ms (295.8 tok/s), drafts accepted 126 of 127, 12 checkpoints")
    chk(p and p["ckpts"] == 12 and not p["cancelled"] and p["gen"] == 171, "prompt line (+ generated)")
    chk([age_class(x) for x in (0.0, 49.9, 50.0, 99.9, 100.0, 449.0, 450.0, 599.9, 600.0, 5000.0, None)]
        == ["<50", "<50", "50-100", "50-100", "100-450", "100-450", "450-600", "450-600", ">600", ">600", None],
        "age classes <50 / 50-100 / 100-450 / 450-600 / >600")
    bl = [{"kind": "cancel", "cancel_wait_ms": 300.0}, {"kind": "settle", "settle_wait_ms": 10.0},
          {"kind": "start", "start_wait_ms": 5.0, "site": "capture"}, {"kind": "start", "start_wait_ms": 1.0, "site": "slot_chain"},
          {"kind": "drop", "drop_wait_ms": 2.0}, {"kind": "parked", "capture": "async", "wait_ms": 7.5},
          {"kind": "discard", "discard_ms": 99.0}, {"kind": "prompt", "read_ms": 400}]
    chk(block_ms(bl) == 325.5 and block_ms([]) == 0.0,
        f"blocking waits = cancel + settle + start (all sites) + drop + due park wait ({block_ms(bl)})")
    p = parse_line("strata serve: conversation cache: parked 51068 tokens in 9.1 ms; parked=151 bytes=1 evictions=3 "
                   "snapshot_bytes=1 reused_kv_bytes=6 capture=async capture_ms=164.1 wait_ms=7.7")
    chk(p and p["kind"] == "parked" and p["wait_ms"] == 7.7, "parked line")
    # A streams every 10 ms from t=100, B sent at 100.5, a 320 ms stall, B's first text at 100.9
    ts = [100 + k * 0.01 for k in range(51)] + [100.82 + k * 0.01 for k in range(100)]
    med, worst, ended = gaps(ts, 100.5, 100.9, 101.9)
    chk(abs(med - 0.01) < 1e-9 and abs(worst - 0.32) < 1e-9 and not ended, f"gaps: median {med:.3f}, worst {worst:.3f}")
    med, worst, ended = gaps([100 + k * 0.01 for k in range(40)], 100.5, 100.9, 100.4)
    chk(ended, "A ended before B's first text is flagged")
    L = classify([{"t": 100.2, "kind": "cancel"}, {"t": 100.6, "kind": "cancel"}, {"t": 101.3, "kind": "cancel"}],
                 100.5, 100.9, 101.0)
    chk([x["phase"] for x in L] == ["pre", "switch", "post"], "line phases pre / switch / post")
    chk(check_url("http://127.0.0.1:8090") and check_url("http://10.0.0.1:8091") and not check_url("http://127.0.0.1:8091"),
        "only 127.0.0.1:8091 accepted")
    chk(abs(pct([1, 2, 3, 4], 50) - 2.5) < 1e-9 and pct([], 50) is None, "percentiles")
    # the tail thread on a real file
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        lp = os.path.join(d, "engine.log")
        open(lp, "w").write("old line capture stopped; cancel_wait_ms=1.0 capture_ms=1.0 complete=1 retain=1 cut=0/4 ckpt_cancel=0\n")
        t = LogTail(lp).start()
        with open(lp, "a") as f:
            f.write("strata serve: conversation cache: capture stopped; cancel_wait_ms=5.00 capture_ms=2.0 complete=1 "
                    "retain=1 cut=0/4 ckpt_cancel=0\nstrata KV prefetch: noise\nstrata serve: slot chain: settle_")
            f.flush()
        time.sleep(0.1)
        with open(lp, "a") as f:
            f.write("wait_ms=2.50 slot=3\n")
        time.sleep(0.1)
        t.close()
        k = [x["kind"] for x in t.lines]
        chk(k == ["cancel", "settle"], f"log tail: only new lines, split writes joined ({k})")
    # run()'s control flow on a fake server (no network): priming, continuations, fork follow-ups, deadline skips
    import contextlib, io, types
    calls = []

    def fake_request(url, b, timeout=900, on_delta=None, keep_text=False, **kw):
        calls.append(b["messages"])
        t0 = time.time()
        r = {"t_send": t0, "t_first": None, "t_end": None, "err": None, "sha": "x", "ttft": None}
        if keep_text:
            r["text"] = "alpha beta gamma"
        for k in range(30 if on_delta else 1):
            time.sleep(0.004)
            t = time.time()
            r["t_first"] = r["t_first"] or t
            if on_delta:
                on_delta(t, 3)
        r["t_end"] = time.time()
        r["ttft"] = r["t_first"] - t0
        return r
    keep = PB.request
    PB.request = fake_request
    quiet = contextlib.redirect_stdout(io.StringIO())
    try:
        ns = types.SimpleNamespace(url="http://127.0.0.1:8091", model="m", run_id="st", sizes="2000,3000", convs=2, reps=4,
                                   order="block", a_tokens=10, b_tokens=4, b_after=0.02, pause=0.0, fu_tokens=4,
                                   deadline=0.0, deadline_margin=40.0, engine_log="", pc_sizes="2000", pc_pauses="0.02,0.05",
                                   pc_reps=2, pc_tokens=8)
        with quiet:
            res = run(ns, {})
        S = res["sizes"]["2000"]
        chk(len(S["prime"]) == 2 and len(S["reps"]) == 4 and sorted(S["conts"]) == ["cont2k-c0", "cont2k-c1"]
            and len(S["followups"]) == 2, f"run: 2 priming switches, 4 switches, 2 continuations, 2 fork follow-ups "
            f"({len(S['prime'])}, {len(S['reps'])}, {sorted(S['conts'])}, {len(S['followups'])})")
        conv0 = conv_msgs("st", 2000, 0)
        cm = [m for m in calls if len(m) == len(conv0) + 3 and m[:len(conv0)] == conv0 and m[-1] == ASK_FU]
        chk(len(cm) == 1 and cm[0][-3] == ask_a(1) and cm[0][-2]["role"] == "assistant" and cm[0][-1] == ASK_FU,
            "continuation = conversation + its last switch's A turn (round 1) + fixed assistant text + the follow-up ask")
        P = S.get("pause") or []
        t2 = [m for m in calls if m[-1] == ASK_PC2]
        chk(len(P) == 4 and [r["pause_s"] for r in P] == [0.02, 0.05, 0.02, 0.05] and "pause" not in res["sizes"]["3000"]
            and len(t2) == 4 and all(m[-2] == {"role": "assistant", "content": "alpha beta gamma"} and m[-3]["content"].startswith("(pause round")
                                     for m in t2),
            f"run: pause continuation at 2K only, 2 x 2 pairs interleaved, T2 = T1 + T1's reply + ask ({len(P)} pairs)")
        chk(est(ns) > est(types.SimpleNamespace(**{**vars(ns), "pc_reps": 0})), "estimate counts the pause continuation")
        ns.order = "alt"
        with quiet:
            res = run(ns, {})
        S = res["sizes"]["3000"]
        chk(len(S["prime"]) == 2 and len(S["reps"]) == 4 and len(S["conts"]) == 2, "run --order alt: same counts")
        ns.order, ns.deadline = "block", time.time() + 60          # < margin 40 + 60 + warm-up + 12 switches
        with quiet:
            res = run(ns, {})
        chk(res.get("skipped") == [2000, 3000] and not res["sizes"], "run: sizes skipped when warm-up + 12 switches do not fit")
        # switch validity (Codex-Astra #23057): B must deliver a text delta, A must still stream at B's first text
        ok_r = {"err": None}
        chk(switch_why(True, [1.0, 2.0, 3.0], 2.5, ok_r, ok_r) == []
            and switch_why(True, [1.0, 2.0, 3.0], None, ok_r, ok_r) == ["B gave no text delta"]
            and switch_why(True, [1.0, 2.0], 2.5, ok_r, ok_r) == ["A ended before B's first text"]
            and switch_why(False, [1.0], None, ok_r, ok_r) == ["A ended before B was sent", "B gave no text delta"],
            "switch_why: valid only with B's text delta and A streaming at B's first text")
        bmode = {"b": "none"}

        def nob_request(url, b, timeout=900, on_delta=None, keep_text=False, **kw):
            isb = b["messages"][-1]["content"].endswith("Summarize the words above in one sentence.")
            t0 = time.time()
            r = {"t_send": t0, "t_first": None, "t_end": None, "err": None, "sha": "x", "ttft": None}
            for k in range(0 if isb and bmode["b"] == "none" else 3 if isb else 40):
                time.sleep(0.004 if not isb else 0.002)
                t = time.time()
                r["t_first"] = r["t_first"] or t
                if on_delta:
                    on_delta(t, 3)
            if isb and bmode["b"] == "late":       # B's first text after A's last chunk
                time.sleep(0.4)
                r["t_first"] = time.time()
            r["t_end"] = time.time()
            r["ttft"] = None if r["t_first"] is None else r["t_first"] - t0
            return r
        PB.request = nob_request
        tl0 = LogTail("")
        ns2 = types.SimpleNamespace(**{**vars(ns), "b_after": 0.01, "deadline": 0.0})
        rn = one_switch(ns2, "m", tl0, 2000, 0, 0, conv0)
        bmode["b"] = "late"
        rl = one_switch(ns2, "m", tl0, 2000, 0, 1, conv0)
        bmode["b"] = "ok"
        ro = one_switch(ns2, "m", tl0, 2000, 0, 2, conv0)
        chk(not rn["valid"] and "B gave no text delta" in rn["why"] and rn["b_delta"] is False
            and not rl["valid"] and "A ended before B's first text" in rl["why"] and rl["a_streaming_at_b_first"] is False
            and ro["valid"] and ro["b_delta"] and ro["a_streaming_at_b_first"],
            f"one_switch: B without a text delta -> invalid ({rn['why']}), B's first text after A's end -> invalid "
            f"({rl['why']}), normal -> valid ({ro['valid']})")
        chk("0 valid" in size_line(2000, [rn, rl]) and "1 valid" in size_line(2000, [rn, rl, ro]),
            "size line counts only valid switches")
        # one_pause on a fake engine log: !due take (cancel line, age 150 ms, from_live) and a due park (not live)
        with tempfile.TemporaryDirectory() as d:
            lp = os.path.join(d, "engine.log")
            open(lp, "w").close()
            tl = LogTail(lp).start()
            mode = {"t2": "cancel"}

            def eng_request(url, b, timeout=900, on_delta=None, keep_text=False, **kw):
                t0 = time.time()
                t2 = b["messages"][-1] == ASK_PC2
                if t2:
                    with open(lp, "a") as fh:
                        fh.write("strata serve: conversation cache: capture stopped; cancel_wait_ms=120.00 age_ms=150.0 "
                                 "capture_ms=400.0 complete=0 retain=0 cut=0/4 ckpt_cancel=0\n" if mode["t2"] == "cancel" else
                                 "strata serve: conversation cache: parked 1064 tokens in 30.0 ms; parked=2 bytes=1 evictions=0 "
                                 "snapshot_bytes=1 reused_kv_bytes=0 capture=async capture_ms=380.0 wait_ms=9.0\n")
                time.sleep(0.03)
                r = {"t_send": t0, "t_first": time.time(), "err": None, "sha": "y", "ttft": None}
                time.sleep(0.03)
                with open(lp, "a") as fh:
                    fh.write("strata serve: prompt 1080 tokens = %d reused + 16 read in 20 ms (1.0 tok/s), 8 generated in 9 ms "
                             "(1.0 tok/s), drafts accepted 0 of 0, 3 checkpoints\n" % (1064 if mode["t2"] == "cancel" else 900)
                             if t2 else "strata serve: prompt 1000 tokens = 900 reused + 100 read in 50 ms (1.0 tok/s), 64 "
                                        "generated in 400 ms (1.0 tok/s), drafts accepted 0 of 0, 3 checkpoints\n")
                r["t_end"] = time.time()
                r["ttft"] = r["t_first"] - t0
                if keep_text:
                    r["text"] = "alpha beta"
                return r
            PB.request = eng_request
            r1 = one_pause(ns, "m", tl, 2000, 0, "0-0.1", conv0, 0.1)
            mode["t2"] = "due"
            time.sleep(0.1)
            r2 = one_pause(ns, "m", tl, 2000, 0, "0-1", conv0, 0.1)
            tl.close()
        chk(r1.get("take") == "!due" and r1.get("from_live") is True and r1.get("age_class") == "100-450"
            and r1.get("take_cancel_wait_ms") == 120.0 and r1.get("take_block_ms") == 120.0 and r1.get("valid"),
            f"pause: !due take found (age class {r1.get('age_class')}, from_live {r1.get('from_live')}, block {r1.get('take_block_ms')})")
        chk(r2.get("take") == "due" and r2.get("from_live") is False and r2.get("age_class") is None
            and r2.get("take_block_ms") == 9.0 and r2.get("take_due_wait_ms") == 9.0,
            f"pause: a T2 that missed from_live is a due park, no age class ({r2.get('take')}, {r2.get('from_live')})")
        pl = pause_line(2000, [r1, r2])
        chk(len(pl) == 1 and "take !due 1 / due 1 / none 0" in pl[0] and "100-450:1" in pl[0], f"pause line ({pl})")
    finally:
        PB.request = keep
    say(f"==> l1a_switch_bench self-test: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", choices=["run"], default="run")
    ap.add_argument("--url", default="http://127.0.0.1:8091")
    ap.add_argument("--model", default="")
    ap.add_argument("--run-id", default="l1a")
    ap.add_argument("--label", default="")
    ap.add_argument("--engine-log", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--sizes", default="64000,128000,160000")
    ap.add_argument("--convs", type=int, default=2)
    ap.add_argument("--reps", type=int, default=20, help="switches per size")
    ap.add_argument("--order", choices=["block", "alt"], default="block")
    ap.add_argument("--a-tokens", type=int, default=400)
    ap.add_argument("--b-tokens", type=int, default=32)
    ap.add_argument("--b-after", type=float, default=0.5)
    ap.add_argument("--pause", type=float, default=2.0)
    ap.add_argument("--fu-tokens", type=int, default=48)
    ap.add_argument("--pc-sizes", default="64000,128000", help="sizes with the pause continuation ('' = none)")
    ap.add_argument("--pc-pauses", default="0.1,0.2,1.0", help="pauses after T1's end (s)")
    ap.add_argument("--pc-reps", type=int, default=3, help="pairs per pause and size (0 = no pause continuation)")
    ap.add_argument("--pc-tokens", type=int, default=64, help="T1's max_tokens")
    ap.add_argument("--deadline", type=float, default=0.0, help="epoch; 0 = none")
    ap.add_argument("--deadline-margin", type=float, default=40.0)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--estimate", action="store_true", help="print the expected seconds and exit")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.estimate:
        print(est(a))
        return 0
    bad = check_url(a.url)
    if bad:
        say(bad)
        return 2
    if a.dry_run:
        for ln in plan(a):
            say(f"  [switch] {ln} -> {a.url} (run id {a.run_id})")
        return 0
    if a.engine_log and not os.path.exists(a.engine_log):
        say(f"==> switch: engine log {a.engine_log} missing: no cancel_wait lines can be joined FAIL")
        return 1
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    t0, res, rc = time.time(), {}, 0
    try:
        run(a, res)
    except KeyboardInterrupt:
        res["partial"], rc = "interrupted (timeout / INT)", 130
        say("==> switch: interrupted, partial results kept FAIL")
    except Exception as e:  # noqa: BLE001 - keep what is there
        res["partial"], rc = f"{type(e).__name__}: {e}"[:300], 1
        say(f"==> switch: {res['partial']} - partial results kept FAIL")
    t = res.pop("_tail", None)
    if t is not None:
        t.close()
        res.setdefault("all_lines", [{k: (round(v, 3) if k == "t" else v) for k, v in x.items()} for x in t.lines])
    res.update(label=a.label, run_id=a.run_id, url=a.url, wall_s=round(time.time() - t0, 1),
               args={k: v for k, v in vars(a).items()})
    if a.out:
        json.dump(res, open(a.out, "w"), indent=1, default=str)
    say(f"(l1a_switch_bench: {res['wall_s']} s{', PARTIAL' if res.get('partial') else ''})")
    return rc


if __name__ == "__main__":
    sys.exit(main())

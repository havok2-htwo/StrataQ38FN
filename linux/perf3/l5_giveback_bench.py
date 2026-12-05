#!/usr/bin/env python3
"""l5_giveback_bench.py - the give-back scenarios of the L5 window (window-l5.sh): what a slot give-back FROM A
CHECKPOINT costs (copy_from_slot with `at`: the host image round trip today, STRATA_SLOT_GIVEBACK_DIRECT=1 the direct
device copy), measured on the engine's give-back line:

  'strata batch: slot S gave back N tokens of this conversation (WHAT) in X ms[ path=P copy_ms=C[ verify_ms=V]]'
     WHAT  'its turn checkpoint' (class turn) | 'a checkpoint of its chain' (class chain) | 'all it holds[, and K
           checkpoint(s) of its own[, moved]]' (class full, the control)
     P     direct-ckpt | host-ckpt | host-ckpt-after-verify-err | direct | host  (only with STRATA_SLOT_GIVEBACK_DIRECT
           set at all, =0 too; production's binary prints no path / copy_ms)

Standard library only (+ perf3_bench.py's request helpers, loaded from this directory by path).  Talks to ONE test
server: 127.0.0.1:8091 only (port 8090 = production and any other host / port are refused).  Prompts are synthetic word
text keyed by --run-id (the window passes one key per window: every arm gets the same prompts), greedy (temperature 0).

How the engine is made to give back (generate.cpp, branch g3-212-q50-l5): a request is read in the main session; an
IDLE slot (!active && cached) that holds a longer start of the prompt than the main session's own state is copied back
(copy_from_slot) - its end (full), its own turn checkpoint (own) or, with STRATA_SLOT_PARK + STRATA_SLOT_CHAIN_REUSE,
a checkpoint of the chain its admission was read with (chain).  A conversation ends in a slot only when its reply ends
while the engine runs batch: so per rep (one per --reps, after one untimed priming rep per size)
  T1   conversation D (--sizes tokens) + user turn q(r), thinking ON, --t1-tokens, streamed solo;
  B    --b-after s after T1's first text a short cold request (~100 prompt tokens, thinking off) that CONTINUES A WORD
       LIST (long by construction: it runs to --b-tokens, default 128 > T1's ~50 tokens left): the engine switches
       solo -> batch, T1 goes on in a slot and its reply ENDS THERE while B still runs; B, left alone, goes back to the
       solo path (#857).  Setup valid: T1 still streamed at B's first text, T1 ended before B, T1 gave --t1-tokens and
       B --b-tokens (a B that stopped at EOS would end first and T1 would go back to the main session: no slot).
       Assumed (logged per rep: the 'takes' slots): T1 and B sit in different pipeline groups (the server spreads
       admissions 0, 3, 6, 9 over the 4 groups of 3); in one group B's windows would pad T1's slot after its end and
       the T2s would find no cached slot.
  T2c  (class chain) D + q(r) EDITED (the last user message changed at its start: the prompt parts from the slot below
       its turn checkpoint) -> the slot gives back a checkpoint of its chain (STRATA_MSG_CKPT_TAIL puts one in front of
       the last message).  Solo, greedy, --fu-tokens, thinking on.  (Chain first: a turn give-back discards the slot's
       chain.)
  T2t  (class turn) D + q(r) + an assistant reply (fixed text; the template renders '<think>\\n\\n</think>\\n\\n' + it,
       the slot holds T1's thinking tokens: the prompt parts right after T1's prompt) + a follow-up user turn ->
       the slot gives back its turn checkpoint.  Solo, greedy, --fu-tokens, thinking on.
  --pause s between all requests (the slot's park capture / the main session's capture finish before the next one);
       a T2 is held --hold s (0.8) after its end for its STATE_HASH / prompt lines before the pause starts.
Then per size --full-reps control give-backs (class full): A = D + qf(r), thinking off, --a-tokens streamed solo; B
(--fb-tokens, shorter than A) --b-after s after A's first text: switch solo -> batch, B ends first, A goes back to the
main session: its slot gives back all it holds (~size tokens).  A / B replies ran batch: timing only, no identity.
T2c / T2t run alone (solo): their replies (sha256 of reasoning + content) are the identity items across arms, keyed
(size, rep, class).  Every engine log line is timestamped as it is written (a tail thread); a T2's lines are those
from its send - 50 ms to its end + --hold s (STATE_HASH is written before DONE, the prompt line right after it).
  --probe    (the window's first arm): after the first size's prime + 2 reps, no turn or no chain give-back of its class
             -> '==> gb probe ... FAIL', the run stops (exit 3) - minutes instead of a whole arm on a broken recipe.
  run        the scenario above; --deadline EPOCH (the window's cap): a size starts only when its warm-up + MIN_REPS reps
             fit; no rep starts unless it fits; SIGINT (the window's timeout) keeps what is done ("partial").
  speed      speed sanity (speed_gate.py style): --speed-reps never-seen ~--speed-tokens-token reads, max_tokens 1,
             thinking off; prints '==> speed: <median> tok/s ...' (prompt tokens / wall incl. HTTP, cold).
  --estimate the run's expected seconds (args as for run)
  --dry-run  the plan (no network)
  --self-test  synthetic engine log lines (every path= variant, verify, startup, STATE_HASH, MMQ) through the parser,
             the line attribution and the rep bookkeeping (no network)
Output: --out JSON + '==> ' lines.
"""
import argparse, importlib.util, json, os, re, signal, statistics, sys, threading, time, urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("perf3_bench", HERE / "perf3_bench.py")
PB = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(PB)

GB_RE = re.compile(r"slot (\d+) gave back (\d+) tokens of this conversation \((.*?)\) in ([\d.]+) ms"
                   r"(?: path=([a-z-]+) copy_ms=([\d.]+)(?: verify_ms=([\d.]+))?)?\s*$")
VERIFY_RE = re.compile(r"giveback verify: (ok|ERR) slot (\d+) tokens (\d+)(.*)$")
VERIFY_MS_RE = re.compile(r"\(([\d.]+) ms\)")
STARTUP_RE = re.compile(r"strata batch: STRATA_SLOT_GIVEBACK_DIRECT=(\d) \(verify=(\d), slot copy direct=(\d)\)")
IGNORED_RE = re.compile(r"STRATA_SLOT_GIVEBACK_DIRECT=1 ignored: STRATA_SLOT_COPY_DIRECT is off")
HASH_RE = re.compile(r"STATE_HASH L=(\d+) gdn=([0-9a-f]+) ple=([0-9a-f]+) tail=([0-9a-f]+) pooled=([0-9a-f]+) "
                     r"kv=([0-9a-f]+) mtp=([0-9a-f]+) stale=([0-9a-f]+) dead=([0-9a-f]+) pooled_full=([0-9a-f]+)")
PROMPT_RE = re.compile(r"strata serve: prompt (\d+) tokens = (\d+) reused \+ (\d+)(?: of \d+)? read in (\d+) ms.*?(\d+) checkpoints")
GEN_RE = re.compile(r"(\d+) generated in ")
TAKES_RE = re.compile(r"strata batch: slot (\d+) takes (\d+) tokens \(copied in ([\d.]+) ms\)")
MMQ_RE = re.compile(r"reads resident experts in place.*?: (\d+) of (\d+) layers")
PATHS = ("direct-ckpt", "host-ckpt", "host-ckpt-after-verify-err", "direct", "host")
HASH_KEYS = ("L", "gdn", "ple", "tail", "pooled", "kv", "mtp", "stale", "dead", "pooled_full")
KEEP = ("gave back", "giveback verify", "STRATA_SLOT_GIVEBACK_DIRECT", "STATE_HASH L=", "strata serve: prompt ",
        "takes ", "reads resident experts in place")
MIN_REPS = 10                    # a size starts only when warm-up + this many reps still fit (path proof: >= 10 per cell)
LO = 0.05                        # a request's lines: from its send - LO ...
CLASS_OF_ROLE = {"chain": "chain", "turn": "turn", "full": "full"}


def say(m):
    print(m, flush=True)


class ProbeFail(Exception):
    """--probe: the first size's prime + 2 reps gave no turn or no chain give-back"""


def gb_class(what):
    if what == "its turn checkpoint":
        return "turn"
    if what == "a checkpoint of its chain":
        return "chain"
    if what.startswith("all it holds"):
        return "full"
    return "other"


def parse_line(s):
    """one engine log line -> dict (kind + fields) or None"""
    m = GB_RE.search(s)
    if m:
        return {"kind": "gb", "slot": int(m.group(1)), "tokens": int(m.group(2)), "what": m.group(3),
                "cls": gb_class(m.group(3)), "total_ms": float(m.group(4)), "path": m.group(5),
                "copy_ms": float(m.group(6)) if m.group(6) is not None else None,
                "verify_ms": float(m.group(7)) if m.group(7) is not None else None}
    m = VERIFY_RE.search(s)
    if m:
        vm = VERIFY_MS_RE.search(m.group(4))
        return {"kind": "verify", "ok": m.group(1) == "ok", "slot": int(m.group(2)), "tokens": int(m.group(3)),
                "ms": float(vm.group(1)) if vm else None, "text": s.strip()[:300]}
    m = STARTUP_RE.search(s)
    if m:
        return {"kind": "startup", "direct": int(m.group(1)), "verify": int(m.group(2)), "copy_direct": int(m.group(3))}
    if IGNORED_RE.search(s):
        return {"kind": "startup", "direct": 1, "verify": None, "copy_direct": 0, "ignored": True}
    m = HASH_RE.search(s)
    if m:
        d = {"kind": "hash"}
        for k, v in zip(HASH_KEYS, m.groups()):
            d[k] = int(v) if k == "L" else v
        return d
    m = PROMPT_RE.search(s)
    if m:
        g = GEN_RE.search(s)
        return {"kind": "prompt", "prompt": int(m.group(1)), "reused": int(m.group(2)), "read": int(m.group(3)),
                "read_ms": int(m.group(4)), "checkpoints": int(m.group(5)), "gen": int(g.group(1)) if g else None}
    m = TAKES_RE.search(s)
    if m:
        return {"kind": "takes", "slot": int(m.group(1)), "tokens": int(m.group(2)), "copy_ms": float(m.group(3))}
    m = MMQ_RE.search(s)
    if m:
        return {"kind": "mmq", "inplace": int(m.group(1)), "layers": int(m.group(2))}
    return None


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

    def feed(self, data, t):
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

    def _poll(self):
        try:
            with open(self.path, "rb") as f:
                f.seek(self.pos)
                data = f.read()
        except OSError:
            return
        if data:
            self.pos += len(data)
            self.feed(data, time.time())

    def _run(self):
        while not self.stop.is_set():
            self._poll()
            time.sleep(0.02)

    def since(self, t0, t1=None):
        with self.lock:
            return [dict(x) for x in self.lines if x["t"] >= t0 and (t1 is None or x["t"] <= t1)]

    def kinds(self, kind):
        with self.lock:
            return [dict(x) for x in self.lines if x["kind"] == kind]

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


def check_url(url, production_proof=False):
    u = urllib.parse.urlsplit(url)
    if production_proof:
        # deploy-l5.sh / deploy-l6.sh path proof (Fable-5.2 #23565): ONE small give-back scenario against production
        if url.rstrip("/") != "http://127.0.0.1:8090":
            return f"--production-proof talks to http://127.0.0.1:8090 only (got {url})"
        return None
    if u.port == 8090:
        return "refusing port 8090 (production): test servers run on 127.0.0.1:8091"
    if u.port != 8091 or u.hostname not in ("127.0.0.1", "localhost"):
        return f"refusing {url}: this bench talks to 127.0.0.1:8091 only"
    return None


PROOF_MAX_FULL = 2   # deploy-l6.sh: up to 2 full controls (an own-checkpoint full give-back, ', moved' with L6)


def proof_refusal(a):
    """None if the --production-proof arguments are allowed, else the refusal text (deploy-l5.sh: --reps 1 --full-reps 0;
    deploy-l6.sh: --reps 0 --full-reps 2): cmd run, ONE size <= 16000, reps <= 2, full-reps 0..PROOF_MAX_FULL, no --probe"""
    s = sizes_of(a)
    if (a.cmd == "run" and len(s) == 1 and s[0] <= 16000 and 0 <= a.reps <= 2 and 0 <= a.full_reps <= PROOF_MAX_FULL
            and not a.probe):
        return None
    return (f"--production-proof allows only: run, one size <= 16000, --reps <= 2, --full-reps 0-{PROOF_MAX_FULL}, "
            f"no --probe")


# ---- prompts (keyed by --run-id: the same for every arm) ------------------------------------------------------------
def conv(run_id, size):
    return PB.convo(f"{run_id}/l5/{size}", size)


def q_turn(r):
    return {"role": "user", "content": f"(round {r}) Read the word list above once more and name the five words that "
                                       f"appear most often in it, most frequent first, with a short reason each."}


def q_edit(r):     # the same message edited at its start: the prompt parts from the slot's tokens below its turn checkpoint
    return {"role": "user", "content": f"[edited] (round {r}) Read the word list above once more and name the five words "
                                       f"that appear most often in it, most frequent first, with a short reason each."}


def canned(r):
    return {"role": "assistant", "content": f"(round {r}) The most frequent words are harbor, lantern, meadow, copper "
                                            f"and orbit; they recur throughout the list."}


FU = {"role": "user", "content": "Now name the word that appears least often above, and count how often it appears."}
ASK_WARM = {"role": "user", "content": "Reply with OK."}


def q_full(r):
    return {"role": "user", "content": f"(full round {r}) Continue the word list above: write the next 300 words of it "
                                       f"in the same style, separated by spaces, without any other text."}


def msg_b(run_id, tag, size, i, long=False):
    """B's prompt.  long=True (the rep's B): it must OUTLAST T1 (T1's reply has to end while B still runs batch), so B
    continues a word list - long by construction, max_tokens is reached (setup_valid checks completion == --b-tokens).
    long=False (the full control's B): it must end FIRST - a one-sentence summary, capped at --fb-tokens."""
    head = f"[{run_id}/{tag}{size}/{i}] " + PB.rng_words(f"{run_id}/{tag}{size}/{i}", 80)
    if long:
        return [{"role": "user", "content": head + " Continue the word list above: write the next 400 words of it in "
                                                   "the same style, separated by spaces, without any other text."}]
    return [{"role": "user", "content": head + " Summarize the words above in one sentence."}]


def body(model, messages, max_tokens, think):
    return {"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": 0, "stream": True,
            "stream_options": {"include_usage": True}, "chat_template_kwargs": {"enable_thinking": bool(think)}}


# ---- time model (seconds; the window's plan and the deadline checks) --------------------------------------------------
def sizes_of(a):
    return [int(x) for x in a.sizes.split(",") if x.strip()]


def warm_s(a, size):
    return 4.0 + size / 6000.0


def rep_s(a, size):
    """T1 + B (B's tokens at ~90 tok/s, batch; conservative: B runs solo again once T1 ended), T2c, T2t (give-back +
    read + fu tokens) + the fixed idle exactly as one_rep() runs it: 0.3 s after the pair, 3 pauses, 2 holds"""
    k = size / 1000.0
    return 0.3 + 3 * a.pause + 2 * a.hold + 2.0 + 0.02 * k + a.b_tokens / 90.0 + 2 * (1.0 + 0.015 * k + a.fu_tokens / 110.0)


def full_s(a, size):
    """A + B (A's tokens) + the fixed idle as one_full() runs it: 0.4 s + 1 pause"""
    return 0.4 + a.pause + 2.0 + 0.012 * size / 1000.0 + a.a_tokens / 110.0


def size_s(a, size):
    return warm_s(a, size) + (a.reps + 1) * rep_s(a, size) + a.full_reps * full_s(a, size)


def size_need(a, size):
    """a size starts only when its warm-up + min(MIN_REPS, --reps) reps + the priming rep fit"""
    return warm_s(a, size) + (min(MIN_REPS, a.reps) + 1) * rep_s(a, size) + 15


def est(a):
    return int(sum(size_s(a, s) for s in sizes_of(a)) + 10)


def left(a):
    return float("inf") if not a.deadline else a.deadline - time.time()


# ---- one rep ----------------------------------------------------------------------------------------------------------
def gb_lines(lines):
    return [{k: v for k, v in x.items() if k != "t"} for x in lines if x["kind"] == "gb"]


def pick_gb(lines, cls):
    """the give-back line of class cls in a request's window (the first), and all give-back lines there"""
    gbs = gb_lines(lines)
    hit = [g for g in gbs if g["cls"] == cls]
    return (hit[0] if hit else None), gbs


def item_record(role, r, lines, cls_expected):
    """one solo request (T2c / T2t) and its engine lines -> the record the summary reads"""
    gb, gbs = pick_gb(lines, cls_expected)
    ver = [{k: v for k, v in x.items() if k != "t"} for x in lines if x["kind"] == "verify"]
    hs = [{k: v for k, v in x.items() if k not in ("t", "kind")} for x in lines if x["kind"] == "hash"]
    pr = [x for x in lines if x["kind"] == "prompt"]
    why = []
    if r.get("err"):
        why.append(f"error {r['err']}")
    if not r.get("t_first"):
        why.append("no text")
    if gb is None:
        why.append(f"no '{cls_expected}' give-back line (lines: {', '.join(g['cls'] for g in gbs) or 'none'})")
    return {"role": role, "valid": not why, "why": "; ".join(why), "req": PB.slim(r),
            "ttft_s": None if r.get("ttft") is None else round(r["ttft"], 4), "sha": r.get("sha"),
            "completion_tokens": r.get("completion_tokens"), "gb": gb, "gb_all": gbs, "verify": ver,
            "hash": hs[-1] if hs else None, "hash_n": len(hs),
            "prompt_line": {k: v for k, v in pr[-1].items() if k != "t"} if pr else None}


def solo(a, m, tail, msgs, max_tokens, think, role, cls):
    r = PB.request(a.url, body(m, msgs, max_tokens, think), 900)
    hi = r["t_end"] + a.hold
    while time.time() < hi:      # (STATE_HASH is written before DONE, the prompt line right after it: --hold covers both)
        time.sleep(0.02)
    return item_record(role, r, tail.since(r["t_send"] - LO, hi), cls)


def pair(a, m, msgs_a, tok_a, think_a, msgs_b, tok_b):
    """A streamed; B sent --b-after s after A's first text.  -> (ra, rb, a's chunk times)"""
    times, first = [], threading.Event()

    def on_delta(t, n):
        times.append(t)
        first.set()

    th_a, box_a = PB.run_bg(PB.request, a.url, body(m, msgs_a, tok_a, think_a), 900, on_delta=on_delta)
    rb = None
    while th_a.is_alive() and not first.wait(0.05):
        pass
    if first.is_set():
        time.sleep(a.b_after)
        th_b, box_b = PB.run_bg(PB.request, a.url, body(m, msgs_b, tok_b, False), 600)
        th_b.join()
        rb = box_b.get("r")
    th_a.join()
    return box_a.get("r"), rb, times


def setup_valid(ra, rb, times, t1_tokens=None, b_tokens=None):
    """T1 streamed at B's first text (the switch happened while it ran) and ended before B (its reply ended in a slot);
    with the counts given: T1 and B both ran to max_tokens (B long by construction: it outlasts T1)"""
    why = []
    if ra is None or ra.get("err"):
        why.append(f"T1 failed ({(ra or {}).get('err')})")
    if rb is None:
        why.append("B not sent (T1 gave no text)")
    elif rb.get("err") or rb.get("t_first") is None:
        why.append(f"B failed / no text ({rb.get('err')})")
    if not why:
        if not any(t > rb["t_first"] for t in times):
            why.append("T1 no longer streamed at B's first text (no switch while it ran)")
        if ra["t_end"] >= rb["t_end"]:
            why.append("T1 ended after B (its reply did not end in a slot)")
        if t1_tokens is not None and ra.get("completion_tokens") != t1_tokens:
            why.append(f"T1 gave {ra.get('completion_tokens')} tokens, not {t1_tokens} (finish {ra.get('finish')})")
        if b_tokens is not None and rb.get("completion_tokens") != b_tokens:
            why.append(f"B gave {rb.get('completion_tokens')} tokens, not {b_tokens} (finish {rb.get('finish')})")
    return why


def setup_slots(aux, t1_prompt):
    """the 'takes' slots of T1 (the take nearest T1's prompt size) and of B (the smallest take) in a rep's setup"""
    tk = [x for x in aux if x.get("kind") == "takes"]
    if not tk:
        return {"t1": None, "b": None}
    t1 = min(tk, key=lambda x: abs(x["tokens"] - (t1_prompt or 1 << 30)))
    b = min(tk, key=lambda x: x["tokens"])
    return {"t1": t1["slot"], "b": b["slot"] if b is not t1 else None}


def one_rep(a, m, tail, size, r, d, prime):
    rec = {"size": size, "rep": r, "prime": prime}
    ra, rb, times = pair(a, m, d + [q_turn(r)], a.t1_tokens, True, msg_b(a.run_id, "b", size, r, long=True), a.b_tokens)
    why = setup_valid(ra, rb, times, a.t1_tokens, a.b_tokens)
    t_hi = max(x["t_end"] for x in (ra, rb) if x) + 0.3
    time.sleep(0.3)
    aux = [{k: v for k, v in x.items() if k != "t"} for x in tail.since((ra or {}).get("t_send", 0) - LO, t_hi)
           if x["kind"] in ("gb", "verify", "takes")]
    rec["setup"] = {"valid": not why, "why": "; ".join(why), "t1": PB.slim(ra or {}), "b": PB.slim(rb or {}),
                    "t1_chunks_after_b_first": sum(1 for t in times if rb and rb.get("t_first") and t > rb["t_first"]),
                    "slots": setup_slots(aux, (ra or {}).get("prompt_tokens")), "lines": aux}
    time.sleep(a.pause)
    rec["chain"] = solo(a, m, tail, d + [q_edit(r)], a.fu_tokens, True, "chain", "chain")
    time.sleep(a.pause)
    rec["turn"] = solo(a, m, tail, d + [q_turn(r), canned(r), FU], a.fu_tokens, True, "turn", "turn")
    time.sleep(a.pause)
    return rec


def one_full(a, m, tail, size, r, d):
    rec = {"size": size, "rep": r, "role": "full"}
    ra, rb, times = pair(a, m, d + [q_full(r)], a.a_tokens, False, msg_b(a.run_id, "f", size, r), a.fb_tokens)
    time.sleep(0.4)
    why = []
    if ra is None or ra.get("err") or rb is None or rb.get("err"):
        why.append(f"A / B failed ({(ra or {}).get('err')} / {(rb or {}).get('err') if rb else 'not sent'})")
    elif not rb.get("t_end") or ra["t_end"] <= rb["t_end"]:
        why.append("A ended before B (no switch back)")
    lines = tail.since((rb or ra or {}).get("t_end", 0) - 0.2, (ra or {}).get("t_end", 0) + 0.4) if not why else []
    gb, gbs = pick_gb([x for x in lines if x["kind"] != "gb" or x["tokens"] >= min(1000, size // 2)], "full")
    if not why and gb is None:
        why.append(f"no 'full' give-back line after B's end (lines: {', '.join(g['cls'] for g in gb_lines(lines)) or 'none'})")
    rec.update(valid=not why, why="; ".join(why), a=PB.slim(ra or {}), b=PB.slim(rb or {}), gb=gb, gb_all=gbs)
    time.sleep(a.pause)
    return rec


def size_line(size, reps, fulls):
    def f(x, d=1):
        return "-" if x is None else f"{x:.{d}f}"
    out = []
    for cls in ("chain", "turn"):
        it = [x[cls] for x in reps if not x["prime"] and x.get(cls)]
        ok = [x for x in it if x["valid"]]
        paths = {}
        for x in ok:
            p = x["gb"].get("path") or "-"
            paths[p] = paths.get(p, 0) + 1
        tot = [x["gb"]["total_ms"] for x in ok]
        cp = [x["gb"]["copy_ms"] for x in ok if x["gb"].get("copy_ms") is not None]
        tk = [x["gb"]["tokens"] for x in ok]
        out.append(f"==> gb {size // 1000}K {cls}: {len(ok)} of {len(it)} with the line, paths "
                   f"{' '.join(f'{k}:{v}' for k, v in sorted(paths.items())) or '-'}, tokens p50 {f(pct(tk, 50), 0)}, "
                   f"total ms p50/p95 {f(pct(tot, 50))}/{f(pct(tot, 95))}, copy_ms p50/p95 {f(pct(cp, 50))}/{f(pct(cp, 95))}, "
                   f"T2 ttft p50 {f(pct([x['ttft_s'] for x in ok], 50), 3)} s")
    st = [x for x in reps if not x["prime"]]
    ok = [x for x in fulls if x["valid"]]
    out.append(f"==> gb {size // 1000}K setup: {sum(1 for x in st if x['setup']['valid'])} of {len(st)} valid; full: "
               f"{len(ok)} of {len(fulls)}, total ms p50 {f(pct([x['gb']['total_ms'] for x in ok], 50))}, copy_ms p50 "
               f"{f(pct([x['gb']['copy_ms'] for x in ok if x['gb'].get('copy_ms') is not None], 50))}")
    return out


def run(a, out):
    m = PB.model_of(a)
    tail = LogTail(a.engine_log).start()
    res = {"label": a.label, "run_id": a.run_id, "args": vars(a), "model": m, "sizes": {}, "partial": False,
           "t_start": time.time()}
    stop = {"why": None}

    def on_int(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGINT, on_int)
    probe_pending = bool(a.probe)
    try:
        for size in sizes_of(a):
            need = size_need(a, size)
            if left(a) < need:
                say(f"==> gb {size // 1000}K: SKIP (needs ~{need:.0f} s, {left(a):.0f} s left before the deadline) WARN")
                res["sizes"][str(size)] = {"skipped": True}
                continue
            d = conv(a.run_id, size)
            S = res["sizes"][str(size)] = {"reps": [], "full": [], "skipped": False}
            w = PB.request(a.url, body(m, d + [ASK_WARM], 1, False), 900)     # cold read, untimed
            S["warm"] = PB.slim(w)
            say(f"  [gb {size // 1000}K] warm: {w.get('prompt_tokens')} tokens in {w['dur']:.1f} s {w.get('err') or ''}")
            time.sleep(a.pause)
            for r in range(a.reps + 1):
                if left(a) < rep_s(a, size) + 10:
                    say(f"==> gb {size // 1000}K: deadline - {r} of {a.reps + 1} reps done WARN")
                    break
                rec = one_rep(a, m, tail, size, r, d, prime=(r == 0))
                S["reps"].append(rec)
                su = rec["setup"]
                say(f"  [gb {size // 1000}K rep {r}{' prime' if r == 0 else ''}] setup {'ok' if su['valid'] else su['why']} "
                    f"(T1 {su['t1'].get('completion_tokens')}/{a.t1_tokens} tok, B {su['b'].get('completion_tokens')}/{a.b_tokens} tok, "
                    f"slots T1 {su['slots']['t1']} B {su['slots']['b']}); "
                    + "; ".join(f"{c} {'ok' if rec[c]['valid'] else rec[c]['why']}"
                                + (f" ({rec[c]['gb']['tokens']} tok {rec[c]['gb']['total_ms']} ms path {rec[c]['gb'].get('path')} copy {rec[c]['gb'].get('copy_ms')})" if rec[c]["gb"] else "")
                                for c in ("chain", "turn")))
                if probe_pending and r == min(2, a.reps):
                    # early probe (first size only): the prime + 2 reps must show a turn AND a chain give-back of
                    # their class - else the recipe does not work on this engine: stop now, not after the whole arm
                    probe_pending = False
                    got = {c: sum(1 for x in S["reps"] if x[c]["valid"]) for c in ("chain", "turn")}
                    sv = sum(1 for x in S["reps"] if x["setup"]["valid"])
                    pr = {"size": size, "reps": len(S["reps"]), "setup_valid": sv, "chain": got["chain"], "turn": got["turn"],
                          "slots": [x["setup"]["slots"] for x in S["reps"]],
                          "setup_why": [x["setup"]["why"] for x in S["reps"] if not x["setup"]["valid"]][:3],
                          "ok": got["chain"] > 0 and got["turn"] > 0}
                    res["probe"] = pr
                    say(f"==> gb probe {size // 1000}K: prime + {len(S['reps']) - 1} reps: setup valid {sv}, chain {got['chain']}, "
                        f"turn {got['turn']}, slots T1/B {' '.join('%s/%s' % (x['t1'], x['b']) for x in pr['slots'])} "
                        f"{'PASS' if pr['ok'] else 'FAIL'}" + ("" if pr["ok"] else f" ({'; '.join(pr['setup_why']) or 'setups valid, no class line'})"))
                    if not pr["ok"]:
                        raise ProbeFail()
            for r in range(a.full_reps):
                if left(a) < full_s(a, size) + 10:
                    say(f"==> gb {size // 1000}K full: deadline - {r} of {a.full_reps} done WARN")
                    break
                fr = one_full(a, m, tail, size, r, d)
                S["full"].append(fr)
                say(f"  [gb {size // 1000}K full {r}] {'ok' if fr['valid'] else fr['why']}"
                    + (f" ({fr['gb']['tokens']} tok {fr['gb']['total_ms']} ms path {fr['gb'].get('path')} copy {fr['gb'].get('copy_ms')})" if fr.get("gb") else ""))
            for ln in size_line(size, S["reps"], S["full"]):
                say(ln)
    except ProbeFail:
        res["partial"] = True
        stop["why"] = "probe failed"
        say("==> gb: probe failed: the arm stops here (no turn / chain give-back in the first reps) FAIL")
    except KeyboardInterrupt:
        res["partial"] = True
        stop["why"] = "SIGINT"
        say("==> gb: interrupted (SIGINT): partial results kept WARN")
    except Exception as e:  # noqa: BLE001
        res["partial"] = True
        stop["why"] = f"{type(e).__name__}: {e}"
        say(f"==> gb: error {stop['why']}: partial results kept FAIL")
    finally:
        tail.close()
        res["startup"] = [{k: v for k, v in x.items() if k != "t"} for x in tail.kinds("startup")]
        res["verify_all"] = {"ok": sum(1 for x in tail.kinds("verify") if x["ok"]),
                             "err": sum(1 for x in tail.kinds("verify") if not x["ok"])}
        res["gb_all_paths"] = {}
        for x in tail.kinds("gb"):
            k = f"{x['cls']}/{x.get('path') or '-'}"
            res["gb_all_paths"][k] = res["gb_all_paths"].get(k, 0) + 1
        res["t_end"] = time.time()
        res["stop"] = stop["why"]
        Path(out).write_text(json.dumps(res, indent=1))
    say(f"==> gb: done{' (partial)' if res['partial'] else ''}: give-back lines by class/path over the run "
        f"{json.dumps(res['gb_all_paths'], sort_keys=True)}; verify ok {res['verify_all']['ok']} ERR {res['verify_all']['err']} INFO")
    return 3 if stop["why"] == "probe failed" else 0


def speed(a, out):
    m = PB.model_of(a)
    rows = []
    for i in range(a.speed_reps):
        key = f"speed/{a.label}/{time.time_ns()}/{i}"
        text = f"speed sanity {key}: " + PB.rng_words(key, int(a.speed_tokens / 1.09))
        r = PB.request(a.url, body(m, [{"role": "user", "content": text + "\nAnswer with one word."}], 1, False), 300)
        if r.get("err") or not r.get("prompt_tokens"):
            say(f"==> speed: ERROR rep {i}: {r.get('err')} FAIL")
            Path(out).write_text(json.dumps({"label": a.label, "error": r.get("err"), "rows": rows}, indent=1))
            return 1
        rows.append({"tokens": r["prompt_tokens"], "wall_s": round(r["dur"], 3), "tok_s": round(r["prompt_tokens"] / r["dur"], 1)})
        time.sleep(1.0)
    med = statistics.median(x["tok_s"] for x in rows)
    Path(out).write_text(json.dumps({"label": a.label, "median_tok_s": med, "rows": rows}, indent=1))
    det = "; ".join("%d tok in %.2f s" % (x["tokens"], x["wall_s"]) for x in rows)
    say(f"==> speed: {med:.0f} tok/s median of {len(rows)} cold reads ({det}) INFO")
    return 0


def plan(a):
    L = [f"gb: sizes {', '.join(f'{s // 1000}K' for s in sizes_of(a))} (tokens of the conversation D), per size: warm-up "
         f"(cold read of D, max_tokens 1, untimed), 1 priming rep (untimed), {a.reps} reps, {a.full_reps} full controls; "
         f"~{est(a)} s",
         f"  rep: T1 = D + q(r) thinking on, {a.t1_tokens} tokens; B (~100-token cold word-list continuation, must give "
         f"{a.b_tokens} tokens: it outlasts T1) {a.b_after} s after T1's first text (T1 ends in its slot); T2c = D + q(r) edited ({a.fu_tokens} tokens, greedy, solo) -> "
         f"'a checkpoint of its chain'; T2t = D + q(r) + fixed reply + follow-up -> 'its turn checkpoint'; pause {a.pause} s, hold {a.hold} s"
         + ("; probe: the first size's prime + 2 reps need a turn and a chain give-back, else exit 3" if a.probe else ""),
         f"  full: A = D + qf(r) thinking off, {a.a_tokens} tokens; B ({a.fb_tokens} tokens) {a.b_after} s after A's first "
         f"text ends first -> A's slot gives back all it holds",
         f"  engine log tail {a.engine_log or '-'}; url {a.url}"]
    for x in L:
        say(f"  [gb] {x}")


# ---- self-test --------------------------------------------------------------------------------------------------------
def self_test():
    bad = []

    def chk(c, msg):
        say(f"  {'PASS' if c else 'FAIL'}: {msg}")
        if not c:
            bad.append(msg)

    P = "strata batch: slot 3 gave back 65536 tokens of this conversation "
    cases = [
        (P + "(its turn checkpoint) in 667.2 ms", "turn", None, None, None),
        (P + "(a checkpoint of its chain) in 1090.0 ms path=host-ckpt copy_ms=1010.4", "chain", "host-ckpt", 1010.4, None),
        (P + "(its turn checkpoint) in 120.5 ms path=direct-ckpt copy_ms=80.1", "turn", "direct-ckpt", 80.1, None),
        (P + "(a checkpoint of its chain) in 900.1 ms path=host-ckpt-after-verify-err copy_ms=80.0 verify_ms=700.2",
         "chain", "host-ckpt-after-verify-err", 80.0, 700.2),
        (P + "(its turn checkpoint) in 790.0 ms path=direct-ckpt copy_ms=81.0 verify_ms=610.5", "turn", "direct-ckpt", 81.0, 610.5),
        (P + "(all it holds, and 1 checkpoint of its own) in 238.0 ms path=direct copy_ms=200.0", "full", "direct", 200.0, None),
        (P + "(all it holds, and 2 checkpoints of its own, moved) in 240.5 ms path=host copy_ms=230.0", "full", "host", 230.0, None),
        (P + "(all it holds) in 123.4 ms", "full", None, None, None),
        (P + "(its turn checkpoint) in 386.0 ms path=host-ckpt copy_ms=300.0", "turn", "host-ckpt", 300.0, None),
    ]
    for s, cls, path, cp, vm in cases:
        p = parse_line(s)
        chk(p is not None and p["kind"] == "gb" and p["cls"] == cls and p["path"] == path and p["copy_ms"] == cp
            and p["verify_ms"] == vm and p["tokens"] == 65536 and p["slot"] == 3, f"give-back line ({cls}, path {path}): {s[57:]}")
    seen = {parse_line(s)["path"] for s, *_ in cases} - {None}
    chk(seen == set(PATHS), f"every path= variant covered ({sorted(seen)})")
    p = parse_line("strata batch: giveback verify: ok slot 2 tokens 131072 stages 4 layers 12 (612.3 ms)")
    chk(p and p["kind"] == "verify" and p["ok"] and p["tokens"] == 131072 and p["ms"] == 612.3, "verify ok line")
    p = parse_line("strata batch: giveback verify: ERR slot 2 tokens 65536: stage 1 layer 3: bytes differ at 4096 (300.1 ms); the host path runs")
    chk(p and p["kind"] == "verify" and not p["ok"] and p["tokens"] == 65536 and p["ms"] == 300.1, "verify ERR line")
    p = parse_line("strata batch: STRATA_SLOT_GIVEBACK_DIRECT=1 (verify=1, slot copy direct=1)")
    chk(p and p["kind"] == "startup" and (p["direct"], p["verify"], p["copy_direct"]) == (1, 1, 1), "startup line =1")
    p = parse_line("strata batch: STRATA_SLOT_GIVEBACK_DIRECT=0 (verify=0, slot copy direct=1)")
    chk(p and p["kind"] == "startup" and (p["direct"], p["verify"], p["copy_direct"]) == (0, 0, 1), "startup line =0")
    p = parse_line("strata batch: STRATA_SLOT_GIVEBACK_DIRECT=1 ignored: STRATA_SLOT_COPY_DIRECT is off (give-backs from a checkpoint take the host path)")
    chk(p and p["kind"] == "startup" and p.get("ignored"), "startup 'ignored' line")
    h = ("strata serve: STATE_HASH L=65600 gdn=0123456789abcdef ple=1111111111111111 tail=2222222222222222 "
         "pooled=3333333333333333 kv=4444444444444444 mtp=5555555555555555 stale=6666666666666666 "
         "dead=7777777777777777 pooled_full=8888888888888888 ple_prev=1,2")
    p = parse_line(h)
    chk(p and p["kind"] == "hash" and p["L"] == 65600 and p["kv"] == "4444444444444444" and p["pooled_full"] == "8888888888888888"
        and p["gdn"] == "0123456789abcdef" and p["tail"] == "2222222222222222", "STATE_HASH line")
    p = parse_line("strata serve: prompt 65168 tokens = 65167 reused + 1 read in 241 ms (4.1 tok/s), 258 generated in 1390 ms (185.7 tok/s), drafts accepted 181 of 224, 9 checkpoints")
    chk(p and p["kind"] == "prompt" and p["reused"] == 65167 and p["gen"] == 258 and p["checkpoints"] == 9, "prompt line")
    p = parse_line("strata serve: prompt MMQ reads resident experts in place (STRATA_MMQ_DIRECT=1): 48 of 48 layers")
    chk(p and p["kind"] == "mmq" and p["inplace"] == 48 and p["layers"] == 48, "MMQ 48 of 48 line")
    chk(parse_line("strata serve: KV streaming: 96.74% of 271122 block reads hit VRAM") is None, "other lines ignored")
    # attribution: LogTail.feed + since() + item_record (a T2c window with an aux full line and the chain line)
    t = LogTail(None)
    t.feed((P + "(all it holds) in 10.0 ms path=direct copy_ms=9.0\n").encode(), 100.0)
    t.feed((P + "(a checkpoint of its chain) in 140.0 ms path=direct-ckpt copy_ms=95.5\n").encode(), 101.0)
    t.feed(b"strata batch: giveback verify: ok slot 3 tokens 65536 stages 4 layers 12 (600.0 ms)\n", 101.1)
    t.feed((h + "\n").encode(), 102.0)
    t.feed((P + "(its turn checkpoint) in 120.0 ms path=direct-ckpt copy_ms=80.0\npartial").encode(), 105.0)
    r = {"t_send": 100.9, "t_first": 101.5, "t_end": 101.9, "err": None, "ttft": 0.6, "sha": "x", "completion_tokens": 32}
    it = item_record("chain", r, t.since(r["t_send"] - LO, 102.5), "chain")
    chk(it["valid"] and it["gb"]["cls"] == "chain" and it["gb"]["copy_ms"] == 95.5 and len(it["gb_all"]) == 1
        and it["hash"]["kv"] == "4444444444444444" and len(it["verify"]) == 1, "a T2c's window: its chain line, verify, STATE_HASH")
    it = item_record("turn", r, t.since(r["t_send"] - LO, 102.5), "turn")
    chk(not it["valid"] and "no 'turn' give-back line" in it["why"], "a missing class line -> invalid with the reason")
    chk(t.buf == b"partial" and len(t.lines) == 5, "an unfinished line waits for its newline")
    # setup validity
    ra = {"t_send": 0.0, "t_end": 3.0, "err": None}
    rb = {"t_send": 1.0, "t_first": 2.0, "t_end": 5.0, "err": None}
    chk(setup_valid(ra, rb, [0.5, 1.5, 2.5]) == [], "setup: T1 streams past B's first text and ends first -> valid")
    chk(setup_valid(ra, rb, [0.5, 1.5]) and setup_valid(dict(ra, t_end=6.0), rb, [0.5, 2.5]),
        "setup: no T1 chunk after B's first text / T1 ending after B -> invalid")
    ra2, rb2 = dict(ra, completion_tokens=64), dict(rb, completion_tokens=128)
    chk(setup_valid(ra2, rb2, [0.5, 2.5], 64, 128) == [] and "B gave 31 tokens" in "; ".join(setup_valid(ra2, dict(rb2, completion_tokens=31), [0.5, 2.5], 64, 128))
        and "T1 gave 40 tokens" in "; ".join(setup_valid(dict(ra2, completion_tokens=40), rb2, [0.5, 2.5], 64, 128)),
        "setup: T1 / B short of max_tokens (B stopped at EOS) -> invalid with the counts")
    chk(check_url("http://127.0.0.1:8090") and check_url("http://10.0.0.1:8091") and not check_url("http://127.0.0.1:8091"),
        "url check: 8090 and other hosts refused, 127.0.0.1:8091 allowed")
    # prompts: the edit parts below the turn checkpoint; T2t starts with T1's messages
    d = conv("selftest", 9000)
    chk(len(d) % 2 == 0 and d[-1]["role"] == "assistant", "conversation ends on an assistant message (a user turn follows)")
    chk(q_turn(3)["content"] != q_edit(3)["content"] and q_edit(3)["content"].startswith("[edited]"), "edited message differs at its start")
    ns = argparse.Namespace(sizes="128000,64000,32000,9000", reps=14, full_reps=10, pause=2.0, hold=0.8, b_tokens=128,
                            fu_tokens=32, a_tokens=160, deadline=None)
    chk(900 < est(ns) < 2400, f"estimate of the default plan {est(ns)} s within 15-40 min")
    # the time model counts the idle one_rep / one_full really spend (0.3 + 3 pauses + 2 holds; 0.4 + 1 pause)
    z = argparse.Namespace(**dict(vars(ns), pause=0.0, hold=0.0))
    chk(abs((rep_s(ns, 9000) - rep_s(z, 9000)) - (3 * 2.0 + 2 * 0.8)) < 1e-9 and abs((full_s(ns, 9000) - full_s(z, 9000)) - 2.0) < 1e-9,
        "time model: per rep 3 pauses + 2 holds (+0.3 s), per full 1 pause (+0.4 s)")
    u = argparse.Namespace(**dict(vars(ns), reps=4))
    chk(size_need(u, 128000) < size_need(ns, 128000) and abs(size_need(u, 128000) - (warm_s(u, 128000) + 5 * rep_s(u, 128000) + 15)) < 1e-9,
        "an untimed arm (4 reps) needs time for 4 + 1 reps only, a timed one for MIN_REPS + 1")
    chk("Continue the word list" in msg_b("x", "b", 9000, 1, long=True)[0]["content"]
        and "one sentence" in msg_b("x", "f", 9000, 1)[0]["content"], "B of a rep is long by construction, B of a full control short")
    sl = setup_slots([{"kind": "takes", "slot": 0, "tokens": 128100}, {"kind": "takes", "slot": 3, "tokens": 110},
                      {"kind": "gb", "slot": 3}], 128090)
    chk(sl == {"t1": 0, "b": 3}, f"setup slots from the 'takes' lines: T1 0, B 3 ({sl})")
    pa = argparse.Namespace(cmd="run", sizes="9000", reps=1, full_reps=0, probe=False)

    def pr(**kw):
        return proof_refusal(argparse.Namespace(**dict(vars(pa), **kw)))
    chk(pr() is None and pr(reps=0, full_reps=2) is None and pr(reps=0, full_reps=1) is None and pr(reps=2, full_reps=2) is None,
        "production proof: deploy-l5 (9K, reps 1, full 0) and deploy-l6 (9K, reps 0, full 1-2) allowed")
    chk(all(pr(**kw) for kw in ({"full_reps": 3}, {"reps": 3}, {"sizes": "17000"}, {"sizes": "9000,9000"}, {"probe": True},
                                 {"cmd": "speed"}, {"full_reps": 10})),
        "production proof: full-reps 3+, reps 3+, a size > 16000, two sizes, --probe, cmd speed refused")
    say(f"==> l5_giveback_bench self-test: {'PASS' if not bad else 'FAIL (' + '; '.join(bad) + ')'}")
    return 0 if not bad else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", choices=("run", "speed"))
    ap.add_argument("--url", default="http://127.0.0.1:8091")
    ap.add_argument("--model", default=None)
    ap.add_argument("--run-id", default="l5")
    ap.add_argument("--label", default="arm")
    ap.add_argument("--engine-log", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--sizes", default="128000,64000,32000,9000")
    ap.add_argument("--reps", type=int, default=14)
    ap.add_argument("--full-reps", type=int, default=10)
    ap.add_argument("--t1-tokens", type=int, default=64)
    ap.add_argument("--b-tokens", type=int, default=128)
    ap.add_argument("--b-after", type=float, default=0.1)
    ap.add_argument("--fu-tokens", type=int, default=32)
    ap.add_argument("--a-tokens", type=int, default=160)
    ap.add_argument("--fb-tokens", type=int, default=16)
    ap.add_argument("--pause", type=float, default=2.0)
    ap.add_argument("--hold", type=float, default=0.8)
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--deadline", type=float, default=None)
    ap.add_argument("--speed-tokens", type=int, default=14000)
    ap.add_argument("--speed-reps", type=int, default=3)
    ap.add_argument("--estimate", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--production-proof", action="store_true",
                    help="deploy-l5.sh / deploy-l6.sh only: allow http://127.0.0.1:8090 for cmd run with ONE size <= 16000, "
                         "reps <= 2, full-reps 0-2 (a forced turn / chain give-back, ~45 s; deploy-l6: + up to 2 full "
                         "own-checkpoint give-backs); everything else is refused")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    try:
        s = sizes_of(a)
        assert s and all(x >= 1000 for x in s) and a.reps >= 0 and a.full_reps >= 0 and a.pause >= 0.5 and 0.3 <= a.hold <= 3
        assert a.fb_tokens < a.a_tokens and a.t1_tokens < a.b_tokens
    except (ValueError, AssertionError):
        say("bad parameters: sizes >= 1000 tokens, reps / full-reps >= 0, pause >= 0.5, hold 0.3-3, fb-tokens < a-tokens, t1-tokens < b-tokens")
        return 2
    if a.production_proof and proof_refusal(a):
        say(proof_refusal(a))
        return 2
    if a.estimate:
        print(est(a))
        return 0
    why = check_url(a.url, a.production_proof)
    if why:
        say(why)
        return 2
    if a.dry_run:
        plan(a)
        return 0
    if not a.cmd or not a.out:
        say("run / speed need --out")
        return 2
    return run(a, a.out) if a.cmd == "run" else speed(a, a.out)


if __name__ == "__main__":
    sys.exit(main())

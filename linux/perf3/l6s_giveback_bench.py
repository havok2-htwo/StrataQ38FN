#!/usr/bin/env python3
"""l6s_giveback_bench.py - the sibling-only re-run of the L6 window (window-l6s.sh).  A copy of l6_giveback_bench.py (the
L6 window's bench, left unchanged: it ran 2026-12-05 10:49) with two changes, pre-registered in README-l6s.md before any
data of the l6s window:
  (1) the sibling recipe: A2 and A3 are rendered with A's thinking flag (SIB_THINK = off, as step 1's A).  Root cause of
      the L6 window's INCONCLUSIVE sibling cell (0 of 6 A2 from S_A's turn checkpoint at 32K and 9K): the chat template
      writes a system turn 'Reasoning effort is set to xhigh ...' (40 tokens) at the TOP of the prompt whenever
      enable_thinking is not false - A (thinking off) starts '<|im_start|>user', A2 (thinking on) '<|im_start|>system':
      they differ at token 1, so A2 shared nothing with A and restored the previous rep's parked A2 / A3 conversation at
      its last periodic checkpoint (24576 of 32K; 8192 of 9K).  With one flag A2 = A's prompt + the fixed reply: equal
      through A's whole prompt, parting at its first reply token (after A's turn checkpoint, before the slot's end).
      --self-test renders A / A2 / A3 with production's own server template + tokenizer and asserts it.
  (2) --sib-only: no T1 / T2 / full cells - per sibling size only the warm-up + the sibling cell; --probe then checks the
      first sibling size's reps 0-1 (step 1 valid and A2 reused >= A's turn checkpoint in at least one, else exit 3).
  (3) --full32-reps N (l6s round 3, amended before any data 2026-12-05, Codex-Astra #23618; only with --sib-only; the
      window passes it in the timed arms BASE / L6 / BASE2, FULL32_REPS default 12, never in VL6 / HBASE): BEFORE the
      sibling cell, the l6 window's full controls (one_full, unchanged: A = D + qf(r) thinking off + B -> A's slot gives
      back 'all it holds, and N checkpoint(s) of its own') at FULL32_SIZE 32000 - a warm-up (cold read of D, untimed)
      + N controls -> gb.json 'full32' {size, warm, full: [...], skipped, trimmed}.  gb.json's args keep sizes '' /
      reps 0 / full_reps 0 (the sibling-only expected sets are unchanged); the summary judges (path) and (a) at 32K on
      this block with the l6 window's rules unchanged.  The sibling cell itself is unchanged.
Original description of l6_giveback_bench.py follows.

l6_giveback_bench.py - the give-back scenarios of the L6 window (window-l6.sh).  A copy of l5_giveback_bench.py (the
L5 window's and deploy-l5.sh's bench, left unchanged) with: the SIBLING cell (--sib-sizes / --sib-reps, off by default:
without them every scenario, the time model and the JSON are those of l5_giveback_bench.py), the conversation cache's
park / restore lines in the parser, and no --production-proof (this copy talks to 127.0.0.1:8091 only).  What a slot
give-back FROM A CHECKPOINT costs (copy_from_slot with `at`: the host image round trip today, STRATA_SLOT_GIVEBACK_DIRECT=1
the direct device copy), measured on the engine's give-back line:

  'strata batch: slot S gave back N tokens of this conversation (WHAT) in X ms[ path=P copy_ms=C[ verify_ms=V]]'
     WHAT  'its turn checkpoint' (class turn) | 'a checkpoint of its chain' (class chain) | 'all it holds[, and K
           checkpoint(s) of its own[, moved]]' (class full, the control)
     P     direct-ckpt | host-ckpt | host-ckpt-after-verify-err | direct | host  (only with STRATA_SLOT_GIVEBACK_DIRECT
           set at all, =0 too; production's binary prints no path / copy_ms)
  'strata serve: conversation cache: parked N tokens ... in X ms; parked=... [capture=slot S | capture=async ...]'
  'strata serve: conversation cache: restored N[ of M] tokens (live|checkpoint) in X ms; ...[ from=disk]'
  'strata serve: conversation cache: borrowed N of a parked M-token conversation (checkpoint) in X ms; ...' /
  'strata serve: conversation cache: borrowed N tokens from a parked conversation, which stays parked, in X ms; ...'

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
  SIBLING cell (--sib-sizes S1,S2 --sib-reps N; the L6 window runs it in its timed arms, after the last size's full block;
             its own conversation key run_id/sib/<size>, so it shares no prompt with the cells above).  Per size an
             untimed cold warm-up of D, then per rep r:
     step 1  A = D + qs(r), thinking off, --a-tokens, streamed solo; B (--fb-tokens) --b-after s after A's first text:
             B ends first, A goes back to the main session: A's slot S_A gives back 'all it holds, and 1 checkpoint of
             its own' (copied today; moved with STRATA_GIVEBACK_MOVE=1).  S_A = that line's slot; the rep is valid only
             with that line.
     step 2  C = a cold foreign request (~1500 tokens of other synthetic text, thinking off, 8 tokens), solo: it takes
             the main session, A's conversation is parked in the RAM cache ('conversation cache: parked N tokens';
             recorded: every park line from C's send to A2's send).
     step 3  A2 = D + qs(r) + a fixed assistant reply (not A's; the template renders the empty think block) + a
             follow-up user turn, thinking on, --fu-tokens, greedy, solo: it shares A's prompt up to A's turn checkpoint
             and parts after it, before the slot's end.  Its source (sib_source on its lines): slot-turn-same-slot
             (S_A gives back 'its turn checkpoint'), slot-turn-other-slot, cache-restore ('conversation cache: restored /
             borrowed ...'), main (the prompt line reused >= 1024 tokens without either line), cold, other.
     step 4  A3 = A2's messages + A2's reply (reasoning + content as one text) + another user turn, thinking on,
             --fu-tokens, greedy, solo.
             Per rep: S_A, the park lines, A2 / A3 source, prompt_ms, TTFT, reply sha256 (reasoning + content),
             completion tokens, STATE_HASH (with STRATA_STATE_HASH=1); valid_all = step 1 valid, C without error,
             A2 and A3 ok (the summary's sibling rep).  --pause s after every step; A2 / A3 held --hold s (their lines).
  STATE_HASH (amended before any data, round 3, 2026-12-05; Codex-Astra #23598.1, Gemini-Neon #23600): parsed field by
             field, ple_prev (two signed ints) included; recorded for T2c / T2t (as in l5), for every full control's A
             request (a_hash: the line whose L is nearest A's prompt + completion tokens) and for the sibling A2 / A3.
  Amended before any data (round 4, 2026-12-05; Codex-Astra #23604.2 + review): a request's own STATE_HASH line has
             L = prompt + completion - 1 (generate.cpp prints live.size(); the L5 window's VHASH / HBASE logs: distance 0 on
             every line).  The full A, step 1's A, A2 and A3 take the nearest line only if |L - (prompt + completion - 1)|
             <= HASH_L_TOL (2); else the hash is None ('A hash missing', a_hash_why / hash_why say why) and the distance is
             recorded (a_hash_dL / hash_dL), so the summary can check it.  A2 / A3 no longer take simply the last line of
             their window.  A deadline cut records gb.json sizes[..]['trimmed'] / sib[..]['trimmed'] ("reps r of N",
             "full r of N", "sibling r of N"): the summary counts the keys an arm did not reach as missing, never as FAIL.
Output: --out JSON + '==> ' lines.
"""
import argparse, contextlib, importlib.util, io, json, os, re, shutil, signal, statistics, sys, threading, time, urllib.parse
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
# STATE_HASH (generate.cpp, g3-212-q50-l6): 'strata serve: STATE_HASH L=%lld gdn=%016llx ple=%016llx tail=%016llx
# pooled=%016llx kv=%016llx mtp=%016llx stale=%016llx dead=%016llx pooled_full=%016llx ple_prev=%d,%d'.  Parsed field by
# field (every 'key=value' the engine prints, also any it adds later): L an int, ple_prev two signed ints (a list), the
# hashes hex strings.  A known field with a malformed value is left out (the summary: field missing -> INCONCLUSIVE).
# (amended before any data, round 3, 2026-12-05: Codex-Astra #23598.1 - l5's HASH_RE ignored ple_prev)
HASH_LINE_RE = re.compile(r"STATE_HASH (L=\S+(?: \w+=\S+)*)\s*$")
HASH_FIELD_RE = re.compile(r"(\w+)=(\S+)")
HASH_HEX_RE = re.compile(r"[0-9a-f]{1,16}")
PLE_PREV_RE = re.compile(r"(-?\d+),(-?\d+)")
PROMPT_RE = re.compile(r"strata serve: prompt (\d+) tokens = (\d+) reused \+ (\d+)(?: of \d+)? read in (\d+) ms.*?(\d+) checkpoints")
GEN_RE = re.compile(r"(\d+) generated in ")
TAKES_RE = re.compile(r"strata batch: slot (\d+) takes (\d+) tokens \(copied in ([\d.]+) ms\)")
MMQ_RE = re.compile(r"reads resident experts in place.*?: (\d+) of (\d+) layers")
PARK_RE = re.compile(r"strata serve: conversation cache: (parked|skipped) (\d+) tokens.*? in ([\d.]+) ms;")
PARK_SLOT_RE = re.compile(r"capture=slot (\d+)")
RESTORED_RE = re.compile(r"strata serve: conversation cache: restored (\d+)(?: of (\d+))? tokens \((live|checkpoint)\) in ([\d.]+) ms")
BORROWED_RE = re.compile(r"strata serve: conversation cache: borrowed (\d+) (?:of a parked (\d+)-token conversation \((checkpoint)\)|"
                         r"tokens from a parked conversation)[^\n]*? in ([\d.]+) ms")
PATHS = ("direct-ckpt", "host-ckpt", "host-ckpt-after-verify-err", "direct", "host")
HASH_KEYS = ("L", "gdn", "ple", "tail", "pooled", "kv", "mtp", "stale", "dead", "pooled_full", "ple_prev")   # what the engine prints
HASH_L_TOL = 2                   # round 4 (before any data): a request's STATE_HASH line has L = prompt + completion - 1
                                 # (distance 0 on all 184 checks of the L5 window); 2 tokens of slack, B's lines are far off
KEEP = ("gave back", "giveback verify", "STRATA_SLOT_GIVEBACK_DIRECT", "STATE_HASH L=", "strata serve: prompt ",
        "takes ", "reads resident experts in place", "conversation cache: parked", "conversation cache: skipped",
        "conversation cache: restored", "conversation cache: borrowed")
SIB_SOURCES = ("slot-turn-same-slot", "slot-turn-other-slot", "cache-restore", "main", "cold", "other")
SIB_MAIN_MIN = 1024              # a prompt line that reused at least this many tokens without a give-back / cache line: main
SIB_C_WORDS = 1380               # C: ~1500 tokens of foreign synthetic text
SIB_C_TOKENS = 8
# ---- l6s (README-l6s.md, 2026-12-05, before any data of the l6s window) ----------------------------------------------------
SIB_THINK = False                # A, A2 and A3 of the sibling cell: ONE thinking flag (A's).  The template's reasoning-effort
                                 # system turn (thinking not off) sits at the top of the prompt: mixed flags share 1 token.
SIB_Q_TAIL = 7                   # thinking off: A's prompt ends '<|im_start|>assistant\n<think>\n\n</think>\n\n' = 7 tokens after
                                 # its turn checkpoint (generate.cpp turn_at = the last <|im_start|>); --self-test renders it
FULL32_SIZE = 32000               # l6s round 3: the 32K full-control block's size (D = conv(run_id, 32000), as the l6 window)
SRV_DIR = Path(os.environ.get("L6S_SRV", "/media/raid0/StrataQ38FN/Strata-143-win"))   # production's server checkout 07322ee1
PROD_JSON = Path(os.environ.get("L6S_PROD_JSON", "/media/raid0/StrataQ38FN/linux/configs/production.json"))
MIN_REPS = 10                    # a size starts only when warm-up + this many reps still fit (path proof: >= 10 per cell)
LO = 0.05                        # a request's lines: from its send - LO ...
CLASS_OF_ROLE = {"chain": "chain", "turn": "turn", "full": "full"}


def say(m):
    print(m, flush=True)


class ProbeFail(Exception):
    """--probe: the first size's prime + 2 reps gave no turn or no chain give-back (--sib-only: the first sibling size's
    reps 0-1: no rep with step 1 valid and A2 reused >= A's turn checkpoint)"""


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
    m = HASH_LINE_RE.search(s)
    if m:
        return dict(parse_state_hash(m.group(1)), kind="hash")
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
    m = PARK_RE.search(s)
    if m:
        sl = PARK_SLOT_RE.search(s)
        return {"kind": "park", "stored": m.group(1) == "parked", "tokens": int(m.group(2)), "ms": float(m.group(3)),
                "slot": int(sl.group(1)) if sl else None}
    m = RESTORED_RE.search(s)
    if m:
        return {"kind": "cache", "op": "restored", "tokens": int(m.group(1)),
                "of": int(m.group(2)) if m.group(2) else None, "src": m.group(3), "ms": float(m.group(4)),
                "disk": " from=disk" in s}
    m = BORROWED_RE.search(s)
    if m:
        return {"kind": "cache", "op": "borrowed", "tokens": int(m.group(1)),
                "of": int(m.group(2)) if m.group(2) else None, "src": m.group(3) or "prefix", "ms": float(m.group(4)),
                "disk": False}
    return None


def parse_state_hash(body):
    """'L=.. gdn=.. ... ple_prev=a,b' -> {field: value}: L int, ple_prev [int, int], a hash a hex string, any other
    field its text; a known field whose value does not parse is left out (missing)"""
    d = {}
    for k, v in HASH_FIELD_RE.findall(body):
        if k == "L":
            if v.isdigit():
                d[k] = int(v)
        elif k == "ple_prev":
            m = PLE_PREV_RE.fullmatch(v)
            if m:
                d[k] = [int(m.group(1)), int(m.group(2))]
        elif k in HASH_KEYS:
            if HASH_HEX_RE.fullmatch(v):
                d[k] = v
        else:
            d[k] = v
    return d


def hash_fields(x):
    return {k: v for k, v in x.items() if k not in ("t", "kind")}


def hash_want_L(r):
    """the L a request's own STATE_HASH line carries: generate.cpp prints L = live.size() after the request, and the
    last sampled token is never fed back, so L = prompt + completion - 1 (the L5 window's VHASH / HBASE logs: 140 of 140
    hash lines against the engine's prompt line, 44 of 44 against the API's usage counts, all at distance 0).  None when
    a count is missing."""
    pt, ct = (r or {}).get("prompt_tokens"), (r or {}).get("completion_tokens")
    return pt + ct - 1 if isinstance(pt, int) and isinstance(ct, int) and pt > 0 and ct > 0 else None


def pick_hash(lines, want_L, tol=None):
    """the STATE_HASH line of a request's window whose L is nearest want_L (hash_want_L: the request's prompt +
    completion - 1) -> (fields, |L - want_L|, number of hash lines).  Amended before any data (round 4, 2026-12-05;
    Codex-Astra #23604.2): the line counts only if |L - want_L| <= tol (HASH_L_TOL); a farther line (another request's,
    e.g. B's in a full control) or no target gives fields None ('A hash missing'), the distance still returned"""
    tol = HASH_L_TOL if tol is None else tol
    hs = [x for x in lines if x.get("kind") == "hash"]
    if not hs or not want_L:
        return None, None, len(hs)
    h = min(hs, key=lambda x: abs((x.get("L") if isinstance(x.get("L"), int) else 1 << 40) - want_L))
    dL = abs(h["L"] - want_L) if isinstance(h.get("L"), int) else None
    return (hash_fields(h) if dL is not None and dL <= tol else None), dL, len(hs)


def hash_why(h, dL, n, who=""):
    """'' when the request's own STATE_HASH line was found; else why it is missing (the summary prints it)"""
    if h is not None:
        return ""
    if not n:
        return f"{who}hash missing (no STATE_HASH line in its window)"
    if dL is None:
        return f"{who}hash missing (no target L: token counts missing; {n} line(s) in its window)"
    return f"{who}hash missing (nearest STATE_HASH L off by {dL} > {HASH_L_TOL}: another request's line; {n} line(s))"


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


def check_url(url):
    u = urllib.parse.urlsplit(url)
    if u.port == 8090:
        return "refusing port 8090 (production): test servers run on 127.0.0.1:8091"
    if u.port != 8091 or u.hostname not in ("127.0.0.1", "localhost"):
        return f"refusing {url}: this bench talks to 127.0.0.1:8091 only"
    return None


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


# ---- the SIBLING cell's prompts (own key run_id/sib/<size>: no prefix shared with the cells above) ------------------
def conv_sib(run_id, size):
    return PB.convo(f"{run_id}/sib/{size}", size)


def q_sib(r):
    return {"role": "user", "content": f"(sibling round {r}) Continue the word list above: write the next 300 words of "
                                       f"it in the same style, separated by spaces, without any other text."}


def canned_sib(r):   # A2's assistant turn: a fixed text, never A's actual reply (a word-list continuation)
    return {"role": "assistant", "content": f"(sibling round {r}) I stopped here: the list above is long enough, and "
                                            f"its words keep repeating."}


FU2 = {"role": "user", "content": "Spell the word you just named backwards, then say how many letters it has."}


def msg_c(run_id, size, r):
    """C: a cold foreign request, ~1500 tokens of other synthetic text, its own key per (size, rep)"""
    k = f"{run_id}/sibc/{size}/{r}"
    return [{"role": "user", "content": f"[{k}] " + PB.rng_words(k, SIB_C_WORDS) + " Summarize the words above in one sentence."}]


def sib_msgs(d, r):
    """(A, A2-without-reply) messages of a sibling rep: A2 = A's messages + the fixed reply + the follow-up"""
    a = d + [q_sib(r)]
    return a, a + [canned_sib(r), FU]


def sib_source(lines, s_a):
    """A2's (or A3's) source from its request's engine lines -> (class, slot, detail).  Order: a turn give-back
    (slot-turn-same-slot when its slot is S_A, else slot-turn-other-slot); a conversation cache restore / borrow
    (cache-restore); another give-back (other); the prompt line: reused >= SIB_MAIN_MIN -> main, else cold; nothing -> other"""
    gbs = [x for x in lines if x.get("kind") == "gb"]
    turn = [g for g in gbs if g.get("cls") == "turn"]
    if turn:
        g = turn[0]
        same = s_a is not None and g["slot"] == s_a
        return ("slot-turn-same-slot" if same else "slot-turn-other-slot"), g["slot"], \
            f"slot {g['slot']} its turn checkpoint {g['tokens']} tok {g['total_ms']} ms path {g.get('path')}"
    ca = [x for x in lines if x.get("kind") == "cache"]
    if ca:
        c = ca[0]
        return "cache-restore", None, (f"{c['op']} {c['tokens']}{'' if c.get('of') is None else ' of ' + str(c['of'])} tok "
                                       f"({c['src']}) {c['ms']} ms{' from=disk' if c.get('disk') else ''}")
    if gbs:
        g = gbs[0]
        return "other", g["slot"], f"slot {g['slot']} gave back ({g['what']}) {g['tokens']} tok"
    pr = [x for x in lines if x.get("kind") == "prompt"]
    if pr:
        p = pr[-1]
        return ("main" if p["reused"] >= SIB_MAIN_MIN else "cold"), None, f"prompt line reused {p['reused']} of {p['prompt']}"
    return "other", None, "no give-back, cache or prompt line"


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
    if getattr(a, "sib_only", False):        # l6s: only the sibling cell
        return []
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


def sib_sizes_of(a):
    return [int(x) for x in (getattr(a, "sib_sizes", "") or "").replace(" ", ",").split(",") if x.strip()] \
        if getattr(a, "sib_reps", 0) else []


def sib_rep_s(a, size):
    """one sibling rep as sib_rep() runs it: step 1 as a full control (A + B, 0.4 s), C (~1500 cold tokens + 8),
    A2 / A3 (read + fu tokens), the fixed idle: 0.4 s + 4 pauses + 2 holds"""
    k = size / 1000.0
    return (0.4 + 4 * a.pause + 2 * a.hold + 2.0 + 0.012 * k + a.a_tokens / 110.0 + 1.5 + SIB_C_TOKENS / 90.0
            + 2 * (1.0 + 0.015 * k + a.fu_tokens / 110.0))


def sib_size_s(a, size):
    return warm_s(a, size) + a.pause + a.sib_reps * sib_rep_s(a, size)


def full32_on(a):
    """l6s round 3: the 32K full-control block runs (--sib-only and --full32-reps >= 1)"""
    return bool(getattr(a, "sib_only", False) and getattr(a, "full32_reps", 0))


def full32_block_s(a):
    """the 32K full-control block as full32_block() runs it: warm-up + 1 pause + N x one_full()"""
    return (warm_s(a, FULL32_SIZE) + a.pause + a.full32_reps * full_s(a, FULL32_SIZE)) if full32_on(a) else 0.0


def size_need(a, size):
    """a size starts only when its warm-up + min(MIN_REPS, --reps) reps + the priming rep fit"""
    return warm_s(a, size) + (min(MIN_REPS, a.reps) + 1) * rep_s(a, size) + 15


def est(a):
    return int(sum(size_s(a, s) for s in sizes_of(a)) + full32_block_s(a) + sum(sib_size_s(a, s) for s in sib_sizes_of(a)) + 10)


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
    ah, adl, an = pick_hash(lines, hash_want_L(ra))
    rec.update(valid=not why, why="; ".join(why), a=PB.slim(ra or {}), b=PB.slim(rb or {}), gb=gb, gb_all=gbs,
               a_hash=ah, a_hash_dL=adl, a_hash_n=an,    # (A's STATE_HASH: the untimed arms VL6 / HBASE compare it)
               a_hash_why=hash_why(ah, adl, an, "A "))
    time.sleep(a.pause)
    return rec


# ---- l6s round 3: the 32K full-control block (timed arms, before the sibling cell) ----------------------------------------
def full32_block(a, m, tail, res):
    """warm-up of D = conv(run_id, 32000) (cold read, untimed) + a.full32_reps x one_full() (the l6 window's full control,
    unchanged) -> res['full32'].  A control starts only while it fits before the deadline (else 'trimmed')."""
    size = FULL32_SIZE
    need = warm_s(a, size) + a.pause + full_s(a, size) + 15
    F = res["full32"] = {"size": size, "reps_planned": a.full32_reps, "full": [], "skipped": False}
    if left(a) < need:
        say(f"==> gb {size // 1000}K full block: SKIP (needs ~{need:.0f} s, {left(a):.0f} s left before the deadline) WARN")
        F["skipped"] = True
        return F
    d = conv(a.run_id, size)
    w = PB.request(a.url, body(m, d + [ASK_WARM], 1, False), 900)     # cold read, untimed
    F["warm"] = PB.slim(w)
    say(f"  [gb {size // 1000}K full block] warm: {w.get('prompt_tokens')} tokens in {w['dur']:.1f} s {w.get('err') or ''}")
    time.sleep(a.pause)
    for r in range(a.full32_reps):
        if left(a) < full_s(a, size) + 10:
            say(f"==> gb {size // 1000}K full block: deadline - {r} of {a.full32_reps} done WARN")
            F.setdefault("trimmed", []).append(f"full32 {r} of {a.full32_reps}")
            break
        fr = one_full(a, m, tail, size, r, d)
        F["full"].append(fr)
        say(f"  [gb {size // 1000}K full block {r}] {'ok' if fr['valid'] else fr['why']}"
            + (f" ({fr['gb']['tokens']} tok {fr['gb']['total_ms']} ms path {fr['gb'].get('path')} copy {fr['gb'].get('copy_ms')}"
               f" {fr['gb'].get('what')})" if fr.get("gb") else ""))
    ok = [x for x in F["full"] if x["valid"]]
    own = [x for x in ok if re.match(r"all it holds, and \d+ checkpoints? of its own", x["gb"].get("what") or "")]
    mv = sum(1 for x in own if (x["gb"].get("what") or "").endswith(", moved"))
    p50 = pct([x["gb"]["total_ms"] for x in own], 50)
    say(f"==> gb {size // 1000}K full block: {len(ok)} of {len(F['full'])} valid, {len(own)} own-checkpoint ({mv} moved), total ms p50 "
        f"{'-' if p50 is None else f'{p50:.1f}'} (own-checkpoint) INFO")
    return F


# ---- the SIBLING cell ------------------------------------------------------------------------------------------------
SIB_KINDS = ("gb", "cache", "prompt", "park", "takes", "verify", "hash")


def sib_item(r, lines, s_a):
    """A2 / A3 (solo) and the engine lines of its window -> the record the summary reads (it classifies the source
    again from 'lines' with sib_source)"""
    ln = [{k: v for k, v in x.items() if k != "t"} for x in lines if x["kind"] in SIB_KINDS]
    src, slot, det = sib_source(ln, s_a)
    h, hdl, hn = pick_hash(ln, hash_want_L(r))      # round 4: its own line only (L = prompt + completion - 1, +- HASH_L_TOL)
    pr = [x for x in ln if x["kind"] == "prompt"]
    why = []
    if r.get("err"):
        why.append(f"error {r['err']}")
    if not r.get("t_first"):
        why.append("no text")
    return {"ok": not why, "why": "; ".join(why), "req": PB.slim(r), "ttft_s": None if r.get("ttft") is None else round(r["ttft"], 4),
            "sha": r.get("sha"), "completion_tokens": r.get("completion_tokens"), "prompt_line": pr[-1] if pr else None,
            "source": src, "source_slot": slot, "source_detail": det, "lines": ln, "hash": h, "hash_n": hn, "hash_dL": hdl,
            "hash_why": hash_why(h, hdl, hn)}


def sib_solo(a, m, tail, msgs, s_a):
    r = PB.request(a.url, body(m, msgs, a.fu_tokens, SIB_THINK), 900, keep_text=True)   # l6s: A's flag (was True)
    hi = r["t_end"] + a.hold
    while time.time() < hi:
        time.sleep(0.02)
    return sib_item(r, tail.since(r["t_send"] - LO, hi), s_a), r.get("text") or ""


def sib_rep(a, m, tail, size, r, d):
    rec = {"size": size, "rep": r, "role": "sib"}
    msgs_a, msgs_a2 = sib_msgs(d, r)
    # step 1: A + B as a full control -> S_A gives back all it holds and its own checkpoint(s)
    ra, rb, times = pair(a, m, msgs_a, a.a_tokens, SIB_THINK, msg_b(a.run_id, "s", size, r), a.fb_tokens)
    time.sleep(0.4)
    why = []
    if ra is None or ra.get("err") or rb is None or rb.get("err"):
        why.append(f"A / B failed ({(ra or {}).get('err')} / {(rb or {}).get('err') if rb else 'not sent'})")
    elif not rb.get("t_end") or ra["t_end"] <= rb["t_end"]:
        why.append("A ended before B (no switch back)")
    lines = tail.since((rb or ra or {}).get("t_end", 0) - 0.2, (ra or {}).get("t_end", 0) + 0.4) if not why else []
    own = [x for x in gb_lines(lines) if x["cls"] == "full" and x["tokens"] >= min(1000, size // 2)
           and re.match(r"all it holds, and \d+ checkpoints? of its own", x["what"])]
    gb = own[0] if own else None
    if not why and gb is None:
        why.append(f"no 'all it holds, and N checkpoint(s) of its own' line after B's end (lines: "
                   f"{', '.join(g['what'] for g in gb_lines(lines)) or 'none'})")
    s_a = gb["slot"] if gb else None
    ah, adl, an = pick_hash(lines, hash_want_L(ra))
    rec.update(valid=not why, why="; ".join(why), s_a=s_a, gb=gb, gb_all=gb_lines(lines), a=PB.slim(ra or {}), b=PB.slim(rb or {}),
               a_hash=ah, a_hash_dL=adl, a_hash_why=hash_why(ah, adl, an, "A "))
    time.sleep(a.pause)
    # step 2: C, a cold foreign request: takes the main session, A's conversation is parked
    rc = PB.request(a.url, body(m, msg_c(a.run_id, size, r), SIB_C_TOKENS, False), 600)
    time.sleep(a.pause)
    t_a2 = time.time()
    pk = [{k: v for k, v in x.items() if k != "t"} for x in tail.since(rc["t_send"] - LO, t_a2) if x["kind"] == "park"]
    main_pk = [x for x in pk if x["stored"] and x["slot"] is None and x["tokens"] >= SIB_MAIN_MIN]
    rec["c"] = {"req": PB.slim(rc), "parked": pk, "parked_main": bool(main_pk),
                "parked_tokens": main_pk[0]["tokens"] if main_pk else None}
    # step 3: A2 (A's prompt + a fixed reply + follow-up): its source is the point of this cell
    rec["a2"], txt = sib_solo(a, m, tail, msgs_a2, s_a)
    # l6s: does A2 reach A's turn checkpoint?  q_est = A's prompt tokens - SIB_Q_TAIL (A's last <|im_start|>); A2's prompt
    # line reused >= q_est = it took a state at or past that checkpoint (info + the sib-only probe)
    q_est = (ra or {}).get("prompt_tokens")
    q_est = q_est - SIB_Q_TAIL if isinstance(q_est, int) else None
    pl = rec["a2"].get("prompt_line") or {}
    rec["q_est"] = q_est
    rec["a2_past_q"] = bool(q_est is not None and isinstance(pl.get("reused"), int) and pl["reused"] >= q_est)
    time.sleep(a.pause)
    # step 4: A3 = A2 + A2's reply + another user turn
    rec["a3"], _ = sib_solo(a, m, tail, msgs_a2 + [{"role": "assistant", "content": txt}, FU2], s_a)
    time.sleep(a.pause)
    rec["valid_all"] = sib_valid_all(rec)
    return rec


def sib_valid_all(rec):
    """a sibling rep counts (amended before any data, round 3, 2026-12-05: R3 / R4): step 1 valid (S_A's own-checkpoint
    give-back), C answered without error, A2 and A3 ok"""
    return bool(rec.get("valid") and not ((rec.get("c") or {}).get("req") or {}).get("err")
                and (rec.get("a2") or {}).get("ok") and (rec.get("a3") or {}).get("ok"))


def sib_line(size, reps):
    def f(x, d=1):
        return "-" if x is None else f"{x:.{d}f}"
    ok = [x for x in reps if sib_valid_all(x)]
    src = {}
    for x in ok:
        src[x["a2"]["source"]] = src.get(x["a2"]["source"], 0) + 1
    return (f"==> gb {size // 1000}K sibling: {len(ok)} of {len(reps)} valid (step 1's own-checkpoint give-back, C ok, A2 / A3 ok; "
            f"step 1 alone {sum(1 for x in reps if x['valid'])}), "
            f"parked after C {sum(1 for x in ok if x['c']['parked_main'])}, A2 sources "
            f"{' '.join(f'{k}:{v}' for k, v in sorted(src.items())) or '-'}, A2 TTFT p50 "
            f"{f(pct([x['a2']['ttft_s'] for x in ok], 50), 3)} s, A3 TTFT p50 {f(pct([x['a3']['ttft_s'] for x in ok], 50), 3)} s")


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
                    S.setdefault("trimmed", []).append(f"reps {r} of {a.reps + 1}")     # round 4: the summary reads it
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
                    S.setdefault("trimmed", []).append(f"full {r} of {a.full_reps}")
                    break
                fr = one_full(a, m, tail, size, r, d)
                S["full"].append(fr)
                say(f"  [gb {size // 1000}K full {r}] {'ok' if fr['valid'] else fr['why']}"
                    + (f" ({fr['gb']['tokens']} tok {fr['gb']['total_ms']} ms path {fr['gb'].get('path')} copy {fr['gb'].get('copy_ms')})" if fr.get("gb") else ""))
            for ln in size_line(size, S["reps"], S["full"]):
                say(ln)
        if full32_on(a):
            full32_block(a, m, tail, res)            # l6s round 3: BEFORE the sibling cell (timed arms only)
        if sib_sizes_of(a):
            res["sib"] = {}
        for size in sib_sizes_of(a):
            need = warm_s(a, size) + a.pause + sib_rep_s(a, size) + 15
            if left(a) < need:
                say(f"==> gb {size // 1000}K sibling: SKIP (needs ~{need:.0f} s, {left(a):.0f} s left before the deadline) WARN")
                res["sib"][str(size)] = {"skipped": True}
                continue
            d = conv_sib(a.run_id, size)
            S = res["sib"][str(size)] = {"reps": [], "skipped": False}
            w = PB.request(a.url, body(m, d + [ASK_WARM], 1, False), 900)     # cold read, untimed
            S["warm"] = PB.slim(w)
            say(f"  [gb {size // 1000}K sibling] warm: {w.get('prompt_tokens')} tokens in {w['dur']:.1f} s {w.get('err') or ''}")
            time.sleep(a.pause)
            for r in range(a.sib_reps):
                if left(a) < sib_rep_s(a, size) + 10:
                    say(f"==> gb {size // 1000}K sibling: deadline - {r} of {a.sib_reps} reps done WARN")
                    S.setdefault("trimmed", []).append(f"sibling {r} of {a.sib_reps}")
                    break
                x = sib_rep(a, m, tail, size, r, d)
                S["reps"].append(x)
                say(f"  [gb {size // 1000}K sibling {r}] {'ok' if x['valid'] else x['why']}; S_A {x['s_a']}; C parked "
                    f"{x['c']['parked_tokens']}; A2 {x['a2']['source']} ({x['a2']['source_detail']}) ttft {x['a2']['ttft_s']} "
                    f"{x['a2']['why']}; A2 reused >= A's turn checkpoint ~{x.get('q_est')}: {x.get('a2_past_q')}; "
                    f"A3 {x['a3']['source']} ttft {x['a3']['ttft_s']} {x['a3']['why']}")
                if probe_pending and getattr(a, "sib_only", False) and r == min(1, a.sib_reps - 1):
                    # l6s early probe (first sibling size, reps 0-1): at least one rep with step 1 valid AND A2 reused >= A's
                    # turn checkpoint - else the recipe still misses the checkpoint: stop now, not after three arms
                    probe_pending = False
                    sv = sum(1 for y in S["reps"] if y.get("valid"))
                    pq = sum(1 for y in S["reps"] if y.get("valid") and y.get("a2_past_q"))
                    pr = {"size": size, "sib": True, "reps": len(S["reps"]), "step1_valid": sv, "a2_past_q": pq,
                          "a2_sources": [y["a2"]["source"] for y in S["reps"]],
                          "why": [y["why"] for y in S["reps"] if not y.get("valid")][:3], "ok": pq > 0}
                    res["probe"] = pr
                    say(f"==> gb probe sibling {size // 1000}K: reps 0-{len(S['reps']) - 1}: step 1 valid {sv}, A2 reused >= A's turn "
                        f"checkpoint {pq}, A2 sources {' '.join(pr['a2_sources'])} {'PASS' if pr['ok'] else 'FAIL'}"
                        + ("" if pr["ok"] else f" ({'; '.join(pr['why']) or 'step 1 valid, A2 short of the checkpoint'})"))
                    if not pr["ok"]:
                        raise ProbeFail()
            say(sib_line(size, S["reps"]))
    except ProbeFail:
        res["partial"] = True
        stop["why"] = "probe failed"
        say("==> gb: probe failed: the arm stops here (" + ("sibling: no rep with step 1 valid and A2 at A's turn checkpoint"
            if getattr(a, "sib_only", False) else "no turn / chain give-back in the first reps") + ") FAIL")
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
    if getattr(a, "sib_only", False):
        L = [f"gb SIB_ONLY: no T1 / T2 cells{'; full controls only in the 32K block (below)' if full32_on(a) else ', no full controls'}; sibling sizes {', '.join(f'{s // 1000}K' for s in sib_sizes_of(a))}, key "
             f"run_id/sib/<size>, warm-up + {a.sib_reps} reps each (~{est(a)} s)",
             (f"  FIRST (l6s round 3) the 32K full-control block: warm-up of D = run_id/{FULL32_SIZE} + {a.full32_reps} full controls "
              f"(A = D + qf(r) thinking off, {a.a_tokens} tokens; B ({a.fb_tokens} tokens) {a.b_after} s after A's first text ends "
              f"first -> A's slot gives back all it holds and its own checkpoint(s)) ~{full32_block_s(a):.0f} s; then the sibling cell"
              if full32_on(a) else "  no 32K full-control block (--full32-reps 0: an untimed arm)"),
             f"  step 1 A = D + qs(r) thinking {'on' if SIB_THINK else 'off'} {a.a_tokens} tokens + B ({a.fb_tokens}) {a.b_after} s after A's "
             f"first text -> S_A gives back all it holds and its own checkpoint; C (~1500 cold foreign tokens, {SIB_C_TOKENS}) parks A; "
             f"A2 = D + qs(r) + fixed reply + follow-up ({a.fu_tokens} tokens, thinking {'on' if SIB_THINK else 'off'} = A's flag: "
             f"A's whole prompt shared, parts at its first reply token) -> its source; A3 = A2 + its reply + another turn (same flag)"
             + ("; probe: the first sibling size's reps 0-1 need step 1 valid + A2 reused >= A's turn checkpoint, else exit 3" if a.probe else ""),
             f"  engine log tail {a.engine_log or '-'}; url {a.url}"]
        for x in L:
            say(f"  [gb] {x}")
        return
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
    if sib_sizes_of(a):
        L.insert(-1, f"  sibling (after the last size's full block): sizes {', '.join(f'{s // 1000}K' for s in sib_sizes_of(a))}, key "
                     f"run_id/sib/<size>, warm-up + {a.sib_reps} reps (~{sum(int(sib_size_s(a, s)) for s in sib_sizes_of(a))} s): "
                     f"A = D + qs(r) thinking off {a.a_tokens} tokens + B ({a.fb_tokens}) -> S_A gives back all it holds and "
                     f"its own checkpoint; C (~1500 cold foreign tokens, {SIB_C_TOKENS} tokens) parks A; A2 = D + qs(r) + "
                     f"fixed reply + follow-up ({a.fu_tokens} tokens, thinking {'on' if SIB_THINK else 'off'}) -> its source (slot S_A's turn "
                     f"checkpoint / cache restore / ...); A3 = A2 + its reply + another turn")
    for x in L:
        say(f"  [gb] {x}")


# ---- l6s: the prompts as production renders them (offline; the self-test) ------------------------------------------------
def render_kit():
    """production's own prompt path, offline: serve/frontend.py ChatTemplate over the pack's chat_template.jinja and
    tools/strata_tokenizer.py's Tokenizer built exactly as serve/server.py main() builds it (vocab, merges, token types,
    tokenizer.json's pre / special_ids), from SRV_DIR (production's server checkout).  render_prompt() is the plain
    template render because production.json has no "effort_position": "end" (checked).  -> (encode(messages, think) ->
    ids, the <|im_start|> id = generate.cpp's turn token)"""
    cfg = json.loads(PROD_JSON.read_text())
    if cfg.get("effort_position", "start") != "start":
        raise RuntimeError(f"production.json effort_position {cfg.get('effort_position')!r}: render_prompt moves the effort turn")
    tpath = Path(cfg["tokenizer"])
    add = [str(SRV_DIR), str(SRV_DIR / "tools")]
    sys.path[:0] = add
    try:
        from serve.frontend import ChatTemplate
        import strata_tokenizer as ST
    finally:
        for x in add:
            sys.path.remove(x)
    vocab = json.loads((tpath / "vocab.json").read_text(encoding="utf-8"))
    tokens = [None] * len(vocab)
    for t_, i in vocab.items():
        tokens[i] = t_
    merges = (tpath / "merges.txt").read_text(encoding="utf-8").split("\n")
    types = json.loads((tpath / "token_type.json").read_text())
    try:
        tcfg = json.loads((tpath / "tokenizer.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        tcfg = {}
    tok = ST.Tokenizer(tokens, merges, types, tcfg.get("pre") or "qwen35", tcfg.get("special_ids") or None)
    tpl = ChatTemplate(tpath / "chat_template.jinja")
    im = tok.encode("<|im_start|>", parse_special=True)
    if len(im) != 1:
        raise RuntimeError(f"<|im_start|> encodes to {im}")

    def enc(msgs, think):
        return tok.encode(tpl.render(msgs, enable_thinking=bool(think)), parse_special=True)
    return enc, im[0]


def turn_at(ids, turn):
    """generate.cpp (g3-212-q50-l6 ~22487): turn_at = the last <|im_start|> scanning i = n-1 down (cut_resume 0); the turn
    checkpoint holds ids[:turn_at]"""
    for i in range(len(ids) - 1, 0, -1):
        if ids[i] == turn:
            return i
    return -1


def first_diff(x, y):
    for i, (u, v) in enumerate(zip(x, y)):
        if u != v:
            return i
    return min(len(x), len(y))


def render_check(sizes=(9000, 32000), run_id="selftest", r=1):
    """[(ok, message)]: A / A2 / A3 of a sibling rep rendered + tokenized as production does: A2[:q] == A[:q] for A's turn
    checkpoint q, A2 parts after q and not after A's prompt end (before the slot's end), q = len(A) - SIB_Q_TAIL, A3 extends
    A2's prompt; and the L6 window's recipe (A off, A2 on) parts at token <= 1 (the root cause, documented)"""
    try:
        enc, im = render_kit()
    except Exception as e:  # noqa: BLE001
        return [(False, f"l6s render check: production's template / tokenizer not loadable from {SRV_DIR}: {type(e).__name__}: {e}")]
    out = []
    for size in sizes:
        d = conv_sib(run_id, size)
        ma, ma2 = sib_msgs(d, r)
        A, A2 = enc(ma, SIB_THINK), enc(ma2, SIB_THINK)
        A3 = enc(ma2 + [{"role": "assistant", "content": "word word word"}, FU2], SIB_THINK)
        q, fd = turn_at(A, im), first_diff(A, A2)
        old = first_diff(enc(ma, False), enc(ma2, True))
        out.append((q > 0 and A2[:q] == A[:q] and q < fd <= len(A) and len(A) - q == SIB_Q_TAIL and A3[:len(A2)] == A2,
                    f"l6s render {size // 1000}K (production's template + tokenizer): A {len(A)} tokens, its turn checkpoint q = {q} "
                    f"(len - {len(A) - q}, want {SIB_Q_TAIL}); A2 {len(A2)} tokens: A2[:q] == A[:q] {A2[:q] == A[:q]}, first difference "
                    f"at {fd} (want q < it <= {len(A)}: after the checkpoint, not past A's prompt); A3 extends A2 {A3[:len(A2)] == A2}"))
        out.append((old <= 1, f"l6s render {size // 1000}K: the L6 window's recipe (A thinking off, A2 thinking on) parts at token {old} "
                              f"(the reasoning-effort system turn at the top: the root cause of its INCONCLUSIVE sibling cell)"))
    return out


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
        and p["gdn"] == "0123456789abcdef" and p["tail"] == "2222222222222222" and p["ple_prev"] == [1, 2], "STATE_HASH line")
    # round 3 (before any data): every field the engine prints, ple_prev included (Codex-Astra #23598.1); the real line
    # of the L5 window's VHASH arm (generate.cpp's format, ple_prev=%d,%d)
    real_h = ("strata serve: STATE_HASH L=14087 gdn=b0d5fe8d29ca12e3 ple=6468b0cf596960e1 tail=f1f9fb0795489cc9 "
              "pooled=234f1ff8aa1bf7c0 kv=fe3ba9cdd1723db0 mtp=e3f2133bcf359b78 stale=f381f7187e915803 dead=7411badc56996961 "
              "pooled_full=f6be6b67faac7906 ple_prev=248069,271")
    p = parse_line(real_h)
    chk(p and set(p) - {"kind"} == set(HASH_KEYS) and p["ple_prev"] == [248069, 271] and p["L"] == 14087 and p["mtp"] == "e3f2133bcf359b78"
        and p["dead"] == "7411badc56996961", f"the real STATE_HASH line: all {len(HASH_KEYS)} fields incl. ple_prev=248069,271")
    vh = HERE.parent / "results" / "l5-window-20261205-053000" / "VHASH" / "engine.log"
    if vh.exists():
        rl = [parse_line(x) for x in open(vh, errors="replace") if "STATE_HASH L=" in x]
        chk(rl and all(x and set(x) - {"kind"} == set(HASH_KEYS) and len(x["ple_prev"]) == 2 for x in rl),
            f"every STATE_HASH line of the L5 window's VHASH engine.log ({len(rl)}) parses with all {len(HASH_KEYS)} fields")
    p = parse_line(real_h.replace("ple_prev=248069,271", "ple_prev=-1,-7"))
    chk(p and p["ple_prev"] == [-1, -7], "ple_prev: two signed ints")
    p = parse_line(real_h.replace(" ple_prev=248069,271", ""))
    chk(p and "ple_prev" not in p and p["kv"] == "fe3ba9cdd1723db0", "a line without ple_prev: the field is missing (not invented)")
    p = parse_line(real_h.replace("ple_prev=248069,271", "ple_prev=12") .replace("kv=fe3ba9cdd1723db0", "kv=zz"))
    chk(p and "ple_prev" not in p and "kv" not in p and p["gdn"] == "b0d5fe8d29ca12e3", "malformed ple_prev / kv: left out (missing)")
    p = parse_line(real_h + " extra=abc")
    chk(p and p.get("extra") == "abc", "a field the engine adds later is kept")
    chk(parse_line("strata serve: STATE_HASH_GDN 0a1b 2c3d") is None, "STATE_HASH_GDN is not a STATE_HASH line")
    hl = [dict(parse_line(real_h.replace("L=14087", f"L={L}")), t=0.0) for L in (116, 14087, 259)]
    chk(pick_hash(hl, 259)[0]["L"] == 259 and pick_hash(hl, 14089)[1] == 2 and pick_hash(hl, 14089)[0]["L"] == 14087
        and pick_hash([], 5) == (None, None, 0) and "t" not in pick_hash(hl, 259)[0] and "kind" not in pick_hash(hl, 259)[0],
        "pick_hash: the line with L nearest the request's prompt + completion - 1, within 2 tokens")
    # round 4 (F1, before any data): a far line never counts - a window with only B's line -> 'A hash missing'
    only_b = [hl[0]]                                                   # B's line (L 116) in A's window (A: 100 + 160 - 1 = 259)
    hb_ = pick_hash(only_b, hash_want_L({"prompt_tokens": 100, "completion_tokens": 160}))
    chk(hb_[0] is None and hb_[1] == 143 and hb_[2] == 1 and pick_hash(hl, 14090)[0] is None and pick_hash(hl, 14090)[1] == 3
        and pick_hash(hl, None) == (None, None, 3) and hash_want_L({"prompt_tokens": 100}) is None
        and "A hash missing (nearest STATE_HASH L off by 143 > 2" in hash_why(*hb_, "A "),
        f"pick_hash: only B's line in A's window -> A hash missing (off by {hb_[1]}); 3 tokens off -> missing; no target -> missing")
    vh_l = HERE.parent / "results" / "l5-window-20261205-053000" / "VHASH" / "engine.log"
    if vh_l.exists():
        dist, Lh = [], None
        for x in open(vh_l, errors="replace"):
            q = parse_line(x) if ("STATE_HASH L=" in x or "strata serve: prompt " in x) else None
            if q and q["kind"] == "hash":
                Lh = q["L"]
            elif q and q["kind"] == "prompt" and Lh is not None and q.get("gen") is not None:
                dist.append(Lh - (q["prompt"] + q["gen"] - 1))
                Lh = None
        chk(dist and all(abs(v) <= HASH_L_TOL for v in dist),
            f"the L5 window's VHASH log: L = prompt + generated - 1 on {sum(1 for v in dist if v == 0)} of {len(dist)} hash lines "
            f"(max |distance| {max((abs(v) for v in dist), default=None)} <= {HASH_L_TOL})")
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
    # ---- l6 additions: the conversation cache lines (format strings of generate.cpp, g3-212-q50-l6) and the sibling cell
    p = parse_line("strata serve: conversation cache: parked 32211 tokens in 41.3 ms; parked=2 bytes=123 evictions=0 "
                   "snapshot_bytes=99 reused_kv_bytes=0 capture=async capture_ms=40.0 wait_ms=0.0")
    chk(p and p["kind"] == "park" and p["stored"] and p["tokens"] == 32211 and p["slot"] is None and p["ms"] == 41.3, "park line (main session, async)")
    p = parse_line("strata serve: conversation cache: parked 9100 tokens in 12.0 ms; parked=3 bytes=1 evictions=0 snapshot_bytes=1 "
                   "reused_kv_bytes=0 capture=slot 4 capture_ms=11.0 wait_ms=0.5")
    chk(p and p["kind"] == "park" and p["slot"] == 4 and p["tokens"] == 9100, "park line (capture=slot 4)")
    p = parse_line("strata serve: conversation cache: skipped 5000 tokens in 1.0 ms; parked=3 bytes=1 evictions=0 snapshot_bytes=1 reused_kv_bytes=0")
    chk(p and p["kind"] == "park" and not p["stored"], "'skipped' park line")
    p = parse_line("strata serve: conversation cache: restored 32150 tokens (checkpoint) in 85.2 ms; parked=1 bytes=5")
    chk(p and p["kind"] == "cache" and p["op"] == "restored" and p["src"] == "checkpoint" and p["tokens"] == 32150 and p["ms"] == 85.2
        and not p["disk"], "cache restore line (checkpoint)")
    p = parse_line("strata serve: conversation cache: restored 32150 of 32300 tokens (live) in 85.2 ms; parked=1 bytes=5 from=disk")
    chk(p and p["of"] == 32300 and p["src"] == "live" and p["disk"], "cache restore line (of M, live, from=disk)")
    p = parse_line("strata serve: conversation cache: borrowed 32150 of a parked 32300-token conversation (checkpoint) in 60.0 ms; "
                   "parked=1 bytes=5 checkpoints=2 borrowed=1")
    chk(p and p["kind"] == "cache" and p["op"] == "borrowed" and p["of"] == 32300 and p["ms"] == 60.0, "cache borrow line (checkpoint)")
    p = parse_line("strata serve: conversation cache: borrowed 32150 tokens from a parked conversation, which stays parked, in 7.5 ms; "
                   "parked=1 bytes=5 borrowed=2")
    chk(p and p["kind"] == "cache" and p["op"] == "borrowed" and p["src"] == "prefix" and p["ms"] == 7.5, "cache borrow line (prefix)")
    g_turn = parse_line(P + "(its turn checkpoint) in 120.5 ms path=direct-ckpt copy_ms=80.1")
    g_full = parse_line(P + "(all it holds) in 10.0 ms path=direct copy_ms=9.0")
    c_rest = parse_line("strata serve: conversation cache: restored 32150 tokens (checkpoint) in 85.2 ms; parked=1 bytes=5")
    pr_m = parse_line("strata serve: prompt 32300 tokens = 32150 reused + 150 read in 241 ms (4.1 tok/s), 32 generated in 300 ms (100.0 tok/s), drafts accepted 1 of 2, 9 checkpoints")
    pr_c = parse_line("strata serve: prompt 32300 tokens = 0 reused + 32300 read in 4100 ms (4.1 tok/s), 32 generated in 300 ms (100.0 tok/s), drafts accepted 1 of 2, 9 checkpoints")
    got = [sib_source([g_turn, pr_m], 3)[0], sib_source([g_turn, pr_m], 5)[0], sib_source([c_rest, pr_m], 3)[0],
           sib_source([pr_m], 3)[0], sib_source([pr_c], 3)[0], sib_source([g_full, pr_m], 3)[0], sib_source([], 3)[0],
           sib_source([g_turn], None)[0]]
    chk(got == ["slot-turn-same-slot", "slot-turn-other-slot", "cache-restore", "main", "cold", "other", "other", "slot-turn-other-slot"],
        f"sibling source classes (turn same / other slot, cache restore, main, cold, other give-back, nothing, no S_A): {got}")
    chk(set(got) == set(SIB_SOURCES), "every sibling source class covered")
    d = conv_sib("selftest", 9000)
    ma, ma2 = sib_msgs(d, 2)
    chk(ma2[:len(ma)] == ma and ma2[len(ma)]["role"] == "assistant" and ma2[-1] == FU and d[0] != conv("selftest", 9000)[0]
        and q_sib(2)["content"] != q_full(2)["content"] and "[selftest/sibc/9000/2]" in msg_c("selftest", 9000, 2)[0]["content"]
        and msg_c("selftest", 9000, 2) != msg_c("selftest", 9000, 3),
        "sibling prompts: A2 starts with A's messages, own conversation key, C foreign per rep")
    nc = len(msg_c("selftest", 32000, 0)[0]["content"].split())
    chk(1200 < nc * 1.09 < 1800, f"C ~1500 tokens ({nc} words)")
    nsib = argparse.Namespace(**dict(vars(ns), sib_sizes="32000,9000", sib_reps=6))
    chk(est(argparse.Namespace(**dict(vars(ns), sib_sizes="32000,9000", sib_reps=0))) == est(ns)
        and est(nsib) - est(ns) == int(sum(size_s(nsib, s) for s in sizes_of(nsib)) + sib_size_s(nsib, 32000) + sib_size_s(nsib, 9000) + 10) - int(sum(size_s(ns, s) for s in sizes_of(ns)) + 10)
        and 120 < sib_size_s(nsib, 32000) < 400,
        f"time model: no sibling cell -> the l5 estimate; 32K sibling 6 reps ~{sib_size_s(nsib, 32000):.0f} s, 9K ~{sib_size_s(nsib, 9000):.0f} s")
    # one sibling rep end to end against a stand-in server (PB.request mocked; no network): the record's fields
    t = LogTail(None)
    real_req = PB.request

    sent = []

    def fake(url, b, timeout=900, on_delta=None, keep_text=False, **kw):
        sent.append(b)
        txt = json.dumps(b["messages"])
        r = {"t_send": time.time(), "err": None, "completion_tokens": b["max_tokens"], "prompt_tokens": 100, "sha": "s" + str(len(txt))}
        if "round 1) Continue" in b["messages"][-1]["content"]:                    # A (full / sibling): streams, ends after B
            r["t_first"] = time.time()
            on_delta and on_delta(r["t_first"], 3)
            time.sleep(0.3)
            t.feed((real_h.replace("L=14087", "L=259") + "\n").encode(), time.time())   # A's STATE_HASH (100 + 160 - 1)
        elif "Summarize the words above in one sentence" in b["messages"][-1]["content"] and "/sibc/" not in txt:   # B
            r["t_first"] = time.time()
            time.sleep(0.05)
            t.feed((real_h.replace("L=14087", "L=116") + "\n").encode(), time.time())   # B's STATE_HASH (not A's)
            t.feed((P + "(all it holds, and 1 checkpoint of its own, moved) in 9.0 ms path=direct copy_ms=1.0\n").encode(), time.time())
        elif "/sibc/" in txt:                                                        # C
            r["t_first"] = time.time()
            t.feed(b"strata serve: conversation cache: parked 9150 tokens in 30.0 ms; parked=1 bytes=1 evictions=0 snapshot_bytes=1 "
                   b"reused_kv_bytes=0 capture=async capture_ms=29.0 wait_ms=0.0\n", time.time())
        else:                                                                        # A2 / A3
            a2 = b["messages"][-1] == FU
            t.feed(((P + "(its turn checkpoint) in 50.0 ms path=direct-ckpt copy_ms=40.0\n") if a2 else
                    "strata serve: conversation cache: restored 9100 tokens (checkpoint) in 70.0 ms; parked=1 bytes=1\n").encode(), time.time())
            if not a2:
                r["prompt_tokens"] = 140                                     # A3: its own count (L 140 + 32 - 1 = 171)
            t.feed((real_h.replace("L=14087", "L=40") + "\n").encode(), time.time())    # a far line in its window (not its own)
            t.feed((real_h.replace("L=14087", "L=131" if a2 else "L=171") + "\n").encode(), time.time())
            t.feed(b"strata serve: prompt 9200 tokens = 9100 reused + 100 read in 120 ms (1.0 tok/s), 32 generated in 300 ms "
                   b"(100.0 tok/s), drafts accepted 1 of 2, 9 checkpoints\n", time.time())
            r["t_first"] = time.time()
            r["text"] = "reply-" + ("a2" if a2 else "a3")
        r["t_end"] = time.time()
        r["ttft"] = r["t_first"] - r["t_send"]
        r["dur"] = r["t_end"] - r["t_send"]
        return r
    PB.request = fake
    try:
        sa = argparse.Namespace(url="http://127.0.0.1:8091", run_id="selftest", a_tokens=160, fb_tokens=16, fu_tokens=32,
                                b_after=0.01, pause=0.01, hold=0.05)
        x = sib_rep(sa, "m", t, 9000, 1, conv_sib("selftest", 9000))
        fr = one_full(sa, "m", t, 9000, 1, conv("selftest", 9000))
    except Exception as e:  # noqa: BLE001
        x = {"err": f"{type(e).__name__}: {e}"}
        fr = {}
    finally:
        PB.request = real_req
    chk(x.get("valid") and x["s_a"] == 3 and x["c"]["parked_main"] and x["c"]["parked_tokens"] == 9150
        and x["a2"]["source"] == "slot-turn-same-slot" and x["a2"]["prompt_line"]["read_ms"] == 120
        and x["a3"]["source"] == "cache-restore" and x["a2"]["ok"] and x["a3"]["ok"],
        f"one sibling rep against a stand-in server: S_A, park, A2 / A3 sources and prompt lines recorded "
        f"({ {k: x.get(k) for k in ('valid', 'why', 's_a', 'err')} })")
    chk(x.get("valid_all") and ((x.get("a2") or {}).get("hash") or {}).get("L") == 131 and (x["a3"].get("hash") or {}).get("L") == 171
        and x["a2"]["hash"]["ple_prev"] == [248069, 271] and (x.get("a_hash") or {}).get("L") == 259
        and x["a2"].get("hash_dL") == 0 and x["a3"].get("hash_dL") == 0 and x["a2"].get("hash_why") == "" and x.get("a_hash_why") == "",
        "sibling rep: valid_all, A2 / A3 STATE_HASH by L (not the far line in their window, round 4; with ple_prev) and step 1's A hash")
    chk(fr.get("valid") and (fr.get("a_hash") or {}).get("L") == 259 and fr.get("a_hash_dL") == 0 and fr.get("a_hash_n", 0) >= 2,
        f"full control: A's STATE_HASH picked by L (A 259, not B's 116) ({ {k: fr.get(k) for k in ('valid', 'why', 'a_hash_dL', 'a_hash_n')} })")
    # round 4 (F1): the same full control when A's own line is not logged -> 'A hash missing', B's line not taken
    PB.request = fake
    real_feed = t.feed

    def feed_no_a(data, tt):
        if b"L=259" not in data:
            real_feed(data, tt)
    t.feed = feed_no_a
    try:
        fr2 = one_full(sa, "m", t, 9000, 1, conv("selftest", 9000))     # (the stand-in knows rep 1)
    except Exception as e:  # noqa: BLE001
        fr2 = {"why": f"{type(e).__name__}: {e}"}
    finally:
        PB.request, t.feed = real_req, real_feed
    chk(fr2.get("valid") and fr2.get("a_hash") is None and fr2.get("a_hash_dL") == 259 - 116
        and (fr2.get("a_hash_why") or "").startswith("A hash missing (nearest STATE_HASH L off by 143"),
        f"full control with only B's STATE_HASH in A's window -> A hash missing ({ {k: fr2.get(k) for k in ('valid', 'why', 'a_hash_dL', 'a_hash_why')} })")
    # l6s: the sibling rep's A, A2, A3 carry ONE thinking flag (SIB_THINK, A's); C off; and the A2-vs-q record
    def flag(pred):
        return [bb["chat_template_kwargs"]["enable_thinking"] for bb in sent if pred(bb)]
    fa = flag(lambda bb: "(sibling round 1) Continue" in bb["messages"][-1]["content"])
    fa2 = flag(lambda bb: bb["messages"][-1] == FU and any("(sibling round 1) Continue" in str(mm.get("content")) for mm in bb["messages"]))
    fa3 = flag(lambda bb: bb["messages"][-1] == FU2)
    chk(fa == [SIB_THINK] and fa2 == [SIB_THINK] and fa3 == [SIB_THINK] and x.get("q_est") == 100 - SIB_Q_TAIL and x.get("a2_past_q") is True,
        f"l6s: sibling A / A2 / A3 sent with one thinking flag (SIB_THINK={SIB_THINK}): A {fa}, A2 {fa2}, A3 {fa3}; "
        f"A2 reused >= A's turn checkpoint recorded (q_est {x.get('q_est')}, a2_past_q {x.get('a2_past_q')})")
    bad_c = dict(x, c=dict(x.get("c") or {}, req={"err": "HTTP 500"}))
    chk(not sib_valid_all(bad_c) and not sib_valid_all(dict(x, a3={"ok": False})) and not sib_valid_all(dict(x, valid=False)),
        "sib_valid_all: C errored / A3 not ok / step 1 invalid -> the rep does not count")
    # l6s: --sib-only time model and plan; the render check with production's own server template + tokenizer
    so = argparse.Namespace(**dict(vars(nsib), sib_only=True, probe=True, engine_log=None, url="http://127.0.0.1:8091"))
    chk(sizes_of(so) == [] and est(so) == int(sib_size_s(so, 32000) + sib_size_s(so, 9000) + 10) and est(so) < est(nsib),
        f"l6s --sib-only: no T1 / T2 / full cells, estimate = the sibling cell only (~{est(so)} s for 32K + 9K x {so.sib_reps})")
    # l6s round 3: the 32K full-control block (timed arms): time model, plan, order (before the sibling cell), gb.json 'full32'
    so32 = argparse.Namespace(**dict(vars(so), full32_reps=12))
    fb = full32_block_s(so32)
    chk(full32_block_s(so) == 0 and not full32_on(argparse.Namespace(**dict(vars(nsib), full32_reps=12)))
        and abs(fb - (warm_s(so32, 32000) + so32.pause + 12 * full_s(so32, 32000))) < 1e-9 and 60 < fb < 140
        and est(so32) == int(fb + sib_size_s(so32, 32000) + sib_size_s(so32, 9000) + 10),
        f"l6s round 3: the 32K full block (12 controls) adds ~{fb:.0f} s per timed arm (est {est(so)} -> {est(so32)} s); "
        f"only with --sib-only; 0 reps = none (the untimed arms)")
    calls, real_of, real_sr, real_rq = [], one_full, sib_rep, PB.request
    g_ = globals()

    def st_full(a_, m_, t_, size_, r_, d_):
        calls.append(("full", size_, r_, d_[0]["content"][:40] == conv(a_.run_id, size_)[0]["content"][:40]))
        w_ = "all it holds, and 1 checkpoint of its own" + (", moved" if r_ % 2 else "")
        return {"size": size_, "rep": r_, "role": "full", "valid": True, "why": "",
                "gb": {"kind": "gb", "cls": "full", "slot": 0, "tokens": size_ + 200, "what": w_, "total_ms": 100.0 + r_,
                       "path": "direct", "copy_ms": 1.0}}

    def st_sib(a_, m_, t_, size_, r_, d_):
        calls.append(("sib", size_, r_, None))
        it = {"source": "slot-turn-same-slot", "source_detail": "", "ttft_s": 0.1, "why": "", "ok": True}
        return {"size": size_, "rep": r_, "role": "sib", "valid": True, "why": "", "s_a": 3, "c": {"parked_tokens": 1, "parked_main": True},
                "a2": dict(it), "a3": dict(it), "q_est": 1, "a2_past_q": True, "valid_all": True}

    def st_req(url, b, timeout=900, **kw):
        calls.append(("warm", len(json.dumps(b["messages"])), None, None))
        return {"t_send": time.time(), "t_end": time.time(), "dur": 0.0, "err": None, "prompt_tokens": 32000}
    tmpd = Path(os.environ.get("TMPDIR", "/tmp")) / f"l6s-gb-selftest-{os.getpid()}"
    tmpd.mkdir(parents=True, exist_ok=True)
    rr = {}
    try:
        g_["one_full"], g_["sib_rep"], PB.request = st_full, st_sib, st_req
        for nm, extra in (("on", dict(full32_reps=12, deadline=time.time() + 3600)), ("off", dict(full32_reps=0, deadline=time.time() + 3600)),
                          ("skip", dict(full32_reps=12, deadline=time.time() + 20))):
            calls.clear()
            ra_ = argparse.Namespace(**dict(vars(so), label=nm, run_id="selftest", model="m", pause=0.0, hold=0.0, probe=False,
                                            **dict(extra, sizes="", reps=0, full_reps=0)))    # (as main() sets them under --sib-only)
            with contextlib.redirect_stdout(io.StringIO()):
                rc_ = run(ra_, str(tmpd / f"{nm}.json"))
            rr[nm] = (rc_, json.loads((tmpd / f"{nm}.json").read_text()), list(calls))
    except Exception as e:  # noqa: BLE001
        rr["err"] = f"{type(e).__name__}: {e}"
    finally:
        g_["one_full"], g_["sib_rep"], PB.request = real_of, real_sr, real_rq
        shutil.rmtree(tmpd, ignore_errors=True)
    if "err" in rr:
        chk(False, f"l6s round 3: run() with the 32K full block against stubs: {rr['err']}")
    else:
        rc1, g1, c1 = rr["on"]
        kinds = [c[0] for c in c1]
        first_sib = kinds.index("sib") if "sib" in kinds else -1
        chk(rc1 == 0 and g1["full32"]["size"] == 32000 and len(g1["full32"]["full"]) == 12 and not g1["full32"]["skipped"]
            and [c[2] for c in c1 if c[0] == "full"] == list(range(12)) and all(c[1] == 32000 and c[3] for c in c1 if c[0] == "full")
            and kinds[0] == "warm" and first_sib > max(i for i, k in enumerate(kinds) if k == "full")
            and sum(1 for k in kinds if k == "sib") == 12 and g1["sizes"] == {} and g1["args"]["full_reps"] == 0
            and g1["args"]["sizes"] == "" and g1["args"]["full32_reps"] == 12,
            f"l6s round 3: run() --sib-only --full32-reps 12: warm-up + 12 full controls at 32K (D = conv(run_id, 32000)) BEFORE "
            f"the sibling cell (12 sibling reps unchanged), gb.json 'full32', sizes {{}} / args sizes '' / full_reps 0 ({kinds[:3]}...)")
        rc2, g2, c2 = rr["off"]
        chk(rc2 == 0 and "full32" not in g2 and not any(c[0] == "full" for c in c2) and sum(1 for c in c2 if c[0] == "sib") == 12,
            "l6s round 3: --full32-reps 0 (untimed arms): no full block, the sibling cell unchanged")
        rc3, g3, c3 = rr["skip"]
        chk(g3.get("full32", {}).get("skipped") is True and not any(c[0] == "full" for c in c3),
            "l6s round 3: the 32K full block is SKIPPED (recorded) when it no longer fits before the deadline")
    for line in render_check():
        chk(line[0], line[1])
    say(f"==> l6s_giveback_bench self-test: {'PASS' if not bad else 'FAIL (' + '; '.join(bad) + ')'}")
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
    ap.add_argument("--sib-sizes", default="", help="the SIBLING cell's sizes (comma list; empty = no sibling cell)")
    ap.add_argument("--sib-reps", type=int, default=0, help="SIBLING reps per size (0 = no sibling cell)")
    ap.add_argument("--full32-reps", type=int, default=0, help="l6s round 3: with --sib-only, the 32K full-control block "
                    "(N full controls at 32000 before the sibling cell; 0 = none)")
    ap.add_argument("--sib-only", action="store_true", help="l6s: only the sibling cell (no T1 / T2 / full cells; "
                    "gb.json args: sizes '', reps 0, full_reps 0)")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.sib_only:
        a.sizes, a.reps, a.full_reps = "", 0, 0         # gb.json's args: no T2 / full keys planned (the summary's expected set)
        if not a.sib_reps or not sib_sizes_of(a):
            say("--sib-only needs --sib-sizes and --sib-reps >= 1")
            return 2
    if a.full32_reps < 0 or (a.full32_reps and not a.sib_only):
        say("--full32-reps N >= 0, only with --sib-only (l6s round 3: the 32K full-control block)")
        return 2
    try:
        s = sizes_of(a)
        assert (s or a.sib_only) and all(x >= 1000 for x in s) and a.reps >= 0 and a.full_reps >= 0 and a.pause >= 0.5 and 0.3 <= a.hold <= 3
        assert a.fb_tokens < a.a_tokens and a.t1_tokens < a.b_tokens
    except (ValueError, AssertionError):
        say("bad parameters: sizes >= 1000 tokens, reps / full-reps >= 0, pause >= 0.5, hold 0.3-3, fb-tokens < a-tokens, t1-tokens < b-tokens")
        return 2
    try:
        ss = sib_sizes_of(a)
        assert a.sib_reps >= 0 and all(x >= 2000 for x in ss)
    except (ValueError, AssertionError):
        say("bad sibling parameters: --sib-sizes >= 2000 tokens each (comma list), --sib-reps >= 0")
        return 2
    if a.estimate:
        print(est(a))
        return 0
    why = check_url(a.url)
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

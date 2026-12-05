#!/usr/bin/env python3
"""diag_bench.py - the two pre-tests of the diag window (window-diag.sh), both pure diagnostics on PRODUCTION's binary
(no build, no deploy decision).  Standard library only (+ perf3_bench.py's request helpers, loaded by path).  Talks to
ONE test server: 127.0.0.1:8091 only (8090 = production and any other host / port are refused).  Prompts are synthetic
word text keyed by --run-id (the window passes one key per window: every arm gets the same prompts), greedy
(temperature 0), thinking off.

  pb   P-B, the fused cut read pre-test (hub #23581/#23583).  2-user agentic ping-pong replay.  Per context R (--rs) and
       user u (--users, alternating per rep): a base D(u,R) = ~R tokens of word conversation + one user task message,
       read cold once (warm-up, max_tokens 1, untimed: its turn checkpoint sits at the end of D).  Then per tool-message
       size N (--ns) and rep r (--reps; rep r belongs to user r % users) ONE request
           D(u,R) + assistant A(u,R,N,r) + user T(u,R,N,r) + the assistant header,  max_tokens --max-tokens (32)
       A = the "re-rendered previous assistant answer": a FIXED text of --answer-words words (~1.09 tok/word, ~240 tokens:
       more than the engine's short_read 64, so its part is read BATCHED, not through the verify windows; a 32-token
       generated answer would read through the windows and readout (i) could not see 2 batched parts).  Its words differ
       per (u, R, N, r): every request is a SIBLING FORK of D (finding 2: a rep never resumes from an earlier rep's
       message checkpoint, the R=5k control never grows past 8192, BASE / MSGOFF resume from the same place).
       T = the tool / user message of ~N tokens.  With STRATA_MSG_CKPT_TAIL > 0 the engine cuts the read at T's start
       when T starts at >= 8192 (R >= 12k): parts [resume, T) batched, [T, header) batched, header (windows);
       with STRATA_MSG_CKPT_TAIL=0: [resume, header) batched, header (windows).
       Per request the engine lines from its send - 50 ms to the next send are joined to it (requests run one at a time,
       --pause s apart): 'strata trace: read X tokens (batched|windows) in Y ms' (STRATA_TRACE=1), 'strata serve: message
       boundary checkpoint: A tokens, B tail' (trace only), 'strata trace: checkpoint at P: sync S ms, save V ms',
       the prompt line ('= reused + read in X ms' = prompt_ms), give-back / takes lines.  msg_ckpt (round 4, D1): the
       checkpoint line whose P equals the cut's A, sync + save (the message checkpoint a fused read still takes).
       --probe (the window's BASE-T): in the first cell with R >= 12k, after 2 requests: no request with a message cut
       AND 2 batched parts -> '==> pb probe ... FAIL', exit 3 (the window then drops the other P-B arms).
  pc   P-C, the selective KV staging pre-test (Gemini L7-C1, hub #23584).  Per R (--rs; R + N + 600 <= --max-context):
       a conversation D(R) read cold once (warm-up + 'Reply with OK.', max_tokens 1: its message checkpoint sits at the
       end of D), then per N (--ns) and rep (--reps) a warm read D(R) + a new user message of ~N tokens (max_tokens 1):
       p0 = R, N new tokens.  Joined per read: every 'strata prefill timing: ...' line (STRATA_PREFILL_TIMING=1; one per
       prefill run - per stage and chunk - summed per read: "kv stage" = the compute stream's exposed wait for the
       staged K/V; under production's STRATA_KV_PREFETCH=1 it is the wait for the prefetch, not the copy), 'strata KV
       prefetch' lines, 'selection overlap at P: ... X%' (STRATA_SEL_OVERLAP=1, stage 0, first QSA layer) and the prompt
       line.
  speed  speed sanity: --speed-reps never-seen ~--speed-tokens-token reads, max_tokens 1 ('==> speed: <median> tok/s').
  --estimate  the expected seconds of `pb` / `pc` with the args given;  --dry-run  the plan (no network)
  --self-test  synthetic + real engine log lines through the parser, attribution, prompt builders, time model (no network)
Output: --out JSON + '==> ' lines.
"""
import argparse, importlib.util, json, os, re, signal, statistics, sys, threading, time, urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("perf3_bench", HERE / "perf3_bench.py")
PB = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(PB)

READ_RE = re.compile(r"strata trace: read (-?\d+) tokens \((batched|windows)\) in ([\d.]+) ms")
MERGE_RE = re.compile(r"strata trace: the first window takes the last (\d+) prompt tokens")
CUT_RE = re.compile(r"strata serve: message boundary checkpoint: (\d+) tokens, (\d+) tail")
CKPT_RE = re.compile(r"strata trace: checkpoint at (\d+): sync ([\d.]+) ms, save ([\d.]+) ms")
PROMPT_RE = re.compile(r"strata serve: prompt (\d+) tokens = (\d+) reused \+ (\d+)(?: of \d+)? read in (\d+) ms.*?(\d+) checkpoints")
GEN_RE = re.compile(r"(\d+) generated in ")
GB_RE = re.compile(r"slot (\d+) gave back (\d+) tokens of this conversation \((.*?)\) in ([\d.]+) ms"
                   r"(?: path=([a-z-]+) copy_ms=([\d.]+)(?: verify_ms=([\d.]+))?)?\s*$")
TAKES_RE = re.compile(r"strata batch: slot (\d+) takes (\d+) tokens \(copied in ([\d.]+) ms\)")
PFT_RE = re.compile(r"strata prefill timing: (\d+) tokens, GPU timeline (\d+) ms, wall (\d+) ms, host staging (\d+) ms:(.*)$")
PFT_PH_RE = re.compile(r" ([a-z+/:,. -]+?) (\d+) \(([\d.]+)%\)")
PFH_RE = re.compile(r"strata prefill timing: host: chunk setup .*? (\d+) ms, waiting for each chunk (\d+) ms, after each chunk .*? (\d+) ms, PLE (\d+) ms")
PREF_RE = re.compile(r"strata KV prefetch: (\d+) layer prefixes")
OVL_RE = re.compile(r"strata prefill: selection overlap at (\d+): 16-query tiles read ([\d.]+)% of the cells")
TAIL_RE = re.compile(r"strata serve: STRATA_MSG_CKPT_TAIL=(\d+): a prompt read also checkpoints")
MMQ_RE = re.compile(r"reads resident experts in place.*?: (\d+) of (\d+) layers")
KEEP = ("strata trace: read ", "the first window takes", "message boundary checkpoint", "strata trace: checkpoint at ",
        "strata serve: prompt ", "gave back", "takes ", "strata prefill timing:", "strata KV prefetch:",
        "selection overlap at", "STRATA_MSG_CKPT_TAIL=", "reads resident experts in place")
LO = 0.05                        # a request's lines: from its send - LO to the next request's send - LO
MAX_CONTEXT = 262144             # production's --max-context
SHORT_READ = 64                  # the engine's short_read default: a part of <= 64 tokens goes through the verify windows
MSG_MIN_PREFIX = 8192            # message_checkpoint_boundary's min_prefix


def say(m):
    print(m, flush=True)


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
    m = READ_RE.search(s)
    if m:
        return {"kind": "read", "tokens": int(m.group(1)), "how": m.group(2), "ms": float(m.group(3))}
    m = MERGE_RE.search(s)
    if m:
        return {"kind": "merge", "tokens": int(m.group(1))}
    m = CUT_RE.search(s)
    if m:
        return {"kind": "cut", "at": int(m.group(1)), "tail": int(m.group(2))}
    m = CKPT_RE.search(s)
    if m:
        return {"kind": "ckpt", "at": int(m.group(1)), "sync_ms": float(m.group(2)), "save_ms": float(m.group(3))}
    m = PROMPT_RE.search(s)
    if m:
        g = GEN_RE.search(s)
        return {"kind": "prompt", "prompt": int(m.group(1)), "reused": int(m.group(2)), "read": int(m.group(3)),
                "read_ms": int(m.group(4)), "checkpoints": int(m.group(5)), "gen": int(g.group(1)) if g else None}
    m = GB_RE.search(s)
    if m:
        return {"kind": "gb", "slot": int(m.group(1)), "tokens": int(m.group(2)), "cls": gb_class(m.group(3)),
                "total_ms": float(m.group(4)), "path": m.group(5),
                "copy_ms": float(m.group(6)) if m.group(6) is not None else None}
    m = TAKES_RE.search(s)
    if m:
        return {"kind": "takes", "slot": int(m.group(1)), "tokens": int(m.group(2)), "copy_ms": float(m.group(3))}
    m = PFT_RE.search(s)
    if m:
        ph = {x.group(1).strip(): int(x.group(2)) for x in PFT_PH_RE.finditer(m.group(5))}
        return {"kind": "pft", "tokens": int(m.group(1)), "gpu_ms": int(m.group(2)), "wall_ms": int(m.group(3)),
                "host_staging_ms": int(m.group(4)), "phases": ph}
    m = PFH_RE.search(s)
    if m:
        return {"kind": "pfh", "setup_ms": int(m.group(1)), "sync_ms": int(m.group(2)), "after_ms": int(m.group(3)),
                "ple_ms": int(m.group(4))}
    m = PREF_RE.search(s)
    if m:
        return {"kind": "prefetch", "layers": int(m.group(1))}
    m = OVL_RE.search(s)
    if m:
        return {"kind": "overlap", "p0": int(m.group(1)), "pct": float(m.group(2))}
    m = TAIL_RE.search(s)
    if m:
        return {"kind": "tail_startup", "tail": int(m.group(1))}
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


def check_url(url):
    u = urllib.parse.urlsplit(url)
    if u.port == 8090:
        return "refusing port 8090 (production): test servers run on 127.0.0.1:8091"
    if u.port != 8091 or u.hostname not in ("127.0.0.1", "localhost"):
        return f"refusing {url}: this bench talks to 127.0.0.1:8091 only"
    return None


def ints(s):
    return [int(x) for x in str(s).split(",") if x.strip()]


# ---- prompts (keyed by --run-id: the same for every arm) ------------------------------------------------------------
USERS = "AB"


def pb_base(run_id, user, R):
    """D(u,R): ~R tokens of word conversation (ends on assistant) + the agent's task (a user message)"""
    d = PB.convo(f"{run_id}/pb/{user}/{R}", max(1000, R - 80))
    return d + [{"role": "user", "content": f"[{user}] You are an agent working through the word list above with a "
                                            f"counting tool. After each tool result, reply with the next step in one "
                                            f"short sentence."}]


def pb_answer(run_id, user, R, N, r, words):
    """the replayed previous assistant answer: a fixed text (> SHORT_READ tokens), its words unique per (u, R, N, r)"""
    return {"role": "assistant", "content": PB.rng_words(f"{run_id}/pb/{user}/{R}/{N}/{r}/answer", words)}


def pb_tool(run_id, user, R, N, r):
    """the tool / user message of ~N tokens (~1.09 tokens per word + a few for the tags)"""
    key = f"{run_id}/pb/{user}/{R}/{N}/{r}/tool"
    return {"role": "user", "content": f"<tool_result id=\"{r}\">" + PB.rng_words(key, max(1, int((N - 12) / 1.09)))
                                       + "</tool_result>"}


def pb_msgs(run_id, user, R, N, r, words, base=None):
    return (base if base is not None else pb_base(run_id, user, R)) + [pb_answer(run_id, user, R, N, r, words),
                                                                        pb_tool(run_id, user, R, N, r)]


ASK_WARM = {"role": "user", "content": "Reply with OK."}


def pc_base(run_id, R):
    return PB.convo(f"{run_id}/pc/{R}", R)


def pc_msg(run_id, R, N, r):
    key = f"{run_id}/pc/{R}/{N}/{r}"
    return {"role": "user", "content": f"(read {N}/{r}) " + PB.rng_words(key, max(1, int((N - 16) / 1.09)))
                                       + " Reply with OK."}


def body(model, messages, max_tokens):
    return {"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": 0, "stream": True,
            "stream_options": {"include_usage": True}, "chat_template_kwargs": {"enable_thinking": False}}


# ---- time model (seconds; the window's plan and the deadline checks) --------------------------------------------------
def pb_warm_s(a, R):
    return 4.0 + R / 5000.0


def pb_req_s(a, R, N):
    return 0.6 + 0.012 * R / 1000.0 + N / 3500.0 + a.max_tokens / 80.0 + a.pause


def pc_warm_s(a, R):
    return 4.0 + R / 4500.0


def pc_req_s(a, R, N):
    return 0.8 + 0.008 * R / 1000.0 + N / 3000.0 + a.pause


def est(a, cmd):
    rs, ns = ints(a.rs), ints(a.ns)
    if cmd == "pb":
        t = sum(a.users * pb_warm_s(a, R) + a.reps * sum(pb_req_s(a, R, N) for N in ns) for R in rs)
    else:
        t = sum(pc_warm_s(a, R) + a.reps * sum(pc_req_s(a, R, N) for N in ns if R + N + 600 <= a.max_context) for R in rs)
    return int(t + 10)


def left(a):
    return float("inf") if not a.deadline else a.deadline - time.time()


# ---- one request ------------------------------------------------------------------------------------------------------
def strip_t(xs):
    return [{k: v for k, v in x.items() if k != "t"} for x in xs]


def msg_ckpt_of(cuts, lines):
    """the message cut's own checkpoint (round 4, D1): the 'strata trace: checkpoint at P: sync S ms, save V ms' line
    whose P equals the cut's A (generate.cpp: checkpoint_at(to) with to == message_at, then the cut line prints
    message_at) -> {at, sync_ms, save_ms, ms = sync + save}; None without a cut or without that line (skipped)"""
    if not cuts:
        return None
    at = cuts[-1]["at"]
    m = [x for x in lines if x["kind"] == "ckpt" and x["at"] == at]
    if not m:
        return None
    return {"at": at, "sync_ms": m[-1]["sync_ms"], "save_ms": m[-1]["save_ms"], "ms": m[-1]["sync_ms"] + m[-1]["save_ms"]}


def pb_record(meta, r, lines):
    """one P-B request and its engine lines -> the record the summary reads"""
    parts = [x for x in lines if x["kind"] == "read" and x["tokens"] > 0]
    pr = [x for x in lines if x["kind"] == "prompt"]
    cuts = [x for x in lines if x["kind"] == "cut"]
    why = []
    if r.get("err"):
        why.append(f"error {r['err']}")
    if not r.get("t_first"):
        why.append("no text")
    if not pr:
        why.append("no prompt line")
    elif len(pr) > 1:
        why.append(f"{len(pr)} prompt lines in its window")
    p = {k: v for k, v in pr[-1].items() if k != "t"} if pr else None
    return dict(meta, valid=not why, why="; ".join(why), req=PB.slim(r), prompt=p,
                prompt_ms=p["read_ms"] if p else None, reused=p["reused"] if p else None,
                parts=[{"tokens": x["tokens"], "how": x["how"], "ms": x["ms"]} for x in parts],
                batched=sum(1 for x in parts if x["how"] == "batched"), windows=sum(1 for x in parts if x["how"] == "windows"),
                cut={"at": cuts[-1]["at"], "tail": cuts[-1]["tail"]} if cuts else None, n_cut=len(cuts),
                merge=any(x["kind"] == "merge" for x in lines),
                ckpts=[{"at": x["at"], "sync_ms": x["sync_ms"], "save_ms": x["save_ms"]} for x in lines if x["kind"] == "ckpt"],
                msg_ckpt=msg_ckpt_of(cuts, lines),
                gb=strip_t([x for x in lines if x["kind"] == "gb"]), takes=strip_t([x for x in lines if x["kind"] == "takes"]))


def pc_record(meta, r, lines):
    pr = [x for x in lines if x["kind"] == "prompt"]
    pft = [x for x in lines if x["kind"] == "pft"]
    why = []
    if r.get("err"):
        why.append(f"error {r['err']}")
    if not pr:
        why.append("no prompt line")
    p = {k: v for k, v in pr[-1].items() if k != "t"} if pr else None
    ph = {}
    for x in pft:
        for k, v in x["phases"].items():
            ph[k] = ph.get(k, 0) + v
    kv = [x["phases"].get("kv stage", 0) for x in pft]
    return dict(meta, valid=not why, why="; ".join(why), req=PB.slim(r), prompt=p,
                prompt_ms=p["read_ms"] if p else None, reused=p["reused"] if p else None,
                n_pft=len(pft), pft_tokens=[x["tokens"] for x in pft], gpu_ms=sum(x["gpu_ms"] for x in pft),
                wall_ms=sum(x["wall_ms"] for x in pft), phases=ph, kv_stage_ms=sum(kv), kv_stage_max_line=max(kv) if kv else None,
                kv_lines=kv, prefetch=[x["layers"] for x in lines if x["kind"] == "prefetch"],
                overlap=[{"p0": x["p0"], "pct": x["pct"]} for x in lines if x["kind"] == "overlap"],
                host=strip_t([x for x in lines if x["kind"] == "pfh"]))


def one(a, m, tail, msgs, max_tokens):
    """one request alone: send, wait for its end, --pause, then its lines [send - LO, now] (nothing else runs)"""
    r = PB.request(a.url, body(m, msgs, max_tokens), 900)
    time.sleep(a.pause)
    return r, tail.since(r["t_send"] - LO, time.time())


def fmt(x, d=0):
    return "-" if x is None else f"{x:.{d}f}"


# ---- pb ---------------------------------------------------------------------------------------------------------------
def gb_sig(rec):
    """a request's give-back signature: class:path of each give-back line in its window ('-' = none)"""
    return ",".join(f"{g['cls']}:{g.get('path') or '-'}" for g in rec["gb"]) or "-"


def pb_cell_line(R, N, recs):
    ok = [x for x in recs if x["valid"]]
    pm = [x["prompt_ms"] for x in ok]
    return (f"==> pb {R // 1000}K N{N}: {len(ok)} of {len(recs)} valid, prompt_ms p50 {fmt(pct(pm, 50))} "
            f"(min {fmt(min(pm) if pm else None)}, max {fmt(max(pm) if pm else None)}), batched parts "
            f"{'/'.join(str(x['batched']) for x in recs)}, cut {sum(1 for x in recs if x['cut'])} of {len(recs)}, "
            f"reused {'/'.join(str(x['reused']) for x in recs)}, give-backs {'/'.join(gb_sig(x) for x in recs)}, "
            f"message checkpoint ms {'/'.join(fmt(x['msg_ckpt']['ms'], 1) if x.get('msg_ckpt') else '-' for x in recs)}")


def on_int(*_):
    raise KeyboardInterrupt


class ProbeFail(Exception):
    """--probe: the first R >= 12k requests showed no message cut with 2 batched parts"""


def run_pb(a, out):
    m = PB.model_of(a)
    tail = LogTail(a.engine_log).start()
    res = {"kind": "pb", "label": a.label, "run_id": a.run_id, "args": vars(a), "model": m, "cells": [], "warm": [],
           "partial": False, "t_start": time.time(), "skipped": []}
    stop = {"why": None}
    signal.signal(signal.SIGINT, on_int)
    rs, ns = ints(a.rs), ints(a.ns)
    probe_pending = bool(a.probe)
    rc = 0
    try:
        for R in rs:
            need = a.users * pb_warm_s(a, R) + len(ns) * pb_req_s(a, R, max(ns)) + 10
            if left(a) < need:
                say(f"==> pb {R // 1000}K: SKIP (needs ~{need:.0f} s, {left(a):.0f} s left before the deadline) WARN")
                res["skipped"].append(R)
                continue
            bases = {}
            for ui in range(a.users):
                u = USERS[ui]
                bases[u] = pb_base(a.run_id, u, R)
                w, wl = one(a, m, tail, bases[u], 1)
                wp = [x for x in wl if x["kind"] == "prompt"]
                res["warm"].append({"R": R, "user": u, "req": PB.slim(w), "prompt": strip_t(wp[-1:])})
                say(f"  [pb {R // 1000}K warm {u}] {w.get('prompt_tokens')} tokens in {w['dur']:.1f} s {w.get('err') or ''}")
            for N in ns:
                recs = []
                for r in range(a.reps):
                    if left(a) < pb_req_s(a, R, N) + 5:
                        say(f"==> pb {R // 1000}K N{N}: deadline - {r} of {a.reps} reps done WARN")
                        break
                    u = USERS[r % a.users]
                    rq, lines = one(a, m, tail, pb_msgs(a.run_id, u, R, N, r, a.answer_words, bases[u]), a.max_tokens)
                    rec = pb_record({"R": R, "N": N, "rep": r, "user": u, "key": f"{R}/{N}/{r}"}, rq, lines)
                    recs.append(rec)
                    say(f"  [pb {R // 1000}K N{N} rep {r} {u}] {'ok' if rec['valid'] else rec['why']}: prompt "
                        f"{(rec['prompt'] or {}).get('prompt')} = {rec['reused']} reused + {(rec['prompt'] or {}).get('read')} read in "
                        f"{rec['prompt_ms']} ms; parts {' '.join(str(x['tokens']) + x['how'][0] for x in rec['parts']) or '-'}; "
                        f"cut {rec['cut']}; gb {' '.join(g['cls'] + ':' + (g.get('path') or '-') for g in rec['gb']) or '-'}")
                    if probe_pending and R >= 12000 and len(recs) == min(2, a.reps):
                        probe_pending = False
                        hit = sum(1 for x in recs if x["cut"] and x["batched"] == 2)
                        res["probe"] = {"R": R, "N": N, "n": len(recs), "hit": hit,
                                        "parts": [[p["tokens"] for p in x["parts"]] for x in recs], "ok": hit > 0}
                        say(f"==> pb probe {R // 1000}K N{N}: {hit} of {len(recs)} requests with a message cut and 2 batched "
                            f"parts (parts {res['probe']['parts']}) {'PASS' if hit else 'FAIL'}")
                        if not hit:
                            res["cells"].append({"R": R, "N": N, "recs": recs})
                            raise ProbeFail()
                res["cells"].append({"R": R, "N": N, "recs": recs})
                say(pb_cell_line(R, N, recs))
    except ProbeFail:
        res["partial"] = True
        stop["why"] = "probe failed"
        rc = 3
        say("==> pb: probe failed: no message cut with 2 batched parts in the first R >= 12k requests FAIL")
    except KeyboardInterrupt:
        res["partial"] = True
        stop["why"] = "SIGINT"
        say("==> pb: interrupted (SIGINT): partial results kept WARN")
    except Exception as e:  # noqa: BLE001
        res["partial"] = True
        stop["why"] = f"{type(e).__name__}: {e}"
        say(f"==> pb: error {stop['why']}: partial results kept FAIL")
    finally:
        tail.close()
        res["startup_tail"] = [x["tail"] for x in tail.kinds("tail_startup")]
        res["t_end"] = time.time()
        res["stop"] = stop["why"]
        Path(out).write_text(json.dumps(res, indent=1))
    n = sum(len(c["recs"]) for c in res["cells"])
    say(f"==> pb: done{' (partial)' if res['partial'] else ''}: {len(res['cells'])} cells, {n} requests, "
        f"{sum(1 for c in res['cells'] for x in c['recs'] if x['valid'])} valid INFO")
    return rc


# ---- pc ---------------------------------------------------------------------------------------------------------------
def run_pc(a, out):
    m = PB.model_of(a)
    tail = LogTail(a.engine_log).start()
    res = {"kind": "pc", "label": a.label, "run_id": a.run_id, "args": vars(a), "model": m, "cells": [], "warm": [],
           "partial": False, "t_start": time.time(), "skipped": []}
    stop = {"why": None}
    signal.signal(signal.SIGINT, on_int)
    rs, ns = ints(a.rs), ints(a.ns)
    try:
        for R in rs:
            nsr = [N for N in ns if R + N + 600 <= a.max_context]
            need = pc_warm_s(a, R) + len(nsr) * pc_req_s(a, R, max(nsr or [0])) + 10
            if not nsr or left(a) < need:
                say(f"==> pc {R // 1000}K: SKIP ({'no N fits under max_context' if not nsr else f'needs ~{need:.0f} s, {left(a):.0f} s left'}) WARN")
                res["skipped"].append(R)
                continue
            d = pc_base(a.run_id, R)
            w, wl = one(a, m, tail, d + [ASK_WARM], 1)
            res["warm"].append({"R": R, "req": PB.slim(w), "prompt": strip_t([x for x in wl if x["kind"] == "prompt"][-1:])})
            say(f"  [pc {R // 1000}K warm] {w.get('prompt_tokens')} tokens in {w['dur']:.1f} s {w.get('err') or ''}")
            pt = w.get("prompt_tokens") or R
            for N in nsr:
                if pt + N + 200 > a.max_context:
                    say(f"==> pc {R // 1000}K N{N}: SKIP (the warm prompt has {pt} tokens: no room for {N} more) WARN")
                    continue
                recs = []
                for r in range(a.reps):
                    if left(a) < pc_req_s(a, R, N) + 5:
                        say(f"==> pc {R // 1000}K N{N}: deadline - {r} of {a.reps} reps done WARN")
                        break
                    rq, lines = one(a, m, tail, d + [pc_msg(a.run_id, R, N, r)], 1)
                    rec = pc_record({"R": R, "N": N, "rep": r, "key": f"{R}/{N}/{r}"}, rq, lines)
                    recs.append(rec)
                    say(f"  [pc {R // 1000}K N{N} rep {r}] {'ok' if rec['valid'] else rec['why']}: {rec['reused']} reused + "
                        f"{(rec['prompt'] or {}).get('read')} read in {rec['prompt_ms']} ms; {rec['n_pft']} timing lines, kv stage "
                        f"{rec['kv_stage_ms']} ms (lines {rec['kv_lines'][:8]}), GPU {rec['gpu_ms']} ms"
                        + (f", overlap {[o['pct'] for o in rec['overlap']]}" if rec["overlap"] else ""))
                ok = [x for x in recs if x["valid"]]
                kv = [x["kv_stage_ms"] for x in ok]
                say(f"==> pc {R // 1000}K N{N}: {len(ok)} of {len(recs)} valid, kv stage ms/read p50 {fmt(pct(kv, 50))} "
                    f"(per 512-chunk {fmt(pct(kv, 50) / max(1, -(-N // 512)) if kv else None, 1)}), prompt_ms p50 "
                    f"{fmt(pct([x['prompt_ms'] for x in ok], 50))}, reused {'/'.join(str(x['reused']) for x in recs)}, timing lines "
                    f"{'/'.join(str(x['n_pft']) for x in recs)}"
                    + (f", overlap % p50 {fmt(pct([o['pct'] for x in ok for o in x['overlap']], 50), 1)}"
                       if any(x["overlap"] for x in ok) else ""))
                res["cells"].append({"R": R, "N": N, "recs": recs})
    except KeyboardInterrupt:
        res["partial"] = True
        stop["why"] = "SIGINT"
        say("==> pc: interrupted (SIGINT): partial results kept WARN")
    except Exception as e:  # noqa: BLE001
        res["partial"] = True
        stop["why"] = f"{type(e).__name__}: {e}"
        say(f"==> pc: error {stop['why']}: partial results kept FAIL")
    finally:
        tail.close()
        res["startup_tail"] = [x["tail"] for x in tail.kinds("tail_startup")]
        res["t_end"] = time.time()
        res["stop"] = stop["why"]
        Path(out).write_text(json.dumps(res, indent=1))
    say(f"==> pc: done{' (partial)' if res['partial'] else ''}: {len(res['cells'])} cells, "
        f"{sum(len(c['recs']) for c in res['cells'])} reads INFO")
    return 0


def speed(a, out):
    m = PB.model_of(a)
    rows = []
    for i in range(a.speed_reps):
        key = f"speed/{a.label}/{time.time_ns()}/{i}"
        text = f"speed sanity {key}: " + PB.rng_words(key, int(a.speed_tokens / 1.09))
        r = PB.request(a.url, body(m, [{"role": "user", "content": text + "\nAnswer with one word."}], 1), 300)
        if r.get("err") or not r.get("prompt_tokens"):
            say(f"==> speed: ERROR rep {i}: {r.get('err')} FAIL")
            Path(out).write_text(json.dumps({"label": a.label, "error": r.get("err"), "rows": rows}, indent=1))
            return 1
        rows.append({"tokens": r["prompt_tokens"], "wall_s": round(r["dur"], 3), "tok_s": round(r["prompt_tokens"] / r["dur"], 1)})
        time.sleep(1.0)
    med = statistics.median(x["tok_s"] for x in rows)
    Path(out).write_text(json.dumps({"label": a.label, "median_tok_s": med, "rows": rows}, indent=1))
    say(f"==> speed: {med:.0f} tok/s median of {len(rows)} cold reads ({'; '.join('%d tok in %.2f s' % (x['tokens'], x['wall_s']) for x in rows)}) INFO")
    return 0


def plan(a, cmd):
    rs, ns = ints(a.rs), ints(a.ns)
    if cmd == "pb":
        say(f"  [pb] P-B ping-pong: R {', '.join(f'{x // 1000}K' for x in rs)} x N {', '.join(map(str, ns))} x {a.reps} reps "
            f"(users {USERS[:a.users]} alternating), per R {a.users} cold warm-ups of D(u,R); each request = D + fixed answer "
            f"({a.answer_words} words, unique per rep) + tool message ~N + header, max_tokens {a.max_tokens}, temp 0, pause "
            f"{a.pause} s; ~{est(a, 'pb')} s" + ("; probe: first R >= 12k cell, 2 requests need a cut + 2 batched parts, else exit 3" if a.probe else ""))
    else:
        say(f"  [pc] P-C warm reads: R {', '.join(f'{x // 1000}K' for x in rs)} x N {', '.join(map(str, ns))} x {a.reps} reps "
            f"(max_tokens 1, p0 = R; R + N + 600 <= {a.max_context}), one cold warm-up per R; ~{est(a, 'pc')} s")
    say(f"  [{cmd}] engine log tail {a.engine_log or '-'}; url {a.url}")


# ---- self-test --------------------------------------------------------------------------------------------------------
def self_test():
    bad = []

    def chk(c, msg):
        say(f"  {'PASS' if c else 'FAIL'}: {msg}")
        if not c:
            bad.append(msg)

    p = parse_line("strata trace: read 4086 tokens (batched) in 754.9 ms")
    chk(p and p["kind"] == "read" and p["tokens"] == 4086 and p["how"] == "batched" and p["ms"] == 754.9, "trace read line (batched)")
    p = parse_line("strata trace: read 2 tokens (windows) in 17.7 ms")
    chk(p and p["how"] == "windows" and p["tokens"] == 2, "trace read line (windows)")
    p = parse_line("strata serve: message boundary checkpoint: 11159 tokens, 4086 tail")
    chk(p and p["kind"] == "cut" and p["at"] == 11159 and p["tail"] == 4086, "message boundary line")
    p = parse_line("strata trace: checkpoint at 11159: sync 0.0 ms, save 19.4 ms (4 stage(s) at once, each 18.1 19.4 18.1 15.6 ms, new vectors)")
    chk(p and p["kind"] == "ckpt" and p["at"] == 11159 and p["save_ms"] == 19.4, "checkpoint trace line")
    p = parse_line("strata serve: prompt 15252 tokens = 11157 reused + 4095 read in 887 ms (4619.2 tok/s), 1 generated in 29 ms (34.0 tok/s), drafts accepted 0 of 0, 2 checkpoints")
    chk(p and p["kind"] == "prompt" and p["reused"] == 11157 and p["read_ms"] == 887 and p["checkpoints"] == 2, "prompt line")
    p = parse_line("strata serve: prompt 9000 tokens = 100 reused + 300 of 8900 read in 50 ms (1.0 tok/s), 1 generated in 29 ms (34.0 tok/s), drafts accepted 0 of 0, 3 checkpoints (cancelled)")
    chk(p and p["read"] == 300 and p["read_ms"] == 50, "prompt line, 'X of Y read' form")
    p = parse_line("strata serve: prompt MMQ reads resident experts in place (STRATA_MMQ_DIRECT=1): 48 of 48 layers")
    chk(p and p["kind"] == "mmq" and p["inplace"] == 48, "MMQ line is not a prompt line")
    pf = ("strata prefill timing: 293 tokens, GPU timeline 290 ms, wall 291 ms, host staging 0 ms: embed+steps 0 (0.0%) "
          "hc read 114 (39.4%) gdn 130 (45.0%) qsa proj 4 (1.4%) qsa select 3 (1.0%) kv stage 71 (2.0%) "
          "hc read: down+silu 2 (0.1%) qsa: norm/rope/kv append/q prep 1 (0.3%) gdn out proj 4 (1.3%)")
    p = parse_line(pf)
    chk(p and p["kind"] == "pft" and p["tokens"] == 293 and p["gpu_ms"] == 290 and p["phases"].get("kv stage") == 71
        and p["phases"].get("hc read") == 114 and p["phases"].get("hc read: down+silu") == 2
        and p["phases"].get("qsa: norm/rope/kv append/q prep") == 1 and p["phases"].get("gdn out proj") == 4, "prefill timing line (phases)")
    p = parse_line("strata prefill timing: host: chunk setup (PLE rows, the expert stream plan) 3 ms, waiting for each chunk 7 ms, after each chunk (the draft layer, progress) 1 ms, PLE 2 ms")
    chk(p and p["kind"] == "pfh" and p["sync_ms"] == 7 and p["ple_ms"] == 2, "prefill timing host line")
    p = parse_line("strata prefill: selection overlap at 131072: 16-query tiles read 37.5% of the cells one query at a time does")
    chk(p and p["kind"] == "overlap" and p["p0"] == 131072 and p["pct"] == 37.5, "selection overlap line")
    p = parse_line("strata serve: STRATA_MSG_CKPT_TAIL=8192: a prompt read also checkpoints in front of a last message of up to 8192 tokens (a prefix of 8192 or more)")
    chk(p and p["kind"] == "tail_startup" and p["tail"] == 8192, "MSG_CKPT_TAIL startup line")
    p = parse_line("strata batch: slot 3 gave back 65536 tokens of this conversation (its turn checkpoint) in 120.5 ms path=direct-ckpt copy_ms=80.1")
    chk(p and p["kind"] == "gb" and p["cls"] == "turn" and p["path"] == "direct-ckpt", "give-back line")
    chk(parse_line("strata KV prefetch: 3 layer prefixes, single existing staging pool")["layers"] == 3, "KV prefetch line")
    chk(parse_line("strata serve: KV streaming: 96.74% of 271122 block reads hit VRAM") is None, "other lines ignored")
    # a real traced log (2026-12, engine-gap.log): every pft / read / cut line of the file parses
    G = HERE.parent / "results" / "engine-gap.log"
    if G.exists():
        txt = G.read_text(errors="replace").splitlines()
        n_r = sum(1 for s in txt if "strata trace: read " in s)
        n_c = sum(1 for s in txt if "message boundary checkpoint:" in s)
        pr = [parse_line(s) for s in txt if "strata trace: read " in s or "message boundary checkpoint:" in s]
        chk(n_r > 0 and n_c > 0 and all(x is not None for x in pr), f"real engine-gap.log: {n_r} read + {n_c} cut lines parse")
    G = HERE.parent / "results" / "reads" / "engine-pf_NU.log"
    if G.exists():
        ls = [s for s in G.read_text(errors="replace").splitlines() if s.startswith("strata prefill timing: ") and "GPU timeline" in s]
        ps = [parse_line(s) for s in ls]
        chk(ls and all(x and x["kind"] == "pft" and "kv stage" in x["phases"] and len(x["phases"]) >= 10 for x in ps),
            f"real engine-pf_NU.log: {len(ls)} prefill timing lines parse with their phases")
    # attribution: one P-B request window with 3 parts, a cut, 2 checkpoints, a give-back and the prompt line
    t = LogTail(None)
    t.feed(b"strata serve: prompt 999 tokens = 0 reused + 999 read in 5 ms (1.0 tok/s), 1 generated in 1 ms (1.0 tok/s), drafts accepted 0 of 0, 1 checkpoints\n", 99.0)
    t.feed(b"strata batch: slot 4 gave back 12100 tokens of this conversation (its turn checkpoint) in 90.0 ms path=direct-ckpt copy_ms=70.0\n", 100.1)
    t.feed(b"strata trace: read 241 tokens (batched) in 60.1 ms\nstrata trace: checkpoint at 12341: sync 0.0 ms, save 19.0 ms (x)\n"
           b"strata serve: message boundary checkpoint: 12341 tokens, 905 tail\n", 100.3)
    t.feed(b"strata trace: read 905 tokens (batched) in 150.2 ms\nstrata trace: read 0 tokens (windows) in 0.0 ms\n"
           b"strata trace: read 6 tokens (windows) in 25.0 ms\n", 100.6)
    t.feed(b"strata serve: prompt 13252 tokens = 12100 reused + 1152 read in 340 ms (3388.2 tok/s), 32 generated in 300 ms (106.7 tok/s), drafts accepted 20 of 30, 4 checkpoints\n", 101.2)
    r = {"t_send": 100.0, "t_first": 100.7, "t_end": 101.1, "err": None, "ttft": 0.7, "sha": "x", "completion_tokens": 32}
    rec = pb_record({"R": 12000, "N": 900, "rep": 0, "user": "A", "key": "12000/900/0"}, r, t.since(r["t_send"] - LO, 102.0))
    chk(rec["valid"] and rec["batched"] == 2 and rec["windows"] == 1 and rec["cut"] == {"at": 12341, "tail": 905}
        and rec["reused"] == 12100 and rec["prompt_ms"] == 340 and len(rec["ckpts"]) == 1 and rec["gb"][0]["path"] == "direct-ckpt",
        "P-B attribution: 2 batched + 1 window part (a 0-token part dropped), the cut, reused, prompt_ms, give-back")
    chk(rec["msg_ckpt"] == {"at": 12341, "sync_ms": 0.0, "save_ms": 19.0, "ms": 19.0},
        "P-B message checkpoint (round 4, D1): the checkpoint line whose 'at' equals the cut's -> sync + save 19.0 ms")
    t.feed(b"strata trace: checkpoint at 13252: sync 1.5 ms, save 30.0 ms (4 stage(s))\n", 101.0)
    rec3 = pb_record({"key": "y"}, r, t.since(r["t_send"] - LO, 102.0))
    chk(rec3["msg_ckpt"]["ms"] == 19.0 and len(rec3["ckpts"]) == 2, "P-B message checkpoint: a turn checkpoint at another 'at' is not taken")
    lines_nock = [x for x in t.since(r["t_send"] - LO, 102.0) if not (x["kind"] == "ckpt" and x["at"] == 12341)]
    chk(pb_record({"key": "z"}, r, lines_nock)["msg_ckpt"] is None, "P-B message checkpoint: cut without its checkpoint line -> None")
    rec2 = pb_record({"key": "x"}, r, t.since(98.0, 102.0))
    chk(not rec2["valid"] and "2 prompt lines" in rec2["why"], "two prompt lines in one window -> invalid")
    # P-C attribution: 4 stage lines summed
    t = LogTail(None)
    for k in range(4):
        t.feed((f"strata prefill timing: 516 tokens, GPU timeline 100 ms, wall 101 ms, host staging 0 ms: gdn 50 (50.0%) "
                f"kv stage {10 + k} (10.0%) qsa attn 5 (5.0%)\n").encode(), 200.2 + k * 0.01)
        t.feed(b"strata KV prefetch: 3 layer prefixes, single existing staging pool\n", 200.21 + k * 0.01)
    t.feed(b"strata serve: prompt 128600 tokens = 128080 reused + 520 read in 410 ms (1268.3 tok/s), 1 generated in 20 ms (50.0 tok/s), drafts accepted 0 of 0, 3 checkpoints\n", 200.5)
    r = {"t_send": 200.0, "t_first": 200.4, "t_end": 200.45, "err": None}
    rec = pc_record({"R": 128000, "N": 512, "rep": 0, "key": "k"}, r, t.since(199.95, 201.0))
    chk(rec["valid"] and rec["n_pft"] == 4 and rec["kv_stage_ms"] == 46 and rec["kv_stage_max_line"] == 13 and rec["gpu_ms"] == 400
        and rec["phases"]["gdn"] == 200 and rec["reused"] == 128080 and len(rec["prefetch"]) == 4, "P-C attribution: 4 timing lines summed per read")
    chk(check_url("http://127.0.0.1:8090") and check_url("http://10.0.0.1:8091") and not check_url("http://127.0.0.1:8091"),
        "url check: 8090 and other hosts refused, 127.0.0.1:8091 allowed")
    # prompts: sibling forks of one base, unique answers per rep, same across arms, answer > SHORT_READ tokens
    b = pb_base("st", "A", 12000)
    m0, m1 = pb_msgs("st", "A", 12000, 900, 0, 220, b), pb_msgs("st", "A", 12000, 900, 2, 220, b)
    chk(m0[:len(b)] == b and m1[:len(b)] == b and m0[-2]["role"] == "assistant" and m0[-1]["role"] == "user",
        "a P-B request = D(u,R) + assistant answer + user tool message (a sibling fork of D)")
    chk(m0[-2]["content"].split()[:3] != m1[-2]["content"].split()[:3] and m0[-1]["content"] != m1[-1]["content"],
        "answers / tool messages differ per rep from their first words (no rep resumes from another's checkpoint)")
    chk(pb_msgs("st", "A", 12000, 900, 0, 220) == m0, "the same prompts for the same run id (every arm)")
    chk(pb_answer("st", "A", 5000, 150, 0, 220)["content"] != pb_answer("st", "A", 5000, 400, 0, 220)["content"],
        "answer keyed by N too (cells never share a fork)")
    chk(220 * 1.0 > SHORT_READ * 2, "the answer (220 words, ~240 tokens) is far above short_read 64: its part is batched")
    nw = len(pb_tool("st", "A", 12000, 2000, 0)["content"].split())
    chk(1700 < nw * 1.09 < 2100, f"tool message ~N tokens (N 2000: {nw} words ~{nw * 1.09:.0f} tokens)")
    est5k = sum(len(x["content"].split()) for x in pb_base("st", "A", 5000)) * 1.09 + 240
    chk(est5k < MSG_MIN_PREFIX - 1500, f"R=5k control: the tool message starts at ~{est5k:.0f} < 8192 tokens: no cut (every N)")
    est12 = sum(len(x["content"].split()) for x in pb_base("st", "A", 12000)) * 1.09
    chk(est12 > MSG_MIN_PREFIX + 2000, f"R=12k: the tool message starts at ~{est12:.0f} >= 8192 tokens: cut with MSG_CKPT_TAIL")
    w250 = sum(len(x["content"].split()) for x in pc_base("st", 250000)) * 1.09
    chk(w250 + 2048 + 600 < MAX_CONTEXT, f"P-C 250K + N 2048 fits under max_context ({w250:.0f} + 2048 + 600 < {MAX_CONTEXT})")
    chk(pc_msg("st", 128000, 512, 0)["content"] != pc_msg("st", 128000, 512, 1)["content"], "P-C reads differ per rep")
    ns = argparse.Namespace(rs="5000,12000,32000,64000,128000", ns="150,400,900,2000,5000", reps=5, users=2, max_tokens=32,
                            pause=1.0, max_context=MAX_CONTEXT, deadline=None)
    e = est(ns, "pb")
    chk(360 < e < 900, f"P-B estimate (full grid) {e} s within 6-15 min")
    nc = argparse.Namespace(rs="32000,64000,128000,250000", ns="256,512,2048", reps=3, users=1, max_tokens=1, pause=1.0,
                            max_context=MAX_CONTEXT, deadline=None)
    e = est(nc, "pc")
    chk(150 < e < 500, f"P-C estimate (full grid) {e} s within 2.5-8 min")
    nc2 = argparse.Namespace(**dict(vars(nc), rs="262000"))
    chk(est(nc2, "pc") == 10 + int(pc_warm_s(nc2, 262000)), "P-C: an R with no N under max_context gets no reads")
    say(f"==> diag_bench self-test: {'PASS' if not bad else 'FAIL (' + '; '.join(bad) + ')'}")
    return 0 if not bad else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", choices=("pb", "pc", "speed"))
    ap.add_argument("--url", default="http://127.0.0.1:8091")
    ap.add_argument("--model", default=None)
    ap.add_argument("--run-id", default="diag")
    ap.add_argument("--label", default="arm")
    ap.add_argument("--engine-log", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--rs", default=None, help="contexts R (pb default 5000,12000,32000,64000,128000; pc 32000,64000,128000,250000)")
    ap.add_argument("--ns", default=None, help="new tokens N (pb default 150,400,900,2000,5000; pc 256,512,2048)")
    ap.add_argument("--reps", type=int, default=None, help="reps per cell (pb default 5, pc 3)")
    ap.add_argument("--users", type=int, default=2)
    ap.add_argument("--max-tokens", type=int, default=32)
    ap.add_argument("--answer-words", type=int, default=220)
    ap.add_argument("--pause", type=float, default=1.0)
    ap.add_argument("--max-context", type=int, default=MAX_CONTEXT)
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--deadline", type=float, default=None)
    ap.add_argument("--speed-tokens", type=int, default=14000)
    ap.add_argument("--speed-reps", type=int, default=2)
    ap.add_argument("--estimate", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    dflt = {"pb": ("5000,12000,32000,64000,128000", "150,400,900,2000,5000", 5),
            "pc": ("32000,64000,128000,250000", "256,512,2048", 3)}.get(a.cmd, ("0", "0", 0))
    a.rs = a.rs or dflt[0]
    a.ns = a.ns or dflt[1]
    a.reps = dflt[2] if a.reps is None else a.reps
    try:
        rs, ns = ints(a.rs), ints(a.ns)
        if a.cmd in ("pb", "pc"):
            assert rs and ns and all(x >= 1000 for x in rs) and all(x >= 1 for x in ns) and a.reps >= 1
            assert a.pause >= 0.5 and 1 <= a.users <= len(USERS) and 1 <= a.max_tokens <= 256 and a.answer_words >= 80
            if a.cmd == "pb":
                assert all(R + N + 2 * a.answer_words + 600 <= a.max_context for R in rs for N in ns)
    except (ValueError, AssertionError):
        say("bad parameters: R >= 1000, N >= 1, reps >= 1, pause >= 0.5, users 1-2, max-tokens 1-256, answer-words >= 80, "
            "pb: every R + N + answer fits under --max-context")
        return 2
    if a.estimate:
        if a.cmd not in ("pb", "pc"):
            say("--estimate needs pb or pc")
            return 2
        print(est(a, a.cmd))
        return 0
    why = check_url(a.url)
    if why:
        say(why)
        return 2
    if a.dry_run:
        if a.cmd in ("pb", "pc"):
            plan(a, a.cmd)
        return 0
    if not a.cmd or not a.out:
        say("pb / pc / speed need --out")
        return 2
    return {"pb": run_pb, "pc": run_pc, "speed": speed}[a.cmd](a, a.out)


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""l7_cold_bench.py - the L7 target cell of the l7 window (window-l7.sh, README-l7.md; pre-registered 2026-12-05 before
any data of that window).  L7 = STRATA_CHECKS_FREE_DEFER=1: the main checkpoints a request drops and the pool does not
keep are destroyed on a bounded background thread instead of on the serve thread.  The case it targets (Codex-Astra
#23676): a COLD read (resume 0) right after a long conversation that left many main checkpoints - the engine drops them
all inside that read's prompt time (generate.cpp: r0 is taken before the off_path drop and session_zero).

The cell (keyed by --run-id: the same prompts in every arm; greedy, thinking off, solo):
  setup   D = convo(<run-id>/l7many/<size>, size) + a one-word ask, read cold (max_tokens --tokens): the long conversation
          (a 128K read leaves 12 main checkpoints: --prompt-cache 12, --prompt-cache-every 8192)
  per rep r = 0 .. --reps (r = 0 is the PRIMING rep: identity only, never in a timed class):
    A_r   D + a new user turn r: the engine restores D from its parked image (the checkpoints come back with it,
          generate.cpp 'checks = std::move(incoming->checkpoints)'); A_r's prompt line reports the main checkpoints
    X_r   a never-seen cold read of ~--x-tokens tokens (resume 0): 'cold after many checkpoints' (the L7 target).  Its
          arrival parks A_r's conversation (the park line: capture=async|slot|sync, capture_ms, wait_ms); the L7 binary
          logs 'checkpoint drop: where=cold main_before=N ... serve_ms= zero_ms= ...' inside the read
    Y_r   another never-seen cold read right after X_r: 'cold after <= 1 checkpoint' (the control).  X_r (< 1024 tokens,
          below --conversation-cache-min-tokens) is not parked
  a rep is VALID for the many cell when A_r and X_r ran without error with text, A_r's prompt line reports >= MANY_MIN (9)
  checkpoints, and X_r has its OWN complete engine prompt line (exactly one prompt line in its window whose prompt count
  equals usage.prompt_tokens, reused 0, read X_MIN..X_MAX); VALID for the control when X_r and Y_r ran without error with
  text, X_r's prompt line reports <= CTL_MAX (1) checkpoint, and Y_r has its own complete prompt line (as X_r's).
  Amended before any data, 2026-12-05 (Codex-Astra #23698), the target cell attribution, by the arm (judge(rec, mode),
  mode_of(label)): on the l7 binary (L7OFF / L7ON / L7OFF2 / L7ON2) X_r also needs EXACTLY ONE associated 'checkpoint drop:
  where=cold ... site=offpath' line - logged between A_r's end and X_r's own prompt line - with main_before >= MANY_MIN and
  dropped >= MANY_MIN, and with the switch on (L7ON / L7ON2) deferred >= 1; Y_r exactly one such line (between X_r's end and
  Y_r's prompt line) with main_before <= CTL_MAX.  Else the rep is invalid for that cell.  Production's binary (BASE /
  BASE2) logs no drop line: there A_r's checkpoint count is the only proxy for 'many'.
Recorded per request: the HTTP record (TTFT, sha256 of reasoning + content, tokens), its engine prompt line (read_ms,
checkpoints), and in its window (its send - 0.05 s .. the next request's send) the 'checkpoint drop' / 'checkpoint free
drain' / 'checkpoint free queue full' lines and the park lines.
Refuses any URL but 127.0.0.1:8091 (exit 2).  Imports l6s_giveback_bench.py (unchanged) for its request / parser /
log-tail helpers.
  run       --url --run-id --label --engine-log --out [--deadline] [--size 128000 --reps 5 --x-tokens 900 --tokens 8
            --pause 1.5 --hold 0.8]
  --estimate / --dry-run / --self-test
Output: --out JSON (ck.json) + '==> ' lines.
"""
import argparse, importlib.util, json, re, signal, statistics, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("l6s_giveback_bench", HERE / "l6s_giveback_bench.py")
GB = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(GB)
PB = GB.PB

# ---- pre-registered (README-l7.md, 2026-12-05, before any data) - do not change after data --------------------------------
MANY_MIN = 9                     # A_r's prompt line: >= 9 main checkpoints ('cold after many checkpoints')
CTL_MAX = 1                      # X_r's prompt line: <= 1 checkpoint ('cold after <= 1 checkpoint', the control)
X_MIN, X_MAX = 500, 1500         # X_r / Y_r: never-seen cold reads of 500-1500 tokens
WORDS_PER_TOK = 1.09             # rng_words: ~1.09 tokens per word (SIB_C_WORDS 1380 -> ~1500 tokens)
LO = GB.LO

DROP_RE = re.compile(r"strata serve: checkpoint drop: where=(cold|giveback|other) main_before=(\d+) dropped=(\d+) pooled=(\d+) "
                     r"deferred=(\d+) sync_freed=(\d+) serve_ms=(\d+\.\d+) zero_ms=(\d+\.\d+) queue=(\d+) site=([a-z_]+)\s*$")
DRAIN_RE = re.compile(r"strata serve: checkpoint free drain: site=([a-z_]+) items=(\d+) mib=(\d+) ms=(\d+\.\d+)\s*$")
QFULL_RE = re.compile(r"strata serve: checkpoint free queue full: site=([a-z_]+) sync_freed=(\d+) queue=(\d+) queue_mib=(\d+)\s*$")
DEFER_STARTUP_RE = re.compile(r"strata batch: STRATA_CHECKS_FREE_DEFER=1 \(a dropped checkpoint the pool does not keep is freed on "
                              r"a background thread; queue cap (\d+) checkpoints / (\d+) MiB, a full queue frees synchronously; "
                              r"RAM-floor decisions drain it first\)")
PARKX_RE = re.compile(r"strata serve: conversation cache: (parked|skipped) (\d+) tokens.*? in ([\d.]+) ms;")
CAPTURE_RE = re.compile(r"capture=(async|slot \d+) capture_ms=([\d.]+) wait_ms=([\d.]+)")
DROP_KEYS = ("where", "main_before", "dropped", "pooled", "deferred", "sync_freed", "serve_ms", "zero_ms", "queue", "site")
L7_ANY = ("strata serve: checkpoint drop:", "strata serve: checkpoint free drain:", "strata serve: checkpoint free queue full:")
MODES = ("on", "off", "base")    # judge(): the l7 binary with the switch on / off, production's binary (no drop line)


def mode_of(label):
    """the arm name -> 'on' (L7ON, L7ON2, VL7ON), 'off' (L7OFF, L7OFF2), 'base' (BASE, BASE2, HBASE), else None (no drop rule)"""
    lb = str(label or "")
    if lb in ("L7ON", "L7ON2", "VL7ON"):
        return "on"
    if lb in ("L7OFF", "L7OFF2"):
        return "off"
    if lb in ("BASE", "BASE2", "HBASE"):
        return "base"
    return None


def say(m):
    print(m, flush=True)


def parse_drop(s):
    m = DROP_RE.search(s)
    if not m:
        return None
    v = [m.group(1)] + [int(m.group(i)) for i in range(2, 7)] + [float(m.group(7)), float(m.group(8)), int(m.group(9)), m.group(10)]
    return dict(zip(DROP_KEYS, v))


def parse_drain(s):
    m = DRAIN_RE.search(s)
    return None if not m else {"site": m.group(1), "items": int(m.group(2)), "mib": int(m.group(3)), "ms": float(m.group(4))}


def parse_qfull(s):
    m = QFULL_RE.search(s)
    return None if not m else {"site": m.group(1), "sync_freed": int(m.group(2)), "queue": int(m.group(3)), "queue_mib": int(m.group(4))}


def parse_park(s):
    """a park line (any of the engine's three variants) -> {stored, tokens, ms, capture: async|slot|sync, slot, capture_ms, wait_ms}"""
    m = PARKX_RE.search(s)
    if not m:
        return None
    c = CAPTURE_RE.search(s)
    cap = "sync" if not c else ("async" if c.group(1) == "async" else "slot")
    return {"stored": m.group(1) == "parked", "tokens": int(m.group(2)), "ms": float(m.group(3)), "capture": cap,
            "slot": int(c.group(1).split()[1]) if c and cap == "slot" else None,
            "capture_ms": float(c.group(2)) if c else None, "wait_ms": float(c.group(3)) if c else None}


def parse_any(s):
    """one engine line -> dict (kind + fields) or None: the L7 lines and the park line here, else the gb bench's parser"""
    if "checkpoint drop:" in s:
        x = parse_drop(s)
        return dict(x, kind="drop") if x else {"kind": "drop_bad", "text": s.strip()[-200:]}
    if "checkpoint free drain:" in s:
        x = parse_drain(s)
        return dict(x, kind="drain") if x else {"kind": "drain_bad", "text": s.strip()[-200:]}
    if "checkpoint free queue full:" in s:
        x = parse_qfull(s)
        return dict(x, kind="qfull") if x else {"kind": "qfull_bad", "text": s.strip()[-200:]}
    if "conversation cache: parked" in s or "conversation cache: skipped" in s:
        x = parse_park(s)
        if x:
            return dict(x, kind="parkx")
    if any(k in s for k in GB.KEEP):
        return GB.parse_line(s)
    return None


class Tail(GB.LogTail):
    """the gb bench's log tail (unchanged), parsing with parse_any (the L7 lines and the full park line too)"""

    def feed(self, data, t):
        self.buf += data
        *done, self.buf = self.buf.split(b"\n")
        with self.lock:
            for raw in done:
                p = parse_any(raw.decode(errors="replace"))
                if p:
                    p["t"] = t
                    self.lines.append(p)


# ---- prompts (keyed by --run-id) --------------------------------------------------------------------------------------
def conv_many(run_id, size):
    return PB.convo(f"{run_id}/l7many/{size}", size)


ASK_SETUP = {"role": "user", "content": "Reply with OK."}


def q_many(r):
    return {"role": "user", "content": f"(many round {r}) Name the first word of the list above, and nothing else."}


def msg_cold(run_id, which, r, x_tokens):
    """X_r (which 'x') / Y_r (which 'y'): never-seen synthetic text of ~x_tokens tokens, its own key per (which, rep)"""
    k = f"{run_id}/l7{which}/{r}"
    return [{"role": "user", "content": f"[{k}] " + PB.rng_words(k, max(1, int(x_tokens / WORDS_PER_TOK)))
             + " Summarize the words above in one sentence."}]


def body(model, messages, max_tokens):
    return GB.body(model, messages, max_tokens, False)


# ---- time model ---------------------------------------------------------------------------------------------------------
def setup_s(a):
    return 4.0 + a.size / 6000.0 + a.pause


def rep_s(a):
    """A_r (restore + a short read + --tokens) + X_r + Y_r (cold ~x-tokens + --tokens) + 3 pauses"""
    return 3 * a.pause + (1.0 + 0.015 * a.size / 1000.0 + a.tokens / 110.0) + 2 * (1.0 + a.x_tokens / 5000.0 + a.tokens / 110.0)


def est(a):
    return int(setup_s(a) + (a.reps + 1) * rep_s(a) + 10)


def left(a):
    return float("inf") if not a.deadline else a.deadline - time.time()


# ---- one request and its lines ------------------------------------------------------------------------------------------
def strip(x):
    return {k: v for k, v in x.items() if k not in ("t", "kind")}


def item(r, lines, seg=None):
    """one request's record: HTTP, its prompt line, its L7 / park lines.  Amended before any data, 2026-12-05 (Codex-Astra
    #23698): 'prompt_own' = the prompt lines in its window whose prompt count equals usage.prompt_tokens (the request's OWN
    line; prompt_line = that line when there is exactly one, else the last prompt line, for the record only); 'assoc_drop' =
    the 'checkpoint drop: where=cold ... site=offpath' lines in `seg` (the lines from the previous request's end on) BEFORE
    the request's own prompt line - the drop this cold read did."""
    pr = [x for x in lines if x["kind"] == "prompt"]
    up = r.get("prompt_tokens")
    own = [x for x in pr if up is not None and x.get("prompt") == up]
    why = []
    if r.get("err"):
        why.append(f"error {r['err']}")
    if not r.get("t_first"):
        why.append("no text")
    assoc = None
    if seg is not None:
        assoc, k = [], None
        for i, x in enumerate(seg):
            if x["kind"] == "prompt" and up is not None and x.get("prompt") == up and x["t"] >= r["t_send"] - LO:
                k = i
                break
        for x in (seg if k is None else seg[:k]):
            if x["kind"] == "drop" and x.get("where") == "cold" and x.get("site") == "offpath":
                assoc.append(strip(x))
    pl = own[0] if len(own) == 1 else (pr[-1] if pr else None)
    return {"ok": not why, "why": "; ".join(why), "req": PB.slim(r), "ttft_s": None if r.get("ttft") is None else round(r["ttft"], 4),
            "sha": r.get("sha"), "completion_tokens": r.get("completion_tokens"), "usage_prompt": up,
            "prompt_line": strip(pl) if pl else None, "prompt_n": len(pr), "prompt_own_n": len(own),
            "assoc_drop": assoc,
            "drop": [strip(x) for x in lines if x["kind"] == "drop"],
            "drain": [strip(x) for x in lines if x["kind"] == "drain"],
            "qfull": [strip(x) for x in lines if x["kind"] == "qfull"],
            "bad": [x.get("text") for x in lines if x["kind"].endswith("_bad")],
            "park": [strip(x) for x in lines if x["kind"] == "parkx"]}


def one(a, m, tail, msgs, seg_t0=None):
    """one solo request; its lines from its send - LO until after the pause (the next request's send); with seg_t0 (the
    previous request's end) also the lines from seg_t0 on, for the drop line this request's read did"""
    r = PB.request(a.url, body(m, msgs, a.tokens), 900)
    time.sleep(max(a.pause, a.hold))
    now = time.time()
    return item(r, tail.since(r["t_send"] - LO, now), None if seg_t0 is None else tail.since(seg_t0, now))


def t_end_of(it):
    return ((it or {}).get("req") or {}).get("t_end")


def cold_ok(x):
    """X_r / Y_r: its own complete prompt line (exactly one prompt line with prompt = usage.prompt_tokens), a cold read
    (reused 0) of X_MIN..X_MAX read tokens -> list of reasons it is not"""
    p = x.get("prompt_line")
    if not x.get("ok"):
        return [x.get("why") or "failed"]
    if x.get("prompt_own_n") != 1:
        return [f"{x.get('prompt_own_n')} prompt lines with usage.prompt_tokens {x.get('usage_prompt')} (want exactly 1: its own line)"]
    if not p:
        return ["no prompt line"]
    w = []
    if p.get("reused") != 0:
        w.append(f"reused {p.get('reused')} (not cold)")
    if not X_MIN <= (p.get("read") or 0) <= X_MAX:
        w.append(f"{p.get('read')} read tokens (want {X_MIN}-{X_MAX})")
    return w


def drop_ok(x, many, mode):
    """the associated where=cold site=offpath drop line(s) of X_r (many) / Y_r (control) on the l7 binary -> reasons not"""
    if mode not in ("on", "off"):
        return []
    d = x.get("assoc_drop")
    if d is None:
        return ["no drop segment recorded"]
    if len(d) != 1:
        return [f"{len(d)} associated 'checkpoint drop: where=cold ... site=offpath' lines (want exactly 1)"]
    d = d[0]
    w = []
    if many:
        if d["main_before"] < MANY_MIN or d["dropped"] < MANY_MIN:
            w.append(f"drop line main_before {d['main_before']} / dropped {d['dropped']} (want >= {MANY_MIN} each)")
        if mode == "on" and d["deferred"] < 1:
            w.append(f"drop line deferred {d['deferred']} with the switch on (want >= 1)")
    elif d["main_before"] > CTL_MAX:
        w.append(f"drop line main_before {d['main_before']} (want <= {CTL_MAX})")
    return w


def judge(rec, mode=None):
    """the rep's validity for the many cell (A + X) and the control (X + Y); mode (mode_of(the arm)): 'on' / 'off' add the
    drop-line attribution (amended before any data, 2026-12-05, Codex-Astra #23698), 'base' / None do not"""
    a_, x_, y_ = rec.get("a") or {}, rec.get("x") or {}, rec.get("y") or {}
    wm, wc = [], []
    if not a_.get("ok"):
        wm.append(f"A: {a_.get('why') or 'not run'}")
    elif not a_.get("prompt_line"):
        wm.append("A: no prompt line")
    elif (a_["prompt_line"].get("checkpoints") or 0) < MANY_MIN:
        wm.append(f"A's prompt line reports {a_['prompt_line'].get('checkpoints')} checkpoints (want >= {MANY_MIN})")
    if x_:
        cx = cold_ok(x_)
        wm += [f"X: {w}" for w in cx]
        if not cx:
            wm += [f"X: {w}" for w in drop_ok(x_, True, mode)]
    else:
        wm.append("X: not run")
    if not x_:
        wc.append("X: not run")
    elif not x_.get("ok"):
        wc.append(f"X: {x_.get('why')}")
    elif not x_.get("prompt_line"):
        wc.append("X: no prompt line")
    elif (x_["prompt_line"].get("checkpoints") or 0) > CTL_MAX:
        wc.append(f"X's prompt line reports {x_['prompt_line'].get('checkpoints')} checkpoints (want <= {CTL_MAX})")
    if y_:
        cy = cold_ok(y_)
        wc += [f"Y: {w}" for w in cy]
        if not cy:
            wc += [f"Y: {w}" for w in drop_ok(y_, False, mode)]
    else:
        wc.append("Y: not run")
    rec["many_valid"], rec["many_why"] = not wm, "; ".join(wm)
    rec["ctl_valid"], rec["ctl_why"] = not wc, "; ".join(wc)
    rec["mode"] = mode
    return rec


def x_info(rec):
    """per X rep (INFO): its associated drop line's deferred / pooled / sync_freed / serve_ms / zero_ms and its park line(s)'
    capture / wait_ms / capture_ms"""
    x = rec.get("x") or {}
    d = (x.get("assoc_drop") or [None])[0] if len(x.get("assoc_drop") or []) == 1 else None
    pk = x.get("park") or []
    return {"rep": rec.get("rep"), "drop": None if d is None else {k: d[k] for k in ("main_before", "dropped", "pooled", "deferred",
                                                                                     "sync_freed", "serve_ms", "zero_ms")},
            "park": [{k: q.get(k) for k in ("capture", "wait_ms", "capture_ms", "tokens")} for q in pk]}


def p50(v):
    v = [x for x in v if x is not None]
    return statistics.median(v) if v else None


def f(x, d=1):
    return "-" if x is None else f"{x:.{d}f}"


def cell_line(reps, which):
    """'==> ' summary line of the many cell (X after A) or the control (Y after X), counted (non-prime, valid) reps"""
    key, it = ("many_valid", "x") if which == "many" else ("ctl_valid", "y")
    v = [r for r in reps if not r.get("prime") and r.get(key)]
    rm = [r[it]["prompt_line"]["read_ms"] for r in v]
    tt = [r[it]["ttft_s"] * 1000.0 for r in v if r[it].get("ttft_s") is not None]
    dr = [d for r in v for d in (r[it].get("assoc_drop") or [])]
    pk = [p for r in v for p in r[it].get("park", [])]
    lbl = "cold after many checkpoints (X)" if which == "many" else "cold after <= 1 checkpoint (Y, control)"
    return (f"==> ck {lbl}: {len(v)} valid of {sum(1 for r in reps if not r.get('prime'))} counted reps; read_ms p50 {f(p50(rm), 0)}, "
            f"TTFT p50 {f(p50(tt))} ms; associated drop lines where=cold site=offpath {len(dr)} (main_before p50 {f(p50([d['main_before'] for d in dr]), 0)}, "
            f"deferred p50 {f(p50([d['deferred'] for d in dr]), 0)}, serve_ms p50 {f(p50([d['serve_ms'] for d in dr]), 2)}, zero_ms p50 "
            f"{f(p50([d['zero_ms'] for d in dr]), 2)}); park lines {len(pk)} (wait_ms p50 {f(p50([p['wait_ms'] for p in pk]))}) INFO")


def run(a, out):
    m = PB.model_of(a)
    tail = Tail(a.engine_log).start()
    res = {"kind": "ck", "label": a.label, "mode": mode_of(a.label), "run_id": a.run_id, "args": vars(a), "model": m, "setup": None, "reps": [],
           "partial": False, "t_start": time.time()}

    def on_int(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGINT, on_int)
    rc = 0
    try:
        need = setup_s(a) + 2 * rep_s(a) + 10
        if left(a) < need:
            say(f"==> ck: SKIP (needs ~{need:.0f} s for the setup + the priming rep + 1 rep, {left(a):.0f} s left) WARN")
            res["partial"], res["stop"] = True, "skipped: no time"
            rc = 1
        else:
            d = conv_many(a.run_id, a.size)
            res["setup"] = one(a, m, tail, d + [ASK_SETUP])
            s = res["setup"]
            say(f"==> ck setup: D {a.size // 1000}K cold read: {'ok' if s['ok'] else s['why']}, prompt line "
                f"{(s.get('prompt_line') or {}).get('prompt')} tokens, {(s.get('prompt_line') or {}).get('read_ms')} ms, "
                f"{(s.get('prompt_line') or {}).get('checkpoints')} checkpoints INFO")
            for r in range(a.reps + 1):
                if left(a) < rep_s(a) + 5:
                    res["partial"], res["stop"] = True, "deadline"
                    res["trimmed"] = f"reps {r} of {a.reps + 1}"
                    say(f"==> ck: deadline - stopped before rep {r} of {a.reps} ({res['trimmed']}) WARN")
                    break
                rec = {"rep": r, "prime": r == 0}
                rec["a"] = one(a, m, tail, d + [q_many(r)])
                rec["x"] = one(a, m, tail, msg_cold(a.run_id, "x", r, a.x_tokens), seg_t0=t_end_of(rec["a"]))
                rec["y"] = one(a, m, tail, msg_cold(a.run_id, "y", r, a.x_tokens), seg_t0=t_end_of(rec["x"]))
                judge(rec, mode_of(a.label))
                rec["x_info"] = x_info(rec)
                res["reps"].append(rec)
                x = rec["x"]
                dl = x.get("assoc_drop") or []
                say(f"  ck rep {r}{' (prime)' if r == 0 else ''}: A {(rec['a'].get('prompt_line') or {}).get('checkpoints')} ckpts "
                    f"{(rec['a'].get('prompt_line') or {}).get('read_ms')} ms; X read {(x.get('prompt_line') or {}).get('read_ms')} ms "
                    f"TTFT {f((x.get('ttft_s') or 0) * 1000.0)} ms drop ({len(dl)}) {dl[0] if dl else '-'} park "
                    f"{[(q.get('capture'), q.get('wait_ms')) for q in x.get('park', [])]}; Y read "
                    f"{(rec['y'].get('prompt_line') or {}).get('read_ms')} ms; many {'valid' if rec['many_valid'] else rec['many_why']}; "
                    f"control {'valid' if rec['ctl_valid'] else rec['ctl_why']}")
    except KeyboardInterrupt:
        res["partial"], res["stop"] = True, "interrupted"
        rc = 1
    finally:
        tail.close()
        res["t_end"] = time.time()
        Path(out).write_text(json.dumps(res, indent=1))
    for w in ("many", "control"):
        say(cell_line(res["reps"], w))
    if res.get("partial"):
        say(f"==> ck: partial ({res.get('stop')}) WARN")
    return rc


def plan(a):
    say(f"  [ck] the L7 cell (key {a.run_id}/l7many|l7x|l7y): setup D {a.size // 1000}K cold read (max_tokens {a.tokens}); then "
        f"{a.reps} reps + 1 priming rep of A_r (D + turn r: restored from its parked image, want >= {MANY_MIN} checkpoints) -> X_r "
        f"(cold ~{a.x_tokens} tokens: 'cold after many checkpoints') -> Y_r (cold ~{a.x_tokens} tokens: the control, X_r <= "
        f"{CTL_MAX} checkpoint), --pause {a.pause} s after each; ~{est(a)} s")


# ---- self-test -----------------------------------------------------------------------------------------------------------
def self_test():
    bad = []

    def chk(c, msg):
        print(f"  {'PASS' if c else 'FAIL'}: {msg}")
        if not c:
            bad.append(msg)

    # the engine's format strings (generate.cpp, g3-212-q50-l7 c48fb9eb..b873f022), printf'ed as the engine does
    drop = ("strata serve: checkpoint drop: where=%s main_before=%d dropped=%d pooled=%d deferred=%d sync_freed=%d "
            "serve_ms=%.2f zero_ms=%.2f queue=%d site=%s") % ("cold", 12, 12, 4, 8, 0, 0.31, 2.05, 8, "offpath")
    x = parse_drop(drop)
    chk(x == {"where": "cold", "main_before": 12, "dropped": 12, "pooled": 4, "deferred": 8, "sync_freed": 0, "serve_ms": 0.31,
              "zero_ms": 2.05, "queue": 8, "site": "offpath"}, "parse_drop: every field")
    chk(parse_drop(drop.replace(" site=offpath", "")) is None and parse_drop(drop.replace("where=cold", "where=hot")) is None,
        "parse_drop: a line without site / an unknown where does not parse")
    chk(parse_drain("strata serve: checkpoint free drain: site=slot_park_start items=3 mib=900 ms=12.50")
        == {"site": "slot_park_start", "items": 3, "mib": 900, "ms": 12.5}, "parse_drain")
    chk(parse_qfull("strata serve: checkpoint free queue full: site=offpath sync_freed=2 queue=64 queue_mib=8190")
        == {"site": "offpath", "sync_freed": 2, "queue": 64, "queue_mib": 8190}, "parse_qfull")
    chk(bool(DEFER_STARTUP_RE.search("strata batch: STRATA_CHECKS_FREE_DEFER=1 (a dropped checkpoint the pool does not keep is freed "
                                     "on a background thread; queue cap 64 checkpoints / 8192 MiB, a full queue frees synchronously; "
                                     "RAM-floor decisions drain it first)")), "the startup line")
    pa = parse_park("strata serve: conversation cache: parked 129165 tokens in 1.7 ms; parked=17 bytes=1 evictions=0 snapshot_bytes=1 "
                    "reused_kv_bytes=0 capture=async capture_ms=583.0 wait_ms=12.5")
    ps = parse_park("strata serve: conversation cache: parked 32211 tokens in 41.3 ms; parked=2 bytes=99 evictions=0 snapshot_bytes=98 "
                    "reused_kv_bytes=0 capture=slot 3 capture_ms=40.0 wait_ms=0.0")
    py = parse_park("strata serve: conversation cache: skipped 900 tokens in 0.1 ms; parked=2 bytes=99 evictions=0 snapshot_bytes=0 reused_kv_bytes=0")
    chk(pa and pa["capture"] == "async" and pa["wait_ms"] == 12.5 and pa["tokens"] == 129165 and ps and ps["capture"] == "slot"
        and ps["slot"] == 3 and py and py["capture"] == "sync" and not py["stored"] and py["wait_ms"] is None,
        "parse_park: capture=async / capture=slot N / the sync variant")
    chk(parse_any(drop)["kind"] == "drop" and parse_any(drop.split(" queue=")[0])["kind"] == "drop_bad"
        and parse_any("strata serve: prompt 900 tokens = 0 reused + 900 read in 150 ms (6000.0 tok/s), 8 generated in 80 ms "
                      "(100.0 tok/s), drafts accepted 1 of 2, 0 checkpoints")["kind"] == "prompt",
        "parse_any: drop / a cut drop line (drop_bad) / the gb bench's prompt line")

    # the validity rules on synthetic records
    def dl(mb, de=0, w="cold", site="offpath"):
        return {"where": w, "main_before": mb, "dropped": mb, "pooled": 0, "deferred": de, "sync_freed": mb - de, "serve_ms": 0.3,
                "zero_ms": 2.0, "queue": de, "site": site}

    def it(ok=True, ck=0, reused=0, prompt=900, ms=150, own=1, assoc=None):
        return {"ok": ok, "why": "" if ok else "error x", "usage_prompt": prompt, "prompt_own_n": own, "assoc_drop": assoc,
                "prompt_line": {"prompt": prompt, "reused": reused, "read": prompt - reused, "read_ms": ms, "checkpoints": ck},
                "ttft_s": 0.2}
    r = judge({"rep": 1, "prime": False, "a": it(ck=12, reused=128000, prompt=128030), "x": it(ck=0), "y": it()})
    chk(r["many_valid"] and r["ctl_valid"], "judge: A 12 checkpoints, X / Y cold 900 tokens -> both valid")
    r = judge({"rep": 1, "a": it(ck=8, reused=128000, prompt=128030), "x": it(ck=1), "y": it()})
    chk(not r["many_valid"] and "8 checkpoints" in r["many_why"] and r["ctl_valid"], "judge: A 8 checkpoints -> many invalid; X 1 -> control valid")
    r = judge({"rep": 1, "a": it(ck=12, reused=1), "x": it(ck=2, reused=5), "y": it(prompt=1600)})
    chk(not r["many_valid"] and "reused 5" in r["many_why"] and not r["ctl_valid"] and "2 checkpoints" in r["ctl_why"] and "1600" in r["ctl_why"],
        "judge: X reused 5 (not cold), X 2 checkpoints, Y 1600 tokens -> both invalid with reasons")
    r = judge({"rep": 1, "a": it(ok=False), "x": it(ok=False), "y": {}})
    chk(not r["many_valid"] and not r["ctl_valid"] and "Y: not run" in r["ctl_why"], "judge: errors / Y not run")
    # amended before any data (Codex-Astra #23698): its own prompt line; the drop-line attribution per arm mode
    r = judge({"rep": 1, "a": it(ck=12, reused=128000, prompt=128030), "x": it(own=2), "y": it(own=0)})
    chk(not r["many_valid"] and "2 prompt lines" in r["many_why"] and not r["ctl_valid"] and "0 prompt lines" in r["ctl_why"],
        "judge: X with 2 / Y with 0 prompt lines of its usage.prompt_tokens -> invalid (its own line only)")
    A12 = it(ck=12, reused=128000, prompt=128030)
    good_on = {"rep": 1, "a": A12, "x": it(assoc=[dl(12, 8)]), "y": it(assoc=[dl(0)])}
    r = judge(dict(good_on), "on")
    chk(r["many_valid"] and r["ctl_valid"], "judge on: X one drop line main_before 12 / dropped 12 / deferred 8, Y main_before 0 -> valid")
    r = judge(dict(good_on, x=it(assoc=[dl(12, 0)])), "on")
    chk(not r["many_valid"] and "deferred 0 with the switch on" in r["many_why"], "judge on: X drop line deferred 0 -> many invalid")
    r = judge(dict(good_on, x=it(assoc=[dl(12, 0)])), "off")
    chk(r["many_valid"], "judge off: X drop line deferred 0 -> valid")
    r = judge(dict(good_on, x=it(assoc=[dl(12, 8), dl(12, 8)])), "on")
    chk(not r["many_valid"] and "2 associated" in r["many_why"], "judge on: two associated drop lines -> many invalid (exactly one)")
    r = judge(dict(good_on, x=it(assoc=[])), "off")
    chk(not r["many_valid"] and "0 associated" in r["many_why"], "judge off: no associated drop line -> many invalid")
    r = judge(dict(good_on, x=it(assoc=[dl(5, 3)])), "on")
    chk(not r["many_valid"] and "main_before 5" in r["many_why"], "judge on: X drop main_before 5 (< 9) -> many invalid")
    r = judge(dict(good_on, y=it(assoc=[dl(3)])), "off")
    chk(r["many_valid"] and not r["ctl_valid"] and "main_before 3" in r["ctl_why"], "judge off: Y drop main_before 3 (> 1) -> control invalid")
    r = judge(dict(good_on, x=it(assoc=None), y=it(assoc=None)), "base")
    chk(r["many_valid"] and r["ctl_valid"], "judge base: no drop line (production's binary) -> A's checkpoint count is the proxy, valid")
    chk([mode_of(x) for x in ("L7ON", "L7ON2", "VL7ON", "L7OFF", "L7OFF2", "BASE", "BASE2", "HBASE", "arm")]
        == ["on", "on", "on", "off", "off", "base", "base", "base", None], "mode_of: the arms")

    # the log tail on a synthetic engine log (A's end, then X's window: park, drop, its own prompt line, a later drop line)
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "e.log"
        p.write_text("")
        t = Tail(str(p)).start()
        t0 = time.time()
        with open(p, "a") as fh:
            fh.write("strata serve: prompt 128030 tokens = 128000 reused + 30 read in 900 ms (33.3 tok/s), 8 generated in 80 ms (100.0 tok/s), "
                     "drafts accepted 1 of 2, 12 checkpoints\n")
        time.sleep(0.15)
        ta_end = time.time()
        time.sleep(0.1)
        tx = time.time()
        with open(p, "a") as fh:
            fh.write("strata serve: conversation cache: parked 128060 tokens in 2.0 ms; parked=3 bytes=1 evictions=0 snapshot_bytes=1 "
                     "reused_kv_bytes=0 capture=async capture_ms=560.0 wait_ms=0.0\n" + drop + "\n"
                     "strata serve: prompt 905 tokens = 0 reused + 905 read in 240 ms (3770.8 tok/s), 8 generated in 80 ms (100.0 tok/s), "
                     "drafts accepted 1 of 2, 0 checkpoints\n" + drop.replace("where=cold", "where=other") + "\n" + drop + "\n")
        time.sleep(0.2)
        t.close()
        rq = {"t_send": tx, "t_first": tx + 0.1, "t_end": tx + 0.3, "ttft": 0.25, "sha": "s", "completion_tokens": 8, "prompt_tokens": 905}
        rec = item(rq, t.since(tx - LO, time.time()), t.since(ta_end, time.time()))
        chk(rec["ok"] and rec["prompt_line"]["read_ms"] == 240 and rec["prompt_line"]["checkpoints"] == 0 and rec["prompt_own_n"] == 1
            and len(rec["drop"]) == 3 and len(rec["assoc_drop"]) == 1 and rec["assoc_drop"][0]["deferred"] == 8 and len(rec["park"]) == 1
            and rec["park"][0]["capture"] == "async" and not cold_ok(rec),
            "Tail + item: X's own prompt line (usage 905), exactly one associated where=cold offpath drop line before it (the drop "
            "lines after it are not associated), its park line")
        rec2 = item(dict(rq, prompt_tokens=904), t.since(tx - LO, time.time()), t.since(ta_end, time.time()))
        chk(rec2["prompt_own_n"] == 0 and cold_ok(rec2) and len(rec2["assoc_drop"]) == 2,
            "item: usage.prompt_tokens 904 != the line's 905 -> no own prompt line (invalid)")
    # the time model and the prompts
    ns = argparse.Namespace(size=128000, reps=5, x_tokens=900, tokens=8, pause=1.5, hold=0.8)
    chk(est(ns) == int(setup_s(ns) + 6 * rep_s(ns) + 10) and 80 <= est(ns) <= 120, f"estimate {est(ns)} s for the window's defaults (80-120)")
    m1, m2 = msg_cold("t", "x", 1, 900), msg_cold("t", "y", 1, 900)
    chk(m1 != m2 and m1 == msg_cold("t", "x", 1, 900) and conv_many("t", 9000) == conv_many("t", 9000)
        and m1[0]["content"].startswith("[t/l7x/1] ") and 700 <= len(m1[0]["content"].split()) <= 900,
        "prompts: X / Y differ, deterministic per run-id, ~825 words")
    chk(GB.check_url("http://127.0.0.1:8090") is not None and GB.check_url("http://127.0.0.1:8091") is None, "URL guard: 8090 refused, 8091 ok")
    print(f"==> l7_cold_bench self-test: {'PASS' if not bad else 'FAIL (' + str(len(bad)) + ')'}")
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", choices=("run",))
    ap.add_argument("--url", default="http://127.0.0.1:8091")
    ap.add_argument("--model", default=None)
    ap.add_argument("--run-id", default="l7")
    ap.add_argument("--label", default="arm")
    ap.add_argument("--engine-log", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--deadline", type=float, default=None)
    ap.add_argument("--size", type=int, default=128000, help="D's size (tokens): the long conversation")
    ap.add_argument("--reps", type=int, default=5, help="counted reps (+ 1 priming rep)")
    ap.add_argument("--x-tokens", type=int, default=900, help="X_r / Y_r: the cold reads' size (tokens)")
    ap.add_argument("--tokens", type=int, default=8, help="max_tokens of every request")
    ap.add_argument("--pause", type=float, default=1.5)
    ap.add_argument("--hold", type=float, default=0.8)
    ap.add_argument("--estimate", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if not (a.size >= 80000 and a.reps >= 1 and X_MIN <= a.x_tokens <= X_MAX - 100 and 1 <= a.tokens <= 64
            and a.pause >= 1.0 and 0.3 <= a.hold <= a.pause):
        say(f"bad parameters: --size >= 80000 (>= {MANY_MIN} checkpoints), --reps >= 1, --x-tokens {X_MIN}-{X_MAX - 100}, "
            f"--tokens 1-64, --pause >= 1.0, --hold 0.3-pause")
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

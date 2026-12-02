#!/usr/bin/env python3
"""perf3_bench.py - the measurements of the Performance3.0 A/B window (window-perf3.sh): decode beside prompt reads,
parallel reads, the give-way of a warm request, reply identity.  Standard library only; talks to ONE test server
(127.0.0.1:8091 by default; port 8090 = production is refused).  Every scenario prompt is synthetic word text keyed by
--run-id, so a fresh server (window-perf3.sh: one server start per arm, empty tier dir) reads it cold, and every arm
of one window gets the same prompts (greedy replies comparable across arms).

Subcommands (each writes one JSON with --out and prints '==> ... INFO|PASS|FAIL' lines):
  warm    one tiny request (the first request after a start)
  s1      probe, --reps times: an ~10.5K prime (max_tokens 1, alone; above the engine's 8192-token message checkpoint),
          then a cold ~55K read and +1.5 s a ~15K request whose first ~10.5K are the prime's (warm; ~4.4K new, under
          YIELD_SHORT 8192): its TTFT / duration (a rep is INVALID unless cached >= 0.9 x the prime and new < 8192);
          then a cold ~55K and +1.5 s a cold ~2.6K request
  s2      decode beside a read: a solo cold ~100K read (reference), 4 greedy answer streams alone (decode tok/s per
          stream), then a cold ~100K read beside them and a 36-token answer launched mid-read (its latency); decode
          tok/s per stream during the read vs alone, the read's tok/s vs solo
  s3      2 and 4 cold ~60K reads at once beside 4 answer streams: per-read tok/s, their sum, the finish spread (first
          finished / wall), decode during the reads, how many reads advanced at once (/metrics)
  ident   fixed greedy prompts (independent of --run-id): 8 short questions + 2 long contexts at once, then the 8
          shorts one by one (c=1): reply sha256 per id (summary: the base arm's self-consistency first - its two ident
          runs, and the base's repeat arm - then every arm vs the base on the items the base reproduces)
  englog  engine log + server stdout stats (overlapped reads, lost decode, floor reached, give-ways, round-robin,
          BDROP, errors) for a byte range
  summary the window's markdown table from <dir>/<arm>/*.json (+ compare_replies results the window wrote)
  plan    what s1/s2/s3/ident send (no network); every scenario also takes --dry-run
s2 capture hooks (window-p0.sh, phase P0: nsys around the read): --hook-alone CMD runs when the streams' alone window
starts, --hook-read CMD when the overlapped read is sent (each: CMD split like a shell line + the event name 'alone' /
'read' as the last argument, started in the background; before the read s2 waits up to --hook-alone-wait s for the alone
hook to finish, so the two captures never overlap); after the streams end (also on an error) s2 waits up to --hook-wait s for them (an nsys stop writes its report there) and records their exit codes in "hooks".
--decoders N sets the number of answer streams (window-p0.sh: 4 and 8).
Decode tokens come from the server's /metrics (each slot's 'generated', polled every --poll s), counted only for the
answer streams' slots (their prompts are padded into STREAM_BAND) and divided by the stream-seconds actually decoding;
without /metrics the stream characters / 4 stand in (marked '~').  "reads at once" from /metrics is indicative only.
On a timeout (SIGINT) every scenario writes what it has with "partial".
"""
import argparse, hashlib, json, os, random, re, shlex, statistics, subprocess, sys, threading, time, urllib.parse, urllib.request
from pathlib import Path

VOCAB = ("harbor lantern meadow copper orbit pillow quartz saddle timber velvet walnut anchor basket candle dragon "
         "ember falcon glacier hazel island jungle kettle ladder marble needle olive pepper rocket summit tunnel "
         "violet wagon").split()
MSG_WORDS = 394                                 # words per synthetic message
MSG_TOK = 436                                   # its tokens: the model's vocab has 29 of the 32 words as one token, 3 as
                                                # two (~1.09 tokens / word) + header / template; s1 checks the real counts
YIELD_SHORT = 8192                              # production's STRATA_YIELD_SHORT (s1: the warm request's new tokens < it)
STREAM_BAND = (200, 1500)                       # prompt tokens of the answer streams' slots in /metrics (padded prompts):
                                                # neither the ~40-token short question nor any read falls in it
SHORTQ = ["Explain how a refrigerator moves heat out of its inside.",
          "Summarize the main ideas of plate tectonics.",
          "Write a Python function that checks whether a string is a palindrome, then explain it.",
          "Describe how a bill becomes a law in a parliamentary system.",
          "What is the difference between weather and climate?",
          "Erklaere, wie eine Waermepumpe funktioniert.",
          "Compare arrays and linked lists: memory layout, access, insertion.",
          "Describe the water cycle step by step."]
STORY = ["a lighthouse keeper who finds a map", "two engineers building a bridge across a canyon",
         "a city that runs out of electricity for a week", "a botanist cataloguing plants on a remote island",
         "a chess tournament in a mountain village", "a ship crew charting an unknown coast"]


def say(m):
    print(m, flush=True)


def rng_words(key, n):
    r = random.Random(key)
    return " ".join(r.choice(VOCAB) for _ in range(max(1, n)))


def convo(key, tokens):
    """~tokens of alternating user/assistant word messages; an even count (ends on assistant), a user ask follows."""
    n = max(2, round(tokens / MSG_TOK))
    n += n % 2
    return [{"role": "user" if i % 2 == 0 else "assistant",
             "content": (f"[{key}] " if i == 0 else "") + rng_words(f"{key}/{i}", MSG_WORDS)} for i in range(n)]


ASK = {"role": "user", "content": "Which word appears most often above? Answer with that word only."}


def body(model, messages, max_tokens):
    return {"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": 0, "stream": True,
            "stream_options": {"include_usage": True}, "chat_template_kwargs": {"enable_thinking": False}}


def request(url, b, timeout=900, on_delta=None, stop=None, holder=None, keep_text=False):
    """One streamed chat request: send / first text / end times, usage, reply sha256, chars."""
    r = {"t_send": time.time(), "t_first": None, "t_end": None, "usage": None, "err": None, "chars": 0,
         "finish": None, "stopped": False}
    h, parts = hashlib.sha256(), []
    req = urllib.request.Request(url + "/v1/chat/completions", data=json.dumps(b).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as f:
            if holder is not None:
                holder["resp"] = f
            for raw in f:
                if stop is not None and stop.is_set():
                    r["stopped"] = True
                    break
                if not raw.startswith(b"data:"):
                    continue
                pl = raw[5:].strip()
                if pl == b"[DONE]":
                    break
                try:
                    j = json.loads(pl)
                except ValueError:
                    continue
                if j.get("error"):
                    r["err"] = str(j["error"])[:300]
                for ch in j.get("choices") or []:
                    d = ch.get("delta") or {}
                    txt = (d.get("reasoning_content") or "") + (d.get("content") or "")
                    if txt:
                        t = time.time()
                        if r["t_first"] is None:
                            r["t_first"] = t
                        r["chars"] += len(txt)
                        h.update(txt.encode())
                        if keep_text:
                            parts.append(txt)
                        if on_delta:
                            on_delta(t, len(txt))
                    if ch.get("finish_reason"):
                        r["finish"] = ch["finish_reason"]
                if j.get("usage"):
                    r["usage"] = j["usage"]
    except Exception as e:  # noqa: BLE001 - a benchmark records the failure and goes on
        if not (stop is not None and stop.is_set()):
            r["err"] = f"{type(e).__name__}: {e}"[:300]
        else:
            r["stopped"] = True
    r["t_end"] = time.time()
    r["sha"] = h.hexdigest()
    if keep_text:
        r["text"] = "".join(parts)
    u = r["usage"] or {}
    r["prompt_tokens"], r["completion_tokens"] = u.get("prompt_tokens"), u.get("completion_tokens")
    r["cached_tokens"] = (u.get("prompt_tokens_details") or {}).get("cached_tokens")
    r["ttft"] = None if r["t_first"] is None else r["t_first"] - r["t_send"]
    r["dur"] = r["t_end"] - r["t_send"]
    return r


def run_bg(fn, *a, **kw):
    box = {}
    th = threading.Thread(target=lambda: box.__setitem__("r", fn(*a, **kw)), daemon=True)
    th.start()
    return th, box


def get_json(url, timeout=5):
    with urllib.request.urlopen(url, timeout=timeout) as f:
        return json.loads(f.read())


class Poller:
    """/metrics every `every` s: (t, [(slot, state, prompt_tokens, prompt_read, generated)])."""

    def __init__(self, url, every):
        self.url, self.every, self.halt, self.samples, self.ok = url + "/metrics", every, threading.Event(), [], False
        self.th = threading.Thread(target=self.loop, daemon=True)

    def loop(self):
        while not self.halt.is_set():
            try:
                j = get_json(self.url, timeout=max(2.0, self.every * 3))
                sl = ((j.get("live") or {}).get("slots")) or []
                self.samples.append((time.time(), [(s.get("slot"), s.get("state"), s.get("prompt_tokens"),
                                                    s.get("prompt_read"), s.get("generated")) for s in sl]))
                self.ok = self.ok or bool(sl)
            except Exception:  # noqa: BLE001 - optional
                pass
            self.halt.wait(self.every)

    def __enter__(self):
        self.th.start()
        return self

    def __exit__(self, *a):
        self.halt.set()
        self.th.join(10)

    def decode_tps(self, a, b, band=STREAM_BAND):
        """The answer streams' decode in [a, b]: only slots whose prompt length lies in `band` (the streams' padded
        prompts; the short question and the reads are outside it) and that decode in both polls of an interval.
        -> (tok/s per decoding stream = tokens / stream-seconds, aggregate tok/s, mean streams decoding) or None."""
        s = [x for x in self.samples if a <= x[0] <= b]
        if len(s) < 2:
            return None
        tok, ss = 0, 0.0
        for (t0, v0), (t1, v1) in zip(s, s[1:]):
            m0 = {x[0]: x for x in v0}
            for x in v1:
                y = m0.get(x[0])
                if (x[1] == "decoding" and x[2] is not None and band[0] <= x[2] <= band[1] and x[4] is not None and y
                        and y[1] == "decoding" and y[2] == x[2] and y[4] is not None and x[4] >= y[4]):
                    tok += x[4] - y[4]
                    ss += t1 - t0
        T = s[-1][0] - s[0][0]
        return (tok / ss if ss > 0 else 0.0), tok / T, ss / T

    def reads_at_once(self, a, b):
        """INDICATIVE only: the server fills live prompt_read from the engine-global progress, so one read's progress
        can be credited to another reading slot (or a parked read missed); the engine log's lines are the evidence."""
        s = [x for x in self.samples if a <= x[0] <= b]
        n = []
        for (_, v0), (_, v1) in zip(s, s[1:]):
            m0 = {x[0]: x for x in v0}
            n.append(sum(1 for x in v1 if x[1] == "reading" and x[3] is not None and m0.get(x[0])
                         and m0[x[0]][3] is not None and x[3] > m0[x[0]][3]))
        return {"max": max(n) if n else None, "mean": round(statistics.mean(n), 2) if n else None, "polls": len(n)}


class Streams:
    """n greedy answer streams (story prompts, max_tokens each); one that ends starts again (next iteration)."""

    def __init__(self, url, model, key, n, max_tokens):
        self.url, self.model, self.key, self.n, self.mt = url, model, key, n, max_tokens
        self.stop, self.deltas, self.iters, self.holders = threading.Event(), [[] for _ in range(n)], [[] for _ in range(n)], [{} for _ in range(n)]
        self.th = [threading.Thread(target=self.loop, args=(i,), daemon=True) for i in range(n)]

    def loop(self, i):
        it = 0
        while not self.stop.is_set():
            msg = [{"role": "user", "content": f"[{self.key}/{i}/{it}] Notes (ignore): {rng_words(f'{self.key}/pad/{i}', 260)}\n"
                                               f"Write a very long, detailed story about "
                                               f"{STORY[(i + it) % len(STORY)]}. Use many chapters."}]
            r = request(self.url, body(self.model, msg, self.mt), on_delta=lambda t, c: self.deltas[i].append((t, c)),
                        stop=self.stop, holder=self.holders[i], keep_text=(it == 0))
            self.iters[i].append({k: r.get(k) for k in ("t_send", "t_first", "t_end", "sha", "chars", "completion_tokens",
                                                       "finish", "err", "stopped", "text")})
            if r["err"] and not self.stop.is_set():
                time.sleep(1)
            it += 1

    def start(self, wait_first=90):
        for t in self.th:
            t.start()
        t0 = time.time()
        while time.time() - t0 < wait_first and not all(self.deltas):
            time.sleep(0.2)
        return all(self.deltas)

    def end(self):
        self.stop.set()
        for i, t in enumerate(self.th):
            t.join(15)
            if t.is_alive():                    # a stream stalled behind a read: close its socket
                try:
                    self.holders[i]["resp"].close()
                except Exception:  # noqa: BLE001
                    pass
                t.join(15)

    def chars_ps(self, a, b):
        if b <= a:
            return None
        return [sum(c for t, c in d if a <= t <= b) / (b - a) for d in self.deltas]

    def summary(self):
        return [{"iters": len(v), "first": (v[0] if v else {})} for v in self.iters]

    def restarts(self, a, b):
        """Streams that ended and were sent again inside [a, b] (admitted behind a read: their decode there mixes in
        admission blocking)."""
        return sum(1 for v in self.iters for k, x in enumerate(v) if k > 0 and x.get("t_send") and a <= x["t_send"] <= b)


def dec_rate(poll, streams, a, b, n):
    """Decode in [a, b]: tok/s per decoding stream (/metrics, else chars/4 '~'), and extras: aggregate tok/s, mean
    number of streams decoding (of n), streams restarted inside the window."""
    ex = {"restarts": streams.restarts(a, b)}
    if poll.ok:
        v = poll.decode_tps(a, b)
        if v is not None:
            ex.update(agg=round(v[1], 1), occ=round(v[2], 2))
            return round(v[0], 2), "metrics", ex
    c = streams.chars_ps(a, b)
    return (round(statistics.mean(c) / 4.0, 2), "~chars/4", ex) if c else (None, "-", ex)


def fsize(p):
    try:
        return os.path.getsize(p) if p else None
    except OSError:
        return None


# ----------------------------------------------------------------------------------------------------------- englog
OVR_RE = re.compile(r"overlapped read of (\d+) tokens in (\d+) ms \(drain ([\d.]+) ms\); the slots decoded (\d+) rows "
                    r"meanwhile, D_ref ([\d.]+) rows/s, lost (\S+) of decode")
FLOOR_RE = re.compile(r"overlap decode floor ([\d.]+) \((.*?)\): reached ([\d.]+)% idle on stage 0")
OFF_RE = re.compile(r"overlapped read off: (.*)")


def seg(path, lo=None, hi=None):
    try:
        with open(path, "rb") as f:
            f.seek(lo or 0)
            data = f.read(None if hi is None else max(0, hi - (lo or 0)))
        return data.decode("utf-8", "replace").splitlines()
    except (OSError, TypeError):
        return []


def eng_stats(elines, slines):
    ov, fl, offs = [], [], {}
    for ln in elines:
        m = OVR_RE.search(ln)
        if m:
            lost = m.group(6).rstrip("%")
            ov.append({"tokens": int(m.group(1)), "ms": int(m.group(2)), "rows": int(m.group(4)),
                       "dref": float(m.group(5)), "lost": float(lost) if re.fullmatch(r"[\d.]+", lost) else None})
        m = FLOOR_RE.search(ln)
        if m:
            fl.append(float(m.group(3)))
        m = OFF_RE.search(ln)
        if m:
            k = re.sub(r"\d+", "N", m.group(1))[:70]
            offs[k] = offs.get(k, 0) + 1
    lost = [x["lost"] for x in ov if x["lost"] is not None]
    return {"overlapped": len(ov), "ov_tokens": sum(x["tokens"] for x in ov),
            "ov_tps": round(sum(x["tokens"] for x in ov) / (sum(x["ms"] for x in ov) / 1000), 0) if ov else None,
            "lost_mean": round(statistics.mean(lost), 1) if lost else None, "lost_max": max(lost) if lost else None,
            "floor_idle_mean": round(statistics.mean(fl), 1) if fl else None, "floor_lines": len(fl),
            "ov_off": offs, "gives_way": sum("the prompt read gives way at" in ln for ln in elines),
            "bdrop": sum("strata batch: BDROP" in ln for ln in elines),
            "errors": sum(bool(re.search(r"\bERR\b|watchdog|CUDA fault|pad guard", ln)) for ln in elines),
            "engine_starts": sum("engine started" in ln for ln in elines),
            "srv_yield": sum("[strata] read yield: gave way" in ln for ln in slines),
            "srv_yieldno": sum("[strata] read yield: the engine did not take" in ln for ln in slines),
            "srv_rr": sum("[strata] read round-robin: gave way" in ln for ln in slines),
            "srv_est": sum("yield-by-est" in ln for ln in slines),
            "srv_traceback": sum("Traceback" in ln for ln in slines)}


class LogMark:
    def __init__(self, a):
        self.e, self.s = a.engine_log, a.server_log
        self.e0, self.s0 = fsize(self.e), fsize(self.s)

    def stats(self):
        time.sleep(1.0)                          # (the engine writes its read summary after the reply)
        return eng_stats(seg(self.e, self.e0, fsize(self.e)), seg(self.s, self.s0, fsize(self.s)))


# -------------------------------------------------------------------------------------------------------- scenarios
def model_of(a):
    if a.model:
        return a.model
    try:
        return get_json(a.url + "/health").get("model") or "strata"
    except Exception:  # noqa: BLE001
        return "strata"


def slim(r):
    return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()
            if k in ("ttft", "dur", "prompt_tokens", "completion_tokens", "cached_tokens", "sha", "err", "finish", "t_send",
                     "t_first", "t_end")}


def tps(r):
    return round(r["prompt_tokens"] / r["ttft"], 1) if r.get("prompt_tokens") and r.get("ttft") else None


def plan_s1(a):
    kp = s1_prime_msgs(a)
    return [f"s1 x{a.reps}: prime ~{kp * MSG_TOK} tok ({kp} messages, max_tokens 1) alone; cold ~{a.long_tok} (max_tokens 16) "
            f"+ {a.delay} s later ~{len(convo('x', a.mid_tok)) * MSG_TOK} tok whose first {kp} messages = the prime "
            f"(~{(len(convo('x', a.mid_tok)) - kp) * MSG_TOK} new; max_tokens 64); then cold ~{a.long_tok} + {a.delay} s a "
            f"cold ~{a.short_tok} (max_tokens 64); a warm rep is INVALID unless cached >= 0.9 x the prime's prompt and new "
            f"< {YIELD_SHORT}"]


def s1_prime_msgs(a):
    kp = max(2, round(a.warm_tok / MSG_TOK))
    return kp + kp % 2


def s1(a, m, out):
    """out is filled as the reps go (a timeout keeps what is done)."""
    out["reps"] = []
    for rep in range(a.reps):
        k = f"{a.run_id}/s1/r{rep}"
        full = convo(k + "/mid", a.mid_tok)
        kp = s1_prime_msgs(a)
        rp = request(a.url, body(m, full[:kp] + [ASK], 1))
        time.sleep(1.0)
        res = {"prime": slim(rp)}
        out["reps"].append(res)
        for case, other in (("warm15", full + [ASK]), ("cold2", convo(k + "/short", a.short_tok) + [ASK])):
            lt, lb = run_bg(request, a.url, body(m, convo(f"{k}/long-{case}", a.long_tok) + [ASK], 16))
            time.sleep(a.delay)
            r2 = request(a.url, body(m, other, 64))
            lt.join()
            r1 = lb["r"]
            new = (r2["prompt_tokens"] - (r2["cached_tokens"] or 0)) if r2["prompt_tokens"] else None
            c = {"long": slim(r1), "req": slim(r2), "long_tps": tps(r1), "new_tokens": new,
                 "req_done_before_long": r2["t_end"] < r1["t_end"]}
            if case == "warm15":           # the warm part must really be warm, and the new part under the give-way bound
                pp = rp["prompt_tokens"] or 0
                why = [w for w, bad in (
                    (f"prime err {rp['err']}", rp["err"]),
                    (f"cached {r2['cached_tokens']} < 0.9 x prime {pp}", not pp or (r2["cached_tokens"] or 0) < 0.9 * pp),
                    (f"new {new} >= YIELD_SHORT {YIELD_SHORT}", new is None or new >= YIELD_SHORT)) if bad]
                c["valid"], c["invalid_why"] = not why, why
            else:
                c["valid"] = not (r1["err"] or r2["err"])
            res[case] = c
            say(f"==> s1 rep {rep} {case}: {a.long_tok // 1000}K cold read {r1['ttft'] or 0:.2f} s "
                f"({r1['prompt_tokens']} tok), the {'warm (prime ' + str(rp['prompt_tokens']) + ' tok)' if case == 'warm15' else 'cold short'} "
                f"request TTFT {r2['ttft'] or 0:.2f} s dur {r2['dur']:.2f} s ({r2['prompt_tokens']} tok, cached "
                f"{r2['cached_tokens']}, new {new}), done before the long read: {c['req_done_before_long']}"
                f"{' ERR ' + str(r1['err'] or r2['err']) if r1['err'] or r2['err'] else ''} "
                f"{'INFO' if c['valid'] else 'INVALID ' + '; '.join(c.get('invalid_why') or ['error'])}")
            time.sleep(2.0)
    out.update(s1_medians(out["reps"]))
    return out


def s1_medians(reps):
    o = {}
    for case in ("warm15", "cold2"):
        ok = [x[case] for x in reps if case in x and x[case].get("valid")]
        v = [c["req"]["ttft"] for c in ok if c["req"].get("ttft") is not None]
        d = [c["req"]["dur"] for c in ok]
        o[case] = {"ttft_med": round(statistics.median(v), 3) if v else None,
                   "dur_med": round(statistics.median(d), 3) if d else None, "valid": len(ok),
                   "reps": sum(1 for x in reps if case in x)}
    return o


def plan_s2(a):
    return [f"s2: solo cold ~{a.read_tok} read (max_tokens 8){'' if a.solo else ' (skipped)'}; {a.decoders} greedy streams "
            f"(prompts padded to ~330 tok, max_tokens {a.decode_tokens}), {a.alone} s alone; a cold ~{a.read_tok} read beside "
            f"them, +{a.mid_delay} s a cold short question (max_tokens 36); {a.tail} s tail; streams stopped"
            + (f"; hooks: alone '{a.hook_alone} alone', read '{a.hook_read} read' (the read waits up to {a.hook_alone_wait:.0f} s "
               f"for the alone hook; all waited up to {a.hook_wait:.0f} s)"
               if a.hook_alone or a.hook_read else "")]


def hook_fire(cmd, event, procs, out, logbase):
    """s2 capture hook: `cmd` (shell-like split, no shell) + event, in the background; its output to <logbase>.hook-<event>.log."""
    if not cmd:
        return
    logp = f"{logbase}.hook-{event}.log" if logbase else os.devnull
    try:
        lf = open(logp, "ab")
        p = subprocess.Popen(shlex.split(cmd) + [event], stdin=subprocess.DEVNULL, stdout=lf, stderr=subprocess.STDOUT)
        lf.close()
        procs.append((event, p, time.time()))
        out.setdefault("hooks", {})[event] = {"t_fire": round(time.time(), 3), "pid": p.pid, "cmd": cmd, "log": logp}
        say(f"  [hook] {event}: started pid {p.pid}")
    except OSError as e:
        out.setdefault("hooks", {})[event] = {"t_fire": round(time.time(), 3), "err": str(e)[:200]}
        say(f"==> s2 hook {event}: {e} WARN")


def hook_settle(procs, event, out, limit):
    """Before the next hook: wait (at most `limit` s) for the `event` hook (its nsys stop / report write), so two captures
    of one session never overlap and the report import's CPU burst is over before the read; the wait goes into the JSON."""
    for ev, p, _ in procs:
        if ev != event:
            continue
        t0 = time.time()
        try:
            rc = p.wait(timeout=max(0.1, limit))
        except subprocess.TimeoutExpired:
            rc = None
        w = round(time.time() - t0, 2)
        out["hooks"][event].update(rc=rc, t_done=round(time.time(), 3), waited_before_next=w)
        say(f"==> s2 hook {event}: {'exit ' + str(rc) if rc is not None else 'still running'} after a {w} s wait before the "
            f"next hook {'INFO' if rc == 0 else 'WARN'}")


def hooks_wait(procs, out, limit):
    """Wait (at most `limit` s in all) for the hooks started by hook_fire; their exit codes into out["hooks"]."""
    t_end = time.time() + max(0.0, limit)
    for event, p, _ in procs:
        if p.returncode is not None and "rc" in out["hooks"][event]:
            continue                                   # already waited for (hook_settle)
        try:
            rc = p.wait(timeout=max(0.1, t_end - time.time()))
        except subprocess.TimeoutExpired:
            rc = None
        out["hooks"][event].update(rc=rc, t_done=round(time.time(), 3))
        say(f"==> s2 hook {event}: {'exit ' + str(rc) if rc is not None else 'still running after the wait'} "
            f"{'INFO' if rc == 0 else 'WARN'}")


def s2(a, m, out):
    k = f"{a.run_id}/s2"
    procs = []
    if a.solo:
        r = request(a.url, body(m, convo(k + "/solo", a.read_tok) + [ASK], 8))
        out["solo"] = slim(r) | {"tps": tps(r)}
        say(f"==> s2 solo read: {r['prompt_tokens']} tok in {r['ttft'] or 0:.2f} s = {tps(r)} tok/s INFO")
        time.sleep(2)
    with Poller(a.url, a.poll) as P:
        st = Streams(a.url, m, k + "/dec", a.decoders, a.decode_tokens)
        try:
            ok = st.start()
            out["streams_ok"] = ok
            time.sleep(3)
            a0 = time.time()
            hook_fire(a.hook_alone, "alone", procs, out, a.out)
            time.sleep(a.alone); a1 = time.time()
            alone, src, ex_a = dec_rate(P, st, a0, a1, a.decoders)
            out.update(src=src, dec_alone=alone, dec_alone_x=ex_a, t_alone=[round(a0, 3), round(a1, 3)])
            if a.hook_read:
                hook_settle(procs, "alone", out, a.hook_alone_wait)
            lm = LogMark(a)
            hook_fire(a.hook_read, "read", procs, out, a.out)
            rt, rb = run_bg(request, a.url, body(m, convo(k + "/read", a.read_tok) + [ASK], 8))
            time.sleep(a.mid_delay)
            sr = request(a.url, body(m, [{"role": "user", "content": f"[{k}/short] {SHORTQ[0]} Answer in about 30 words."}], 36))
            out["short"] = slim(sr)
            rt.join()
            r = rb["r"]
            b0, b1 = r["t_send"], r["t_first"] or r["t_end"]
            time.sleep(a.tail)
            c1 = time.time()
        finally:
            st.end()
            out["streams"] = st.summary()
            if procs:                                  # also on an exception / timeout: an nsys stop writes its report there
                hooks_wait(procs, out, a.hook_wait)
        during, _, ex_d = dec_rate(P, st, b0, b1, a.decoders)
        after, _, ex_f = dec_rate(P, st, b1, c1, a.decoders)
        out.update(dec_during=during, dec_during_x=ex_d, dec_after=after, dec_after_x=ex_f,
                   dec_pct=round(100 * during / alone, 1) if alone and during is not None else None,
                   read=slim(r) | {"tps": tps(r)}, short_during_read=sr["t_end"] <= b1,
                   reads_at_once=P.reads_at_once(b0, b1), log=lm.stats(),
                   read_vs_solo=round(tps(r) / out["solo"]["tps"], 3) if a.solo and tps(r) and out["solo"].get("tps") else None)
    say(f"==> s2 decode per decoding stream ({src}): alone {alone}, during the read {during} ({out['dec_pct']} %; streams "
        f"decoding {ex_d.get('occ')} of {a.decoders}, restarts {ex_d['restarts']}), after {after} tok/s; read "
        f"{r['prompt_tokens']} tok in {r['ttft'] or 0:.2f} s = {tps(r)} tok/s (x{out['read_vs_solo']} solo); 36-token answer "
        f"TTFT {sr['ttft'] or 0:.2f} s, done after {sr['dur']:.2f} s ({'during' if out['short_during_read'] else 'after'} the "
        f"read); engine: lost {out['log']['lost_mean']} %, floor idle {out['log']['floor_idle_mean']} % INFO")
    if not ok or r["err"] or sr["err"]:
        say(f"==> s2: streams started {ok}, read err {r['err']}, short err {sr['err']} FAIL")
    return out


def plan_s3(a):
    return [f"s3: {a.decoders} greedy streams, {a.alone} s alone; then for n in {a.counts}: n cold ~{a.read3_tok} reads at "
            f"once (max_tokens 8) beside them, {a.gap} s apart; streams stopped"]


def s3(a, m, out):
    k = f"{a.run_id}/s3"
    out["runs"] = {}
    with Poller(a.url, a.poll) as P:
        st = Streams(a.url, m, k + "/dec", a.decoders, a.decode_tokens)
        try:
            ok = st.start()
            time.sleep(3)
            a0 = time.time(); time.sleep(a.alone); a1 = time.time()
            alone, src, ex_a = dec_rate(P, st, a0, a1, a.decoders)
            out.update(streams_ok=ok, src=src, dec_alone=alone, dec_alone_x=ex_a)
            for n in [int(x) for x in a.counts.split(",")]:
                lm = LogMark(a)
                t0 = time.time()
                th = [run_bg(request, a.url, body(m, convo(f"{k}/n{n}/{i}", a.read3_tok) + [ASK], 8)) for i in range(n)]
                for t, _ in th:
                    t.join()
                rs = [b["r"] for _, b in th]
                ends = [r["t_first"] or r["t_end"] for r in rs]
                wall = max(ends) - t0
                toks = [r["prompt_tokens"] or 0 for r in rs]
                during, _, ex_d = dec_rate(P, st, t0, max(ends), a.decoders)
                run = {"reads": [slim(r) | {"tps": tps(r)} for r in rs], "wall": round(wall, 3),
                       "sum_tps": round(sum(toks) / wall, 1) if wall > 0 else None,
                       "first_share": round((min(ends) - t0) / wall, 3) if wall > 0 else None,
                       "dec_during": during, "dec_during_x": ex_d,
                       "dec_pct": round(100 * during / alone, 1) if alone and during is not None else None,
                       "reads_at_once": P.reads_at_once(t0, max(ends)), "log": lm.stats(),
                       "errors": [r["err"] for r in rs if r["err"]]}
                out["runs"][str(n)] = run
                say(f"==> s3 {n} reads: per read {[x['tps'] for x in run['reads']]} tok/s, sum {run['sum_tps']} tok/s, wall "
                    f"{wall:.1f} s, first done at {run['first_share']} of the wall, decode per decoding stream {during} "
                    f"({run['dec_pct']} % of alone {alone}; decoding {ex_d.get('occ')} of {a.decoders}, restarts "
                    f"{ex_d['restarts']}), reads advancing at once (/metrics, indicative) {run['reads_at_once']}, engine: "
                    f"overlapped {run['log']['overlapped']} lost {run['log']['lost_mean']} %, gives way "
                    f"{run['log']['gives_way']}, server yield {run['log']['srv_yield']} rr {run['log']['srv_rr']} INFO")
                if run["errors"]:
                    say(f"==> s3 {n} reads: errors {run['errors'][:2]} FAIL")
                time.sleep(a.gap)
        finally:
            st.end()
            out["streams"] = st.summary()
    return out


def plan_ident(a):
    return [f"ident: {len(SHORTQ)} short questions (max_tokens 160) + 2 long contexts (~12K, ~20K; max_tokens 96) at once, "
            f"then the {len(SHORTQ)} shorts one by one (c=1); fixed text (key perf3-ident), greedy"]


def ident(a, m, out):
    """Concurrent set (batch composition / give-way timing vary between runs) and the shorts sequentially (c=1: no
    scheduling in play), so a difference can be told numerical (seq differs) from scheduling (only conc differs)."""
    k = "perf3-ident"
    out["replies"] = res = {}
    jobs = [(f"q{i}", [{"role": "user", "content": q}], 160) for i, q in enumerate(SHORTQ)]
    jobs += [("long12", convo(k + "/l12", 12000) + [{"role": "user", "content": "Count how often 'harbor' appears, roughly, "
                                                     "and describe the text in three sentences."}], 96),
             ("long20", convo(k + "/l20", 20000) + [{"role": "user", "content": "Describe the text above in three sentences."}], 96)]
    th = [(name, run_bg(request, a.url, body(m, msgs, mt))) for name, msgs, mt in jobs]
    for name, (t, b) in th:
        t.join()
        res[name] = slim(b["r"])
    for i, q in enumerate(SHORTQ):
        res[f"q{i}-seq"] = slim(request(a.url, body(m, [{"role": "user", "content": q}], 160)))
    errs = [n for n, r in res.items() if r.get("err")]
    say(f"==> ident: {len(res)} replies, {len(errs)} errors{' ' + str(errs) if errs else ''} {'FAIL' if errs else 'INFO'}")
    return out


def warm(a, m, out):
    r = request(a.url, body(m, [{"role": "user", "content": "Say hello."}], 8))
    say(f"==> warm: TTFT {r['ttft']} s, err {r['err']} {'FAIL' if r['err'] else 'INFO'}")
    out["warm"] = slim(r)
    return out


# ---------------------------------------------------------------------------------------------------------- summary
def ld(p):
    try:
        return json.load(open(p))
    except (OSError, ValueError):
        return None


def f(x, d=1):
    return "-" if x is None else (f"{x:.{d}f}" if isinstance(x, (int, float)) else str(x))


def med(v, d=2):
    v = [x for x in v if x is not None]
    return f(statistics.median(v), d) if v else "-"


CONC_RE = re.compile(r"(\d+) common uids - identical (\d+), different (\d+)(?:, errored (\d+))?(?:; only in A (\d+), only in B (\d+))?")


def conc_uids(sidecar, label, users=0):
    """uids of one bench_concurrency label in its .requests.jsonl (the expected count for compare_replies)."""
    u = set()
    try:
        for line in open(sidecar):
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            if row.get("label") == label and (not users or row.get("users") == users):
                fl = row.get("fields") or []
                for rec in row.get("reqs") or []:
                    u.add(dict(zip(fl, rec)).get("uid"))
    except (OSError, ValueError):
        pass
    return len(u)


def conc_verdict(path, expected):
    """compare_replies.py's first line -> 'same' only with every expected uid common, none errored, none 'only in'."""
    try:
        txt = open(path).read()
        rc = int(open(str(path)[:-4] + ".rc").read().strip())
    except (OSError, ValueError):
        return "-", "no compare_replies output"
    m = CONC_RE.search(txt)
    if not m:
        return "-", (txt.splitlines() or ["?"])[0][:80]
    common, same, diff = int(m.group(1)), int(m.group(2)), int(m.group(3))
    err, oa, ob = int(m.group(4) or 0), int(m.group(5) or 0), int(m.group(6) or 0)
    info = f"{same}/{common} identical, {diff} diff, {err} err, only-in {oa}/{ob}, expected {expected}"
    if diff:
        return "DIFF", info
    if rc != 0 or err or oa or ob or not expected or common != expected:
        return "INCOMPLETE", info
    return "same", info


def summary(a):
    d, arms, base = Path(a.dir), a.arms.split(), a.base
    rep_arm = base + "2" if base + "2" in arms else None          # the base again at the end (ABA: drift / noise band)
    SC = ("s1", "s2", "s3", "ident", "ident2", "englog")
    D = {x: {s: ld(d / x / f"{s}.json") for s in SC} for x in arms}
    D.setdefault(base, {s: None for s in SC})
    sidecar = d / "sweep.requests.jsonl"
    L = ["# perf3 window " + d.name, "", f"arms in order run: {' '.join(arms)}; identity vs {base} (greedy)", ""]
    part = [f"{x}/{s}" for x in arms for s in SC if (D[x][s] or {}).get("partial")]
    if part:
        L += [f"PARTIAL (timeout / error, what was done is shown): {', '.join(part)}", ""]
    L += ["## S1 give-way probe (median over the VALID reps; s)", "",
          "A warm rep is valid only when the request really resumed from the prime (cached >= 0.9 x the prime's prompt) "
          f"and its new part is under YIELD_SHORT {YIELD_SHORT}.", "",
          "| arm | warm valid | prime tok | warm req tok / cached / new | 55K read | warm TTFT | warm dur | warm before 55K | "
          "2K cold TTFT | 2K dur |", "|---|---|---|---|---|---|---|---|---|---|"]
    for x in arms:
        reps = (D[x]["s1"] or {}).get("reps") or []
        md = s1_medians(reps)
        w = [r["warm15"] for r in reps if "warm15" in r]
        wv = [c for c in w if c.get("valid")]
        L.append(f"| {x} | {md['warm15']['valid']}/{md['warm15']['reps']} | {med([r['prime'].get('prompt_tokens') for r in reps], 0)} | "
                 f"{'; '.join(str(c['req'].get('prompt_tokens')) + '/' + str(c['req'].get('cached_tokens')) + '/' + str(c.get('new_tokens')) for c in w) or '-'} | {med([c['long'].get('ttft') for c in w])} | "
                 f"{f(md['warm15']['ttft_med'], 2)} | {f(md['warm15']['dur_med'], 2)} | "
                 f"{sum(1 for c in wv if c.get('req_done_before_long'))}/{len(wv)} | {f(md['cold2']['ttft_med'], 2)} | "
                 f"{f(md['cold2']['dur_med'], 2)} |")
        for i, c in enumerate(w):
            if not c.get("valid"):
                L.append(f"|  | rep {i} INVALID: {'; '.join(c.get('invalid_why') or ['error'])} | | | | | | | | |")
    L += ["", "## S2 decode beside one cold ~100K read", "",
          "decode = tok/s per answer stream while it decodes (its slot's /metrics 'generated' / stream-seconds decoding); "
          "'decoding' = mean streams decoding of 4 during the read; restarts = streams re-sent inside the read (admitted "
          "behind it).", "",
          "| arm | solo read tok/s | read tok/s beside | x solo | decode alone | during read | % | decoding (of 4) / restarts | "
          "36-tok TTFT | 36-tok done | lost % (engine) | floor idle % |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for x in arms:
        s = D[x]["s2"] or {}
        dx = s.get("dec_during_x") or {}
        L.append(f"| {x} | {f((s.get('solo') or {}).get('tps'), 0)} | {f((s.get('read') or {}).get('tps'), 0)} | "
                 f"{f(s.get('read_vs_solo'), 2)} | {f(s.get('dec_alone'))} | {f(s.get('dec_during'))} | {f(s.get('dec_pct'))} | "
                 f"{f(dx.get('occ'), 2)} / {dx.get('restarts', '-')} | "
                 f"{f((s.get('short') or {}).get('ttft'), 2)} | {f((s.get('short') or {}).get('dur'), 2)} | "
                 f"{f((s.get('log') or {}).get('lost_mean'))} | {f((s.get('log') or {}).get('floor_idle_mean'))} |")
    L += ["", "## S3 parallel cold ~60K reads beside 4 streams", "",
          "| arm | n | per read tok/s | sum tok/s | wall s | first done / wall | decode/stream (%) | decoding / restarts | "
          "reads at once max/mean (indicative) | gives way | srv yield / rr |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for x in arms:
        for n, r in sorted(((D[x]["s3"] or {}).get("runs") or {}).items()):
            ra, lg, dx = r.get("reads_at_once") or {}, r.get("log") or {}, r.get("dec_during_x") or {}
            L.append(f"| {x} | {n} | {' / '.join(f(q.get('tps'), 0) for q in r['reads'])} | {f(r.get('sum_tps'), 0)} | "
                     f"{f(r.get('wall'))} | {f(r.get('first_share'), 2)} | {f(r.get('dec_during'))} ({f(r.get('dec_pct'))}) | "
                     f"{f(dx.get('occ'), 2)} / {dx.get('restarts', '-')} | {ra.get('max', '-')}/{ra.get('mean', '-')} | "
                     f"{lg.get('gives_way', '-')} | {lg.get('srv_yield', '-')} / {lg.get('srv_rr', '-')} |")

    # ---- identity: the base's self-consistency first, then every arm on the items the base reproduces
    def rep_of(x, s="ident"):
        return ((D[x].get(s) or {}).get("replies")) or {}
    b1 = rep_of(base)
    refs = [("ident2", rep_of(base, "ident2"))] + ([(rep_arm, rep_of(rep_arm))] if rep_arm else [])
    refs = [(n, r) for n, r in refs if r]
    items = sorted(b1)

    def good(r, q):
        return bool(r.get(q, {}).get("sha")) and not r[q].get("err")
    stable = [q for q in items if good(b1, q) and refs and all(good(r, q) and r[q]["sha"] == b1[q]["sha"] for _, r in refs)]
    unstable = [q for q in items if q not in stable]
    L += ["", "## S4 identity and logs", "",
          f"Base self-consistency: {base} ident vs {', '.join(n for n, _ in refs) or 'NOTHING (no repeat ran)'}: "
          f"{len(stable)}/{len(items)} fixed items reproduce"
          + (f"; not reproducing (excluded from the verdicts): {', '.join(unstable)}" if unstable and refs else "")
          + ". (ident2 runs after s3, so its long contexts resume from the cache: a long item that differs there is a "
          "cache-path difference, not necessarily noise.)", ""]
    exp_all = conc_uids(sidecar, f"{a.tag}-{base}-conc") if a.tag else 0
    exp_c1 = conc_uids(sidecar, f"{a.tag}-{base}-conc", 1) if a.tag else 0
    conc_self = conc_verdict(d / rep_arm / "conc-ident.txt", exp_all)[0] if rep_arm else None
    L += [f"conc expected uids (from {base}'s requests): all levels {exp_all}, c=1 {exp_c1}; {base} vs {rep_arm or '-'} "
          f"conc (all levels): {conc_self or 'not run'}", "",
          "| arm | fixed seq (c=1) | fixed conc | unstable in base | conc c=1 | conc all levels | s2/s3 read replies | "
          "stream prefixes | verdict | engine errors | engine starts | server tracebacks | peak / end GiB | engine log |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    verdicts = []

    def reads_sha(x):
        o = {}
        s2_, s3_ = D[x]["s2"] or {}, D[x]["s3"] or {}
        if s2_.get("read"):
            o["s2"] = s2_["read"].get("sha")
        for n, r in (s3_.get("runs") or {}).items():
            for i, q in enumerate(r["reads"]):
                o[f"s3-{n}-{i}"] = q.get("sha")
        return o

    def prefixes(x):
        o = {}
        for nm in ("s2", "s3"):
            for i, s in enumerate((D[x][nm] or {}).get("streams") or []):
                o[f"{nm}-{i}"] = (s.get("first") or {}).get("text")
        return o
    for x in arms:
        idx = rep_of(x)
        seq = [q for q in stable if q.endswith("-seq")]
        cnc = [q for q in stable if not q.endswith("-seq")]
        sseq = sum(1 for q in seq if good(idx, q) and idx[q]["sha"] == b1[q]["sha"])
        scnc = sum(1 for q in cnc if good(idx, q) and idx[q]["sha"] == b1[q]["sha"])
        missing = [q for q in stable if not good(idx, q)]
        c1, c1i = conc_verdict(d / x / "conc-ident-c1.txt", exp_c1)
        call, calli = conc_verdict(d / x / "conc-ident.txt", exp_all)
        rb, rx = reads_sha(base), reads_sha(x)
        rk = sorted(set(rb) & set(rx))
        pb, px = prefixes(base), prefixes(x)
        pk = [q for q in sorted(set(pb) & set(px)) if pb[q] and px[q]]
        pok = sum(1 for q in pk if pb[q].startswith(px[q]) or px[q].startswith(pb[q]))
        eg = D[x]["englog"] or {}
        try:
            rss = open(d / x / "rss.txt").read().strip()
        except OSError:
            rss = "-"
        if x == base:
            v = "ref"
        else:
            why = []
            if not refs or len(stable) < max(1, len(items) // 2):
                v = "INCONCLUSIVE"
                why.append(f"{base} not self-consistent ({len(stable)}/{len(items)} reproduce)" if refs else f"{base} has no repeat")
            elif sseq < len(seq) or scnc < len(cnc) or missing or c1 == "DIFF":
                v = "FAIL"
                kind = ("scheduling-dependent: the c=1 replies are identical, only the concurrent ones differ"
                        if sseq == len(seq) and c1 == "same" and not missing else "numerical: c=1 replies differ"
                        if sseq < len(seq) or c1 == "DIFF" else "replies missing")
                why.append(f"fixed seq {sseq}/{len(seq)}, conc {scnc}/{len(cnc)}, missing {len(missing)}, conc c=1 {c1} ({kind})")
            elif c1 != "same" or call == "INCOMPLETE" or call == "-":
                v = "INCONCLUSIVE"
                why.append(f"conc c=1 {c1} ({c1i}), all levels {call} ({calli})")
            elif call == "DIFF":
                v = "FAIL" if conc_self == "same" else "INCONCLUSIVE"
                why.append(f"conc all levels DIFF ({calli}); {base} vs {rep_arm or '-'} conc: {conc_self or 'not run'}")
            else:
                v = "PASS"
            verdicts.append(f"==> identity {x} vs {base}: fixed seq {sseq}/{len(seq)}, fixed conc {scnc}/{len(cnc)} "
                            f"(of {len(stable)} items {base} reproduces), conc c=1 {c1}, all levels {call}"
                            f"{' - ' + '; '.join(why) if why else ''} {v}")
        L.append(f"| {x} | {'ref' if x == base else f'{sseq}/{len(seq)}'} | {'ref' if x == base else f'{scnc}/{len(cnc)}'} | "
                 f"{len(unstable) if refs else '?'} | {'ref' if x == base else c1} | {'ref' if x == base else call} | "
                 f"{'ref' if x == base else f'{sum(rb[q] == rx[q] for q in rk)}/{len(rk)}'} (INFO) | "
                 f"{'ref' if x == base else f'{pok}/{len(pk)}'} (INFO) | {v} | {eg.get('errors', '-')} | "
                 f"{eg.get('engine_starts', '-')} | {eg.get('srv_traceback', '-')} | {rss} | {d / x / 'engine.log'} |")
    if rep_arm and D[rep_arm]["s2"] is not None:
        def pick(x):
            s1_, s2_, s3_ = s1_medians((D[x]["s1"] or {}).get("reps") or []), D[x]["s2"] or {}, (D[x]["s3"] or {}).get("runs") or {}
            return [("S1 warm TTFT", s1_["warm15"]["ttft_med"]), ("S1 2K TTFT", s1_["cold2"]["ttft_med"]),
                    ("S2 read tok/s", (s2_.get("read") or {}).get("tps")), ("S2 decode during", s2_.get("dec_during")),
                    ("S2 decode %", s2_.get("dec_pct"))] + \
                   [(f"S3 n={n} sum tok/s", r.get("sum_tps")) for n, r in sorted(s3_.items())] + \
                   [(f"S3 n={n} decode %", r.get("dec_pct")) for n, r in sorted(s3_.items())]
        pa, pz = dict(pick(base)), dict(pick(rep_arm))
        L += ["", f"## Drift / noise band: {base} (first arm) vs {rep_arm} (last arm, same configuration)", "",
              f"| metric | {base} | {rep_arm} | {rep_arm}/{base} |", "|---|---|---|---|"]
        for k in pa:
            u, w = pa[k], pz.get(k)
            L.append(f"| {k} | {f(u, 2)} | {f(w, 2)} | {f(w / u, 3) if u and w is not None else '-'} |")
        L += ["", "Differences between arms within this band are not separable from drift."]
    L += ["", "Engine/server lines over the whole arm: " + "; ".join(
        f"{x}: overlapped {(D[x]['englog'] or {}).get('overlapped', '-')}, lost mean {(D[x]['englog'] or {}).get('lost_mean', '-')} %, "
        f"gives way {(D[x]['englog'] or {}).get('gives_way', '-')}, BDROP {(D[x]['englog'] or {}).get('bdrop', '-')}, rr "
        f"{(D[x]['englog'] or {}).get('srv_rr', '-')}, off {(D[x]['englog'] or {}).get('ov_off', {})}" for x in arms), "",
          "(S3 'first done / wall' near 1/n = sequential, near 1 = side by side; 'reads at once' = slots whose /metrics "
          "prompt_read grew between two polls - INDICATIVE only: the server fills prompt_read from the engine-global "
          "progress; the engine log's overlapped / gives-way counts are the evidence.  Peak GiB = the scope's memory.peak "
          "(includes the GGUF page cache before the reclaim), end = memory.current after the run.)", ""]
    L += verdicts
    print("\n".join(L))
    return 0


# ------------------------------------------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("cmd", choices=["warm", "s1", "s2", "s3", "ident", "englog", "summary", "plan"])
    ap.add_argument("--url", default="http://127.0.0.1:8091")
    ap.add_argument("--model", default="")
    ap.add_argument("--run-id", default="", help="prompt key (default: random); the window passes one per window")
    ap.add_argument("--label", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--engine-log", default="")
    ap.add_argument("--server-log", default="")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--poll", type=float, default=1.0, help="/metrics poll interval (s)")
    ap.add_argument("--reps", type=int, default=2)
    ap.add_argument("--long-tok", type=int, default=55000)
    ap.add_argument("--mid-tok", type=int, default=15000, help="s1 warm request: ~mid-warm new tokens (< YIELD_SHORT)")
    ap.add_argument("--warm-tok", type=int, default=10000, help="s1 prime (well above the 8192 message checkpoint)")
    ap.add_argument("--short-tok", type=int, default=2000)
    ap.add_argument("--delay", type=float, default=1.5)
    ap.add_argument("--read-tok", type=int, default=100000)
    ap.add_argument("--read3-tok", type=int, default=60000)
    ap.add_argument("--counts", default="2,4")
    ap.add_argument("--decoders", type=int, default=4)
    ap.add_argument("--decode-tokens", type=int, default=4000)
    ap.add_argument("--alone", type=float, default=15.0)
    ap.add_argument("--mid-delay", type=float, default=8.0)
    ap.add_argument("--tail", type=float, default=3.0)
    ap.add_argument("--gap", type=float, default=3.0)
    ap.add_argument("--no-solo", dest="solo", action="store_false")
    ap.add_argument("--hook-alone", default="", help="s2: command run (background) when the streams' alone window starts")
    ap.add_argument("--hook-read", default="", help="s2: command run (background) when the overlapped read is sent")
    ap.add_argument("--hook-wait", type=float, default=240.0, help="s2: seconds to wait for the hooks after the streams end")
    ap.add_argument("--hook-alone-wait", type=float, default=120.0,
                    help="s2: seconds to wait for the alone hook to finish before the read (and its hook) start")
    ap.add_argument("--dir", default="")
    ap.add_argument("--arms", default="")
    ap.add_argument("--base", default="PROD")
    ap.add_argument("--tag", default="", help="summary: the window's label prefix (bench_concurrency labels <tag>-<arm>-conc)")
    a = ap.parse_args()
    a.url = a.url.rstrip("/")
    a.run_id = a.run_id or f"r{random.getrandbits(48):012x}"
    port = urllib.parse.urlsplit(a.url).port
    if a.cmd not in ("summary", "englog", "plan") and port == 8090:
        say("refusing port 8090 (production): test servers run on 127.0.0.1:8091")
        return 2
    if a.cmd == "summary":
        return summary(a)
    if a.cmd == "englog":
        r = eng_stats(seg(a.engine_log), seg(a.server_log))
        if a.out:
            json.dump(r, open(a.out, "w"), indent=1)
        say(f"==> englog: {json.dumps(r)[:600]} INFO")
        return 0
    plans = {"warm": lambda a: ["warm: 1 request, 8 tokens"], "ident": plan_ident, "s1": plan_s1, "s2": plan_s2, "s3": plan_s3}
    if a.cmd == "plan" or a.dry_run:
        for c in (plans if a.cmd == "plan" else [a.cmd]):
            for ln in plans[c](a):
                say(f"  [{c}] {ln} -> {a.url} (run id {a.run_id})")
        return 0
    m = model_of(a)
    t0 = time.time()
    res, rc = {}, 0
    try:     # each scenario fills res as it goes: on a timeout (window: timeout -s INT) what is done is kept, "partial"
        {"warm": warm, "s1": s1, "s2": s2, "s3": s3, "ident": ident}[a.cmd](a, m, res)
    except KeyboardInterrupt:
        res["partial"], rc = "interrupted (timeout / INT)", 130
        say(f"==> {a.cmd}: interrupted, partial results kept FAIL")
    except Exception as e:  # noqa: BLE001 - keep what is there
        res["partial"], rc = f"{type(e).__name__}: {e}"[:300], 1
        say(f"==> {a.cmd}: {res['partial']} - partial results kept FAIL")
    if a.cmd == "s1" and "reps" in res and "warm15" not in res:
        res.update(s1_medians(res["reps"]))
    res.update(cmd=a.cmd, label=a.label, run_id=a.run_id, url=a.url, model=m, wall_s=round(time.time() - t0, 1),
               args={k: v for k, v in vars(a).items() if k not in ("cmd",)})
    if a.out:
        json.dump(res, open(a.out, "w"), indent=1, default=str)
    say(f"(perf3_bench {a.cmd}: {res['wall_s']} s{', PARTIAL' if res.get('partial') else ''})")
    return rc


if __name__ == "__main__":
    sys.exit(main())

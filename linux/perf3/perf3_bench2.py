#!/usr/bin/env python3
"""perf3_bench2.py - perf3_bench.py plus the live BDROP test 'bdrop' (window-decide2.sh).  Every other subcommand is
perf3_bench.py's own (this file imports it and hands them over unchanged).  A separate file only because window 1
(window-decide.sh) was running perf3_bench.py while this was written: fold 'bdrop' into perf3_bench.py afterwards.
Standard library only; talks to ONE test server (127.0.0.1:8091 by default; port 8090 = production is refused).

  bdrop   BDROP live (engine p1pace: "strata batch: BDROP <slot>: the paused read it held (<n> tokens) was given up";
          server Strata-143-win drop_part / free_park).  Phase 1: a cold ~--long-tok read starts, --delay s later
          --shorts cold requests of ~--short-tok tokens (each < STRATA_YIELD_SHORT 8192 new) arrive, so the long read
          gives way into a park slot (server.out: '[strata] read yield: gave way at N tokens, slot S holds it'); the
          moment that line shows, the long read's HTTP connection is shut down (FIN, both directions: the server's
          client watcher sees the hang-up within 0.5 s and cancels the request while its read is still parked).
          Phase 2 (once the BDROP line for S is in the engine log, or after --drop-wait s): phase 1's long prompt again
          (S holds its first N tokens as a cache, so the server admits it into S and its give-way parks in S) + new cold
          shorts; a give-way into another slot is hung up and phase 2 tried again (--p2-tries, within --budget s).
          PASS: the engine log shows 'BDROP S: the paused read it held ... was given up' after phase 1 started, server.out
          shows a later successful give-way INTO S (phase 2), and server.out has no "read yield: the engine did not take
          slot S" refusal after phase 1 started.  WEAK (PASS-weak): all that, but phase 2 gave way only into other slots
          (S never re-asked).  INCONCLUSIVE: phase 1 never gave way (nothing to drop).  The evidence lines are printed
          as '==> bdrop evidence: ...'.  A FAIL without the BDROP line: look for 'nothing dropped' / 'BDROP ignored'
          lines (the read may have resumed before the hang-up landed) before blaming BDROP.
  bdrop --self-test   the verdict logic on synthetic log lines (no network).
  python3 perf3_bench2.py bdrop --url http://127.0.0.1:8091 --engine-log ENG --server-log SRV --run-id X --out bdrop.json
"""
import argparse, http.client, json, re, socket, sys, threading, time, urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))   # (python -I leaves the script's directory off sys.path)
import perf3_bench as P                                     # noqa: E402

YIELD_RE = re.compile(r"\[strata\] read yield: gave way at ([\d,]+) tokens, slot (\d+) holds it")
REFUSE_RE = re.compile(r"\[strata\] read yield: the engine did not take slot (\d+)")
GIVEN_RE = re.compile(r"strata batch: BDROP (\d+): the paused read it held \((\d+) tokens\) was given up")
NOTHING_RE = re.compile(r"strata trace: BDROP (\d+): nothing dropped|strata batch: BDROP ignored|read yield: BDROP (\d+) not sent")


def say(m):
    print(m, flush=True)


def tail(path, off):
    return P.seg(path, off, P.fsize(path))


def verdict(e1, s1, s2, slot):
    """e1 / s1: engine / server lines from phase 1's start on, s2: server lines from phase 2's start on, slot: the park
    slot phase 1's read gave way into (None: it never gave way).  -> (verdict, why, evidence lines).
    PASS needs a phase-2 give-way into the SAME slot S (S is asked for a BYIELD again after its BDROP) and no refusal of
    S; a later give-way only into other slots is WEAK (S was never re-asked: the no-refusal check says nothing)."""
    ev, why = [], []
    if slot is None:
        return "INCONCLUSIVE", ["phase 1: the long read never gave way (no park slot, nothing to drop)"], ev
    given = [ln for ln in e1 if (m := GIVEN_RE.search(ln)) and int(m.group(1)) == slot]
    ev += [ln.strip() for ln in given[:2]]
    if not given:
        why.append(f"no 'BDROP {slot}: the paused read it held ... was given up' line in the engine log")
        ev += [ln.strip() for ln in e1 + s1 if NOTHING_RE.search(ln)][:3]
    later = [ln for ln in s2 if YIELD_RE.search(ln)]
    into_s = [ln for ln in later if int(YIELD_RE.search(ln).group(2)) == slot]
    ev += [ln.strip() for ln in (into_s or later)[:2]]
    if not later:
        why.append("phase 2: no later successful give-way in server.out")
    refused = [ln for ln in s1 if (m := REFUSE_RE.search(ln)) and int(m.group(1)) == slot]
    ev += [ln.strip() for ln in refused[:3]]
    if refused:
        why.append(f"server.out: {len(refused)} 'did not take slot {slot}' refusal(s)")
    if why:
        return "FAIL", why, ev
    if not into_s:
        return "WEAK", [f"phase 2 gave way only into slot(s) {sorted({int(YIELD_RE.search(ln).group(2)) for ln in later})}, "
                        f"never into {slot} again: S not re-asked (PASS-weak)"], ev
    return "PASS", why, ev


class Held:
    """One streamed chat request on its own socket, so another thread can hang it up (shutdown -> FIN at once; a
    close() from another thread while the reader blocks in recv() would not send it)."""

    def __init__(self, url, b, timeout=900):
        u = urllib.parse.urlsplit(url)
        self.c = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=timeout)
        self.b, self.r, self.cut = b, {"t_send": None, "t_first": None, "t_end": None, "err": None, "usage": None,
                                       "finish": None, "chars": 0, "hung_up": None}, threading.Event()
        self.th = threading.Thread(target=self.run, daemon=True)

    def start(self):
        self.c.connect()
        self.sock = self.c.sock
        self.th.start()
        return self

    def run(self):
        r = self.r
        r["t_send"] = time.time()
        try:
            self.c.request("POST", "/v1/chat/completions", body=json.dumps(self.b).encode(),
                           headers={"Content-Type": "application/json"})
            f = self.c.getresponse()
            for raw in f:
                if not raw.startswith(b"data:"):
                    continue
                pl = raw[5:].strip()
                if pl == b"[DONE]":
                    break
                try:
                    j = json.loads(pl)
                except ValueError:
                    continue
                for ch in j.get("choices") or []:
                    d = ch.get("delta") or {}
                    t = (d.get("reasoning_content") or "") + (d.get("content") or "")
                    if t and r["t_first"] is None:
                        r["t_first"] = time.time()
                    r["chars"] += len(t)
                    r["finish"] = ch.get("finish_reason") or r["finish"]
                if j.get("usage"):
                    r["usage"] = j["usage"]
        except Exception as e:  # noqa: BLE001 - after the hang-up an error is the expected end
            if not self.cut.is_set():
                r["err"] = f"{type(e).__name__}: {e}"[:300]
        r["t_end"] = time.time()

    def hang_up(self):
        self.cut.set()
        self.r["hung_up"] = time.time()
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError as e:
            self.r["hang_up_err"] = str(e)[:200]
        try:
            self.sock.close()
        except OSError:
            pass


def wait_line(path, off, rx, limit, stop=None, pred=None):
    """The first line after byte `off` of `path` that matches rx (and pred(match)), polled every 50 ms for `limit` s;
    stop(): give up early.  -> (match, line) or (None, None)."""
    t0 = time.time()
    while time.time() - t0 < limit:
        for ln in tail(path, off):
            m = rx.search(ln)
            if m and (pred is None or pred(m)):
                return m, ln
        if stop is not None and stop():
            for ln in tail(path, off):      # (one last look)
                m = rx.search(ln)
                if m and (pred is None or pred(m)):
                    return m, ln
            return None, None
        time.sleep(0.05)
    return None, None


def shorts(a, m, key):
    """--shorts cold requests of ~--short-tok tokens (each under YIELD_SHORT new), in the background."""
    return [P.run_bg(P.request, a.url, P.body(m, P.convo(f"{key}/short{i}", a.short_tok) + [P.ASK], 32))
            for i in range(a.shorts)]


def bdrop(a, m, out):
    if not a.server_log or not a.engine_log:
        raise ValueError("bdrop needs --server-log and --engine-log (the evidence is in them)")
    k = f"{a.run_id}/bdrop"
    t_start = time.time()
    s0, e0 = P.fsize(a.server_log) or 0, P.fsize(a.engine_log) or 0
    out["phase1"] = p1 = {"t0": round(time.time(), 3)}
    say(f"  [bdrop] phase 1: cold ~{a.long_tok} read, +{a.delay} s {a.shorts} cold ~{a.short_tok} request(s); the read is "
        f"hung up the moment it gives way")
    h = Held(a.url, P.body(m, P.convo(k + "/long1", a.long_tok) + [P.ASK], 16)).start()
    time.sleep(a.delay)
    sh = shorts(a, m, k + "/p1")
    ym, yl = wait_line(a.server_log, s0, YIELD_RE, a.yield_wait, stop=lambda: h.r["t_end"] is not None)
    slot = None
    if ym:
        h.hang_up()
        slot = int(ym.group(2))
        p1.update(yield_line=yl.strip(), slot=slot, at_tokens=int(ym.group(1).replace(",", "")),
                  hung_up_after_yield_s=round(h.r["hung_up"] - p1["t0"], 3))
        say(f"  [bdrop] phase 1: gave way into slot {slot} ({yl.strip()}); long read hung up")
    else:
        h.hang_up()
        say(f"  [bdrop] phase 1: no give-way within {a.yield_wait} s (the long read "
            f"{'ended' if h.r['t_end'] else 'still ran'}); hung up anyway")
    h.th.join(60)
    for t, _ in sh:
        t.join(300)
    p1["long"] = {k_: (round(v, 3) if isinstance(v, float) else v) for k_, v in h.r.items() if k_ != "usage"}
    p1["shorts"] = [P.slim(b.get("r") or {}) for _, b in sh]
    if slot is not None:
        dm, dl = wait_line(a.engine_log, e0, GIVEN_RE, a.drop_wait, pred=lambda mm: int(mm.group(1)) == slot)
        p1["bdrop_line"] = dl.strip() if dl else None
        p1["bdrop_seen_after_s"] = round(time.time() - p1["t0"], 2)
        say(f"  [bdrop] phase 1: engine BDROP line for slot {slot}: {dl.strip() if dl else 'NOT SEEN within ' + str(a.drop_wait) + ' s'}")
    time.sleep(a.settle)
    # ---- phase 2: a new read gives way; S must take a BYIELD again.  Try 1 sends phase 1's long prompt again: S holds
    # its first N tokens as a cache (slot_held), so the server's pick_slot admits it into S (the longest held prefix) and
    # its give-way parks in its own slot S.  A give-way into another slot T: that read is hung up (T's BDROP, harmless)
    # and phase 2 is tried again (up to --p2-tries, within --budget s of the start).
    s1, e1 = P.fsize(a.server_log) or 0, P.fsize(a.engine_log) or 0
    out["phase2"] = p2 = {"t0": round(time.time(), 3), "tries": []}
    p2["slot"], p2["yield_line"] = None, None
    for i in range(a.p2_tries):
        left = a.budget - (time.time() - t_start)
        if i and left < a.yield_wait + 30:
            say(f"  [bdrop] phase 2: no time for try {i + 1} ({left:.0f} s of --budget left)")
            break
        so = P.fsize(a.server_log) or 0
        tr = {"try": i + 1, "t0": round(time.time(), 3)}
        p2["tries"].append(tr)
        say(f"  [bdrop] phase 2 try {i + 1}: phase 1's ~{a.long_tok} prompt again (S={slot} holds its start) + {a.shorts} cold short(s)")
        h2 = Held(a.url, P.body(m, P.convo(k + "/long1", a.long_tok) + [P.ASK], 16)).start()
        time.sleep(a.delay)
        sh2 = shorts(a, m, f"{k}/p2t{i + 1}")
        ym2, yl2 = wait_line(a.server_log, so, YIELD_RE, a.yield_wait, stop=lambda: h2.r["t_end"] is not None)
        tr["slot"] = int(ym2.group(2)) if ym2 else None
        tr["yield_line"] = yl2.strip() if yl2 else None
        if ym2 and slot is not None and tr["slot"] != slot:
            h2.hang_up()                            # (a give-way elsewhere: free that read, try again)
            say(f"  [bdrop] phase 2 try {i + 1}: gave way into slot {tr['slot']}, not {slot}; hung up, trying again")
        h2.th.join(600)
        for t, _ in sh2:
            t.join(300)
        tr["long"] = {k_: (round(v, 3) if isinstance(v, float) else v) for k_, v in h2.r.items() if k_ != "usage"}
        tr["shorts"] = [P.slim(b.get("r") or {}) for _, b in sh2]
        if ym2 and (p2["slot"] is None or tr["slot"] == slot):
            p2["slot"], p2["yield_line"] = tr["slot"], tr["yield_line"]
        if ym2 and (slot is None or tr["slot"] == slot):
            say(f"  [bdrop] phase 2 try {i + 1}: gave way into slot {tr['slot']}{' (S again)' if tr['slot'] == slot else ''}; "
                f"the read ran to its end{' (err ' + str(h2.r['err']) + ')' if h2.r['err'] else ''}")
            break
        if not ym2:
            say(f"  [bdrop] phase 2 try {i + 1}: no give-way within {a.yield_wait} s")
        time.sleep(a.settle)
    time.sleep(1.0)
    v, why, ev = verdict(tail(a.engine_log, e0), tail(a.server_log, s0), tail(a.server_log, s1), slot)
    errs = [x.get("err") for x in p1["shorts"] + [y for tr in p2["tries"] for y in tr["shorts"]] if x.get("err")]
    errs += [tr["long"]["err"] for tr in p2["tries"] if tr["long"].get("err") and not tr["long"].get("hung_up")]
    if errs:
        why.append(f"request errors {errs[:2]}")
        v = "FAIL" if v in ("PASS", "WEAK") else v
    out.update(verdict=v, why=why, evidence=ev, same_slot_again=(p2["slot"] == slot) if slot is not None and p2["slot"] is not None else None,
               engine_log_from=e0, server_log_from=s0, phase2_server_log_from=s1)
    for ln in ev:
        say(f"==> bdrop evidence: {ln[:300]} INFO")
    say(f"==> bdrop: phase 1 gave way into slot {slot}, "
        f"BDROP {'seen' if p1.get('bdrop_line') else 'not seen'}; phase 2 gave way into slot {p2['slot']}"
        f"{' (the same slot again)' if out['same_slot_again'] else ''} after {len(p2['tries'])} try/tries"
        f"{'; ' + '; '.join(why) if why else ''} {v}")
    return out


def self_test():
    E = ["strata batch: BDROP 8: the paused read it held (11264 tokens) was given up; the slot keeps them as a cache"]
    Y = ["[strata] read yield: gave way at 10,752 tokens, slot 8 holds it"]
    R = ["[strata] read yield: the engine did not take slot 8 (later)"]
    Y2 = ["[strata] read yield: gave way at 9,216 tokens, slot 11 holds it"]
    cases = [("pass", verdict(E, Y, Y, 8)[0], "PASS"), ("no park", verdict([], [], [], None)[0], "INCONCLUSIVE"),
             ("no BDROP", verdict([], Y, Y, 8)[0], "FAIL"), ("other slot's BDROP", verdict(E, Y, Y, 9)[0], "FAIL"),
             ("refused", verdict(E, Y + R, Y, 8)[0], "FAIL"), ("no later yield", verdict(E, Y, [], 8)[0], "FAIL"),
             ("refusal of another slot", verdict(E, Y + ["[strata] read yield: the engine did not take slot 3 (final)"], Y, 8)[0], "PASS"),
             ("phase 2 into another slot only", verdict(E, Y + Y2, Y2, 8)[0], "WEAK"),
             ("phase 2 elsewhere, then S", verdict(E, Y + Y2 + Y, Y2 + Y, 8)[0], "PASS")]
    bad = [f"{n}: {g} (want {w})" for n, g, w in cases if g != w]
    say(f"==> bdrop self-test: {len(cases) - len(bad)}/{len(cases)} cases {'PASS' if not bad else 'FAIL ' + '; '.join(bad)}")
    return 0 if not bad else 1


def main():
    if len(sys.argv) < 2 or sys.argv[1] != "bdrop":
        return P.main()                          # every other subcommand: perf3_bench.py's, unchanged
    ap = argparse.ArgumentParser(description="perf3_bench2 bdrop: the live BDROP test (see the module doc)")
    ap.add_argument("cmd", choices=["bdrop"])
    ap.add_argument("--url", default="http://127.0.0.1:8091")
    ap.add_argument("--model", default="")
    ap.add_argument("--run-id", default="")
    ap.add_argument("--label", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--engine-log", default="")
    ap.add_argument("--server-log", default="")
    ap.add_argument("--long-tok", type=int, default=80000)
    ap.add_argument("--short-tok", type=int, default=7000, help="each short request's tokens (< YIELD_SHORT 8192 new)")
    ap.add_argument("--shorts", type=int, default=3, help="short requests at once (a burst keeps the read parked longer: "
                    "3 x ~7K ~ 4-5 s parked, room for the hang-up to land while it is parked)")
    ap.add_argument("--p2-tries", type=int, default=3, help="phase 2 tries until a give-way into the same slot S")
    ap.add_argument("--budget", type=float, default=270.0, help="s from the start: no phase-2 try begins that cannot end in it "
                    "(window-decide2.sh caps the step at 300 s)")
    ap.add_argument("--delay", type=float, default=2.0, help="s between the long read and the shorts")
    ap.add_argument("--yield-wait", type=float, default=40.0)
    ap.add_argument("--drop-wait", type=float, default=30.0)
    ap.add_argument("--settle", type=float, default=2.0)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    a.url = a.url.rstrip("/")
    a.run_id = a.run_id or f"r{int(time.time() * 1000) & 0xffffffffffff:012x}"
    if urllib.parse.urlsplit(a.url).port == 8090:
        say("refusing port 8090 (production): test servers run on 127.0.0.1:8091")
        return 2
    n_short = len(P.convo("x", a.short_tok)) * P.MSG_TOK
    if n_short >= P.YIELD_SHORT:
        say(f"--short-tok {a.short_tok} makes ~{n_short} tokens >= YIELD_SHORT {P.YIELD_SHORT}: no give-way would happen")
        return 2
    if a.dry_run:
        say(f"  [bdrop] phase 1: cold ~{len(P.convo('x', a.long_tok)) * P.MSG_TOK} tok read (max_tokens 16) on its own socket, "
            f"+{a.delay} s {a.shorts} cold ~{n_short} tok request(s) (max_tokens 32); on '[strata] read yield: gave way at "
            f"N tokens, slot S holds it' in {a.server_log or '<server.out>'} (wait <= {a.yield_wait:.0f} s) the long read is shut "
            f"down (FIN); wait <= {a.drop_wait:.0f} s for 'strata batch: BDROP S: the paused read it held' in "
            f"{a.engine_log or '<engine.log>'}; phase 2 (<= {a.p2_tries} tries, budget {a.budget:.0f} s): phase 1's long prompt "
            f"again (cache in S -> admitted into S) + cold shorts, a new give-way; PASS = BDROP S given up + a later give-way "
            f"INTO S + no 'did not take slot S' (a give-way only elsewhere: WEAK) -> {a.url} (run id {a.run_id})")
        return 0
    m = P.model_of(a)
    t0 = time.time()
    res, rc = {}, 0
    try:
        bdrop(a, m, res)
        rc = 0 if res.get("verdict") in ("PASS", "WEAK", "INCONCLUSIVE") else 1
    except KeyboardInterrupt:
        res["partial"], rc = "interrupted (timeout / INT)", 130
        say("==> bdrop: interrupted, partial results kept FAIL")
    except Exception as e:  # noqa: BLE001
        res["partial"], rc = f"{type(e).__name__}: {e}"[:300], 1
        say(f"==> bdrop: {res['partial']} - partial results kept FAIL")
    res.update(cmd="bdrop", label=a.label, run_id=a.run_id, url=a.url, model=m, wall_s=round(time.time() - t0, 1),
               args={k: v for k, v in vars(a).items() if k != "cmd"})
    if a.out:
        json.dump(res, open(a.out, "w"), indent=1, default=str)
    say(f"(perf3_bench2 bdrop: {res['wall_s']} s{', PARTIAL' if res.get('partial') else ''})")
    return rc


if __name__ == "__main__":
    sys.exit(main())

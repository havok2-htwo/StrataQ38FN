#!/usr/bin/env python3
"""l7_summary.py - the readout of the l7 window (window-l7.sh, README-l7.md; rules pre-registered 2026-12-05 before any
data of this window).  L7 = Strata/engine/strata-212q50-l7-b873f022 (sha256 d6fe7648; branch g3-212-q50-l7 = production's
l6 source 75c2f059 + the l6i log commit 067269c0 + c48fb9eb, 35c77705 (test only), 66f66e3f, b873f022 (review fixes);
amended before any data, 2026-12-05; patches linux/patches/v0.2.12-l7/): the l6i log lines ('read
cuts', 'give-back split') + STRATA_CHECKS_FREE_DEFER=1 (off by default): main checkpoints a request drops and the pool does
not keep are destroyed on a bounded background thread.  New lines (the drop line in both switch states):
  'strata serve: checkpoint drop: where=<cold|giveback|other> main_before=N dropped=N pooled=N deferred=N sync_freed=N
      serve_ms=X zero_ms=Z queue=Q site=<...>'
  'strata serve: checkpoint free drain: site=S items=N mib=M ms=X'          (switch on: a RAM-floor gate drained the queue)
  'strata serve: checkpoint free queue full: site=S sync_freed=N queue=Q queue_mib=M'   (switch on: the queue refused)
  'strata batch: STRATA_CHECKS_FREE_DEFER=1 (a dropped checkpoint the pool does not keep ...)'   (startup, switch on)
Arms (all on production's l6 config, STRATA_GIVEBACK_MOVE=1 in it), timed in this FIXED order, each a fresh server:
  BASE, L7OFF, L7ON, BASE2, L7ON2, L7OFF2 (Codex-Astra #23681 / #23682: reverse order for the second ON / OFF pair)
    BASE / BASE2      production's binary strata-212q50-l6-75c2f059 + config exactly
    L7OFF / L7OFF2    the l7 binary, switch off (only the exe changed)
    L7ON / L7ON2      the l7 binary + STRATA_CHECKS_FREE_DEFER=1
  untimed: VL7ON (L7ON + STRATA_STATE_HASH=1), HBASE (BASE + STRATA_STATE_HASH=1)
Per timed arm: speed sanity, the gb bench (l6s_giveback_bench.py, unchanged: T2 turn / chain + full controls at 128K / 32K
x 5 (+ prime), the sibling cell 32K x 5), the P-B workload (diag_bench.py pb, unchanged: 12K N900 x 5), and the L7 cell
(l7_cold_bench.py: 'cold after many checkpoints' X and the control 'cold after <= 1 checkpoint' Y, 5 reps + prime).

Rules (README-l7.md "Pre-registration"; the constants below, not to be changed after data):
  (c) identity   every planned identity key - T2 turn / chain (size, class, rep incl. prime), sibling A2 / A3, P-B
                 (R, N, rep), the L7 cell (setup D, A_r / X_r / Y_r incl. the priming rep) - reply sha256 equal in all six
                 timed arms: a difference -> FAIL; a planned key missing in any of the six or no keys -> INCONCLUSIVE.
  (c) hash       VL7ON vs HBASE, the l6i window's logic unchanged (STATE_HASH every field but mtp, ple_prev included, the
                 bench's bounded picker |dL| <= 2; reply sha256 of the same keys).
  (drift)        per class: BASE vs BASE2 p50 within DRIFT_TOL (10 %: 10 x max <= 11 x min, compared exactly as decimal
                 fractions - amended before any data, 2026-12-05, Codex-Astra #23699: 100 vs 110 is within), else that class's (b''),
                 (b-on) and (gain) are INCONCLUSIVE (the drift line itself INCONCLUSIVE).
  (b'')          the BUILD (switch off): per class p50(OFF pooled {L7OFF, L7OFF2}) <= p50(BASE pooled {BASE, BASE2}) x 1.05
                 + 10 ms, else FAIL.  n < POOL_MIN_N (10) pooled in OFF or BASE -> INCONCLUSIVE.
  (b-on)         the SWITCH: per class p50(ON pooled {L7ON, L7ON2}) <= p50(OFF pooled) x 1.05 + 10 ms AND p50(ON pooled)
                 <= p50(BASE pooled) x 1.05 + 10 ms, else FAIL.  n < 10 pooled in ON / OFF / BASE -> INCONCLUSIVE.
                 Classes ((b'') and (b-on)): T2 turn / chain prompt_ms and TTFT per size; the full give-back 'in X ms'
                 (own-checkpoint fulls) per size; sibling A2 / A3 TTFT and prompt_ms per size; P-B prompt_ms and TTFT per
                 (R, N); the L7 cell: 'cold after many checkpoints' X read_ms (engine prompt line) and TTFT, the control
                 'cold after <= 1 checkpoint' Y read_ms and TTFT (valid, non-prime reps; validity re-judged here per arm by
                 l7_cold_bench.judge(rec, mode_of(arm)): on the l7 binary X needs exactly one associated where=cold
                 site=offpath drop line with main_before / dropped >= 9 (ON: deferred >= 1), Y one with main_before <= 1;
                 amended before any data, 2026-12-05, Codex-Astra #23698).  INFO (Gemini-Neon #23700 / Codex-Astra #23701):
                 per timed arm and size the p50 copy_ms / lane_ms / discard_ms / rest_ms of exactly the scored fulls (each
                 full's give-back line matched to its split line by slot, tokens, total and copy_ms; BASE: copy_ms only).
  (gain)         primary: 'cold after many checkpoints' X read_ms p50: ON pooled <= OFF pooled - GAIN_MS (50 ms) -> PASS,
                 else INCONCLUSIVE (no gain shown); n < 10 pooled or the class's drift -> INCONCLUSIVE.  INFO: TTFT, and per
                 L7 arm the drop line's serve_ms / zero_ms / main_before / pooled / deferred, the park line's capture /
                 wait_ms.  The control cell must not regress: its (b-on) rule.
  (log)          L7ON / L7ON2: the startup line present, >= 1 'checkpoint drop' line with deferred >= 1, else FAIL.
                 VL7ON: the startup line present, else FAIL (deferred >= 1: INFO).  L7OFF / L7OFF2: no startup line, >= 1
                 drop line (printed in both switch states), every drop line deferred=0, no drain / queue full line, else
                 FAIL.  Every L7 arm: every drop / drain / queue full line parses, else FAIL; drain lines: INFO.
                 'no queue full' (amended before any data, 2026-12-05, Codex-Astra #23696): any valid 'checkpoint free
                 queue full' line in L7ON / L7ON2 / VL7ON -> FAIL.  Every L7 arm: the l6i lines ('give-back split', 'read
                 cuts') as the l6i window judged them (l6i_summary.log_rule: every line parses, parts consistent, every
                 give-back line paired with its split line, >= 1 of each when give-back / prompt lines exist), else FAIL.
                 The l6i telemetry proof (>= 1 complete P-B 12K N900 read cuts line with a 'message' cut ck=ok between two
                 batched parts, n = the request's prompt tokens) is REQUIRED in at least one of L7ON / L7ON2, else
                 INCONCLUSIVE (as in the l6i window; amended before any data, 2026-12-05, Codex-Astra #23696).
                 BASE / BASE2 / HBASE: 0 split, read cuts, drop, drain, queue full and startup lines, else FAIL.
                 Every arm: GB_RE matches every give-back line, else FAIL.
  (global)       per arm: MMQ in place 48 of 48, the GIVEBACK_DIRECT and GIVEBACK_MOVE startup lines, one power.limit (and
                 one across arms), no engine restart, timed arms' speed within 15 % of BASE, a planned arm with data
                 (timed: gb.json, pb.json and ck.json) -> else INCONCLUSIVE.  'CUDA error' / 'restoring slot N failed': in an
                 L7 arm -> FAIL, in BASE / BASE2 / HBASE -> INCONCLUSIVE.
  Verdict        '==> decide L7 (l7, STRATA_CHECKS_FREE_DEFER): PASS / FAIL / INCONCLUSIVE'; FAIL if any rule FAILs, else
                 INCONCLUSIVE if any is INCONCLUSIVE, else PASS (PASS only if every rule passed, the gain included).
  --base-gate DIR  after BASE: the l6i gate (gb.json + probe, MMQ, >= 1 valid turn / chain / own full per size, sibling,
                 P-B) + ck.json with ALL planned counted reps (--reps) valid for the many cell AND the control (A >= 9
                 checkpoints, X / Y their own cold 500-1500-token prompt lines; amended before any data, 2026-12-05) + 0 l6i
                 / l7 lines (production's binary).
  --scan LOG [--on | --off]   the (log) scans of one engine log (rc 0; the deploy's log gate).
  --self-test    synthetic 8-arm windows through every rule; the real l6i window's L6I log through the l6i-line scan.
"""
import argparse, contextlib, importlib.util, io, json, re, shutil, sys, tempfile
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _load(name, fn):
    sp = importlib.util.spec_from_file_location(name, HERE / fn)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


L6 = _load("l6i_summary", "l6i_summary.py")       # (unchanged) the l6i rules, scan, Arm; it loads l6s_summary.py
S = L6.S
GB = L6.GB
CKB = _load("l7_cold_bench", "l7_cold_bench.py")  # the L7 cell's parsers and validity

# ---- pre-registered (README-l7.md, 2026-12-05, before any data) - do not change after data ------------------------------
TIMED = ("BASE", "L7OFF", "L7ON", "BASE2", "L7ON2", "L7OFF2")
UNTIMED = ("VL7ON", "HBASE")
POOL = {"BASE": ("BASE", "BASE2"), "OFF": ("L7OFF", "L7OFF2"), "ON": ("L7ON", "L7ON2")}
L7_ARMS = ("L7OFF", "L7ON", "L7ON2", "L7OFF2", "VL7ON")   # the l7 binary
ON_ARMS = ("L7ON", "L7ON2")                               # timed, switch on
OFF_ARMS = ("L7OFF", "L7OFF2")
BASE_ARMS = ("BASE", "BASE2", "HBASE")                    # production's l6 binary
B_TOL, B_ABS_MS = 0.05, 10.0                              # (b'') / (b-on): p50 <= ref x 1.05 + 10 ms
POOL_MIN_N = 10                                           # pooled n per group (5 + 5)
DRIFT_TOL = 0.10                                          # (drift) BASE vs BASE2 p50: max / min - 1 <= 0.10
GAIN_MS = 50.0                                            # (gain) ON pooled p50 <= OFF pooled p50 - 50 ms
SPEED_TOL = 0.15
MMQ_WANT = (48, 48)
DIRECT_STARTUP = (1, 0, 1)
HASH_EXCLUDE = ("mtp",)
CLASSES = ("turn", "chain")
U_GROUPS = ("T2", "FULL", "SIB-A2", "SIB-A3")
U_NAME = {"T2": "T2 turn / chain", "FULL": "full A", "SIB-A2": "sibling A2", "SIB-A3": "sibling A3"}
VERDICT = "==> decide L7 (l7, STRATA_CHECKS_FREE_DEFER):"
CK_CELLS = {"many": ("x", "many_valid", "cold after many checkpoints X"), "ctl": ("y", "ctl_valid", "cold after <= 1 checkpoint Y (control)")}

f, med, kname, load = L6.f, L6.med, L6.kname, L6.load
SPLIT_TOL = 0.051                                         # a full's give-back line vs its split line: total / copy_ms (both %.1f)


def drift_within(a_, b_):
    """(drift) amended before any data, 2026-12-05 (Codex-Astra #23699): max / min - 1 <= DRIFT_TOL compared exactly - 10 x
    max <= 11 x min on the decimal values (Fraction of repr), so 100 vs 110 is within and no float rounding decides"""
    lo, hi = sorted((Fraction(repr(float(a_))), Fraction(repr(float(b_)))))
    tol = Fraction(repr(DRIFT_TOL))
    return lo > 0 and hi <= lo * (1 + tol)


# ---- the L7 lines of one engine log -----------------------------------------------------------------------------------------
def scan7(path):
    r = {"exists": False, "startup": 0, "drops": [], "drains": [], "qfull": [], "bad": []}
    try:
        fh = open(path, "rb")
    except OSError:
        return r
    r["exists"] = True
    with fh:
        for raw in fh:
            s = raw.decode(errors="replace").rstrip("\n")
            if CKB.DEFER_STARTUP_RE.search(s):
                r["startup"] += 1
                continue
            if "STRATA_CHECKS_FREE_DEFER=1 (" in s:
                r["bad"].append(("startup line does not parse", s[-200:]))
                continue
            for pre, fn, key in (("strata serve: checkpoint drop:", CKB.parse_drop, "drops"),
                                 ("strata serve: checkpoint free drain:", CKB.parse_drain, "drains"),
                                 ("strata serve: checkpoint free queue full:", CKB.parse_qfull, "qfull")):
                if pre in s:
                    x = fn(s)
                    if x is None:
                        r["bad"].append((f"{key[:-1] if key != 'qfull' else 'queue full'} line does not parse", s[-200:]))
                    else:
                        r[key].append(x)
                    break
    return r


def log7_rule(name, t):
    """-> (status, text) of the L7 lines in one arm's log"""
    if not t["exists"]:
        return "INCONCLUSIVE", f"{name}: no engine.log"
    nd, nr, nq = len(t["drops"]), len(t["drains"]), len(t["qfull"])
    dfr = sum(1 for x in t["drops"] if x["deferred"] >= 1)
    cnt = f"startup {t['startup']}, drop lines {nd} (deferred >= 1: {dfr}), drain {nr}, queue full {nq}, bad {len(t['bad'])}"
    if name in BASE_ARMS:
        bad = t["startup"] + nd + nr + nq + len(t["bad"])
        return ("FAIL" if bad else "PASS"), f"{name} (production's binary): {cnt} (want all 0)"
    why = []
    if t["bad"]:
        why.append(f"{len(t['bad'])} line(s) do not parse: {t['bad'][0][0]} ('{t['bad'][0][1][-120:]}')")
    if name in ON_ARMS or name == "VL7ON":
        if t["startup"] < 1:
            why.append("no 'STRATA_CHECKS_FREE_DEFER=1 (...)' startup line")
        if name in ON_ARMS and dfr < 1:
            why.append("no 'checkpoint drop' line with deferred >= 1")
        if nq:   # (amended before any data, 2026-12-05, Codex-Astra #23696: 'no queue full' is a pre-registered gate)
            why.append(f"{nq} 'checkpoint free queue full' line(s) (sites {', '.join(sorted({x['site'] for x in t['qfull']}))}; "
                       f"sync_freed {sum(x['sync_freed'] for x in t['qfull'])}): the queue refused")
    elif name in OFF_ARMS:
        if t["startup"]:
            why.append(f"{t['startup']} startup line(s) with the switch off")
        if nd < 1:
            why.append("no 'checkpoint drop' line (the l7 binary prints it in both switch states)")
        if dfr:
            why.append(f"{dfr} drop line(s) with deferred >= 1 with the switch off")
        if nr or nq:
            why.append(f"drain {nr} / queue full {nq} line(s) with the switch off")
    return ("FAIL" if why else "PASS"), f"{name}: {cnt}" + (f"; {'; '.join(why)}" if why else "")


# ---- the window's arms ----------------------------------------------------------------------------------------------------
class Arm(L6.Arm):
    def __init__(self, d, name):
        super().__init__(d, name)
        self.ck = load(self.dir / "ck.json")
        self.t7 = scan7(self.dir / "engine.log")

    def ck_reps(self):
        """the L7 cell's reps, validity re-judged for THIS arm (l7_cold_bench.judge(rec, mode_of(name)): the drop-line
        attribution on the l7 binary; amended before any data, 2026-12-05, Codex-Astra #23698)"""
        if getattr(self, "_ckr", None) is None:
            self._ckr = [CKB.judge(dict(r), CKB.mode_of(self.name)) for r in ((self.ck or {}).get("reps") or [])]
        return self._ckr

    def gb_pairs(self):
        """the engine log's give-back lines in log order, each with ITS split line (the next split line with the same slot,
        tokens, total and copy_ms, +-0.05 ms) or None"""
        if getattr(self, "_gbp", None) is None:
            out = []
            try:
                fh = open(self.dir / "engine.log", "rb")
            except OSError:
                fh = None
            if fh is not None:
                with fh:
                    for raw in fh:
                        s_ = raw.decode(errors="replace").rstrip("\n")
                        if all(z in s_ for z in L6.GB_ANY):
                            m_ = GB.GB_RE.search(s_)
                            if m_:
                                out.append({"slot": int(m_.group(1)), "tokens": int(m_.group(2)), "total_ms": float(m_.group(4)),
                                            "copy_ms": float(m_.group(6)) if m_.group(6) else None, "split": None})
                        elif "give-back split" in s_:
                            y = L6.parse_split(s_)
                            if y is None:
                                continue
                            for g in reversed(out[-8:]):
                                if g["split"] is None and g["slot"] == y["slot"] and g["tokens"] == y["tokens"] \
                                        and abs(g["total_ms"] - y["total_ms"]) <= SPLIT_TOL and g["copy_ms"] is not None \
                                        and abs(g["copy_ms"] - y["copy_ms"]) <= SPLIT_TOL:
                                    g["split"] = y
                                    break
            self._gbp = out
        return self._gbp

    def full_splits(self, size):
        """(INFO, Gemini-Neon #23700 / Codex-Astra #23701; amended before any data, 2026-12-05) exactly the scored fulls
        (fulls_own), each with ITS split line: every full of gb.json sizes[size].full (rep order) is matched to its own
        give-back line in the log (in log order: slot, tokens, total +-0.05 ms, copy_ms +-0.05 ms), and that line's split
        line is taken - never a split line selected by a token range -> [(scored full, split or None)]"""
        S_ = (self.gb or {}).get("sizes", {}).get(str(size)) or {}
        allf = sorted((x for x in S_.get("full", []) if x.get("gb")), key=lambda z: z.get("rep") if isinstance(z.get("rep"), int) else -1)
        scored = {id(x) for x in self.fulls_own(size)}
        P, cur, out = self.gb_pairs(), 0, []
        for x in allf:
            g, hit = x["gb"], None
            if g.get("copy_ms") is not None:
                for i in range(cur, len(P)):
                    y = P[i]
                    if y["slot"] == g.get("slot") and y["tokens"] == g.get("tokens") and abs(y["total_ms"] - g["total_ms"]) <= SPLIT_TOL \
                            and y["copy_ms"] is not None and abs(y["copy_ms"] - g["copy_ms"]) <= SPLIT_TOL:
                        hit = i
                        break
            if hit is not None:
                cur = hit + 1
            if id(x) in scored:
                out.append((x, None if hit is None else P[hit]["split"]))
        return out

    def ck_planned(self):
        if not self.ck:
            return set()
        try:
            reps = int(((self.ck.get("args") or {}).get("reps")) or 0)
        except ValueError:
            reps = 0
        return {("CK", "D", 0)} | {("CK", w, r) for r in range(reps + 1) for w in ("A", "X", "Y")}

    def ck_shas(self):
        d = {}

        def ok(it):
            return bool(it and it.get("ok") and it.get("sha")) and (it.get("completion_tokens") or 0) > 0
        if ok((self.ck or {}).get("setup")):
            d[("CK", "D", 0)] = self.ck["setup"]["sha"]
        for r in self.ck_reps():
            for w in ("a", "x", "y"):
                if ok(r.get(w)):
                    d[("CK", w.upper(), r.get("rep"))] = r[w]["sha"]
        return d

    def id_all_planned(self):
        return self.id_planned() | self.ck_planned()

    def id_all_shas(self):
        return {**self.id_shas(), **self.ck_shas()}

    def k_ck(self, cell, what):
        """{rep: ms}: the L7 cell's counted reps (not prime, valid): X (many) / Y (ctl) read_ms (engine) or TTFT"""
        it, key, _ = CK_CELLS[cell]
        out = {}
        for r in self.ck_reps():
            if r.get("prime") or not r.get(key):
                continue
            y = r.get(it) or {}
            if what == "ttft":
                if y.get("ttft_s") is not None:
                    out[r.get("rep")] = y["ttft_s"] * 1000.0
            elif (y.get("prompt_line") or {}).get("read_ms") is not None:
                out[r.get("rep")] = float(y["prompt_line"]["read_ms"])
        return out

    def ck_drops(self, cell):
        """the counted reps' where=cold drop lines of X (many) / Y (ctl)"""
        it, key, _ = CK_CELLS[cell]
        return [d for r in self.ck_reps() if not r.get("prime") and r.get(key) for d in ((r.get(it) or {}).get("assoc_drop") or [])]

    def ck_parks(self, cell):
        it, key, _ = CK_CELLS[cell]
        return [p for r in self.ck_reps() if not r.get("prime") and r.get(key) for p in (r.get(it) or {}).get("park", [])]


def ktxt(k):
    if k[0] == "CK":
        return f"L7 cell {k[1]}{'' if k[1] == 'D' else ' rep ' + str(k[2])}"
    return L6.ktxt(k)


def summary(a):
    out = []

    def p(s=""):
        out.append(s)
    arms = a.arms.split()
    planned = (a.planned or a.arms).split()
    A = {n: Arm(a.dir, n) for n in arms}
    inc, fail, ok = [], [], []

    def put(st, tag):
        {"FAIL": fail, "INCONCLUSIVE": inc, "PASS": ok}[st].append(tag)

    def need(n):
        return n in A and A[n].gb is not None

    p(f"# L7 window summary (STRATA_CHECKS_FREE_DEFER){(' ' + a.tag) if a.tag else ''}")
    p("(l7: judged are (c) identity over the six timed arms and STATE_HASH VL7ON vs HBASE, (drift) BASE vs BASE2, (b'') the build "
      "(OFF pooled vs BASE pooled), (b-on) the switch (ON pooled vs OFF pooled and vs BASE pooled), (gain) the cold read after many "
      "checkpoints, (log) the L7 and l6i lines, (global) validity; README-l7.md 'Pre-registration')")
    p()
    p(f"arms run: {' '.join(arms)}; planned: {' '.join(planned)}")
    miss = [n for n in planned if not need(n)]
    if miss:
        p(f"==> (global) planned arm(s) without gb.json: {' '.join(miss)} INCONCLUSIVE")
        put("INCONCLUSIVE", f"(global) arm(s) without data: {' '.join(miss)}")
    for n in TIMED:
        for what, attr in (("pb.json (the P-B workload)", "pb"), ("ck.json (the L7 cell)", "ck")):
            if n in planned and n in A and getattr(A[n], attr) is None:
                p(f"==> (global) {n}: no {what} INCONCLUSIVE")
                put("INCONCLUSIVE", f"(global) {n} without {attr}.json")

    # ---- (global)
    p()
    p("## Validity per arm")
    p("arm | MMQ in place | GIVEBACK_DIRECT startup | GIVEBACK_MOVE startup | CHECKS_FREE_DEFER startup | power.limit | restarts | speed tok/s (vs BASE) | slot restore failed | CUDA error")
    p("--- | --- | --- | --- | --- | --- | --- | --- | --- | ---")
    base_speed = (A["BASE"].speed or {}).get("median_tok_s") if "BASE" in A else None
    all_limits = set()
    for n in arms:
        x = A[n]
        why = []
        if x.mmq() != MMQ_WANT:
            why.append(f"MMQ in place {x.mmq()}")
        if x.startup() != DIRECT_STARTUP:
            why.append(f"GIVEBACK_DIRECT startup {x.startup()}, want {DIRECT_STARTUP}")
        if not x.move_on:
            why.append(f"no 'STRATA_GIVEBACK_MOVE=1 (a give-back of all it holds ...)' startup line ({x.move_startup})")
        if len(x.limits) != 1:
            why.append(f"power.limit {sorted(x.limits) or 'none'}")
        all_limits |= x.limits
        if x.restarts:
            why.append(f"{x.restarts} engine restart line(s)")
        sp = (x.speed or {}).get("median_tok_s")
        rel = None if not sp or not base_speed else sp / base_speed - 1
        if n in TIMED:
            if sp is None:
                why.append("no speed sanity")
            elif rel is None:
                why.append("no BASE speed")
            elif abs(rel) > SPEED_TOL:
                why.append(f"speed {sp:.0f} tok/s {rel * 100:+.1f} % vs BASE (> {SPEED_TOL * 100:.0f} %)")
        p(f"{n} | {x.mmq()} | {x.startup()} | {'on' if x.move_on else x.move_startup} | {x.t7['startup']} | {sorted(x.limits)} | "
          f"{x.restarts} | {f(sp, 0)} ({'-' if rel is None else f'{rel * 100:+.1f} %'}) | {x.slotfail} | {x.cuda}")
        for nm, obj in (("gb", x.gb), ("pb", x.pb), ("ck", x.ck)):
            if obj is not None and obj.get("partial"):
                p(f"(note: {n} {nm}.json is partial: {obj.get('stop')})")
        st = "INCONCLUSIVE" if why else "PASS"
        p(f"==> (global) {n}: {'; '.join(why) if why else 'MMQ 48 of 48, startup lines, one power.limit, no restart' + (', speed within 15 %' if n in TIMED else '')} {st}")
        put(st, f"(global) {n}")
        for what, cnt, txt in (("CUDA error", x.cuda, x.cuda_text), ("slot restore failed", x.slotfail, x.slotfail_text)):
            if cnt:
                st = "FAIL" if n in L7_ARMS else "INCONCLUSIVE"
                p(f"==> (global) {what} {n}: {cnt} line(s) {st}")
                for t in txt[:3]:
                    p(f"    {t}")
                put(st, f"(global) {what} {n}")
    if len(all_limits) > 1:
        p(f"==> (global) power.limit differs between arms: {sorted(all_limits)} INCONCLUSIVE")
        put("INCONCLUSIVE", "(global) power.limit across arms")

    # ---- (log)
    p()
    p("## The log lines (l7 binary: L7OFF / L7ON / L7ON2 / L7OFF2 / VL7ON; production's binary: BASE / BASE2 / HBASE)")
    tele = {}
    for n in arms:
        st, txt = log7_rule(n, A[n].t7)
        p(f"==> (log) l7 lines {txt} {st}")
        put(st, f"(log) l7 lines {n}")
        sc = A[n].sc
        st, txt = L6.log_rule(n, sc, n in L7_ARMS, None)
        p(f"==> (log) l6i lines {txt} {st}")
        put(st, f"(log) l6i lines {n}")
        if n in L7_ARMS and sc["exists"]:
            if n in TIMED and A[n].pb is not None:
                okt, tt = L6.telemetry(sc, A[n].pb_recs())
                if n in ON_ARMS:
                    tele[n] = (okt, tt)
                p(f"==> info (log) {n} l6i {tt} INFO")
            t = A[n].t7
            if t["qfull"] and n not in ON_ARMS + ("VL7ON",):
                p(f"==> info (log) {n}: {len(t['qfull'])} 'checkpoint free queue full' line(s) (sites {', '.join(sorted({x['site'] for x in t['qfull']}))}; "
                  f"sync_freed {sum(x['sync_freed'] for x in t['qfull'])}) INFO")
            if t["drains"]:
                p(f"==> info (log) {n}: {len(t['drains'])} 'checkpoint free drain' line(s) (sites {', '.join(sorted({x['site'] for x in t['drains']}))}; "
                  f"items {sum(x['items'] for x in t['drains'])}, ms p50 {f(med([x['ms'] for x in t['drains']]), 2)}) INFO")
            dd = t["drops"]
            if dd:
                bw = {}
                for x in dd:
                    bw.setdefault(x["where"], []).append(x)
                p(f"==> info (log) {n} drop lines: " + "; ".join(
                    f"where={w} {len(v)} (dropped {sum(x['dropped'] for x in v)}, pooled {sum(x['pooled'] for x in v)}, deferred "
                    f"{sum(x['deferred'] for x in v)}, sync_freed {sum(x['sync_freed'] for x in v)}; serve_ms p50 {f(med([x['serve_ms'] for x in v]), 2)})"
                    for w, v in sorted(bw.items())) + " INFO")
    # the l6i telemetry proof, REQUIRED in at least one of L7ON / L7ON2 (amended before any data, 2026-12-05, Codex-Astra #23696)
    tok = [n for n in ON_ARMS if tele.get(n, (False,))[0]]
    st = "PASS" if tok else "INCONCLUSIVE"
    p(f"==> (log) l6i telemetry proof in L7ON / L7ON2 (>= 1 complete P-B {kname(L6.TELE_R)} N{L6.TELE_N} read cuts line with a "
      f"'message' cut ck=ok between two batched parts, n = the request's prompt tokens, in at least one): "
      + "; ".join(f"{n} {'confirmed' if tele.get(n, (False,))[0] else ('unconfirmed' if n in tele else 'no data')}" for n in ON_ARMS) + f" {st}")
    put(st, "(log) l6i telemetry proof L7ON / L7ON2")
    bad = {n: A[n].sc["gb_bad"] for n in arms if A[n].sc["gb_bad"]}
    nogb = [n for n in arms if A[n].sc["exists"] and A[n].sc["gb"] == 0]
    st = "FAIL" if bad else ("INCONCLUSIVE" if nogb or not arms else "PASS")
    p(f"==> (log) give-back line format: GB_RE matches every 'gave back ... tokens of this conversation' line "
      f"({', '.join(str(n) + ' ' + str(A[n].sc['gb'] - len(A[n].sc['gb_bad'])) + ' of ' + str(A[n].sc['gb']) for n in arms)})"
      + (f"; not matched: {'; '.join(f'{n}: {v[0][-120:]}' for n, v in bad.items())}" if bad else "")
      + (f"; no give-back line in {' '.join(nogb)}" if nogb else "") + f" {st}")
    put(st, "(log) give-back line format")

    # ---- (c) identity over the six timed arms
    p()
    p("## (c) identity and STATE_HASH")
    T = [n for n in TIMED]
    if all(need(n) for n in T):
        exp = set().union(*[A[n].id_all_planned() for n in T])
        sh = {n: A[n].id_all_shas() for n in T}
        missing = sorted((k for k in exp if any(k not in sh[n] for n in T)), key=str)
        common = sorted((k for k in exp if all(k in sh[n] for n in T)), key=str)
        diff = [k for k in common if len({sh[n][k] for n in T}) > 1]
        st = "FAIL" if diff else ("INCONCLUSIVE" if missing or not common else "PASS")
        grp = {g: sum(1 for k in common if k[0] == g) for g in ("T2", "SIB", "PB", "CK")}
        p(f"==> (c) identity {' / '.join(T)} (reply sha256): {len(common) - len(diff)} of {len(exp)} planned keys identical in all "
          f"six (T2 {grp['T2']}, sibling {grp['SIB']}, P-B {grp['PB']}, L7 cell {grp['CK']})"
          + (f"; differ: {', '.join(ktxt(k) + ' (' + '/'.join(sorted({n for n in T if sh[n][k] != sh['BASE'][k]})) + ' vs BASE)' for k in diff[:6])}" if diff else "")
          + (f"; missing in an arm ({len(missing)}): {', '.join(ktxt(k) + ' (' + '/'.join(n for n in T if k not in sh[n]) + ')' for k in missing[:6])}" if missing else "")
          + f" {st}")
        put(st, "(c) identity six timed arms")
    else:
        p(f"==> (c) identity {' / '.join(T)}: an arm without data INCONCLUSIVE")
        put("INCONCLUSIVE", "(c) identity: arm(s) missing")
    hash_rules(A, planned, p, put, need)

    # ---- (drift) / (b'') / (b-on) / (gain)
    p()
    p(f"## (drift) BASE vs BASE2 within {DRIFT_TOL * 100:.0f} %; (b'') OFF pooled <= BASE pooled x 1.05 + 10 ms; (b-on) ON pooled <= OFF "
      f"pooled x 1.05 + 10 ms and <= BASE pooled x 1.05 + 10 ms (pooled n >= {POOL_MIN_N})")
    gain_drift_ok = None
    if all(need(n) for n in T):
        cls_list = []
        szs = sorted(set().union(*[set(int(x) for x in str((A[n].gb.get("args") or {}).get("sizes") or "").split(",") if x.strip())
                                   for n in T]))
        for s_ in szs:
            for c in CLASSES:
                for w in ("prompt_ms", "ttft"):
                    cls_list.append((f"T2 {kname(s_)} {c} {w}", lambda x, s_=s_, c=c, w=w: x.k_t2(s_, c, w)))
            cls_list.append((f"full {kname(s_)} give-back total", lambda x, s_=s_: x.k_full(s_)))
        for s_ in sorted(set().union(*[set(A[n].sib_planned()) for n in T])):
            for which in ("a2", "a3"):
                for w in ("ttft", "prompt_ms"):
                    cls_list.append((f"sibling {kname(s_)} {which.upper()} {w}", lambda x, s_=s_, which=which, w=w: x.k_sib(s_, which, w)))
        for R, N in sorted({(k[1], k[2]) for n in T for k in A[n].pb_planned()}):
            for w in ("prompt_ms", "ttft"):
                cls_list.append((f"P-B {kname(R)} N{N} {w}", lambda x, R=R, N=N, w=w: x.k_pb(R, N, w)))
        for cell in ("many", "ctl"):
            for w in ("read_ms", "ttft"):
                cls_list.append((f"{CK_CELLS[cell][2]} {w}", lambda x, cell=cell, w=w: x.k_ck(cell, w)))
        for lbl, fn in cls_list:
            v = {n: list(fn(A[n]).values()) for n in T}
            P = {g: [y for n in POOL[g] for y in v[n]] for g in POOL}
            m = {g: med(P[g]) for g in POOL}
            ma = {n: med(v[n]) for n in T}
            nn = "/".join(str(len(P[g])) for g in ("BASE", "OFF", "ON"))
            per = " ".join(f"{n} {f(ma[n])}" for n in T)
            # (drift)
            if ma["BASE"] is None or ma["BASE2"] is None:
                dst, dtxt = "INCONCLUSIVE", "a value missing"
            else:
                lo, hi = sorted((ma["BASE"], ma["BASE2"]))
                dr = (hi / lo - 1) if lo > 0 else float("inf")
                dst = "PASS" if drift_within(lo, hi) else "INCONCLUSIVE"
                dtxt = f"BASE {f(ma['BASE'])} / BASE2 {f(ma['BASE2'])} ms: {dr * 100:.1f} % (<= {DRIFT_TOL * 100:.0f} %)"
            p(f"==> (drift) {lbl}: {dtxt} {dst}")
            put(dst, f"(drift) {lbl}")
            if lbl == f"{CK_CELLS['many'][2]} read_ms":
                gain_drift_ok = dst == "PASS"
            thin = [g for g in ("BASE", "OFF", "ON") if len(P[g]) < POOL_MIN_N]
            # (b'')
            if m["BASE"] is None or m["OFF"] is None:
                st, txt = "INCONCLUSIVE", "a value missing"
            else:
                cap = m["BASE"] * (1 + B_TOL) + B_ABS_MS
                within = m["OFF"] <= cap
                if [g for g in thin if g in ("BASE", "OFF")]:
                    st = "INCONCLUSIVE"
                elif dst != "PASS":
                    st = "INCONCLUSIVE"
                else:
                    st = "PASS" if within else "FAIL"
                txt = (f"OFF pooled p50 {f(m['OFF'])} ms vs BASE pooled {f(m['BASE'])} ms, cap {f(cap)} ms ({'within' if within else 'above'})"
                       + (f"; pooled n < {POOL_MIN_N} in {'/'.join(g for g in thin if g in ('BASE', 'OFF'))} (not judged)" if [g for g in thin if g in ('BASE', 'OFF')] else "")
                       + ("; drift BASE / BASE2 (not judged)" if dst != "PASS" else ""))
            p(f"==> (b'') {lbl}: {txt} (n BASE/OFF/ON {nn}; {per}) {st}")
            put(st, f"(b'') {lbl}")
            # (b-on)
            if None in (m["BASE"], m["OFF"], m["ON"]):
                st, txt = "INCONCLUSIVE", "a value missing"
            else:
                c1, c2 = m["OFF"] * (1 + B_TOL) + B_ABS_MS, m["BASE"] * (1 + B_TOL) + B_ABS_MS
                w1, w2 = m["ON"] <= c1, m["ON"] <= c2
                st = "INCONCLUSIVE" if thin or dst != "PASS" else ("PASS" if w1 and w2 else "FAIL")
                txt = (f"ON pooled p50 {f(m['ON'])} ms vs OFF pooled {f(m['OFF'])} (cap {f(c1)}, {'within' if w1 else 'above'}) and BASE pooled "
                       f"{f(m['BASE'])} ms (cap {f(c2)}, {'within' if w2 else 'above'})"
                       + (f"; pooled n < {POOL_MIN_N} in {'/'.join(thin)} (not judged)" if thin else "")
                       + ("; drift BASE / BASE2 (not judged)" if dst != "PASS" else ""))
            p(f"==> (b-on) {lbl}: {txt} {st}")
            put(st, f"(b-on) {lbl}")
    else:
        p("==> (b'') an arm without data INCONCLUSIVE")
        put("INCONCLUSIVE", "(b'') / (b-on) arm(s) missing")

    # ---- INFO: the scored fulls' give-back split (Gemini-Neon #23700 / Codex-Astra #23701; amended before any data, 2026-12-05)
    p()
    p("## INFO: the scored full give-backs' split (copy / lane / discard / rest ms; each full's own split line, BASE: copy_ms only)")
    for n in T:
        if not need(n):
            continue
        x = A[n]
        for s_ in sorted({int(z) for z in str((x.gb.get("args") or {}).get("sizes") or "").split(",") if z.strip()}):
            fs = x.full_splits(s_)
            cp = [z[0]["gb"].get("copy_ms") for z in fs if z[0]["gb"].get("copy_ms") is not None]
            if n in BASE_ARMS:
                p(f"==> info (split) {n} full {kname(s_)}: {len(fs)} scored full(s); copy_ms p50 {f(med(cp))} (give-back line; production's "
                  f"binary has no split line) INFO")
                continue
            m_ = [z[1] for z in fs if z[1] is not None]
            p(f"==> info (split) {n} full {kname(s_)}: {len(fs)} scored full(s), {len(m_)} matched to their split line (slot, tokens, "
              f"total, copy_ms); p50 copy_ms {f(med([y['copy_ms'] for y in m_]))} / lane_ms {f(med([y['lane_ms'] for y in m_]))} / "
              f"discard_ms {f(med([y['discard_ms'] for y in m_]))} / rest_ms {f(med([y['rest_ms'] for y in m_]))}"
              + (f"; {len(fs) - len(m_)} without a matching split line" if len(m_) < len(fs) else "") + " INFO")

    # ---- (gain)
    p()
    p(f"## (gain) cold after many checkpoints: X read_ms (engine) p50, ON pooled <= OFF pooled - {GAIN_MS:g} ms")
    if all(need(n) for n in T):
        P = {g: [y for n in POOL[g] for y in A[n].k_ck("many", "read_ms").values()] for g in POOL}
        PT = {g: [y for n in POOL[g] for y in A[n].k_ck("many", "ttft").values()] for g in POOL}
        m = {g: med(P[g]) for g in POOL}
        thin = [g for g in ("OFF", "ON") if len(P[g]) < POOL_MIN_N]
        if m["ON"] is None or m["OFF"] is None or thin:
            st = "INCONCLUSIVE"
            why = f"pooled n ON {len(P['ON'])} / OFF {len(P['OFF'])} (want >= {POOL_MIN_N})"
        elif gain_drift_ok is not True:
            st, why = "INCONCLUSIVE", "the class's BASE / BASE2 drift (not judged)"
        else:
            st = "PASS" if m["ON"] <= m["OFF"] - GAIN_MS else "INCONCLUSIVE"
            why = "" if st == "PASS" else "no gain shown"
        dlt = None if m["ON"] is None or m["OFF"] is None else m["ON"] - m["OFF"]
        p(f"==> (gain) cold after many checkpoints X read_ms (engine): ON pooled p50 {f(m['ON'])} ms (n {len(P['ON'])}) vs OFF pooled "
          f"{f(m['OFF'])} ms (n {len(P['OFF'])}), BASE pooled {f(m['BASE'])} ms: ON - OFF {f(dlt)} ms (want <= -{GAIN_MS:g})"
          + (f"; {why}" if why else "") + f" {st}")
        put(st, "(gain) cold after many checkpoints")
        mt = {g: med(PT[g]) for g in POOL}
        p(f"==> info (gain) TTFT p50: ON {f(mt['ON'])} / OFF {f(mt['OFF'])} / BASE {f(mt['BASE'])} ms (ON - OFF "
          f"{f(None if mt['ON'] is None or mt['OFF'] is None else mt['ON'] - mt['OFF'])} ms) INFO")
        for cell in ("many", "ctl"):
            for n in T:
                x = A[n]
                dd, pk = x.ck_drops(cell), x.ck_parks(cell)
                ach = [((r.get("a") or {}).get("prompt_line") or {}).get("checkpoints") for r in x.ck_reps() if not r.get("prime")]
                p(f"==> info (gain) {n} {CK_CELLS[cell][2]}: valid reps {len(x.k_ck(cell, 'read_ms'))}, read_ms p50 "
                  f"{f(med(list(x.k_ck(cell, 'read_ms').values())), 0)}, TTFT p50 {f(med(list(x.k_ck(cell, 'ttft').values())))}; "
                  + (f"A checkpoints {ach}; " if cell == "many" else "")
                  + (f"drop where=cold {len(dd)}: main_before p50 {f(med([d['main_before'] for d in dd]), 0)}, pooled p50 "
                     f"{f(med([d['pooled'] for d in dd]), 0)}, deferred p50 {f(med([d['deferred'] for d in dd]), 0)}, sync_freed p50 "
                     f"{f(med([d['sync_freed'] for d in dd]), 0)}, serve_ms p50 {f(med([d['serve_ms'] for d in dd]), 2)}, zero_ms p50 "
                     f"{f(med([d['zero_ms'] for d in dd]), 2)}; " if dd else ("no drop line (production's binary); " if n in BASE_ARMS else "no drop line; "))
                  + f"park lines {len(pk)} (capture {','.join(sorted({q['capture'] for q in pk})) or '-'}, wait_ms p50 "
                  f"{f(med([q['wait_ms'] for q in pk if q.get('wait_ms') is not None]))}, capture_ms p50 "
                  f"{f(med([q['capture_ms'] for q in pk if q.get('capture_ms') is not None]))}) INFO")
        # per X rep (Codex-Astra #23698): the associated drop line and the park line; BASE: A's checkpoint count is the only proxy
        for n in T:
            x = A[n]
            reps = [r for r in x.ck_reps() if not r.get("prime")]
            if n in BASE_ARMS:
                p(f"==> info (gain) {n} X reps: production's binary logs no drop line - 'many' rests on A_r's checkpoint count only "
                  f"({[((r.get('a') or {}).get('prompt_line') or {}).get('checkpoints') for r in reps]}); park "
                  + ", ".join(f"r{r.get('rep')} {[(q.get('capture'), q.get('wait_ms')) for q in (r.get('x') or {}).get('park', [])]}" for r in reps) + " INFO")
                continue
            parts = []
            for r in reps:
                xi = CKB.x_info(r)
                d = xi["drop"]
                parts.append(f"r{r.get('rep')}{'' if r.get('many_valid') else ' (invalid)'} "
                             + ("no single drop line" if d is None else f"deferred {d['deferred']} pooled {d['pooled']} sync_freed {d['sync_freed']} "
                                f"serve_ms {d['serve_ms']:.2f} zero_ms {d['zero_ms']:.2f}")
                             + f" park {[(q['capture'], q['wait_ms']) for q in xi['park']]}")
            p(f"==> info (gain) {n} X reps: {'; '.join(parts) or 'none'} INFO")
        pz = sorted({(A[n].ck.get("args") or {}).get("pause") for n in T if A[n].ck} - {None})
        p(f"==> info (gain) the bench pauses {'/'.join(str(z) for z in pz) or '?'} s (--pause) between A_r's end and X_r's send: A_r's "
          f"park capture has that long to finish before X_r arrives, so X_r's park wait_ms here is a lower bound - a production cold "
          f"read can follow a long turn at once; transfer wait_ms (and the gain) to production with that in mind INFO")
    else:
        p("==> (gain) an arm without data INCONCLUSIVE")
        put("INCONCLUSIVE", "(gain) arm(s) missing")

    # ---- verdict
    p()
    if fail:
        v = f"FAIL - failed: {', '.join(fail)}" + (f"; inconclusive: {', '.join(inc)}" if inc else "")
    elif inc:
        v = f"INCONCLUSIVE - inconclusive: {', '.join(inc)}"
    else:
        v = "PASS"
    p(f"{VERDICT} {v} ({len(ok)} criteria passed)")
    print("\n".join(out))
    return 0


def hash_rules(A, planned, p, put, need):
    """(c) hash VL7ON vs HBASE - the l6i window's block, names changed"""
    VN, HN = "VL7ON", "HBASE"
    if not (need(VN) and need(HN)):
        p(f"==> (c) hash {HN} vs {VN}: {VN} / {HN} {'not planned' if not all(n in planned for n in UNTIMED) else 'without data'} INCONCLUSIVE")
        put("INCONCLUSIVE", f"(c) hash: {VN} / {HN} not run")
        return
    uv, uh = A[VN].u_values(), A[HN].u_values()
    exp = A[VN].u_expected() | A[HN].u_expected()
    for n in UNTIMED:
        w = A[n].cut()
        if w:
            p(f"==> info (c) {n} did not reach every planned key: {'; '.join(w)} (unreached keys count as missing: INCONCLUSIVE) INFO")
    groups = [g for g in U_GROUPS if any(k[0] == g for k in exp)]
    if not groups:
        p(f"==> (c) hash {HN} vs {VN}: no expected key INCONCLUSIVE")
        put("INCONCLUSIVE", "(c) hash: no keys")
    for g in groups:
        keys = sorted((k for k in exp if k[0] == g), key=lambda k: (k[1], k[2], k[3] if isinstance(k[3], int) else -1))
        for kind in ("sha", "hash"):
            pairs, one, none, diff, fmiss, dfields, excl, unreached, bothbad, race = [], [], [], [], [], set(), 0, [], [], []
            for k in keys:
                if k not in uh or k not in uv:
                    unreached.append(k)
                    continue
                x, y = uh[k].get(kind), uv[k].get(kind)
                if not uh[k].get("setup") and not uv[k].get("setup") and (x is None or y is None):
                    bothbad.append(k)
                    continue
                if x is not None and y is not None:
                    pairs.append(k)
                    if kind == "sha":
                        if x != y:
                            diff.append(k)
                        continue
                    flds = (set(x) | set(y) | set(GB.HASH_KEYS)) - set(HASH_EXCLUDE)
                    mf = sorted(z for z in flds if z not in x or z not in y)
                    dd = sorted(z for z in flds if z in x and z in y and x[z] != y[z])
                    if dd:
                        diff.append(k)
                        dfields |= set(dd)
                    if mf:
                        fmiss.append((k, mf))
                    excl += any(x.get(z) != y.get(z) for z in HASH_EXCLUDE)
                elif (x is None and not uh[k].get("setup")) or (y is None and not uv[k].get("setup")):
                    race.append(k)
                elif x is not None or y is not None:
                    one.append((k, VN if y is None else HN))
                else:
                    none.append(k)
            why = []
            if diff:
                why.append(f"differ: {', '.join(ktxt(k) for k in diff[:6])}" + (f" in {'/'.join(sorted(dfields))}" if dfields else ""))
            if one:
                why.append(f"missing in one arm only: {', '.join(f'{ktxt(k)} (in {w})' for k, w in one[:6])}")
            if none:
                why.append(f"missing in both: {', '.join(ktxt(k) for k in none[:6])}")
            if unreached:
                why.append(f"not reached ({len(unreached)}): {', '.join(ktxt(k) for k in unreached[:4])}")
            if race:
                why.append(f"setup invalid in one arm, value missing there ({len(race)}): {', '.join(ktxt(k) for k in race[:4])}")
            if fmiss:
                why.append(f"field(s) missing: {', '.join(f'{ktxt(k)} {m}' for k, m in fmiss[:4])}")
            thin = not pairs or (g == "T2" and kind == "hash" and not set(CLASSES) <= {k[2] for k in pairs})
            if thin:
                why.append(f"{len(pairs)} pair(s) (want >= 1{' with turn and chain' if g == 'T2' and kind == 'hash' else ''})")
            st = "FAIL" if diff or one else ("INCONCLUSIVE" if none or fmiss or thin or unreached or race else "PASS")
            lbl = (f"==> (c) hash {HN} vs {VN} {U_NAME[g]} (STATE_HASH, every field but {'/'.join(HASH_EXCLUDE)}, ple_prev included, "
                   f"|dL| <= {GB.HASH_L_TOL})" if kind == "hash" else f"==> (c) identity {VN} vs {HN} {U_NAME[g]} (reply sha256)")
            p(f"{lbl}: {len(pairs) - len(diff)} of {len(keys) - len(bothbad)} expected keys equal ({len(pairs)} pairs)"
              + (f"; {'; '.join(why)}" if why else "") + (f"; {'/'.join(HASH_EXCLUDE)} differs on {excl} (info)" if excl else "")
              + (f"; {len(bothbad)} key(s) left the expected set, setup invalid in both arms (info)" if bothbad else "") + f" {st}")
            put(st, f"(c) {'hash' if kind == 'hash' else f'identity {VN}/{HN}'} {U_NAME[g]}")


def base_gate(d):
    """after BASE: the l6i gate + the L7 cell; rc 0 = go on, 1 = stop (why: line)"""
    x = Arm(Path(d).parent, Path(d).name)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        L6.base_gate(d)
    why = [w for ln in buf.getvalue().splitlines() if ln.startswith("why: ") for w in ln[5:].split("; ")]
    for ln in buf.getvalue().splitlines():
        if ln.startswith("==> BASE gate info"):
            print(ln)
    if x.ck is None:
        why.append("no ck.json")
    else:
        rs = [r for r in x.ck_reps() if not r.get("prime")]
        try:
            want = int(((x.ck.get("args") or {}).get("reps")) or 0)
        except ValueError:
            want = 0
        nm, nc = sum(1 for r in rs if r.get("many_valid")), sum(1 for r in rs if r.get("ctl_valid"))
        ach = [((r.get("a") or {}).get("prompt_line") or {}).get("checkpoints") for r in rs]
        print(f"==> BASE gate info: L7 cell: valid many reps {nm}, control reps {nc} of {len(rs)} counted (planned {want}; A checkpoints {ach})")
        # (amended before any data, 2026-12-05: ALL planned counted reps valid for both cells, as l6s's sibling gate)
        if want < 1 or len(rs) != want or nm != want or nc != want:
            bad = [f"r{r.get('rep')}: {r.get('many_why') or r.get('ctl_why')}" for r in rs if not (r.get("many_valid") and r.get("ctl_valid"))]
            why.append(f"L7 cell: valid many reps {nm} / control reps {nc} of {len(rs)} counted, planned {want} (want all valid in both"
                       + (f"; {bad[0][:160]}" if bad else "") + ")")
    t = x.t7
    if t["startup"] or t["drops"] or t["drains"] or t["qfull"] or t["bad"]:
        why.append(f"BASE logs l7 lines (startup {t['startup']}, drop {len(t['drops'])}): not production's binary")
    if why:
        print(f"==> BASE gate: FAIL ({'; '.join(why)})")
        print(f"why: {'; '.join(why)}")
        return 1
    print("==> BASE gate: PASS (every planned size: >= 1 valid turn / chain give-back and own-checkpoint full; sibling and P-B data; "
          "every planned L7-cell rep valid for the many cell and the control; MMQ 48 of 48; no l6i / l7 line)")
    return 0


# ---- self-test --------------------------------------------------------------------------------------------------------------
DROP_FMT = ("strata serve: checkpoint drop: where={w} main_before={mb} dropped={dr} pooled={po} deferred={de} sync_freed={sf} "
            "serve_ms={sv:.2f} zero_ms={z:.2f} queue={q} site={site}")
STARTUP7 = ("strata batch: STRATA_CHECKS_FREE_DEFER=1 (a dropped checkpoint the pool does not keep is freed on a background thread; "
            "queue cap 64 checkpoints / 8192 MiB, a full queue frees synchronously; RAM-floor decisions drain it first)")


def _mkck(d, *, l7, on, reps=5, a_ck=None, x_ms=None, y_ms=None, x_ttft=None, y_ttft=None, sha=None, deferred=None, drop_x=True,
          none=False, x_drops=None, y_mb=None, x_own=None):
    """ck.json + its engine lines (prompt lines, park lines, the l7 binary's drop lines) -> lines.  x_drops(r) -> X's drop
    lines (default one where=cold line per rep); y_mb(r) -> Y's drop line main_before (default 0); x_own(r) -> X's
    prompt_own_n (default 1)"""
    if none:
        return []
    a_ck = a_ck or (lambda r: 12)
    x_ms = x_ms or (lambda r: 300 + r % 3)
    y_ms = y_ms or (lambda r: 160 + r % 3)
    x_ttft = x_ttft or (lambda r: (x_ms(r) + 30) / 1000.0)
    y_ttft = y_ttft or (lambda r: (y_ms(r) + 30) / 1000.0)
    sha = sha or (lambda w, r: f"ck{w}{r}")
    deferred = deferred if deferred is not None else (lambda r: 8 if on else 0)
    log = []

    def pl(n, reused, ms, ck):
        return {"prompt": n, "reused": reused, "read": n - reused, "read_ms": ms, "checkpoints": ck, "gen": 8}

    def line(q):
        return (f"strata serve: prompt {q['prompt']} tokens = {q['reused']} reused + {q['read']} read in {q['read_ms']} ms (1.0 tok/s), "
                f"8 generated in 80 ms (100.0 tok/s), drafts accepted 1 of 2, {q['checkpoints']} checkpoints")

    def it(w, r, q, ttft, drops=(), parks=(), assoc=False, own=1):
        log.extend(parks)
        log.extend(drops)
        log.append(line(q))
        dd = [CKB.parse_drop(x) for x in drops]
        return {"ok": True, "why": "", "req": {}, "ttft_s": ttft, "sha": sha(w, r), "completion_tokens": 8, "prompt_line": q, "prompt_n": 1,
                "usage_prompt": q["prompt"], "prompt_own_n": own,
                "assoc_drop": ([x for x in dd if x and x["where"] == "cold" and x["site"] == "offpath"] if l7 else None) if assoc else None,
                "drop": dd, "drain": [], "qfull": [], "bad": [], "park": [CKB.parse_park(x) for x in parks]}
    setup = it("D", 0, pl(128010, 0, 18500, 12), 18.6)
    recs = []
    for r in range(reps + 1):
        rec = {"rep": r, "prime": r == 0}
        rec["a"] = it("A", r, pl(128030, 128000, 900, a_ck(r)), 1.0)
        de = deferred(r)
        dx = [DROP_FMT.format(w="cold", mb=a_ck(r), dr=a_ck(r), po=4, de=de, sf=max(0, a_ck(r) - 4 - de), sv=0.3, z=2.0, q=de, site="offpath")] if l7 and drop_x else []
        if x_drops is not None and l7:
            dx = x_drops(r)
        pk = ["strata serve: conversation cache: parked 128038 tokens in 2.0 ms; parked=3 bytes=1 evictions=0 snapshot_bytes=1 "
              "reused_kv_bytes=0 capture=async capture_ms=560.0 wait_ms=0.0"]
        rec["x"] = it("X", r, pl(905, 0, x_ms(r), 0), x_ttft(r), dx, pk, assoc=True, own=(x_own or (lambda r_: 1))(r))
        ym = (y_mb or (lambda r_: 0))(r)
        dy = [DROP_FMT.format(w="cold", mb=ym, dr=ym, po=0, de=0, sf=ym, sv=0.01, z=2.0, q=0, site="offpath")] if l7 else []
        rec["y"] = it("Y", r, pl(906, 0, y_ms(r), 0), y_ttft(r), dy, assoc=True)
        recs.append(CKB.judge(rec))      # (the bench's own judgement, mode-less; the summary re-judges per arm)
    (d / "ck.json").write_text(json.dumps({"kind": "ck", "args": {"size": 128000, "reps": reps, "x_tokens": 900}, "setup": setup,
                                           "reps": recs, "partial": False}))
    return log


def _window(root, cfg=None):
    """a synthetic l7 window: the six timed arms (128K + 32K, 5 reps + prime, 5 fulls, sibling 32K x 5, P-B 12K N900 x 5, the
    L7 cell 5 reps + prime) and VL7ON / HBASE (32K, 1 rep + prime, 2 fulls, STATE_HASH).  cfg[arm]: 'mk' (_mk kwargs), 'pb'
    (_mkpb kwargs, None = no pb.json), 'ck' (_mkck kwargs), 'split' / 'cuts' (l6i lines; default: the l7 arms), 'startup'
    (default: ON arms), 'nosplit', 'edit' f(lines) -> lines"""
    cfg = cfg or {}
    H0 = {"L": 1, "gdn": "g", "ple": "e", "tail": "t", "pooled": "p", "kv": "k", "mtp": "m", "stale": "s", "dead": "d",
          "pooled_full": "pf", "ple_prev": [248069, -271]}
    MV = "a give-back of all it holds moves its own checkpoints"
    for n in TIMED + UNTIMED:
        c = cfg.get(n, {})
        timed, l7 = n in TIMED, n in L7_ARMS
        on = n in ON_ARMS or n == "VL7ON"
        kw = dict(move_startup=MV, moved=True, sizes=(128000, 32000) if timed else (32000,), n=5 if timed else 1, nfull=5 if timed else 2,
                  sib_sizes=(32000,), sib_reps=5 if timed else 0, speed=6500.0)
        if not timed:
            kw.update(hashes=lambda s, c_, r: dict(H0, L=s, kv=f"k{s}{c_}{r}"), full_hash=lambda s, r: dict(H0, L=s + 200, kv=f"fa{s}{r}"))
        kw.update(c.get("mk", {}))
        d = S._mk(root, n, **kw)
        lines = (d / "engine.log").read_text().splitlines()
        if timed and c.get("pb", {}) is not None:
            pl = L6._mkpb(d, **c.get("pb", {}))
            if c.get("cuts", l7):
                lines += pl
        if timed:
            lines += _mkck(d, l7=l7, on=on, **c.get("ck", {}))
        if l7 and not timed:
            lines.append(DROP_FMT.format(w="cold", mb=0, dr=0, po=0, de=0, sf=0, sv=0.01, z=2.0, q=0, site="offpath"))
        if c.get("startup", on):
            lines.insert(1, STARTUP7)
        if c.get("split", l7):
            out, k = [], -1
            for s in lines:
                out.append(s)
                m = GB.GB_RE.search(s)
                k += bool(m and "gave back" in s)
                if m and "gave back" in s and k not in c.get("nosplit", ()):
                    t = float(m.group(4))
                    cp = float(m.group(6)) if m.group(6) else 0.0
                    out.append(L6.SPL.format(slot=m.group(1), tok=m.group(2), t=t, c=cp, l=0.8, g=32, d=0.3, r=round(t - cp - 0.8 - 0.3, 1)))
            lines = out
        if c.get("cuts", l7):
            lines.append(L6.cuts_line(32100, 0, [(0, 32093, "batched", "turn", "ok"), (32093, 32099, "windows", "end", "skip")]))
        if c.get("edit"):
            lines = c["edit"](lines)
        (d / "engine.log").write_text("\n".join(lines) + "\n")
    return root


def self_test():
    bad = []

    def chk(c, msg):
        print(f"  {'PASS' if c else 'FAIL'}: {msg}")
        if not c:
            bad.append(msg)

    def run(cfg=None, arms=" ".join(TIMED + UNTIMED), planned=None):
        root = Path(tempfile.mkdtemp(prefix="l7-st-"))
        try:
            _window(root, cfg)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                summary(argparse.Namespace(dir=str(root), arms=arms, planned=planned, tag="selftest"))
            return buf.getvalue()
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def verdict(t):
        m = re.search(r"^==> decide L7 \(l7, STRATA_CHECKS_FREE_DEFER\): (\w+)", t, re.M)
        return m.group(1) if m else None

    def has(t, pat, st):
        return any(re.search(pat, x) and x.rstrip().endswith(st) for x in t.splitlines() if x.startswith("==> "))

    GAIN = {"ck": {"x_ms": lambda r: 230 + r % 3}}            # ON arms: X 70 ms faster
    good = {"L7ON": GAIN, "L7ON2": GAIN}
    t = run(good)
    chk(verdict(t) == "PASS", f"all good with a 70-ms gain -> PASS ({[x for x in t.splitlines() if x.startswith('==> decide')]})")
    chk(has(t, r"^==> \(c\) identity BASE / L7OFF / L7ON / BASE2 / L7ON2 / L7OFF2 .*: 58 of 58 planned keys .*L7 cell 19", "PASS")
        and has(t, r"^==> \(gain\) .*ON pooled p50 231.0 ms \(n 10\) vs OFF pooled 301.0 ms \(n 10\)", "PASS")
        and has(t, r"^==> \(b-on\) cold after many checkpoints X read_ms", "PASS")
        and has(t, r"^==> \(b''\) cold after <= 1 checkpoint Y \(control\) ttft", "PASS")
        and has(t, r"^==> \(drift\) T2 128K turn prompt_ms", "PASS")
        and has(t, r"^==> \(log\) l7 lines L7ON: startup 1, drop lines 12 \(deferred >= 1: 6\)", "PASS")
        and has(t, r"^==> \(log\) l7 lines L7OFF: startup 0, drop lines 12 \(deferred >= 1: 0\)", "PASS")
        and has(t, r"^==> \(log\) l7 lines BASE \(production", "PASS")
        and has(t, r"^==> \(log\) l6i lines L7OFF2: read cuts lines 6 .*paired 51 of 51", "PASS")
        and has(t, r"^==> \(c\) hash HBASE vs VL7ON T2", "PASS") and has(t, r"^==> info \(gain\) L7ON cold after many checkpoints X: .*deferred p50 8", "INFO")
        and has(t, r"^==> \(log\) l6i telemetry proof in L7ON / L7ON2 .*L7ON confirmed; L7ON2 confirmed", "PASS")
        and has(t, r"^==> info \(split\) L7ON2 full 128K: 5 scored full\(s\), 5 matched .*copy_ms 132.0 / lane_ms 0.8 / discard_ms 0.3", "INFO")
        and has(t, r"^==> info \(split\) BASE full 32K: 5 scored full\(s\); copy_ms p50 36.0 \(give-back line", "INFO")
        and has(t, r"^==> info \(gain\) L7ON X reps: r1 deferred 8 pooled 4 sync_freed 0 serve_ms 0.30 zero_ms 2.00 park \[\('async', 0.0\)\]", "INFO")
        and has(t, r"^==> info \(gain\) BASE X reps: production's binary logs no drop line - 'many' rests on A_r's checkpoint count only", "INFO")
        and has(t, r"^==> info \(gain\) the bench pauses .* s \(--pause\) between A_r's end and X_r's send", "INFO"),
        "PASS window: identity 58 keys (T2 24, sibling 10, P-B 5, L7 cell 19), gain 231 vs 301, b-on / b'' / drift lines, the l7 / l6i log "
        "lines, hash, INFO breakdown")
    t = run()
    chk(verdict(t) == "INCONCLUSIVE" and has(t, r"^==> \(gain\) .*no gain shown", "INCONCLUSIVE") and "failed:" not in t,
        "no gain (ON = OFF) -> (gain) INCONCLUSIVE, verdict INCONCLUSIVE")
    slow = lambda s, c_, r: (200.0 + s / 1000) * (1.2 if (s, c_) == (32000, "chain") else 1)
    cases = [
        ("L7OFF + L7OFF2 T2 32K chain +20 % (b'')", {"L7OFF": {"mk": {"prompt_ms": slow}}, "L7OFF2": {"mk": {"prompt_ms": slow}}, **good},
         "FAIL", r"^==> \(b''\) T2 32K chain prompt_ms"),
        ("L7OFF alone +20 %: the pooled p50 lands between the arms (b'')", {"L7OFF": {"mk": {"prompt_ms": slow}}, **good}, "FAIL", r"^==> \(b''\) T2 32K chain prompt_ms"),
        ("L7ON + L7ON2 P-B slower (b-on)", {"L7ON": {"pb": {"pms": lambda R, N, r: 400.0}, **GAIN}, "L7ON2": {"pb": {"pms": lambda R, N, r: 400.0}, **GAIN}},
         "FAIL", r"^==> \(b-on\) P-B 12K N900 prompt_ms"),
        ("control Y slower in ON (b-on)", {"L7ON": {"ck": {"x_ms": lambda r: 230, "y_ms": lambda r: 200}}, "L7ON2": {"ck": {"x_ms": lambda r: 230, "y_ms": lambda r: 200}}},
         "FAIL", r"^==> \(b-on\) cold after <= 1 checkpoint Y \(control\) read_ms"),
        ("BASE2 drift 15 % on P-B", {"BASE2": {"pb": {"pms": lambda R, N, r: 345.0 + r}}, **good}, "INCONCLUSIVE", r"^==> \(drift\) P-B 12K N900 prompt_ms"),
        ("BASE2 drift 15 % on the many cell -> gain not judged", {"BASE2": {"ck": {"x_ms": lambda r: 350}}, **good}, "INCONCLUSIVE", r"^==> \(gain\) .*drift"),
        ("L7OFF2: one many rep with A 8 checkpoints -> pooled n 9", {"L7OFF2": {"ck": {"a_ck": lambda r: 8 if r == 2 else 12}}, **good},
         "INCONCLUSIVE", r"^==> \(gain\) .*OFF pooled 301.0 ms \(n 9\)"),
        ("cold X reply differs in L7ON2", {"L7ON": GAIN, "L7ON2": {"ck": {"x_ms": lambda r: 230, "sha": lambda w, r: "zz" if (w, r) == ("X", 3) else f"ck{w}{r}"}}},
         "FAIL", r"^==> \(c\) identity BASE / L7OFF .*L7 cell X rep 3 \(L7ON2 vs BASE\)"),
        ("P-B key missing in L7OFF2", {"L7OFF2": {"pb": {"drop": ((12000, 900, 1),)}}, **good}, "INCONCLUSIVE", r"^==> \(c\) identity BASE / L7OFF"),
        ("L7OFF2 without ck.json", {"L7OFF2": {"ck": {"none": True}, "edit": lambda L: L + [DROP_FMT.format(w="cold", mb=1, dr=1, po=0, de=0, sf=1, sv=0.1, z=2.0, q=0, site="offpath")]}, **good},
         "INCONCLUSIVE", r"^==> \(global\) L7OFF2: no ck.json"),
        ("hash ple_prev differs", {"VL7ON": {"mk": {"hashes": lambda s, c_, r: {"L": s, "gdn": "g", "ple": "e", "tail": "t", "pooled": "p", "kv": f"k{s}{c_}{r}", "mtp": "m", "stale": "s", "dead": "d", "pooled_full": "pf", "ple_prev": [1, 2]}}}, **good},
         "FAIL", r"^==> \(c\) hash HBASE vs VL7ON T2"),
        ("L7ON without the startup line", {"L7ON": dict(GAIN, startup=False), "L7ON2": GAIN}, "FAIL", r"^==> \(log\) l7 lines L7ON: .*no 'STRATA_CHECKS_FREE_DEFER=1"),
        ("VL7ON without the startup line", {"VL7ON": {"startup": False}, **good}, "FAIL", r"^==> \(log\) l7 lines VL7ON:"),
        ("L7ON2 drop lines deferred=0 only", {"L7ON": GAIN, "L7ON2": {"ck": {"x_ms": lambda r: 230, "deferred": lambda r: 0}}}, "FAIL", r"^==> \(log\) l7 lines L7ON2: .*deferred >= 1"),
        ("L7OFF with the startup line", {"L7OFF": {"startup": True}, **good}, "FAIL", r"^==> \(log\) l7 lines L7OFF: .*startup line"),
        ("L7OFF2 drop line deferred=1", {"L7OFF2": {"ck": {"deferred": lambda r: 1 if r == 4 else 0}}, **good}, "FAIL", r"^==> \(log\) l7 lines L7OFF2: .*deferred >= 1 with the switch off"),
        ("L7OFF without drop lines", {"L7OFF": {"ck": {"drop_x": False}, "edit": lambda L: [s for s in L if "checkpoint drop:" not in s]}, **good}, "FAIL", r"^==> \(log\) l7 lines L7OFF: .*no 'checkpoint drop' line"),
        ("L7OFF drain line", {"L7OFF": {"edit": lambda L: L + ["strata serve: checkpoint free drain: site=slot_chain items=1 mib=10 ms=1.00"]}, **good}, "FAIL", r"^==> \(log\) l7 lines L7OFF: .*drain 1"),
        ("drop line cut in L7ON2", {"L7ON": GAIN, "L7ON2": dict(GAIN, edit=lambda L: L + ["strata serve: checkpoint drop: where=cold main_before=3"])}, "FAIL", r"^==> \(log\) l7 lines L7ON2: .*do not parse"),
        ("queue full line in L7ON (FAIL: 'no queue full' gate, Codex-Astra #23696)", {"L7ON": dict(GAIN, edit=lambda L: L + ["strata serve: checkpoint free queue full: site=offpath sync_freed=2 queue=64 queue_mib=8190"]), "L7ON2": GAIN},
         "FAIL", r"^==> \(log\) l7 lines L7ON: .*1 'checkpoint free queue full' line"),
        ("queue full line in VL7ON (FAIL)", {"VL7ON": {"edit": lambda L: L + ["strata serve: checkpoint free queue full: site=giveback sync_freed=1 queue=64 queue_mib=8000"]}, **good},
         "FAIL", r"^==> \(log\) l7 lines VL7ON: .*queue full"),
        ("drop line in BASE2", {"BASE2": {"edit": lambda L: L + [DROP_FMT.format(w="cold", mb=0, dr=0, po=0, de=0, sf=0, sv=0.0, z=1.0, q=0, site="offpath")]}, **good},
         "FAIL", r"^==> \(log\) l7 lines BASE2 \(production"),
        ("startup line in HBASE", {"HBASE": {"startup": True}, **good}, "FAIL", r"^==> \(log\) l7 lines HBASE \(production"),
        ("split line in BASE", {"BASE": {"split": True}, **good}, "FAIL", r"^==> \(log\) l6i lines BASE \(production"),
        ("L7OFF: one give-back line without its split line", {"L7OFF": {"nosplit": (5,)}, **good}, "FAIL", r"^==> \(log\) l6i lines L7OFF: .*but 50 followed"),
        ("L7ON2: read cuts line with parts=0", {"L7ON": GAIN, "L7ON2": dict(GAIN, edit=lambda L: L + ["strata serve: read cuts: n=100 resume=0 parts=0"])}, "FAIL", r"^==> \(log\) l6i lines L7ON2:"),
        ("CUDA error in L7ON2", {"L7ON": GAIN, "L7ON2": dict(GAIN, mk={"cuda": 1})}, "FAIL", r"^==> \(global\) CUDA error L7ON2"),
        ("CUDA error in BASE2", {"BASE2": {"mk": {"cuda": 1}}, **good}, "INCONCLUSIVE", r"^==> \(global\) CUDA error BASE2"),
        ("L7OFF2 speed -20 %", {"L7OFF2": {"mk": {"speed": 5200.0}}, **good}, "INCONCLUSIVE", r"^==> \(global\) L7OFF2:"),
        ("BASE full 128K n 4 -> pooled 9", {"BASE": {"mk": {"full_valid": lambda s, r: not (s == 128000 and r == 0)}}, **good},
         "INCONCLUSIVE", r"^==> \(b''\) full 128K give-back total: .*n BASE/OFF/ON 9/10/10"),
    ]
    # amended before any data, 2026-12-05: the telemetry proof (Codex-Astra #23696), the target cell attribution (#23698),
    # the exact drift compare (#23699)
    NOMSG = {"parts": lambda R, N, r, n: [(R, n - 5, "batched", "turn", "ok"), (n - 5, n - 1, "windows", "end", "skip")]}

    def DX(mb, de):
        return DROP_FMT.format(w="cold", mb=mb, dr=mb, po=0, de=de, sf=mb - de, sv=0.3, z=2.0, q=de, site="offpath")
    cases += [
        ("no message cut in L7ON and L7ON2 -> telemetry unconfirmed", {"L7ON": dict(GAIN, pb=NOMSG), "L7ON2": dict(GAIN, pb=NOMSG)},
         "INCONCLUSIVE", r"^==> \(log\) l6i telemetry proof in L7ON / L7ON2 .*L7ON unconfirmed; L7ON2 unconfirmed"),
        ("no message cut in L7ON only -> L7ON2 confirms (>= 1 ON arm)", {"L7ON": dict(GAIN, pb=NOMSG), "L7ON2": GAIN},
         "PASS", r"^==> \(log\) l6i telemetry proof in L7ON / L7ON2 .*L7ON unconfirmed; L7ON2 confirmed"),
        ("L7ON2 X rep 2 with two associated drop lines -> rep invalid, pooled n 9", {"L7ON": GAIN, "L7ON2": {"ck": dict(GAIN["ck"], x_drops=lambda r: [DX(12, 8)] * (2 if r == 2 else 1))}},
         "INCONCLUSIVE", r"^==> \(gain\) .*ON pooled p50 \S+ ms \(n 9\)"),
        ("L7ON X rep 3 drop line deferred 0 (switch on) -> rep invalid, pooled n 9", {"L7ON": {"ck": dict(GAIN["ck"], x_drops=lambda r: [DX(12, 0 if r == 3 else 8)])}, "L7ON2": GAIN},
         "INCONCLUSIVE", r"^==> \(gain\) .*ON pooled p50 \S+ ms \(n 9\)"),
        ("L7OFF X rep 1 drop line main_before 5 -> rep invalid, OFF n 9", {"L7OFF": {"ck": {"x_drops": lambda r: [DX(5 if r == 1 else 12, 0)]}}, **good},
         "INCONCLUSIVE", r"^==> \(gain\) .*OFF pooled \S+ ms \(n 9\)"),
        ("L7OFF2 X rep 4 without its own prompt line (2 lines of its usage count) -> OFF n 9", {"L7OFF2": {"ck": {"x_own": lambda r: 2 if r == 4 else 1}}, **good},
         "INCONCLUSIVE", r"^==> \(gain\) .*OFF pooled \S+ ms \(n 9\)"),
        ("L7ON Y rep 1 drop line main_before 3 -> control rep invalid, ON n 9", {"L7ON": {"ck": dict(GAIN["ck"], y_mb=lambda r: 3 if r == 1 else 0)}, "L7ON2": GAIN},
         "INCONCLUSIVE", r"^==> \(b-on\) cold after <= 1 checkpoint Y \(control\) read_ms: .*pooled n < 10 in ON"),
        ("BASE2 P-B exactly +10 % (302.0 vs 332.2 ms: within, exact compare)", {"BASE2": {"pb": {"pms": lambda R, N, r: 332.2}}, **good},
         "PASS", r"^==> \(drift\) P-B 12K N900 prompt_ms: BASE 302.0 / BASE2 332.2 ms"),
        ("BASE2 P-B +10.03 % (302.0 vs 332.3 ms: drift)", {"BASE2": {"pb": {"pms": lambda R, N, r: 332.3}}, **good},
         "INCONCLUSIVE", r"^==> \(drift\) P-B 12K N900 prompt_ms: BASE 302.0 / BASE2 332.3 ms"),
    ]
    chk(drift_within(100, 110) and drift_within(110, 100) and drift_within(1.0, 1.1) and drift_within(302.0, 332.2)
        and not drift_within(100, 110.01) and not drift_within(0, 0) and 1.1 / 1.0 - 1 > DRIFT_TOL,
        "drift_within: 100 vs 110 within (and 1.0 vs 1.1, where the float max / min - 1 > 0.10); 100 vs 110.01 not; 0 not")
    for lbl, cfg, want, pat in cases:
        t = run(cfg)
        v = verdict(t)
        chk(has(t, pat, want) and v == want, f"{lbl}: line {pat[4:44]}... {want}, verdict {v}")
    t = run(good, arms=" ".join(TIMED), planned=" ".join(TIMED + UNTIMED))
    chk(verdict(t) == "INCONCLUSIVE" and has(t, r"^==> \(c\) hash HBASE vs VL7ON: VL7ON / HBASE without data", "INCONCLUSIVE"),
        "VL7ON / HBASE planned, not run -> INCONCLUSIVE")
    # the rep-keyed L7 cell values: valid non-prime reps only
    root = Path(tempfile.mkdtemp(prefix="l7-kv-"))
    try:
        _window(root, {"L7ON": {"ck": {"x_ms": lambda r: 230 + r, "a_ck": lambda r: 8 if r == 3 else 12}}})
        x = Arm(root, "L7ON")
        kv = x.k_ck("many", "read_ms")
        chk(sorted(kv) == [1, 2, 4, 5] and kv[1] == 231.0 and len(x.k_ck("ctl", "read_ms")) == 5 and len(x.ck_drops("many")) == 4
            and x.ck_drops("many")[0]["deferred"] == 8, "k_ck: the many cell counts valid non-prime reps (rep 3 with 8 checkpoints out); the control 5")
        # the scored fulls' split lines: matched through each full's own give-back line in log order (a missing split line
        # leaves exactly that full without one; duplicate totals do not shift the others)
        fs = x.full_splits(128000)
        chk(len(fs) == 5 and all(z[1] is not None for z in fs) and all(abs(z[1]["copy_ms"] - 132.0) < 0.01 and z[1]["lane_ms"] == 0.8 for z in fs)
            and all(abs(z[1]["total_ms"] - z[0]["gb"]["total_ms"]) < 0.051 for z in fs), "full_splits: 5 scored 128K fulls, each with its own split line")
        L = (root / "L7OFF" / "engine.log").read_text().splitlines()
        tgt = [i for i, z in enumerate(L) if "give-back split: tokens=128050 total_ms=347.0" in z]
        (root / "L7OFF" / "engine.log").write_text("\n".join(z for i, z in enumerate(L) if i != tgt[0]) + "\n")
        fo = Arm(root, "L7OFF").full_splits(128000)
        chk(len(tgt) == 2 and [z[1] is None for z in fo] == [False, True, False, False, False] and fo[4][1]["total_ms"] == 347.0,
            "full_splits: rep 1's split line removed (rep 4 has the same total 347.0) -> only rep 1 unmatched, rep 4 keeps its own")
        fb = Arm(root, "BASE").full_splits(128000)
        chk(len(fb) == 5 and all(z[1] is None for z in fb), "full_splits: BASE (production's binary) has no split line")
        # the base gate needs ALL planned counted L7-cell reps valid in both cells (amended before any data, 2026-12-05)
        r5 = Path(tempfile.mkdtemp(prefix="l7-bg-"))
        try:
            _window(r5, {"BASE": {"ck": {"a_ck": lambda r: 8 if r == 4 else 12}}, "BASE2": {"ck": {"reps": 4}}})
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                g1, g2 = base_gate(r5 / "BASE"), base_gate(r5 / "BASE2")
            o5 = buf.getvalue()
            chk(g1 == 1 and g2 == 0 and "valid many reps 4 / control reps 5 of 5 counted, planned 5" in o5,
                "base gate: one BASE rep with A 8 checkpoints -> stop (all 5 must be valid); 4 planned and 4 valid -> go on")
            with contextlib.redirect_stdout(io.StringIO()):
                ck = json.loads((r5 / "BASE2" / "ck.json").read_text())
                ck["reps"] = ck["reps"][:-1]
                (r5 / "BASE2" / "ck.json").write_text(json.dumps(ck))
                g3 = base_gate(r5 / "BASE2")
            chk(g3 == 1, "base gate: a planned rep missing (3 of 4 counted reps run) -> stop")
        finally:
            shutil.rmtree(r5, ignore_errors=True)
        # base gate
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            r1 = base_gate(root / "BASE")
            r2 = base_gate(root / "L7OFF")
            (root / "BASE2" / "ck.json").unlink()
            r3 = base_gate(root / "BASE2")
            (root / "X").mkdir()
            r4 = base_gate(root / "X")
        o = buf.getvalue()
        chk(r1 == 0 and r2 == 1 and "BASE logs l6i lines" in o and "BASE logs l7 lines" in o and r3 == 1 and "no ck.json" in o
            and r4 == 1 and "why: no gb.json" in o, "base gate: BASE PASS; an l7 arm (l6i + l7 lines) / no ck.json / no gb.json -> rc 1 with 'why:'")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    # the scans on a real log: the l6i window's L6I arm (the l6i binary): its l6i lines parse, 0 l7 lines; BASE (l6): 0 of both
    W = HERE.parent / "results" / "l6i-window-20261205-141900"
    if (W / "L6I" / "engine.log").exists() and (W / "BASE" / "engine.log").exists():
        sc = L6.scan(W / "L6I" / "engine.log")
        st, txt = L6.log_rule("L6I (l6i window)", sc, True, None)
        t1, t2 = scan7(W / "L6I" / "engine.log"), scan7(W / "BASE" / "engine.log")
        st2, _ = log7_rule("BASE", t2)
        chk(st == "PASS" and not t1["drops"] and not t1["bad"] and not t1["startup"] and st2 == "PASS",
            f"real l6i window: L6I's l6i lines PASS ({txt[:120]}...), 0 l7 lines in L6I and BASE")
    else:
        print("  (skip: the l6i window's logs are not there)")
    print(f"==> l7_summary self-test: {'PASS' if not bad else 'FAIL (' + str(len(bad)) + ')'}")
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", choices=("summary",))
    ap.add_argument("--dir")
    ap.add_argument("--arms", default="")
    ap.add_argument("--planned", default=None)
    ap.add_argument("--tag", default="")
    ap.add_argument("--base-gate", default=None)
    ap.add_argument("--scan", default=None, help="the (log) scans of one engine log")
    ap.add_argument("--on", action="store_true", help="with --scan: judge the l7 lines as a switch-on arm (L7ON)")
    ap.add_argument("--off", action="store_true", help="with --scan: judge the l7 lines as a switch-off arm (L7OFF)")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.scan:
        sc = L6.scan(a.scan)
        st, txt = L6.log_rule(a.scan, sc, True)
        t = scan7(a.scan)
        st7, txt7 = log7_rule("L7ON" if a.on else ("L7OFF" if a.off else "BASE"), t)
        print(f"==> scan {txt}; give-back lines {sc['gb']} (GB_RE misses {len(sc['gb_bad'])}), prompt lines {sc['prompt']}, "
              f"split paired {sc['split_paired']}; l7: {txt7} ({st7}); l7 sums: drop lines {len(t['drops'])} deferred "
              f"{sum(x['deferred'] for x in t['drops'])} sync_freed {sum(x['sync_freed'] for x in t['drops'])} queue full "
              f"{len(t['qfull'])} drain {len(t['drains'])}; bad lines: split {len(sc['split_bad'])} read cuts "
              f"{len(sc['cuts_bad'])} l7 {len(t['bad'])} {st}")
        return 0
    if a.base_gate is not None:
        return base_gate(a.base_gate)
    if a.cmd == "summary" and a.dir and a.arms:
        return summary(a)
    ap.print_usage()
    return 2


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""l5_summary.py - the decision of the L5 window (window-l5.sh): STRATA_SLOT_GIVEBACK_DIRECT=1 (a give-back from a slot
checkpoint through the direct device copy) against the host image round trip.  Standard library only: no network, no
GPU; it reads only what the window wrote (<dir>/<arm>/{gb.json,speed.json,engine.log,server.out,power.csv,arm.json,
gate.json}).  Pre-registered (README-l5.md; thresholds from Fable-5.2 #23501 and Gemini-Neon #23504), written before
any data:

Arms: BASE / BASE2 = production's binary + config exactly (no GIVEBACK variable: its give-back line has no path= /
copy_ms=); HOST = the L5 binary + production's config + STRATA_SLOT_GIVEBACK_DIRECT=0 (today's host path, logging
path=host-ckpt copy_ms=); L5 = the L5 binary + STRATA_SLOT_GIVEBACK_DIRECT=1 (STRATA_SLOT_COPY_DIRECT=1 is already in
production's config); VHASH = L5 + STRATA_SLOT_GIVEBACK_VERIFY=1 + STRATA_STATE_HASH=1 (untimed); HBASE = BASE +
STRATA_STATE_HASH=1 (untimed).  The copy_ms reference the advisors call "BASE host-ckpt" is HOST's (production's binary
does not print copy_ms); the 'in X ms' totals of (a) / (e) are BASE's / BASE2's.
Cells: class turn ('its turn checkpoint') and chain ('a checkpoint of its chain') x size; full ('all it holds') is
the control.  Large = sizes >= 32000 tokens, small = the "8K" cell (< 32000).  Only measured reps (not the priming one)
and only requests whose window holds a give-back line of their class count.
  path proof   per turn / chain cell: >= 10 'host-ckpt' lines in HOST, >= 10 'direct-ckpt' in L5, >= 10 lines of the class
               in BASE and BASE2; else INCONCLUSIVE.
  (a)          large turn cells: BASE's 'in X ms' median within +-30 % of production's (turn 386 / 667 / 1424 ms at
               32K / 64K / 128K); outside: INCONCLUSIVE (the bench does not reproduce production's give-back).  Chain
               (production 712 / 1090 / 1912 ms) and the small cell: reported only.  Expected before data: an idle fresh
               test server may well be faster than production's loaded medians, so an INCONCLUSIVE from (a) alone reads
               "bench not representative of production's totals", not "L5 problem".
  (b)          large cells, both classes, copy_ms: L5 direct-ckpt median <= 0.35 x HOST host-ckpt median AND
               <= 100 ms + 1.5 ms per ktok (ktok = the cell's median given-back tokens / 1000); else FAIL.
  (c)          small cells, both classes, copy_ms: L5 median <= 1.10 x HOST median; else FAIL.
  (d)          large cells, both classes, copy_ms: L5 p95 (n >= 20; with n < 20 the maximum stands in) <= HOST p50; else FAIL
               (a FAIL line lists p95, max and every L5 copy_ms of the cell: one outlier is visible as such).
  (e)          full give-backs per size: L5's 'in X ms' median inside BASE / BASE2's band [min x 0.95 - 5 ms,
               max x 1.05 + 5 ms]; else FAIL (L5 must not touch the full give-back; its path is 'direct' in both).
               L5 vs HOST copy_ms of the full ones: reported.
  HOST repr.   (amended 2026-12-05 before any data, review) large turn / chain cells: HOST's 'in X ms' median inside
               BASE / BASE2's band [min x 0.90 - 5 ms, max x 1.10 + 5 ms]; else INCONCLUSIVE (the copy_ms reference does
               not behave like production's binary).
  slot restore (amended 2026-12-05 before any data) 'restoring slot .. failed' lines (a refused copy_from_slot, e.g. L5's
               'a checkpoint stage part of another length', rereads the prompt): L5 > max(BASE, BASE2, HOST) or VHASH >
               HBASE -> FAIL.
  identity     greedy T2c / T2t replies (sha256) per (size, rep, class): L5 and HOST equal to BASE, VHASH equal to HBASE
               (the same untimed request sequence; VHASH vs BASE differs in history from the second size on) on every
               pair; a mismatch -> FAIL; a BASE2 mismatch against BASE (the reference itself not deterministic) ->
               INCONCLUSIVE for L5 / HOST; HBASE vs BASE: info; a cell without an L5 / BASE or VHASH / HBASE pair ->
               INCONCLUSIVE (HOST: info).
  hash         STATE_HASH (stage 0) of the same T2 requests, HBASE vs VHASH: L, kv, pooled_full, tail, gdn equal on every
               pair (stale / mtp / dead / ple: reported); any difference -> FAIL; < 8 pairs or no turn / chain pair ->
               INCONCLUSIVE.  Only VHASH items whose give-back took path=direct-ckpt count.
  verify       VHASH: 0 'giveback verify: ERR', 0 'path=host-ckpt-after-verify-err', >= 20 'giveback verify: ok' with >= 4
               of them in cells >= 64000; ERR / after-verify-err -> FAIL, too few -> INCONCLUSIVE.
  global       every arm: 'reads resident experts in place ...: 48 of 48 layers', one power.limit (the same in every arm),
               no engine restart, the GIVEBACK startup line as configured (none in BASE / BASE2 / HBASE), speed sanity
               within +-15 % of BASE for the timed arms (BASE HOST L5 BASE2; VHASH / HBASE hash the state after every
               request: info); else INCONCLUSIVE.
  info         'in X ms' per class / size / arm, the T2 TTFT (median) and its L5 - BASE delta, the BASE / BASE2 drift band,
               setup validity, 'restoring slot .. failed' lines.
Verdict: FAIL when any evaluated (b) (c) (d) (e) / identity / hash / verify fails; else INCONCLUSIVE when anything above
is inconclusive or a planned arm did not run; else PASS.

  summary --dir D --arms "..." [--planned "..."] [--tag T]   -> markdown on stdout, '==> ' lines
  --base-gate <dir of BASE> [--min-n 10]                     -> rc 0 '==> BASE gate: PASS', rc 1 'why: ...' (cells >= 32K
                                                                and the early probe; the 9K cell: a note only)
  --self-test                                                -> synthetic arms through every rule
"""
import argparse, importlib.util, json, os, re, shutil, statistics, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("l5_giveback_bench", HERE / "l5_giveback_bench.py")
GB = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(GB)

# ---- pre-registered thresholds (Fable-5.2 #23501, Gemini-Neon #23504) - do not change after data ------------------------
LARGE = 32000                                    # "from 32K"
PROD_MED = {"turn": {32000: 386.0, 64000: 667.0, 128000: 1424.0},
            "chain": {32000: 712.0, 64000: 1090.0, 128000: 1912.0}}
A_TOL = 0.30                                     # (a) BASE vs production, turn cells, large
B_RATIO, B_ABS_MS, B_PER_KTOK = 0.35, 100.0, 1.5  # (b)
C_RATIO = 1.10                                   # (c)
D_P95_N = 20                                     # (d) p95 needs n >= 20, else the max
E_TOL, E_ABS_MS = 0.05, 5.0                      # (e)
E_UP_MIN_N, E_UP_DRIFT = 8, 0.10                 # (e) mode upper only: >= 8 valid fulls per arm, BASE/BASE2 drift <= 10 %, else INCONCLUSIVE
E_MODES = ("two", "upper")


def e_mode(d):
    """(e) rule of a window: read from the window's own record <dir>/e_mode (window-l5.sh writes L5_E_MODE there at
    prep), never from the caller's environment - so re-summarizing an old window cannot change its verdict."""
    f = os.path.join(d, "e_mode")
    m = open(f).read().strip() if os.path.exists(f) else "two"
    if m not in E_MODES:
        raise SystemExit(f"{f}: {m!r} is not one of {E_MODES}")
    return m
PATH_MIN = 10                                    # path proof per cell
VERIFY_MIN_OK, VERIFY_MIN_64K, VERIFY_64K = 20, 4, 64000
HASH_KEYS_EQ = ("L", "kv", "pooled_full", "tail", "gdn")
HASH_MIN_PAIRS = 8
SPEED_TOL = 0.15                                 # timed arms only (BASE HOST L5 BASE2); VHASH / HBASE: info
TIMED = ("BASE", "HOST", "L5", "BASE2")
HOST_TOL, HOST_ABS_MS = 0.10, 5.0                # HOST representativeness: HOST total p50 in [min(B,B2) x 0.90 - 5, max x 1.10 + 5]
MMQ_WANT = (48, 48)
CLASSES = ("turn", "chain")
EXPECT_STARTUP = {"BASE": None, "BASE2": None, "HBASE": None, "HOST": (0, 0, 1), "L5": (1, 0, 1), "VHASH": (1, 1, 1)}
REF_PATH = {"HOST": "host-ckpt", "L5": "direct-ckpt"}
RESTART_RE = re.compile(r"the engine had stopped|the engine did not start|the server ended the engine")
SLOTFAIL_RE = re.compile(r"restoring slot \d+ failed")


def pct(v, q):
    return GB.pct(v, q)


def med(v):
    return pct(v, 50)


def f(x, d=1):
    return "-" if x is None else f"{x:.{d}f}"


def kname(size):
    return f"{int(size) // 1000}K"


def load(p):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return None


class Arm:
    def __init__(self, d, name):
        self.name, self.dir = name, Path(d) / name
        self.gb = load(self.dir / "gb.json")
        self.speed = load(self.dir / "speed.json")
        self.lines = []
        self.restarts = 0
        self.slotfail = 0
        self.slotfail_text = []
        try:
            with open(self.dir / "engine.log", "rb") as fh:
                for raw in fh:
                    s = raw.decode(errors="replace")
                    if SLOTFAIL_RE.search(s):
                        self.slotfail += 1
                        self.slotfail_text.append(s.strip()[:240])
                    if any(k in s for k in GB.KEEP):
                        p = GB.parse_line(s)
                        if p:
                            self.lines.append(p)
        except OSError:
            pass
        try:
            self.restarts = len(RESTART_RE.findall((self.dir / "server.out").read_text(errors="replace")))
        except OSError:
            pass
        self.limits = set()
        try:
            for ln in (self.dir / "power.csv").read_text().splitlines():
                r = ln.split(",")
                if len(r) >= 10 and r[1] not in ("boot", "end"):
                    try:
                        self.limits.add(int(float(r[3]) + 0.5))
                    except ValueError:
                        pass
        except OSError:
            pass

    def kinds(self, k):
        return [x for x in self.lines if x["kind"] == k]

    def sizes(self):
        if not self.gb:
            return []
        return sorted(int(s) for s, S in self.gb.get("sizes", {}).items() if not S.get("skipped"))

    def items(self, size, cls, prime=False):
        """the measured T2 items of a cell (prime=True: the priming rep too)"""
        S = (self.gb or {}).get("sizes", {}).get(str(size)) or {}
        return [r[cls] for r in S.get("reps", []) if r.get(cls) and (prime or not r.get("prime"))]

    def valid(self, size, cls):
        return [x for x in self.items(size, cls) if x.get("valid") and x.get("gb") and x["gb"].get("cls") == cls]

    def fulls(self, size):
        S = (self.gb or {}).get("sizes", {}).get(str(size)) or {}
        return [x for x in S.get("full", []) if x.get("valid") and x.get("gb")]

    def totals(self, size, cls):
        return [x["gb"]["total_ms"] for x in self.valid(size, cls)]

    def copies(self, size, cls, path):
        return [x["gb"]["copy_ms"] for x in self.valid(size, cls) if x["gb"].get("path") == path and x["gb"].get("copy_ms") is not None]

    def tokens(self, size, cls):
        return [x["gb"]["tokens"] for x in self.valid(size, cls)]

    def path_n(self, size, cls, path):
        return sum(1 for x in self.valid(size, cls) if x["gb"].get("path") == path)

    def mmq(self):
        m = self.kinds("mmq")
        return (m[-1]["inplace"], m[-1]["layers"]) if m else None

    def startup(self):
        s = self.kinds("startup")
        if not s:
            return None
        x = s[-1]
        return (x["direct"], x["verify"], x["copy_direct"]) if not x.get("ignored") else ("ignored",)


def summary(a):
    out = []

    def p(s=""):
        out.append(s)

    arms = a.arms.split()
    planned = (a.planned or a.arms).split()
    A = {n: Arm(a.dir, n) for n in arms}
    inc, fail, ok = [], [], []

    def need(n):
        return n in A and A[n].gb is not None

    p(f"# L5 window summary{(' ' + a.tag) if a.tag else ''}")
    p(f"(e) mode: {e_mode(a.dir)} (from {os.path.join(a.dir, 'e_mode')}; absent = two)")
    p()
    p(f"arms run: {' '.join(arms)}; planned: {' '.join(planned)}")
    miss = [n for n in planned if not need(n)]
    if miss:
        inc.append(f"planned arm(s) without data: {' '.join(miss)}")
    for n in ("BASE", "HOST", "L5"):
        if not need(n):
            inc.append(f"no {n} data")
    sizes = sorted(set().union(*[set(A[n].sizes()) for n in ("BASE", "HOST", "L5") if need(n)])) if any(need(n) for n in ("BASE", "HOST", "L5")) else []
    large = [s for s in sizes if s >= LARGE]
    small = [s for s in sizes if s < LARGE]

    # ---- global per arm
    p()
    p("## Validity per arm")
    p("arm | MMQ in place | GIVEBACK startup | power.limit | restarts | speed tok/s (vs BASE) | setup valid | slot restore failed")
    p("--- | --- | --- | --- | --- | --- | --- | ---")
    base_speed = (A["BASE"].speed or {}).get("median_tok_s") if "BASE" in A else None
    all_limits = set()
    for n in arms:
        x = A[n]
        why = []
        mm = x.mmq()
        if mm != MMQ_WANT:
            why.append(f"MMQ in place {mm}")
        su = x.startup()
        want = EXPECT_STARTUP.get(n, "?")
        if want != "?" and su != want:
            why.append(f"startup line {su}, want {want}")
        if len(x.limits) != 1:
            why.append(f"power.limit {sorted(x.limits) or 'none'}")
        all_limits |= x.limits
        if x.restarts:
            why.append(f"{x.restarts} engine restart line(s)")
        sp = (x.speed or {}).get("median_tok_s")
        rel = None if not sp or not base_speed else sp / base_speed - 1
        if n in TIMED:                       # (VHASH / HBASE hash the state after every request: their speed is info)
            if sp is None:
                why.append("no speed sanity")
            elif rel is not None and abs(rel) > SPEED_TOL:
                why.append(f"speed {sp:.0f} tok/s {rel * 100:+.1f} % vs BASE (> {SPEED_TOL * 100:.0f} %)")
        reps = [r for s in x.sizes() for r in ((x.gb or {}).get("sizes", {}).get(str(s), {}).get("reps", [])) if not r.get("prime")]
        sv = f"{sum(1 for r in reps if r['setup']['valid'])}/{len(reps)}"
        p(f"{n} | {mm} | {su} | {sorted(x.limits)} | {x.restarts} | {f(sp, 0)} ({'-' if rel is None else f'{rel * 100:+.1f} %'}) | {sv} | {x.slotfail}")
        if why:
            inc.append(f"{n}: " + "; ".join(why))
        if x.gb is not None and x.gb.get("partial"):
            p(f"(note: {n} gb.json is partial: {x.gb.get('stop')})")
    if len(all_limits) > 1:
        inc.append(f"power.limit differs between arms: {sorted(all_limits)}")
    if "VHASH" in A and "HBASE" in A:
        sv, sh = (A["VHASH"].speed or {}).get("median_tok_s"), (A["HBASE"].speed or {}).get("median_tok_s")
        p(f"(info: speed of the untimed hash arms VHASH {f(sv, 0)} / HBASE {f(sh, 0)} tok/s"
          + (f", {(sv / sh - 1) * 100:+.1f} %" if sv and sh else "") + "; not judged - STATE_HASH runs after every request)")
    # restore refusals: a 'restoring slot .. failed' (e.g. L5's 'a checkpoint stage part of another length') rereads the
    # prompt - a regression only L5 can show: L5 above max(BASE, BASE2, HOST), or VHASH above HBASE -> FAIL
    sf_ref = max([A[n].slotfail for n in ("BASE", "BASE2", "HOST") if n in A] or [0])
    for n, ref_n in (("L5", sf_ref), ("VHASH", A["HBASE"].slotfail if "HBASE" in A else sf_ref)):
        if n in A:
            st = "PASS" if A[n].slotfail <= ref_n else "FAIL"
            p(f"==> slot restore failed {n}: {A[n].slotfail} 'restoring slot .. failed' line(s), reference {ref_n} "
              f"({'max of BASE / BASE2 / HOST' if n == 'L5' else 'HBASE'}) {st}")
            for t in A[n].slotfail_text[:4]:
                p(f"    {t}")
            (ok if st == "PASS" else fail).append(f"slot restore failed {n}")
    p()

    # ---- tables
    p("## Give-back cells (measured reps; 'in X ms' total / copy_ms, p50 / p95, n)")
    p("cell | arm | n | paths | tokens p50 | total p50 / p95 | copy p50 / p95 | T2 TTFT p50 s")
    p("--- | --- | --- | --- | --- | --- | --- | ---")
    for s in sizes:
        for cls in CLASSES:
            for n in arms:
                if not need(n):
                    continue
                x = A[n]
                v = x.valid(s, cls)
                paths = {}
                for it in v:
                    k = it["gb"].get("path") or "-"
                    paths[k] = paths.get(k, 0) + 1
                cp = [it["gb"]["copy_ms"] for it in v if it["gb"].get("copy_ms") is not None]
                tt = [it["gb"]["total_ms"] for it in v]
                p(f"{kname(s)} {cls} | {n} | {len(v)}/{len(x.items(s, cls))} | {' '.join(f'{k}:{c}' for k, c in sorted(paths.items())) or '-'} | "
                  f"{f(med(x.tokens(s, cls)), 0)} | {f(med(tt))} / {f(pct(tt, 95))} | {f(med(cp))} / {f(pct(cp, 95))} | "
                  f"{f(med([it['ttft_s'] for it in v]), 3)}")
    p()
    p("full (control) | arm | n | paths | total p50 | copy p50")
    p("--- | --- | --- | --- | --- | ---")
    for s in sizes:
        for n in arms:
            if not need(n):
                continue
            v = A[n].fulls(s)
            paths = {}
            for it in v:
                k = it["gb"].get("path") or "-"
                paths[k] = paths.get(k, 0) + 1
            p(f"{kname(s)} full | {n} | {len(v)} | {' '.join(f'{k}:{c}' for k, c in sorted(paths.items())) or '-'} | "
              f"{f(med([it['gb']['total_ms'] for it in v]))} | {f(med([it['gb']['copy_ms'] for it in v if it['gb'].get('copy_ms') is not None]))}")
    p()

    # ---- path proof
    p("## Decision lines")
    proof = {}
    for s in sizes:
        for cls in CLASSES:
            why = []
            for n in ("BASE", "BASE2"):
                if need(n) and len(A[n].valid(s, cls)) < PATH_MIN:
                    why.append(f"{n} {len(A[n].valid(s, cls))} lines")
            for n, path in REF_PATH.items():
                if need(n) and A[n].path_n(s, cls, path) < PATH_MIN:
                    why.append(f"{n} {A[n].path_n(s, cls, path)} {path}")
            proof[(s, cls)] = not why and need("HOST") and need("L5")
            p(f"==> path proof {kname(s)} {cls}: " + ("PASS" if proof[(s, cls)] else f"INCONCLUSIVE ({'; '.join(why) or 'arms missing'}, want >= {PATH_MIN})"))
            if not proof[(s, cls)]:
                inc.append(f"path proof {kname(s)} {cls}")

    # ---- (a)
    for s in sizes:
        for cls in CLASSES:
            pm = PROD_MED[cls].get(s)
            bm = med(A["BASE"].totals(s, cls)) if need("BASE") else None
            if cls == "turn" and s >= LARGE and pm is not None:
                if bm is None:
                    p(f"==> (a) {kname(s)} turn: BASE no data INCONCLUSIVE")
                    inc.append(f"(a) {kname(s)} turn: no data")
                elif abs(bm / pm - 1) <= A_TOL:
                    p(f"==> (a) {kname(s)} turn: BASE total p50 {bm:.1f} ms vs production {pm:.0f} ms ({(bm / pm - 1) * 100:+.1f} %, band +-{A_TOL * 100:.0f} %) PASS")
                else:
                    p(f"==> (a) {kname(s)} turn: BASE total p50 {bm:.1f} ms vs production {pm:.0f} ms ({(bm / pm - 1) * 100:+.1f} %, outside +-{A_TOL * 100:.0f} %) INCONCLUSIVE")
                    inc.append(f"(a) {kname(s)} turn not representative")
            else:
                p(f"==> (a) {kname(s)} {cls}: BASE total p50 {f(bm)} ms" + (f" vs production {pm:.0f} ms" if pm else "") + " INFO")

    # ---- HOST representativeness: HOST (the copy_ms reference) must behave like production's binary on the large cells
    host_rep = {}
    for s in large:
        for cls in CLASSES:
            if not (need("HOST") and need("BASE") and need("BASE2")):
                break
            h, b1, b2 = med(A["HOST"].totals(s, cls)), med(A["BASE"].totals(s, cls)), med(A["BASE2"].totals(s, cls))
            if None in (h, b1, b2):
                p(f"==> HOST representative {kname(s)} {cls}: HOST {f(h)} / BASE {f(b1)} / BASE2 {f(b2)} ms - missing INCONCLUSIVE")
                inc.append(f"HOST representative {kname(s)} {cls}: no data")
                host_rep[(s, cls)] = False
                continue
            lo, hi = min(b1, b2) * (1 - HOST_TOL) - HOST_ABS_MS, max(b1, b2) * (1 + HOST_TOL) + HOST_ABS_MS
            good = lo <= h <= hi
            host_rep[(s, cls)] = good
            p(f"==> HOST representative {kname(s)} {cls}: HOST total p50 {h:.1f} ms in [{lo:.1f}, {hi:.1f}] from BASE {b1:.1f} / "
              f"BASE2 {b2:.1f} ms ({(h / b1 - 1) * 100:+.1f} % vs BASE) {'PASS' if good else 'INCONCLUSIVE'}")
            if not good:
                inc.append(f"HOST representative {kname(s)} {cls}")
    if not (need("HOST") and need("BASE") and need("BASE2")):
        p("==> HOST representative: HOST / BASE / BASE2 missing INCONCLUSIVE")
        inc.append("HOST representative: arms missing")

    # ---- (b) (c) (d)
    for s in sizes:
        for cls in CLASSES:
            if not proof.get((s, cls)):
                p(f"==> (b/c/d) {kname(s)} {cls}: not evaluated (no path proof)")
                continue
            l5 = A["L5"].copies(s, cls, "direct-ckpt")
            ho = A["HOST"].copies(s, cls, "host-ckpt")
            m5, mh = med(l5), med(ho)
            if s >= LARGE:
                kt = (med(A["L5"].tokens(s, cls)) or s) / 1000.0
                cap = B_ABS_MS + B_PER_KTOK * kt
                good = m5 <= B_RATIO * mh and m5 <= cap
                p(f"==> (b) {kname(s)} {cls}: L5 copy p50 {m5:.1f} ms vs HOST {mh:.1f} ms (ratio {m5 / mh:.3f}, want <= {B_RATIO}) "
                  f"and cap {cap:.1f} ms (100 + 1.5 x {kt:.1f} ktok) {'PASS' if good else 'FAIL'}")
                (ok if good else fail).append(f"(b) {kname(s)} {cls}")
                q = pct(l5, 95) if len(l5) >= D_P95_N else max(l5)
                good = q <= mh
                p(f"==> (d) {kname(s)} {cls}: L5 copy {'p95' if len(l5) >= D_P95_N else 'max (n < 20)'} {q:.1f} ms vs HOST p50 {mh:.1f} ms (n {len(l5)}) {'PASS' if good else 'FAIL'}")
                if not good:
                    p(f"    (d) {kname(s)} {cls}: L5 copy_ms p95 {pct(l5, 95):.1f} ms, max {max(l5):.1f} ms; all: {', '.join(f'{v:.1f}' for v in sorted(l5))}")
                (ok if good else fail).append(f"(d) {kname(s)} {cls}")
            else:
                good = m5 <= C_RATIO * mh
                p(f"==> (c) {kname(s)} {cls}: L5 copy p50 {m5:.1f} ms vs HOST {mh:.1f} ms (ratio {m5 / mh:.3f}, want <= {C_RATIO}) {'PASS' if good else 'FAIL'}")
                (ok if good else fail).append(f"(c) {kname(s)} {cls}")

    # ---- (e) control + drift band
    for s in sizes:
        b1 = med([x["gb"]["total_ms"] for x in A["BASE"].fulls(s)]) if need("BASE") else None
        b2 = med([x["gb"]["total_ms"] for x in A["BASE2"].fulls(s)]) if need("BASE2") else None
        l5 = med([x["gb"]["total_ms"] for x in A["L5"].fulls(s)]) if need("L5") else None
        l5c = med([x["gb"]["copy_ms"] for x in A["L5"].fulls(s) if x["gb"].get("copy_ms") is not None]) if need("L5") else None
        hoc = med([x["gb"]["copy_ms"] for x in A["HOST"].fulls(s) if x["gb"].get("copy_ms") is not None]) if need("HOST") else None
        if None in (b1, b2, l5):
            p(f"==> (e) {kname(s)} full: BASE {f(b1)} / BASE2 {f(b2)} / L5 {f(l5)} ms - missing INCONCLUSIVE")
            inc.append(f"(e) {kname(s)} no data")
            continue
        lo, hi = min(b1, b2) * (1 - E_TOL) - E_ABS_MS, max(b1, b2) * (1 + E_TOL) + E_ABS_MS
        upper = e_mode(a.dir) == "upper"   # confirmatory re-run 2026-12-05 (pre-registered, #23544 + review wf_d7c1e268)
        if upper:
            ns = {n: len(A[n].fulls(s)) for n in ("BASE", "BASE2", "L5")}
            drift = max(b1, b2) / min(b1, b2) - 1
            if min(ns.values()) < E_UP_MIN_N or drift > E_UP_DRIFT:
                why = (f"valid fulls {ns} (want >= {E_UP_MIN_N} each)" if min(ns.values()) < E_UP_MIN_N
                       else f"BASE / BASE2 drift {drift * 100:.1f} % > {E_UP_DRIFT * 100:.0f} %")
                p(f"==> (e) {kname(s)} full: L5 {l5:.1f} / BASE {b1:.1f} / BASE2 {b2:.1f} ms (mode upper): {why} INCONCLUSIVE")
                inc.append(f"(e) {kname(s)} {why}")
                continue
        good = l5 <= hi if upper else lo <= l5 <= hi
        below = upper and l5 < lo
        p(f"==> (e) {kname(s)} full: L5 total p50 {l5:.1f} ms, band [{lo:.1f}, {hi:.1f}] from BASE {b1:.1f} / BASE2 {b2:.1f} ms; "
          f"copy_ms L5 {f(l5c)} vs HOST {f(hoc)}{' (mode upper: only > upper bound fails)' if upper else ''} {'PASS' if good else 'FAIL'}"
          f"{' (INFO: below the lower bound)' if below else ''}")
        (ok if good else fail).append(f"(e) {kname(s)}")
    for s in sizes:
        for cls in CLASSES:
            if need("BASE") and need("BASE2"):
                b1, b2 = med(A["BASE"].totals(s, cls)), med(A["BASE2"].totals(s, cls))
                p(f"==> drift band {kname(s)} {cls}: BASE {f(b1)} / BASE2 {f(b2)} ms" +
                  (f" ({(b2 / b1 - 1) * 100:+.1f} %)" if b1 and b2 else "") + " INFO")

    # ---- identity
    def shas(n):
        d = {}
        if not need(n):
            return d
        for s in A[n].sizes():
            for cls in CLASSES:
                for it in A[n].items(s, cls, prime=True):
                    if it.get("sha") and not (it.get("req") or {}).get("err") and (it.get("completion_tokens") or 0) > 0:
                        rep = it.get("_rep")
                        d[(s, cls, rep)] = it["sha"]
        return d

    for n in arms:          # (the rep number of each item, for the pairing)
        if need(n):
            for s, S in A[n].gb.get("sizes", {}).items():
                for r in S.get("reps", []):
                    for cls in CLASSES:
                        if r.get(cls):
                            r[cls]["_rep"] = r["rep"]
    # pairs: the timed arms (HOST, L5, BASE2) against BASE - the same request sequence (13 reps + fulls per size);
    # VHASH against HBASE - the untimed sequence (fewer reps, no fulls: its history differs from BASE's from the second
    # size on, so VHASH vs BASE is only info); HBASE vs BASE: info (history)
    def ident(n, refn):
        r, o = shas(refn), shas(n)
        common = set(r) & set(o)
        diff = sorted(k for k in common if r[k] != o[k])
        miss = [f"{kname(s)} {cls}" for s in sizes for cls in CLASSES if not any(k[0] == s and k[1] == cls for k in common)]
        return common, diff, miss

    ref = shas("BASE")
    id_state = "PASS"
    ref_bad = {}
    for n, refn in (("BASE2", "BASE"), ("HBASE", "BASE")):
        if need(n) and need(refn):
            common, diff, miss = ident(n, refn)
            if n == "BASE2":
                p(f"==> identity BASE2 vs BASE: {len(common) - len(diff)} of {len(common)} identical (reference self-check) {'PASS' if not diff else 'INCONCLUSIVE'}")
                if diff:
                    ref_bad["BASE"] = True
            else:
                p(f"==> identity HBASE vs BASE: {len(common) - len(diff)} of {len(common)} identical (info: different request history after the first size) INFO")
    for n, refn in (("L5", "BASE"), ("HOST", "BASE"), ("VHASH", "HBASE")):
        if not need(n):
            continue
        if not need(refn):
            p(f"==> identity {n} vs {refn}: {refn} not run INCONCLUSIVE")
            inc.append(f"identity {n}: no {refn}")
            id_state = "INCONCLUSIVE" if id_state == "PASS" else id_state
            continue
        common, diff, miss = ident(n, refn)
        st = "PASS"
        if diff:
            st = "INCONCLUSIVE (BASE itself not deterministic)" if (refn == "BASE" and ref_bad.get("BASE")) else "FAIL"
        elif miss and n in ("L5", "VHASH"):
            st = "INCONCLUSIVE"
        p(f"==> identity {n} vs {refn}: {len(common) - len(diff)} of {len(common)} identical"
          + (f"; differ: {', '.join(f'{kname(k[0])} {k[1]} rep {k[2]}' for k in diff[:8])}" if diff else "")
          + (f"; cells without a pair: {', '.join(miss)}{' (info)' if n == 'HOST' else ''}" if miss else "") + f" {st}")
        if st == "FAIL":
            fail.append(f"identity {n}")
            id_state = "FAIL"
        elif st != "PASS":
            inc.append(f"identity {n}")
            if id_state == "PASS":
                id_state = "INCONCLUSIVE"
    if not ref:
        inc.append("identity: no BASE replies")

    # ---- hash (HBASE vs VHASH)
    if need("HBASE") and need("VHASH"):
        def hashes(n, direct_only):
            d = {}
            for s in A[n].sizes():
                for cls in CLASSES:
                    for it in A[n].items(s, cls, prime=True):
                        if not it.get("hash"):
                            continue
                        if direct_only and not (it.get("gb") and it["gb"].get("path") == "direct-ckpt"):
                            continue
                        d[(s, cls, it.get("_rep"))] = it["hash"]
            return d
        hb, hv = hashes("HBASE", False), hashes("VHASH", True)
        common = sorted(set(hb) & set(hv))
        diff = [k for k in common if any(hb[k].get(x) != hv[k].get(x) for x in HASH_KEYS_EQ)]
        other = [k for k in common if k not in diff and any(hb[k].get(x) != hv[k].get(x) for x in ("stale", "mtp", "dead", "ple"))]
        kinds = {k[1] for k in common}
        if diff:
            st = "FAIL"
            fail.append("hash")
        elif len(common) < HASH_MIN_PAIRS or not {"turn", "chain"} <= kinds:
            st = "INCONCLUSIVE"
            inc.append("hash: too few pairs")
        else:
            st = "PASS"
        p(f"==> hash HBASE vs VHASH (stage 0; {'/'.join(HASH_KEYS_EQ)}): {len(common) - len(diff)} of {len(common)} pairs equal "
          f"(classes {sorted(kinds)}; want >= {HASH_MIN_PAIRS} with turn and chain)"
          + (f"; differ: {', '.join(f'{kname(k[0])} {k[1]} rep {k[2]}' for k in diff[:8])}" if diff else "")
          + (f"; stale/mtp/dead/ple differ on {len(other)} (info)" if other else "") + f" {st}")
    else:
        p("==> hash: HBASE / VHASH not run INCONCLUSIVE")
        inc.append("hash not run")

    # ---- verify (VHASH)
    if need("VHASH"):
        x = A["VHASH"]
        vok = [v for v in x.kinds("verify") if v["ok"]]
        verr = [v for v in x.kinds("verify") if not v["ok"]]
        after = sum(1 for g in x.kinds("gb") if g.get("path") == "host-ckpt-after-verify-err")
        big = sum(len([v for v in it.get("verify", []) if v.get("ok")]) for s in x.sizes() if s >= VERIFY_64K
                  for cls in CLASSES for it in x.items(s, cls, prime=True))
        if verr or after:
            st = "FAIL"
            fail.append("verify")
        elif len(vok) < VERIFY_MIN_OK or big < VERIFY_MIN_64K:
            st = "INCONCLUSIVE"
            inc.append("verify: too few")
        else:
            st = "PASS"
        p(f"==> verify VHASH: ok {len(vok)} (>= {VERIFY_MIN_OK}; {big} in cells >= {VERIFY_64K // 1000}K, >= {VERIFY_MIN_64K}), "
          f"ERR {len(verr)}, path=host-ckpt-after-verify-err {after} {st}")
        for v in verr[:5]:
            p(f"    {v.get('text')}")
    else:
        p("==> verify: VHASH not run INCONCLUSIVE")
        inc.append("verify not run")

    # ---- info: TTFT deltas, totals L5 vs BASE
    for s in sizes:
        for cls in CLASSES:
            if need("BASE") and need("L5"):
                tb = med([it["ttft_s"] for it in A["BASE"].valid(s, cls)])
                tl = med([it["ttft_s"] for it in A["L5"].valid(s, cls)])
                gb_ = med(A["BASE"].totals(s, cls))
                gl = med(A["L5"].totals(s, cls))
                p(f"==> info {kname(s)} {cls}: total p50 BASE {f(gb_)} / L5 {f(gl)} ms; T2 TTFT p50 BASE {f(tb, 3)} / L5 {f(tl, 3)} s"
                  + (f" (delta {(tl - tb) * 1000:+.0f} ms)" if tb is not None and tl is not None else "") + " INFO")

    verdict = "FAIL" if fail else ("INCONCLUSIVE" if inc else "PASS")
    p()
    p(f"==> decide L5: {verdict}" + (f" - failed: {', '.join(fail)}" if fail else "")
      + (f" - inconclusive: {'; '.join(inc)}" if inc else "") + f" ({len(ok)} criteria passed)")
    print("\n".join(out))
    return 0


def base_gate(d, min_n):
    """after BASE: does the bench produce the give-backs at all?  rc 0 = go on, 1 = stop (why: line).  Judged on the
    large cells (>= 32K) only; the small (9K) cell's shortfall is printed (the summary's path proof makes it
    INCONCLUSIVE) but does not throw the night's 32K-128K measurement away.  The early probe's result and the T1 / B
    'takes' slot pairs are printed so a failure is diagnosable at once."""
    x = Arm(Path(d).parent, Path(d).name)
    why, note = [], []
    if x.gb is None:
        why.append("no gb.json")
    else:
        pr = x.gb.get("probe")
        if pr is not None and not pr.get("ok"):
            why.append(f"early probe failed at {kname(pr.get('size', 0))} (setup valid {pr.get('setup_valid')} of {pr.get('reps')}, "
                       f"chain {pr.get('chain')}, turn {pr.get('turn')}; {'; '.join(pr.get('setup_why') or []) or 'no class line'})")
        if x.mmq() != MMQ_WANT:
            why.append(f"MMQ in place {x.mmq()} (want 48 of 48)")
        planned = [int(s) for s in str((x.gb.get("args") or {}).get("sizes", "")).split(",") if s.strip()]
        for s in planned:
            if s not in x.sizes():
                (why if s >= LARGE else note).append(f"{kname(s)} not run")
                continue
            for cls in CLASSES:
                n = len(x.valid(s, cls))
                if n < min_n:
                    (why if s >= LARGE else note).append(f"{kname(s)} {cls} {n} give-backs (want >= {min_n})")
        pairs = {}
        for s in x.sizes():
            for r in ((x.gb.get("sizes") or {}).get(str(s)) or {}).get("reps", []):
                sl = (r.get("setup") or {}).get("slots") or {}
                k = f"{sl.get('t1')}/{sl.get('b')}"
                pairs[k] = pairs.get(k, 0) + 1
        print(f"==> BASE gate info: T1/B 'takes' slot pairs {' '.join(f'{k}:{v}' for k, v in sorted(pairs.items())) or 'none'} "
              f"(T1 and B must sit in different pipeline groups of 3 slots)")
    if note:
        print(f"==> BASE gate note: small cell short - {'; '.join(note)} (the summary marks it INCONCLUSIVE; not a stop)")
    if why:
        print(f"==> BASE gate: FAIL ({'; '.join(why)})")
        print(f"why: {'; '.join(why)}")
        return 1
    print(f"==> BASE gate: PASS (every cell >= {LARGE // 1000}K has >= {min_n} give-backs of its class, MMQ 48 of 48)")
    return 0


# ---- self-test --------------------------------------------------------------------------------------------------------
def _mk(root, name, copy, total, path, shas, hashes=None, verify=False, startup=None, speed=6500.0, n=13, full_total=None,
        mmq=48, limit=380, sizes=(128000, 64000, 32000, 9000), slotfail=0, probe=None, valid=None):
    d = Path(root) / name
    d.mkdir(parents=True, exist_ok=True)
    S = {}
    for s in sizes:
        reps = []
        for r in range(n + 1):
            rec = {"size": s, "rep": r, "prime": r == 0, "setup": {"valid": True, "slots": {"t1": 0, "b": 3}}}
            for cls in CLASSES:
                k = s / 1000.0
                g = {"kind": "gb", "slot": 1, "tokens": s - 100, "what": "", "cls": cls,
                     "total_ms": total(s, cls, r), "path": path, "copy_ms": None if path is None else copy(s, cls, r),
                     "verify_ms": 600.0 if verify else None}
                it = {"role": cls, "valid": True if valid is None else valid(s, cls, r), "why": "", "req": {}, "ttft_s": 0.5 + k / 400, "sha": shas(s, cls, r),
                      "completion_tokens": 32, "gb": g, "gb_all": [g],
                      "verify": [{"kind": "verify", "ok": True, "tokens": s}] if verify else [],
                      "hash": hashes(s, cls, r) if hashes else None}
                rec[cls] = it
            reps.append(rec)
        fu = [{"valid": True, "gb": {"cls": "full", "tokens": s, "total_ms": (full_total or (lambda s: 0.002 * s + 80))(s),
                                     "path": None if path is None else "direct", "copy_ms": None if path is None else 0.0015 * s + 60}}
              for _ in range(10)]
        S[str(s)] = {"reps": reps, "full": fu, "skipped": False}
    g = {"sizes": S, "args": {"sizes": ",".join(str(s) for s in sizes)}}
    if probe is not None:
        g["probe"] = probe
    (d / "gb.json").write_text(json.dumps(g))
    (d / "speed.json").write_text(json.dumps({"median_tok_s": speed}))
    log = [f"strata serve: prompt MMQ reads resident experts in place (STRATA_MMQ_DIRECT=1): {mmq} of 48 layers"]
    if startup:
        log.append(f"strata batch: STRATA_SLOT_GIVEBACK_DIRECT={startup[0]} (verify={startup[1]}, slot copy direct={startup[2]})")
    if verify:
        log += [f"strata batch: giveback verify: ok slot 1 tokens {s} stages 4 layers 12 (600.0 ms)" for s in sizes for _ in range(2 * n)]
    log += ["strata batch: restoring slot 1 failed (a checkpoint stage part of another length); reading the prompt"] * slotfail
    (d / "engine.log").write_text("\n".join(log) + "\n")
    (d / "server.out").write_text("ok\n")
    (d / "power.csv").write_text("".join(f"1,gb,{i},{limit},300,60,1800,1,1,90,0x0\n" for i in range(4)))
    return d


def self_test():
    bad = []

    def chk(c, msg):
        print(f"  {'PASS' if c else 'FAIL'}: {msg}")
        if not c:
            bad.append(msg)

    def run_sum(root, arms="BASE HOST L5 BASE2 VHASH HBASE"):
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            summary(argparse.Namespace(dir=str(root), arms=arms, planned=None, tag="selftest"))
        return buf.getvalue()

    def verdict(txt):
        m = re.search(r"==> decide L5: (\w+)", txt)
        return m.group(1) if m else None

    sha = lambda s, c, r: f"{s}{c}{r}"
    hsh = lambda s, c, r: {"L": s, "kv": f"k{s}{c}{r}", "pooled_full": "p", "tail": "t", "gdn": "g", "stale": "s", "mtp": "m", "dead": "d", "ple": "e"}
    prod_turn = {128000: 1424.0, 64000: 667.0, 32000: 386.0, 9000: 150.0}
    tot = lambda s, c, r: prod_turn[s] * (1.0 if c == "turn" else 1.4) + (r % 3)
    host_copy = lambda s, c, r: 100 + 9 * s / 1000 + (r % 3)                  # ~100 ms + 9 ms/ktok (the host round trip)
    l5_copy = lambda s, c, r: 20 + 0.6 * s / 1000 + (r % 3)
    tmp = Path(tempfile.mkdtemp(prefix="l5sum-"))
    try:
        def world(root, **kw):
            _mk(root, "BASE", None, tot, None, sha)
            _mk(root, "BASE2", None, tot, None, sha)
            _mk(root, "HOST", host_copy, kw.get("host_tot", tot), "host-ckpt", sha, startup=(0, 0, 1))
            _mk(root, "L5", kw.get("l5_copy", l5_copy), kw.get("l5_tot", tot), kw.get("l5_path", "direct-ckpt"),
                kw.get("l5_sha", sha), startup=(1, 0, 1), full_total=kw.get("l5_full"), mmq=kw.get("l5_mmq", 48),
                speed=kw.get("l5_speed", 6500.0), slotfail=kw.get("l5_slotfail", 0))
            _mk(root, "VHASH", l5_copy, tot, "direct-ckpt", kw.get("vh_sha", sha), hashes=kw.get("vh", hsh), verify=True,
                startup=(1, 1, 1), n=3, speed=kw.get("vh_speed", 6500.0))
            _mk(root, "HBASE", None, tot, None, kw.get("hb_sha", sha), hashes=hsh, n=3, speed=kw.get("hb_speed", 6500.0))
            if kw.get("verr"):
                with open(root / "VHASH" / "engine.log", "a") as fh:
                    fh.write("strata batch: giveback verify: ERR slot 1 tokens 65536: stage 1 layer 2: differ (300.0 ms); the host path runs\n")
        r = tmp / "pass"
        world(r)
        t = run_sum(r)
        chk(verdict(t) == "PASS", f"a good L5 -> PASS ({verdict(t)})")
        chk("==> (b) 128K turn" in t and "==> (c) 9K chain" in t and "==> (d) 64K chain" in t and "==> (e) 32K full" in t,
            "every criterion is printed per cell")
        r = tmp / "slow"
        world(r, l5_copy=lambda s, c, r: 0.5 * host_copy(s, c, r))
        t = run_sum(r)
        chk(verdict(t) == "FAIL" and "(b) 128K turn" in t.split("==> decide")[1], "L5 copy at 0.5 x HOST -> FAIL (b)")
        r = tmp / "cap"
        world(r, l5_copy=lambda s, c, r: 320.0 if s == 128000 else l5_copy(s, c, r))     # ratio 0.26 ok, cap 291.9 ms not
        t = run_sum(r)
        chk(verdict(t) == "FAIL" and "(b) 128K" in t.split("==> decide")[1], "L5 128K copy 320 ms > cap 100 + 1.5 x 127.9 -> FAIL (b)")
        r = tmp / "small"
        world(r, l5_copy=lambda s, c, r: l5_copy(s, c, r) if s >= LARGE else 1.2 * host_copy(s, c, r))
        t = run_sum(r)
        chk(verdict(t) == "FAIL" and "(c) 9K" in t.split("==> decide")[1], "9K L5 copy 1.2 x HOST -> FAIL (c)")
        r = tmp / "tail"
        world(r, l5_copy=lambda s, c, r: 500.0 if (r == 5 and s >= LARGE) else l5_copy(s, c, r))   # 32K HOST p50 ~389 ms
        t = run_sum(r)
        chk(verdict(t) == "FAIL" and "(d) 32K" in t.split("==> decide")[1], "one L5 copy above HOST p50 (n < 20: the max) -> FAIL (d)")
        r = tmp / "nopath"
        world(r, l5_path="host-ckpt")
        t = run_sum(r)
        chk(verdict(t) == "INCONCLUSIVE" and "path proof 128K turn" in t, "L5 lines without direct-ckpt -> INCONCLUSIVE (path proof)")
        r = tmp / "ident"
        world(r, l5_sha=lambda s, c, r: "x" if (s, c, r) == (64000, "chain", 3) else sha(s, c, r))
        t = run_sum(r)
        chk(verdict(t) == "FAIL" and "identity L5" in t.split("==> decide")[1], "one L5 reply differs -> FAIL (identity)")
        r = tmp / "hash"
        world(r, vh=lambda s, c, r: dict(hsh(s, c, r), kv="zz") if (s, c, r) == (128000, "turn", 2) else hsh(s, c, r))
        t = run_sum(r)
        chk(verdict(t) == "FAIL" and "hash" in t.split("==> decide")[1], "one STATE_HASH kv differs -> FAIL (hash)")
        r = tmp / "verr"
        world(r, verr=True)
        t = run_sum(r)
        chk(verdict(t) == "FAIL" and "verify" in t.split("==> decide")[1], "a 'giveback verify: ERR' -> FAIL (verify)")
        r = tmp / "full"
        world(r, l5_full=lambda s: 0.002 * s * 1.3 + 80)
        t = run_sum(r)
        chk(verdict(t) == "FAIL" and "(e)" in t.split("==> decide")[1], "L5 full give-backs 30 % slower -> FAIL (e)")
        os.environ["L5_E_MODE"] = "upper"   # the environment must NOT change the rule (only <dir>/e_mode does)
        try:
            t = run_sum(r)
            chk("(e) mode: two" in t, "L5_E_MODE in the environment is ignored by the summary (no e_mode file -> two)")
        finally:
            os.environ.pop("L5_E_MODE", None)
        (r / "e_mode").write_text("upper\n")
        t = run_sum(r)
        chk(verdict(t) == "FAIL" and "(e)" in t.split("==> decide")[1] and "(e) mode: upper" in t,
            "mode upper: L5 full 30 % slower -> FAIL (e)")
        rf = tmp / "fullfast"
        world(rf, l5_full=lambda s: 0.002 * s * 0.7 + 80)
        t = run_sum(rf)
        chk(verdict(t) == "FAIL" and "(e)" in t.split("==> decide")[1], "mode two (default): L5 full 30 % faster -> FAIL (e)")
        (rf / "e_mode").write_text("upper\n")
        t = run_sum(rf)
        chk(verdict(t) == "PASS" and re.search(r"==> \(e\) 128K full: .* PASS \(INFO: below the lower bound\)", t) is not None,
            "mode upper: L5 full 30 % faster -> PASS, (e) line PASS + INFO")
        # boundaries in mode upper: BASE = BASE2 = 0.002 s + 80 -> hi = x * 1.05 + 5
        hi_of = lambda s: (0.002 * s + 80) * 1.05 + 5
        for nm, fn, want in (("at_hi", lambda s: hi_of(s), "PASS"), ("above_hi", lambda s: hi_of(s) + 1.0, "FAIL")):
            rb = tmp / nm
            world(rb, l5_full=fn)
            (rb / "e_mode").write_text("upper\n")
            t = run_sum(rb)
            chk(verdict(t) == want, f"mode upper: L5 full {nm} -> {want}")
        rd = tmp / "drift"
        world(rd)
        _mk(rd, "BASE2", None, tot, None, sha, full_total=lambda s: (0.002 * s + 80) * 1.2)
        (rd / "e_mode").write_text("upper\n")
        t = run_sum(rd)
        chk("(e)" in t and "drift" in t and verdict(t) == "INCONCLUSIVE", "mode upper: BASE2 20 % off BASE -> (e) INCONCLUSIVE (drift gate)")
        # the exact confirmatory re-run (README-l5.md): ARMS HBASE BASE L5 BASE2 HOST VHASH, 128K only, 13 reps + 13 fulls,
        # GB_VREPS 10, e_mode upper -> must be able to reach PASS (review wf_d7c1e268: hash / verify must not stay INCONCLUSIVE)
        rx, one = tmp / "rerun", (128000,)
        _mk(rx, "BASE", None, tot, None, sha, sizes=one, n=13)
        _mk(rx, "BASE2", None, tot, None, sha, sizes=one, n=13)
        _mk(rx, "HOST", host_copy, tot, "host-ckpt", sha, startup=(0, 0, 1), sizes=one, n=13)
        _mk(rx, "L5", l5_copy, tot, "direct-ckpt", sha, startup=(1, 0, 1), sizes=one, n=13)
        _mk(rx, "VHASH", l5_copy, tot, "direct-ckpt", sha, hashes=hsh, verify=True, startup=(1, 1, 1), sizes=one, n=10)
        _mk(rx, "HBASE", None, tot, None, sha, hashes=hsh, sizes=one, n=10)
        (rx / "e_mode").write_text("upper\n")
        t = run_sum(rx, arms="HBASE BASE L5 BASE2 HOST VHASH")
        chk(verdict(t) == "PASS", "confirmatory re-run layout (6 arms, 128K only, VREPS 10, upper) can PASS")
        if verdict(t) != "PASS":
            print("\n".join(l for l in t.splitlines() if "INCONCLUSIVE" in l or "FAIL" in l or "decide" in l))
        (rd / "e_mode").write_text("bogus\n")
        try:
            run_sum(rd); chk(False, "e_mode 'bogus' refused")
        except SystemExit:
            chk(True, "e_mode 'bogus' refused")
        r = tmp / "prod"
        world(r, l5_tot=tot)
        for nm in ("BASE", "BASE2"):
            _mk(r, nm, None, lambda s, c, r: 2.0 * tot(s, c, r), None, sha)
        t = run_sum(r)
        chk(verdict(t) == "INCONCLUSIVE" and "(a) 128K turn not representative" in t, "BASE 2x production -> INCONCLUSIVE (a)")
        r = tmp / "mmq"
        world(r, l5_mmq=15)
        t = run_sum(r)
        chk(verdict(t) == "INCONCLUSIVE" and "MMQ in place (15, 48)" in t, "an arm with 15 of 48 MMQ layers -> INCONCLUSIVE")
        r = tmp / "speed"
        world(r, l5_speed=5000.0)
        t = run_sum(r)
        chk(verdict(t) == "INCONCLUSIVE" and "speed" in t.split("==> decide")[1], "L5 speed -23 % vs BASE -> INCONCLUSIVE")
        r = tmp / "vhspeed"
        world(r, vh_speed=5000.0, hb_speed=5100.0)
        t = run_sum(r)
        chk(verdict(t) == "PASS", f"the untimed hash arms 23 % slower than BASE -> info only, still PASS ({verdict(t)})")
        r = tmp / "vhhist"
        hist = lambda s, c, r: "h" + sha(s, c, r) if s != 128000 else sha(s, c, r)     # untimed history differs from BASE's
        world(r, vh_sha=hist, hb_sha=hist)
        t = run_sum(r)
        chk(verdict(t) == "PASS" and "identity VHASH vs HBASE" in t, f"VHASH / HBASE differ from BASE but match each other -> PASS ({verdict(t)})")
        r = tmp / "vhdiff"
        world(r, vh_sha=lambda s, c, r: "x" if (s, c, r) == (32000, "turn", 2) else sha(s, c, r))
        t = run_sum(r)
        chk(verdict(t) == "FAIL" and "identity VHASH" in t.split("==> decide")[1], "VHASH differs from HBASE on one pair -> FAIL")
        r = tmp / "slotfail"
        world(r, l5_slotfail=2)
        t = run_sum(r)
        chk(verdict(t) == "FAIL" and "slot restore failed L5" in t.split("==> decide")[1] and "another length" in t,
            "2 'restoring slot .. failed' in L5, 0 in BASE / BASE2 / HOST -> FAIL")
        r = tmp / "hostrep"
        world(r, host_tot=lambda s, c, r: 1.3 * tot(s, c, r))
        t = run_sum(r)
        chk(verdict(t) == "INCONCLUSIVE" and "HOST representative 128K turn" in t.split("==> decide")[1],
            "HOST totals 30 % off BASE / BASE2 -> INCONCLUSIVE (HOST not representative)")
        r = tmp / "dlist"
        world(r, l5_copy=lambda s, c, r: 500.0 if (r == 5 and s >= LARGE) else l5_copy(s, c, r))
        t = run_sum(r)
        chk("(d) 32K turn: L5 copy_ms p95" in t and "500.0" in t.split("(d) 32K turn: L5 copy_ms p95")[1].split("\n")[0],
            "a (d) FAIL prints p95, max and every L5 copy_ms of the cell")
        r = tmp / "nobase2"
        world(r)
        t = run_sum(r, arms="BASE HOST L5 VHASH HBASE")
        chk(verdict(t) == "INCONCLUSIVE", "no BASE2 (no band for (e)) -> INCONCLUSIVE")
        # BASE gate
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc1 = base_gate(tmp / "pass" / "BASE", PATH_MIN)
            rc2 = base_gate(tmp / "nonexistent" / "BASE", PATH_MIN)
        _mk(tmp / "few", "BASE", None, tot, None, sha, n=5)
        with contextlib.redirect_stdout(buf):
            rc3 = base_gate(tmp / "few" / "BASE", PATH_MIN)
        chk(rc1 == 0 and rc2 == 1 and rc3 == 1 and "why: no gb.json" in buf.getvalue() and "give-backs (want >= 10)" in buf.getvalue(),
            "BASE gate: full data rc 0, no gb.json rc 1, 5 per cell rc 1")
        _mk(tmp / "small9", "BASE", None, tot, None, sha, valid=lambda s, c, r: s != 9000 or r < 4)
        _mk(tmp / "probe", "BASE", None, tot, None, sha, sizes=(128000,), n=2,
            probe={"size": 128000, "reps": 3, "setup_valid": 0, "chain": 0, "turn": 0, "ok": False,
                   "setup_why": ["B gave 31 tokens, not 128 (finish stop)"]})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc4 = base_gate(tmp / "small9" / "BASE", PATH_MIN)
            rc5 = base_gate(tmp / "probe" / "BASE", PATH_MIN)
        o = buf.getvalue()
        chk(rc4 == 0 and "BASE gate note: small cell short - 9K" in o and rc5 == 1 and "early probe failed at 128K" in o
            and "B gave 31 tokens" in o and "slot pairs 0/3:" in o,
            "BASE gate: only the 9K cell short -> note, rc 0; a failed early probe -> rc 1 with its why; T1/B slot pairs printed")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"==> l5_summary self-test: {'PASS' if not bad else 'FAIL (' + '; '.join(bad) + ')'}")
    return 0 if not bad else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", choices=("summary",))
    ap.add_argument("--dir")
    ap.add_argument("--arms", default="")
    ap.add_argument("--planned", default=None)
    ap.add_argument("--tag", default="")
    ap.add_argument("--base-gate", default=None)
    ap.add_argument("--min-n", type=int, default=PATH_MIN)
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.base_gate is not None:
        return base_gate(a.base_gate, a.min_n)
    if a.cmd == "summary" and a.dir and a.arms:
        return summary(a)
    ap.print_usage()
    return 2


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""fs_summary.py - the rules of the fresh-start (FS) window (window-fs.sh; README-fs.md 'Pre-registration', written
2026-12-05 before any data of the FS window).  The constants below carry the pre-registered rules; a change after the first
data would have to be marked as an amendment.

  Arms      12 fresh server starts in balanced pairs B1 O1 | O2 B2 | B3 O3 | O4 B4 | B5 O5 | O6 B6 (Codex-Astra #23724: O
            first in three pairs).  B = production's l6 binary + production.json exactly; O = the l7 binary + STRATA_CHECKS_
            FREE_DEFER=1 (the L7 deploy profile).  Workload per start: the speed probe + fs_bench.py run (the l7 window's full
            give-back block only: 128K, then 32K, warm-up + 5 x one_full each, the same key in every arm).
  (fs)      separately for 32K and 128K (Codex-Astra #23724): a start counts when it holds FULL_REPS (5) valid own-checkpoint
            fulls of that size ('all it holds, and N checkpoint(s) of its own[, moved]'); its value is the median of their
            give-back totals ('in X ms').  With >= MIN_STARTS (6) counted starts per side: PASS when
            median(O start medians) <= median(B start medians) x 1.05 + 10 ms (compared exactly on the decimal values), else
            FAIL; fewer counted starts on either side -> INCONCLUSIVE.
  decide    '==> decide FS (...): PASS' only when both sizes PASS and no other rule fails or is inconclusive; FAIL when any
            rule FAILs (a size, identity, a log rule, a CUDA / slot-restore error in an O start); else INCONCLUSIVE.
  (c)       full A reply sha256 (reasoning + content) equal across every arm that ran, key (size, rep) -> a difference FAILs;
            a planned key missing -> INCONCLUSIVE.
  (bind)    every B start ran B_EXE_SHA256 (c80bb794...) with production.json's env, every O start O_EXE_SHA256 (d6fe7648...)
            with production.json's env + exactly STRATA_CHECKS_FREE_DEFER=1 (arm.json sha256 recorded at the window's prep,
            config.json, the engine's /proc/PID/exe at boot) -> else INCONCLUSIVE.  On PASS the summary prints one
            'fs-binding: ...' line; deploy-l7.sh (FS_WIN) requires its target exe / config to equal it.
  (log)     O: the 'STRATA_CHECKS_FREE_DEFER=1 (...)' startup line, every l7 line parses, no 'checkpoint free queue full' line,
            the l6i lines as the l7 window judged them (l6i_summary.log_rule); B: 0 l7 and 0 l6i lines; every arm: GB_RE
            matches every give-back line.  A breach FAILs.
  (global)  per arm, as the l7 window: MMQ 48 of 48, the GIVEBACK_DIRECT and GIVEBACK_MOVE startup lines, one power.limit
            (and one across arms), no engine restart, speed within 15 % of the B starts' median, gb.json with the planned
            args (sizes 128000,32000, full_reps 5, one run_id) -> else INCONCLUSIVE; a CUDA error / slot restore failure: O ->
            FAIL, B -> INCONCLUSIVE.
  INFO      slow starts per side (start median > 262 ms at 128K) and the max per side; per pair O - B; per start the process
            facts (boot time, MemAvailable, page cache, hugepage counters, engine RSS / VmPin / VmLck / HugetlbPages /
            smaps AnonHugePages, VRAM, PCIe link gen / width); the thread placement at each scored full (serve candidates,
            slot-capture and stage threads on one CPU / SMT siblings / one L3); slow vs normal starts compared.
Also: --base-gate <dir/B1> (after B1: stop the window unless B1 measured as planned), --l7-ref <l7 summary.md> and
--fs-ref <fs summary.md> (deploy-l7.sh's alternative reference), --self-test.
"""
import argparse, contextlib, io, json, re, statistics, sys, tempfile
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _load(name, fn):
    import importlib.util
    sp = importlib.util.spec_from_file_location(name, HERE / fn)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


L7 = _load("l7_summary", "l7_summary.py")        # (unchanged) its Arm (gb / speed / engine log / power / l6i scan / l7 scan)
L6, S, GB, CKB = L7.L6, L7.S, L7.GB, L7.CKB
FSB = _load("fs_bench", "fs_bench.py")

# ---- pre-registered (README-fs.md, 2026-12-05, before any data) - do not change after data ---------------------------------
ARMS_FIXED = ("B1", "O1", "O2", "B2", "B3", "O3", "O4", "B4", "B5", "O5", "O6", "B6")
PAIRS = (("B1", "O1"), ("O2", "B2"), ("B3", "O3"), ("O4", "B4"), ("B5", "O5"), ("O6", "B6"))
B_ARMS = ("B1", "B2", "B3", "B4", "B5", "B6")       # production's l6 binary, production.json exactly
O_ARMS = ("O1", "O2", "O3", "O4", "O5", "O6")       # the l7 binary + STRATA_CHECKS_FREE_DEFER=1
SIZES = (32000, 128000)                             # judged separately (Codex-Astra #23724)
RUN_SIZES = "128000,32000"                          # the bench's order (as the l7 window's gb bench)
FULL_REPS = 5                                       # valid own-checkpoint fulls a start needs per size
MIN_STARTS = 6                                      # counted starts per side and size
B_TOL, B_ABS_MS = Fraction(105, 100), Fraction(10)  # median(O) <= median(B) x 1.05 + 10 ms
SLOW_MS_128K = 262                                  # INFO: a start whose 128K median exceeds this is 'slow'
SPEED_TOL = 0.15
MMQ_WANT = (48, 48)
DIRECT_STARTUP = (1, 0, 1)
B_EXE_NAME, B_EXE_SHA256 = "strata-212q50-l6-75c2f059", "c80bb7946976f072591630f5fd8cd327f499192c7218a1e53a39a24e0814fbab"
O_EXE_NAME, O_EXE_SHA256 = "strata-212q50-l7-b873f022", "d6fe7648bfa63c195808c24148a3fe0d784b016631cc4f0303f082e41e6e7c98"
O_ENV = {"STRATA_CHECKS_FREE_DEFER": "1"}           # the effective O profile = production.json's env + this, nothing else
O_ENV_TXT = "STRATA_CHECKS_FREE_DEFER=1"
VERDICT = "==> decide FS (l7 + STRATA_CHECKS_FREE_DEFER=1 vs l6, full give-back over fresh starts):"
VERDICT_PASS_RE = re.compile(r"^==> decide FS \(l7 \+ STRATA_CHECKS_FREE_DEFER=1 vs l6, full give-back over fresh starts\): PASS \(\d+ criteria passed\)$")
BIND_RE = re.compile(r"^fs-binding: b_exe_sha256=([0-9a-f]{64}) o_exe_sha256=([0-9a-f]{64}) o_env=(\S+)$")
# deploy-l7.sh's alternative reference: the l7 window's decide line may be INCONCLUSIVE only on these six judged lines
L7_ALLOWED = tuple(f"{r} full {k} give-back total" for k in ("32K", "128K") for r in ("(drift)", "(b'')", "(b-on)"))
L7_VERDICT_RE = re.compile(r"^==> decide L7 \(l7, STRATA_CHECKS_FREE_DEFER\): INCONCLUSIVE - inconclusive: (.*) \((\d+) criteria passed\)$")
L7_GAIN_RE = re.compile(r"^==> \(gain\) cold after many checkpoints X read_ms \(engine\): .* PASS$")
THREAD_GROUPS = (("slotpark", "strata-slotpark"), ("stage", "strata-stage"), ("ckpt", "strata-ckpt"), ("park", "strata-park-"),
                 ("hand", "strata-hand"), ("free", "strata-free"), ("pool", "strata-pool"), ("host", "strata-host"),
                 ("tier", "strata-tier"), ("lookahead", "strata-lookahea"))

f, med, load = L6.f, L6.med, L6.load


def frac(x):
    return Fraction(repr(float(x)))


def fmed(v):
    """exact median of decimal values (Fractions from repr): the mean of the middle two for an even count"""
    return statistics.median([frac(x) for x in v]) if v else None


def ff(x, d=1):
    return "-" if x is None else f"{float(x):.{d}f}"


def side(n):
    return "B" if n in B_ARMS else ("O" if n in O_ARMS else "?")


class Arm(L7.Arm):
    def __init__(self, d, name):
        super().__init__(d, name)
        self.meta = load(self.dir / "arm.json") or {}
        self.cfg = load(self.dir / "config.json")
        self.fb = load(self.dir / "facts-boot.json")
        self.fe = load(self.dir / "facts-end.json")

    def own(self, size):
        return self.fulls_own(size)

    def start_ok(self, size):
        """-> (counted, why): FULL_REPS valid own-checkpoint fulls of this size"""
        if self.gb is None:
            return False, "no gb.json"
        S_ = (self.gb.get("sizes") or {}).get(str(size))
        if not S_ or S_.get("skipped"):
            return False, f"{size // 1000}K not run"
        n_all, n_own = len(S_.get("full") or []), len(self.own(size))
        if n_own < FULL_REPS:
            why = [x.get("why") or (x.get("gb") or {}).get("what") for x in (S_.get("full") or []) if not (x.get("valid") and S.own_moved((x.get("gb") or {}).get("what")) is not None)]
            return False, f"{n_own} of {FULL_REPS} valid own-checkpoint fulls ({n_all} run{'; ' + str(why[0])[:80] if why else ''})"
        return True, ""

    def start_median(self, size):
        ok, _ = self.start_ok(size)
        return fmed([x["gb"]["total_ms"] for x in self.own(size)]) if ok else None

    def gb_pairs_fs(self):
        """the engine log's give-back lines in log order, each with its split line (the next split line with the same slot,
        tokens, total and copy_ms) and its drop line (the 'checkpoint drop: where=giveback' line logged after the previous
        give-back line and before this one; the l7 binary prints it right before the give-back line)"""
        if getattr(self, "_gbf", None) is None:
            out, pend = [], None
            try:
                fh = open(self.dir / "engine.log", "rb")
            except OSError:
                fh = None
            if fh is not None:
                with fh:
                    for raw in fh:
                        s_ = raw.decode(errors="replace").rstrip("\n")
                        if "strata serve: checkpoint drop: where=giveback" in s_:
                            pend = CKB.parse_drop(s_)
                        elif all(z in s_ for z in L6.GB_ANY):
                            m_ = GB.GB_RE.search(s_)
                            if m_:
                                out.append({"slot": int(m_.group(1)), "tokens": int(m_.group(2)), "total_ms": float(m_.group(4)),
                                            "copy_ms": float(m_.group(6)) if m_.group(6) else None, "split": None, "drop": pend})
                                pend = None
                        elif "give-back split" in s_:
                            y = L6.parse_split(s_)
                            if y is None:
                                continue
                            for g in reversed(out[-8:]):
                                if g["split"] is None and g["slot"] == y["slot"] and g["tokens"] == y["tokens"] \
                                        and abs(g["total_ms"] - y["total_ms"]) <= L7.SPLIT_TOL and g["copy_ms"] is not None \
                                        and abs(g["copy_ms"] - y["copy_ms"]) <= L7.SPLIT_TOL:
                                    g["split"] = y
                                    break
            self._gbf = out
        return self._gbf

    def scored(self, size):
        """the scored fulls of this size (rep order), each with its own give-back line's split / drop line (log order match:
        slot, tokens, total +-0.05 ms, copy_ms +-0.05 ms) and its CPU sample"""
        S_ = (self.gb or {}).get("sizes", {}).get(str(size)) or {}
        allf = sorted((x for x in S_.get("full", []) if x.get("gb")), key=lambda z: z.get("rep") if isinstance(z.get("rep"), int) else -1)
        own = {id(x) for x in self.own(size)}
        P, out = self.gb_pairs_fs(), []
        used = set()
        for x in allf:
            g, hit = x["gb"], None
            for i in range(len(P)):
                y = P[i]
                if i not in used and y["slot"] == g.get("slot") and y["tokens"] == g.get("tokens") \
                        and abs(y["total_ms"] - g["total_ms"]) <= L7.SPLIT_TOL \
                        and (g.get("copy_ms") is None or (y["copy_ms"] is not None and abs(y["copy_ms"] - g["copy_ms"]) <= L7.SPLIT_TOL)):
                    hit = i
                    break
            if hit is not None:
                used.add(hit)
            if id(x) in own:
                out.append({"rep": x.get("rep"), "total": g["total_ms"], "copy": g.get("copy_ms"),
                            "split": None if hit is None else P[hit]["split"], "drop": None if hit is None else P[hit]["drop"],
                            "sample": x.get("cpu_sample")})
        return out

    def pid(self):
        return (self.fb or {}).get("pid")


def a_shas(x):
    """{(size, rep): sha} of the full A replies with text"""
    d = {}
    for s_, S_ in ((x.gb or {}).get("sizes") or {}).items():
        for r in S_.get("full") or []:
            a = r.get("a") or {}
            if a.get("sha") and (a.get("completion_tokens") or 0) > 0 and not a.get("err"):
                d[(int(s_), r.get("rep"))] = a["sha"]
    return d


def planned_keys(x):
    ar = (x.gb or {}).get("args") or {}
    try:
        sz = [int(v) for v in str(ar.get("sizes") or "").split(",") if v.strip()]
        n = int(ar.get("full_reps") or 0)
    except ValueError:
        return set()
    return {(s_, r) for s_ in sz for r in range(n)}


# ---- thread placement -------------------------------------------------------------------------------------------------------
def tgroup(comm, main_comm, tid, pid):
    if tid == pid:
        return "main"
    for g, pre in THREAD_GROUPS:
        if comm.startswith(pre):
            return g
    if comm == main_comm:
        return "unnamed"
    return "other"


def placement(sample, pid, topo):
    """one CPU sample -> {serve_stage_cpu, serve_stage_smt, serve_stage_l3, serve_slotpark_*, slotpark_stage_*, main_cpu}"""
    th = (sample or {}).get("threads") or []
    if not th or not pid:
        return None
    main_comm = next((c for t, c, _ in th if t == pid), None)
    G = {}
    for t, c, cpu in th:
        G.setdefault(tgroup(c, main_comm, t, pid), []).append(cpu)
    cp = (topo or {}).get("cpus") or {}

    def sib(c):
        return FSB.cpulist((cp.get(str(c)) or cp.get(c) or {}).get("siblings")) or {c}

    def l3(c):
        return FSB.cpulist((cp.get(str(c)) or cp.get(c) or {}).get("l3")) or {c}

    def rel(xs, ys):
        same = any(a == b for a in xs for b in ys)
        smt = any(a != b and b in sib(a) for a in xs for b in ys)
        l3_ = any(a != b and b in l3(a) for a in xs for b in ys)
        return same, smt, l3_
    serve = G.get("main", []) + G.get("unnamed", [])
    out = {"main_cpu": (G.get("main") or [None])[0], "n_threads": len(th),
           "stage_cpus": sorted(set(G.get("stage", []))), "slotpark_cpus": sorted(set(G.get("slotpark", [])))}
    for nm, xs, ys in (("serve_stage", serve, G.get("stage", [])), ("serve_slotpark", serve, G.get("slotpark", [])),
                       ("slotpark_stage", G.get("slotpark", []), G.get("stage", []))):
        out[nm] = rel(xs, ys) if xs and ys else None
    return out


def place_row(x, topo):
    """per start: counts over its scored fulls' samples -> text"""
    P = [placement(z["sample"], x.pid(), topo) for s_ in SIZES for z in x.scored(s_)]
    P = [p for p in P if p]
    if not P:
        return None, "no CPU samples"
    c = {}
    for nm in ("serve_stage", "serve_slotpark", "slotpark_stage"):
        v = [p[nm] for p in P if p.get(nm)]
        c[nm] = (sum(1 for z in v if z[0]), sum(1 for z in v if z[1]), sum(1 for z in v if z[2]), len(v))
    mains = sorted({p["main_cpu"] for p in P if p["main_cpu"] is not None})
    txt = (f"{len(P)} samples; serve vs stage same CPU / SMT / L3 {c['serve_stage'][0]}/{c['serve_stage'][1]}/{c['serve_stage'][2]} of {c['serve_stage'][3]}; "
           f"serve vs slot-capture {c['serve_slotpark'][0]}/{c['serve_slotpark'][1]}/{c['serve_slotpark'][2]} of {c['serve_slotpark'][3]}; "
           f"slot-capture vs stage {c['slotpark_stage'][0]}/{c['slotpark_stage'][1]}/{c['slotpark_stage'][2]} of {c['slotpark_stage'][3]}; "
           f"main thread CPUs {mains}")
    return c, txt


def masks(x):
    """the engine threads' Cpus_allowed_list at boot -> text (all equal / which differ)"""
    th = (x.fb or {}).get("threads") or []
    if not th:
        return "-"
    ms = {}
    for t in th:
        ms.setdefault(t[4] if len(t) > 4 else None, []).append(t[1])
    if len(ms) == 1:
        return f"all {len(th)} threads {next(iter(ms))}"
    return "; ".join(f"{k}: {len(v)} ({', '.join(sorted(set(v))[:4])})" for k, v in sorted(ms.items(), key=lambda z: -len(z[1])))


def fact_vals(x):
    """the numeric process facts of one start (INFO)"""
    fb, fe = x.fb or {}, x.fe or {}
    mi, st = fb.get("meminfo") or {}, fb.get("status") or {}
    sm = fe.get("smaps_rollup") or {}

    def gib(v):
        return None if not isinstance(v, int) else v / 1048576.0
    v = {"boot_s": fb.get("boot_s"), "MemAvailable GiB": gib(mi.get("MemAvailable")), "Cached GiB": gib(mi.get("Cached")),
         "AnonHugePages (meminfo) MiB": None if not isinstance(mi.get("AnonHugePages"), int) else mi["AnonHugePages"] / 1024.0,
         "HugePages_Total": mi.get("HugePages_Total"), "HugePages_Free": mi.get("HugePages_Free"),
         "engine VmRSS GiB": gib(st.get("VmRSS")), "engine VmPin GiB": gib(st.get("VmPin")), "engine VmLck GiB": gib(st.get("VmLck")),
         "engine HugetlbPages MiB": None if not isinstance(st.get("HugetlbPages"), int) else st["HugetlbPages"] / 1024.0,
         "engine smaps AnonHugePages MiB (end)": None if not isinstance(sm.get("AnonHugePages"), int) else sm["AnonHugePages"] / 1024.0,
         "engine VmRSS GiB (end)": gib((fe.get("status") or {}).get("VmRSS"))}
    for g in fb.get("smi") or []:
        v[f"G{g.get('index')} VRAM used MiB"] = g.get("mem_used_mib")
    return v


def pcie_txt(fx):
    return " ".join(f"G{g.get('index')}:gen{g.get('pcie_gen')}x{g.get('pcie_width')}" for g in ((fx or {}).get("smi") or [])) or "-"


# ---- the summary --------------------------------------------------------------------------------------------------------------
def summary(a):
    out = []

    def p(s_=""):
        out.append(s_)
    arms = a.arms.split()
    planned = (a.planned or a.arms).split()
    A = {n: Arm(a.dir, n) for n in arms}
    topo = load(Path(a.dir) / "topology.json")
    inc, fail, ok = [], [], []

    def put(st, tag):
        {"FAIL": fail, "INCONCLUSIVE": inc, "PASS": ok}[st].append(tag)

    p(f"# FS window summary (fresh starts: l7 + STRATA_CHECKS_FREE_DEFER=1 vs l6, full give-back){(' ' + a.tag) if a.tag else ''}")
    p("(fs: judged are (fs) per size the median of the O start-medians vs the median of the B start-medians (x 1.05 + 10 ms, >= 6 "
      "counted starts per side), (c) full A identity, (bind) the tested binaries and the O profile, (log) the l7 / l6i lines, "
      "(global) validity; README-fs.md 'Pre-registration')")
    p()
    p(f"arms run: {' '.join(arms)}; planned: {' '.join(planned)}; pairs: {' | '.join(' '.join(x) for x in PAIRS)}")
    miss = [n for n in planned if n not in A or A[n].gb is None]
    if miss:
        p(f"==> (global) planned arm(s) without gb.json: {' '.join(miss)} INCONCLUSIVE")
        put("INCONCLUSIVE", f"(global) arm(s) without data: {' '.join(miss)}")
    unk = [n for n in arms if side(n) == "?"]
    if unk:
        p(f"==> (global) unknown arm name(s) {' '.join(unk)} INCONCLUSIVE")
        put("INCONCLUSIVE", "(global) unknown arms")

    # ---- (bind)
    p()
    p("## (bind) the tested binaries and the O profile")
    why, bexe, oexe = [], set(), set()
    bref = next((A[n].cfg for n in arms if n in B_ARMS and A[n].cfg), None)
    for n in arms:
        x = A[n]
        want_sha, want_name = (B_EXE_SHA256, B_EXE_NAME) if side(n) == "B" else (O_EXE_SHA256, O_EXE_NAME)
        sha = x.meta.get("exe_sha256")
        (bexe if side(n) == "B" else oexe).add(sha)
        if sha != want_sha:
            why.append(f"{n}: exe sha256 {str(sha)[:16]} (want {want_sha[:16]})")
        if not x.cfg:
            why.append(f"{n}: no config.json")
            continue
        if Path(x.cfg.get("exe", "")).name != want_name:
            why.append(f"{n}: exe {x.cfg.get('exe')}")
        ex = (x.fb or {}).get("exe")
        if ex != x.cfg.get("exe"):
            why.append(f"{n}: the engine ran {ex} (config {x.cfg.get('exe')})")
        if x.cfg.get("port") != 8091:
            why.append(f"{n}: port {x.cfg.get('port')}")
        if bref:
            e, be = dict(x.cfg.get("env") or {}), dict(bref.get("env") or {})
            e.pop("STRATA_CONV_TIER_DIR", None)
            be.pop("STRATA_CONV_TIER_DIR", None)
            extra = {k: v for k, v in e.items() if be.get(k) != v}
            gone = [k for k in be if k not in e]
            want = O_ENV if side(n) == "O" else {}
            if extra != want or gone:
                why.append(f"{n}: env vs the B config {extra} / dropped {gone} (want {want})")
            for k in x.cfg:
                if k not in ("exe", "env", "log") and x.cfg.get(k) != bref.get(k):
                    why.append(f"{n}: {k} differs from the B config")
        ch = x.meta.get("changes")
        if ch is not None and ch != ("none" if side(n) == "B" else f"{O_ENV_TXT} exe {O_EXE_NAME}"):
            why.append(f"{n}: arm.json changes '{ch}'")
    if not bref:
        why.append("no B config")
    st = "INCONCLUSIVE" if why else "PASS"
    p(f"==> (bind) tested binaries and profile: B exe {B_EXE_NAME} sha256 {B_EXE_SHA256} ({len([n for n in arms if side(n) == 'B'])} starts), "
      f"O exe {O_EXE_NAME} sha256 {O_EXE_SHA256} ({len([n for n in arms if side(n) == 'O'])} starts), O env vs B: {O_ENV_TXT}"
      + (f"; {'; '.join(why[:6])}" if why else "") + f" {st}")
    put(st, "(bind)")
    if st == "PASS":
        p(f"fs-binding: b_exe_sha256={B_EXE_SHA256} o_exe_sha256={O_EXE_SHA256} o_env={O_ENV_TXT}")

    # ---- (global)
    p()
    p("## Validity per arm")
    p("arm | MMQ in place | GIVEBACK_DIRECT startup | GIVEBACK_MOVE startup | CHECKS_FREE_DEFER startup | power.limit | restarts | speed tok/s (vs B median) | gb args | slot restore failed | CUDA error")
    p("--- | --- | --- | --- | --- | --- | --- | --- | --- | --- | ---")
    bsp = [(A[n].speed or {}).get("median_tok_s") for n in arms if n in B_ARMS]
    bsp = [v for v in bsp if v]
    ref_speed = statistics.median(bsp) if bsp else None
    all_limits, run_ids = set(), set()
    for n in arms:
        x = A[n]
        why = []
        if x.mmq() != MMQ_WANT:
            why.append(f"MMQ in place {x.mmq()}")
        if x.startup() != DIRECT_STARTUP:
            why.append(f"GIVEBACK_DIRECT startup {x.startup()}, want {DIRECT_STARTUP}")
        if not x.move_on:
            why.append(f"no 'STRATA_GIVEBACK_MOVE=1 (...)' startup line ({x.move_startup})")
        if len(x.limits) != 1:
            why.append(f"power.limit {sorted(x.limits) or 'none'}")
        all_limits |= x.limits
        if x.restarts:
            why.append(f"{x.restarts} engine restart line(s)")
        sp = (x.speed or {}).get("median_tok_s")
        rel = None if not sp or not ref_speed else sp / ref_speed - 1
        if sp is None:
            why.append("no speed probe")
        elif rel is None:
            why.append("no B speed")
        elif abs(rel) > SPEED_TOL:
            why.append(f"speed {sp:.0f} tok/s {rel * 100:+.1f} % vs the B median (> {SPEED_TOL * 100:.0f} %)")
        ar = (x.gb or {}).get("args") or {}
        argok = x.gb is not None and str(ar.get("sizes")) == RUN_SIZES and ar.get("full_reps") == FULL_REPS
        if x.gb is not None and not argok:
            why.append(f"gb args sizes {ar.get('sizes')} full_reps {ar.get('full_reps')} (want {RUN_SIZES} / {FULL_REPS})")
        if x.gb is not None:
            run_ids.add(x.gb.get("run_id"))
        p(f"{n} | {x.mmq()} | {x.startup()} | {'on' if x.move_on else x.move_startup} | {x.t7['startup']} | {sorted(x.limits)} | "
          f"{x.restarts} | {ff(sp, 0)} ({'-' if rel is None else f'{rel * 100:+.1f} %'}) | {'ok' if argok else '-'} | {x.slotfail} | {x.cuda}")
        if x.gb is not None and x.gb.get("partial"):
            p(f"(note: {n} gb.json is partial: {x.gb.get('stop')})")
        st = "INCONCLUSIVE" if why else "PASS"
        p(f"==> (global) {n}: {'; '.join(why) if why else 'MMQ 48 of 48, startup lines, one power.limit, no restart, speed within 15 %, gb args as planned'} {st}")
        put(st, f"(global) {n}")
        for what, cnt, txt in (("CUDA error", x.cuda, x.cuda_text), ("slot restore failed", x.slotfail, x.slotfail_text)):
            if cnt:
                st = "FAIL" if side(n) == "O" else "INCONCLUSIVE"
                p(f"==> (global) {what} {n}: {cnt} line(s) {st}")
                for t in txt[:3]:
                    p(f"    {t}")
                put(st, f"(global) {what} {n}")
    if len(all_limits) > 1:
        p(f"==> (global) power.limit differs between arms: {sorted(all_limits)} INCONCLUSIVE")
        put("INCONCLUSIVE", "(global) power.limit across arms")
    if len(run_ids) > 1:
        p(f"==> (global) the arms ran different keys (run_id {sorted(map(str, run_ids))}): the prompts differ INCONCLUSIVE")
        put("INCONCLUSIVE", "(global) run_id across arms")

    # ---- (log)
    p()
    p("## The log lines (O: the l7 binary with the switch on; B: production's binary)")
    gbn, gbbad = [], []
    for n in arms:
        x, t = A[n], A[n].t7
        nd, nr, nq = len(t["drops"]), len(t["drains"]), len(t["qfull"])
        cnt = f"startup {t['startup']}, drop lines {nd} (deferred >= 1: {sum(1 for z in t['drops'] if z['deferred'] >= 1)}), drain {nr}, queue full {nq}, bad {len(t['bad'])}"
        if not t["exists"]:
            st, txt = "INCONCLUSIVE", f"{n}: no engine.log"
        elif side(n) == "B":
            st = "FAIL" if (t["startup"] + nd + nr + nq + len(t["bad"])) else "PASS"
            txt = f"{n} (production's binary): {cnt} (want all 0)"
        else:
            why = []
            if t["startup"] < 1:
                why.append("no 'STRATA_CHECKS_FREE_DEFER=1 (...)' startup line")
            if t["bad"]:
                why.append(f"{len(t['bad'])} line(s) do not parse: {t['bad'][0][0]}")
            if nq:
                why.append(f"{nq} 'checkpoint free queue full' line(s): the queue refused")
            st = "FAIL" if why else "PASS"
            txt = f"{n}: {cnt}" + (f"; {'; '.join(why)}" if why else "")
        p(f"==> (log) l7 lines {txt} {st}")
        put(st, f"(log) l7 lines {n}")
        st, txt = L6.log_rule(n, x.sc, side(n) == "O", None)
        p(f"==> (log) l6i lines {txt} {st}")
        put(st, f"(log) l6i lines {n}")
        if x.sc["exists"]:
            gbn.append(f"{n} {x.sc['gb'] - len(x.sc['gb_bad'])} of {x.sc['gb']}")
            if x.sc["gb_bad"]:
                gbbad.append(n)
    st = "FAIL" if gbbad else ("PASS" if gbn else "INCONCLUSIVE")
    p(f"==> (log) give-back line format: GB_RE matches every 'gave back ... tokens of this conversation' line ({', '.join(gbn) or 'no log'}) {st}")
    put(st, "(log) give-back line format")

    # ---- (c) identity: full A replies
    p()
    p("## (c) identity of the full A replies")
    keys = set()
    for n in arms:
        keys |= planned_keys(A[n])
    sh = {n: a_shas(A[n]) for n in arms if A[n].gb is not None}
    diff, missing = [], []
    for k in sorted(keys):
        v = {n: d.get(k) for n, d in sh.items()}
        if any(z is None for z in v.values()):
            missing.append(f"{k[0] // 1000}K rep {k[1]} ({' '.join(n for n, z in v.items() if z is None)})")
        if len({z for z in v.values() if z}) > 1:
            diff.append(f"{k[0] // 1000}K rep {k[1]}")
    if diff:
        st = "FAIL"
    elif missing or not keys or not sh:
        st = "INCONCLUSIVE"
    else:
        st = "PASS"
    p(f"==> (c) identity full A (reply sha256) over {len(sh)} arm(s): {len(keys) - len(diff) - len(missing)} of {len(keys)} planned keys "
      f"identical in all" + (f"; differ: {', '.join(diff[:8])}" if diff else "") + (f"; missing: {', '.join(missing[:6])}" if missing else "") + f" {st}")
    put(st, "(c) identity full A")

    # ---- (fs) the decision per size
    p()
    p(f"## (fs) per size: median of the O start-medians <= median of the B start-medians x 1.05 + 10 ms (>= {MIN_STARTS} counted starts per side, {FULL_REPS} valid own-checkpoint fulls per start)")
    sizestat = {}
    for size in SIZES:
        k = f"{size // 1000}K"
        bm = {n: A[n].start_median(size) for n in arms if side(n) == "B"}
        om = {n: A[n].start_median(size) for n in arms if side(n) == "O"}
        bv = [v for v in bm.values() if v is not None]
        ov = [v for v in om.values() if v is not None]
        notc = [f"{n} ({A[n].start_ok(size)[1]})" for n in arms if side(n) in "BO" and A[n].start_median(size) is None]
        per = "; ".join(f"{n} {ff(v)}" for n, v in list(bm.items()) + list(om.items()))
        if len(bv) < MIN_STARTS or len(ov) < MIN_STARTS:
            st = "INCONCLUSIVE"
            p(f"==> (fs) full {k} give-back total: counted starts B {len(bv)} / O {len(ov)} (want >= {MIN_STARTS} each)"
              + (f"; not counted: {', '.join(notc)}" if notc else "") + f" (start medians: {per or '-'}) {st}")
        else:
            mb, mo = statistics.median(bv), statistics.median(ov)
            cap = mb * B_TOL + B_ABS_MS
            st = "PASS" if mo <= cap else "FAIL"
            p(f"==> (fs) full {k} give-back total: O median of start-medians {ff(mo, 2)} ms vs B {ff(mb, 2)} ms, cap {ff(cap, 2)} ms "
              f"({'within' if st == 'PASS' else 'above'}; counted starts B {len(bv)} / O {len(ov)}; start medians: {per}) {st}")
        sizestat[size] = st
        put(st, f"(fs) full {k} give-back total")

    # ---- INFO
    p()
    p("## INFO: slow starts, pairs, process facts, thread placement")
    m128 = {n: A[n].start_median(128000) for n in arms}
    for sd, names in (("B", [n for n in arms if side(n) == "B"]), ("O", [n for n in arms if side(n) == "O"])):
        v = {n: m128[n] for n in names if m128[n] is not None}
        slow = [n for n, z in v.items() if z > SLOW_MS_128K]
        p(f"==> info slow starts {sd} (128K start median > {SLOW_MS_128K} ms): {len(slow)} of {len(v)} ({' '.join(slow) or '-'}); max "
          f"{ff(max(v.values())) if v else '-'} ms ({max(v, key=v.get) if v else '-'}); start medians {', '.join(f'{n} {ff(z)}' for n, z in v.items()) or '-'} INFO")
    for size in SIZES:
        pr = []
        for pa in PAIRS:
            b, o = sorted(pa, key=lambda z: side(z) != "B")       # (the pair in run order; B first here)
            bb, oo = (A[b].start_median(size) if b in A else None), (A[o].start_median(size) if o in A else None)
            pr.append(f"{o}-{b} {'-' if bb is None or oo is None else f'{float(oo - bb):+.1f}'}")
        p(f"==> info pairs {size // 1000}K (O - B start median, ms): {'; '.join(pr)} INFO")
    for size in SIZES:
        for n in arms:
            sc = A[n].scored(size)
            if not sc:
                continue
            cp = med([z["copy"] for z in sc if z["copy"] is not None])
            sp = [z["split"] for z in sc if z["split"]]
            dr = [z["drop"] for z in sc if z["drop"]]
            p(f"==> info split {n} {size // 1000}K: {len(sc)} scored, total p50 {ff(med([z['total'] for z in sc]))}, copy_ms p50 {ff(cp)}"
              + (f", split {len(sp)} matched: lane_ms p50 {ff(med([z['lane_ms'] for z in sp]))} / discard_ms {ff(med([z['discard_ms'] for z in sp]))} / rest_ms {ff(med([z['rest_ms'] for z in sp]))}" if sp else "")
              + (f"; drop where=giveback {len(dr)}: main_before p50 {ff(med([z['main_before'] for z in dr]), 0)}, dropped {ff(med([z['dropped'] for z in dr]), 0)}, "
                 f"deferred {ff(med([z['deferred'] for z in dr]), 0)}, sync_freed {ff(med([z['sync_freed'] for z in dr]), 0)}, serve_ms {ff(med([z['serve_ms'] for z in dr]), 2)}" if dr else
                 ("; production's binary: no split / drop line" if side(n) == "B" else "; no drop line"))
              + f"; per rep total/copy {' '.join(f'{z['total']}/{z['copy']}' for z in sc)} INFO")
    # per-start facts table
    p()
    p("start | side | 128K median | 32K median | slow | boot s | MemAvailable GiB | Cached GiB | AnonHugePages MiB | HugePages total/free | "
      "VmRSS GiB | VmPin GiB | VmLck GiB | HugetlbPages MiB | smaps AnonHugePages MiB (end) | VRAM used MiB (boot) | PCIe (boot) | PCIe (end) | thread masks")
    p("--- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | ---")
    FV = {}
    for n in arms:
        x = A[n]
        v = FV[n] = fact_vals(x)
        vram = " ".join(f"{v[k]}" for k in sorted(v) if k.endswith("VRAM used MiB")) or "-"
        p(f"{n} | {side(n)} | {ff(m128[n])} | {ff(x.start_median(32000))} | {'yes' if m128[n] is not None and m128[n] > SLOW_MS_128K else 'no'} | "
          f"{v['boot_s'] if v['boot_s'] is not None else '-'} | {ff(v['MemAvailable GiB'])} | {ff(v['Cached GiB'])} | {ff(v['AnonHugePages (meminfo) MiB'], 0)} | "
          f"{v['HugePages_Total']}/{v['HugePages_Free']} | {ff(v['engine VmRSS GiB'])} | {ff(v['engine VmPin GiB'], 2)} | {ff(v['engine VmLck GiB'])} | "
          f"{ff(v['engine HugetlbPages MiB'], 0)} | {ff(v['engine smaps AnonHugePages MiB (end)'], 0)} | {vram} | {pcie_txt(x.fb)} | {pcie_txt(x.fe)} | {masks(x)}")
    # thread placement per start
    p()
    PL = {}
    for n in arms:
        c, txt = place_row(A[n], topo)
        PL[n] = c
        p(f"==> info placement {n} ({side(n)}, 128K median {ff(m128[n])} ms{', slow' if m128[n] is not None and m128[n] > SLOW_MS_128K else ''}): {txt} INFO")
    if not topo:
        p("==> info placement: no topology.json (SMT / L3 relations fall back to 'same CPU only') INFO")
    # slow vs normal
    slow = [n for n in arms if m128[n] is not None and m128[n] > SLOW_MS_128K]
    norm = [n for n in arms if m128[n] is not None and m128[n] <= SLOW_MS_128K]
    p()
    p(f"==> info slow vs normal starts (128K start median > {SLOW_MS_128K} ms): slow {' '.join(slow) or '-'}; normal {' '.join(norm) or '-'} INFO")
    if slow and norm:
        ks = sorted({k for n in arms for k in FV[n]})
        for k in ks:
            vs = [FV[n].get(k) for n in slow if isinstance(FV[n].get(k), (int, float))]
            vn = [FV[n].get(k) for n in norm if isinstance(FV[n].get(k), (int, float))]
            if vs or vn:
                p(f"==> info slow vs normal {k}: slow median {ff(med(vs), 2)} (range {ff(min(vs), 2) if vs else '-'}-{ff(max(vs), 2) if vs else '-'}) vs normal "
                  f"{ff(med(vn), 2)} (range {ff(min(vn), 2) if vn else '-'}-{ff(max(vn), 2) if vn else '-'}) INFO")
        for k in ("serve_stage", "serve_slotpark", "slotpark_stage"):
            def rate(ns, i):
                a_ = sum(PL[n][k][i] for n in ns if PL.get(n))
                b_ = sum(PL[n][k][3] for n in ns if PL.get(n))
                return f"{a_}/{b_}"
            p(f"==> info slow vs normal placement {k}: same CPU {rate(slow, 0)} vs {rate(norm, 0)}, SMT siblings {rate(slow, 1)} vs {rate(norm, 1)}, "
              f"same L3 {rate(slow, 2)} vs {rate(norm, 2)} (samples) INFO")
        for nm in ("boot", "end"):
            pc = {n: pcie_txt(A[n].fb if nm == "boot" else A[n].fe) for n in arms}
            p(f"==> info slow vs normal PCIe ({nm}): slow {sorted({pc[n] for n in slow})} vs normal {sorted({pc[n] for n in norm})} INFO")
    else:
        p("==> info slow vs normal: one group empty - no comparison INFO")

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


# ---- the gate after B1 ------------------------------------------------------------------------------------------------------
def base_gate(d):
    """after B1: 0 = go on; 1 = stop (why: line).  gb.json with every planned size run and FULL_REPS valid own-checkpoint fulls
    each, MMQ 48 of 48, no l6i / l7 line (production's binary), boot + end facts (end with smaps_rollup), >= 1 CPU sample per size"""
    d = Path(d)
    x = Arm(d.parent, d.name)
    why = []
    if x.gb is None:
        why.append("no gb.json")
    else:
        for size in SIZES:
            okk, w = x.start_ok(size)
            if not okk:
                why.append(f"{size // 1000}K: {w}")
            ns = sum(1 for z in x.scored(size) if z["sample"])
            print(f"==> BASE gate info: {d.name} {size // 1000}K: {len(x.own(size))} own-checkpoint fulls, median {ff(x.start_median(size))} ms, CPU samples {ns}")
            if ns < 1:
                why.append(f"{size // 1000}K: no CPU sample (the engine PID / sampler)")
    if x.mmq() != MMQ_WANT:
        why.append(f"MMQ in place {x.mmq()}")
    t = x.t7
    if t["startup"] or t["drops"] or t["drains"] or t["qfull"] or x.sc["split"] or x.sc["cuts"]:
        why.append("l7 / l6i lines in production's binary's log")
    if not x.fb or not (x.fb.get("status") and x.fb.get("meminfo")):
        why.append("no boot facts")
    if not x.fe or x.fe.get("smaps_rollup") is None:
        why.append("no end facts with smaps_rollup")
    if why:
        print(f"==> BASE gate: FAIL ({'; '.join(why)})")
        print(f"why: {'; '.join(why)}")
        return 1
    print(f"==> BASE gate: PASS ({d.name}: both sizes {FULL_REPS} valid own-checkpoint fulls, MMQ 48 of 48, no l6i / l7 line, boot / end facts, CPU samples)")
    return 0


# ---- deploy-l7.sh's alternative reference --------------------------------------------------------------------------------
def l7_ref(path):
    """the l7 window's UNABRIDGED summary.md: exactly one decide L7 line, INCONCLUSIVE on exactly the six allowed tags; every
    judged line ('==> (' ...) ends PASS except exactly the six allowed lines (each once, INCONCLUSIVE); no FAIL; the (gain) line
    PASS; the decide line's criteria count = the judged PASS lines -> (ok, why)"""
    try:
        L = Path(path).read_text(errors="replace").splitlines()
    except OSError as e:
        return False, f"cannot read {path}: {e}"
    dl = [s_ for s_ in L if s_.startswith("==> decide L7 ")]
    if len(dl) != 1:
        return False, f"{len(dl)} '==> decide L7' lines (want 1)"
    m = L7_VERDICT_RE.match(dl[0])
    if not m:
        return False, f"the decide line is not 'INCONCLUSIVE - inconclusive: ... (N criteria passed)': '{dl[0][:160]}'"
    tags = m.group(1).split(", ")
    if sorted(tags) != sorted(L7_ALLOWED) or len(tags) != len(set(tags)):
        return False, f"inconclusive tags {tags} are not exactly the six full give-back tags {list(L7_ALLOWED)}"
    J = [s_ for s_ in L if s_.startswith("==> (")]
    fl = [s_ for s_ in J if s_.endswith(" FAIL")]
    if fl:
        return False, f"{len(fl)} judged FAIL line(s): '{fl[0][:140]}'"
    il = [s_ for s_ in J if s_.endswith(" INCONCLUSIVE")]
    seen = []
    for s_ in il:
        hit = [t for t in L7_ALLOWED if s_.startswith(f"==> {t}: ")]
        if len(hit) != 1:
            return False, f"an INCONCLUSIVE line outside the six allowed: '{s_[:140]}'"
        seen.append(hit[0])
    if sorted(seen) != sorted(L7_ALLOWED):
        return False, f"the INCONCLUSIVE lines are {seen}, want each of the six once"
    oth = [s_ for s_ in J if not (s_.endswith(" PASS") or s_.endswith(" INCONCLUSIVE"))]
    if oth:
        return False, f"a judged line without PASS / INCONCLUSIVE: '{oth[0][:140]}'"
    npass = sum(1 for s_ in J if s_.endswith(" PASS"))
    if int(m.group(2)) != npass:
        return False, f"the decide line counts {m.group(2)} criteria passed, the summary has {npass} judged PASS lines"
    if sum(1 for s_ in L if L7_GAIN_RE.match(s_)) != 1:
        return False, "no single '(gain) cold after many checkpoints X read_ms (engine): ... PASS' line"
    return True, f"decide L7 INCONCLUSIVE only on the six full give-back lines ({', '.join(L7_ALLOWED)}); {npass} judged PASS lines incl. (gain); no FAIL"


def fs_ref(path):
    """the FS window's summary.md: exactly one '==> decide FS' line, the PASS line; exactly one '(bind) ... PASS' line and one
    'fs-binding:' line -> (ok, why, binding dict)"""
    try:
        L = Path(path).read_text(errors="replace").splitlines()
    except OSError as e:
        return False, f"cannot read {path}: {e}", None
    dl = [s_ for s_ in L if s_.startswith("==> decide FS ")]
    if len(dl) != 1 or not VERDICT_PASS_RE.match(dl[0]):
        return False, f"{len(dl)} '==> decide FS' line(s), want exactly one PASS line ('{(dl[0] if dl else '')[:140]}')", None
    bl = [s_ for s_ in L if s_.startswith("==> (bind) ")]
    if len(bl) != 1 or not bl[0].endswith(" PASS"):
        return False, f"{len(bl)} '(bind)' line(s), want one PASS line", None
    fb = [s_ for s_ in L if s_.startswith("fs-binding:")]
    m = BIND_RE.match(fb[0]) if len(fb) == 1 else None
    if not m:
        return False, f"{len(fb)} 'fs-binding:' line(s), want one well-formed", None
    b = {"b_exe_sha256": m.group(1), "o_exe_sha256": m.group(2), "o_env": m.group(3)}
    return True, f"decide FS PASS; binding B {b['b_exe_sha256'][:16]} O {b['o_exe_sha256'][:16]} env {b['o_env']}", b


# ---- self-test (synthetic windows) ---------------------------------------------------------------------------------------
LOGL = {
    "mmq": "strata: prompt MMQ reads resident experts in place (STRATA_MMQ_DIRECT=1): 48 of 48 layers",
    "direct": "strata batch: STRATA_SLOT_GIVEBACK_DIRECT=1 (verify=0, slot copy direct=1)",
    "move": "strata batch: STRATA_GIVEBACK_MOVE=1 (a give-back of all it holds moves its own checkpoints)",
    "defer": "strata batch: STRATA_CHECKS_FREE_DEFER=1 (a dropped checkpoint the pool does not keep is freed on a background thread; queue cap 64 checkpoints / 8192 MiB, a full queue frees synchronously; RAM-floor decisions drain it first)",
    "prompt": "strata serve: prompt 14059 tokens = 0 reused + 14059 read in 2000 ms (7000.0 tok/s), 1 generated in 10 ms (100.0 tok/s), drafts accepted 0 of 0, 1 checkpoints",
    "cuts": "strata serve: read cuts: n=14059 resume=0 parts=2 [0-14052 batched turn ck=ok ms=2156.8 ck_ms=22.7] [14052-14058 windows end ck=skip ms=0.0 ck_ms=0.0]",
}
TOPO = {"cpus": {str(c): {"siblings": f"{c % 64},{c % 64 + 64}", "l3": f"{(c % 64) // 4 * 4}-{(c % 64) // 4 * 4 + 3},{(c % 64) // 4 * 4 + 64}-{(c % 64) // 4 * 4 + 67}"} for c in range(128)},
        "numa_nodes": ["node0"]}


def _mkarm(root, n, med128, med32, *, nvalid=None, sha=None, exe_sha=None, defer=True, qfull=False, b_split=False,
           speed=7000.0, collide=False, cuda=False, env_extra=None):
    d = Path(root) / n
    d.mkdir(parents=True, exist_ok=True)
    o = side(n) == "O"
    exe = f"/x/{O_EXE_NAME if o else B_EXE_NAME}"
    env = {"STRATA_GIVEBACK_MOVE": "1", "STRATA_CONV_TIER_DIR": f"/t/{n}"}
    if o:
        env.update(O_ENV)
    env.update(env_extra or {})
    (d / "config.json").write_text(json.dumps({"exe": exe, "env": env, "port": 8091, "log": str(d / "engine.log"), "layer_split": "12,25,37"}))
    (d / "arm.json").write_text(json.dumps({"arm": n, "exe": exe, "exe_sha256": exe_sha or (O_EXE_SHA256 if o else B_EXE_SHA256),
                                            "changes": f"{O_ENV_TXT} exe {O_EXE_NAME}" if o else "none"}))
    (d / "speed.json").write_text(json.dumps({"median_tok_s": speed}))
    (d / "power.csv").write_text("".join(f"1,gb,{i},380.00,100,50,1700,1,1,1,0x0\n" for i in range(4)))
    (d / "server.out").write_text("")
    pid = 1000
    th = [[pid, "strata-212q50-l", 5], [1001, "strata-212q50-l", 9]] + [[1100 + i, "strata-stage", 20 + i] for i in range(16)] \
        + [[1200, "strata-slotpark", 40], [1201, "strata-ckpt-1", 41]]
    if collide:                           # the stage thread on the main thread's SMT sibling, slot capture on main's CPU
        th[2][2] = 69
        th[-2][2] = 5
    lg = [LOGL["mmq"], LOGL["direct"], LOGL["move"]] + ([LOGL["defer"]] if o and defer else []) + [LOGL["prompt"]] + ([LOGL["cuts"]] if o else [])
    sizes, samples = {}, []
    for size, mv in ((128000, med128), (32000, med32)):
        full = []
        nv = FULL_REPS if nvalid is None else nvalid.get(size, FULL_REPS)
        vals = [mv - 2, mv - 1, mv, mv + 1, mv + 2]
        for r in range(FULL_REPS):
            t = round(vals[r], 1)
            c = round(t * 0.52, 1)
            gb = {"slot": 3, "tokens": size + 200 + r, "what": "all it holds, and 1 checkpoint of its own, moved", "cls": "full",
                  "total_ms": t, "path": "direct", "copy_ms": c, "verify_ms": None}
            smp = {"slot": 3, "tokens": gb["tokens"], "total_ms": t, "copy_ms": c, "dt_ms": 1.0, "threads": [list(z) for z in th]}
            valid = r < nv
            full.append({"size": size, "rep": r, "role": "full", "valid": valid, "why": "" if valid else "A ended before B (no switch back)",
                         "a": {"sha": (sha or {}).get((size, r), f"sha-{size}-{r}"), "completion_tokens": 160},
                         "gb": gb if valid else None, "cpu_sample": smp if valid else None})
            if valid:
                if o:
                    lg.append("strata serve: checkpoint drop: where=giveback main_before=1 dropped=0 pooled=0 deferred=0 sync_freed=0 serve_ms=0.00 zero_ms=0.00 queue=0 site=giveback")
                lg.append(f"strata batch: slot 3 gave back {gb['tokens']} tokens of this conversation ({gb['what']}) in {t:.1f} ms path=direct copy_ms={c:.1f}")
                if o or b_split:
                    lg.append(f"strata batch: slot 3 give-back split: tokens={gb['tokens']} total_ms={t:.1f} copy_ms={c:.1f} lane_ms=12.9 lane_give={gb['tokens']} discard_ms={t - c - 24.6:.1f} rest_ms=11.7")
                samples.append(smp)
        sizes[str(size)] = {"reps": [], "full": full, "skipped": False, "warm": {"prompt_tokens": size}}
    if o and qfull:
        lg.append("strata serve: checkpoint free queue full: site=offpath sync_freed=2 queue=64 queue_mib=8190")
    if cuda:
        lg.append("strata serve: CUDA error 700 at x")
    (d / "engine.log").write_text("\n".join(lg) + "\n")
    (d / "gb.json").write_text(json.dumps({"label": n, "run_id": "fsTEST", "fs": True, "sizes": sizes, "samples": samples,
                                           "args": {"sizes": RUN_SIZES, "full_reps": FULL_REPS, "reps": 0, "run_id": "fsTEST"}}))
    mi = {"MemAvailable": 160 << 20, "Cached": (150 if not collide else 120) << 20, "AnonHugePages": 2048, "HugePages_Total": 0, "HugePages_Free": 0}
    st = {"VmRSS": 143 << 20, "VmPin": 0, "VmLck": 28 << 20, "HugetlbPages": 0}
    smi_ = [{"index": i, "mem_used_mib": 20000 + i, "mem_free_mib": 3000, "pcie_gen": 3 if i < 2 else 4, "pcie_width": 16 if i < 2 else 8} for i in range(4)]
    (d / "facts-boot.json").write_text(json.dumps({"phase": "boot", "pid": pid, "exe": exe, "boot_s": 85, "meminfo": mi, "status": st,
                                                   "threads": [z + ["S", "0-127"] for z in th], "smi": smi_}))
    (d / "facts-end.json").write_text(json.dumps({"phase": "end", "pid": pid, "exe": exe, "meminfo": mi, "status": st,
                                                  "smaps_rollup": {"AnonHugePages": 4096}, "smi": smi_}))


def _mkwin(root, spec=None, arms=ARMS_FIXED):
    spec = spec or {}
    for n in arms:
        b = spec.get(n, {})
        m128 = b.pop("m128", 250.0)
        m32 = b.pop("m32", 80.0)
        _mkarm(root, n, m128, m32, **b)
    Path(root, "topology.json").write_text(json.dumps(TOPO))


def self_test():
    bad = []

    def chk(c, msg):
        print(("  ok:   " if c else "  FAIL: ") + msg)
        if not c:
            bad.append(msg)

    def run(spec=None, arms=ARMS_FIXED, planned=ARMS_FIXED):
        with tempfile.TemporaryDirectory() as td:
            _mkwin(td, {k: dict(v) for k, v in (spec or {}).items()}, arms)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                summary(argparse.Namespace(dir=td, arms=" ".join(arms), planned=" ".join(planned), tag="selftest"))
            return buf.getvalue()

    def verdict(t):
        m = re.search(r"^==> decide FS \(.*?\): (\w+)", t, re.M)
        return m.group(1) if m else None

    def line(t, pre):
        return next((s_ for s_ in t.splitlines() if s_.startswith(pre)), "")
    # 1. PASS: one slow start per side, the O median of start-medians within the cap at both sizes
    sp = {"B6": {"m128": 270.0}, "O3": {"m128": 330.0, "collide": True}, "O1": {"m128": 245.0}, "B2": {"m128": 252.0}}
    t = run(sp)
    chk(verdict(t) == "PASS" and line(t, "==> (fs) full 128K").endswith(" PASS") and line(t, "==> (fs) full 32K").endswith(" PASS"),
        f"PASS case: {line(t, '==> decide FS')[:140]}")
    chk("==> info slow starts B (128K start median > 262 ms): 1 of 6 (B6)" in t and "==> info slow starts O (128K start median > 262 ms): 1 of 6 (O3)" in t
        and "max 330.0 ms (O3)" in t, "INFO: slow starts per side and the max per side")
    chk(re.search(r"^fs-binding: b_exe_sha256=c80bb794\w{56} o_exe_sha256=d6fe7648\w{56} o_env=STRATA_CHECKS_FREE_DEFER=1$", t, re.M) is not None
        and line(t, "==> (bind)").endswith(" PASS"), "(bind) PASS and the fs-binding line")
    pl = line(t, "==> info placement O3")
    chk("serve vs stage same CPU / SMT / L3 0/10/10 of 10" in pl and "serve vs slot-capture 10/0/0 of 10" in pl,
        f"thread placement: the colliding start shows stage on main's SMT sibling and slot capture on main's CPU ({pl[:160]})")
    chk("==> info slow vs normal placement serve_slotpark: same CPU 10/20 vs 0/100" in t and "==> info slow vs normal Cached GiB: slow median 135.00" in t,
        "slow vs normal: placement rates and a process fact compared")
    ok_, why_, b_ = (None, None, None)
    with tempfile.TemporaryDirectory() as td:
        Path(td, "s.md").write_text(t)
        ok_, why_, b_ = fs_ref(Path(td, "s.md"))
    chk(ok_ and b_["o_exe_sha256"] == O_EXE_SHA256 and b_["b_exe_sha256"] == B_EXE_SHA256 and b_["o_env"] == O_ENV_TXT, f"fs_ref accepts the PASS summary ({why_})")
    # 2. FAIL: every O start 20 % slower at 128K
    t = run({n: {"m128": 300.0} for n in O_ARMS})
    chk(verdict(t) == "FAIL" and line(t, "==> (fs) full 128K").endswith(" FAIL") and line(t, "==> (fs) full 32K").endswith(" PASS"),
        f"FAIL when one size FAILs: {line(t, '==> (fs) full 128K')[:120]}")
    # 3. exact boundary: B medians 200 -> cap 220.00; O 220.0 within, 220.1 above
    t = run({**{n: {"m128": 200.0} for n in B_ARMS}, **{n: {"m128": 220.0} for n in O_ARMS}})
    t2 = run({**{n: {"m128": 200.0} for n in B_ARMS}, **{n: {"m128": 220.1} for n in O_ARMS}})
    chk(line(t, "==> (fs) full 128K").endswith(" PASS") and line(t2, "==> (fs) full 128K").endswith(" FAIL"),
        "exact compare: O 220.0 vs B 200.0 within (cap 220.00), 220.1 above")
    # 4. the median of six start medians = the mean of the middle two (150); cap 167.5
    bs = {"B1": 100.0, "B2": 100.0, "B3": 100.0, "B4": 200.0, "B5": 200.0, "B6": 200.0}
    t = run({**{n: {"m32": v} for n, v in bs.items()}, **{n: {"m32": 167.5} for n in O_ARMS}})
    t2 = run({**{n: {"m32": v} for n, v in bs.items()}, **{n: {"m32": 167.6} for n in O_ARMS}})
    chk("B 150.00 ms, cap 167.50 ms" in line(t, "==> (fs) full 32K") and line(t, "==> (fs) full 32K").endswith(" PASS")
        and line(t2, "==> (fs) full 32K").endswith(" FAIL"), "median of six = mean of the middle two (150), cap 167.5 exact")
    # 5. an O start with 4 valid 128K fulls: 5 counted O starts -> 128K INCONCLUSIVE, 32K PASS, decide INCONCLUSIVE
    t = run({"O4": {"nvalid": {128000: 4}}})
    chk(verdict(t) == "INCONCLUSIVE" and "counted starts B 6 / O 5" in line(t, "==> (fs) full 128K") and line(t, "==> (fs) full 32K").endswith(" PASS")
        and line(t, "==> (c) identity").endswith(" PASS"), f"5 counted O starts -> INCONCLUSIVE ({line(t, '==> (fs) full 128K')[:110]})")
    # 6. the last pair dropped (time): planned arms missing, n 5 per side -> INCONCLUSIVE
    ar = ARMS_FIXED[:10]
    t = run(arms=ar)
    chk(verdict(t) == "INCONCLUSIVE" and "planned arm(s) without gb.json: O6 B6" in t and "counted starts B 5 / O 5" in t, "last pair dropped -> INCONCLUSIVE")
    # 7. identity: one O arm's A reply differs -> FAIL
    t = run({"O5": {"sha": {(32000, 2): "other"}}})
    chk(verdict(t) == "FAIL" and line(t, "==> (c) identity").endswith(" FAIL") and "differ: 32K rep 2" in t, "full A sha difference -> FAIL")
    # 8. binding: an O start on another exe sha -> (bind) INCONCLUSIVE, no fs-binding line, fs_ref refuses
    t = run({"O2": {"exe_sha": "0" * 64}})
    chk(verdict(t) == "INCONCLUSIVE" and line(t, "==> (bind)").endswith(" INCONCLUSIVE") and "fs-binding:" not in t, "(bind): another O sha -> INCONCLUSIVE, no fs-binding")
    t = run({"O2": {"env_extra": {"STRATA_STATE_HASH": "1"}}})
    chk(line(t, "==> (bind)").endswith(" INCONCLUSIVE") and "O2: env vs the B config" in t, "(bind): an extra env variable in an O start -> INCONCLUSIVE")
    # 9.-11. (log) rules
    t = run({"O1": {"defer": False}})
    chk(verdict(t) == "FAIL" and "no 'STRATA_CHECKS_FREE_DEFER=1 (...)' startup line" in t, "O without the startup line -> FAIL")
    t = run({"O6": {"qfull": True}})
    chk(verdict(t) == "FAIL" and "'checkpoint free queue full' line(s)" in t, "queue full in an O start -> FAIL")
    t = run({"B3": {"b_split": True}})
    chk(verdict(t) == "FAIL" and line(t, "==> (log) l6i lines B3").endswith(" FAIL"), "a split line in a B start -> FAIL")
    t = run({"O3": {"cuda": True}})
    t2 = run({"B3": {"cuda": True}})
    chk(verdict(t) == "FAIL" and verdict(t2) == "INCONCLUSIVE", "CUDA error: O -> FAIL, B -> INCONCLUSIVE")
    t = run({"O3": {"speed": 5000.0}})
    chk(verdict(t) == "INCONCLUSIVE" and "vs the B median" in line(t, "==> (global) O3"), "speed > 15 % off the B median -> INCONCLUSIVE")
    # 12. the gate after B1
    with tempfile.TemporaryDirectory() as td:
        _mkwin(td, {"B1": {}}, ("B1",))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            r1 = base_gate(Path(td) / "B1")
        _mkwin(td, {"B1": {"nvalid": {32000: 3}}}, ("B1",))
        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2):
            r2 = base_gate(Path(td) / "B1")
        Path(td, "B1", "facts-end.json").unlink()
        buf3 = io.StringIO()
        with contextlib.redirect_stdout(buf3):
            r3 = base_gate(Path(td) / "B1")
    chk(r1 == 0 and r2 == 1 and "32K: 3 of 5 valid own-checkpoint fulls" in buf2.getvalue() and r3 == 1 and "no end facts" in buf3.getvalue(),
        "B1 gate: complete -> go on; 3 valid 32K fulls / no end facts -> stop")
    # 13. deploy-l7's alternative reference: the l7 window's summary
    six = [f"==> {tg}: x INCONCLUSIVE" for tg in L7_ALLOWED]
    gain = "==> (gain) cold after many checkpoints X read_ms (engine): ON pooled p50 311.0 ms (n 10) vs OFF pooled 437.5 ms (n 10), BASE pooled 439.0 ms: ON - OFF -126.5 ms (want <= -50) PASS"
    good = ["# L7 window summary", "==> (global) BASE: x PASS", gain, *six,
            f"==> decide L7 (l7, STRATA_CHECKS_FREE_DEFER): INCONCLUSIVE - inconclusive: {', '.join(L7_ALLOWED)} (2 criteria passed)"]
    cases = {"good": good,
             "extra inconclusive": good[:-1] + ["==> (drift) T2 32K turn ttft: x INCONCLUSIVE", good[-1].replace(", (b-on) full 128K give-back total", ", (b-on) full 128K give-back total, (drift) T2 32K turn ttft")],
             "a FAIL line": good[:-1] + ["==> (log) x FAIL", good[-1]],
             "a missing allowed line": good[:3] + six[1:] + [good[-1]],
             "a duplicated allowed line": good[:-1] + [six[0], good[-1]],
             "decide FAIL": good[:-1] + ["==> decide L7 (l7, STRATA_CHECKS_FREE_DEFER): FAIL - failed: (log) x (2 criteria passed)"],
             "two decide lines": good + [good[-1]],
             "gain inconclusive": [x for x in good if x != gain] + [],
             "count mismatch": good[:-1] + [good[-1].replace("(2 criteria", "(86 criteria")],
             "tag list short": good[:-1] + [f"==> decide L7 (l7, STRATA_CHECKS_FREE_DEFER): INCONCLUSIVE - inconclusive: {', '.join(L7_ALLOWED[:5])} (2 criteria passed)"]}
    res = {}
    with tempfile.TemporaryDirectory() as td:
        for k, v in cases.items():
            Path(td, "s.md").write_text("\n".join(v) + "\n")
            res[k] = l7_ref(Path(td, "s.md"))[0]
    chk(res["good"] and not any(v for k, v in res.items() if k != "good"),
        f"l7_ref: the allowed form accepted; refused: {', '.join(k for k, v in res.items() if k != 'good' and not v)}"
        + (f"; WRONGLY accepted: {[k for k, v in res.items() if k != 'good' and v]}" if any(v for k, v in res.items() if k != 'good') else ""))
    real = HERE.parent / "results" / "l7-window-20261205-153600" / "summary.md"
    if real.exists():
        okr, wr = l7_ref(real)
        chk(okr, f"l7_ref accepts the real l7 window summary ({wr[:120]})")
    # 14. fs_ref refuses INCONCLUSIVE / FAIL / two decide lines / no binding
    t_inc = run({"O4": {"nvalid": {128000: 4}}})
    t_ok = run()
    with tempfile.TemporaryDirectory() as td:
        r = []
        for txt in (t_inc, t_ok + "\n" + line(t_ok, "==> decide FS"), t_ok.replace("fs-binding:", "fs-bindinq:"),
                    t_ok.replace(line(t_ok, "==> decide FS"), line(t_ok, "==> decide FS").replace(": PASS (", ": PASSED (")), t_ok):
            Path(td, "s.md").write_text(txt)
            r.append(fs_ref(Path(td, "s.md"))[0])
    chk(r == [False, False, False, False, True], f"fs_ref: INCONCLUSIVE / two decide lines / no binding line / malformed PASS refused, PASS accepted ({r})")
    # constants
    chk(ARMS_FIXED == ("B1", "O1", "O2", "B2", "B3", "O3", "O4", "B4", "B5", "O5", "O6", "B6") and MIN_STARTS == 6 and FULL_REPS == 5
        and B_TOL == Fraction(105, 100) and B_ABS_MS == 10 and SLOW_MS_128K == 262 and SIZES == (32000, 128000)
        and B_EXE_SHA256.startswith("c80bb794") and O_EXE_SHA256.startswith("d6fe7648") and O_ENV == {"STRATA_CHECKS_FREE_DEFER": "1"},
        "pre-registered constants (order B1 O1 | O2 B2 | B3 O3 | O4 B4 | B5 O5 | O6 B6, >= 6 starts, 5 fulls, x 1.05 + 10 ms, slow > 262 ms, sha / env)")
    print(f"==> fs_summary self-test: {'PASS' if not bad else 'FAIL (' + '; '.join(bad[:4]) + ')'}")
    return 0 if not bad else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", choices=("summary",))
    ap.add_argument("--dir")
    ap.add_argument("--arms", default="")
    ap.add_argument("--planned", default=None)
    ap.add_argument("--tag", default="")
    ap.add_argument("--base-gate", default=None)
    ap.add_argument("--l7-ref", default=None, help="deploy-l7.sh: the l7 window's summary.md (allowed INCONCLUSIVE form?)")
    ap.add_argument("--fs-ref", default=None, help="deploy-l7.sh: the FS window's summary.md (one decide FS PASS + binding?)")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.base_gate:
        return base_gate(a.base_gate)
    if a.l7_ref:
        ok_, why = l7_ref(a.l7_ref)
        print(f"==> l7 ref {a.l7_ref}: {why} {'PASS' if ok_ else 'FAIL'}")
        return 0 if ok_ else 1
    if a.fs_ref:
        ok_, why, b = fs_ref(a.fs_ref)
        print(f"==> fs ref {a.fs_ref}: {why} {'PASS' if ok_ else 'FAIL'}")
        if ok_:
            print(f"fs-binding: b_exe_sha256={b['b_exe_sha256']} o_exe_sha256={b['o_exe_sha256']} o_env={b['o_env']}")
        return 0 if ok_ else 1
    if a.cmd == "summary" and a.dir:
        return summary(a)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())

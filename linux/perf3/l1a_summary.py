#!/usr/bin/env python3
"""l1a_summary.py - the tables and the decision of the L1a window (window-l1a.sh).  Standard library only: no network,
no GPU; it only reads files the window wrote under --dir.

  summary    markdown on stdout (window-l1a.sh writes it to summary.md):
             - run validity per arm: rc, engine (re)starts, FAIL lines, skipped scenarios, power limit (one level for every
               arm), throttle rows (clocks_event_reasons: 0x4 SW power cap = INFO; 0x8/0x20/0x40 slowdown / thermal and
               0x80 power brake: > 10 % of the measured rows = INVALID, any = WARN)
             - the switch scenario per context size (<arm>/switch.json from l1a_switch_bench.py): switches / valid,
               cancel_wait_ms of the switch (p50/p90/p99), every cancel line of the switches (also the fast ones), cut
               counts, capture_ms, settle_wait_ms, worst stream gap of A around the switch (p50/p90), B's TTFT
               and the blocking waits per switch (cancel_wait + settle_wait + start_wait, every site + drop_wait + a due
               park's wait_ms) next to the worst gap
             - the !due take age classes (<50, 50-100, 100-450, 450-600, >600 ms; age_ms of every cancel line) per arm, whole
               engine.log and by source (switch windows, pause T2 takes), which classes were hit (>= MIN_CLASS_N lines);
               cancel_wait per class vs --base only for classes hit in both arms
             - the pause continuation (switch.json sizes[*].pause): per size / pause / arm the take T2 got (!due / due /
               none), from_live, age class, cancel_wait, blocking waits, T2 TTFT; compared vs --base only on a common hit
               class (INFO, not part of the rule)
             - the whole engine.log of each arm: every 'capture stopped' / 'settle_wait_ms' / due 'parked' line, the
               ckpt_cancel values seen, cut captures, and the sanity rule: a capture with cut > 0 must never be
               complete=1 or retain=1 (else FAIL: a cut copy was kept)
             - load: bench_concurrency <tag>-<arm>-conc (levels 1,2,4,8,12) and bench_multiturn <tag>-<arm>-mt (16 x 3),
               ratios vs --base, drift band |<base>2 / <base> - 1| (at least --min-band)
             - identity: the switch scenario's serialized warm follow-ups (strict), perf3_bench ident (the c=1 '-seq'
               items strict, the concurrent ones INFO), compare_replies of the conc run (<arm>/conc-ident-c1.txt strict,
               all levels INFO), the switch A / B replies (INFO: when B joins is timing), mt replies (INFO)
             - '==> decide <arm>: DEPLOY CANDIDATE | not a candidate (...)' for CANCEL / BOTH (DEFER: the same rule, its
               lever does not target cancel_wait, so it is INFO): identity PASS everywhere, the lever's path ran
               (ckpt_cancel=1 and cut > 0 lines), cancel_wait_ms p50 at every size >= 64K down >= 50 % vs <base> and
               vs <base>2, worst stream gap p90 (sizes >= 64K pooled) below both, every load metric within the drift
               band (or better), run VALID.  '==> decide BOTH vs CANCEL' when both ran: BOTH beats CANCEL only if BOTH is a
               candidate and its worst gap p90 is lower than CANCEL's by more than the <base>/<base>2 band.
               --planned: the arms the window planned (--arms = the ones that ran); a planned <base>2 that did not run,
               or a missing mandatory metric of the three-way comparison (cancel_wait p50, worst gap p90, a load value or
               its drift band) -> INCONCLUSIVE, never a candidate against <base> alone.  Path proof per size >= 64K:
               CANCEL / BOTH need >= MIN_N and >= 80 % of the valid switches with a cut > 0 cancel line in the switch's
               own window, else that size is INCONCLUSIVE (the gap stats stay over all valid switches).  Pause class
               rows use only the !due pairs of the common class; the overall median is a separate line.
               A switch counts as valid only when B delivered a text delta and A still streamed at B's first text
               (sw_valid; older switch.json files are re-checked).  Drift band cap (--max-band, default 0.10): a
               decision metric (cancel_wait p50 per size >= 64K, worst gap p90, a load metric) whose raw
               |<base>2 / <base> - 1| exceeds it -> every lever INCONCLUSIVE (reference too noisy).
  --base-gate ARMDIR  the early abort check the window runs right after BASE (Fable-5.2 #23058) on ARMDIR/switch.json:
               FAIL when the 128K (--gate-cw-size) switch-window cancel_wait p50 < 100 ms (--gate-cw-min-ms), a size
               >= 64K has < 12 (--gate-min-n) valid switches with a switch-window cancel line, or the switch-window
               age_ms p50 >= 50 ms (--gate-age-max-ms; <= 0: off).  '==> BASE gate: PASS|FAIL: <why> (..)', exit 0 / 1
  --self-test  a synthetic window directory through the whole summary (expects CANCEL a candidate, BOTH an identity
               FAIL, DEFER no drop, a power-limit change INVALID, age classes / pause cells compared only where hit,
               BOTH vs CANCEL against the band, an abort after CANCEL with BASE2 planned -> INCONCLUSIVE, a BASE2 load
               metric missing -> INCONCLUSIVE, a size with too few path-proven switches -> INCONCLUSIVE, pause class rows
               without due / other-class pairs, B without text / A ended before B's first text -> not valid, the BASE
               gate on synthetic BASE data (pass) and CANCEL / old-age / missing-size / no-data (fail), a BASE2 band
               above the cap -> INCONCLUSIVE)
"""
import argparse, csv, json, math, os, re, statistics, sys, tempfile
from pathlib import Path

# (age_ms: the l1a builds after c8548c2d; start_wait / discard / capture dropped: those builds only)
CANCEL_RE = re.compile(r"conversation cache: capture stopped; cancel_wait_ms=([\d.]+)(?: age_ms=([\d.-]+))? capture_ms=([\d.]+) "
                       r"complete=(\d+) retain=(\d+) cut=(\d+)/(\d+) ckpt_cancel=(\d+)")
SETTLE_RE = re.compile(r"slot chain: settle_wait_ms=([\d.]+)(?: age_ms=[\d.-]+)? slot=(-?\d+)")
START_RE = re.compile(r"park threads: start_wait_ms=([\d.]+) site=(\w+)")
DISCARD_RE = re.compile(r"conversation cache: discard_ms=([\d.]+) bytes=(\d+)")
DROP_RE = re.compile(r"conversation cache: capture dropped; drop_wait_ms=([\d.]+)")
PARKED_RE = re.compile(r"conversation cache: parked (\d+) tokens in ([\d.]+) ms;.*?capture=(\S+) capture_ms=([\d.]+) wait_ms=([\d.]+)")
RST = re.compile(r"the engine had stopped|the engine did not start|the server ended the engine")
CONC_RE = re.compile(r"(\d+) common uids - identical (\d+), different (\d+)(?:, errored (\d+))?(?:; only in A (\d+), only in B (\d+))?")
BIG = 64000                         # the sizes the cancel_wait rule looks at
MIN_N = 12                          # valid switches with a switch cancel line per size >= BIG (arm and every reference)
MIN_VALID = 0.8                     # valid / all switches per size >= BIG (a low share: another mechanism)
MIN_PROOF = 0.8                     # CANCEL / BOTH: path-proven switches (cut > 0 in the switch window) per size >= BIG:
                                    # >= MIN_N and >= MIN_PROOF of the valid switches, else that size is INCONCLUSIVE
BAND_MIN = {"conc TTFT p95 @12 s": 0.05}   # tail metrics (2 rounds): a wider floor than --min-band
LEVELS = (1, 2, 4, 8, 12)
# the age classes of a !due take (age_ms of 'capture stopped'; the l1a builds after c8548c2d): a class counts as hit in an
# arm with >= MIN_CLASS_N cancel lines in it; a comparison between arms is claimed only for a class hit in both
AGE_CLASSES = ((0.0, 50.0, "<50"), (50.0, 100.0, "50-100"), (100.0, 450.0, "100-450"), (450.0, 600.0, "450-600"),
               (600.0, float("inf"), ">600"))
MIN_CLASS_N = 3
MIN_PC_N = 2                        # pause cell: !due takes of one class per (arm, size, pause) for a comparison


def age_class(age):
    if age is None:
        return None
    for lo, hi, name in AGE_CLASSES:
        if lo <= age < hi:
            return name
    return AGE_CLASSES[0][2] if age < 0 else None


def block_ms(lines):
    """blocking waits in these lines: cancel_wait + settle_wait + start_wait (every site) + drop_wait + a due park's
    wait_ms (as l1a_switch_bench.block_ms)"""
    t = 0.0
    for x in lines:
        k = x.get("kind")
        t += (x.get("cancel_wait_ms") or 0.0) if k == "cancel" else (x.get("settle_wait_ms") or 0.0) if k == "settle" else \
            (x.get("start_wait_ms") or 0.0) if k == "start" else (x.get("drop_wait_ms") or 0.0) if k == "drop" else \
            (x.get("wait_ms") or 0.0) if k == "parked" and x.get("capture") == "async" else 0.0
    return round(t, 2)


def rd(p):
    try:
        return Path(p).read_text(errors="replace")
    except OSError:
        return ""


def ld(p):
    try:
        return json.load(open(p))
    except (OSError, ValueError):
        return None


def jl(p):
    out = []
    for x in rd(p).splitlines():
        try:
            out.append(json.loads(x)) if x.strip() else None
        except ValueError:
            pass
    return out


def pct(v, q):
    v = sorted(x for x in v if x is not None)
    if not v:
        return None
    k = (len(v) - 1) * q / 100.0
    lo = int(k)
    hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def f(v, d=1):
    return "-" if v is None else (f"{v:.{d}f}" if isinstance(v, (int, float)) else str(v))


def ppp(v, d=1, qs=(50, 90, 99)):
    return "/".join(f(pct(v, q), d) for q in qs) + f" (n {len([x for x in v if x is not None])})"


# ------------------------------------------------------------------------------------------------ engine log totals
def englog(path):
    txt = rd(path)
    c = [m.groups() for m in CANCEL_RE.finditer(txt)]
    C = [{"w": float(g[0]), "age": None if g[1] is None else float(g[1]), "cap": float(g[2]), "complete": int(g[3]),
          "retain": int(g[4]), "cut": int(g[5]), "stages": int(g[6]), "cc": int(g[7])} for g in c]
    S = [float(m.group(1)) for m in SETTLE_RE.finditer(txt)]
    P = [float(m.group(5)) for m in PARKED_RE.finditer(txt)]
    bad = [x for x in C if x["cut"] > 0 and (x["retain"] or x["complete"])]
    SW = {}
    for m in START_RE.finditer(txt):
        SW.setdefault(m.group(2), []).append(float(m.group(1)))
    return {"cancel": C, "settle": S, "parked_wait": P, "bad": bad, "starts": txt.count("engine started:"),
            "cc": sorted({x["cc"] for x in C}), "start_wait": SW,
            "discard": [float(m.group(1)) for m in DISCARD_RE.finditer(txt)],
            "drop": [float(m.group(1)) for m in DROP_RE.finditer(txt)], "retain": sum(x["retain"] for x in C)}


# ------------------------------------------------------------------------------------------------------ switch.json
def sw_sizes(d, x):
    j = ld(d / x / "switch.json") or {}
    return {int(k): v for k, v in (j.get("sizes") or {}).items()}, j


def sw_valid(r):
    """a valid switch (Codex-Astra #23057): the bench's flag, B delivered at least one text delta (b_ttft_s; b_delta
    where recorded) and A still streamed at B's first text (A's last text delta at or after it: a_t_rel_b vs b_ttft_s,
    both relative to B's send; a_streaming_at_b_first where recorded).  Older switch.json files whose bench accepted a
    B without text are re-checked here, not trusted."""
    if not r.get("valid") or r.get("b_ttft_s") is None or r.get("b_delta") is False \
            or r.get("a_streaming_at_b_first") is False:
        return False
    at = [t for t in r.get("a_t_rel_b") or [] if t is not None]
    return bool(at) and max(at) >= r["b_ttft_s"]


def sw_stats(reps):
    v = [r for r in reps if sw_valid(r)]
    lines = [ln for r in reps for ln in r.get("lines") or []]
    cl = [ln for ln in lines if ln.get("kind") == "cancel"]
    return {"n": len(reps), "valid": len(v),
            "sw": [r.get("switch_cancel_wait_ms") for r in v if r.get("switch_cancel_wait_ms") is not None],
            "all": [ln["cancel_wait_ms"] for ln in cl],
            "cut": sum(1 for ln in cl if ln.get("cut", 0) > 0), "ncl": len(cl),
            "cap": [ln["capture_ms"] for ln in cl],
            "settle": [ln["settle_wait_ms"] for ln in lines if ln.get("kind") == "settle"],
            "gap": [r.get("worst_gap_s") for r in v], "bt": [r.get("b_ttft_s") for r in v],
            "gpre": [r.get("a_gap_med_pre_s") for r in v],
            "ck": [r.get("a_ckpts") for r in v if r.get("a_ckpts") is not None],
            # path proof: valid switches whose switch window holds a cancel line with cut > 0 (and ckpt_cancel=1 where
            # logged), i.e. the checkpoint cancel itself cut this switch's capture - not the old K/V cancel (cut=0)
            "proof": sum(1 for r in v if any(ln.get("kind") == "cancel" and ln.get("phase") == "switch"
                                             and (ln.get("cut") or 0) > 0 and ln.get("ckpt_cancel", 1) == 1
                                             for ln in r.get("lines") or [])),
            # the rest of the same stall, per valid switch (switch window): slot_chain_settle, ParkThreads::start waits
            "ssettle": [r.get("switch_settle_wait_ms") for r in v if r.get("switch_settle_wait_ms") is not None],
            "sstart": [r.get("switch_start_wait_ms") for r in v if r.get("switch_start_wait_ms") is not None],
            # blocking waits of the switch (cancel + settle + start + drop + due park wait), from its switch-window lines
            "block": [block_ms([ln for ln in r.get("lines") or [] if ln.get("phase") == "switch"]) for r in v]}


def hist(ages):
    """{class: n} over the age classes (+ 'no age' for lines of a build without age_ms)"""
    h = {name: 0 for _, _, name in AGE_CLASSES}
    for a in ages:
        c = age_class(a)
        h[c if c else "no age"] = h.get(c if c else "no age", 0) + 1
    return h


# ------------------------------------------------------------------------------------------------------- BASE gate
GATE = {"cw_size": 128000, "cw_min_ms": 100.0, "min_n": 12, "age_max_ms": 50.0}


def base_gate(armdir, cw_size=GATE["cw_size"], cw_min_ms=GATE["cw_min_ms"], min_n=GATE["min_n"],
              age_max_ms=GATE["age_max_ms"]):
    """Early abort after BASE (Fable-5.2 #23058): does BASE's switch block show the term the window measures?  FAIL
    when (a) at cw_size the switch-window cancel_wait p50 of the valid switches is below cw_min_ms (or cw_size not
    measured), (b) any size >= 64K (measured or asked for in switch.json args) has fewer than min_n valid switches with a
    switch-window cancel line, (c) the switch-window cancel lines' age_ms p50 (valid switches, sizes >= 64K pooled) is
    >= age_max_ms (or no age_ms at all; age_max_ms <= 0 skips (c), for a build without age_ms).
    -> (ok, [why], info)"""
    j = ld(Path(armdir) / "switch.json")
    if not j:
        return False, ["no switch.json (the switch scenario did not run or write)"], ""
    sz = {int(k): v for k, v in (j.get("sizes") or {}).items()}
    try:
        req = {int(q) for q in str((j.get("args") or {}).get("sizes") or "").split(",") if q.strip()}
    except ValueError:
        req = set()
    big = sorted({k for k in sz if k >= BIG} | {k for k in req if k >= BIG})
    why, info, ages = [], [], []
    if not big:
        why.append(f"no switch size >= {BIG // 1000}K")
    for k in big:
        reps = (sz.get(k) or {}).get("reps") or []
        v = [r for r in reps if sw_valid(r)]
        wc = [r for r in v if r.get("switch_cancel_wait_ms") is not None]
        info.append(f"{k // 1000}K {len(wc)}/{len(v)}/{len(reps)}")
        if len(wc) < min_n:
            why.append(f"{k // 1000}K: {len(wc)} valid switches with a switch-window cancel line (< {min_n})")
        ages += [ln.get("age_ms") for r in v for ln in r.get("lines") or []
                 if ln.get("kind") == "cancel" and ln.get("phase") == "switch" and ln.get("age_ms") is not None]
    cw = None
    if cw_size not in sz:
        why.append(f"{cw_size // 1000}K not measured (no cancel_wait p50)")
    else:
        cw = pct([r.get("switch_cancel_wait_ms") for r in sz[cw_size].get("reps") or [] if sw_valid(r)], 50)
        if cw is None or cw < cw_min_ms:
            why.append(f"{cw_size // 1000}K switch-window cancel_wait p50 {f(cw)} ms < {cw_min_ms:g} ms")
    ag = pct(ages, 50)
    if age_max_ms > 0:
        if ag is None:
            why.append("no age_ms in the switch-window cancel lines")
        elif ag >= age_max_ms:
            why.append(f"switch-window age_ms p50 {f(ag)} ms >= {age_max_ms:g} ms (not the switch's < {age_max_ms:g} ms class)")
    info = (f"{cw_size // 1000}K cancel_wait p50 {f(cw)} ms (min {cw_min_ms:g}), age_ms p50 {f(ag)} ms (max "
            f"{age_max_ms:g}{', off' if age_max_ms <= 0 else ''}, n {len(ages)}), valid switches with a switch cancel line / "
            f"valid / switches {', '.join(info) or '-'} (min {min_n})")
    return not why, why, info


# -------------------------------------------------------------------------------------------------------- validity
def validity(d, x):
    rc = rd(d / f"rc_arm_{x}").strip() or "not run"
    el, so, at = rd(d / x / "engine.log"), rd(d / x / "server.out"), rd(d / f"arm_{x}.txt")
    starts, rst = el.count("engine started:"), len(RST.findall(so))
    fl = [ln for ln in at.splitlines() if ln.startswith("==>") and ln.rstrip().endswith("FAIL")]
    sk = rd(d / x / "skipped").split()
    lim, th, n = set(), [0, 0, 0], 0
    for r in csv.reader(rd(d / x / "power.csv").splitlines()):
        if len(r) >= 11 and r[1] not in ("boot", "end"):
            try:
                lim.add(round(float(r[3])))
                v = int(r[10], 16)
            except ValueError:
                continue
            n += 1
            th[0] += bool(v & 0x4); th[1] += bool(v & 0x68); th[2] += bool(v & 0x80)
    return {"rc": rc, "starts": starts, "rst": rst, "fl": fl, "sk": sk, "lim": sorted(lim), "th": th, "rows": n}


def verdicts(d, arms):
    V, R = {}, {}
    lims = [tuple(validity(d, x)["lim"]) for x in arms if validity(d, x)["lim"]]
    ref = lims[0] if lims else None
    for x in arms:
        v = validity(d, x)
        R[x] = v
        why, warn = [], []
        if v["rc"] == "skip":
            V[x] = "SKIPPED"
            continue
        if v["rc"] == "not run":
            V[x] = "NOT RUN"
            continue
        if v["rc"] != "0":
            why.append(f"rc {v['rc']}")
        if v["starts"] > 1 or v["rst"]:
            why.append(f"engine restarted ({v['starts']} starts, {v['rst']} server lines)")
        if v["fl"]:
            why.append(f"{len(v['fl'])} FAIL line(s)")
        if len(v["lim"]) > 1:
            why.append(f"power limit changed within the arm {v['lim']}")
        elif ref and v["lim"] and tuple(v["lim"]) != ref:
            why.append(f"power limit {v['lim']} W, first arm {list(ref)} W")
        elif not v["lim"]:
            warn.append("no power rows")
        if v["rows"] and (v["th"][1] + v["th"][2]) > 0.1 * v["rows"]:
            why.append(f"slowdown/thermal/brake rows {v['th'][1] + v['th'][2]} of {v['rows']}")
        elif v["th"][1] + v["th"][2]:
            warn.append(f"slowdown/thermal/brake rows {v['th'][1] + v['th'][2]} of {v['rows']}")
        s = "INVALID (" + "; ".join(why) + ")" if why else "VALID"
        if warn:
            s += " (WARN: " + "; ".join(warn) + ")"
        if v["sk"]:
            s += f" (skipped for time: {' '.join(v['sk'])})"
        V[x] = s
    return V, R


# ---------------------------------------------------------------------------------------------------------- identity
def same_items(b, r, items):
    return [q for q in items if (r.get(q) or {}).get("sha") and not r[q].get("err") and r[q]["sha"] == b[q]["sha"]]


def ok_items(r):
    return {q for q, v in (r or {}).items() if (v or {}).get("sha") and not v.get("err")}


def strict_cmp(name, base, rep, x):
    """(verdict, info): x vs base on the items base reproduced in rep (when rep exists)."""
    if not base:
        return "NO-DATA", f"{name}: no base replies"
    if not x:
        return "NO-DATA", f"{name}: no replies"
    items = ok_items(base)
    if rep is not None:
        stable = [q for q in sorted(items) if q in ok_items(rep) and rep[q]["sha"] == base[q]["sha"]]
        if len(stable) < max(1, len(items) // 2):
            return "INCONCLUSIVE", f"{name}: base reproduced only {len(stable)}/{len(items)} items in its repeat"
    else:
        stable = sorted(items)
    s = same_items(base, x, stable)
    miss = [q for q in stable if q not in ok_items(x)]
    if len(s) < len(stable) - len(miss):
        return "FAIL", f"{name}: {len(s)}/{len(stable)} identical (differ: {', '.join(q for q in stable if q not in s and q not in miss)[:200]})"
    if miss:
        return "INCOMPLETE", f"{name}: {len(s)}/{len(stable)} identical, {len(miss)} missing / errored"
    return "PASS", f"{name}: {len(s)}/{len(stable)} identical"


def fu_replies(d, x, key="followups"):
    """the switch scenario's strict items: 'followups' (fork from the conversation) or 'conts' (continuation of the
    chain that went through the switches)"""
    sz, _ = sw_sizes(d, x)
    out = {}
    for s in sz.values():
        out.update(s.get(key) or {})
    return out


def sw_replies(d, x, who):
    sz, _ = sw_sizes(d, x)
    return {f"{k // 1000}k-c{r['conv']}-r{r['rep']}-{who}": r.get(who) or {} for k, s in sz.items() for r in s.get("reps") or []}


def ident_replies(d, x, fname="ident.json", seq=True):
    r = (ld(d / x / fname) or {}).get("replies") or {}
    return {q: v for q, v in r.items() if q.endswith("-seq") == seq}


def conc_cmp(d, x, fn):
    txt, rcs = rd(d / x / fn), rd(d / x / (fn[:-4] + ".rc")).strip()
    m = CONC_RE.search(txt)
    if not m:
        return "NO-DATA", (txt.splitlines() or ["no compare_replies output"])[0][:100]
    common, same, diff = int(m.group(1)), int(m.group(2)), int(m.group(3))
    err, oa, ob = int(m.group(4) or 0), int(m.group(5) or 0), int(m.group(6) or 0)
    info = f"{same}/{common} identical, {diff} diff, {err} err, only-in {oa}/{ob}"
    if diff:
        return "FAIL", info
    if rcs not in ("", "0") or err or oa or ob or not common:
        return "INCOMPLETE", info
    return "PASS", info


# ------------------------------------------------------------------------------------------------------------- load
def load_metrics(d, tag, x):
    sw = {(r.get("label"), r.get("users")): r for r in jl(d / "sweep.jsonl")}
    mt = {r.get("label"): r for r in jl(d / "multiturn.jsonl")}

    def g(u, k):
        r = sw.get((f"{tag}-{x}-conc", u))
        return None if r is None else r.get(k)
    m = mt.get(f"{tag}-{x}-mt") or {}
    # (name, value, higher is better)
    return [("conc agg tok/s @12", g(12, "agg_out_tps"), True), ("conc agg tok/s @8", g(8, "agg_out_tps"), True),
            ("conc TTFT p95 @12 s", g(12, "ttft_p95"), False), ("conc TTFT p50 @12 s", g(12, "ttft_p50"), False),
            ("dec p50 1 user tok/s", g(1, "dec_tps_p50"), True), ("dec p50 4 users tok/s", g(4, "dec_tps_p50"), True),
            ("mt 16x3 wall s", m.get("wall_s"), False), ("mt follow-up TTFT p50 s", m.get("follow_ttft_p50"), False),
            ("mt agg tok/s", m.get("agg_out_tps"), True)]


def mt_replies(d, tag, x):
    r = {q.get("label"): q for q in jl(d / "multiturn.jsonl")}.get(f"{tag}-{x}-mt") or {}
    fl = r.get("reply_fields") or []
    out = {}
    for q in r.get("replies") or []:
        z = dict(zip(fl, q))
        out[f"u{z.get('uid')}-t{z.get('turn')}"] = {"sha": z.get("sha256")}
    return out


# ---------------------------------------------------------------------------------------------------------- summary
def summary(d, arms, base, tag, min_band=0.02, out=print, planned=None, sizes_req=None, max_band=0.10):
    """arms: the arms that ran (or started); planned: the arms the window planned (default: arms).  The decision is the
    planned comparison: a repeat arm <base>2 that was planned but did not run (an abort after CANCEL) or any mandatory
    metric missing for it makes a lever INCONCLUSIVE, never a candidate against <base> alone.  sizes_req: the switch
    sizes the window asked for (as the switch.json args; a size >= 64K missing in every arm stays in the rule)."""
    d = Path(d)
    planned = list(planned or arms)
    arms = list(arms)
    rep = base + "2" if base + "2" in planned or base + "2" in arms else None     # the planned repeat (decision)
    rep_run = rep if rep in arms else None                                          # ... and whether it ran
    notrun = [x for x in planned if x not in arms]
    V, R = verdicts(d, arms)
    L = [f"# L1a window summary ({d.name})", "",
         f"Arms {' '.join(arms)}; base {base}" + (f", drift / identity repeat {rep}" if rep_run else
                                                  f", repeat arm {rep} planned but NOT RUN (no drift band; decision INCONCLUSIVE)"
                                                  if rep else ", no repeat arm (no drift band)")
         + (f"; planned but not run: {' '.join(notrun)}" if notrun else ""), ""]
    # arms
    L += ["## Arms and run validity", "", "| arm | exe | changes vs production | rc | engine starts | FAIL lines | power limit W | "
          "throttle rows pcap / slowdown+thermal / brake of n | run |", "|---|---|---|---|---|---|---|---|---|"]
    for x in arms:
        a = ld(d / x / "arm.json") or {}
        v = R[x]
        L.append(f"| {x} | {a.get('exe_name', '-')} | {a.get('changes', '-')} | {v['rc']} | {v['starts']} | {len(v['fl'])} | "
                 f"{'/'.join(map(str, v['lim'])) or '-'} | {v['th'][0]} / {v['th'][1]} / {v['th'][2]} of {v['rows']} | {V[x]} |")
    L += [""] + [f"==> validity {x}: {V[x]}" for x in arms] + [f"==> validity {x}: NOT RUN (planned; the window ended before it)"
                                                               for x in notrun] + [""]
    # switch per size
    SZ = {x: sw_sizes(d, x)[0] for x in arms}
    sizes = sorted({k for x in arms for k in SZ[x]})
    ST = {(x, k): sw_stats(SZ[x][k].get("reps") or []) for x in arms for k in SZ[x]}
    L += ["## Switch solo -> batch (l1a_switch_bench.py)", "",
          "cancel_wait (switch) = the largest 'capture stopped' cancel_wait_ms between B's send and B's first text + 0.3 s "
          "of a valid switch; all lines = every cancel line during the switches (also A's start, the fast ones); gap = A's "
          "worst inter-chunk gap from B's send to B's first text + 1 s (A's median gap before B for scale)", "",
          "switch settle / start_wait = the same "
          "stall's slot_chain_settle wait (largest) and ParkThreads::start waits (sum, the later l1a builds only) in the "
          "switch window of a valid switch; settle all = every settle line during the switches.  Priming switches (one per "
          "conversation) are not in the table.  blocking waits = cancel_wait + settle_wait + start_wait (every site) + "
          "drop_wait + a due park's wait_ms of the switch window's lines (sum per switch), next to the worst client gap.", "",
          "| size | arm | switches / valid | path-proven (cut > 0 in the switch window) | cancel_wait switch ms p50/p90/p99 | all cancel lines ms p50/p90/p99 | cut lines | "
          "capture_ms p50 | switch settle ms p50/p90 | switch start_wait ms p50/p90 | settle all ms p50/p90 | "
          "worst gap s p50/p90 | blocking waits ms p50/p90 | A gap before s | B TTFT s p50/p90 | A ckpts |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for k in sizes:
        for x in arms:
            s = ST.get((x, k))
            if not s:
                continue
            L.append(f"| {k // 1000}K | {x} | {s['n']} / {s['valid']} | {s['proof']} | {ppp(s['sw'])} | {ppp(s['all'])} | {s['cut']} of {s['ncl']} | "
                     f"{f(pct(s['cap'], 50))} | {ppp(s['ssettle'], 1, (50, 90))} | {ppp(s['sstart'], 1, (50, 90))} | "
                     f"{ppp(s['settle'], 1, (50, 90))} | {ppp(s['gap'], 3, (50, 90))} | {ppp(s['block'], 1, (50, 90))} | "
                     f"{f(pct(s['gpre'], 50), 4)} | {ppp(s['bt'], 3, (50, 90))} | {f(statistics.median(s['ck']) if s['ck'] else None, 0)} |")
    L.append("")
    # engine log totals
    E = {x: englog(d / x / "engine.log") for x in arms}
    L += ["## Engine log totals (whole arm)", "", "| arm | cancel lines | cancel_wait ms p50/p90/p99 | ckpt_cancel seen | cut > 0 | "
          "cut and kept (must be 0) | complete / retain | settle lines ms p50/p90/p99 | due park wait_ms p50/p90 | "
          "start_wait ms p50/p90 by site | discard_ms p50/p90 | capture dropped (drop_wait ms p50) |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for x in arms:
        e = E[x]
        c = e["cancel"]
        dropped = f"{len(e['drop'])} ({f(pct(e['drop'], 50))})" if e["drop"] else "-"
        L.append(f"| {x} | {len(c)} | {ppp([q['w'] for q in c])} | {','.join(map(str, e['cc'])) or '-'} | "
                 f"{sum(1 for q in c if q['cut'])} | {len(e['bad'])} | {sum(q['complete'] for q in c)} / {sum(q['retain'] for q in c)} | "
                 f"{ppp(e['settle'])} | {ppp(e['parked_wait'], 1, (50, 90))} | "
                 f"{'; '.join(f'{k} {ppp(v, 1, (50, 90))}' for k, v in sorted(e['start_wait'].items())) or '-'} | "
                 f"{ppp(e['discard'], 1, (50, 90)) if e['discard'] else '-'} | "
                 f"{dropped} |")
    L.append("")
    if base in E:
        L.append(f"==> note: retain=1 cancel lines per arm: " + ", ".join(f"{x} {E[x]['retain']}" for x in arms)
                 + (f"; {base} had none: the retain / reuse path of a stopped capture was not compared between the arms"
                    if not E[base]["retain"] else "") + " INFO")
        if not any(E[x]["start_wait"] or E[x]["discard"] for x in arms):
            L.append("==> note: no start_wait / discard lines (a build before 469a9ef4): a deferred free or a discard that "
                     "lands in the switch stall shows only in the worst gap INFO")
        L.append("")
    # age classes of the !due takes
    L += ["## !due take age classes (age_ms of every 'capture stopped' line)", "",
          f"Whole engine.log per arm, and split by source: the switch windows (switch.json reps) and the pause "
          f"continuation's T2 takes.  A class is hit in an arm with >= {MIN_CLASS_N} lines; comparisons are claimed only "
          f"for classes hit in both arms (vs {base}).  Expected: switch < 50 ms, pause 0.2 s 100-450 ms, pause 1.0 s > 600 "
          f"ms (complete).", "",
          "| arm | source | " + " | ".join(n for _, _, n in AGE_CLASSES) + " | no age | hit classes |",
          "|---|---|" + "---|" * (len(AGE_CLASSES) + 2)]
    PC = {x: {k: v.get("pause") or [] for k, v in SZ[x].items()} for x in arms}
    HIT = {}
    for x in arms:
        srcs = [("engine.log", [q["age"] for q in E[x]["cancel"]]),
                ("switch windows", [ln.get("age_ms") for k in SZ[x] for r in SZ[x][k].get("reps") or [] if sw_valid(r)
                                    for ln in r.get("lines") or [] if ln.get("kind") == "cancel" and ln.get("phase") == "switch"]),
                ("pause T2 takes", [r.get("take_age_ms") for k in PC[x] for r in PC[x][k] if r.get("valid") and r.get("take") == "!due"])]
        for src, ages in srcs:
            h = hist(ages)
            hit = [n for _, _, n in AGE_CLASSES if h[n] >= MIN_CLASS_N]
            if src == "engine.log":
                HIT[x] = hit
            L.append(f"| {x} | {src} | " + " | ".join(str(h[n]) for _, _, n in AGE_CLASSES) + f" | {h.get('no age', 0)} | "
                     f"{' '.join(hit) or '-'} |")
    L.append("")
    for x in arms:
        L.append(f"==> age classes {x}: hit {' '.join(HIT[x]) or 'none'}; not hit "
                 f"{' '.join(n for _, _, n in AGE_CLASSES if n not in HIT[x]) or 'none'} INFO")
    for _, _, n in AGE_CLASSES:
        for x in arms:
            if x == base or base not in arms:
                continue
            wx = [q["w"] for q in E[x]["cancel"] if age_class(q["age"]) == n]
            wb = [q["w"] for q in E[base]["cancel"] if age_class(q["age"]) == n]
            if n in HIT[x] and n in HIT[base]:
                L.append(f"==> age class {n} ms {x} vs {base}: cancel_wait ms p50/p90 {f(pct(wx, 50))}/{f(pct(wx, 90))} "
                         f"(n {len(wx)}) vs {f(pct(wb, 50))}/{f(pct(wb, 90))} (n {len(wb)}) INFO")
            else:
                L.append(f"==> age class {n} ms {x} vs {base}: not hit in both (n {len(wx)} / {len(wb)}, need {MIN_CLASS_N}): "
                         f"no comparison claimed INFO")
    L.append("")
    # pause continuation
    pcs = sorted({(k, r["pause_s"]) for x in arms for k in PC[x] for r in PC[x][k]})
    if pcs:
        L += ["## Pause continuation (a solo turn T1, the pause after its end, the next turn T2 alone)", "",
              "take = what T2's start did with T1's background capture: !due (a 'capture stopped' line; from_live), due (a "
              "due park: T2 missed from_live - diagnosis only), none; blocking waits as above (T2's take window); no "
              "concurrent stream (worst gap -).  Comparison vs the base only when both have >= "
              f"{MIN_PC_N} !due takes of the same class in the cell.", "",
              "| size | pause s | arm | pairs / valid | take !due / due / none | from_live | age class (n) | age ms p50 | "
              "cancel_wait ms p50/p90 | complete | blocking waits ms p50/p90 | T2 TTFT s p50/p90 |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|"]
        cells = {}
        for k, p in pcs:
            for x in arms:
                R0 = [r for r in PC[x].get(k, []) if r.get("pause_s") == p]
                if not R0:
                    continue
                v = [r for r in R0 if r.get("valid")]
                nd = [r for r in v if r.get("take") == "!due"]
                cl = hist([r.get("take_age_ms") for r in nd])
                top = max((c for c in cl if c != "no age"), key=lambda c: cl[c]) if nd else None
                cells[(k, p, x)] = (top if top and cl[top] >= MIN_PC_N else None, v)
                L.append(f"| {k // 1000}K | {p:g} | {x} | {len(R0)} / {len(v)} | {len(nd)} / "
                         f"{sum(1 for r in v if r.get('take') == 'due')} / {sum(1 for r in v if r.get('take') == 'none')} | "
                         f"{sum(1 for r in v if r.get('from_live'))} | "
                         f"{' '.join(f'{c}:{n}' for c, n in cl.items() if n) or '-'} | {f(pct([r.get('take_age_ms') for r in nd], 50))} | "
                         f"{ppp([r.get('take_cancel_wait_ms') for r in nd], 1, (50, 90))} | {sum(1 for r in nd if r.get('take_complete'))} | "
                         f"{ppp([r.get('take_block_ms') for r in v], 1, (50, 90))} | {ppp([r.get('t2_ttft_s') for r in v], 3, (50, 90))} |")
        L.append("")
        for k, p in pcs:
            for x in arms:
                if x == base or (k, p, x) not in cells or (k, p, base) not in cells:
                    continue
                cx, vx = cells[(k, p, x)]
                cb, vb = cells[(k, p, base)]
                if cx and cx == cb:
                    # the class row: only the !due pairs of that class (a due / none / other-class T2 is another path)
                    def cls(v, c=cx):
                        return [r for r in v if r.get("take") == "!due" and age_class(r.get("take_age_ms")) == c]
                    qx, qb = cls(vx), cls(vb)
                    L.append(f"==> pause {k // 1000}K {p:g} s {x} vs {base} (class {cx} hit in both; its !due pairs only, "
                             f"n {len(qx)} / {len(qb)}): T2 TTFT p50 "
                             f"{f(pct([r.get('t2_ttft_s') for r in qx], 50), 3)} vs {f(pct([r.get('t2_ttft_s') for r in qb], 50), 3)} s, "
                             f"blocking waits p50 {f(pct([r.get('take_block_ms') for r in qx], 50))} vs "
                             f"{f(pct([r.get('take_block_ms') for r in qb], 50))} ms INFO")
                    L.append(f"==> pause {k // 1000}K {p:g} s {x} vs {base} overall (every valid T2, any take, n {len(vx)} / "
                             f"{len(vb)}): T2 TTFT p50 {f(pct([r.get('t2_ttft_s') for r in vx], 50), 3)} vs "
                             f"{f(pct([r.get('t2_ttft_s') for r in vb], 50), 3)} s, blocking waits p50 "
                             f"{f(pct([r.get('take_block_ms') for r in vx], 50))} vs {f(pct([r.get('take_block_ms') for r in vb], 50))} ms "
                             f"(mixes takes: not a class comparison) INFO")
                else:
                    L.append(f"==> pause {k // 1000}K {p:g} s {x} vs {base}: no common !due class with >= {MIN_PC_N} takes "
                             f"({x} {cx or '-'}, {base} {cb or '-'}): no comparison claimed INFO")
        L.append("")
    # load
    M = {x: load_metrics(d, tag, x) for x in arms}
    names = [n for n, _, _ in M[arms[0]]] if arms else []
    def okv(v):   # a load value usable in a ratio: finite and > 0 (bench_concurrency may write NaN for a missing sample)
        return v is not None and isinstance(v, (int, float)) and math.isfinite(v) and v > 0
    band = []
    for i in range(len(names)):
        b, r2 = (M.get(base) or [(None, None, None)] * len(names))[i][1], (M.get(rep_run) or [(None, None, None)] * len(names))[i][1] if rep_run else None
        # (a repeat value <= 0 - an errored load run - is no drift band: missing, not a 100 % band)
        band.append(max(abs(r2 / b - 1), BAND_MIN.get(names[i], min_band)) if rep_run and okv(b) and okv(r2) else None)
    L += ["## Load (bench_concurrency levels 1,2,4,8,12 x 2 rounds, 512 tokens; bench_multiturn 16 x 3, --doc 8000; greedy)", "",
          f"ratio = arm / {base}; band = max(|{rep} / {base} - 1|, {min_band}; conc TTFT p95 @12: "
          f"{BAND_MIN['conc TTFT p95 @12 s']}); + / - = better / worse outside the band", "",
          "| metric | band | " + " | ".join(arms) + " |", "|---|---|" + "---|" * len(arms)]
    for i, nm in enumerate(names):
        hi = M[arms[0]][i][2]
        cells = []
        for x in arms:
            v, b = M[x][i][1], (M.get(base) or [(None, None, None)] * len(names))[i][1]
            c = f(v, 2 if " s" in nm else 1)
            if x != base and okv(v) and okv(b):
                q = v / b
                mk = ""
                if band[i] is not None and abs(q - 1) > band[i]:
                    mk = " +" if (q > 1) == hi else " -"
                c += f" ({q:.3f}{mk})"
            cells.append(c)
        L.append(f"| {nm} | {f(band[i], 3)} | " + " | ".join(cells) + " |")
    L.append("")
    # identity
    fb, fr = fu_replies(d, base), fu_replies(d, rep_run) if rep_run else None
    cb, cr = fu_replies(d, base, "conts"), (fu_replies(d, rep_run, "conts") if rep_run else None)
    ib, ir = ident_replies(d, base), (ident_replies(d, rep_run) if rep_run else None)
    if ir is not None and not ir:
        ir = None
    ib2 = ident_replies(d, base, "ident2.json")
    if ir is None and ib2:
        ir = ib2                                     # the base's own second ident run as its repeat
    ID = {}
    L += ["## Identity (greedy)", "",
          "strict: the switch scenario's serialized items (continuations of the chain that went through the switches; "
          "fork follow-ups from the conversation), perf3_bench ident c=1 items, "
          f"compare_replies c=1 of the conc run; vs {base} on the items {base} reproduced"
          + (f" in {rep_run}" if rep_run else "") + ". INFO: ident concurrent items, conc all levels, switch A / B replies, mt replies.",
          "", "Not covered (REPORT W4): top-k logprobs, resume / read_n per request, the 'due park after retain' scenario; "
          "a stopped capture is mostly dropped whole in every arm, so these strict items mainly show the absence of gross "
          "corruption on the switched chain (see the retain note above).", ""]
    if rep_run:
        v1 = strict_cmp("follow-ups", fb, None, fr or {})
        v0 = strict_cmp("continuations", cb, None, cr or {})
        v2 = strict_cmp("ident c=1", ib, None, ident_replies(d, rep))
        L.append(f"==> identity self-check {rep} vs {base}: {v0[1]} {v0[0]}; {v1[1]} {v1[0]}; {v2[1]} {v2[0]}")
    for x in arms:
        if x == base:
            continue
        parts = [strict_cmp("continuations", cb, cr if x != rep else None, fu_replies(d, x, "conts")),
                 strict_cmp("follow-ups", fb, fr if x != rep else None, fu_replies(d, x)),
                 strict_cmp("ident c=1", ib, ir if x != rep else None, ident_replies(d, x)),
                 conc_cmp(d, x, "conc-ident-c1.txt") if x != "PROD" or (d / x / "conc-ident-c1.txt").exists() else ("NO-DATA", "-")]
        parts[3] = (parts[3][0], "conc c=1: " + parts[3][1])
        info = [conc_cmp(d, x, "conc-ident.txt"),
                strict_cmp("ident conc", ident_replies(d, base, seq=False), None, ident_replies(d, x, seq=False)),
                strict_cmp("switch A", sw_replies(d, base, "a"), None, sw_replies(d, x, "a")),
                strict_cmp("switch B", sw_replies(d, base, "b"), None, sw_replies(d, x, "b")),
                strict_cmp("mt", mt_replies(d, tag, base), None, mt_replies(d, tag, x))]
        e = E[x]
        sane = "FAIL" if e["bad"] else "PASS"
        vs = [p[0] for p in parts] + [sane]
        if "FAIL" in vs:
            v = "FAIL"
        elif "INCONCLUSIVE" in vs:
            v = "INCONCLUSIVE"
        elif all(q == "PASS" for q in vs):
            v = "PASS"
        elif x == "PROD" and all(q in ("PASS", "NO-DATA") for q in vs):
            # (not `sane`: PROD has no l1a lines, so it is always PASS)
            v = "PASS (PROD: ident / conc only)" if any(q == "PASS" for q in vs[:-1]) else "NO-DATA"
        else:
            v = "INCOMPLETE"
        ID[x] = v
        L.append(f"==> identity {x} vs {base}: {'; '.join(f'{p[1]} {p[0]}' for p in parts)}; l1a lines cut-and-kept "
                 f"{len(e['bad'])} {sane}; INFO: conc all levels {info[0][1]} {info[0][0]}, {'; '.join(f'{p[1]} {p[0]}' for p in info[1:])} => {v}")
    L.append("")
    # decision
    L += ["## Decision", "",
          f"rule: identity PASS; the lever's path ran (ckpt_cancel=1, cut > 0 lines; DEFER: ckpt_cancel=0); cancel_wait_ms "
          f"p50 at every size >= {BIG // 1000}K down >= 50 % vs {base}" + (f" and {rep}" if rep else "") +
          "; worst stream gap p90 (sizes >= 64K pooled) below " + (f"{base} and {rep}" if rep else base) +
          f"; every load metric within the band or better; run VALID; at every size >= {BIG // 1000}K in the arm and every "
          f"reference >= {MIN_N} valid switches with a switch cancel line and valid / switches >= {MIN_VALID:.0%}, and for "
          f"CANCEL / BOTH >= {MIN_N} and >= {MIN_PROOF:.0%} of the valid switches path-proven (a cancel line with cut > 0 "
          "in the switch's own window) (else INCONCLUSIVE).  A planned reference that did not run (e.g. "
          f"{base}2 after an abort) or a missing mandatory metric (cancel_wait p50, worst gap p90, a load value or its "
          f"drift band) -> INCONCLUSIVE; a {base}/{rep or base + '2'} drift band above {max_band * 100:g} % in any decision metric "
          "(cancel_wait p50 per size >= 64K, worst gap p90, a load metric) -> INCONCLUSIVE (reference too noisy).  "
          "A valid switch: B delivered a text delta and A still streamed at B's first text.  DEFER does not target cancel_wait: its line is INFO.  BOTH beats CANCEL only if both ran, BOTH "
          f"is a candidate and its worst gap p90 (>= 64K pooled) is lower than CANCEL's by more than the {base}/"
          f"{rep or base + '2'} band |p90 {rep or base + '2'} - p90 {base}| (no repeat arm: no claim).  The pause "
          "continuation and the age classes are INFO (not part of the rule).", ""]
    refs = [r for r in (base, rep) if r and r in arms]
    # mandatory references of the planned comparison that are missing (not run): INCONCLUSIVE, never a candidate
    # against the rest
    miss_ref = [r for r in (base, rep) if r and r not in arms]
    GX, VD = {}, {}
    REQ = {int(s) for s in (sizes_req or []) if str(s).strip()}   # the sizes asked for (--sizes and switch.json args)
    for x in arms:
        try:
            REQ |= {int(s) for s in str(((sw_sizes(d, x)[1] or {}).get("args") or {}).get("sizes") or "").split(",") if s.strip()}
        except ValueError:
            pass

    def gp90(y, key="gap", q=90):
        return pct([g for k in sizes if k >= BIG for g in (ST.get((y, k)) or {}).get(key, [])], q)
    # drift band cap (owner decision): the raw |<base>2 / <base> - 1| of every decision metric (cancel_wait p50 per size
    # >= 64K, worst gap p90 >= 64K pooled, each load metric); one above max_band -> the reference is too noisy to rate a
    # lever against: INCONCLUSIVE
    noisy, nb = [], []
    if rep_run and base in arms:
        bigs = sorted({k for k in sizes if k >= BIG} | {k for k in REQ if k >= BIG})
        dm = [(f"cancel_wait p50 {k // 1000}K", pct((ST.get((base, k)) or {}).get("sw", []), 50),
               pct((ST.get((rep_run, k)) or {}).get("sw", []), 50)) for k in bigs]
        dm.append(("worst gap p90 >=64K", pct([g for k in bigs for g in (ST.get((base, k)) or {}).get("gap", [])], 90),
                   pct([g for k in bigs for g in (ST.get((rep_run, k)) or {}).get("gap", [])], 90)))
        dm += [(nm, M[base][i][1], M[rep_run][i][1]) for i, nm in enumerate(names)]
        for nm, b0, b2 in dm:
            if b0 and b2 is not None and b2 > 0:
                raw = abs(b2 / b0 - 1)
                nb.append((raw, nm))
                if raw > max_band:
                    noisy.append(f"{nm} {raw * 100:.1f} %")
        top = max(nb) if nb else None
        L.append(f"==> drift band {rep_run}/{base}: max {f(top[0] * 100 if top else None)} % ({top[1] if top else '-'}) "
                 f"of cap {max_band * 100:g} %; " + (f"above the cap: {', '.join(noisy)} -> reference too noisy, every lever "
                                                     f"INCONCLUSIVE" if noisy else "every decision metric within the cap")
                 + (" WARN" if noisy else " INFO"))
    for x in arms:
        if x in (base, rep, "PROD"):
            continue
        why, miss = [], [f"reference {r} planned but not run" for r in miss_ref]
        if noisy:
            miss.append(f"reference too noisy: {base}/{rep_run} band above {max_band * 100:g} % in {', '.join(noisy)}")
        if ID.get(x) != "PASS":
            why.append(f"identity {ID.get(x)}")
        if not V[x].startswith("VALID"):
            why.append(f"run {V[x]}")
        for r in refs:                               # an invalid / skipped reference says nothing about the lever
            if not V[r].startswith("VALID"):
                miss.append(f"reference {r} run {V[r]}")
        e = E[x]
        inc, pf = [], []
        if x in ("CANCEL", "BOTH"):
            if 1 not in e["cc"] or 0 in e["cc"] or not any(q["cut"] for q in e["cancel"]):
                why.append(f"CANCEL path not shown (ckpt_cancel {e['cc'] or '-'}, cut lines {sum(1 for q in e['cancel'] if q['cut'])})")
            # per size: the switches themselves must show the checkpoint cancel (cut > 0 in their switch window); one
            # cut line elsewhere (warm-up, another size) or an old K/V cancel line does not prove the mechanism there
            for k in sorted({k for k in sizes if k >= BIG} | {k for k in REQ if k >= BIG}):
                sx = ST.get((x, k)) or {"valid": 0, "proof": 0}
                need = max(MIN_N, -(-int(MIN_PROOF * 100) * sx["valid"] // 100))
                pf.append(f"{k // 1000}K {sx['proof']}/{sx['valid']}")
                if sx["proof"] < need:
                    inc.append(f"{k // 1000}K {x}: path proven in {sx['proof']}/{sx['valid']} valid switches (need {need}: "
                               f">= {MIN_N} and >= {MIN_PROOF:.0%}; mechanism not shown at this size)")
        elif 1 in e["cc"] or any(q["cut"] for q in e["cancel"]):
            why.append(f"ckpt_cancel {e['cc']} / cut lines in an arm without STRATA_PARK_CKPT_CANCEL")
        for r in refs:
            if 1 in E[r]["cc"] or any(q["cut"] for q in E[r]["cancel"]):
                why.append(f"reference {r} shows ckpt_cancel=1 / cut lines")
        # (the sizes >= 64K the switch scenario was asked for count too: a size the deadline cut in every arm is
        # INCONCLUSIVE, not silently left out of the rule)
        big = sorted({k for k in sizes if k >= BIG} | {k for k in REQ if k >= BIG})
        drops, ns = [], []
        if not big:
            why.append("no switch size >= 64K measured")
        for k in big:                                # sample size: n valid switches with a switch cancel line, valid share
            for y in [x] + refs:
                sy = ST.get((y, k)) or {"n": 0, "valid": 0, "sw": []}
                ns.append(f"{k // 1000}K {y} {len(sy['sw'])}/{sy['valid']}/{sy['n']}")
                if len(sy["sw"]) < MIN_N:
                    inc.append(f"{k // 1000}K {y}: {len(sy['sw'])} valid switches with a switch cancel line (< {MIN_N})")
                ng = sum(1 for g in sy.get("gap") or [] if g is not None)
                if ng < MIN_N:                       # the worst gap p90 needs its own sample, not the cancel lines'
                    inc.append(f"{k // 1000}K {y}: {ng} valid switches with a worst gap (< {MIN_N})")
                if sy["n"] and sy["valid"] / sy["n"] < MIN_VALID:
                    inc.append(f"{k // 1000}K {y}: valid {sy['valid']}/{sy['n']} (< {MIN_VALID:.0%})")
        for k in big:
            sx = ST.get((x, k))
            px = pct(sx["sw"], 50) if sx else None
            for r in refs:
                sr = ST.get((r, k))
                pr = pct(sr["sw"], 50) if sr else None
                if px is None or pr is None or pr <= 0:
                    miss.append(f"{k // 1000}K: no cancel_wait p50 ({x} {f(px)}, {r} {f(pr)})")
                    continue
                q = 1 - px / pr
                drops.append(f"{k // 1000}K {f(px)} vs {r} {f(pr)} ms ({q * 100:.0f} % drop)")
                if q < 0.5:
                    why.append(f"{k // 1000}K cancel_wait p50 drop {q * 100:.0f} % vs {r} (< 50 %)")
        gx = gp90(x)
        GX[x] = gx
        gaps = []
        for r in refs:
            gr = pct([g for k in big for g in (ST.get((r, k)) or {}).get("gap", [])], 90)
            gaps.append(f"{r} {f(gr, 3)}")
            if gx is None or gr is None:
                miss.append(f"worst gap p90 missing ({x} {f(gx, 3)} s, {r} {f(gr, 3)} s)")
            elif not gx < gr:
                why.append(f"worst gap p90 {f(gx, 3)} s not below {r} {f(gr, 3)} s")
        lw = []
        for i, nm in enumerate(names):
            v, b, hi = M[x][i][1], M[base][i][1] if base in M else None, M[x][i][2]
            if not okv(v) or not okv(b):
                miss.append(f"load {nm}: no valid data ({x} {f(v, 2)}, {base} {f(b, 2)}; finite and > 0 needed)")
                continue
            q = v / b
            if band[i] is None and rep and rep not in miss_ref:
                # the planned three-way comparison needs the drift band: no substitute rule
                miss.append(f"load {nm}: no {rep} value (no drift band)")
                continue
            if band[i] is None:
                mb = BAND_MIN.get(nm, min_band)
                if (q < 1 - mb) if hi else (q > 1 + mb):
                    lw.append(f"{nm} {q:.3f}")
            elif abs(q - 1) > band[i] and (q > 1) != hi:
                lw.append(f"{nm} {q:.3f} (band {band[i]:.3f})")
        if lw:
            why.append("load worse than the band: " + ", ".join(lw))
        if miss:
            verdict = "INCONCLUSIVE (missing: " + "; ".join(miss + inc)[:600] + (("; also: " + "; ".join(why))[:400] if why else "") + ")"
        elif not why and inc:
            verdict = "INCONCLUSIVE (" + "; ".join(inc)[:600] + ")"
        elif why:
            verdict = "not a candidate (" + "; ".join(why + inc)[:900] + ")"
        else:
            verdict = "DEPLOY CANDIDATE"
        VD[x] = verdict
        bref = [f"{r} {f(gp90(r, 'block', 50))}/{f(gp90(r, 'block'))}" for r in refs]
        if x == "DEFER":
            verdict = "INFO (DEFER: " + verdict + ")"
        L.append(f"==> decide {x}: cancel_wait p50 {'; '.join(drops) or '-'}; worst gap p90 (>=64K) {f(gx, 3)} s vs "
                 f"{', '.join(gaps) or '-'}; blocking waits p50/p90 (>=64K) {f(gp90(x, 'block', 50))}/{f(gp90(x, 'block'))} ms vs "
                 f"{', '.join(bref) or '-'}; "
                 f"n (switch cancel lines / valid / switches) {', '.join(ns) or '-'}"
                 + (f"; path-proven switches (cut > 0 in the window / valid) {', '.join(pf)}" if pf else "") + f"; {verdict}")
    if "BOTH" in VD and "CANCEL" in VD:
        gb, gc = GX.get("BOTH"), GX.get("CANCEL")
        g0, g2 = (gp90(base) if base in arms else None), (gp90(rep_run) if rep_run else None)
        band = abs(g2 - g0) if g0 is not None and g2 is not None else None
        if band is None or gb is None or gc is None:
            bv = f"no claim (gap p90 BOTH {f(gb, 3)} / CANCEL {f(gc, 3)} s, band {f(band, 3)}: a repeat arm and both gaps needed)"
        elif VD["BOTH"] == "DEPLOY CANDIDATE" and gc - gb > band:
            bv = "BOTH beats CANCEL"
        else:
            why = [] if VD["BOTH"] == "DEPLOY CANDIDATE" else ["BOTH is not a candidate"]
            if not gc - gb > band:
                why.append(f"gap p90 lower by {f((gc - gb) * 1000, 1)} ms, not more than the band")
            bv = "BOTH does not beat CANCEL (" + "; ".join(why) + ")"
        L.append(f"==> decide BOTH vs CANCEL: worst gap p90 (>=64K) BOTH {f(gb, 3)} s, CANCEL {f(gc, 3)} s, band "
                 f"|{rep} - {base}| {f(band, 3)} s; {bv}")
    L.append("")
    out("\n".join(L))
    return 0


# --------------------------------------------------------------------------------------------------------- self-test
def self_test():
    ok = True

    def chk(c, msg):
        nonlocal ok
        print(f"  {'PASS' if c else 'FAIL'}: {msg}")
        ok = ok and c
    tag = "t"
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        arms = ["BASE", "CANCEL", "DEFER", "BOTH", "BASE2"]
        sweep, mt = [], []
        for ai, x in enumerate(arms):
            (d / x).mkdir()
            (d / f"rc_arm_{x}").write_text("0\n")
            (d / f"arm_{x}.txt").write_text(f"==> {x}: test server loaded INFO\n")
            json.dump({"exe_name": "strata-212q50-l1a-c8548c2d", "changes": {"CANCEL": "STRATA_PARK_CKPT_CANCEL=1"}.get(x, "none")},
                      open(d / x / "arm.json", "w"))
            cc = 1 if x in ("CANCEL", "BOTH") else 0
            lines = ["strata: engine started: x"]
            reps = {}
            for k in (64000, 128000, 32000):
                rr = []
                for i in range(20):
                    w = (300 + i if not cc else 25 + i) if k >= 64000 else (120 + i if not cc else 20 + i)
                    cut = 3 if cc else 0
                    lines.append(f"strata serve: conversation cache: capture stopped; cancel_wait_ms={w:.2f} age_ms=20.0 capture_ms={w - 5:.1f} "
                                 f"complete=0 retain=0 cut={cut}/4 ckpt_cancel={cc}")
                    lines.append("strata serve: conversation cache: capture stopped; cancel_wait_ms=0.50 capture_ms=200.0 "
                                 f"complete=1 retain=1 cut=0/4 ckpt_cancel={cc}")
                    lines.append(f"strata serve: slot chain: settle_wait_ms={10 + i:.2f} slot=3")
                    rr.append({"conv": i % 2, "rep": i, "valid": i != 7, "switch_cancel_wait_ms": float(w),
                               "worst_gap_s": (w + (50 if x == "BASE2" else 40)) / 1000, "b_ttft_s": (w + 90) / 1000,
                               "a_gap_med_pre_s": 0.007, "a_ckpts": 12, "a_t_rel_b": [-0.5, 0.0, (w + 400) / 1000],
                               "a": {"sha": f"a{k}{i}"}, "b": {"sha": f"b{k}{i}"},
                               "lines": [{"kind": "cancel", "cancel_wait_ms": float(w), "capture_ms": w - 5.0, "complete": 0,
                                          "retain": 0, "cut": cut, "stages": 4, "ckpt_cancel": cc, "phase": "switch", "age_ms": 20.0},
                                         {"kind": "settle", "settle_wait_ms": 4.0, "slot": 3, "phase": "switch"},
                                         {"kind": "cancel", "cancel_wait_ms": 0.5, "capture_ms": 200.0, "complete": 1, "retain": 1,
                                          "cut": 0, "stages": 4, "ckpt_cancel": cc, "phase": "pre"},
                                         {"kind": "settle", "settle_wait_ms": 10.0 + i, "slot": 3, "phase": "post"}]})
                fu = {f"fu{k // 1000}k-c{c}": {"sha": f"fu{k}{c}" + ("X" if x == "BOTH" and c == 1 and k == 128000 else "")} for c in (0, 1)}
                ct = {f"cont{k // 1000}k-c{c}": {"sha": f"ct{k}{c}"} for c in (0, 1)}
                reps[str(k)] = {"reps": rr, "followups": fu, "conts": ct}
                if k == 64000:                                   # the pause continuation: 3 x 0.2 s, 3 x 1.0 s
                    pc = []
                    for j in range(3):
                        for pz, age in ((0.2, 200.0), (1.0, 1100.0)):
                            cw = (40.0 if cc else 150.0) if pz == 0.2 else 0.5
                            if x == "DEFER":                     # DEFER: T2 missed from_live (due parks)
                                pc.append({"pause_s": pz, "valid": True, "take": "due", "from_live": False, "take_age_ms": None,
                                           "take_block_ms": 9.0, "t2_ttft_s": 0.5})
                                continue
                            lines.append(f"strata serve: conversation cache: capture stopped; cancel_wait_ms={cw:.2f} age_ms={age} "
                                         f"capture_ms=400.0 complete={int(pz == 1.0)} retain={int(pz == 1.0)} cut=0/4 ckpt_cancel={cc}")
                            pc.append({"pause_s": pz, "valid": True, "take": "!due", "from_live": True, "take_age_ms": age,
                                       "take_cancel_wait_ms": cw, "take_complete": int(pz == 1.0), "take_block_ms": cw,
                                       "t2_ttft_s": 0.3 + cw / 1000})
                    reps[str(k)]["pause"] = pc
            if x == "DEFER":                                     # DEFER: no drop at all
                pass
            (d / x / "engine.log").write_text("\n".join(lines) + "\n")
            json.dump({"sizes": reps}, open(d / x / "switch.json", "w"))
            q = {f"q{i}-seq": {"sha": f"s{i}"} for i in range(8)}
            q.update({f"q{i}": {"sha": f"c{i}" + (ai if False else "")} for i in range(8)})
            json.dump({"replies": q}, open(d / x / "ident.json", "w"))
            if x != "BASE":
                (d / x / "conc-ident-c1.txt").write_text(f"{tag}-BASE-conc vs {tag}-{x}-conc: 2 common uids - identical 2, different 0\n")
                (d / x / "conc-ident-c1.rc").write_text("0\n")
                (d / x / "conc-ident.txt").write_text(f"{tag}-BASE-conc vs {tag}-{x}-conc: 54 common uids - identical 54, different 0\n")
                (d / x / "conc-ident.rc").write_text("0\n")
            lim = 380 if x != "DEFER" else 370                    # DEFER: another power limit -> INVALID
            (d / x / "power.csv").write_text("".join(f"1,{ph},{g},{lim},200,60,1800,20000,4000,90,0x0000000000000004\n"
                                                     for ph in ("ident", "switch") for g in range(4)))
            fac = {"BASE": 1.0, "CANCEL": 1.005, "DEFER": 1.0, "BOTH": 1.0, "BASE2": 0.99}[x]
            for u in LEVELS:
                sweep.append({"label": f"{tag}-{x}-conc", "users": u, "agg_out_tps": 100.0 * u * fac, "ttft_p95": 0.3 / fac,
                              "ttft_p50": 0.2 / fac, "dec_tps_p50": 150.0 * fac})
            mt.append({"label": f"{tag}-{x}-mt", "wall_s": 97.0 / fac, "follow_ttft_p50": 2.7 / fac, "agg_out_tps": 151.0 * fac,
                       "reply_fields": ["uid", "turn", "gen", "sha256"], "replies": [[0, 1, 400, "m01"], [0, 2, 300, "m02"]]})
        open(d / "sweep.jsonl", "w").write("".join(json.dumps(r) + "\n" for r in sweep))
        open(d / "multiturn.jsonl", "w").write("".join(json.dumps(r) + "\n" for r in mt))
        buf = []
        summary(d, arms, "BASE", tag, out=buf.append)
        txt = "\n".join(buf)
        dl = {ln.split()[2].rstrip(":"): ln for ln in txt.splitlines() if ln.startswith("==> decide") and " vs CANCEL" not in ln}
        idl = {ln.split()[2]: ln for ln in txt.splitlines() if ln.startswith("==> identity ") and "self-check" not in ln}
        vl = {ln.split()[2].rstrip(":"): ln for ln in txt.splitlines() if ln.startswith("==> validity")}
        chk("DEPLOY CANDIDATE" in dl.get("CANCEL", ""), "CANCEL (-90 % cancel_wait, same replies, load in band) -> DEPLOY CANDIDATE")
        chk("identity FAIL" in dl.get("BOTH", "") and "=> FAIL" in idl.get("BOTH", ""), "BOTH (one follow-up differs) -> identity FAIL")
        chk("INFO (DEFER: not a candidate" in dl.get("DEFER", "") and "drop" in dl.get("DEFER", ""), "DEFER (no drop) -> not a candidate (INFO)")
        chk("INVALID" in vl.get("DEFER", "") and "power limit" in vl.get("DEFER", ""), "DEFER at 370 W vs 380 W -> INVALID")
        chk(vl.get("BASE", "").endswith("VALID"), "BASE VALID")
        chk("| 128K | CANCEL | 20 / 19 |" in txt, "switch table row (20 switches, 19 valid)")
        chk(re.search(r"\| CANCEL \| 126 \| [^|]+\| 1 \| 60 \| 0 \|", txt) is not None, "engine log totals: 126 cancel lines, ckpt_cancel 1, 60 cut, 0 cut-and-kept")
        # age classes: switch lines < 50, pause 100-450 / > 600 (none in DEFER: its T2s missed from_live)
        chk("==> age classes CANCEL: hit <50 100-450 >600;" in txt and "==> age classes DEFER: hit <50;" in txt,
            "age class hits per arm (CANCEL <50 100-450 >600, DEFER <50)")
        chk(re.search(r"==> age class 100-450 ms CANCEL vs BASE: cancel_wait ms p50/p90 40.0/40.0 \(n 3\) vs 150.0/150.0", txt)
            is not None and "==> age class 100-450 ms DEFER vs BASE: not hit in both (n 0 / 3" in txt
            and "==> age class 50-100 ms CANCEL vs BASE: not hit in both" in txt,
            "class comparisons only for classes hit in both arms")
        chk("| CANCEL | pause T2 takes | 0 | 0 | 3 | 0 | 3 | 0 | 100-450 >600 |" in txt, "age histogram by source (pause T2 takes)")
        chk("==> pause 64K 0.2 s CANCEL vs BASE (class 100-450 hit in both; its !due pairs only, n 3 / 3): T2 TTFT p50 0.340 vs 0.450 s, blocking waits p50 40.0 vs 150.0 ms" in txt
            and "==> pause 64K 0.2 s DEFER vs BASE: no common !due class" in txt, "pause cells compared only on a common hit class")
        chk("| 64K | CANCEL | 20 / 19 |" in txt and re.search(r"\| 64K \| CANCEL \| 20 / 19 \| 19 \|([^|]*\|){8} 39\.0/46\.2 \(n 19\) \|", txt) is not None,
            "switch table: blocking waits (cancel + settle) per switch next to the worst gap")
        chk("blocking waits p50/p90 (>=64K)" in dl.get("CANCEL", ""), "decide line reports blocking waits")
        bl = [ln for ln in txt.splitlines() if ln.startswith("==> decide BOTH vs CANCEL")]
        chk(len(bl) == 1 and "BOTH does not beat CANCEL (BOTH is not a candidate" in bl[0] and "band |BASE2 - BASE| 0.010 s" in bl[0],
            f"BOTH vs CANCEL: BOTH not a candidate -> does not beat ({bl})")
        chk("n (switch cancel lines / valid / switches) 64K CANCEL 19/19/20" in dl.get("CANCEL", ""), "decide line prints n")
        chk(any(ln.startswith("==> identity self-check BASE2") and "continuations: 6/6 identical PASS" in ln
                for ln in txt.splitlines()), "continuations compared (self-check)")
        chk("BASE had none" not in txt and "retain=1 cancel lines per arm: BASE 63" in txt, "retain note")
        # too few switches at 128K in CANCEL: INCONCLUSIVE, not a candidate / candidate
        sp = d / "CANCEL" / "switch.json"
        keep = sp.read_text()
        j = json.loads(keep)
        j["sizes"]["128000"]["reps"] = j["sizes"]["128000"]["reps"][:9]
        sp.write_text(json.dumps(j))
        buf = []
        summary(d, arms, "BASE", tag, out=buf.append)
        t3 = "\n".join(buf)
        chk(any(ln.startswith("==> decide CANCEL") and "INCONCLUSIVE (" in ln and "128K CANCEL: 8 valid switches" in ln for ln in t3.splitlines()),
            "CANCEL with 8 valid switches at 128K -> INCONCLUSIVE")
        # 160K asked for (switch.json args) but measured in no arm (the deadline cut it everywhere): INCONCLUSIVE
        j = json.loads(keep)
        j["args"] = {"sizes": "64000,128000,160000,32000"}
        sp.write_text(json.dumps(j))
        buf = []
        summary(d, arms, "BASE", tag, out=buf.append)
        chk(any(ln.startswith("==> decide CANCEL") and "DEPLOY CANDIDATE" not in ln and "160K: no cancel_wait p50" in ln
                and "160K CANCEL: 0 valid switches" in ln for ln in buf[0].splitlines()),
            "a size >= 64K asked for but measured in no arm -> no candidate (160K named)")
        sp.write_text(keep)
        # BOTH: identity fixed and its worst gaps 50 ms below CANCEL's (band 10 ms) -> beats; 5 ms below -> does not
        bp = d / "BOTH" / "switch.json"
        bkeep = bp.read_text()
        for dg, want in ((0.05, "BOTH beats CANCEL"), (0.005, "BOTH does not beat CANCEL (gap p90 lower by 5.0 ms, not more than the band)")):
            j = json.loads(bkeep)
            for sk in j["sizes"].values():
                sk["followups"] = {q: {"sha": v["sha"].rstrip("X")} for q, v in sk["followups"].items()}
                for r in sk["reps"]:
                    r["worst_gap_s"] = round(r["worst_gap_s"] - dg, 4)
            bp.write_text(json.dumps(j))
            buf = []
            summary(d, arms, "BASE", tag, out=buf.append)
            bl = [ln for ln in buf[0].splitlines() if ln.startswith("==> decide BOTH vs CANCEL")]
            chk(len(bl) == 1 and bl[0].endswith(want), f"BOTH vs CANCEL with BOTH {dg * 1000:.0f} ms lower -> {want} ({bl})")
        bp.write_text(bkeep)
        # (1) the window aborted after CANCEL: BASE2 planned, not run -> INCONCLUSIVE, never a candidate vs BASE alone
        buf = []
        summary(d, ["BASE", "CANCEL"], "BASE", tag, out=buf.append, planned=arms)
        t4 = buf[0]
        dc = [ln for ln in t4.splitlines() if ln.startswith("==> decide CANCEL")]
        chk(len(dc) == 1 and "DEPLOY CANDIDATE" not in dc[0] and "INCONCLUSIVE (missing: reference BASE2 planned but not run" in dc[0]
            and "==> validity BASE2: NOT RUN (planned" in t4, f"abort after CANCEL (BASE2 planned, not run) -> INCONCLUSIVE ({dc})")
        buf = []
        summary(d, ["BASE", "CANCEL"], "BASE", tag, out=buf.append)
        chk(any(ln.startswith("==> decide CANCEL") and "DEPLOY CANDIDATE" in ln for ln in buf[0].splitlines()),
            "BASE + CANCEL planned and run (no repeat planned): the substitute band rule stays allowed")
        # (1) BASE2 ran but one of its load metrics is missing: no substitute rule -> INCONCLUSIVE
        swp = d / "sweep.jsonl"
        skeep = swp.read_text()
        swp.write_text("".join(ln + "\n" for ln in skeep.splitlines() if not ('"t-BASE2-conc"' in ln and '"users": 12' in ln)))
        buf = []
        summary(d, arms, "BASE", tag, out=buf.append)
        dc = [ln for ln in buf[0].splitlines() if ln.startswith("==> decide CANCEL")]
        chk(len(dc) == 1 and "INCONCLUSIVE (missing: " in dc[0] and "load conc agg tok/s @12: no BASE2 value" in dc[0],
            f"BASE2 without its conc @12 values -> INCONCLUSIVE ({dc})")
        swp.write_text(skeep)
        # (2) path proof per size: 128K switches without cut > 0 in their window (old K/V cancel lines), cut lines
        # elsewhere in the arm -> that size INCONCLUSIVE for the mechanism; the gap stats stay over all valid switches
        j = json.loads(keep)
        for i, r in enumerate(j["sizes"]["128000"]["reps"]):
            if i % 2:
                for ln in r["lines"]:
                    if ln["phase"] == "switch" and ln["kind"] == "cancel":
                        ln["cut"] = 0
        sp.write_text(json.dumps(j))
        buf = []
        summary(d, arms, "BASE", tag, out=buf.append)
        dc = [ln for ln in buf[0].splitlines() if ln.startswith("==> decide CANCEL")]
        chk(len(dc) == 1 and dc[0].endswith(")") and "; INCONCLUSIVE (128K CANCEL: path proven in 10/19 valid switches (need 16" in dc[0]
            and "path-proven switches (cut > 0 in the window / valid) 64K 19/19, 128K 10/19" in dc[0]
            and "| 128K | CANCEL | 20 / 19 | 10 |" in buf[0] and re.search(r"\| 128K \| CANCEL \| 20 / 19 \| 10 \|([^|]*\|){7} [\d.]+/[\d.]+ \(n 19\) \|", buf[0]),
            f"128K with 10/19 path-proven switches -> INCONCLUSIVE at 128K, gaps over all 19 ({dc})")
        sp.write_text(keep)
        # (3) pause: due / other-class T2 pairs stay out of the class row, the overall median is printed apart
        pj = json.loads(keep)
        pj["sizes"]["64000"]["pause"] += [{"pause_s": 0.2, "valid": True, "take": "due", "from_live": False, "take_age_ms": None,
                                           "take_block_ms": 900.0, "t2_ttft_s": 5.0} for _ in range(4)]
        pj["sizes"]["64000"]["pause"] += [{"pause_s": 0.2, "valid": True, "take": "!due", "from_live": True, "take_age_ms": 30.0,
                                           "take_cancel_wait_ms": 1.0, "take_block_ms": 800.0, "t2_ttft_s": 4.0}]
        sp.write_text(json.dumps(pj))
        buf = []
        summary(d, arms, "BASE", tag, out=buf.append)
        chk("==> pause 64K 0.2 s CANCEL vs BASE (class 100-450 hit in both; its !due pairs only, n 3 / 3): T2 TTFT p50 0.340 vs 0.450 s, "
            "blocking waits p50 40.0 vs 150.0 ms" in buf[0]
            and "==> pause 64K 0.2 s CANCEL vs BASE overall (every valid T2, any take, n 8 / 3): T2 TTFT p50 4.500 vs 0.450 s, blocking waits p50 850.0 vs 150.0 ms" in buf[0],
            "pause class row over its !due pairs only (due / <50 pairs excluded), overall median apart")
        sp.write_text(keep)
        # adversarial: an errored BASE2 load value (0) is no 100 % drift band; CANCEL -40 % there -> not a candidate
        swp.write_text("".join(json.dumps(dict(r, agg_out_tps=0.0) if r["label"] == "t-BASE2-conc" and r["users"] == 12 else
                                          dict(r, agg_out_tps=r["agg_out_tps"] * 0.6) if r["label"] == "t-CANCEL-conc" and r["users"] == 12
                                          else r) + "\n" for r in map(json.loads, skeep.splitlines())))
        buf = []
        summary(d, arms, "BASE", tag, out=buf.append)
        dc = [ln for ln in buf[0].splitlines() if ln.startswith("==> decide CANCEL")]
        chk(len(dc) == 1 and "DEPLOY CANDIDATE" not in dc[0] and "load conc agg tok/s @12: no BASE2 value" in dc[0],
            f"BASE2 agg @12 = 0 (errored) -> no band, INCONCLUSIVE ({dc})")
        swp.write_text(skeep)
        # adversarial: a reference that ran but is not VALID -> INCONCLUSIVE (not 'not a candidate', not a candidate vs BASE)
        (d / "rc_arm_BASE2").write_text("1\n")
        buf = []
        summary(d, arms, "BASE", tag, out=buf.append)
        dc = [ln for ln in buf[0].splitlines() if ln.startswith("==> decide CANCEL")]
        chk(len(dc) == 1 and "INCONCLUSIVE (missing: reference BASE2 run INVALID (rc 1)" in dc[0],
            f"BASE2 rc 1 -> INCONCLUSIVE ({dc})")
        (d / "rc_arm_BASE2").write_text("0\n")
        # adversarial: worst gaps on only 3 switches per size (cancel lines on all) -> INCONCLUSIVE
        j = json.loads(keep)
        for sk in j["sizes"].values():
            for r in sk["reps"]:
                if r["rep"] > 2:
                    r["worst_gap_s"] = None
        sp.write_text(json.dumps(j))
        buf = []
        summary(d, arms, "BASE", tag, out=buf.append)
        dc = [ln for ln in buf[0].splitlines() if ln.startswith("==> decide CANCEL")]
        chk(len(dc) == 1 and "INCONCLUSIVE (" in dc[0] and "64K CANCEL: 3 valid switches with a worst gap (< 12)" in dc[0],
            f"worst gap on 3 switches per size -> INCONCLUSIVE ({dc})")
        sp.write_text(keep)
        # adversarial: 128K missing in every arm's switch.json, no args there; --sizes names it -> INCONCLUSIVE
        sk_all = {x: (d / x / "switch.json").read_text() for x in arms}
        for x in arms:
            j = json.loads(sk_all[x])
            j["sizes"].pop("128000")
            (d / x / "switch.json").write_text(json.dumps(j))
        buf = []
        summary(d, arms, "BASE", tag, out=buf.append, sizes_req=["64000", "128000", "32000"])
        dc = [ln for ln in buf[0].splitlines() if ln.startswith("==> decide CANCEL")]
        chk(len(dc) == 1 and "DEPLOY CANDIDATE" not in dc[0] and "128K: no cancel_wait p50" in dc[0],
            f"128K asked for (--sizes), measured in no arm, no args -> no candidate ({dc})")
        for x in arms:
            (d / x / "switch.json").write_text(sk_all[x])
        # (#23057) a switch whose B gave no text delta or whose A ended before B's first text is not valid, even when an
        # older bench flagged it valid: 128K CANCEL with 9 B's without text (reps 0-8) and rep 19 A ended -> 10 valid
        j = json.loads(keep)
        for r in j["sizes"]["128000"]["reps"]:
            if r["rep"] <= 8:
                r["b_ttft_s"] = None
            if r["rep"] == 19:
                r["a_t_rel_b"] = [-0.5, 0.0, r["b_ttft_s"] - 0.01]
        sp.write_text(json.dumps(j))
        buf = []
        summary(d, arms, "BASE", tag, out=buf.append)
        dc = [ln for ln in buf[0].splitlines() if ln.startswith("==> decide CANCEL")]
        chk("| 128K | CANCEL | 20 / 10 |" in buf[0] and len(dc) == 1 and "DEPLOY CANDIDATE" not in dc[0]
            and "128K CANCEL: 10 valid switches with a switch cancel line (< 12)" in dc[0],
            f"B without a text delta / A ended before B's first text -> not valid (20 / 10), INCONCLUSIVE ({dc})")
        chk(sw_valid({"valid": True, "b_ttft_s": 0.3, "a_t_rel_b": [0.1, 0.5]})
            and not sw_valid({"valid": True, "b_ttft_s": None, "a_t_rel_b": [0.1, 0.5]})
            and not sw_valid({"valid": True, "b_ttft_s": 0.3, "a_t_rel_b": [0.1, 0.2]})
            and not sw_valid({"valid": True, "b_ttft_s": 0.3, "a_t_rel_b": [0.1, 0.5], "b_delta": False})
            and not sw_valid({"valid": False, "b_ttft_s": 0.3, "a_t_rel_b": [0.1, 0.5]}), "sw_valid cases")
        sp.write_text(keep)
        # (#23058) BASE gate: synthetic BASE (128K cancel_wait p50 310 ms, 19 valid switches with a switch cancel line per
        # size, age 20 ms) passes; CANCEL's data (35 ms) fails; a too old switch age, a missing size, thresholds, no data
        ok_, why_, info_ = base_gate(d / "BASE")
        chk(ok_ and not why_ and "128K cancel_wait p50 310.0 ms" in info_, f"BASE gate passes synthetic BASE ({info_})")
        ok_, why_, _ = base_gate(d / "CANCEL")
        chk(not ok_ and why_ == ["128K switch-window cancel_wait p50 35.0 ms < 100 ms"], f"BASE gate fails at 35 ms ({why_})")
        g = d / "gate"
        g.mkdir()
        bj = json.loads((d / "BASE" / "switch.json").read_text())
        for sk in bj["sizes"].values():
            for r in sk["reps"]:
                for ln in r["lines"]:
                    if ln["kind"] == "cancel" and ln["phase"] == "switch":
                        ln["age_ms"] = 80.0
        bj["args"] = {"sizes": "64000,128000,160000,32000"}
        (g / "switch.json").write_text(json.dumps(bj))
        ok_, why_, _ = base_gate(g)
        chk(not ok_ and "switch-window age_ms p50 80.0 ms >= 50 ms (not the switch's < 50 ms class)" in why_
            and "160K: 0 valid switches with a switch-window cancel line (< 12)" in why_ and len(why_) == 2,
            f"BASE gate fails on age 80 ms and on 160K asked for but not measured ({why_})")
        ok_, why_, _ = base_gate(d / "BASE", cw_min_ms=400.0)
        ok2, _, _ = base_gate(d / "BASE", min_n=20)
        ok3, why3, _ = base_gate(g, age_max_ms=0, cw_size=64000)
        chk(not ok_ and not ok2 and not ok3 and why3 == ["160K: 0 valid switches with a switch-window cancel line (< 12)"],
            f"BASE gate thresholds tunable (cancel_wait min 400 / n 20 fail; age check off) ({why_}, {why3})")
        ok_, why_, _ = base_gate(d / "nope")
        chk(not ok_ and "no switch.json" in why_[0], "BASE gate fails without switch.json")
        # (owner) drift band cap: BASE2's mt wall 15 % off BASE -> reference too noisy -> INCONCLUSIVE; cap 20 % -> candidate
        chk("==> drift band BASE2/BASE: max " in txt and "every decision metric within the cap INFO" in txt,
            "drift band line within the cap (synthetic: ~3 %)")
        mtp = d / "multiturn.jsonl"
        mkeep = mtp.read_text()
        mtp.write_text("".join(json.dumps(dict(r, wall_s=r["wall_s"] * 1.15) if r["label"] == "t-BASE2-mt" else r) + "\n"
                               for r in map(json.loads, mkeep.splitlines())))
        buf = []
        summary(d, arms, "BASE", tag, out=buf.append)
        dc = [ln for ln in buf[0].splitlines() if ln.startswith("==> decide CANCEL")]
        chk(len(dc) == 1 and "INCONCLUSIVE (missing: reference too noisy: BASE/BASE2 band above 10 % in mt 16x3 wall s 1" in dc[0]
            and "-> reference too noisy, every lever INCONCLUSIVE WARN" in buf[0], f"BASE2 mt wall +15 % -> INCONCLUSIVE ({dc})")
        buf = []
        summary(d, arms, "BASE", tag, out=buf.append, max_band=0.2)
        chk(any(ln.startswith("==> decide CANCEL") and ln.endswith("DEPLOY CANDIDATE") for ln in buf[0].splitlines()),
            "the same with --max-band 0.2 -> DEPLOY CANDIDATE (cap tunable)")
        mtp.write_text(mkeep)
        j = json.loads((d / "BASE2" / "switch.json").read_text())
        b2keep = json.dumps(j)
        for sk in j["sizes"].values():
            for r in sk["reps"]:
                r["worst_gap_s"] = round(r["worst_gap_s"] * 1.2, 4)
        (d / "BASE2" / "switch.json").write_text(json.dumps(j))
        buf = []
        summary(d, arms, "BASE", tag, out=buf.append)
        dc = [ln for ln in buf[0].splitlines() if ln.startswith("==> decide CANCEL")]
        chk(len(dc) == 1 and "reference too noisy" in dc[0] and "worst gap p90 >=64K 2" in dc[0],
            f"BASE2 worst gaps +20 % -> INCONCLUSIVE ({dc})")
        (d / "BASE2" / "switch.json").write_text(b2keep)
        # PROD without any data: NO-DATA, not PASS (the l1a sanity rule is always PASS there)
        e2 = d / "empty"
        e2.mkdir()
        buf = []
        summary(e2, ["BASE", "PROD"], "BASE", tag, out=buf.append)
        chk(any(ln.startswith("==> identity PROD") and ln.endswith("=> NO-DATA") for ln in buf[0].splitlines()),
            "PROD with no replies -> identity NO-DATA")
        # a cut capture that was kept: identity FAIL through the sanity rule
        p = d / "CANCEL" / "engine.log"
        p.write_text(p.read_text() + "strata serve: conversation cache: capture stopped; cancel_wait_ms=3.00 capture_ms=2.0 "
                                     "complete=0 retain=1 cut=2/4 ckpt_cancel=1\n")
        buf = []
        summary(d, arms, "BASE", tag, out=buf.append)
        txt2 = "\n".join(buf)
        chk(any(ln.startswith("==> identity CANCEL") and "cut-and-kept 1 FAIL" in ln for ln in txt2.splitlines()),
            "a cut capture with retain=1 -> FAIL")
        if os.environ.get("L1A_SELFTEST_SHOW"):
            print(txt)
    print(f"==> l1a_summary self-test: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", choices=["summary"], default="summary")
    ap.add_argument("--dir", default="")
    ap.add_argument("--arms", default="BASE CANCEL DEFER BOTH BASE2")
    ap.add_argument("--planned", default="", help="the arms the window planned (default: --arms); a planned "
                    "<base>2 that did not run makes the decision INCONCLUSIVE")
    ap.add_argument("--sizes", default="", help="the switch sizes the window asked for (comma list, as SW_SIZES); a "
                    "size >= 64K measured in no arm stays in the rule (INCONCLUSIVE)")
    ap.add_argument("--base", default="BASE")
    ap.add_argument("--tag", default="")
    ap.add_argument("--min-band", type=float, default=0.02)
    ap.add_argument("--max-band", type=float, default=0.10, help="drift band cap: a decision metric whose "
                    "|<base>2 / <base> - 1| exceeds it makes every lever INCONCLUSIVE (reference too noisy)")
    ap.add_argument("--base-gate", default="", metavar="ARMDIR", help="the early abort check after BASE on ARMDIR/switch.json: "
                    "prints '==> BASE gate: PASS|FAIL ...', exit 0 pass / 1 fail")
    ap.add_argument("--gate-cw-size", type=int, default=GATE["cw_size"])
    ap.add_argument("--gate-cw-min-ms", type=float, default=GATE["cw_min_ms"])
    ap.add_argument("--gate-min-n", type=int, default=GATE["min_n"])
    ap.add_argument("--gate-age-max-ms", type=float, default=GATE["age_max_ms"], help="<= 0: no age check")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if not all(math.isfinite(v) for v in (a.gate_cw_min_ms, a.gate_age_max_ms, a.max_band)):
        ap.error("--gate-cw-min-ms / --gate-age-max-ms / --max-band must be finite (nan / inf would pass the BASE gate "
                 "or the drift band cap vacuously)")
    if a.base_gate:
        ok, why, info = base_gate(a.base_gate, a.gate_cw_size, a.gate_cw_min_ms, a.gate_min_n, a.gate_age_max_ms)
        print(f"==> BASE gate: PASS ({info})" if ok else f"==> BASE gate: FAIL: {'; '.join(why)} ({info})")
        if not ok:
            print("why: " + "; ".join(why))          # (window-l1a.sh: the reason for its log line and hub post)
        return 0 if ok else 1
    if not a.dir:
        ap.error("--dir is needed")
    return summary(a.dir, a.arms.split(), a.base, a.tag, a.min_band, planned=a.planned.split() or None,
                   sizes_req=[q for q in a.sizes.split(",") if q.strip()], max_band=a.max_band)


if __name__ == "__main__":
    sys.exit(main())

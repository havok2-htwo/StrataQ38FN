#!/usr/bin/env python3
"""diag_summary.py - the readout of the diag window (window-diag.sh, README-diag.md: pre-registered 2026-12-05 before
any data).  Two pure diagnostics on production's binary; no deploy decision comes out of either.

  summary --dir OUT --arms "A B ..." [--planned "..."]   -> markdown on stdout, '==> ' verdict lines
  --self-test                                             synthetic arms through every rule (no files needed)

P-B (fused cut read pre-test; arms BASE-T, MSGOFF, BASE-T2; <arm>/pb.json from diag_bench.py pb):
  pairing (Codex-Astra): a BASE-T request counts only with a PROVEN message cut (its 'message boundary checkpoint' line
     and exactly 2 batched read parts) and a MSGOFF request of the same key (R, N, rep) with the same 'reused' (resume)
     and the same give-back signature (class:path of each give-back line, '-' none); both valid (one prompt line each).
  (i)   >= 80 % of BASE-T's valid R >= 12k requests show the cut and 2 batched parts; >= 80 % of MSGOFF's show no cut and
        1 batched part.
  (ii)  every R >= 12k cell with >= MIN_PAIRS (3) pairs: the FUSABLE part = [p50(BASE-T prompt_ms) - p50(MSGOFF
        prompt_ms)] - p50(message checkpoint sync + save of the paired BASE-T requests) >= 100 ms for N <= 900, >= 60 ms
        for N in {2000, 5000}.  A cell below its bar -> FAIL; a cell with < 3 pairs -> INCONCLUSIVE (unless another cell
        FAILs).  Round 4 (2026-12-05, amended before any data, D1): the MSGOFF delta alone is an upper bound (extra read
        part + the message checkpoint, which a fused cut read still takes); a BASE-T pair also needs the 'checkpoint at
        P' line with P == the cut's at.  D2: INCONCLUSIVE cells name why pairs are short (no proven cut / resume
        mismatch / give-back signature mismatch / no message checkpoint line / partner missing), with the loose count
        (same resume, any give-back) beside the strict one.
  (iii) control: every R = 5k cell (no cut in either arm; pairs = same key, reused, give-back signature, >= 3): MSGOFF's
        p50 within +-3 % of BASE-T's (or within 5 ms where 3 % is smaller); drift: the median over the cells BASE-T and
        BASE-T2 share (>= 3 pairs each) of |p50(T2) / p50(T) - 1| < 3 %.
  P-B diagnostic: CONFIRMED = arm proofs + (i) + (ii) + (iii) pass; NOT CONFIRMED = arm proofs, (i), (iii) pass and
        (ii) FAILs; otherwise INCONCLUSIVE.
P-C (selective KV staging pre-test; arm PT, INFO arms SO / PTNP; <arm>/pc.json from diag_bench.py pc):
  per read the sum of "kv stage" over its 'strata prefill timing' lines (every stage / chunk run); a read counts when
  valid, with timing lines and warm (reused >= 90 % of R).  Gate half (Gemini): the PT median per read at R = 128K is
  >= 60 ms for N = 256 AND N = 512 -> "kv half GO"; either below -> NO-GO; either cell with < 2 reads -> INCONCLUSIVE.
  Union half ("selected-block union < 40 % of p0"): NOT MEASURED - production's binary has no such counter (needs a
  build).  SO (STRATA_SEL_OVERLAP=1: a per-chunk sync on stage 0, timings not comparable): its overlap % is INFO only.
  PTNP (optional, STRATA_KV_PREFETCH=0): the raw staging copy time, INFO only.
Global (INFO, flags INCONCLUSIVE for the arm's readout): 48 of 48 MMQ in place, arm proof lines, no engine restart, one
power.limit, speed within 15 % of the first arm.
"""
import argparse, csv, json, os, re, statistics, sys, tempfile
from pathlib import Path

MIN_PAIRS = 3
PB_ARMS = ("BASE-T", "MSGOFF", "BASE-T2")
PC_ARMS = ("PT", "SO", "PTNP")
TAIL_ARMS = ("BASE-T", "BASE-T2", "PT", "SO", "PTNP")       # production's STRATA_MSG_CKPT_TAIL=8192 kept
TAIL_LINE = re.compile(r"strata serve: STRATA_MSG_CKPT_TAIL=(\d+): a prompt read also checkpoints")
MMQ_RE = re.compile(r"reads resident experts in place.*?: (\d+) of (\d+) layers")
RESTART_RE = re.compile(r"the engine had stopped|the engine did not start|the server ended the engine")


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


def f(x, d=0):
    return "-" if x is None else f"{x:.{d}f}"


def ld(p):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return None


def gb_sig(rec):
    return ",".join(f"{g['cls']}:{g.get('path') or '-'}" for g in rec.get("gb") or []) or "-"


def recs_of(d):
    """pb.json / pc.json -> {key: record}"""
    out = {}
    for c in (d or {}).get("cells", []):
        for r in c.get("recs", []):
            out[r["key"]] = r
    return out


def proven_cut(r):
    return bool(r and r.get("valid") and r.get("cut") and r.get("batched") == 2)


def same_resume(a, b):
    return a.get("reused") is not None and a.get("reused") == b.get("reused") and gb_sig(a) == gb_sig(b)


def msg_ckpt_ms(r):
    """round 4 (D1): the message cut's own checkpoint (sync + save) of a BASE-T record: diag_bench's msg_ckpt, else the
    'checkpoint at P' entry whose P equals the cut's at; None without a cut or without that line"""
    if r.get("msg_ckpt"):
        return r["msg_ckpt"].get("ms")
    cut = r.get("cut")
    if not cut:
        return None
    m = [c for c in r.get("ckpts") or [] if c.get("at") == cut.get("at")]
    return (m[-1].get("sync_ms", 0.0) + m[-1].get("save_ms", 0.0)) if m else None


def pair_up(keys, A, Bm, need_cut=False, need_ck=False):
    """strict pairs (same key, both valid, same reused AND give-back signature; need_cut: A has a proven cut; need_ck:
    A's message checkpoint line found) + the loose count (same reused, any give-back) + why the other keys did not pair
    (round 4, D2: the INCONCLUSIVE lines name it)"""
    pairs, loose, why = [], 0, {}

    def no(k):
        why[k] = why.get(k, 0) + 1
    for k in keys:
        a = A[k]
        if need_cut and not proven_cut(a):
            no("no proven cut")
            continue
        if not a.get("valid"):
            no("invalid")
            continue
        b = Bm.get(k)
        if b is None or not b.get("valid"):
            no("partner missing/invalid")
            continue
        if a.get("reused") is None or a.get("reused") != b.get("reused"):
            no("resume mismatch")
            continue
        loose += 1
        if gb_sig(a) != gb_sig(b):
            no("give-back signature mismatch")
            continue
        if need_ck and msg_ckpt_ms(a) is None:
            no("no message checkpoint line")
            continue
        pairs.append((a, b))
    return pairs, loose, why


def why_s(n_pairs, loose, why):
    return f"{n_pairs} pairs, {loose} loose (same resume, any give-back)" + (
        "; short: " + ", ".join(f"{v} {k}" for k, v in sorted(why.items())) if why else "")


# ---- global per arm ---------------------------------------------------------------------------------------------------
def arm_global(d, arm):
    g = {"arm": arm, "why": []}
    e = Path(d) / arm / "engine.log"
    txt = e.read_text(errors="replace") if e.exists() else ""
    m = MMQ_RE.findall(txt)
    g["mmq"] = f"{m[-1][0]} of {m[-1][1]}" if m else None
    if g["mmq"] != "48 of 48":
        g["why"].append(f"MMQ in place {g['mmq'] or 'no line'} (want 48 of 48)")
    t = TAIL_LINE.findall(txt)
    g["tail"] = int(t[-1]) if t else None
    g["trace_reads"] = txt.count("strata trace: read ")
    g["timing_lines"] = len(re.findall(r"^strata prefill timing: \d+ tokens", txt, re.M))
    g["overlap_lines"] = txt.count("selection overlap at ")
    g["cuts"] = txt.count("message boundary checkpoint:")
    if arm in TAIL_ARMS and g["tail"] != 8192:
        g["why"].append(f"no 'STRATA_MSG_CKPT_TAIL=8192' startup line (got {g['tail']})")
    if arm == "MSGOFF" and (g["tail"] is not None or g["cuts"]):
        g["why"].append(f"MSGOFF logs a TAIL startup line ({g['tail']}) / {g['cuts']} cut line(s)")
    if arm in PB_ARMS and txt and g["trace_reads"] == 0:
        g["why"].append("no 'strata trace: read' line (STRATA_TRACE not on?)")
    if arm in PB_ARMS and g["timing_lines"]:
        g["why"].append(f"{g['timing_lines']} prefill timing lines in a P-B arm (STRATA_PREFILL_TIMING leaked in?)")
    if arm in PC_ARMS and txt and g["timing_lines"] == 0:
        g["why"].append("no 'strata prefill timing' line (STRATA_PREFILL_TIMING not on?)")
    if arm == "SO" and txt and g["overlap_lines"] == 0:
        g["why"].append("no 'selection overlap' line (STRATA_SEL_OVERLAP not on?)")
    s = Path(d) / arm / "server.out"
    g["restarts"] = len(RESTART_RE.findall(s.read_text(errors="replace"))) if s.exists() else 0
    if g["restarts"]:
        g["why"].append(f"{g['restarts']} engine restart line(s)")
    lim = set()
    try:
        for r in csv.reader(open(Path(d) / arm / "power.csv")):
            if len(r) >= 11 and r[1] not in ("boot", "end"):
                lim.add(r[3])
    except OSError:
        pass
    g["limits"] = sorted(lim)
    if len(lim) > 1:
        g["why"].append(f"power.limit changed during the arm ({sorted(lim)})")
    sp = ld(Path(d) / arm / "speed.json") or {}
    g["speed"] = sp.get("median_tok_s")
    if not txt:
        g["why"].append("no engine.log")
    return g


# ---- P-B --------------------------------------------------------------------------------------------------------------
def pb_readout(B, M, T2, glob_ok):
    """B / M / T2: {key: rec} of BASE-T / MSGOFF / BASE-T2 (T2 may be empty).  -> (lines, verdict, detail dict)"""
    L, det = [], {}
    if not B or not M:
        L.append(f"==> P-B: no data ({'BASE-T' if not B else 'MSGOFF'} missing) INCONCLUSIVE")
        return L, "INCONCLUSIVE", det
    # (i)
    bl = [r for r in B.values() if r["valid"] and r["R"] >= 12000]
    ml = [r for r in M.values() if r["valid"] and r["R"] >= 12000]
    bf = sum(1 for r in bl if proven_cut(r)) / len(bl) if bl else None
    mf = sum(1 for r in ml if not r.get("cut") and r.get("batched") == 1) / len(ml) if ml else None
    i_ok = bf is not None and mf is not None and bf >= 0.8 and mf >= 0.8
    b5 = [r for r in B.values() if r["valid"] and r["R"] < 12000]
    L.append(f"==> P-B (i) read parts: BASE-T R>=12k with a cut + 2 batched parts {f(bf * 100 if bf is not None else None, 1)} % "
             f"of {len(bl)} (want >= 80), MSGOFF R>=12k without a cut + 1 batched part {f(mf * 100 if mf is not None else None, 1)} % "
             f"of {len(ml)} (want >= 80); BASE-T R=5k with 1 batched part and no cut "
             f"{sum(1 for r in b5 if r.get('batched') == 1 and not r.get('cut'))} of {len(b5)} (INFO): {'PASS' if i_ok else 'FAIL'}")
    det["i"] = {"base_frac": bf, "off_frac": mf, "ok": i_ok}
    # pairing + (ii).  Round 4 (D1, amended before any data): delta = p50(BASE-T) - p50(MSGOFF) is an UPPER bound - MSGOFF
    # also drops the message checkpoint (checkpoint_at sync + save on 4 stages), which a fused cut read still takes.  The
    # bar applies to the FUSABLE part = delta p50 - p50(message checkpoint ms of the paired BASE-T requests).
    cells = sorted({(r["R"], r["N"]) for r in B.values()})
    ii_fail, ii_inc, rows, ub = [], [], [], []
    for R, N in cells:
        if R < 12000:
            continue
        keys = [k for k, r in B.items() if r["R"] == R and r["N"] == N]
        pairs, loose, why = pair_up(keys, B, M, need_cut=True, need_ck=True)
        bar = 100 if N <= 900 else 60
        pb_, pm_ = pct([b["prompt_ms"] for b, _ in pairs], 50), pct([m["prompt_ms"] for _, m in pairs], 50)
        dd = None if pb_ is None or pm_ is None else pb_ - pm_
        ck = pct([msg_ckpt_ms(b) for b, _ in pairs], 50)
        fus = None if dd is None or ck is None else dd - ck
        pdiff = pct([b["prompt_ms"] - m["prompt_ms"] - msg_ckpt_ms(b) for b, m in pairs], 50)
        if len(pairs) < MIN_PAIRS:
            st = "INCONCLUSIVE"
            ii_inc.append(f"{R // 1000}K N{N} ({why_s(len(pairs), loose, why)})")
        elif fus < bar:
            st = "FAIL"
            ii_fail.append(f"{R // 1000}K N{N} (fusable {f(fus)} = delta {f(dd)} - message checkpoint {f(ck, 1)} < {bar} ms)")
            if dd >= bar:
                ub.append(f"{R // 1000}K N{N}")
        else:
            st = "PASS"
        rows.append(f"| {R // 1000}K | {N} | {len(pairs)} of {len(keys)} ({loose} loose: same resume, any give-back) | {f(pb_)} | {f(pm_)} | "
                    f"{f(dd)} | {f(ck, 1)} | {f(fus)} | {f(pdiff)} | {bar} | {st} |")
    ii = "FAIL" if ii_fail else ("INCONCLUSIVE" if ii_inc or not rows else "PASS")
    L.append("")
    L.append("| R | N | pairs (Codex rule + message checkpoint line) | BASE-T p50 ms | MSGOFF p50 ms | delta p50 (upper bound) | "
             "message checkpoint p50 ms (sync + save) | fusable = delta - message checkpoint | p50 of paired fusable | bar | cell |")
    L.append("|---|---|---|---|---|---|---|---|---|---|---|")
    L += rows
    L.append("")
    L.append(f"==> P-B (ii) fusable part (delta p50 - message checkpoint p50) in every R>=12k cell (>= 100 ms N<=900, >= 60 ms "
             f"N 2000/5000; delta alone is an upper bound): {ii}" + (f" - below the bar: {'; '.join(ii_fail)}" if ii_fail else "")
             + (f" - too few pairs: {'; '.join(ii_inc)}" if ii_inc else "")
             + (f" - delta alone would clear the bar (the message checkpoint explains the rest): {', '.join(ub)}" if ub else ""))
    det["ii"] = ii
    # (iii)
    c_fail, c_inc, c_rows = [], [], []
    for R, N in cells:
        if R >= 12000:
            continue
        keys = [k for k, r in B.items() if r["R"] == R and r["N"] == N]
        pairs, loose, why = pair_up(keys, B, M)
        pb_, pm_ = pct([b["prompt_ms"] for b, _ in pairs], 50), pct([m["prompt_ms"] for _, m in pairs], 50)
        if len(pairs) < MIN_PAIRS or not pb_:
            c_inc.append(f"{R // 1000}K N{N} ({why_s(len(pairs), loose, why)})")
            c_rows.append(f"{R // 1000}K N{N}: INCONCLUSIVE, {why_s(len(pairs), loose, why)}")
            continue
        ok = abs(pm_ - pb_) <= max(0.03 * pb_, 5.0)
        c_rows.append(f"{R // 1000}K N{N}: BASE-T {f(pb_)} / MSGOFF {f(pm_)} ms ({f((pm_ / pb_ - 1) * 100, 1)} %) {'ok' if ok else 'OUT'}")
        if not ok:
            c_fail.append(f"{R // 1000}K N{N} {f((pm_ / pb_ - 1) * 100, 1)} %")
    if not c_rows:
        ctrl = "INCONCLUSIVE"
        c_inc.append("no R < 12k cell")
    else:
        ctrl = "FAIL" if c_fail else ("INCONCLUSIVE" if c_inc else "PASS")
    drift, d_rows, dv = "INCONCLUSIVE", [], []
    if T2:
        for R, N in sorted({(r["R"], r["N"]) for r in T2.values()}):
            keys = [k for k, r in T2.items() if r["R"] == R and r["N"] == N]
            pairs, loose, why = pair_up(keys, T2, B)
            pairs = [(b, t) for t, b in pairs]
            a_, b_ = pct([x["prompt_ms"] for x, _ in pairs], 50), pct([y["prompt_ms"] for _, y in pairs], 50)
            if len(pairs) >= MIN_PAIRS and a_:
                dv.append(abs(b_ / a_ - 1))
                d_rows.append(f"{R // 1000}K N{N} {f((b_ / a_ - 1) * 100, 1)} %")
            else:
                d_rows.append(f"{R // 1000}K N{N} INCONCLUSIVE ({why_s(len(pairs), loose, why)})")
        if dv:
            drift = "PASS" if statistics.median(dv) < 0.03 else "FAIL"
    iii = "FAIL" if "FAIL" in (ctrl, drift) else ("PASS" if ctrl == drift == "PASS" else "INCONCLUSIVE")
    L.append(f"==> P-B (iii) control R=5k MSGOFF vs BASE-T within +-3 % (or 5 ms): {ctrl} ({'; '.join(c_rows) or '-'}); "
             f"drift BASE-T2 vs BASE-T median |p50 ratio - 1| {f(statistics.median(dv) * 100 if dv else None, 2)} % (want < 3): {drift} "
             f"({'; '.join(d_rows) or 'no BASE-T2 data'}): {iii}")
    det["iii"] = iii
    if not glob_ok:
        v = "INCONCLUSIVE"
    elif i_ok and ii == "PASS" and iii == "PASS":
        v = "CONFIRMED"
    elif i_ok and ii == "FAIL" and iii == "PASS":
        v = "NOT CONFIRMED"
    else:
        v = "INCONCLUSIVE"
    L.append(f"==> P-B diagnostic: {v} (arm proofs {'ok' if glob_ok else 'NOT ok'}, (i) {'PASS' if i_ok else 'FAIL'}, (ii) {ii}, "
             f"(iii) {iii}; diagnostic only, no deploy decision)")
    L.append(f"==> P-B fused cut read build: {'GO' if v == 'CONFIRMED' else ('NO-GO' if v == 'NOT CONFIRMED' else 'INCONCLUSIVE')} "
             f"(on the fusable part, not on the MSGOFF delta, which also removes the message checkpoint)")
    return L, v, det


# ---- P-C --------------------------------------------------------------------------------------------------------------
def pc_cells(P):
    cells = {}
    for r in P.values():
        cells.setdefault((r["R"], r["N"]), []).append(r)
    return cells


def warm_ok(r):
    return bool(r.get("valid") and r.get("n_pft") and r.get("reused") is not None and r["reused"] >= 0.9 * r["R"])


def pc_readout(arms_pc, glob_ok_pt):
    L = []
    P = arms_pc.get("PT")
    if not P:
        L.append("==> P-C: no PT data: kv half INCONCLUSIVE; union half NOT MEASURED")
        return L, "INCONCLUSIVE"
    L.append("")
    L.append("| arm | R | N | warm reads | kv stage ms/read p50 (min-max) | per 512-chunk | max line ms | GPU ms/read p50 | qsa select p50 | qsa attn p50 | prompt_ms p50 | timing lines/read | overlap % p50 |")
    L.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for arm in ("PT", "PTNP", "SO"):
        A = arms_pc.get(arm)
        if not A:
            continue
        for (R, N), rs in sorted(pc_cells(A).items()):
            ok = [r for r in rs if warm_ok(r)]
            kv = [r["kv_stage_ms"] for r in ok]
            ov = [o["pct"] for r in ok for o in r.get("overlap", [])]
            L.append(f"| {arm} | {R // 1000}K | {N} | {len(ok)} of {len(rs)} | {f(pct(kv, 50))} ({f(min(kv) if kv else None)}-{f(max(kv) if kv else None)}) | "
                     f"{f(pct(kv, 50) / max(1, -(-N // 512)) if kv else None, 1)} | {f(pct([r.get('kv_stage_max_line') for r in ok], 50))} | "
                     f"{f(pct([r['gpu_ms'] for r in ok], 50))} | {f(pct([r['phases'].get('qsa select', 0) for r in ok], 50))} | "
                     f"{f(pct([r['phases'].get('qsa attn', 0) for r in ok], 50))} | {f(pct([r['prompt_ms'] for r in ok], 50))} | "
                     f"{f(pct([r['n_pft'] for r in ok], 50))} | {f(pct(ov, 50), 1) if ov else '-'} |")
    L.append("")
    c = pc_cells(P)
    res = {}
    for N in (256, 512):
        ok = [r for r in c.get((128000, N), []) if warm_ok(r)]
        res[N] = (len(ok), pct([r["kv_stage_ms"] for r in ok], 50))
    if any(n < 2 for n, _ in res.values()) or not glob_ok_pt:
        v = "INCONCLUSIVE"
    elif all(m >= 60 for _, m in res.values()):
        v = "GO"
    else:
        v = "NO-GO"
    L.append(f"==> P-C kv half: PT kv stage per read at 128K: N=256 {f(res[256][1])} ms ({res[256][0]} reads), N=512 {f(res[512][1])} ms "
             f"({res[512][0]} reads); want >= 60 ms both (exposed wait under STRATA_KV_PREFETCH=1){'' if glob_ok_pt else '; PT arm proofs not ok'}: {v}")
    so = arms_pc.get("SO")
    if so:
        ov = [o["pct"] for r in so.values() for o in r.get("overlap", []) if r["R"] == 128000]
        L.append(f"==> P-C SO (INFO, timings not comparable: a sync per chunk on stage 0): selection overlap at 128K p50 "
                 f"{f(pct(ov, 50), 1)} % of the per-query cells over {len(ov)} chunk lines (16-query tiles, first QSA layer; NOT the union vs p0)")
    L.append(f"==> P-C Go/No-Go (Gemini L7-C1: build only if kv stage >= 60 ms at 128K N=256-512 AND block union < 40 % of p0): "
             f"kv half {v}; union half NOT MEASURED (production's binary has no selected-block union counter: needs a build) -> "
             f"{'NO-GO' if v == 'NO-GO' else ('PENDING (union half)' if v == 'GO' else 'INCONCLUSIVE')}; diagnostic only")
    return L, v


def summary(a):
    d = Path(a.dir)
    arms = a.arms.split()
    planned = (a.planned or a.arms).split()
    out = [f"# diag window summary ({d.name})", "",
           f"Arms run: {' '.join(arms) or '-'}; planned: {' '.join(planned)}. Pre-registration: README-diag.md (2026-12-05).", ""]
    G = {x: arm_global(d, x) for x in arms}
    sp0 = next((G[x]["speed"] for x in arms if G[x]["speed"]), None)
    for x in arms:
        g = G[x]
        if g["speed"] and sp0 and abs(g["speed"] / sp0 - 1) > 0.15:
            g["why"].append(f"speed {g['speed']:.0f} tok/s more than 15 % from the first arm's {sp0:.0f}")
        out.append(f"==> global {x}: MMQ {g['mmq']}, TAIL startup {g['tail']}, trace read lines {g['trace_reads']}, cut lines {g['cuts']}, "
                   f"timing lines {g['timing_lines']}, overlap lines {g['overlap_lines']}, restarts {g['restarts']}, power.limit "
                   f"{'/'.join(g['limits']) or '?'}, speed {f(g['speed'])} tok/s: {'ok' if not g['why'] else 'NOT ok: ' + '; '.join(g['why'])}")
    for x in planned:
        if x not in arms:
            out.append(f"==> global {x}: planned, not run (skipped / window ended) INFO")
    out.append("")
    data = {x: ld(d / x / ("pb.json" if x in PB_ARMS else "pc.json")) for x in arms}
    for x in arms:
        if data[x] is None:
            out.append(f"==> {x}: no {'pb' if x in PB_ARMS else 'pc'}.json INFO")
        elif data[x].get("partial"):
            out.append(f"==> {x}: partial ({data[x].get('stop')}) INFO")
    pb_ok = all(not G[x]["why"] for x in ("BASE-T", "MSGOFF", "BASE-T2") if x in G)
    out.append("## P-B (fused cut read pre-test)")
    L, v_pb, _ = pb_readout(recs_of(data.get("BASE-T")), recs_of(data.get("MSGOFF")), recs_of(data.get("BASE-T2")), pb_ok)
    out += L
    out.append("")
    out.append("## P-C (selective KV staging pre-test)")
    L, v_pc = pc_readout({x: recs_of(data.get(x)) for x in PC_ARMS if data.get(x)}, "PT" in G and not G["PT"]["why"])
    out += L
    out.append("")
    out.append(f"==> decide: diagnostic only - P-B {v_pb}; P-C kv half {v_pc} (union half not measured); no deploy decision")
    print("\n".join(out))
    return 0


# ---- self-test --------------------------------------------------------------------------------------------------------
def self_test():
    bad = []

    def chk(c, msg):
        print(f"  {'PASS' if c else 'FAIL'}: {msg}", flush=True)
        if not c:
            bad.append(msg)

    def pbrec(R, N, r, ms, cut, batched, reused=None, gb=None, valid=True, ck=20.0):
        return {"R": R, "N": N, "rep": r, "key": f"{R}/{N}/{r}", "valid": valid, "prompt_ms": ms,
                "reused": R if reused is None else reused, "cut": {"at": R + 240, "tail": N + 5} if cut else None,
                "batched": batched, "gb": gb if gb is not None else [{"cls": "turn", "path": "direct-ckpt"}],
                "ckpts": ([{"at": R + 240, "sync_ms": 0.0, "save_ms": ck}] if cut else []) + [{"at": R + 245 + N, "sync_ms": 0.0, "save_ms": 99.0}]}

    RS, NS = (5000, 12000, 32000, 64000, 128000), (150, 400, 900, 2000, 5000)

    def arm(kind, delta=0.0, reps=5, rs=RS, drift=1.0, ck=20.0):
        out = {}
        for R in rs:
            for N in NS:
                for r in range(reps):
                    base = (200 + R / 1000 + N / 5) * drift
                    if kind == "B":
                        x = pbrec(R, N, r, base + (delta if R >= 12000 else 0), R >= 12000, 2 if R >= 12000 else 1, ck=ck)
                    else:
                        x = pbrec(R, N, r, base, False, 1)
                    out[x["key"]] = x
        return out

    B, M, T2 = arm("B", 150), arm("M"), arm("B", 150, reps=3, rs=(5000, 32000), drift=1.01)
    L, v, det = pb_readout(B, M, T2, True)
    chk(v == "CONFIRMED" and det["i"]["ok"] and det["ii"] == "PASS" and det["iii"] == "PASS" and any("fused cut read build: GO" in s for s in L),
        f"P-B: delta 150 ms, message checkpoint 20 ms (fusable 130) everywhere -> CONFIRMED, build GO ({v})")
    chk(any("| 128K | 900 | 5 of 5 (5 loose" in s and "| 150 | 20.0 | 130 | 130 | 100 | PASS |" in s for s in L),
        "P-B table: delta p50, message checkpoint p50 (only the checkpoint at the cut's at, not the turn one), fusable p50")
    # round 4 (D1): the message checkpoint is not fusable - delta clears the bar, delta - checkpoint does not
    L, v, det = pb_readout(arm("B", 150, ck=70.0), M, T2, True)
    chk(v == "NOT CONFIRMED" and det["ii"] == "FAIL" and any("delta alone would clear the bar" in s for s in L)
        and any("fused cut read build: NO-GO" in s for s in L),
        f"P-B (D1): delta 150 ms but message checkpoint 70 ms (fusable 80 < 100) -> NOT CONFIRMED, build NO-GO ({v})")
    Bn = {k: dict(x, ckpts=[c for c in x["ckpts"] if c["save_ms"] != 20.0]) if x["R"] == 64000 and x["rep"] < 3 else x for k, x in B.items()}
    L, v, det = pb_readout(Bn, M, T2, True)
    chk(det["ii"] == "INCONCLUSIVE" and any("64K N150 (2 pairs, 5 loose" in s and "3 no message checkpoint line" in s for s in L),
        "P-B (D1): a BASE-T cut without its message checkpoint line does not pair -> INCONCLUSIVE, named")
    B2 = arm("B", 80)
    L, v, det = pb_readout(B2, M, arm("B", 80, reps=3, rs=(5000, 32000), drift=1.01), True)
    chk(v == "NOT CONFIRMED" and det["ii"] == "FAIL", f"P-B: delta 80 ms (< 100 at N<=900) -> NOT CONFIRMED ({v})")
    B3 = arm("B", 85)
    L, v, det = pb_readout({k: x for k, x in B3.items() if x["N"] >= 2000 or x["R"] < 12000}, M, T2, True)
    chk(det["ii"] == "PASS", "P-B: delta 85 - checkpoint 20 = fusable 65 ms at N 2000/5000 passes the 60 ms bar")
    B3 = arm("B", 70)
    L, v, det = pb_readout({k: x for k, x in B3.items() if x["N"] >= 2000 or x["R"] < 12000}, M, T2, True)
    chk(det["ii"] == "FAIL", "P-B: delta 70 - checkpoint 20 = fusable 50 ms at N 2000/5000 fails the 60 ms bar")
    # pairing: a different resume or give-back signature in MSGOFF drops the pair
    M4 = {k: dict(x, reused=x["reused"] - 4096) if x["R"] == 64000 and x["rep"] < 3 else x for k, x in M.items()}
    L, v, det = pb_readout(B, M4, T2, True)
    chk(det["ii"] == "INCONCLUSIVE" and any("too few pairs" in s and "64K N150 (2 pairs, 2 loose" in s and "3 resume mismatch" in s for s in L),
        "pairing: other 'reused' in MSGOFF -> no pair -> cell INCONCLUSIVE, named 'resume mismatch' (D2)")
    M5 = {k: dict(x, gb=[{"cls": "chain", "path": "direct-ckpt"}]) if x["R"] == 32000 and x["rep"] < 3 else x for k, x in M.items()}
    L, v, det = pb_readout(B, M5, T2, True)
    chk(det["ii"] == "INCONCLUSIVE" and any("32K N150 (2 pairs, 5 loose" in s and "3 give-back signature mismatch" in s for s in L),
        "pairing: another give-back class in MSGOFF -> no strict pair, loose 5 printed beside it, named (D2)")
    M5c = {k: dict(x, gb=[{"cls": "chain", "path": "direct-ckpt"}]) if x["R"] == 5000 and x["N"] == 400 and x["rep"] < 3 else x for k, x in M.items()}
    L, v, det = pb_readout(B, M5c, T2, True)
    chk(det["iii"] == "INCONCLUSIVE" and any("5K N400: INCONCLUSIVE, 2 pairs, 5 loose" in s and "3 give-back signature mismatch" in s for s in L),
        "control (iii): a short R=5k cell names its reason and the loose count (D2)")
    B6 = {k: dict(x, batched=1) if x["R"] >= 12000 and x["rep"] < 2 else x for k, x in B.items()}
    L, v, det = pb_readout(B6, M, T2, True)
    chk(not det["i"]["ok"] and v == "INCONCLUSIVE", "(i): 40 % of BASE-T without 2 batched parts -> (i) FAIL -> INCONCLUSIVE")
    M7 = {k: dict(x, prompt_ms=x["prompt_ms"] * 1.08) if x["R"] == 5000 else x for k, x in M.items()}
    L, v, det = pb_readout(B, M7, T2, True)
    chk(det["iii"] == "FAIL" and v == "INCONCLUSIVE", "(iii): R=5k control 8 % off -> FAIL -> INCONCLUSIVE")
    T8 = {k: dict(x, prompt_ms=x["prompt_ms"] * 1.05) for k, x in T2.items()}
    L, v, det = pb_readout(B, M, T8, True)
    chk(det["iii"] == "FAIL", "(iii): BASE-T2 drift 5 % -> FAIL")
    L, v, det = pb_readout(B, M, {}, True)
    chk(det["iii"] == "INCONCLUSIVE" and v == "INCONCLUSIVE", "(iii): no BASE-T2 -> INCONCLUSIVE")
    L, v, det = pb_readout(B, M, T2, False)
    chk(v == "INCONCLUSIVE", "arm proofs not ok -> INCONCLUSIVE")

    def pcrec(R, N, r, kv, reused=None, n=4):
        return {"R": R, "N": N, "rep": r, "key": f"{R}/{N}/{r}", "valid": True, "prompt_ms": 300, "reused": R if reused is None else reused,
                "n_pft": n, "kv_stage_ms": kv, "kv_stage_max_line": kv / 4, "gpu_ms": 400, "phases": {"kv stage": kv}, "overlap": []}

    def pcarm(kv128):
        return {x["key"]: x for x in [pcrec(R, N, r, kv128 if R == 128000 else 20) for R in (32000, 64000, 128000, 250000)
                                      for N in (256, 512, 2048) for r in range(3)]}

    L, v = pc_readout({"PT": pcarm(75)}, True)
    chk(v == "GO" and any("PENDING (union half)" in s for s in L), f"P-C: 75 ms at 128K -> kv half GO, union pending ({v})")
    L, v = pc_readout({"PT": pcarm(40)}, True)
    chk(v == "NO-GO" and any("-> NO-GO" in s for s in L), "P-C: 40 ms -> NO-GO")
    P = pcarm(75)
    P = {k: dict(x, reused=1000) if x["R"] == 128000 and x["N"] == 256 and x["rep"] > 0 else x for k, x in P.items()}
    L, v = pc_readout({"PT": P}, True)
    chk(v == "INCONCLUSIVE", "P-C: cold reads (reused < 90 % of R) do not count -> < 2 reads -> INCONCLUSIVE")
    L, v = pc_readout({}, True)
    chk(v == "INCONCLUSIVE", "P-C: no PT -> INCONCLUSIVE")
    # the whole summary on a synthetic window dir (engine logs with / without the startup lines)
    with tempfile.TemporaryDirectory() as td:
        tl = "strata serve: STRATA_MSG_CKPT_TAIL=8192: a prompt read also checkpoints in front of a last message of up to 8192 tokens (a prefix of 8192 or more)\n"
        mm = "strata serve: prompt MMQ reads resident experts in place (STRATA_MMQ_DIRECT=1): 48 of 48 layers\n"
        tr = "strata trace: read 241 tokens (batched) in 60.1 ms\nstrata serve: message boundary checkpoint: 12341 tokens, 905 tail\n"
        pt = "strata prefill timing: 516 tokens, GPU timeline 100 ms, wall 101 ms, host staging 0 ms: kv stage 70 (70.0%)\n"
        for x, logtxt, js, data in (("BASE-T", tl + mm + tr, "pb.json", B), ("MSGOFF", mm + "strata trace: read 1 tokens (batched) in 1.0 ms\n", "pb.json", M),
                                    ("BASE-T2", tl + mm + tr, "pb.json", T2), ("PT", tl + mm + pt, "pc.json", pcarm(75))):
            os.makedirs(f"{td}/{x}")
            Path(f"{td}/{x}/engine.log").write_text(logtxt)
            Path(f"{td}/{x}/{js}").write_text(json.dumps({"cells": [{"recs": list(data.values())}]}))
            Path(f"{td}/{x}/speed.json").write_text(json.dumps({"median_tok_s": 6500}))
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            summary(argparse.Namespace(dir=td, arms="BASE-T MSGOFF PT BASE-T2", planned="BASE-T MSGOFF PT BASE-T2 SO"))
        s = buf.getvalue()
        chk("==> P-B diagnostic: CONFIRMED" in s and "kv half GO" in s and "==> global SO: planned, not run" in s
            and "==> decide: diagnostic only - P-B CONFIRMED; P-C kv half GO" in s, "summary on a synthetic window dir: CONFIRMED / GO / SO not run")
        Path(f"{td}/MSGOFF/engine.log").write_text(tl + mm)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            summary(argparse.Namespace(dir=td, arms="BASE-T MSGOFF PT BASE-T2", planned=""))
        s = buf.getvalue()
        chk("MSGOFF logs a TAIL startup line" in s and "==> P-B diagnostic: INCONCLUSIVE" in s, "arm proof: MSGOFF with the TAIL startup line -> INCONCLUSIVE")
    print(f"==> diag_summary self-test: {'PASS' if not bad else 'FAIL (' + '; '.join(bad) + ')'}", flush=True)
    return 0 if not bad else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", choices=("summary",))
    ap.add_argument("--dir", default="")
    ap.add_argument("--arms", default="")
    ap.add_argument("--planned", default="")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.cmd != "summary" or not a.dir:
        print("summary --dir OUT --arms '...' [--planned '...'] | --self-test")
        return 2
    return summary(a)


if __name__ == "__main__":
    sys.exit(main())

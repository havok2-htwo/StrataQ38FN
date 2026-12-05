#!/usr/bin/env python3
"""spec_summary.py - the boot gate and the summary of the spec window (window-spec.sh, README-spec.md).  DIAGNOSTIC.

  gate     --log engine.log --spec N [--min-p 0.5] [--min-free 1100] [--prefill 512] --out gate_spec.json: the arm's FULL
           boot gate (Gemini #23712) from its engine log (first start only)
             HARD (exit 4, the arm is not measured): 'engine started: .. --spec N --spec-min-p P' missing / another N or P;
                  lanes on but their graphs line not '(up to N rows)'; MMQ not '48 of 48 layers'
             FULL (exit 3: measured, never a candidate; an S4 reference arm without it makes every readout INCONCLUSIVE):
                  100 % of the experts resident + token graph hit path 24576; 'no loan' on all four cards; no prompt-path
                  borrow line; prefill chunk unchanged (the engine started with production's --prefill value and no
                  chunk-change line); 'free with everything loaded' >= --min-free MiB on all four cards and no LOW / WARNING;
                  no 'keeping it in VRAM' drafter fallback; lanes 4 of 4 FINAL (the N of 'STRATA_SPEC_LANES=N: the lane
                  verifiers, hand-offs ..', printed after the capture's drops - not the estimate '-> N lanes (of 4 asked)',
                  Codex #23720; no 'STRATA_SPEC_LANES is off', every lane drafter loaded); one engine start
             INFO: the largest captured solo window (want min(N + 2, 8): the suffix drafter's +2), verifier arena line
             exit 0: PASS
  endgate  --log engine.log [--arm A] [--out gate_end.json]: the END-OF-ARM gate (Codex #23726 b) over the WHOLE arm log:
           one engine start; after the boot no WARNING / LOW line, no lane problem (a lane dropped / off, a drafter failing,
           the lanes refused, a lane's error), no loan / borrow / prefill-chunk change (exit 3: FAIL).  The summary re-runs
           it on DIR/ARM/engine.log; the readout uses boot gate AND end gate (a reference without both: INCONCLUSIVE)
  summary  --dir OUT --arms "S4 S3 S5 S6 S7 S4b": tables + the pre-registered readout (README-spec.md 'Readout'), identity,
           drift; '==> ' lines for the window log / hub post
  synth    --dir D: synthetic arms (the window's dry-run self-test of the summary + hub lines)
  --self-test  gate on a REAL production engine log (w200k window: --spec 4) + synthetic variants; readout on synthetic
               arms (candidate / not / multi-user unproven / multi-user regression / drift / rep pairing / TTFT / gates /
               manifest / ~100K note / estimated label / identity)
"""
import argparse, json, math, re, statistics, sys
from pathlib import Path

ARMS_DEFAULT = "S4 S3 S5 S6 S7 S4b"
REF = ("S4", "S4b")
TASKS = ("prose", "code", "tool")
# round 3 (README-spec.md 'Readout'): PRIMARY = 1 user; 2 / 4 users = a GUARD (clean lines measured, MIXED lines estimated)
GAIN_TASKS = ("code", "tool")   # a candidate: per-stream decode >= +5 % at 1 user in code AND tool (vs max(S4, S4b))
GAIN_MIN = 0.05
REG_MAX = 0.03                  # ... no prose regression > 3 % at 1 user; the guard: none > 3 % at 2 / 4 users in any task
TTFT_MAX = 0.05                 # ... no TTFT regression > 5 % (geomean over the paired 1-user cells, vs min(S4, S4b))
MULTI_U = (2, 4)                # the guard's levels; not decidable -> 'CANDIDATE (1 user); multi-user unproven'
UNPROVEN = "CANDIDATE (1 user); multi-user unproven"
DRIFT_MAX = 0.05                # |S4b / S4 - 1| above this at a level (or in TTFT): that check is INCONCLUSIVE
MIN_COMMON_REPS = 2             # a cell counts with >= 2 reps valid in EVERY compared arm (rep-keyed pairing, Codex #23714)
LOW_MIB = 1100                  # the free-VRAM floor per card (production's split gate)

R_START = re.compile(r"engine started: (\S+) .*")
R_SPEC = re.compile(r"(?:^| )--spec (\d+)(?: |$)")
R_MINP = re.compile(r"(?:^| )--spec-min-p ([\d.]+)(?: |$)")
R_PREFILL = re.compile(r"(?:^| )--prefill (\S+)(?: |$)")
R_CAPT = re.compile(r"strata verify: captured the (\d+)-token window")
R_ARENA = re.compile(r"strata verify: window up to (\d+) tokens, ([\d.]+) MiB")
R_LANES = re.compile(r"strata serve: STRATA_SPEC_LANES: (.*) -> (\d+) lanes? \(of (\d+) asked\)")
R_ROWS = re.compile(r"STRATA_SPEC_LANES=(\d+): the lanes' window and commit graphs \(up to (\d+) rows\) took (.*)$", re.M)
R_LANEV = re.compile(r"STRATA_SPEC_LANES=(\d+): the lane verifiers, hand-offs, .* took (.*?)(?:; lane 0.*)?$", re.M)
R_LANEGO = re.compile(r"STRATA_SPEC_LANES: free after \d+ lanes: .* lane (\d+) goes")
# end of arm (Codex #23726 b): a lane problem after boot - a lane dropped / off, a lane's drafter failing, the lanes refused
# (waiting: experts out of VRAM = a loan / shrink / swap), a lane's error (lane_die prints 'strata batch: STRATA_SPEC_LANES: <why>')
R_LANE_OK = re.compile(r"strata batch: STRATA_SPEC_LANES: (?:lanes ran |lanes start:|the lanes' window graphs took )")
R_LANE_ANY = re.compile(r"^.*(?:strata batch: STRATA_SPEC_LANES: |STRATA_SPEC_LANES is off|STRATA_SPEC_LANES: free after .* goes).*$", re.M)
R_LOAN = re.compile(r"the loan for a chunk of \d+ tokens|lends \d+ cache slots|of the \d+ borrowed slots have no RAM copy|"
                    r"prompt chunk head alias: \d+ tokens with \d+ MiB borrowed")
R_WARN = re.compile(r"^.*(?:WARNING|MiB of VRAM free with everything loaded - LOW).*$", re.M)
R_FREE = re.compile(r"strata serve: (WARNING: )?(?:CUDA(\d+): )?(\d+) MiB of VRAM free with everything loaded( - LOW)?")
R_OFF = re.compile(r"STRATA_SPEC_LANES is off|STRATA_SPEC_LANES: lane \d+'s drafter .* did not load")
R_MMQ = re.compile(r"reads resident experts in place.*: (\d+) of (\d+) layers")
R_RESIDENT = re.compile(r"layer split: (\d+)% of the experts resident")
R_HIT = re.compile(r"token graph hit path: (\d+) resident experts")
R_NOLOAN = re.compile(r"CUDA(\d) keeps its own prompt buffers \(([\d.]+) GiB of ([\d.]+) GiB free\): no loan")
R_BORROW = re.compile(r"prompt paths? borrows? (?:\d+|from the caches)|lend sizing: the prompt path borrows")
R_CHUNK = re.compile(r"prompt chunk \d+ -> \d+ tokens|WARNING: prompt chunk \d+ tokens, not|prompt chunks stay at \d+|"
                     r"a prompt chunk of \d+ tokens lends|prompt chunk does not fit|prompt chunk auto:|"
                     r"-token prompt chunk does not fit|read in chunks of \d+ tokens \(under")
R_DRAFTVRAM = re.compile(r"keeping it in VRAM")
STARTED = "engine started:"


def say(m):
    print(m, flush=True)


# ---- gate --------------------------------------------------------------------------------------------------------------
def first_start(txt):
    """the engine log from its first start up to a second one (a restart's boot lines are not this arm's gate)"""
    i = txt.find(STARTED)
    if i < 0:
        return txt
    j = txt.find(STARTED, i + len(STARTED))
    return txt[i:j] if j > 0 else txt[i:]


def gate(raw, spec, minp=0.5, min_free=LOW_MIB, prefill=None):
    g = {"spec_want": spec, "min_free": min_free, "prefill_want": prefill, "hard": [], "soft": [], "info": []}
    text = first_start(raw)
    g["starts"] = raw.count(STARTED)
    st = [m for m in (R_START.search(s) for s in text.splitlines()) if m]
    if not st:
        g["hard"].append("no 'engine started:' line")
    else:
        s = st[0].group(0)
        ms, mp, mf = R_SPEC.search(s), R_MINP.search(s), R_PREFILL.search(s)
        g["spec"] = int(ms.group(1)) if ms else None
        g["min_p"] = float(mp.group(1)) if mp else None
        g["prefill"] = mf.group(1) if mf else None
        if g["spec"] != spec:
            g["hard"].append(f"engine started with --spec {g['spec']}, want {spec}")
        if g["min_p"] is None or abs(g["min_p"] - minp) > 1e-9:
            g["hard"].append(f"engine started with --spec-min-p {g['min_p']}, want {minp}")
        if prefill is not None and g["prefill"] != str(prefill):
            g["soft"].append(f"engine started with --prefill {g['prefill']}, want production's {prefill}")
    if g["starts"] > 1:
        g["soft"].append(f"{g['starts']} engine starts (a restart)")
    # the boot part: up to the last 'free with everything loaded' line (a window size first used later is captured lazily)
    fl = [m.end() for m in R_FREE.finditer(text)]
    boot = text[:fl[-1]] if fl else text
    cap = [int(m.group(1)) for m in R_CAPT.finditer(boot)]
    late = sorted({int(m.group(1)) for m in R_CAPT.finditer(text[len(boot):])})
    g["captured_max"] = max(cap) if cap else None
    g["captured_late"] = late
    want = min(spec + 2, 8)
    g["info"].append(f"solo windows captured at boot up to {g['captured_max']} (want {want}); captured later (lazily): {late or 'none'}")
    if g["captured_max"] != want:
        g["info"].append(f"WARN captured {g['captured_max']} != {want}")
    g["arena"] = sorted({f"{t} tokens {mib} MiB" for t, mib in R_ARENA.findall(boot)})
    mm = R_MMQ.findall(boot)
    g["mmq"] = f"{mm[-1][0]} of {mm[-1][1]}" if mm else None
    if g["mmq"] != "48 of 48":
        g["hard"].append(f"MMQ in place {g['mmq']} layers (want 48 of 48)")
    # Codex #23720: '-> N lanes (of 4 asked)' is the estimate BEFORE the lanes' graphs are captured; after the capture the
    # engine drops the top lane while a card is under its floor ('free after N lanes: .. lane k goes', generate.cpp ~13173-
    # 13187) and starts with what is left: the FINAL count is the N of 'STRATA_SPEC_LANES=N: the lane verifiers, hand-offs ..'
    # (printed after the drops; no such line = the lanes are off)
    ln = R_LANES.findall(boot)
    g["lanes_est"] = int(ln[-1][1]) if ln else 0
    g["lanes_asked"] = int(ln[-1][2]) if ln else None
    g["lanes_cards"] = ln[-1][0][:400] if ln else None
    lv = R_LANEV.findall(boot)
    g["lanes"] = int(lv[-1][0]) if lv else 0
    g["lane_verifiers"] = lv[-1][1][:300] if lv else None
    g["lanes_dropped"] = [int(x) for x in R_LANEGO.findall(boot)]
    rows = R_ROWS.findall(boot)
    g["lane_rows"] = int(rows[-1][1]) if rows else None
    g["lane_graphs"] = rows[-1][2][:200] if rows else None
    off = R_OFF.findall(text)
    if g["lanes"] != 4 or g["lanes_est"] != 4 or off or g["lanes_dropped"]:
        g["soft"].append(f"lanes {g['lanes']} of {g['lanes_asked'] or 4} asked at the start (final; estimate before the capture "
                         f"{g['lanes_est']}" + (f", lane(s) {g['lanes_dropped']} dropped after the capture" if g["lanes_dropped"] else "")
                         + ")" + (f"; '{off[0]}'" if off else ""))
    if g["lanes"] >= 2 and not off and g["lane_rows"] != spec:
        g["hard"].append(f"lane graphs up to {g['lane_rows']} rows, want {spec} (--spec is the lanes' MTP cap)")
    m = R_RESIDENT.search(boot)
    g["resident_pct"] = int(m.group(1)) if m else None
    m = R_HIT.search(boot)
    g["hit_experts"] = int(m.group(1)) if m else None
    if g["resident_pct"] != 100 or g["hit_experts"] != 24576:
        g["soft"].append(f"experts resident {g['resident_pct']} %, hit path {g['hit_experts']} (want 100 %, 24576)")
    g["no_loan"] = sorted({int(x.group(1)) for x in R_NOLOAN.finditer(boot)})
    if g["no_loan"] != [0, 1, 2, 3]:
        g["soft"].append(f"'no loan' only on CUDA{g['no_loan']} (want all four: a card lends cache slots)")
    g["borrows"] = [x.group(0) for x in R_BORROW.finditer(text)][:5]
    if g["borrows"]:
        g["soft"].append(f"{len(g['borrows'])} prompt-path borrow line(s): '{g['borrows'][0]}'")
    g["chunk_lines"] = [x.group(0) for x in R_CHUNK.finditer(text)][:5]
    if g["chunk_lines"]:
        g["soft"].append(f"prefill chunk changed: '{g['chunk_lines'][0]}'")
    g["drafter_vram"] = len(R_DRAFTVRAM.findall(text))
    if g["drafter_vram"]:
        g["soft"].append(f"{g['drafter_vram']} 'keeping it in VRAM' drafter fallback line(s)")
    free = {}
    for m in R_FREE.finditer(boot):
        dev = int(m.group(2)) if m.group(2) else 0
        free[dev] = {"mib": int(m.group(3)), "low": bool(m.group(4)), "warning": bool(m.group(1))}
    g["free"] = {f"CUDA{k}": v["mib"] for k, v in sorted(free.items())}
    if len(free) != 4:
        g["soft"].append(f"{len(free)} 'free with everything loaded' lines, want 4")
    for k, v in sorted(free.items()):
        if v["low"] or v["warning"] or v["mib"] < min_free:
            g["soft"].append(f"CUDA{k}: {v['mib']} MiB free with everything loaded (floor {min_free}){' LOW' if v['low'] else ''}"
                             f"{' WARNING' if v['warning'] else ''}")
    g["verdict"] = "FAIL" if g["hard"] else "SOFT" if g["soft"] else "PASS"
    return g


def end_gate(raw):
    """the END-OF-ARM gate (Codex #23726 b) over the WHOLE arm log (every start): one engine start; after the boot (the last
    'free with everything loaded' line of the first start) no WARNING / LOW line, no lane problem (a lane dropped or off,
    a drafter failing, the lanes refused because experts left VRAM, a lane's error), no loan / borrow / prefill-chunk change
    -> {'verdict': PASS | FAIL, 'fail': [..], 'lanes_ran': n}"""
    e = {"fail": [], "starts": raw.count(STARTED)}
    if not raw.strip():
        e["fail"].append("no engine log")
    if e["starts"] != 1:
        e["fail"].append(f"{e['starts']} engine starts in the arm's log (want 1)")
    i = raw.find(STARTED)
    text = first_start(raw)
    fl = [m.end() for m in R_FREE.finditer(text)]
    if not fl:
        e["fail"].append("no 'free with everything loaded' line: the boot's end not found")
    after = raw[max(i, 0) + (fl[-1] if fl else 0):]
    e["after_bytes"] = len(after)
    e["lanes_ran"] = after.count("STRATA_SPEC_LANES: lanes ran")
    for name, rx in (("WARNING / LOW", R_WARN), ("lane problem", None), ("loan / borrow", R_BORROW), ("loan", R_LOAN),
                     ("prefill chunk change", R_CHUNK)):
        if rx is None:
            hits = [m.group(0) for m in R_LANE_ANY.finditer(after) if not R_LANE_OK.search(m.group(0))]
        elif rx in (R_WARN,):
            hits = [m.group(0) for m in rx.finditer(after)]
        else:
            hits = [after[max(0, after.rfind(chr(10), 0, m.start()) + 1):m.end()] for m in rx.finditer(after)]
        if hits:
            e["fail"].append(f"{len(hits)} {name} line(s) after the boot: '{hits[0].strip()[:120]}'")
    e["verdict"] = "FAIL" if e["fail"] else "PASS"
    return e


def end_line(arm, e):
    return (f"==> end gate {arm} (whole arm log): starts {e.get('starts')}, lanes ran {e.get('lanes_ran')} lines"
            + (f"; {'; '.join(e['fail'])}"[:200] if e.get("fail") else "") + f": {e.get('verdict')}")


def with_end(g, e):
    """the gate the readout uses: the boot gate AND the end-of-arm gate (an end FAIL makes a PASS boot gate 'END FAIL')"""
    if not g:
        return g
    if (e or {}).get("verdict") == "PASS":
        return g
    why = [f"end of arm: {x}" for x in ((e or {}).get("fail") or ["no end-of-arm gate"])]
    return dict(g, verdict=g["verdict"] if g["verdict"] != "PASS" else "END FAIL", soft=(g.get("soft") or []) + why)


def gate_line(arm, g):
    fr = " ".join(f"{k} {v}" for k, v in (g.get("free") or {}).items())
    return (f"==> gate {arm}: --spec {g.get('spec')} --spec-min-p {g.get('min_p')} --prefill {g.get('prefill')} (want {g['spec_want']}), "
            f"MMQ {g.get('mmq')}, resident {g.get('resident_pct')} %/{g.get('hit_experts')}, no loan {g.get('no_loan')}, borrows "
            f"{len(g.get('borrows') or [])}, chunk lines {len(g.get('chunk_lines') or [])}, drafter-in-VRAM {g.get('drafter_vram')}, "
            f"solo windows up to {g.get('captured_max')} (later {g.get('captured_late') or 'none'}), lanes {g.get('lanes')} of "
            f"{g.get('lanes_asked')} (final; estimate {g.get('lanes_est')}), lane graphs up to {g.get('lane_rows')} rows, MiB free with everything loaded: {fr or '?'} "
            f"(floor {g.get('min_free')})"
            + (f"; HARD: {'; '.join(g['hard'])}" if g["hard"] else "") + (f"; FULL GATE MISSED: {'; '.join(g['soft'])}" if g["soft"] else "")
            + f": {g['verdict']}")


# ---- the arms' numbers -------------------------------------------------------------------------------------------------
def load(d, arm):
    try:
        return json.loads(Path(d, arm, "spec.json").read_text())
    except (OSError, ValueError):
        return None


def load_gate(d, arm):
    try:
        return json.loads(Path(d, arm, "gate_spec.json").read_text())
    except (OSError, ValueError):
        return None


def med(v, d=None):
    v = [x for x in v if x is not None]
    if not v:
        return None
    m = statistics.median(v)
    return round(m, d) if d is not None else m


def gmean(v):
    return math.exp(sum(math.log(x) for x in v) / len(v)) if v and all(x and x > 0 for x in v) else None


METRICS = ("pu", "min", "ttft", "tpw", "mspw", "opw", "acc", "life")


def cells(res):
    """(size, n, task) -> {'reps': {rep: {metric: value}} over VALID reps, 'all', 'why'}"""
    out = {}
    for r in (res or {}).get("runs") or []:
        k = (r["size"], r["n"], r["task"])
        c = out.setdefault(k, {"reps": {}, "all": 0, "why": []})
        c["all"] += 1
        ev = r["eval"]
        if ev["valid"] and ev.get("per_user"):
            c["reps"][r["rep"]] = {"pu": ev["per_user"], "min": ev.get("min_user"), "tpw": ev.get("tpw"), "mspw": ev.get("mspw"),
                                   "opw": ev.get("opw"), "acc": ev.get("acc"),
                                   "ttft": med([s.get("ttft_s") for s in r["streams"]]),
                                   "life": med([s.get("life_tps") for s in r["streams"]]),
                                   "est": bool(ev.get("estimated"))}
        else:
            c["why"].append(f"r{r['rep']}: {'; '.join(ev['why'])[:140]}")
    return out


def cell_med(c, metric="pu"):
    return med([x.get(metric) for x in c["reps"].values()]) if c and c["reps"] else None


def paired(C, arms, k, metric="pu"):
    """rep-keyed pairing (Codex #23714): the reps valid in EVERY arm of `arms` -> ({arm: median over those reps}, reps);
    None when fewer than MIN_COMMON_REPS"""
    if any(k not in C.get(a, {}) for a in arms):
        return None, []
    reps = sorted(set.intersection(*[set(C[a][k]["reps"]) for a in arms]))
    if len(reps) < MIN_COMMON_REPS:
        return None, reps
    v = {a: med([C[a][k]["reps"][r].get(metric) for r in reps]) for a in arms}
    return (v if all(x is not None for x in v.values()) else None), reps


def planned(res):
    """the planned cells (size, n, task), the long pair cell last"""
    a = (res or {}).get("args") or {}
    sizes = [int(x) for x in str(a.get("sizes", "10240,32768")).split(",") if x.strip()]
    users = [int(x) for x in str(a.get("users", "1,2,4")).split(",") if x.strip()]
    tasks = [x for x in str(a.get("tasks", "prose,code,tool")).split(",") if x.strip()]
    sk = {x.strip() for x in str(a.get("skip_cells", "") or "").split(",") if x.strip() and x.strip() != "none"}
    lg = int(a.get("long") or 0)
    lt = [x for x in str(a.get("long_tasks", "") or "").split(",") if x.strip()] if lg else []
    return [(s, n, t) for s in sizes for n in users if f"{s}x{n}" not in sk for t in tasks] + [(lg, 1, t) for t in lt]


def long_size(plan):
    """the long pair cell's size: the size that only has 1-user cells of a subset of tasks, after the others"""
    a = [k[0] for k in plan]
    if not a:
        return None
    last = a[-1]
    return last if all(k[1] == 1 for k in plan if k[0] == last) and len({k[0] for k in plan}) > 1 else None


def level_cells(plan, task, U):
    lg = long_size(plan)
    return [k for k in plan if k[1] == U and k[2] == task and k[0] != lg]


def score(C, arms, keys, metric="pu"):
    """geomean over the cells of `keys` that pair in EVERY arm -> ({arm: score}, the cells used)"""
    used, vals = [], {a: [] for a in arms}
    for k in keys:
        v, _ = paired(C, arms, k, metric)
        if v:
            used.append(k)
            for a in arms:
                vals[a].append(v[a])
    return {a: gmean(vals[a]) for a in arms}, used


def pct(x):
    return "n/a" if x is None else f"{x * 100:+.1f} %"


def est_reps(C, arms, keys):
    """over the cells of `keys` that pair: (paired reps in which some arm's run used a MIXED line's estimate, paired reps)"""
    e = n = 0
    for k in keys:
        v, reps = paired(C, arms, k)
        if v:
            n += len(reps)
            e += sum(1 for r in reps if any(C[a][k]["reps"][r].get("est") for a in arms))
    return e, n


def conditions(C, arm, plan):
    """the pre-registered checks for one test arm -> [(name, status PASS | FAIL | INC | INFO, text, group)] and the numbers;
    group 'primary' (1 user + TTFT), 'multi' (the 2 / 4-user guard), 'long' (the ~100K pair, INFO)"""
    out, nums = [], {}
    arms = (arm,) + REF
    for U in sorted({k[1] for k in plan}):
        for t in TASKS:
            keys = level_cells(plan, t, U)
            if not keys:
                continue
            sc, used = score(C, arms, keys)
            need = math.ceil(2 * len(keys) / 3)
            ref = max([sc[r] for r in REF if sc[r]] or [0]) or None
            drift = (sc["S4b"] / sc["S4"] - 1) if sc.get("S4") and sc.get("S4b") else None
            gain = (sc[arm] / ref - 1) if sc.get(arm) and ref else None
            ne, nr = est_reps(C, arms, keys)
            nums[(t, U)] = {"score": sc, "used": len(used), "planned": len(keys), "drift": drift, "gain": gain, "est": ne, "reps": nr}
            name = f"{t} {U}u"
            if U == 1:
                grp = "primary"
                lim, kind = (GAIN_MIN, "gain") if t in GAIN_TASKS else (-REG_MAX, "reg")
            elif U in MULTI_U:
                grp, lim, kind = "multi", -REG_MAX, "reg"
            else:
                continue
            txt = (f"{name} {pct(gain)} ({len(used)}/{len(keys)} cells, drift {pct(drift)}"
                   + (f", estimated in {ne} of {nr} paired reps" if ne else "") + ")")
            if len(used) < need:
                out.append((name, "INC", txt + f": < {need} cells paired with >= {MIN_COMMON_REPS} common reps", grp))
            elif drift is None or abs(drift) > DRIFT_MAX:
                out.append((name, "INC", txt + f": drift > {int(DRIFT_MAX * 100)} %", grp))
            elif gain is None or gain < lim:
                out.append((name, "FAIL", txt + (f" < +{int(GAIN_MIN * 100)} %" if kind == "gain" else f": regression > {int(REG_MAX * 100)} %"), grp))
            else:
                out.append((name, "PASS", txt, grp))
    # TTFT (round 3: the PRIMARY 1-user cells, the long pair included): geomean of the paired median TTFT
    one = [k for k in plan if k[1] == 1]
    sc, used = score(C, arms, one, "ttft")
    ref = min([sc[r] for r in REF if sc[r]] or [0]) or None
    drift = (sc["S4b"] / sc["S4"] - 1) if sc.get("S4") and sc.get("S4b") else None
    reg = (sc[arm] / ref - 1) if sc.get(arm) and ref else None
    nums["ttft"] = {"score": sc, "used": len(used), "planned": len(one), "drift": drift, "reg": reg}
    txt = f"TTFT 1u {pct(reg)} vs min(S4, S4b) ({len(used)}/{len(one)} cells, drift {pct(drift)})"
    if len(used) < math.ceil(2 * len(one) / 3):
        out.append(("ttft", "INC", txt + ": too few paired cells", "primary"))
    elif drift is None or abs(drift) > DRIFT_MAX:
        out.append(("ttft", "INC", txt + f": drift > {int(DRIFT_MAX * 100)} %", "primary"))
    elif reg is None or reg > TTFT_MAX:
        out.append(("ttft", "FAIL", txt + f": regression > {int(TTFT_MAX * 100)} %", "primary"))
    else:
        out.append(("ttft", "PASS", txt, "primary"))
    # the ~100K pair (INFO): per task gain vs max(S4, S4b) over the paired reps
    lg = long_size(plan)
    for k in [k for k in plan if lg and k[0] == lg]:
        v, reps = paired(C, arms, k)
        g = (v[arm] / max(v["S4"], v["S4b"]) - 1) if v else None
        nums[("long", k[2])] = {"gain": g, "reps": reps}
        out.append((f"long {k[2]}", "INFO", f"~{lg // 1024}K {k[2]} {pct(g)} (reps {reps})", "long"))
    return out, nums


def readout(C, G, arm, plan, pset_ok=True):
    """the pre-registered rule for one test arm (round 3) -> (verdict, why, conditions, numbers, notes).  PRIMARY (1 user,
    TTFT, gates, manifest) decides CANDIDATE / NOT / INCONCLUSIVE; the 2 / 4-user GUARD: a decidable regression > 3 % ->
    NOT A CANDIDATE, a level not decidable -> 'CANDIDATE (1 user); multi-user unproven'; notes: the ~100K pair regressing
    > 3 % (INFO, named in the verdict text)"""
    if any(r not in C for r in REF):
        return "INCONCLUSIVE", ["an S4 reference arm was not measured"], [], {}, []
    conds, nums = conditions(C, arm, plan)
    pre = []
    for r in REF:
        if (G.get(r) or {}).get("verdict") != "PASS":
            pre.append(f"reference {r} gate {(G.get(r) or {}).get('verdict', 'missing')}")
    if not pset_ok:
        pre.append("this arm, S4 and S4b did not use the same prompt manifest (sha256)")
    g = G.get(arm) or {}
    fails = [c[2] for c in conds if c[1] == "FAIL"]
    if g.get("verdict") != "PASS":
        fails.append(f"gate {g.get('verdict', 'missing')} (boot + end of arm): {'; '.join((g.get('hard') or []) + (g.get('soft') or [])) or 'no gate'}")
    incs = [c[2] for c in conds if c[1] == "INC" and c[3] == "primary"]
    minc = [c[2] for c in conds if c[1] == "INC" and c[3] == "multi"]
    notes = [f"~100K pair regresses > {int(REG_MAX * 100)} %: {c[2]}" for c in conds
             if c[3] == "long" and (nums.get(("long", c[0][5:])) or {}).get("gain") is not None
             and nums[("long", c[0][5:])]["gain"] < -REG_MAX]
    if pre:
        return "INCONCLUSIVE", pre + fails + incs + minc, conds, nums, notes
    if fails:
        return "NOT A CANDIDATE", fails + incs + minc, conds, nums, notes
    if incs:
        return "INCONCLUSIVE", incs + minc, conds, nums, notes
    if minc:
        return UNPROVEN, ["multi-user not decidable: " + "; ".join(minc)], conds, nums, notes
    return "CANDIDATE", [], conds, nums, notes


# ---- identity ----------------------------------------------------------------------------------------------------------
def replies(res):
    """(rep, size, n, task, user) -> (sha, finish, completion tokens, text) for every stream that ended without an error"""
    out = {}
    for r in (res or {}).get("runs") or []:
        for s in r["streams"]:
            if s.get("sha") and s.get("completion_tokens") and not s.get("err"):
                out[(r["rep"], r["size"], r["n"], r["task"], s["user"])] = (s["sha"], s.get("finish"), s.get("completion_tokens"),
                                                                           s.get("text") or "")
    return out


def planned_keys(res):
    return [tuple(k) for k in (res or {}).get("planned_keys") or []]


def ident(A, B, keys):
    """over ALL planned request keys: compared, differ (sha, finish or length), not compared, median first differing
    character, verdict"""
    cmp_ = [k for k in keys if k in A and k in B]
    d = [k for k in cmp_ if A[k][:3] != B[k][:3]]
    fd = []
    for k in d:
        x, y = A[k][3], B[k][3]
        fd.append(next((i for i, (p, q) in enumerate(zip(x, y)) if p != q), min(len(x), len(y))))
    v = ("INCONCLUSIVE (0 compared)" if not cmp_ else "NOT byte-identical" if d else
         "byte-identical" if len(cmp_) == len(keys) else f"no difference in the {len(cmp_)} compared, INCOMPLETE")
    return {"planned": len(keys), "compared": len(cmp_), "differ": len(d), "missing": len(keys) - len(cmp_),
            "first_diff": int(statistics.median(fd)) if fd else None, "verdict": v}


def ident_txt(x):
    return (f"{x['differ']} of {x['compared']} compared differ (of {x['planned']} planned, {x['missing']} not compared; median "
            f"first difference at char {x['first_diff']}): {x['verdict']}")


# ---- summary -----------------------------------------------------------------------------------------------------------
def fmt(v, d=1):
    return "-" if v is None else f"{v:.{d}f}"


def summary(d, arms):
    R = {a: load(d, a) for a in arms}
    G = {a: load_gate(d, a) for a in arms}
    E = {}
    for a in arms:
        try:
            E[a] = end_gate(Path(d, a, "engine.log").read_text(errors="replace"))
        except OSError:
            E[a] = {"verdict": "FAIL", "fail": ["no engine.log"], "starts": None, "lanes_ran": None}
    have = [a for a in arms if R[a]]
    ref_res = next((R[a] for a in REF if R.get(a)), None) or next((R[a] for a in have), None)
    plan = planned(ref_res)
    keys = planned_keys(ref_res)
    lg = long_size(plan)
    C = {a: cells(R[a]) for a in have}
    S = {a: replies(R[a]) for a in have}
    say(f"# spec window summary ({d})\n")
    say("DIAGNOSTIC: --spec 3 / 4 / 5 / 6 / 7 on production's exe + config (only --spec's value changed). Per-stream decode = the "
        "engine's own counters (1 user: the request's prompt line; 2 / 4 users: each lane slot's own tokens over the overlap "
        "lines, in which all N lane slots generated; MIXED lines via their estimated all-N part, 'est' = reps that used one). "
        "Readout (round 3): 1 user primary, 2 / 4 users a guard. No deploy decision.\n")
    say("## Boot gates (full gate: README-spec.md 'Gates per arm')\n")
    for a in arms:
        g = G.get(a)
        if not g:
            say(f"==> gate {a}: no gate_spec.json (arm not run or not booted) FAIL")
            continue
        say(gate_line(a, g))
        say(end_line(a, E[a]))
        peak = {}
        for m in (R.get(a) or {}).get("mem") or []:
            for x in m.get("gpus", []):
                peak[x["gpu"]] = max(peak.get(x["gpu"], 0), x["used_mib"])
        if peak:
            say(f"    {a}: VRAM used (nvidia-smi, max of the snapshots) " + " ".join(f"G{k} {v} MiB" for k, v in sorted(peak.items())))
    say("")
    for a in arms:
        r = R.get(a)
        if not r:
            say(f"==> runs {a}: no spec.json (not measured)")
            continue
        nv = sum(1 for x in r["runs"] if x["eval"]["valid"])
        say(f"==> runs {a}: {len(r['runs'])} runs, {nv} valid{' (PARTIAL: ' + ', '.join(r.get('trimmed') or []) + ')' if r.get('partial') else ''}"
            f", prompt manifest {str(r.get('pset_sha256'))[:12]}, tool cell {r.get('tool_mode') or '?'}, CUDA error lines "
            f"{len(r.get('err_lines') or [])}")
    ps = {str((R[a] or {}).get("pset_sha256")) for a in have}
    # per arm (Codex #23726 c): an arm that failed or was skipped does not touch the others' readouts; the manifest check of
    # arm X is X == S4 == S4b
    psx = lambda a: str((R.get(a) or {}).get("pset_sha256"))   # noqa: E731
    GE = {a: with_end(G.get(a), E.get(a)) for a in arms}
    say(f"==> (global) prompt manifest identical in every arm: {'PASS' if len(ps) == 1 else 'FAIL ' + str(sorted(ps))}"
        f"{'' if len(have) == len(arms) else ' (not every arm measured: ' + ', '.join(a for a in arms if a not in have) + ')'}")
    for U in sorted({k[1] for k in plan}):
        ks = [k for k in plan if k[1] == U]
        say(f"\n## {U} user(s): per-stream decode tok/s (median of the valid reps; engine counters)\n")
        say("| arm | " + " | ".join(f"{k[0] // 1024}K {k[2]}" for k in ks) + " | TTFT s (median) |")
        say("|---|" + "---|" * (len(ks) + 1))
        for a in have:
            c = C[a]
            row = [fmt(cell_med(c[k])) + f" ({len(c[k]['reps'])}/{c[k]['all']}"
                   + (f", {sum(1 for x in c[k]['reps'].values() if x.get('est'))} est" if any(x.get("est") for x in c[k]["reps"].values()) else "")
                   + ")" if k in c else "-" for k in ks]
            say(f"| {a} | " + " | ".join(row) + f" | {fmt(med([cell_med(c[k], 'ttft') for k in ks if k in c]), 3)} |")
        say(f"\n{U} user(s): tokens per window / ms per window / drafts offered per window (medians; engine counters)\n")
        say("| arm | " + " | ".join(f"{k[0] // 1024}K {k[2]}" for k in ks) + " |")
        say("|---|" + "---|" * len(ks))
        wl = []
        for a in have:
            c = C[a]
            say(f"| {a} | " + " | ".join(f"{fmt(cell_med(c[k], 'tpw'), 2)} / {fmt(cell_med(c[k], 'mspw'), 1)} / {fmt(cell_med(c[k], 'opw'), 2)}"
                                         if k in c else "-" for k in ks) + " |")
            wl.append(f"==> windows {a} {U}u (tok/w ms/w off/w): " + ", ".join(
                f"{k[0] // 1024}K {k[2]} {fmt(cell_med(c[k], 'tpw'), 2)} {fmt(cell_med(c[k], 'mspw'), 1)} {fmt(cell_med(c[k], 'opw'), 2)}"
                for k in ks if k in c))
        say("")
        for x in wl:
            say(x)
        for a in have:
            inv = [f"{k[0] // 1024}K {k[2]}: " + " / ".join(C[a][k]["why"]) for k in ks if k in C[a] and C[a][k]["why"]]
            for x in inv[:6]:
                say(f"    INVALID {a} {U}u {x[:300]}")
        if all(r in C for r in REF):
            dr = []
            for k in ks:
                v, reps = paired(C, REF, k)
                if v:
                    dr.append(f"{k[0] // 1024}K {k[2]} {pct(v['S4b'] / v['S4'] - 1)}")
            say(f"\n==> drift S4b vs S4 at {U} user(s), per cell (paired reps): {', '.join(dr) or 'n/a'}")
    say("\n## Readout (pre-registered, README-spec.md)\n")
    for a in arms:
        if a in REF:
            continue
        if a not in C:
            say(f"==> readout {a}: not measured: INCONCLUSIVE")
            continue
        v, why, conds, nums, notes = readout(C, GE, a, plan, all(r in R and R[r] for r in REF) and psx(a) == psx("S4") == psx("S4b"))
        if v in ("CANDIDATE", UNPROVEN):
            ids = {r: ident(S[a], S[r], keys) for r in REF if r in S}
            if any(x["verdict"] != "byte-identical" for x in ids.values()) or len(ids) < 2:
                v += (", NON-EXACT or UNPROVEN (" + "; ".join(f"vs {r}: {x['differ']} of {x['compared']} differ, "
                                                             f"{x['missing']} not compared" for r, x in ids.items())
                      + "): owner approval needed")
            else:
                v += " (byte-identical to both S4 arms)"
        say(f"==> readout {a}: {v}" + (f" [NOTE: {'; '.join(notes)}]" if notes else "")
            + (f" (because: {'; '.join(why)})" if why else "")
            + "; primary: " + "; ".join(f"{c[2]} {c[1]}" for c in conds if c[3] == "primary")
            + "; multi-user guard: " + ("; ".join(f"{c[2]} {c[1]}" for c in conds if c[3] == "multi") or "none planned")
            + "; long (INFO): " + ("; ".join(c[2] for c in conds if c[3] == "long") or "none"))
    if lg:
        say(f"\n## Long pair cell ~{lg // 1024}K, 1 user (INFO, pre-registered: reported, not part of the rule)\n")
        for a in arms:
            if a in REF or a not in C:
                continue
            p = []
            for k in [k for k in plan if k[0] == lg]:
                v, reps = paired(C, (a,) + REF, k)
                if v:
                    ref = max(v["S4"], v["S4b"])
                    p.append(f"{k[2]} {pct(v[a] / ref - 1)} ({v[a]:.1f} vs max(S4 {v['S4']:.1f}, S4b {v['S4b']:.1f}), drift "
                             f"{pct(v['S4b'] / v['S4'] - 1)}, reps {reps})")
                else:
                    p.append(f"{k[2]} n/a (common valid reps {reps})")
            say(f"==> long {a}: " + "; ".join(p))
    say("\n## Identity (over ALL planned requests: reply sha256 + finish reason + completion length; same prompt, user, rep)\n")
    if all(r in S for r in REF):
        say(f"==> identity floor S4b vs S4: {ident_txt(ident(S['S4'], S['S4b'], keys))} INFO")
    for a in arms:
        if a in REF or a not in S:
            continue
        p = [f"vs {r}: {ident_txt(ident(S[a], S[r], keys))}" for r in REF if r in S]
        say(f"==> identity {a}: {'; '.join(p) or 'INCONCLUSIVE (no S4 reference)'}")
    return 0


# ---- synthetic arms (the self-tests: this one and window-spec.sh's) -----------------------------------------------------
SIZES, LONG = (10240, 32768), 102400
PLAN_DEFAULT = [(s, n, t) for s in SIZES for n in (1, 2, 4) for t in TASKS] + [(LONG, 1, "prose"), (LONG, 1, "code")]
ARGS_DEFAULT = {"sizes": "10240,32768", "users": "1,2,4", "tasks": "prose,code,tool", "skip_cells": "none", "long": LONG,
                "long_tasks": "prose,code", "reps": 3}
REAL_LOG = Path("/media/raid0/StrataQ38FN/linux/results/w200k-window-20261205-145756/PROD/engine.log")


def synth_res(f, inval=(), sha=lambda k: "a", ttft=0.2, pset="p", reps_ok=None, est=()):
    """f(n, task, size) -> the decode factor; inval: cells invalid in every rep; reps_ok: {cell: valid reps}; est: cells
    whose runs used a MIXED line's estimate"""
    runs = []
    for rep in range(3):
        for s, n, t in PLAN_DEFAULT:
            base = {1: 150.0, 2: 80.0, 4: 50.0}[n] * f(n, t, s)
            v = (s, n, t) not in inval and (reps_ok is None or rep in reps_ok.get((s, n, t), (0, 1, 2)))
            runs.append({"rep": rep, "size": s, "n": n, "task": t,
                         "eval": {"valid": v, "per_user": base * (1 + 0.001 * rep), "min_user": base, "acc": 0.7, "tpw": 2.5,
                                  "mspw": 16.0, "opw": 3.0, "why": [] if v else ["x"], "estimated": (s, n, t) in est},
                         "streams": [{"user": u, "sha": sha((rep, s, n, t, u)), "text": "abc" + sha((rep, s, n, t, u)),
                                      "finish": "length", "completion_tokens": 256, "ttft_s": ttft, "life_tps": base} for u in range(n)]})
    keys = [[r, s, n, t, u] for r in range(3) for s, n, t in PLAN_DEFAULT for u in range(n)]
    return {"args": dict(ARGS_DEFAULT), "runs": runs, "pset_sha256": pset, "planned_keys": keys, "tool_mode": "json-in-text",
            "mem": [{"gpus": [{"gpu": i, "used_mib": 22000 + i} for i in range(4)]}]}


def F(one=None, two=None, four=None, prose=1.0, default=1.0):
    """a decode-factor function: code / tool at 1 / 2 users = one / two, prose at 1-2 users = prose, every task at 4 = four
    (the long pair cell is a 1-user cell)"""
    def f(n, t, s):
        if n == 4:
            return four if four is not None else default
        if t == "prose":
            return prose
        return {1: one, 2: two}[n] if (one is not None and two is not None) else default
    return f


SYNTH = {"S4": (F(), "a", 0.2), "S4b": (F(default=1.01), "a", 0.2),
         "S5": (F(1.08, 1.07, 0.99, 1.0), "b", 0.2),          # CANDIDATE (replies differ in rep 0's 2-user runs: NON-EXACT)
         "S6": (F(1.08, 0.95, 1.0, 1.0), "a", 0.2),           # NOT: code / tool -5 % at 2 users (the multi-user guard)
         "S3": (F(1.10, 1.10, 0.95, 1.0), "a", 0.2),          # NOT: -6 % at 4 users
         "S7": (F(1.10, 1.10, 1.0, 0.95), "a", 0.2)}          # NOT: prose -6 %


def synth(d):
    """a window dir with six synthetic arms; gates on the REAL production log (variants per --spec)"""
    t = REAL_LOG.read_text(errors="replace")
    for a, (f, x, tt) in SYNTH.items():
        Path(d, a).mkdir(parents=True, exist_ok=True)
        Path(d, a, "spec.json").write_text(json.dumps(synth_res(f, sha=lambda k, x=x: x if k[0] == 0 and k[2] == 2 else "a", ttft=tt)))
        sp = {"S3": 3, "S5": 5, "S6": 6, "S7": 7}.get(a, 4)
        Path(d, a, "gate_spec.json").write_text(json.dumps(gate(spec_variant(t, sp), sp, prefill="512")))
        Path(d, a, "engine.log").write_text(spec_variant(t, sp))


def spec_variant(t, sp):
    return t.replace("--spec 4 ", f"--spec {sp} ").replace("(up to 4 rows)", f"(up to {sp} rows)").replace(
        "captured the 6-token", f"captured the {min(sp + 2, 8)}-token")


# ---- self-test ---------------------------------------------------------------------------------------------------------
def self_test():
    bad = []

    def chk(c, why):
        if not c:
            bad.append(why)

    try:
        t = REAL_LOG.read_text(errors="replace")
        g = gate(t, 4, prefill="512")
        chk(g["verdict"] == "PASS" and g["spec"] == 4 and g["min_p"] == 0.5 and g["captured_max"] == 6 and g["lanes"] == 4
            and g["lane_rows"] == 4 and len(g["free"]) == 4 and g["free"]["CUDA1"] == 1407 and g["mmq"] == "48 of 48"
            and g["resident_pct"] == 100 and g["hit_experts"] == 24576 and g["no_loan"] == [0, 1, 2, 3] and not g["borrows"]
            and not g["chunk_lines"] and g["drafter_vram"] == 0 and g["prefill"] == "512", f"real log gate: {g['hard']} {g['soft']}")
        g5 = gate(t, 5)
        chk(g5["verdict"] == "FAIL" and any("--spec 4, want 5" in x for x in g5["hard"]) and any("want 5" in x for x in g5["hard"][1:]),
            f"real log as spec 5: {g5['hard']}")
        g7 = gate(spec_variant(t, 7), 7, prefill="512")
        chk(g7["verdict"] == "PASS" and g7["captured_max"] == 8, f"spec 7 variant: {g7['hard']} {g7['soft']} {g7['info']}")
        t6 = spec_variant(t, 6)
        t3 = t6.replace("-> 4 lanes (of 4 asked)", "-> 3 lanes (of 4 asked)").replace(
            "CUDA1: 1407 MiB of VRAM free with everything loaded", "CUDA1: 1000 MiB of VRAM free with everything loaded")
        g3 = gate(t3, 6, prefill="512")
        chk(g3["verdict"] == "SOFT" and len(g3["soft"]) == 2, f"3 lanes + 1000 MiB (< 1100 floor): {g3['soft']}")
        toff = t6.replace("-> 4 lanes (of 4 asked)", "-> 1 lane (of 4 asked)\nstrata serve: WARNING: STRATA_SPEC_LANES is off: too little VRAM")
        toff = re.sub(r"strata serve: STRATA_SPEC_LANES=4: the lane(s' window| verifiers).*\n", "", toff)
        go = gate(toff, 6)
        chk(go["verdict"] == "SOFT" and go["lanes"] == 0 and go["lanes_est"] == 1 and not go["hard"], f"lanes off: {go['hard']} {go['soft']}")
        # Codex #23720: the estimate says 4, the capture leaves 3 (the top lane goes): the FINAL count fails the full gate
        t43 = t6.replace("strata serve: STRATA_SPEC_LANES=4: the lane verifiers,",
                         "strata serve: STRATA_SPEC_LANES: free after 4 lanes: CUDA1 700 MiB - below 768 + 141 MiB: lane 3 goes\n"
                         "strata serve: STRATA_SPEC_LANES=3: the lane verifiers,")
        g43 = gate(t43, 6, prefill="512")
        chk(g43["verdict"] == "SOFT" and g43["lanes_est"] == 4 and g43["lanes"] == 3 and g43["lanes_dropped"] == [3]
            and len(g43["soft"]) == 1 and "lanes 3 of 4" in g43["soft"][0], f"estimate 4 / final 3: {g43['verdict']} {g43['soft']}")
        chk(g["lanes_est"] == 4 and g["lanes"] == 4 and not g["lanes_dropped"], "real log: estimate 4, final 4")
        # the END-OF-ARM gate (Codex #23726 b) over the whole log: the real log PASS; each late event on its own FAIL
        e = end_gate(t)
        chk(e["verdict"] == "PASS" and e["lanes_ran"] > 0, f"end gate on the real log: {e}")
        for name, tail in (
                ("restart", "[strata] engine started: x --spec 4 --spec-min-p 0.5\n"),
                ("warning", "strata serve: WARNING: the conversation tier is full\n"),
                ("lane off", "strata batch: WARNING: STRATA_SPEC_LANES is off from here: the lanes' graphs: x\n"),
                ("lanes wait", "strata batch: STRATA_SPEC_LANES: the lanes wait (experts are out of VRAM (a loan, a shrink or a swap)); the batch windows go on\n"),
                ("lane error", "strata batch: STRATA_SPEC_LANES: an event wait failed\n"),
                ("drafter", "strata batch: STRATA_SPEC_LANES: a drafter catch-up failed (x); that lane drafts y\n"),
                ("borrow", "strata serve: the prompt path borrows 96 CUDA0 cache slots (1.20 GiB)\n"),
                ("loan", "strata serve: the loan for a chunk of 512 tokens (40 slots) is larger than the x\n")):
            ex = end_gate(t + tail)
            want = {"restart": "engine starts", "warning": "WARNING", "borrow": "borrow", "loan": "loan"}.get(name, "lane problem")
            chk(ex["verdict"] == "FAIL" and any(want in f for f in ex["fail"]), f"end gate {name}: {ex['fail']}")
        chk(end_gate("")["verdict"] == "FAIL", "end gate: no log")
        # each full-gate item on its own
        for name, tv, kw in (
                ("loan", t6.replace("CUDA2 keeps its own prompt buffers", "CUDA2 lends"), {}),
                ("borrow", t6.replace("strata serve: layer split: 100%", "strata serve: the prompt path borrows 96 CUDA0 cache slots (1.20 GiB)\nstrata serve: layer split: 100%"), {}),
                ("resident", t6.replace("layer split: 100% of the experts resident", "layer split: 97% of the experts resident"), {}),
                ("chunk", t6.replace("strata serve: layer split: 100%", "strata serve: prompt chunk 512 -> 256 tokens so its buffers fit in x\nstrata serve: layer split: 100%"), {}),
                ("drafter", t6.replace("strata serve: layer split: 100%", "strata mtp: no pinned RAM left for the draft layer's K/V copy; keeping it in VRAM\nstrata serve: layer split: 100%"), {}),
                ("prefill", t6, {"prefill": "1024"}),
                ("restart", t6 + "\n[strata] engine started: x --spec 6 --spec-min-p 0.5\n", {})):
            gx = gate(tv, 6, **kw)
            chk(gx["verdict"] == "SOFT" and len(gx["soft"]) == 1, f"full gate item {name}: {gx['verdict']} {gx['soft']}")
        gm = gate(t6.replace(": 48 of 48 layers", ": 15 of 48 layers"), 6)
        chk(gm["verdict"] == "FAIL" and any("MMQ" in x for x in gm["hard"]), f"MMQ 15 of 48: {gm['hard']}")
        chk(gate_line("S4", g).endswith(": PASS"), "gate_line")
        # "too few cache slots to borrow" (production's own line) is not a borrow
        chk(R_BORROW.search("strata serve: the prompt path allocates its own buffers (too few cache slots to borrow)") is None, "borrow regex")
    except OSError as e:
        bad.append(f"real log {REAL_LOG}: {e}")
    # readout on synthetic arms
    plan = PLAN_DEFAULT
    gp = {"verdict": "PASS", "hard": [], "soft": []}
    R = {a: synth_res(f, ttft=tt) for a, (f, _, tt) in SYNTH.items()}
    C = {a: cells(r) for a, r in R.items()}
    G = {a: gp for a in R}
    chk(long_size(plan) == LONG and level_cells(plan, "code", 1) == [(10240, 1, "code"), (32768, 1, "code")], "plan / long cell")
    v = {a: readout(C, G, a, plan) for a in ("S5", "S6", "S3", "S7")}
    chk(v["S5"][0] == "CANDIDATE", f"S5 code/tool +8/+7, prose 0, 4u -1 %: {v['S5'][:2]}")
    chk(v["S6"][0] == "NOT A CANDIDATE" and any("code 2u" in w and "regression" in w for w in v["S6"][1])
        and any("tool 2u" in w and "regression" in w for w in v["S6"][1]) and len(v["S6"][1]) == 2,
        f"S6 -5 % at 2 users (decidable guard regression -> NOT): {v['S6'][:2]}")
    chk(v["S3"][0] == "NOT A CANDIDATE" and sum("4u" in w and "regression" in w for w in v["S3"][1]) == 3, f"S3 4 users -6 %: {v['S3'][:2]}")
    chk(v["S7"][0] == "NOT A CANDIDATE" and any("prose 1u" in w for w in v["S7"][1]) and any("prose 2u" in w for w in v["S7"][1]),
        f"S7 prose -6 %: {v['S7'][:2]}")
    chk(abs(v["S5"][3][("code", 1)]["gain"] - (1.08 / 1.01 - 1)) < 2e-3, "gain vs max(S4, S4b)")
    # round 3: 2 users only a guard - +3 % at 2 users (no +5 %) is a candidate; a prose regression at 1 user alone -> NOT
    C3 = dict(C, X=cells(synth_res(F(1.08, 1.03, 1.0, 1.0))))
    chk(readout(C3, dict(G, X=gp), "X", plan)[0] == "CANDIDATE", "round 3: +3 % at 2 users is no longer needed to be +5 %")
    C3 = dict(C, X=cells(synth_res(lambda n, t, s: 0.96 if (t == "prose" and n == 1) else 1.08 if n == 1 else 1.0)))
    r3_ = readout(C3, dict(G, X=gp), "X", plan)
    chk(r3_[0] == "NOT A CANDIDATE" and r3_[1] == [c for c in r3_[1] if "prose 1u" in c] and len(r3_[1]) == 1, f"prose 1u -4 %: {r3_[:2]}")
    # multi-user unproven: S5's 2-user cells invalid in every arm-rep of S5 -> 2u levels not decidable, 1 user decides
    m2 = [k_ for k_ in PLAN_DEFAULT if k_[1] == 2]
    Cu = dict(C, S5=cells(synth_res(SYNTH["S5"][0], inval=m2)))
    ru = readout(Cu, G, "S5", plan)
    chk(ru[0] == UNPROVEN and len(ru[1]) == 1 and "prose 2u" in ru[1][0] and "code 2u" in ru[1][0] and "4u" not in ru[1][0],
        f"2 users undecidable -> {UNPROVEN}: {ru[:2]}")
    # ... a 4-user drift > 5 % (S4b at 4 users +8 %) -> unproven too; with a decidable 2-user regression -> NOT
    S4b4 = cells(synth_res(lambda n, t, s: 1.08 if n == 4 else 1.01))
    chk(readout(dict(C, S4b=S4b4), G, "S5", plan)[0] == UNPROVEN, "4-user drift -> multi-user unproven")
    chk(readout(dict(C, S4b=S4b4, S5=cells(synth_res(F(1.08, 0.95, 0.99, 1.0)))), G, "S5", plan)[0] == "NOT A CANDIDATE",
        "4u undecidable + 2u regression -> NOT")
    # ... an S4 / S4b gate failure stays INCONCLUSIVE, unproven or not; a primary level undecidable -> INCONCLUSIVE
    chk(readout(Cu, dict(G, S4={"verdict": "SOFT", "hard": [], "soft": ["x"]}), "S5", plan)[0] == "INCONCLUSIVE"
        and readout(Cu, dict(G, S4b=with_end(gp, {"verdict": "FAIL", "fail": ["late"]})), "S5", plan)[0] == "INCONCLUSIVE",
        "S4 / S4b gate failure -> INCONCLUSIVE (not unproven)")
    chk(readout(dict(C, S5=cells(synth_res(SYNTH["S5"][0], inval=[(10240, 1, "tool"), (32768, 1, "tool")]))), G, "S5", plan)[0]
        == "INCONCLUSIVE", "a 1-user level undecidable -> INCONCLUSIVE")
    # estimated label: S5's 4-user cells from MIXED estimates -> named in the 4u checks
    re_ = readout(dict(C, S5=cells(synth_res(SYNTH["S5"][0], est=[k_ for k_ in PLAN_DEFAULT if k_[1] == 4]))), G, "S5", plan)
    chk(re_[0] == "CANDIDATE" and all("estimated in 6 of 6 paired reps" in c[2] for c in re_[2] if c[0].endswith("4u"))
        and not any("estimated" in c[2] for c in re_[2] if c[0].endswith("2u")), f"estimated label: {[c[2] for c in re_[2]]}")
    # the ~100K pair: -5 % in code is INFO, named in the notes; the verdict stays CANDIDATE
    rl_ = readout(dict(C, S5=cells(synth_res(lambda n, t, s: 0.95 if s == LONG and t == "code" else SYNTH["S5"][0](n, t, s)))), G, "S5", plan)
    chk(rl_[0] == "CANDIDATE" and len(rl_[4]) == 1 and "~100K pair regresses" in rl_[4][0] and "code" in rl_[4][0]
        and not readout(C, G, "S5", plan)[4], f"long pair note: {rl_[0]} {rl_[4]}")
    # a gain only in code (tool flat) is not a candidate; prose alone up is not either
    Cx = dict(C, X=cells(synth_res(lambda n, t, s: 1.08 if t == "code" else 1.0)))
    chk(readout(Cx, dict(G, X=gp), "X", plan)[0] == "NOT A CANDIDATE", "code AND tool both needed")
    # gates: a soft arm gate -> NOT; a soft S4 / S4b gate or another manifest -> INCONCLUSIVE
    sg = {"verdict": "SOFT", "hard": [], "soft": ["lanes 3 of 4 asked"]}
    # a PASS boot gate with an END FAIL: never a candidate (test arm), every readout INCONCLUSIVE (a reference)
    ef = {"verdict": "FAIL", "fail": ["1 WARNING / LOW line(s) after the boot"]}
    chk(with_end(gp, {"verdict": "PASS"}) is gp and with_end(gp, ef)["verdict"] == "END FAIL", "with_end")
    chk(readout(C, dict(G, S5=with_end(gp, ef)), "S5", plan)[0] == "NOT A CANDIDATE", "end-of-arm FAIL -> never a candidate")
    chk(readout(C, dict(G, S4=with_end(gp, ef)), "S5", plan)[0] == "INCONCLUSIVE", "a reference's end FAIL -> INCONCLUSIVE")
    # Codex #23726 (c): S7 skipped / failed does not touch S5's readout
    C7 = {a: c_ for a, c_ in C.items() if a != "S7"}
    chk(readout(C7, {a: gp for a in C7}, "S5", plan)[0] == "CANDIDATE", "S7 not measured: S5 still a candidate")
    chk(readout(C, dict(G, S7=sg), "S5", plan)[0] == "CANDIDATE", "S7 gate missed: S5 still a candidate")
    chk(readout(C, dict(G, S5=sg), "S5", plan)[0] == "NOT A CANDIDATE", "a soft gate is never a candidate")
    chk(readout(C, dict(G, S4b=sg), "S5", plan)[0] == "INCONCLUSIVE", "a reference without its full gate -> INCONCLUSIVE")
    chk(readout(C, G, "S5", plan, pset_ok=False)[0] == "INCONCLUSIVE", "another prompt manifest -> INCONCLUSIVE")
    # drift (at 1 user: the primary -> INCONCLUSIVE)
    chk(readout(dict(C, S4b=cells(synth_res(F(default=1.08)))), G, "S5", plan)[0] == "INCONCLUSIVE", "drift 8 % -> inconclusive")
    # rep-keyed pairing: S5 valid only in reps 0, 1 and S4 only in reps 1, 2 of the 10K code 1-user cell -> 1 common rep -> that
    # level INCONCLUSIVE (Codex #23714); with reps {0, 1} vs {0, 1, 2}: 2 common -> counts
    k = (10240, 1, "code")
    C1 = dict(C, S5=cells(synth_res(SYNTH["S5"][0], reps_ok={k: (0, 1)})), S4=cells(synth_res(F(), reps_ok={k: (1, 2)})))
    r1 = readout(C1, G, "S5", plan)
    chk(r1[0] == "INCONCLUSIVE" and r1[3][("code", 1)]["used"] == 1, f"1 common rep -> inconclusive: {r1[:2]}")
    C2 = dict(C, S5=cells(synth_res(SYNTH["S5"][0], reps_ok={k: (0, 1)})))
    r2 = readout(C2, G, "S5", plan)
    chk(r2[0] == "CANDIDATE" and r2[3][("code", 1)]["used"] == 2, f"2 common reps -> counted: {r2[:2]}")
    # TTFT +10 % -> NOT; the same with S4b's TTFT drifting 10 % -> INCONCLUSIVE
    Ct = dict(C, S5=cells(synth_res(SYNTH["S5"][0], ttft=0.22)))
    rt = readout(Ct, G, "S5", plan)
    chk(rt[0] == "NOT A CANDIDATE" and any("TTFT" in w for w in rt[1]), f"TTFT +10 %: {rt[:2]}")
    chk(readout(dict(C, S4b=cells(synth_res(F(default=1.01), ttft=0.22))), G, "S5", plan)[0] == "INCONCLUSIVE", "TTFT drift -> inconclusive")
    # identity over all planned keys: differ / missing / zero compared
    keys = planned_keys(R["S4"])
    A = replies(R["S4"])
    B = replies(synth_res(F(), sha=lambda k: "b" if k[0] == 0 and k[2] == 1 else "a"))
    x = ident(A, B, keys)
    chk(x["compared"] == len(keys) == 132 and x["differ"] == 8 and x["first_diff"] == 3 and x["verdict"] == "NOT byte-identical", f"identity: {x}")
    Bm = dict(A)
    Bm.pop(keys[0])
    x = ident(A, Bm, keys)
    chk(x["verdict"].endswith("INCOMPLETE") and x["missing"] == 1, f"identity with a missing key: {x}")
    Bf = {k_: (v_[0], "stop", v_[2], v_[3]) if k_ == keys[1] else v_ for k_, v_ in A.items()}
    chk(ident(A, Bf, keys)["differ"] == 1, "a finish-reason difference counts")
    chk(ident(A, {}, keys)["verdict"].startswith("INCONCLUSIVE"), "0 compared -> INCONCLUSIVE, never byte-identical")
    chk(ident(A, dict(A), keys)["verdict"] == "byte-identical", "identical")
    # the summary on synthetic arms: S7 without spec.json and S6 with another manifest -> only they are INCONCLUSIVE; S5
    # (CANDIDATE, NON-EXACT) and S3 (NOT) stay; an S4b log that warns after the boot -> every readout INCONCLUSIVE
    import contextlib, io, shutil, tempfile
    td = tempfile.mkdtemp(prefix="spec-sum-")
    try:
        synth(td)
        Path(td, "S7", "spec.json").unlink()
        x = json.loads(Path(td, "S6", "spec.json").read_text())
        x["pset_sha256"] = "other"
        Path(td, "S6", "spec.json").write_text(json.dumps(x))

        def run_sum():
            b = io.StringIO()
            with contextlib.redirect_stdout(b):
                summary(td, ARMS_DEFAULT.split())
            return {ln.split(":")[0][len("==> readout "):]: ln for ln in b.getvalue().splitlines() if ln.startswith("==> readout ")}, b.getvalue()
        rl, out = run_sum()
        chk(rl["S5"].startswith("==> readout S5: CANDIDATE, NON-EXACT") and rl["S3"].startswith("==> readout S3: NOT A CANDIDATE")
            and rl["S7"] == "==> readout S7: not measured: INCONCLUSIVE" and rl["S6"].startswith("==> readout S6: INCONCLUSIVE")
            and "same prompt manifest" in rl["S6"] and "==> end gate S4 (whole arm log): starts 1" in out,
            f"summary with S7 skipped / S6 another manifest: {rl}")
        with open(Path(td, "S4b", "engine.log"), "a") as f:
            f.write("strata serve: WARNING: something late\n")
        rl, out = run_sum()
        chk(all(rl[a].startswith(f"==> readout {a}: INCONCLUSIVE") and "reference S4b gate END FAIL" in rl[a] for a in ("S5", "S3"))
            and "==> end gate S4b" in out and ": FAIL" in [ln for ln in out.splitlines() if ln.startswith("==> end gate S4b")][0][-6:],
            f"summary with S4b warning late: {rl}")
    finally:
        shutil.rmtree(td, ignore_errors=True)
    say(f"==> spec_summary self-test: {'; '.join(bad[:6]) + ' FAIL' if bad else 'full gate (real --spec 4 log + every item; FINAL lane count: estimate 4 / final 3 fails), end-of-arm gate (whole log: restart, WARNING, lane off / wait / error / drafter, borrow, loan), per-arm independence (S7 skipped, S6 other manifest), readout round 3 (1 user primary: code AND tool gain, prose / TTFT; 2 / 4-user guard: regression -> NOT, undecidable -> CANDIDATE (1 user) multi-user unproven, estimated label; ~100K note), drift, rep pairing, reference gates (-> INCONCLUSIVE), manifest, identity over planned keys PASS'}")
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", choices=("gate", "endgate", "summary", "synth"))
    ap.add_argument("--log")
    ap.add_argument("--spec", type=int)
    ap.add_argument("--min-p", type=float, default=0.5)
    ap.add_argument("--min-free", type=int, default=LOW_MIB)
    ap.add_argument("--prefill", default=None)
    ap.add_argument("--arm", default="?")
    ap.add_argument("--out")
    ap.add_argument("--dir")
    ap.add_argument("--arms", default=ARMS_DEFAULT)
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.cmd == "gate":
        try:
            t = Path(a.log).read_text(errors="replace")
        except (OSError, TypeError):
            t = ""
        g = gate(t, a.spec, a.min_p, a.min_free, a.prefill)
        if a.out:
            Path(a.out).write_text(json.dumps(g, indent=1))
        say(gate_line(a.arm, g))
        return {"PASS": 0, "SOFT": 3}.get(g["verdict"], 4)
    if a.cmd == "endgate":
        try:
            t = Path(a.log).read_text(errors="replace")
        except (OSError, TypeError):
            t = ""
        e = end_gate(t)
        if a.out:
            Path(a.out).write_text(json.dumps(e, indent=1))
        say(end_line(a.arm, e))
        return 0 if e["verdict"] == "PASS" else 3
    if a.cmd == "synth":
        synth(a.dir)
        return 0
    if a.cmd == "summary":
        return summary(a.dir, a.arms.split())
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())

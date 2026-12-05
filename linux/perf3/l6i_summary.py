#!/usr/bin/env python3
"""l6i_summary.py - the readout of the l6i window (window-l6i.sh, README-l6i.md; rules pre-registered 2026-12-05 before
any data of this window).  L6I = the log-only binary strata-212q50-l6i-067269c0 (branch g3-212-q50-l6i = production's l6
source 75c2f059 + 1 commit, patch linux/patches/v0.2.12-l6i/): it adds two log lines and changes no computation:
  'strata serve: read cuts: n=N resume=R parts=K [FROM-TO batched|windows KIND ck=ok|skip|fail ms=M ck_ms=C]...[ cancelled]'
      once per prompt read whose first part ends before the last prompt token (KIND reread|root|message|pin|turn|end,
      '+'-joined where cuts coincide)
  'strata batch: slot S give-back split: tokens=N total_ms=T copy_ms=C lane_ms=L lane_give=G discard_ms=D rest_ms=R'
      right after each 'gave back' line (which stays byte-identical)
Arms (all on production's l6 config; production's env already has STRATA_GIVEBACK_MOVE=1):
  BASE / BASE2  production's binary strata-212q50-l6-75c2f059 + config exactly (timed; drift band)
  L6I           the l6i binary, same env (timed)
  VL6I / HBASE  L6I / BASE + STRATA_STATE_HASH=1 (untimed: the STATE_HASH reference pair)
Per timed arm: speed sanity, the gb bench (l6s_giveback_bench.py run, unchanged: T2 turn / chain + full controls per
size, the sibling cell with the fixed recipe) and the message-cut workload (diag_bench.py pb, unchanged: an agentic turn
with a re-rendered assistant answer + a tool message, D >= 12K: the read is cut at the tool message).  Untimed arms: the
gb bench only (T2 + full controls, STATE_HASH).

Rules (README-l6i.md "Pre-registration"; the constants below, not to be changed after data):
  (c) identity   every planned identity key - T2 turn / chain replies (size, class, rep incl. the priming rep), sibling
                 A2 / A3 (size, rep), P-B requests (R, N, rep) - reply sha256 equal in BASE, L6I and BASE2: a difference
                 -> FAIL; a planned key missing in any of the three (not reached, error, no tokens) or no keys -> INCONCLUSIVE.
  (c) hash       VL6I vs HBASE over every expected key (gb.json args: T2 turn / chain, full A, sibling A2 / A3 when
                 planned): STATE_HASH every field but mtp, ple_prev included, each line by the bench's bounded picker
                 (|dL| <= 2); and the reply sha256 of the same keys.  The l6s window's (c) logic unchanged: a difference
                 or a value present in one arm only (setup valid there) -> FAIL; unreached / missing in both / a field
                 missing / a setup race / no pair (T2: no turn AND chain pair) -> INCONCLUSIVE.
  (b')           per class, p50 L6I <= max(p50 BASE, p50 BASE2) x 1.05 + 10 ms, else FAIL.  Classes: T2 turn / chain
                 prompt_ms and TTFT per size; the full give-back 'in X ms' (own-checkpoint fulls) per size; sibling A2 /
                 A3 TTFT and prompt_ms per size (counted reps); P-B prompt_ms and TTFT per (R, N).  A class without a value
                 in one of the three arms -> INCONCLUSIVE.  Amended before any data (2026-12-05; Gemini-Neon #23665,
                 Codex-Astra #23666): a class with n < B_MIN_N (5) values in any of BASE / L6I / BASE2 -> INCONCLUSIVE
                 (never FAIL, whatever its p50s); INFO per class: rep-keyed pairs L6I vs the faster of BASE / BASE2 (by p50).
  (log)          L6I and VL6I (the l6i binary): >= 1 'read cuts' line and >= 1 'give-back split' line; every split line
                 parses (SPLIT_RE) with rest_ms >= -1; every read cuts line parses (CUTS_RE + CUT_PART_RE) with parts
                 consistent: parts= equals the bracket count, from < to, contiguous (part i+1 starts where part i ended),
                 the last part ends at n - 1 unless the line ends ' cancelled', every KIND a '+'-join of reread / root /
                 message / pin / turn / end.  Any violation -> FAIL.  0 split lines while the arm logged give-back lines,
                 or 0 read cuts lines while it logged prompt lines -> FAIL; no give-back / prompt line at all ->
                 INCONCLUSIVE.  BASE / BASE2 / HBASE: 0 split and 0 read cuts lines, else FAIL (not the binary planned).
                 Amended before any data (2026-12-05; Codex-Astra #23664, Gemini-Neon #23665):
                   pairing   L6I / VL6I: every 'gave back' line is followed by its 'give-back split' line (same slot,
                             tokens, total_ms; split_paired == the give-back line count), else FAIL;
                   telemetry L6I: PASS needs >= 1 completed (no ' cancelled') read cuts line of a valid P-B request at
                             R 12000 / N 900 (the line's n == that request's prompt tokens) with a part whose KIND contains
                             'message', ck=ok, and the parts left and right of that cut (that part and the next) both
                             'batched'; else INCONCLUSIVE ('telemetry unconfirmed');
                   crash     a read cuts line with an empty parts list (parts=0) is a bad line (FAIL path), never an error.
                 Every arm: GB_RE (l6s_giveback_bench.py, anchored at the line end) matches every 'gave back ... tokens of
                 this conversation' line, else FAIL (the give-back line is no longer byte-format-identical).
                 INFO only: split lines vs give-back lines (count, each split right after a give-back line of the same
                 slot / tokens / total), split copy_ms vs the give-back line's copy_ms, message cuts, ck=fail, cancelled.
  (global)       per arm: MMQ in place 48 of 48, the startup lines 'STRATA_SLOT_GIVEBACK_DIRECT=1 (verify=0, slot copy
                 direct=1)' and 'STRATA_GIVEBACK_MOVE=1 (a give-back of all it holds ...)' (every arm: production's env),
                 one power.limit (and one across arms), no engine restart, timed arms' speed within 15 % of BASE, a planned
                 arm with data (timed arms: gb.json AND pb.json) -> else INCONCLUSIVE.  'CUDA error' / 'restoring slot N
                 failed' lines: in L6I / VL6I -> FAIL, in BASE / BASE2 / HBASE -> INCONCLUSIVE.
  Verdict        '==> decide L6I (l6i, log-only): PASS / FAIL / INCONCLUSIVE'; FAIL if any rule FAILs, else INCONCLUSIVE if
                 any is INCONCLUSIVE, else PASS.
  --base-gate DIR  after BASE (the window stops when it fails): gb.json present, its early probe ok, MMQ 48 of 48, every
                 planned size with >= 1 valid turn AND chain give-back and >= 1 valid own-checkpoint full, the sibling cell
                 (if planned) with >= 1 counted rep, pb.json with >= 1 valid request, 0 split / read cuts lines (BASE is
                 production's binary).
  --scan LOG     the (log) scan of one engine log (counts, violations; rc 0).
  --self-test    synthetic windows (built with l6s_summary's _mk) through every rule, the parsers on the patch's format
                 strings, the scanner on a real l6s window log (production's binary: 0 l6i lines, GB_RE on every line).
"""
import argparse, contextlib, importlib.util, io, json, re, shutil, statistics, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("l6s_summary", HERE / "l6s_summary.py")
S = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(S)
GB = S.GB                                         # l6s_giveback_bench.py (its parser, GB_RE, HASH_KEYS)

# ---- pre-registered (README-l6i.md, 2026-12-05, before any data) - do not change after data ------------------------------
TIMED = ("BASE", "L6I", "BASE2")
UNTIMED = ("VL6I", "HBASE")
L6I_ARMS = ("L6I", "VL6I")                        # the l6i binary
BASE_ARMS = ("BASE", "BASE2", "HBASE")            # production's l6 binary
B_TOL, B_ABS_MS = 0.05, 10.0                      # (b') L6I p50 <= max(BASE, BASE2) x 1.05 + 10 ms
B_MIN_N = 5                                       # (b') amended before any data (2026-12-05): n < 5 in any arm -> INCONCLUSIVE
TELE_R, TELE_N = 12000, 900                       # (log) telemetry proof (amended before any data, 2026-12-05): the P-B cell
SPEED_TOL = 0.15
MMQ_WANT = (48, 48)
DIRECT_STARTUP = (1, 0, 1)
REST_MIN = -1.0                                   # (log) split rest_ms >= -1 (three %.1f roundings)
HASH_EXCLUDE = ("mtp",)
CLASSES = ("turn", "chain")
KINDS = ("reread", "root", "message", "pin", "turn", "end")
U_GROUPS = ("T2", "FULL", "SIB-A2", "SIB-A3")
U_NAME = {"T2": "T2 turn / chain", "FULL": "full A", "SIB-A2": "sibling A2", "SIB-A3": "sibling A3"}
SPLIT_RE = re.compile(r"strata batch: slot (\d+) give-back split: tokens=(\d+) total_ms=(-?\d+\.\d) copy_ms=(-?\d+\.\d) "
                      r"lane_ms=(-?\d+\.\d) lane_give=(\d+) discard_ms=(-?\d+\.\d) rest_ms=(-?\d+\.\d)\s*$")
CUTS_RE = re.compile(r"strata serve: read cuts: n=(\d+) resume=(-?\d+) parts=(\d+)((?: \[[^\]]*\])*)( cancelled)?\s*$")
CUT_PART_RE = re.compile(r"(-?\d+)-(-?\d+) (batched|windows) ([a-z+]+) ck=(ok|skip|fail) ms=(\d+\.\d) ck_ms=(\d+\.\d)")
GB_ANY = ("gave back", "tokens of this conversation")
MOVE_ON_RE = re.compile(r"strata batch: STRATA_GIVEBACK_MOVE=1 \(a give-back of all it holds moves its own checkpoints\)")


def f(x, d=1):
    return "-" if x is None else f"{x:.{d}f}"


def med(v):
    return statistics.median(v) if v else None


def kname(n):
    return f"{int(n) // 1000}K"


def load(p):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return None


# ---- the engine log scan ((log) rule) ----------------------------------------------------------------------------------
def parse_split(s):
    m = SPLIT_RE.search(s)
    if not m:
        return None
    k = ("slot", "tokens", "total_ms", "copy_ms", "lane_ms", "lane_give", "discard_ms", "rest_ms")
    v = [int(m.group(1)), int(m.group(2))] + [float(m.group(i)) for i in (3, 4, 5)] + [int(m.group(6))] + [float(m.group(i)) for i in (7, 8)]
    return dict(zip(k, v))


def parse_cuts(s):
    """a 'read cuts' line -> {n, resume, parts: [...], cancelled} or {"bad": why}"""
    m = CUTS_RE.search(s)
    if not m:
        return {"bad": "the line does not parse"}
    n, resume, k, grp, canc = int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4), bool(m.group(5))
    pieces = re.findall(r" \[([^\]]*)\]", grp)
    if "".join(f" [{p}]" for p in pieces) != grp:
        return {"bad": "junk between the parts"}
    parts = []
    for p in pieces:
        q = CUT_PART_RE.fullmatch(p)
        if not q:
            return {"bad": f"part '{p}' does not parse"}
        kinds = q.group(4).split("+")
        if not kinds or any(x not in KINDS for x in kinds):
            return {"bad": f"part '{p}': kind {q.group(4)}"}
        parts.append({"from": int(q.group(1)), "to": int(q.group(2)), "how": q.group(3), "kinds": kinds, "ck": q.group(5),
                      "ms": float(q.group(6)), "ck_ms": float(q.group(7))})
    out = {"n": n, "resume": resume, "parts": parts, "cancelled": canc}
    if k != len(parts) or k == 0:
        out["bad"] = f"parts={k} but {len(parts)} part(s)"
    elif any(p["from"] >= p["to"] for p in parts):
        out["bad"] = "a part with from >= to"
    elif any(parts[i + 1]["from"] != parts[i]["to"] for i in range(len(parts) - 1)):
        out["bad"] = "parts not contiguous"
    elif not canc and parts[-1]["to"] != n - 1:
        out["bad"] = f"the last part ends at {parts[-1]['to']}, not n - 1 = {n - 1} (not cancelled)"
    elif parts[0]["to"] >= n - 1:
        out["bad"] = "the first part already ends at the last prompt token (the engine prints the line only before it)"
    return out


def scan(path):
    """one engine log -> counts and violations of the (log) rule"""
    r = {"exists": False, "gb": 0, "gb_bad": [], "prompt": 0, "split": [], "split_bad": [], "cuts": [], "cuts_bad": [],
         "split_paired": 0, "split_copy_eq": 0, "split_copy_n": 0, "msg_cuts": 0, "ck_fail": 0, "cancelled": 0,
         "resume_eq": 0}
    try:
        fh = open(path, "rb")
    except OSError:
        return r
    r["exists"] = True
    recent = []                                     # the last give-back lines (for the INFO pairing)
    with fh:
        for raw in fh:
            s = raw.decode(errors="replace").rstrip("\n")
            if all(x in s for x in GB_ANY):
                r["gb"] += 1
                m = GB.GB_RE.search(s)
                if not m:
                    r["gb_bad"].append(s[-200:])
                else:
                    recent = (recent + [(int(m.group(1)), int(m.group(2)), float(m.group(4)), m.group(6))])[-8:]
                continue
            if "give-back split" in s:
                x = parse_split(s)
                if x is None:
                    r["split_bad"].append(("does not parse", s[-200:]))
                    continue
                r["split"].append(x)
                if x["rest_ms"] < REST_MIN:
                    r["split_bad"].append((f"rest_ms {x['rest_ms']} < {REST_MIN}", s[-200:]))
                pm = [g for g in recent if g[0] == x["slot"] and g[1] == x["tokens"] and abs(g[2] - x["total_ms"]) < 0.051]
                if pm:
                    r["split_paired"] += 1
                    if pm[-1][3] is not None:
                        r["split_copy_n"] += 1
                        r["split_copy_eq"] += abs(float(pm[-1][3]) - x["copy_ms"]) < 0.051
                    recent.remove(pm[-1])
                continue
            if "strata serve: read cuts:" in s:
                c = parse_cuts(s)
                if "bad" in c:
                    r["cuts_bad"].append((c["bad"], s[-240:]))
                    if not c.get("parts"):           # (amended 2026-12-05, Gemini-Neon #23665: parts=0 / no part -> a bad line, no IndexError)
                        continue
                r["cuts"].append(c)
                r["msg_cuts"] += any("message" in p["kinds"] for p in c["parts"])
                r["ck_fail"] += sum(1 for p in c["parts"] if p["ck"] == "fail")
                r["cancelled"] += c["cancelled"]
                r["resume_eq"] += c["parts"][0]["from"] == c["resume"]
                continue
            if "strata serve: prompt " in s and GB.PROMPT_RE.search(s):
                r["prompt"] += 1
    return r


def tele_hit(c):
    """a read cuts line that proves the message-cut telemetry: not cancelled, a part whose KIND contains 'message' with
    ck=ok, and that part and the next one (the parts left and right of the cut) both 'batched'"""
    if "bad" in c or c.get("cancelled"):
        return False
    P = c.get("parts") or []
    return any("message" in P[i]["kinds"] and P[i]["ck"] == "ok" and P[i]["how"] == "batched" and P[i + 1]["how"] == "batched"
               for i in range(len(P) - 1))


def telemetry(sc, pb_recs):
    """(log) telemetry proof (amended before any data, 2026-12-05): -> (ok, text).  The prompt token counts of the valid,
    error-free P-B requests at R TELE_R / N TELE_N, against the n of every qualifying read cuts line"""
    want = {}
    for x in pb_recs or []:
        q = x.get("req") or {}
        if x.get("R") != TELE_R or x.get("N") != TELE_N or not x.get("valid") or q.get("err"):
            continue
        pt = q.get("prompt_tokens") or (x.get("prompt") or {}).get("prompt")
        if isinstance(pt, int) and pt > 0:
            want[pt] = want.get(pt, 0) + 1
    hits = [c for c in sc["cuts"] if tele_hit(c)]
    match = [c for c in hits if c["n"] in want]
    txt = (f"telemetry: {len(match)} completed P-B {kname(TELE_R)} N{TELE_N} read cuts line(s) with a message cut ck=ok between two "
           f"batched parts and n = the request's prompt tokens (qualifying lines {len(hits)}, valid P-B requests {sum(want.values())})")
    return bool(match), txt


def log_rule(name, sc, binary_l6i, pb_recs=None):
    """-> (status, text) for one arm; pb_recs (L6I only): the arm's P-B records -> the telemetry proof is required"""
    if not sc["exists"]:
        return "INCONCLUSIVE", f"{name}: no engine.log"
    ns, nc = len(sc["split"]), len(sc["cuts"])
    if not binary_l6i:
        bad = ns + nc + len(sc["split_bad"]) + len(sc["cuts_bad"])
        return ("FAIL" if bad else "PASS"), (f"{name} (production's binary): split lines {ns + len(sc['split_bad'])}, read cuts "
                                            f"lines {nc + len([x for x in sc['cuts_bad'] if x])} (want 0 and 0)")
    why, inc = [], []
    if sc["split_bad"]:
        why.append(f"{len(sc['split_bad'])} split line(s) bad: {sc['split_bad'][0][0]} ('{sc['split_bad'][0][1][-120:]}')")
    if sc["cuts_bad"]:
        why.append(f"{len(sc['cuts_bad'])} read cuts line(s) bad: {sc['cuts_bad'][0][0]} ('{sc['cuts_bad'][0][1][-140:]}')")
    if ns == 0:
        (why if sc["gb"] else inc).append(f"0 split lines ({sc['gb']} give-back lines)")
    if sc["split_paired"] != sc["gb"]:       # (amended before any data, 2026-12-05: every give-back line has its split line)
        why.append(f"give-back lines {sc['gb']} but {sc['split_paired']} followed by their split line (same slot / tokens / total)")
    if nc == 0:
        (why if sc["prompt"] else inc).append(f"0 read cuts lines ({sc['prompt']} prompt lines)")
    tt = ""
    if pb_recs is not None:
        ok_t, tt = telemetry(sc, pb_recs)
        tt = "; " + tt
        if not ok_t:
            inc.append("telemetry unconfirmed")
    st = "FAIL" if why else ("INCONCLUSIVE" if inc else "PASS")
    rest = [x["rest_ms"] for x in sc["split"]]
    return st, (f"{name}: read cuts lines {nc} (all parse, parts consistent: {'no' if sc['cuts_bad'] else 'yes'}), split lines "
                f"{ns} (all parse, rest_ms >= {REST_MIN:g}: {'no' if sc['split_bad'] else 'yes'}; rest_ms min "
                f"{f(min(rest)) if rest else '-'}; paired {sc['split_paired']} of {sc['gb']} give-back lines){tt}"
                + (f"; {'; '.join(why + inc)}" if why or inc else ""))


# ---- the window's arms -------------------------------------------------------------------------------------------------
class Arm(S.Arm):
    def __init__(self, d, name):
        super().__init__(d, name)
        self.pb = load(self.dir / "pb.json")
        self.sc = scan(self.dir / "engine.log")
        self.move_on = False
        try:
            self.move_on = bool(MOVE_ON_RE.search((self.dir / "engine.log").read_text(errors="replace")))
        except OSError:
            pass

    def pb_recs(self):
        return [x for c in ((self.pb or {}).get("cells") or []) for x in (c.get("recs") or [])]

    def pb_planned(self):
        ar = (self.pb or {}).get("args") or {}
        try:
            rs = [int(x) for x in str(ar.get("rs") or "").split(",") if x.strip()]
            ns = [int(x) for x in str(ar.get("ns") or "").split(",") if x.strip()]
            reps = int(ar.get("reps") or 0)
        except ValueError:
            return set()
        return {("PB", R, N, r) for R in rs for N in ns for r in range(reps)}

    def id_planned(self):
        """the identity keys planned in gb.json / pb.json args: ('T2', size, cls, rep) incl. the priming rep 0,
        ('SIB', size, 'A2'|'A3', rep), ('PB', R, N, rep)"""
        ar = (self.gb or {}).get("args") or {}
        ks = set()
        try:
            sizes = [int(x) for x in str(ar.get("sizes") or "").split(",") if x.strip()]
            reps, sr = int(ar.get("reps") or 0), int(ar.get("sib_reps") or 0)
        except ValueError:
            sizes, reps, sr = [], 0, 0
        for s_ in sizes:
            for r in range(reps + 1):
                for c in CLASSES:
                    ks.add(("T2", s_, c, r))
        for s_ in self.sib_planned():
            for r in range(sr):
                ks |= {("SIB", s_, "A2", r), ("SIB", s_, "A3", r)}
        return ks | self.pb_planned()

    def id_shas(self):
        d = {}

        def ok(it, req):
            return bool(it.get("sha")) and not (req or {}).get("err") and (it.get("completion_tokens") or 0) > 0
        for s_ in self.sizes():
            for r in ((self.gb or {}).get("sizes", {}).get(str(s_)) or {}).get("reps", []):
                for c in CLASSES:
                    it = r.get(c) or {}
                    if ok(it, it.get("req")):
                        d[("T2", s_, c, r.get("rep"))] = it["sha"]
        for (s_, r, w), v in self.sib_shas().items():
            d[("SIB", s_, w, r)] = v
        for x in self.pb_recs():
            q = x.get("req") or {}
            if ok(q, q):
                d[("PB", x.get("R"), x.get("N"), x.get("rep"))] = q["sha"]
        return d

    def pb_metric(self, R, N, what):
        v = [x for x in self.pb_recs() if x.get("R") == R and x.get("N") == N and x.get("valid")]
        if what == "ttft":
            return [x["req"]["ttft"] * 1000.0 for x in v if (x.get("req") or {}).get("ttft") is not None]
        return [float(x["prompt_ms"]) for x in v if x.get("prompt_ms") is not None]

    # ---- (b') rep-keyed values (amended before any data, 2026-12-05): {rep: ms}, the same values as the list functions
    # (metric / full_totals / sib_metric / pb_metric) keyed by their rep, for n and the INFO pairs
    def k_t2(self, size, cls, which):
        S = (self.gb or {}).get("sizes", {}).get(str(size)) or {}
        out = {}
        for r in S.get("reps", []):
            x = r.get(cls)
            if r.get("prime") or not (r.get("setup") or {}).get("valid") or not x or not x.get("valid") \
                    or (x.get("gb") or {}).get("cls") != cls:
                continue
            if which == "ttft":
                if x.get("ttft_s") is not None:
                    out[r.get("rep")] = x["ttft_s"] * 1000.0
            elif x.get("prompt_line"):
                out[r.get("rep")] = float(x["prompt_line"]["read_ms"])
        return out

    def k_full(self, size):
        return {x.get("rep"): x["gb"]["total_ms"] for x in self.fulls_own(size)}

    def k_sib(self, size, which, what):
        out = {}
        for x in self.sib(size):
            y = x.get(which) or {}
            if not y.get("ok"):
                continue
            if what == "ttft":
                if y.get("ttft_s") is not None:
                    out[x.get("rep")] = y["ttft_s"] * 1000.0
            elif y.get("prompt_line"):
                out[x.get("rep")] = float(y["prompt_line"]["read_ms"])
        return out

    def k_pb(self, R, N, what):
        out = {}
        for x in self.pb_recs():
            if x.get("R") != R or x.get("N") != N or not x.get("valid"):
                continue
            if what == "ttft":
                if (x.get("req") or {}).get("ttft") is not None:
                    out[x.get("rep")] = x["req"]["ttft"] * 1000.0
            elif x.get("prompt_ms") is not None:
                out[x.get("rep")] = float(x["prompt_ms"])
        return out


def ktxt(k):
    if k[0] == "T2":
        return f"T2 {kname(k[1])} {k[2]} rep {k[3]}"
    if k[0] == "SIB":
        return f"sibling {kname(k[1])} {k[2]} rep {k[3]}"
    if k[0] == "PB":
        return f"P-B {kname(k[1])} N{k[2]} rep {k[3]}"
    return f"{U_NAME.get(k[0], k[0])} {kname(k[1])}{'' if k[0] != 'T2' else ' ' + k[2]} rep {k[3]}"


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

    p(f"# L6I window summary (log-only binary){(' ' + a.tag) if a.tag else ''}")
    p("(l6i: judged are (c) identity BASE / L6I / BASE2 and STATE_HASH VL6I vs HBASE, (b') no regression per class, (log) the "
      "two new lines and the unchanged give-back line, (global) validity; README-l6i.md 'Pre-registration')")
    p()
    p(f"arms run: {' '.join(arms)}; planned: {' '.join(planned)}")
    miss = [n for n in planned if not need(n)]
    if miss:
        p(f"==> (global) planned arm(s) without gb.json: {' '.join(miss)} INCONCLUSIVE")
        put("INCONCLUSIVE", f"(global) arm(s) without data: {' '.join(miss)}")
    for n in TIMED:
        if n in planned and n in A and A[n].pb is None:
            p(f"==> (global) {n}: no pb.json (the message-cut workload did not run) INCONCLUSIVE")
            put("INCONCLUSIVE", f"(global) {n} without pb.json")

    # ---- (global) per arm
    p()
    p("## Validity per arm")
    p("arm | MMQ in place | GIVEBACK_DIRECT startup | GIVEBACK_MOVE startup | power.limit | restarts | speed tok/s (vs BASE) | slot restore failed | CUDA error")
    p("--- | --- | --- | --- | --- | --- | --- | --- | ---")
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
        p(f"{n} | {x.mmq()} | {x.startup()} | {'on' if x.move_on else x.move_startup} | {sorted(x.limits)} | {x.restarts} | "
          f"{f(sp, 0)} ({'-' if rel is None else f'{rel * 100:+.1f} %'}) | {x.slotfail} | {x.cuda}")
        if x.gb is not None and x.gb.get("partial"):
            p(f"(note: {n} gb.json is partial: {x.gb.get('stop')})")
        if x.pb is not None and x.pb.get("partial"):
            p(f"(note: {n} pb.json is partial: {x.pb.get('stop')})")
        st = "INCONCLUSIVE" if why else "PASS"
        p(f"==> (global) {n}: {'; '.join(why) if why else 'MMQ 48 of 48, startup lines, one power.limit, no restart' + (', speed within 15 %' if n in TIMED else '')} {st}")
        put(st, f"(global) {n}")
        for what, cnt, txt in (("CUDA error", x.cuda, x.cuda_text), ("slot restore failed", x.slotfail, x.slotfail_text)):
            if cnt:
                st = "FAIL" if n in L6I_ARMS else "INCONCLUSIVE"
                p(f"==> (global) {what} {n}: {cnt} line(s) {st}")
                for t in txt[:3]:
                    p(f"    {t}")
                put(st, f"(global) {what} {n}")
    if len(all_limits) > 1:
        p(f"==> (global) power.limit differs between arms: {sorted(all_limits)} INCONCLUSIVE")
        put("INCONCLUSIVE", "(global) power.limit across arms")

    # ---- (log)
    p()
    p("## The log lines (l6i binary: L6I / VL6I; production's binary: BASE / BASE2 / HBASE)")
    for n in arms:
        sc = A[n].sc
        st, txt = log_rule(n, sc, n in L6I_ARMS, A[n].pb_recs() if n == "L6I" else None)
        p(f"==> (log) {txt} {st}")
        put(st, f"(log) {n}")
        if n in L6I_ARMS and sc["exists"]:
            sp = sc["split"]
            p(f"==> info (log) {n}: give-back lines {sc['gb']}, split lines {len(sp)} (right after a give-back line of the same slot / "
              f"tokens / total: {sc['split_paired']}; split copy_ms = the line's copy_ms {sc['split_copy_eq']} of {sc['split_copy_n']}); "
              f"read cuts {len(sc['cuts'])} (with a message cut {sc['msg_cuts']}, ck=fail parts {sc['ck_fail']}, cancelled "
              f"{sc['cancelled']}, first part from = resume {sc['resume_eq']}); prompt lines {sc['prompt']} INFO")
            if sp:
                big = [x for x in sp if x["tokens"] >= 16000]
                for lbl, v in (("all", sp), (">= 16K tokens", big)):
                    if v:
                        p(f"==> info (log) {n} split p50 ({lbl}, n {len(v)}): total {f(med([x['total_ms'] for x in v]))} = copy "
                          f"{f(med([x['copy_ms'] for x in v]))} + lane {f(med([x['lane_ms'] for x in v]))} (give "
                          f"{f(med([x['lane_give'] for x in v]), 0)}) + discard {f(med([x['discard_ms'] for x in v]))} + rest "
                          f"{f(med([x['rest_ms'] for x in v]))} ms INFO")
    bad = {n: A[n].sc["gb_bad"] for n in arms if A[n].sc["gb_bad"]}
    nogb = [n for n in arms if A[n].sc["exists"] and A[n].sc["gb"] == 0]
    st = "FAIL" if bad else ("INCONCLUSIVE" if nogb or not arms else "PASS")
    p(f"==> (log) give-back line format: GB_RE matches every 'gave back ... tokens of this conversation' line "
      f"({', '.join(str(n) + ' ' + str(A[n].sc['gb'] - len(A[n].sc['gb_bad'])) + ' of ' + str(A[n].sc['gb']) for n in arms)})"
      + (f"; not matched: {'; '.join(f'{n}: {v[0][-120:]}' for n, v in bad.items())}" if bad else "")
      + (f"; no give-back line in {' '.join(nogb)}" if nogb else "") + f" {st}")
    put(st, "(log) give-back line format")

    # ---- (c) identity BASE / L6I / BASE2
    p()
    p("## (c) identity and STATE_HASH")
    if all(need(n) for n in TIMED):
        exp = set().union(*[A[n].id_planned() for n in TIMED])
        sh = {n: A[n].id_shas() for n in TIMED}
        missing = sorted((k for k in exp if any(k not in sh[n] for n in TIMED)), key=str)
        common = sorted((k for k in exp if all(k in sh[n] for n in TIMED)), key=str)
        diff = [k for k in common if len({sh[n][k] for n in TIMED}) > 1]
        st = "FAIL" if diff else ("INCONCLUSIVE" if missing or not common else "PASS")
        grp = {g: sum(1 for k in common if k[0] == g) for g in ("T2", "SIB", "PB")}
        p(f"==> (c) identity BASE / L6I / BASE2 (reply sha256): {len(common) - len(diff)} of {len(exp)} planned keys identical in "
          f"all three (T2 {grp['T2']}, sibling {grp['SIB']}, P-B {grp['PB']})"
          + (f"; differ: {', '.join(ktxt(k) for k in diff[:6])}" if diff else "")
          + (f"; missing in an arm ({len(missing)}): {', '.join(ktxt(k) + ' (' + '/'.join(n for n in TIMED if k not in sh[n]) + ')' for k in missing[:6])}" if missing else "")
          + f" {st}")
        put(st, "(c) identity BASE/L6I/BASE2")
    else:
        p("==> (c) identity BASE / L6I / BASE2: an arm without data INCONCLUSIVE")
        put("INCONCLUSIVE", "(c) identity: arm(s) missing")

    if need("VL6I") and need("HBASE"):
        uv, uh = A["VL6I"].u_values(), A["HBASE"].u_values()
        exp = A["VL6I"].u_expected() | A["HBASE"].u_expected()
        for n in UNTIMED:
            w = A[n].cut()
            if w:
                p(f"==> info (c) {n} did not reach every planned key: {'; '.join(w)} (unreached keys count as missing: INCONCLUSIVE) INFO")
        groups = [g for g in U_GROUPS if any(k[0] == g for k in exp)]
        if not groups:
            p("==> (c) hash HBASE vs VL6I: no expected key INCONCLUSIVE")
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
                        one.append((k, "VL6I" if y is None else "HBASE"))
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
                lbl = (f"==> (c) hash HBASE vs VL6I {U_NAME[g]} (STATE_HASH, every field but {'/'.join(HASH_EXCLUDE)}, ple_prev included, "
                       f"|dL| <= {GB.HASH_L_TOL})" if kind == "hash" else f"==> (c) identity VL6I vs HBASE {U_NAME[g]} (reply sha256)")
                p(f"{lbl}: {len(pairs) - len(diff)} of {len(keys) - len(bothbad)} expected keys equal ({len(pairs)} pairs)"
                  + (f"; {'; '.join(why)}" if why else "") + (f"; {'/'.join(HASH_EXCLUDE)} differs on {excl} (info)" if excl else "")
                  + (f"; {len(bothbad)} key(s) left the expected set, setup invalid in both arms (info)" if bothbad else "") + f" {st}")
                put(st, f"(c) {'hash' if kind == 'hash' else 'identity VL6I/HBASE'} {U_NAME[g]}")
    else:
        p(f"==> (c) hash HBASE vs VL6I: VL6I / HBASE {'not planned' if not all(n in planned for n in UNTIMED) else 'without data'} INCONCLUSIVE")
        put("INCONCLUSIVE", "(c) hash: VL6I / HBASE not run")

    # ---- (b') no regression
    p()
    p(f"## (b') no regression: p50 L6I <= max(p50 BASE, p50 BASE2) x 1.05 + 10 ms per class (n >= {B_MIN_N} in every arm)")
    if all(need(n) for n in TIMED):
        cls_list = []
        szs = sorted(set().union(*[set(int(x) for x in str((A[n].gb.get("args") or {}).get("sizes") or "").split(",") if x.strip())
                                   for n in TIMED]))
        for s_ in szs:
            for c in CLASSES:
                for w in ("prompt_ms", "ttft"):
                    cls_list.append((f"T2 {kname(s_)} {c} {w}", lambda x, s_=s_, c=c, w=w: x.k_t2(s_, c, w)))
            cls_list.append((f"full {kname(s_)} give-back total", lambda x, s_=s_: x.k_full(s_)))
        for s_ in sorted(set().union(*[set(A[n].sib_planned()) for n in TIMED])):
            for which in ("a2", "a3"):
                for w in ("ttft", "prompt_ms"):
                    cls_list.append((f"sibling {kname(s_)} {which.upper()} {w}", lambda x, s_=s_, which=which, w=w: x.k_sib(s_, which, w)))
        pbk = sorted({(k[1], k[2]) for n in TIMED for k in A[n].pb_planned()})
        for R, N in pbk:
            for w in ("prompt_ms", "ttft"):
                cls_list.append((f"P-B {kname(R)} N{N} {w}", lambda x, R=R, N=N, w=w: x.k_pb(R, N, w)))
        if not cls_list:
            p("==> (b') no class planned INCONCLUSIVE")
            put("INCONCLUSIVE", "(b') no class")
        for lbl, fn in cls_list:
            kv = {n: fn(A[n]) for n in TIMED}
            v = {n: list(kv[n].values()) for n in TIMED}
            m = {n: med(v[n]) for n in TIMED}
            nn = '/'.join(str(len(v[n])) for n in TIMED)
            if any(m[n] is None for n in TIMED):
                st = "INCONCLUSIVE"
                p(f"==> (b') {lbl}: n {nn} (BASE/L6I/BASE2): a value missing {st}")
            else:
                cap = max(m["BASE"], m["BASE2"]) * (1 + B_TOL) + B_ABS_MS
                thin = [n for n in TIMED if len(v[n]) < B_MIN_N]
                st = "INCONCLUSIVE" if thin else ("PASS" if m["L6I"] <= cap else "FAIL")
                p(f"==> (b') {lbl}: L6I p50 {f(m['L6I'])} ms vs BASE {f(m['BASE'])} / BASE2 {f(m['BASE2'])} ms (n {nn}), cap "
                  f"{f(cap)} ms" + (f"; n < {B_MIN_N} in {'/'.join(thin)} (p50 {'within' if m['L6I'] <= cap else 'above'} the cap, "
                                    f"not judged)" if thin else "") + f" {st}")
                fb = "BASE" if m["BASE"] <= m["BASE2"] else "BASE2"
                ks = sorted((k for k in kv["L6I"] if k in kv[fb]), key=lambda k: (k is None, k if isinstance(k, int) else -1))
                if ks:
                    dd = [kv["L6I"][k] - kv[fb][k] for k in ks]
                    inb = sum(1 for k in ks if kv["L6I"][k] <= kv[fb][k] * (1 + B_TOL) + B_ABS_MS)
                    p(f"==> info (b') {lbl} rep-keyed pairs L6I vs {fb} (the faster p50): {len(ks)} pair(s), L6I - {fb} median "
                      f"{f(med(dd))} ms (min {f(min(dd))}, max {f(max(dd))}), within {fb} x {1 + B_TOL:g} + {B_ABS_MS:g} ms {inb} "
                      f"of {len(ks)}, L6I faster {sum(1 for x in dd if x < 0)} INFO")
                else:
                    p(f"==> info (b') {lbl} rep-keyed pairs L6I vs {fb}: no common rep INFO")
            put(st, f"(b') {lbl}")
    else:
        p("==> (b') an arm without data INCONCLUSIVE")
        put("INCONCLUSIVE", "(b') arm(s) missing")

    # ---- verdict
    p()
    if fail:
        v = f"FAIL - failed: {', '.join(fail)}" + (f"; inconclusive: {', '.join(inc)}" if inc else "")
    elif inc:
        v = f"INCONCLUSIVE - inconclusive: {', '.join(inc)}"
    else:
        v = "PASS"
    p(f"==> decide L6I (l6i, log-only): {v} ({len(ok)} criteria passed)")
    print("\n".join(out))
    return 0


def base_gate(d):
    """after BASE: does the workload produce what the rules need?  rc 0 = go on, 1 = stop (why: line)"""
    x = Arm(Path(d).parent, Path(d).name)
    why = []
    if x.gb is None:
        why.append("no gb.json")
    else:
        pr = x.gb.get("probe")
        if pr is not None and not pr.get("ok"):
            why.append(f"early probe failed at {kname(pr.get('size', 0))} (setup valid {pr.get('setup_valid')}, chain "
                       f"{pr.get('chain')}, turn {pr.get('turn')})")
        if x.mmq() != MMQ_WANT:
            why.append(f"MMQ in place {x.mmq()} (want 48 of 48)")
        planned = [int(s) for s in str((x.gb.get("args") or {}).get("sizes", "")).split(",") if s.strip()]
        for s_ in planned:
            if s_ not in x.sizes():
                why.append(f"{kname(s_)} not run")
                continue
            n = {c: len(x.valid_b(s_, c)) for c in CLASSES}
            nf = len(x.fulls_own(s_))
            print(f"==> BASE gate info: {kname(s_)}: valid turn {n['turn']}, chain {n['chain']}, own-checkpoint fulls {nf}")
            if min(n.values()) < 1 or nf < 1:
                why.append(f"{kname(s_)}: turn {n['turn']} / chain {n['chain']} / own fulls {nf} (want >= 1 each)")
        for s_ in x.sib_planned():
            nv = len(x.sib(s_))
            print(f"==> BASE gate info: sibling {kname(s_)}: {nv} counted rep(s)")
            if nv < 1:
                why.append(f"sibling {kname(s_)}: no counted rep")
    if x.pb is None:
        why.append("no pb.json")
    else:
        nv = sum(1 for r in x.pb_recs() if r.get("valid"))
        print(f"==> BASE gate info: P-B {nv} valid of {len(x.pb_recs())} requests")
        if nv < 1:
            why.append("P-B: no valid request")
    if x.sc["split"] or x.sc["cuts"] or x.sc["split_bad"] or x.sc["cuts_bad"]:
        why.append(f"BASE logs l6i lines (split {len(x.sc['split'])}, read cuts {len(x.sc['cuts'])}): not production's binary")
    if why:
        print(f"==> BASE gate: FAIL ({'; '.join(why)})")
        print(f"why: {'; '.join(why)}")
        return 1
    print("==> BASE gate: PASS (every planned size: >= 1 valid turn / chain give-back and own-checkpoint full; sibling and P-B data; "
          "MMQ 48 of 48; no l6i line)")
    return 0


# ---- self-test ----------------------------------------------------------------------------------------------------------
SPL = "strata batch: slot {slot} give-back split: tokens={tok} total_ms={t:.1f} copy_ms={c:.1f} lane_ms={l:.1f} lane_give={g} discard_ms={d:.1f} rest_ms={r:.1f}"


def cuts_line(n, resume, parts, cancelled=False):
    s = f"strata serve: read cuts: n={n} resume={resume} parts={len(parts)}"
    for a_, b_, how, kind, ck in parts:
        s += f" [{a_}-{b_} {how} {kind} ck={ck} ms=12.3 ck_ms=4.5]"
    return s + (" cancelled" if cancelled else "")


def _mkpb(d, *, sha=None, pms=None, ttft=None, rs=(12000,), ns=(900,), reps=5, drop=(), parts=None, cancelled=None, ptok=None):
    """pb.json + the l6i read cuts lines of each request (returned).  parts(R, N, r, n) -> [(from, to, how, kind, ck)];
    cancelled(R, N, r) -> the line ends ' cancelled'; ptok(R, N, r, n) -> the request's prompt_tokens (default n)"""
    sha = sha or (lambda R, N, r: f"pb{R}{N}{r}")
    pms = pms or (lambda R, N, r: 300.0 + r)
    ttft = ttft or (lambda R, N, r: 0.45 + r / 1000)
    parts = parts or (lambda R, N, r, n: [(R, R + 250, "batched", "message", "ok"), (R + 250, n - 5, "batched", "turn", "ok"),
                                          (n - 5, n - 1, "windows", "end", "skip")])
    cancelled = cancelled or (lambda R, N, r: False)
    ptok = ptok or (lambda R, N, r, n: n)
    cells, log = [], []
    for R in rs:
        for N in ns:
            recs = []
            for r in range(reps):
                if (R, N, r) in drop:
                    continue
                n = R + 250 + N + 10
                recs.append({"R": R, "N": N, "rep": r, "user": "AB"[r % 2], "key": f"{R}/{N}/{r}", "valid": True, "why": "",
                             "req": {"ttft": ttft(R, N, r), "sha": sha(R, N, r), "completion_tokens": 32, "prompt_tokens": ptok(R, N, r, n)},
                             "prompt": {"prompt": ptok(R, N, r, n), "reused": R, "read_ms": pms(R, N, r)},
                             "prompt_ms": pms(R, N, r), "reused": R, "parts": [], "gb": [], "takes": []})
                log.append(cuts_line(n, R, parts(R, N, r, n), cancelled=cancelled(R, N, r)))
            cells.append({"R": R, "N": N, "recs": recs})
    (d / "pb.json").write_text(json.dumps({"kind": "pb", "cells": cells, "partial": False,
                                           "args": {"rs": ",".join(map(str, rs)), "ns": ",".join(map(str, ns)), "reps": reps}}))
    return log


def _window(root, cfg=None):
    """a synthetic l6i window (the defaults as amended 2026-12-05): BASE L6I BASE2 (timed: 128K + 32K, 5 reps + prime,
    5 fulls, sibling 32K x 5, P-B 12K N900 x 5) and VL6I / HBASE (32K, 1 rep + prime, 2 fulls, STATE_HASH).
    cfg[arm] overrides: _mk kwargs under 'mk', 'pb' kwargs, 'split'
    (add split lines: default True for the l6i arms), 'cuts' (default True for the l6i arms), 'edit' f(lines) -> lines"""
    cfg = cfg or {}
    H0 = {"L": 1, "gdn": "g", "ple": "e", "tail": "t", "pooled": "p", "kv": "k", "mtp": "m", "stale": "s", "dead": "d",
          "pooled_full": "pf", "ple_prev": [248069, -271]}
    MV = "a give-back of all it holds moves its own checkpoints"
    for n in TIMED + UNTIMED:
        c = cfg.get(n, {})
        timed = n in TIMED
        kw = dict(move_startup=MV, moved=True, sizes=(128000, 32000) if timed else (32000,), n=5 if timed else 1, nfull=5 if timed else 2,
                  sib_sizes=(32000,), sib_reps=5 if timed else 0, speed=6500.0)
        if not timed:
            kw.update(hashes=lambda s, c_, r: dict(H0, L=s, kv=f"k{s}{c_}{r}"), full_hash=lambda s, r: dict(H0, L=s + 200, kv=f"fa{s}{r}"))
        kw.update(c.get("mk", {}))
        d = S._mk(root, n, **kw)
        lines = (d / "engine.log").read_text().splitlines()
        if timed and c.get("pb", {}) is not None:
            pl = _mkpb(d, **c.get("pb", {}))
            if c.get("cuts", n in L6I_ARMS):
                lines += pl
        if c.get("split", n in L6I_ARMS):
            out, k = [], -1
            for s in lines:
                out.append(s)
                m = GB.GB_RE.search(s)
                k += bool(m and "gave back" in s)
                if m and "gave back" in s and k not in c.get("nosplit", ()):    # nosplit: the k-th give-back line has no split line
                    t = float(m.group(4))
                    cp = float(m.group(6)) if m.group(6) else 0.0
                    out.append(SPL.format(slot=m.group(1), tok=m.group(2), t=t, c=cp, l=0.8, g=32, d=0.3, r=round(t - cp - 0.8 - 0.3, 1)))
            lines = out
        if c.get("cuts", n in L6I_ARMS):
            lines.append(cuts_line(32100, 0, [(0, 32093, "batched", "turn", "ok"), (32093, 32099, "windows", "end", "skip")]))
            lines.append(cuts_line(9000, 8192, [(8192, 8990, "batched", "turn", "ok")], cancelled=True))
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

    def run(cfg=None, arms="BASE L6I BASE2 VL6I HBASE", planned=None):
        root = Path(tempfile.mkdtemp(prefix="l6i-st-"))
        try:
            _window(root, cfg)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                summary(argparse.Namespace(dir=str(root), arms=arms, planned=planned, tag="selftest"))
            return buf.getvalue()
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def verdict(t):
        m = re.search(r"^==> decide L6I \(l6i, log-only\): (\w+)", t, re.M)
        return m.group(1) if m else None

    def has(t, pat, st):
        return any(re.search(pat, x) and x.rstrip().endswith(st) for x in t.splitlines() if x.startswith("==> "))

    # the parsers on the patch's format strings (printf'ed as the engine does; the window repeats this with the binary's own)
    x = parse_split("strata batch: slot 3 give-back split: tokens=131072 total_ms=101.5 copy_ms=80.2 lane_ms=12.0 lane_give=131072 discard_ms=0.0 rest_ms=9.3")
    chk(x == {"slot": 3, "tokens": 131072, "total_ms": 101.5, "copy_ms": 80.2, "lane_ms": 12.0, "lane_give": 131072, "discard_ms": 0.0,
              "rest_ms": 9.3}, "parse_split: every field")
    chk(parse_split("strata batch: slot 3 give-back split: tokens=1 total_ms=1.0 copy_ms=1.0 lane_ms=0.0 lane_give=0 discard_ms=0.0 rest_ms=-0.0") is not None
        and parse_split("strata batch: slot 3 give-back split: tokens=1 total_ms=1.0 copy_ms=1.0 lane_ms=0.0 lane_give=0 discard_ms=0.0") is None,
        "parse_split: rest_ms -0.0 parses, a line without rest_ms does not")
    c = parse_cuts(cuts_line(32100, 100, [(100, 32093, "batched", "message+turn", "ok"), (32093, 32099, "windows", "end", "skip")]))
    chk("bad" not in c and len(c["parts"]) == 2 and c["parts"][0]["kinds"] == ["message", "turn"] and not c["cancelled"],
        "parse_cuts: two contiguous parts, '+'-joined kinds, last part at n - 1")
    for lbl, ln, want in (
            ("not contiguous", cuts_line(100, 0, [(0, 50, "batched", "turn", "ok"), (60, 99, "windows", "end", "skip")]), "contiguous"),
            ("last part short", cuts_line(100, 0, [(0, 50, "batched", "turn", "ok"), (50, 98, "windows", "end", "skip")]), "n - 1"),
            ("from >= to", cuts_line(100, 0, [(0, 0, "batched", "turn", "ok"), (0, 99, "windows", "end", "skip")]), "from >= to"),
            ("bad kind", cuts_line(100, 0, [(0, 50, "batched", "tool", "ok"), (50, 99, "windows", "end", "skip")]), "kind"),
            ("bad ck", cuts_line(100, 0, [(0, 50, "batched", "turn", "maybe"), (50, 99, "windows", "end", "skip")]), "parse"),
            ("parts count", cuts_line(100, 0, [(0, 50, "batched", "turn", "ok"), (50, 99, "windows", "end", "skip")]).replace("parts=2", "parts=3"), "parts=3"),
            ("first part at n - 1", cuts_line(100, 0, [(0, 99, "batched", "end", "skip")]), "first part")):
        chk(want in parse_cuts(ln).get("bad", ""), f"parse_cuts flags {lbl}")
    chk("bad" not in parse_cuts(cuts_line(100, 0, [(0, 50, "batched", "turn", "fail")], cancelled=True)),
        "parse_cuts: a cancelled read may end before n - 1; ck=fail parses")
    # the summary
    t = run()
    chk(verdict(t) == "PASS", f"all good -> PASS ({[x for x in t.splitlines() if x.startswith('==> decide')]})")
    chk(has(t, r"^==> \(log\) L6I: read cuts lines 7 .*paired 51 of 51 give-back lines.*telemetry: 5 completed P-B 12K N900", "PASS")
        and has(t, r"^==> \(log\) VL6I: read cuts lines 2 .*paired 8 of 8 give-back lines", "PASS")
        and has(t, r"^==> \(log\) BASE \(production", "PASS")
        and has(t, r"^==> \(c\) identity BASE / L6I / BASE2 .* 39 of 39 planned keys .*T2 24, sibling 10, P-B 5", "PASS")
        and has(t, r"^==> \(b'\) T2 128K turn prompt_ms: .*\(n 5/5/5\)", "PASS")
        and has(t, r"^==> info \(b'\) P-B 12K N900 prompt_ms rep-keyed pairs L6I vs BASE .*: 5 pair\(s\).* within BASE x 1.05 \+ 10 ms 5 of 5", "INFO")
        and has(t, r"^==> \(c\) hash HBASE vs VL6I T2", "PASS") and has(t, r"^==> \(c\) hash HBASE vs VL6I full A", "PASS")
        and has(t, r"^==> \(b'\) P-B 12K N900 ttft", "PASS") and has(t, r"^==> \(b'\) sibling 32K A2 ttft", "PASS")
        and has(t, r"^==> \(b'\) full 128K give-back total", "PASS"),
        "PASS window (amended defaults: n 5 per timed class): (log) L6I with pairing + telemetry, VL6I, BASE, (c) identity over T2 + sibling "
        "+ P-B (39 keys), (c) hash T2 / full A, (b') P-B / sibling / full lines with n 5/5/5, the INFO rep-keyed pairs")
    # the rep-keyed values equal the pre-registered list functions (metric / full_totals / sib_metric / pb_metric)
    root = Path(tempfile.mkdtemp(prefix="l6i-kv-"))
    try:
        _window(root)
        x = Arm(root, "L6I")
        eq = all(sorted(x.k_t2(s_, c_, w).values()) == sorted(x.metric(s_, c_, w)) for s_ in (128000, 32000) for c_ in CLASSES
                 for w in ("prompt_ms", "ttft")) \
            and all(sorted(x.k_full(s_).values()) == sorted(x.full_totals(s_)) for s_ in (128000, 32000)) \
            and all(sorted(x.k_sib(32000, w, m_).values()) == sorted(x.sib_metric(32000, w, m_)) for w in ("a2", "a3") for m_ in ("ttft", "prompt_ms")) \
            and all(sorted(x.k_pb(12000, 900, m_).values()) == sorted(x.pb_metric(12000, 900, m_)) for m_ in ("ttft", "prompt_ms")) \
            and len(x.k_t2(128000, "turn", "prompt_ms")) == 5 and len(x.k_sib(32000, "a2", "ttft")) == 5 and len(x.k_pb(12000, 900, "ttft")) == 5
        chk(eq, "the rep-keyed (b') values equal the list functions' values (T2, full, sibling, P-B), 5 per class")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    # crash (Gemini-Neon #23665): a read cuts line with parts=0 / no bracket must not raise; it is a bad line (FAIL path)
    root = Path(tempfile.mkdtemp(prefix="l6i-p0-"))
    try:
        lg = root / "e.log"
        lg.write_text("strata serve: read cuts: n=100 resume=0 parts=0\n" + cuts_line(100, 0, [(0, 50, "batched", "turn", "ok"),
                      (50, 99, "windows", "end", "skip")]) + "\nstrata serve: read cuts: n=100 resume=0 parts=1\n")
        try:
            sc = scan(lg)
            err = None
        except Exception as e:  # noqa: BLE001
            sc, err = None, e
        chk(err is None and sc is not None and len(sc["cuts_bad"]) == 2 and len(sc["cuts"]) == 1 and log_rule("p0", sc, True)[0] == "FAIL",
            f"scan: 'read cuts ... parts=0' / 'parts=1' without a bracket -> 2 bad lines, no exception, (log) FAIL ({err!r})")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    cases = [
        ("no split lines in L6I", {"L6I": {"split": False}}, "FAIL", r"^==> \(log\) L6I:"),
        ("no read cuts in VL6I", {"VL6I": {"cuts": False}}, "FAIL", r"^==> \(log\) VL6I:"),
        ("split rest_ms -1.2", {"L6I": {"edit": lambda L: L + [SPL.format(slot=0, tok=9, t=1.0, c=1.0, l=0.6, g=0, d=0.6, r=-1.2)]}}, "FAIL", r"^==> \(log\) L6I:"),
        ("split rest_ms -1.0 (limit)", {"L6I": {"edit": lambda L: L + [SPL.format(slot=0, tok=9, t=1.0, c=1.0, l=0.5, g=0, d=0.5, r=-1.0)]}}, "PASS", r"^==> \(log\) L6I:"),
        ("split unparsable", {"L6I": {"edit": lambda L: L + ["strata batch: slot 0 give-back split: tokens=9 total_ms=1.0"]}}, "FAIL", r"^==> \(log\) L6I:"),
        ("read cuts gap", {"VL6I": {"edit": lambda L: L + [cuts_line(100, 0, [(0, 40, "batched", "turn", "ok"), (41, 99, "windows", "end", "skip")])]}}, "FAIL", r"^==> \(log\) VL6I:"),
        ("split line in BASE2", {"BASE2": {"split": True}}, "FAIL", r"^==> \(log\) BASE2 \(production"),
        ("read cuts in HBASE", {"HBASE": {"cuts": True}}, "FAIL", r"^==> \(log\) HBASE \(production"),
        ("give-back line with a tail", {"L6I": {"edit": lambda L: [s + " lane_ms=1.0" if "its turn checkpoint" in s else s for s in L]}}, "FAIL", r"^==> \(log\) give-back line format"),
        ("P-B reply differs in L6I", {"L6I": {"pb": {"sha": lambda R, N, r: "x" if r == 1 else f"pb{R}{N}{r}"}}}, "FAIL", r"^==> \(c\) identity BASE / L6I / BASE2"),
        ("T2 reply differs in BASE2", {"BASE2": {"mk": {"sha": lambda s, c_, r: "x" if (s, c_, r) == (128000, "turn", 0) else f"{s}{c_}{r}"}}}, "FAIL", r"^==> \(c\) identity BASE / L6I / BASE2"),
        ("sibling A3 differs in L6I", {"L6I": {"mk": {"sib_sha": lambda s, r, w: "x" if w == "A3" else f"sib{s}{r}{w}"}}}, "FAIL", r"^==> \(c\) identity BASE / L6I / BASE2"),
        ("P-B key missing in BASE2", {"BASE2": {"pb": {"drop": ((12000, 900, 1),)}}}, "INCONCLUSIVE", r"^==> \(c\) identity BASE / L6I / BASE2"),
        ("hash ple_prev differs", {"VL6I": {"mk": {"hashes": lambda s, c_, r: {"L": s, "gdn": "g", "ple": "e", "tail": "t", "pooled": "p", "kv": f"k{s}{c_}{r}", "mtp": "m", "stale": "s", "dead": "d", "pooled_full": "pf", "ple_prev": [1, 2]}}}}, "FAIL", r"^==> \(c\) hash HBASE vs VL6I T2"),
        ("hash mtp differs only", {"VL6I": {"mk": {"hashes": lambda s, c_, r: {"L": s, "gdn": "g", "ple": "e", "tail": "t", "pooled": "p", "kv": f"k{s}{c_}{r}", "mtp": "OTHER", "stale": "s", "dead": "d", "pooled_full": "pf", "ple_prev": [248069, -271]}}}}, "PASS", r"^==> \(c\) hash HBASE vs VL6I T2"),
        ("full A hash missing in VL6I", {"VL6I": {"mk": {"full_hash": None}}}, "FAIL", r"^==> \(c\) hash HBASE vs VL6I full A"),
        ("L6I T2 32K chain prompt_ms +20 %", {"L6I": {"mk": {"prompt_ms": lambda s, c_, r: (200.0 + s / 1000) * (1.2 if (s, c_) == (32000, "chain") else 1)}}}, "FAIL", r"^==> \(b'\) T2 32K chain prompt_ms"),
        ("L6I T2 32K chain prompt_ms +5 ms", {"L6I": {"mk": {"prompt_ms": lambda s, c_, r: 200.0 + s / 1000 + (5 if (s, c_) == (32000, "chain") else 0) + (r % 3)}}}, "PASS", r"^==> \(b'\) T2 32K chain prompt_ms"),
        ("L6I full give-back 128K slower", {"L6I": {"mk": {"full_total": lambda s, r: 0.002 * s + 90 + (r % 3) + (60 if s == 128000 else 0)}}}, "FAIL", r"^==> \(b'\) full 128K give-back total"),
        ("L6I P-B prompt_ms slower", {"L6I": {"pb": {"pms": lambda R, N, r: 400.0}}}, "FAIL", r"^==> \(b'\) P-B 12K N900 prompt_ms"),
        ("BASE2 slower raises the cap", {"BASE2": {"pb": {"pms": lambda R, N, r: 400.0}}, "L6I": {"pb": {"pms": lambda R, N, r: 390.0}}}, "PASS", r"^==> \(b'\) P-B 12K N900 prompt_ms"),
        ("L6I speed -20 %", {"L6I": {"mk": {"speed": 5200.0}}}, "INCONCLUSIVE", r"^==> \(global\) L6I:"),
        ("MMQ 15 of 48 in BASE", {"BASE": {"mk": {"mmq": 15}}}, "INCONCLUSIVE", r"^==> \(global\) BASE:"),
        ("CUDA error in L6I", {"L6I": {"mk": {"cuda": 1}}}, "FAIL", r"^==> \(global\) CUDA error L6I"),
        ("CUDA error in BASE", {"BASE": {"mk": {"cuda": 1}}}, "INCONCLUSIVE", r"^==> \(global\) CUDA error BASE"),
        ("slot restore failed in VL6I", {"VL6I": {"mk": {"slotfail": 1}}}, "FAIL", r"^==> \(global\) slot restore failed VL6I"),
        ("no MOVE startup line in BASE2", {"BASE2": {"mk": {"move_startup": None}}}, "INCONCLUSIVE", r"^==> \(global\) BASE2:"),
        ("L6I without pb.json", {"L6I": {"pb": None}}, "INCONCLUSIVE", r"^==> \(global\) L6I: no pb.json"),
        # amended before any data (2026-12-05): (b') n >= 5 per arm, else INCONCLUSIVE (never FAIL)
        ("BASE full 128K n 4", {"BASE": {"mk": {"full_valid": lambda s, r: not (s == 128000 and r == 0)}}}, "INCONCLUSIVE", r"^==> \(b'\) full 128K give-back total: .*\(n 4/5/5\).*n < 5 in BASE"),
        ("L6I full 128K n 4 and +50 % (not FAIL)", {"L6I": {"mk": {"full_valid": lambda s, r: not (s == 128000 and r == 0),
                                                            "full_total": lambda s, r: (0.002 * s + 90 + (r % 3)) * (1.5 if s == 128000 else 1)}}},
         "INCONCLUSIVE", r"^==> \(b'\) full 128K give-back total: .*\(n 5/4/5\).*above the cap, not judged"),
        ("BASE2 P-B n 4", {"BASE2": {"pb": {"reps": 4}}}, "INCONCLUSIVE", r"^==> \(b'\) P-B 12K N900 prompt_ms: .*\(n 5/5/4\)"),
        ("L6I sibling A2 n 4", {"L6I": {"mk": {"sib_c_err": lambda s, r: r == 2}}}, "INCONCLUSIVE", r"^==> \(b'\) sibling 32K A2 ttft: .*\(n 5/4/5\)"),
        # (log) telemetry proof (Codex-Astra #23664, Gemini-Neon #23665)
        ("telemetry: message cut followed by a windows part", {"L6I": {"pb": {"parts": lambda R, N, r, n: [(R, R + 250, "batched", "message", "ok"), (R + 250, n - 1, "windows", "end", "skip")]}}},
         "INCONCLUSIVE", r"^==> \(log\) L6I: .*telemetry unconfirmed"),
        ("telemetry: message part windows", {"L6I": {"pb": {"parts": lambda R, N, r, n: [(R, R + 250, "windows", "message", "ok"), (R + 250, n - 5, "batched", "turn", "ok"), (n - 5, n - 1, "windows", "end", "skip")]}}},
         "INCONCLUSIVE", r"^==> \(log\) L6I: .*telemetry unconfirmed"),
        ("telemetry: message ck=skip", {"L6I": {"pb": {"parts": lambda R, N, r, n: [(R, R + 250, "batched", "message", "skip"), (R + 250, n - 5, "batched", "turn", "ok"), (n - 5, n - 1, "windows", "end", "skip")]}}},
         "INCONCLUSIVE", r"^==> \(log\) L6I: .*telemetry unconfirmed"),
        ("telemetry: every P-B line cancelled", {"L6I": {"pb": {"cancelled": lambda R, N, r: True}}}, "INCONCLUSIVE", r"^==> \(log\) L6I: .*telemetry unconfirmed"),
        ("telemetry: n != the request's prompt tokens", {"L6I": {"pb": {"ptok": lambda R, N, r, n: n + 1}}}, "INCONCLUSIVE", r"^==> \(log\) L6I: .*telemetry: 0 completed"),
        ("telemetry: no kind 'message'", {"L6I": {"pb": {"parts": lambda R, N, r, n: [(R, R + 250, "batched", "turn", "ok"), (R + 250, n - 5, "batched", "turn", "ok"), (n - 5, n - 1, "windows", "end", "skip")]}}},
         "INCONCLUSIVE", r"^==> \(log\) L6I: .*telemetry unconfirmed"),
        ("telemetry: one of 5 requests qualifies (message+turn)", {"L6I": {"pb": {"parts": lambda R, N, r, n: [(R, R + 250, "batched", "message+turn" if r == 3 else "turn", "ok"), (R + 250, n - 5, "batched", "turn", "ok"), (n - 5, n - 1, "windows", "end", "skip")]}}},
         "PASS", r"^==> \(log\) L6I: .*telemetry: 1 completed"),
        # (log) pairing: every give-back line followed by its split line
        ("L6I: one give-back line without its split line", {"L6I": {"nosplit": (5,)}}, "FAIL", r"^==> \(log\) L6I: .*but 50 followed by their split line"),
        ("VL6I: one give-back line without its split line", {"VL6I": {"nosplit": (0,)}}, "FAIL", r"^==> \(log\) VL6I: .*but 7 followed by their split line"),
        # crash: a parts=0 read cuts line in a window -> FAIL, no exception
        ("L6I: read cuts line with parts=0", {"L6I": {"edit": lambda L: L + ["strata serve: read cuts: n=100 resume=0 parts=0"]}}, "FAIL", r"^==> \(log\) L6I: .*parts=0 but 0 part"),
    ]
    for lbl, cfg, want, pat in cases:
        t = run(cfg)
        v = verdict(t)
        wv = "PASS" if want == "PASS" else want
        line_ok = has(t, pat, want)
        verdict_ok = v == wv
        chk(line_ok and verdict_ok, f"{lbl}: line {pat[4:40]}... {want}, verdict {v}")
    t = run(arms="BASE L6I BASE2", planned="BASE L6I BASE2 VL6I HBASE")
    chk(verdict(t) == "INCONCLUSIVE" and has(t, r"^==> \(c\) hash HBASE vs VL6I: VL6I / HBASE without data", "INCONCLUSIVE"),
        "VL6I / HBASE planned, not run -> INCONCLUSIVE")
    # the base gate
    root = Path(tempfile.mkdtemp(prefix="l6i-bg-"))
    try:
        _window(root)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            r1 = base_gate(root / "BASE")
            r2 = base_gate(root / "L6I")
            (root / "BASE2" / "pb.json").unlink()
            r3 = base_gate(root / "BASE2")
            (root / "X").mkdir()
            r4 = base_gate(root / "X")
        o = buf.getvalue()
        chk(r1 == 0 and r2 == 1 and "BASE logs l6i lines" in o and r3 == 1 and "no pb.json" in o and r4 == 1 and "why: no gb.json" in o,
            "base gate: BASE PASS; an arm with l6i lines / without pb.json / without gb.json -> rc 1 with 'why:'")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    # real data: production's l6 binary in the l6s window (no l6i line; GB_RE on every give-back line)
    W = HERE.parent / "results" / "l6s-window-20261205-124939"
    if (W / "L6" / "engine.log").exists():
        sc = scan(W / "L6" / "engine.log")
        st, txt = log_rule("L6 (l6s window)", sc, False)
        chk(st == "PASS" and sc["gb"] > 0 and not sc["gb_bad"] and sc["prompt"] > 0,
            f"real l6s window L6 engine.log (the l6 binary): {sc['gb']} give-back lines all match GB_RE, {sc['prompt']} prompt lines, "
            f"0 split / read cuts lines ({txt})")
    else:
        print("  (skip: the l6s window's L6 engine.log is not there)")
    print(f"==> l6i_summary self-test: {'PASS' if not bad else 'FAIL (' + str(len(bad)) + ')'}")
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", choices=("summary",))
    ap.add_argument("--dir")
    ap.add_argument("--arms", default="")
    ap.add_argument("--planned", default=None)
    ap.add_argument("--tag", default="")
    ap.add_argument("--base-gate", default=None)
    ap.add_argument("--scan", default=None, help="the (log) scan of one engine log")
    ap.add_argument("--l6i", action="store_true", help="with --scan: judge it as the l6i binary's log")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.scan:
        sc = scan(a.scan)
        st, txt = log_rule(a.scan, sc, a.l6i)
        print(f"==> scan {txt}; give-back lines {sc['gb']} (GB_RE misses {len(sc['gb_bad'])}), prompt lines {sc['prompt']}, "
              f"split paired {sc['split_paired']}, message cuts {sc['msg_cuts']}, bad lines: split {len(sc['split_bad'])} read cuts "
              f"{len(sc['cuts_bad'])} {st}")
        return 0
    if a.base_gate is not None:
        return base_gate(a.base_gate)
    if a.cmd == "summary" and a.dir and a.arms:
        return summary(a)
    ap.print_usage()
    return 2


if __name__ == "__main__":
    sys.exit(main())

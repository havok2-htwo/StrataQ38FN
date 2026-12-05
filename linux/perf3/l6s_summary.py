#!/usr/bin/env python3
"""l6s_summary.py - the decision of the l6s window (window-l6s.sh): the SIBLING-ONLY re-run of the l6 window.  A copy of
l6_summary.py (left unchanged) that loads l6s_giveback_bench.py and adds --sib-only (README-l6s.md, pre-registered
2026-12-05 before any data of the l6s window):
  summary --sib-only   judges ONLY the sibling rules - (sib-n) (sib-decidable, the prerequisite R1) (sib-path) (sib-ttft)
                       (sib-identity), thresholds unchanged - and global validity per arm (MMQ 48 of 48, one power.limit,
                       no engine restart, startup lines as configured, 'restoring slot N failed' L6 <= max(BASE, BASE2),
                       'CUDA error' lines: L6 / VL6 FAIL, else INCONCLUSIVE, a planned arm without data INCONCLUSIVE).
                       Not part of this window (not printed, not counted): (path), (a), (b), the T2 / full-A parts of
                       (c), speed.  VL6 / HBASE, when planned: (c) VL6 vs HBASE over the sibling A2 / A3 keys only (reply
                       sha256 + STATE_HASH, the round 3 / 4 rules) + the path under test from the sibling cell (VL6 >= 1
                       moved step-1 give-back, HBASE 0, >= 1 counted VL6 rep with A2 from cache-restore); not planned ->
                       INFO (round 2: INCONCLUSIVE, VL6 / HBASE mandatory).  The verdict line says 'sibling only'.
                       Amended before any data (2026-12-05, l6s round 2; Codex-Astra #23615; README-l6s.md):
                       Q1 an A2 source class counts only with a2_past_q (A2's prompt line reused >= q_est = A's prompt
                          tokens - 7): (sib-decidable) / (sib-ttft) BASE / BASE2 = slot-turn-same-slot AND a2_past_q,
                          (sib-path) / (sib-ttft) L6 = cache-restore AND a2_past_q (also the VL6 path under test and
                          the BASE gate); a rep below q shows as '<class> below q' (INFO: depth vs q_est per arm).
                       Q2 VL6 / HBASE are mandatory (default ARMS "BASE L6 BASE2 VL6 HBASE", SIB_VREPS 2):
                          (c) sibling move/same-slot pair - >= 1 counted pair (same size, same rep) at >= 32K with
                          HBASE's A2 slot-turn-same-slot + a2_past_q and VL6's A2 cache-restore + a2_past_q; on EVERY
                          such pair (any size) A2 and A3 reply sha256 and STATE_HASH (every field but mtp, ple_prev
                          included, the |dL| <= 2 picker) equal.  A difference -> FAIL; no such pair at >= 32K, or a
                          value / field missing on one -> INCONCLUSIVE; VL6 / HBASE not run -> INCONCLUSIVE.
                       Amended before any data (2026-12-05, l6s round 3; Codex-Astra #23618: the l6 window's (a) 32K was
                       INCONCLUSIVE - own-checkpoint full p50 BASE 152.9 / L6 82.2 / BASE2 126.6 ms, BASE / BASE2 drift
                       20.8 % > 10 %; README-l6s.md): the timed arms BASE / L6 / BASE2 run a 32K full-control block BEFORE
                       the sibling cell (the bench's one_full, FULL32_REPS 12; gb.json 'full32'), and --sib-only judges it
                       with the l6 window's rules UNCHANGED (same constants, the same code path copied):
                          (path) 32K full block - on its own-checkpoint full controls: BASE / BASE2 0 % moved, L6 >= 90 %
                          (MOVED_MIN) moved; else INCONCLUSIVE (an arm without data too).
                          (a) 32K full block - own-checkpoint 'in X ms' p50: < A_MIN_N (8) valid own-checkpoint fulls in an
                          arm, or BASE / BASE2 drift > A_DRIFT (10 %), or no data -> INCONCLUSIVE; L6 > max(BASE, BASE2) x
                          1.05 + 5 ms -> FAIL; L6 <= min(BASE, BASE2) - 40 ms -> PASS; else INCONCLUSIVE (no gain shown).
                       The l6s verdict = sibling rules + the (c) sibling pair rule + (path) / (a) 32K full block + global;
                       all must pass (the R1 prerequisite demotes only sibling FAILs, never an (a) FAIL).  VL6 / HBASE
                       do not run the block.
  --base-gate --sib-only   rc 1 (stop) unless: gb.json present, the bench's sibling probe ok (if it ran), MMQ 48 of 48,
                       and at every sibling size >= 32K >= SIB_MIN_VALID (5) counted reps with >= SIB_DECIDABLE_MIN (70 %)
                       of them A2 from slot S_A's turn checkpoint (below 32K: a note).  Without it the verdict could only be
                       INCONCLUSIVE (R1), so the window stops after BASE and gives production back.
The l6 window's description follows.

l6_summary.py - the decision of the L6 window (window-l6.sh): STRATA_GIVEBACK_MOVE=1 (a slot that gives back 'all it
holds, and N checkpoint(s) of its own' MOVES its own checkpoints into the main session also when the request runs alone
or in another slot, instead of copying them: ~119 MB per checkpoint, ~60-110 ms on the serve thread).  Standard library
only: no network, no GPU; it reads only what the window wrote (<dir>/<arm>/{gb.json,speed.json,engine.log,server.out,
power.csv}).  The line parser and the sibling source classes are l6_giveback_bench.py's (loaded by path; its parser
is l5_giveback_bench.py's plus the conversation cache lines).  Pre-registered 2026-12-05 before
any data (README-l6.md 'Pre-registration'):

Arms: BASE / BASE2 = production's binary (strata-212q50-l5-1a654245) + production's config exactly; L6 = BASE + the L6
binary + STRATA_GIVEBACK_MOVE=1 (timed); VL6 = L6 + STRATA_STATE_HASH=1 (untimed; since round 3 with full controls and
the sibling cell); HBASE = BASE + STRATA_STATE_HASH=1 (untimed: the STATE_HASH reference of the same request sequence).
  (path)   on the full controls themselves (the bench's 'full' items in gb.json, each with its give-back line): L6 >= 90 %
           of them carry ', moved'; BASE / BASE2: 0 % moved.  Else INCONCLUSIVE.  INFO: the share over every 'all it
           holds, and N checkpoint(s) of its own' line of engine.log (a moved line in a BASE log = admitted to the same
           slot).  [amended 2026-12-05 before any data: was the all-lines share in L6]
  (a)      primary, the full give-back's 'in X ms' p50 per size.  Sizes >= 32K, in this order: (1) < 8 valid fulls in
           BASE, BASE2 or L6, or BASE / BASE2 p50 drift (max / min - 1) > 10 %, or no data -> INCONCLUSIVE; (2) L6 >
           max(BASE, BASE2) x 1.05 + 5 ms -> FAIL; (3) L6 <= min(BASE, BASE2) - 40 ms -> PASS, else INCONCLUSIVE (no gain
           shown).  Sizes < 32K (9K): only the FAIL rule (2), wherever all three arms have data; missing data, n < 8 and
           drift > 10 % are INFO there, never INCONCLUSIVE.  [amended 2026-12-05 before any data]
  (b)      no checkpoint-pool starvation: per size and class - turn / chain (T2t / T2c: prompt_ms = the engine's prompt
           line 'read in X ms', and TTFT) and full (the A request's TTFT; its prompt_ms only if the engine logged a
           prompt line for it) - p50 of L6 <= max(BASE, BASE2) x 1.05 + 10 ms; else FAIL (every size with data).  A
           turn / chain metric without data in L6 or both BASEs -> INCONCLUSIVE at sizes >= 32K, INFO below; the full
           A's prompt_ms not logged -> INFO.  INFO: the engine's checkpoint / pool timing lines (capture stopped
           capture_ms, discard_ms, any '*pool*' checkpoint line).
  (sib)    the SIBLING cell (timed arms; gb.json 'sib'; A2's source re-derived from its lines with the bench's
           sib_source): (sib-decidable) in BASE and in BASE2, >= 70 % of the valid reps per size have A2 source
           slot-turn-same-slot (the slot of step 1's give-back) - else INCONCLUSIVE for the whole verdict, at sizes >= 32K
           only (9K: INFO); (sib-identity) A2 and A3 reply sha256 equal across BASE, L6, BASE2 for every (size, rep)
           present in all three (100 %, else FAIL; no common key -> INCONCLUSIVE); (sib-ttft) per size L6 A2 TTFT p50 <=
           max(BASE, BASE2) A2 TTFT p50 + 300 ms, else FAIL (missing data: INCONCLUSIVE >= 32K, INFO below).  INFO: the
           A2 source distribution per arm, A2 prompt_ms, A3 TTFT / prompt_ms, the park after C.  [added 2026-12-05
           before any data: Codex-Astra #23592/#23595, Fable-5.2 #23593, Gemini-Neon #23596]
  (c)      identity: T2c / T2t reply sha256 equal across BASE, L6, BASE2 for every (size, rep, class) key present in all
           three (100 %, else FAIL; no common key -> INCONCLUSIVE); VL6 vs HBASE: replies equal on every common key and
           STATE_HASH lines equal field-wise (every field but mtp) on every T2 give-back pair, else FAIL; < 8 hash pairs
           or no turn / chain pair -> INCONCLUSIVE.
  (global) every arm: 'reads resident experts in place ...: 48 of 48 layers', one power.limit (the same in every arm),
           no engine restart, startup lines as configured (STRATA_SLOT_GIVEBACK_DIRECT=1 (verify=0, slot copy
           direct=1) in every arm; 'STRATA_GIVEBACK_MOVE=1 (a give-back of all it holds moves ...)' in L6 / VL6 and in no
           other arm), speed within 15 % of BASE (timed arms BASE L6 BASE2), a planned arm without data -> INCONCLUSIVE.
           'restoring slot N failed': L6 > max(BASE, BASE2) or VL6 > HBASE -> FAIL.  'CUDA error' lines: in L6 / VL6 ->
           FAIL, in BASE / BASE2 / HBASE -> INCONCLUSIVE.
Verdict: PASS only if path + (a) + (b) + (c) + (sib) + global pass; FAIL if any FAIL; else INCONCLUSIVE.

Amended before any data (round 3, 2026-12-05; Codex-Astra #23598 / #23599, Gemini-Neon #23600, review R1-R4) - the
window had not run; README-l6.md carries the same text, the constants below carry the numbers:
  R1 (sib-decidable) is a prerequisite: if it fails at any sibling size >= 32K (or no sibling cell >= 32K), the whole
     verdict is INCONCLUSIVE and the sibling FAILs ((sib-ttft), (sib-identity)) are reported as INFO only; every other
     FAIL still counts (FAIL beats INCONCLUSIVE).
  R3 (sib-n) a sibling rep counts only when step 1 is valid (S_A's own-checkpoint give-back), C answered without error
     and A2 and A3 are ok (the bench's sib_valid_all); at sizes >= 32K each of BASE, L6, BASE2 needs >= SIB_MIN_VALID (5)
     such reps, else INCONCLUSIVE; 9K: INFO.  (sib-decidable), (sib-ttft) and the INFO lines use these reps only.
  R4 (sib-path / sib-ttft) the path under test: BASE / BASE2 reference = A2 TTFT p50 over the counted reps whose A2
     source is slot-turn-same-slot; L6 = A2 TTFT p50 over the counted reps whose A2 source is cache-restore; L6 needs
     >= SIB_L6_CACHE_MIN (70 %) of its counted reps from cache-restore at sizes >= 32K, else INCONCLUSIVE (9K: INFO).
  C2 (path) / (a) run only on the full controls whose give-back line is 'all it holds, and N checkpoint(s) of its own'
     (own-checkpoint fulls): (a) needs >= A_MIN_N (8) of them per arm per size >= 32K (else INCONCLUSIVE; 9K INFO);
     (path): in BASE / BASE2 none of them moved, in L6 >= 90 % moved.  Fulls without own checkpoint: INFO only.
  C3 (b) turn / chain use only T2 items whose rep had a VALID setup and whose T2 give-back line is of the expected
     class; at sizes >= 32K each of BASE, L6, BASE2 needs >= B_MIN_N (8) per class, else INCONCLUSIVE (9K: INFO, the
     FAIL rule still applies where data exists).  The full A metrics use the own-checkpoint fulls.
  C1 / G1 (c) untimed VL6 vs HBASE (both run GB_VREPS reps + GB_VFULL_REPS full controls + the sibling cell with
     SIB_VREPS reps): compared over the EXPECTED keys (every key planned in gb.json's args or run, in either arm), in
     four groups - T2 turn / chain (keyed size, class, rep; the hash only with the class's give-back line, as before),
     full A (size, rep), sibling A2 and sibling A3 (size, rep) - the reply sha256 and the STATE_HASH line.  A key ok in
     one arm and missing in the other -> FAIL; missing in both -> INCONCLUSIVE.  STATE_HASH: every field the engine
     prints except mtp (L, gdn, ple, tail, pooled, kv, stale, dead, pooled_full, ple_prev = two signed ints, and any
     field it adds) - a difference -> FAIL, a field missing in a pair -> INCONCLUSIVE.  100 % equality is required.
     T2 hash: >= 8 pairs with turn and chain (as before); full A / A2 / A3: >= 1 pair each, else INCONCLUSIVE.
     (c) path under test: VL6 needs >= 1 own-checkpoint full give-back (full controls + sibling step 1) with ', moved',
     HBASE 0 moved, and >= 1 counted VL6 sibling rep with A2 from cache-restore; else INCONCLUSIVE.

Amended before any data (round 4, 2026-12-05; Codex-Astra #23604, review D1 / D2) - the window had not run; README-l6.md
carries the same text, every rule has a case in --self-test (r4_*, c1_fewer, g1_fullcut):
  F1 a request's own STATE_HASH line has L = prompt + completion - 1 (generate.cpp prints live.size(); the L5 window's
     VHASH / HBASE logs: distance 0 on every line).  The full A's, step 1's A's and A2's / A3's hash counts only if the
     bench recorded |L - (prompt + completion - 1)| <= GB.HASH_L_TOL (2) (a_hash_dL / hash_dL); a farther line (B's)
     or no distance -> 'hash missing' (the C1 rules: missing in one arm -> FAIL, in both -> INCONCLUSIVE).
  F2 (c) full-A move/copy pair: >= 1 full A key at a size >= 32K whose VL6 give-back line is own-checkpoint ', moved'
     and whose HBASE line is own-checkpoint not moved, with both A reply sha256 and both A hashes present and equal
     (every field but mtp); else INCONCLUSIVE ('no direct full-A move/copy pair').
  F3 a key whose setup is invalid in BOTH arms (T2: the rep's setup; full A: the control invalid, e.g. 'A ended before
     B'; sibling: step 1 invalid or C errored) leaves the expected set (INFO count); a valid setup without a hash line
     stays 'missing'.
  F4 a key that VL6 or HBASE did not reach (gb.json partial / a stop reason, a size or sibling cell skipped or
     deadline-trimmed - the bench's 'trimmed' - or not planned there) counts as missing -> INCONCLUSIVE, never FAIL;
     FAIL only for keys both arms reached, with a difference (or a value in one arm only).  The cut is printed as INFO.

  summary --dir D --arms "..." [--planned "..."] [--tag T] [--arm-map L6=L5,VL6=VHASH]  -> markdown, '==> ' lines
  --base-gate <dir of BASE> [--min-n 10] [--min-full 8]   -> rc 0 '==> BASE gate: PASS', rc 1 'why: ...'
  --self-test                                             -> synthetic arms through every rule + a parser smoke test
                                                             on the real L5 window (L5 as a stand-in L6)
"""
import argparse, contextlib, importlib.util, io, json, re, shutil, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("l6s_giveback_bench", HERE / "l6s_giveback_bench.py")
GB = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(GB)

# ---- pre-registered thresholds (README-l6.md, 2026-12-05, before any data) - do not change after data -------------------
LARGE = 32000
MOVED_MIN = 0.90                                  # (path) L6 share of moved give-backs among its full controls
A_GAIN_MS = 40.0                                  # (a) L6 <= min(BASE, BASE2) - 40 ms
A_FAIL_TOL, A_FAIL_ABS = 0.05, 5.0                # (a) FAIL: L6 > max x 1.05 + 5 ms
A_MIN_N, A_DRIFT = 8, 0.10                        # (a) INCONCLUSIVE: < 8 valid fulls per arm, drift > 10 %
B_TOL, B_ABS_MS = 0.05, 10.0                      # (b) L6 <= max x 1.05 + 10 ms
HASH_EXCLUDE = ("mtp",)                           # (c) STATE_HASH: every field but these
HASH_MIN_PAIRS = 8
SPEED_TOL = 0.15
TIMED = ("BASE", "L6", "BASE2")
L6_ARMS = ("L6", "VL6")
MMQ_WANT = (48, 48)
CLASSES = ("turn", "chain")
DIRECT_STARTUP = (1, 0, 1)                        # production's env sets STRATA_SLOT_GIVEBACK_DIRECT=1: every arm logs it
RESTART_RE = re.compile(r"the engine had stopped|the engine did not start|the server ended the engine")
SLOTFAIL_RE = re.compile(r"restoring slot \d+ failed")
CUDA_RE = re.compile(r"cuda error", re.I)
MOVE_RE = re.compile(r"strata batch: STRATA_GIVEBACK_MOVE=1 \((.*)\)")
OWN_RE = re.compile(r"^all it holds, and \d+ checkpoints? of its own(, moved)?$")
CAPTURE_RE = re.compile(r"capture stopped;.*capture_ms=([\d.]+)")
DISCARD_RE = re.compile(r"discard_ms=([\d.]+)")
POOL_RE = re.compile(r"(ckpt|checkpoint)[^\n]*pool|pool[^\n]*(ckpt|checkpoint)", re.I)
# (sib) the SIBLING cell (added 2026-12-05 before any data)
SIB_LARGE = 32000                                 # sizes >= this decide; below: INFO (missing data / undecidable)
SIB_DECIDABLE_MIN = 0.70                          # (sib-decidable) BASE and BASE2: share of A2 from slot S_A's turn checkpoint
SIB_SAME = "slot-turn-same-slot"
SIB_TTFT_ABS_MS = 300.0                           # (sib-ttft) L6 A2 TTFT p50 <= max(BASE, BASE2) + 300 ms
# ---- amended before any data (round 3, 2026-12-05) -------------------------------------------------------------------------
SIB_MIN_VALID = 5                                 # R3: counted sibling reps per arm (BASE, L6, BASE2) per size >= 32K
SIB_L6_SRC = "cache-restore"                      # R4: the L6 path under test for A2
SIB_L6_CACHE_MIN = 0.70                           # R4: L6 share of counted reps with A2 from cache-restore, sizes >= 32K
# ---- amended before any data (l6s round 2, 2026-12-05; Codex-Astra #23615) --------------------------------------------------
SIB_BELOW_Q = " below q"                          # Q1: an A2 class without a2_past_q (A2 reused < q_est) gets this suffix
B_MIN_N = 8                                       # C3: (b) T2 items (valid setup + class line) per arm per class, sizes >= 32K
U_GROUPS = ("T2", "FULL", "SIB-A2", "SIB-A3")     # C1 / G1: VL6 vs HBASE over the expected keys, per group
U_MIN_PAIRS = {"T2": HASH_MIN_PAIRS, "FULL": 1, "SIB-A2": 1, "SIB-A3": 1}   # hash pairs per group (T2: + turn and chain)
U_NAME = {"T2": "T2 turn / chain", "FULL": "full A", "SIB-A2": "sibling A2", "SIB-A3": "sibling A3"}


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


def own_moved(what):
    """'all it holds, and N checkpoint(s) of its own[, moved]' -> True / False; any other WHAT -> None"""
    m = OWN_RE.match(what or "")
    return None if m is None else m.group(1) is not None


class Arm:
    def __init__(self, d, name, dirname=None):
        self.name, self.dir = name, Path(d) / (dirname or name)
        self.gb = load(self.dir / "gb.json")
        self.speed = load(self.dir / "speed.json")
        self.lines, self.prompts = [], []
        self.restarts = self.slotfail = self.cuda = 0
        self.slotfail_text, self.cuda_text, self.pool_text = [], [], []
        self.move_startup = None
        self.capture_ms, self.discard_ms = [], []
        try:
            with open(self.dir / "engine.log", "rb") as fh:
                for raw in fh:
                    s = raw.decode(errors="replace")
                    if SLOTFAIL_RE.search(s):
                        self.slotfail += 1
                        self.slotfail_text.append(s.strip()[:240])
                    if CUDA_RE.search(s):
                        self.cuda += 1
                        self.cuda_text.append(s.strip()[:240])
                    m = MOVE_RE.search(s)
                    if m:
                        self.move_startup = "on" if m.group(1).startswith("a give-back of all it holds") else "ignored"
                    m = CAPTURE_RE.search(s)
                    if m:
                        self.capture_ms.append(float(m.group(1)))
                    elif "conversation cache" in s:
                        m = DISCARD_RE.search(s)
                        if m:
                            self.discard_ms.append(float(m.group(1)))
                    if POOL_RE.search(s) and "gave back" not in s:
                        self.pool_text.append(s.strip()[:240])
                    if any(k in s for k in GB.KEEP):
                        p = GB.parse_line(s)
                        if p:
                            self.lines.append(p)
                            if p["kind"] == "prompt":
                                self.prompts.append(p)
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
        self._full_prompt = None
        self._u = None

    def kinds(self, k):
        return [x for x in self.lines if x["kind"] == k]

    def sizes(self):
        if not self.gb:
            return []
        return sorted(int(s) for s, S in self.gb.get("sizes", {}).items() if not S.get("skipped"))

    def items(self, size, cls, prime=False):
        S = (self.gb or {}).get("sizes", {}).get(str(size)) or {}
        return [r[cls] for r in S.get("reps", []) if r.get(cls) and (prime or not r.get("prime"))]

    def valid(self, size, cls):
        return [x for x in self.items(size, cls) if x.get("valid") and x.get("gb") and x["gb"].get("cls") == cls]

    def valid_b(self, size, cls):
        """(b) (round 3, C3): measured T2 items whose rep had a VALID setup and whose give-back line is of class cls"""
        S = (self.gb or {}).get("sizes", {}).get(str(size)) or {}
        return [r[cls] for r in S.get("reps", []) if not r.get("prime") and (r.get("setup") or {}).get("valid") and r.get(cls)
                and r[cls].get("valid") and (r[cls].get("gb") or {}).get("cls") == cls]

    def fulls(self, size):
        S = (self.gb or {}).get("sizes", {}).get(str(size)) or {}
        return [x for x in S.get("full", []) if x.get("valid") and x.get("gb")]

    def fulls_own(self, size):
        """(path) / (a) (round 3, C2): valid fulls whose line is 'all it holds, and N checkpoint(s) of its own[, moved]'"""
        return [x for x in self.fulls(size) if own_moved(x["gb"].get("what")) is not None]

    def full_totals(self, size):
        return [x["gb"]["total_ms"] for x in self.fulls_own(size)]

    # ---- l6s round 3: the 32K full-control block (gb.json 'full32'; timed arms only)
    def f32(self):
        """valid full controls of the 32K block (with their give-back line)"""
        F = (self.gb or {}).get("full32") or {}
        return [x for x in F.get("full", []) if x.get("valid") and x.get("gb")]

    def f32_own(self):
        """(path) / (a) on the block: valid fulls whose line is 'all it holds, and N checkpoint(s) of its own[, moved]'"""
        return [x for x in self.f32() if own_moved(x["gb"].get("what")) is not None]

    def f32_totals(self):
        return [x["gb"]["total_ms"] for x in self.f32_own()]

    def f32_meta(self):
        F = (self.gb or {}).get("full32")
        if F is None:
            return "not run"
        return (f"{len(F.get('full', []))} of {F.get('reps_planned', '?')} run" + (" (skipped)" if F.get("skipped") else "")
                + (f" (trimmed: {', '.join(F['trimmed'])})" if F.get("trimmed") else ""))

    def own_lines(self):
        """every 'all it holds, and N checkpoint(s) of its own[, moved]' line of the engine log -> [moved bool]"""
        return [m for m in (own_moved(x.get("what")) for x in self.kinds("gb") if x["cls"] == "full") if m is not None]

    def metric(self, size, cls, which):
        """(b) values in ms: turn / chain -> prompt_ms (the prompt line's read_ms) or ttft; full -> the A request's ttft
        or its prompt_ms (only when a prompt line with A's prompt / completion tokens was logged)"""
        if cls in CLASSES:
            v = self.valid_b(size, cls)
            if which == "ttft":
                return [x["ttft_s"] * 1000.0 for x in v if x.get("ttft_s") is not None]
            return [float(x["prompt_line"]["read_ms"]) for x in v if x.get("prompt_line")]
        if which == "ttft":
            return [x["a"]["ttft"] * 1000.0 for x in self.fulls_own(size) if (x.get("a") or {}).get("ttft") is not None]
        fp = self.full_prompt_ms()
        return [fp[(size, x.get("rep"))] for x in self.fulls_own(size) if (size, x.get("rep")) in fp]

    def full_prompt_ms(self):
        """the full A requests' prompt lines, matched in log order by (prompt tokens, generated tokens) -> {(size, rep): ms}"""
        if self._full_prompt is not None:
            return self._full_prompt
        out, i, P = {}, 0, self.prompts
        run_order = [int(k) for k, S in ((self.gb or {}).get("sizes") or {}).items() if not S.get("skipped")]   # (as run)
        for s in run_order:
            for x in self.fulls(s):
                a = x.get("a") or {}
                pt, ct = a.get("prompt_tokens"), a.get("completion_tokens")
                if not pt or not ct:
                    continue
                j = i
                while j < len(P) and not (P[j]["prompt"] == pt and P[j].get("gen") == ct):
                    j += 1
                if j < len(P):
                    out[(s, x.get("rep"))] = float(P[j]["read_ms"])
                    i = j + 1
        self._full_prompt = out
        return out

    # ---- the SIBLING cell
    def sib_sizes(self):
        sb = (self.gb or {}).get("sib") or {}
        return sorted(int(k) for k, S in sb.items() if not S.get("skipped"))

    def sib_planned(self):
        ar = (self.gb or {}).get("args") or {}
        if not ar.get("sib_reps"):
            return []
        return [int(x) for x in str(ar.get("sib_sizes") or "").replace(" ", ",").split(",") if x.strip()]

    def sib(self, size, valid=True):
        """valid=True: the counted reps (round 3, R3 / R4: the bench's sib_valid_all - step 1 valid, C without error,
        A2 and A3 ok); valid=False: every rep"""
        S = ((self.gb or {}).get("sib") or {}).get(str(size)) or {}
        return [x for x in S.get("reps", []) if not valid or GB.sib_valid_all(x)]

    @staticmethod
    def sib_src(rec, which="a2"):
        it = rec.get(which) or {}
        return GB.sib_source(it.get("lines") or [], rec.get("s_a"))

    @staticmethod
    def sib_cls(rec):
        """Q1 (l6s round 2, before any data): A2's source class, counted only when A2 reached A's turn checkpoint
        (a2_past_q: A2's prompt line reused >= q_est); otherwise '<class> below q' (matches no rule's class)"""
        c = Arm.sib_src(rec)[0]
        return c if rec.get("a2_past_q") is True else c + SIB_BELOW_Q

    @staticmethod
    def sib_depth(rec):
        """A2's prompt line reused - q_est (None if either is missing)"""
        pl, q = ((rec.get("a2") or {}).get("prompt_line") or {}), rec.get("q_est")
        return pl["reused"] - q if isinstance(pl.get("reused"), int) and isinstance(q, int) else None

    def sib_a2(self, size):
        """counted reps: [(rep, A2 source class qualified by a2_past_q (Q1))]"""
        return [(x, self.sib_cls(x)) for x in self.sib(size)]

    def sib_metric(self, size, which, what, src=None):
        """counted reps' A2 / A3 TTFT or prompt_ms; src: only reps whose A2 came from that source class at or past
        A's turn checkpoint (R4 + Q1)"""
        v = [x[which] for x in self.sib(size) if (x.get(which) or {}).get("ok") and (src is None or self.sib_cls(x) == src)]
        if what == "ttft":
            return [y["ttft_s"] * 1000.0 for y in v if y.get("ttft_s") is not None]
        return [float(y["prompt_line"]["read_ms"]) for y in v if y.get("prompt_line")]

    def sib_shas(self):
        d = {}
        for s_ in self.sib_sizes():
            for x in self.sib(s_, valid=False):
                for w in ("a2", "a3"):
                    it = x.get(w) or {}
                    if it.get("ok") and it.get("sha") and (it.get("completion_tokens") or 0) > 0:
                        d[(s_, x.get("rep"), w.upper())] = it["sha"]
        return d

    # ---- the untimed comparison (round 3, C1 / G1): expected keys and their values
    def u_expected(self):
        """the keys planned in gb.json's args (sizes x (reps + 1 priming) x class, sizes x full_reps, sibling sizes x
        sib_reps x A2 / A3) and every key run: (group, size, sub, rep)"""
        ar = (self.gb or {}).get("args") or {}
        ks = set()
        try:
            sizes = [int(x) for x in str(ar.get("sizes") or "").split(",") if x.strip()]
            reps, fr, sr = int(ar.get("reps") or 0), int(ar.get("full_reps") or 0), int(ar.get("sib_reps") or 0)
        except ValueError:
            sizes, reps, fr, sr = [], 0, 0, 0
        for s_ in sizes:
            for r in range(reps + 1):
                for c in CLASSES:
                    ks.add(("T2", s_, c, r))
            for r in range(fr):
                ks.add(("FULL", s_, "A", r))
        for s_ in self.sib_planned():
            for r in range(sr):
                ks.add(("SIB-A2", s_, "A2", r))
                ks.add(("SIB-A3", s_, "A3", r))
        return ks | set(self.u_values())

    def u_values(self):
        """{key: {"sha": reply sha256 or None, "hash": STATE_HASH fields or None, "setup": bool, "what": give-back line,
        "hwhy": why the hash is missing}} for every key RUN (reached).  ok = answered without error with >= 1 token (sha),
        its STATE_HASH line logged (hash; T2: with the class's give-back line, as before; full A: a valid control).
        Round 4 (before any data): the full A's and A2 / A3's hash counts only if the bench recorded its distance
        |L - (prompt + completion - 1)| <= GB.HASH_L_TOL (F1; no distance recorded -> missing); setup = the key's
        scenario happened (T2: the rep's setup valid; full A: the control valid - A ended after B, its give-back line;
        sibling: step 1 valid and C without error) (F3)"""
        if self._u is not None:
            return self._u
        d = {}

        def sha_of(it, req):
            return it.get("sha") if it.get("sha") and not (req or {}).get("err") and (it.get("completion_tokens") or 0) > 0 else None

        def near(h, dl, why):
            if h is None:
                return None, why or "hash missing"
            if not isinstance(dl, (int, float)) or dl > GB.HASH_L_TOL:
                return None, f"hash missing (its L off by {dl} > {GB.HASH_L_TOL})" if dl is not None else "hash missing (no L distance recorded)"
            return h, ""
        for s_ in self.sizes():
            S = (self.gb.get("sizes") or {}).get(str(s_)) or {}
            for r in S.get("reps", []):
                for c in CLASSES:
                    it = r.get(c)
                    if it:
                        h = it.get("hash") if it.get("hash") and (it.get("gb") or {}).get("cls") == c else None
                        d[("T2", s_, c, r.get("rep"))] = {"sha": sha_of(it, it.get("req")), "hash": h,
                                                          "setup": bool((r.get("setup") or {}).get("valid")), "what": None,
                                                          "hwhy": "" if h else "hash missing (or not with its class's give-back line)"}
            for x in S.get("full", []):
                a = x.get("a") or {}
                ok = bool(x.get("valid") and x.get("gb"))
                h, hw = near(x.get("a_hash"), x.get("a_hash_dL"), x.get("a_hash_why")) if ok else (None, x.get("why") or "invalid")
                d[("FULL", s_, "A", x.get("rep"))] = {"sha": sha_of(a, a), "hash": h, "setup": ok,   # round 5: sha whenever A answered
                                                      "what": (x.get("gb") or {}).get("what"), "hwhy": hw}
        for s_ in self.sib_sizes():
            for x in self.sib(s_, valid=False):
                su = bool(x.get("valid") and not ((x.get("c") or {}).get("req") or {}).get("err"))
                for w in ("a2", "a3"):
                    it = x.get(w) or {}
                    ok = bool(it.get("ok"))
                    h, hw = near(it.get("hash"), it.get("hash_dL"), it.get("hash_why")) if ok else (None, it.get("why") or "not ok")
                    d[(f"SIB-{w.upper()}", s_, w.upper(), x.get("rep"))] = {"sha": sha_of(it, it.get("req")) if ok else None,
                                                                         "hash": h, "setup": su, "what": None, "hwhy": hw}
        self._u = d
        return d

    def cut(self):
        """round 4 (F4): why this arm did not reach every planned key - gb.json partial / a stop reason, a size or sibling
        cell skipped or deadline-trimmed (the bench's 'trimmed', or fewer records than planned) -> [reasons]"""
        g = self.gb or {}
        why = []
        if g.get("partial") or g.get("stop"):
            st_ = g.get("stop")
            why.append(f"gb.json partial{f' (stop: {st_})' if st_ else ''}")
        ar = g.get("args") or {}
        try:
            reps, fr, sr = int(ar.get("reps") or 0), int(ar.get("full_reps") or 0), int(ar.get("sib_reps") or 0)
        except ValueError:
            reps, fr, sr = 0, 0, 0
        for s_ in [int(x) for x in str(ar.get("sizes") or "").split(",") if x.strip().isdigit()]:
            S = (g.get("sizes") or {}).get(str(s_))
            if not S or S.get("skipped"):
                why.append(f"{kname(s_)} {'skipped' if S else 'not run'}")
                continue
            if S.get("trimmed"):
                why.append(f"{kname(s_)} trimmed ({', '.join(S['trimmed'])})")
            elif len(S.get("reps", [])) < reps + 1 or len(S.get("full", [])) < fr:
                why.append(f"{kname(s_)} short ({len(S.get('reps', []))} of {reps + 1} reps, {len(S.get('full', []))} of {fr} fulls)")
        for s_ in self.sib_planned():
            S = (g.get("sib") or {}).get(str(s_))
            if not S or S.get("skipped"):
                why.append(f"sibling {kname(s_)} {'skipped' if S else 'not run'}")
            elif S.get("trimmed"):
                why.append(f"sibling {kname(s_)} trimmed ({', '.join(S['trimmed'])})")
            elif len(S.get("reps", [])) < sr:
                why.append(f"sibling {kname(s_)} short ({len(S.get('reps', []))} of {sr})")
        return why

    def mmq(self):
        m = self.kinds("mmq")
        return (m[-1]["inplace"], m[-1]["layers"]) if m else None

    def startup(self):
        s = self.kinds("startup")
        if not s:
            return None
        x = s[-1]
        return (x["direct"], x["verify"], x["copy_direct"]) if not x.get("ignored") else ("ignored",)


def parse_map(s):
    m = {}
    for kv in (s or "").split(","):
        if "=" in kv:
            k, v = kv.split("=", 1)
            m[k.strip()] = v.strip()
    return m


def a_rule(lbl, s, b1, b2, l6, ns):
    """(a) at one size, the l6 window's rule unchanged (copied from summary()'s per-size loop): -> (line, status, criterion);
    status PASS / FAIL / INCONCLUSIVE / INFO (INFO only below LARGE)"""
    big = s >= LARGE
    if None in (b1, b2, l6):
        return (f"==> (a) {lbl}: BASE {f(b1)} / BASE2 {f(b2)} / L6 {f(l6)} ms - missing {'INCONCLUSIVE' if big else '(small cell) INFO'}",
                "INCONCLUSIVE" if big else "INFO", f"(a) {lbl} no data")
    drift = max(b1, b2) / min(b1, b2) - 1 if min(b1, b2) > 0 else float("inf")
    hi = max(b1, b2) * (1 + A_FAIL_TOL) + A_FAIL_ABS
    gain = min(b1, b2) - A_GAIN_MS
    head = (f"==> (a) {lbl}: L6 p50 {l6:.1f} ms vs BASE {b1:.1f} / BASE2 {b2:.1f} ms ({l6 - min(b1, b2):+.1f} ms vs the "
            f"faster; own-checkpoint n {ns['BASE']}/{ns['BASE2']}/{ns['L6']}; drift {drift * 100:.1f} %)")
    weak = min(ns.values()) < A_MIN_N or drift > A_DRIFT
    why = (f"own-checkpoint fulls {ns} (want >= {A_MIN_N} each)" if min(ns.values()) < A_MIN_N
           else f"BASE / BASE2 drift {drift * 100:.1f} % > {A_DRIFT * 100:.0f} %") if weak else ""
    if big and weak:
        return f"{head}: {why} INCONCLUSIVE", "INCONCLUSIVE", f"(a) {lbl} {why}"
    if l6 > hi:
        return f"{head}: above max x {1 + A_FAIL_TOL:.2f} + {A_FAIL_ABS:.0f} = {hi:.1f} ms FAIL", "FAIL", f"(a) {lbl} slower"
    if big:
        good = l6 <= gain
        return (f"{head}: want <= min - {A_GAIN_MS:.0f} = {gain:.1f} ms {'PASS' if good else 'INCONCLUSIVE (no gain shown)'}",
                "PASS" if good else "INCONCLUSIVE", f"(a) {lbl}" + ("" if good else " no gain"))
    return (f"{head}: small cell, not above {hi:.1f} ms{f' ({why}: info only below {LARGE // 1000}K)' if weak else ''} INFO",
            "INFO", f"(a) {lbl}")


def full32_rules(A, need, p, ok, inc, fail):
    """l6s round 3 (before any data; Codex-Astra #23618): (path) and (a) of the l6 window, unchanged, on the 32K
    full-control block of the timed arms (gb.json 'full32')"""
    s = GB.FULL32_SIZE
    lbl = f"{kname(s)} full block"
    # (path): the l6 window's code on the block's own-checkpoint fulls
    path_ok = True
    if need("L6"):
        fl = [own_moved(it["gb"].get("what")) for it in A["L6"].f32_own()]
        mv = sum(1 for m in fl if m)
        share = mv / len(fl) if fl else None
        good = share is not None and share >= MOVED_MIN
        p(f"==> (path) L6 {lbl}: {mv} of {len(fl)} own-checkpoint full controls moved ({'-' if share is None else f'{share * 100:.1f} %'}, "
          f"want >= {MOVED_MIN * 100:.0f} %; block {A['L6'].f32_meta()}) {'PASS' if good else 'INCONCLUSIVE'}")
        path_ok = path_ok and good
    else:
        p(f"==> (path) L6 {lbl}: not run INCONCLUSIVE")
        path_ok = False
    for n in ("BASE", "BASE2"):
        if not need(n):
            p(f"==> (path) {n} {lbl}: not run INCONCLUSIVE")
            path_ok = False
            continue
        fl = [own_moved(it["gb"].get("what")) for it in A[n].f32_own()]
        mv = sum(1 for m in fl if m)
        good = mv == 0                               # (the l6 window's rule as is; an empty block fails (a)'s n floor)
        p(f"==> (path) {n} {lbl}: {mv} of {len(fl)} own-checkpoint full controls moved (want 0: copied; block {A[n].f32_meta()}) "
          f"{'PASS' if good else 'INCONCLUSIVE'}")
        path_ok = path_ok and good
    (ok if path_ok else inc).append(f"(path) {lbl}")
    no = {n: len(A[n].f32()) - len(A[n].f32_own()) for n in TIMED if need(n)}
    if any(no.values()):
        p(f"==> info (a) {lbl}: valid fulls without own checkpoint (not in (a) / (path)): "
          f"{' / '.join(f'{k} {v}' for k, v in no.items())} INFO")
    # (a): the l6 window's rule at 32K (a_rule = its per-size code)
    b1, b2, l6 = (med(A["BASE"].f32_totals()) if need("BASE") else None,
                  med(A["BASE2"].f32_totals()) if need("BASE2") else None,
                  med(A["L6"].f32_totals()) if need("L6") else None)
    ns = {n: (len(A[n].f32_own()) if need(n) else 0) for n in TIMED}
    line, st, crit = a_rule(lbl, s, b1, b2, l6, ns)
    p(line)
    {"FAIL": fail, "INCONCLUSIVE": inc, "PASS": ok}[st].append(crit)


def summary(a):
    out = []

    def p(s=""):
        out.append(s)

    amap = parse_map(getattr(a, "arm_map", None))
    so = bool(getattr(a, "sib_only", False))           # l6s: the sibling rules + global validity only
    arms = a.arms.split()
    planned = (a.planned or a.arms).split()
    A = {n: Arm(a.dir, n, amap.get(n)) for n in arms}
    inc, fail, ok = [], [], []

    def need(n):
        return n in A and A[n].gb is not None

    p(f"# L6{'s window summary (SIBLING ONLY)' if so else ' window summary'}{(' ' + a.tag) if a.tag else ''}")
    if so:
        p("(l6s, --sib-only: judged are the sibling rules (sib-n / sib-decidable / sib-path / sib-ttft / sib-identity), the (c) "
          "sibling move/same-slot pair, (path) and (a) on the 32K full-control block of the timed arms (l6s round 3, the l6 "
          "window's rules unchanged) and global validity (MMQ 48 of 48, power.limit, no restart, startup lines, slot-restore / "
          "CUDA errors); (path) / (a) at other sizes, (b), the T2 / full-A parts of (c) and speed are not part of this window)")
    if amap:
        p(f"(arm map: {', '.join(f'{k} <- {v}/' for k, v in amap.items())})")
    p()
    p(f"arms run: {' '.join(arms)}; planned: {' '.join(planned)}")
    miss = [n for n in planned if not need(n)]
    if miss:
        inc.append(f"planned arm(s) without data: {' '.join(miss)}")
    for n in TIMED:
        if not need(n):
            inc.append(f"no {n} data")
    have = [n for n in TIMED if need(n)]
    sizes = sorted(set().union(*[set(A[n].sizes()) for n in have])) if have else []

    # ---- global per arm
    p()
    p("## Validity per arm")
    p("arm | MMQ in place | GIVEBACK_DIRECT startup | GIVEBACK_MOVE startup | power.limit | restarts | speed tok/s (vs BASE) | setup valid | slot restore failed | CUDA error")
    p("--- | --- | --- | --- | --- | --- | --- | --- | --- | ---")
    base_speed = (A["BASE"].speed or {}).get("median_tok_s") if "BASE" in A else None
    all_limits = set()
    for n in arms:
        x = A[n]
        why = []
        mm = x.mmq()
        if mm != MMQ_WANT:
            why.append(f"MMQ in place {mm}")
        su = x.startup()
        if su != DIRECT_STARTUP:
            why.append(f"GIVEBACK_DIRECT startup {su}, want {DIRECT_STARTUP}")
        mv_want = "on" if n in L6_ARMS else None
        if x.move_startup != mv_want:
            why.append(f"GIVEBACK_MOVE startup {x.move_startup}, want {mv_want}")
        if len(x.limits) != 1:
            why.append(f"power.limit {sorted(x.limits) or 'none'}")
        all_limits |= x.limits
        if x.restarts:
            why.append(f"{x.restarts} engine restart line(s)")
        sp = (x.speed or {}).get("median_tok_s")
        rel = None if not sp or not base_speed else sp / base_speed - 1
        if n in TIMED and not so:
            if sp is None:
                why.append("no speed sanity")
            elif rel is not None and abs(rel) > SPEED_TOL:
                why.append(f"speed {sp:.0f} tok/s {rel * 100:+.1f} % vs BASE (> {SPEED_TOL * 100:.0f} %)")
        reps = [r for s in x.sizes() for r in ((x.gb or {}).get("sizes", {}).get(str(s), {}).get("reps", [])) if not r.get("prime")]
        sv = f"{sum(1 for r in reps if (r.get('setup') or {}).get('valid'))}/{len(reps)}"
        p(f"{n} | {mm} | {su} | {x.move_startup} | {sorted(x.limits)} | {x.restarts} | {f(sp, 0)} "
          f"({'-' if rel is None else f'{rel * 100:+.1f} %'}) | {sv} | {x.slotfail} | {x.cuda}")
        if why:
            inc.append(f"{n}: " + "; ".join(why))
        if x.gb is not None and x.gb.get("partial"):
            p(f"(note: {n} gb.json is partial: {x.gb.get('stop')})")
    if len(all_limits) > 1:
        inc.append(f"power.limit differs between arms: {sorted(all_limits)}")
    sf_ref = max([A[n].slotfail for n in ("BASE", "BASE2") if n in A] or [0])
    for n, ref_n, rn in (("L6", sf_ref, "max of BASE / BASE2"), ("VL6", A["HBASE"].slotfail if "HBASE" in A else sf_ref, "HBASE")):
        if n in A:
            st = "PASS" if A[n].slotfail <= ref_n else "FAIL"
            p(f"==> slot restore failed {n}: {A[n].slotfail} 'restoring slot .. failed' line(s), reference {ref_n} ({rn}) {st}")
            for t in A[n].slotfail_text[:4]:
                p(f"    {t}")
            (ok if st == "PASS" else fail).append(f"slot restore failed {n}")
    for n in arms:
        if A[n].cuda:
            st = "FAIL" if n in L6_ARMS else "INCONCLUSIVE"
            p(f"==> CUDA error {n}: {A[n].cuda} line(s) {st}")
            for t in A[n].cuda_text[:4]:
                p(f"    {t}")
            (fail if st == "FAIL" else inc).append(f"CUDA error {n}")
    p()

    # ---- tables
    if so:
        sizes = []                                   # l6s: no full / T2 cells (gb.json args sizes '')
    if so:                                           # l6s round 3: the 32K full-control block (timed arms)
        p(f"## 32K full-control block (l6s round 3; timed arms, before the sibling cell: 'in X ms' p50 / p95 over the own-checkpoint fulls)")
        p("arm | block | n own (all valid) | moved | total p50 / p95 | copy p50 | A TTFT p50 ms")
        p("--- | --- | --- | --- | --- | --- | ---")
        for n in arms:
            if not need(n) or (A[n].gb or {}).get("full32") is None:
                continue
            v = A[n].f32_own()
            tt = [it["gb"]["total_ms"] for it in v]
            cp = [it["gb"]["copy_ms"] for it in v if it["gb"].get("copy_ms") is not None]
            p(f"{n} | {A[n].f32_meta()} | {len(v)} ({len(A[n].f32())}) | {sum(1 for it in v if own_moved(it['gb'].get('what')))} | "
              f"{f(med(tt))} / {f(pct(tt, 95))} | {f(med(cp))} | "
              f"{f(med([it['a']['ttft'] * 1000.0 for it in v if (it.get('a') or {}).get('ttft') is not None]))}")
        p()
    if not so:
        p("## Full give-backs (the controls: 'in X ms' p50 / p95 over the own-checkpoint fulls, n, moved)")
        p("size | arm | n own (all valid) | moved | total p50 / p95 | copy p50 | A TTFT p50 ms")
        p("--- | --- | --- | --- | --- | --- | ---")
    for s in sizes:
        for n in arms:
            if not need(n):
                continue
            v = A[n].fulls_own(s)
            mv = sum(1 for it in v if own_moved(it["gb"].get("what")))
            tt = [it["gb"]["total_ms"] for it in v]
            cp = [it["gb"]["copy_ms"] for it in v if it["gb"].get("copy_ms") is not None]
            p(f"{kname(s)} | {n} | {len(v)} ({len(A[n].fulls(s))}) | {mv} | {f(med(tt))} / {f(pct(tt, 95))} | {f(med(cp))} | "
              f"{f(med(A[n].metric(s, 'full', 'ttft')))}")
    if not so:
        p()
        p("## T2 cells (measured reps: give-back total p50, prompt_ms p50, TTFT p50; n = valid setup + class line / class line / items)")
        p("cell | arm | n | total p50 | prompt_ms p50 | TTFT p50 ms")
        p("--- | --- | --- | --- | --- | ---")
    for s in sizes:
        for cls in CLASSES:
            for n in arms:
                if not need(n):
                    continue
                v = A[n].valid_b(s, cls)
                p(f"{kname(s)} {cls} | {n} | {len(v)}/{len(A[n].valid(s, cls))}/{len(A[n].items(s, cls))} | "
                  f"{f(med([it['gb']['total_ms'] for it in v]))} | {f(med(A[n].metric(s, cls, 'prompt')))} | {f(med(A[n].metric(s, cls, 'ttft')))}")
    p()

    p("## Decision lines")
    # ---- (path): on the own-checkpoint full controls only (round 3, C2)
    path_ok = True
    if so:
        full32_rules(A, need, p, ok, inc, fail)      # l6s round 3: (path) / (a) on the 32K full-control block only
    elif need("L6"):
        ol = A["L6"].own_lines()
        fl = [own_moved(it["gb"].get("what")) for s in sizes for it in A["L6"].fulls_own(s)]
        mv = sum(1 for m in fl if m)
        share = mv / len(fl) if fl else None
        good = share is not None and share >= MOVED_MIN
        p(f"==> (path) L6: {mv} of {len(fl)} own-checkpoint full controls moved ({'-' if share is None else f'{share * 100:.1f} %'}, "
          f"want >= {MOVED_MIN * 100:.0f} %) {'PASS' if good else 'INCONCLUSIVE'}")
        p(f"==> (path) info L6: engine-wide {sum(ol)} of {len(ol)} 'all it holds, and N checkpoint(s) of its own' lines moved "
          f"({'-' if not ol else f'{sum(ol) / len(ol) * 100:.1f} %'}; the setups' and the sibling cell's give-backs too) INFO")
        path_ok = path_ok and good
    else:
        p("==> (path) L6: not run INCONCLUSIVE")
        path_ok = False
    for n in (() if so else ("BASE", "BASE2")):
        if not need(n):
            path_ok = False
            continue
        fl = [own_moved(it["gb"].get("what")) for s in sizes for it in A[n].fulls_own(s)]
        mv = sum(1 for m in fl if m)
        el = A[n].own_lines()
        good = mv == 0
        p(f"==> (path) {n}: {mv} of {len(fl)} own-checkpoint full controls moved (want 0: copied); engine-wide {sum(el)} of {len(el)} "
          f"own-checkpoint lines moved (info: admitted to the same slot) {'PASS' if good else 'INCONCLUSIVE'}")
        path_ok = path_ok and good
    if not so:
        (ok if path_ok else inc).append("(path)")
    for s in sizes:
        no = {n: len(A[n].fulls(s)) - len(A[n].fulls_own(s)) for n in TIMED if need(n)}
        if any(no.values()):
            p(f"==> info (a) {kname(s)}: valid fulls without own checkpoint (not in (a) / (path)): "
              f"{' / '.join(f'{k} {v}' for k, v in no.items())} INFO")

    # ---- (a) primary: full give-back totals (own-checkpoint fulls only, round 3 C2)
    for s in sizes:
        b1, b2, l6 = (med(A["BASE"].full_totals(s)) if need("BASE") else None,
                      med(A["BASE2"].full_totals(s)) if need("BASE2") else None,
                      med(A["L6"].full_totals(s)) if need("L6") else None)
        ns = {n: (len(A[n].fulls_own(s)) if need(n) else 0) for n in TIMED}
        big = s >= LARGE
        if None in (b1, b2, l6):
            p(f"==> (a) {kname(s)} full: BASE {f(b1)} / BASE2 {f(b2)} / L6 {f(l6)} ms - missing {'INCONCLUSIVE' if big else '(small cell) INFO'}")
            if big:
                inc.append(f"(a) {kname(s)} no data")
            continue
        drift = max(b1, b2) / min(b1, b2) - 1 if min(b1, b2) > 0 else float("inf")
        hi = max(b1, b2) * (1 + A_FAIL_TOL) + A_FAIL_ABS
        gain = min(b1, b2) - A_GAIN_MS
        head = (f"==> (a) {kname(s)} full: L6 p50 {l6:.1f} ms vs BASE {b1:.1f} / BASE2 {b2:.1f} ms ({l6 - min(b1, b2):+.1f} ms vs the "
                f"faster; own-checkpoint n {ns['BASE']}/{ns['BASE2']}/{ns['L6']}; drift {drift * 100:.1f} %)")
        weak = min(ns.values()) < A_MIN_N or drift > A_DRIFT
        why = (f"own-checkpoint fulls {ns} (want >= {A_MIN_N} each)" if min(ns.values()) < A_MIN_N
               else f"BASE / BASE2 drift {drift * 100:.1f} % > {A_DRIFT * 100:.0f} %") if weak else ""
        if big and weak:
            p(f"{head}: {why} INCONCLUSIVE")
            inc.append(f"(a) {kname(s)} {why}")
        elif l6 > hi:
            p(f"{head}: above max x {1 + A_FAIL_TOL:.2f} + {A_FAIL_ABS:.0f} = {hi:.1f} ms FAIL")
            fail.append(f"(a) {kname(s)} slower")
        elif s >= LARGE:
            good = l6 <= gain
            p(f"{head}: want <= min - {A_GAIN_MS:.0f} = {gain:.1f} ms {'PASS' if good else 'INCONCLUSIVE (no gain shown)'}")
            (ok if good else inc).append(f"(a) {kname(s)}" + ("" if good else " no gain"))
        else:
            p(f"{head}: small cell, not above {hi:.1f} ms{f' ({why}: info only below {LARGE // 1000}K)' if weak else ''} INFO")

    # ---- (b) no pool starvation (T2: valid setup + class line, n floor at >= 32K, round 3 C3)
    for s in sizes:
        for cls in CLASSES + ("full",):
            nb = {n: (len(A[n].valid_b(s, cls)) if need(n) else 0) for n in TIMED} if cls in CLASSES else None
            low = nb is not None and min(nb.values()) < B_MIN_N
            for which in ("prompt", "ttft"):
                v = {n: (med(A[n].metric(s, cls, which)) if need(n) else None) for n in TIMED}
                lbl = f"{kname(s)} {cls} {'prompt_ms' if which == 'prompt' else 'TTFT'}{' (A request)' if cls == 'full' else ''}"
                nt = f" (n {nb['BASE']}/{nb['L6']}/{nb['BASE2']} with valid setup + class line)" if nb else ""
                refs = [x for x in (v["BASE"], v["BASE2"]) if x is not None]
                if low and s >= LARGE:
                    p(f"==> (b) {lbl}: BASE {f(v['BASE'])} / BASE2 {f(v['BASE2'])} / L6 {f(v['L6'])} ms{nt}: fewer than {B_MIN_N} "
                      f"in an arm INCONCLUSIVE")
                    inc.append(f"(b) {lbl} n < {B_MIN_N}")
                    continue
                if v["L6"] is None or not refs:
                    if cls == "full" and which == "prompt":
                        p(f"==> (b) {lbl}: not logged (no prompt line for the A requests) INFO")
                        continue
                    if s < LARGE:
                        p(f"==> (b) {lbl}: BASE {f(v['BASE'])} / BASE2 {f(v['BASE2'])} / L6 {f(v['L6'])} ms{nt} - missing (small cell) INFO")
                        continue
                    p(f"==> (b) {lbl}: BASE {f(v['BASE'])} / BASE2 {f(v['BASE2'])} / L6 {f(v['L6'])} ms - missing INCONCLUSIVE")
                    inc.append(f"(b) {lbl} no data")
                    continue
                cap = max(refs) * (1 + B_TOL) + B_ABS_MS
                good = v["L6"] <= cap
                p(f"==> (b) {lbl}: L6 p50 {v['L6']:.1f} ms vs BASE {f(v['BASE'])} / BASE2 {f(v['BASE2'])} ms, cap {cap:.1f} ms{nt}"
                  f"{f'; n < {B_MIN_N}: info only below {LARGE // 1000}K, the FAIL rule applies' if low else ''} {'PASS' if good else 'FAIL'}")
                (ok if good else fail).append(f"(b) {lbl}")
    for n in arms:
        x = A[n]
        p(f"==> info checkpoint timing {n}: capture stopped capture_ms p50 {f(med(x.capture_ms))} (n {len(x.capture_ms)}), "
          f"discard_ms p50 {f(med(x.discard_ms))} (n {len(x.discard_ms)}), checkpoint-pool lines {len(x.pool_text)} INFO")
        for t in x.pool_text[:3]:
            p(f"    {t}")

    # ---- (c) identity, timed arms (T2 replies)
    for n in arms:
        if need(n):
            for S in A[n].gb.get("sizes", {}).values():
                for r in S.get("reps", []):
                    for cls in CLASSES:
                        if r.get(cls):
                            r[cls]["_rep"] = r.get("rep")

    def shas(n):
        d = {}
        if not need(n):
            return d
        for s in A[n].sizes():
            for cls in CLASSES:
                for it in A[n].items(s, cls, prime=True):
                    if it.get("sha") and not (it.get("req") or {}).get("err") and (it.get("completion_tokens") or 0) > 0:
                        d[(s, cls, it.get("_rep"))] = it["sha"]
        return d

    def keys_txt(ks):
        return ", ".join(f"{kname(k[0])} {k[1]} rep {k[2]}" for k in ks[:8])

    if so:
        pass                                         # l6s: no T2 cells
    elif all(need(n) for n in TIMED):
        S3 = [shas(n) for n in TIMED]
        common = sorted(set(S3[0]) & set(S3[1]) & set(S3[2]))
        diff = [k for k in common if len({S3[0][k], S3[1][k], S3[2][k]}) > 1]
        st = "FAIL" if diff else ("INCONCLUSIVE" if not common else "PASS")
        p(f"==> (c) identity BASE / L6 / BASE2: {len(common) - len(diff)} of {len(common)} keys identical in all three"
          + (f"; differ: {keys_txt(diff)}" if diff else "") + f" {st}")
        {"FAIL": fail, "INCONCLUSIVE": inc, "PASS": ok}[st].append("(c) identity BASE/L6/BASE2")
    else:
        p("==> (c) identity BASE / L6 / BASE2: an arm missing INCONCLUSIVE")
        inc.append("(c) identity: arms missing")

    # ---- (c) untimed VL6 vs HBASE over the EXPECTED keys (round 3, C1 / G1)
    if need("VL6") and need("HBASE"):
        uv, uh = A["VL6"].u_values(), A["HBASE"].u_values()
        exp = A["VL6"].u_expected() | A["HBASE"].u_expected()

        def ktxt(ks):
            return ", ".join(f"{kname(k[1])}{'' if k[0] != 'T2' else ' ' + k[2]} rep {k[3]}" for k in ks[:6])

        # round 4 (F4): an arm cut short (partial / stop / skipped / trimmed) -> its unreached keys are missing, never FAIL
        cuts = {n: A[n].cut() for n in ("VL6", "HBASE")}
        for n, w in cuts.items():
            if w:
                p(f"==> info (c) {n} did not reach every planned key: {'; '.join(w)} (its unreached keys count as missing: "
                  f"INCONCLUSIVE, never FAIL) INFO")
        for g in (("SIB-A2", "SIB-A3") if so else U_GROUPS):
            keys = sorted((k for k in exp if k[0] == g), key=lambda k: (k[1], k[2], k[3] if isinstance(k[3], int) else -1))
            for kind in ("sha", "hash"):
                pairs, one, none, diff, fmiss, dfields, excl = [], [], [], [], [], set(), 0
                unreached, bothbad, race = [], [], []
                for k in keys:
                    if k not in uh or k not in uv:              # F4: not reached in an arm (cut, or not planned there)
                        unreached.append((k, "/".join(n for n, u in (("HBASE", uh), ("VL6", uv)) if k not in u)))
                        continue
                    a, b = uh[k].get(kind), uv[k].get(kind)
                    # F3 (round 5): the scenario did not happen in either arm - the key leaves the expected set only when a
                    # value is missing; two values present are still compared (a difference stays FAIL)
                    if not uh[k].get("setup") and not uv[k].get("setup") and (a is None or b is None):
                        bothbad.append(k)
                        continue
                    if a is not None and b is not None:
                        pairs.append(k)
                        if kind == "sha":
                            if a != b:
                                diff.append(k)
                            continue
                        flds = (set(a) | set(b) | set(GB.HASH_KEYS)) - set(HASH_EXCLUDE)
                        miss = sorted(x for x in flds if x not in a or x not in b)
                        dd = sorted(x for x in flds if x in a and x in b and a[x] != b[x])
                        if dd:
                            diff.append(k)
                            dfields |= set(dd)
                        if miss:
                            fmiss.append((k, miss))
                        if any(a.get(x) != b.get(x) for x in HASH_EXCLUDE):
                            excl += 1
                    elif (a is None and not uh[k].get("setup")) or (b is None and not uv[k].get("setup")):
                        race.append((k, "HBASE" if a is None else "VL6"))   # round 5: missing where the setup failed (a race)
                    elif a is not None or b is not None:
                        w = "VL6" if b is None else "HBASE"
                        hw = (uv if b is None else uh)[k].get("hwhy") if kind == "hash" else ""
                        one.append((k, w + (f": {hw}" if hw else "")))
                    else:
                        none.append(k)
                why = []
                if diff:
                    why.append(f"differ: {ktxt(diff)}" + (f" in {'/'.join(sorted(dfields))}" if dfields else ""))
                if one:
                    why.append(f"missing in one arm only: {', '.join(f'{ktxt([k])} (missing in {w})' for k, w in one[:6])}")
                if none:
                    why.append(f"missing in both: {ktxt(none)}")
                if unreached:
                    why.append(f"not reached ({len(unreached)}): {', '.join(f'{ktxt([k])} (in {w})' for k, w in unreached[:4])}"
                               + (" ..." if len(unreached) > 4 else ""))
                if race:
                    why.append(f"setup invalid in one arm, value missing there ({len(race)}): "
                               f"{', '.join(f'{ktxt([k])} (in {w})' for k, w in race[:4])}")
                if fmiss:
                    why.append(f"field(s) missing: {', '.join(f'{ktxt([k])} {m}' for k, m in fmiss[:4])}")
                classes = {k[2] for k in pairs}
                thin = kind == "hash" and (len(pairs) < U_MIN_PAIRS[g] or (g == "T2" and not set(CLASSES) <= classes))
                if kind == "sha" and not pairs:
                    thin = True
                if thin:
                    why.append(f"{len(pairs)} pair(s) (want >= {U_MIN_PAIRS[g] if kind == 'hash' else 1}"
                               f"{' with turn and chain' if g == 'T2' and kind == 'hash' else ''})")
                st = "FAIL" if diff or one else ("INCONCLUSIVE" if none or fmiss or thin or unreached or race else "PASS")
                lbl = (f"==> (c) hash HBASE vs VL6 {U_NAME[g]} (STATE_HASH, every field but {'/'.join(HASH_EXCLUDE)}, ple_prev included)"
                       if kind == "hash" else f"==> (c) identity VL6 vs HBASE {U_NAME[g]} (reply sha256)")
                p(f"{lbl}: {len(pairs) - len(diff)} of {len(keys) - len(bothbad)} expected keys equal ({len(pairs)} pairs)"
                  + (f"; {'; '.join(why)}" if why else "") + (f"; {'/'.join(HASH_EXCLUDE)} differs on {excl} (info)" if excl else "")
                  + (f"; {len(bothbad)} key(s) left the expected set, setup invalid in both arms (info): {ktxt(bothbad)}" if bothbad else "")
                  + f" {st}")
                tag = f"(c) {'hash' if kind == 'hash' else 'identity VL6/HBASE'} {U_NAME[g]}"
                {"FAIL": fail, "INCONCLUSIVE": inc, "PASS": ok}[st].append(tag)
        # Q2 (l6s round 2, before any data; Codex-Astra #23615): the sibling move/same-slot pair - the same request
        # sequence, A2 from slot S_A's turn checkpoint in HBASE (copied path) and from the cache in VL6 (moved path), both
        # at or past q_est: A2 / A3 replies and STATE_HASH must agree on every such pair
        if so:
            qp, qinc, qdiff = [], [], []
            for s_ in sorted(set(A["VL6"].sib_sizes()) & set(A["HBASE"].sib_sizes())):
                hv = {x.get("rep"): x for x in A["HBASE"].sib(s_)}
                for x in A["VL6"].sib(s_):
                    r_, h_ = x.get("rep"), hv.get(x.get("rep"))
                    if h_ is None or Arm.sib_cls(h_) != SIB_SAME or Arm.sib_cls(x) != SIB_L6_SRC:
                        continue
                    miss_, dif_ = [], []
                    for w in ("A2", "A3"):
                        a_, b_ = uh.get((f"SIB-{w}", s_, w, r_)) or {}, uv.get((f"SIB-{w}", s_, w, r_)) or {}
                        if a_.get("sha") is None or b_.get("sha") is None:
                            miss_.append(f"{w} reply")
                        elif a_["sha"] != b_["sha"]:
                            dif_.append(f"{w} reply")
                        ha, hb = a_.get("hash"), b_.get("hash")
                        if ha is None or hb is None:
                            miss_.append(f"{w} hash ({(a_ if ha is None else b_).get('hwhy') or 'missing'})")
                            continue
                        flds = (set(ha) | set(hb) | set(GB.HASH_KEYS)) - set(HASH_EXCLUDE)
                        dd = sorted(f_ for f_ in flds if f_ in ha and f_ in hb and ha[f_] != hb[f_])
                        mf = sorted(f_ for f_ in flds if f_ not in ha or f_ not in hb)
                        if dd:
                            dif_.append(f"{w} hash {'/'.join(dd)}")
                        if mf:
                            miss_.append(f"{w} hash field(s) {mf}")
                    k_ = f"{kname(s_)} rep {r_}"
                    qp.append((s_, r_))
                    if dif_:
                        qdiff.append(f"{k_}: {', '.join(dif_)}")
                    if miss_:
                        qinc.append(f"{k_}: {', '.join(miss_)}")
            big_ok = [k_ for k_ in qp if k_[0] >= SIB_LARGE and not any(t.startswith(f"{kname(k_[0])} rep {k_[1]}:") for t in qinc)]
            st = "FAIL" if qdiff else ("INCONCLUSIVE" if qinc or not big_ok else "PASS")
            p(f"==> (c) sibling move/same-slot pair VL6 / HBASE: {len(qp)} counted pair(s) with HBASE A2 {SIB_SAME} and VL6 A2 "
              f"{SIB_L6_SRC}, both at or past q_est ({', '.join(f'{kname(a_)} rep {b_}' for a_, b_ in qp[:8]) or 'none'}), "
              f"{len(big_ok)} complete at >= {SIB_LARGE // 1000}K (want >= 1); A2 / A3 reply sha256 + STATE_HASH (every field but "
              f"{'/'.join(HASH_EXCLUDE)}, ple_prev included, |dL| <= {GB.HASH_L_TOL}) equal on every pair"
              + (f"; differ: {'; '.join(qdiff[:4])}" if qdiff else "") + (f"; missing: {'; '.join(qinc[:4])}" if qinc else "")
              + ("" if qp else " - no such pair") + f" {st}")
            {"FAIL": fail, "INCONCLUSIVE": inc, "PASS": ok}[st].append(
                "(c) sibling move/same-slot pair" + ("" if qp or qdiff else ": no such pair"))
        # the path under test in the untimed arms (G1)
        def moved_items(n):
            x, out_ = A[n], []
            for s_ in x.sizes():
                out_ += [own_moved(it["gb"].get("what")) for it in x.fulls_own(s_)]
            for s_ in x.sib_sizes():
                out_ += [own_moved((r.get("gb") or {}).get("what")) for r in x.sib(s_, valid=False) if r.get("valid")]
            return [m for m in out_ if m is not None]
        mv_v, mv_h = moved_items("VL6"), moved_items("HBASE")
        cache_v = sum(1 for s_ in A["VL6"].sib_sizes() for _, c in A["VL6"].sib_a2(s_) if c == SIB_L6_SRC)
        good = sum(mv_v) >= 1 and sum(mv_h) == 0 and cache_v >= 1
        p(f"==> (c) path under test VL6 / HBASE: VL6 {sum(mv_v)} of {len(mv_v)} own-checkpoint full give-backs moved (want >= 1), "
          f"HBASE {sum(mv_h)} of {len(mv_h)} moved (want 0), VL6 counted sibling reps with A2 from {SIB_L6_SRC} {cache_v} (want >= 1) "
          f"{'PASS' if good else 'INCONCLUSIVE'}")
        (ok if good else inc).append("(c) path under test VL6/HBASE")
        # round 4 (F2, Codex-Astra #23604.1): >= 1 full A key >= 32K that VL6 MOVED and HBASE COPIED (own-checkpoint lines),
        # with both A replies and both A hashes present and equal - the moved bytes were read back and agree
        mvp, mvp_why = [], {}
        for k in (() if so else sorted(k for k in exp if k[0] == "FULL" and k[1] >= LARGE)):
            v_, h_ = uv.get(k) or {}, uh.get(k) or {}
            if not (own_moved(v_.get("what")) is True and own_moved(h_.get("what")) is False):
                mvp_why["not moved in VL6 / copied in HBASE"] = mvp_why.get("not moved in VL6 / copied in HBASE", 0) + 1
                continue
            if not (v_.get("sha") and h_.get("sha") and v_.get("hash") and h_.get("hash")):
                mvp_why["a reply or hash missing"] = mvp_why.get("a reply or hash missing", 0) + 1
                continue
            flds = (set(v_["hash"]) | set(h_["hash"]) | set(GB.HASH_KEYS)) - set(HASH_EXCLUDE)
            if v_["sha"] != h_["sha"] or any(v_["hash"].get(x) is None or v_["hash"].get(x) != h_["hash"].get(x) for x in flds):
                mvp_why["reply or hash differs"] = mvp_why.get("reply or hash differs", 0) + 1
                continue
            mvp.append(k)
        good = len(mvp) >= 1
        if so:
            pass                                     # l6s: no full controls - the sibling path under test above stands for it
        else:
          p(f"==> (c) full-A move/copy pair VL6 / HBASE: {len(mvp)} full A key(s) >= {LARGE // 1000}K moved in VL6, copied in HBASE, "
          f"replies and STATE_HASH equal (want >= 1){f': {ktxt(mvp)}' if mvp else ''}"
          + (f"; other keys: {', '.join(f'{w} {c}' for w, c in sorted(mvp_why.items()))}" if mvp_why else "")
          + (" PASS" if good else " - no direct full-A move/copy pair INCONCLUSIVE"))
          (ok if good else inc).append("(c) full-A move/copy pair" + ("" if good else ": no direct full-A move/copy pair"))
    elif so:                                         # Q2: VL6 / HBASE are mandatory in l6s
        p(f"==> (c) sibling move/same-slot pair VL6 / HBASE: VL6 / HBASE {'not planned' if not all(n in planned for n in ('VL6', 'HBASE')) else 'without data'} "
          "(mandatory since l6s round 2) - no such pair INCONCLUSIVE")
        inc.append("(c) sibling move/same-slot pair: VL6 / HBASE not run")
    else:
        p("==> (c) VL6 / HBASE not run INCONCLUSIVE")
        inc.append("(c) VL6 / HBASE not run")

    # ---- (sib) the SIBLING cell (R1 prerequisite, R3 n floor, R4 path under test: round 3)
    sfail = []                                       # sibling FAILs: they count only when (sib-decidable) holds at >= 32K
    sib_sz = sorted(set().union(*[set(A[n].sib_sizes()) | set(A[n].sib_planned()) for n in TIMED if need(n)])) \
        if any(need(n) for n in TIMED) else []
    undec = []                                       # R1: (sib-decidable) failures at >= 32K (pre-pass: the lines below know it)
    for s_ in sib_sz:
        if s_ >= SIB_LARGE:
            for n in ("BASE", "BASE2"):
                v_ = A[n].sib_a2(s_) if need(n) else []
                if not v_ or sum(1 for _, c in v_ if c == SIB_SAME) / len(v_) < SIB_DECIDABLE_MIN:
                    undec.append(f"{kname(s_)} {n}")
    if not any(s_ >= SIB_LARGE for s_ in sib_sz):
        p(f"==> (sib-decidable) no sibling cell >= {SIB_LARGE // 1000}K planned or run (sizes {[kname(x) for x in sib_sz]}) INCONCLUSIVE")
        inc.append("(sib-decidable) no sibling data")
        undec.append("no sibling cell >= 32K")
    sfw = "FAIL" if not undec else f"FAIL -> INFO only (R1: (sib-decidable) failed at >= {SIB_LARGE // 1000}K)"
    for s in sib_sz:
        big = s >= SIB_LARGE
        for n in ("BASE", "BASE2", "L6"):
            if not need(n):
                continue
            src = {}
            for x, c in A[n].sib_a2(s):
                src[c] = src.get(c, 0) + 1
            allr = A[n].sib(s, valid=False)
            st1 = sum(1 for x in allr if x.get("valid"))
            cerr = sum(1 for x in allr if ((x.get("c") or {}).get("req") or {}).get("err"))
            pk = sum(1 for x in A[n].sib(s) if (x.get("c") or {}).get("parked_main"))
            mvd = sum(1 for x in A[n].sib(s) if own_moved((x.get("gb") or {}).get("what")))
            p(f"==> info (sib) {kname(s)} {n}: {len(A[n].sib(s))} of {len(allr)} reps counted (step 1 valid {st1}, C errors {cerr}; "
              f"moved {mvd}), A parked after C {pk}; A2 sources {' '.join(f'{k}:{v}' for k, v in sorted(src.items())) or '-'}; "
              f"A2 prompt_ms p50 {f(med(A[n].sib_metric(s, 'a2', 'prompt')))}, A2 TTFT p50 all sources {f(med(A[n].sib_metric(s, 'a2', 'ttft')))}, "
              f"A3 TTFT p50 {f(med(A[n].sib_metric(s, 'a3', 'ttft')))} / prompt_ms p50 {f(med(A[n].sib_metric(s, 'a3', 'prompt')))} ms INFO")
        # Q1 INFO: A2's depth (prompt line reused) vs q_est per arm and source class, counted reps
        for n in ("BASE", "BASE2", "L6", "VL6", "HBASE"):
            if not need(n) or not A[n].sib(s):
                continue
            by = {}
            for x in A[n].sib(s):
                by.setdefault(Arm.sib_src(x)[0], []).append((Arm.sib_depth(x), bool(x.get("a2_past_q"))))
            p(f"==> info (sib-depth) {kname(s)} {n}: A2 reused - q_est by source: " + "; ".join(
                f"{c}: n {len(v_)}, at/past q {sum(1 for _, b_ in v_ if b_)}, d "
                + ("/".join(f"{y:+d}" for y in (min(dl), int(med(dl)), max(dl))) + " (min/p50/max)"
                   if (dl := [y for y, _ in v_ if y is not None]) else "-")
                for c, v_ in sorted(by.items())) + " INFO")
        # R3: counted reps per arm
        nv = {n: (len(A[n].sib(s)) if need(n) else 0) for n in TIMED}
        good = min(nv.values()) >= SIB_MIN_VALID
        st = "PASS" if good else ("INCONCLUSIVE" if big else "INFO")
        p(f"==> (sib-n) {kname(s)}: counted sibling reps (step 1 valid, C ok, A2 / A3 ok) BASE {nv['BASE']} / L6 {nv['L6']} / "
          f"BASE2 {nv['BASE2']} (want >= {SIB_MIN_VALID} each{'' if big else f'; below {SIB_LARGE // 1000}K info only'}) {st}")
        if st == "PASS":
            ok.append(f"(sib-n) {kname(s)}")
        elif st == "INCONCLUSIVE":
            inc.append(f"(sib-n) {kname(s)} counted reps {nv}")
        for n in ("BASE", "BASE2"):
            v = A[n].sib_a2(s) if need(n) else []
            same = sum(1 for _, c in v if c == SIB_SAME)
            share = same / len(v) if v else None
            good = share is not None and share >= SIB_DECIDABLE_MIN
            st = "PASS" if good else ("INCONCLUSIVE" if big else "INFO")
            p(f"==> (sib-decidable) {kname(s)} {n}: A2 from slot S_A's turn checkpoint (at or past q_est) in {same} of {len(v)} counted reps "
              f"({'-' if share is None else f'{share * 100:.0f} %'}, want >= {SIB_DECIDABLE_MIN * 100:.0f} %"
              f"{'' if big else f'; below {SIB_LARGE // 1000}K info only'}) {st}")
            if st == "PASS":
                ok.append(f"(sib-decidable) {kname(s)} {n}")
            elif st == "INCONCLUSIVE":
                inc.append(f"(sib-decidable) {kname(s)} {n}")
        # R4: L6's path under test
        lv = A["L6"].sib_a2(s) if need("L6") else []
        lc = sum(1 for _, c in lv if c == SIB_L6_SRC)
        lshare = lc / len(lv) if lv else None
        lgood = lshare is not None and lshare >= SIB_L6_CACHE_MIN
        st = "PASS" if lgood else ("INCONCLUSIVE" if big else "INFO")
        p(f"==> (sib-path) {kname(s)} L6: A2 from {SIB_L6_SRC} at or past q_est in {lc} of {len(lv)} counted reps "
          f"({'-' if lshare is None else f'{lshare * 100:.0f} %'}, want >= {SIB_L6_CACHE_MIN * 100:.0f} %"
          f"{'' if big else f'; below {SIB_LARGE // 1000}K info only'}) {st}")
        if st == "PASS":
            ok.append(f"(sib-path) {kname(s)} L6")
        elif st == "INCONCLUSIVE":
            inc.append(f"(sib-path) {kname(s)} L6")
        # (sib-ttft): BASE / BASE2 over slot-turn-same-slot reps, L6 over cache-restore reps
        v = {n: (med(A[n].sib_metric(s, "a2", "ttft", SIB_SAME if n != "L6" else SIB_L6_SRC)) if need(n) else None) for n in TIMED}
        nn = {n: (len(A[n].sib_metric(s, "a2", "ttft", SIB_SAME if n != "L6" else SIB_L6_SRC)) if need(n) else 0) for n in TIMED}
        refs = [x for x in (v["BASE"], v["BASE2"]) if x is not None]
        nt = f"n {nn['BASE']}/{nn['BASE2']} same-slot, L6 {nn['L6']} {SIB_L6_SRC}, all at or past q_est"
        if big and (not min(nv.values()) >= SIB_MIN_VALID or not lgood):
            p(f"==> (sib-ttft) {kname(s)}: A2 TTFT p50 BASE {f(v['BASE'])} / BASE2 {f(v['BASE2'])} / L6 {f(v['L6'])} ms ({nt}) - "
              f"{'counted reps short' if min(nv.values()) < SIB_MIN_VALID else 'L6 path under test short'} INCONCLUSIVE")
            inc.append(f"(sib-ttft) {kname(s)} not decidable")
        elif v["L6"] is None or not refs:
            st = "INCONCLUSIVE" if big else "INFO"
            p(f"==> (sib-ttft) {kname(s)}: A2 TTFT p50 BASE {f(v['BASE'])} / BASE2 {f(v['BASE2'])} / L6 {f(v['L6'])} ms ({nt}) - missing {st}")
            if big:
                inc.append(f"(sib-ttft) {kname(s)} no data")
        else:
            cap = max(refs) + SIB_TTFT_ABS_MS
            good = v["L6"] <= cap
            p(f"==> (sib-ttft) {kname(s)}: L6 A2 TTFT p50 {v['L6']:.1f} ms vs BASE {f(v['BASE'])} / BASE2 {f(v['BASE2'])} ms ({nt}), "
              f"cap max + {SIB_TTFT_ABS_MS:.0f} = {cap:.1f} ms {'PASS' if good else sfw}")
            (ok if good else sfail).append(f"(sib-ttft) {kname(s)}")
    if all(need(n) for n in TIMED):
        S3 = [A[n].sib_shas() for n in TIMED]
        common = sorted(set(S3[0]) & set(S3[1]) & set(S3[2]))
        diff = [k for k in common if len({S3[0][k], S3[1][k], S3[2][k]}) > 1]
        st = "FAIL" if diff else ("INCONCLUSIVE" if not common else "PASS")
        p(f"==> (sib-identity) BASE / L6 / BASE2: {len(common) - len(diff)} of {len(common)} A2 / A3 replies identical in all three"
          + (f"; differ: {', '.join(f'{kname(k[0])} rep {k[1]} {k[2]}' for k in diff[:8])}" if diff else "")
          + f" {sfw if st == 'FAIL' else st}")
        {"FAIL": sfail, "INCONCLUSIVE": inc, "PASS": ok}[st].append("(sib-identity)")
    else:
        p("==> (sib-identity) an arm missing INCONCLUSIVE")
        inc.append("(sib-identity) arms missing")
    # R1: (sib-decidable) is a prerequisite - failed at >= 32K: the verdict is at best INCONCLUSIVE, sibling FAILs are INFO
    if undec:
        p(f"==> (sib) prerequisite (sib-decidable) failed at >= {SIB_LARGE // 1000}K ({'; '.join(undec)}): the verdict is INCONCLUSIVE "
          f"unless another criterion FAILs; sibling FAIL(s) reported as INFO only: {', '.join(sfail) or 'none'} INCONCLUSIVE")
        inc.append(f"(sib) prerequisite: (sib-decidable) failed at >= {SIB_LARGE // 1000}K")
    else:
        fail.extend(sfail)

    # ---- info: T2 totals and TTFT, L6 vs BASE
    for s in sizes:
        for cls in CLASSES:
            if need("BASE") and need("L6"):
                tb, tl = med(A["BASE"].metric(s, cls, "ttft")), med(A["L6"].metric(s, cls, "ttft"))
                gb_ = med([it["gb"]["total_ms"] for it in A["BASE"].valid_b(s, cls)])
                gl = med([it["gb"]["total_ms"] for it in A["L6"].valid_b(s, cls)])
                p(f"==> info {kname(s)} {cls}: give-back total p50 BASE {f(gb_)} / L6 {f(gl)} ms; T2 TTFT p50 BASE {f(tb)} / L6 {f(tl)} ms INFO")

    verdict = "FAIL" if fail else ("INCONCLUSIVE" if inc else "PASS")
    p()
    p(f"==> decide L6{' (l6s, sibling only)' if so else ''}: {verdict}" + (f" - failed: {', '.join(fail)}" if fail else "")
      + (f" - inconclusive: {'; '.join(inc)}" if inc else "") + f" ({len(ok)} criteria passed)")
    print("\n".join(out))
    return 0


def base_gate_sib(d):
    """l6s --sib-only: after BASE - is the sibling cell decidable at all?  rc 0 = go on, 1 = stop (why: line)."""
    x = Arm(Path(d).parent, Path(d).name)
    why, note = [], []
    if x.gb is None:
        why.append("no gb.json")
    else:
        pr = x.gb.get("probe")
        if pr is not None and not pr.get("ok"):
            why.append(f"early sibling probe failed at {kname(pr.get('size', 0))} (step 1 valid {pr.get('step1_valid')} of "
                       f"{pr.get('reps')}, A2 at A's turn checkpoint {pr.get('a2_past_q')}; A2 sources {pr.get('a2_sources')})")
        if x.mmq() != MMQ_WANT:
            why.append(f"MMQ in place {x.mmq()} (want 48 of 48)")
        for s in sorted(set(x.sib_planned()) | set(x.sib_sizes())):
            v = x.sib_a2(s)
            same = sum(1 for _, c in v if c == SIB_SAME)
            past = sum(1 for r, _ in v if r.get("a2_past_q"))
            print(f"==> BASE gate info: sibling {kname(s)}: {len(v)} counted reps (of {len(x.sib(s, valid=False))} run), A2 from slot "
                  f"S_A's turn checkpoint {same}, A2 reused >= A's turn checkpoint {past}")
            bad = []
            if len(v) < SIB_MIN_VALID:
                bad.append(f"{len(v)} counted reps (want >= {SIB_MIN_VALID})")
            if not v or same / len(v) < SIB_DECIDABLE_MIN:
                bad.append(f"A2 from S_A's turn checkpoint {same} of {len(v)} (want >= {SIB_DECIDABLE_MIN * 100:.0f} %; at or past q_est)")
            if bad:
                (why if s >= SIB_LARGE else note).append(f"sibling {kname(s)}: {', '.join(bad)}")
        if not any(s >= SIB_LARGE for s in x.sib_sizes()):
            why.append(f"no sibling cell >= {SIB_LARGE // 1000}K run")
    if note:
        print(f"==> BASE gate note: {'; '.join(note)} (below {SIB_LARGE // 1000}K: info only, not a stop)")
    if why:
        print(f"==> BASE gate: FAIL ({'; '.join(why)})")
        print(f"why: {'; '.join(why)}")
        return 1
    print(f"==> BASE gate: PASS (sibling only: every sibling size >= {SIB_LARGE // 1000}K has >= {SIB_MIN_VALID} counted reps and "
          f">= {SIB_DECIDABLE_MIN * 100:.0f} % A2 from S_A's turn checkpoint at or past q_est, MMQ 48 of 48)")
    return 0


def base_gate(d, min_n, min_full=A_MIN_N):
    """after BASE: does the bench produce the give-backs at all?  rc 0 = go on, 1 = stop (why: line).  Cells >= 32K:
    >= min_n turn / chain give-backs of their class AND >= min_full valid full give-backs (the primary metric); the 9K
    cell: a note only."""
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
            n = len(x.fulls(s))
            if n < min_full:
                (why if s >= LARGE else note).append(f"{kname(s)} full {n} valid give-backs (want >= {min_full})")
        pairs = {}
        for s in x.sizes():
            for r in ((x.gb.get("sizes") or {}).get(str(s)) or {}).get("reps", []):
                sl = (r.get("setup") or {}).get("slots") or {}
                k = f"{sl.get('t1')}/{sl.get('b')}"
                pairs[k] = pairs.get(k, 0) + 1
        for s in x.sib_sizes():
            v = x.sib_a2(s)
            same = sum(1 for _, c in v if c == SIB_SAME)
            print(f"==> BASE gate info: sibling {kname(s)}: A2 from slot S_A's turn checkpoint in {same} of {len(v)} counted reps "
                  f"(step 1 valid, C ok, A2 / A3 ok; of {len(x.sib(s, valid=False))} run; the summary needs >= {SIB_MIN_VALID} counted "
                  f"and >= {SIB_DECIDABLE_MIN * 100:.0f} % at >= {SIB_LARGE // 1000}K in BASE and BASE2; info here, not a stop)")
        print(f"==> BASE gate info: T1/B 'takes' slot pairs {' '.join(f'{k}:{v}' for k, v in sorted(pairs.items())) or 'none'} "
              f"(T1 and B must sit in different pipeline groups of 3 slots)")
    if note:
        print(f"==> BASE gate note: small cell short - {'; '.join(note)} (below {LARGE // 1000}K the summary treats missing data, "
              f"n < {A_MIN_N} and drift as INFO and applies only the regression FAIL rules where data exists; not a stop)")
    if why:
        print(f"==> BASE gate: FAIL ({'; '.join(why)})")
        print(f"why: {'; '.join(why)}")
        return 1
    print(f"==> BASE gate: PASS (every cell >= {LARGE // 1000}K has >= {min_n} give-backs of its class and >= {min_full} valid fulls, MMQ 48 of 48)")
    return 0


# ---- self-test --------------------------------------------------------------------------------------------------------
GBL = "strata batch: slot {slot} gave back {tok} tokens of this conversation ({what}) in {ms:.1f} ms path={path} copy_ms={cp:.1f}"


def _mk(root, name, *, moved=False, full_total=None, sha=None, hashes=None, speed=6500.0, n=13, nfull=12, mmq=48, limit=380,
        sizes=(128000, 64000, 32000, 9000), slotfail=0, cuda=0, move_startup=None, prompt_ms=None, ttft=None, a_ttft=None,
        b_moved=None, probe=None, valid=None, full_moved=None, a_prompt_ms=None, sib_sizes=(32000, 9000), sib_reps=6,
        sib_src=None, sib_sha=None, sib_ttft=None, setup_ok=None, full_own=None, full_sha=None, full_hash=None, sib_hash=None,
        sib_c_err=None, sib_a3_ok=None, planned_full=None, full_valid=None, full_dL=None, sib_dL=None, stop=None,
        skip_sizes=(), sib_skip=(), trimmed=None, sib_past=None, full32=0, f32_total=None, f32_moved=None, f32_own=None,
        f32_valid=None, f32_meta=None):
    """one synthetic arm: gb.json, speed.json, engine.log (MMQ, startup lines, every give-back line, the sibling cell's
    give-back / park / cache / prompt lines), server.out, power.csv.  nfull: int or f(size).  sib_src(size, rep) ->
    'same' | 'other' | 'cache' | 'main'; sib_sha(size, rep, 'A2' | 'A3'); sib_ttft(size, rep) in s (A2).  Round 3:
    setup_ok(size, rep); full_own(size, rep) (the full line names its own checkpoint); full_sha / full_hash(size, rep);
    sib_hash(size, rep, 'A2' | 'A3'); sib_c_err(size, rep); sib_a3_ok(size, rep); planned_full (gb.json args).  Round 4:
    full_valid(size, rep) (False: 'A ended before B'); full_dL(size, rep) / sib_dL(size, rep, w): the recorded hash
    distance (default 0); full_moved: bool or f(size, rep); stop: gb.json partial with that stop reason; skip_sizes /
    sib_skip: cells recorded as skipped; trimmed {size: [...]} (the bench's deadline note).  l6s round 2: sib_past(size,
    rep) -> A2 reached A's turn checkpoint (default True): q_est = A2's reused - 7 (past) or + 8192 (below; a periodic
    checkpoint).  l6s round 3: full32 = N full controls of the 32K block (gb.json 'full32'; 0 = not run); f32_total(r)
    in ms (default 90 + r % 3 with moved, else 150 + r % 3); f32_moved(r) (default moved); f32_own(r) / f32_valid(r)
    (default True); f32_meta: extra keys of the block (skipped / trimmed)"""
    d = Path(root) / name
    d.mkdir(parents=True, exist_ok=True)
    sha = sha or (lambda s, c, r: f"{s}{c}{r}")
    full_total = full_total or (lambda s, r: 0.002 * s + 90 + (r % 3))
    prompt_ms = prompt_ms or (lambda s, c, r: 200.0 + s / 1000 + (r % 3))
    ttft = ttft or (lambda s, c, r: 0.5 + s / 400000 + (r % 3) / 1000)
    a_ttft = a_ttft or (lambda s, r: 0.3 + s / 1000000 + (r % 3) / 1000)
    a_prompt_ms = a_prompt_ms or (lambda s, r: int(a_ttft(s, r) * 1000) - 20)
    nfull_of = nfull if callable(nfull) else (lambda s, _n=nfull: _n)
    sib_src = sib_src or (lambda s, r: "cache" if move_startup else "same")
    sib_sha = sib_sha or (lambda s, r, w: f"sib{s}{r}{w}")
    sib_ttft = sib_ttft or (lambda s, r: 0.35 + s / 1000000 + (r % 3) / 1000)
    full_moved = moved if full_moved is None else full_moved
    full_moved_of = full_moved if callable(full_moved) else (lambda s, r, _m=full_moved: _m)
    full_valid = full_valid or (lambda s, r: True)
    full_dL = full_dL or (lambda s, r: 0)
    sib_dL = sib_dL or (lambda s, r, w: 0)
    setup_ok = setup_ok or (lambda s, r: True)
    full_own = full_own or (lambda s, r: True)
    full_sha = full_sha or (lambda s, r: f"fa{s}{r}")
    sib_c_err = sib_c_err or (lambda s, r: False)
    sib_a3_ok = sib_a3_ok or (lambda s, r: True)
    sib_past = sib_past or (lambda s, r: True)
    b_moved = moved if b_moved is None else b_moved
    log = [f"strata serve: prompt MMQ reads resident experts in place (STRATA_MMQ_DIRECT=1): {mmq} of 48 layers",
           "strata batch: STRATA_SLOT_GIVEBACK_DIRECT=1 (verify=0, slot copy direct=1)"]
    if move_startup:
        log.append(f"strata batch: STRATA_GIVEBACK_MOVE=1 ({move_startup})")
    S = {}
    for s in sizes:
        if s in skip_sizes:
            S[str(s)] = {"skipped": True}
            continue
        reps = []
        for r in range(n + 1):
            rec = {"size": s, "rep": r, "prime": r == 0, "setup": {"valid": bool(setup_ok(s, r)), "slots": {"t1": 0, "b": 3}}}
            w = "all it holds, and 1 checkpoint of its own" + (", moved" if b_moved else "")
            log.append(GBL.format(slot=3, tok=180, what=w, ms=66.0, path="direct", cp=1.4))
            for cls in CLASSES:
                what = "its turn checkpoint" if cls == "turn" else "a checkpoint of its chain"
                g = {"kind": "gb", "slot": 0, "tokens": s - 100, "what": what, "cls": cls, "total_ms": 0.002 * s + 100,
                     "path": "direct-ckpt", "copy_ms": 0.0008 * s + 5, "verify_ms": None}
                log.append(GBL.format(slot=0, tok=s - 100, what=what, ms=g["total_ms"], path="direct-ckpt", cp=g["copy_ms"]))
                pm = prompt_ms(s, cls, r)
                rec[cls] = {"role": cls, "valid": True if valid is None else valid(s, cls, r), "why": "", "req": {},
                            "ttft_s": ttft(s, cls, r), "sha": sha(s, cls, r), "completion_tokens": 32, "gb": g, "gb_all": [g],
                            "verify": [], "hash": hashes(s, cls, r) if hashes else None,
                            "prompt_line": {"kind": "prompt", "prompt": s + 60, "reused": s, "read": 60, "read_ms": pm,
                                            "checkpoints": 12, "gen": 32}}
                log.append(f"strata serve: prompt {s + 60} tokens = {s} reused + 60 read in {int(pm)} ms (1.0 tok/s), "
                           f"32 generated in 300 ms (100.0 tok/s), drafts accepted 1 of 2, 12 checkpoints")
            reps.append(rec)
        fu = []
        for r in range(nfull_of(s)):
            w = ("all it holds, and 1 checkpoint of its own" + (", moved" if full_moved_of(s, r) else "")) if full_own(s, r) else "all it holds"
            fv = bool(full_valid(s, r))
            t = full_total(s, r)
            log.append(GBL.format(slot=0, tok=s + 50, what=w, ms=t, path="direct", cp=0.001 * s + 4))
            log.append(f"strata serve: prompt {s + 40} tokens = {s} reused + 40 read in {int(a_prompt_ms(s, r))} ms (1.0 tok/s), "
                       f"160 generated in 1500 ms (106.0 tok/s), drafts accepted 1 of 2, 12 checkpoints")
            fh_ = full_hash(s, r) if full_hash and fv else None
            fu.append({"size": s, "rep": r, "role": "full", "valid": fv, "why": "" if fv else "A ended before B (no switch back)",
                       "a": {"ttft": a_ttft(s, r), "prompt_tokens": s + 40, "completion_tokens": 160, "sha": full_sha(s, r)},
                       "a_hash": fh_, "a_hash_dL": full_dL(s, r) if fh_ else None,
                       "gb": {"kind": "gb", "slot": 0, "tokens": s + 50, "what": w, "cls": "full", "total_ms": t,
                              "path": "direct", "copy_ms": 0.001 * s + 4, "verify_ms": None} if fv else None})
        S[str(s)] = {"reps": reps, "full": fu, "skipped": False}
        if (trimmed or {}).get(s):
            S[str(s)]["trimmed"] = trimmed[s]
    f32 = None
    if full32:
        f32_total = f32_total or (lambda r: (90.0 if moved else 150.0) + (r % 3))
        f32_moved = f32_moved or (lambda r, _m=moved: _m)
        f32_own = f32_own or (lambda r: True)
        f32_valid = f32_valid or (lambda r: True)
        f32 = dict({"size": 32000, "reps_planned": full32, "full": [], "skipped": False}, **(f32_meta or {}))
        for r in range(full32):
            w = ("all it holds, and 1 checkpoint of its own" + (", moved" if f32_moved(r) else "")) if f32_own(r) else "all it holds"
            fv, t = bool(f32_valid(r)), f32_total(r)
            log.append(GBL.format(slot=0, tok=32050, what=w, ms=t, path="direct", cp=36.0))
            f32["full"].append({"size": 32000, "rep": r, "role": "full", "valid": fv, "why": "" if fv else "A ended before B (no switch back)",
                                "a": {"ttft": 0.33, "prompt_tokens": 32040, "completion_tokens": 160, "sha": f"f32{r}"},
                                "gb": {"kind": "gb", "slot": 0, "tokens": 32050, "what": w, "cls": "full", "total_ms": t,
                                       "path": "direct", "copy_ms": 36.0, "verify_ms": None} if fv else None})
    g = {"sizes": S, "args": {"sizes": ",".join(str(s) for s in sizes), "sib_sizes": ",".join(str(s) for s in sib_sizes),
                              "sib_reps": sib_reps, "reps": n,
                              "full_reps": planned_full if planned_full is not None else (nfull if not callable(nfull) else 12)}}
    if sib_reps:
        g["sib"] = {}
        for s in sib_sizes:
            if s in sib_skip:
                g["sib"][str(s)] = {"skipped": True}
                continue
            reps = []
            for r in range(sib_reps):
                w = "all it holds, and 1 checkpoint of its own" + (", moved" if moved else "")
                gl = GBL.format(slot=3, tok=s + 50, what=w, ms=60.0, path="direct", cp=1.0)
                log.append(gl)
                pl = f"strata serve: conversation cache: parked {s + 60} tokens in 30.0 ms; parked=1 bytes=1 evictions=0 snapshot_bytes=1 reused_kv_bytes=0 capture=async capture_ms=29.0 wait_ms=0.0"
                log.append(pl)
                kind = sib_src(s, r)
                if kind in ("same", "other"):
                    src_l = GBL.format(slot=3 if kind == "same" else 6, tok=s + 40, what="its turn checkpoint", ms=50.0, path="direct-ckpt", cp=40.0)
                elif kind == "cache":
                    src_l = f"strata serve: conversation cache: restored {s + 40} tokens (checkpoint) in 70.0 ms; parked=1 bytes=1"
                else:
                    src_l = None
                items = {}
                for which in ("a2", "a3"):
                    pr = (f"strata serve: prompt {s + 120} tokens = {s + 40} reused + 80 read in 150 ms (1.0 tok/s), 32 generated in "
                          f"300 ms (100.0 tok/s), drafts accepted 1 of 2, 9 checkpoints")
                    raw = ([src_l] if which == "a2" and src_l else []) + [pr]
                    log.extend(raw)
                    ln = [GB.parse_line(x) for x in raw]
                    okw = which == "a2" or bool(sib_a3_ok(s, r))
                    items[which] = {"ok": okw, "why": "" if okw else "error HTTP 500", "req": {} if okw else {"err": "HTTP 500"},
                                    "sha": sib_sha(s, r, which.upper()), "completion_tokens": 32,
                                    "ttft_s": sib_ttft(s, r) if which == "a2" else 0.2, "prompt_line": ln[-1],
                                    "lines": ln, "source": "-", "source_slot": None, "source_detail": "",
                                    "hash": sib_hash(s, r, which.upper()) if sib_hash else None,
                                    "hash_dL": sib_dL(s, r, which.upper()) if sib_hash else None}
                pq = bool(sib_past(s, r))
                reps.append({"size": s, "rep": r, "role": "sib", "valid": True, "why": "", "s_a": 3, "gb": GB.parse_line(gl),
                             "q_est": s + 40 - 7 if pq else s + 40 + 8192, "a2_past_q": pq,
                             "c": {"req": {"err": "HTTP 500"} if sib_c_err(s, r) else {}, "parked": [GB.parse_line(pl)],
                                   "parked_main": True, "parked_tokens": s + 60}, **items})
            g["sib"][str(s)] = {"reps": reps, "skipped": False}
    if f32 is not None:
        g["full32"] = f32
        g["args"]["full32_reps"] = full32
    if probe is not None:
        g["probe"] = probe
    if stop:
        g["partial"], g["stop"] = True, stop
    (d / "gb.json").write_text(json.dumps(g))
    (d / "speed.json").write_text(json.dumps({"median_tok_s": speed}))
    log += ["strata batch: restoring slot 1 failed (a checkpoint stage part of another length); reading the prompt"] * slotfail
    log += ["strata: CUDA error 700 at copy_from_slot"] * cuda
    log.append("strata serve: conversation cache: capture stopped; cancel_wait_ms=0 age_ms=5 capture_ms=40 complete=1 retain=1 cut=0/0 ckpt_cancel=0")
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

    def run_sum(root, arms="BASE L6 BASE2 VL6 HBASE", amap=None):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            summary(argparse.Namespace(dir=str(root), arms=arms, planned=None, tag="selftest", arm_map=amap))
        return buf.getvalue()

    def verdict(t):
        m = re.search(r"==> decide L6: (\w+)", t)
        return m.group(1) if m else None

    def tail(t):
        return t.split("==> decide")[1] if "==> decide" in t else ""

    H0 = {"L": 1, "gdn": "g", "ple": "e", "tail": "t", "pooled": "p", "kv": "k", "mtp": "m", "stale": "s", "dead": "d",
          "pooled_full": "pf", "ple_prev": [248069, 271]}
    assert set(H0) == set(GB.HASH_KEYS)
    hsh = lambda s, c, r: dict(H0, L=s, kv=f"k{s}{c}{r}")
    fh = lambda s, r: dict(H0, L=s + 200, kv=f"fa{s}{r}")
    sh = lambda s, r, w: dict(H0, L=s + 100, kv=f"sb{s}{r}{w}")
    ON = "a give-back of all it holds moves its own checkpoints"
    fast = lambda s, r: 0.002 * s + 90 + (r % 3) - 60        # L6: 60 ms faster on every full give-back
    tmp = Path(tempfile.mkdtemp(prefix="l6sum-"))
    try:
        def world(root, **kw):
            _mk(root, "BASE", **kw.get("base", {}))
            _mk(root, "BASE2", **kw.get("base2", {}))
            l6 = dict(moved=True, full_total=fast, move_startup=ON)
            l6.update(kw.get("l6", {}))
            _mk(root, "L6", **l6)
            vl = dict(moved=True, full_total=fast, move_startup=ON, hashes=hsh, n=3, nfull=3, sib_reps=3, full_hash=fh, sib_hash=sh)
            vl.update(kw.get("vl6", {}))
            _mk(root, "VL6", **vl)
            hb = dict(hashes=hsh, n=3, nfull=3, sib_reps=3, full_hash=fh, sib_hash=sh)
            hb.update(kw.get("hbase", {}))
            _mk(root, "HBASE", **hb)

        cases = [
            ("pass", {}, "PASS", None),
            ("slower", {"l6": {"full_total": lambda s, r: (0.002 * s + 90) * 1.10 + 6}}, "FAIL", "(a) 128K slower"),
            ("nogain", {"l6": {"full_total": lambda s, r: 0.002 * s + 90 + (r % 3) - 20}}, "INCONCLUSIVE", "(a) 128K no gain"),
            ("drift", {"base2": {"full_total": lambda s, r: (0.002 * s + 90) * 1.2}}, "INCONCLUSIVE", "drift"),
            ("lown", {"l6": {"nfull": 5}}, "INCONCLUSIVE", "own-checkpoint fulls"),
            ("nomove", {"l6": {"moved": False}}, "INCONCLUSIVE", "(path)"),
            ("basemoved", {"base": {"full_moved": True}}, "INCONCLUSIVE", "(path)"),
            ("turnslow", {"l6": {"prompt_ms": lambda s, c, r: 200.0 + s / 1000 + (r % 3) + (45 if c == "turn" else 0)}},
             "FAIL", "(b) 64K turn prompt_ms"),
            ("chainttft", {"l6": {"ttft": lambda s, c, r: 0.5 + s / 400000 + (r % 3) / 1000 + (0.06 if c == "chain" else 0)}},
             "FAIL", "(b) 32K chain TTFT"),
            ("fullttft", {"l6": {"a_ttft": lambda s, r: 0.3 + s / 1000000 + (r % 3) / 1000 + 0.06}}, "FAIL", "(b) 128K full TTFT"),
            ("ident", {"l6": {"sha": lambda s, c, r: "x" if (s, c, r) == (64000, "chain", 3) else f"{s}{c}{r}"}}, "FAIL", "(c) identity BASE/L6/BASE2"),
            ("ident2", {"base2": {"sha": lambda s, c, r: "x" if (s, c, r) == (9000, "turn", 0) else f"{s}{c}{r}"}}, "FAIL", "(c) identity BASE/L6/BASE2"),
            ("vident", {"vl6": {"sha": lambda s, c, r: "x" if (s, c, r) == (32000, "turn", 2) else f"{s}{c}{r}"}}, "FAIL", "(c) identity VL6/HBASE"),
            ("hash", {"vl6": {"hashes": lambda s, c, r: dict(hsh(s, c, r), stale="zz") if (s, c, r) == (128000, "turn", 2) else hsh(s, c, r)}},
             "FAIL", "(c) hash"),
            ("mtponly", {"vl6": {"hashes": lambda s, c, r: dict(hsh(s, c, r), mtp="other")}}, "PASS", None),
            ("slotfail", {"l6": {"slotfail": 2}}, "FAIL", "slot restore failed L6"),
            ("cuda", {"l6": {"cuda": 1}}, "FAIL", "CUDA error L6"),
            ("cudabase", {"base": {"cuda": 1}}, "INCONCLUSIVE", "CUDA error BASE"),
            ("mmq", {"l6": {"mmq": 15}}, "INCONCLUSIVE", "MMQ in place (15, 48)"),
            ("speed", {"l6": {"speed": 5000.0}}, "INCONCLUSIVE", "speed"),
            ("power", {"base2": {"limit": 280}}, "INCONCLUSIVE", "power.limit differs"),
            ("nostartup", {"l6": {"move_startup": None}}, "INCONCLUSIVE", "GIVEBACK_MOVE startup None"),
            ("ignored", {"l6": {"move_startup": "ignored: STRATA_GIVEBACK_CHECKS is off"}}, "INCONCLUSIVE", "GIVEBACK_MOVE startup ignored"),
            ("basestartup", {"base": {"move_startup": ON}}, "INCONCLUSIVE", "BASE: GIVEBACK_MOVE startup on"),
            ("vhspeed", {"vl6": {"speed": 5000.0}, "hbase": {"speed": 5000.0}}, "PASS", None),
            # review fixes (2026-12-05, before any data)
            ("vl6slotfail", {"vl6": {"slotfail": 1}}, "FAIL", "slot restore failed VL6"),
            ("vl6cuda", {"vl6": {"cuda": 1}}, "FAIL", "CUDA error VL6"),
            ("turnttft", {"l6": {"ttft": lambda s, c, r: 0.5 + s / 400000 + (r % 3) / 1000 + (0.06 if c == "turn" else 0)}},
             "FAIL", "(b) 64K turn TTFT"),
            ("chainprompt", {"l6": {"prompt_ms": lambda s, c, r: 200.0 + s / 1000 + (r % 3) + (45 if c == "chain" else 0)}},
             "FAIL", "(b) 128K chain prompt_ms"),
            ("fullprompt", {"l6": {"a_prompt_ms": lambda s, r: 0.3 * 1000 + s / 1000 + 80}}, "FAIL", "(b) 128K full prompt_ms (A request)"),
            ("fullnotmoved", {"l6": {"full_moved": False, "b_moved": True}}, "INCONCLUSIVE", "(path)"),
            ("othernotmoved", {"l6": {"full_moved": True, "b_moved": False}}, "PASS", None),
            ("lown9", {"l6": {"nfull": lambda s: 5 if s == 9000 else 12}}, "PASS", None),
            ("drift9", {"base2": {"full_total": lambda s, r: (0.002 * s + 90) * (1.2 if s == 9000 else 1.0) + (r % 3)}}, "PASS", None),
            ("miss9", {"l6": {"sizes": (128000, 64000, 32000)}}, "PASS", None),
            # the SIBLING cell
            ("sibident2", {"l6": {"sib_sha": lambda s, r, w: "x" if (s, r, w) == (32000, 2, "A2") else f"sib{s}{r}{w}"}},
             "FAIL", "(sib-identity)"),
            ("sibident3", {"base2": {"sib_sha": lambda s, r, w: "x" if (s, r, w) == (9000, 4, "A3") else f"sib{s}{r}{w}"}},
             "FAIL", "(sib-identity)"),
            ("sibttft", {"l6": {"sib_ttft": lambda s, r: 0.35 + s / 1000000 + (r % 3) / 1000 + (0.35 if s == 32000 else 0)}},
             "FAIL", "(sib-ttft) 32K"),
            ("sibttft9", {"l6": {"sib_ttft": lambda s, r: 0.35 + s / 1000000 + (r % 3) / 1000 + (0.35 if s == 9000 else 0)}},
             "FAIL", "(sib-ttft) 9K"),
            ("sibundec", {"base": {"sib_src": lambda s, r: "other" if r < 3 else "same"}}, "INCONCLUSIVE", "(sib-decidable) 32K BASE"),
            ("sibundec2", {"base2": {"sib_src": lambda s, r: "cache" if s == 32000 else "same"}}, "INCONCLUSIVE", "(sib-decidable) 32K BASE2"),
            ("sibundec9", {"base": {"sib_src": lambda s, r: "other" if s == 9000 else "same"}}, "PASS", None),
            ("sibmain", {"l6": {"sib_src": lambda s, r: "main"}}, "INCONCLUSIVE", "(sib-path) 32K L6"),
            ("nosib", {"base": {"sib_reps": 0}, "l6": {"sib_reps": 0}, "base2": {"sib_reps": 0}}, "INCONCLUSIVE", "(sib-decidable) no sibling data"),
            # ---- round 3 (amended before any data, 2026-12-05)
            # R1: (sib-decidable) is a prerequisite - undecidable at 32K: sibling FAILs are INFO, other FAILs still count
            ("r1_ttft", {"base": {"sib_src": lambda s, r: "other" if r < 3 else "same"},
                         "l6": {"sib_ttft": lambda s, r: 0.35 + s / 1000000 + (r % 3) / 1000 + (0.35 if s == 32000 else 0)}},
             "INCONCLUSIVE", "(sib) prerequisite"),
            ("r1_ident", {"base": {"sib_src": lambda s, r: "other" if r < 3 else "same"},
                          "l6": {"sib_sha": lambda s, r, w: "x" if (s, r, w) == (32000, 4, "A2") else f"sib{s}{r}{w}"}},
             "INCONCLUSIVE", "(sib) prerequisite"),
            ("r1_afail", {"base": {"sib_src": lambda s, r: "other" if r < 3 else "same"},
                          "l6": {"full_total": lambda s, r: (0.002 * s + 90) * 1.10 + 6}}, "FAIL", "(a) 128K slower"),
            # R3: >= 5 counted sibling reps (step 1 valid, C ok, A2 / A3 ok) per arm at >= 32K
            ("r3_cerr", {"l6": {"sib_c_err": lambda s, r: s == 32000 and r < 2}}, "INCONCLUSIVE", "(sib-n) 32K"),
            ("r3_a3", {"base2": {"sib_a3_ok": lambda s, r: not (s == 32000 and r < 2)}}, "INCONCLUSIVE", "(sib-n) 32K"),
            ("r3_9k", {"l6": {"sib_c_err": lambda s, r: s == 9000 and r < 3}}, "PASS", None),
            ("r3_one", {"l6": {"sib_c_err": lambda s, r: (s, r) == (32000, 0)}}, "PASS", None),
            # R4: L6's A2 from cache-restore in >= 70 % at >= 32K; (sib-ttft) on the path under test only
            ("r4_path", {"l6": {"sib_src": lambda s, r: "main" if s == 32000 and r < 2 else "cache"}}, "INCONCLUSIVE", "(sib-path) 32K L6"),
            ("r4_path9", {"l6": {"sib_src": lambda s, r: "main" if s == 9000 else "cache"}}, "PASS", None),
            ("r4_ref", {"base": {"sib_src": lambda s, r: "other" if (s, r) == (32000, 5) else "same"}}, "PASS", None),
            ("r4_l6only", {"l6": {"sib_src": lambda s, r: "main" if s == 32000 and r < 3 else "cache",
                                  "sib_ttft": lambda s, r: 0.35 + s / 1000000 + (r % 3) / 1000 + (0.35 if s == 32000 and r >= 3 else 0)}},
             "INCONCLUSIVE", "(sib-path) 32K L6"),
            # C2: (path) / (a) on own-checkpoint fulls only
            ("c2_few", {"base": {"full_own": lambda s, r: not (s == 128000 and r < 6)}}, "INCONCLUSIVE", "(a) 128K own-checkpoint fulls"),
            ("c2_few9", {"base": {"full_own": lambda s, r: not (s == 9000 and r < 6)}}, "PASS", None),
            ("c2_excl", {"l6": {"full_own": lambda s, r: r >= 2,
                                "full_total": lambda s, r: (0.002 * s + 90) * (3.0 if r < 2 else 1.0) + (r % 3) - (0 if r < 2 else 60)}},
             "PASS", None),
            ("c2_basemv", {"base": {"full_moved": True}}, "INCONCLUSIVE", "(path)"),
            # C3: (b) T2 items only with a valid setup + class line, >= 8 per arm per class at >= 32K
            ("c3_few", {"l6": {"setup_ok": lambda s, r: not (s == 64000 and r >= 6)}}, "INCONCLUSIVE", "(b) 64K turn prompt_ms n < 8"),
            ("c3_few9", {"l6": {"setup_ok": lambda s, r: not (s == 9000 and r >= 6)}}, "PASS", None),
            ("c3_excl9", {"l6": {"setup_ok": lambda s, r: not (s == 9000 and 1 <= r <= 7),
                                 "prompt_ms": lambda s, c, r: 200.0 + s / 1000 + (r % 3) + (500 if s == 9000 and 1 <= r <= 7 else 0)}},
             "PASS", None),
            ("c3_reg9", {"l6": {"setup_ok": lambda s, r: not (s == 9000 and 1 <= r <= 7),
                                "prompt_ms": lambda s, c, r: 200.0 + s / 1000 + (r % 3) + (500 if s == 9000 and r > 7 else 0)}},
             "FAIL", "(b) 9K turn prompt_ms"),
            # C1: STATE_HASH every field but mtp, ple_prev included; expected keys, not the intersection
            ("c1_ple", {"vl6": {"hashes": lambda s, c, r: dict(hsh(s, c, r), ple_prev=[248069, 272]) if (s, c, r) == (128000, "turn", 2) else hsh(s, c, r)}},
             "FAIL", "(c) hash T2 turn / chain"),
            ("c1_nofield", {"vl6": {"hashes": lambda s, c, r: {k: v for k, v in hsh(s, c, r).items() if k != "ple_prev"}}},
             "INCONCLUSIVE", "(c) hash T2 turn / chain"),
            # round 4 (F4): c1_fewer was FAIL; a key HBASE ran and VL6 did not reach is missing -> INCONCLUSIVE, never FAIL
            ("c1_fewer", {"vl6": {"n": 2}}, "INCONCLUSIVE", "(c) hash T2 turn / chain"),
            ("c1_both", {"vl6": {"hashes": lambda s, c, r: None if (s, c, r) == (64000, "chain", 1) else hsh(s, c, r)},
                         "hbase": {"hashes": lambda s, c, r: None if (s, c, r) == (64000, "chain", 1) else hsh(s, c, r)}},
             "INCONCLUSIVE", "(c) hash T2 turn / chain"),
            ("c1_mtp", {"vl6": {"full_hash": lambda s, r: dict(fh(s, r), mtp="other"),
                                "sib_hash": lambda s, r, w: dict(sh(s, r, w), mtp="other")}}, "PASS", None),
            # G1: VL6 / HBASE run fulls + the sibling cell; full A, A2, A3 compared (hash and reply); the path under test
            ("g1_fullhash", {"vl6": {"full_hash": lambda s, r: dict(fh(s, r), gdn="zz") if (s, r) == (32000, 1) else fh(s, r)}},
             "FAIL", "(c) hash full A"),
            ("g1_fullsha", {"vl6": {"full_sha": lambda s, r: "x" if (s, r) == (128000, 0) else f"fa{s}{r}"}},
             "FAIL", "(c) identity VL6/HBASE full A"),
            ("g1_sibhash", {"vl6": {"sib_hash": lambda s, r, w: dict(sh(s, r, w), dead="zz") if (s, r, w) == (32000, 2, "A2") else sh(s, r, w)}},
             "FAIL", "(c) hash sibling A2"),
            ("g1_sibhash3", {"hbase": {"sib_hash": lambda s, r, w: dict(sh(s, r, w), ple_prev=[0, 0]) if (s, r, w) == (9000, 0, "A3") else sh(s, r, w)}},
             "FAIL", "(c) hash sibling A3"),
            ("g1_sibsha3", {"vl6": {"sib_sha": lambda s, r, w: "x" if (s, r, w) == (32000, 1, "A3") else f"sib{s}{r}{w}"}},
             "FAIL", "(c) identity VL6/HBASE sibling A3"),
            ("g1_fullcut", {"vl6": {"nfull": lambda s: 2 if s == 64000 else 3, "planned_full": 3}}, "INCONCLUSIVE", "(c) hash full A"),
            ("g1_nomove", {"vl6": {"moved": False}}, "INCONCLUSIVE", "(c) path under test"),
            ("g1_hbmoved", {"hbase": {"full_moved": True}}, "INCONCLUSIVE", "(c) path under test"),
            ("g1_nocache", {"vl6": {"sib_src": lambda s, r: "same"}}, "INCONCLUSIVE", "(c) path under test"),
            ("g1_nofull", {"vl6": {"nfull": 0}, "hbase": {"nfull": 0}}, "INCONCLUSIVE", "(c) hash full A"),
            ("g1_nosib", {"vl6": {"sib_reps": 0}, "hbase": {"sib_reps": 0}}, "INCONCLUSIVE", "(c) hash sibling A2"),
            # ---- round 4 (amended before any data, 2026-12-05)
            # F1: a hash line farther than HASH_L_TOL from prompt + completion - 1 is not A's: missing
            ("r4_far", {"vl6": {"full_dL": lambda s, r: 143 if (s, r) == (32000, 1) else 0}}, "FAIL", "(c) hash full A"),
            ("r4_farboth", {"vl6": {"full_dL": lambda s, r: 143 if (s, r) == (32000, 1) else 0},
                            "hbase": {"full_dL": lambda s, r: 143 if (s, r) == (32000, 1) else 0}}, "INCONCLUSIVE", "(c) hash full A"),
            ("r4_near", {"vl6": {"full_dL": lambda s, r: 2}, "hbase": {"full_dL": lambda s, r: 1}}, "PASS", None),
            ("r4_sibfar", {"vl6": {"sib_dL": lambda s, r, w: 40 if (s, r, w) == (32000, 1, "A2") else 0}}, "FAIL", "(c) hash sibling A2"),
            ("r4_sibfar3", {"hbase": {"sib_dL": lambda s, r, w: 3 if (s, r, w) == (9000, 2, "A3") else 0}}, "FAIL", "(c) hash sibling A3"),
            # F2: >= 1 full A key >= 32K moved in VL6 and copied in HBASE, replies and hashes present and equal
            ("r4_nopair", {"vl6": {"full_moved": False}}, "INCONCLUSIVE", "no direct full-A move/copy pair"),
            ("r4_pair9", {"vl6": {"full_moved": lambda s, r: s == 9000}}, "INCONCLUSIVE", "no direct full-A move/copy pair"),
            ("r4_pairhash", {"vl6": {"full_moved": lambda s, r: s == 9000 or (s, r) == (32000, 0),
                                     "full_hash": lambda s, r: None if (s, r) == (32000, 0) else fh(s, r)},
                             "hbase": {"full_hash": lambda s, r: None if (s, r) == (32000, 0) else fh(s, r)}},
             "INCONCLUSIVE", "no direct full-A move/copy pair"),
            ("r4_pairone", {"vl6": {"full_moved": lambda s, r: (s, r) == (128000, 2)}}, "PASS", None),
            # F3: setup invalid in BOTH arms -> the key leaves the expected set (INFO); valid setup without a hash -> missing
            ("r4_setupboth", {"vl6": {"setup_ok": lambda s, r: (s, r) != (64000, 1), "hashes": lambda s, c, r: None if (s, r) == (64000, 1) else hsh(s, c, r),
                                      "full_valid": lambda s, r: (s, r) != (32000, 2)},
                              "hbase": {"setup_ok": lambda s, r: (s, r) != (64000, 1), "hashes": lambda s, c, r: None if (s, r) == (64000, 1) else hsh(s, c, r),
                                        "full_valid": lambda s, r: (s, r) != (32000, 2)}}, "PASS", None),
            ("r4_setupok", {"vl6": {"hashes": lambda s, c, r: None if (s, c, r) == (64000, "turn", 1) else hsh(s, c, r)}},
             "FAIL", "(c) hash T2 turn / chain"),
            # round 5: setup invalid in both arms but both values present -> still compared (a difference FAILs)
            ("r5_setupdiff", {"vl6": {"setup_ok": lambda s, r: (s, r) != (64000, 1),
                                      "hashes": lambda s, c, r: dict(hsh(s, c, r), kv="zz") if (s, r) == (64000, 1) else hsh(s, c, r)},
                              "hbase": {"setup_ok": lambda s, r: (s, r) != (64000, 1)}}, "FAIL", "(c) hash T2 turn / chain"),
            # round 5: a race in ONE arm (full A ended before B only in HBASE) -> INCONCLUSIVE, not FAIL
            ("r5_race", {"hbase": {"full_valid": lambda s, r: (s, r) != (32000, 2)}}, "INCONCLUSIVE", "(c) hash full A"),
            # F4: an arm cut short (partial / stop, skipped size or sibling cell, deadline trim) -> INCONCLUSIVE, never FAIL
            ("r4_partial", {"vl6": {"stop": "SIGINT", "nfull": lambda s: 1 if s == 9000 else 3, "planned_full": 3, "sib_skip": (9000,)}},
             "INCONCLUSIVE", "(c) hash full A"),
            ("r4_skip", {"vl6": {"skip_sizes": (9000,)}}, "INCONCLUSIVE", "(c) hash T2 turn / chain"),
            ("r4_sibskip", {"hbase": {"sib_skip": (9000,)}}, "INCONCLUSIVE", "(c) hash sibling A2"),
            ("r4_trim", {"vl6": {"nfull": lambda s: 2 if s == 64000 else 3, "planned_full": 3, "trimmed": {64000: ["full 2 of 3"]}}},
             "INCONCLUSIVE", "(c) identity VL6/HBASE full A"),
            ("r4_cutdiff", {"vl6": {"stop": "SIGINT", "skip_sizes": (9000,),
                                    "full_hash": lambda s, r: dict(fh(s, r), kv="zz") if (s, r) == (128000, 1) else fh(s, r)}},
             "FAIL", "(c) hash full A"),
        ]
        for nm, kw, want, why in cases:
            r = tmp / nm
            world(r, **kw)
            t = run_sum(r)
            v = verdict(t)
            good = v == want and (why is None or why in tail(t))
            chk(good, f"{nm}: -> {want}{f' ({why})' if why else ''} (got {v})")
            if not good:
                print("\n".join(l for l in t.splitlines() if "INCONCLUSIVE" in l or "FAIL" in l or "decide" in l)[:3000])
        t = run_sum(tmp / "pass")
        chk("==> (a) 128K full" in t and "==> (a) 9K full" in t and "INFO" in t.split("==> (a) 9K full")[1].split("\n")[0]
            and "==> (b) 9K full TTFT (A request)" in t and "==> (path) L6" in t and "==> (c) hash HBASE vs VL6" in t,
            "every criterion is printed; the 9K full line is INFO")
        chk("not logged" not in t.split("==> (b) 128K full prompt_ms")[1].split("\n")[0],
            "the full A requests' prompt lines are matched in the log when present")
        chk("==> (sib-decidable) 32K BASE:" in t and "==> (sib-decidable) 9K BASE2:" in t and "==> (sib-ttft) 32K" in t
            and "==> (sib-identity)" in t and "A2 sources cache-restore:6" in t and "A2 sources slot-turn-same-slot:6" in t,
            "every sibling rule is printed; L6's A2 source distribution (cache-restore) and BASE's (same slot) as INFO")
        chk("==> (path) info L6: engine-wide" in t and "full controls moved (100.0 %" in t,
            "(path) judged on the full controls, the engine-wide share as INFO")
        t = run_sum(tmp / "fullprompt")
        tl = tail(t)
        chk("(b) 128K full prompt_ms (A request)" in tl and "full TTFT" not in tl, "full A prompt_ms alone regresses -> FAIL on it, not on the A TTFT")
        for nm, why in (("lown9", "own-checkpoint fulls"), ("drift9", "drift"), ("miss9", "missing (small cell) INFO")):
            t = run_sum(tmp / nm)
            ln9 = [l for l in t.splitlines() if l.startswith("==> (a) 9K full")]
            chk(ln9 and ln9[0].endswith("INFO") and why in ln9[0], f"{nm}: the 9K (a) line is INFO ({why}): {ln9[0][-120:] if ln9 else '-'}")
        t = run_sum(tmp / "miss9")
        chk(any(l.startswith("==> (b) 9K turn prompt_ms") and l.endswith("INFO") for l in t.splitlines()),
            "miss9: the 9K (b) turn / chain lines without L6 data are INFO")
        # round 3: the extra checks on the cases above
        t = run_sum(tmp / "pass")
        need_l = ["==> (c) hash HBASE vs VL6 T2 turn / chain", "==> (c) hash HBASE vs VL6 full A", "==> (c) hash HBASE vs VL6 sibling A2",
                  "==> (c) hash HBASE vs VL6 sibling A3", "==> (c) identity VL6 vs HBASE T2", "==> (c) identity VL6 vs HBASE full A",
                  "==> (c) identity VL6 vs HBASE sibling A2", "==> (c) identity VL6 vs HBASE sibling A3", "==> (c) path under test VL6 / HBASE",
                  "==> (sib-n) 32K", "==> (sib-path) 32K L6", "==> (sib-path) 9K L6"]
        miss_l = [x for x in need_l if not any(l.startswith(x) and l.endswith("PASS") for l in t.splitlines())]
        chk(not miss_l, f"pass world: every round-3 line printed and PASS (missing / not PASS: {miss_l})")
        chk(any(l.startswith("==> (c) hash HBASE vs VL6 T2") and "32 of 32 expected keys equal" in l for l in t.splitlines())
            and any(l.startswith("==> (c) hash HBASE vs VL6 full A") and "12 of 12 expected keys" in l for l in t.splitlines()),
            "expected keys: T2 4 sizes x (3 + 1 priming) reps x 2 classes = 32, full A 4 x 3 = 12")
        for nm in ("r1_ttft", "r1_ident"):
            tl = tail(run_sum(tmp / nm))
            chk("failed:" not in tl and "(sib-ttft) 32K" not in tl.split("inconclusive:")[0], f"{nm}: undecidable -> no sibling FAIL in the verdict")
        t = run_sum(tmp / "r1_ttft")
        chk(any(l.startswith("==> (sib-ttft) 32K") and "FAIL -> INFO only (R1" in l for l in t.splitlines())
            and any(l.startswith("==> (sib) prerequisite") and "(sib-ttft) 32K" in l for l in t.splitlines()),
            "r1_ttft: the sibling FAIL line reads 'FAIL -> INFO only (R1 ...)' and the prerequisite line names it")
        t = run_sum(tmp / "r3_one")
        chk(any(l.startswith("==> (sib-ttft) 32K") and "L6 5 cache-restore" in l for l in t.splitlines()),
            "r3_one: a rep whose C errored is not counted (L6 n 5 in (sib-ttft))")
        t = run_sum(tmp / "r4_ref")
        chk(any(l.startswith("==> (sib-ttft) 32K") and "n 5/6 same-slot" in l for l in t.splitlines()),
            "r4_ref: the BASE reference uses only reps with A2 from slot S_A's turn checkpoint (5 of 6)")
        t = run_sum(tmp / "c2_excl")
        chk(any(l.startswith("==> info (a) 128K: valid fulls without own checkpoint") and "L6 2" in l for l in t.splitlines())
            and any(l.startswith("==> (path) L6: 40 of 40 own-checkpoint") for l in t.splitlines()),
            "c2_excl: fulls without own checkpoint are INFO, (path) / (a) on the own-checkpoint ones only")
        t = run_sum(tmp / "c1_fewer")
        chk(any(l.startswith("==> (c) hash HBASE vs VL6 T2") and "not reached (8): " in l and "(in VL6)" in l and l.endswith("INCONCLUSIVE")
                for l in t.splitlines()) and "failed:" not in tail(t),
            "c1_fewer (round 4): keys HBASE ran and VL6 did not reach are named 'not reached' -> INCONCLUSIVE, not FAIL")
        # round 4 extra checks
        t = run_sum(tmp / "r4_far")
        chk(any(l.startswith("==> (c) hash HBASE vs VL6 full A") and "32K rep 1 (missing in VL6: hash missing (its L off by 143 > 2))" in l
                and l.endswith("FAIL") for l in t.splitlines()),
            "r4_far: VL6's full A hash 143 tokens off its L -> 'hash missing (its L off by 143 > 2)' in VL6, named")
        t = run_sum(tmp / "pass")
        chk(any(l.startswith("==> (c) full-A move/copy pair VL6 / HBASE: 9 full A key(s) >= 32K") and l.endswith("PASS") for l in t.splitlines()),
            "pass world: 9 full A move/copy pairs >= 32K (3 sizes x 3 reps) PASS")
        t = run_sum(tmp / "r4_pairhash")
        chk(any(l.startswith("==> (c) full-A move/copy pair") and "a reply or hash missing 1" in l and l.endswith("INCONCLUSIVE")
                for l in t.splitlines()), "r4_pairhash: the only moved / copied pair >= 32K lacks its hashes (both arms) -> no pair, the reason counted")
        t = run_sum(tmp / "r4_setupboth")
        chk(any(l.startswith("==> (c) hash HBASE vs VL6 T2") and "2 key(s) left the expected set, setup invalid in both arms" in l
                and "30 of 30 expected keys" in l for l in t.splitlines())
            and any(l.startswith("==> (c) hash HBASE vs VL6 full A") and "1 key(s) left the expected set" in l for l in t.splitlines()),
            "r4_setupboth: a T2 rep (turn + chain) and a full A whose setup failed in both arms leave the expected set (INFO)")
        t = run_sum(tmp / "r4_setupok")
        chk(any(l.startswith("==> (c) hash HBASE vs VL6 T2") and "64K turn rep 1 (missing in VL6" in l for l in t.splitlines()),
            "r4_setupok: a valid setup without a hash line stays 'missing' (one arm -> FAIL)")
        t = run_sum(tmp / "r4_partial")
        chk(any(l.startswith("==> info (c) VL6 did not reach every planned key: gb.json partial (stop: SIGINT)") and "sibling 9K skipped" in l
                for l in t.splitlines()) and "failed:" not in tail(t),
            "r4_partial: the cut is named (partial, stop, skipped sibling cell, short fulls), no FAIL")
        t = run_sum(tmp / "r4_trim")
        chk(any("64K trimmed (full 2 of 3)" in l for l in t.splitlines()) and "failed:" not in tail(t),
            "r4_trim: the bench's deadline note is read; the trimmed key is missing, not FAIL")
        t = run_sum(tmp / "c1_nofield")
        chk(any(l.startswith("==> (c) hash HBASE vs VL6 T2") and "ple_prev" in l and l.endswith("INCONCLUSIVE") for l in t.splitlines()),
            "c1_nofield: ple_prev missing in a pair -> INCONCLUSIVE, the field named")
        t = run_sum(tmp / "sibundec9")
        chk(any(l.startswith("==> (sib-decidable) 9K BASE:") and l.endswith("INFO") for l in t.splitlines()),
            "sibundec9: an undecidable 9K sibling cell is INFO")
        r = tmp / "noarm"
        world(r)
        t = run_sum(r, arms="BASE L6 VL6 HBASE")
        chk(verdict(t) == "INCONCLUSIVE" and "no BASE2 data" in tail(t), "no BASE2 -> INCONCLUSIVE")
        # 9K: a regression fails at any size; a missing gain there is info only
        r = tmp / "small"
        world(r, l6={"full_total": lambda s, r: (0.002 * s + 90) * 1.2 + 6 if s == 9000 else fast(s, r)})
        t = run_sum(r)
        chk(verdict(t) == "FAIL" and "(a) 9K slower" in tail(t), "9K full 20 % slower -> FAIL (any size)")
        r = tmp / "small2"
        world(r, l6={"full_total": lambda s, r: 0.002 * s + 90 + (r % 3) if s == 9000 else fast(s, r)})
        t = run_sum(r)
        chk(verdict(t) == "PASS", f"9K full without gain -> INFO, still PASS ({verdict(t)})")
        # BASE gate
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc1 = base_gate(tmp / "pass" / "BASE", 10)
            rc2 = base_gate(tmp / "nonexistent" / "BASE", 10)
        _mk(tmp / "few", "BASE", n=5)
        _mk(tmp / "fewfull", "BASE", nfull=4)
        _mk(tmp / "small9", "BASE", valid=lambda s, c, r: s != 9000 or r < 4)
        _mk(tmp / "probe", "BASE", sizes=(128000,), n=2, sib_reps=0, probe={"size": 128000, "reps": 3, "setup_valid": 0, "chain": 0, "turn": 0,
                                                              "ok": False, "setup_why": ["B gave 31 tokens, not 128 (finish stop)"]})
        with contextlib.redirect_stdout(buf):
            rc3 = base_gate(tmp / "few" / "BASE", 10)
            rc4 = base_gate(tmp / "fewfull" / "BASE", 10)
            rc5 = base_gate(tmp / "small9" / "BASE", 10)
            rc6 = base_gate(tmp / "probe" / "BASE", 10)
        o = buf.getvalue()
        chk(rc1 == 0 and rc2 == 1 and rc3 == 1 and rc4 == 1 and rc5 == 0 and rc6 == 1 and "why: no gb.json" in o
            and "full 4 valid give-backs (want >= 8)" in o and "BASE gate note: small cell short - 9K" in o
            and "early probe failed at 128K" in o and "slot pairs 0/3:" in o and "sibling 32K: A2 from slot S_A's turn checkpoint in 6 of 6" in o
            and "below 9K" not in o and "applies only the regression FAIL rules where data exists" in o,
            "BASE gate: full data rc 0; no gb.json / 5 per cell / 4 fulls / failed probe rc 1; only 9K short -> note, rc 0")
        # parser smoke test on the real L5 window (its L5 = a stand-in L6, VHASH = a stand-in VL6)
        real = HERE.parent / "results" / "l5-window-20261205-053000"
        if (real / "BASE" / "gb.json").exists():
            try:
                t = run_sum(real, arms="BASE L6 BASE2 VL6 HBASE", amap="L6=L5,VL6=VHASH")
                v = verdict(t)
                chk(v in ("PASS", "FAIL", "INCONCLUSIVE") and "==> (a) 128K full" in t and "==> (c) identity BASE / L6 / BASE2" in t
                    and "GIVEBACK_MOVE startup None, want on" in t,
                    f"real L5 window parses (L5 as stand-in L6): verdict {v}, no MOVE startup line in the stand-in")
                for ln in t.splitlines():
                    if ln.startswith("==> (a)") or ln.startswith("==> (path)") or ln.startswith("==> (c)") or ln.startswith("==> decide"):
                        print(f"    [real L5 window] {ln[:200]}")
            except Exception as e:  # noqa: BLE001
                chk(False, f"real L5 window parse crashed: {type(e).__name__}: {e}")
        else:
            print(f"  (skip: {real} not present)")
        # ---- l6s --sib-only (README-l6s.md, before any data of the l6s window) ----
        def run_so(root, arms="BASE L6 BASE2"):
            b_ = io.StringIO()
            with contextlib.redirect_stdout(b_):
                summary(argparse.Namespace(dir=str(root), arms=arms, planned=None, tag="selftest", arm_map=None, sib_only=True))
            return b_.getvalue()

        def vso(t):
            m = re.search(r"==> decide L6 \(l6s, sibling only\): (\w+)", t)
            return m.group(1) if m else None
        SO = dict(sizes=(), n=0, nfull=0)

        def world_so(root, five=True, **kw):           # l6s round 2: VL6 / HBASE mandatory (SIB_VREPS 2); round 3: 32K full block x 12 (timed)
            _mk(root, "BASE", **dict(dict(SO, full32=12), **kw.get("base", {})))
            _mk(root, "BASE2", **dict(dict(SO, full32=12), **kw.get("base2", {})))
            _mk(root, "L6", **dict(dict(SO, moved=True, move_startup=ON, full32=12), **kw.get("l6", {})))
            if five:
                _mk(root, "VL6", **dict(dict(SO, moved=True, move_startup=ON, sib_reps=2, sib_hash=sh), **kw.get("vl6", {})))
                _mk(root, "HBASE", **dict(dict(SO, sib_reps=2, sib_hash=sh), **kw.get("hbase", {})))
        slow0 = lambda s, r: 0.35 + s / 1000000 + (r % 3) / 1000 + (2.0 if (s, r) == (32000, 0) else 0)
        so_cases = [
            ("so_pass", {}, True, "PASS", None),
            ("so_speed", {"l6": {"speed": 3000.0}}, True, "PASS", None),
            ("so_undec", {"base2": {"sib_src": lambda s, r: "cache" if r < 3 else "same"}}, True, "INCONCLUSIVE", "(sib-decidable) 32K BASE2"),
            ("so_path", {"l6": {"sib_src": lambda s, r: "same"}}, True, "INCONCLUSIVE", "(sib-path) 32K L6"),
            ("so_n", {"l6": {"sib_c_err": lambda s, r: r < 2}}, True, "INCONCLUSIVE", "(sib-n) 32K"),
            ("so_ttft", {"l6": {"sib_ttft": lambda s, r: 0.35 + s / 1000000 + 0.4}}, True, "FAIL", "(sib-ttft) 32K"),
            ("so_ident", {"l6": {"sib_sha": lambda s, r, w: "x" if (s, r, w) == (9000, 2, "A3") else f"sib{s}{r}{w}"}}, True, "FAIL", "(sib-identity)"),
            ("so_cuda", {"l6": {"cuda": 1}}, True, "FAIL", "CUDA error L6"),
            ("so_slot", {"l6": {"slotfail": 1}}, True, "FAIL", "slot restore failed L6"),
            ("so_mmq", {"base": {"mmq": 15}}, True, "INCONCLUSIVE", "MMQ in place (15, 48)"),
            ("so_five", {}, True, "PASS", None),
            ("so_vhash", {"vl6": {"sib_hash": lambda s, r, w: dict(sh(s, r, w), gdn="zz") if (s, r, w) == (32000, 1, "A2") else sh(s, r, w)}},
             True, "FAIL", "(c) hash sibling A2"),
            # ---- l6s round 2 (amended before any data, 2026-12-05)
            # Q1: a source class counts only at or past q_est (a2_past_q)
            ("so_qbelow", {"l6": {"sib_past": lambda s, r: s != 32000}}, True, "INCONCLUSIVE", "(sib-path) 32K L6"),
            ("so_qmix", {"l6": {"sib_past": lambda s, r: (s, r) != (32000, 0)}, "base": {"sib_past": lambda s, r: (s, r) != (32000, 5)}},
             True, "PASS", None),
            ("so_qbase", {"base": {"sib_past": lambda s, r: not (s == 32000 and r < 3)}}, True, "INCONCLUSIVE", "(sib-decidable) 32K BASE"),
            ("so_qttft", {"l6": {"sib_past": lambda s, r: (s, r) != (32000, 0), "sib_ttft": slow0}}, True, "PASS", None),
            # Q2: VL6 / HBASE mandatory; the sibling move/same-slot pair
            ("so_three", {}, False, "INCONCLUSIVE", "(c) sibling move/same-slot pair: VL6 / HBASE not run"),
            ("so_pairsha", {"vl6": {"sib_sha": lambda s, r, w: "x" if (s, r, w) == (32000, 1, "A3") else f"sib{s}{r}{w}"}},
             True, "FAIL", "(c) sibling move/same-slot pair"),
            ("so_pairhash", {"vl6": {"sib_hash": lambda s, r, w: dict(sh(s, r, w), ple_prev=[248069, 272]) if (s, r, w) == (32000, 0, "A2") else sh(s, r, w)}},
             True, "FAIL", "(c) sibling move/same-slot pair"),
            ("so_pairmtp", {"vl6": {"sib_hash": lambda s, r, w: dict(sh(s, r, w), mtp="other")}}, True, "PASS", None),
            ("so_pairfar", {"vl6": {"sib_dL": lambda s, r, w: 3 if (s, r, w) == (32000, 1, "A3") else 0}}, True, "FAIL", "(c) hash sibling A3"),
            ("so_nopair", {"hbase": {"sib_src": lambda s, r: "cache"}}, True, "INCONCLUSIVE", "(c) sibling move/same-slot pair: no such pair"),
            ("so_nopairq", {"vl6": {"sib_past": lambda s, r: False}}, True, "INCONCLUSIVE", "(c) sibling move/same-slot pair: no such pair"),
            ("so_pair9", {"hbase": {"sib_src": lambda s, r: "cache" if s == 32000 else "same"}}, True, "INCONCLUSIVE", "(c) sibling move/same-slot pair"),
            # ---- l6s round 3 (amended before any data, 2026-12-05; Codex-Astra #23618): (path) / (a) on the 32K full block
            ("so_f32pass", {}, True, "PASS", None),
            # the l6 window's real 32K numbers (BASE 152.9 / L6 82.2 / BASE2 126.6 ms: drift 20.8 %) -> INCONCLUSIVE
            ("so_f32drift", {"base": {"f32_total": lambda r: 152.9}, "base2": {"f32_total": lambda r: 126.6}, "l6": {"f32_total": lambda r: 82.2}},
             True, "INCONCLUSIVE", "(a) 32K full block BASE / BASE2 drift 20.8 % > 10 %"),
            ("so_f32slow", {"l6": {"f32_total": lambda r: 150.0 * 1.05 + 5 + 3 + (r % 3)}}, True, "FAIL", "(a) 32K full block slower"),
            ("so_f32nogain", {"l6": {"f32_total": lambda r: 150.0 - 20 + (r % 3)}}, True, "INCONCLUSIVE", "(a) 32K full block no gain"),
            ("so_f32nomove", {"l6": {"f32_moved": lambda r: False}}, True, "INCONCLUSIVE", "(path) 32K full block"),
            ("so_f32l6few", {"l6": {"f32_moved": lambda r: r >= 2}}, True, "INCONCLUSIVE", "(path) 32K full block"),   # 10 of 12 = 83 % < 90 %
            ("so_f32basemv", {"base2": {"f32_moved": lambda r: r == 3}}, True, "INCONCLUSIVE", "(path) 32K full block"),
            ("so_f32n", {"l6": {"f32_own": lambda r: r >= 5}}, True, "INCONCLUSIVE", "(a) 32K full block own-checkpoint fulls"),
            ("so_f32invalid", {"base": {"f32_valid": lambda r: r >= 5}}, True, "INCONCLUSIVE", "(a) 32K full block own-checkpoint fulls"),
            ("so_f32none", {"base2": {"full32": 0}}, True, "INCONCLUSIVE", "(a) 32K full block no data"),
            ("so_f32n8", {"base": {"full32": 8}, "l6": {"full32": 8, "f32_meta": {"trimmed": ["full32 8 of 12"]}}}, True, "PASS", None),
            # R1 demotes only sibling FAILs: an (a) FAIL stands when (sib-decidable) fails
            ("so_f32r1", {"base2": {"sib_src": lambda s, r: "cache" if r < 3 else "same"}, "l6": {"f32_total": lambda r: 200.0}},
             True, "FAIL", "(a) 32K full block slower"),
        ]
        for name, kw, five, want, needle in so_cases:
            world_so(tmp / name, five, **kw)
            t = run_so(tmp / name, "BASE L6 BASE2 VL6 HBASE" if five else "BASE L6 BASE2")
            v = vso(t)
            dl = [ln for ln in t.splitlines() if ln.startswith("==> ")]
            clean = not any(ln.startswith(("==> (b)", "==> (c) identity BASE", "==> (c) full-A",
                                           "==> (c) hash HBASE vs VL6 T2", "==> (c) hash HBASE vs VL6 full A")) for ln in dl)
            # round 3: (path) / (a) only as the 32K full block's lines (3 (path) + 1 (a)), never at another size
            pa = [ln for ln in dl if ln.startswith(("==> (path)", "==> (a)"))]
            clean = clean and len(pa) == 4 and all(" 32K full block" in ln for ln in pa)
            chk(v == want and clean and (needle is None or needle in tail(t)) and "sibling rules" in t
                and (five or "VL6 / HBASE not planned" in t),
                f"l6s --sib-only {name}: verdict {v} (want {want}{', names ' + needle if needle else ''}); (path) / (a) only on the 32K "
                f"full block, no (b) / T2 / full-A lines {clean}{'' if v == want else ' | ' + tail(t)[:300]}")
        # round 3: a_rule (the copied (a) code) on the l6 window's real 32K fulls (read-only): drift 20.8 % -> INCONCLUSIVE
        rw = HERE.parent / "results" / "l6-window-20261205-104900"
        if all((rw / n / "gb.json").exists() for n in TIMED):
            RA = {n: Arm(rw, n) for n in TIMED}
            v_ = {n: med(RA[n].full_totals(32000)) for n in TIMED}
            ln_, st_, cr_ = a_rule("32K full", 32000, v_["BASE"], v_["BASE2"], v_["L6"], {n: len(RA[n].fulls_own(32000)) for n in TIMED})
            chk(st_ == "INCONCLUSIVE" and "drift 20.8 % > 10 %" in cr_ and "L6 p50 82.2 ms vs BASE 152.9 / BASE2 126.6 ms" in ln_,
                f"l6s round 3: a_rule on the l6 window's real 32K own-checkpoint fulls reproduces its (a) 32K line: {ln_[-150:]}")
        # Q1 direct: the (sib-ttft) L6 sample drops the rep below q_est; the depth INFO line is printed
        qa = Arm(tmp / "so_qttft", "L6")
        qv = qa.sib_metric(32000, "a2", "ttft", SIB_L6_SRC)
        qt = run_so(tmp / "so_qmix", "BASE L6 BASE2 VL6 HBASE")
        qd = [ln for ln in qt.splitlines() if ln.startswith("==> info (sib-depth) 32K L6:")]
        chk(len(qv) == 5 and max(qv) < 2000 and len(qa.sib_metric(32000, "a2", "ttft")) == 6 and qd
            and "cache-restore: n 6, at/past q 5, d -8192/+7/+7 (min/p50/max)" in qd[0]
            and "(sib-path) 32K L6: A2 from cache-restore at or past q_est in 5 of 6 counted reps (83 %" in qt,
            f"l6s Q1: L6 A2 TTFT sample {len(qv)} of 6 reps (the one below q_est dropped), (sib-path) 5 of 6 at or past q_est; "
            f"depth INFO: {qd[0][:160] if qd else 'missing'}")
        # the sibling BASE gate
        b2 = io.StringIO()
        _mk(tmp / "sg_bad", "BASE", **dict(SO, sib_src=lambda s, r: "cache" if s >= 32000 else "same"))
        _mk(tmp / "sg_few", "BASE", **dict(SO, sib_c_err=lambda s, r: s == 32000 and r < 2))
        _mk(tmp / "sg_below", "BASE", **dict(SO, sib_past=lambda s, r: s != 32000))   # same slot, below q_est
        _mk(tmp / "sg_9k", "BASE", **dict(SO, sib_src=lambda s, r: "cache" if s < 32000 else "same"))
        _mk(tmp / "sg_probe", "BASE", **dict(SO, probe={"size": 32000, "sib": True, "reps": 2, "step1_valid": 2, "a2_past_q": 0,
                                                       "a2_sources": ["cache-restore", "cache-restore"], "ok": False}))
        with contextlib.redirect_stdout(b2):
            g1 = base_gate_sib(tmp / "so_pass" / "BASE")
            g2 = base_gate_sib(tmp / "nonexistent" / "BASE")
            g3 = base_gate_sib(tmp / "sg_bad" / "BASE")
            g4 = base_gate_sib(tmp / "sg_few" / "BASE")
            g5 = base_gate_sib(tmp / "sg_9k" / "BASE")
            g6 = base_gate_sib(tmp / "sg_probe" / "BASE")
            g8 = base_gate_sib(tmp / "sg_below" / "BASE")
        o2 = b2.getvalue()
        chk((g1, g2, g3, g4, g5, g6) == (0, 1, 1, 1, 0, 1) and "why: no gb.json" in o2 and "4 counted reps (want >= 5)" in o2
            and "A2 from S_A's turn checkpoint 0 of 6 (want >= 70 %; at or past q_est)" in o2 and g8 == 1 and "BASE gate note: sibling 9K" in o2
            and "early sibling probe failed at 32K" in o2,
            f"l6s sibling BASE gate: full data rc 0; no gb.json / 32K not from S_A / 4 counted / failed probe / same slot below q_est rc 1; 9K short -> note, rc 0 "
            f"({(g1, g2, g3, g4, g5, g6)})")
        # the l6 window's real BASE (read-only, the recipe this window fixes): the sibling gate must stop it
        rb = HERE.parent / "results" / "l6-window-20261205-104900" / "BASE"
        if (rb / "gb.json").exists():
            b3 = io.StringIO()
            with contextlib.redirect_stdout(b3):
                g7 = base_gate_sib(rb)
            chk(g7 == 1 and "A2 from S_A's turn checkpoint 0 of 6" in b3.getvalue(),
                f"the l6 window's real BASE (old recipe: A off / A2 on) fails the sibling BASE gate: rc {g7} "
                f"({[x for x in b3.getvalue().splitlines() if x.startswith('==> BASE gate:')][:1]})")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"==> l6s_summary self-test: {'PASS' if not bad else 'FAIL (' + '; '.join(bad) + ')'}")
    return 0 if not bad else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", choices=("summary",))
    ap.add_argument("--dir")
    ap.add_argument("--arms", default="")
    ap.add_argument("--planned", default=None)
    ap.add_argument("--tag", default="")
    ap.add_argument("--arm-map", default=None, help="logical=dir pairs, e.g. L6=L5,VL6=VHASH (parser smoke tests)")
    ap.add_argument("--base-gate", default=None)
    ap.add_argument("--min-n", type=int, default=10)
    ap.add_argument("--min-full", type=int, default=A_MIN_N)
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--sib-only", action="store_true", help="l6s: the sibling rules + global validity only (summary and --base-gate)")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.base_gate is not None:
        return base_gate_sib(a.base_gate) if a.sib_only else base_gate(a.base_gate, a.min_n, a.min_full)
    if a.cmd == "summary" and a.dir and a.arms:
        return summary(a)
    ap.print_usage()
    return 2


if __name__ == "__main__":
    sys.exit(main())

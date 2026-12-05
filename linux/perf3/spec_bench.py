#!/usr/bin/env python3
"""spec_bench.py - decode speed of production's engine at different --spec values on REALISTIC text (window-spec.sh,
README-spec.md).  DIAGNOSTIC: no deploy decision.  One test server per arm (production's exe + config, only --spec's value,
port 8091, log and tier dir changed); this bench runs the same fixed prompt set against each.

  build     writes the prompt set (--out prompts.json) ONCE per window, before any arm: every arm sends byte-identical
            prompts.  Contexts = a shared agent system prompt with tool definitions + a 'project dossier' user turn
            (a documentation excerpt + a C++ source excerpt from Strata's own tree, git show <commit>:<path>, so the text
            does not change with the worktree) + a short assistant acknowledgement; one context per (size, user) with a
            DIFFERENT start offset (distinct prefixes: no two users share a slot's or the cache's prefix).  Sized with
            production's own chat template + tokenizer (l6s_giveback_bench.render_kit) to --sizes tokens (aim +-0.5 %, checked +-2 %).
            Sizes: 10K / 32K (1, 2 and 4 users) and the long pair cell --long (~100K, 1 user, --long-tasks prose / code).
            WARM BY CONSTRUCTION (review MAJOR): every context is >= 10K tokens, so the <|im_start|> of its last user message
            sits at >= MSG_MIN (8400) > 8192: the prime's read checkpoints there (STRATA_MSG_CKPT_TAIL=8192: 'in front of
            the last message when that message is at most N tokens and the prefix at least 8192', message_boundary.hpp) and
            every timed request shares exactly ids[:that point] -> it restores the checkpoint and reads only its question.
            build records per context: message_at, and per question the first differing token and the new tokens
            (ckpt_plan); the self-test checks them with production's tokenizer.
            Questions: three tasks x three reps (a rep = another question on the same context):
              prose  a German prose answer (Fliesstext, >= 600 words asked)
              code   code generation (Python / C++, >= 150 lines asked)
              tool   an agentic answer: ONLY a JSON array of tool calls, the write_file / apply_patch carrying a whole file.
                     JSON IN TEXT (Codex #23711): no API `tools` parameter is sent, so the reply is plain content and its
                     text sha256 is the comparison; a stream that ends with finish 'tool_calls' or has no text is INVALID
                     (the server would have turned it into API tool calls, whose deltas this client does not hash).
            Every answer is asked longer than --max-tokens, so the replies run to the length limit (finish 'length'); a
            stream that stops earlier is INVALID (comparable output length in every arm).
  run       (0) prime = warm + park: every context once (its prime question, max_tokens 1, untimed; the engine reads it,
            checkpoints in front of the prime message and parks it in its conversation cache; the long context is warmed
            again, untimed, before each rep's long pair cell), then per rep r, per size,
            per user count N (1, 2, 4; --skip-cells drops cells), per task: N requests AT THE SAME TIME, user u = context
            (size, u) + question (task, r); temperature 0, thinking off, --max-tokens each; then the long pair cell (1 user,
            prose + code).  Recorded per request: TTFT, completion tokens, finish, reply sha256 + text, the client's
            whole-life rate, and the request's own engine prompt line (reused / read: WARM CHECK - a request that read more
            than COLD_READ (1024) new tokens is INVALID: it did not restore the prime's checkpoint).
            Engine metrics (the readout's; counters only, no acceptance model):
              N = 1  the request's own 'strata serve: prompt .. G generated in X ms (R tok/s), drafts accepted A of D' line
                     (unambiguous match, w200k_bench.own_prompt) -> per-user decode R; windows = G - A (every verify window
                     commits its accepted drafts + one token); tokens/window G / (G - A), ms/window X / (G - A), offered/window
                     D / (G - A), acceptance A / D; the 'suffix drafts' line (INFO).  A lanes line in a one-user run: INVALID.
              N >= 2 the 'STRATA_SPEC_LANES: lanes ran M ms ..: slot s: W windows, T tokens (..), drafts a of d' lines.
                     OVERLAP = the lines in which N DIFFERENT lane slots (0, 3, 6, 9) generated (tokens > 0) in the same
                     interval (Gemini #23712; a 4-user run with only two-slot lines is two pairs, not 4 users: Codex #23713).
                     Per user (= per lane slot) over the overlap lines: rate T_s / sum M (its OWN tokens over its own decode
                     time inside the overlap, not aggregate / N), tokens/window T_s / W_s, ms/window sum M / W_s,
                     offered/window d_s / W_s, acceptance a_s / d_s; the run's value = the median over its N users (min kept).
                     MIXED lines (Codex #23726 a: production's KEEP runs a lanes line on with a single-stream tail; the
                     line cannot separate it): N slots generating but min windows < MIX_MIN (90 %) of max windows and more
                     than MIX_SLACK (2) windows apart (window counts, not tokens: tokens per window differ with acceptance,
                     the window count is the lane's step count).  Round 3: a MIXED line enters the overlap with its
                     ESTIMATED all-N part (mixed_est): per slot tokens_i x W_min / W_i (drafts the same), W_min windows,
                     duration line ms x W_min / W_max; a run with such a line is labelled 'estimated' (est_share = its
                     estimated share of the overlap tokens).  Clean lines count as measured.
                     VALID only with >= 1 overlap line (clean or estimated), exactly N lane slots in them, overlap tokens
                     (measured + estimated) >= OVERLAP_COVER (50 %) and all lanes lines' tokens >= LANE_COVER (75 %) of the N
                     replies' completion tokens.
            VRAM per GPU (nvidia-smi) at the start and after each rep's last 4-user run.
Standard library only (+ w200k_bench.py / l6s_giveback_bench.py / perf3_bench.py, loaded by path, unchanged).
127.0.0.1:8091 only.
  --estimate  the run's expected seconds (plan rates)   --estimate-floor  the rescale floor (%, real-data rates / plan)
  --dry-run  the plan (no network)
  --self-test parser on REAL engine lines + --exe's own format strings + the prompt set's sizes / distinct prefixes / warm
              checkpoints (production's tokenizer) + evaluate on synthetic 1 / 2 / 4-user runs + bookkeeping (no network)
Output: --out JSON + '==> ' lines.
"""
import argparse, hashlib, importlib.util, json, os, re, signal, subprocess, sys, tempfile, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
_s = importlib.util.spec_from_file_location("w200k_bench", HERE / "w200k_bench.py")
WB = importlib.util.module_from_spec(_s)
_s.loader.exec_module(WB)
GB, PB = WB.GB, WB.PB

SRC_REPO = Path("/media/raid0/StrataQ38FN/Strata-212q50-l6")
SRC_COMMIT = "75c2f059"                      # production's l6 engine source (fixed: the prompt text never moves)
DOCS = ("docs/DETAILS.md", "docs/BATCHING.md", "docs/AMD_HIP.md", "docs/DEVELOPER_INTEGRATION_HANDOFF.md",
        "docs/BENCHMARK_PROTOCOL.md")
CODE = ("src/core/verify.cpp", "src/core/expert_source.cpp", "src/core/mtp.cpp", "src/core/layer.cpp")
REAL_LOGS = (Path("/media/raid0/StrataQ38FN/linux/results/w200k-window-20261205-145756"),
             Path("/media/raid0/StrataQ38FN/linux/results/l6-window-20261205-104900"))
SUFFIX_RE = re.compile(r"strata serve: suffix drafts: (\d+) windows, (\d+) of (\d+) drafts accepted")
KEEP = WB.KEEP + ("suffix drafts",)
TASKS = ("prose", "code", "tool")
USERS = (1, 2, 4)
LANE_SLOTS = (0, 3, 6, 9)  # spec_lanes.hpp: the lanes run only on these slots
LANE_COVER = 0.75        # a multi-user run: all its lanes lines carry >= this share of the replies' tokens
OVERLAP_COVER = 0.50     # ... and its overlap lines (N different lane slots generating) >= this share
MIX_MIN = 0.90           # an overlap line: every slot's windows >= this x the line's max windows (else MIXED: excluded) ...
MIX_SLACK = 2            # ... unless they differ by <= this many windows (short lines: 10 vs 8 at a line's edges)
MIN_GEN = 64             # a one-user run's engine line must show at least this many generated tokens
COLD_READ = 1024         # warm check: a timed request that read more new tokens than this did not restore its checkpoint
MSG_MIN = 8400           # the last user message's <|im_start|> must sit at >= this (> 8192, the message checkpoint's prefix)
MSG_TAIL = 8192          # production's STRATA_MSG_CKPT_TAIL (checked against production.json in the self-test)
NEW_MAX = 300            # a timed request's new tokens past the prime's message checkpoint (question + headers)
LO = 0.05
# time model (s).  PLAN rates = conservative per-user decode tok/s by user count, from production's own log (2026-12-05,
# last ~400 MB of strata-unsloth-ud-iq4_xs.log): the 10th percentiles were 1 user 150 (< 16K) / 127 (16-150K), lanes
# 2 slots 98, 4 slots 64; cold reads >= 8K 3655 tok/s.  REAL = the medians (1 user 241 / 158, 2 slots 120, 4 slots 83,
# reads 4670): only for the rescale floor (est with REAL / est with PLAN)
RATE = {1: 140.0, 2: 90.0, 4: 60.0}
BIG = {1: 0.85, 2: 0.9, 4: 0.9}           # contexts > 16K
READ_TPS = 3600.0
REAL_RATE = {1: 241.0, 2: 120.0, 4: 83.0}
REAL_BIG = {1: 158.0 / 241.0, 2: 0.9, 4: 0.9}
REAL_READ_TPS = 4670.0

SYSTEM = (
    "You are Strata-Agent, a senior software engineer working inside the Strata inference-engine repository. You can "
    "call these tools:\n"
    '[{"name": "search_code", "description": "grep the repository", "parameters": {"query": "string", "path": "string (optional)"}},\n'
    ' {"name": "read_file", "description": "read a file", "parameters": {"path": "string", "start_line": "integer", "end_line": "integer"}},\n'
    ' {"name": "write_file", "description": "create or overwrite a file", "parameters": {"path": "string", "content": "string (the complete file)"}},\n'
    ' {"name": "apply_patch", "description": "apply a unified diff", "parameters": {"patch": "string"}},\n'
    ' {"name": "run_command", "description": "run a shell command in the repository root", "parameters": {"command": "string", "timeout_s": "integer"}}]\n'
    "When the user asks for tool calls, answer with a JSON array of objects {\"tool\": <name>, \"arguments\": {...}} and "
    "nothing else. Otherwise answer in the language the user writes in.")
ACK = "Ich habe das Dossier gelesen und kenne jetzt die Dokumentation und den Quellcode-Ausschnitt."
PRIME = "Antworte nur mit: OK"
QUESTIONS = {
    "prose": [
        "Erkläre auf Deutsch ausführlich und in zusammenhängenden Absätzen (mindestens 600 Wörter), was die Dokumentation im "
        "Dossier oben beschreibt und warum die dort beschriebenen Entscheidungen sinnvoll sind. Schreibe Fließtext, keine "
        "Aufzählungen und keine Überschriften.",
        "Schreibe auf Deutsch eine ausführliche E-Mail (mindestens 600 Wörter) an ein neues Teammitglied, die den "
        "Quellcode-Ausschnitt oben in eigenen Worten erklärt: wofür er da ist, wie die Teile zusammenspielen und worauf man "
        "beim Ändern achten muss. Schreibe in ganzen Sätzen.",
        "Verfasse auf Deutsch einen ausführlichen Blogartikel (mindestens 600 Wörter) für technisch interessierte Leser über "
        "die Leistungsoptimierungen, die im Dossier oben vorkommen, und darüber, welche Kompromisse sie eingehen. Fließtext, "
        "keine Listen.",
    ],
    "code": [
        "Write a complete, well-commented Python 3 module (at least 150 lines) that parses log lines like the ones the source "
        "excerpt above prints with fprintf, aggregates them per message kind and prints a summary table. Output only the "
        "code in one ```python block.",
        "Write a self-contained C++17 test file (at least 150 lines, no external framework, plain assert) for a small "
        "fixed-capacity ring buffer class that you also implement, in the coding style of the source excerpt above. Output "
        "only the code in one ```cpp block.",
        "Write a Python 3 command-line tool (argparse, at least 150 lines) that reads a JSON file describing GPU pipeline "
        "stages like the ones in the documentation above, validates every field with clear error messages and prints a "
        "report. Output only the code in one ```python block.",
    ],
    "tool": [
        "Act as the agent now. Reply ONLY with the JSON array of the next tool calls (no prose, no markdown fence) that add "
        "a regression test for the source excerpt above: two search_code calls, one read_file call, then one write_file call "
        "whose content is the complete C++ test file (at least 120 lines), then one run_command call that builds and runs it.",
        "Act as the agent now. Reply ONLY with the JSON array of the next tool calls (no prose, no markdown fence) that write "
        "a design note for the documentation above: one read_file call, then one write_file call to docs/NOTES.md whose "
        "content is the complete Markdown note (at least 80 lines, in German), then one run_command call that checks its links.",
        "Act as the agent now. Reply ONLY with the JSON array of the next tool calls (no prose, no markdown fence) that add "
        "debug logging to every function of the source excerpt above: one search_code call, one apply_patch call whose patch "
        "is the complete unified diff (at least 100 lines), then one run_command call that builds the engine.",
    ],
}


def say(m):
    print(m, flush=True)


def parse(s):
    m = SUFFIX_RE.search(s)
    if m:
        return {"kind": "suffix", "windows": int(m.group(1)), "acc": int(m.group(2)), "all": int(m.group(3))}
    return WB.parse(s)


class Tail(GB.LogTail):
    def feed(self, data, t):
        self.buf += data
        *done, self.buf = self.buf.split(b"\n")
        with self.lock:
            for raw in done:
                s = raw.decode(errors="replace")
                if any(k in s for k in KEEP) or "cuda error" in s.lower():
                    p = parse(s)
                    if p:
                        p["t"] = t
                        self.lines.append(p)


# ---- the prompt set ----------------------------------------------------------------------------------------------------
def sizes_of(a):
    return [int(x) for x in str(a.sizes).split(",") if x.strip()]


def users_of(a):
    return [int(x) for x in str(a.users).split(",") if x.strip()]


def tasks_of(a):
    return [x.strip() for x in str(a.tasks).split(",") if x.strip()]


def skips_of(a):
    return {x.strip() for x in str(a.skip_cells or "").split(",") if x.strip() and x.strip() != "none"}


def long_of(a):
    return int(getattr(a, "long", 0) or 0)


def long_tasks_of(a):
    return [x.strip() for x in str(getattr(a, "long_tasks", "") or "").split(",") if x.strip()] if long_of(a) else []


def cells_of(a):
    """(size, N, task) in run order; '<size>x<N>' in --skip-cells drops that size's N-user cells; the long pair cell
    (--long, 1 user, --long-tasks) last"""
    sk = skips_of(a)
    return ([(s, n, t) for s in sizes_of(a) for n in users_of(a) if f"{s}x{n}" not in sk for t in tasks_of(a)]
            + [(long_of(a), 1, t) for t in long_tasks_of(a)])


def all_sizes(a):
    return sizes_of(a) + ([long_of(a)] if long_tasks_of(a) else [])


def ctx_needed(a):
    """(size, user) contexts the cells use"""
    need = {}
    for s, n, _ in cells_of(a):
        need[s] = max(need.get(s, 0), n)
    return [(s, u) for s in all_sizes(a) if s in need for u in range(need[s])]


def planned_keys(a):
    """every request the run plans: (rep, size, N, task, user) - the identity check's universe (Codex #23714)"""
    return [(r, s, n, t, u) for r in range(a.reps) for s, n, t in cells_of(a) for u in range(n)]


def git_show(path):
    r = subprocess.run(["git", "-C", str(SRC_REPO), "show", f"{SRC_COMMIT}:{path}"], capture_output=True, text=True, timeout=30)
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError(f"git show {SRC_COMMIT}:{path} failed: {r.stderr[:200]}")
    return r.stdout


def corpus(paths):
    return "".join(f"\n\n===== {p} =====\n\n" + git_show(p) for p in paths)


def cut(text, start, n):
    """n characters from `start` (wrapping), from the line start at or after it, ending at a line end"""
    i = text.find("\n", start % len(text))
    i = 0 if i < 0 else i + 1
    s = (text[i:] + text[:i])[:max(200, int(n))]
    j = s.rfind("\n")
    return s[:j] if j > 100 else s


def dossier(size, u, docs, code):
    return (f"[spec-diag context {size // 1024}K, user {u}] Project dossier for this session.\n\n## Documentation excerpt\n\n"
            f"{docs}\n\n## Source excerpt\n\n```cpp\n{code}\n```")


def ctx_messages(size, u, docs, code):
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": dossier(size, u, docs, code)},
            {"role": "assistant", "content": ACK}]


def build(a):
    enc, _ = GB.render_kit()
    D, K = corpus(DOCS), corpus(CODE)
    need = ctx_needed(a)
    ctxs = []
    for k, (size, u) in enumerate(need):
        sd, sk = (k * len(D)) // len(need), (k * len(K)) // len(need) + len(K) // (2 * len(need))
        dc = cc = size * 3.3 / 2
        n = 0
        for _ in range(12):
            msgs = ctx_messages(size, u, cut(D, sd, dc), cut(K, sk, cc))
            n = len(enc(msgs + [{"role": "user", "content": PRIME}], False))
            if abs(n - size) <= 0.005 * size:
                break
            f = size / n
            dc, cc = dc * f, cc * f
        ctxs.append({"key": f"{size}/u{u}", "size": size, "user": u, "messages": msgs, "prime_tokens": n,
                     "doc_start": sd, "code_start": sk})
    qt = {t: [len(enc([{"role": "user", "content": q}], False)) for q in QUESTIONS[t]] for t in TASKS}
    P = {"version": 2, "source": {"repo": str(SRC_REPO), "commit": SRC_COMMIT, "docs": list(DOCS), "code": list(CODE),
                                  "docs_chars": len(D), "code_chars": len(K)},
         "system": SYSTEM, "prime": PRIME, "questions": QUESTIONS, "question_tokens": qt, "contexts": ctxs,
         "cells": [list(c) for c in cells_of(a)], "reps": a.reps, "max_tokens": a.max_tokens,
         "tool_mode": "json-in-text (no API tools parameter; the text sha256 is the comparison)"}
    P["ckpt_plan"] = ckpt_plan(P, enc, a)
    P["sha256"] = pset_sha(P)
    return P


def msg_boundary(ids, turn, min_prefix=8192, max_tail=MSG_TAIL):
    """message_boundary.hpp message_checkpoint_boundary (resume 0): turn_at = the last <|im_start|> (the generation
    header); the checkpoint sits at the <|im_start|> of the message before it when that message is <= max_tail tokens and
    the prefix >= min_prefix; -> (message_at or -1, turn_at)"""
    t = GB.turn_at(ids, turn)
    for i in range(t - 1, 0, -1):
        if t - i > max_tail:
            return -1, t
        if ids[i] == turn:
            return (i if i >= min_prefix else -1), t
    return -1, t


def ckpt_plan(P, enc, a):
    """per context: the prime's message checkpoint (message_at) and, per timed question of the cells that use it, the first
    token where the timed prompt parts from the prime's and its new tokens past message_at (production's template +
    tokenizer, thinking off as sent)"""
    _, im = GB.render_kit()
    out = {}
    used = {}
    for s, n, t in [tuple(c) for c in P["cells"]]:
        for u in range(n):
            used.setdefault((s, u), set()).add(t)
    for c in P["contexts"]:
        pr = enc(c["messages"] + [{"role": "user", "content": P["prime"]}], False)
        at, tat = msg_boundary(pr, im)
        qs = {}
        for t in sorted(used.get((c["size"], c["user"]), ())):
            for r in range(a.reps):
                ti = enc(c["messages"] + [question(t, r)], False)
                fd = GB.first_diff(pr, ti)
                qs[f"{t}/r{r}"] = {"tokens": len(ti), "first_diff": fd, "new": len(ti) - at if at > 0 else len(ti),
                                   "shares_ckpt": at > 0 and ti[:at] == pr[:at]}
        out[c["key"]] = {"prime_tokens": len(pr), "message_at": at, "turn_at": tat, "questions": qs}
    return out


def ckpt_check(P):
    """[problems]: every context's message checkpoint >= MSG_MIN, every timed question shares the prime's ids up to it,
    parts at or after it, and reads <= NEW_MAX new tokens"""
    bad = []
    for k, x in (P.get("ckpt_plan") or {}).items():
        if x["message_at"] < MSG_MIN:
            bad.append(f"{k}: message checkpoint at {x['message_at']} (< {MSG_MIN}): every timed request would re-read the context")
        for q, y in x["questions"].items():
            if not y["shares_ckpt"] or y["first_diff"] < x["message_at"] or y["new"] > NEW_MAX:
                bad.append(f"{k} {q}: shares the checkpoint {y['shares_ckpt']}, parts at {y['first_diff']} (checkpoint "
                           f"{x['message_at']}), {y['new']} new tokens (<= {NEW_MAX})")
    if not P.get("ckpt_plan"):
        bad.append("no ckpt_plan in the prompt set")
    return bad


def pset_sha(P):
    return hashlib.sha256(json.dumps({k: v for k, v in P.items() if k != "sha256"}, sort_keys=True).encode()).hexdigest()


def load_pset(path):
    P = json.loads(Path(path).read_text())
    if P.get("sha256") != pset_sha(P):
        raise RuntimeError(f"{path}: sha256 does not match its content")
    return P


def ctx_of(P, size, u):
    for c in P["contexts"]:
        if c["size"] == size and c["user"] == u:
            return c
    raise KeyError(f"no context {size}/u{u} in the prompt set")


def question(task, rep):
    q = QUESTIONS[task]
    return {"role": "user", "content": q[rep % len(q)]}


# ---- time model --------------------------------------------------------------------------------------------------------
def run_s(a, size, n, real=False):
    r, big = (REAL_RATE, REAL_BIG) if real else (RATE, BIG)
    return (0.4 + 0.25 * n + 0.01 * size / 1000.0 + a.max_tokens / (r[n] * (big[n] if size > 16384 else 1.0))
            + a.pause + a.hold)


def prime_s(a, size, real=False):
    return 0.6 + size / (REAL_READ_TPS if real else READ_TPS) + a.pause + a.hold


def rewarm_s(a):
    """the long context's re-warm before each rep's long pair cell (a restore + 1 token when it is still cached)"""
    return (1.5 + a.pause + a.hold) if long_tasks_of(a) else 0.0


def est(a, real=False):
    return int(sum(prime_s(a, s, real) for s, _ in ctx_needed(a)) + a.reps * sum(run_s(a, s, n, real) for s, n, _ in cells_of(a))
               + a.reps * rewarm_s(a) + 10)


def est_floor(a):
    """the rescale floor (%): the run at production's MEDIAN rates over the run at the plan's (10th percentile) rates"""
    return int(100 * est(a, True) / est(a))


def left(a):
    return float("inf") if not a.deadline else a.deadline - time.time()


# ---- one run -----------------------------------------------------------------------------------------------------------
def mixed(x):
    """a lanes line with N lane slots generating is MIXED (Codex #23726 a) when its slots were not all active for the whole
    line: every lane window of every running lane is one step of the same rounds, so N slots active throughout have about the
    same window count (tokens per window differ with acceptance, windows do not); a slot that joined late or ended early
    (the KEEP tail) has fewer.  Mixed: min windows < MIX_MIN x max windows and max - min > MIX_SLACK windows"""
    w = [s["windows"] for s in x["slots"] if s["tokens"] > 0 and s["slot"] in LANE_SLOTS]
    return bool(w) and min(w) < MIX_MIN * max(w) and max(w) - min(w) > MIX_SLACK


def mixed_est(x):
    """round 3: the estimated ALL-N part of a MIXED line (its slots' window counts W_i; W_min / W_max): per slot tokens and
    drafts x W_min / W_i (its own tokens per window over W_min windows), windows W_min; the all-N duration line ms x W_min /
    W_max (the slot with W_max ran the whole line).  Bias: W_max / ms is the line's average step rate, the all-N rounds are
    slower than the tail's -> the estimate leans fast (both arms alike)"""
    sl = [s for s in x["slots"] if s["tokens"] > 0 and s["slot"] in LANE_SLOTS]
    w = [s["windows"] for s in sl]
    if not w or min(w) <= 0:
        return None
    wmin, wmax = min(w), max(w)
    out = {"ms": x["ms"] * wmin / wmax, "slots": []}
    for s in sl:
        f = wmin / s["windows"]
        out["slots"].append({"slot": s["slot"], "windows": wmin, "tokens": s["tokens"] * f, "dr_acc": s["dr_acc"] * f,
                             "dr_all": s["dr_all"] * f})
    return out


def lane_sum(lines, n):
    """the lanes lines of an N-user run -> all lines' token total (did the users run in lanes) and the OVERLAP: the lines
    in which N different lane slots (0, 3, 6, 9) generated; per slot over the overlap lines its own tokens, windows, drafts
    and the overlap time (sum of those lines' ms) -> rate, tokens / ms / offered per window, acceptance.  Clean lines count
    as measured; MIXED lines (round 3) via their estimated all-N part (mixed_est), the run labelled 'estimated'"""
    ln = [x for x in lines if x.get("kind") == "lanes"]
    nslot = [x for x in ln if len({s["slot"] for s in x["slots"] if s["tokens"] > 0 and s["slot"] in LANE_SLOTS}) >= n]
    # Codex #23726 (a): production's KEEP lets a lanes line run on with fewer slots (a single-stream tail) - the line itself
    # cannot separate it; round 3: a MIXED line enters with its estimated all-N part only
    full = [x for x in nslot if not mixed(x)]
    mix = [m for m in (mixed_est(x) for x in nslot if mixed(x)) if m]
    per = {}
    for x in full + mix:
        for s in x["slots"]:
            if s["tokens"] <= 0:
                continue
            p = per.setdefault(s["slot"], {"slot": s["slot"], "windows": 0, "tokens": 0, "dr_acc": 0, "dr_all": 0, "ms": 0})
            for k in ("windows", "tokens", "dr_acc", "dr_all"):
                p[k] += s[k]
            p["ms"] += x["ms"]
    for p in per.values():
        p["tps"] = round(p["tokens"] * 1000.0 / p["ms"], 2) if p["ms"] > 0 else None
        p["tpw"] = round(p["tokens"] / p["windows"], 3) if p["windows"] else None
        p["mspw"] = round(p["ms"] / p["windows"], 3) if p["windows"] else None
        p["opw"] = round(p["dr_all"] / p["windows"], 3) if p["windows"] else None
        p["acc"] = round(p["dr_acc"] / p["dr_all"], 4) if p["dr_all"] else None
    est_tok = sum(s["tokens"] for x in mix for s in x["slots"])
    return {"lines": len(ln), "all_tokens": sum(s["tokens"] for x in ln for s in x["slots"]),
            "nslot_lines": len(nslot), "mixed_lines": len(nslot) - len(full), "est_lines": len(mix),
            "mixed_tokens": sum(s["tokens"] for x in nslot if mixed(x) for s in x["slots"]),
            "est_tokens": round(est_tok, 1), "est_ms": round(sum(x["ms"] for x in mix), 1),
            "full_lines": len(full), "full_ms": sum(x["ms"] for x in full),
            "full_tokens": round(sum(p["tokens"] for p in per.values()), 1),
            "slots": [per[k] for k in sorted(per)], "foreign_slots": sorted({s["slot"] for x in ln for s in x["slots"]
                                                                              if s["tokens"] > 0 and s["slot"] not in LANE_SLOTS})}


def med(v):
    v = [x for x in v if x is not None]
    if not v:
        return None
    v = sorted(v)
    k = len(v) // 2
    return v[k] if len(v) % 2 else (v[k - 1] + v[k]) / 2.0


def evaluate(n, streams, L, max_tokens=None):
    """-> the run's engine metrics + validity (pure: the self-test feeds it).  per_user = 1 user: the engine line's rate;
    N users: the median of the N lane slots' own rates inside the overlap (min_user kept); tpw / mspw / opw / acc the same
    way (engine counters: tokens, windows, ms, drafts)"""
    ev = {"n": n, "valid": False, "why": [], "per_user": None, "min_user": None, "users": None, "agg": None, "acc": None,
          "tpw": None, "mspw": None, "opw": None, "reads": [s.get("read") for s in streams]}
    for i, s in enumerate(streams):
        if s.get("err"):
            ev["why"].append(f"user {i}: {str(s['err'])[:80]}")
        if not s.get("completion_tokens"):
            ev["why"].append(f"user {i}: no completion tokens")
        elif max_tokens and (s.get("completion_tokens") != max_tokens or s.get("finish") != "length"):
            ev["why"].append(f"user {i}: {s.get('completion_tokens')} tokens, finish {s.get('finish')} (want {max_tokens}, "
                             f"'length': comparable output length)")
        if s.get("finish") == "tool_calls" or (s.get("completion_tokens") and not s.get("text") and "text" in s):
            ev["why"].append(f"user {i}: API tool calls / no text (the text hash would not cover the reply)")
        if s.get("read") is not None and s["read"] > COLD_READ:
            ev["why"].append(f"user {i}: read {s['read']} new tokens (> {COLD_READ}: not warm, the checkpoint was not restored)")
    lanes = [x for x in L if x.get("kind") == "lanes"]
    if n == 1:
        pl = streams[0].get("prompt_line")
        ev["engine_src"] = streams[0].get("engine_src")
        sfx = [x for x in L if x.get("kind") == "suffix"]
        ev["suffix"] = ({"windows": sum(x["windows"] for x in sfx), "acc": sum(x["acc"] for x in sfx),
                         "all": sum(x["all"] for x in sfx)} if sfx else None)
        if lanes:
            ev["why"].append(f"{len(lanes)} lanes line(s) in a one-user run (not the solo path)")
        if not pl:
            ev["why"].append(f"engine line {streams[0].get('engine_src')}")
        elif pl["gen"] < MIN_GEN:
            ev["why"].append(f"engine line shows {pl['gen']} generated (< {MIN_GEN})")
        if pl:
            w = pl["gen"] - pl["dr_acc"]
            ev.update(per_user=pl["gen_tps"], min_user=pl["gen_tps"], users=[pl["gen_tps"]], agg=pl["gen_tps"], gen=pl["gen"],
                      gen_ms=pl["gen_ms"], dr_acc=pl["dr_acc"], dr_all=pl["dr_all"], windows=w,
                      acc=round(pl["dr_acc"] / pl["dr_all"], 4) if pl["dr_all"] else None,
                      tpw=round(pl["gen"] / w, 3) if w > 0 else None, mspw=round(pl["gen_ms"] / w, 3) if w > 0 else None,
                      opw=round(pl["dr_all"] / w, 3) if w > 0 else None)
    else:
        ls = lane_sum(L, n)
        ev["lanes"] = ls
        ct = sum(s.get("completion_tokens") or 0 for s in streams)
        ev["cover"] = round(ls["all_tokens"] / ct, 3) if ct else None
        ev["overlap_cover"] = round(ls["full_tokens"] / ct, 3) if ct else None
        ev["estimated"] = bool(ls["est_lines"])
        ev["est_share"] = round(ls["est_tokens"] / ls["full_tokens"], 3) if ls["est_lines"] and ls["full_tokens"] else 0.0
        if not ls["full_lines"] and not ls["est_lines"]:
            ev["why"].append(f"no lanes line with {n} different lane slots generating ({ls['lines']} lanes lines, "
                             f"{ls['mixed_lines']} MIXED without an all-{n} estimate): the {n} users did not decode in one interval")
        elif len(ls["slots"]) != n:
            ev["why"].append(f"{len(ls['slots'])} lane slots in the overlap lines, want exactly {n}")
        if ls["foreign_slots"]:
            ev["why"].append(f"slots {ls['foreign_slots']} outside the lane slots {list(LANE_SLOTS)} generated in lanes lines")
        if ev["cover"] is None or ev["cover"] < LANE_COVER:
            ev["why"].append(f"lanes carried {ls['all_tokens']} of {ct} reply tokens (< {int(LANE_COVER * 100)} %)")
        if (ls["full_lines"] or ls["est_lines"]) and (ev["overlap_cover"] is None or ev["overlap_cover"] < OVERLAP_COVER):
            ev["why"].append(f"the {n}-slot overlap carried {ls['full_tokens']} of {ct} reply tokens (< {int(OVERLAP_COVER * 100)} %; "
                             f"{ls['est_tokens']} of them estimated from {ls['est_lines']} MIXED line(s))")
        sl = ls["slots"]
        if sl:
            us = [x["tps"] for x in sl if x["tps"] is not None]
            r3 = lambda v: None if v is None else round(v, 3)   # noqa: E731
            ev.update(users=us, per_user=round(med(us), 2) if us else None, min_user=min(us) if us else None,
                      agg=round(sum(us), 2) if us else None, acc=r3(med([x["acc"] for x in sl])), tpw=r3(med([x["tpw"] for x in sl])),
                      mspw=r3(med([x["mspw"] for x in sl])), opw=r3(med([x["opw"] for x in sl])))
    ev["valid"] = not ev["why"]
    return ev


def own_read(L, r):
    """the request's own engine prompt line -> its new tokens read (None when the line is ambiguous / missing)"""
    pl, how = WB.own_prompt(L, r)
    return (pl["read"] if pl else None), pl, how


def one_run(a, m, tail, P, rep, size, n, task):
    msgs = [ctx_of(P, size, u)["messages"] + [question(task, rep)] for u in range(n)]
    deltas = [[] for _ in range(n)]

    def cb(i):
        return lambda t, k: deltas[i].append((t, k))

    bodies = [GB.body(m, msgs[u], a.max_tokens, False) for u in range(n)]
    assert all("tools" not in b for b in bodies)          # JSON in text (Codex #23711)
    thr = [PB.run_bg(PB.request, a.url, bodies[u], 600, on_delta=cb(u), keep_text=True) for u in range(n)]
    for th, _ in thr:
        th.join()
    rs = [box.get("r") or {"err": "no result", "t_send": time.time(), "t_end": time.time(), "dur": 0.0} for _, box in thr]
    hi = max(r["t_end"] for r in rs) + a.hold
    while time.time() < hi:
        time.sleep(0.02)
    L = tail.since(min(r["t_send"] for r in rs) - LO, hi)
    streams = []
    for u, r in enumerate(rs):
        d = [(t, k) for t, k in deltas[u] if k > 0]
        rd, pl, how = own_read(L, r)
        s = {"user": u, "req": PB.slim(r), "sha": r.get("sha"), "text": r.get("text"), "ttft_s": None if r.get("ttft") is None else round(r["ttft"], 4),
             "completion_tokens": r.get("completion_tokens"), "prompt_tokens": r.get("prompt_tokens"), "finish": r.get("finish"),
             "err": r.get("err"), "read": rd, "reused": pl and pl.get("reused"), "engine_src": how,
             "life_tps": WB.stream_tps({"completion_tokens": r.get("completion_tokens"), "t_first": d[0][0] if d else None,
                                        "t_last": d[-1][0] if d else None})}
        if n == 1:
            s["prompt_line"] = pl
        streams.append(s)
    ev = evaluate(n, streams, L, a.max_tokens)
    if n > 1:
        ov = WB.overlap([{"t_end": r.get("t_end"), "completion_tokens": r.get("completion_tokens"), "deltas": deltas[u]}
                         for u, r in enumerate(rs)])
        ev["client_overlap"] = {k: ov[k] for k in ("overlap_s", "tps_in_overlap", "agg_overlap_tps", "agg_span_tps")}
    rec = {"rep": rep, "size": size, "n": n, "task": task, "streams": streams, "eval": ev,
           "lines": [WB.strip_t(x) for x in L if x["kind"] in ("lanes", "suffix", "prompt", "takes", "cache", "gb", "err")]}
    say(f"  [spec r{rep} {size // 1024}K x{n} {task}] per-user {ev['per_user']} tok/s (users {ev['users']})"
        f"{' ESTIMATED (' + str(ev['lanes']['est_lines']) + ' MIXED line(s), ' + str(ev['est_share']) + ' of the overlap tokens)' if ev.get('estimated') else ''}"
        f", tokens/window "
        f"{ev['tpw']}, ms/window {ev['mspw']}, offered/window {ev['opw']}, acceptance {ev['acc']}, completion "
        f"{'/'.join(str(s['completion_tokens']) for s in streams)} ({'/'.join(str(s['finish']) for s in streams)}), read "
        f"{'/'.join(str(s['read']) for s in streams)}, TTFT {'/'.join(str(s['ttft_s']) for s in streams)} s"
        f"{'' if ev['valid'] else '; INVALID: ' + '; '.join(ev['why'])}")
    return rec


def run(a, out):
    P = load_pset(a.prompts)
    if [tuple(c) for c in P["cells"]] != cells_of(a):
        say(f"==> spec: the prompt set's cells {P['cells']} differ from this run's {cells_of(a)} FAIL")
        return 2
    cb = ckpt_check(P)
    if cb or P.get("max_tokens") != a.max_tokens:
        say(f"==> spec: the prompt set is not warm by construction / max_tokens differs: {'; '.join(cb[:3])} FAIL")
        return 2
    m = PB.model_of(a)
    tail = Tail(a.engine_log).start()
    res = {"label": a.label, "args": vars(a), "model": m, "pset_sha256": P["sha256"], "prime": [], "rewarm": [], "runs": [], "mem": [],
           "planned_keys": [list(k) for k in planned_keys(a)], "tool_mode": P.get("tool_mode"),
           "partial": False, "trimmed": [], "t_start": time.time()}

    def on_int(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGINT, on_int)
    res["mem"].append(dict(WB.mem_snapshot(a), at="start"))
    try:
        def prime(size, u, what):
            c = ctx_of(P, size, u)
            r = PB.request(a.url, GB.body(m, c["messages"] + [{"role": "user", "content": P["prime"]}], 1, False), 600)
            hi = r["t_end"] + a.hold
            while time.time() < hi:
                time.sleep(0.02)
            pl, how = WB.own_prompt(tail.since(r["t_send"] - LO, hi), r)
            res[what].append({"key": c["key"], "ttft_s": r.get("ttft") and round(r["ttft"], 3), "prompt_tokens": r.get("prompt_tokens"),
                              "err": r.get("err"), "prompt_line": pl, "engine_src": how,
                              "message_at": P["ckpt_plan"][c["key"]]["message_at"]})
            say(f"  [spec {what} {c['key']}] {r.get('prompt_tokens')} tok, TTFT {res[what][-1]['ttft_s']} s, engine "
                f"{(pl or {}).get('reused')} reused + {(pl or {}).get('read')} read in {(pl or {}).get('read_ms')} ms, "
                f"{(pl or {}).get('checkpoints')} checkpoints (message checkpoint planned at {P['ckpt_plan'][c['key']]['message_at']}) "
                f"{r.get('err') or ''}")
            time.sleep(a.pause)

        for size, u in ctx_needed(a):
            if left(a) < prime_s(a, size) + 10:
                res["trimmed"].append(f"prime {size}/u{u}")
                say(f"==> spec: deadline during the prime ({size}/u{u}) WARN")
                raise KeyboardInterrupt
            prime(size, u, "prime")
        nmax = max(n for _, n, _ in cells_of(a))
        last_max = [c for c in cells_of(a) if c[1] == nmax][-1]
        for rep in range(a.reps):
            for size, n, task in cells_of(a):
                if size == long_of(a) and task == long_tasks_of(a)[0] and left(a) > run_s(a, size, n) + rewarm_s(a) + 10:
                    prime(size, 0, "rewarm")     # untimed: the long context back in place before its pair cell (Gemini #23712)
                if left(a) < run_s(a, size, n) + 10:
                    res["trimmed"].append(f"rep {rep} from {size}x{n} {task}")
                    say(f"==> spec: deadline - stopped at rep {rep}, cell {size}x{n} {task} WARN")
                    raise KeyboardInterrupt
                res["runs"].append(one_run(a, m, tail, P, rep, size, n, task))
                if (size, n, task) == last_max:
                    res["mem"].append(dict(WB.mem_snapshot(a), at=f"rep {rep} after the last {n}-user run"))
                time.sleep(a.pause)
    except KeyboardInterrupt:
        res["partial"] = True
        say("==> spec: interrupted or cut by the deadline: partial results kept WARN")
    except Exception as e:  # noqa: BLE001 - a benchmark keeps what it has
        res["partial"] = True
        res["error"] = f"{type(e).__name__}: {e}"[:300]
        say(f"==> spec: error {res['error']}: partial results kept WARN")
    finally:
        tail.close()
        res["err_lines"] = [WB.strip_t(x) for x in tail.kinds("err")][:20]
        res["t_end"] = time.time()
        Path(out).write_text(json.dumps(res, indent=1))
    nv = sum(1 for x in res["runs"] if x["eval"]["valid"])
    say(f"==> spec {a.label}: {'partial: ' if res['partial'] else ''}{len(res['runs'])} of {a.reps * len(cells_of(a))} runs "
        f"({nv} valid), {len(res['prime'])} contexts primed, in {res['t_end'] - res['t_start']:.0f} s (planned ~{est(a)} s); "
        f"CUDA error lines {len(res['err_lines'])} INFO")
    return 0


def plan(a):
    say(f"  [spec] prompt set {a.prompts}; cells (size x users x task): "
        + ", ".join(f"{s // 1024}Kx{n}" for s, n in dict.fromkeys((s, n) for s, n, _ in cells_of(a) if s != long_of(a))) + f" x {tasks_of(a)}"
        + (f" + the long pair cell {long_of(a) // 1024}Kx1 x {long_tasks_of(a)}" if long_tasks_of(a) else "") + "; "
        f"{a.reps} reps; max_tokens {a.max_tokens} (finish 'length' required), temperature 0, thinking off; pause {a.pause} s, "
        f"hold {a.hold} s; expected ~{est(a)} s (plan rates; at production's median rates ~{est(a, True)} s = rescale floor "
        f"{est_floor(a)} %)")
    say(f"  [spec]   (0) prime = warm + park {len(ctx_needed(a))} contexts ({', '.join(f'{s // 1024}K/u{u}' for s, u in ctx_needed(a))}), "
        f"max_tokens 1, untimed (~{sum(prime_s(a, s) for s, _ in ctx_needed(a)):.0f} s); every timed request then reads only "
        f"its question (message checkpoint >= {MSG_MIN}; a read > {COLD_READ} new tokens is INVALID)")
    say(f"  [spec]   per rep: {len(cells_of(a))} runs (~{sum(run_s(a, s, n) for s, n, _ in cells_of(a)):.0f} s); N users at "
        f"once; N=1: the engine prompt line, N>=2: the lanes lines' overlap (N different lane slots in one line; MIXED lines via their all-N estimate "
        f"tokens x W_min / W_i over ms x W_min / W_max, labelled 'estimated'; per user its own tokens / overlap ms; >= {int(OVERLAP_COVER * 100)} % of the reply tokens in the overlap, >= {int(LANE_COVER * 100)} % in "
        f"lanes); tokens / ms / offered per window from the counters; {len(planned_keys(a))} planned requests; reply sha256 + "
        f"text kept; tool cell: JSON in text")


# ---- self-test ---------------------------------------------------------------------------------------------------------
def self_test(exe=None):
    bad, notes = [], []

    def chk(c, why):
        if not c:
            bad.append(why)

    # (a) real lines: lanes, prompt, suffix lines of the w200k / l6 windows' engine logs parse and match a regex count
    n = {"prompt": 0, "lanes": 0, "suffix": 0}
    for root in REAL_LOGS:
        for p in sorted(root.glob("*/engine.log")):
            for s in p.read_text(errors="replace").splitlines():
                if "strata serve: suffix drafts:" in s:
                    x = parse(s)
                    g = [int(v) for v in re.findall(r"\d+", s.split("suffix drafts:", 1)[1])]
                    chk(x and x["kind"] == "suffix" and [x["windows"], x["acc"], x["all"]] == g[:3], f"suffix line: {s[:160]}")
                    n["suffix"] += 1
                elif "STRATA_SPEC_LANES: lanes ran" in s:
                    x = parse(s)
                    chk(x and x["kind"] == "lanes" and len(x["slots"]) == s.count("windows, "), f"lanes line: {s[:160]}")
                    n["lanes"] += 1
                elif "strata serve: prompt " in s and " generated in " in s:
                    x = parse(s)
                    chk(x and x["kind"] == "prompt", f"prompt line: {s[:160]}")
                    n["prompt"] += 1
    for k, v in n.items():
        chk(v >= 1, f"no real '{k}' line under {[str(r) for r in REAL_LOGS]}")
    notes.append("real lines: " + ", ".join(f"{k} {v}" for k, v in n.items()))
    # (b) the exe's own format strings (the suffix line; the prompt / lanes lines are checked by w200k_bench --self-test)
    if exe:
        try:
            b = Path(exe).read_bytes()
        except OSError:
            b = b""
        chk(b, f"cannot read {exe}")
        f = re.search(rb"suffix drafts: %lld windows, %lld of %lld drafts accepted", b)
        chk(f, f"{exe} lacks the suffix drafts format")
        if f:
            ln = "strata serve: " + WB.c_to_py(f.group(0).decode()) % (12, 30, 41)
            x = parse(ln)
            chk(x and (x["windows"], x["acc"], x["all"]) == (12, 30, 41), f"binary suffix format: {ln} -> {x}")
        for fm in (rb"STRATA_SPEC_LANES: lanes ran %\.0f ms \(start %lld\): %s; drafter catch-ups",
                   rb"slot %d: %lld windows, %lld tokens \(%\.1f tok/s\), drafts %lld of %lld \(%\.1f%%\)",
                   rb"%lld generated in %\.0f ms \(%\.1f tok/s\), drafts accepted %lld of %lld, %zu checkpoints"):
            chk(re.search(fm, b), f"{exe} lacks the format {fm[:60]!r}")
        notes.append(f"{Path(exe).name}: suffix / lanes / prompt formats present")
    # (c) evaluate(): one user (solo line, windows = G - A), two / four users (the N-slot overlap, per-user own rates),
    #     the invalid cases (a two-slot pair in a 4-user run, short replies, cold reads, tool_calls, failed streams)
    Pm = WB.parse("strata serve: prompt 10300 tokens = 10200 reused + 100 read in 60 ms (1666.7 tok/s), 256 generated in 1600 ms "
                  "(160.0 tok/s), drafts accepted 160 of 240, 2 checkpoints")
    Sf = parse("strata serve: suffix drafts: 5 windows, 7 of 12 drafts accepted")
    S1 = {"completion_tokens": 256, "finish": "length", "text": "x", "read": 100}
    ev = evaluate(1, [dict(S1, prompt_line=WB.strip_t(Pm), engine_src="prompt tokens")], [Pm, Sf], 256)
    chk(ev["valid"] and ev["per_user"] == 160.0 and ev["acc"] == round(160 / 240, 4) and ev["tpw"] == round(256 / 96, 3)
        and ev["mspw"] == round(1600 / 96, 3) and ev["opw"] == round(240 / 96, 3) and ev["suffix"] == {"windows": 5, "acc": 7, "all": 12},
        f"evaluate N=1: {ev}")
    ev = evaluate(1, [dict(S1, prompt_line=WB.strip_t(Pm), read=8150)], [Pm], 256)
    chk(not ev["valid"] and any("not warm" in w for w in ev["why"]), f"evaluate N=1 cold read: {ev['why']}")
    ev = evaluate(1, [dict(S1, prompt_line=WB.strip_t(Pm), completion_tokens=200, finish="stop")], [Pm], 256)
    chk(not ev["valid"] and any("comparable output length" in w for w in ev["why"]), f"evaluate N=1 short reply: {ev['why']}")
    ev = evaluate(1, [dict(S1, prompt_line=WB.strip_t(Pm), finish="tool_calls", text="")], [Pm], None)
    chk(not ev["valid"] and any("API tool calls" in w for w in ev["why"]), f"evaluate tool_calls: {ev['why']}")

    def lane(ms, sl, start=2):
        return WB.parse(f"strata batch: STRATA_SPEC_LANES: lanes ran {ms} ms (start {start}): " + "; ".join(
            f"slot {a_}: {w} windows, {t} tokens ({t * 1000.0 / ms:.1f} tok/s), drafts {da} of {dd} ({100.0 * da / max(dd, 1):.1f}%)"
            for a_, w, t, da, dd in sl) + "; drafter catch-ups from batch windows 0 + 0 + 0 + 0 (0 + 0 + 0 + 0 found a hole)")
    # 2 users: a 2-slot overlap line (3000 ms) + a one-slot tail line (slot 0 alone, 200 ms): per user own tokens / overlap ms
    l2 = lane(3000, [(0, 100, 250, 150, 200), (3, 110, 240, 130, 210)])
    l2t = lane(200, [(0, 8, 16, 8, 16), (3, 0, 0, 0, 0)], 3)
    st2 = [dict(S1), dict(S1)]
    ev = evaluate(2, st2, [l2, l2t], 256)
    r3 = lambda v: round(v, 3)   # noqa: E731
    chk(ev["valid"] and ev["users"] == [83.33, 80.0] and ev["per_user"] == round((83.33 + 80.0) / 2, 2)
        and ev["min_user"] == 80.0 and ev["acc"] == r3((0.75 + 0.619) / 2) and ev["tpw"] == r3((2.5 + 2.182) / 2)
        and ev["mspw"] == r3((30.0 + 27.273) / 2) and ev["opw"] == r3((2.0 + 1.909) / 2)
        and ev["cover"] == round(506 / 512, 3) and ev["overlap_cover"] == round(490 / 512, 3), f"evaluate N=2: {ev}")
    # 4 users as two pairs (two-slot lines only): INVALID (Codex #23713)
    lp = [lane(3000, [(0, 100, 250, 150, 200), (3, 110, 240, 130, 210)]), lane(3000, [(6, 100, 250, 150, 200), (9, 110, 240, 130, 210)], 3)]
    ev = evaluate(4, st2 + st2, lp, 256)
    chk(not ev["valid"] and any("no lanes line with 4 different lane slots" in w for w in ev["why"]), f"evaluate N=4 as two pairs: {ev['why']}")
    # 4 users in one interval: valid, per-user = median of the four own rates
    l4 = lane(4000, [(0, 100, 240, 140, 300), (3, 100, 200, 100, 300), (6, 100, 260, 160, 300), (9, 100, 220, 120, 300)])
    ev = evaluate(4, st2 + st2, [l4, lane(500, [(0, 10, 16, 6, 30), (3, 10, 56, 46, 30), (6, 0, 0, 0, 0), (9, 10, 36, 26, 30)], 3)], 256)
    chk(ev["valid"] and ev["users"] == [60.0, 50.0, 65.0, 55.0] and ev["per_user"] == 57.5 and ev["min_user"] == 50.0
        and ev["mspw"] == 40.0 and ev["opw"] == 3.0, f"evaluate N=4 one interval: {ev}")
    # Codex #23726 (a): a 4-slot line in which slot 0 has most tokens and windows (the others ran only part of it: the KEEP
    # tail) is MIXED -> excluded -> no overlap -> INVALID; next to a clean 4-slot line it is left out of the per-user rates
    # round 3: a MIXED line enters with its estimated all-N part: W_min 28, W_max 300, 6000 ms -> 560 ms; tokens slot 0
    # 900 x 28/300 = 84, slot 3 60 x 28/30 = 56, slot 6 56, slot 9 64 x 28/32 = 56 -> 150 / 100 / 100 / 100 tok/s; drafts
    # slot 0 600 / 900 x 28/300 = 56 / 84.  Alone it carries 252 of 1024 reply tokens (< 50 %): INVALID by the cover
    lmix = lane(6000, [(0, 300, 900, 600, 900), (3, 30, 60, 30, 90), (6, 28, 56, 28, 84), (9, 32, 64, 32, 96)])
    me = mixed_est(lmix)
    chk(abs(me["ms"] - 560.0) < 1e-9 and [(x["slot"], x["windows"], round(x["tokens"], 6), round(x["dr_acc"], 6), round(x["dr_all"], 6))
                                          for x in me["slots"]] == [(0, 28, 84.0, 56.0, 84.0), (3, 28, 56.0, 28.0, 84.0),
                                                                    (6, 28, 56.0, 28.0, 84.0), (9, 28, 56.0, 28.0, 84.0)],
        f"mixed_est arithmetic: {me}")
    ev = evaluate(4, st2 + st2, [lmix], 256)
    chk(not ev["valid"] and ev["lanes"]["mixed_lines"] == 1 and ev["lanes"]["est_lines"] == 1 and ev["lanes"]["full_lines"] == 0
        and ev["estimated"] and ev["est_share"] == 1.0 and ev["users"] == [150.0, 100.0, 100.0, 100.0] and ev["per_user"] == 100.0
        and ev["lanes"]["full_tokens"] == 252.0 and any("< 50 %" in w and "estimated" in w for w in ev["why"]),
        f"evaluate N=4 mixed line alone (estimate, cover): {ev['users']} {ev['why']}")
    # clean l4 (4000 ms, 920 tokens) + lmix's estimate (560 ms, 252 tokens): slot 0 (240 + 84) / 4.56 s = 71.05 tok/s,
    # slot 3 (200 + 56) / 4.56 = 56.14, slot 6 (260 + 56) / 4.56 = 69.3, slot 9 (220 + 56) / 4.56 = 60.53; ms/window 4560 / 128
    ev = evaluate(4, st2 + st2, [l4, lmix], 256)
    chk(ev["valid"] and ev["lanes"]["mixed_lines"] == 1 and ev["lanes"]["full_lines"] == 1 and ev["estimated"]
        and ev["users"] == [71.05, 56.14, 69.3, 60.53] and ev["lanes"]["full_tokens"] == 1172.0 and ev["est_share"] == round(252 / 1172, 3)
        and ev["mspw"] == round(4560 / 128, 3), f"evaluate N=4 clean + mixed line: {ev['users']} {ev['lanes']}")
    # a mildly mixed 2-slot line (100 vs 80 windows, 3000 ms) alone: estimate 2400 ms, slot 0 250 x 0.8 = 200, slot 3 200
    # -> 83.33 / 83.33 tok/s, 400 of 512 tokens (78 %): VALID, estimated; a clean run is not labelled
    lmild = lane(3000, [(0, 100, 250, 150, 200), (3, 80, 200, 120, 160)])
    ev = evaluate(2, st2, [lmild], 256)
    chk(mixed(lmild) and ev["valid"] and ev["estimated"] and ev["users"] == [83.33, 83.33] and ev["acc"] == 0.75
        and ev["overlap_cover"] == round(400 / 512, 3), f"evaluate N=2 mildly mixed line: {ev['users']} {ev['why']}")
    chk(evaluate(2, st2, [l2, l2t], 256)["estimated"] is False, "a clean run is not 'estimated'")
    # unequal TOKENS at equal windows (acceptance) is not mixed; a 10 vs 8 window line (the real 2-slot lines) is not either
    lacc = lane(4000, [(0, 100, 450, 350, 300), (3, 100, 120, 20, 300), (6, 98, 130, 32, 300), (9, 100, 125, 25, 300)])
    chk(not mixed(lacc) and not mixed(lane(213, [(0, 10, 28, 21, 21), (3, 8, 15, 7, 11)]))
        and mixed(lane(400, [(0, 20, 40, 20, 40), (3, 17, 34, 17, 34)])), "mixed(): windows decide, slack 2, 90 %")
    # a slot outside the lane slots in a lanes line, a failed stream
    ev = evaluate(2, st2, [lane(3000, [(0, 100, 250, 150, 200), (1, 110, 240, 130, 210)])], 256)
    chk(not ev["valid"], f"evaluate N=2 with slot 1: {ev['why']}")
    ev = evaluate(1, [{"completion_tokens": 256, "finish": "length", "prompt_line": None, "engine_src": "unknown: x"}], [l2], 256)
    chk(not ev["valid"] and len(ev["why"]) == 2, f"evaluate N=1 without its line, with lanes: {ev['why']}")
    ev = evaluate(2, [dict(S1), {"completion_tokens": None, "err": "boom"}], [], 256)
    chk(not ev["valid"] and ev["per_user"] is None, f"evaluate N=2 failed stream: {ev}")
    # (d) production's checkpoint settings: the warm-by-construction rule assumes them
    try:
        pj = json.loads(GB.PROD_JSON.read_text())
        ar = pj["args"]
        chk(pj["env"].get("STRATA_MSG_CKPT_TAIL") == str(MSG_TAIL) and ar[ar.index("--prompt-cache-every") + 1] == "8192"
            and int(ar[ar.index("--prompt-cache") + 1]) > 0 and "--turn-token" not in ar and "--tail-role-token" not in ar,
            f"production.json: STRATA_MSG_CKPT_TAIL {pj['env'].get('STRATA_MSG_CKPT_TAIL')}, --prompt-cache-every / --prompt-cache "
            f"not as assumed, or --turn-token / --tail-role-token set")
        notes.append(f"production.json: STRATA_MSG_CKPT_TAIL={pj['env'].get('STRATA_MSG_CKPT_TAIL')}, --prompt-cache-every "
                     f"{ar[ar.index('--prompt-cache-every') + 1]}, --prompt-cache {ar[ar.index('--prompt-cache') + 1]}")
    except (OSError, ValueError, KeyError) as e:
        bad.append(f"production.json: {e}")
    # (e) the prompt set: sizes with production's template + tokenizer, distinct prefixes, warm by construction, deterministic
    ns = argparse.Namespace(sizes="10240,32768", users="1,2,4", tasks="prose,code,tool", skip_cells="none", reps=3,
                            max_tokens=256, pause=0.6, hold=0.8, long=102400, long_tasks="prose,code")
    chk(ctx_needed(ns) == [(10240, u) for u in range(4)] + [(32768, u) for u in range(4)] + [(102400, 0)], f"ctx_needed {ctx_needed(ns)}")
    chk(len(cells_of(ns)) == 20 and (32768, 4, "prose") in cells_of(ns) and cells_of(ns)[0] == (10240, 1, "prose")
        and cells_of(ns)[-2:] == [(102400, 1, "prose"), (102400, 1, "code")], "cells_of")
    chk(len(planned_keys(ns)) == 3 * (3 * (1 + 2 + 4) * 2 + 2), f"planned keys {len(planned_keys(ns))}")
    try:
        P = build(ns)
        P2 = build(ns)
        chk(P["sha256"] == P2["sha256"], "the prompt set is not deterministic")
        enc, im = GB.render_kit()
        for c in P["contexts"]:
            chk(abs(c["prime_tokens"] - c["size"]) <= 0.02 * c["size"], f"context {c['key']}: {c['prime_tokens']} tokens (+-2 %)")
        ids = [enc(c["messages"][:2], False) for c in P["contexts"]]
        sysn = len(enc(P["contexts"][0]["messages"][:1], False))
        for i in range(len(ids)):
            for j in range(i + 1, len(ids)):
                k = next((q for q, (x, y) in enumerate(zip(ids[i], ids[j])) if x != y), min(len(ids[i]), len(ids[j])))
                chk(k < sysn + 40, f"contexts {i} / {j} share {k} leading tokens (system {sysn})")
        cb = ckpt_check(P)
        chk(not cb, f"warm by construction: {'; '.join(cb[:3])}")
        # independent re-check of one context per size: the server's own rule (_restore_points' tail branch) agrees
        for c in P["contexts"]:
            if c["user"]:
                continue
            pr = enc(c["messages"] + [{"role": "user", "content": P["prime"]}], False)
            last = GB.turn_at(pr, im)
            j = max(i for i in range(last) if pr[i] == im)
            x = P["ckpt_plan"][c["key"]]
            chk(j == x["message_at"] and j >= MSG_MIN and last - j <= MSG_TAIL, f"{c['key']}: <|im_start|> of the prime message at {j}, "
                f"plan {x['message_at']}")
            for t in TASKS + ("prose",):
                k_ = next((k for k in x["questions"] if k.startswith(t + "/")), None)
                if k_:
                    ti = enc(c["messages"] + [question(t, int(k_[-1]))], False)
                    chk(ti[:j] == pr[:j] and GB.first_diff(ti, pr) >= j, f"{c['key']} {k_}: does not extend the checkpoint")
        cp = P["ckpt_plan"]
        news = [y["new"] for x in cp.values() for y in x["questions"].values()]
        notes.append(f"prompt set {P['sha256'][:12]}: contexts " + ", ".join(f"{c['key']} {c['prime_tokens']}" for c in P["contexts"])
                     + f" tokens; system {sysn} tokens shared, nothing else; message checkpoints at "
                     + ", ".join(f"{k} {x['message_at']}" for k, x in cp.items()) + f"; every timed request extends its context's "
                     f"checkpoint and reads {min(news)}..{max(news)} new tokens (<= {NEW_MAX}; with 8K contexts it read ~8.15K)")
        longest = max(c["prime_tokens"] for c in P["contexts"]) + 300 + ns.max_tokens
        chk(longest < 262144, "fits max_context")
        # the review's case: an 8K context sits below the checkpoint threshold (every timed request re-reads it)
        P8 = build(argparse.Namespace(sizes="8192", users="1", tasks="prose", skip_cells="none", reps=1, max_tokens=256,
                                      pause=0.6, hold=0.8, long=0, long_tasks=""))
        chk(ckpt_check(P8) and P8["ckpt_plan"]["8192/u0"]["message_at"] == -1,
            f"an 8K context should have no message checkpoint: {P8['ckpt_plan']['8192/u0']['message_at']}")
        notes.append(f"control: an 8K context has no message checkpoint (message_at {P8['ckpt_plan']['8192/u0']['message_at']}; "
                     f"its timed request reads {P8['ckpt_plan']['8192/u0']['questions']['prose/r0']['new']} new tokens): refused by ckpt_check")
        fd, tpn = tempfile.mkstemp(prefix="spec-selftest-", suffix=".json")
        os.close(fd)
        tp = Path(tpn)
        try:
            tp.write_text(json.dumps(P))
            chk(load_pset(tp)["sha256"] == P["sha256"], "load_pset")
            Q = dict(P, prime="x")
            tp.write_text(json.dumps(Q))
            try:
                load_pset(tp)
                bad.append("load_pset accepts a changed set")
            except RuntimeError:
                pass
        finally:
            tp.unlink(missing_ok=True)
    except Exception as e:  # noqa: BLE001
        bad.append(f"prompt set: {type(e).__name__}: {e}"[:300])
    chk(all("tools" not in GB.body("m", [{"role": "user", "content": "x"}], 4, False) for _ in (0,)), "GB.body sends a tools parameter")
    e = est(ns)
    chk(380 <= e <= 600, f"estimate {e} s for the defaults (want 380-600)")
    notes.append(f"defaults' estimate {e} s (prime {sum(prime_s(ns, s) for s, _ in ctx_needed(ns)):.0f} s, per rep "
                 f"{sum(run_s(ns, s, n) for s, n, _ in cells_of(ns)):.0f} s); at production's median rates {est(ns, True)} s "
                 f"-> rescale floor {est_floor(ns)} %")
    chk(GB.check_url("http://127.0.0.1:8090") and not GB.check_url("http://127.0.0.1:8091"), "URL guard")
    for x in notes:
        say(f"  note: {x}")
    say(f"==> spec_bench self-test: {'; '.join(bad[:6]) + ' FAIL' if bad else 'real lines, formats, evaluate (1 / 2 / 4 users, overlap, mixed lines + their all-N estimate, pairs, warm, length, tool calls), production checkpoint settings, prompt set (warm by construction), estimate, URL guard PASS'}")
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", choices=("run", "build"))
    ap.add_argument("--url", default="http://127.0.0.1:8091")
    ap.add_argument("--model", default=None)
    ap.add_argument("--label", default="S4")
    ap.add_argument("--engine-log", default=None)
    ap.add_argument("--prompts", default=None, help="the prompt set (build writes it with --out)")
    ap.add_argument("--out", default=None)
    ap.add_argument("--deadline", type=float, default=None)
    ap.add_argument("--sizes", default="10240,32768", help="context sizes (>= 10240: the message checkpoint needs > 8192)")
    ap.add_argument("--users", default="1,2,4")
    ap.add_argument("--tasks", default="prose,code,tool")
    ap.add_argument("--skip-cells", default="none", help="'<size>x<N>,..': cells left out ('none': every cell)")
    ap.add_argument("--long", type=int, default=102400, help="the long pair cell's context size (1 user; 0: none)")
    ap.add_argument("--long-tasks", default="prose,code")
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--max-tokens", type=int, default=256)
    ap.add_argument("--pause", type=float, default=0.6)
    ap.add_argument("--hold", type=float, default=0.8)
    ap.add_argument("--exe", default=None)
    ap.add_argument("--cgroup", default=None)
    ap.add_argument("--estimate", action="store_true")
    ap.add_argument("--estimate-floor", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test(a.exe)
    try:
        assert sizes_of(a) and all(10240 <= s <= 131072 for s in sizes_of(a)) and set(users_of(a)) <= set(RATE) and users_of(a)
        assert set(tasks_of(a)) <= set(TASKS) and tasks_of(a) and 1 <= a.reps <= 3 and 16 <= a.max_tokens <= 1024
        assert a.pause >= 0.3 and 0.3 <= a.hold <= 3 and cells_of(a)
        assert a.long == 0 or (10240 <= a.long <= 131072 and a.long not in sizes_of(a) and set(long_tasks_of(a)) <= set(TASKS))
    except AssertionError:
        say(f"bad parameters: sizes 10240-131072, users from {sorted(RATE)}, tasks from {TASKS}, reps 1-3, max-tokens 16-1024, "
            "pause >= 0.3, hold 0.3-3, at least one cell, --long 0 or 10240-131072 (not one of --sizes)")
        return 2
    if a.estimate:
        print(est(a))
        return 0
    if a.estimate_floor:
        print(est_floor(a))
        return 0
    if a.cmd == "build":
        if not a.out:
            say("build needs --out")
            return 2
        P = build(a)
        Path(a.out).write_text(json.dumps(P, indent=1))
        cb = ckpt_check(P)
        say(f"==> spec prompt set {P['sha256'][:16]}: " + ", ".join(f"{c['key']} {c['prime_tokens']} tok (ckpt "
                                                                   f"{P['ckpt_plan'][c['key']]['message_at']})" for c in P["contexts"])
            + f" ({SRC_COMMIT}: {len(DOCS)} docs, {len(CODE)} sources); warm by construction: "
            + ("; ".join(cb[:3]) + " FAIL" if cb else f"every timed request reads <= {NEW_MAX} new tokens PASS"))
        return 1 if cb else 0
    why = GB.check_url(a.url)
    if why:
        say(why)
        return 2
    if a.dry_run:
        plan(a)
        return 0
    if a.cmd != "run" or not a.out or not a.prompts:
        say("run needs --out and --prompts")
        return 2
    return run(a, a.out)


if __name__ == "__main__":
    sys.exit(main())

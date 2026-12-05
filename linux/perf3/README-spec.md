# spec window: decode at `--spec` 3 / 4 / 5 / 6 / 7 (diagnostic)

Written on 2026-12-05, before any data was collected. Revised the same day, also before any data, after the review (MAJOR:
8K contexts below the message checkpoint) and the advisors' posts Gemini-Neon #23712 and Codex-Astra #23708, #23710,
#23711, #23713, #23714. The owner reported "a dip at 4 but a jump up at 5-6" draft tokens.

**Amended before any data (2026-12-05, round 2)**, after Codex-Astra #23720 and #23726. No arm had been run. The changes:
- the lanes gate uses the FINAL lane count, not the estimate before the capture (Gates per arm);
- MIXED lanes lines are left out of the multi-user overlap (Metrics);
- an END-OF-ARM gate over the whole arm log joins the boot gate (Gates per arm, rule items 5 and 6);
- each test arm's readout is independent of the other test arms; only S4 / S4b make everything INCONCLUSIVE (Readout);
- a note on the drafter's chain length at `--spec 7` (What `--spec` does).

**Amended before any data (2026-12-05, round 3)**, after the round 2 verify. No arm had been run. The verify found that
production's KEEP lets a lanes line run past a slot's end: under the strict MIXED rule about 59 % of the 4-slot lines,
58 % of the 3-slot lines and 11 % of the 2-slot lines in production's log are MIXED. Many 2- and 4-user runs would be
INVALID, those levels INCONCLUSIVE, and with the round 2 rule (a gain needed at 1 AND 2 users) most verdicts INCONCLUSIVE.
The owner's question is the per-stream decode effect of `--spec`. The changes:
- the readout's PRIMARY part is 1 user (prose, code, tool; 10K and 32K) plus TTFT; the ~100K pair stays INFO, and a
  regression > 3 % there is named in the verdict text (Readout);
- 2 and 4 users become a GUARD: no regression > 3 % in any text type. A decidable regression makes X NOT A CANDIDATE; a
  level that cannot be decided turns the verdict into "CANDIDATE (1 user); multi-user unproven", not INCONCLUSIVE
  (Readout);
- a MIXED lanes line enters the overlap with an ESTIMATE of its all-N part, labelled "estimated" (Metrics);
- TTFT is scored over the 1-user cells (the long pair included);
- the rule's items are renumbered: the gates (round 2's items 5 and 6) are now items 4 and 5, the guard is item 6.

This window measures production's decode speed on realistic text at six `--spec` arms. It is a DIAGNOSTIC: it involves no
build and no deploy decision. Any candidate it finds needs its own window and the owner's "deploy ja".

Files:
- `window-spec.sh`: the GPU window. It reuses the machinery of `window-w200k.sh` / `window-l6i.sh`.
- `spec_bench.py`: the workload (prompt manifest, runs, per-run metrics).
- `spec_summary.py`: the full boot gate, the summary and the readout.
- The shared benches (`perf3_bench.py`, `l6s_giveback_bench.py`, `w200k_bench.py`) are loaded by path and not changed.

## What `--spec` does (production's engine source, `Strata-212q50-l6` @75c2f059; l7 is the same code ~35 lines later in generate.cpp)

**What the value means**
- `--spec N` is the MTP verify window T: the current token plus up to N-1 drafts (help text at generate.cpp:1482-1483).
  Production's `--spec 4` therefore means at most **3** MTP drafts per verify step, not 4.
- `--spec-min-p 0.5` ends a window at the first draft with p < 0.5 (`spec_lanes::window_size`).
- The suffix drafter is on by default (`suffix_draft = 3`, generate.cpp:1300). It keeps the MTP windows at N and allows
  prompt-lookup windows up to min(N+2, 8) (generate.cpp:4798-4801). So `--spec 3/4/5/6/7` gives solo windows up to
  5/6/7/8/8.
- `--spec` 2..8 is allowed (the window size check at generate.cpp:4833-4837: "a speculative window holds 2..%d tokens").
- The drafter's chain always runs S_mtp - 1 steps (round 2, Codex #23720). A running lane drafts `n_out = S_mtp - 1`
  outputs per round (generate.cpp ~18714, 18726-18738; core/mtp.cpp ~1983-1988: one step graph per output), and the
  `--spec-min-p 0.5` cut comes only after that. So at S7 a lane always produces 6 draft outputs per round, at S6 5, at
  S4 3. Even when the offered width is the same after the cut, every extra output is one more drafter step graph per
  round. The end-to-end per-stream rate includes this cost. The tokens / ms / offered per window show where it goes.

**Where the value takes effect**
- 1 user: the solo pipeline (S_mtp at generate.cpp:15736).
- 2-4 users: the spec lanes take effect only when all of these hold:
  - the active slots are exactly the lane slots 0, 3, 6, 9;
  - each slot is lane_ok (no images, penalties or logit bias);
  - no other slot is active.
  - Source: spec_lanes.hpp:28-63. Lane windows are capped at N (`lane_cap_t`, generate.cpp:12849; boot line "lane graphs
    (up to N rows)").
- In grouped mode, the server's `pick_slot` (serve/server.py:3812-3821) fills slots in the order 0, 3, 6, 9, so
  simultaneous users land on the lane slots.
- Plain batch windows (other slots, or more than 4 users) verify one proposal per slot, whatever N is
  (`set_max_drafts(piped_mtp ? pm_drafts : 1)`, generate.cpp:7906).

**VRAM**
- The verifier arenas do not change with N: `lane_max_t = max(spec, min(batch, kVerifyMaxT))` = 8 for every N from 3 to 7
  (generate.cpp:12844; boot "window up to 8 tokens, 90.7 MiB").
- The lane-fit decision does not depend on N (`fit_lanes`, spec_lanes.hpp:150-158; generate.cpp:12907-12945). Production
  fits 4 of 4 lanes, with 1639 MiB free on CUDA1 before the lanes.
- What grows with N is the CUDA graphs: about +50-110 MiB per card from `--spec 4` to 6-7 (solo windows ~6 MiB per extra
  window size per verifier; lane window and commit graphs 100-108 MiB per card at "up to 4 rows"). Production's CUDA1 has
  1407 MiB free with everything loaded, so expect about 1.3 GiB at `--spec 6-7`, above the gate's 1100 MiB floor.

**Byte-identity: not guaranteed, so it is measured**
- By design a lane emits the solo loop's tokens (spec_lanes.hpp:7-9), and the GPU expert kernels keep the per-(row, entry)
  sum order (iq_kernels.cu; fused_gr.cu EXACT_T variants).
- But not every T has an exact kernel: T >= 7 uses the generic `gr_up_multi_kernel<kFusedGrMaxT>` (fused_gr.cu:1832-1838);
  `warp_sum8` serves MAX_T 5..8; `launch_q8` is exact for T = 1..7.
- Production is not byte-reproducible even at one N without `--prompt-cache 0 --adapt-swaps 0 --pcie-frac 0`
  (DETAILS.md:349). So S4b vs S4 is the floor that S3, S5, S6 and S7 must be read against.

**Where a dip at 5 and a recovery at 6-8 could come from (hypotheses, not tested here)**
- `GRP_NC = 4` (iq_kernels.cu:1968-1971: "setup writes --spec 4 ... 4 takes such windows in one pass"): an expert hit by
  5 window tokens needs a second full weight decode for one entry; at T = 6-8 that second pass carries more entries, so the
  cost per token falls again. This is the strongest candidate: it predicts a step at T = 5 and a recovery at T = 6..8, which
  is why S7 is an arm.
- Token groups of TG = 4 in the fused prefetch path (fused_gr.cu:787).
- Exact-T kernels for T = 2-6, generic for T >= 7 (fused_gr.cu:1832-1838).
- The log has no per-width verify window histogram (only `STRATA_ROUTE_STATS=1`, which would change the arm). The window
  reports tokens per window, ms per window and drafts offered per window from the engine's counters instead (below).

## Arms (fixed order)

| arm | `--spec` | what |
|---|---|---|
| S4 | 4 | production (exe + config unchanged) |
| S3 | 3 | the value after `--spec` changed, nothing else |
| S5 | 5 | the same |
| S6 | 6 | the same |
| S7 | 7 | the same (the GRP_NC = 4 hypothesis predicts a recovery at T = 6..8) |
| S4b | 4 | production again: drift control |

- Each arm starts a fresh test server on 127.0.0.1:8091 in strata-bench.scope.
- Each arm uses production.json's exe + config as they are at the run (l6, or l7 after deploy-l7).
- Only these change: the `--spec` value, the port, the engine log, and `STRATA_CONV_TIER_DIR` =
  /media/raid0/strata-kvspill-bench/spec (fresh per arm). The prep's config check refuses any other difference.
- Production must have exactly one `--spec 4`, one `--spec-min-p`, one `--prefill`, `STRATA_SPEC_LANES=4`,
  `STRATA_MSG_CKPT_TAIL=8192` with `--prompt-cache-every`, and must not set `--mtp-max-t`, `--suffix-draft`,
  `--lookup-max-t` or `--batch-mtp`.
- S4b's time is kept free while S3, S5, S6 and S7 start, so the drift control is never the arm that gets cut.

## Workload (spec_bench.py)

**The prompt manifest** (`prompts.json`, built ONCE in the prep; every arm checks its sha256 and sends the same bytes)
- Each context has three parts:
  1. an agent system prompt with five tool definitions (258 tokens, the only shared prefix);
  2. a "project dossier" user turn: a Strata documentation excerpt plus a C++ source excerpt, taken from
     `git show 75c2f059:<path>`;
  3. a short assistant acknowledgement.
- One context per (size, user), each with a different start offset, so prefixes are distinct.
- Sizes, measured with production's own template + tokenizer: 10K (10207-10400 tokens) and 32K (32617-32816), each for
  users 0-3; the long context ~100K (102270 tokens), user 0.

**Warm by construction (the review's MAJOR)**
- At 8K, the `<|im_start|>` of the last user message sat below 8192, so the engine took no message checkpoint
  (`message_checkpoint_boundary`: prefix >= 8192, last message <= `STRATA_MSG_CKPT_TAIL`), and every timed request re-read
  ~8.15K tokens.
- Now every context is >= 10K. The prime's read checkpoints at the `<|im_start|>` of its last message (>= 8400; the lowest
  is 10188), and every timed request shares exactly `ids[:that point]`. So it restores the checkpoint and reads only its
  question: 68-92 new tokens.
- The prep (`build`) and the dry run check this with production's tokenizer, for 10K, 32K and 100K. `build` refuses a
  manifest that does not hold, and the bench refuses sizes below 10240. As a control, an 8K context has no checkpoint and
  would read 8246 new tokens.
- At run time, a timed request whose own engine prompt line shows more than 1024 new tokens read is INVALID ("not warm").

**Cells: size x users x task.** 20 cells in all:
- 10K and 32K, each with 1, 2 and 4 users (32K x 4 is included now);
- the long pair cell: ~100K, 1 user, `prose` and `code`, with the same prompt and output length in every arm;
- each of the first 18 with three tasks:

| task | asked for |
|---|---|
| `prose` | a German prose answer (Fließtext, >= 600 words asked) |
| `code` | code generation (Python / C++, >= 150 lines asked) |
| `tool` | an agentic answer: only a JSON array of tool calls whose write_file / apply_patch carries a whole file |

**The tool cell (Codex #23711): JSON in text.**
- No API `tools` parameter is sent. The reply is plain content, so the text sha256 covers it.
- A stream that ends with finish `tool_calls`, or that has no text, is INVALID: the server would have turned it into API
  tool calls, whose deltas this client does not hash.

**How a run is sent**
- max_tokens 256. Every answer is asked to be longer, and a stream that does not end with finish `length` at 256 tokens is
  INVALID, so the output length is the same in every arm.
- Temperature 0, thinking off. 3 reps. Each rep asks a different question on the same context.
- The N users of a run are sent at the same time.
- Every context is primed (warm + park: its prime question, max_tokens 1, untimed) before the timed runs. The long context
  is warmed again, untimed, before each rep's long pair cell.
- 132 planned requests per arm: 3 reps x (18 cells x their users + 2 long).

**Metrics: the engine's own counters, no acceptance model (Codex #23708)**

| users | source | per stream | tokens / window, ms / window, offered / window |
|---|---|---|---|
| 1 | the request's own `strata serve: prompt .. G generated in X ms (R tok/s), drafts accepted A of D` line (unambiguous match) | R | windows = G - A (every verify window commits its accepted drafts + one token): G / (G - A), X / (G - A), D / (G - A) |
| 2 / 4 | the `STRATA_SPEC_LANES: lanes ran M ms: slot s: W windows, T tokens, drafts a of d` lines | see below | per slot T_s / W_s, ΣM / W_s, d_s / W_s; the run's value = the median over its N slots |

- **N users** (Gemini #23712, Codex #23713):
  - The OVERLAP is the set of lanes lines in which N different lane slots (from 0, 3, 6, 9) generated (tokens > 0) in the
    same interval.
  - MIXED lines (round 2, Codex #23726 a). Production's KEEP lets a lanes line run on after a slot ended,
    so one line can hold a long single-stream tail, and the line cannot split it. A line in which N slots generated is
    MIXED when their window counts show they were not all active for the whole line: min windows < 90 % of max windows
    and more than 2 windows apart. The rule counts windows, not tokens: tokens per window differ with acceptance, while
    every running lane takes about one window per round.
  - Round 3: a MIXED line enters the overlap with an ESTIMATE of its all-N part (`spec_bench.py mixed_est`). With W_i
    the windows of slot i, W_min and W_max the line's smallest and largest:
    - slot i's all-N tokens = tokens_i x W_min / W_i (its own tokens per window over W_min windows; drafts the same);
    - the all-N duration = line ms x W_min / W_max (the slot with W_max ran the whole line).
    Clean lines count as measured. A run that used at least one estimated line is labelled "estimated" (with the
    estimated share of its overlap tokens); the summary counts such reps per cell ("est") and per level.
  - Known bias of the estimate: W_max / line ms is the line's average step rate, and all-N rounds are slower than the
    single-stream tail's, so an estimated rate leans fast. It does so in every arm alike; the comparison is rep-paired.
  - Per user (= per lane slot): its own tokens over the overlap, divided by the overlap's time (Σ M of those lines). This
    is not aggregate / N.
  - The run's per-stream value = the median of its N users' rates. The minimum is kept as INFO.
- A multi-user run is VALID only if all of these hold:
  - at least one overlap line (clean, or MIXED with its estimate);
  - exactly N lane slots in those lines, and no slot outside 0, 3, 6, 9 in any lanes line;
  - the overlap (measured + estimated tokens) carries >= 50 % of the N replies' completion tokens;
  - all lanes lines carry >= 75 %.
  - So a 4-user run that ran as two pairs is INVALID.
- Every run, whatever N, must also:
  - end without errors;
  - end with finish `length` at 256 tokens;
  - pass the warm check;
  - for N = 1, have its own engine line with >= 64 tokens generated and no lanes line.
- Also recorded: TTFT per stream, the client whole-life rate, the client overlap rates (INFO), the reply sha256 + text,
  finish and length per request, the suffix-drafts line (INFO), VRAM per GPU (start of arm, after each rep's last 4-user
  run), the prime / re-warm lines.

## Gates per arm (the FULL boot gate, Gemini #23712; spec_summary.py gate, engine log up to a second start)

- **HARD** (the arm is not measured):
  - `engine started: .. --spec N --spec-min-p P` with this arm's N and production's P;
  - lanes on but their graphs not "(up to N rows)";
  - MMQ in place not "48 of 48 layers".
- **FULL**: all of these must hold. Otherwise the arm is measured but is never a candidate, and if it is S4 or S4b,
  every readout is INCONCLUSIVE:
  - "100% of the experts resident" and token graph hit path 24576;
  - "keeps its own prompt buffers .. no loan" on all four cards;
  - no prompt-path borrow line;
  - the prefill chunk unchanged: the engine started with production's `--prefill` (512) and logged no chunk-change line;
  - "free with everything loaded" >= 1100 MiB on all four cards, no LOW / WARNING;
  - no "keeping it in VRAM" drafter fallback;
  - lanes 4 of 4, FINAL (round 2, Codex #23720). "-> N lanes (of 4 asked)" is only the estimate before the lanes'
    graphs are captured. After the capture, the engine drops the top lane while a card is below its floor ("free after
    N lanes: .. lane k goes", generate.cpp ~13173-13187), and it can start with 3. The final N is the one in
    "STRATA_SPEC_LANES=N: the lane verifiers, hand-offs ..", printed after the drops. That N must be 4, the estimate must
    be 4, and no lane may go. No "STRATA_SPEC_LANES is off", every lane drafter loaded;
  - one engine start.
- **INFO**: the largest boot-captured solo window should be min(N+2, 8); decide_summary.py gate (logged).
- **END OF ARM** (round 2, Codex #23726 b; `spec_summary.py endgate`, re-run by the summary on the arm's engine.log). It
  checks the WHOLE arm log, not only the boot before measurement:
  - one engine start (no restart);
  - after the boot, no new WARNING or LOW line;
  - no lane drop or lane problem: "STRATA_SPEC_LANES is off (from here)", "lane k goes", "the lanes wait (..)" (experts out
    of VRAM: a loan, a shrink or a swap), a drafter catch-up / first-drafts failure, or a lane's error line;
  - no loan, borrow or prefill-chunk change appearing later.
  - The readout's gate for an arm = its boot gate AND its end gate. A miss has the same consequence as a full-gate miss:
    the arm is never a candidate, and for S4 or S4b every readout is INCONCLUSIVE.

## Readout (pre-registered, fixed before any data; amended before any data (2026-12-05, round 2); amended before any data (2026-12-05, round 3))

**Rep-keyed pairing (Codex #23714)**
- The reps are different questions. A cell is compared only over the rep IDs that are VALID in every arm compared: the test
  arm X, S4 and S4b.
- A cell counts only with >= 2 such common reps. Its value per arm = the median per-stream decode over the common reps.

**Levels: per text type (Gemini #23712)**
- A level is (task, U), for task in prose / code / tool and U = 1, 2, 4 users.
- Its score = the geometric mean of the paired cell values over the 10K and 32K cells. It needs >= 2/3 of its planned
  cells paired, so 2 of 2. With fewer, it cannot be decided.
- gain(task, U) = score(X) / max(score(S4), score(S4b)) - 1. A regression > 3 % is gain < -3 %, i.e. more than 3 % below
  either S4 arm.
- drift(task, U) = score(S4b) / score(S4) - 1. If |drift| > 5 %, that level cannot be decided.
- A 2- or 4-user level whose paired reps include "estimated" runs (Metrics) says so ("estimated in k of n paired reps").
- TTFT score (round 3) = the geometric mean, over every paired 1-user cell (10K, 32K and the long pair), of the paired
  median TTFT. Its regression = TTFT(X) / min(TTFT(S4), TTFT(S4b)) - 1. If its drift |S4b / S4 - 1| > 5 %, the TTFT check
  cannot be decided.

**The rule (round 3).** The owner's question is the per-stream decode effect of `--spec`; 1 user answers it, 2 and 4
users guard against a loss under load.

PRIMARY, for a spec value X in {S3, S5, S6, S7}:
1. gain >= +5 % in **code AND tool** at **1 user**;
2. gain >= -3 % in **prose** at 1 user (no regression > 3 %);
3. TTFT regression <= +5 % (1-user cells);
4. X's full boot gate and its end-of-arm gate are PASS;
5. both S4 and S4b passed their full boot gate and their end-of-arm gate, and X, S4 and S4b used the same prompt
   manifest (sha256).

MULTI-USER GUARD:
6. gain >= -3 % in **every task at 2 and at 4 users** (no regression > 3 %, rep-paired, vs both S4 arms). The values are
   measured on clean lanes lines and estimated on MIXED lines (Metrics).

INFO: the ~100K pair (prose, code; below). If it regresses > 3 % in a task, the verdict text names it
("[NOTE: ~100K pair regresses > 3 %: ..]"); it does not change the verdict.

Each test arm is read on its own (round 2, Codex #23726 c). It is compared only with S4 and S4b. If another test arm
(e.g. S7) failed, was skipped or used another manifest, only that arm is INCONCLUSIVE ("not measured") or NOT A
CANDIDATE; the others keep their readout. Only a failure of S4 or S4b (gate, end gate, manifest, not measured) makes every
readout INCONCLUSIVE.

The verdict follows from those, in this order:
- If (5) fails, the verdict is **INCONCLUSIVE**, whatever else holds.
- Otherwise X is **NOT A CANDIDATE** if a check among 1-3 fails at a level that can be decided, if (4) fails, or if the
  guard (6) fails at a 2- or 4-user level that can be decided.
- Otherwise, if a primary check (1-3) cannot be decided, X is **INCONCLUSIVE**.
- Otherwise, if a 2- or 4-user level cannot be decided, X is **"CANDIDATE (1 user); multi-user unproven"**.
- Otherwise X is a **CANDIDATE**.

**Byte-identity: over ALL planned request keys**
- A key is (rep, size, users, task, user): 132 per arm. Each is compared on reply sha256, finish reason and completion
  length, vs BOTH S4 and S4b. The floor S4b vs S4 is reported too.
- A key that is missing in either arm is "not compared". Only all 132 compared and equal is "byte-identical". 0 compared is
  INCONCLUSIVE, never "byte-identical".
- A CANDIDATE that is not byte-identical to both references, or whose identity is incomplete, is reported as
  "CANDIDATE, NON-EXACT or UNPROVEN (...): owner approval needed" (round 3: "CANDIDATE (1 user); multi-user unproven,
  NON-EXACT or UNPROVEN (...)" in the same way).
- Even an exact candidate is only a candidate: deploying it needs its own A/B window and "deploy ja".

**The long pair cell (~100K, 1 user, prose + code: Codex #23710 / #23711)**
- Reported per arm as INFO. It is not part of the rule; a regression > 3 % is named in the verdict text (round 3).
- For each task: the gain vs max(S4, S4b) and the drift, over the paired reps.
- The October series showed S6 +21 % at ~103K but -6 % on short answers. This cell shows whether that pattern holds.

**Also reported (INFO, no rule):**
- per-cell drift S4b vs S4;
- tokens / ms / offered per window per cell and arm;
- TTFT and client rates;
- VRAM per arm;
- invalid runs with their reasons;
- the rescale.

## Time

**Plan rates** (spec_bench: the 10th percentiles of production's own log, the last ~400 MB on 2026-12-05)
- 1 user: 140 tok/s (x0.85 above 16K);
- 2 lanes: 90 tok/s, 4 lanes: 60 tok/s (x0.9 above 16K);
- prime reads: 3600 tok/s.

**Per arm**
- Bench estimate 455 s: prime 94 s, plus 3 reps x (114 s + a ~3 s re-warm of the long context).
- Plus boot 130 s and end 40 s, so about 630 s per arm.

**Whole window**
- 6 arms = 3780 s, plus ~4 min production stop / restart = 4020 s = **79 % of the 85-min outage cap** (WINDOW_S 5100; at
  most 80 %; a real run refuses WINDOW_S > 5400).
- Abort point at 70 min, restore timer at 80 min, 300 s spare (>= 120 s).
- **Rescale**: after S4, the later arms' estimates are rescaled by S4's real bench time / the estimate.
  - The floor is 85 %: the same run at production's median rates (1 user 241 / 158 tok/s, lanes 2: 120, 4: 83, reads
    4670 tok/s) over the plan rates (`spec_bench --estimate-floor`).
  - The cap is 200 %.
  - At 1.5x the estimate the last test arm(s) before S4b are skipped; S4b's time is always kept.
- The night cut is 23:00 (always). With WINDOW_S 5100, the latest start is 21:35; with LATEST_END 22:30 it is 21:05.

## Commands

The neutral symlink, made once (already made on 2026-12-05):

    python3 -c 'import os; d="/run/user/1000/strata-spec"; os.makedirs(d, exist_ok=True); os.path.lexists(d + "/spec-go.sh") or os.symlink("/media/raid0/StrataQ38FN/linux/perf3/win" + "dow-spec.sh", d + "/spec-go.sh")'

Dry run (CPU only; production untouched):

    EARLIEST_START=09:00 LATEST_END=22:30 /run/user/1000/strata-spec/spec-go.sh --dry-run

Real run. Only start it when all of these hold:
- strata-window-l7 (service + timer) and strata-deploy-l7 are inactive;
- production is loaded;
- you have the owner's GPU-window OK.

The window itself waits up to 30 min for conflicting units, then refuses. If production.json moved while it waited, it
preps again.

    systemctl --user reset-failed strata-window-spec 2>/dev/null
    systemd-run --user --unit=strata-window-spec --collect -p KillMode=mixed -p TimeoutStopSec=1200 \
        -p Environment=PATH=/usr/local/cuda-13.0/bin:/usr/local/bin:/usr/bin:/bin \
        --setenv=EARLIEST_START=09:00 --setenv=LATEST_END=22:30 /run/user/1000/strata-spec/spec-go.sh
    journalctl --user -fu strata-window-spec

Results go to `linux/results/spec-window-<ts>/`:
- `window.log`, `summary.md`, `prompts.json` (the manifest);
- per arm: `<ARM>/{config.json, arm.json, spec, gate.json, gate_spec.json, spec.json, spec.txt, engine.log, server.out,
  power*.csv, rss.txt}`.

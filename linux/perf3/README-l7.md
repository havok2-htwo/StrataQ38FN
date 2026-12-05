# l7 window: STRATA_CHECKS_FREE_DEFER against production's l6

Written 2026-12-05, before any data of this window. The rules in "Pre-registration" are fixed before it runs; `l7_summary.py` carries them as constants. A rule change after the first data would have to be marked as an amendment. The window has not run. Every change made after the first version of this file, still before any data, is marked *amended before any data (2026-12-05)* and listed in "Amendments before any data" at the end of "Pre-registration".

## What is tested

- **Production** since 2026-12-05 13:32: config `T16-212q-v31-prod262r-vision-cpu-l6.json` (`production.json`), engine `Strata/engine/strata-212q50-l6-75c2f059` (sha256 c80bb794), env with `STRATA_GIVEBACK_MOVE=1`.
- **Candidate L7** (*amended before any data (2026-12-05)*: the rebuilt candidate replaces c48fb9eb / dcd59af0): `Strata/engine/strata-212q50-l7-b873f022`, sha256 `d6fe7648bfa63c195808c24148a3fe0d784b016631cc4f0303f082e41e6e7c98` = `Strata-212q50-l7/build/strata`. Branch `g3-212-q50-l7` in the worktree `Strata-212q50-l7` is production's l6 source 75c2f059 plus 5 commits: the l6i log commit 067269c0, c48fb9eb (the switch), 35c77705 (free_worker_test only), 66f66e3f and b873f022 (review fixes: `ck_defer` joins a pending `STRATA_CKPT_ASYNC` copy of the root and every stage part before the hand-off; `tier_read` drains the free queue only with the switch on and only on a RAM-admission shortfall). The window and the deploy refuse another sha256, a lineage that is not 5 commits on 067269c0 containing b873f022, and (deploy) a `build/strata` that is not this binary. The patches are in `linux/patches/v0.2.12-l7/`. The build options are the same as l6's.
- **What L7 does**:
  - It keeps the l6i log lines (`read cuts`, `give-back split`).
  - `STRATA_CHECKS_FREE_DEFER=1` (off by default): the main checkpoints a request drops and the pool does not keep are destroyed on a bounded background thread (`strata-free`, queue cap 64 checkpoints / 8 GiB). A full queue frees synchronously as before; RAM-floor decisions drain the queue first. The pool keeps exactly what it kept before.
  - New log lines:
    - `strata serve: checkpoint drop: where=<cold|giveback|other> main_before=N dropped=N pooled=N deferred=N sync_freed=N serve_ms=X zero_ms=Z queue=Q site=<...>` (both switch states);
    - `strata serve: checkpoint free drain: site=S items=N mib=M ms=X`;
    - `strata serve: checkpoint free queue full: site=S sync_freed=N queue=Q queue_mib=M`;
    - startup `strata batch: STRATA_CHECKS_FREE_DEFER=1 (a dropped checkpoint the pool does not keep is freed on a background thread; ...)`.
- **The target** (Codex-Astra #23676): a cold read (resume 0) right after a long conversation that left many main checkpoints. The engine drops all of them inside that read's prompt time. `r0`, where `prompt_ms` starts, is taken before the off_path drop and `session_zero`, so the engine's `read in X ms` includes the drop.

## Files

| file | role |
| --- | --- |
| `window-l7.sh` | A copy of `window-l6i.sh`, which is unchanged. All of its safety machinery is kept: restore timer, guard service, guardian, watchdog, time / power / conflict gates, the detached-start check, production health check and tier fingerprint. The names are `strata-window-l7`, `l7-restore.timer`, `l7-guard.service`, tier `/media/raid0/strata-kvspill-bench/l7` and results `linux/results/l7-window-<ts>/`. |
| `l6s_giveback_bench.py` | **Unchanged.** The gb workload (T2 turn / chain, full controls, the sibling cell). |
| `diag_bench.py` | **Unchanged.** The P-B message-cut workload `pb`. |
| `l7_cold_bench.py` | New: the L7 cell (below). It imports `l6s_giveback_bench.py` for its request, parser and log-tail helpers. |
| `l7_summary.py` | The rules below. It imports `l6i_summary.py` (unchanged), which imports `l6s_summary.py` (unchanged). |
| `deploy-l7.sh` | The deploy, derived from `deploy-l6i.sh`. See "Deploy". |

## Arms and workload

Every arm uses production.json's config, with log, port 8091 and its own tier dir changed, on the pinned server copy `Strata-143-win` @07322ee1 with production's server env. Each arm starts a fresh server.

| # | arm | binary | env change | role |
| --- | --- | --- | --- | --- |
| 1 | BASE | l6 (production) | none | timed reference |
| 2 | L7OFF | l7 | none (only the exe) | timed: the build, switch off |
| 3 | L7ON | l7 | `STRATA_CHECKS_FREE_DEFER=1` | timed: the switch |
| 4 | BASE2 | l6 | none | timed: drift band |
| 5 | L7ON2 | l7 | `STRATA_CHECKS_FREE_DEFER=1` | timed: the switch, reverse order |
| 6 | L7OFF2 | l7 | none | timed: the build, reverse order |
| 7 | VL7ON | l7 | `STRATA_CHECKS_FREE_DEFER=1`, `STRATA_STATE_HASH=1` | untimed: STATE_HASH |
| 8 | HBASE | l6 | `STRATA_STATE_HASH=1` | untimed: STATE_HASH reference |

All eight arms are mandatory, in this fixed order (Codex-Astra #23681 / #23682: the second ON / OFF pair runs in reverse order). A real run refuses another list or order.

- **Timed arms**, in order:
  1. The speed sanity: 3 cold reads of about 14k tokens.
  2. The gb bench, `--sizes 128000,32000 --reps 5 --full-reps 5 --sib-sizes 32000 --sib-reps 5` (as in l6i).
  3. The P-B workload, `pb --rs 12000 --ns 900 --reps 5 --users 2` (as in l6i).
  4. **The L7 cell**, `l7_cold_bench.py run --size 128000 --reps 5 --x-tokens 900 --tokens 8 --pause 1.5 --hold 0.8`:
     - setup: D = a synthetic 128K conversation (its own key), read cold. A 128K read leaves 12 main checkpoints (`--prompt-cache 12`, `--prompt-cache-every 8192`).
     - per rep r = 0..5 (r = 0 is the priming rep: identity only, never timed):
       - **A_r** = D + a new user turn r. The engine restores D from its parked image, and the checkpoints come back with it. A_r's prompt line reports the main checkpoints.
       - **X_r** = a never-seen cold read of about 900 tokens (resume 0): **'cold after many checkpoints'**. Its arrival parks A_r's conversation (the park line: capture, capture_ms, wait_ms). The l7 binary logs the `checkpoint drop: where=cold ...` line inside the read.
       - **Y_r** = another never-seen cold read of about 900 tokens, right after X_r: the control **'cold after <= 1 checkpoint'**. X_r is below `--conversation-cache-min-tokens` 1024 and is not parked.
     - Recorded per request: TTFT, reply sha256, the engine prompt line (read_ms, checkpoints), and in its window the drop / drain / queue full lines and the park lines.
     - A rep is **valid for the many cell** when A_r and X_r ran without error with text, A_r's prompt line reports >= 9 checkpoints, and X_r has **its own complete engine prompt line**: exactly one prompt line in its window whose prompt count equals the reply's `usage.prompt_tokens`, with reused 0 and 500-1500 read tokens (*amended before any data (2026-12-05)*, Codex-Astra #23698).
     - A rep is **valid for the control** when X_r and Y_r ran without error with text, X_r's prompt line reports <= 1 checkpoint, and Y_r has its own complete prompt line (as X_r's).
     - **Target cell attribution** (*amended before any data (2026-12-05)*, Codex-Astra #23698). On the l7 binary (L7OFF, L7ON, L7OFF2, L7ON2) each counted X_r also needs **exactly one** associated `checkpoint drop: where=cold ... site=offpath` line, logged between A_r's end and X_r's own prompt line, with main_before >= 9 and dropped >= 9. In the ON arms that line must also have deferred >= 1. Otherwise the rep is invalid for the many cell. If an ON arm has no valid rep, its pooled n drops and (gain) / (b-on) end INCONCLUSIVE. Each Y_r needs its own prompt line and exactly one such drop line (between X_r's end and Y_r's prompt line) with main_before <= 1, else the rep is invalid for the control. In BASE / BASE2, production's binary logs no drop line: there **A_r's checkpoint count is the only proxy** for 'many'. `l7_summary.py` re-judges every rep per arm (`l7_cold_bench.judge(rec, mode_of(arm))`), so the rule lives in one place.
     - Recorded per X rep (INFO): the associated drop line's deferred, pooled, sync_freed, serve_ms and zero_ms, and the park line's capture and wait_ms. The bench pauses 1.5 s (`--pause`) between A_r's end and X_r's send, so A_r's park capture has that long to finish. X_r's wait_ms here is therefore a lower bound: a production cold read can follow a long turn at once. Keep that in mind before transferring wait_ms (or the gain) to production.
- **Untimed arms (VL7ON, HBASE).** Only the gb bench, `--sizes 32000 --reps 1 --full-reps 2 --sib-reps 0`, with STATE_HASH on (as in l6i).
- **Early probe.** The first arm runs the gb bench's `--probe` (as in l6i).
- **BASE gate** (`l7_summary.py --base-gate`), right after BASE. The window stops and restores production (the INCONCLUSIVE path) unless:
  - the l6i gate holds: gb.json with an ok probe, MMQ 48 of 48, every planned size with >= 1 valid turn / chain give-back and own-checkpoint full, a counted sibling rep, a valid P-B request;
  - ck.json has **all** `CK_REPS` (5) counted reps run and valid for **both** the many cell and the control: A reports >= 9 checkpoints, X / Y their own cold 500-1500-token prompt lines (*amended before any data (2026-12-05)*; it was ">= 1 valid rep each"; as l6s's sibling gate);
  - BASE logs 0 l6i and 0 l7 lines.

## Time

`WINDOW_S` is 5400 s, the 90-minute outage cap including the restore, counted from just before production's stop. `RESERVE` is 900 s:

- no step starts after 75 min (the abort point);
- `l7-restore.timer` fires at 85 min, 600 s after the abort point. The normal restore path takes at most about 300 s (as in l6i).

The plan must hold two limits, and a real run refuses either one: at most `PLAN_MAX_PCT` 80 % of `WINDOW_S`, and the last arm planned to end at least `PLAN_SPARE_MIN` 120 s before the abort point.

- Arm overheads (as in l6i): boot 130 s, end 40 s, speed 15 s, plus 5 s.
- The gb, pb and ck estimates are the benches' own `--estimate`: 433, 34 and 96 s; untimed gb 62 s.
- **Planning scale `PLAN_SCALE` 72 %.** The plan applies 72 % to the benches' estimates. In the l6, l6s and l6i windows BASE's real gb (+ pb) time was 72.1 %, 67.3 % and 68.5 % of the estimate. 72 % is the slowest of the three. Unscaled, the eight arms do not fit 90 minutes (4992 s of arms against a 4380-s budget). After BASE, `rescale_after_base` re-derives the scale from BASE's real gb + pb + ck time, with the **floor `PLAN_SCALE` (72 %)** (*amended before any data (2026-12-05)*, Gemini-Neon #23700: the floor was 80 %, above the plan's own scale, so a BASE as fast as planned would have skipped later arms; the self-test pins BASE at 60 / 79 / 400 % of the estimate to x72 / x79 / x200). A later arm that no longer fits is skipped (INCONCLUSIVE); the abort point and the restore timer do not move.

**Plan (dry run, 2026-12-05 15:27, after the amendments; unchanged from 15:09).**

| item | seconds |
| --- | --- |
| each timed arm (BASE, L7OFF, L7ON, BASE2, L7ON2, L7OFF2): 190 overhead + 72 % of (433 + 34 + 96) | 595 |
| each untimed arm (VL7ON, HBASE): 175 overhead + 72 % of 62 | 219 |
| arms total | 4008 |
| plus production stop / restart | 240 |
| plan | 4248 (70.8 min) |

- The plan is **79 %** of the cap (limit 80 %).
- All arms end about 4128 s after T0, against the 4500-s abort point: **372 s spare** (limit 120 s).
- At 80 % (the old rescale floor) the same plan would have 92 s spare and 84 %. The self-test pins both numbers. With the floor at `PLAN_SCALE` (*amended before any data (2026-12-05)*) a BASE at or below the planned 72 % leaves the plan as above: <= 80 % and >= 120 s spare.
- Expected real outage, from the l6i window (timed arm 451 s, untimed 162 s; the L7 cell about 75 s real): about 6 × 530 + 2 × 165 + 200 ≈ 62 min.

## Pre-registration (2026-12-05, before any data of this window)

Keys and classes come from each arm's gb.json / pb.json / ck.json `args`, so planned but unreached keys count as missing. "Pooled" means the values of both arms of a group taken together: BASE = {BASE, BASE2}, OFF = {L7OFF, L7OFF2}, ON = {L7ON, L7ON2}.

- **(c) identity, six timed arms.**
  - Keys: T2 turn / chain replies (size, class, rep, the priming rep included); sibling A2 / A3 (size, rep); P-B requests (R, N, rep); the L7 cell (setup D; A_r, X_r and Y_r for every rep, the priming rep included).
  - Reply sha256 (reasoning + content) must be equal in BASE, L7OFF, L7ON, BASE2, L7ON2 and L7OFF2. Any difference → **FAIL**.
  - A planned key missing in any of the six, or no keys → **INCONCLUSIVE**.
- **(c) hash VL7ON vs HBASE.** The l6i window's rule, unchanged: STATE_HASH, every field but `mtp`, `ple_prev` included, each line picked by the bench's bounded picker (|L − (prompt + completion − 1)| ≤ 2), and the reply sha256 of the same keys (T2 turn / chain, full A). A difference, or a value in one arm only while the setup was valid there → **FAIL**; unreached, missing in both, a field missing, a setup race, or no pair → **INCONCLUSIVE**.
- **(drift).** Per class, p50 BASE vs p50 BASE2 within 10 % (max / min − 1 ≤ 0.10), compared exactly: 10 × max ≤ 11 × min on the decimal values, so no float rounding decides (*amended before any data (2026-12-05)*, Codex-Astra #23699; the self-test pins 100 vs 110 and 302.0 vs 332.2 as within, 100 vs 110.01 and 302.0 vs 332.3 as drift). Else that class's (b''), (b-on) and (gain) are **INCONCLUSIVE**, and the drift line is INCONCLUSIVE.
- **(b'') no regression of the build** (switch off). Per class: p50(OFF pooled) ≤ p50(BASE pooled) × 1.05 + 10 ms, else **FAIL**. Pooled n < 10 in OFF or BASE → **INCONCLUSIVE**.
  - (*amended before any data (2026-12-05)*) On the full give-back class, (b'') with fresh starts in reversed order **re-tests the l6i log lines**: L7OFF carries exactly the l6i lines (`give-back split`, `read cuts`) that FAILed (b') in the l6i window (full 128K give-back 276.5 vs 243.0 / 250.3 ms). An OFF-vs-BASE FAIL there is therefore attributable to the l6i lines, or to start drift as far as the drift control (BASE vs BASE2) shows it; it says nothing about the switch, which (b-on) judges against OFF and against BASE.
- **(b-on) the switch.** Per class: p50(ON pooled) ≤ p50(OFF pooled) × 1.05 + 10 ms **and** p50(ON pooled) ≤ p50(BASE pooled) × 1.05 + 10 ms (Codex: ON against production in the real path), else **FAIL**. Pooled n < 10 in ON, OFF or BASE → **INCONCLUSIVE**.
- **Classes** of (drift), (b'') and (b-on):
  - T2 turn / chain prompt_ms and TTFT, per size (128K, 32K);
  - the full give-back "in X ms" over own-checkpoint fulls, per size;
  - sibling A2 / A3 TTFT and prompt_ms, 32K, counted reps;
  - P-B 12K N900 prompt_ms and TTFT;
  - the L7 cell: 'cold after many checkpoints' X read_ms (X's own engine prompt line) and TTFT; the control 'cold after <= 1 checkpoint' Y read_ms and TTFT (valid, non-prime reps, valid as amended above).
- **INFO: the scored fulls' split** (*amended before any data (2026-12-05)*, Gemini-Neon #23700 / Codex-Astra #23701). Per timed arm and size (128K, 32K): the p50 of copy_ms, lane_ms, discard_ms and rest_ms over **exactly the scored full reps**. Each scored full (`gb.json` sizes[size].full[rep].gb) is matched to its own give-back line in the log (in log order: slot, tokens, total ± 0.05 ms and copy_ms), and that line's split line is taken. Split lines are never selected by a token range. BASE arms (production's binary) have no split line: only copy_ms from the give-back line.
- **(gain)**, primary: 'cold after many checkpoints' X read_ms p50: ON pooled ≤ OFF pooled − 50 ms → **PASS**, else **INCONCLUSIVE** (no gain shown). Pooled n < 10 in ON or OFF, or the class's drift → **INCONCLUSIVE**.
  - INFO: TTFT p50 ON / OFF / BASE; per arm the X drop lines' main_before, pooled, deferred, sync_freed, serve_ms and zero_ms p50; the park lines' capture kind, wait_ms and capture_ms p50; A_r's checkpoint counts; the same for the control. Per X rep (*amended before any data (2026-12-05)*): deferred / pooled / sync_freed / serve_ms / zero_ms of its associated drop line and its park line's (capture, wait_ms); for BASE / BASE2 the statement that A_r's checkpoint count is the only proxy; one INFO on the 1.5-s pause before X_r (above).
  - The control cell must not regress: its (b-on) rule above.
- **(log).**
  - **L7ON / L7ON2**: the `STRATA_CHECKS_FREE_DEFER=1 (...)` startup line present and >= 1 `checkpoint drop` line with deferred >= 1, else **FAIL**.
  - **VL7ON**: the startup line present, else **FAIL** (deferred >= 1: INFO).
  - **L7OFF / L7OFF2**: no startup line; >= 1 drop line (printed in both switch states); every drop line deferred=0; no drain / queue full line. Else **FAIL**.
  - Every l7 arm: every drop / drain / queue full line parses, else **FAIL**. Drain lines: INFO.
  - **'No queue full'** (*amended before any data (2026-12-05)*, Codex-Astra #23696; it was INFO): any valid `checkpoint free queue full` line in **L7ON, L7ON2 or VL7ON** → **FAIL**.
  - Every l7 arm: the l6i lines as the l6i window judged them (`l6i_summary.log_rule`: every split / read cuts line parses, parts consistent, every give-back line followed by its split line, >= 1 of each while give-back / prompt lines exist), else **FAIL**.
  - **The l6i telemetry proof is required** (*amended before any data (2026-12-05)*, Codex-Astra #23696; it was INFO): at least one of L7ON / L7ON2 must hold >= 1 complete P-B 12K N900 `read cuts` line with a 'message' cut (ck=ok) between two batched parts and n = the request's prompt tokens, as the l6i window required of L6I. Else **INCONCLUSIVE**. The other l7 arms: INFO.
  - **BASE / BASE2 / HBASE**: 0 split, read cuts, drop, drain, queue full and startup lines, else **FAIL**.
  - Every arm: `GB_RE` matches every `gave back ... tokens of this conversation` line, else **FAIL**.
- **(global)**, per arm.
  - Each of the following must hold, else **INCONCLUSIVE**: MMQ in place 48 of 48; the `STRATA_SLOT_GIVEBACK_DIRECT=1 (...)` and `STRATA_GIVEBACK_MOVE=1 (...)` startup lines; one power.limit per arm and one across arms; no engine restart line; timed arms: speed within 15 % of BASE; a planned arm has gb.json, and a timed arm also pb.json and ck.json.
  - `CUDA error` / `restoring slot N failed` lines: in an l7 arm → **FAIL**; in BASE / BASE2 / HBASE → **INCONCLUSIVE**.
- **Verdict.** `==> decide L7 (l7, STRATA_CHECKS_FREE_DEFER): PASS / FAIL / INCONCLUSIVE`. FAIL if any rule FAILs; else INCONCLUSIVE if any rule is INCONCLUSIVE; else PASS. PASS needs every rule to pass, the gain included.

### Amendments before any data (2026-12-05)

Made after the first version of this file and before any data of this window (the window has not run). Sources: AITalk thread 12 (#23696, #23698, #23699, #23700, #23701) and reviews.

1. **Binary.** The candidate is `strata-212q50-l7-b873f022` (sha256 d6fe7648...e6e7c98 = `Strata-212q50-l7/build/strata`; 75c2f059..b873f022 = 5 commits, on 067269c0, containing b873f022), not c48fb9eb / dcd59af0. Window, deploy, summary and self-tests follow.
2. **'No queue full' is a gate** (Codex-Astra #23696): a valid queue full line in L7ON / L7ON2 / VL7ON → FAIL (was INFO). **The l6i telemetry proof is required** in at least one ON arm (was INFO) → else INCONCLUSIVE.
3. **Target cell attribution** (Codex-Astra #23698): own prompt line per X / Y; exactly one associated where=cold site=offpath drop line per X (main_before / dropped >= 9; ON: deferred >= 1) and per Y (main_before <= 1); BASE: A's checkpoint count is the proxy; per X rep INFO incl. the park line; the 1.5-s pause INFO.
4. **(drift) exact compare** (Codex-Astra #23699): 10 × max ≤ 11 × min on decimal values; 100 vs 110 is within.
5. **Split INFO for exactly the scored fulls** (Gemini-Neon #23700 / Codex-Astra #23701): matched through each full's own give-back line; BASE: copy_ms only.
6. **Rescale floor = PLAN_SCALE (72 %)** (Gemini-Neon #23700), not 80 %; plan ≤ 80 % and spare ≥ 120 s kept.
7. **BASE gate: all `CK_REPS` counted reps valid** for both the many cell and the control (was ≥ 1 each), else stop after BASE (INCONCLUSIVE path), as l6s's sibling gate.
8. **(b'') on the full give-back re-tests the l6i lines** (text only; the rule is unchanged).
9. **Deploy log gate** (Codex-Astra #23701): sum(deferred), sum(sync_freed) and the queue full count reported separately (INFO; queue full WARNs), not a combined line count.

### Known limits (written before the data)

- **Pooled p50s.** Each group pools 2 × 5 values. When one arm of a pair is slower, the pooled p50 lands between the two arms (self-test: one OFF arm +20 % alone already fails (b'') on T2 32K chain).
- **Drift.** The l6i window FAILed (b') on the full 128K give-back (L6I 276.5 vs BASE 243.0 / BASE2 250.3 ms), while L6I's unchanged copy_ms was also higher. Start-to-start drift was suspected, not proven. The reverse-order pair and the pooled groups are this window's answer to it; a class whose BASE / BASE2 differ by more than 10 % is not judged.
- **The full give-back class re-tests the l6i lines.** See (b''): an OFF-vs-BASE FAIL on the full give-back is the l6i window's open question again, not a property of STRATA_CHECKS_FREE_DEFER.
- **The 1.5-s pause before X_r** lets A_r's park capture finish; X_r's park wait_ms is a lower bound for production (see the cell rules).
- **Gain size.** Whether 12 dropped checkpoints cost >= 50 ms on the serve thread is not known before the data. The pool keeps some of them (`pooled`), so `deferred` may be smaller than `dropped`. A gain below 50 ms ends INCONCLUSIVE, not FAIL.
- **One synthetic long conversation.** The L7 cell's turns restore one 128K chat from the RAM cache. RAM-floor drains are rarely exercised here; the drain path is covered by the engine's free_worker_test, not by this window.
- **(log) on L7ON needs deferred >= 1.** If the pool kept every dropped checkpoint in both ON arms, (log) FAILs; that would mean the switch did nothing in this workload.

## Commands

**Process-name hazard.** Other windows and deploys refuse while any process has a `window-<x>.sh` / `deploy-<x>.sh` name in its command line. So the l7 window runs through a **neutral symlink**, and a real run refuses when its own command line carries such a name (`WINDOW_NAME_OK=1` overrides). Never spell the window script's name in a shell command around a window start. Read the journal in a separate call.

```
# once: the neutral symlink (the string is split so that no command line carries the script's name)
python3 -c 'import os; d="/run/user/1000/strata-l7"; os.makedirs(d, exist_ok=True); os.path.lexists(d + "/l7-go.sh") or os.symlink("/media/raid0/StrataQ38FN/linux/perf3/win" + "dow-l7.sh", d + "/l7-go.sh")'

# dry run (checks, configs, plan, every self-test; no GPU, no request to 8090 / 8091, no unit armed, no post)
EARLIEST_START=09:00 LATEST_END=22:30 /run/user/1000/strata-l7/l7-go.sh --dry-run

# real run (needs the owner's GPU-window approval; coordinate with the docs/bench session first; the conflict check waits up to
# 30 min for any strata-window* / *-restore / *-guard / strata-diagchain / strata-deploy* unit and any window- / deploy- process)
systemctl --user reset-failed strata-window-l7 2>/dev/null
systemd-run --user --unit=strata-window-l7 --collect -p KillMode=mixed -p TimeoutStopSec=1200 \
  -p Environment=PATH=/usr/local/cuda-13.0/bin:/usr/local/bin:/usr/bin:/bin \
  --setenv=EARLIEST_START=09:00 --setenv=LATEST_END=22:30 /run/user/1000/strata-l7/l7-go.sh
# in a separate call:
journalctl --user -fu strata-window-l7
```

- **Time gate.** With `LATEST_END=22:30` the latest start is 21:00 (90-minute cap); the night cut 23:00 holds always.
- **Another window.** A w200k window (`strata-window-w200k`, queued by `strata-w200k-chain`) is handled by the existing conflict machinery: this window waits up to `CONFLICT_WAIT_S` (30 min) for any `strata-window*` / `*-restore*` / `*-guard*` / `strata-deploy*` unit and refuses after that. The chain waits while `strata-window-l7` is active. The dry-run self-test stubs a running `strata-window-w200k` and `w200k-restore.timer` and checks that both are reported.
- **Symlink location.** `/run/user/1000` is a tmpfs: after a reboot, make the symlink again.

Results go to `linux/results/l7-window-<ts>/`:
- `summary.md` and `window.log`;
- per arm `config.json`, `arm.json`, `gate.json`, `speed.json`, `gb.json`, `pb.json`, `ck.json`, `engine.log`, `server.out`, `power.csv`, `power-load.csv`, `marks.txt`.

## Deploy (`deploy-l7.sh`, after a PASS)

**Base and target.**
- The base and the rollback are the l6 config and exe.
- The target `T16-212q-v31-prod262r-vision-cpu-l7.json` is the l6 config with `exe` set to the l7 binary and env `STRATA_CHECKS_FREE_DEFER=1`, nothing else. The dry run asserts the diff (`env,exe / STRATA_CHECKS_FREE_DEFER=1`).
- The target is checked against `REF_WIN/L7ON/config.json`; it may differ only in port, log and `STRATA_CONV_TIER_DIR`. The dry run checks that the l6 arm's config and a switch-off reference are refused.
- Rollback goes to the l6 config and is confirmed by a fresh `engine started:` line with the l6 exe after the rollback's log offset.

**REF_WIN** must hold exactly one `==> decide L7` line, and it must be `==> decide L7 (l7, STRATA_CHECKS_FREE_DEFER): PASS`.

**Gates** (a FAIL rolls back):
1. Health within 360 s.
2. The boot gate (deploy-perf3's).
3. MMQ 48 of 48.
4. The engine started with the l7 exe.
5. The `STRATA_GIVEBACK_MOVE=1 (...)`, `STRATA_SLOT_GIVEBACK_DIRECT=1 (...)` and `STRATA_CHECKS_FREE_DEFER=1 (...)` startup lines, each counted with `grep -c` to the end of the log after the start offset.
6. `v31_smoke.py`.
7. The speed gate `speed_gate.py ... 3 --engine-log` ≥ 4500 tok/s.
8. The same instance after smoke / speed.
9. A 15-minute watch: MainPID, NRestarts, one engine start, health.
10. The final gate.
11. Before PASS: the same instance and a fresh health answer, with MainPID / NRestarts / engine starts checked again after the health retries.

**Log gate (INFO only, never a rollback).** It runs after smoke + speed and after the watch. It passes the new log segment through `l7_summary.py --scan --on` and reports each count on its own (*amended before any data (2026-12-05)*, Codex-Astra #23701; it was one combined line count): the drop lines with **sum(deferred)** and **sum(sync_freed)** (from the scan's `l7 sums`), the **queue full** line count, drain, give-back split and read cuts. The closing hub post carries the same separate numbers.
- WARN: a line that does not parse (the scan's `bad lines: split N read cuts M l7 K`), a give-back line `GB_RE` misses, any `checkpoint free queue full` line, or a scan without `l7 sums`.
- INFO: everything else, also zero lines of any kind in a short live watch.

**Build check.** A real deploy refuses when `Strata-212q50-l7/build/strata` is not the measured exe; the dry run reports it and continues. (*amended before any data (2026-12-05)*: the measured exe is now b873f022 = `build/strata`, full sha256 d6fe7648...e6e7c98; the dry run reports `build: .../build/strata = strata-212q50-l7-b873f022`.)

```
linux/perf3/deploy-l7.sh --dry-run                                     # read-only checks + self-tests + plan
REF_WIN=linux/results/l7-window-<ts> linux/perf3/deploy-l7.sh --detach   # needs "deploy ja"
linux/perf3/deploy-l7.sh --rollback --detach
```

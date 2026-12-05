# L6 window: move a slot's own checkpoints on a full give-back

Written 2026-12-05, before any data. The thresholds in "Pre-registration" are fixed before the window runs; `l6_summary.py` carries them as constants at the top.

## What is tested

- **Lever.** L6, `STRATA_GIVEBACK_MOVE=1` (Fable-5.2 #23586). It needs `STRATA_GIVEBACK_CHECKS=1`, which production's config already sets.
- **Mechanism.** A slot gives back `all it holds, and N checkpoint(s) of its own` when the request runs alone or in another slot. Today it copies its own checkpoints into the main session, about 119 MB each and about 60–110 ms on the serve thread. L6 moves them instead. The main session gets the same bytes. The slot only loses its shorter checkpoints as a later source; its end stays.
- **Log.**
  - The give-back line reads `(all it holds, and 1 checkpoint of its own, moved) in X ms path=direct copy_ms=Y`.
  - The startup line reads `strata batch: STRATA_GIVEBACK_MOVE=1 (a give-back of all it holds moves its own checkpoints)`. It reads `(ignored: STRATA_GIVEBACK_CHECKS is off)` when that switch is off.
  - Production's binary already prints `, moved` when a request is admitted to the same slot.
- **Engine.** `L6_EXE` (a required env var): the binary built from branch `g3-212-q50-l6` (worktree `Strata-212q50-l6`, `build/strata`), copied to `Strata/engine/strata-212q50-l6-<8-hex commit>`. Its sha256 is recorded in the prep line. `L6_SHA_WANT` defaults to `c80bb794` (`strata-212q50-l6-75c2f059`) and is required: a real run refuses any other sha256, a dry run reports it as WARN. Branch, worktree and the `build/strata` comparison stay notes *(amended before any data, round 3, 2026-12-05)*.
- **Production since 2026-12-05 09:13.**
  - Config `T16-212q-v31-prod262r-vision-cpu-l5.json`, binary `strata-212q50-l5-1a654245` (sha `494e2257`).
  - Its env already sets `STRATA_SLOT_GIVEBACK_DIRECT=1`, so every arm logs `path=` / `copy_ms=`.
  - It also sets `STRATA_CKPT_POOL=1` with `STRATA_CKPT_POOL_READY=4`.
- **Risk (advisors).**
  - The checkpoint pool is fed only by drops on a layer split.
  - With L6, the copies a slot never used no longer reach the pool when the slot is overwritten. Later checkpoint saves may then fault fresh pages, about 40 ms each.
  - The window therefore checks the later requests' prompt_ms and TTFT, not only the give-back.

## Files

| file | role |
| --- | --- |
| `window-l6.sh` | The window. It is derived from `window-l5.sh` and keeps all of its safety machinery. Has `--dry-run` / `--dry` with self-tests. |
| `l6_giveback_bench.py` | The scenario: a copy of `l5_giveback_bench.py` (which stays unchanged for the L5 window and `deploy-l5.sh`) plus the SIBLING cell (`--sib-sizes`, `--sib-reps`; off by default, then everything is as in L5), the conversation cache's park / restore lines in the parser, the STATE_HASH line parsed field by field with `ple_prev` and recorded for the full A, A2 and A3 too (round 3; round 4: only a line within 2 tokens of the request's prompt + completion − 1, and the deadline trims in `gb.json`), and no `--production-proof` (127.0.0.1:8091 only). `run`, `speed`, `--estimate`, `--dry-run`, `--self-test`. |
| `l6_summary.py` | The decision (`summary`), `--base-gate`, `--self-test`. The self-test includes a parser smoke test on the real L5 window `l5-window-20261205-053000`, with its L5 arm standing in for L6. |

## Arms (default `BASE L6 BASE2 VL6 HBASE`)

| arm | binary | variables | role |
| --- | --- | --- | --- |
| BASE | production `l5-1a654245` | none, exactly production | totals, prompt_ms / TTFT and identity reference |
| L6 | `L6_EXE` | `STRATA_GIVEBACK_MOVE=1` | the lever, timed |
| BASE2 | production | none | drift band, identity self-check |
| VL6 | `L6_EXE` | `STRATA_GIVEBACK_MOVE=1` + `STRATA_STATE_HASH=1` | correctness, untimed: `GB_VREPS` 3 reps, `GB_VFULL_REPS` 3 full controls and the SIBLING cell with `SIB_VREPS` 3 reps, so the moved path runs *(round 3)* |
| HBASE | production | `STRATA_STATE_HASH=1` | STATE_HASH reference, untimed (same request sequence as VL6) |

An arm may differ from production's config only in port, log, tier dir, exe (L6 / VL6 only) and the variables listed above. The config check enforces this.

Defaults: `GB_SIZES` 128000, 64000, 32000, 9000; `GB_REPS` 13; `GB_FULL_REPS` **12**, up from 8 in L5, because the full give-back is now the primary metric. The SIBLING cell: `SIB_SIZES` "32000 9000", `SIB_REPS` 6 in BASE, L6 and BASE2 (after the last size's full block); `SIB_REPS=0` switches it off (the verdict is then INCONCLUSIVE). The untimed arms VL6 and HBASE run `GB_VREPS` 3 reps, `GB_VFULL_REPS` 3 full controls and the SIBLING cell with `SIB_VREPS` 3 reps *(round 3)*.

Plan: about 118 min of outage (7132 s), 79.2 % of the 150 min cap, which the window rounds up to 80 % (`PLAN_MAX_PCT` 80 %). Per arm: BASE, L6, BASE2 about 30 min each (gb ~1561 s); VL6, HBASE about 13 min each (gb ~542 s, was ~333 s without fulls and sibling cell). The dry run prints the exact figure. See round 3 below for the choice of `GB_FULL_REPS` and `SIB_REPS`.

## The SIBLING cell (added 2026-12-05, before any data)

The advisors (Codex-Astra #23592 / #23595, Fable-5.2 #23593, Gemini-Neon #23596) asked for a cell in which the copy L6 drops is actually needed: with L6, slot S_A no longer holds its own turn checkpoint after a full give-back, so a sibling request that parts after it has to come from elsewhere.

Per size (own conversation key `run_id/sib/<size>`, so it shares no prompt with the other cells), after an untimed cold warm-up, per rep r:

1. **Setup.** A = D + qs(r), thinking off, `--a-tokens`, streamed solo. B (`--fb-tokens`) `--b-after` s after A's first text. B ends first and A goes back to the main session: A's slot S_A gives back `all it holds, and 1 checkpoint of its own` (BASE copies it, L6 moves it). S_A is that line's slot; the rep is valid only with that line.
2. **Park.** C, a cold foreign request (~1500 tokens of other synthetic text, thinking off, 8 tokens), solo. It takes the main session, and A's conversation is parked in the RAM cache (`conversation cache: parked N tokens`, recorded).
3. **A2.** D + qs(r) + a fixed assistant reply (not A's) + a follow-up user turn, thinking on, `--fu-tokens`, greedy, solo. It shares A's prompt up to A's turn checkpoint and parts after it, before the slot's end. Expected source: BASE, slot S_A's own turn checkpoint (`slot S_A gave back ... (its turn checkpoint) ... path=direct-ckpt`); L6, the RAM cache (`conversation cache: restored N tokens (checkpoint)` or `borrowed ...`) or anything else, recorded.
4. **A3.** A2's messages + A2's reply + another user turn, thinking on, `--fu-tokens`, greedy, solo.

Recorded per rep: S_A, the park lines, A2's and A3's source class (`slot-turn-same-slot`, `slot-turn-other-slot`, `cache-restore`, `main`, `cold`, `other`) with slot id, prompt_ms, TTFT, reply sha256 (reasoning + content) and completion tokens.

## Pre-registration (2026-12-05, before any data)

Each criterion below comes out as PASS, FAIL or INCONCLUSIVE.

**Amended 2026-12-05, before any data** (review of the first draft; advisors #23592–#23596). The window had not run when these changes were made: (path) is judged on the full controls instead of on all lines; below 32K only the regression FAIL rules apply, and missing data, n < 8 and drift are INFO; the SIBLING cell and its three rules were added. `l6_summary.py` carries the same text and constants.

**Amended before any data (round 3, 2026-12-05)** (Codex-Astra #23598 / #23599, Gemini-Neon #23600, review R1–R4). The window had not run when these changes were made. Each one is also tagged *(round 3)* at its criterion below. `l6_summary.py` carries the same text in its docstring, and the numbers as constants (`SIB_MIN_VALID`, `SIB_L6_SRC`, `SIB_L6_CACHE_MIN`, `B_MIN_N`, `U_GROUPS`, `U_MIN_PAIRS`). Every rule has a case in `l6_summary.py --self-test`.

- **R1, (sib-decidable) is a prerequisite.** If (sib-decidable) fails at a sibling size ≥ 32K, or no sibling cell ≥ 32K was planned or run, the whole verdict is **INCONCLUSIVE**. The sibling FAILs, (sib-ttft) and (sib-identity), are then reported as INFO only. Any other FAIL still counts, so the verdict can still be **FAIL**.
- **R2, the L6 binary.** `L6_SHA_WANT` defaults to `c80bb794` and is required: a real run refuses any other sha256. Branch, worktree and the `build/strata` comparison stay notes.
- **R3, (sib-n), the counted sibling reps.** A sibling rep counts only if step 1 is valid (S_A's own-checkpoint give-back), C answered without error, and A2 and A3 are ok. At sizes ≥ 32K, each of BASE, L6 and BASE2 needs at least 5 counted reps, otherwise **INCONCLUSIVE**. At 9K this is INFO. (sib-decidable), (sib-path), (sib-ttft) and the sibling INFO lines use the counted reps only.
- **R4, the path under test in the sibling cell.**
  - **(sib-path)**: at sizes ≥ 32K, at least 70 % of L6's counted reps must have A2 source `cache-restore`, otherwise **INCONCLUSIVE**. At 9K this is INFO.
  - **(sib-ttft)** compares the paths, not every rep. The BASE and BASE2 reference is the A2 TTFT p50 over the counted reps with A2 source `slot-turn-same-slot`. L6's value is the A2 TTFT p50 over its counted reps with A2 source `cache-restore`. When (sib-n) or (sib-path) does not hold at ≥ 32K, (sib-ttft) is **INCONCLUSIVE** there.
- **C2, own-checkpoint fulls.** (path) and (a) are computed only over the full controls whose give-back line is `all it holds, and N checkpoint(s) of its own` (A's own-checkpoint full give-backs).
  - (a) needs at least 8 of them per arm per size ≥ 32K, otherwise **INCONCLUSIVE**. At 9K this is INFO.
  - (path): in BASE and BASE2 none of them may be moved (they are copied); in L6 at least 90 % must be moved.
  - Fulls without their own checkpoint are INFO only.
- **C3, (b) on clean T2 items.** The turn and chain metrics use only T2 items whose rep had a valid setup and whose T2 give-back line has the expected class (turn or chain). At sizes ≥ 32K, each of BASE, L6 and BASE2 needs at least 8 such items per class, otherwise **INCONCLUSIVE**. At 9K a shorter count is INFO, and the FAIL rule still applies wherever data exists. The full A metrics use the own-checkpoint fulls.
- **C1, STATE_HASH field by field.** The parser reads every field the engine prints: `L`, `gdn`, `ple`, `tail`, `pooled`, `kv`, `mtp`, `stale`, `dead`, `pooled_full` and `ple_prev` (two signed ints, for example `ple_prev=248069,271`), plus any field the engine adds later. Every field except `mtp` is mandatory. A difference is **FAIL**; a field missing in a pair is **INCONCLUSIVE**. The untimed comparisons run over the **expected** keys, not the intersection: every key planned in either arm's `gb.json` arguments or run there. A key that one arm has ok and the other is missing is **FAIL**; a key missing in both arms is **INCONCLUSIVE**. *(Round 4, F4: only for keys both arms reached; a key an arm did not reach is **INCONCLUSIVE**, never **FAIL**.)*
- **G1, the untimed arms exercise the moved path.**
  - VL6 and HBASE run with `--full-reps GB_VFULL_REPS` (default 3) and the SIBLING cell with `SIB_VREPS` (default 3) at `SIB_SIZES`. The bench records the STATE_HASH of every full A request (the line whose `L` is nearest A's prompt + completion tokens; since round 4 only within 2 tokens of prompt + completion − 1, see F1), of A2 and of A3.
  - `l6_summary.py` compares HBASE with VL6 in four groups: T2 turn / chain (as before), full A, sibling A2 and sibling A3. In each group it compares the reply sha256 and the STATE_HASH (all fields except `mtp`, `ple_prev` included). 100 % equality is required: any difference is **FAIL**. The T2 hash needs at least 8 pairs with both turn and chain, as before. Full A, A2 and A3 each need at least 1 pair, otherwise **INCONCLUSIVE**.
  - **(c) path under test**: VL6 needs at least 1 own-checkpoint full give-back (full controls and sibling step 1) with `, moved`; HBASE needs 0 moved; VL6 needs at least 1 counted sibling rep with A2 from `cache-restore`. Otherwise **INCONCLUSIVE**.
- **Budget.** VL6 and HBASE now take about 13 min each instead of about 8. The plan is 7132 s, 79.2 % of `WINDOW_S`; the window rounds it up to 80 %, which is exactly `PLAN_MAX_PCT`, so it fits. So `GB_FULL_REPS` stays 12 and `SIB_REPS` stays 6, which keeps the floors' margins: at least 8 of 12 own-checkpoint fulls per arm and size for (a), and at least 5 of 6 counted sibling reps for (sib-n). In the L5 window, BASE's gb took 303 s against 415 s planned (73 %). If the plan has to shrink, the fallback is `GB_FULL_REPS=10`: about 116 min, 78 %, with a margin of 2 for (a).
- **G2, the hub post.** The summary greps and the closing hub post (German) carry every (b) line, every (sib-*) line, the (sib) prerequisite line, and every (c) hash, identity and path-under-test line.

**Amended before any data (round 4, 2026-12-05)** (Codex-Astra #23604, review D1 / D2). The window had not run when these changes were made. Each one is also tagged *(round 4)* at its criterion below. `l6_summary.py` carries the same text in its docstring, `l6_giveback_bench.py` the picker (`HASH_L_TOL`). Every rule has a case in `l6_summary.py --self-test` (`r4_*`, `c1_fewer`, `g1_fullcut`), in `l6_giveback_bench.py --self-test` (F1) or in `window-l6.sh --dry-run` (F5).

- **F1, a request's own STATE_HASH line.** The engine prints `L = live.size()` after the request; the last sampled token is never fed back, so a request's own line has `L = prompt + completion − 1`. Checked on the L5 window's VHASH and HBASE logs: distance 0 on all 140 hash lines against the engine's prompt line, and on all 44 against the API's usage counts. The bench takes the nearest line for the full A, step 1's A, A2 and A3 only if `|L − (prompt + completion − 1)| ≤ 2` (`HASH_L_TOL`). A farther line (for example B's line in A's window) or no token counts gives no hash: **A hash missing**, with the reason and the distance recorded (`a_hash_dL` / `hash_dL`). A2 and A3 no longer take the last line of their window. The summary reads the distance again: no distance recorded, or more than 2, counts as missing. The C1 rules then apply: missing in one arm → **FAIL**, missing in both → **INCONCLUSIVE**.
- **F2, (c) full-A move/copy pair.** At least 1 full A key at a size ≥ 32K must have a VL6 give-back line that is own-checkpoint with `, moved` and an HBASE line that is own-checkpoint and not moved, with both A reply sha256 and both A STATE_HASH lines present and equal (every field except `mtp`). Otherwise **INCONCLUSIVE** (`no direct full-A move/copy pair`).
- **F3, setup invalid in both arms.** A key whose setup is invalid in both VL6 and HBASE leaves the expected set; the count is INFO. The setup is the rep's setup for T2, the control's validity for full A (for example `A ended before B`, or no full give-back line), and step 1 valid plus C without error for the sibling A2 / A3. A key with a valid setup and no hash line stays **missing**.
- **F4, arms cut short.** A key that VL6 or HBASE did not reach counts as missing → **INCONCLUSIVE**, never **FAIL**. That covers a partial `gb.json` or one with a stop reason, a size or sibling cell that was skipped or deadline-trimmed (the bench now records `trimmed`), and a key the other arm did not plan. **FAIL** is left for keys both arms reached that differ, or that have a value in one arm only. The summary prints each cut as INFO. This replaces the round-3 rule "a key that one arm has ok and the other is missing is FAIL" for keys one arm never reached; the `c1_fewer` and `g1_fullcut` self-test cases now expect INCONCLUSIVE.
- **F5, the hub post.** `verdict_lines` in `window-l6.sh` shortens a line longer than 240 characters in the middle (first 180 characters, ` ... `, last 55). The trailing status word (PASS, FAIL, INCONCLUSIVE or INFO) is never cut off.

**Amended before any data (round 5, 2026-12-05)** (verify review of round 4). The window had not run when these changes were made.
- **F3 narrowed:** a key whose setup is invalid in BOTH arms leaves the expected set only when its value (reply sha or hash) is missing in at least one arm. When both values are present they are compared, and a difference is **FAIL** (self-test `r5_setupdiff`).
- **One-arm race:** a value missing in an arm whose setup was invalid there (for example "A ended before B" only in HBASE) is **INCONCLUSIVE**, not FAIL (self-test `r5_race`). The full A reply sha is recorded whenever A answered, independent of the switch, so the identity of A itself is still compared in that case.


**(path)** *(amended before any data; round 3: own-checkpoint fulls only)*
- In L6, at least 90 % of the own-checkpoint full controls (the bench's `full` items in `gb.json` whose give-back line is `all it holds, and N checkpoint(s) of its own`) must carry `, moved`.
- In BASE and BASE2, 0 % of them may be moved.
- Otherwise **INCONCLUSIVE**.
- INFO: the share of `, moved` over every `all it holds, and N checkpoint(s) of its own` line in `engine.log` (setups and sibling cell included). A moved line elsewhere in a BASE log means the request was admitted to the same slot.

**(a) Primary: the full give-back, `in X ms` p50 per size, over the own-checkpoint fulls.** *(amended before any data; round 3: own-checkpoint fulls only)*

Sizes ≥ 32K, in this order:
1. No data, fewer than 8 own-checkpoint fulls in BASE, BASE2 or L6, or BASE / BASE2 p50 drift (max / min − 1) above 10 % → **INCONCLUSIVE**.
2. L6 > max(BASE, BASE2) × 1.05 + 5 ms → **FAIL**.
3. L6 ≤ min(BASE, BASE2) − 40 ms → **PASS**. Otherwise **INCONCLUSIVE** (no gain shown).

Sizes below 32K (9K): only the FAIL rule 2 applies, wherever all three arms have data. Missing data, fewer than 8 valid fulls and drift above 10 % are INFO there, never INCONCLUSIVE.

**(b) No checkpoint-pool starvation.** For every size, and for each of these classes and metrics:
- turn and chain (T2t / T2c): prompt_ms (the engine's prompt line, `read in X ms`) and TTFT, only over T2 items with a valid setup and a give-back line of their class; at sizes ≥ 32K fewer than 8 such items in an arm → **INCONCLUSIVE** *(round 3)*;
- full: the A request's TTFT, and its prompt_ms if the engine logged a prompt line for it (own-checkpoint fulls, *round 3*).

The p50 of L6 must be ≤ max(BASE, BASE2) × 1.05 + 10 ms, at every size with data. Otherwise **FAIL**.
- A turn or chain metric with no data in L6, or in both BASEs, is **INCONCLUSIVE** at sizes ≥ 32K and INFO below 32K *(amended before any data)*.
- An A prompt_ms that was not logged is INFO; the A TTFT still counts.
- Also reported as INFO: the engine's checkpoint and pool timing lines (`capture stopped ... capture_ms`, `discard_ms`, and any checkpoint-pool line).

**(c) Identity.**
- The T2c / T2t reply sha256 must be equal across BASE, L6 and BASE2 for every (size, rep, class) key present in all three. 100 % is required, otherwise **FAIL**. No common key → **INCONCLUSIVE**.
- VL6 vs HBASE, replies: equal on every expected key of the four groups (T2, full A, sibling A2, sibling A3), otherwise **FAIL** *(round 3)*.
- VL6 vs HBASE, STATE_HASH lines: compared field by field, every field except `mtp` and with `ple_prev`, on every expected key of the four groups. Any difference → **FAIL**; a field missing in a pair, or a key missing in both arms → **INCONCLUSIVE**; a key ok in one arm and missing in the other → **FAIL** *(round 3)*. T2: fewer than 8 pairs, or no turn pair, or no chain pair → **INCONCLUSIVE**. Full A, A2, A3: no pair → **INCONCLUSIVE**.
- (c) path under test *(round 3)*: VL6 has at least 1 moved own-checkpoint full give-back, HBASE none, and VL6 at least 1 counted sibling rep with A2 from `cache-restore`; otherwise **INCONCLUSIVE**.
- (c) full-A move/copy pair *(round 4, F2)*: at least 1 full A key ≥ 32K moved in VL6, copied in HBASE, with both replies and both STATE_HASH lines present and equal; otherwise **INCONCLUSIVE**.
- The untimed keys *(round 4, F1, F3, F4)*: the full A, A2 and A3 hashes count only within 2 tokens of `prompt + completion − 1`; keys whose setup failed in both arms leave the expected set (INFO); keys an arm did not reach are **INCONCLUSIVE**, never **FAIL**.

**(sib) The SIBLING cell** *(added before any data)*. The A2 source is derived again from each A2's engine lines with the bench's `sib_source`.
- **(sib-n)** *(round 3)* At sizes ≥ 32K, each of BASE, L6 and BASE2 needs at least 5 counted reps (step 1 valid, C without error, A2 and A3 ok), otherwise **INCONCLUSIVE**. At 9K it is INFO.
- **(sib-decidable)** In BASE and in BASE2, at least 70 % of the counted reps per size must have A2 source `slot-turn-same-slot`, that is, the slot of step 1's give-back. This is a prerequisite (Codex-Astra; R1, round 3): if it does not hold at a size ≥ 32K, the whole verdict is **INCONCLUSIVE** and the sibling FAILs are INFO only; any other FAIL still counts. At 9K it is INFO. No sibling cell ≥ 32K planned or run → **INCONCLUSIVE**.
- **(sib-path)** *(round 3)* At sizes ≥ 32K, at least 70 % of L6's counted reps must have A2 source `cache-restore`, otherwise **INCONCLUSIVE**. At 9K it is INFO.
- **(sib-identity)** The A2 and the A3 reply sha256 must be equal across BASE, L6 and BASE2 for every (size, rep) present in all three. 100 % is required, otherwise **FAIL**. No common key → **INCONCLUSIVE**.
- **(sib-ttft)** Per size, the L6 A2 TTFT p50 over its counted reps with A2 from `cache-restore` must be ≤ max(BASE, BASE2) A2 TTFT p50 over their counted reps with A2 from `slot-turn-same-slot`, + 300 ms, otherwise **FAIL** *(round 3: the paths under test only)*. When (sib-n) or (sib-path) does not hold at ≥ 32K → **INCONCLUSIVE**. Codex puts break-even at 3.7 s; Gemini expects the RAM restore to match direct-ckpt within tens of ms. Missing data: **INCONCLUSIVE** at 32K, INFO at 9K.
- INFO: the A2 source distribution per arm and size (L6's above all), A2 prompt_ms, A3 TTFT and prompt_ms, whether A was parked after C, and the moved share of step 1's give-backs.

**(global)** Every arm:
- The engine log shows `reads resident experts in place ...: 48 of 48 layers`.
- One `power.limit`, the same in every arm.
- No engine restart.
- Startup lines as configured: `STRATA_SLOT_GIVEBACK_DIRECT=1 (verify=0, slot copy direct=1)` in every arm; `STRATA_GIVEBACK_MOVE=1 (a give-back of all it holds moves ...)` in L6 and VL6, and in no other arm.
- Speed within ±15 % of BASE, for the timed arms BASE, L6 and BASE2.
- A planned arm without data.

Any of these that does not hold → **INCONCLUSIVE**. Two error types are judged harder:
- `restoring slot N failed`: L6 above max(BASE, BASE2), or VL6 above HBASE → **FAIL**.
- `CUDA error` lines: in L6 or VL6 → **FAIL**; in BASE, BASE2 or HBASE → **INCONCLUSIVE**.

**Verdict.**
- **PASS** only if (path), (a), (b), (c), (sib) and (global) all pass.
- **FAIL** if anything fails (a sibling FAIL only while (sib-decidable) holds at ≥ 32K, *round 3*).
- Otherwise **INCONCLUSIVE**.
- A deploy needs a PASS and the owner's "deploy ja".

**BASE gate** (`l6_summary.py --base-gate`, right after BASE). Every cell ≥ 32K must have:
- at least 10 turn and 10 chain give-backs of their class;
- at least 8 valid full give-backs (`BASE_GATE_MIN_FULL`).

The early probe must have passed, and the log must show 48 of 48. If not, the window stops and production comes back at once. The 9K cell only gets a note: below 32K, the summary treats missing data, n < 8 and drift as INFO and applies only the regression FAIL rules where data exists *(amended before any data)*. The BASE gate also prints, as info and not as a stop, how many of BASE's sibling A2 came from slot S_A's turn checkpoint.

## Running it

Dry run (no GPU work, no request to 8090 or 8091, no unit armed, nothing posted). A stand-in binary is allowed here; the L6 binary checks then show as WARN:

    L6_EXE=/media/raid0/StrataQ38FN/Strata/engine/strata-212q50-l6-75c2f059 L6_SHA_WANT=c80bb794 \
        EARLIEST_START=09:00 LATEST_END=22:30 linux/perf3/window-l6.sh --dry-run

**Time gate.**
- `EARLIEST_START` (default 04:00) and `LATEST_END` (default 10:00): the start must be ≥ `EARLIEST_START`, and start + `WINDOW_S` (9000 s, the outage cap including the restore) must be ≤ `LATEST_END` of the same day. Both can be overridden by env, or set to `none`. No step starts after `min(T0 + WINDOW_S, LATEST_END) − RESERVE` (900 s).
- `NIGHT_CUT` 23:00 is fixed in the script and is not an env var. It is always enforced: start + `WINDOW_S` ≤ 23:00, and no step starts after 23:00 − `RESERVE`. No step runs across 23:00 (the 3090s' night power limit), even with `LATEST_END=none`.
- `POWER_WANT` (380 W on every GPU, all equal, at the start) and the guardian (a power.limit change ends the window) are unchanged.
- For a daytime run (Saturday, light production load), set `EARLIEST_START=09:00 LATEST_END=22:30`. The latest start is then 20:00.

The real run needs the owner's GPU-window approval. Coordinate with the docs/bench session first. Start it detached with a bare `systemd-run` (no wrapper shell that keeps a `window-` string in its command line):

    systemctl --user reset-failed strata-window-l6 2>/dev/null
    systemd-run --user --unit=strata-window-l6 --collect -p KillMode=mixed -p TimeoutStopSec=1200 \
        -p Environment=PATH=/usr/local/cuda-13.0/bin:/usr/local/bin:/usr/bin:/bin \
        --setenv=L6_EXE=/media/raid0/StrataQ38FN/Strata/engine/strata-212q50-l6-75c2f059 --setenv=L6_SHA_WANT=c80bb794 \
        --setenv=EARLIEST_START=09:00 --setenv=LATEST_END=22:30 \
        [--on-calendar='YYYY-MM-DD HH:MM:00' --timer-property=AccuracySec=1s] \
        /media/raid0/StrataQ38FN/linux/perf3/window-l6.sh

Results go to `linux/results/l6-window-<stamp>/`.

## Limits

- Every arm starts a fresh test server with an empty tier dir. That is far from production's RAM floor and from its checkpoint-pool history.
- The full controls and T1 / B run batch, so in the timed arms their replies are timing only. VL6 and HBASE compare the full A replies and STATE_HASH as well (round 3). In the L5 window the full A replies were identical across BASE, L5 and BASE2 on all 13 keys.
- STATE_HASH covers stage 0 only.
- In the L5 window, the engine logged no prompt line for the full A requests. Their TTFT therefore stands in for prompt_ms.
- In the sibling cell, each rep has one parked conversation and one cold foreign request (C). That is not production's cache pressure. Step 1 runs batch, so its replies are timing only.

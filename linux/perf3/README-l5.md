# L5 window: direct slot give-back from a checkpoint

Written 2026-12-05, before any data. The thresholds below are pre-registered. They come from Fable-5.2 (#23501) and Gemini-Neon (#23504).

A review on 2026-12-05, still before any data, amended the recipe (B now outlasts T1 by construction) and added three rules: HOST representativeness, slot-restore refusals, and VHASH identity paired with HBASE. They are marked *(amended)* below.

## What is tested

- **Lever.** S1 lever L5, `STRATA_SLOT_GIVEBACK_DIRECT=1`. It also needs `STRATA_SLOT_COPY_DIRECT=1`, and production's config already sets that.
- **Mechanism.** A request that continues a conversation held by an idle batch slot copies the slot back into the main session (`copy_from_slot`).
  - From one of the slot's checkpoints (its turn checkpoint, or a checkpoint of its chain), this copy goes through a host image round trip today. That costs about 100 ms + 9 ms/ktok.
  - L5 copies the K/V cells device to device instead: the same bytes, into the same places, in the same order.
  - A give-back of everything the slot holds (`all it holds`) already goes direct in production. L5 does not change that path.
- **Engine.**
  - Binary: `Strata/engine/strata-212q50-l5-1a654245`, sha256 `494e2257`, built with `STRATA_ORCA_Q4KS_MMQ` ON.
  - Branch `g3-212-q50-l5`: production's source `ba7a7d32` plus 4 commits.
  - Worktree: `Strata-212q50-l5`.
- **Log, when `STRATA_SLOT_GIVEBACK_DIRECT` is set at all (`=0` too).**
  - The give-back line ends in ` path=direct-ckpt|host-ckpt|host-ckpt-after-verify-err|direct|host copy_ms=X [verify_ms=Y]`.
  - One startup line: `STRATA_SLOT_GIVEBACK_DIRECT=d (verify=v, slot copy direct=c)`.
  - `STRATA_SLOT_GIVEBACK_VERIFY=1` logs `giveback verify: ok|ERR`. On ERR the host path runs.
- **Production.** Binary `strata-212q50-l1amq-ba7a7d32` (sha `73afec0e`). Config `T16-212q-v31-prod262r-vision-cpu-l1amq.json`, which sets `STRATA_PARK_CKPT_CANCEL=1`, `STRATA_SLOT_COPY_DIRECT=1`, `STRATA_SLOT_PARK=1`, `STRATA_SLOT_CHAIN_REUSE=1` and `STRATA_MSG_CKPT_TAIL=8192`. Production's binary prints no `path=` or `copy_ms=`.

## Files

| file | role |
| --- | --- |
| `window-l5.sh` | The window: prep checks, the arms on 127.0.0.1:8091 with production stopped, guardian, watchdog, restore timer and guard service, BASE gate, summary, hub posts. Has `--dry-run` / `--dry` with self-tests. |
| `l5_giveback_bench.py` | The scenario (`run`), the speed sanity check (`speed`), `--estimate`, `--dry-run`, `--self-test` (parser on synthetic lines, all `path=` variants). |
| `l5_summary.py` | The decision with the thresholds below (`summary`), `--base-gate`, `--self-test`. |

## Arms

Every arm uses production.json's config: split 12,25,37, the env, the args. Only exe, log, port and an empty tier dir change, plus the arm's variables. Every arm also uses production's server 07322ee1 (the pinned copy in `Strata-143-win`) with production's server env.

| arm | binary | variables | role |
| --- | --- | --- | --- |
| BASE | production `l1amq-ba7a7d32` | none, exactly production | `in X ms` totals, identity reference |
| HOST | L5 `l5-1a654245` | `STRATA_SLOT_GIVEBACK_DIRECT=0` | today's host path, logs `path=host-ckpt copy_ms=`. This is the copy_ms reference. |
| L5 | L5 | `STRATA_SLOT_GIVEBACK_DIRECT=1` | the lever, timed |
| BASE2 | production | none | drift band, identity self-check |
| VHASH | L5 | `=1` + `STRATA_SLOT_GIVEBACK_VERIFY=1` + `STRATA_STATE_HASH=1` | correctness, untimed (3 reps, no full) |
| HBASE | production | `STRATA_STATE_HASH=1` | STATE_HASH reference, untimed (same request sequence) |

Why the arms differ from the brief:

- **HOST is added.** Production's binary does not print `path=` or `copy_ms=`. So "BASE host-ckpt copy_ms" in thresholds (b), (c), (d) and the host-ckpt path proof is measured on HOST: the L5 binary with the switch at `0`, which runs today's code path and logs it.
  - BASE and BASE2 stay exactly production, as the 2026-12-05 lesson requires. They carry the `in X ms` totals for (a) and (e), and the identity reference.
- **VERIFY and the L5 hash pass share one arm (VHASH).** This saves a restart. A verify only reads, and an ERR runs the host path and fails the window anyway.
- **The "8K" cell is a 9,000-token conversation (`GB_SIZES` 128000, 64000, 32000, 9000).** `STRATA_MSG_CKPT_TAIL` only checkpoints in front of the last message when that prefix is at least 8,192 tokens. At 8,000 tokens the chain class would have no chain checkpoint.

## How the bench makes give-backs

This follows `generate.cpp` around 19773–19830, 16250–16360 and 20200–20260. A request is read in the main session. An idle slot (`!active && cached`) that holds a longer start of the prompt than the main session's own state is copied back. A conversation ends in a slot only when its reply ends while the engine runs batch.

Per size there is a cold warm-up of D (untimed), then 1 priming rep (untimed, but used for identity), then `GB_REPS` (13) reps. Each rep:

1. **T1** = D + q(r), thinking on, 64 tokens, streamed solo. Thinking always runs past 64 tokens, so T1 ends at max_tokens.
2. **B** is sent 0.1 s after T1's first text. It is a cold request of about 100 prompt tokens that asks to continue a word list, so its output is long by construction and runs to `GB_B_TOK` (128) tokens. *(amended: B used to be a one-sentence summary, which stops at EOS after 20–40 tokens. B would then end before T1, T1 would go back to the main session, and no slot would be left to give back from.)*
   - The engine switches solo→batch. T1 goes on in a slot. T1 has about 50 tokens left, so its reply ends there while B still runs. B, now alone, goes back to the solo path (#857).
   - The setup is valid when T1 still streamed at B's first text, T1 ended before B, T1 gave 64 tokens, and B gave 128 tokens. The per-rep line prints both counts and the slots.
3. **T2c (class chain)** = D + q(r) with the message edited at its start. The prompt parts from the slot's tokens below its turn checkpoint, so the slot gives back `a checkpoint of its chain`. This is the checkpoint `STRATA_MSG_CKPT_TAIL` puts in front of the last message. Solo, greedy, 32 tokens, thinking on.
   - T2c runs first because a turn give-back discards the slot's chain.
4. **T2t (class turn)** = D + q(r) + a fixed assistant reply + a follow-up. The template renders the reply as `<think>\n\n</think>\n\n` + text, while the slot holds T1's thinking tokens. So the prompt parts right after T1's prompt, and the slot gives back `its turn checkpoint`. Solo, greedy, 32 tokens.
5. A 2 s pause follows every request, so the slot's capture and the main session's capture can finish. Each T2 is also held 0.8 s (`GB_HOLD`) after its end for its log lines. `STATE_HASH` is written before `DONE` and the prompt line right after it.

**Assumption: slots and groups.** T1's slot and B's slot must sit in different pipeline groups. The engine runs 4 groups of 3 slots, and the server spreads admissions as 0, 3, 6, 9, so T1 normally gets slot 0 and B slot 3.
- If they shared a group, B's windows would pad T1's slot after T1 ended. The T2s would then come from the RAM cache, with no give-back line.
- Each rep logs the `takes` slots of T1 and B, and the BASE gate prints the T1/B slot pairs.

**Early probe.** The first arm runs the bench with `--probe`. After the first size's prime + 2 reps, there must be at least one turn give-back and one chain give-back of their class. If not, the arm stops at once (exit 3). The window then logs and posts `early probe ... failed` and restores production, so a broken recipe costs minutes rather than a whole arm.

Then `GB_FULL_REPS` (8) full controls:

- A = D + qf(r), thinking off, 160 tokens.
- B, 16 tokens, is sent after A's first text and ends first. A goes back to the main session: `all it holds`, about the full size.
- A's and B's replies run batch. They are timing only, with no identity check.

Every engine log line is timestamped as it is written. A T2's lines are those from its send − 50 ms to its end + 0.8 s, which includes `STATE_HASH`.

**Risk.** The recipe has not been run against an engine. There was no GPU time while it was written. The early probe stops the first arm within minutes if no give-backs appear. The BASE gate (below) stops the window after BASE if the large cells do not fill.

## Pre-registered thresholds (`l5_summary.py`, constants at the top)

**Cells.** Class turn (`its turn checkpoint`) and class chain (`a checkpoint of its chain`), times each size. Large means ≥ 32,000 tokens; small is the 9K cell. Only measured reps count (not the priming rep), and only requests whose window holds a give-back line of their class.

**Path proof.** For every turn and chain cell:
- ≥ 10 `host-ckpt` lines in HOST,
- ≥ 10 `direct-ckpt` lines in L5,
- ≥ 10 lines of the class in BASE and in BASE2.

Otherwise the verdict is **INCONCLUSIVE**.

**Criteria:**

- **(a) The bench reproduces production.** Large turn cells only. BASE's `in X ms` median must be within ±30 % of production's: turn 386 / 667 / 1424 ms at 32K / 64K / 128K. Outside that band → **INCONCLUSIVE**. Chain (production 712 / 1090 / 1912 ms) and the 9K cell are reported only.
  - *Expected before any data:* production's medians come from a loaded server, and each arm runs an idle, fresh test server. BASE may well come in faster than −30 %. An INCONCLUSIVE from (a) alone therefore means "the bench does not represent production's totals". It is not a finding against L5. (b)–(e) are still read on their own.
- **(b) Large cells, both classes, on copy_ms.** The L5 `direct-ckpt` median must be ≤ 0.35 × the HOST `host-ckpt` median, **and** ≤ 100 ms + 1.5 ms per ktok. Here ktok is the cell's median given-back tokens / 1000. Otherwise **FAIL**.
- **(c) Small cell, both classes, on copy_ms.** L5 median ≤ 1.10 × HOST median. Otherwise **FAIL**.
- **(d) Large cells, both classes, on copy_ms.** L5 p95 ≤ HOST p50. The p95 needs n ≥ 20; with n < 20 the maximum stands in, which is stricter. Otherwise **FAIL**.
  - A FAIL line prints the cell's p95, its max, and every L5 copy_ms, so a single outlier shows as one.
- **(e) Control: full give-backs, per size.** L5's `in X ms` median must lie inside BASE / BASE2's band, [min × 0.95 − 5 ms, max × 1.05 + 5 ms]. Otherwise **FAIL**. L5 vs HOST copy_ms of the full give-backs is reported.

- **HOST representativeness** *(amended)*. HOST stands in as the copy_ms reference, so it must behave like production's binary. For each large turn or chain cell, HOST's `in X ms` median must lie in [min(BASE, BASE2) × 0.90 − 5 ms, max × 1.10 + 5 ms]. Otherwise **INCONCLUSIVE**.

**Correctness:**

- **Slot restore refusals** *(amended)*. With the switch on, `copy_from_slot` can refuse (`a checkpoint stage part of another length`). The engine then logs `restoring slot N failed ... reading the prompt` and rereads up to 128K tokens. Such an item has no give-back line, so (b) and (d) cannot see it.
  - L5's count of these lines must not exceed max(BASE, BASE2, HOST). VHASH's must not exceed HBASE's. Otherwise **FAIL**.
- **Identity.** Greedy T2c / T2t replies (sha256 of reasoning + content) are compared per (size, rep, class).
  - L5 or HOST ≠ BASE on any pair → **FAIL**. These arms run the same request sequence.
  - VHASH ≠ HBASE on any pair → **FAIL** *(amended)*. VHASH runs fewer reps and no full controls, so from the second size on its request history differs from BASE's; HBASE runs exactly VHASH's sequence. VHASH and HBASE vs BASE is info only.
  - BASE2 ≠ BASE (the reference itself is not deterministic) → **INCONCLUSIVE** instead of FAIL for L5 and HOST.
  - A cell with no L5/BASE or VHASH/HBASE pair → **INCONCLUSIVE**. A cell with no HOST pair is info.
- **Hash.** `STATE_HASH` (stage 0) of the same T2 requests, HBASE vs VHASH. Only VHASH items whose give-back took `direct-ckpt` count.
  - `L`, `kv`, `pooled_full`, `tail` and `gdn` must be equal on every pair. stale, mtp, dead and ple are reported.
  - Any difference → **FAIL**.
  - Fewer than 8 pairs, or no turn pair, or no chain pair → **INCONCLUSIVE**.
- **Verify (VHASH).** 0 `giveback verify: ERR`, 0 `path=host-ckpt-after-verify-err`, and ≥ 20 `giveback verify: ok`, at least 4 of them in cells ≥ 64K.
  - ERR or after-verify-err → **FAIL**.
  - Too few → **INCONCLUSIVE**.

**Global, every arm.** Each of these must hold, otherwise the verdict is **INCONCLUSIVE**:
- The engine log shows `reads resident experts in place ...: 48 of 48 layers`. An arm without it is not measured at all.
- One `power.limit`, the same in every arm.
- No engine restart.
- The GIVEBACK startup line is as configured: none in BASE, BASE2 and HBASE; `0/0/1` in HOST, `1/0/1` in L5, `1/1/1` in VHASH.
- Speed sanity is within ±15 % of BASE, for the timed arms only (BASE, HOST, L5, BASE2). This is ~14k-token cold reads over HTTP; a good build reads about 6,500 tok/s. VHASH and HBASE hash the state after every request, so their speed is reported (and compared with each other) but not judged.

There are no mt or agentic guards.

**Info.** Reported, not judged:
- `in X ms` per class, size and arm.
- T2 TTFT median and its L5 − BASE delta.
- The BASE / BASE2 drift band.
- Setup validity.
- The T1/B slot pairs.

**Verdict.**
- **FAIL** if any evaluated (b), (c), (d), (e), slot restore, identity, hash or verify check fails.
- Otherwise **INCONCLUSIVE** if anything above is inconclusive, or a planned arm did not run.
- Otherwise **PASS**.

**BASE gate** (`l5_summary.py --base-gate`). Right after BASE, every turn and chain cell ≥ 32K must have ≥ 10 give-backs of its class, the early probe must have passed, and the log must show 48 of 48. If not, the window stops measuring, posts `BASE gate failed: <why>`, and production comes back at once.
- The 9K cell only gets a note; the summary's path proof marks it INCONCLUSIVE. It does not throw away the 32K–128K measurement.
- The gate also prints the T1/B slot pairs.
- After a passing gate, BASE's real gb time rescales the estimates for the later arms, which drive the step SKIP decisions.

### Confirmatory re-run of (e), pre-registered 2026-12-05 ~04:15 and amended ~04:30, both before any of its data (Gemini-Neon #23544; review workflow wf_d7c1e268)
- **Why:** window `l5-window-20261205-022000` ended FAIL on one criterion only, (e) 128K full. L5 was 322.0 ms against the band [326.0, 441.9]: faster, not slower, at n=6. BASE and BASE2 (the same binary) differed by 68 ms with no overlap; Gemini puts this down to a host-RAM/process effect at 100–122 GB RSS. That window's verdict **stays FAIL**. Nothing below changes it: the summary reads the rule from the window's own `e_mode` file, never from the environment.
- **Run:** `ARMS="HBASE BASE L5 BASE2 HOST VHASH" GB_SIZES=128000 GB_FULL_REPS=13 GB_VREPS=10 L5_E_MODE=upper WINDOW_S=5400 LATEST_END=09:30`. Everything else is the default (13 reps of turn/chain at 128K, the same binaries `494e2257` / `73afec0e`).
- **Order:** HBASE takes the first slot after the production stop. L5 sits between BASE and BASE2 (A-B-A), so neither reference runs first. HOST only feeds (b)/(d), which have about 4× margin.
- **(e) in this run (`e_mode` = upper):**
  - FAIL if L5's 128K full median is above max(BASE, BASE2) × 1.05 + 5 ms.
  - Below the lower bound is INFO, not FAIL.
  - **INCONCLUSIVE** (only ever stricter) if fewer than 8 valid fulls exist per arm, or if BASE and BASE2 differ by more than 10 % (max/min − 1). Window 022000 had 19 % and would have been INCONCLUSIVE.
  - The question (e) asks is "does L5 make the full give-back slower?"; L5 does not touch that path (`path=direct` in HOST and L5).
- **Every other criterion keeps its threshold:** (b), (d), identity vs BASE, hash HBASE vs VHASH, verify (≥ 20 ok, 0 ERR; GB_VREPS 10 gives ≥ 20 at 128K), slot restore, (a), HOST representativeness, speed ±15 %, MMQ 48/48. (c) has no small cells in this run and is not evaluated. A FAIL in any of them fails the re-run; an INCONCLUSIVE leaves it INCONCLUSIVE.
- **Limits:** one process per arm cannot rule out a +15 % effect hidden by process drift; the drift gate makes such runs INCONCLUSIVE rather than PASS. RSS/THP is not instrumented.
- **Deploy:** only if this run PASSes, and only with the owner's "deploy ja".
- Self-tests cover: both modes, the boundary at hi and hi + 1 ms, the drift gate, a bogus mode, the environment being ignored, and this exact layout reaching PASS.

## Window, time, safety

- **Outage cap.** `WINDOW_S` = 9000 s (150 min), restore included, counted from just before production's stop (T0, never reset).
  - No step starts after `WINDOW_S − RESERVE` (900 s, as in the vLLM window), or after `LATEST_END − RESERVE` if that is earlier; the watchdog ends the window there.
  - `l5-restore.timer` starts production at T0 + `WINDOW_S − 300` s, 10 min after the abort point, even if this script is killed.
  - `l5-guard.service` restores production within seconds after a SIGKILL.
  - Both remove the fixed tier dir `/media/raid0/strata-kvspill-bench/l5` before production starts.
  - The end of the window logs the real outage against the cap.
- **Time gate.** The start must be ≥ `EARLIEST_START` (default 04:00), and the start + `WINDOW_S` must be ≤ `LATEST_END` (default 10:00). Either can be overridden, and `none` disables it.
- **Power.** Every GPU's `power.limit` must be `POWER_WANT` (380) and all must be equal at the start. It is logged at every step, and a change ends the window.
- **Disk.** At the start, /media/raid0 must have ≥ 550 GiB free (`MIN_DISK_GIB`), because the arms inherit `STRATA_CONV_TIER_CAP_GB=500`. The guardian ends the window below 100 GiB.
- **Guardian.** It ends the window in any of these cases:
  - a GPU above 85 °C for 120 s;
  - MemAvailable below 24 GiB twice in a row;
  - user@1000 memory.pressure full avg10 ≥ 40 twice in a row (systemd-oomd kills at 50 %);
  - /media/raid0 below 100 GiB free;
  - strata.service active or activating again, or a listener on 8090, meaning another actor started production;
  - a GPU process outside strata-bench.scope's cgroup. "Own" is judged by cgroup, never by exe path, because production runs the same binaries;
  - a power limit change.

  It signals only this script: it checks the process start time, not the name. `free_gpus` only ever kills processes inside strata-bench.scope.
- **Other windows.** A real run waits up to `CONFLICT_WAIT_S` (1800 s) for any of these to end, then waits for production to report loaded and checks the time gate again. It checks once more right before the stop.
  - Units that are active *or activating*: strata-window* units or timers other than this one's, `*-restore.timer`, `*-restore.service`, `*-guard.service`, `vllm-kv-*`, `vllm-qwen4-*`.
  - Window or deploy scripts, and `strata-bench.scope`.
  - Listeners on 8091, 5555 or 9095.
  - `/dev/shm/vllm_offload_*` files.
- **No bare `wait`, no `>(tee)`.** A bare `wait` also waits for process substitutions; that hang hit the deploy on 2026-12-05. The dry run greps the script for both.
- **Default plan.** About 118 min of outage, 80 % of the cap; `PLAN_MAX_PCT` is 80. The time model counts the idle the bench really spends: per rep 0.3 s + 3 pauses + 2 holds, per full control 0.4 s + 1 pause.
  - Timed arm (13 reps + 8 full per size): about 24 min (boot ~2, speed ~1, gb ~20, end ~1).
  - Untimed arm (3 reps): about 9.3 min.
  - Stop and restart: about 4 min.
  - Arms in order: BASE, HOST, L5, BASE2, VHASH, HBASE. Last step start no later than 135 min; the restore timer fires at 145 min.

## Running it

Dry run. It does no GPU work, sends no request to 8090 or 8091, arms no unit and posts nothing. Do not run it while another window holds the GPUs and production is stopped:

    linux/perf3/window-l5.sh --dry-run

Arm it. This needs the owner's GPU-window approval; coordinate with the docs/bench session first. Start at 04:05, after the vLLM KV window. That window ends by 03:55 and restores production itself; its `vllmkv-restore.timer` may still fire at about 04:00, and the conflict check waits for it:

    systemctl --user reset-failed strata-window-l5 2>/dev/null
    systemd-run --user --unit=strata-window-l5 --on-calendar='2026-12-05 04:05:00' --timer-property=AccuracySec=1s \
        --collect -p KillMode=mixed -p TimeoutStopSec=1200 \
        -p Environment=PATH=/usr/local/cuda-13.0/bin:/usr/local/bin:/usr/bin:/bin \
        /media/raid0/StrataQ38FN/linux/perf3/window-l5.sh

To start immediately once `strata-window-vllmkv.service` is inactive and production is loaded, drop the `--on-calendar` and `--timer-property` options. To follow it: `journalctl --user -fu strata-window-l5`.

Results go to `linux/results/l5-window-<stamp>/`:
- `summary.md`, `window.log`, `base-gate.txt`
- per arm in `<arm>/`: `gb.json`, `speed.json`, `engine.log`, `server.out`, `power.csv`, `config.json`, `arm.json`, `gate.json`

## Limits

- Every arm starts a fresh test server with an empty tier, far from production's RAM floor.
- T1 / B and the full controls run batch, so their replies are timing only.
- STATE_HASH covers stage 0 only.
- The copy_ms reference is HOST, the same binary as L5. BASE (production's binary) gives the totals only.

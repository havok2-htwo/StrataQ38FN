# l6i window: the log-only L6I binary against production's l6

Written 2026-12-05, before any data of this window. The rules in "Pre-registration" are fixed before it runs; `l6i_summary.py` carries them as constants. Every rule change made after the first version is marked *amended before any data (2026-12-05)*. The window has not run.

## What is tested

- **Production** since 2026-12-05 13:32: config `T16-212q-v31-prod262r-vision-cpu-l6.json` (`production.json`), engine `Strata/engine/strata-212q50-l6-75c2f059` (sha256 c80bb794), env with `STRATA_GIVEBACK_MOVE=1`.
- **Candidate L6I**: `Strata/engine/strata-212q50-l6i-067269c0`, sha256 `a3dfdecb6519c0c5338ba30a1eef7fffbed9a20f5758537b0d945d6bf354730c`. Branch `g3-212-q50-l6i` in the worktree `Strata-212q50-l6i` is production's l6 source 75c2f059 plus one commit. The patch is in `linux/patches/v0.2.12-l6i/`. The build options are the same as l6's, and `build/strata` is the same file as the binary.
- **What the patch does**: it adds two log lines and changes nothing in the computation (reviewed: no compute, sync, allocation or ordering change).
  - `strata serve: read cuts: n=N resume=R parts=K [FROM-TO batched|windows KIND ck=ok|skip|fail ms=M ck_ms=C]...[ cancelled]`. It is printed once per prompt read whose first part ends before the last prompt token. KIND is `reread`, `root`, `message`, `pin`, `turn` or `end`; when cuts coincide, the kinds are joined with `+`.
  - `strata batch: slot S give-back split: tokens=N total_ms=T copy_ms=C lane_ms=L lane_give=G discard_ms=D rest_ms=R`. It is printed right after each give-back line. The give-back line itself is unchanged; there is one `gave back` print site in `generate.cpp`.

## Files

| file | role |
| --- | --- |
| `window-l6i.sh` | A copy of `window-l6s.sh`, which is unchanged. All of its safety machinery is kept: restore timer, guard service, guardian, watchdog, time / power / conflict gates, the detached-start check, production health check and tier fingerprint. The names are `strata-window-l6i`, `l6i-restore.timer`, `l6i-guard.service`, tier `/media/raid0/strata-kvspill-bench/l6i` and results `linux/results/l6i-window-<ts>/`. |
| `l6s_giveback_bench.py` | **Unchanged.** The gb workload in its default mode (not `--sib-only`): the T2 turn / chain cells and full controls per size, then the sibling cell with the fixed recipe. |
| `diag_bench.py` | **Unchanged.** The message-cut workload `pb` (the diag window's P-B). |
| `l6i_summary.py` | The rules below. It imports `l6s_summary.py` (unchanged) for the arm loader, `u_values` / `u_expected` and the synthetic-arm builder. |
| `deploy-l6i.sh` | The deploy, derived from `deploy-l6.sh`. See "Deploy". |

## Arms and workload

Every arm uses production.json's config, with log, port 8091 and its own tier dir changed, on the pinned server copy `Strata-143-win` @07322ee1 with production's server env.

| arm | binary | env change | role |
| --- | --- | --- | --- |
| BASE | l6 (production) | none | timed reference |
| L6I | l6i | none (only the exe) | timed candidate |
| BASE2 | l6 | none | timed drift band |
| VL6I | l6i | `STRATA_STATE_HASH=1` | untimed: STATE_HASH |
| HBASE | l6 | `STRATA_STATE_HASH=1` | untimed: STATE_HASH reference |

All five arms are mandatory; a real run refuses fewer.

- **Timed arms (BASE, L6I, BASE2).** In order:
  1. The speed sanity: 3 cold reads of about 14k tokens.
  2. The gb bench, `--sizes 128000,32000 --reps 5 --full-reps 5 --sib-sizes 32000 --sib-reps 5`. Per size this is a cold warm-up, a priming rep plus 5 reps of T1 + B → T2c (chain) → T2t (turn), and then 5 full controls. Then comes the sibling cell at 32K × 5.
  3. The P-B workload, `pb --rs 12000 --ns 900 --reps 5 --users 2`. Per user there is one cold warm-up of D(u, 12K). Each request is D + a re-rendered 220-word assistant answer + a tool message of about 900 tokens + the assistant header. The tool message starts past 8192, so `STRATA_MSG_CKPT_TAIL` cuts the read there (diag window: cut in 5 of 5 at 12K). The L6I read cuts line then has a `message` part.
- **Untimed arms (VL6I, HBASE).** Only the gb bench, `--sizes 32000 --reps 1 --full-reps 2 --sib-reps 0`, with STATE_HASH on. There is no speed step and no P-B.
- *Amended before any data (2026-12-05; Gemini-Neon #23665, Codex-Astra #23666):* the timed counts were `--reps 1 --full-reps 2 --sib-reps 1` and P-B `--reps 2`, which left (b') comparing p50s of 1–2 values. They are now 5 per (b') class and arm. The untimed arms stay small (32K × 1 + the priming rep, 2 fulls; was 1 full) because they carry no (b') class and a larger untimed block does not fit the plan (see "Time").
- **Early probe.** The first arm runs the gb bench's `--probe`: no turn or chain give-back in the first size's reps means exit 3, and the window gives production back.
- **BASE gate** (`l6i_summary.py --base-gate`), right after BASE. The window stops and restores production unless all of these hold:
  - gb.json is present and its probe was ok;
  - MMQ is 48 of 48;
  - every planned size has ≥ 1 valid turn give-back, ≥ 1 valid chain give-back and ≥ 1 own-checkpoint full;
  - the sibling cell has ≥ 1 counted rep;
  - pb.json has ≥ 1 valid request;
  - BASE logs 0 l6i lines.

## Time

*Amended before any data (2026-12-05).* The first version had `WINDOW_S` 2400 and `RESERVE` 600 for n 1–2 per class. With n ≥ 5 per class:

`WINDOW_S` is 3600 s, the 60-minute outage cap including the restore, counted from just before production's stop. `RESERVE` is back to l6 / l6s's 900 s:

- no step starts after 45 min (the abort point);
- `l6i-restore.timer` fires at 55 min, 600 s after the abort point.

The normal restore path after the abort point takes at most about 300 s: step INT plus 30 s, `free_gpus` ≤ 150 s, production's load ≤ 120 s (measured 85–115 s). The dry run self-tests that this fits between the abort point and the restore timer.

The plan must hold two limits, and a real run refuses either one: at most `PLAN_MAX_PCT` 80 % of `WINDOW_S`, and the last arm planned to end at least `PLAN_SPARE_MIN` 120 s before the abort point.

The arm overheads were measured in the l6 and l6s windows:

- boot (server start to loaded) 81–128 s, modelled as 130 s;
- end (end of gb to the next arm) 22–32 s, modelled as 40 s;
- a 3-rep speed step 9–11 s (l6: 9, 9, 9, 11 s), modelled as 15 s. *Amended before any data (2026-12-05):* it was 25 s. With 25 s the n ≥ 5 plan ends 105 s before the abort point, under the 120-s limit. 15 s is still 4 s above the slowest measured step. A slower step can only cause a later arm to be skipped (INCONCLUSIVE). The abort point and the restore timer do not move.

The gb and pb estimates are the benches' own `--estimate`.

**Plan (dry run, 2026-12-05 14:08, amended defaults).**

| item | seconds |
| --- | --- |
| BASE / L6I / BASE2, each (gb 433 + pb 34 + 190 overhead: boot 130, end 40, speed 15, 5) | 657 |
| VL6I / HBASE, each (gb 62 + 175 overhead) | 237 |
| arms total | 2445 |
| plus production stop / restart | 240 |
| plan | 2685 (44.75 min) |

- The plan is **75 %** of the cap (limit 80 %).
- All arms end about 2565 s after T0, against the 2700 s abort point: **135 s spare** (limit 120 s).
- After BASE, `rescale_after_base` rescales the later arms' estimates by BASE's real gb + pb time (floor 80 %). In l6 and l6s the real gb time was 67–72 % of the estimate.
- Expected real outage is about 30–35 min. In l6s, a 39-minute plan took 24 minutes.
- *Not chosen:* untimed `32K × 3 + 2 fulls` (gb 93 s) ends 73 s before the abort point even with speed 15 s. Untimed `32K × 1 + 1 full` (the first version) would also fit, with 147 s spare. The second full in each untimed arm gives the full-A STATE_HASH comparison two keys instead of one.

## Pre-registration (2026-12-05, before any data of this window)

Keys and classes come from each arm's gb.json / pb.json `args`, so planned but unreached keys count as missing.

- **(c) identity BASE / L6I / BASE2.**
  - Keys: every planned identity key.
    - T2 turn / chain replies: (size, class, rep), the priming rep included.
    - Sibling A2 / A3: (size, rep).
    - P-B requests: (R, N, rep).
  - Comparison: reply sha256, which covers reasoning and content, must be equal in all three arms.
  - Any difference → **FAIL**.
  - A planned key missing in any of the three arms (not reached, error, or no tokens), or no keys at all → **INCONCLUSIVE**.
  - Full A / B and the sibling step 1 run batch: timing only, no identity (as in l6).
- **(c) hash VL6I vs HBASE.**
  - Keys: every expected key, which here is T2 turn / chain and full A.
  - STATE_HASH: every field but `mtp`, `ple_prev` included, each line picked by the bench's bounded picker (|L − (prompt + completion − 1)| ≤ 2).
  - The reply sha256 of the same keys is compared as well.
  - The l6s window's (c) logic is unchanged:
    - a difference, or a value present in one arm only while the setup was valid there → **FAIL**;
    - unreached, missing in both, a field missing, a setup race, or no pair → **INCONCLUSIVE**. For T2 hash, "no pair" means no turn pair **and** chain pair.
- **(b') no regression.** Per class, p50 L6I ≤ max(p50 BASE, p50 BASE2) × 1.05 + 10 ms, else **FAIL**. The classes are:
  - T2 turn / chain prompt_ms and TTFT, per size;
  - the full give-back "in X ms" over own-checkpoint fulls, per size;
  - sibling A2 / A3 TTFT and prompt_ms over counted reps, per size;
  - P-B prompt_ms and TTFT, per (R, N).

  A class with no value in one of the three arms → **INCONCLUSIVE**.

  *Amended before any data (2026-12-05; Gemini-Neon #23665, Codex-Astra #23666):*
  - A class with **n < 5** values in any of BASE / L6I / BASE2 → **INCONCLUSIVE**, never FAIL, whatever its p50s are.
  - The band stays max(p50 BASE, p50 BASE2) × 1.05 + 10 ms on p50. Codex found that rep-keyed pairs stayed within it.
  - **INFO** per class: rep-keyed pairs of L6I against the faster of BASE / BASE2 (by p50). It reports the pair count, the median / min / max of L6I − BASE, how many pairs fall within that BASE × 1.05 + 10 ms, and how often L6I was faster. It never changes a verdict.
- **(log).**
  - **L6I and VL6I** (the l6i binary) need ≥ 1 `read cuts` line and ≥ 1 `give-back split` line.
    - Every split line must parse with all eight fields and have `rest_ms ≥ −1`.
    - Every read cuts line must parse with consistent parts: `parts=` equals the bracket count; from < to; the parts are contiguous; the last part ends at n − 1 unless the line ends ` cancelled`; every KIND is a `+`-join of the six kinds; ck is `ok`, `skip` or `fail`.
    - Any violation → **FAIL**.
    - 0 split lines while the arm logged give-back lines, or 0 read cuts lines while it logged prompt lines → **FAIL**.
    - No give-back line or no prompt line at all → **INCONCLUSIVE**.
  - *Amended before any data (2026-12-05; Codex-Astra #23664, Gemini-Neon #23665):*
    - **Pairing.** In L6I and VL6I, every `gave back` line must be followed by its `give-back split` line for the same slot, tokens and total_ms. The paired count must equal the give-back line count, else **FAIL**. This was INFO before.
    - **Telemetry proof.** L6I's (log) PASS also needs at least one read cuts line that meets all of these, else **INCONCLUSIVE** ("telemetry unconfirmed"):
      - it is completed, so it does not end ` cancelled`;
      - it belongs to a valid P-B request at R 12000 / N 900, meaning the line's n equals that request's prompt tokens;
      - it has a part whose KIND contains `message`, with `ck=ok`;
      - the parts immediately left and right of that cut (that part and the next one) are both `batched`.
    - **No crash on an empty parts list.** A read cuts line with an empty parts list (`parts=0`, or no bracket) is a bad line and takes the FAIL path. The scanner never raises on it.
  - **BASE / BASE2 / HBASE** must log 0 split and 0 read cuts lines, else **FAIL** (not the binary planned).
  - **Every arm:** `GB_RE` (`l6s_giveback_bench.py`, anchored at the line end) must match every `gave back ... tokens of this conversation` line, else **FAIL**: the give-back line is no longer byte-format-identical. An arm without a give-back line → **INCONCLUSIVE**.
  - **INFO only:**
    - split vs give-back counts (the pairing itself is now a rule, see above);
    - split copy_ms equal to the give-back line's copy_ms;
    - message cuts, `ck=fail` parts, cancelled lines, first part = resume;
    - split p50s (copy / lane / discard / rest).
- **(global), per arm.**
  - Each of the following must hold, else **INCONCLUSIVE**:
    - MMQ in place 48 of 48;
    - the startup lines `STRATA_SLOT_GIVEBACK_DIRECT=1 (verify=0, slot copy direct=1)` and `STRATA_GIVEBACK_MOVE=1 (a give-back of all it holds moves its own checkpoints)` (every arm, production's env);
    - one power.limit per arm, and one across arms;
    - no engine restart line;
    - timed arms: speed within 15 % of BASE;
    - a planned arm has gb.json, and a timed arm also pb.json.
  - `CUDA error` / `restoring slot N failed` lines: in L6I / VL6I → **FAIL**; in BASE / BASE2 / HBASE → **INCONCLUSIVE**.
- **Verdict.** `==> decide L6I (l6i, log-only): PASS / FAIL / INCONCLUSIVE`. FAIL if any rule FAILs; else INCONCLUSIVE if any rule is INCONCLUSIVE; else PASS. PASS needs every rule to pass.

### Known limits (written before the data)

- **Few values per class.** *Amended before any data (2026-12-05):* a 60-minute outage holds 5 measured T2 reps per class and size (plus the priming rep for identity), 5 fulls per size, 5 sibling reps and 5 P-B requests per timed arm, so (b') compares p50s of 5 values. One invalid rep makes that class INCONCLUSIVE (n < 5). The tolerance (5 % + 10 ms, against the larger of BASE / BASE2) is what keeps a log-only change from failing on noise.
  - **Drift risk.** BASE / BASE2 drift was 20.8 % on the 32K full give-back in the l6 window. Here that drift widens the cap; it never FAILs L6I by itself.
- **Identity across read splits.** Identity across differently split reads is not bit-exact on this engine. In the diag window, MSGOFF vs BASE-T differed in 56 of 125 P-B replies, while BASE-T vs BASE-T2 were 30 of 30 identical. L6I does not change the splits, so identity is expected; a difference is a FAIL by design.
- **No sibling pair in the untimed arms.** VL6I / HBASE run no sibling cell (`SIB_VREPS` 0), so STATE_HASH is compared on T2 + full A only. That is 32K × 1 + the priming rep, and 2 fulls.
- **Telemetry proof needs a batched right part.** If the engine reads the tail after the tool message as `windows`, L6I's (log) rule ends INCONCLUSIVE ("telemetry unconfirmed"), not FAIL. `diag_bench.py pb --probe` checks for the same thing: a message cut with 2 batched parts.

## Commands

**Process-name hazard.** Other windows and deploys refuse while any process has a `window-<x>.sh` / `deploy-<x>.sh` name in its command line. So the l6i window runs through a **neutral symlink**, and a real run refuses when its own command line carries such a name (`WINDOW_NAME_OK=1` overrides). Never spell the window script's name in a shell command around a window start. Read the journal in a separate call.

```
# once: the neutral symlink (the string is split so that no command line carries the script's name)
python3 -c 'import os; d="/run/user/1000/strata-l6i"; os.makedirs(d, exist_ok=True); os.path.lexists(d + "/l6i-go.sh") or os.symlink("/media/raid0/StrataQ38FN/linux/perf3/win" + "dow-l6i.sh", d + "/l6i-go.sh")'

# dry run (checks, configs, plan, every self-test; no GPU, no request to 8090 / 8091, no unit armed, no post)
EARLIEST_START=09:00 LATEST_END=22:30 /run/user/1000/strata-l6i/l6i-go.sh --dry-run

# real run (needs the owner's GPU-window approval; coordinate with the docs/bench session first; the conflict check waits up to
# 30 min for any strata-window* / *-restore / *-guard / strata-diagchain / strata-deploy* unit and any window- / deploy- process)
systemctl --user reset-failed strata-window-l6i 2>/dev/null
systemd-run --user --unit=strata-window-l6i --collect -p KillMode=mixed -p TimeoutStopSec=1200 \
  -p Environment=PATH=/usr/local/cuda-13.0/bin:/usr/local/bin:/usr/bin:/bin \
  --setenv=EARLIEST_START=09:00 --setenv=LATEST_END=22:30 /run/user/1000/strata-l6i/l6i-go.sh
# in a separate call:
journalctl --user -fu strata-window-l6i
```

- **Unit name.** The unit name `strata-window-l6i` contains `window-` but no `.sh`, so it matches neither peer pattern: the windows' `(window|deploy)-[A-Za-z0-9_-]+[.]sh` and `deploy-*.sh`'s `pgrep -f 'window-[A-Za-z0-9_-]*\.sh'`. Peers see the running window through its unit `strata-window-l6i` instead. The dry run self-tests the symlink path, the systemd-run line and the link-making line against both patterns.
- **Symlink location.** `/run/user/1000` is a tmpfs: after a reboot, make the symlink again.

Results go to `linux/results/l6i-window-<ts>/`:
- `summary.md` and `window.log`;
- per arm `config.json`, `arm.json`, `gate.json`, `speed.json`, `gb.json`, `pb.json`, `engine.log`, `server.out`, `power.csv`, `power-load.csv`, `marks.txt`.

## Deploy (`deploy-l6i.sh`, after a PASS)

**Base and target.**
- The base is the l6 config / exe.
- The target `T16-212q-v31-prod262r-vision-cpu-l6i.json` is the l6 config with **only** `exe` set to the l6i binary; there is no env change. The dry run asserts that the diff is `exe` only.
- The target is checked against `REF_WIN/L6I/config.json`; it may differ only in port, log and `STRATA_CONV_TIER_DIR`.
- Rollback goes to the l6 config and is confirmed by a fresh `engine started:` line with the l6 exe after the rollback's log offset.

**REF_WIN** must hold exactly one `==> decide L6I` line, and it must be `==> decide L6I (l6i, log-only): PASS`.

**Gates** (a FAIL rolls back):
1. Health within 360 s.
2. The boot gate (deploy-perf3's).
3. MMQ 48 of 48.
4. The engine started with the l6i exe.
5. The `STRATA_GIVEBACK_MOVE=1 (...)` and `STRATA_SLOT_GIVEBACK_DIRECT=1 (...)` startup lines.
6. `v31_smoke.py`.
7. The speed gate `speed_gate.py ... 3 --engine-log` ≥ 4500 tok/s (the engine's own read rate per probe).
8. The same instance after smoke / speed.
9. A 15-minute watch: MainPID, NRestarts, one engine start, health.
10. The final gate.
11. Before PASS: the same instance and a fresh health answer, with MainPID / NRestarts / engine starts checked again after the health retries.

**Log gate (INFO only, never a rollback).** It runs after smoke + speed and after the watch. It counts the `give-back split` / `read cuts` lines of the new run and passes the new log segment through `l6i_summary.py --scan --l6i`.
- WARN: a line that does not parse (the scan's `bad lines: split N read cuts M`, `parts=0` included), or a give-back line that `GB_RE` misses.
- INFO: everything else. *Amended before any data (2026-12-05):* the scan's overall status is not used. In a short live watch, zero read cuts lines beside split lines, or a give-back line whose split line has not been logged yet, is normal and stays INFO.

```
linux/perf3/deploy-l6i.sh --dry-run                                     # read-only checks + self-tests + plan
REF_WIN=linux/results/l6i-window-<ts> linux/perf3/deploy-l6i.sh --detach  # needs "deploy ja"
linux/perf3/deploy-l6i.sh --rollback --detach
```

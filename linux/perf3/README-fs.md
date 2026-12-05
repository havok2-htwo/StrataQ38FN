# fs window: the full give-back over fresh starts (l7 + STRATA_CHECKS_FREE_DEFER=1 against production's l6)

Written 2026-12-05, before any data of this window. The rules in "Pre-registration" are fixed before it runs; `fs_summary.py` carries them as constants. A rule change after the first data would have to be marked as an amendment. The window has not run.

## Why

The l7 window (`linux/results/l7-window-20261205-153600`, README-l7.md) ended `INCONCLUSIVE`, and only because of the full give-back classes. BASE and BASE2 (the same binary, two fresh starts) drifted 10.9 % at 32K (86.5 vs 78.0 ms) and 16.1 % at 128K (269.2 vs 231.9 ms), so (drift), (b'') and (b-on) of `full 32K / 128K give-back total` were not judged. The other 86 criteria passed, among them the L7 gain (X read_ms ON 311 vs OFF 437.5 ms, −126.5 ms).

Within one start, all 5 reps were alike. copy_ms was 126-130 ms in most starts, but 147 ms in BASE and 190 ms in L7ON2. So the full give-back time depends on the process start, not on the binary.

- **Codex-Astra #23718:**
  - Keep the real total give-back time as the criterion. Subtracting copy_ms does not remove the spread: total − copy drifts 15 % on BASE too.
  - Use several independent fresh starts in balanced order. The 5 reps of a start estimate that one start.
  - This box has one NUMA node.
- **Fable-5.2 #23719:** 3 of 11 starts today were slow on all three binaries, so each side needs at least 6 starts. Also record the process facts of every start.
- **Fable-5.2 #23723:**
  - Read smaps_rollup only after the last scored rep.
  - Sample every thread's last CPU right after each give-back line, and record each CPU's SMT siblings once.
  - Record the PCIe link gen / width of every card in every start.
- **Codex-Astra #23724:**
  - O goes first in three of the six pairs.
  - Each size is judged separately.
  - The FS report is bound to the tested binaries and the effective O profile.

## What is tested

- **B = production.** Config `T16-212q-v31-prod262r-vision-cpu-l6.json` (`production.json`), engine `Strata/engine/strata-212q50-l6-75c2f059`, sha256 `c80bb7946976f072591630f5fd8cd327f499192c7218a1e53a39a24e0814fbab`. Its env has `STRATA_GIVEBACK_MOVE=1`.
- **O = the L7 deploy profile.** Engine `Strata/engine/strata-212q50-l7-b873f022`, sha256 `d6fe7648bfa63c195808c24148a3fe0d784b016631cc4f0303f082e41e6e7c98` (= `Strata-212q50-l7/build/strata`; lineage as in README-l7.md). Production's config plus `STRATA_CHECKS_FREE_DEFER=1`, nothing else. This is exactly what `deploy-l7.sh` would put live.
- The window refuses (real run) another sha256, another lineage, or a config that differs in more than exe, the switch, port, log and the tier dir. This is the same check set as the l7 window.

## Files

| file | role |
| --- | --- |
| `window-fs.sh` | A copy of `window-l7.sh`, which is unchanged. All its safety machinery is kept: restore timer, guard service, guardian, watchdog, time / power / conflict gates, the detached-start check, the neutral-launch check, production health check and tier fingerprint. Names: unit `strata-window-fs`, `fs-restore.timer`, `fs-guard.service`, tier `/media/raid0/strata-kvspill-bench/fs`, results `linux/results/fs-window-<ts>/`, neutral symlink `/run/user/1000/strata-fs/fs-go.sh`. |
| `fs_bench.py` | New. `run` = the full give-back block per start, plus the per-rep CPU sample. `facts` = one process-facts snapshot. `cpus` = the CPU topology once per window. It imports `l6s_giveback_bench.py` (unchanged) for `one_full`, `LogTail`, the prompts and the time model. |
| `fs_summary.py` | New. The rules below, `--base-gate`, and deploy-l7's two reference checks `--l7-ref` / `--fs-ref`. It imports `l7_summary.py` (unchanged), which imports `l6i_summary.py` → `l6s_summary.py`. |
| `deploy-l7.sh` | Changed: the alternative evidence `REF_WIN` + `FS_WIN` (see "Deploy"). The single-window path (`REF_WIN` with the L7 PASS line) is unchanged. |

## Starts and workload

Twelve fresh server starts in a fixed order, in balanced pairs (Codex-Astra #23724: O first in three pairs):

```
B1 O1 | O2 B2 | B3 O3 | O4 B4 | B5 O5 | O6 B6
```

Every start uses production.json's config with log, port 8091 and its own tier dir changed. It runs on the pinned server copy `Strata-143-win` @07322ee1 with production's server env. A real run refuses another list or order.

**Per start:**

1. Server start and load. The boot gate is logged.
2. The engine PID: the process in `strata-bench.scope` whose `/proc/PID/exe` is the config's exe.
3. **facts boot**:
   - boot time;
   - `/proc/meminfo`: MemAvailable, Cached, Buffers, AnonHugePages, HugePages_Total / Free / Rsvd / Surp, Hugetlb and more;
   - THP settings;
   - the engine's `/proc/PID/status`: VmRSS, VmHWM, VmPin, VmLck, HugetlbPages, RssAnon / RssFile, Threads, ctxt switches, Cpus_allowed_list;
   - per engine thread: name, state, Cpus_allowed_list, last CPU (`/proc/PID/task/*/stat` field 39);
   - `nvidia-smi` per card: memory used / free, `pcie.link.gen.current`, `pcie.link.width.current`, and their max.
4. MMQ gate: 48 of 48, else the start is not measured.
5. The speed probe: 3 cold reads of about 14K tokens.
6. **The full give-back block** (`fs_bench.py run`). This is the l7 window's full control, `l6s_giveback_bench.one_full`, unchanged and with the same parameters (A 160 tokens thinking off, B 0.1 s after A's first text, 16 tokens, pause 2.0 s, hold 0.8 s). The run-id key is the same for every start. Sizes run in order 128000 then 32000. Per size:
   - a warm-up: a cold read of D, untimed;
   - one pause;
   - **5 fulls**.
   No T1 / T2, sibling, P-B or L7-cell request runs.
   - Per full: the give-back line (`total`, `copy_ms`, path). On O starts also its split line (lane / discard / rest) and its `checkpoint drop: where=giveback` line. The l7 binary prints that drop line right before the give-back line.
   - The engine log tail samples every engine thread's last CPU in its own thread, the moment it reads a full give-back line of at least 1000 tokens. one_full's timing is unchanged.
7. **facts end**: the same as facts boot, plus `/proc/PID/smaps_rollup` (AnonHugePages, Rss, Pss, Locked, ...). It runs only after the start's last scored rep, because it walks every page table under the mmap read lock.

**Once per window, before the stop:** `topology.json`, with every CPU's `thread_siblings_list`, core / die id and L3 `shared_cpu_list`, plus the NUMA nodes.

**B1 gate** (`fs_summary.py --base-gate`), right after B1. The window stops and restores production unless B1 has all of the following:

- both sizes with 5 valid own-checkpoint fulls;
- MMQ 48 of 48;
- no l6i / l7 line;
- boot facts, and end facts with smaps_rollup;
- at least one CPU sample per size.

**Pairs stay complete.** A pair starts only when both of its starts still fit before the abort point. Otherwise that pair and every later one are skipped. With fewer than 6 starts per side, the decision is INCONCLUSIVE. The first start of a pair keeps its partner's expected time (`STEP_KEEP`).

## Time

`WINDOW_S` is 4500 s: the 75-minute outage cap including the restore, counted from just before production's stop. `RESERVE` is 900 s:

- no step starts after 60 min (the abort point);
- `fs-restore.timer` fires at 70 min.

The plan must hold two limits, and a real run refuses either one: at most `PLAN_MAX_PCT` 80 % of `WINDOW_S`, and the last start planned to end at least `PLAN_SPARE_MIN` 120 s before the abort point.

- **Per-start overheads:** boot 130 s (measured 81-86 s in the l7 window), end 40 s, speed 15 s, facts 5 s, plus 5 s.
- **fs_bench's estimate** is 116 s: per size warm_s + pause + 5 × full_s from `l6s_giveback_bench`'s own model, plus 10 s.
- **`PLAN_SCALE` is 72 %**, the same scale as the l7 window. In the l7 window the same blocks took about 71 s:
  - 128K: warm 18.3-18.7 s, then 5 fulls in 20.8-21.6 s, plus pauses;
  - 32K: 4.4-4.6 s, then 18.2-18.5 s;
  - that is about 61 % of this model.
- **After B1**, `rescale_after_base` re-derives the scale from B1's real block time, with floor 72 % and cap 200 %.

**Plan (dry run, 2026-12-05 16:56).**

| item | seconds |
| --- | --- |
| each start: 195 overhead + 72 % of 116 | 278 |
| 12 starts | 3336 |
| plus production stop / restart | 240 |
| plan | 3576 (59.6 min) |

- The plan is **80 %** of the cap (79.5 %, rounded up; limit 80 %).
- All starts end about 3456 s after T0, against the 3600-s abort point: **144 s spare** (limit 120 s).
- Expected real outage, from the l7 window's phases (boot about 85 s, speed about 9 s, the block about 72 s, facts about 2 s, end about 25 s): about 12 × 195 s + about 200 s for stop / restart ≈ **42-45 min**.

## Pre-registration (2026-12-05, before any data of this window)

**Counted start (per size, separately for 32K and 128K).**

- A start counts for a size when its `gb.json` holds **5 valid own-checkpoint fulls** of that size. A valid own-checkpoint full is a valid one_full whose give-back line reads `all it holds, and N checkpoint(s) of its own[, moved]`.
- The start's value is the **median of those 5 give-back totals** (`in X ms`, the real total; not copy_ms or any other part).
- A start with fewer valid fulls does not count for that size.

**(fs) the decision per size** (Codex-Astra #23724: 32K and 128K separately).

- B start-medians come from {B1 … B6}, O start-medians from {O1 … O6}.
- With **≥ 6 counted starts per side**: the size **PASSes** if

  `median(O start-medians) ≤ median(B start-medians) × 1.05 + 10 ms`

  and **FAILs** otherwise. The median of six values is the mean of the middle two. The comparison is exact, on decimal values (Fractions), so no float rounding decides.
- Fewer than 6 counted starts on either side → **INCONCLUSIVE**. All six planned starts of a side must count.

**(c) identity.** The full A replies (reply sha256, reasoning + content) per key (size, rep) must be equal in every start that ran.

- A difference → **FAIL**.
- A planned key missing in a start that ran → **INCONCLUSIVE**.

**(bind) the tested binaries and the profile.** Every B start ran production's exe with sha256 c80bb794… and production.json's env. Every O start ran the l7 exe with sha256 d6fe7648… and production.json's env plus exactly `STRATA_CHECKS_FREE_DEFER=1`. The proof:

- the full sha256 recorded in `arm.json` at the window's prep;
- `config.json` (exe, env vs the B config, port 8091, nothing else);
- the engine's `/proc/PID/exe` in facts boot.

Else → **INCONCLUSIVE**. On PASS the summary prints one line, `fs-binding: b_exe_sha256=<64 hex> o_exe_sha256=<64 hex> o_env=STRATA_CHECKS_FREE_DEFER=1`.

**(log).** Any breach → **FAIL**.

- O: the `STRATA_CHECKS_FREE_DEFER=1 (...)` startup line is present, every l7 line parses, and there is no `checkpoint free queue full` line.
- O: the l6i lines are judged as the l7 window judged them (`l6i_summary.log_rule`): every split / read cuts line parses, every give-back line is followed by its split line, and there is at least one of each.
- B: 0 l7 lines and 0 l6i lines.
- Every start: `GB_RE` matches every give-back line.

**(global)**, per start as in the l7 window. Each of the following must hold, else **INCONCLUSIVE**:

- MMQ in place 48 of 48;
- the `STRATA_SLOT_GIVEBACK_DIRECT=1 (...)` and `STRATA_GIVEBACK_MOVE=1 (...)` startup lines;
- one power.limit per start, and one across all starts;
- no engine restart line;
- speed within 15 % of the median of the B starts' speeds;
- `gb.json` with the planned args (sizes 128000,32000, full_reps 5);
- one run_id across starts;
- every planned start has `gb.json`.

A `CUDA error` or `restoring slot N failed` line: in an O start → **FAIL**; in a B start → **INCONCLUSIVE**.

**Verdict.** `==> decide FS (l7 + STRATA_CHECKS_FREE_DEFER=1 vs l6, full give-back over fresh starts): PASS / FAIL / INCONCLUSIVE`.

- **PASS** only if both sizes PASS and every other rule passes.
- **FAIL** if either size FAILs, or any other rule FAILs.
- **INCONCLUSIVE** otherwise.

**INFO (not judged).**

- The share of slow starts per side (start median > 262 ms at 128K), and the max per side.
- O − B per pair, per size.
- Per start and size: the p50 of total and copy_ms, and the per-rep total / copy_ms. On O starts also the split (lane / discard / rest) and the drop line (main_before, dropped, deferred, sync_freed, serve_ms).
- The per-start process-facts table: boot s, MemAvailable, Cached, AnonHugePages, HugePages total / free, VmRSS, VmPin, VmLck, HugetlbPages, smaps AnonHugePages (end), VRAM, PCIe at boot and end, thread masks.
- The per-start thread placement at each scored full. The serve thread is not named, so the serve candidates are the main thread plus the threads that carry the process name. For serve candidates vs `strata-stage*`, serve vs `strata-slotpark*` (slot capture), and slot capture vs stage: how many samples have them on the same CPU, on SMT siblings, or on one L3.
- A slow-vs-normal comparison (128K start median > 262 ms or not) of every numeric fact, of the placement rates, and of the PCIe links.

**What a PASS means for the deploy.** A PASS here, together with the l7 window's 86 PASS criteria (the gain among them), is the documented basis to deploy L7. **The l7 window's own decision stays INCONCLUSIVE.** Its summary is not rewritten.

## Deploy (`deploy-l7.sh`)

`deploy-l7.sh` accepts two kinds of evidence:

- **unchanged:** `REF_WIN` with exactly one `==> decide L7 ...` line, and that line is the L7 PASS line;
- **the alternative:** `REF_WIN=<l7 window> FS_WIN=<fs window>`, which must hold all of the following.
  1. `fs_summary.py --l7-ref REF_WIN/summary.md` checks the unabridged l7 summary:
     - exactly one decide L7 line, of the form `INCONCLUSIVE - inconclusive: <tags> (N criteria passed)`;
     - the tags are exactly the six `(drift) / (b'') / (b-on) full 32K / 128K give-back total`;
     - every judged line (`==> (`…) ends PASS, except exactly these six lines, each matched individually and once, ending INCONCLUSIVE;
     - no FAIL line;
     - the `(gain) ... PASS` line is present;
     - N equals the number of judged PASS lines.

     The real l7 window passes this check: 86 = 86.
  2. `fs_summary.py --fs-ref FS_WIN/summary.md` checks the fs summary: exactly one `==> decide FS (...)` line, and it is the PASS line; one `(bind) ... PASS` line; one well-formed `fs-binding:` line.
  3. The binding is this deploy's:
     - `o_exe_sha256` = the target exe's full sha256, the constant and the file on disk;
     - `b_exe_sha256` = the rollback exe's (l6) sha256 on disk;
     - `o_env` = `STRATA_CHECKS_FREE_DEFER=1`.
  4. After the target config is written (`fs_cfg_check`):
     - the target config equals every O start's `config.json`, and the l6 base config every B start's, apart from port, log and `STRATA_CONV_TIER_DIR`;
     - every start's recorded `exe_sha256` matches.
  5. The rest of the deploy is unchanged, including the check against `REF_WIN/L7ON/config.json`.

The dry run self-tests the alternative:

- the real l7 summary alone is refused;
- the real l7 summary plus a synthetic fs PASS is accepted;
- the same with fs INCONCLUSIVE, FAIL, or another O sha is refused;
- an l7 summary with one more INCONCLUSIVE line, or with a full give-back line FAILed, is refused;
- an L7 PASS line alone is accepted;
- the config binding accepts the window's configs and refuses an O start with another env or a B start on the l7 exe.

```
linux/perf3/deploy-l7.sh --dry-run
REF_WIN=linux/results/l7-window-20261205-153600 FS_WIN=linux/results/fs-window-<ts> linux/perf3/deploy-l7.sh --dry-run    # the full check, read only
REF_WIN=linux/results/l7-window-20261205-153600 FS_WIN=linux/results/fs-window-<ts> linux/perf3/deploy-l7.sh --detach     # needs "deploy ja"
```

## Known limits (written before the data)

- **Starts, not a cause.** Twelve fresh starts estimate how start-to-start spread is distributed; they do not remove it. If both sides have slow starts, the medians of start-medians compare the typical start. The INFO tables show whether slow starts share a thread placement, a memory state, a VRAM layout or a PCIe link state. They suggest causes; they do not prove one.
- **The CPU sample** is each thread's *last* CPU at one instant, a few ms after the give-back line. It is not where the thread ran during the give-back. A sleeping thread reports where it last ran.
- **PCIe link gen** drops at idle on these cards. Boot and end readings are taken at near-idle and can show a lower gen than under load. Today's readings were G0 / G1 gen3 x16 and G2 / G3 gen4 x8.
- **History.** The fulls run right after their warm-up. In the l7 window they ran after 6 T2 reps of the same conversation, with 2.8 s from the last T2 to the first full. The full itself (the request pair, the slot it ends in, the give-back) is unchanged, but the slot pool's history before it is shorter.
- **One box, one NUMA node.** The 3990X has 16 L3 groups of 4 cores (8 threads). The placement INFO reports L3 sharing too.
- **≥ 6 per side means all six.** One start that does not count on a side (for example a failed load or a missing full) makes that size INCONCLUSIVE. Six starts per side is the minimum Fable-5.2 #23719 asked for; the time cap allows no spare start.

## Commands

**Process-name hazard.** Other windows and deploys refuse while any process has a `window-<x>.sh` / `deploy-<x>.sh` name in its command line. So the window runs through a **neutral symlink**, and a real run refuses when its own command line carries such a name. Never spell the window script's name in a shell command around a window start. Read the journal in a separate call.

```
# once: the neutral symlink (the string is split so that no command line carries the script's name)
python3 -c 'import os; d="/run/user/1000/strata-fs"; os.makedirs(d, exist_ok=True); os.path.lexists(d + "/fs-go.sh") or os.symlink("/media/raid0/StrataQ38FN/linux/perf3/win" + "dow-fs.sh", d + "/fs-go.sh")'

# dry run (checks, configs, plan, every self-test; no GPU, no request to 8090 / 8091, no unit armed, no post)
EARLIEST_START=09:00 LATEST_END=22:30 /run/user/1000/strata-fs/fs-go.sh --dry-run

# real run (needs the owner's GPU-window approval; coordinate with the docs/bench session first; the conflict check waits up to
# 30 min for any strata-window* / *-restore / *-guard / strata-diagchain / strata-deploy* unit and any window- / deploy- process)
systemctl --user reset-failed strata-window-fs 2>/dev/null
systemd-run --user --unit=strata-window-fs --collect -p KillMode=mixed -p TimeoutStopSec=1200 \
  -p Environment=PATH=/usr/local/cuda-13.0/bin:/usr/local/bin:/usr/bin:/bin \
  --setenv=EARLIEST_START=09:00 --setenv=LATEST_END=22:30 /run/user/1000/strata-fs/fs-go.sh
# in a separate call:
journalctl --user -fu strata-window-fs
```

- **Time gate.** With `LATEST_END=22:30` the latest start is 21:15 (75-minute cap); the night cut 23:00 always holds.
- **Another window.** A queued spec window (`strata-window-spec`) is handled by the existing conflict machinery. This window waits up to `CONFLICT_WAIT_S` (30 min) for any `strata-window*` / `*-restore*` / `*-guard*` / `strata-deploy*` unit and refuses after that. While `strata-window-fs` is active, the other windows see it as a conflict. The dry-run self-test stubs a running `strata-window-spec` and its `spec-restore.timer` / `spec-guard.service` and checks that they are reported.
- **Symlink location.** `/run/user/1000` is a tmpfs: after a reboot, make the symlink again.

Results go to `linux/results/fs-window-<ts>/`:

- `summary.md`, `window.log` and `topology.json`;
- per start `config.json`, `arm.json` (with `exe_sha256`), `gate.json`, `speed.json`, `gb.json` (fulls with `cpu_sample`, plus `samples`), `fs.txt`, `facts-boot.json`, `facts-end.json`, `engine.log`, `engine.pid`, `boot_s`, `server.out`, `power.csv`, `power-load.csv`, `marks.txt`.

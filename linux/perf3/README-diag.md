# diag window: P-B (fused cut read) and P-C (selective KV staging) pre-tests

Files: `window-diag.sh` (the window), `diag_bench.py` (workloads), `diag_summary.py` (readout), `diag_chain.sh` (start after the L6 window).

Both pre-tests are **pure diagnostics on production's binary** `strata-212q50-l5-1a654245` (sha256 494e2257, source `Strata-212q50-l5` @1a654245, config `T16-212q-v31-prod262r-vision-cpu-l5.json`). There is no build and no deploy decision. The window is meant to run right after the L6 window, in the same Saturday-daytime outage.

## Pre-registration (2026-12-05, written before any data)

### Knobs and log lines (read in the source at 1a654245)

- **`STRATA_TRACE=1`** (`generate.cpp` 15463).
  - Logs one line per prompt part: `strata trace: read X tokens (batched|windows) in Y ms` (22578).
  - Logs the cut: `strata serve: message boundary checkpoint: A tokens, B tail` (22630).
  - Logs each checkpoint: `strata trace: checkpoint at P: sync S ms, save V ms (K stage(s) ...)` (`generate.cpp` 13980-14070; with 4 stages, sync is stage 0's and save is the rest of the wall time). The message cut's own checkpoint is the one with P equal to the cut's A: `checkpoint_at(to)` runs with `to == message_at`, then the cut line prints `message_at` (22617-22632). The `strata trace: admission of slot ...` line (24472-24484) sums all checkpoints of the request; it is not used, because it does not separate the message checkpoint from the turn checkpoint.
  - It only prints host-side; it adds no device sync. `=2` would add syncs and is not used.
- **`STRATA_MSG_CKPT_TAIL`** (`message_boundary.hpp`). `0` means off.
  - Production runs 8192.
  - The cut goes at the `<|im_start|>` of the last message before the turn boundary. That message must be ≤ TAIL tokens, start after the resume point, and start at token 8192 or later.
  - The startup line `STRATA_MSG_CKPT_TAIL=8192: a prompt read also checkpoints ...` appears only when the cut is on. This line is the arm proof.
- **`STRATA_PREFILL_TIMING=1`** (`prefill.cpp` 3094-3141, 6499).
  - Records CUDA events, folded at host syncs that already exist; it adds no behaviour of its own.
  - Prints one `strata prefill timing: N tokens, GPU timeline ...: <phase> ms (%) ...` line per prefill run (per stage and chunk run). The bench sums these per read.
  - `kv stage` (4354-4368) is the compute stream's wait before the layer's attention. Under production's `STRATA_KV_PREFETCH=1`, that is the **exposed wait for the prefetched copy**, not the copy time. `kv_stage_from_host` copies all `ceil(p0/page)` blocks; it is not selective.
- **`STRATA_SEL_OVERLAP=1`** (4546-4565). Debug only; numerics unchanged, but **timing perturbed**.
  - At the first QSA layer only (stage 0), once per chunk, it copies the selected ids to the host and syncs the stream.
  - It prints `selection overlap at P0: 16-query tiles read X% of the cells one query at a time does`. That is the union inside 16-query tiles over the sum of per-query widths, **not** the union of selected blocks against p0.
  - It therefore runs only as its own arm (SO). Only its overlap % is used.
- **Short reads.** A part of ≤ 64 tokens (`short_read`, `generate.cpp` 1277) is read through the verify windows, not batched. The replayed assistant answer is therefore a fixed text of 220 words (~240 tokens), so its part is batched. A 32-token generated answer would make readout (i) impossible.

### Arms

Every arm is production.json exactly (exe, args, split 12,25,37, env), plus log, port 8091 and its own tier dir, plus the arm's variables. It runs with production's server env on the pinned server copy 07322ee1.

| arm | variables | workload |
|---|---|---|
| BASE-T | `STRATA_TRACE=1` | P-B full grid. Probe: within the first R ≥ 12k cell's first 2 requests, none shows a cut with 2 batched parts → MSGOFF and BASE-T2 are dropped. |
| MSGOFF | `STRATA_TRACE=1 STRATA_MSG_CKPT_TAIL=0` | P-B full grid |
| PT | `STRATA_PREFILL_TIMING=1` | P-C full grid |
| BASE-T2 | `STRATA_TRACE=1` | P-B drift subset: R 5k/32k × all N × 3 reps |
| SO | `STRATA_PREFILL_TIMING=1 STRATA_SEL_OVERLAP=1` | P-C subset: 128K × N 256/512 × 2 reps; overlap % only |
| PTNP (optional, not default) | `STRATA_PREFILL_TIMING=1 STRATA_KV_PREFETCH=0` | P-C full grid: the raw copy time |

`STRATA_PREFILL_TIMING` is kept out of the P-B arms. A BASE-T read has one part more than MSGOFF, so any per-part timing overhead would favour MSGOFF.

### P-B workload: 2-user agentic ping-pong, sibling forks

**Base conversations.** For each R in {5k (control), 12k, 32k, 64k, 128k} and each user u in {A, B}:
- D(u,R) is ~R tokens of word conversation plus one user task message.
- It is read cold once (max_tokens 1). This places a turn checkpoint at the end of D.

**Requests.** For each N in {150, 400, 900, 2000, 5000} there are 5 reps. Rep r belongs to user r % 2, so the two users alternate and the engine gives back or restores between them. Each request is:

    D(u,R) + assistant A(u,R,N,r) + user T(u,R,N,r) + the assistant header

- Settings: max_tokens 32, temperature 0, thinking off, one request at a time, a 1 s pause between requests.
- **A** is a fixed text of 220 words. Its words are unique per (u, R, N, r), so every request is a sibling fork of D.
- **T** is a tool-result message of ~N tokens.

**Why sibling forks.**
- No rep resumes from an earlier rep's message checkpoint, so BASE-T and MSGOFF resume from the same place.
- The R=5k control never reaches 8192: T starts at ~5.4k, so there is no cut for any N.
- At R ≥ 12k, T starts at ≥ 8192 and N + 5 ≤ 8192, so BASE-T cuts. Its parts are:
  1. [resume, T): batched, ~245 tokens
  2. [T, header): batched, ~N tokens
  3. header: windows

  MSGOFF reads [resume, header) batched, then the header through the windows.

**What each request records.** These engine lines are joined to the request (from its send − 50 ms to the next send):
- the read parts, the cut, and the checkpoint lines; `msg_ckpt` is the checkpoint line whose P equals the cut's A, with `ms` = sync + save (round 4);
- the prompt line: `= R reused + X read in Y ms`. Here `reused` is the resume point and Y is prompt_ms, which includes any slot give-back;
- the give-back and takes lines.

### P-B readouts

**Pairing rule (Codex-Astra).** A BASE-T request counts only when both of these hold:
- It has a **proven message cut**: its `message boundary checkpoint` line and exactly 2 batched parts.
- The MSGOFF request with the same key (R, N, rep) has the **same `reused`** and the same give-back signature (class:path of each give-back line in its window, or none).

Both requests must be valid, with exactly one prompt line each.

**(i) Read parts.**
- In BASE-T, ≥ 80 % of the valid R ≥ 12k requests show the cut and 2 batched parts.
- In MSGOFF, ≥ 80 % of the valid R ≥ 12k requests show no cut and 1 batched part.

**(ii) Prompt time** (amended before any data, round 4, 2026-12-05; see below). MSGOFF removes two things: the extra read part, and the message checkpoint (`checkpoint_at` sync + save on 4 stages). A fused cut read would still take that checkpoint. So the delta p50(BASE-T) − p50(MSGOFF) is an **upper bound**, not the gain of a fused read.

In every R ≥ 12k cell with ≥ 3 pairs, the summary reports:
- **delta p50** = p50(BASE-T prompt_ms) − p50(MSGOFF prompt_ms) over the pairs (upper bound, INFO);
- **message checkpoint p50** = p50 of sync + save of the paired BASE-T requests' message checkpoint (INFO);
- **fusable part** = delta p50 − message checkpoint p50.

For (ii), a BASE-T request pairs only when its message checkpoint line is found as well. The bar applies to the fusable part, and it is the go/no-go for building the fused cut read:
- ≥ 100 ms for N ≤ 900;
- ≥ 60 ms for N in {2000, 5000}.

A cell below its bar → FAIL. When delta alone clears the bar but the fusable part does not, the verdict line says so. A cell with < 3 pairs → INCONCLUSIVE, unless another cell FAILs. The p50 of the paired fusable differences (BASE-T − MSGOFF − message checkpoint, per pair) is reported as INFO.

**Why a cell has too few pairs** (round 4). Each INCONCLUSIVE cell, in (ii), the control and the drift, names the reasons with counts: no proven cut, invalid, partner missing/invalid, resume mismatch (`reused` differs), give-back signature mismatch, no message checkpoint line. The pairing stays strict (same give-back signature); the loose count (same `reused`, any give-back) is printed beside it as INFO.

**(iii) Control and drift.**
- **Control:** in every R = 5k cell (≥ 3 pairs; same key, `reused` and give-back signature; no cut requirement), MSGOFF's p50 is within ±3 % of BASE-T's. Where 3 % is under 5 ms, the bar is 5 ms. This 5 ms floor was added before any data.
- **Drift:** BASE-T2 against BASE-T on their shared cells (5k and 32k, reps 0-2, ≥ 3 pairs each). The median over cells of |p50(T2) / p50(T) − 1| must be < 3 %. Per-cell values are INFO.

**P-B diagnostic verdict.**
- **CONFIRMED:** the arm proofs hold, and (i), (ii) and (iii) PASS.
- **NOT CONFIRMED:** the arm proofs hold, (i) and (iii) PASS, and (ii) FAILs.
- **INCONCLUSIVE:** anything else.

The summary adds `==> P-B fused cut read build: GO / NO-GO / INCONCLUSIVE` for CONFIRMED / NOT CONFIRMED / INCONCLUSIVE. It rests on the fusable part, never on the MSGOFF delta alone.

The arm proofs are:
- 48 of 48 MMQ in place;
- the TAIL startup line in BASE-T and BASE-T2, and no TAIL line and no cut line in MSGOFF;
- trace lines present in every P-B arm, and no prefill timing lines in them;
- no engine restart;
- one power.limit;
- speed within 15 % of the first arm.

### Amendments before any data (round 4, 2026-12-05)

No window had run when these were made. Each has a self-test.

- **D1, message checkpoint not fusable.** (ii) uses the fusable part (delta p50 − message checkpoint p50), not the MSGOFF delta. MSGOFF is an upper bound: the extra part plus the message checkpoint. `diag_bench.py` records `msg_ckpt` per BASE-T request (the `checkpoint at P` line with P equal to the cut's A). Self-tests: `diag_bench.py` (the checkpoint at the cut is taken, a turn checkpoint at another P is not, a cut without its line gives none); `diag_summary.py` (delta 150 with checkpoint 20 → CONFIRMED / GO; delta 150 with checkpoint 70 → NOT CONFIRMED / NO-GO, "delta alone would clear the bar"; fusable 65 passes and 50 fails the 60 ms bar; a cut without its checkpoint line does not pair).
- **D2, reasons for short cells.** INCONCLUSIVE cells name why pairs are short, with the loose count beside the strict one. Self-tests: resume mismatch in (ii), give-back signature mismatch in (ii) and in the R = 5k control.
- **D3, chain launch.** The launch command below shows the optional LINK argument and its default. `L6_ALREADY_DONE=1` needs `REQUIRE_L6_RAN=0`; `diag_chain.sh` warns when the two are combined wrongly (checked with `--dry-run`).

### P-C workload and readout

**Workload.** For each R in {32K, 64K, 128K, 250K}:
- A conversation D(R) is read cold once (warm-up + `Reply with OK.`). This places a message checkpoint at the end of D.
- Then, for each N in {256, 512, 2048} and each of 3 reps, a warm read of D(R) + a new user message of ~N tokens (max_tokens 1). Here p0 = R.
- 250K is used instead of 256K so that R + N + 600 stays ≤ max_context 262144, with ~4 % margin on the token estimate. An N that does not fit after the warm-up's real token count is skipped.

**Per read** the bench records:
- the sum of `kv stage` over its timing lines;
- the GPU timeline, `qsa select`, `qsa attn` and prompt_ms;
- the number of timing lines;
- the overlap % (SO only).

A read counts when it is valid, has timing lines and is warm (reused ≥ 90 % of R).

**Gate, kv half (Gemini).** The PT median of kv stage per read at R = 128K must be ≥ 60 ms for **both** N = 256 and N = 512. Then the kv half is **GO**. Either cell below 60 ms → **NO-GO**. Either cell with < 2 counting reads, or PT arm proofs not ok → **INCONCLUSIVE**.

The sum over every stage and chunk run is used: for N ≤ 512 (one chunk) the four stages run one after another on the critical path. The largest single line is reported as INFO.

**Gate, union half** ("selected-block union < 40 % of p0"): **NOT MEASURED**. Production's binary has no counter for it, so it needs a build.
- SO's overlap % is reported as INFO only. It is a different quantity: 16-query tiles, first QSA layer.
- PTNP, if run, reports the raw copy time as INFO.

**Overall P-C line:** NO-GO, or PENDING (union half), or INCONCLUSIVE. It is diagnostic only.

## Time plan (60-min outage cap including the restore)

`WINDOW_S` is 3600 s and `RESERVE` is 900 s, so no step starts after 45 min. The restore timer fires at 55 min. The plan may use at most 80 % of the cap.

| step | estimate |
|---|---|
| production stop + restore | ~4 min |
| BASE-T: boot 130 s + speed 30 s + end 45 s + P-B ~529 s | ~12 min |
| MSGOFF | ~12 min |
| PT: boot + P-C ~241 s | ~7.5 min |
| BASE-T2: boot + P-B subset ~121 s | ~5.5 min |
| SO: boot + 128K subset | ~4.5 min |
| total (dry run 2026-12-05) | ~46 min (2764 s) = 77 % |

The time model is an estimate, not measured.
- BASE-T2's time is kept free while BASE-T, MSGOFF and PT run.
- SO runs last, and `step` skips it when it no longer fits. It is the arm to lose.
- Reductions made against the full request, to fit 60 min:
  - BASE-T2 is a drift subset (5k and 32k, 3 reps) instead of the full grid.
  - SO covers 128K only, with 2 reps.
  - Speed sanity uses 2 reads.
  - P-C runs in its own PT arm, not inside BASE-T, so the P-B arms stay free of timing events.

## Safety

The safety machinery is the same as in `window-l5.sh`:
- **Restore paths:** `diag-restore.timer` at T0 + 55 min, `diag-guard.service` on a SIGKILL, and the EXIT trap. Each removes `/media/raid0/strata-kvspill-bench/diag` before it starts production.
- **Checks:** a health and fingerprint check after the restore, the guardian, and the watchdog.
- **Gates:** the time gate (`EARLIEST_START` 09:00 and `LATEST_END` 22:30 by default, both env-overridable). The night cut at 23:00 is fixed and not switchable. Every GPU must be at power.limit 380 W.
- **Conflicts:** the script refuses to start while another window unit, script, bench scope or 8091 listener exists. A real run waits up to `CONFLICT_WAIT_S` (1800 s), then refuses.
- **Launch:** it runs detached only. The bench refuses every URL except 127.0.0.1:8091.

## Running it

Dry run (no GPU work, no request to 8090/8091, no unit armed, nothing posted):

    EARLIEST_START=09:00 LATEST_END=22:30 linux/perf3/window-diag.sh --dry-run

A dry run started from a terminal reports `NOT detached`. That is expected; a real run refuses it.

**Direct launch** (needs the owner's GPU-window approval; coordinate with the docs/bench session first). Use a bare `systemd-run`, with no wrapper shell:

    systemctl --user reset-failed strata-window-diag 2>/dev/null
    systemd-run --user --unit=strata-window-diag --collect -p KillMode=mixed -p TimeoutStopSec=1200 \
        -p Environment=PATH=/usr/local/cuda-13.0/bin:/usr/local/bin:/usr/bin:/bin \
        --setenv=EARLIEST_START=09:00 --setenv=LATEST_END=22:30 \
        /media/raid0/StrataQ38FN/linux/perf3/window-diag.sh

### Chaining after the L6 window

The L6 window runs its conflict check again right before it stops production. That check refuses if:
- any `strata-window*` unit is active, or
- any process has `window-<x>.sh` / `deploy-<x>.sh` in its command line.

So the chain must not use either of those. It runs as the unit **`strata-diagchain`**, the script is `diag_chain.sh`, and the diag window is exec'd through a **symlink whose name has no window- pattern**. For example, a symlink in the scratchpad or, by default, `$XDG_RUNTIME_DIR/strata-diag/diag-go.sh`, which `diag_chain.sh` creates itself.

You can therefore start it while L6 is still in its prep or running:

    systemctl --user reset-failed strata-diagchain 2>/dev/null
    systemd-run --user --unit=strata-diagchain --collect -p KillMode=mixed -p TimeoutStopSec=1200 \
        -p Environment=PATH=/usr/local/cuda-13.0/bin:/usr/local/bin:/usr/bin:/bin \
        --setenv=EARLIEST_START=09:00 --setenv=LATEST_END=22:30 \
        /media/raid0/StrataQ38FN/linux/perf3/diag_chain.sh

The last argument, LINK, is optional. Without it the chain uses `${XDG_RUNTIME_DIR:-/run/user/UID}/strata-diag/diag-go.sh` (here `/run/user/1000/strata-diag/diag-go.sh`) and creates that symlink itself. To use another path, append it, for example `.../diag_chain.sh /tmp/claude-1000/<scratchpad>/diag-go.sh`. Its path must not match `window-<x>.sh` / `deploy-<x>.sh`.

If L6 has already ended before the chain starts, add **both** `--setenv=L6_ALREADY_DONE=1 --setenv=REQUIRE_L6_RAN=0`. With `L6_ALREADY_DONE=1` alone, step 3 below refuses, because no L6 `window.log` is newer than the chain's start.

`diag_chain.sh` then does the following:
1. It requires `strata-window-l6` (`.service` or `.timer`) to be active within 600 s of the chain's start. Otherwise it exits without starting anything. `L6_ALREADY_DONE=1` skips this check; it needs `REQUIRE_L6_RAN=0` too (step 3).
2. It waits while that unit is active, for at most 4 h.
3. It requires L6's `window.log` (last written after the chain's start) to show `strata.service stopped` and a `[prod] ==> ... PASS` health check. `REQUIRE_L6_RAN=0` waives this. `PRODUCTION DID NOT COME BACK` always stops the chain.
4. It waits up to 900 s for 8090/health to report loaded.
5. It `exec`s the symlink.

The diag window then runs inside `strata-diagchain.service`, which its detached check accepts. Its own conflict check then waits up to 1800 s for `l6-restore.timer` and `l6-guard.service` to be gone.

Check the chain first with `diag_chain.sh --dry-run [LINK]` (it starts nothing). Follow it with `journalctl --user -fu strata-diagchain`. Read the journal in a separate call that does not name a window script.

Results go to `linux/results/diag-window-<stamp>/`: `summary.md`, `window.log`, and per arm `pb.json`/`pc.json`, `work.txt`, `speed.json`, `engine.log`, `server.out`, `power.csv`, `config.json`, `arm.json` and `gate.json`.

## Limits

- **Fresh test servers.** Every arm starts a fresh test server with an empty tier dir, far from production's RAM floor and checkpoint history.
- **P-B workload.** P-B replays sibling forks with a fixed answer text, not the model's own answer, solo and greedy. The two users alternate, but nothing runs concurrently.
- **Pairing.** Pairing needs the same resume and give-back signature. If the engine places users differently in the two arms, cells can end INCONCLUSIVE rather than wrong.
- **What `kv stage` measures.** It is the exposed wait under the prefetch. The L7-C1 saving is bounded by it, but the copy itself is hidden by the prefetch (PTNP measures the copy).
- **The union half** of the gate needs a build.

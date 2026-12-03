# S0a: cost of one read switch (park + resume), from existing logs only

2026-12-03. Read-only: no requests, no GPU, no restarts. Sources:

- production engine log `Strata/strata-unsloth-ud-iq4_xs.log` (all engines since Oct; the numbers marked "prod" are engine
  `strata-212q50-8b46bbdf`, prod until 2026-12-03 03:58; the current p1pace engine has 0 yields in prod so far)
- bench windows `linux/results/{decide2-window-20261203-031250,decide-window-20261203-020929,p0-window-20261203-001204}/*/engine.log`
  (engines p1pace-43299e95, 8b46bbdf, p2host; a quiet box, 4-8 decoding streams)
- `linux/results/reads2/*.log` (STRATA_TRACE, engine g3-1441j, Oct) for drain-per-line timings
- code: `Strata-212q50-p1pace/src/program/generate.cpp` (line numbers below)

Scripts (own code, written for this): `parse_switch.py` (log -> CSV), `fit_park.py`, `match.py`, `byeng.py`, `analyze.py`.
Data: `events-prod.csv` (2658 parks, 234k givebacks, 409k takes, 45k overlapped reads), `events-windows.csv`
(123 parks, all matched to their resume).

Production flags relevant here (`linux/configs/production.json` env + engine args): `STRATA_PIPE_OVERLAP=1`,
`STRATA_PIPE_BYIELD_NODRAIN=1`, `STRATA_SLOT_COPY_DIRECT=1` + `STRATA_SLOT_COPY_BATCHSYNC=1`, `STRATA_SLOT_PARK=1`,
`STRATA_SPEC_LANES=4`, `STRATA_MSG_CKPT_TAIL=8192`, `--prompt-cache-every 8192 --prompt-cache 12`, `--batch 12`.

## 1. What happens on one switch (code)

Park (the long read gives way at prefix q):

1. The overlapped read stops at a chunk boundary, then `pipe_drain()` (generate.cpp:21386) waits for every in-flight
   decode group. Logged as `overlapped read of ... (drain X ms)`.
2. `yield_finish` -> `park_yield` (21441 -> 20931 -> 20870), on the main thread. Nothing calls `pump()` meanwhile, so
   **every decoding slot (all groups, and the lanes) stalls** for the whole step:
   - `slot_park_put` (17067): waits for the async capture of the conversation the slot held, then puts it in the cache
   - `park_slot`, then `copy_to_slot(ys, q tokens)` (16128). In prod that is `direct_slot_copy` (16095): `sync_all()` =
     `cudaDeviceSynchronize` on all 4 GPUs before **and** after the K/V copies (16109, 16125), plus the MTP drafter K/V
     and lane drafter copies with more device syncs
   - **a copy of every checkpoint of the read** into the slot: `sl.checks.push_back(c)` (20911-20914; the same in the
     upstream `give_way`, 21671-21674). A checkpoint holds the GDN state etc. on the host, "~30 MB a stage"
     (`include/strata/core/conversation_cache.hpp:27-34`), 4 stages.
   - logged as `gives way at q of n tokens; slot s holds it (copied in Z ms, STRATA_READ_YIELD)` (20937); Z covers
     all of step 2.

Resume (the server sends the long request again):

3. The `BGEN` line drains the groups first (18705-18713; `STRATA_PIPE_BYIELD_NODRAIN` only skips this for `BYIELD`).
   With lanes running, `lane_drain()` too (18690).
4. `copy_from_slot` (16212): the same `direct_slot_copy` with `sync_all` before and after. The checkpoints **move**
   back (`move_cks`, 19951-19985). Logged as `slot s gave back q tokens of this conversation (all it holds) in Z ms` (20049).
5. A new overlapped read of [q, n) starts (its startup cost is not logged separately: see 4.).

The short request's own admission (drain + read + `takes` copy) is not counted: it costs the same with or without the switch.

## 2. Copy cost model (measured)

### 2a. Park copy: checkpoint copies, not K/V

A linear fit in tokens is poor; a step model in the number of checkpoints fits almost exactly.
n_ck(q) = min(floor(q / 8192), 12) (one periodic checkpoint every 8192 tokens, at most 12 kept).

| data | fit | residuals |
|---|---|---|
| bench, p1pace (n=95) | `C_park = 4.3 + 61.4 * n_ck` ms | sd 5.9, MAD 1.2, p90 \|r\| 4.1 ms |
| bench, p1pace, + tokens (n=95) | `2.0 + 55.5 * n_ck + 0.71 * q/1000` ms | sd 5.8, MAD 0.8 |
| bench, 8b46bbdf (n=23) | `4.6 + 61.3 * n_ck` | sd 2.2, MAD 1.8 |
| (for comparison) linear `a + b*ktok`, p1pace | `-18.3 + 7.37 * ktok` | sd 13.4, MAD 7.0 (worse) |
| prod, 8b46bbdf (n=2078) | median per n_ck: 5 / 70 / 132 / 193 / 256 / 318 / 383 / 446 / 530 / 572 / 626 / 701 / 758 ms for n_ck = 0..12; then 767-870 ms for q = 104k-221k | residual vs the bench model: p50 +5.7, p90 +114, p99 ~+390 ms; 29 % of prod parks are > 50 ms over the model, 13 % > 100 ms |

Medians per n_ck, bench p1pace: n_ck=0 4.5 ms; 1: 66.2; 2: 127; 3: 188; 4: 252; 5: 313; 6: 370; 10: 621 ms (62 ms per checkpoint).
STRATA_TRACE confirms this on its own: `admission ... checkpoint copy 62.5` versus `checkpoint copy 0.0 (moved)`
(reads2 logs, `strata trace: admission of slot ...`).

**Model:** `C_park(q) = 4.5 + 62 * min(floor(q/8192), 12) + ~0.7 * q/1000` ms (bench, ±2 ms).
In prod add a load-dependent extra time: about +6 ms at the median and about +110 ms at p90.
Above 96k tokens the cap of 12 checkpoints holds the cost at roughly 760-870 ms in prod.
Prod parks were at q of p10 11k, p50 39k and p90 157k tokens, so a typical prod park costs 300-800 ms.

### 2b. Resume copy (giveback, slot -> main; checkpoints move)

| data | fit / distribution |
|---|---|
| bench p1pace, matched to its park (n=95) | p50 34.4, p90 64.6, max 138 ms; `36.7 + 0.05*ktok` (sd 31, about flat) |
| bench 8b46bbdf (n=23) | p50 32.4, p90 44.8 ms |
| prod 8b46bbdf, matched (n=2070) | `C_back = 114 + 0.89 * q/1000` ms (sd 59, MAD 28); p50 170, p90 266, max 739. By q: <8k 135, 8-16k 148, 16-32k 161, 32-64k 175, >64k 232 ms |
| older engines (g3-1441j etc., prod, n=574) | `8.7 + 0.80*ktok`; p50 23 ms |

### 2c. Reference: admission copy `slot N takes T tokens` (main -> slot, the same copy, without a checkpoint copy)

`C_take = 4.4 + 0.77 * T/1000` ms (bench p1pace, n=1239, MAD 2.5, p95 |r| 7.9). In prod (8b46bbdf, n=241,874) it is
`18.9 + 0.76*ktok` (MAD 7.9). So **the pure K/V copy costs about 0.75 ms per 1k tokens** for all 4 GPUs. Everything above
that in a park is the checkpoint copy. Everything above it in a prod resume is a fixed extra of about 100 ms
(see confidence).

## 3. Drain cost (measured)

| drain | where | value |
|---|---|---|
| end of the overlapped read, just before the park | `overlapped read ... (drain X ms)` directly before `gives way` | bench p1pace p50 11.5, p90 16.6 ms (n=57); prod 8b46bbdf p50 12.7, p90 18.0 ms (n=1570); all prod overlapped reads of that engine p50 10.1, p90 16.8 |
| drain for the resume's BGEN | `strata trace: drain for BGEN: k groups in flight, X ms` (reads2, older engine) | 4 groups in flight: p50 24.5, p90 26.3, max 39.5 ms (n=994); 1 group: p50 23.0, p90 38.6 |
| BYIELD with a drain (for reference; prod skips it via NODRAIN) | same trace | 4 groups: p50 26.4 ms |

A drain is a partial stall, not a full one: the windows already in flight still finish and emit tokens, but no new
window starts, and the 4-stage pipeline then has to refill (inferred). Counting the full drain time as a stall is an
upper bound. Counting half of it is the more likely value.

## 4. Decode stall per switch, and how many slots stall

- **Which slots stall:** all decoding slots, in every group and in the lanes. The park copy and the giveback run on the
  engine's main thread between `pump()` calls, and each `sync_all` waits for the whole device on all 4 GPUs (code, see 1.).
  There is no per-token timestamp data that shows this directly: `multiturn.jsonl` and `sweep.requests.jsonl` only have
  t_first/t_end, and `join.json` has max_gap_s but no yields happen in that scenario.
- **How many are decoding at a switch** (inferred): D_ref, the aggregate decode rate the engine logs at each overlapped
  read, was p10 181, p50 308, p90 405 rows/s at prod yields (8b46bbdf, n=1570) and p50 348 in the bench. The bench gives
  83.7 tok/s per stream with 4 streams (335 agg) and 55.5 per stream with 8 (444 agg) (`decide2.../NEW/s2.txt`, `s2x8`).
  That puts **about 4-8 decoding slots** at a typical prod switch.
- **Decode lost per switch** = T_switch x D_ref. For prod yields this was **p50 123 rows, p90 296 rows** (aggregate),
  which is about T_switch of wall time taken from every decoding stream.
- Not measured: the startup of the resumed overlapped read (plan and first windows) and the lane drain on the BGEN.
  Both add to the cost, so the totals below are lower bounds on those parts.

## 5. Total cost per switch as a function of the read prefix q

T_switch(q) = drain_park + C_park(q) + drain_bgen + C_back(q)

**Bench (quiet box), p1pace:**

    T_bench(q) ≈ 11.5 + (4.5 + 62*n_ck(q) + 0.7*q/1000) + 24.5 + 35
               ≈ 76 + 62*min(floor(q/8192),12) + 0.7*q/1000   [ms]

**Prod (loaded, 8b46bbdf), medians:**

    T_prod(q) ≈ 12.7 + (10 + 62*n_ck(q) + 0.7*q/1000) + 24.5 + (114 + 0.89*q/1000)
              ≈ 161 + 62*min(floor(q/8192),12) + 1.6*q/1000   [ms]   (p90: add ~+200 ms)

The measured sum over the 2064 matched prod switches (drain before the park + park + 24.5 ms + resume giveback):

| q | n | T p50 | T p90 | park p50 | resume p50 |
|---|---|---|---|---|---|
| < 8k | 114 | 169 ms | 195 | 5 | 136 |
| 8-16k | 251 | 253 | 310 | 70 | 148 |
| 16-32k | 540 | 343 | 413 | 182 | 161 |
| 32-64k | 479 | 522 | 815 | 322 | 175 |
| 64-96k | 217 | 877 | 1015 | 662 | 204 |
| >= 96k | 463 | 1086 | 1209 | 810 | 253 |
| all | 2064 | **464 ms** | **1108** | | |

Mean 594 ms, p99 1325 ms. **The advisors' 0.25 s per switch is too low for prod.** A real switch costs about 0.17 s at
q < 8k, about 0.5 s at q around 40k (the prod median) and about 1.1 s at q >= 96k. For every decoding slot this is a full
stall of that length (minus part of the drains).

What a rebuild (P3/P4: read in place, no park copy, no drain or device sync) would remove: C_park and C_back in full, and
most of the two drains, which is nearly all of T_switch. One cheaper lever stays inside the engine: in `park_yield`
(20911-20914) the checkpoints are **copied** (62 ms each) while the resume **moves** them. Moving them, or capping how
many go along, would remove 62*n_ck, which is 60-75 % of T_prod for q >= 16k. Whether the main session needs its own
copies after a cancelled read (for parking it in the conversation cache) has to be checked first. This is a hypothesis,
not measured.

## 6. Confidence per number

| number | status | basis |
|---|---|---|
| 62 ms per checkpoint copied at a park, 4.5 ms base | **measured**, high (MAD ~1 ms, 118 bench + 2078 prod parks, 3 engines; confirmed by the trace's `checkpoint copy 62.5`) | log lines `gives way ... copied in` |
| K/V copy 0.75 ms per 1k tokens | **measured**, high (1239 bench + 240k prod `takes`) | `slot N takes T tokens (copied in Z ms)` |
| resume giveback: bench 35 ms, prod 114 + 0.89/ktok | **measured**, medium (prod sd 59 ms; the cause of the prod extra is inferred) | `gave back ... (all it holds) in Z ms`, matched to its park by slot and q |
| prod extra over bench (+~100 ms on the resume, park residual p90 +114 ms) | measured size, **inferred cause**: `sync_all`/`cudaDeviceSynchronize` also waits for other streams' work in prod (async park captures STRATA_PARK_CAPTURE, KV prefetch, the slot-park capture threads). Not verified | |
| drain before the park, 10-13 ms p50 | **measured**, high | `overlapped read ... (drain X ms)` |
| drain for the BGEN, 24.5 ms (4 groups) | **measured on an older engine** (g3-1441j trace, Oct); carrying it to p1pace is **inferred**, medium | `strata trace: drain for BGEN` |
| every decoding slot stalls for park and giveback | **inferred from code**, high (main thread, no pump, device-wide syncs); no token-gap data with a yield exists | generate.cpp 16095-16126, 20870-20942, 21386/21441, 18705-18713 |
| a drain is a partial stall (about half) | **inferred**, low | |
| 4-8 slots decoding at a prod switch | **inferred** from D_ref and the per-stream rates, medium | |
| rows lost per switch p50 123 / p90 296 | product of the measured T and the logged D_ref; rows, not tokens | |
| startup of the resumed read, lane drain | **not measured** (both add to T) | |
| prod numbers for the current p1pace engine | **not available**: 0 prod yields since 03:58; the 8b46bbdf numbers stand in (same copy and checkpoint code; the bench gives the same park model for both engines) | |

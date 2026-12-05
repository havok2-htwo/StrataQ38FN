# L6s window summary (SIBLING ONLY) l6s12051249
(l6s, --sib-only: judged are the sibling rules (sib-n / sib-decidable / sib-path / sib-ttft / sib-identity), the (c) sibling move/same-slot pair, (path) and (a) on the 32K full-control block of the timed arms (l6s round 3, the l6 window's rules unchanged) and global validity (MMQ 48 of 48, power.limit, no restart, startup lines, slot-restore / CUDA errors); (path) / (a) at other sizes, (b), the T2 / full-A parts of (c) and speed are not part of this window)

arms run: BASE L6 BASE2 VL6 HBASE; planned: BASE L6 BASE2 VL6 HBASE

## Validity per arm
arm | MMQ in place | GIVEBACK_DIRECT startup | GIVEBACK_MOVE startup | power.limit | restarts | speed tok/s (vs BASE) | setup valid | slot restore failed | CUDA error
--- | --- | --- | --- | --- | --- | --- | --- | --- | ---
BASE | (48, 48) | (1, 0, 1) | None | [380] | 0 | - (-) | 0/0 | 0 | 0
L6 | (48, 48) | (1, 0, 1) | on | [380] | 0 | - (-) | 0/0 | 0 | 0
BASE2 | (48, 48) | (1, 0, 1) | None | [380] | 0 | - (-) | 0/0 | 0 | 0
VL6 | (48, 48) | (1, 0, 1) | on | [380] | 0 | - (-) | 0/0 | 0 | 0
HBASE | (48, 48) | (1, 0, 1) | None | [380] | 0 | - (-) | 0/0 | 0 | 0
==> slot restore failed L6: 0 'restoring slot .. failed' line(s), reference 0 (max of BASE / BASE2) PASS
==> slot restore failed VL6: 0 'restoring slot .. failed' line(s), reference 0 (HBASE) PASS

## 32K full-control block (l6s round 3; timed arms, before the sibling cell: 'in X ms' p50 / p95 over the own-checkpoint fulls)
arm | block | n own (all valid) | moved | total p50 / p95 | copy p50 | A TTFT p50 ms
--- | --- | --- | --- | --- | --- | ---
BASE | 12 of 12 run | 12 (12) | 0 | 128.0 / 134.0 | 37.2 | 269.0
L6 | 12 of 12 run | 12 (12) | 12 | 79.0 / 83.4 | 38.5 | 269.0
BASE2 | 12 of 12 run | 12 (12) | 0 | 129.7 / 136.0 | 38.8 | 269.0


## Decision lines
==> (path) L6 32K full block: 12 of 12 own-checkpoint full controls moved (100.0 %, want >= 90 %; block 12 of 12 run) PASS
==> (path) BASE 32K full block: 0 of 12 own-checkpoint full controls moved (want 0: copied; block 12 of 12 run) PASS
==> (path) BASE2 32K full block: 0 of 12 own-checkpoint full controls moved (want 0: copied; block 12 of 12 run) PASS
==> (a) 32K full block: L6 p50 79.0 ms vs BASE 128.0 / BASE2 129.7 ms (-48.9 ms vs the faster; own-checkpoint n 12/12/12; drift 1.4 %): want <= min - 40 = 88.0 ms PASS
==> info checkpoint timing BASE: capture stopped capture_ms p50 22.2 (n 36), discard_ms p50 0.0 (n 110), checkpoint-pool lines 0 INFO
==> info checkpoint timing L6: capture stopped capture_ms p50 24.4 (n 36), discard_ms p50 0.0 (n 110), checkpoint-pool lines 0 INFO
==> info checkpoint timing BASE2: capture stopped capture_ms p50 23.1 (n 36), discard_ms p50 0.0 (n 110), checkpoint-pool lines 0 INFO
==> info checkpoint timing VL6: capture stopped capture_ms p50 62.4 (n 8), discard_ms p50 0.0 (n 25), checkpoint-pool lines 0 INFO
==> info checkpoint timing HBASE: capture stopped capture_ms p50 57.5 (n 8), discard_ms p50 0.0 (n 25), checkpoint-pool lines 0 INFO
==> (c) identity VL6 vs HBASE sibling A2 (reply sha256): 4 of 4 expected keys equal (4 pairs) PASS
==> (c) hash HBASE vs VL6 sibling A2 (STATE_HASH, every field but mtp, ple_prev included): 4 of 4 expected keys equal (4 pairs) PASS
==> (c) identity VL6 vs HBASE sibling A3 (reply sha256): 4 of 4 expected keys equal (4 pairs) PASS
==> (c) hash HBASE vs VL6 sibling A3 (STATE_HASH, every field but mtp, ple_prev included): 4 of 4 expected keys equal (4 pairs) PASS
==> (c) sibling move/same-slot pair VL6 / HBASE: 4 counted pair(s) with HBASE A2 slot-turn-same-slot and VL6 A2 cache-restore, both at or past q_est (9K rep 0, 9K rep 1, 32K rep 0, 32K rep 1), 2 complete at >= 32K (want >= 1); A2 / A3 reply sha256 + STATE_HASH (every field but mtp, ple_prev included, |dL| <= 2) equal on every pair PASS
==> (c) path under test VL6 / HBASE: VL6 4 of 4 own-checkpoint full give-backs moved (want >= 1), HBASE 0 of 4 moved (want 0), VL6 counted sibling reps with A2 from cache-restore 4 (want >= 1) PASS
==> info (sib) 9K BASE: 6 of 6 reps counted (step 1 valid 6, C errors 0; moved 0), A parked after C 6; A2 sources slot-turn-same-slot:6; A2 prompt_ms p50 376.0, A2 TTFT p50 all sources 396.3, A3 TTFT p50 186.8 / prompt_ms p50 166.5 ms INFO
==> info (sib) 9K BASE2: 6 of 6 reps counted (step 1 valid 6, C errors 0; moved 0), A parked after C 6; A2 sources slot-turn-same-slot:6; A2 prompt_ms p50 375.5, A2 TTFT p50 all sources 395.3, A3 TTFT p50 186.6 / prompt_ms p50 166.0 ms INFO
==> info (sib) 9K L6: 6 of 6 reps counted (step 1 valid 6, C errors 0; moved 6), A parked after C 6; A2 sources cache-restore:6; A2 prompt_ms p50 348.0, A2 TTFT p50 all sources 368.4, A3 TTFT p50 189.7 / prompt_ms p50 169.0 ms INFO
==> info (sib-depth) 9K BASE: A2 reused - q_est by source: slot-turn-same-slot: n 6, at/past q 6, d +0/+0/+0 (min/p50/max) INFO
==> info (sib-depth) 9K BASE2: A2 reused - q_est by source: slot-turn-same-slot: n 6, at/past q 6, d +0/+0/+0 (min/p50/max) INFO
==> info (sib-depth) 9K L6: A2 reused - q_est by source: cache-restore: n 6, at/past q 6, d +0/+0/+0 (min/p50/max) INFO
==> info (sib-depth) 9K VL6: A2 reused - q_est by source: cache-restore: n 2, at/past q 2, d +0/+0/+0 (min/p50/max) INFO
==> info (sib-depth) 9K HBASE: A2 reused - q_est by source: slot-turn-same-slot: n 2, at/past q 2, d +0/+0/+0 (min/p50/max) INFO
==> (sib-n) 9K: counted sibling reps (step 1 valid, C ok, A2 / A3 ok) BASE 6 / L6 6 / BASE2 6 (want >= 5 each; below 32K info only) PASS
==> (sib-decidable) 9K BASE: A2 from slot S_A's turn checkpoint (at or past q_est) in 6 of 6 counted reps (100 %, want >= 70 %; below 32K info only) PASS
==> (sib-decidable) 9K BASE2: A2 from slot S_A's turn checkpoint (at or past q_est) in 6 of 6 counted reps (100 %, want >= 70 %; below 32K info only) PASS
==> (sib-path) 9K L6: A2 from cache-restore at or past q_est in 6 of 6 counted reps (100 %, want >= 70 %; below 32K info only) PASS
==> (sib-ttft) 9K: L6 A2 TTFT p50 368.4 ms vs BASE 396.3 / BASE2 395.3 ms (n 6/6 same-slot, L6 6 cache-restore, all at or past q_est), cap max + 300 = 696.3 ms PASS
==> info (sib) 32K BASE: 6 of 6 reps counted (step 1 valid 6, C errors 0; moved 0), A parked after C 6; A2 sources slot-turn-same-slot:6; A2 prompt_ms p50 404.0, A2 TTFT p50 all sources 433.9, A3 TTFT p50 198.9 / prompt_ms p50 168.0 ms INFO
==> info (sib) 32K BASE2: 6 of 6 reps counted (step 1 valid 6, C errors 0; moved 0), A parked after C 6; A2 sources slot-turn-same-slot:6; A2 prompt_ms p50 405.0, A2 TTFT p50 all sources 434.7, A3 TTFT p50 200.9 / prompt_ms p50 171.5 ms INFO
==> info (sib) 32K L6: 6 of 6 reps counted (step 1 valid 6, C errors 0; moved 6), A parked after C 6; A2 sources cache-restore:6; A2 prompt_ms p50 380.0, A2 TTFT p50 all sources 410.5, A3 TTFT p50 202.3 / prompt_ms p50 172.0 ms INFO
==> info (sib-depth) 32K BASE: A2 reused - q_est by source: slot-turn-same-slot: n 6, at/past q 6, d +0/+0/+0 (min/p50/max) INFO
==> info (sib-depth) 32K BASE2: A2 reused - q_est by source: slot-turn-same-slot: n 6, at/past q 6, d +0/+0/+0 (min/p50/max) INFO
==> info (sib-depth) 32K L6: A2 reused - q_est by source: cache-restore: n 6, at/past q 6, d +0/+0/+0 (min/p50/max) INFO
==> info (sib-depth) 32K VL6: A2 reused - q_est by source: cache-restore: n 2, at/past q 2, d +0/+0/+0 (min/p50/max) INFO
==> info (sib-depth) 32K HBASE: A2 reused - q_est by source: slot-turn-same-slot: n 2, at/past q 2, d +0/+0/+0 (min/p50/max) INFO
==> (sib-n) 32K: counted sibling reps (step 1 valid, C ok, A2 / A3 ok) BASE 6 / L6 6 / BASE2 6 (want >= 5 each) PASS
==> (sib-decidable) 32K BASE: A2 from slot S_A's turn checkpoint (at or past q_est) in 6 of 6 counted reps (100 %, want >= 70 %) PASS
==> (sib-decidable) 32K BASE2: A2 from slot S_A's turn checkpoint (at or past q_est) in 6 of 6 counted reps (100 %, want >= 70 %) PASS
==> (sib-path) 32K L6: A2 from cache-restore at or past q_est in 6 of 6 counted reps (100 %, want >= 70 %) PASS
==> (sib-ttft) 32K: L6 A2 TTFT p50 410.5 ms vs BASE 433.9 / BASE2 434.7 ms (n 6/6 same-slot, L6 6 cache-restore, all at or past q_est), cap max + 300 = 734.7 ms PASS
==> (sib-identity) BASE / L6 / BASE2: 24 of 24 A2 / A3 replies identical in all three PASS

==> decide L6 (l6s, sibling only): PASS (21 criteria passed)

Limits of this window: each arm starts a fresh test server with an empty tier dir (far from production's RAM floor and its checkpoint-pool history); l6s window: the sibling cell + (round 3) a 32K full-control block in BASE / L6 / BASE2 only, so (path) and (a) are decided at 32K only, (b) and the T2 cells not at all (the l6 window's); the sibling setups (A + B) run batch; STATE_HASH covers stage 0 only; the sibling cell has one parked conversation and one cold foreign request per rep, not production's cache pressure.

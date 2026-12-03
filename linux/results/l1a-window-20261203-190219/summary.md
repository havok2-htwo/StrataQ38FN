# L1a window summary (l1a-window-20261203-190219)

Arms BASE; base BASE, repeat arm BASE2 planned but NOT RUN (no drift band; decision INCONCLUSIVE); planned but not run: CANCEL BASE2

## Arms and run validity

| arm | exe | changes vs production | rc | engine starts | FAIL lines | power limit W | throttle rows pcap / slowdown+thermal / brake of n | run |
|---|---|---|---|---|---|---|---|---|
| BASE | strata-212q50-l1a-ba7a7d32 | exe strata-212q50-l1a-ba7a7d32 | not run | 1 | 0 | 380 | 74 / 4 / 0 of 180 | NOT RUN |

==> validity BASE: NOT RUN
==> validity CANCEL: NOT RUN (planned; the window ended before it)
==> validity BASE2: NOT RUN (planned; the window ended before it)

## Switch solo -> batch (l1a_switch_bench.py)

cancel_wait (switch) = the largest 'capture stopped' cancel_wait_ms between B's send and B's first text + 0.3 s of a valid switch; all lines = every cancel line during the switches (also A's start, the fast ones); gap = A's worst inter-chunk gap from B's send to B's first text + 1 s (A's median gap before B for scale)

switch settle / start_wait = the same stall's slot_chain_settle wait (largest) and ParkThreads::start waits (sum, the later l1a builds only) in the switch window of a valid switch; settle all = every settle line during the switches.  Priming switches (one per conversation) are not in the table.  blocking waits = cancel_wait + settle_wait + start_wait (every site) + drop_wait + a due park's wait_ms of the switch window's lines (sum per switch), next to the worst client gap.

| size | arm | switches / valid | path-proven (cut > 0 in the switch window) | cancel_wait switch ms p50/p90/p99 | all cancel lines ms p50/p90/p99 | cut lines | capture_ms p50 | switch settle ms p50/p90 | switch start_wait ms p50/p90 | settle all ms p50/p90 | worst gap s p50/p90 | blocking waits ms p50/p90 | A gap before s | B TTFT s p50/p90 | A ckpts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 32K | BASE | 20 / 20 | 0 | 134.7/141.1/145.0 (n 20) | 134.7/141.1/145.0 (n 20) | 0 of 20 | 125.5 | 83.7/85.8 (n 20) | -/- (n 0) | 83.7/85.8 (n 20) | 0.564/0.574 (n 20) | 218.1/229.2 (n 20) | 0.0000 | 0.735/0.752 (n 20) | 5 |
| 64K | BASE | 20 / 20 | 0 | 243.0/248.7/256.4 (n 20) | 243.0/248.7/256.4 (n 20) | 0 of 20 | 228.9 | 155.1/157.2 (n 20) | -/- (n 0) | 155.1/157.2 (n 20) | 0.715/0.730 (n 20) | 398.3/405.6 (n 20) | 0.0000 | 0.999/1.018 (n 20) | 9 |
| 128K | BASE | 20 / 16 | 0 | 297.7/487.7/498.5 (n 16) | 298.1/486.4/498.4 (n 17) | 0 of 17 | 274.1 | 201.7/202.7 (n 16) | -/- (n 0) | 201.7/202.7 (n 16) | 0.843/0.856 (n 16) | 499.3/690.2 (n 16) | 0.0000 | 1.211/1.404 (n 16) | 12 |
| 160K | BASE | 20 / 20 | 0 | 297.2/341.9/352.3 (n 20) | 297.2/341.9/352.3 (n 20) | 0 of 20 | 276.6 | 207.2/246.5 (n 20) | -/- (n 0) | 207.2/246.5 (n 20) | 0.889/0.996 (n 20) | 502.4/588.2 (n 20) | 0.0000 | 1.252/1.416 (n 20) | 12 |

## Engine log totals (whole arm)

| arm | cancel lines | cancel_wait ms p50/p90/p99 | ckpt_cancel seen | cut > 0 | cut and kept (must be 0) | complete / retain | settle lines ms p50/p90/p99 | due park wait_ms p50/p90 | start_wait ms p50/p90 by site | discard_ms p50/p90 | capture dropped (drop_wait ms p50) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| BASE | 106 | 243.0/343.1/605.6 (n 106) | 0 | 0 | 0 | 6 / 6 | 85.0/206.1/247.3 (n 139) | 0.0/0.0 (n 133) | - | 0.0/0.0 (n 378) | - |

==> note: retain=1 cancel lines per arm: BASE 6 INFO

## !due take age classes (age_ms of every 'capture stopped' line)

Whole engine.log per arm, and split by source: the switch windows (switch.json reps) and the pause continuation's T2 takes.  A class is hit in an arm with >= 3 lines; comparisons are claimed only for classes hit in both arms (vs BASE).  Expected: switch < 50 ms, pause 0.2 s 100-450 ms, pause 1.0 s > 600 ms (complete).

| arm | source | <50 | 50-100 | 100-450 | 450-600 | >600 | no age | hit classes |
|---|---|---|---|---|---|---|---|---|
| BASE | engine.log | 88 | 0 | 12 | 0 | 6 | 0 | <50 100-450 >600 |
| BASE | switch windows | 76 | 0 | 0 | 0 | 0 | 0 | <50 |
| BASE | pause T2 takes | 0 | 0 | 12 | 0 | 6 | 0 | 100-450 >600 |

==> age classes BASE: hit <50 100-450 >600; not hit 50-100 450-600 INFO

## Pause continuation (a solo turn T1, the pause after its end, the next turn T2 alone)

take = what T2's start did with T1's background capture: !due (a 'capture stopped' line; from_live), due (a due park: T2 missed from_live - diagnosis only), none; blocking waits as above (T2's take window); no concurrent stream (worst gap -).  Comparison vs the base only when both have >= 2 !due takes of the same class in the cell.

| size | pause s | arm | pairs / valid | take !due / due / none | from_live | age class (n) | age ms p50 | cancel_wait ms p50/p90 | complete | blocking waits ms p50/p90 | T2 TTFT s p50/p90 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 64K | 0.1 | BASE | 3 / 3 | 3 / 0 / 0 | 3 | 100-450:3 | 144.8 | 160.0/200.6 (n 3) | 0 | 160.0/200.6 (n 3) | 0.373/0.401 (n 3) |
| 64K | 0.2 | BASE | 3 / 3 | 3 / 0 / 0 | 3 | 100-450:3 | 246.0 | 159.8/160.7 (n 3) | 0 | 159.8/160.7 (n 3) | 0.355/0.356 (n 3) |
| 64K | 1 | BASE | 3 / 3 | 3 / 0 / 0 | 3 | >600:3 | 1044.2 | 0.0/0.0 (n 3) | 3 | 0.0/0.0 (n 3) | 0.197/0.199 (n 3) |
| 128K | 0.1 | BASE | 3 / 3 | 3 / 0 / 0 | 3 | 100-450:3 | 192.1 | 83.1/85.3 (n 3) | 0 | 83.1/85.3 (n 3) | 0.367/0.382 (n 3) |
| 128K | 0.2 | BASE | 3 / 3 | 3 / 0 / 0 | 3 | 100-450:3 | 293.1 | 187.3/190.0 (n 3) | 0 | 187.3/190.0 (n 3) | 0.422/0.426 (n 3) |
| 128K | 1 | BASE | 3 / 3 | 3 / 0 / 0 | 3 | >600:3 | 1089.0 | 0.0/0.0 (n 3) | 3 | 0.0/0.0 (n 3) | 0.429/0.436 (n 3) |


## Load (bench_concurrency levels 1,2,4,8,12 x 2 rounds, 512 tokens; bench_multiturn 16 x 3, --doc 8000; greedy)

ratio = arm / BASE; band = max(|BASE2 / BASE - 1|, 0.02; conc TTFT p95 @12: 0.05); + / - = better / worse outside the band

| metric | band | BASE |
|---|---|---|
| conc agg tok/s @12 | - | 386.3 |
| conc agg tok/s @8 | - | 331.9 |
| conc TTFT p95 @12 s | - | 5.73 |
| conc TTFT p50 @12 s | - | 2.56 |
| dec p50 1 user tok/s | - | 152.9 |
| dec p50 4 users tok/s | - | 79.4 |
| mt 16x3 wall s | - | 171.90 |
| mt follow-up TTFT p50 s | - | 4.03 |
| mt agg tok/s | - | 73.0 |

## Identity (greedy)

strict: the switch scenario's serialized items (continuations of the chain that went through the switches; fork follow-ups from the conversation), perf3_bench ident c=1 items, compare_replies c=1 of the conc run; vs BASE on the items BASE reproduced. INFO: ident concurrent items, conc all levels, switch A / B replies, mt replies.

Not covered (REPORT W4): top-k logprobs, resume / read_n per request, the 'due park after retain' scenario; a stopped capture is mostly dropped whole in every arm, so these strict items mainly show the absence of gross corruption on the switched chain (see the retain note above).


## Decision

rule: identity PASS; the lever's path ran (ckpt_cancel=1, cut > 0 lines; DEFER: ckpt_cancel=0); cancel_wait_ms p50 at every size >= 64K down >= 50 % vs BASE and BASE2; worst stream gap p90 (sizes >= 64K pooled) below BASE and BASE2; every load metric within the band or better; run VALID; at every size >= 64K in the arm and every reference >= 12 valid switches with a switch cancel line and valid / switches >= 80%, and for CANCEL / BOTH >= 12 and >= 80% of the valid switches path-proven (a cancel line with cut > 0 in the switch's own window) (else INCONCLUSIVE).  A planned reference that did not run (e.g. BASE2 after an abort) or a missing mandatory metric (cancel_wait p50, worst gap p90, a load value or its drift band) -> INCONCLUSIVE; a BASE/BASE2 drift band above 10 % in any decision metric (cancel_wait p50 per size >= 64K, worst gap p90, a load metric) -> INCONCLUSIVE (reference too noisy).  A valid switch: B delivered a text delta and A still streamed at B's first text.  DEFER does not target cancel_wait: its line is INFO.  BOTH beats CANCEL only if both ran, BOTH is a candidate and its worst gap p90 (>= 64K pooled) is lower than CANCEL's by more than the BASE/BASE2 band |p90 BASE2 - p90 BASE| (no repeat arm: no claim).  The pause continuation and the age classes are INFO (not part of the rule).



Limits of this window: each arm starts a fresh test server with an empty tier dir; the switch scenario warms only its own conversations, so the cache is far from production's RAM floor (fits decisions differ); switch A / B replies depend on when B joins (INFO); PROD (if run) has no l1a log lines.

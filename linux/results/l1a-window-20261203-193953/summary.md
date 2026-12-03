# L1a window summary (l1a-window-20261203-193953)

Arms BASE CANCEL BASE2; base BASE, drift / identity repeat BASE2

## Arms and run validity

| arm | exe | changes vs production | rc | engine starts | FAIL lines | power limit W | throttle rows pcap / slowdown+thermal / brake of n | run |
|---|---|---|---|---|---|---|---|---|
| BASE | strata-212q50-l1a-ba7a7d32 | exe strata-212q50-l1a-ba7a7d32 | 0 | 1 | 0 | 380 | 72 / 2 / 0 of 180 | VALID (WARN: slowdown/thermal/brake rows 2 of 180) |
| CANCEL | strata-212q50-l1a-ba7a7d32 | STRATA_PARK_CKPT_CANCEL=1 exe strata-212q50-l1a-ba7a7d32 | 0 | 1 | 0 | 380 | 65 / 2 / 0 of 176 | VALID (WARN: slowdown/thermal/brake rows 2 of 176) |
| BASE2 | strata-212q50-l1a-ba7a7d32 | exe strata-212q50-l1a-ba7a7d32 | 0 | 1 | 0 | 380 | 61 / 5 / 0 of 180 | VALID (WARN: slowdown/thermal/brake rows 5 of 180) |

==> validity BASE: VALID (WARN: slowdown/thermal/brake rows 2 of 180)
==> validity CANCEL: VALID (WARN: slowdown/thermal/brake rows 2 of 176)
==> validity BASE2: VALID (WARN: slowdown/thermal/brake rows 5 of 180)

## Switch solo -> batch (l1a_switch_bench.py)

cancel_wait (switch) = the largest 'capture stopped' cancel_wait_ms between B's send and B's first text + 0.3 s of a valid switch; all lines = every cancel line during the switches (also A's start, the fast ones); gap = A's worst inter-chunk gap from B's send to B's first text + 1 s (A's median gap before B for scale)

switch settle / start_wait = the same stall's slot_chain_settle wait (largest) and ParkThreads::start waits (sum, the later l1a builds only) in the switch window of a valid switch; settle all = every settle line during the switches.  Priming switches (one per conversation) are not in the table.  blocking waits = cancel_wait + settle_wait + start_wait (every site) + drop_wait + a due park's wait_ms of the switch window's lines (sum per switch), next to the worst client gap.

| size | arm | switches / valid | path-proven (cut > 0 in the switch window) | cancel_wait switch ms p50/p90/p99 | all cancel lines ms p50/p90/p99 | cut lines | capture_ms p50 | switch settle ms p50/p90 | switch start_wait ms p50/p90 | settle all ms p50/p90 | worst gap s p50/p90 | blocking waits ms p50/p90 | A gap before s | B TTFT s p50/p90 | A ckpts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 32K | BASE | 20 / 20 | 0 | 140.3/148.5/151.3 (n 20) | 140.3/148.5/151.3 (n 20) | 0 of 20 | 127.5 | 84.6/85.8 (n 20) | -/- (n 0) | 84.6/85.8 (n 20) | 0.569/0.592 (n 20) | 224.8/233.6 (n 20) | 0.0118 | 0.748/0.767 (n 20) | 5 |
| 32K | CANCEL | 20 / 20 | 20 | 20.7/22.2/23.8 (n 20) | 20.7/22.2/23.8 (n 20) | 20 of 20 | 18.6 | 85.1/90.3 (n 20) | -/- (n 0) | 85.1/90.3 (n 20) | 0.567/0.583 (n 20) | 106.3/111.4 (n 20) | 0.0118 | 0.627/0.640 (n 20) | 5 |
| 32K | BASE2 | 20 / 20 | 0 | 141.4/149.4/150.5 (n 20) | 141.4/149.4/150.5 (n 20) | 0 of 20 | 129.7 | 85.5/87.5 (n 20) | -/- (n 0) | 85.5/87.5 (n 20) | 0.570/0.584 (n 20) | 227.1/235.4 (n 20) | 0.0115 | 0.752/0.769 (n 20) | 5 |
| 64K | BASE | 20 / 20 | 0 | 240.8/249.3/252.1 (n 20) | 240.8/249.3/252.1 (n 20) | 0 of 20 | 226.7 | 152.6/157.2 (n 20) | -/- (n 0) | 152.6/157.2 (n 20) | 0.711/0.726 (n 20) | 393.6/406.5 (n 20) | 0.0000 | 0.996/1.018 (n 20) | 9 |
| 64K | CANCEL | 20 / 20 | 20 | 13.0/20.9/21.6 (n 20) | 13.0/20.9/21.6 (n 20) | 20 of 20 | 21.8 | 155.4/156.6 (n 20) | -/- (n 0) | 155.4/156.6 (n 20) | 0.712/0.725 (n 20) | 168.4/175.8 (n 20) | 0.0000 | 0.768/0.786 (n 20) | 9 |
| 64K | BASE2 | 20 / 20 | 0 | 242.6/249.2/250.7 (n 20) | 242.6/249.2/250.7 (n 20) | 0 of 20 | 227.9 | 154.8/157.1 (n 20) | -/- (n 0) | 154.8/157.1 (n 20) | 0.711/0.728 (n 20) | 396.4/405.2 (n 20) | 0.0000 | 0.999/1.012 (n 20) | 9 |
| 128K | BASE | 20 / 20 | 0 | 297.5/376.5/524.8 (n 20) | 297.5/376.5/524.8 (n 20) | 0 of 20 | 272.4 | 204.9/215.8 (n 20) | -/- (n 0) | 204.9/215.8 (n 20) | 0.849/0.871 (n 20) | 502.1/624.6 (n 20) | 0.0000 | 1.215/1.432 (n 20) | 12 |
| 128K | CANCEL | 20 / 20 | 20 | 23.3/26.9/32.7 (n 20) | 23.3/26.9/32.7 (n 20) | 20 of 20 | 40.4 | 203.5/226.5 (n 20) | -/- (n 0) | 203.5/226.5 (n 20) | 0.846/0.925 (n 20) | 226.8/256.8 (n 20) | 0.0000 | 0.932/1.030 (n 20) | 12 |
| 128K | BASE2 | 20 / 20 | 0 | 296.6/342.5/361.1 (n 20) | 296.6/342.5/361.1 (n 20) | 0 of 20 | 273.1 | 203.6/238.2 (n 20) | -/- (n 0) | 203.6/238.2 (n 20) | 0.846/0.933 (n 20) | 501.8/595.8 (n 20) | 0.0000 | 1.210/1.360 (n 20) | 12 |
| 160K | BASE | 20 / 20 | 0 | 293.4/342.3/361.6 (n 20) | 293.4/342.3/361.6 (n 20) | 0 of 20 | 269.9 | 203.9/231.0 (n 20) | -/- (n 0) | 203.9/231.0 (n 20) | 0.878/0.983 (n 20) | 494.4/573.3 (n 20) | 0.0000 | 1.243/1.416 (n 20) | 12 |
| 160K | CANCEL | 20 / 20 | 20 | 29.3/35.3/38.1 (n 20) | 29.3/35.3/38.1 (n 20) | 20 of 20 | 49.5 | 203.2/210.5 (n 20) | -/- (n 0) | 203.2/210.5 (n 20) | 0.876/0.909 (n 20) | 232.4/241.9 (n 20) | 0.0000 | 0.971/1.000 (n 20) | 12 |
| 160K | BASE2 | 20 / 20 | 0 | 292.1/329.9/359.5 (n 20) | 292.1/329.9/359.5 (n 20) | 0 of 20 | 272.6 | 203.5/235.1 (n 20) | -/- (n 0) | 203.5/235.1 (n 20) | 0.882/0.971 (n 20) | 495.1/569.3 (n 20) | 0.0000 | 1.242/1.373 (n 20) | 12 |

## Engine log totals (whole arm)

| arm | cancel lines | cancel_wait ms p50/p90/p99 | ckpt_cancel seen | cut > 0 | cut and kept (must be 0) | complete / retain | settle lines ms p50/p90/p99 | due park wait_ms p50/p90 | start_wait ms p50/p90 by site | discard_ms p50/p90 | capture dropped (drop_wait ms p50) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| BASE | 108 | 241.4/343.8/545.4 (n 108) | 0 | 0 | 0 | 7 / 7 | 85.3/206.3/243.5 (n 144) | 0.0/0.0 (n 131) | - | 0.0/0.0 (n 383) | - |
| CANCEL | 109 | 22.5/156.1/274.6 (n 109) | 1 | 90 | 0 | 7 / 7 | 88.3/204.8/242.6 (n 142) | 0.0/0.0 (n 132) | - | 0.0/0.0 (n 383) | - |
| BASE2 | 110 | 243.2/328.5/540.3 (n 110) | 0 | 0 | 0 | 7 / 7 | 86.6/207.0/247.0 (n 143) | 0.0/0.0 (n 132) | - | 0.0/0.0 (n 385) | - |

==> note: retain=1 cancel lines per arm: BASE 7, CANCEL 7, BASE2 7 INFO

## !due take age classes (age_ms of every 'capture stopped' line)

Whole engine.log per arm, and split by source: the switch windows (switch.json reps) and the pause continuation's T2 takes.  A class is hit in an arm with >= 3 lines; comparisons are claimed only for classes hit in both arms (vs BASE).  Expected: switch < 50 ms, pause 0.2 s 100-450 ms, pause 1.0 s > 600 ms (complete).

| arm | source | <50 | 50-100 | 100-450 | 450-600 | >600 | no age | hit classes |
|---|---|---|---|---|---|---|---|---|
| BASE | engine.log | 89 | 1 | 12 | 0 | 6 | 0 | <50 100-450 >600 |
| BASE | switch windows | 79 | 1 | 0 | 0 | 0 | 0 | <50 |
| BASE | pause T2 takes | 0 | 0 | 12 | 0 | 6 | 0 | 100-450 >600 |
| CANCEL | engine.log | 90 | 0 | 12 | 0 | 7 | 0 | <50 100-450 >600 |
| CANCEL | switch windows | 80 | 0 | 0 | 0 | 0 | 0 | <50 |
| CANCEL | pause T2 takes | 0 | 0 | 12 | 0 | 6 | 0 | 100-450 >600 |
| BASE2 | engine.log | 90 | 1 | 12 | 0 | 7 | 0 | <50 100-450 >600 |
| BASE2 | switch windows | 79 | 1 | 0 | 0 | 0 | 0 | <50 |
| BASE2 | pause T2 takes | 0 | 0 | 12 | 0 | 6 | 0 | 100-450 >600 |

==> age classes BASE: hit <50 100-450 >600; not hit 50-100 450-600 INFO
==> age classes CANCEL: hit <50 100-450 >600; not hit 50-100 450-600 INFO
==> age classes BASE2: hit <50 100-450 >600; not hit 50-100 450-600 INFO
==> age class <50 ms CANCEL vs BASE: cancel_wait ms p50/p90 21.6/36.6 (n 90) vs 281.6/351.7 (n 89) INFO
==> age class <50 ms BASE2 vs BASE: cancel_wait ms p50/p90 265.5/346.7 (n 90) vs 281.6/351.7 (n 89) INFO
==> age class 50-100 ms CANCEL vs BASE: not hit in both (n 0 / 1, need 3): no comparison claimed INFO
==> age class 50-100 ms BASE2 vs BASE: not hit in both (n 1 / 1, need 3): no comparison claimed INFO
==> age class 100-450 ms CANCEL vs BASE: cancel_wait ms p50/p90 157.1/196.9 (n 12) vs 155.5/194.8 (n 12) INFO
==> age class 100-450 ms BASE2 vs BASE: cancel_wait ms p50/p90 154.5/192.6 (n 12) vs 155.5/194.8 (n 12) INFO
==> age class 450-600 ms CANCEL vs BASE: not hit in both (n 0 / 0, need 3): no comparison claimed INFO
==> age class 450-600 ms BASE2 vs BASE: not hit in both (n 0 / 0, need 3): no comparison claimed INFO
==> age class >600 ms CANCEL vs BASE: cancel_wait ms p50/p90 0.0/0.0 (n 7) vs 0.0/0.0 (n 6) INFO
==> age class >600 ms BASE2 vs BASE: cancel_wait ms p50/p90 0.0/0.0 (n 7) vs 0.0/0.0 (n 6) INFO

## Pause continuation (a solo turn T1, the pause after its end, the next turn T2 alone)

take = what T2's start did with T1's background capture: !due (a 'capture stopped' line; from_live), due (a due park: T2 missed from_live - diagnosis only), none; blocking waits as above (T2's take window); no concurrent stream (worst gap -).  Comparison vs the base only when both have >= 2 !due takes of the same class in the cell.

| size | pause s | arm | pairs / valid | take !due / due / none | from_live | age class (n) | age ms p50 | cancel_wait ms p50/p90 | complete | blocking waits ms p50/p90 | T2 TTFT s p50/p90 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 64K | 0.1 | BASE | 3 / 3 | 3 / 0 / 0 | 3 | 100-450:3 | 147.4 | 155.0/159.5 (n 3) | 0 | 155.0/159.5 (n 3) | 0.355/0.364 (n 3) |
| 64K | 0.1 | CANCEL | 3 / 3 | 3 / 0 / 0 | 3 | 100-450:3 | 146.3 | 152.7/156.1 (n 3) | 0 | 152.7/156.1 (n 3) | 0.357/0.359 (n 3) |
| 64K | 0.1 | BASE2 | 3 / 3 | 3 / 0 / 0 | 3 | 100-450:3 | 145.9 | 154.7/199.5 (n 3) | 0 | 154.7/199.5 (n 3) | 0.365/0.398 (n 3) |
| 64K | 0.2 | BASE | 3 / 3 | 3 / 0 / 0 | 3 | 100-450:3 | 245.9 | 155.7/160.2 (n 3) | 0 | 155.7/160.2 (n 3) | 0.353/0.356 (n 3) |
| 64K | 0.2 | CANCEL | 3 / 3 | 3 / 0 / 0 | 3 | 100-450:3 | 247.6 | 157.3/158.6 (n 3) | 0 | 157.3/158.6 (n 3) | 0.353/0.357 (n 3) |
| 64K | 0.2 | BASE2 | 3 / 3 | 3 / 0 / 0 | 3 | 100-450:3 | 247.0 | 154.1/156.1 (n 3) | 0 | 154.1/156.1 (n 3) | 0.351/0.352 (n 3) |
| 64K | 1 | BASE | 3 / 3 | 3 / 0 / 0 | 3 | >600:3 | 1047.2 | 0.0/0.0 (n 3) | 3 | 0.0/0.0 (n 3) | 0.198/0.201 (n 3) |
| 64K | 1 | CANCEL | 3 / 3 | 3 / 0 / 0 | 3 | >600:3 | 1045.4 | 0.0/0.0 (n 3) | 3 | 0.0/0.0 (n 3) | 0.201/0.206 (n 3) |
| 64K | 1 | BASE2 | 3 / 3 | 3 / 0 / 0 | 3 | >600:3 | 1046.3 | 0.0/0.0 (n 3) | 3 | 0.0/0.0 (n 3) | 0.203/0.208 (n 3) |
| 128K | 0.1 | BASE | 3 / 3 | 3 / 0 / 0 | 3 | 100-450:3 | 192.6 | 81.8/94.1 (n 3) | 1 | 81.8/94.1 (n 3) | 0.329/0.376 (n 3) |
| 128K | 0.1 | CANCEL | 3 / 3 | 3 / 0 / 0 | 3 | 100-450:3 | 189.8 | 82.1/236.2 (n 3) | 0 | 82.1/236.2 (n 3) | 0.358/0.505 (n 3) |
| 128K | 0.1 | BASE2 | 3 / 3 | 3 / 0 / 0 | 3 | 100-450:3 | 193.9 | 85.7/85.9 (n 3) | 0 | 85.7/85.9 (n 3) | 0.377/0.398 (n 3) |
| 128K | 0.2 | BASE | 3 / 3 | 3 / 0 / 0 | 3 | 100-450:3 | 294.1 | 195.4/204.7 (n 3) | 0 | 195.4/204.7 (n 3) | 0.428/0.443 (n 3) |
| 128K | 0.2 | CANCEL | 3 / 3 | 3 / 0 / 0 | 3 | 100-450:3 | 289.5 | 193.1/196.5 (n 3) | 0 | 193.1/196.5 (n 3) | 0.420/0.433 (n 3) |
| 128K | 0.2 | BASE2 | 3 / 3 | 3 / 0 / 0 | 3 | 100-450:3 | 293.3 | 185.7/191.8 (n 3) | 0 | 185.7/191.8 (n 3) | 0.418/0.426 (n 3) |
| 128K | 1 | BASE | 3 / 3 | 3 / 0 / 0 | 3 | >600:3 | 1095.5 | 0.0/0.0 (n 3) | 3 | 0.0/0.0 (n 3) | 0.420/0.424 (n 3) |
| 128K | 1 | CANCEL | 3 / 3 | 3 / 0 / 0 | 3 | >600:3 | 1090.3 | 0.0/0.0 (n 3) | 3 | 0.0/0.0 (n 3) | 0.417/0.424 (n 3) |
| 128K | 1 | BASE2 | 3 / 3 | 3 / 0 / 0 | 3 | >600:3 | 1094.9 | 0.0/0.0 (n 3) | 3 | 0.0/0.0 (n 3) | 0.422/0.468 (n 3) |

==> pause 64K 0.1 s CANCEL vs BASE (class 100-450 hit in both; its !due pairs only, n 3 / 3): T2 TTFT p50 0.357 vs 0.355 s, blocking waits p50 152.7 vs 155.0 ms INFO
==> pause 64K 0.1 s CANCEL vs BASE overall (every valid T2, any take, n 3 / 3): T2 TTFT p50 0.357 vs 0.355 s, blocking waits p50 152.7 vs 155.0 ms (mixes takes: not a class comparison) INFO
==> pause 64K 0.1 s BASE2 vs BASE (class 100-450 hit in both; its !due pairs only, n 3 / 3): T2 TTFT p50 0.365 vs 0.355 s, blocking waits p50 154.7 vs 155.0 ms INFO
==> pause 64K 0.1 s BASE2 vs BASE overall (every valid T2, any take, n 3 / 3): T2 TTFT p50 0.365 vs 0.355 s, blocking waits p50 154.7 vs 155.0 ms (mixes takes: not a class comparison) INFO
==> pause 64K 0.2 s CANCEL vs BASE (class 100-450 hit in both; its !due pairs only, n 3 / 3): T2 TTFT p50 0.353 vs 0.353 s, blocking waits p50 157.3 vs 155.7 ms INFO
==> pause 64K 0.2 s CANCEL vs BASE overall (every valid T2, any take, n 3 / 3): T2 TTFT p50 0.353 vs 0.353 s, blocking waits p50 157.3 vs 155.7 ms (mixes takes: not a class comparison) INFO
==> pause 64K 0.2 s BASE2 vs BASE (class 100-450 hit in both; its !due pairs only, n 3 / 3): T2 TTFT p50 0.351 vs 0.353 s, blocking waits p50 154.1 vs 155.7 ms INFO
==> pause 64K 0.2 s BASE2 vs BASE overall (every valid T2, any take, n 3 / 3): T2 TTFT p50 0.351 vs 0.353 s, blocking waits p50 154.1 vs 155.7 ms (mixes takes: not a class comparison) INFO
==> pause 64K 1 s CANCEL vs BASE (class >600 hit in both; its !due pairs only, n 3 / 3): T2 TTFT p50 0.201 vs 0.198 s, blocking waits p50 0.0 vs 0.0 ms INFO
==> pause 64K 1 s CANCEL vs BASE overall (every valid T2, any take, n 3 / 3): T2 TTFT p50 0.201 vs 0.198 s, blocking waits p50 0.0 vs 0.0 ms (mixes takes: not a class comparison) INFO
==> pause 64K 1 s BASE2 vs BASE (class >600 hit in both; its !due pairs only, n 3 / 3): T2 TTFT p50 0.203 vs 0.198 s, blocking waits p50 0.0 vs 0.0 ms INFO
==> pause 64K 1 s BASE2 vs BASE overall (every valid T2, any take, n 3 / 3): T2 TTFT p50 0.203 vs 0.198 s, blocking waits p50 0.0 vs 0.0 ms (mixes takes: not a class comparison) INFO
==> pause 128K 0.1 s CANCEL vs BASE (class 100-450 hit in both; its !due pairs only, n 3 / 3): T2 TTFT p50 0.358 vs 0.329 s, blocking waits p50 82.1 vs 81.8 ms INFO
==> pause 128K 0.1 s CANCEL vs BASE overall (every valid T2, any take, n 3 / 3): T2 TTFT p50 0.358 vs 0.329 s, blocking waits p50 82.1 vs 81.8 ms (mixes takes: not a class comparison) INFO
==> pause 128K 0.1 s BASE2 vs BASE (class 100-450 hit in both; its !due pairs only, n 3 / 3): T2 TTFT p50 0.377 vs 0.329 s, blocking waits p50 85.7 vs 81.8 ms INFO
==> pause 128K 0.1 s BASE2 vs BASE overall (every valid T2, any take, n 3 / 3): T2 TTFT p50 0.377 vs 0.329 s, blocking waits p50 85.7 vs 81.8 ms (mixes takes: not a class comparison) INFO
==> pause 128K 0.2 s CANCEL vs BASE (class 100-450 hit in both; its !due pairs only, n 3 / 3): T2 TTFT p50 0.420 vs 0.428 s, blocking waits p50 193.1 vs 195.4 ms INFO
==> pause 128K 0.2 s CANCEL vs BASE overall (every valid T2, any take, n 3 / 3): T2 TTFT p50 0.420 vs 0.428 s, blocking waits p50 193.1 vs 195.4 ms (mixes takes: not a class comparison) INFO
==> pause 128K 0.2 s BASE2 vs BASE (class 100-450 hit in both; its !due pairs only, n 3 / 3): T2 TTFT p50 0.418 vs 0.428 s, blocking waits p50 185.7 vs 195.4 ms INFO
==> pause 128K 0.2 s BASE2 vs BASE overall (every valid T2, any take, n 3 / 3): T2 TTFT p50 0.418 vs 0.428 s, blocking waits p50 185.7 vs 195.4 ms (mixes takes: not a class comparison) INFO
==> pause 128K 1 s CANCEL vs BASE (class >600 hit in both; its !due pairs only, n 3 / 3): T2 TTFT p50 0.417 vs 0.420 s, blocking waits p50 0.0 vs 0.0 ms INFO
==> pause 128K 1 s CANCEL vs BASE overall (every valid T2, any take, n 3 / 3): T2 TTFT p50 0.417 vs 0.420 s, blocking waits p50 0.0 vs 0.0 ms (mixes takes: not a class comparison) INFO
==> pause 128K 1 s BASE2 vs BASE (class >600 hit in both; its !due pairs only, n 3 / 3): T2 TTFT p50 0.422 vs 0.420 s, blocking waits p50 0.0 vs 0.0 ms INFO
==> pause 128K 1 s BASE2 vs BASE overall (every valid T2, any take, n 3 / 3): T2 TTFT p50 0.422 vs 0.420 s, blocking waits p50 0.0 vs 0.0 ms (mixes takes: not a class comparison) INFO

## Load (bench_concurrency levels 1,2,4,8,12 x 2 rounds, 512 tokens; bench_multiturn 16 x 3, --doc 8000; greedy)

ratio = arm / BASE; band = max(|BASE2 / BASE - 1|, 0.02; conc TTFT p95 @12: 0.05); + / - = better / worse outside the band

| metric | band | BASE | CANCEL | BASE2 |
|---|---|---|---|---|
| conc agg tok/s @12 | 0.020 | 384.4 | 385.2 (1.002) | 386.3 (1.005) |
| conc agg tok/s @8 | 0.020 | 330.5 | 331.8 (1.004) | 330.9 (1.001) |
| conc TTFT p95 @12 s | 0.050 | 5.76 | 5.76 (1.000) | 5.73 (0.995) |
| conc TTFT p50 @12 s | 0.078 | 2.57 | 2.55 (0.992) | 2.37 (0.922) |
| dec p50 1 user tok/s | 0.020 | 151.8 | 152.6 (1.005) | 152.8 (1.007) |
| dec p50 4 users tok/s | 0.020 | 78.0 | 81.6 (1.046 +) | 78.0 (1.000) |
| mt 16x3 wall s | 0.037 | 163.70 | 168.30 (1.028) | 169.70 (1.037) |
| mt follow-up TTFT p50 s | 0.158 | 5.19 | 5.02 (0.967) | 4.37 (0.842) |
| mt agg tok/s | 0.035 | 76.7 | 74.6 (0.973) | 74.0 (0.965) |

## Identity (greedy)

strict: the switch scenario's serialized items (continuations of the chain that went through the switches; fork follow-ups from the conversation), perf3_bench ident c=1 items, compare_replies c=1 of the conc run; vs BASE on the items BASE reproduced in BASE2. INFO: ident concurrent items, conc all levels, switch A / B replies, mt replies.

Not covered (REPORT W4): top-k logprobs, resume / read_n per request, the 'due park after retain' scenario; a stopped capture is mostly dropped whole in every arm, so these strict items mainly show the absence of gross corruption on the switched chain (see the retain note above).

==> identity self-check BASE2 vs BASE: continuations: 8/8 identical PASS; follow-ups: 8/8 identical PASS; ident c=1: 8/8 identical PASS
==> identity CANCEL vs BASE: continuations: 8/8 identical PASS; follow-ups: 8/8 identical PASS; ident c=1: 8/8 identical PASS; conc c=1: 2/2 identical, 0 diff, 0 err, only-in 0/0 PASS; l1a lines cut-and-kept 0 PASS; INFO: conc all levels 54/54 identical, 0 diff, 0 err, only-in 0/0 PASS, ident conc: 10/10 identical PASS; switch A: 80/80 identical PASS; switch B: 80/80 identical PASS; mt: 48/48 identical PASS => PASS
==> identity BASE2 vs BASE: continuations: 8/8 identical PASS; follow-ups: 8/8 identical PASS; ident c=1: 8/8 identical PASS; conc c=1: 2/2 identical, 0 diff, 0 err, only-in 0/0 PASS; l1a lines cut-and-kept 0 PASS; INFO: conc all levels 54/54 identical, 0 diff, 0 err, only-in 0/0 PASS, ident conc: 10/10 identical PASS; switch A: 80/80 identical PASS; switch B: 80/80 identical PASS; mt: 48/48 identical PASS => PASS

## Decision

rule: identity PASS; the lever's path ran (ckpt_cancel=1, cut > 0 lines; DEFER: ckpt_cancel=0); cancel_wait_ms p50 at every size >= 64K down >= 50 % vs BASE and BASE2; worst stream gap p90 (sizes >= 64K pooled) below BASE and BASE2; every load metric within the band or better; run VALID; at every size >= 64K in the arm and every reference >= 12 valid switches with a switch cancel line and valid / switches >= 80%, and for CANCEL / BOTH >= 12 and >= 80% of the valid switches path-proven (a cancel line with cut > 0 in the switch's own window) (else INCONCLUSIVE).  A planned reference that did not run (e.g. BASE2 after an abort) or a missing mandatory metric (cancel_wait p50, worst gap p90, a load value or its drift band) -> INCONCLUSIVE; a BASE/BASE2 drift band above 10 % in any decision metric (cancel_wait p50 per size >= 64K, worst gap p90, a load metric) -> INCONCLUSIVE (reference too noisy).  A valid switch: B delivered a text delta and A still streamed at B's first text.  DEFER does not target cancel_wait: its line is INFO.  BOTH beats CANCEL only if both ran, BOTH is a candidate and its worst gap p90 (>= 64K pooled) is lower than CANCEL's by more than the BASE/BASE2 band |p90 BASE2 - p90 BASE| (no repeat arm: no claim).  The pause continuation and the age classes are INFO (not part of the rule).

==> drift band BASE2/BASE: max 15.8 % (mt follow-up TTFT p50 s) of cap 10 %; above the cap: mt follow-up TTFT p50 s 15.8 % -> reference too noisy, every lever INCONCLUSIVE WARN
==> decide CANCEL: cancel_wait p50 64K 13.0 vs BASE 240.8 ms (95 % drop); 64K 13.0 vs BASE2 242.6 ms (95 % drop); 128K 23.3 vs BASE 297.5 ms (92 % drop); 128K 23.3 vs BASE2 296.6 ms (92 % drop); 160K 29.3 vs BASE 293.4 ms (90 % drop); 160K 29.3 vs BASE2 292.1 ms (90 % drop); worst gap p90 (>=64K) 0.889 s vs BASE 0.951, BASE2 0.922; blocking waits p50/p90 (>=64K) 226.4/237.5 ms vs BASE 491.3/555.1, BASE2 490.6/546.6; n (switch cancel lines / valid / switches) 64K CANCEL 20/20/20, 64K BASE 20/20/20, 64K BASE2 20/20/20, 128K CANCEL 20/20/20, 128K BASE 20/20/20, 128K BASE2 20/20/20, 160K CANCEL 20/20/20, 160K BASE 20/20/20, 160K BASE2 20/20/20; path-proven switches (cut > 0 in the window / valid) 64K 20/20, 128K 20/20, 160K 20/20; INCONCLUSIVE (missing: reference too noisy: BASE/BASE2 band above 10 % in mt follow-up TTFT p50 s 15.8 %)


Limits of this window: each arm starts a fresh test server with an empty tier dir; the switch scenario warms only its own conversations, so the cache is far from production's RAM floor (fits decisions differ); switch A / B replies depend on when B joins (INFO); PROD (if run) has no l1a log lines.

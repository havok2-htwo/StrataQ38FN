# L6 window summary l6w12051049

arms run: BASE L6 BASE2 VL6 HBASE; planned: BASE L6 BASE2 VL6 HBASE

## Validity per arm
arm | MMQ in place | GIVEBACK_DIRECT startup | GIVEBACK_MOVE startup | power.limit | restarts | speed tok/s (vs BASE) | setup valid | slot restore failed | CUDA error
--- | --- | --- | --- | --- | --- | --- | --- | --- | ---
BASE | (48, 48) | (1, 0, 1) | None | [380] | 0 | 7181 (+0.0 %) | 52/52 | 0 | 0
L6 | (48, 48) | (1, 0, 1) | on | [380] | 0 | 7118 (-0.9 %) | 52/52 | 0 | 0
BASE2 | (48, 48) | (1, 0, 1) | None | [380] | 0 | 7146 (-0.5 %) | 52/52 | 0 | 0
VL6 | (48, 48) | (1, 0, 1) | on | [380] | 0 | 5917 (-17.6 %) | 12/12 | 0 | 0
HBASE | (48, 48) | (1, 0, 1) | None | [380] | 0 | 5862 (-18.4 %) | 12/12 | 0 | 0
==> slot restore failed L6: 0 'restoring slot .. failed' line(s), reference 0 (max of BASE / BASE2) PASS
==> slot restore failed VL6: 0 'restoring slot .. failed' line(s), reference 0 (HBASE) PASS

## Full give-backs (the controls: 'in X ms' p50 / p95 over the own-checkpoint fulls, n, moved)
size | arm | n own (all valid) | moved | total p50 / p95 | copy p50 | A TTFT p50 ms
--- | --- | --- | --- | --- | --- | ---
9K | BASE | 12 (12) | 0 | 85.1 / 87.0 | 9.7 | 254.5
9K | L6 | 12 (12) | 12 | 34.8 / 35.7 | 9.8 | 255.5
9K | BASE2 | 12 (12) | 0 | 87.8 / 94.3 | 9.9 | 255.0
9K | VL6 | 3 (3) | 3 | 33.5 / 34.7 | 9.9 | 250.0
9K | HBASE | 3 (3) | 0 | 85.4 / 89.5 | 9.6 | 265.0
32K | BASE | 12 (12) | 0 | 152.9 / 164.6 | 36.7 | 274.0
32K | L6 | 12 (12) | 12 | 82.2 / 90.0 | 37.5 | 275.0
32K | BASE2 | 12 (12) | 0 | 126.6 / 128.5 | 36.2 | 275.0
32K | VL6 | 3 (3) | 3 | 77.6 / 80.4 | 37.6 | 266.0
32K | HBASE | 3 (3) | 0 | 129.5 / 129.6 | 39.6 | 268.0
64K | BASE | 12 (12) | 0 | 231.3 / 242.5 | 71.0 | 600.5
64K | L6 | 12 (12) | 12 | 144.8 / 153.1 | 72.6 | 579.5
64K | BASE2 | 12 (12) | 0 | 235.8 / 239.3 | 71.5 | 581.0
64K | VL6 | 3 (3) | 3 | 147.0 / 148.7 | 72.9 | 285.0
64K | HBASE | 3 (3) | 0 | 215.1 / 221.0 | 80.8 | 287.0
128K | BASE | 12 (12) | 0 | 357.5 / 835.4 | 132.2 | 334.0
128K | L6 | 12 (12) | 12 | 244.6 / 278.2 | 128.2 | 330.0
128K | BASE2 | 12 (12) | 0 | 347.8 / 388.2 | 128.2 | 328.5
128K | VL6 | 3 (3) | 3 | 249.1 / 259.2 | 129.8 | 325.0
128K | HBASE | 3 (3) | 0 | 378.0 / 390.4 | 144.1 | 329.0

## T2 cells (measured reps: give-back total p50, prompt_ms p50, TTFT p50; n = valid setup + class line / class line / items)
cell | arm | n | total p50 | prompt_ms p50 | TTFT p50 ms
--- | --- | --- | --- | --- | ---
9K turn | BASE | 13/13/13 | 122.9 | 419.0 | 440.6
9K turn | L6 | 13/13/13 | 127.3 | 419.0 | 440.4
9K turn | BASE2 | 13/13/13 | 126.3 | 425.0 | 445.8
9K turn | VL6 | 3/3/3 | 120.7 | 413.0 | 433.6
9K turn | HBASE | 3/3/3 | 119.2 | 412.0 | 432.5
9K chain | BASE | 13/13/13 | 140.8 | 360.0 | 381.2
9K chain | L6 | 13/13/13 | 147.1 | 365.0 | 386.4
9K chain | BASE2 | 13/13/13 | 142.6 | 360.0 | 381.5
9K chain | VL6 | 3/3/3 | 141.9 | 355.0 | 375.9
9K chain | HBASE | 3/3/3 | 137.1 | 352.0 | 371.9
32K turn | BASE | 13/13/13 | 176.6 | 487.0 | 517.3
32K turn | L6 | 13/13/13 | 175.4 | 484.0 | 516.7
32K turn | BASE2 | 13/13/13 | 168.6 | 483.0 | 513.8
32K turn | VL6 | 3/3/3 | 165.9 | 465.0 | 495.2
32K turn | HBASE | 3/3/3 | 168.2 | 470.0 | 500.1
32K chain | BASE | 13/13/13 | 273.4 | 500.0 | 529.8
32K chain | L6 | 13/13/13 | 275.8 | 500.0 | 529.6
32K chain | BASE2 | 13/13/13 | 271.6 | 497.0 | 527.6
32K chain | VL6 | 3/3/3 | 272.5 | 494.0 | 523.2
32K chain | HBASE | 3/3/3 | 265.6 | 486.0 | 515.3
64K turn | BASE | 13/13/13 | 239.5 | 841.0 | 885.4
64K turn | L6 | 13/13/13 | 245.1 | 852.0 | 896.1
64K turn | BASE2 | 13/13/13 | 246.6 | 855.0 | 898.5
64K turn | VL6 | 3/3/3 | 241.0 | 549.0 | 592.0
64K turn | HBASE | 3/3/3 | 240.3 | 548.0 | 593.0
64K chain | BASE | 13/13/13 | 513.9 | 741.0 | 784.4
64K chain | L6 | 13/13/13 | 519.2 | 754.0 | 796.6
64K chain | BASE2 | 13/13/13 | 520.3 | 753.0 | 795.5
64K chain | VL6 | 3/3/3 | 516.9 | 740.0 | 785.7
64K chain | HBASE | 3/3/3 | 509.1 | 732.0 | 778.6
128K turn | BASE | 13/13/13 | 299.8 | 624.0 | 697.3
128K turn | L6 | 13/13/13 | 298.3 | 626.0 | 701.0
128K turn | BASE2 | 13/13/13 | 299.8 | 629.0 | 703.1
128K turn | VL6 | 3/3/3 | 311.4 | 631.0 | 704.7
128K turn | HBASE | 3/3/3 | 306.7 | 628.0 | 701.7
128K chain | BASE | 13/13/13 | 616.2 | 851.0 | 926.6
128K chain | L6 | 13/13/13 | 616.5 | 864.0 | 936.1
128K chain | BASE2 | 13/13/13 | 617.0 | 870.0 | 942.4
128K chain | VL6 | 3/3/3 | 627.8 | 861.0 | 934.7
128K chain | HBASE | 3/3/3 | 625.2 | 858.0 | 930.5

## Decision lines
==> (path) L6: 48 of 48 own-checkpoint full controls moved (100.0 %, want >= 90 %) PASS
==> (path) info L6: engine-wide 116 of 116 'all it holds, and N checkpoint(s) of its own' lines moved (100.0 %; the setups' and the sibling cell's give-backs too) INFO
==> (path) BASE: 0 of 48 own-checkpoint full controls moved (want 0: copied); engine-wide 0 of 116 own-checkpoint lines moved (info: admitted to the same slot) PASS
==> (path) BASE2: 0 of 48 own-checkpoint full controls moved (want 0: copied); engine-wide 0 of 116 own-checkpoint lines moved (info: admitted to the same slot) PASS
==> (a) 9K full: L6 p50 34.8 ms vs BASE 85.1 / BASE2 87.8 ms (-50.3 ms vs the faster; own-checkpoint n 12/12/12; drift 3.2 %): small cell, not above 97.1 ms INFO
==> (a) 32K full: L6 p50 82.2 ms vs BASE 152.9 / BASE2 126.6 ms (-44.4 ms vs the faster; own-checkpoint n 12/12/12; drift 20.8 %): BASE / BASE2 drift 20.8 % > 10 % INCONCLUSIVE
==> (a) 64K full: L6 p50 144.8 ms vs BASE 231.3 / BASE2 235.8 ms (-86.6 ms vs the faster; own-checkpoint n 12/12/12; drift 1.9 %): want <= min - 40 = 191.3 ms PASS
==> (a) 128K full: L6 p50 244.6 ms vs BASE 357.5 / BASE2 347.8 ms (-103.2 ms vs the faster; own-checkpoint n 12/12/12; drift 2.8 %): want <= min - 40 = 307.8 ms PASS
==> (b) 9K turn prompt_ms: L6 p50 419.0 ms vs BASE 419.0 / BASE2 425.0 ms, cap 456.2 ms (n 13/13/13 with valid setup + class line) PASS
==> (b) 9K turn TTFT: L6 p50 440.4 ms vs BASE 440.6 / BASE2 445.8 ms, cap 478.1 ms (n 13/13/13 with valid setup + class line) PASS
==> (b) 9K chain prompt_ms: L6 p50 365.0 ms vs BASE 360.0 / BASE2 360.0 ms, cap 388.0 ms (n 13/13/13 with valid setup + class line) PASS
==> (b) 9K chain TTFT: L6 p50 386.4 ms vs BASE 381.2 / BASE2 381.5 ms, cap 410.6 ms (n 13/13/13 with valid setup + class line) PASS
==> (b) 9K full prompt_ms (A request): not logged (no prompt line for the A requests) INFO
==> (b) 9K full TTFT (A request): L6 p50 255.5 ms vs BASE 254.5 / BASE2 255.0 ms, cap 277.8 ms PASS
==> (b) 32K turn prompt_ms: L6 p50 484.0 ms vs BASE 487.0 / BASE2 483.0 ms, cap 521.4 ms (n 13/13/13 with valid setup + class line) PASS
==> (b) 32K turn TTFT: L6 p50 516.7 ms vs BASE 517.3 / BASE2 513.8 ms, cap 553.2 ms (n 13/13/13 with valid setup + class line) PASS
==> (b) 32K chain prompt_ms: L6 p50 500.0 ms vs BASE 500.0 / BASE2 497.0 ms, cap 535.0 ms (n 13/13/13 with valid setup + class line) PASS
==> (b) 32K chain TTFT: L6 p50 529.6 ms vs BASE 529.8 / BASE2 527.6 ms, cap 566.3 ms (n 13/13/13 with valid setup + class line) PASS
==> (b) 32K full prompt_ms (A request): not logged (no prompt line for the A requests) INFO
==> (b) 32K full TTFT (A request): L6 p50 275.0 ms vs BASE 274.0 / BASE2 275.0 ms, cap 298.8 ms PASS
==> (b) 64K turn prompt_ms: L6 p50 852.0 ms vs BASE 841.0 / BASE2 855.0 ms, cap 907.8 ms (n 13/13/13 with valid setup + class line) PASS
==> (b) 64K turn TTFT: L6 p50 896.1 ms vs BASE 885.4 / BASE2 898.5 ms, cap 953.4 ms (n 13/13/13 with valid setup + class line) PASS
==> (b) 64K chain prompt_ms: L6 p50 754.0 ms vs BASE 741.0 / BASE2 753.0 ms, cap 800.6 ms (n 13/13/13 with valid setup + class line) PASS
==> (b) 64K chain TTFT: L6 p50 796.6 ms vs BASE 784.4 / BASE2 795.5 ms, cap 845.3 ms (n 13/13/13 with valid setup + class line) PASS
==> (b) 64K full prompt_ms (A request): not logged (no prompt line for the A requests) INFO
==> (b) 64K full TTFT (A request): L6 p50 579.5 ms vs BASE 600.5 / BASE2 581.0 ms, cap 640.5 ms PASS
==> (b) 128K turn prompt_ms: L6 p50 626.0 ms vs BASE 624.0 / BASE2 629.0 ms, cap 670.5 ms (n 13/13/13 with valid setup + class line) PASS
==> (b) 128K turn TTFT: L6 p50 701.0 ms vs BASE 697.3 / BASE2 703.1 ms, cap 748.3 ms (n 13/13/13 with valid setup + class line) PASS
==> (b) 128K chain prompt_ms: L6 p50 864.0 ms vs BASE 851.0 / BASE2 870.0 ms, cap 923.5 ms (n 13/13/13 with valid setup + class line) PASS
==> (b) 128K chain TTFT: L6 p50 936.1 ms vs BASE 926.6 / BASE2 942.4 ms, cap 999.5 ms (n 13/13/13 with valid setup + class line) PASS
==> (b) 128K full prompt_ms (A request): not logged (no prompt line for the A requests) INFO
==> (b) 128K full TTFT (A request): L6 p50 330.0 ms vs BASE 334.0 / BASE2 328.5 ms, cap 360.7 ms PASS
==> info checkpoint timing BASE: capture stopped capture_ms p50 22.6 (n 116), discard_ms p50 0.0 (n 448), checkpoint-pool lines 0 INFO
==> info checkpoint timing L6: capture stopped capture_ms p50 22.9 (n 116), discard_ms p50 0.0 (n 448), checkpoint-pool lines 0 INFO
==> info checkpoint timing BASE2: capture stopped capture_ms p50 22.5 (n 116), discard_ms p50 0.0 (n 448), checkpoint-pool lines 0 INFO
==> info checkpoint timing VL6: capture stopped capture_ms p50 22.0 (n 34), discard_ms p50 0.0 (n 144), checkpoint-pool lines 0 INFO
==> info checkpoint timing HBASE: capture stopped capture_ms p50 21.5 (n 34), discard_ms p50 0.0 (n 144), checkpoint-pool lines 0 INFO
==> (c) identity BASE / L6 / BASE2: 112 of 112 keys identical in all three PASS
==> (c) identity VL6 vs HBASE T2 turn / chain (reply sha256): 32 of 32 expected keys equal (32 pairs) PASS
==> (c) hash HBASE vs VL6 T2 turn / chain (STATE_HASH, every field but mtp, ple_prev included): 32 of 32 expected keys equal (32 pairs); mtp differs on 16 (info) PASS
==> (c) identity VL6 vs HBASE full A (reply sha256): 12 of 12 expected keys equal (12 pairs) PASS
==> (c) hash HBASE vs VL6 full A (STATE_HASH, every field but mtp, ple_prev included): 12 of 12 expected keys equal (12 pairs); mtp differs on 7 (info) PASS
==> (c) identity VL6 vs HBASE sibling A2 (reply sha256): 6 of 6 expected keys equal (6 pairs) PASS
==> (c) hash HBASE vs VL6 sibling A2 (STATE_HASH, every field but mtp, ple_prev included): 6 of 6 expected keys equal (6 pairs) PASS
==> (c) identity VL6 vs HBASE sibling A3 (reply sha256): 6 of 6 expected keys equal (6 pairs) PASS
==> (c) hash HBASE vs VL6 sibling A3 (STATE_HASH, every field but mtp, ple_prev included): 6 of 6 expected keys equal (6 pairs) PASS
==> (c) path under test VL6 / HBASE: VL6 18 of 18 own-checkpoint full give-backs moved (want >= 1), HBASE 0 of 18 moved (want 0), VL6 counted sibling reps with A2 from cache-restore 4 (want >= 1) PASS
==> (c) full-A move/copy pair VL6 / HBASE: 9 full A key(s) >= 32K moved in VL6, copied in HBASE, replies and STATE_HASH equal (want >= 1): 32K rep 0, 32K rep 1, 32K rep 2, 64K rep 0, 64K rep 1, 64K rep 2 PASS
==> info (sib) 9K BASE: 6 of 6 reps counted (step 1 valid 6, C errors 0; moved 0), A parked after C 6; A2 sources cache-restore:5 cold:1; A2 prompt_ms p50 616.0, A2 TTFT p50 all sources 636.2, A3 TTFT p50 340.4 / prompt_ms p50 319.5 ms INFO
==> info (sib) 9K BASE2: 6 of 6 reps counted (step 1 valid 6, C errors 0; moved 0), A parked after C 6; A2 sources cache-restore:5 cold:1; A2 prompt_ms p50 620.0, A2 TTFT p50 all sources 640.5, A3 TTFT p50 343.6 / prompt_ms p50 323.0 ms INFO
==> info (sib) 9K L6: 6 of 6 reps counted (step 1 valid 6, C errors 0; moved 6), A parked after C 6; A2 sources cache-restore:5 cold:1; A2 prompt_ms p50 617.5, A2 TTFT p50 all sources 638.3, A3 TTFT p50 342.1 / prompt_ms p50 321.0 ms INFO
==> (sib-n) 9K: counted sibling reps (step 1 valid, C ok, A2 / A3 ok) BASE 6 / L6 6 / BASE2 6 (want >= 5 each; below 32K info only) PASS
==> (sib-decidable) 9K BASE: A2 from slot S_A's turn checkpoint in 0 of 6 counted reps (0 %, want >= 70 %; below 32K info only) INFO
==> (sib-decidable) 9K BASE2: A2 from slot S_A's turn checkpoint in 0 of 6 counted reps (0 %, want >= 70 %; below 32K info only) INFO
==> (sib-path) 9K L6: A2 from cache-restore in 5 of 6 counted reps (83 %, want >= 70 %; below 32K info only) PASS
==> (sib-ttft) 9K: A2 TTFT p50 BASE - / BASE2 - / L6 637.3 ms (n 0/0 same-slot, L6 5 cache-restore) - missing INFO
==> info (sib) 32K BASE: 6 of 6 reps counted (step 1 valid 6, C errors 0; moved 0), A parked after C 6; A2 sources cache-restore:5 cold:1; A2 prompt_ms p50 1455.5, A2 TTFT p50 all sources 1485.2, A3 TTFT p50 358.6 / prompt_ms p50 328.5 ms INFO
==> info (sib) 32K BASE2: 6 of 6 reps counted (step 1 valid 6, C errors 0; moved 0), A parked after C 6; A2 sources cache-restore:5 cold:1; A2 prompt_ms p50 1463.5, A2 TTFT p50 all sources 1493.5, A3 TTFT p50 361.1 / prompt_ms p50 330.0 ms INFO
==> info (sib) 32K L6: 6 of 6 reps counted (step 1 valid 6, C errors 0; moved 6), A parked after C 6; A2 sources cache-restore:5 cold:1; A2 prompt_ms p50 1464.5, A2 TTFT p50 all sources 1494.0, A3 TTFT p50 359.5 / prompt_ms p50 328.5 ms INFO
==> (sib-n) 32K: counted sibling reps (step 1 valid, C ok, A2 / A3 ok) BASE 6 / L6 6 / BASE2 6 (want >= 5 each) PASS
==> (sib-decidable) 32K BASE: A2 from slot S_A's turn checkpoint in 0 of 6 counted reps (0 %, want >= 70 %) INCONCLUSIVE
==> (sib-decidable) 32K BASE2: A2 from slot S_A's turn checkpoint in 0 of 6 counted reps (0 %, want >= 70 %) INCONCLUSIVE
==> (sib-path) 32K L6: A2 from cache-restore in 5 of 6 counted reps (83 %, want >= 70 %) PASS
==> (sib-ttft) 32K: A2 TTFT p50 BASE - / BASE2 - / L6 1493.9 ms (n 0/0 same-slot, L6 5 cache-restore) - missing INCONCLUSIVE
==> (sib-identity) BASE / L6 / BASE2: 24 of 24 A2 / A3 replies identical in all three PASS
==> (sib) prerequisite (sib-decidable) failed at >= 32K (32K BASE; 32K BASE2): the verdict is INCONCLUSIVE unless another criterion FAILs; sibling FAIL(s) reported as INFO only: none INCONCLUSIVE
==> info 9K turn: give-back total p50 BASE 122.9 / L6 127.3 ms; T2 TTFT p50 BASE 440.6 / L6 440.4 ms INFO
==> info 9K chain: give-back total p50 BASE 140.8 / L6 147.1 ms; T2 TTFT p50 BASE 381.2 / L6 386.4 ms INFO
==> info 32K turn: give-back total p50 BASE 176.6 / L6 175.4 ms; T2 TTFT p50 BASE 517.3 / L6 516.7 ms INFO
==> info 32K chain: give-back total p50 BASE 273.4 / L6 275.8 ms; T2 TTFT p50 BASE 529.8 / L6 529.6 ms INFO
==> info 64K turn: give-back total p50 BASE 239.5 / L6 245.1 ms; T2 TTFT p50 BASE 885.4 / L6 896.1 ms INFO
==> info 64K chain: give-back total p50 BASE 513.9 / L6 519.2 ms; T2 TTFT p50 BASE 784.4 / L6 796.6 ms INFO
==> info 128K turn: give-back total p50 BASE 299.8 / L6 298.3 ms; T2 TTFT p50 BASE 697.3 / L6 701.0 ms INFO
==> info 128K chain: give-back total p50 BASE 616.2 / L6 616.5 ms; T2 TTFT p50 BASE 926.6 / L6 936.1 ms INFO

==> decide L6: INCONCLUSIVE - inconclusive: (a) 32K BASE / BASE2 drift 20.8 % > 10 %; (sib-decidable) 32K BASE; (sib-decidable) 32K BASE2; (sib-ttft) 32K no data; (sib) prerequisite: (sib-decidable) failed at >= 32K (41 criteria passed)

Limits of this window: each arm starts a fresh test server with an empty tier dir (far from production's RAM floor and its checkpoint-pool history); T1 / B, the full controls and the sibling setups run batch (in the timed arms their replies are timing only; VL6 vs HBASE compare the full A replies and STATE_HASH as well); STATE_HASH covers stage 0 only; the full A request's prompt_ms only where the engine logged a prompt line for it (else its TTFT stands in); the sibling cell has one parked conversation and one cold foreign request per rep, not production's cache pressure.

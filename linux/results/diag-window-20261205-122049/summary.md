# diag window summary (diag-window-20261205-122049)

Arms run: BASE-T MSGOFF PT BASE-T2 SO; planned: BASE-T MSGOFF PT BASE-T2 SO. Pre-registration: README-diag.md (2026-12-05).

==> global BASE-T: MMQ 48 of 48, TAIL startup 8192, trace read lines 382, cut lines 108, timing lines 0, overlap lines 0, restarts 0, power.limit 380.00, speed 6671 tok/s: ok
==> global MSGOFF: MMQ 48 of 48, TAIL startup None, trace read lines 274, cut lines 0, timing lines 0, overlap lines 0, restarts 0, power.limit 380.00, speed 6647 tok/s: ok
==> global PT: MMQ 48 of 48, TAIL startup 8192, trace read lines 0, cut lines 0, timing lines 3285, overlap lines 0, restarts 0, power.limit 380.00, speed 6564 tok/s: ok
==> global BASE-T2: MMQ 48 of 48, TAIL startup 8192, trace read lines 89, cut lines 17, timing lines 0, overlap lines 0, restarts 0, power.limit 380.00, speed 6716 tok/s: ok
==> global SO: MMQ 48 of 48, TAIL startup 8192, trace read lines 0, cut lines 0, timing lines 943, overlap lines 312, restarts 0, power.limit 380.00, speed 5325 tok/s: NOT ok: speed 5325 tok/s more than 15 % from the first arm's 6671

## P-B (fused cut read pre-test)
==> P-B (i) read parts: BASE-T R>=12k with a cut + 2 batched parts 100.0 % of 100 (want >= 80), MSGOFF R>=12k without a cut + 1 batched part 100.0 % of 100 (want >= 80); BASE-T R=5k with 1 batched part and no cut 25 of 25 (INFO): PASS

| R | N | pairs (Codex rule + message checkpoint line) | BASE-T p50 ms | MSGOFF p50 ms | delta p50 (upper bound) | message checkpoint p50 ms (sync + save) | fusable = delta - message checkpoint | p50 of paired fusable | bar | cell |
|---|---|---|---|---|---|---|---|---|---|---|
| 12K | 150 | 5 of 5 (5 loose: same resume, any give-back) | 420 | 333 | 87 | 5.7 | 81 | 81 | 100 | FAIL |
| 12K | 400 | 5 of 5 (5 loose: same resume, any give-back) | 512 | 380 | 132 | 5.6 | 126 | 124 | 100 | PASS |
| 12K | 900 | 5 of 5 (5 loose: same resume, any give-back) | 567 | 437 | 130 | 5.7 | 124 | 124 | 100 | PASS |
| 12K | 2000 | 5 of 5 (5 loose: same resume, any give-back) | 704 | 569 | 135 | 5.8 | 129 | 127 | 60 | PASS |
| 12K | 5000 | 5 of 5 (5 loose: same resume, any give-back) | 1083 | 951 | 132 | 5.7 | 126 | 120 | 60 | PASS |
| 32K | 150 | 5 of 5 (5 loose: same resume, any give-back) | 466 | 382 | 84 | 5.8 | 78 | 76 | 100 | FAIL |
| 32K | 400 | 5 of 5 (5 loose: same resume, any give-back) | 564 | 431 | 133 | 5.8 | 127 | 124 | 100 | PASS |
| 32K | 900 | 5 of 5 (5 loose: same resume, any give-back) | 629 | 492 | 137 | 5.7 | 131 | 132 | 100 | PASS |
| 32K | 2000 | 5 of 5 (5 loose: same resume, any give-back) | 773 | 632 | 141 | 5.8 | 135 | 135 | 60 | PASS |
| 32K | 5000 | 5 of 5 (5 loose: same resume, any give-back) | 1152 | 1019 | 133 | 5.8 | 127 | 127 | 60 | PASS |
| 64K | 150 | 5 of 5 (5 loose: same resume, any give-back) | 555 | 473 | 82 | 5.8 | 76 | 76 | 100 | FAIL |
| 64K | 400 | 5 of 5 (5 loose: same resume, any give-back) | 650 | 517 | 133 | 5.8 | 127 | 127 | 100 | PASS |
| 64K | 900 | 5 of 5 (5 loose: same resume, any give-back) | 721 | 579 | 142 | 5.7 | 136 | 136 | 100 | PASS |
| 64K | 2000 | 5 of 5 (5 loose: same resume, any give-back) | 877 | 722 | 155 | 5.7 | 149 | 149 | 60 | PASS |
| 64K | 5000 | 5 of 5 (5 loose: same resume, any give-back) | 1268 | 1130 | 138 | 5.7 | 132 | 131 | 60 | PASS |
| 128K | 150 | 5 of 5 (5 loose: same resume, any give-back) | 680 | 582 | 98 | 5.7 | 92 | 99 | 100 | FAIL |
| 128K | 400 | 5 of 5 (5 loose: same resume, any give-back) | 769 | 646 | 123 | 5.8 | 117 | 118 | 100 | PASS |
| 128K | 900 | 5 of 5 (5 loose: same resume, any give-back) | 857 | 722 | 135 | 5.7 | 129 | 135 | 100 | PASS |
| 128K | 2000 | 5 of 5 (5 loose: same resume, any give-back) | 1008 | 873 | 135 | 5.7 | 129 | 130 | 60 | PASS |
| 128K | 5000 | 5 of 5 (5 loose: same resume, any give-back) | 1468 | 1342 | 126 | 5.8 | 120 | 118 | 60 | PASS |

==> P-B (ii) fusable part (delta p50 - message checkpoint p50) in every R>=12k cell (>= 100 ms N<=900, >= 60 ms N 2000/5000; delta alone is an upper bound): FAIL - below the bar: 12K N150 (fusable 81 = delta 87 - message checkpoint 5.7 < 100 ms); 32K N150 (fusable 78 = delta 84 - message checkpoint 5.8 < 100 ms); 64K N150 (fusable 76 = delta 82 - message checkpoint 5.8 < 100 ms); 128K N150 (fusable 92 = delta 98 - message checkpoint 5.7 < 100 ms)
==> P-B (iii) control R=5k MSGOFF vs BASE-T within +-3 % (or 5 ms): PASS (5K N150: BASE-T 322 / MSGOFF 316 ms (-1.9 %) ok; 5K N400: BASE-T 367 / MSGOFF 358 ms (-2.5 %) ok; 5K N900: BASE-T 419 / MSGOFF 416 ms (-0.7 %) ok; 5K N2000: BASE-T 547 / MSGOFF 546 ms (-0.2 %) ok; 5K N5000: BASE-T 919 / MSGOFF 922 ms (0.3 %) ok); drift BASE-T2 vs BASE-T median |p50 ratio - 1| 0.96 % (want < 3): PASS (5K N150 0.0 %; 5K N400 -2.2 %; 5K N900 -0.5 %; 5K N2000 -0.5 %; 5K N5000 -0.9 %; 32K N150 1.9 %; 32K N400 1.4 %; 32K N900 1.3 %; 32K N2000 1.0 %; 32K N5000 0.2 %): PASS
==> P-B diagnostic: NOT CONFIRMED (arm proofs ok, (i) PASS, (ii) FAIL, (iii) PASS; diagnostic only, no deploy decision)
==> P-B fused cut read build: NO-GO (on the fusable part, not on the MSGOFF delta, which also removes the message checkpoint)

## P-C (selective KV staging pre-test)

| arm | R | N | warm reads | kv stage ms/read p50 (min-max) | per 512-chunk | max line ms | GPU ms/read p50 | qsa select p50 | qsa attn p50 | prompt_ms p50 | timing lines/read | overlap % p50 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| PT | 32K | 256 | 3 of 3 | 0 (0-0) | 0.0 | 0 | 170 | 4 | 12 | 192 | 4 | - |
| PT | 32K | 512 | 3 of 3 | 0 (0-0) | 0.0 | 0 | 323 | 9 | 23 | 296 | 7 | - |
| PT | 32K | 2048 | 3 of 3 | 0 (0-0) | 0.0 | 0 | 1041 | 35 | 74 | 482 | 16 | - |
| PT | 64K | 256 | 3 of 3 | 0 (0-0) | 0.0 | 0 | 183 | 8 | 12 | 206 | 4 | - |
| PT | 64K | 512 | 3 of 3 | 7 (0-14) | 7.0 | 3 | 340 | 17 | 22 | 305 | 7 | - |
| PT | 64K | 2048 | 3 of 3 | 6 (4-6) | 1.5 | 3 | 1092 | 66 | 77 | 507 | 16 | - |
| PT | 128K | 256 | 3 of 3 | 3 (3-4) | 3.0 | 2 | 221 | 17 | 12 | 245 | 4 | - |
| PT | 128K | 512 | 3 of 3 | 0 (0-68) | 0.0 | 0 | 297 | 33 | 20 | 324 | 4 | - |
| PT | 128K | 2048 | 3 of 3 | 54 (1-55) | 13.5 | 16 | 1257 | 116 | 80 | 575 | 16 | - |
| PT | 250K | 256 | 3 of 3 | 86 (70-90) | 86.0 | 27 | 315 | 29 | 12 | 347 | 4 | - |
| PT | 250K | 512 | 3 of 3 | 34 (25-203) | 34.0 | 15 | 375 | 62 | 20 | 461 | 4 | - |
| PT | 250K | 2048 | 3 of 3 | 321 (314-330) | 80.2 | 46 | 1737 | 238 | 81 | 1290 | 16 | - |
| SO | 128K | 256 | 2 of 2 | 4 (3-4) | 3.5 | 2 | 227 | 30 | 11 | 257 | 4 | 38.0 |
| SO | 128K | 512 | 2 of 2 | 0 (0-0) | 0.0 | 0 | 320 | 58 | 20 | 346 | 4 | 37.5 |

==> P-C kv half: PT kv stage per read at 128K: N=256 3 ms (3 reads), N=512 0 ms (3 reads); want >= 60 ms both (exposed wait under STRATA_KV_PREFETCH=1): NO-GO
==> P-C SO (INFO, timings not comparable: a sync per chunk on stage 0): selection overlap at 128K p50 37.8 % of the per-query cells over 4 chunk lines (16-query tiles, first QSA layer; NOT the union vs p0)
==> P-C Go/No-Go (Gemini L7-C1: build only if kv stage >= 60 ms at 128K N=256-512 AND block union < 40 % of p0): kv half NO-GO; union half NOT MEASURED (production's binary has no selected-block union counter: needs a build) -> NO-GO; diagnostic only

==> decide: diagnostic only - P-B NOT CONFIRMED; P-C kv half NO-GO (union half not measured); no deploy decision

Limits of this window: each arm starts a fresh test server with an empty tier dir (far from production's RAM floor); P-B replays sibling forks of one base per (user, R) with a fixed answer text (not the model's own answer), solo, greedy; P-C 'kv stage' is the exposed wait under STRATA_KV_PREFETCH=1, not the copy; the union half of the L7-C1 gate needs a build; SO's timings are perturbed by its per-chunk sync.

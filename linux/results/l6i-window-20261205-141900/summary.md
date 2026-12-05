# L6I window summary (log-only binary) l6i12051419
(l6i: judged are (c) identity BASE / L6I / BASE2 and STATE_HASH VL6I vs HBASE, (b') no regression per class, (log) the two new lines and the unchanged give-back line, (global) validity; README-l6i.md 'Pre-registration')

arms run: BASE L6I BASE2 VL6I HBASE; planned: BASE L6I BASE2 VL6I HBASE

## Validity per arm
arm | MMQ in place | GIVEBACK_DIRECT startup | GIVEBACK_MOVE startup | power.limit | restarts | speed tok/s (vs BASE) | slot restore failed | CUDA error
--- | --- | --- | --- | --- | --- | --- | --- | ---
BASE | (48, 48) | (1, 0, 1) | on | [380] | 0 | 7123 (+0.0 %) | 0 | 0
==> (global) BASE: MMQ 48 of 48, startup lines, one power.limit, no restart, speed within 15 % PASS
L6I | (48, 48) | (1, 0, 1) | on | [380] | 0 | 7178 (+0.8 %) | 0 | 0
==> (global) L6I: MMQ 48 of 48, startup lines, one power.limit, no restart, speed within 15 % PASS
BASE2 | (48, 48) | (1, 0, 1) | on | [380] | 0 | 7144 (+0.3 %) | 0 | 0
==> (global) BASE2: MMQ 48 of 48, startup lines, one power.limit, no restart, speed within 15 % PASS
VL6I | (48, 48) | (1, 0, 1) | on | [380] | 0 | - (-) | 0 | 0
==> (global) VL6I: MMQ 48 of 48, startup lines, one power.limit, no restart PASS
HBASE | (48, 48) | (1, 0, 1) | on | [380] | 0 | - (-) | 0 | 0
==> (global) HBASE: MMQ 48 of 48, startup lines, one power.limit, no restart PASS

## The log lines (l6i binary: L6I / VL6I; production's binary: BASE / BASE2 / HBASE)
==> (log) BASE (production's binary): split lines 0, read cuts lines 0 (want 0 and 0) PASS
==> (log) L6I: read cuts lines 106 (all parse, parts consistent: yes), split lines 51 (all parse, rest_ms >= -1: yes; rest_ms min 0.0; paired 51 of 51 give-back lines); telemetry: 5 completed P-B 12K N900 read cuts line(s) with a message cut ck=ok between two batched parts and n = the request's prompt tokens (qualifying lines 5, valid P-B requests 5) PASS
==> info (log) L6I: give-back lines 51, split lines 51 (right after a give-back line of the same slot / tokens / total: 51; split copy_ms = the line's copy_ms 51 of 51); read cuts 106 (with a message cut 34, ck=fail parts 0, cancelled 0, first part from = resume 106); prompt lines 160 INFO
==> info (log) L6I split p50 (all, n 51): total 172.9 = copy 38.8 + lane 5.2 (give 32680) + discard 0.0 + rest 12.0 ms INFO
==> info (log) L6I split p50 (>= 16K tokens, n 39): total 274.6 = copy 44.5 + lane 7.1 (give 32690) + discard 0.0 + rest 132.1 ms INFO
==> (log) BASE2 (production's binary): split lines 0, read cuts lines 0 (want 0 and 0) PASS
==> (log) VL6I: read cuts lines 13 (all parse, parts consistent: yes), split lines 8 (all parse, rest_ms >= -1: yes; rest_ms min 0.0; paired 8 of 8 give-back lines) PASS
==> info (log) VL6I: give-back lines 8, split lines 8 (right after a give-back line of the same slot / tokens / total: 8; split copy_ms = the line's copy_ms 8 of 8); read cuts 13 (with a message cut 4, ck=fail parts 0, cancelled 0, first part from = resume 13); prompt lines 21 INFO
==> info (log) VL6I split p50 (all, n 8): total 125.2 = copy 36.0 + lane 4.6 (give 32666) + discard 0.0 + rest 70.5 ms INFO
==> info (log) VL6I split p50 (>= 16K tokens, n 6): total 169.6 = copy 36.5 + lane 4.6 (give 32684) + discard 0.0 + rest 128.7 ms INFO
==> (log) HBASE (production's binary): split lines 0, read cuts lines 0 (want 0 and 0) PASS
==> (log) give-back line format: GB_RE matches every 'gave back ... tokens of this conversation' line (BASE 51 of 51, L6I 51 of 51, BASE2 51 of 51, VL6I 8 of 8, HBASE 8 of 8) PASS

## (c) identity and STATE_HASH
==> (c) identity BASE / L6I / BASE2 (reply sha256): 39 of 39 planned keys identical in all three (T2 24, sibling 10, P-B 5) PASS
==> (c) identity VL6I vs HBASE T2 turn / chain (reply sha256): 4 of 4 expected keys equal (4 pairs) PASS
==> (c) hash HBASE vs VL6I T2 turn / chain (STATE_HASH, every field but mtp, ple_prev included, |dL| <= 2): 4 of 4 expected keys equal (4 pairs) PASS
==> (c) identity VL6I vs HBASE full A (reply sha256): 2 of 2 expected keys equal (2 pairs) PASS
==> (c) hash HBASE vs VL6I full A (STATE_HASH, every field but mtp, ple_prev included, |dL| <= 2): 2 of 2 expected keys equal (2 pairs); mtp differs on 1 (info) PASS

## (b') no regression: p50 L6I <= max(p50 BASE, p50 BASE2) x 1.05 + 10 ms per class (n >= 5 in every arm)
==> (b') T2 32K turn prompt_ms: L6I p50 475.0 ms vs BASE 478.0 / BASE2 477.0 ms (n 5/5/5), cap 511.9 ms PASS
==> info (b') T2 32K turn prompt_ms rep-keyed pairs L6I vs BASE2 (the faster p50): 5 pair(s), L6I - BASE2 median 0.0 ms (min -8.0, max 9.0), within BASE2 x 1.05 + 10 ms 5 of 5, L6I faster 2 INFO
==> (b') T2 32K turn ttft: L6I p50 504.9 ms vs BASE 508.2 / BASE2 506.5 ms (n 5/5/5), cap 543.6 ms PASS
==> info (b') T2 32K turn ttft rep-keyed pairs L6I vs BASE2 (the faster p50): 5 pair(s), L6I - BASE2 median 0.8 ms (min -7.7, max 9.3), within BASE2 x 1.05 + 10 ms 5 of 5, L6I faster 2 INFO
==> (b') T2 32K chain prompt_ms: L6I p50 494.0 ms vs BASE 498.0 / BASE2 496.0 ms (n 5/5/5), cap 532.9 ms PASS
==> info (b') T2 32K chain prompt_ms rep-keyed pairs L6I vs BASE2 (the faster p50): 5 pair(s), L6I - BASE2 median -3.0 ms (min -4.0, max -1.0), within BASE2 x 1.05 + 10 ms 5 of 5, L6I faster 5 INFO
==> (b') T2 32K chain ttft: L6I p50 524.1 ms vs BASE 527.8 / BASE2 526.3 ms (n 5/5/5), cap 564.2 ms PASS
==> info (b') T2 32K chain ttft rep-keyed pairs L6I vs BASE2 (the faster p50): 5 pair(s), L6I - BASE2 median -2.3 ms (min -4.7, max 1.1), within BASE2 x 1.05 + 10 ms 5 of 5, L6I faster 4 INFO
==> (b') full 32K give-back total: L6I p50 90.0 ms vs BASE 79.6 / BASE2 78.1 ms (n 5/5/5), cap 93.6 ms PASS
==> info (b') full 32K give-back total rep-keyed pairs L6I vs BASE2 (the faster p50): 5 pair(s), L6I - BASE2 median 13.4 ms (min 8.0, max 17.3), within BASE2 x 1.05 + 10 ms 3 of 5, L6I faster 0 INFO
==> (b') T2 128K turn prompt_ms: L6I p50 628.0 ms vs BASE 626.0 / BASE2 631.0 ms (n 5/5/5), cap 672.6 ms PASS
==> info (b') T2 128K turn prompt_ms rep-keyed pairs L6I vs BASE (the faster p50): 5 pair(s), L6I - BASE median 3.0 ms (min -6.0, max 8.0), within BASE x 1.05 + 10 ms 5 of 5, L6I faster 2 INFO
==> (b') T2 128K turn ttft: L6I p50 701.3 ms vs BASE 699.3 / BASE2 704.3 ms (n 5/5/5), cap 749.5 ms PASS
==> info (b') T2 128K turn ttft rep-keyed pairs L6I vs BASE (the faster p50): 5 pair(s), L6I - BASE median 2.4 ms (min -5.7, max 7.6), within BASE x 1.05 + 10 ms 5 of 5, L6I faster 1 INFO
==> (b') T2 128K chain prompt_ms: L6I p50 862.0 ms vs BASE 861.0 / BASE2 864.0 ms (n 5/5/5), cap 917.2 ms PASS
==> info (b') T2 128K chain prompt_ms rep-keyed pairs L6I vs BASE (the faster p50): 5 pair(s), L6I - BASE median -1.0 ms (min -4.0, max 38.0), within BASE x 1.05 + 10 ms 5 of 5, L6I faster 3 INFO
==> (b') T2 128K chain ttft: L6I p50 939.4 ms vs BASE 935.1 / BASE2 938.9 ms (n 5/5/5), cap 995.8 ms PASS
==> info (b') T2 128K chain ttft rep-keyed pairs L6I vs BASE (the faster p50): 5 pair(s), L6I - BASE median 0.0 ms (min -6.3, max 43.8), within BASE x 1.05 + 10 ms 5 of 5, L6I faster 2 INFO
==> (b') full 128K give-back total: L6I p50 276.5 ms vs BASE 243.0 / BASE2 250.3 ms (n 5/5/5), cap 272.8 ms FAIL
==> info (b') full 128K give-back total rep-keyed pairs L6I vs BASE (the faster p50): 5 pair(s), L6I - BASE median 33.8 ms (min 27.9, max 42.0), within BASE x 1.05 + 10 ms 0 of 5, L6I faster 0 INFO
==> (b') sibling 32K A2 ttft: L6I p50 406.6 ms vs BASE 404.2 / BASE2 406.0 ms (n 5/5/5), cap 436.3 ms PASS
==> info (b') sibling 32K A2 ttft rep-keyed pairs L6I vs BASE (the faster p50): 5 pair(s), L6I - BASE median 2.1 ms (min -0.8, max 3.6), within BASE x 1.05 + 10 ms 5 of 5, L6I faster 1 INFO
==> (b') sibling 32K A2 prompt_ms: L6I p50 376.0 ms vs BASE 374.0 / BASE2 376.0 ms (n 5/5/5), cap 404.8 ms PASS
==> info (b') sibling 32K A2 prompt_ms rep-keyed pairs L6I vs BASE (the faster p50): 5 pair(s), L6I - BASE median 1.0 ms (min -1.0, max 3.0), within BASE x 1.05 + 10 ms 5 of 5, L6I faster 1 INFO
==> (b') sibling 32K A3 ttft: L6I p50 201.1 ms vs BASE 200.4 / BASE2 200.4 ms (n 5/5/5), cap 220.4 ms PASS
==> info (b') sibling 32K A3 ttft rep-keyed pairs L6I vs BASE (the faster p50): 5 pair(s), L6I - BASE median 2.3 ms (min -16.9, max 20.1), within BASE x 1.05 + 10 ms 4 of 5, L6I faster 2 INFO
==> (b') sibling 32K A3 prompt_ms: L6I p50 171.0 ms vs BASE 171.0 / BASE2 170.0 ms (n 5/5/5), cap 189.6 ms PASS
==> info (b') sibling 32K A3 prompt_ms rep-keyed pairs L6I vs BASE2 (the faster p50): 5 pair(s), L6I - BASE2 median 5.0 ms (min 0.0, max 21.0), within BASE2 x 1.05 + 10 ms 4 of 5, L6I faster 0 INFO
==> (b') P-B 12K N900 prompt_ms: L6I p50 572.0 ms vs BASE 583.0 / BASE2 572.0 ms (n 5/5/5), cap 622.1 ms PASS
==> info (b') P-B 12K N900 prompt_ms rep-keyed pairs L6I vs BASE2 (the faster p50): 5 pair(s), L6I - BASE2 median -2.0 ms (min -11.0, max 1.0), within BASE2 x 1.05 + 10 ms 5 of 5, L6I faster 4 INFO
==> (b') P-B 12K N900 ttft: L6I p50 595.0 ms vs BASE 605.0 / BASE2 594.0 ms (n 5/5/5), cap 645.2 ms PASS
==> info (b') P-B 12K N900 ttft rep-keyed pairs L6I vs BASE2 (the faster p50): 5 pair(s), L6I - BASE2 median -1.0 ms (min -11.0, max 3.0), within BASE2 x 1.05 + 10 ms 5 of 5, L6I faster 4 INFO

==> decide L6I (l6i, log-only): FAIL - failed: (b') full 128K give-back total (31 criteria passed)

Limits of this window: each arm starts a fresh test server with an empty tier dir (far from production's RAM floor and its checkpoint-pool history); a 60-minute outage holds 5 values per class and timed arm (T2 5 + the priming rep, 5 fulls per size, 5 sibling reps, 5 P-B requests), so (b') compares p50s of 5 values (a class with n < 5 in any arm is INCONCLUSIVE); VL6I / HBASE hold 32K x 1 (+ prime) and 2 fulls; full A / B and the sibling setups run batch (timing only, no identity); STATE_HASH covers stage 0 only; the P-B workload replays a fixed answer, solo and greedy, not production's concurrency.

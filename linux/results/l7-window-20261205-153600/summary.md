# L7 window summary (STRATA_CHECKS_FREE_DEFER) l712051536
(l7: judged are (c) identity over the six timed arms and STATE_HASH VL7ON vs HBASE, (drift) BASE vs BASE2, (b'') the build (OFF pooled vs BASE pooled), (b-on) the switch (ON pooled vs OFF pooled and vs BASE pooled), (gain) the cold read after many checkpoints, (log) the L7 and l6i lines, (global) validity; README-l7.md 'Pre-registration')

arms run: BASE L7OFF L7ON BASE2 L7ON2 L7OFF2 VL7ON HBASE; planned: BASE L7OFF L7ON BASE2 L7ON2 L7OFF2 VL7ON HBASE

## Validity per arm
arm | MMQ in place | GIVEBACK_DIRECT startup | GIVEBACK_MOVE startup | CHECKS_FREE_DEFER startup | power.limit | restarts | speed tok/s (vs BASE) | slot restore failed | CUDA error
--- | --- | --- | --- | --- | --- | --- | --- | --- | ---
BASE | (48, 48) | (1, 0, 1) | on | 0 | [380] | 0 | 7192 (+0.0 %) | 0 | 0
==> (global) BASE: MMQ 48 of 48, startup lines, one power.limit, no restart, speed within 15 % PASS
L7OFF | (48, 48) | (1, 0, 1) | on | 0 | [380] | 0 | 7149 (-0.6 %) | 0 | 0
==> (global) L7OFF: MMQ 48 of 48, startup lines, one power.limit, no restart, speed within 15 % PASS
L7ON | (48, 48) | (1, 0, 1) | on | 1 | [380] | 0 | 7188 (-0.1 %) | 0 | 0
==> (global) L7ON: MMQ 48 of 48, startup lines, one power.limit, no restart, speed within 15 % PASS
BASE2 | (48, 48) | (1, 0, 1) | on | 0 | [380] | 0 | 7143 (-0.7 %) | 0 | 0
==> (global) BASE2: MMQ 48 of 48, startup lines, one power.limit, no restart, speed within 15 % PASS
L7ON2 | (48, 48) | (1, 0, 1) | on | 1 | [380] | 0 | 7176 (-0.2 %) | 0 | 0
==> (global) L7ON2: MMQ 48 of 48, startup lines, one power.limit, no restart, speed within 15 % PASS
L7OFF2 | (48, 48) | (1, 0, 1) | on | 0 | [380] | 0 | 7007 (-2.6 %) | 0 | 0
==> (global) L7OFF2: MMQ 48 of 48, startup lines, one power.limit, no restart, speed within 15 % PASS
VL7ON | (48, 48) | (1, 0, 1) | on | 1 | [380] | 0 | - (-) | 0 | 0
==> (global) VL7ON: MMQ 48 of 48, startup lines, one power.limit, no restart PASS
HBASE | (48, 48) | (1, 0, 1) | on | 0 | [380] | 0 | - (-) | 0 | 0
==> (global) HBASE: MMQ 48 of 48, startup lines, one power.limit, no restart PASS

## The log lines (l7 binary: L7OFF / L7ON / L7ON2 / L7OFF2 / VL7ON; production's binary: BASE / BASE2 / HBASE)
==> (log) l7 lines BASE (production's binary): startup 0, drop lines 0 (deferred >= 1: 0), drain 0, queue full 0, bad 0 (want all 0) PASS
==> (log) l6i lines BASE (production's binary): split lines 0, read cuts lines 0 (want 0 and 0) PASS
==> (log) l7 lines L7OFF: startup 0, drop lines 166 (deferred >= 1: 0), drain 0, queue full 0, bad 0 PASS
==> (log) l6i lines L7OFF: read cuts lines 125 (all parse, parts consistent: yes), split lines 51 (all parse, rest_ms >= -1: yes; rest_ms min 0.0; paired 51 of 51 give-back lines) PASS
==> info (log) L7OFF l6i telemetry: 5 completed P-B 12K N900 read cuts line(s) with a message cut ck=ok between two batched parts and n = the request's prompt tokens (qualifying lines 5, valid P-B requests 5) INFO
==> info (log) L7OFF drop lines: where=cold 55 (dropped 362, pooled 87, deferred 0, sync_freed 275; serve_ms p50 36.73); where=giveback 51 (dropped 104, pooled 0, deferred 0, sync_freed 104; serve_ms p50 0.00); where=other 60 (dropped 134, pooled 61, deferred 0, sync_freed 73; serve_ms p50 11.21) INFO
==> (log) l7 lines L7ON: startup 1, drop lines 166 (deferred >= 1: 107), drain 0, queue full 0, bad 0 PASS
==> (log) l6i lines L7ON: read cuts lines 125 (all parse, parts consistent: yes), split lines 51 (all parse, rest_ms >= -1: yes; rest_ms min 0.0; paired 51 of 51 give-back lines) PASS
==> info (log) L7ON l6i telemetry: 5 completed P-B 12K N900 read cuts line(s) with a message cut ck=ok between two batched parts and n = the request's prompt tokens (qualifying lines 5, valid P-B requests 5) INFO
==> info (log) L7ON drop lines: where=cold 55 (dropped 362, pooled 87, deferred 275, sync_freed 0; serve_ms p50 0.01); where=giveback 51 (dropped 104, pooled 0, deferred 104, sync_freed 0; serve_ms p50 0.00); where=other 60 (dropped 134, pooled 61, deferred 73, sync_freed 0; serve_ms p50 0.04) INFO
==> (log) l7 lines BASE2 (production's binary): startup 0, drop lines 0 (deferred >= 1: 0), drain 0, queue full 0, bad 0 (want all 0) PASS
==> (log) l6i lines BASE2 (production's binary): split lines 0, read cuts lines 0 (want 0 and 0) PASS
==> (log) l7 lines L7ON2: startup 1, drop lines 166 (deferred >= 1: 107), drain 0, queue full 0, bad 0 PASS
==> (log) l6i lines L7ON2: read cuts lines 125 (all parse, parts consistent: yes), split lines 51 (all parse, rest_ms >= -1: yes; rest_ms min 0.0; paired 51 of 51 give-back lines) PASS
==> info (log) L7ON2 l6i telemetry: 5 completed P-B 12K N900 read cuts line(s) with a message cut ck=ok between two batched parts and n = the request's prompt tokens (qualifying lines 5, valid P-B requests 5) INFO
==> info (log) L7ON2 drop lines: where=cold 55 (dropped 362, pooled 87, deferred 275, sync_freed 0; serve_ms p50 0.01); where=giveback 51 (dropped 104, pooled 0, deferred 104, sync_freed 0; serve_ms p50 0.00); where=other 60 (dropped 134, pooled 61, deferred 73, sync_freed 0; serve_ms p50 0.04) INFO
==> (log) l7 lines L7OFF2: startup 0, drop lines 166 (deferred >= 1: 0), drain 0, queue full 0, bad 0 PASS
==> (log) l6i lines L7OFF2: read cuts lines 125 (all parse, parts consistent: yes), split lines 51 (all parse, rest_ms >= -1: yes; rest_ms min 0.0; paired 51 of 51 give-back lines) PASS
==> info (log) L7OFF2 l6i telemetry: 5 completed P-B 12K N900 read cuts line(s) with a message cut ck=ok between two batched parts and n = the request's prompt tokens (qualifying lines 5, valid P-B requests 5) INFO
==> info (log) L7OFF2 drop lines: where=cold 55 (dropped 362, pooled 87, deferred 0, sync_freed 275; serve_ms p50 35.66); where=giveback 51 (dropped 104, pooled 0, deferred 0, sync_freed 104; serve_ms p50 0.00); where=other 60 (dropped 134, pooled 61, deferred 0, sync_freed 73; serve_ms p50 11.25) INFO
==> (log) l7 lines VL7ON: startup 1, drop lines 18 (deferred >= 1: 10), drain 0, queue full 0, bad 0 PASS
==> (log) l6i lines VL7ON: read cuts lines 13 (all parse, parts consistent: yes), split lines 8 (all parse, rest_ms >= -1: yes; rest_ms min 0.0; paired 8 of 8 give-back lines) PASS
==> info (log) VL7ON drop lines: where=cold 6 (dropped 25, pooled 15, deferred 10, sync_freed 0; serve_ms p50 0.01); where=giveback 8 (dropped 12, pooled 0, deferred 12, sync_freed 0; serve_ms p50 0.01); where=other 4 (dropped 12, pooled 5, deferred 7, sync_freed 0; serve_ms p50 0.04) INFO
==> (log) l7 lines HBASE (production's binary): startup 0, drop lines 0 (deferred >= 1: 0), drain 0, queue full 0, bad 0 (want all 0) PASS
==> (log) l6i lines HBASE (production's binary): split lines 0, read cuts lines 0 (want 0 and 0) PASS
==> (log) l6i telemetry proof in L7ON / L7ON2 (>= 1 complete P-B 12K N900 read cuts line with a 'message' cut ck=ok between two batched parts, n = the request's prompt tokens, in at least one): L7ON confirmed; L7ON2 confirmed PASS
==> (log) give-back line format: GB_RE matches every 'gave back ... tokens of this conversation' line (BASE 51 of 51, L7OFF 51 of 51, L7ON 51 of 51, BASE2 51 of 51, L7ON2 51 of 51, L7OFF2 51 of 51, VL7ON 8 of 8, HBASE 8 of 8) PASS

## (c) identity and STATE_HASH
==> (c) identity BASE / L7OFF / L7ON / BASE2 / L7ON2 / L7OFF2 (reply sha256): 58 of 58 planned keys identical in all six (T2 24, sibling 10, P-B 5, L7 cell 19) PASS
==> (c) identity VL7ON vs HBASE T2 turn / chain (reply sha256): 4 of 4 expected keys equal (4 pairs) PASS
==> (c) hash HBASE vs VL7ON T2 turn / chain (STATE_HASH, every field but mtp, ple_prev included, |dL| <= 2): 4 of 4 expected keys equal (4 pairs) PASS
==> (c) identity VL7ON vs HBASE full A (reply sha256): 2 of 2 expected keys equal (2 pairs) PASS
==> (c) hash HBASE vs VL7ON full A (STATE_HASH, every field but mtp, ple_prev included, |dL| <= 2): 2 of 2 expected keys equal (2 pairs); mtp differs on 1 (info) PASS

## (drift) BASE vs BASE2 within 10 %; (b'') OFF pooled <= BASE pooled x 1.05 + 10 ms; (b-on) ON pooled <= OFF pooled x 1.05 + 10 ms and <= BASE pooled x 1.05 + 10 ms (pooled n >= 10)
==> (drift) T2 32K turn prompt_ms: BASE 473.0 / BASE2 472.0 ms: 0.2 % (<= 10 %) PASS
==> (b'') T2 32K turn prompt_ms: OFF pooled p50 475.0 ms vs BASE pooled 472.5 ms, cap 506.1 ms (within) (n BASE/OFF/ON 10/10/10; BASE 473.0 L7OFF 476.0 L7ON 440.0 BASE2 472.0 L7ON2 449.0 L7OFF2 471.0) PASS
==> (b-on) T2 32K turn prompt_ms: ON pooled p50 441.5 ms vs OFF pooled 475.0 (cap 508.8, within) and BASE pooled 472.5 ms (cap 506.1, within) PASS
==> (drift) T2 32K turn ttft: BASE 502.7 / BASE2 502.7 ms: 0.0 % (<= 10 %) PASS
==> (b'') T2 32K turn ttft: OFF pooled p50 505.4 ms vs BASE pooled 502.7 ms, cap 537.8 ms (within) (n BASE/OFF/ON 10/10/10; BASE 502.7 L7OFF 506.4 L7ON 470.4 BASE2 502.7 L7ON2 479.2 L7OFF2 499.9) PASS
==> (b-on) T2 32K turn ttft: ON pooled p50 472.4 ms vs OFF pooled 505.4 (cap 540.6, within) and BASE pooled 502.7 ms (cap 537.8, within) PASS
==> (drift) T2 32K chain prompt_ms: BASE 493.0 / BASE2 492.0 ms: 0.2 % (<= 10 %) PASS
==> (b'') T2 32K chain prompt_ms: OFF pooled p50 492.0 ms vs BASE pooled 493.0 ms, cap 527.6 ms (within) (n BASE/OFF/ON 10/10/10; BASE 493.0 L7OFF 494.0 L7ON 487.0 BASE2 492.0 L7ON2 482.0 L7OFF2 491.0) PASS
==> (b-on) T2 32K chain prompt_ms: ON pooled p50 483.5 ms vs OFF pooled 492.0 (cap 526.6, within) and BASE pooled 493.0 ms (cap 527.6, within) PASS
==> (drift) T2 32K chain ttft: BASE 522.5 / BASE2 521.2 ms: 0.2 % (<= 10 %) PASS
==> (b'') T2 32K chain ttft: OFF pooled p50 521.5 ms vs BASE pooled 522.0 ms, cap 558.2 ms (within) (n BASE/OFF/ON 10/10/10; BASE 522.5 L7OFF 524.2 L7ON 516.6 BASE2 521.2 L7ON2 512.6 L7OFF2 521.1) PASS
==> (b-on) T2 32K chain ttft: ON pooled p50 513.8 ms vs OFF pooled 521.5 (cap 557.6, within) and BASE pooled 522.0 ms (cap 558.2, within) PASS
==> (drift) full 32K give-back total: BASE 86.5 / BASE2 78.0 ms: 10.9 % (<= 10 %) INCONCLUSIVE
==> (b'') full 32K give-back total: OFF pooled p50 78.1 ms vs BASE pooled 82.7 ms, cap 96.8 ms (within); drift BASE / BASE2 (not judged) (n BASE/OFF/ON 10/10/10; BASE 86.5 L7OFF 79.6 L7ON 78.9 BASE2 78.0 L7ON2 96.1 L7OFF2 77.6) INCONCLUSIVE
==> (b-on) full 32K give-back total: ON pooled p50 86.6 ms vs OFF pooled 78.1 (cap 92.0, within) and BASE pooled 82.7 ms (cap 96.8, within); drift BASE / BASE2 (not judged) INCONCLUSIVE
==> (drift) T2 128K turn prompt_ms: BASE 619.0 / BASE2 625.0 ms: 1.0 % (<= 10 %) PASS
==> (b'') T2 128K turn prompt_ms: OFF pooled p50 624.0 ms vs BASE pooled 623.0 ms, cap 664.1 ms (within) (n BASE/OFF/ON 10/10/10; BASE 619.0 L7OFF 624.0 L7ON 569.0 BASE2 625.0 L7ON2 571.0 L7OFF2 623.0) PASS
==> (b-on) T2 128K turn prompt_ms: ON pooled p50 570.0 ms vs OFF pooled 624.0 (cap 665.2, within) and BASE pooled 623.0 ms (cap 664.1, within) PASS
==> (drift) T2 128K turn ttft: BASE 693.6 / BASE2 697.5 ms: 0.6 % (<= 10 %) PASS
==> (b'') T2 128K turn ttft: OFF pooled p50 696.7 ms vs BASE pooled 695.9 ms, cap 740.7 ms (within) (n BASE/OFF/ON 10/10/10; BASE 693.6 L7OFF 696.2 L7ON 641.4 BASE2 697.5 L7ON2 643.4 L7OFF2 697.0) PASS
==> (b-on) T2 128K turn ttft: ON pooled p50 642.5 ms vs OFF pooled 696.7 (cap 741.5, within) and BASE pooled 695.9 ms (cap 740.7, within) PASS
==> (drift) T2 128K chain prompt_ms: BASE 854.0 / BASE2 858.0 ms: 0.5 % (<= 10 %) PASS
==> (b'') T2 128K chain prompt_ms: OFF pooled p50 856.5 ms vs BASE pooled 855.0 ms, cap 907.8 ms (within) (n BASE/OFF/ON 10/10/10; BASE 854.0 L7OFF 856.0 L7ON 844.0 BASE2 858.0 L7ON2 850.0 L7OFF2 857.0) PASS
==> (b-on) T2 128K chain prompt_ms: ON pooled p50 846.0 ms vs OFF pooled 856.5 (cap 909.3, within) and BASE pooled 855.0 ms (cap 907.8, within) PASS
==> (drift) T2 128K chain ttft: BASE 927.3 / BASE2 931.2 ms: 0.4 % (<= 10 %) PASS
==> (b'') T2 128K chain ttft: OFF pooled p50 929.4 ms vs BASE pooled 928.6 ms, cap 985.0 ms (within) (n BASE/OFF/ON 10/10/10; BASE 927.3 L7OFF 929.2 L7ON 917.9 BASE2 931.2 L7ON2 924.3 L7OFF2 929.6) PASS
==> (b-on) T2 128K chain ttft: ON pooled p50 919.7 ms vs OFF pooled 929.4 (cap 985.9, within) and BASE pooled 928.6 ms (cap 985.0, within) PASS
==> (drift) full 128K give-back total: BASE 269.2 / BASE2 231.9 ms: 16.1 % (<= 10 %) INCONCLUSIVE
==> (b'') full 128K give-back total: OFF pooled p50 243.1 ms vs BASE pooled 251.9 ms, cap 274.5 ms (within); drift BASE / BASE2 (not judged) (n BASE/OFF/ON 10/10/10; BASE 269.2 L7OFF 245.1 L7ON 246.5 BASE2 231.9 L7ON2 319.1 L7OFF2 242.1) INCONCLUSIVE
==> (b-on) full 128K give-back total: ON pooled p50 283.2 ms vs OFF pooled 243.1 (cap 265.3, above) and BASE pooled 251.9 ms (cap 274.5, above); drift BASE / BASE2 (not judged) INCONCLUSIVE
==> (drift) sibling 32K A2 ttft: BASE 403.5 / BASE2 404.2 ms: 0.2 % (<= 10 %) PASS
==> (b'') sibling 32K A2 ttft: OFF pooled p50 405.1 ms vs BASE pooled 403.9 ms, cap 434.0 ms (within) (n BASE/OFF/ON 10/10/10; BASE 403.5 L7OFF 405.0 L7ON 406.5 BASE2 404.2 L7ON2 405.4 L7OFF2 405.1) PASS
==> (b-on) sibling 32K A2 ttft: ON pooled p50 406.5 ms vs OFF pooled 405.1 (cap 435.3, within) and BASE pooled 403.9 ms (cap 434.0, within) PASS
==> (drift) sibling 32K A2 prompt_ms: BASE 374.0 / BASE2 375.0 ms: 0.3 % (<= 10 %) PASS
==> (b'') sibling 32K A2 prompt_ms: OFF pooled p50 375.0 ms vs BASE pooled 374.5 ms, cap 403.2 ms (within) (n BASE/OFF/ON 10/10/10; BASE 374.0 L7OFF 375.0 L7ON 377.0 BASE2 375.0 L7ON2 376.0 L7OFF2 375.0) PASS
==> (b-on) sibling 32K A2 prompt_ms: ON pooled p50 377.0 ms vs OFF pooled 375.0 (cap 403.8, within) and BASE pooled 374.5 ms (cap 403.2, within) PASS
==> (drift) sibling 32K A3 ttft: BASE 200.3 / BASE2 200.2 ms: 0.0 % (<= 10 %) PASS
==> (b'') sibling 32K A3 ttft: OFF pooled p50 200.8 ms vs BASE pooled 200.2 ms, cap 220.3 ms (within) (n BASE/OFF/ON 10/10/10; BASE 200.3 L7OFF 200.8 L7ON 201.8 BASE2 200.2 L7ON2 200.9 L7OFF2 200.8) PASS
==> (b-on) sibling 32K A3 ttft: ON pooled p50 201.4 ms vs OFF pooled 200.8 (cap 220.8, within) and BASE pooled 200.2 ms (cap 220.3, within) PASS
==> (drift) sibling 32K A3 prompt_ms: BASE 170.0 / BASE2 170.0 ms: 0.0 % (<= 10 %) PASS
==> (b'') sibling 32K A3 prompt_ms: OFF pooled p50 171.0 ms vs BASE pooled 170.0 ms, cap 188.5 ms (within) (n BASE/OFF/ON 10/10/10; BASE 170.0 L7OFF 171.0 L7ON 171.0 BASE2 170.0 L7ON2 172.0 L7OFF2 171.0) PASS
==> (b-on) sibling 32K A3 prompt_ms: ON pooled p50 171.5 ms vs OFF pooled 171.0 (cap 189.6, within) and BASE pooled 170.0 ms (cap 188.5, within) PASS
==> (drift) P-B 12K N900 prompt_ms: BASE 576.0 / BASE2 571.0 ms: 0.9 % (<= 10 %) PASS
==> (b'') P-B 12K N900 prompt_ms: OFF pooled p50 571.0 ms vs BASE pooled 575.0 ms, cap 613.8 ms (within) (n BASE/OFF/ON 10/10/10; BASE 576.0 L7OFF 568.0 L7ON 523.0 BASE2 571.0 L7ON2 522.0 L7OFF2 577.0) PASS
==> (b-on) P-B 12K N900 prompt_ms: ON pooled p50 522.5 ms vs OFF pooled 571.0 (cap 609.6, within) and BASE pooled 575.0 ms (cap 613.8, within) PASS
==> (drift) P-B 12K N900 ttft: BASE 598.0 / BASE2 593.0 ms: 0.8 % (<= 10 %) PASS
==> (b'') P-B 12K N900 ttft: OFF pooled p50 592.5 ms vs BASE pooled 596.5 ms, cap 636.3 ms (within) (n BASE/OFF/ON 10/10/10; BASE 598.0 L7OFF 590.0 L7ON 545.0 BASE2 593.0 L7ON2 543.0 L7OFF2 598.0) PASS
==> (b-on) P-B 12K N900 ttft: ON pooled p50 544.0 ms vs OFF pooled 592.5 (cap 632.1, within) and BASE pooled 596.5 ms (cap 636.3, within) PASS
==> (drift) cold after many checkpoints X read_ms: BASE 439.0 / BASE2 444.0 ms: 1.1 % (<= 10 %) PASS
==> (b'') cold after many checkpoints X read_ms: OFF pooled p50 437.5 ms vs BASE pooled 439.0 ms, cap 471.0 ms (within) (n BASE/OFF/ON 10/10/10; BASE 439.0 L7OFF 434.0 L7ON 311.0 BASE2 444.0 L7ON2 311.0 L7OFF2 451.0) PASS
==> (b-on) cold after many checkpoints X read_ms: ON pooled p50 311.0 ms vs OFF pooled 437.5 (cap 469.4, within) and BASE pooled 439.0 ms (cap 471.0, within) PASS
==> (drift) cold after many checkpoints X ttft: BASE 454.5 / BASE2 460.1 ms: 1.2 % (<= 10 %) PASS
==> (b'') cold after many checkpoints X ttft: OFF pooled p50 453.4 ms vs BASE pooled 455.1 ms, cap 487.8 ms (within) (n BASE/OFF/ON 10/10/10; BASE 454.5 L7OFF 450.2 L7ON 327.1 BASE2 460.1 L7ON2 326.9 L7OFF2 466.9) PASS
==> (b-on) cold after many checkpoints X ttft: ON pooled p50 327.1 ms vs OFF pooled 453.4 (cap 486.0, within) and BASE pooled 455.1 ms (cap 487.8, within) PASS
==> (drift) cold after <= 1 checkpoint Y (control) read_ms: BASE 303.0 / BASE2 297.0 ms: 2.0 % (<= 10 %) PASS
==> (b'') cold after <= 1 checkpoint Y (control) read_ms: OFF pooled p50 302.5 ms vs BASE pooled 298.5 ms, cap 323.4 ms (within) (n BASE/OFF/ON 10/10/10; BASE 303.0 L7OFF 302.0 L7ON 301.0 BASE2 297.0 L7ON2 298.0 L7OFF2 305.0) PASS
==> (b-on) cold after <= 1 checkpoint Y (control) read_ms: ON pooled p50 300.0 ms vs OFF pooled 302.5 (cap 327.6, within) and BASE pooled 298.5 ms (cap 323.4, within) PASS
==> (drift) cold after <= 1 checkpoint Y (control) ttft: BASE 319.1 / BASE2 314.5 ms: 1.5 % (<= 10 %) PASS
==> (b'') cold after <= 1 checkpoint Y (control) ttft: OFF pooled p50 318.7 ms vs BASE pooled 315.0 ms, cap 340.8 ms (within) (n BASE/OFF/ON 10/10/10; BASE 319.1 L7OFF 317.6 L7ON 317.8 BASE2 314.5 L7ON2 315.0 L7OFF2 321.5) PASS
==> (b-on) cold after <= 1 checkpoint Y (control) ttft: ON pooled p50 315.9 ms vs OFF pooled 318.7 (cap 344.6, within) and BASE pooled 315.0 ms (cap 340.8, within) PASS

## INFO: the scored full give-backs' split (copy / lane / discard / rest ms; each full's own split line, BASE: copy_ms only)
==> info (split) BASE full 32K: 5 scored full(s); copy_ms p50 43.9 (give-back line; production's binary has no split line) INFO
==> info (split) BASE full 128K: 5 scored full(s); copy_ms p50 147.4 (give-back line; production's binary has no split line) INFO
==> info (split) L7OFF full 32K: 5 scored full(s), 5 matched to their split line (slot, tokens, total, copy_ms); p50 copy_ms 38.4 / lane_ms 5.1 / discard_ms 24.3 / rest_ms 11.4 INFO
==> info (split) L7OFF full 128K: 5 scored full(s), 5 matched to their split line (slot, tokens, total, copy_ms); p50 copy_ms 129.6 / lane_ms 12.9 / discard_ms 91.2 / rest_ms 11.7 INFO
==> info (split) L7ON full 32K: 5 scored full(s), 5 matched to their split line (slot, tokens, total, copy_ms); p50 copy_ms 37.4 / lane_ms 5.1 / discard_ms 24.3 / rest_ms 12.4 INFO
==> info (split) L7ON full 128K: 5 scored full(s), 5 matched to their split line (slot, tokens, total, copy_ms); p50 copy_ms 128.2 / lane_ms 13.0 / discard_ms 92.2 / rest_ms 11.4 INFO
==> info (split) BASE2 full 32K: 5 scored full(s); copy_ms p50 38.3 (give-back line; production's binary has no split line) INFO
==> info (split) BASE2 full 128K: 5 scored full(s); copy_ms p50 126.0 (give-back line; production's binary has no split line) INFO
==> info (split) L7ON2 full 32K: 5 scored full(s), 5 matched to their split line (slot, tokens, total, copy_ms); p50 copy_ms 46.8 / lane_ms 8.0 / discard_ms 29.4 / rest_ms 12.1 INFO
==> info (split) L7ON2 full 128K: 5 scored full(s), 5 matched to their split line (slot, tokens, total, copy_ms); p50 copy_ms 189.8 / lane_ms 18.0 / discard_ms 100.2 / rest_ms 11.5 INFO
==> info (split) L7OFF2 full 32K: 5 scored full(s), 5 matched to their split line (slot, tokens, total, copy_ms); p50 copy_ms 37.3 / lane_ms 5.0 / discard_ms 23.9 / rest_ms 11.5 INFO
==> info (split) L7OFF2 full 128K: 5 scored full(s), 5 matched to their split line (slot, tokens, total, copy_ms); p50 copy_ms 127.5 / lane_ms 12.8 / discard_ms 89.4 / rest_ms 11.5 INFO

## (gain) cold after many checkpoints: X read_ms (engine) p50, ON pooled <= OFF pooled - 50 ms
==> (gain) cold after many checkpoints X read_ms (engine): ON pooled p50 311.0 ms (n 10) vs OFF pooled 437.5 ms (n 10), BASE pooled 439.0 ms: ON - OFF -126.5 ms (want <= -50) PASS
==> info (gain) TTFT p50: ON 327.1 / OFF 453.4 / BASE 455.1 ms (ON - OFF -126.2 ms) INFO
==> info (gain) BASE cold after many checkpoints X: valid reps 5, read_ms p50 439, TTFT p50 454.5; A checkpoints [12, 12, 12, 12, 12]; no drop line (production's binary); park lines 5 (capture async, wait_ms p50 0.0, capture_ms p50 235.8) INFO
==> info (gain) L7OFF cold after many checkpoints X: valid reps 5, read_ms p50 434, TTFT p50 450.2; A checkpoints [12, 12, 12, 12, 12]; drop where=cold 5: main_before p50 12, pooled p50 1, deferred p50 0, sync_freed p50 11, serve_ms p50 125.45, zero_ms p50 1.45; park lines 5 (capture async, wait_ms p50 0.0, capture_ms p50 219.5) INFO
==> info (gain) L7ON cold after many checkpoints X: valid reps 5, read_ms p50 311, TTFT p50 327.1; A checkpoints [12, 12, 12, 12, 12]; drop where=cold 5: main_before p50 12, pooled p50 1, deferred p50 11, sync_freed p50 0, serve_ms p50 0.01, zero_ms p50 1.36; park lines 5 (capture async, wait_ms p50 0.0, capture_ms p50 222.9) INFO
==> info (gain) BASE2 cold after many checkpoints X: valid reps 5, read_ms p50 444, TTFT p50 460.1; A checkpoints [12, 12, 12, 12, 12]; no drop line (production's binary); park lines 5 (capture async, wait_ms p50 0.0, capture_ms p50 231.5) INFO
==> info (gain) L7ON2 cold after many checkpoints X: valid reps 5, read_ms p50 311, TTFT p50 326.9; A checkpoints [12, 12, 12, 12, 12]; drop where=cold 5: main_before p50 12, pooled p50 1, deferred p50 11, sync_freed p50 0, serve_ms p50 0.01, zero_ms p50 1.36; park lines 5 (capture async, wait_ms p50 0.0, capture_ms p50 228.8) INFO
==> info (gain) L7OFF2 cold after many checkpoints X: valid reps 5, read_ms p50 451, TTFT p50 466.9; A checkpoints [12, 12, 12, 12, 12]; drop where=cold 5: main_before p50 12, pooled p50 1, deferred p50 0, sync_freed p50 11, serve_ms p50 135.82, zero_ms p50 1.44; park lines 5 (capture async, wait_ms p50 0.0, capture_ms p50 222.7) INFO
==> info (gain) BASE cold after <= 1 checkpoint Y (control): valid reps 5, read_ms p50 303, TTFT p50 319.1; no drop line (production's binary); park lines 0 (capture -, wait_ms p50 -, capture_ms p50 -) INFO
==> info (gain) L7OFF cold after <= 1 checkpoint Y (control): valid reps 5, read_ms p50 302, TTFT p50 317.6; drop where=cold 5: main_before p50 1, pooled p50 1, deferred p50 0, sync_freed p50 0, serve_ms p50 0.00, zero_ms p50 1.38; park lines 0 (capture -, wait_ms p50 -, capture_ms p50 -) INFO
==> info (gain) L7ON cold after <= 1 checkpoint Y (control): valid reps 5, read_ms p50 301, TTFT p50 317.8; drop where=cold 5: main_before p50 1, pooled p50 1, deferred p50 0, sync_freed p50 0, serve_ms p50 0.00, zero_ms p50 1.39; park lines 0 (capture -, wait_ms p50 -, capture_ms p50 -) INFO
==> info (gain) BASE2 cold after <= 1 checkpoint Y (control): valid reps 5, read_ms p50 297, TTFT p50 314.5; no drop line (production's binary); park lines 0 (capture -, wait_ms p50 -, capture_ms p50 -) INFO
==> info (gain) L7ON2 cold after <= 1 checkpoint Y (control): valid reps 5, read_ms p50 298, TTFT p50 315.0; drop where=cold 5: main_before p50 1, pooled p50 1, deferred p50 0, sync_freed p50 0, serve_ms p50 0.00, zero_ms p50 1.32; park lines 0 (capture -, wait_ms p50 -, capture_ms p50 -) INFO
==> info (gain) L7OFF2 cold after <= 1 checkpoint Y (control): valid reps 5, read_ms p50 305, TTFT p50 321.5; drop where=cold 5: main_before p50 1, pooled p50 1, deferred p50 0, sync_freed p50 0, serve_ms p50 0.00, zero_ms p50 1.37; park lines 0 (capture -, wait_ms p50 -, capture_ms p50 -) INFO
==> info (gain) BASE X reps: production's binary logs no drop line - 'many' rests on A_r's checkpoint count only ([12, 12, 12, 12, 12]); park r1 [('async', 0.0)], r2 [('async', 0.0)], r3 [('async', 0.0)], r4 [('async', 0.0)], r5 [('async', 0.0)] INFO
==> info (gain) L7OFF X reps: r1 deferred 0 pooled 1 sync_freed 11 serve_ms 126.09 zero_ms 1.57 park [('async', 0.0)]; r2 deferred 0 pooled 1 sync_freed 11 serve_ms 116.95 zero_ms 1.53 park [('async', 0.0)]; r3 deferred 0 pooled 1 sync_freed 11 serve_ms 125.79 zero_ms 1.45 park [('async', 0.0)]; r4 deferred 0 pooled 1 sync_freed 11 serve_ms 116.36 zero_ms 1.37 park [('async', 0.0)]; r5 deferred 0 pooled 1 sync_freed 11 serve_ms 125.45 zero_ms 1.37 park [('async', 0.0)] INFO
==> info (gain) L7ON X reps: r1 deferred 11 pooled 1 sync_freed 0 serve_ms 0.01 zero_ms 1.36 park [('async', 0.0)]; r2 deferred 11 pooled 1 sync_freed 0 serve_ms 0.01 zero_ms 1.51 park [('async', 0.0)]; r3 deferred 11 pooled 1 sync_freed 0 serve_ms 0.01 zero_ms 1.43 park [('async', 0.0)]; r4 deferred 11 pooled 1 sync_freed 0 serve_ms 0.01 zero_ms 1.36 park [('async', 0.0)]; r5 deferred 11 pooled 1 sync_freed 0 serve_ms 0.01 zero_ms 1.36 park [('async', 0.0)] INFO
==> info (gain) BASE2 X reps: production's binary logs no drop line - 'many' rests on A_r's checkpoint count only ([12, 12, 12, 12, 12]); park r1 [('async', 0.0)], r2 [('async', 0.0)], r3 [('async', 0.0)], r4 [('async', 0.0)], r5 [('async', 0.0)] INFO
==> info (gain) L7ON2 X reps: r1 deferred 11 pooled 1 sync_freed 0 serve_ms 0.01 zero_ms 1.36 park [('async', 0.0)]; r2 deferred 11 pooled 1 sync_freed 0 serve_ms 0.01 zero_ms 1.51 park [('async', 0.0)]; r3 deferred 11 pooled 1 sync_freed 0 serve_ms 0.01 zero_ms 1.44 park [('async', 0.0)]; r4 deferred 11 pooled 1 sync_freed 0 serve_ms 0.01 zero_ms 1.35 park [('async', 0.0)]; r5 deferred 11 pooled 1 sync_freed 0 serve_ms 0.01 zero_ms 1.36 park [('async', 0.0)] INFO
==> info (gain) L7OFF2 X reps: r1 deferred 0 pooled 1 sync_freed 11 serve_ms 138.53 zero_ms 1.52 park [('async', 0.0)]; r2 deferred 0 pooled 1 sync_freed 11 serve_ms 122.44 zero_ms 1.44 park [('async', 0.0)]; r3 deferred 0 pooled 1 sync_freed 11 serve_ms 135.82 zero_ms 1.44 park [('async', 0.0)]; r4 deferred 0 pooled 1 sync_freed 11 serve_ms 125.00 zero_ms 1.38 park [('async', 0.0)]; r5 deferred 0 pooled 1 sync_freed 11 serve_ms 136.15 zero_ms 1.37 park [('async', 0.0)] INFO
==> info (gain) the bench pauses 1.5 s (--pause) between A_r's end and X_r's send: A_r's park capture has that long to finish before X_r arrives, so X_r's park wait_ms here is a lower bound - a production cold read can follow a long turn at once; transfer wait_ms (and the gain) to production with that in mind INFO

==> decide L7 (l7, STRATA_CHECKS_FREE_DEFER): INCONCLUSIVE - inconclusive: (drift) full 32K give-back total, (b'') full 32K give-back total, (b-on) full 32K give-back total, (drift) full 128K give-back total, (b'') full 128K give-back total, (b-on) full 128K give-back total (86 criteria passed)

Limits of this window: each arm starts a fresh test server with an empty tier dir (far from production's RAM floor and its checkpoint-pool history); a 90-minute outage holds 5 values per class and timed arm (T2 5 + the priming rep, 5 fulls per size, 5 sibling reps, 5 P-B requests, 5 L7-cell reps + the priming rep), pooled to 10 per group (BASE + BASE2, L7OFF + L7OFF2, L7ON + L7ON2; a class with pooled n < 10 is INCONCLUSIVE); VL7ON / HBASE hold 32K x 1 (+ prime) and 2 fulls; full A / B and the sibling setups run batch (timing only, no identity); STATE_HASH covers stage 0 only; the P-B workload and the L7 cell run solo and greedy, not production's concurrency; the L7 cell's long conversation is one synthetic 128K chat whose turns restore it from the RAM cache, so its RAM-floor drains (checkpoint free drain) are rarely exercised here.

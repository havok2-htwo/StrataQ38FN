# L5 window summary l5w12050220

arms run: BASE HOST L5 BASE2 VHASH HBASE; planned: BASE HOST L5 BASE2 VHASH HBASE

## Validity per arm
arm | MMQ in place | GIVEBACK startup | power.limit | restarts | speed tok/s (vs BASE) | setup valid | slot restore failed
--- | --- | --- | --- | --- | --- | --- | ---
BASE | (48, 48) | None | [380] | 0 | 7165 (+0.0 %) | 52/52 | 0
HOST | (48, 48) | (0, 0, 1) | [380] | 0 | 7189 (+0.3 %) | 52/52 | 0
L5 | (48, 48) | (1, 0, 1) | [380] | 0 | 7137 (-0.4 %) | 52/52 | 0
BASE2 | (48, 48) | None | [380] | 0 | 7130 (-0.5 %) | 52/52 | 0
VHASH | (48, 48) | (1, 1, 1) | [380] | 0 | 6012 (-16.1 %) | 12/12 | 0
HBASE | (48, 48) | None | [380] | 0 | 5944 (-17.0 %) | 12/12 | 0
(info: speed of the untimed hash arms VHASH 6012 / HBASE 5944 tok/s, +1.1 %; not judged - STATE_HASH runs after every request)
==> slot restore failed L5: 0 'restoring slot .. failed' line(s), reference 0 (max of BASE / BASE2 / HOST) PASS
==> slot restore failed VHASH: 0 'restoring slot .. failed' line(s), reference 0 (HBASE) PASS

## Give-back cells (measured reps; 'in X ms' total / copy_ms, p50 / p95, n)
cell | arm | n | paths | tokens p50 | total p50 / p95 | copy p50 / p95 | T2 TTFT p50 s
--- | --- | --- | --- | --- | --- | --- | ---
9K turn | BASE | 13/13 | -:13 | 9710 | 209.1 / 217.2 | - / - | 0.528
9K turn | HOST | 13/13 | host-ckpt:13 | 9710 | 208.7 / 218.3 | 103.1 / 109.4 | 0.529
9K turn | L5 | 13/13 | direct-ckpt:13 | 9710 | 126.4 / 129.5 | 18.9 / 19.6 | 0.445
9K turn | BASE2 | 13/13 | -:13 | 9710 | 210.2 / 215.5 | - / - | 0.528
9K turn | VHASH | 3/3 | direct-ckpt:3 | 9710 | 389.3 / 391.2 | 18.9 / 19.0 | 0.701
9K turn | HBASE | 3/3 | -:3 | 9710 | 205.1 / 207.8 | - / - | 0.520
9K chain | BASE | 13/13 | -:13 | 9672 | 225.1 / 233.1 | - / - | 0.464
9K chain | HOST | 13/13 | host-ckpt:13 | 9672 | 222.2 / 231.9 | 101.2 / 105.2 | 0.458
9K chain | L5 | 13/13 | direct-ckpt:13 | 9672 | 141.5 / 145.6 | 18.9 / 19.1 | 0.378
9K chain | BASE2 | 13/13 | -:13 | 9672 | 224.1 / 233.4 | - / - | 0.465
9K chain | VHASH | 3/3 | direct-ckpt:3 | 9672 | 406.1 / 406.3 | 19.0 / 19.3 | 0.643
9K chain | HBASE | 3/3 | -:3 | 9672 | 218.7 / 220.1 | - / - | 0.453
32K turn | BASE | 13/13 | -:13 | 32576 | 458.9 / 529.2 | - / - | 0.797
32K turn | HOST | 13/13 | host-ckpt:13 | 32576 | 442.8 / 501.1 | 313.2 / 328.6 | 0.780
32K turn | L5 | 13/13 | direct-ckpt:13 | 32576 | 167.2 / 180.5 | 36.0 / 39.1 | 0.504
32K turn | BASE2 | 13/13 | -:13 | 32576 | 444.4 / 499.0 | - / - | 0.778
32K turn | VHASH | 3/3 | direct-ckpt:3 | 32576 | 1005.8 / 1013.5 | 36.5 / 36.7 | 1.337
32K turn | HBASE | 3/3 | -:3 | 32576 | 446.9 / 447.6 | - / - | 0.779
32K chain | BASE | 13/13 | -:13 | 32538 | 559.5 / 563.8 | - / - | 0.814
32K chain | HOST | 13/13 | host-ckpt:13 | 32538 | 537.5 / 554.8 | 308.6 / 319.7 | 0.788
32K chain | L5 | 13/13 | direct-ckpt:13 | 32538 | 266.1 / 268.6 | 35.8 / 36.0 | 0.518
32K chain | BASE2 | 13/13 | -:13 | 32538 | 538.9 / 554.2 | - / - | 0.791
32K chain | VHASH | 3/3 | direct-ckpt:3 | 32538 | 1106.7 / 1113.4 | 36.4 / 36.4 | 1.359
32K chain | HBASE | 3/3 | -:3 | 32538 | 543.6 / 545.5 | - / - | 0.794
64K turn | BASE | 13/13 | -:13 | 65115 | 784.8 / 849.5 | - / - | 1.423
64K turn | HOST | 13/13 | host-ckpt:13 | 65115 | 796.8 / 978.7 | 611.5 / 767.4 | 1.435
64K turn | L5 | 13/13 | direct-ckpt:13 | 65115 | 242.2 / 362.3 | 60.2 / 82.9 | 0.898
64K turn | BASE2 | 13/13 | -:13 | 65115 | 796.0 / 1044.2 | - / - | 1.448
64K turn | VHASH | 3/3 | direct-ckpt:3 | 65115 | 1897.6 / 1902.2 | 60.2 / 60.6 | 2.252
64K turn | HBASE | 3/3 | -:3 | 65115 | 790.4 / 795.1 | - / - | 1.142
64K chain | BASE | 13/13 | -:13 | 65077 | 1058.5 / 1079.2 | - / - | 1.332
64K chain | HOST | 13/13 | host-ckpt:13 | 65077 | 1063.9 / 1088.6 | 611.0 / 626.4 | 1.337
64K chain | L5 | 13/13 | direct-ckpt:13 | 65077 | 516.1 / 520.6 | 59.8 / 60.4 | 0.787
64K chain | BASE2 | 13/13 | -:13 | 65077 | 1072.2 / 1096.1 | - / - | 1.346
64K chain | VHASH | 3/3 | direct-ckpt:3 | 65077 | 2167.2 / 2168.3 | 59.8 / 59.8 | 2.432
64K chain | HBASE | 3/3 | -:3 | 65077 | 1058.0 / 1062.7 | - / - | 1.331
128K turn | BASE | 13/13 | -:13 | 129106 | 1403.7 / 1679.7 | - / - | 1.806
128K turn | HOST | 13/13 | host-ckpt:13 | 129106 | 1380.3 / 1412.0 | 1185.7 / 1203.3 | 1.779
128K turn | L5 | 13/13 | direct-ckpt:13 | 129106 | 302.7 / 311.8 | 106.2 / 107.6 | 0.703
128K turn | BASE2 | 13/13 | -:13 | 129106 | 1387.3 / 1411.6 | - / - | 1.789
128K turn | VHASH | 3/3 | direct-ckpt:3 | 129106 | 3639.8 / 3693.6 | 106.3 / 107.0 | 4.030
128K turn | HBASE | 3/3 | -:3 | 129106 | 1417.2 / 1424.9 | - / - | 1.811
128K chain | BASE | 13/13 | -:13 | 129068 | 1717.5 / 1883.7 | - / - | 2.030
128K chain | HOST | 13/13 | host-ckpt:13 | 129068 | 1694.4 / 1732.0 | 1183.7 / 1209.4 | 2.014
128K chain | L5 | 13/13 | direct-ckpt:13 | 129068 | 615.3 / 631.6 | 106.4 / 106.9 | 0.936
128K chain | BASE2 | 13/13 | -:13 | 129068 | 1699.7 / 1737.5 | - / - | 2.020
128K chain | VHASH | 3/3 | direct-ckpt:3 | 129068 | 3898.2 / 3994.2 | 106.6 / 106.9 | 4.202
128K chain | HBASE | 3/3 | -:3 | 129068 | 1732.1 / 1733.3 | - / - | 2.041

full (control) | arm | n | paths | total p50 | copy p50
--- | --- | --- | --- | --- | ---
9K full | BASE | 8 | -:8 | 92.0 | -
9K full | HOST | 8 | direct:8 | 87.4 | 9.8
9K full | L5 | 8 | direct:8 | 85.9 | 9.8
9K full | BASE2 | 8 | -:8 | 86.0 | -
9K full | VHASH | 0 | - | - | -
9K full | HBASE | 0 | - | - | -
32K full | BASE | 8 | -:8 | 142.6 | -
32K full | HOST | 8 | direct:8 | 129.3 | 37.3
32K full | L5 | 8 | direct:8 | 127.4 | 35.9
32K full | BASE2 | 8 | -:8 | 127.0 | -
32K full | VHASH | 0 | - | - | -
32K full | HBASE | 0 | - | - | -
64K full | BASE | 8 | -:8 | 228.4 | -
64K full | HOST | 8 | direct:8 | 234.9 | 74.6
64K full | L5 | 8 | direct:8 | 216.8 | 71.4
64K full | BASE2 | 8 | -:8 | 234.3 | -
64K full | VHASH | 0 | - | - | -
64K full | HBASE | 0 | - | - | -
128K full | BASE | 6 | -:6 | 416.0 | -
128K full | HOST | 6 | direct:6 | 357.4 | 133.8
128K full | L5 | 6 | direct:6 | 322.0 | 124.2
128K full | BASE2 | 6 | -:6 | 348.4 | -
128K full | VHASH | 0 | - | - | -
128K full | HBASE | 0 | - | - | -

## Decision lines
==> path proof 9K turn: PASS
==> path proof 9K chain: PASS
==> path proof 32K turn: PASS
==> path proof 32K chain: PASS
==> path proof 64K turn: PASS
==> path proof 64K chain: PASS
==> path proof 128K turn: PASS
==> path proof 128K chain: PASS
==> (a) 9K turn: BASE total p50 209.1 ms INFO
==> (a) 9K chain: BASE total p50 225.1 ms INFO
==> (a) 32K turn: BASE total p50 458.9 ms vs production 386 ms (+18.9 %, band +-30 %) PASS
==> (a) 32K chain: BASE total p50 559.5 ms vs production 712 ms INFO
==> (a) 64K turn: BASE total p50 784.8 ms vs production 667 ms (+17.7 %, band +-30 %) PASS
==> (a) 64K chain: BASE total p50 1058.5 ms vs production 1090 ms INFO
==> (a) 128K turn: BASE total p50 1403.7 ms vs production 1424 ms (-1.4 %, band +-30 %) PASS
==> (a) 128K chain: BASE total p50 1717.5 ms vs production 1912 ms INFO
==> HOST representative 32K turn: HOST total p50 442.8 ms in [395.0, 509.8] from BASE 458.9 / BASE2 444.4 ms (-3.5 % vs BASE) PASS
==> HOST representative 32K chain: HOST total p50 537.5 ms in [480.0, 620.5] from BASE 559.5 / BASE2 538.9 ms (-3.9 % vs BASE) PASS
==> HOST representative 64K turn: HOST total p50 796.8 ms in [701.3, 880.6] from BASE 784.8 / BASE2 796.0 ms (+1.5 % vs BASE) PASS
==> HOST representative 64K chain: HOST total p50 1063.9 ms in [947.6, 1184.4] from BASE 1058.5 / BASE2 1072.2 ms (+0.5 % vs BASE) PASS
==> HOST representative 128K turn: HOST total p50 1380.3 ms in [1243.6, 1549.1] from BASE 1403.7 / BASE2 1387.3 ms (-1.7 % vs BASE) PASS
==> HOST representative 128K chain: HOST total p50 1694.4 ms in [1524.7, 1894.3] from BASE 1717.5 / BASE2 1699.7 ms (-1.3 % vs BASE) PASS
==> (c) 9K turn: L5 copy p50 18.9 ms vs HOST 103.1 ms (ratio 0.183, want <= 1.1) PASS
==> (c) 9K chain: L5 copy p50 18.9 ms vs HOST 101.2 ms (ratio 0.187, want <= 1.1) PASS
==> (b) 32K turn: L5 copy p50 36.0 ms vs HOST 313.2 ms (ratio 0.115, want <= 0.35) and cap 148.9 ms (100 + 1.5 x 32.6 ktok) PASS
==> (d) 32K turn: L5 copy max (n < 20) 43.1 ms vs HOST p50 313.2 ms (n 13) PASS
==> (b) 32K chain: L5 copy p50 35.8 ms vs HOST 308.6 ms (ratio 0.116, want <= 0.35) and cap 148.8 ms (100 + 1.5 x 32.5 ktok) PASS
==> (d) 32K chain: L5 copy max (n < 20) 36.1 ms vs HOST p50 308.6 ms (n 13) PASS
==> (b) 64K turn: L5 copy p50 60.2 ms vs HOST 611.5 ms (ratio 0.098, want <= 0.35) and cap 197.7 ms (100 + 1.5 x 65.1 ktok) PASS
==> (d) 64K turn: L5 copy max (n < 20) 91.5 ms vs HOST p50 611.5 ms (n 13) PASS
==> (b) 64K chain: L5 copy p50 59.8 ms vs HOST 611.0 ms (ratio 0.098, want <= 0.35) and cap 197.6 ms (100 + 1.5 x 65.1 ktok) PASS
==> (d) 64K chain: L5 copy max (n < 20) 60.6 ms vs HOST p50 611.0 ms (n 13) PASS
==> (b) 128K turn: L5 copy p50 106.2 ms vs HOST 1185.7 ms (ratio 0.090, want <= 0.35) and cap 293.7 ms (100 + 1.5 x 129.1 ktok) PASS
==> (d) 128K turn: L5 copy max (n < 20) 109.0 ms vs HOST p50 1185.7 ms (n 13) PASS
==> (b) 128K chain: L5 copy p50 106.4 ms vs HOST 1183.7 ms (ratio 0.090, want <= 0.35) and cap 293.6 ms (100 + 1.5 x 129.1 ktok) PASS
==> (d) 128K chain: L5 copy max (n < 20) 106.9 ms vs HOST p50 1183.7 ms (n 13) PASS
==> (e) 9K full: L5 total p50 85.9 ms, band [76.7, 101.5] from BASE 92.0 / BASE2 86.0 ms; copy_ms L5 9.8 vs HOST 9.8 PASS
==> (e) 32K full: L5 total p50 127.4 ms, band [115.6, 154.7] from BASE 142.6 / BASE2 127.0 ms; copy_ms L5 35.9 vs HOST 37.3 PASS
==> (e) 64K full: L5 total p50 216.8 ms, band [212.0, 251.1] from BASE 228.4 / BASE2 234.3 ms; copy_ms L5 71.4 vs HOST 74.6 PASS
==> (e) 128K full: L5 total p50 322.0 ms, band [326.0, 441.9] from BASE 416.0 / BASE2 348.4 ms; copy_ms L5 124.2 vs HOST 133.8 FAIL
==> drift band 9K turn: BASE 209.1 / BASE2 210.2 ms (+0.5 %) INFO
==> drift band 9K chain: BASE 225.1 / BASE2 224.1 ms (-0.4 %) INFO
==> drift band 32K turn: BASE 458.9 / BASE2 444.4 ms (-3.2 %) INFO
==> drift band 32K chain: BASE 559.5 / BASE2 538.9 ms (-3.7 %) INFO
==> drift band 64K turn: BASE 784.8 / BASE2 796.0 ms (+1.4 %) INFO
==> drift band 64K chain: BASE 1058.5 / BASE2 1072.2 ms (+1.3 %) INFO
==> drift band 128K turn: BASE 1403.7 / BASE2 1387.3 ms (-1.2 %) INFO
==> drift band 128K chain: BASE 1717.5 / BASE2 1699.7 ms (-1.0 %) INFO
==> identity BASE2 vs BASE: 112 of 112 identical (reference self-check) PASS
==> identity HBASE vs BASE: 32 of 32 identical (info: different request history after the first size) INFO
==> identity L5 vs BASE: 112 of 112 identical PASS
==> identity HOST vs BASE: 112 of 112 identical PASS
==> identity VHASH vs HBASE: 32 of 32 identical PASS
==> hash HBASE vs VHASH (stage 0; L/kv/pooled_full/tail/gdn): 32 of 32 pairs equal (classes ['chain', 'turn']; want >= 8 with turn and chain); stale/mtp/dead/ple differ on 16 (info) PASS
==> verify VHASH: ok 32 (>= 20; 16 in cells >= 64K, >= 4), ERR 0, path=host-ckpt-after-verify-err 0 PASS
==> info 9K turn: total p50 BASE 209.1 / L5 126.4 ms; T2 TTFT p50 BASE 0.528 / L5 0.445 s (delta -83 ms) INFO
==> info 9K chain: total p50 BASE 225.1 / L5 141.5 ms; T2 TTFT p50 BASE 0.464 / L5 0.378 s (delta -86 ms) INFO
==> info 32K turn: total p50 BASE 458.9 / L5 167.2 ms; T2 TTFT p50 BASE 0.797 / L5 0.504 s (delta -293 ms) INFO
==> info 32K chain: total p50 BASE 559.5 / L5 266.1 ms; T2 TTFT p50 BASE 0.814 / L5 0.518 s (delta -296 ms) INFO
==> info 64K turn: total p50 BASE 784.8 / L5 242.2 ms; T2 TTFT p50 BASE 1.423 / L5 0.898 s (delta -525 ms) INFO
==> info 64K chain: total p50 BASE 1058.5 / L5 516.1 ms; T2 TTFT p50 BASE 1.332 / L5 0.787 s (delta -545 ms) INFO
==> info 128K turn: total p50 BASE 1403.7 / L5 302.7 ms; T2 TTFT p50 BASE 1.806 / L5 0.703 s (delta -1103 ms) INFO
==> info 128K chain: total p50 BASE 1717.5 / L5 615.3 ms; T2 TTFT p50 BASE 2.030 / L5 0.936 s (delta -1094 ms) INFO

==> decide L5: FAIL - failed: (e) 128K (19 criteria passed)

Limits of this window: each arm starts a fresh test server with an empty tier dir (far from production's RAM floor); T1 / B and the full controls run batch (their replies are timing only, no identity); STATE_HASH covers stage 0 only; the copy_ms reference is HOST (L5 binary with STRATA_SLOT_GIVEBACK_DIRECT=0), production's binary prints no copy_ms.

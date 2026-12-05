# L5 window summary l5w12050530
(e) mode: upper (from /media/raid0/StrataQ38FN/linux/results/l5-window-20261205-053000/e_mode; absent = two)

arms run: HBASE BASE L5 BASE2 HOST VHASH; planned: HBASE BASE L5 BASE2 HOST VHASH

## Validity per arm
arm | MMQ in place | GIVEBACK startup | power.limit | restarts | speed tok/s (vs BASE) | setup valid | slot restore failed
--- | --- | --- | --- | --- | --- | --- | ---
HBASE | (48, 48) | None | [380] | 0 | 5820 (-18.8 %) | 10/10 | 0
BASE | (48, 48) | None | [380] | 0 | 7172 (+0.0 %) | 13/13 | 0
L5 | (48, 48) | (1, 0, 1) | [380] | 0 | 7107 (-0.9 %) | 13/13 | 0
BASE2 | (48, 48) | None | [380] | 0 | 7121 (-0.7 %) | 13/13 | 0
HOST | (48, 48) | (0, 0, 1) | [380] | 0 | 7151 (-0.3 %) | 13/13 | 0
VHASH | (48, 48) | (1, 1, 1) | [380] | 0 | 5995 (-16.4 %) | 10/10 | 0
(info: speed of the untimed hash arms VHASH 5995 / HBASE 5820 tok/s, +3.0 %; not judged - STATE_HASH runs after every request)
==> slot restore failed L5: 0 'restoring slot .. failed' line(s), reference 0 (max of BASE / BASE2 / HOST) PASS
==> slot restore failed VHASH: 0 'restoring slot .. failed' line(s), reference 0 (HBASE) PASS

## Give-back cells (measured reps; 'in X ms' total / copy_ms, p50 / p95, n)
cell | arm | n | paths | tokens p50 | total p50 / p95 | copy p50 / p95 | T2 TTFT p50 s
--- | --- | --- | --- | --- | --- | --- | ---
128K turn | HBASE | 10/10 | -:10 | 129007 | 1375.4 / 1407.0 | - / - | 1.780
128K turn | BASE | 13/13 | -:13 | 129007 | 1376.0 / 1687.1 | - / - | 1.775
128K turn | L5 | 13/13 | direct-ckpt:13 | 129007 | 298.3 / 310.9 | 106.2 / 107.1 | 0.699
128K turn | BASE2 | 13/13 | -:13 | 129007 | 1377.1 / 1414.9 | - / - | 1.779
128K turn | HOST | 13/13 | host-ckpt:13 | 129007 | 1376.2 / 1414.9 | 1180.9 / 1203.2 | 1.778
128K turn | VHASH | 10/10 | direct-ckpt:10 | 129007 | 3568.9 / 3600.3 | 106.3 / 107.2 | 3.969
128K chain | HBASE | 10/10 | -:10 | 128969 | 1693.8 / 1709.5 | - / - | 2.009
128K chain | BASE | 13/13 | -:13 | 128969 | 1683.7 / 2029.5 | - / - | 2.000
128K chain | L5 | 13/13 | direct-ckpt:13 | 128969 | 613.9 / 630.5 | 106.1 / 106.5 | 0.932
128K chain | BASE2 | 13/13 | -:13 | 128969 | 1701.6 / 1743.3 | - / - | 2.020
128K chain | HOST | 13/13 | host-ckpt:13 | 128969 | 1687.2 / 1731.6 | 1178.7 / 1209.7 | 2.002
128K chain | VHASH | 10/10 | direct-ckpt:10 | 128969 | 3876.4 / 3909.6 | 106.2 / 107.3 | 4.192

full (control) | arm | n | paths | total p50 | copy p50
--- | --- | --- | --- | --- | ---
128K full | HBASE | 0 | - | - | -
128K full | BASE | 13 | -:13 | 347.3 | -
128K full | L5 | 13 | direct:13 | 361.3 | 136.2
128K full | BASE2 | 13 | -:13 | 349.0 | -
128K full | HOST | 13 | direct:13 | 355.8 | 129.9
128K full | VHASH | 0 | - | - | -

## Decision lines
==> path proof 128K turn: PASS
==> path proof 128K chain: PASS
==> (a) 128K turn: BASE total p50 1376.0 ms vs production 1424 ms (-3.4 %, band +-30 %) PASS
==> (a) 128K chain: BASE total p50 1683.7 ms vs production 1912 ms INFO
==> HOST representative 128K turn: HOST total p50 1376.2 ms in [1233.4, 1519.8] from BASE 1376.0 / BASE2 1377.1 ms (+0.0 % vs BASE) PASS
==> HOST representative 128K chain: HOST total p50 1687.2 ms in [1510.3, 1876.8] from BASE 1683.7 / BASE2 1701.6 ms (+0.2 % vs BASE) PASS
==> (b) 128K turn: L5 copy p50 106.2 ms vs HOST 1180.9 ms (ratio 0.090, want <= 0.35) and cap 293.5 ms (100 + 1.5 x 129.0 ktok) PASS
==> (d) 128K turn: L5 copy max (n < 20) 107.5 ms vs HOST p50 1180.9 ms (n 13) PASS
==> (b) 128K chain: L5 copy p50 106.1 ms vs HOST 1178.7 ms (ratio 0.090, want <= 0.35) and cap 293.5 ms (100 + 1.5 x 129.0 ktok) PASS
==> (d) 128K chain: L5 copy max (n < 20) 106.5 ms vs HOST p50 1178.7 ms (n 13) PASS
==> (e) 128K full: L5 total p50 361.3 ms, band [324.9, 371.4] from BASE 347.3 / BASE2 349.0 ms; copy_ms L5 136.2 vs HOST 129.9 (mode upper: only > upper bound fails) PASS
==> drift band 128K turn: BASE 1376.0 / BASE2 1377.1 ms (+0.1 %) INFO
==> drift band 128K chain: BASE 1683.7 / BASE2 1701.6 ms (+1.1 %) INFO
==> identity BASE2 vs BASE: 28 of 28 identical (reference self-check) PASS
==> identity HBASE vs BASE: 22 of 22 identical (info: different request history after the first size) INFO
==> identity L5 vs BASE: 28 of 28 identical PASS
==> identity HOST vs BASE: 28 of 28 identical PASS
==> identity VHASH vs HBASE: 22 of 22 identical PASS
==> hash HBASE vs VHASH (stage 0; L/kv/pooled_full/tail/gdn): 22 of 22 pairs equal (classes ['chain', 'turn']; want >= 8 with turn and chain); stale/mtp/dead/ple differ on 22 (info) PASS
==> verify VHASH: ok 22 (>= 20; 22 in cells >= 64K, >= 4), ERR 0, path=host-ckpt-after-verify-err 0 PASS
==> info 128K turn: total p50 BASE 1376.0 / L5 298.3 ms; T2 TTFT p50 BASE 1.775 / L5 0.699 s (delta -1076 ms) INFO
==> info 128K chain: total p50 BASE 1683.7 / L5 613.9 ms; T2 TTFT p50 BASE 2.000 / L5 0.932 s (delta -1068 ms) INFO

==> decide L5: PASS (7 criteria passed)

Limits of this window: each arm starts a fresh test server with an empty tier dir (far from production's RAM floor); T1 / B and the full controls run batch (their replies are timing only, no identity); STATE_HASH covers stage 0 only; the copy_ms reference is HOST (L5 binary with STRATA_SLOT_GIVEBACK_DIRECT=0), production's binary prints no copy_ms.

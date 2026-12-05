# FS window summary (fresh starts: l7 + STRATA_CHECKS_FREE_DEFER=1 vs l6, full give-back) fs12051707
(fs: judged are (fs) per size the median of the O start-medians vs the median of the B start-medians (x 1.05 + 10 ms, >= 6 counted starts per side), (c) full A identity, (bind) the tested binaries and the O profile, (log) the l7 / l6i lines, (global) validity; README-fs.md 'Pre-registration')

arms run: B1 O1; planned: B1 O1 O2 B2 B3 O3 O4 B4 B5 O5 O6 B6; pairs: B1 O1 | O2 B2 | B3 O3 | O4 B4 | B5 O5 | O6 B6
==> (global) planned arm(s) without gb.json: O1 O2 B2 B3 O3 O4 B4 B5 O5 O6 B6 INCONCLUSIVE

## (bind) the tested binaries and the O profile
==> (bind) tested binaries and profile: B exe strata-212q50-l6-75c2f059 sha256 c80bb7946976f072591630f5fd8cd327f499192c7218a1e53a39a24e0814fbab (1 starts), O exe strata-212q50-l7-b873f022 sha256 d6fe7648bfa63c195808c24148a3fe0d784b016631cc4f0303f082e41e6e7c98 (1 starts), O env vs B: STRATA_CHECKS_FREE_DEFER=1; O1: the engine ran None (config /media/raid0/StrataQ38FN/Strata/engine/strata-212q50-l7-b873f022) INCONCLUSIVE

## Validity per arm
arm | MMQ in place | GIVEBACK_DIRECT startup | GIVEBACK_MOVE startup | CHECKS_FREE_DEFER startup | power.limit | restarts | speed tok/s (vs B median) | gb args | slot restore failed | CUDA error
--- | --- | --- | --- | --- | --- | --- | --- | --- | --- | ---
B1 | (48, 48) | (1, 0, 1) | on | 0 | [380] | 0 | 7145 (+0.0 %) | ok | 0 | 0
==> (global) B1: MMQ 48 of 48, startup lines, one power.limit, no restart, speed within 15 %, gb args as planned PASS
O1 | (48, 48) | None | None | 0 | [] | 0 | - (-) | - | 0 | 0
==> (global) O1: GIVEBACK_DIRECT startup None, want (1, 0, 1); no 'STRATA_GIVEBACK_MOVE=1 (...)' startup line (None); power.limit none; no speed probe INCONCLUSIVE

## The log lines (O: the l7 binary with the switch on; B: production's binary)
==> (log) l7 lines B1 (production's binary): startup 0, drop lines 0 (deferred >= 1: 0), drain 0, queue full 0, bad 0 (want all 0) PASS
==> (log) l6i lines B1 (production's binary): split lines 0, read cuts lines 0 (want 0 and 0) PASS
==> (log) l7 lines O1: startup 0, drop lines 0 (deferred >= 1: 0), drain 0, queue full 0, bad 0; no 'STRATA_CHECKS_FREE_DEFER=1 (...)' startup line FAIL
==> (log) l6i lines O1: read cuts lines 0 (all parse, parts consistent: yes), split lines 0 (all parse, rest_ms >= -1: yes; rest_ms min -; paired 0 of 0 give-back lines); 0 split lines (0 give-back lines); 0 read cuts lines (0 prompt lines) INCONCLUSIVE
==> (log) give-back line format: GB_RE matches every 'gave back ... tokens of this conversation' line (B1 10 of 10, O1 0 of 0) PASS

## (c) identity of the full A replies
==> (c) identity full A (reply sha256) over 1 arm(s): 10 of 10 planned keys identical in all PASS

## (fs) per size: median of the O start-medians <= median of the B start-medians x 1.05 + 10 ms (>= 6 counted starts per side, 5 valid own-checkpoint fulls per start)
==> (fs) full 32K give-back total: counted starts B 1 / O 0 (want >= 6 each); not counted: O1 (no gb.json) (start medians: B1 79.0; O1 -) INCONCLUSIVE
==> (fs) full 128K give-back total: counted starts B 1 / O 0 (want >= 6 each); not counted: O1 (no gb.json) (start medians: B1 257.2; O1 -) INCONCLUSIVE

## INFO: slow starts, pairs, process facts, thread placement
==> info slow starts B (128K start median > 262 ms): 0 of 1 (-); max 257.2 ms (B1); start medians B1 257.2 INFO
==> info slow starts O (128K start median > 262 ms): 0 of 0 (-); max - ms (-); start medians - INFO
==> info pairs 32K (O - B start median, ms): O1-B1 -; O2-B2 -; O3-B3 -; O4-B4 -; O5-B5 -; O6-B6 - INFO
==> info pairs 128K (O - B start median, ms): O1-B1 -; O2-B2 -; O3-B3 -; O4-B4 -; O5-B5 -; O6-B6 - INFO
==> info split B1 32K: 5 scored, total p50 79.0, copy_ms p50 37.6; production's binary: no split / drop line; per rep total/copy 77.6/36.8 79.3/38.0 83.8/40.2 76.9/36.4 79.0/37.6 INFO
==> info split B1 128K: 5 scored, total p50 257.2, copy_ms p50 130.5; production's binary: no split / drop line; per rep total/copy 260.9/132.8 257.2/131.8 259.9/129.3 244.3/127.7 249.6/130.5 INFO

start | side | 128K median | 32K median | slow | boot s | MemAvailable GiB | Cached GiB | AnonHugePages MiB | HugePages total/free | VmRSS GiB | VmPin GiB | VmLck GiB | HugetlbPages MiB | smaps AnonHugePages MiB (end) | VRAM used MiB (boot) | PCIe (boot) | PCIe (end) | thread masks
--- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | ---
B1 | B | 257.2 | 79.0 | no | 85 | 165.1 | 144.9 | 2 | 0/0 | 129.3 | 0.00 | 26.8 | 0 | 0 | 20349 22717 22499 21487 | G0:gen3x16 G1:gen3x16 G2:gen4x8 G3:gen4x8 | G0:gen3x16 G1:gen3x16 G2:gen4x8 G3:gen4x8 | 65-127: 38 (cuda-EvtHandlr, cuda00001400006, strata-212q50-l, strata-lookahea); 0: 1 (strata-host); 1: 1 (strata-pool-0); 2: 1 (strata-pool-1); 3: 1 (strata-pool-2); 4: 1 (strata-pool-3); 5: 1 (strata-pool-4); 6: 1 (strata-pool-5); 7: 1 (strata-pool-6); 8: 1 (strata-pool-7); 9: 1 (strata-pool-8); 10: 1 (strata-pool-9); 11: 1 (strata-pool-10); 12: 1 (strata-pool-11); 13: 1 (strata-pool-12); 14: 1 (strata-pool-13); 15: 1 (strata-pool-14); 16: 1 (strata-pool-15); 17: 1 (strata-pool-16); 18: 1 (strata-pool-17); 19: 1 (strata-pool-18); 20: 1 (strata-pool-19); 21: 1 (strata-pool-20); 22: 1 (strata-pool-21); 23: 1 (strata-pool-22); 24: 1 (strata-pool-23); 25: 1 (strata-pool-24); 26: 1 (strata-pool-25); 27: 1 (strata-pool-26); 28: 1 (strata-pool-27); 29: 1 (strata-pool-28); 30: 1 (strata-pool-29); 31: 1 (strata-pool-30); 32: 1 (strata-pool-31)
O1 | O | - | - | no | - | - | - | - | None/None | - | - | - | - | - | - | - | - | -

==> info placement B1 (B, 128K median 257.2 ms): 10 samples; serve vs stage same CPU / SMT / L3 0/0/0 of 10; serve vs slot-capture 0/0/0 of 10; slot-capture vs stage 0/0/0 of 10; main thread CPUs [0] INFO
==> info placement O1 (O, 128K median - ms): no CPU samples INFO

==> info slow vs normal starts (128K start median > 262 ms): slow -; normal B1 INFO
==> info slow vs normal: one group empty - no comparison INFO

==> decide FS (l7 + STRATA_CHECKS_FREE_DEFER=1 vs l6, full give-back over fresh starts): FAIL - failed: (log) l7 lines O1; inconclusive: (global) arm(s) without data: O1 O2 B2 B3 O3 O4 B4 B5 O5 O6 B6, (bind), (global) O1, (log) l6i lines O1, (fs) full 32K give-back total, (fs) full 128K give-back total (5 criteria passed)

Limits of this window: each start is a fresh test server with an empty tier dir (far from production's RAM floor and its checkpoint-pool history); the workload is the full give-back block alone (a warm-up and 5 fulls per size, no T2 reps before them as in the l7 window), run solo and greedy, not production's concurrency; 12 starts in balanced pairs on one box with one NUMA node, so start-to-start effects are estimated, not removed; the CPU sample is each thread's LAST CPU at one instant right after the give-back line (not where it ran during the give-back), and the PCIe link gen can drop at idle (read at boot and at the end); smaps_rollup is read once per start, after its last scored rep.

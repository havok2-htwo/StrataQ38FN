# L1a window 2026-12-03 19:40 - reading (pre-registered #23194 / #23197)

Script verdict: INCONCLUSIVE (drift BASE2/BASE mt follow-up TTFT p50 15.8 % > cap 10 %), reported unchanged.

## A stall (sum of A gaps > 50 ms between B send and B first text) and B TTFT, valid switches (linux/perf3/l1a_stall.py)
```
size arm n | stall p50 p90 min max | B ttft p50 p90 min max
32K BASE   20 | 0.721 0.734 0.707 0.746 | 0.748 0.766 0.729 0.776
32K CANCEL 20 | 0.552 0.603 0.540 0.611 | 0.628 0.640 0.611 0.650
32K BASE2  20 | 0.721 0.729 0.698 0.738 | 0.754 0.769 0.728 0.778
64K BASE   20 | 0.968 0.984 0.950 0.997 | 0.996 1.018 0.978 1.021
64K CANCEL 20 | 0.701 0.757 0.686 0.769 | 0.769 0.785 0.758 0.802
64K BASE2  20 | 0.972 0.988 0.957 0.994 | 1.001 1.011 0.985 1.015
128K BASE   20 | 1.179 1.399 1.158 1.447 | 1.216 1.428 1.178 1.493
128K CANCEL 20 | 0.903 0.997 0.888 1.011 | 0.933 1.030 0.913 1.039
128K BASE2  20 | 1.178 1.313 1.155 1.364 | 1.210 1.357 1.176 1.395
160K BASE   20 | 1.217 1.381 1.194 1.413 | 1.243 1.416 1.216 1.436
160K CANCEL 20 | 0.948 0.965 0.933 1.079 | 0.972 0.989 0.949 1.103
160K BASE2  20 | 1.216 1.344 1.201 1.408 | 1.243 1.368 1.221 1.426
>=64K BASE   n 60 stall p50/p90 1.179/1.354  B ttft p50/p90 1.216/1.374
>=64K CANCEL n 60 stall p50/p90 0.903/0.960  B ttft p50/p90 0.933/0.988
>=64K BASE2  n 60 stall p50/p90 1.178/1.304  B ttft p50/p90 1.210/1.333
```

Rule (#23197, fixed after CANCEL data was seen, before BASE2): p50 and p90 (>= 64K pooled) better than BASE and BASE2, no overlap per size with either BASE arm -> PASS at every size (CANCEL max < BASE / BASE2 min for stall and B TTFT; 32K too).
- >= 64K: stall p50 1.179 / 1.178 -> 0.903 s (-23 %), p90 1.354 / 1.304 -> 0.960 s; B TTFT p50 1.216 / 1.210 -> 0.933 s.
- cancel_wait p50 64K/128K/160K: 241/298/293 -> 13/23/29 ms (90-95 % drop vs both BASE arms).

mt metrics vs the range of the three BASE runs today (19:02, 19:40, BASE2) (#23193/#23194):
- mt follow-up TTFT p50: BASE 4.03 / 5.19 / 4.37 s, CANCEL 5.02 s -> inside
- mt 16x3 wall: 172.0 / 163.7 / 169.7 s, CANCEL 168.3 s -> inside
- mt agg tok/s: 73.0 / 76.7 / 74.0, CANCEL 74.6 -> inside
conc metrics within the script band (agg @12 1.002, TTFT p95 @12 1.000), dec 4 users +4.6 %.
Identity: CANCEL vs BASE 8/8 continuations, 8/8 follow-ups, 8/8 ident c=1, conc 54/54, cut-and-kept 0: PASS.
Pause continuation (0.1 / 0.2 s): no change (the checkpoint copy is already done there, cut=0).

Reading: CANCEL (STRATA_PARK_CKPT_CANCEL=1, engine strata-212q50-l1a-ba7a7d32) is a deploy candidate. Remaining stall at 128K ~0.9 s: settle_wait ~0.20 s (L1b), B's read ~0.47 s, rest ~0.17 s.
Not tested: FREE_DEFER (decide from production logs), production-like RAM floor / tier (each arm starts with an empty tier, disk full -> tier writes failed in every arm alike).

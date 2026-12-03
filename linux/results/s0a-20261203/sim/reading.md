## Reading (inferred from the runs above; every number is a model output unless marked M)

1. **Capacity sets the limit, not the switch rule.** Offered pipeline load is rho = 0.23 at x1 (7-day mean; peak day 11-26
   0.36). That gives about 0.46 at x2, 0.70 at x3, 0.93 at x4 and 1.86 at x8. The model reproduces the measured total read-lock
   time within 5 % (0.948x over 339k engine lines, M). 53 % of pipeline time is the fixed per-admission overhead
   (BGEN to first token, 230-620 ms per request, M fit), not token reading. At x4 the peak days are overloaded, and at x8
   every day is. No policy, P4 included, keeps latency bounded there: queues reach hours. Even halving the admission
   overhead leaves x8 at rho 1.37.
2. **Gate G1 fails at every K.** (switch cost x switches per request) / p95 is at most 2.1 % (SRV-SRPT, x2). For the planned
   rule on today's engine (SRV-P4RULE) it is 0.7-1.2 %, far below the 10 % threshold. The measured cost per switch
   (0.46-0.73 s for a park plus resume) is large, but a long read switches only 0.4-1.2 times under sensible rules.
3. **The full simulation shows a larger gain than G1 suggests.** P4-PLAN vs SRV-P4RULE (same rule, pure engine effect):
   - x1: -3 to -9 % on long reads; shorts about the same.
   - x2: -11 to -16 % on long mean and p95, -25 % on short mean, -57 % on short p99.
   - x3: -16 to -22 % on long reads.
   - x4: -8 % (compress) to -25 % (superpose) on p95.
   - x8: -5 %, in overload.
   
   The mechanism is queueing amplification: switch time is extra serial pipeline work, and it compounds in the burst hours
   where local rho exceeds 1. Average slot occupancy is low (1.1 busy at x1), so slot holding is not the driver.
4. **Against SRV-SRPT (the comparison as asked), P4 looks much better:** -30 to -60 % at x2-x3. Most of that gain comes from
   the rule (32-chunk minimum, at most 4 places), which a server-only change can have. SRV-SRPT switches 3-9 times per long
   read and thrashes. The engine itself accounts only for the P4 vs SRV-P4RULE row.
5. **Drain cost does not matter.** P4-PLAN and P4-NODRAIN agree within 1-2 % everywhere, so P4b (ChunkJob) is not justified.
6. **FAIR-4x25** is best at x1 (short mean 0.82 vs 0.93 s), because it never pays a switch. From x2 on it is the worst
   policy: everything slows together, and 4 reading slots plus decoders exhaust the free slots (idle-with-waiters 40-900 s/h).
7. **TODAY vs SRV-P4RULE (server-only rule change):** at x2 short p95 6.1 -> 5.0 s and long p95 66.8 -> 59.0 s (compress).
   At x3 superpose long p95 is 219 -> 89 s. TODAY's 45 s hold-off for paused reads leaves the pipeline idle while requests
   wait (idle-with-waiters 108 s/h at x3 compress), a server-side defect.

**Decode stall:** with copy switches, the decode stall is 8-14 s/h at x1, 30-90 s/h at x2-x4, and up to 350 s/h with
SRV-SRPT. The worst token gap is about 0.93-0.96 s. P4-PLAN brings this down to 0.4-6 s/h and a 0.06-0.07 s worst gap.
This decode-side benefit is real, but G1 does not count it.

**Limits:**
- The sim queues less than prod at x1. Admission wait p99: short 1.5 vs 5.1 s (M), long 8.7 vs 23.2 s (M). Not modelled:
  lock-race polling, the solo path, estimate errors, YIELDNO, embeddings.
- The sim yields about 4x more often than prod: TODAY at x1 gives 332 switches/day, against 13 yields in about 4.5 h of
  service on 12-02 (M). The likely cause is that it uses true new tokens instead of the checkpoint-rounded `_entry_new`.
- Copy costs are prod medians. p90 is about +200 ms per switch.
- The read slowdown from decode (g) and the decode model (D2/D3) are inferred.
- So real K thresholds sit somewhat lower than the simulated ones.

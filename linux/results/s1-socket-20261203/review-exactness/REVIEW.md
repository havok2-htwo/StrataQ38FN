# Adversarial review of levers.md: exactness and safety (2026-12-03)

Read-only. No GPU, no 8090, no restarts. Parsing niced (`nice -n 19 taskset -c 0-31`).
Refs: G = Strata-212q50-p1pace@0783b1fc/src/program/generate.cpp, SN = src/core/conversation_snapshot.cpp,
CS = src/core/conversation_state.cpp, CC = include/strata/core/conversation_cache.hpp, CFG = linux/configs/T16-212q-v31-prod262r-vision-cpu-perf3.json.
[M] measured from requests.csv / prod log, [C] code, [I] inferred.

## Diagnosis check (section 0)
- [M] Supported, and the mechanism is better isolated than in levers.md. 1-token live rows after solo (8b week): at a fixed checkpoint count the unlogged p50 does not rise with context (ckpts=12: 321 ms at 32-64k ... 285 ms at 224k+; ckpts=11: 296 → 269 ms). So the cost follows held checkpoints, not context, as the uncancellable stage copy predicts (CC:188-218 runs before the cancellable K/V capture, G:17725 vs G:17740).
- [M] Due parks in the last 300 MB of the prod log: capture_ms p50 is 589 ms at 128k and 747 ms at 160k+ (10,053 lines). This is consistent with ~300 ms of checkpoint copy plus a K/V part that grows with context.
- [C] The take happens inside prompt_ms: r0 is at G:19398 and park_capture_take at G:19881.
- Caveat [C]: the comparison row "1 token after a batch admission" is a different code path, not a control. It is a batch→solo GEN from the slot: no park capture runs (main_slot>=0 → slot_chain_start, G:17821), and its cost sits in the logged give-back. The control that actually isolates the capture is NOCAP plus the trace.

## Problems

1. **major. L1's second saving term is overstated and partly not reachable by L1a.**
   - Evidence [M]: for 65–2048-token rows after a solo request, the slope per checkpoint is collinear with context, because ckpts ≈ min(ctx/8192, 12).
   - With new×reused and reused terms in the fit (live source, 8b week, n=27,971), the slope is 9.6 ms/ckpt, not 13–14.
   - By source: live 20.7 ms raw, RAM 7.9, slot 7.0, cold −7.3.
   - [C] RAM, slot and cold rows take the `due=true` branch (G:19882). There the capture is used, so L1a saves nothing; only L1b would help.
   - 12-02, live rows after solo with new≠1: 3,096 rows with 35,260 held checkpoints, × 9.6 ms ≈ **340 s, not 560 s**.
   - Fix: state L1a ≈ 988 + 340 ≈ 1,330 s/day (6.5 %). Count the RAM/slot rows (~70 s) under L1b only.
   - Also: L1 says 3,795 solo→batch switches but L2 says 3,855. Reconcile them (probably live-only vs all sources).

2. **major. L1a must stay off the STRATA_SLOT_PARK path and must never mark a partial copy as ok. Otherwise the checkpoint chain changes and so can tokens.**
   - Evidence [C]: in the slot path, `park_capture_job` is only the checkpoint copy (G:17726-17731). slot_chain_settle merges whatever the parts hold (G:17955-17972) and relies on `complete`. `conversation_checkpoints_merge` only checks that the counts line up (CC:162-176).
   - If cancel truncates every stage at the same index, the merge succeeds with a shortened chain.
   - A shorter chain changes later resume positions. Resume position is not numerically neutral: RY:33-36 says a different path means "another result".
   - Fix:
     - Apply the cancel check only when `apark.slot < 0`.
     - On skip, set `ok[k]=0` and clear `parts[k].checkpoints`. The `!due` branch uses only the K/V (G:18027-18031), so nothing is lost.
     - Keep the G:17717 invariant: nothing writes `checks` while the job runs. It still holds, because every writer drops or takes first (e.g. G:19486 before G:19495) [C].

3. **major. L1a and NOCAP change cache contents. The identity test must control resume positions.**
   - Evidence [C]: a `!due` capture that completes is not thrown away. Its K/V is retained for the next park (G:18027-18031, `conversations.retain`).
   - L1a starts the K/V capture ~300 ms earlier, so more captures complete and get retained.
   - NOCAP removes the retain path entirely, and its parks become synchronous in the due request.
   - The bytes are verified identical (park_capture_sync, G:18068-18077). Eviction timing under the RAM floor (G:18090-18100) can still shift, and with it what is parked → resume positions → per RY:33-36, possibly tokens.
   - Fix: record the DONE `resume` and `read_n` fields (G:24105) for every identity request. Count a token mismatch as a numerics failure only when resume and read_n match across arms; otherwise it is a cache-behaviour difference, reported separately.

4. **major. L3's premise is contradicted by the code: there are no decode windows in flight at the give-back.**
   - Evidence [C]: every GEN/BGEN line runs `pipe_drain()` at the top of the loop (G:18705-18713), before r0 (G:19398) and before `copy_from_slot` (G:19900).
   - So `sync_all` in `direct_slot_copy` (G:16098-16104, 16109, 16127) waits on almost nothing. The 206 ms fixed part is the copy and host work, not unrelated decode.
   - Exactness hazard if built anyway: `queue_slot_region` puts the M-RoPE copy on the legacy stream, and its correctness relies on "the callers synchronise the device after it" (G:16085-16087). Replacing the device sync with an event on "the last window that wrote the slot" breaks that contract (vision requests). It also misses lane, drafter and MTP commits queued on other streams.
   - Fix: demote L3 to 0–200 s/day pending the trace split (drain vs give-back sync vs copy). Any variant must keep the M-RoPE ordering and wait for the copy stream through `order_after_queued` (SN:483-486).

5. **blocker (window plan). STRATA_SLOT_PARK_VERIFY cannot detect an L3, L4 or L5 bug.**
   - Evidence [C]: `slot_park_verify` compares the slot's async park capture with a plain capture of the same slot (G:17030-17045). It checks that two copies of the slot match each other, not that the slot holds the right bytes. A delta or direct copy that writes wrong K/V into the slot is captured identically by both, so the check passes vacuously.
   - Same for STRATA_PARK_CAPTURE_VERIFY: it runs only in the `due` branch (G:18068) and never checks the `!due` path that L1a changes.
   - Fix: add per-lever verify switches that are default off.
     - L4: after the delta copy, compare every stage's slot against main over [0,n): K, V, scales, pooled rows, running state, M-RoPE region, drafter K/V. Use a device checksum or a host hash.
     - L3/L5: after the give-back, compare main against a reference made by today's path into a scratch session.
     - L1a: run a W2 follow-up that makes a due park after a retain, so the reuse path goes through park_capture_sync.

6. **major. L4 delta copy: granularity and invalidation hazards are not covered.**
   - Evidence [C]:
     - K/V is stored by page with per-page scales, plus pooled index rows per `idx_block`. The capture-reuse code keeps only whole pages and whole idx_blocks below the unchanged mark (SN:402, 415).
     - A delta starting at `resume` that is not page- or block-aligned leaves a stale partial page, scale or pooled row in the slot.
     - `refresh_residency` resets the slot's whole map (SN:453). "Keep residency below resume" holds only if the VRAM residency blocks are per QsaState and nothing else touched them. Verify this; the kv_stream_overlap_parity test hints at per-state maps.
     - During an overlapped read (≥8192, G:21041), groups can run padded up with extra rows (G:404-406). Those can write into the idle slot b while main reads.
   - Fix:
     - Start the delta at `floor(resume/page)*page` (and the idx_block floor).
     - Invalidate on any group layout that includes b, on `park_slot`, `slot_park_discard` or another admission, and when admit_slot ≠ slot_source.
     - Gate it with the verify from item 5.
   - Also: `takes` (tc0..tc4) includes `slot_park_put` and `park_slot` (G:24112-24117). Subtract `takes_park_ms` from the 123 ms basis. Decide explicitly whether the same-slot case still parks the slot's old prefix; skipping it changes cache contents (item 3).

7. **major. L5 has to restore the checkpoint's running state, not the slot's.**
   - Evidence [C]: `direct_slot_copy` copies the slot's current running state (`conversation_checkpoint_copy(from, to, …)`, G:16110). The checkpoint path restores `at`'s state (G:16231-16233). Routing `at != nullptr` through the direct path as written gives the state at the slot's end with K/V cut at `at` → wrong tokens.
   - Fix: copy K/V directly with `upto = at->ids.size()` (the same `layout(upto)` as today's save and restore), then restore `at`'s state from the host. Verify as in item 5.

8. **major. L1b (shared immutable checkpoints) conflicts with STRATA_CKPT_POOL and SLOT_CKPT_MOVE.**
   - Evidence [C]: the pool reuses dropped checkpoints' vectors for new saves and slot copies (`ckpt_pool.take(); c = *best;`, G:24252-24256; CFG:70, 112). SLOT_CKPT_MOVE moves them (G:24240-24250).
   - Under refcounted sharing, a buffer that is dropped from `checks` but still referenced by a parked image or a slot chain must never go to the pool. Otherwise a later save overwrites a parked conversation's state: silent wrong tokens after restore.
   - The per-copy fields (`used`, `pinned`, `slot_turn`, `dev_tag`) are mutable and must stay out of the shared part.
   - Fix: the pool holds only buffers with refcount 1. Hash a parked image at put and recheck at restore in a verify mode.

9. **major. L6 (OVMIN) is contradicted by a recorded measurement, and the decode rows' exactness is not "probably identical".**
   - Evidence [C]: the comment G:376-380 records that overlapping short reads lost: 140 tokens took 230–265 ms overlapped vs 150–160 ms stopped, and at 16 users TTFT p95 was 4.3 vs 3.0 s with 2 % less output. That is why MIN=8192.
   - Overlapped groups can run padded up (G:403-406). A different row count can pick another kernel shape for the decode rows [I].
   - Fix: cite the prior result and drop OVMIN from window A, or give it a hypothesis that differs from the recorded one. If it stays, the identity test must target decode rows that actually ran beside an overlapped read (item 10).
   - Minor: the CFG line for STRATA_PIPE_OVERLAP_MIN is 119, not 113/116. The env block is lines 66-120.

10. **major (window). The identity checks can pass vacuously or fail for reasons unrelated to the lever.**
    - The W4 ident set is greedy and largely single-user. It never runs solo↔batch switches (L2), a checkpoint give-back (L5), an overlapped read (L6) or a delta take (L4). Identity "clean" then proves nothing about those levers.
    - Under concurrency, any timing lever (L1a makes reads faster) changes batch composition and switch points. If decode rows are not batch-invariant, replies differ even when the lever is exact. If they are, nobody has shown it.
    - 64 greedy tokens is a weak detector for slightly wrong K/V at 128k.
    - Fix:
      - (a) For each arm and lever, assert in the log that the changed path ran (counts > 0). For example: the `cancel_wait_ms` line, delta-take lines, checkpoint give-back lines, `overlap` read lines.
      - (b) Run identity on scripted, serialized workloads (W1, W2 with fixed order) and compare top-k logprobs byte for byte (req_logprobs / `emit_lp_line`, G:23763), not only tokens.
      - (c) Run PROD-T vs PROD-T2 on the concurrent replay first. If they already differ, concurrency identity is uninformative and must not gate a lever.
      - (d) Require equal resume and read_n (item 3).

11. **major (window). Baseline fairness and warm-up.**
    - A fresh test server has an empty RAM cache, an empty tier dir and a cold checkpoint pool. The pool's pages-in state decides first-touch cost ("a pooled checkpoint's pages are in; a fresh vector faults them all", CS:285-289), and first-touch is exactly the L1 mechanism.
    - Prod runs with a full 124 GiB cache near the RAM floor, so admission and `fits` decisions (G:17905-17915) differ. Captures may even be skipped in prod.
    - Sequential arms with one PROD-T and one PROD-T2 give a weak drift band. At ~4 turns per cell, the 70–80 ms L3/L4 thresholds are inside the noise.
    - Fix:
      - Run a fixed untimed warm-up per arm (≥ 1 W2 cycle plus 12 checkpoints at 128k) so the pool and arenas are warm.
      - Fill the RAM cache to a fixed level, or report the empty-cache caveat.
      - Use ABBA ordering, or interleave PROD-T between lever arms, and use n ≥ 12 per acceptance cell.
      - Window B needs a rebuilt no-patch control binary (same CUDA 13.0 flags), not the prod binary, as its baseline.

12. **minor (window). NOCAP is not a bound for L1a.**
    - NOCAP also removes the cudaDeviceSynchronize×4 and estimate work in park_capture_start (G:17839-17843, outside prompt_ms), the K/V retain, and the async park. Due requests pay a synchronous park instead.
    - Fix: report NOCAP's switch `rest` together with the due-request park cost (W1 RAM cells) and the gap between requests. The real L1a test is the patched binary with `cancel_wait_ms`.

13. **minor. CKPT_ASYNC (L9): the race is confirmed.**
    - Evidence [C]: `checkpoint_save` joins (CS:282), then frees and reallocates the shared `a.stage/a.host/a.stream` with no mutex (CS:306-318). The lock is taken only at CS:340.
    - With one save thread per stage device (CKPT_THREADS=1), `a.dev != dev` triggers the free while another stage's async DMA is still reading it.
    - Keep "do not use".

14. **minor. Restore cost not stated.**
    - Stopping prod loses the 124 GiB RAM cache. Per memory, the tier does not restore images ≥160k.
    - The window therefore causes cold reads for live users afterwards.
    - Fix: state the cost in the go/no-go and schedule the window at low load.

## Verdict per lever (exactness)
- **L1a:** exact if restricted as in item 2. Saving ≈ 1,330 s/day, not 1,550.
- **L1b:** exact only with pool and move ownership rules (item 8).
- **L2:** unknown. Its identity test needs scripted switches plus logprob comparison.
- **L3:** exact only with the M-RoPE and lane ordering kept. The saving premise is refuted [C] (item 4).
- **L4:** exact only with page and idx_block alignment plus full invalidation (item 6). No current verify can detect a bug (item 5).
- **L5:** as written it would be wrong. Fix per item 7.
- **L6:** unknown, and contradicted by a prior measurement (item 9).
- **L7:**
  - C2 is exact only if VRAM blocks mirror the authoritative pool and the map was not reset (SN:451-453).
  - C1 is unproven.
  - KV prefetch (`kv_pending`, PF:4359) must use the same selection.

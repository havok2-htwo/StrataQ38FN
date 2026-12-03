Adversarial review of the P3/P4 plan for exactness and correctness, checked against Strata-212q50-p1pace @0783b1fc. This was read-only: no edits, no build, no GPU or port touched.

Abbreviations: G = src/program/generate.cpp, P = src/prefill/prefill.cpp, RY = include/strata/program/read_yield.hpp, V = src/core/verify.cpp.
Tags: [B] = read in the code, [I] = inferred.

### Blockers (these would silently break token identity or the cache contents)

**1. BLOCKER: cut checkpoints are taken from the main session, not the slot (S3, S5).**
- Evidence [B]:
  - At segment cuts (turn_at, root_at, message_at, pin_at), G:22408-22409 calls `checkpoint_at(to, nullptr, …)`.
  - The nullptr path saves `k == 0 ? ss : stages[k-1]->ss`, the main sessions (G:13995, G:14044, G:14052).
  - It also runs a `cudaDeviceSynchronize` per stage (G:13942, G:13987).
  - The same holds for the periodic path whenever the parts set is incomplete or `!multi_gpu` (G:14191).
- The plan only redirects `on_stage_chunk`'s `stage_ss` (G:14277-14316).
- Failure: a read in a slot stores, under its own token ids, the state of whatever conversation main holds. That checkpoint goes into `checks` / `bs[].checks` and then the RAM cache and SSD tier. A later request that restores it gets wrong tokens, with no error.
- In S5 the device sync also runs on the read thread and stalls behind queued work.
- Fix:
  - Make `checkpoint_at` take the session set per read (ReadCtx `stage_ss[]`) and use only stream syncs on those streams.
  - Route `pin_checkpoint` the same way.
  - Add a test that byte-compares every checkpoint kind (periodic, tail, cut, pin) between the slot read and the main read. Today S3's #88 check is only listed in general terms.

**2. BLOCKER: a read is segments, not one run, and some segments cannot run in a slot today.**
- Evidence [B]:
  - Every segment decides on its own (G:21691-21705). A segment shorter than `STRATA_PIPE_OVERLAP_MIN` = 8192 fails `overlap_gate` (G:21041) and runs serially on the main sessions.
  - A part of ≤ `short_read` (default 64, G:1277) goes through the verify windows on `ver` (main sessions), not through prefill (`windows_ok`, G:20395-20400).
  - RY:33-36 states this outright: such a rest is "another path, so another result".
- The cut list (G:22316-22319) routinely produces short message/header parts.
- Failure: S3 and S5 have no in-slot equivalent for the serial or windows parts. Reading them through prefill in the slot changes the bits. Reading them on main against main's state is wrong.
- Fix: state the rule explicitly. Options:
  - (a) The read thread only owns segments the per-segment gate passes. At the first segment it does not own, it hands over to finish D2 (`copy_from_slot`, then the rest on main exactly as today).
  - (b) Allow a slot read only when every remaining segment qualifies.
  - The S5 gate text "Länge ≥ PIPE_OVERLAP_MIN pro Read" must become per segment.

**3. BLOCKER (S5 and later): M-RoPE region 0 is shared and stays non-identity after an image request.**
- Evidence [B]:
  - Prefill rope reads the global `mrope_table()` (src/prefill/kernels.cu:3417-3446) at position p0 and never uses `ss.mrope_base`.
  - A GENI request rewrites the whole table on every device (G:19347-19360). Afterwards `mrope_identity = !geni` (G:19371), so region 0 stays image-shaped until the next text request rebuilds it (G:19281).
- Failure: if an image request is admitted or finished while slot reads are paused, the paused text reads resume and rope against that image's positions. Tokens go wrong and nothing errors.
- The plan's quiesce for "Vision/GENI" only covers the upload itself.
- Fix, one of:
  - Keep every slot read paused until region 0 is identity again.
  - Rebuild the identity table before resuming.
  - Better: give prefill a per-bind rope region base and assert it is identity for text-only reads.
  - Add an S5 shuffle seed that mixes in image requests.

**4. BLOCKER (S5): per-request writes to Prefill members race with the read thread.**
- Evidence [B]:
  - Every request start sets `sp.embd_rows = geni ? row_ptr.data() : nullptr` (G:19373). `run_impl` reads `embd_rows` per chunk (it is passed into the KVA decline at P:3384 and used for image rows).
  - Every request calls `Prefill::set_pipe_request(req_pipe)`, a global (G:19200), which feeds `plan_chunk` (P:2789-2851).
  - `sp.should_yield`, `should_stop` and `stop_at_chunk` are installed per request (G:21224, G:21892-21893). `force_chunk_` is a member (PH:399).
- Failure: a GENI admission makes the read thread's text chunks pick up another request's image rows. A plan_chunk call after a switch picks a different grid. Either way the bits change silently.
- Fix:
  - Snapshot all such members into ReadCtx and re-apply them on every bind, under the quiesce.
  - The main thread must never write Prefill members while a run is in flight.
  - Assert this in debug builds.

**5. BLOCKER (S5): other requests' prompt reads use the same Prefill chain.**
- Evidence [B]:
  - Admissions whose segments fail the overlap gate (short, image, loan) read through `sp.run` on the main thread (read_part_once; give_way and the piece path G:21640ff; PIPED_CONCURRENT G:21706-21770).
  - Those paths can `lend()` expert cache slots (G:20691). The gate's whole premise is that experts are frozen and nothing lends (G:21055-21071).
  - Prefill has one buffer set: one `hand_buf_`, one `next_run_`, and one staging pool (PH:408-410, P:1256-1266).
- Failure: two runs at once on the shared Impl buffers corrupt both. A loan or expert swap moves the experts the slot read is reading, which corrupts it.
- The S5 quiesce list does not name "any other `sp.run`, loan or verify-window read".
- Fix: any prompt read on the main thread, whatever path, is exclusive. Pause every slot read and drain it first. Alternatively, queue such reads into the same read thread as ReadCtx entries.

**6. BLOCKER: the engine-wide `checks` list and the checkpoint pool are main-session state, not per request.**
- Evidence [B]:
  - `std::vector<ConvCheckpoint> checks` is declared at engine scope (G:13219) and persists across requests.
  - `checkpoint_at` appends to it and evicts from it (G:14072-14107). `check_clock` (G:13226) and `ckpt_pool` (G:13225) are single.
  - Admission searches `checks` for a source (G:19544, G:19661, G:19824), clears it when main changes conversation (G:19907, G:19911), and replaces it (G:19066).
  - give_way builds the slot's checks by filtering this list (G:21664-21667).
- Failure in S5: the read thread appends while the main thread iterates or clears, which is a data race. A new admission's clear drops the reading slot's checkpoints. The eviction cap then evicts across reads.
- The plan lists `checks` under ReadCtx (S4) as if it were request scope.
- Fix:
  - Each ReadCtx gets its own checks list and its own pool/clock.
  - Merge into `bs[ys].checks` or main's `checks` only in the exclusive finish.
  - Read thread and main thread never share mutable checkpoint containers.

### Major

**7. MAJOR: the quiesce point is narrower than "the next chunk boundary".**
- Evidence [B]:
  - `should_yield` fires only where `pos_ok` holds (G:20860-20861, RY:39-44): not before the first chunk, and not when the rest is ≤ max(chunk, short_read).
  - Stage 0's break leaves later stages running. Only `run()`'s `drain_pipeline` (P:8070-8073) makes the chain idle.
- Consequences:
  - Quiesce latency can be the whole tail of a segment.
  - "The read stops" does not mean "no read kernels in flight".
- Do not stop at non-`pos_ok` points: the rest would take the single-chunk path, so other bits (RY:33-36).
- Fix:
  - Define quiesce as "`run()` has returned", meaning drained.
  - Where `pos_ok` refuses, wait for the run to end.
  - Measure the worst-case quiesce latency in S0/S5.

**8. MAJOR: the per-read abort path would corrupt decode.**
- Evidence [B]:
  - OvGuard's abort sets the global `stop_req` and calls `release_gpu_waits` on every stage verifier (G:21231-21237).
  - `release_gpu_waits` sets `released_` and writes UINT32_MAX into the mapped spin flags (V:624-633). Windows in flight then pass their waits without their inputs.
  - Today every read error is `batch_fatal` (G:21370ff).
- Failure: if BRERR or a per-ReadCtx watchdog reuses that guard, a single read's non-fatal error leaves decode windows of other slots reading garbage, and the engine keeps running.
- Fix:
  - Per-read cancel and error must only stop that run (`should_stop` per ReadCtx) and drain it.
  - Any path that calls `release_gpu_waits` stays fatal (`_Exit`).
  - List which BRERR causes are survivable: #3350 OOM, BSTOP, test faults.

**9. MAJOR: BSTOP or cancel leaves the slot half-written.**
- Evidence [B]: on `should_stop`, `run_impl` returns `"cancelled"` before the `ple_prev` write-back (P:3519 vs P:6428).
- Failure: the slot keeps `cached`, `partial` or `checks` past the last complete checkpoint. A later pin or resume reads from inconsistent state.
- Fix: on per-read cancel, set the slot to `cached=false, partial=false` and drop the ReadCtx checkpoints beyond the last complete set. Test this in the shuffle test.

**10. MAJOR: S3 mounts into slot ys without parking ys or settling its capture.**
- Evidence [B]:
  - give_way calls `park_slot(ys)` before overwriting (G:21660).
  - `park_slot` hands a pending SLOT_PARK capture to `slot_park_put` instead (G:17185-17192, G:16307-16308).
  - The capture runs asynchronously from BDONE (pump G:17515, `park_capture_start` G:17820).
- Failure: a RAM restore or checkpoint mount straight into `bslot_ss[k][ys]` while a capture of the previous conversation is pending or in flight. The RAM cache, and later the SSD tier, then holds a mixed image under the old conversation's key. Its next restore is silently wrong; `SLOT_PARK_VERIFY` only catches this if it is on.
- Fix: S3 must call `park_slot(ys)` (or `slot_park_instead`) and wait for any capture of ys before mounting. `slot_park_flush` (G:17195) and `nan_flush` (G:19486-19514, which clears `sl.checks` and `cached`) must skip reading slots or cancel their read.

**11. MAJOR: the pad-row fix is only half done.**
- Evidence [B]:
  - Besides `parks()` (G:16801-16805), the pump loop marks every inactive row in [0, G.S) as written: `sl.cached=false`, and `partial=false` with READ_YIELD (G:17621-17637). It also runs `slot_park_verify` on it.
  - `ov_layout` is used only while `ov_active` is set (G:17559).
- Fix:
  - `reading` slots must be excluded both in `ov_layout` and in any layout choice when `ov_active` is false between reads.
  - Assert in the pump that no row t with `bs[t].reading` is ever in [0, G.S).
  - The plan's "Pad-Zeilen G:17625-17637 überspringen" cannot mean skipping the write: the graph writes every row in [0, S). Choose S so that the row is never in range.

**12. MAJOR: the main drafter is shared by N reads and the finish.**
- Evidence [B]:
  - `on_chunk` writes E-9 draft K/V into the single main `mtp` through the last stage's Prefill (G:14121-14147, `dsp.draft_kv`).
  - Drafts do not change tokens (G:14119-14120 "drafts may differ, the target's tokens never").
- [I] In S5 the read thread writes `mtp` (K/V-ring bookkeeping, cell floor) while the main thread runs another request's finish or MTP windows, or copies the drafter (G:16168, G:16249-16259). That is a race on host-side ring state: a crash or fault, not a token change.
- Fix: for slot reads, write only the slot's drafter (`slot_mtp[ys]`, which exists, see G:21008), or skip draft K/V (ll7 behaviour). Never write the main `mtp` from the read thread in S5 and later.

**13. MAJOR: `stop_req` and the server's STOP.**
- Evidence [B]: the stdin thread sets the global `stop_req` on `STOP` (G:15424), and `sp.should_stop` reads it (G:15441). OvGuard's abort also sets it.
- In S5 a STOP for a finishing request cancels every slot read.
- Fix: as the plan says, `should_stop` per ReadCtx. Also reset or ignore `stop_req` per phase, and make the guard abort never touch it for slot reads.

**14. MAJOR: the ReadCtx lifetime.**
- Evidence [B]: every prompt callback captures request-scope `&` (G:14121-14316: `cur`, `part_at`, `part_next`, `pp_*`, `checks`, `stage_ss`). The hand-off lambda keeps the `tokens` pointer (P:6354, P:6362).
- When S5 returns to the main loop after BREAD, those captures dangle. That is UB: it may crash, or produce silently wrong checkpoint ids.
- Fix:
  - S4 must move the callbacks themselves into ReadCtx closures, not only the variables.
  - Add an ASan/TSan build of the shuffle test.

**15. MAJOR: the exactness evidence for "per-run bind is proven" is weaker than claimed.**
- Evidence:
  - TESTLOG #95-#97 (linux/TESTLOG.md:127-129) ran `ll10-borrow` binaries (99bbe1d2 / 2748c79f), not L7 @063af1fd.
  - R3 handed only 2 of 16 reads to the background; #95 had 24 + 8 background reads.
  - Comparison was over HTTP replies only, with no checkpoint byte comparison.
  - [I] Not shown: that those runs used `--kv-resident` with PIPE_OVERLAP_KVS (staging from the bound host copy, P:4355-4369).
- Fix: S2's byte-level session comparison (already planned) is the real proof. Make it a gate for S3, including KVS > 28,672 and resume-from-checkpoint. Do not cite #97 as the proof.

**16. MAJOR: S2 geometry check and bind scope.**
- Evidence [B]:
  - Slot sessions use the same `session_init` as main (G:7494-7502 vs G:7272) and the same `kv_plan` (src/core/layer.cpp:738-756), so each has its own host copy (layer.cpp:917-931).
  - `overlap_safe` checks only `m.ss` (P:3328-3343).
- Also check `qsa_kv_format(st)` (K8V4/Q4/INT8) and `n_slots`, and that `ple_hist != nullptr` on the bound stage-0 session (conversation_state.cpp:473 checks this for copies).
- P:6443 (`ss.ple.ready()` in the NaN dump) silently changes meaning under the bind. Harmless, but use `m.ss`.

### Minor

**17. MINOR: S3 finish D2.**
- When `admit == ys`, `copy_to_slot(admit)` rewrites the slot it just copied from.
- Also confirm `set_no_capture(true)` (G:21141, V:4719) is lifted during the exclusive finish. Otherwise the solo first-token window on `ver`, which is also stage 0's batch verifier (G:16301), is refused when its graph is not captured.

**18. MINOR: S8 gate.**
- It is exact by construction (only a GPU-side wait). Two requirements:
  - The "window in flight" flag and the event record must be published in that order: record first, then set the flag. If the flag is set before the record, a wait lands on a stale event, which is a no-op and only costs timing.
  - Only gate on a stage whose decode window has no wait on a prompt-produced event, or a cycle is possible. Stage 1 windows spin on stage 0's hand-off flag (V:5163-5168 / hflag_in_h_), so check this before gating stage 1.

**19. MINOR: images.**
- The plan's "text only" is covered by `req_imgs.empty()` in the gate (G:21075), which also catches images in the prefix. That part is correct.
- S3/S5 need the same check on the resume (pin) path and in give_way (G:21658 has it).

**20. MINOR: S6 "save `cuda_err_`/`yielded_at_` between runs".**
- `run()` resets `yielded_at_` at entry (P:8004) and `cuda_err_` for the whole chain (P:8070).
- That is safe only while runs are strictly serial on one thread. Write the invariant down: one thread calls `sp.run`, the main thread never does.

**21. MINOR, effort.**
- The table sums check out (≈23.25 and ≈30.75 days).
- Items 1-6 and 14 are not in the S3/S4/S5 estimates; they add roughly 2-4 days.

**Not verified:** the server claims (server.py:1621, the YIELD_BY_EST lines, the #109 cause), and the d1/d2 PRIO1 PASS results.
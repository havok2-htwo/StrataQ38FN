## Single-read path in Strata-212q50-p1pace (0783b1fc): map, and what P3 and P4 need

This was read-only. I edited, built and ran nothing.

- Every "G:" line is in /media/raid0/StrataQ38FN/Strata-212q50-p1pace/src/program/generate.cpp. "P:" is src/prefill/prefill.cpp, "PH:" is include/strata/prefill/prefill.hpp, "RY:" is include/strata/program/read_yield.hpp.
- **[P]** means I read it in the code. **[I]** means I inferred it.
- The line numbers in the design doc have drifted:
  - copy_to_slot is now G:16128 (doc: 16024); copy_from_slot is now G:16212 (doc: 16108).
  - overlap_gate is now G:21039 (doc: 20888); read_overlapped is now G:21166 (doc: 21015).
  - scan_ctl_lines is now G:18644 (doc: 18508).
  - The yield check in prefill is now P:3521-3532; the stage hand-off is now P:6344-6369.

Production runs with STRATA_PIPE_OVERLAP=1, STRATA_PIPE_OVERLAP_KVS=1, STRATA_READ_YIELD=1, STRATA_PIPE_BYIELD_NODRAIN=1, STRATA_SLOT_PARK=1, STRATA_SLOT_COPY_DIRECT=1, STRATA_SPEC_LANES=4, STRATA_KV_PREFETCH=1, --kv-resident 28672 and --mtp. STRATA_PIPE_OVERLAP_PRIO is 0 (linux/configs/production.json).

### A. Today's single-read path, end to end

**1. A line arrives (main loop, G:18665-18727)**
- The stdin reader thread handles `STOP` itself. It sets the single global `stop_req` (G:15424), and `sp.should_stop` reads that flag (G:15441). **[P]**
- Every line except BSTOP, BDROP and (with PIPE_OVERLAP or NODRAIN) BYIELD first drains the slot groups: `pipe_drain()` at G:18708-18727, defined at G:18120. **[P]**
- `adapt_tick(true)` then lands the async expert tier round (G:18772). It touches the expert cache on all 4 devices. **[P]**
- `BGEN` / `BGENI` set `admit_slot` and are rewritten to `GEN 1` (G:18779-18797).
  - From there the whole request runs inline in this loop iteration, up to BADM at about G:24240.
  - The main thread is therefore busy with this one request until it ends. That is the structural reason there is only ever one read. **[P]**
- `SAVE` / `RESTORE` are refused under `--batch` (G:18896). `VRAM` is refused while slots decode (G:18768). Neither matters beside reads. **[P]**

**2. Admission: choosing the source and restoring it (main thread only; groups already drained)**

| Step | Where | What it touches |
|---|---|---|
| Source search | Idle or active slot checkpoints G:19573-19613; yield pin (`read_yield::pin_slot`) G:19619-19632; RAM cache take/borrow G:19720-19738 | Host only |
| Park the outgoing main conversation (`park_current`) | G:19851-19891 | Main sessions to host, all stages |
| `copy_from_slot` (slot to main, or a resumed BYIELD part) | Call G:19900; body G:16212-16300 | Direct path `direct_slot_copy` G:16084-16126: queued D2D copies, then `sync_all` = `cudaDeviceSynchronize` on all 4 devices (G:16087-16097, 16125). Drafter copy on `mtp.device()` with a device sync (G:16249-16259). Lane drafter give-back (G:16273-16290) |
| RAM / tier restore into main | `conversation_snapshot_restore_prefix` G:20066; whole restore G:20092 and stage images G:20102, then a per-stage `cudaDeviceSynchronize` (G:20109) | Main sessions, all devices |
| Zero or mount | `session_zero` on `main_cs` / `st->stream` plus a stream sync (G:20227-20232); checkpoint mount `checkpoint_restore` (about G:20262-20268) | Main sessions |
| Vision (GENI only) | M-RoPE table rebuild: `cudaDeviceSynchronize` and a blocking `cudaMemcpy` on every device (G:19347-19360) | All devices, default stream |
| Read bookkeeping | `pp_next_check`, `part_next`, the yield carry, `RESUME <n>` (G:20355-20378) | Host |
| Prompt-path loan | `lend()` (G:20691) | Expert cache slots. The overlap gate refuses any loan |

**3. The overlapped read**

- **Dispatch:** `read_part_once` (G:21444) calls `overlap_gate`, `overlap_prepare`, then `read_overlapped` (G:21691-21705).
- **`overlap_gate` (G:21039-21105)** passes only if all of these hold:
  - it is a batch admission and the segment is at least `PIPE_OVERLAP_MIN` long;
  - no group is in flight; no lanes are live or held; no piped MTP;
  - no loan; every expert is resident and no swaps are pending; every stage verifier has `ar_live` (no doorbell graphs);
  - the K/V-streaming disjointness check `overlap_kvs_check` (G:20987-21024) passes. It compares the main sessions' QSA pages with the slot sessions' pages, and the main drafter with the slot and lane drafters;
  - no picture, no co-read, no layer-major walk, no peer, no foresight, no control vector, no elastic K/V;
  - the PLE table is concurrent-capable, and `sp.overlap_safe` holds (P:3320-3345). **[P]**
- **`overlap_prepare` (G:21113-21159)**, on the main thread before the read thread starts:
  - captures every batch layout an active group may shrink to (`ensure_batch_layouts`, G:21123-21131);
  - reserves `mtp.reserve_prefill` and `sp.reserve_uploads`;
  - calls `set_no_capture(true)` on all stage verifiers (G:21141). From then on a window without a captured layout is refused (src/core/verify.cpp:4719).
  - The reason, stated at G:21108-21112: on the read's thread, a graph capture, an allocation or a free takes the driver lock. **[P]**
- **`read_overlapped` (G:21166-21443)**:
  - **OvGuard (G:21183-21215).** `abort` (G:21231-21237) calls `progress_allow`, sets `stop_req=true`, and calls `release_gpu_waits(5000)` on all stage verifiers. `end` (G:21238-21244) calls `set_no_capture(false)` and clears `ov_active`, `in_prompt_read` and `ov_reading`. `finish` waits up to `join_s`, then `_Exit(1)`.
  - **Yield hook.** `sp.should_yield = yield_hook(a0,b0)` (G:21224; hook G:20850-20863). It runs on the read's thread and only reads the atomic `ov_yield_slot` plus the position rule `read_yield::pos_ok` (RY:39-44).
  - **Read thread (G:21297-21326).** `sp.force_chunk(plan)` then `sp.run(ids+a0, b0-a0, a0)`. That runs on stage 0's `m.cs`, and each later stage runs `next_->run_impl` per chunk on its own thread, through pinned hand-off buffers (P:6317-6369). With `KV_PREFETCH=1` there is also the `kv_copy` stream (P:3398-3415).
  - **Main loop meanwhile (G:21331-21346).**
    - `pump(true)` launches batch windows on the stage verifier streams (verify.cpp:1237-1277). With `ov_active` set: no `apply_pending` (G:17655), and only captured layouts are used (`ov_layout` G:16788-16812, used at G:17559).
    - `scan_ctl_lines()` (G:18644-18664) consumes only BSTOP (sets `bs[b].stop`) and BYIELD (sets `yield_asked`).
    - `yield_take_asked()` leads to `yield_arm` (G:20816-20840). It checks the slot under `bs`, runs `drop_park_queued` (BDROP lines first), and arms the atomic.
  - **Watchdog.** The per-read stall check uses `ov_read_beat`. It is bumped in `on_stage_chunk` (G:14282), checked at G:21336-21342, and handled at G:21353-21363 (ERR, then the engine ends).
  - **Fault.** G:21374-21383: abort, the spins are released, the request is fatal.
  - **End.** `pipe_drain()` (G:21386), then `guard.end_now()`. If a yield is pending: `yield_finish` (G:21441, body G:20931-20959).
- **Checkpoints during the read, on the prompt threads**:
  - `on_stage_chunk` saves each stage's part from `stage_ss`, which is captured as the main session (G:14277-14316), into `part_at` under `part_mu`.
  - The last stage's `on_chunk` (G:14121-14215, moved to the last stage at G:14265):
    - writes the E-9 draft K/V into the main drafter `mtp` (G:14130-14147);
    - prints `PP` (G:14158-14163);
    - calls `checkpoint_at` (G:13950) using the request-scope `cur`, `checks`, `pp_*`, `part_at`.
  - All of these are `&`-captures of request-scope variables. **[P]**

**4. BYIELD / BSTOP / BDROP**
- **BSTOP during a read:** applied through `scan_ctl_lines`; the slot ends at its next window. **[P]**
- **BYIELD:**
  - It is armed at G:20816. At the next chunk boundary that passes `pos_ok`, `run` breaks (P:3529-3532), then `pipe_drain` runs.
  - `park_yield` (G:20870-20927) then does `slot_park_put`, `park_slot`, and **`copy_to_slot(ys, ids[0,q))` (G:20895)**. That is the full main-to-slot copy, with a device sync on all 4 GPUs.
  - It sets `bs[ys].partial` plus the checkpoints, `partial_next_check`, `part_next` and `plan`, and finally prints `YIELDED` before `DONE` (G:24103).
  - A BYIELD that arrives with no read running is dropped (G:18754).
- **BDROP:** `drop_park_line` (G:18612-18627). Host flags only, no drain (G:18688, 18735). **[P]**

**5. The finish (still the same request, main thread, groups drained)**
- Tail windows and the first token run on the main verifier `ver` against the main sessions. `ver` is also stage 0's batch verifier (`stage_verifier`, G:16301).
- `DONE` (G:24104). Then for BADM:
  - `slot_park_put(admit)` (G:24120) and `park_slot` (G:24124), host plus D2H;
  - **`copy_to_slot(admit_slot, live)` (G:24125)**: the 4-device sync again;
  - the slot is armed (G:24131-24240). With `SLOT_PARK`, `park_capture_start` / `slot_chain_start` follow (G:17820, call at G:24487). **[P]**

**6. Other main-thread device work beside the groups:**
- `pump` starts a slot-park capture at BDONE on the StageQueueThreads (G:17515, body G:16922). It already runs beside reads today.
- `ver.set_slot_history` (G:17667).
- `nan_flush` (G:19486-19500) clears every cache. It only runs at a request start, never mid-read. **[P]**

### B. Which main-thread device work would need to quiesce concurrent reads in slots (P4)

Assumption for P4: reads write only their own slot sessions and the prompt buffers; the main sessions belong to the next admission.

- **Must quiesce, or be removed from the read phase:**
  - **Graph capture and malloc/free.** `ensure_batch_layouts` (G:21123); the verifier's own captures, if `no_capture` is off; the drafter `reserve_prefill`; the prompt-path relayout and `lend` (G:20691); the elastic-K/V trim (G:20218). The reason is the driver lock / capture hazard stated at G:21108-21112. **[P]** Fix: capture every width-≤2 layout at startup, so nothing ever needs capturing beside a read. **[I]**
  - **Expert-table changes.** `adapt_tick` / `apply_pending` / pa rounds (G:18772, 17655, 17686-17699) and foresight. The gate requires frozen tables (G:21055-21071). With reads almost always active, the adaptive tier would almost never run. **[I]**
  - **Anything that writes a slot a read lives in:**
    - `copy_to_slot` / `copy_from_slot` / `park_slot` / `slot_park_put` targeting that slot;
    - pad rows: G:17625-17637 clears `cached`/`partial` and writes the state;
    - `ov_layout`'s `parks()` exempts `admit_slot` (G:16804). **This becomes a corruption bug in P3/P4 if not changed.** **[P]**
  - **Global STOP** (G:15424 / 15441): today it would stop whichever read is running. **[P]**
- **Correct beside reads but stalls behind queued read kernels:**
  - every `cudaDeviceSynchronize`: copy paths G:16087-16125 and 16145-16159; restore G:20109; vision G:19347-19355; drafter copies G:16180, 16254;
  - blocking `cudaMemcpy` (G:19351-19358).
  - These need to become stream/event syncs, or each will cost about one in-flight chunk of latency. **[I]**
- **No quiesce needed:**
  - Main-session restore, park, zero and mount, apart from the syncs above. Reads no longer use the main sessions. **[I]**
  - Host-only `bs` bookkeeping, BDROP, and the source search. **[P]**
- **Finish windows on `ver` (main sessions):** they share no memory with in-slot reads, but they need solo graphs. They are safe beside reads only if every graph is already captured. Until that is measured, treat them as must-quiesce. **[I]**

### C. P3: the minimal change so one read runs in its top-row slot

Scope: the main thread still owns the request, so the concurrency stays exactly as today. **No new quiesce protocol is needed for P3.**

1. **Prefill session binding.** Port ll7 7b731a76. It is +21/−9 lines and adds `bind_session` / `bind_ss_` in PH. Changes in P:
   - At P:3369 use `ss = bind_ss_ ? *bind_ss_ : *m.ss`.
   - PLE weights, table and consts always come from `m.ss->ple` (P:3481, 3489, 3494, 4126, 4154, 4167-4170). The history comes from the bound `ss.ple_hist` (`ss.ple.hist` is set only on the main session, G:7282).
   - `ple_prev` is read and written per `run_impl` (P:3427, 6428-6429).
   - Later stages are called per chunk via `next_->run_impl` (P:6354/6362). Binding every stage before `sp.run` and unbinding after is enough. **[P]**
2. **Audit Impl state** that is tied to `m.ss` at init. Check whether `take_stage` / the staging pool / `ident_table` (P:1310, P:3336-3343) and `kv_pending` / prefetch (P:3727-3749) read pointers from the init session. With `--kv-resident` plus `QSA_SLOTS_STREAM`, the slot session must have its own host copy and page table. **[Open; must be verified before coding]**
3. **Point the per-read callbacks at the slot:**
   - `on_stage_chunk`'s `stage_ss` (G:14279) must become the bound session.
   - E-9 in `on_chunk` (G:14130-14147) may keep writing the main drafter for one read, because the finish goes through main.
4. **Target slot.** Use the admission's top-row slot (`slot_pad_safe`, RY:53) or the server's `yslot`.
   - Mount the source: restore straight into `bslot_ss[k][ys]` (the stages are carved alike, G:16072-16075 **[I]**), or fall back to `copy_to_slot(prefix)`.
   - In the yielded-read case (`yield_pin == ys`), skip `copy_from_slot` (G:19900) entirely.
5. **Gates and pad rows:**
   - Add `bs[ys].reading`, as ll7 did at G:12284 / 12796.
   - `ov_layout` must never pad up into it: fix the `admit_slot` exemption at G:16804.
   - `overlap_kvs_check` (G:20987) must compare the reading slot against the other slots and against main.
6. **BYIELD in P3** becomes "stop at a chunk boundary, mark `partial`". `park_yield`'s `copy_to_slot` (G:20895) goes away.
7. **The finish stays serial** (design variant D2): `copy_from_slot(ys)`, then tail windows on `ver`, then `copy_to_slot(admit)`.
   - Honest trade-off **[I]**: a read that never yields gains one extra copy (slot to main). A yielded read saves the park copy and the resume copy. P3 pays off mainly as the base for P4, unless the tail and first token can later run in the slot.

### D. P4: what changes for N = 4 concurrent reads

1. **ReadCtx per read**, modelled on ll7 G:12225-12249. Every value that today is captured by request scope moves into it:
   - `ids` / `cur`, `checks`, `pp_next_check`, `pp_tail_saved`, `part_at`, `part_next`, `part_mu` (G:13876, 13926, 14121-14316, 20355-20376);
   - `seg_plan` / `resume_plan`, the yield carry, `ov_yield_slot`, `yielded_at`;
   - the beat counter (`ov_read_beat`) and `stop` / cancel.
2. **Prefill concurrency.** A Prefill chain has one buffer set and a single `hand_buf_`, `next_run_`, `force_chunk_`, `yielded_at_`, `should_yield`, `on_chunk` (PH:210-260, 394-401). So only one `run` can be in flight.
   - **(a) Minimal:** one persistent reader thread runs read A for k chunks, stops through `should_yield` at a `pos_ok` boundary (exact: the same chunks as solo), and `run` drains the chain (P:8070-8072). Then it binds B. Cost: about one pipeline fill/drain bubble per switch; a quantum of k chunks amortises it. **[I]**
   - **(b) Design D2's no-drain variant:** a ChunkJob{seg, stage_ss[4], callbacks} handed on at P:6346-6362, with per-job callbacks. It has no bubble, but needs the Impl audit (item 2 of P3).
3. **Split the main thread.** The request block (G:18779 to about G:24240) splits into three phases:
   - admission (main, exclusive: source, restore into the slot, `RESUME`);
   - the background read (ReadCtx; the main loop keeps pumping and scheduling at G:18665-18687);
   - the finish (main, exclusive: B's must-quiesce items, then tail and first token on `ver`, then BADM).
   - The read thread pauses at the next chunk boundary **only** for those exclusive phases. ll7 paused for every line (ll7 G:14049-14066) and lost tails (#95-#97).
4. **Scheduling.** Use ll7's `read_sched.hpp` (76 lines: SRPT, `max_wait`, `reads_limit` = 1 per group). Since stage 0 is the shared bottleneck (P0), the quantum is effectively stage-0 time. **[I]**
5. **Startup, gates and lanes:**
   - Capture every width-≤2 layout at startup (design: about 22 MiB).
   - Per read: `overlap_gate` plus the expert freeze for as long as any read is active.
   - Spec lanes stay off while reads run, because the gate refuses `lanes_live` (G:21047).
6. **Faults and watchdog.** Each ReadCtx gets its own beat and stall timer. A CUDA fault still ends all reads and the engine (G:21374-21383).

### E. Control-line protocol changes for the Python server (prod server is in /media/raid0/StrataQ38FN/Strata @07322ee1)

Today:
- One owner holds the control lines at a time: `ctl` lock in serve/server.py:1621.
- `_read_control` (server.py:2049-2158) parses lines that carry no read id: `T`, `PP`, `DONE`, `BADM`, `YIELDED`, `YIELDNO`, `ERR`.
- `STOP` is global.

P4 needs:
1. **Quick hand-over after admission.** The engine answers BGEN right after admission with something like `BREAD <admit> <park> <at>` (ll7 G:18214), so the server releases `ctl` for the next BGEN.
2. **Tagged progress per read:** `BPP <park> <done> <total> <ms> <rate>` (ll7 G:13999) instead of `PP`.
3. **Completion:** `BREADY <park> <h>` (ll7 G:13800). The server then resends `BGEN … yslot=<park>`, and the engine finishes it as a resumed yield. That reuses `pin_slot` (G:19619-19632) and the proven-exact resume path.
   - Alternative: the engine finishes on its own and emits slot-tagged `RESUME` / `T` / `DONE` / `BADM`. That needs bigger parser changes.
4. **Per-read cancel and errors:**
   - `BSTOP <park>` on a reading slot cancels that ReadCtx (ll7 G:13338-13339). `STOP` stays for the solo/finish phase only.
   - Add a tagged per-read failure such as `BRERR <park> <why>`, so one read's error does not raise ERR on another request.
5. **BYIELD / YIELDNO.** Inside the engine, BYIELD is replaced by the scheduler. The server keeps BYIELD only for the 1-read fallback.
   - BDROP stays as it is (G:18609-18627).
6. **Slot choice and admission estimates:**
   - The server must reserve top-row slots for reads: at most 1 per group, and a group with a read decodes at width ≤2. Base this on `_yield_park_pick`.
   - Admission estimates must use the engine's real new tokens after a RAM restore (the blindness from #96).
   - Server-side pieces already exist in Strata-srv-1106: 22f4781f (STRATA_SERVER_READS) and 88b798ac (STRATA_READS_MIN_BUSY).

### F. Open points to check before coding
- Whether the staging pool, identity table and prefetch in `Prefill::Impl` are tied to `m.ss` (C.2). If so, a K/V-streamed slot session breaks bind_session.
- Whether RAM-cache and checkpoint images restore directly into slot sessions (assumed from the same carve, G:16072-16075).
- Whether finish windows on `ver` can run beside reads without graph capture.
- How long a `cudaDeviceSynchronize` stalls beside 4 queued reads.
- Measured ~2026-12-03: decode beside a read is bounded by pipeline stage 0 on GPU0, so 4 reads plus decode share that one stage's time. Total throughput near 100 % is only reachable if stage 0 never idles. That is a modelling claim **[I]**.

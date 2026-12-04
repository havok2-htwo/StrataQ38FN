# L1b: move the slot chain instead of copying it (plus the ~50 ms early-cancel finding)

Status: design only, nothing built and nothing run on a GPU. Written 2026-12-04 ~23:30, revised ~23:50 after a review
(five findings: the pool claim, the overlapping gain sum, the ~50 ms explanation, the EARLY test case, the 23-day
sizing).

Code references point to the production engine source, worktree `/media/raid0/StrataQ38FN/Strata-212q50-l1a` at `ba7a7d32`
(binary `strata-212q50-l1a-ba7a7d32`, `STRATA_PARK_CKPT_CANCEL=1`). Abbreviations: `G` = `src/program/generate.cpp`,
`CC` = `include/strata/core/conversation_cache.hpp`, `CS` = `src/core/conversation_state.cpp`,
`CP` = `src/core/conversation_copy.hpp`, `CA` = `include/strata/core/conversation_alloc.hpp`.

Production data: `Strata/strata-unsloth-ud-iq4_xs.log` from the engine start `2026-12-04 21:26:33` to the last write at
23:13, about **1.77 h, 534 requests**. This is an evening sample. Every per-day number below is that sample scaled up and
can be off by a factor of 2–3. The parser is `/tmp/claude-1000/-media-raid0-StrataQ38FN/df6f912b-85ff-4ff0-b40e-51d7d6e125ed/scratchpad/parse.py`
(scratchpad only). Re-run it on 24 h+ of log before deciding anything on the daily numbers.

---

## 0. Summary

1. **Why a cancel at age ≈ 0 still waits ~50 ms (hypothesis, not yet measured per phase).** The coarse part is
   certain from the code: the checkpoint loop looks at the cancel flag only *before* each checkpoint (CC:215), and all
   four park threads pass that check for the single checkpoint of these short conversations before the serve thread
   sets the flag 0.2–2.5 ms later, so `cut=0/4`. After that, nothing can stop a stage until the first
   `StagedCopy::copy` (CP:317). In between it does, without a cancellation point:
   - (a) the copy of that checkpoint, about 30 MB per stage, into new mmap pages (CC:222);
   - (b) `conversation_snapshot_save` → `conversation_checkpoint_save`, which first resizes, i.e. zero-fills, the new
     ~30 MB `live` running-state vectors (CS:404, `ValueInit=true` CA:126-131);
   - then the munmaps of the zeroed live state and of the checkpoint copy.

   **In-situ calibration, same 0.8–2.3K-token one-checkpoint class since 21:26** (the review's "bimodal complete
   captures" are two different capture kinds):
   - complete `capture=async` captures (the cancellable kind: checkpoint copy + live + K/V, `park_capture_job`):
     n=29, **38–53 ms, p50 ~42 ms**;
   - complete `capture=slot N` captures (n=56, 24–32 ms, p50 ~28 ms) copy **no** checkpoint: the slot's chain and turn
     checkpoints are *moved* into the image (G:17117-17125), the chain copy was paid earlier at the settle;
   - one checkpoint copy alone: the 1-checkpoint settles, 17–20 ms at age 0.2 ms.

   So async − slot ≈ 14 ms ≈ one checkpoint copy, consistent with the settles. The cancelled captures (p50 ~49 ms,
   n=5) cost **as much as a complete async capture**: at age ≈ 0 the cancel buys nothing in this class. Of the ~48 ms,
   ~17 ms is the checkpoint copy (a); the remaining ~25–30 ms is the live-state phase (b) and the munmaps, but how it
   splits between zero-fill, page faults, munmap and possibly waits on other threads is **not attributed**: the
   single-thread CPU microbenchmark (§1.2) gives only ~13 + 2 × 2.5 ms for it, so ~10–15 ms is unexplained.
   The L1b binary adds per-phase timers to find out (§1.3, §2.4.9).

   **The fix is cheap** (one cancel check after the checkpoint loop, a checkpoint copy in 4 MiB pieces that can be
   stopped, and the existing `STRATA_PARK_FREE_DEFER`): **up to ~44 ms** per age ≈ 0 cancel (48 → ~3 ms), to be
   confirmed by the timers. **The gain in production is tiny:** 6 cancels in 1.77 h (≈ 81/day, 5 of them in this
   class), so **≤ 3.6 s/day**. Ship it with L1b, not in a window of its own; the decision on it is taken from the
   per-phase timers (in production or in the short-conversation scenario of §2.7), not from the long-switch block.
2. **Where `settle_wait` comes from.** At the end of each admission into a parking slot, `slot_chain_start` (G:17824)
   deep-copies every complete, non-`slot_turn` checkpoint of the main `checks` on the park threads. The copy cannot be
   cancelled: the cancel pointer is passed only when `apark.slot < 0` (G:17750). The next request's first action,
   `slot_chain_settle` (G:19612 → G:18020-18053), waits for the whole copy.

   When that next request is another conversation, **every checkpoint it copies that is not a prefix of the new prompt
   is erased by the same request a few ms later**: `off_path` (G:20283-20290) and the `checks.clear()` calls
   (G:19989 and elsewhere). The copy only exists so it can be thrown away.

   L1b: under `STRATA_SLOT_CHAIN_MOVE=1`, settle tells the running copy to skip those checkpoints and moves the originals
   into the slot's chain. Checkpoints that are prefixes of the new prompt are still copied. The result has the same
   bytes and the same order. **Expected at ≥ 64K when B shares nothing with A** (the window's case, the best case):
   `settle_wait` 150–250 ms → ≤ 20 ms, so the switch stall and B's TTFT each shrink by ~0.15–0.2 s, which is 17–22 % of
   the 0.93 s left after L1a. **In production** every checkpoint B shares with A (a common system-prompt root, a fork)
   is still copied: settle ≈ N_shared × ~18 ms (stage-parallel), which is where today's 1-checkpoint settles sit.
   A second effect is not yet proven (H2): A's original checkpoints are no longer freed on B's request path, up to
   ~0.08–0.12 s at 12 checkpoints; it shares B's request with a possible cost (fewer pooled buffers, §2.2), so the
   net is unknown until measured. A diagnostic line is part of the patch.
3. **Production size (one non-overlapping sum, from the measured `settle_wait_ms` since 21:26).** 168 settles,
   45 of them ≥ 1 ms, **1.27 s in 1.77 h ≈ 17 s/day: the upper bound** for L1b at today's mix. By what followed
   (§2.1): certainly movable (the next request shares nothing) 19 settles, 0.64 s ≈ **8.7 s/day**; another
   conversation's re-admission (movable unless a root is shared) 7 settles, 0.14 s ≤ 1.8 s/day; the same
   conversation continuing (its chain is its own prefix, nothing to move) 19 settles, 0.49 s, **no gain**. So
   **≈ 9–10.5 s/day** of serve-loop stall (every running stream waits through a settle, A included). B's TTFT gains
   only where B is short: ~16 fresh reads of 170–1,360 tokens, ~18 ms each on 0.5–1.1 s (2–3 %), ≈ 4 s/day; the two
   large movable settles (170 / 157 ms) sat in front of a 141K read of 3.6 s + 62 s, where it does not matter.
   The 23-day figure (1,053 re-admissions ≥ 64K/day × 0.17 s ≈ 3 min/day) is only an **upper bound** that assumes a
   waited, movable settle after every ≥ 64K re-admission; with the mix since 2026-12-03 (161–185/day) the same
   assumption gives ≤ 27–31 s/day, and today only 3 large settles were waited (2 movable). L1b is a per-switch latency
   lever for long conversations, not a daily-total lever at the current load.
4. **The L1a production reading (Fable #23462) cannot be made yet.** The one-token re-admission line appeared 143 times
   (sum 1.9 s ≈ 26 s/day ≈ 0.44 min/day, under the 1.1 min cap). However, 142 of them were < 16K (p50 2 ms, p90 40 ms)
   and only 1 was ≥ 16K (64–128K, 35 ms). The rule needs n ≥ 20 in every class from 16K, so 24 h at least, and probably
   several days for the ≥ 128K class.

---

## 1. Finding: ~50 ms `cancel_wait` at age ≈ 0

### 1.1 Production lines (all 6 cancels since 21:26)

| log line (offset in the slice) | cancel_wait_ms | age_ms | capture_ms | cut | context |
|---|---|---|---|---|---|
| 1536 | 30.6 | 18.1 | 37.4 | 4/4 | 79K, 12 checkpoints |
| 3917 | 49.9 | 0.2 | 47.2 | 0/4 | 901 tok, 1 checkpoint |
| 4137 | 56.6 | 0.3 | 53.3 | 0/4 | 1 checkpoint |
| 7012 | 56.8 | 0.3 | 50.7 | 0/4 | 1 checkpoint |
| 9163 | 47.7 | 0.7 | 45.4 | 0/4 | 1 checkpoint |
| 10771 | 49.0 | 2.5 | 48.2 | 0/4 | 1,704 tok, 1 checkpoint |

All lines show `complete=0 retain=0 ckpt_cancel=1`, and each is followed by `discard_ms=0.00 bytes=0`, because FREE_DEFER
is off and the partial copies were freed on the workers. In every age ≈ 0 case the next request arrived while the
previous one was still finishing (a queued request): `slot 0 takes N tokens` comes right after.

### 1.2 Code path of one park thread (stage k), capture for the cache (`apark.slot < 0`)

1. `park_capture_start` releases the workers (`park_threads.start`, G:17998). `apark.t0` is taken right after
   (G:17999). The worker runs `park_capture_job` (G:17743).
2. `conversation_checkpoints_stage_copy(checks, …, &apark.cancel, &ckpt_cancelled)` (G:17749-17751).
   - The cancel flag is looked at only **before** each checkpoint (CC:215). There is no check inside one.
   - The copy is `part.gdn = state.gdn; part.ple = …` (CC:222): a vector copy-assign of ~30 MB per stage into a fresh
     `STRATA_CONV_MMAP` mapping (CA:105-118). Every 4 KiB page faults.
   - With **one** checkpoint, the check happens once, at t ≈ 0.05 ms. The flag comes at age 0.2–2.5 ms, so the check
     misses it, the loop ends normally and `ckpt_cancelled = false` (hence `cut=0/4`). About 17 ms is spent here.
3. Without a cut, the job calls `conversation_snapshot_save(…, how)` with `how.cancel = &apark.cancel` (G:17781-17788),
   then the staged overload (CS:664). Before its first copy it:
   - computes `conversation_snapshot_capture_bytes` (cheap);
   - builds `captured` and calls `conversation_checkpoint_save(captured.live, ss, g, error, how)` (CS:686).
     That function **resizes** `gdn`, `ple`, `tails`, `dead` and `block_pos` (CS:404-405). `ConversationBytes` uses
     `ConversationAllocator<uint8_t, ValueInit=true>` (CA:126-131, 158), so `resize` value-initializes, i.e. zero-fills
     ~30 MB of fresh mmap pages (~13–15 ms);
   - only then reaches `StagedCopy::copy` (CS:407 → CP:315-317), whose `cancelled()` check returns "cancelled".
4. `captured` is destroyed on return (munmap of the zeroed live state, ~2.5 ms), still inside `capture_ms`.
   `apark.ms[k]` is set (G:17790).
5. `mine` (the checkpoint copy) goes out of scope at the end of the lambda (munmap ~2.5 ms). This is after `ms[k]` and
   before the job returns, so it is in `cancel_wait_ms` but not in `capture_ms`. That matches the observed
   `cancel_wait − capture_ms` = 0.8–6.1 ms.
6. `park_capture_take(!due)` sets the flag and blocks in `park_threads.wait()` (G:18082-18089) until all 4 stages are
   through 2–5.

**CPU microbenchmark** (scratchpad `zf.cpp`, `nice -n 19`, `-O3`, `STRATA_CONV_MMAP=1`, one thread, idle host, 30 MiB):
`resize` (zero-fill) 13.0–13.5 ms, copy-construct 14.4–15.3 ms, reserve+insert 14.4–15.8 ms, munmap 2.5–2.7 ms.

That gives ≈ 15 + 13 + 2.5 + 2.5 ≈ 33 ms on an idle core, against 45–57 ms in production. **The microbenchmark does not
calibrate production** and "the rest is fault contention" is a guess. The in-situ numbers (§0.1) are: one checkpoint
copy ≈ 17–20 ms (1-checkpoint settles; `capture=async` − `capture=slot` ≈ 14 ms), a complete async capture of the same
class p50 ~42 ms, a cancelled one p50 ~49 ms. That leaves ~25–30 ms for phase (b) plus the munmaps, of which the
microbenchmark explains ~18 ms; ~10–15 ms is unattributed (zero-fill under four faulting threads, munmap TLB
shootdowns while the serve loop runs, or something not yet found). F1–F3 remove phases (a) and (b) as a whole, so
they should take the unattributed part with them *if* it lies inside them; the per-phase timers (§1.3) decide that.
The cut=4/4 cancel at age 18 ms is consistent with the checkpoint-copy figure: the second checkpoint was in flight,
and one checkpoint took ≈ 18.5 ms per stage.

The window's CANCEL arm had a p50 of 22 ms (mostly the `cut=4/4` class, one checkpoint in flight) and a p90 of 157 ms.
The tail is `cut=0/4` at age 146–290 ms. Those cancels land in the K/V phase, and the partial K/V image `captured`,
gigabytes in size, is munmapped inside `conversation_snapshot_save` before the join. The 300 ms `cut=4/4` outliers
after a RAM restore are the freeing of the reuse buffer at G:17766, which FREE_DEFER already moves off the path.

**Verdict:** expected behaviour of the current code, not a fault: the cancellation points are coarse (once before
each whole checkpoint, and not at all between the checkpoint loop and the first K/V copy). The *size* of the wait is
only partly explained (above); treat the breakdown as a hypothesis until the timers have run.

### 1.3 Fix (cheap, CPU-side only, exact: a cancelled capture is dropped whole anyway)

| # | change | removes | effect at age ≈ 0 |
|---|---|---|---|
| F1 | in `park_capture_job`, after `stage_copy` returns uncut: if `park_ckpt_cancel && apark.slot < 0 && apark.cancel` → take the `ckpt_cancelled` branch | the live-state phase and its munmap (b) | in situ ~25–30 ms incl. munmaps (microbenchmark ~15–18; the unattributed rest only if it lies in this phase) |
| F2 | `conversation_checkpoint_save` (staged overload): check `how.cancel` before the resizes (CS:404) | the same for a cancel landing between F1 and the resize; generic | µs window |
| F3 | stoppable checkpoint copy: copy each `ConversationBytes` in 4 MiB pieces (`reserve` then `insert`, so capacity equals the copy-construct's and `bytes()` accounting is unchanged) and check the flag between pieces | the in-flight checkpoint (a); also the `cut=4/4` class (window 12–34 ms → ~2 ms) | −15…−17 ms (in situ: one checkpoint copy ≈ 17–20 ms) |
| F4 | set `STRATA_PARK_FREE_DEFER=1` (exists, c8548c2d) and extend it: on cancel, `conversation_snapshot_save` hands the partial `captured` back to the caller so `park_capture_discard` frees it on a park thread | munmap of `mine` and of the partial K/V before the join | −2…−6 ms here; −100…−250 ms for the K/V-phase tail (window p90) |
| F5 (optional) | the staged `checkpoint_save` resizes with default-init, since every byte is overwritten by the copy | 13–15 ms CPU per stage per capture (all captures, not just cancels) | none on the cancel path once F1 is in |

Sketch (F1 + F3):

```diff
--- include/strata/core/conversation_cache.hpp
+// STRATA_PARK_CANCEL_EARLY: copy `src` into `dst` in 4 MiB pieces, looking at `stop` before each; false: stopped
+// (dst holds a prefix; the caller drops it).  reserve(n) + insert gives capacity n, as the copy-construct does.
+inline bool conversation_bytes_copy_stoppable(ConversationBytes& dst, const ConversationBytes& src,
+                                              const std::atomic<bool>* stop) {
+    constexpr size_t kPiece = size_t(4) << 20;
+    dst.clear();
+    dst.reserve(src.size());
+    for (size_t off = 0; off < src.size(); off += kPiece) {
+        if (stop && stop->load(std::memory_order_relaxed)) return false;
+        const size_t m = std::min(kPiece, src.size() - off);
+        dst.insert(dst.end(), src.begin() + (ptrdiff_t) off, src.begin() + (ptrdiff_t) (off + m));
+    }
+    return true;
+}
@@ conversation_checkpoints_stage_copy
-        part.gdn = state.gdn; part.ple = state.ple; part.tails = state.tails; part.dead = state.dead;
+        if (cancel && early) {   // (gdn is ~all of it; the small ones stay plain)
+            if (!conversation_bytes_copy_stoppable(part.gdn, state.gdn, cancel)) { *cancelled = true; return out; }
+        } else part.gdn = state.gdn;
+        part.ple = state.ple; part.tails = state.tails; part.dead = state.dead;
--- src/program/generate.cpp  park_capture_job (G:17749)
                 std::vector<ConvCheckpoint> mine = strata::core::conversation_checkpoints_stage_copy(...);
+                if (!ckpt_cancelled && park_cancel_early && park_ckpt_cancel && apark.slot < 0 &&
+                    apark.cancel.load(std::memory_order_relaxed))
+                    ckpt_cancelled = true;   // cancelled during the last checkpoint: no live-state allocation follows
                 if (ckpt_cancelled) {
```

The window must still be able to tell the "cut inside a checkpoint" case apart, so add `cut_in=` (pieces) to the
`capture stopped` line rather than changing the meaning of `cut=`.

**Per-phase timers (always on in the L1b binary, logging only).** Per stage k, `park_capture_job` records
`stage_copy_ms` (the checkpoint loop), `live_resize_ms` (the resizes in `conversation_checkpoint_save`), `kv_ms` (live
and K/V copies), `free_ms` (munmaps of `captured` and `mine` before the job returns) and `cancel_seen_ms` (job start →
the first point that saw the flag). They are appended, as the max and the per-stage list, to **both** the `capture
stopped` line and the completed-capture `parked … capture=async` line, so the 42 ms complete and the 49 ms cancelled
captures can be split phase by phase in production, with and without EARLY.

**Gain in production terms.** 5 of the 6 cancels since 21:26 are age ≈ 0 one-checkpoint cancels (~48 → ~3 ms) and one
is cut=4/4 (30 → ~3 ms). That is ≈ 81 cancels/day × **up to ~44 ms** ≈ **≤ 3.6 s/day**, paid by the next request's TTFT
and by every running slot (nothing pumps while `park_capture_take` waits). The 23-day line (~20 ms × ~1,500 ≈ 30 s/day)
is an **upper bound** that assumes one cancel per re-admission; today there were 6 cancels against 143 one-token
re-admissions (~4 %), so it does not describe the current mix. Not worth a GPU window of its own. Put it into the L1b
binary as a separate switch (`STRATA_PARK_CANCEL_EARLY=1`, F1–F3) plus `STRATA_PARK_FREE_DEFER=1` (F4). The long-switch
block of the window cannot test the age ≈ 0 one-checkpoint class (its 109 CANCEL-arm cancels are cut=4/4 at age
1.7–38 ms or cut=0/4 in the K/V phase at age 146–1,094 ms, none short at age ≈ 0), so the window gets a
short-conversation scenario for it (§2.7), and production with the per-phase timers is the second source.

---

## 2. L1b design

### 2.1 Where `settle_wait` comes from (exact path)

1. **A switch at ≥ 64K, as in the window and in production.** A streams solo, B arrives, and A's background park
   capture is cancelled (L1a). A is re-admitted into slot b with a one-token request (`slot 0 takes 79091 tokens …`,
   `prompt 79091 tokens = 79090 reused + 1 read`).
2. At the end of that request, `park_capture_start` (G:17877) sees `main_slot >= 0` (the slot parks this conversation)
   and calls **`slot_chain_start`** (G:17824-17875):
   - It estimates the bytes of every checkpoint with `stage_parts.size() == stages && !slot_turn` and checks them
     against the cache budget and the RAM floor (G:17837-17844).
   - It starts `park_capture_job` on the 4 park threads with `apark.slot = main_slot` (G:17852, 17870). The job takes
     the `apark.slot >= 0` branch: it only runs `conversation_checkpoints_stage_copy(checks, n_st, k,
     without_slot_turn=true, cancel = nullptr …)` (G:17749-17751 and 17762-17767). **The cancel pointer is null for a
     slot chain**, so the copy cannot be stopped.
   - In production that is ~18 ms per checkpoint per stage, ×12 checkpoints ≈ 0.2 s.
3. The next request (B) starts, and before anything reads the slots or the cache the serve loop calls
   **`slot_chain_settle()`** (G:19610-19616 → G:18020-18053):
   - `park_threads.wait()` blocks until all 4 stage copies are done (G:18023).
   - That wait is logged as `slot chain: settle_wait_ms=… age_ms=… slot=…` (G:18026). One line is written per settled
     chain capture, including 0.00 ms. `age_ms` is the settle time minus `apark.t0`.
   - If `b == main_slot && complete && same && bs[b].parks`, the per-stage copies are merged back into whole
     checkpoints (`conversation_checkpoints_merge`) and appended to `bs[b].chain` (G:18033-18040).
4. **The fallback that is not logged:** if the chain copy could not start (RAM gate refused, `apark.pending`, or no
   park capture), settle copies the chain **synchronously on the serve thread**, all stages serially
   (`sl.chain.push_back(c)`, G:18044-18052). It writes no log line, so its cost is invisible today. L1b logs it
   (`sync_copy_ms=`) and applies the same move rule there.
5. B's request then decides its source and, unconditionally, erases every checkpoint that is not on B's path:
   - `off_path(c) = c.ids.size() > resume || !starts_with(c.ids, c.imgs)` (G:20283-20290). With `STRATA_CKPT_POOL`,
     `ckpt_pool.erase_if` hands them to the pool, which keeps at most `cap = 4` (CKPT_POOL_READY=4, G:2595-2601). The
     rest are destroyed on the serve thread (munmap).
   - `checks.clear()` when B comes from a slot (G:19989), a restore or a borrow (the `incoming` paths, G:20157-20252),
     or a cvec change.

   So for B, A's chain checkpoints that are not prefixes of B's prompt are dead within milliseconds of the settle that
   waited for their copy.

   Fable #23005 made the same observation for the yield case: "Ein anderes Gespräch als nächster Request verliert
   nichts: Dort wird `checks` ohnehin geleert" (another conversation as the next request loses nothing, because `checks`
   is emptied there anyway).

Production `settle_wait_ms` since 21:26 (168 lines):

| class | n | sum | values | what was settled |
|---|---|---|---|---|
| < 1 ms | 123 | ~0 | 0.00 | copy finished before the next request |
| 13–30 ms | 42 | 0.79 s | p50 ~18 ms, age 0.2–5.4 ms | 1-checkpoint chains (short conversations, ~119 MB = ~30 MB/stage) |
| 150–170 ms | 3 | 0.48 s | 169.6 / 157.3 / 149.8 ms, age 37–87 ms | 11–12-checkpoint chains, 79K and 141K |
| **all** | **168** | **1.27 s** | p50 0.0, p90 20.0, max 169.6 | ≈ **17 s/day** (scaled from 1.77 h) |

What followed the 45 non-zero settles (non-overlapping; "same conversation" is inferred from the token counts: the next
request reuses ≥ the previous one's prompt minus 8 tokens):

| next request | n | sum | movable under L1b |
|---|---|---|---|
| a fresh read (`0 reused`: nothing of `checks` is a prefix), incl. the 169.6 ms settle before the 141K read | 18 | 483 ms | all |
| a partial reuse by another conversation: the 141K read going on from 6,144 tokens (A's 79K chain is not a prefix), the 157.3 ms settle | 1 | 157 ms | all |
| another conversation's re-admission (`N−1 reused + 1`, smaller N) | 7 | 136 ms | unless a root is shared (then ~18 ms each stays) |
| the same conversation continuing (re-admission, incl. the 141K one after the 149.8 ms settle, or a rewind inside it) | 19 | 491 ms | none: the chain is its own prefix |
| **all** | **45** | **1,267 ms** | **640–776 ms** |

Window (CANCEL arm, 2026-12-03): settle at age ≈ 0.2 ms was 84–255 ms; Fable #23196 puts it at 204 ms of the 0.93 s
left at 128K.

### 2.2 What "move instead of copy" means concretely

**Ownership today.**
- `checks` (the main session's checkpoint list, whole `ConvCheckpoint`s with `stage_parts`) is owned by the serve
  loop. The park threads only *read* it while the chain copy runs. Nothing writes it between `slot_chain_start` and
  the settle (G:17725-17727, "nothing writes it while the capture runs").
- `bs[b].chain` (G:15936-15941) owns **copies** of the chain. The slot's image takes them along when the slot is
  overwritten or flushed, so they go to the RAM conversation cache and from there possibly to the SSD tier as one of
  the image's `checkpoints`.
- The originals stay in `checks` until B's `off_path` / `clear()` drops them: into `ckpt_pool` (≤ 4) or freed.

**With L1b** (`STRATA_SLOT_CHAIN_MOVE=1`), at the settle of a **prompt request**:

- **Movable set** M = { i : `checks[i]` is chain-eligible (complete stage parts, `!slot_turn`) **and**
  `!starts_with(checks[i].ids, checks[i].imgs)` for the incoming prompt }.
  - `starts_with` is the same predicate `off_path` uses (G:19482-19488): it is false for `L < 1` and for `L > n − 1`.
    So every checkpoint in M is one that B's own `off_path` would erase at G:20286.
  - Checkpoints in M are "dead to B" in every branch: the slot source, the restore and the borrow clear `checks`, and
    the from-live and checkpoint-resume branches erase off-path ones.
- **Preconditions** (all checked on the serve thread at settle; otherwise behave exactly as today):
  `apark.pending && apark.slot == main_slot`, `bs[b].parks`, `live_ok && same` (G:18034),
  `o.prompt_cache > 0 && want_cvec == cvec_cached`, `!nan_flush`, `req_pin == 0` or the pin is in no movable
  checkpoint, and the call site is the prompt path (G:19612, the only caller of `slot_chain_settle`). SAVE, RESTORE and
  other commands never move.
- **Handshake with the running copy:**
  1. The serve thread fills `apark.movable[i]` (sized in `slot_chain_start` before the workers start, never
     reallocated).
  2. It sets `apark.chain_skip.store(true, release)`.
  3. Each worker, before each checkpoint and between the 4 MiB pieces of F3, does `chain_skip.load(acquire)`. For a
     checkpoint in M it skips it (an in-flight one is abandoned and its partial piece dropped). For one not in M it
     copies it, recording the source index `i` per part in `apark.src[k]`.
  4. The serve thread then calls `park_threads.wait()`. The wait now covers only the abandoned piece (≤ 4 MiB,
     ~2 ms) plus the copies of non-movable checkpoints that had not started yet. In practice that is at most a shared
     root, which is first in `checks` order and usually already copied.
- **Assembly** (serve thread, after the join; nothing else touches `checks` there). For each chain-eligible i in
  `checks` order:
  - a part with source `i` exists in every stage → merge those copies into a whole checkpoint (as today);
  - else, if i ∈ M → `sl.chain.push_back(std::move(checks[i]))` and mark i as moved;
  - else (a non-movable one with a missing part: a worker threw or bad_alloc) → copy it synchronously as the fallback
    and log it.

  Then erase the moved entries from `checks`, keeping order. **An emptied shell must not stay**: its `ids` would be
  empty (Fable #23005 condition 1). Copies of movable checkpoints that were already made before the flag are used as
  copies. Their originals stay in `checks` and are dropped by `off_path` as today.
- **Result:** `bs[b].chain` has the same checkpoints in the same order with the same bytes. Every field moves with the
  object: `ids`, `imgs`, `gdn`, `ple`, `tails`, `dead`, `block_pos`, `used`, `pinned`, `slot_turn`, `plan`, `dev_tag`
  and `stage_parts`. The copy path also copies `plan` and `dev_tag` for stage 0 (CC:222-227) and the merge rebuilds the
  same whole checkpoint, so both paths give the same object. `checks` loses exactly the entries B was about to erase.

**What if the moved-from conversation (A) comes back?** A's chain now lives only in slot b (and later in its image),
which is exactly where today's copy lived. Concretely:
- **A's next turn while slot b is idle and cached:** the slot is the source (`scan_slot`). With
  `STRATA_SLOT_CHAIN_REUSE=1` the chain is a source too (G:703-716), and the main session gets *copies* of the chain
  checkpoint it continues from. Same as today.
- **Slot b overwritten, so A's image is in the RAM cache:** the restore *moves* the image's checkpoints back into
  `checks` (G:20246-20252). Same as today.
- **The image evicted to the SSD tier:** the tier writes the image with its checkpoints. The bytes are identical, so
  the tier content is identical.
- **A sibling or fork of A arriving while A still runs in slot b:** today it could only use main `checks` entries that
  are prefixes of *its* prompt, and B's `off_path` had already erased A's non-prefix ones. No change.
- **The one real difference:** a request between the settle and B's `off_path` that *errors out* (the engine stops on
  ERR, so this only matters for graceful rejections, if any exist after G:19612). Main `checks` then lacks A's moved
  checkpoints, and a later request that diverges inside A's prompt would read from slot b, the cache or token 0
  instead of a main checkpoint. Tokens are unaffected; it is a performance fallback only. To review: list every
  `continue` / early return between G:19612 and G:20290.

**Interactions:**

| component | effect |
|---|---|
| RAM conversation cache | Peak RAM falls by one chain (up to ~1.4 GB at 12 checkpoints): today the copy and the original coexist until `off_path`. `slot_chain_start`'s RAM gate (G:17837-17844) stays for the copy path. A move needs no new RAM, so it may also run where the gate refused (the sync fallback). |
| SSD tier | Same bytes, so the same files. But a new binary and a new `STRATA_*` variable change the tier fingerprint, so the tier starts cold (tier-fingerprint hazard). Set every new switch before the deploy, as for L1a; free disk space first. |
| park slots (`STRATA_SLOT_PARK`) | `bs[b].chain` is filled at the same point (settle), so `slot_park_flush` and the overwrite park see the same chain. `slot_park_discard` and the #879 flush clear it as today (moved checkpoints predate the flush and are poisoned alike). |
| `STRATA_SLOT_CKPT_MOVE` / `STRATA_GIVEBACK_CHECKS` | They move a slot's *own* turn checkpoint (`sl.checks`); the chain holds `!slot_turn` ones only (`without_slot_turn=true`). Disjoint. The lent-slot search (G:19634-19646) reads `bs[*].checks`, not chains. |
| `ckpt_pool` (CKPT_POOL=1, READY=4 → cap 4) | **There is no background refill in production:** `pool_topup` returns at once on a layer split (G:13580, `!stages.empty()`), so only the cap `max(2, READY) = 4` (G:642) applies and the pool is fed only by dropped checkpoints (`off_path`'s `erase_if` G:20287, the slot-park drops G:17121/19586/20981/24217, eviction G:14114). Today `off_path` gives up to `cap − held` of A's originals to it; with L1b those go to the slot chain instead. **What that costs on the split:** B's own periodic checkpoints never use the pool (each stage's part is a fresh `ConvCheckpoint part` saved in the stage callback, G:14303, and `checkpoint_at` with parts skips `take()`, G:13967), so B's checkpoint saves are unchanged. The split's only pool consumer is the slot copy of a batch admission's best checkpoint when it is not moved (G:24329, SLOT_CKPT_MOVE=1 moves the request's own turn checkpoint; shared roots and lent ones are copied); with an empty pool that copy faults fresh pages (≤ ~4 × 30 MB, the 1-checkpoint settle figure ~18 ms) instead of reusing pages. Possible, small, on a later request than B's read; made a **gating guard** in §2.7 together with `pool_held=` in the H2 line. |
| MTP draft state | Unaffected: checkpoints hold no draft K/V, and slot images are `draftless` (G:586-598). |
| PLE history (`--ple-io ram`) | The `ple` bytes are a member of the checkpoint and move with it. `ple_prev` is re-derived from `ids` at restore (CS:458-459). |
| CKPT_ASYNC host copies | `slot_chain_start` already joined them (G:17847). A vector move keeps the buffer address, so later address-keyed joins (`conversation_checkpoint_join(c.gdn.data())`) still match. |
| `parked_prefix_tokens(…, checks, …)` (G:19906-19908) | Only with `--conversation-cache-park-gain > 0`, which production does not set. If it is ever set, compute it before the move or exclude the move. |

### 2.3 Hypothesis H2: frees on B's path (check before counting it)

At `off_path` the pool takes `cap − held` checkpoints (cap 4; how full it is at that point is unknown: there is no
background top-up on the split, §2.2, and its only split consumer is G:24329). Every other dropped original
(~119 MB, 4 × ~30 MB mmaps) is destroyed **on the serve thread** at about 2.5 ms per 30 MB, so ≈ 10 ms per checkpoint.
At 12 checkpoints that is **up to ≈ 80–120 ms on B's request path**, part of the "rest ≈ 0.17 s" in #23196. With L1b
those checkpoints are moved, not freed. This is computed, not measured, and the same request may lose pooled buffers
(§2.2), so the net is unknown. The patch adds a line
`strata serve: checkpoints dropped n=%zu pooled=%zu pool_held=%zu->%zu ms=%.2f` around G:20286-20290 (`pool_held`
before and after `off_path`; always on, logging only) so the window and production can show both effects.

### 2.4 Minimal patch plan

1. `G` near G:653: `slot_chain_move_env()` for `STRATA_SLOT_CHAIN_MOVE=1` (read once, default off). Also
   `park_cancel_early_env()` for F1–F3 (`STRATA_PARK_CANCEL_EARLY=1`).
2. `apark`: `std::atomic<bool> chain_skip`, `std::vector<char> movable`, `std::vector<std::vector<uint32_t>> src`, all
   reset in `slot_chain_start` and `park_capture_start` before `park_threads.start`, as the other fields are.
3. `CC` `conversation_checkpoints_stage_copy`: optional `skip` (atomic) + `mask` + `src_idx` out-parameter. A skipped
   or abandoned checkpoint adds nothing. The 4 MiB piece copy is shared with F3. CPU unit tests go in
   `src/core/conversation_cache_test.cpp` next to the existing cancel tests (line 661ff):
   - mask on / off: the copied parts equal the plain copy;
   - the indices map correctly;
   - an abandoned piece is not returned;
   - `bytes()` (capacity) equals the copy-construct's.
4. `G` `slot_chain_settle` takes `const std::function<bool(const ConvCheckpoint&)>* on_path` (nullptr = today). The call
   site G:19612 passes `starts_with` when the preconditions in 2.2 hold. Assembly as in 2.2. The log line becomes
   `slot chain: settle_wait_ms=%.2f age_ms=%.1f slot=%d moved=%zu copied=%zu sync=%zu`.
5. The sync fallback (G:18044-18052) applies the same move rule under the switch, and logs
   `slot chain: sync_copy_ms=%.2f moved=%zu copied=%zu` (always on).
6. Diagnostic line for H2 at G:20286-20290 (always on).
7. F1–F3 in `park_capture_job` / `stage_copy` / `checkpoint_save` under `STRATA_PARK_CANCEL_EARLY`. F4 means
   `STRATA_PARK_FREE_DEFER=1` plus the hand-back of the partial `captured`.
8. Debug: `STRATA_SLOT_CHAIN_MOVE_VERIFY=1`. In MOVE mode, before moving, it also makes the old full copy
   synchronously and compares it field by field and byte by byte with the assembled chain (all stages). On a mismatch
   it prints `ERR`. It is for identity runs only, never timed.

9. Per-phase timers for park captures (§1.3: `stage_copy_ms live_resize_ms kv_ms free_ms cancel_seen_ms`, max and
   per stage) on the `capture stopped` and the `parked … capture=async` lines (always on, logging only).
10. The slot copy at G:24329 logs `pool_hit=0|1` on its existing timing line (or a counter in the request summary), so a
   pool miss is visible.

Estimated size: ~170 lines in `G`, ~40 in `CC`, ~60 lines of tests. No CUDA changes.

**Diff sketch (settle):**

```diff
-        auto slot_chain_settle = [&]() {
+        auto slot_chain_settle = [&](const std::function<bool(const ConvCheckpoint&)>* on_path) {
             if (apark.pending && apark.slot >= 0) {
                 const auto tw = Clock::now();
+                const int b0 = apark.slot;
+                const bool move = on_path && slot_chain_move_env() && b0 == main_slot && bs[(size_t) b0].parks &&
+                                  live_ok && apark.live == live && apark.live_imgs == live_imgs && apark.cvec == cvec_cached;
+                if (move) {
+                    for (size_t i = 0; i < checks.size(); ++i)
+                        apark.movable[i] = chain_eligible(checks[i]) && !(*on_path)(checks[i]);
+                    apark.chain_skip.store(true, std::memory_order_release);
+                }
                 park_threads.wait();
                 apark.pending = false;
 ...
-                if (b == main_slot && complete && same && bs[(size_t) b].parks) {
-                    ... merge copies, push_back all
+                if (b == main_slot && complete && same && bs[(size_t) b].parks) {
+                    std::vector<char> moved(checks.size(), 0);
+                    // per eligible i in checks order: copied in every stage -> merged copy; i in M -> move; else sync copy
+                    ...
+                    erase_flagged(checks, moved);   // no empty shells left behind
+                    main_chain = true;
                 }
```

### 2.5 Risks

1. **Correctness of the move set.** It is only safe if every checkpoint in M really is dropped by the same request. The
   same `starts_with` lambda as `off_path` is used, and the preconditions exclude cvec changes and non-prompt paths.
   Review every path between G:19612 and G:20290 for early exits (the ERR exits stop the engine).
   `STRATA_SLOT_CHAIN_MOVE_VERIFY` and the identity runs cover the rest.
2. **Concurrency.** The workers must not read `movable` before the flag (acquire/release), and the serve thread moves
   only after `park_threads.wait()`. `movable` is never resized while the workers run.
3. **Pool starvation:** the moved originals no longer reach `ckpt_pool`, and nothing tops it up on the split
   (G:13580). B's own checkpoint saves are unaffected (split parts never come from the pool, G:14303/13967); a later
   non-moved slot copy (G:24329) may fault fresh pages instead. Gated in §2.7 (B `prompt_ms` − `settle_wait` and the
   `pool_hit` counter). Remedies if the guard fails: a split-aware top-up (allocate checkpoints with `stage_parts`
   already sized, on a park thread after the settle), or move only `|M| − (cap − held)` and let the rest go to the pool
   as today.
4. **Image composition.** The chain order and `stage_parts` must match the merge's output exactly. The VERIFY switch
   compares whole objects.
5. **Tier and fingerprint:** a cold tier on deploy. Make sure the disk is free first (#23187 lesson).
6. **The gain depends on the mix.** At today's load it is seconds per day (section 3). The decision should rest on the
   per-switch latency at ≥ 64K.
7. **F3 changes the copy primitive for every cache capture** (when `early` is on). It has the same bytes, but a
   different allocation pattern: `reserve` then `insert`, with the same capacity. The unit test pins `bytes()`
   equality.

### 2.6 Identity test plan (as in the L1a window, plus state bytes)

- **CPU only, no GPU, before any window:** the unit tests in 2.4.3, plus a synthetic `checks` chain (12 checkpoints,
  random bytes, 3 stages). The move assembly and the copy assembly must give `==` objects. A prefix mask (root +
  periodic) must give copies for the prefixes and moves for the rest, and `checks` must keep exactly the prefixes.
- **GPU window, token identity** (same harness as L1a, `l1a_switch_bench.py` + `perf3_bench` ident/conc):
  - `ident` 8/8 short plus 2 long at once, and 8/8 at c=1;
  - `conc` 54/54;
  - all A and B replies of the switch block sha256-identical to BASE (80/80 + 80/80 as in L1a);
  - continuation of the switched chain 8/8 and fork follow-ups 8/8. These are "A comes back": the continuation must
    resume from slot b and its chain.
- **GPU window, state-byte identity** (an untimed `VERIFY` arm, about 15 min):
  - `STRATA_SLOT_CHAIN_MOVE=1 STRATA_SLOT_CHAIN_MOVE_VERIFY=1 STRATA_SLOT_PARK_VERIFY=1`. Run the 64K and 128K switch
    sizes with 5 reps each. Any byte mismatch between the moved chain and the reference copy, or between the slot image
    and its plain re-capture, is `ERR` and fails the window.
  - Add `STRATA_SLOT_PARK_TEST_RESTORE=1` for 3 reps: the idle slot is never continued from itself, so A's next turn
    comes back through image → RAM cache → restore. That exercises the moved chain after the round trip through the
    cache.
- **Edge cases** (`--b-shared` option to add to `l1a_switch_bench.py`, whose `msg_b` today is a fresh
  `[run_id/b…]` user message that shares nothing with A, l1a_switch_bench.py:246; reported as a secondary result,
  §2.7):
  - B shares A's first 2K tokens, so A's root checkpoint is a prefix of B. That checkpoint must be copied (`copied=1`),
    the rest moved, and B must resume from the root.
  - B is a fork of A at 16K (shares two periodic checkpoints): two copies, the rest moved.

  In both cases the tokens must be identical to BASE.

### 2.7 Pre-registered measurement plan (GPU window)

- **Binary:** the L1b build (L1a + this patch). **Config:** production (split 12,25,37, 12 slots,
  `STRATA_PARK_CKPT_CANCEL=1`). Test server `127.0.0.1:8091` only, a fresh empty tier directory per arm, never across
  23:00 (the night power cap), and the usual window-start process rules.
- **Arms**, in this order:

  | arm | switches |
  |---|---|
  | BASE | all new switches off (= production behaviour) |
  | MOVE | `STRATA_SLOT_CHAIN_MOVE=1` |
  | MOVE+EARLY | MOVE plus `STRATA_PARK_CANCEL_EARLY=1 STRATA_PARK_FREE_DEFER=1` |
  | BASE2 | as BASE |
  | (VERIFY, untimed) | 2.6 |

- **Scenarios per arm:** `ident`, `switch` (sizes 32K/64K/128K/160K, 2 conversations, 20 reps, `b_after` as in L1a,
  pause continuation at 64K/128K), `conc`, `mt` 16×3. These are the L1a scenarios, so the numbers are comparable.
  New in L1b:
  - `switch --b-shared` at 64K/128K (B shares A's first 2K tokens, so A's root is copied; 10 reps each);
  - `short-switch`: a ~1–2K-token conversation with one checkpoint, B (~100 tokens) sent so that it arrives while A is
    in its last decode step (A with `max_tokens` small, B timed off A's stream, e.g. after the (n−1)-th token), 30
    reps. This reproduces the production cancel class (age ≈ 0, cut=0/4, one checkpoint) the long switches never hit.
- **Primary (decision), pooled ≥ 64K and per size:**
  - **Path proof:** in ≥ 19 of 20 switches per size, the MOVE settle line shows `moved ≥ 1`. Otherwise INCONCLUSIVE.
  - **settle_wait p50** ≤ 25 ms at each of 64K/128K/160K in MOVE (BASE ~150–250 ms).
  - **A stall p50** (the `l1a_stall.py` definition: the sum of A's gaps > 50 ms between B's send and B's first text) at
    least 0.10 s lower than *both* BASE and BASE2, and p90 not higher than either.
  - **B TTFT p50:** the same criterion.

  No-overlap per size is reported but not required, because the expected effect (~0.15–0.2 s) is close to BASE's
  128K spread (0.29 s in L1a). This is the best case (B shares nothing, M = the whole chain); the production
  expectation is settle ≈ N_shared × ~18 ms.
- **Guards:**
  - `mt` wall / agg tok/s / follow-up TTFT p50 inside the range of BASE, BASE2 and the L1a CANCEL value. For the
    follow-up TTFT, report the drift but do not let it decide, as in #23200.
  - `conc` agg@12 ≥ 0.98× BASE and TTFT p95@12 ≤ 1.02× BASE.
  - Test-server RSS peak ≤ BASE + 2 GB (expected: lower).
  - Identity 100 %.
  - **B read cost (gating):** B `prompt_ms` minus `settle_wait_ms` per size, p50 in MOVE not more than **20 ms** above
    the higher of BASE and BASE2 at each of 64K/128K/160K (≈ one checkpoint copy; B's read at 64K+ is ~0.3–0.5 s for
    the ~100-token B). A failure makes MOVE FAIL regardless of the settle gain; the remedies are in §2.5.3. Also report
    the H2 line (`ms`, `pool_held` before→after) and `pool_hit` per arm.
- **Secondary (EARLY), pre-registered:**
  - `short-switch` block, age ≤ 5 ms cut=0/4 class: `cancel_wait` p50 ≤ 8 ms in MOVE+EARLY (BASE/MOVE expected
    ~45–55 ms, the production class), with n ≥ 15 such cancels per arm, else INCONCLUSIVE for EARLY. The per-phase
    timers must show `live_resize_ms` = 0 and `stage_copy_ms` ≤ 3 ms on those lines.
  - switch block, cut=4/4 class: `cancel_wait` p50 ≤ 5 ms against BASE's ~13–30 ms (secondary check of F3).
  - pause-continuation rows: `cancel_wait` not higher than in MOVE.
  - If the window's short-switch block cannot produce the class (B arrives too late or too early), EARLY is decided
    from production instead: the per-phase timers on ≥ 20 age ≈ 0 cancels after deploy, stated as such.
  The decision on EARLY is made on `cancel_wait` only; its stall effect is below resolution.
- **Secondary result (reported, not gating):** the `--b-shared` rows: settle_wait p50 should be ≈ (1 shared root) ×
  ~18 ms, `copied=1`, and A stall / B TTFT reported per size next to the unshared rows. This is the number closest to
  production, where roots are shared.
- **Diagnostic:** the H2 line in BASE versus MOVE (B's path frees at 12 checkpoints, `pool_held` before→after).
- **Expected time:** like the L1a window, about 30 min per arm. Four arms plus VERIFY ≈ 2.5 h.

### 2.8 Production metric after a deploy

- **Daily sum and p50/p90 of `settle_wait_ms`**, split by checkpoint count (1, 2–7, 8–12) and by `moved>0` or `=0`.
  - Today: 17 s/day; the large class is 150–170 ms.
  - Expected: the large class with `moved>0` p50 ≤ 25 ms, and the sum down by ≥ 50 % (only half of today's sum is
    certainly movable; the re-admission class depends on shared roots).
- **`sync_copy_ms` lines:** today unknown; they should be rare.
- **The H2 line:** a sum of `ms` per day, before and after, and `pool_held` before→after; `pool_hit` of the slot copies.
- **Per-phase capture timers:** p50 per phase for cancelled and complete `capture=async` lines (EARLY's evidence).
- **B-side latency:** `prompt_ms` of the request that follows a settle with `moved>0`, by prompt size. The one-token
  re-admission line does **not** contain the settle. The settle sits in the *next* request's `prompt_ms`.
- Keep reading Fable #23462's L1a metric (the one-token re-admission `prompt_ms` by class) in parallel. L1b must not
  move it.

---

## 3. Expected gain in production terms

All "now" numbers come from the 1.77 h evening sample since 21:26 and are scaled to a day; re-run `parse.py` on ≥ 24 h
before the go/no-go. Rows are **non-overlapping** (each settle or cancel is counted once).

| lever | per event | events in the sample | per day now | 23-day mix (**upper bound**) |
|---|---|---|---|---|
| EARLY (F1–F4) | up to −44 ms per age ≈ 0 cancel (48 → ~3 ms, to be confirmed by the timers) | 6 cancels → ≈ 81/day | ≤ 3.6 s | ≤ 30 s (assumes one cancel per re-admission; today 6 per 143 = 4 %) |
| L1b, next request shares nothing (fresh read, or another conversation's partial reuse; incl. the 169.6 and 157.3 ms settles) | ≈ the whole settle (−17…−170 ms) | 19 settles, 0.64 s | ≈ 8.7 s | — |
| L1b, another conversation's re-admission | ≈ the whole settle unless a root is shared (then ~18 ms stays) | 7 settles, 0.14 s | ≤ 1.8 s | — |
| L1b, same conversation continues | 0 (chain is its prefix) | 19 settles, 0.49 s | 0 | — |
| **L1b total (= sum of the three rows above)** | | 45 settles, 1.27 s | **≈ 9–10.5 s (upper bound 17 s = every settle)** | ≈ 1,053 ≥ 64K re-admissions/day × 0.17 s ≈ **3 min**, only if each is followed by a waited, movable settle; at the mix since 2026-12-03 (161–185/day) the same assumption gives ≤ 27–31 s |
| H2 (if confirmed) | up to −0.08…−0.12 s on B's path at 12 checkpoints, minus any pool-miss cost | not measured | unknown, ≤ ~5 s | — |

**Who gains.** A settle blocks the serve loop, so the L1b row is stall of every running stream (A included), counted
once. B's TTFT gains the same milliseconds only where B is short enough for them to matter: in the sample ~16 fresh
reads of 170–1,360 tokens (prompt 0.5–1.1 s) gained ~18 ms each (2–3 %), ≈ 4 s/day; the two large movable settles sat
in front of a 141K read (3.6 s first part, 62 s total), where 0.17 s is noise.

**Reading.** At the current load L1b plus EARLY are worth **≈ 13–14 s/day** of serve-loop stall (upper bound ≈ 21 s),
i.e. ~0.2 min/day; the evening sample may understate that, but not by the 23-day factor. The case for L1b is the
per-switch number at ≥ 64K when B shares nothing with A: after L1a a 128K switch still stalls ~0.93 s, and L1b takes
~0.15–0.2 s of it (~17–22 %), H2 possibly ~0.1 s more (net of the pool effect, unmeasured). With a shared root the
per-switch gain shrinks by ~18 ms per shared checkpoint. It is exact, CPU-side only, and saves up to ~1.4 GB of
transient RAM per switch.

The L1a production reading itself (Fable #23462) needs **≥ 24 h** and n ≥ 20 per class from 16K. It cannot be judged
from the 1.77 h sample, where 142 of the 143 re-admissions were < 16K.

---

## Nachtrag: Review Gemini-Neon (#23478, 2026-12-04) — bei der Umsetzung mitnehmen

Entscheidung (#23475/#23478): L1b + EARLY werden geparkt und mit dem nächsten Binary-Wechsel gebündelt (ein kalter Tier-Start). Es gibt kein eigenes Fenster.

1. **`slot_park_flush` → `park_current`-Fallback (G:19613, G:19927/19965):** Schlägt `slot_park_put` nach `sl.chain.clear()` (G:17128) fehl, fehlen dem Fallback die bereits verschobenen Checkpoints.
   - Auslöser: `!make_room` :17148, RAM-Floor :17167, `!stored` :17176, `bad_alloc` :17184.
   - Folge: nur Performance, falsche Tokens entstehen nicht. In §2.5 notieren.
2. **Vision (#2228, G:19721–19749):** Hat ein Checkpoint dasselbe Token-Präfix, aber ein geändertes Bild-Embedding, würde er vor G:19739 verschoben und nicht mehr gemeldet. Fix: Move nur bei `req_imgs.empty()`.
3. **Falscher Fehlalarm in `STRATA_SLOT_CHAIN_MOVE_VERIFY`:**
   - Auf dem Split stehen `used`, `imgs`, `pinned` und `slot_turn` nur auf dem äußeren `ConvCheckpoint` (G:13970, 14072), nicht auf `stage_parts[k]` (G:14304–14319).
   - `stage_copy` (CC:221) überträgt sie dagegen auf jeden Part. `conversation_checkpoint_same` (CC:272–279) vergleicht rekursiv und meldet deshalb fälschlich ERR.
   - Fix: beim Move auf `stage_parts` spiegeln oder vor dem Vergleich angleichen.
4. **Exception-Safety im Sync-Fallback (G:18044–18053):**
   - Problem: Wirft `bad_alloc` nach bereits erfolgten Moves, löscht `catch { sl.chain.clear(); }` die verschobenen Checkpoints, und in `checks` bleiben leere Hüllen zurück.
   - Fix: Kopien zuerst in einen Zwischenvektor anlegen und erst nach Erfolg no-throw zusammensetzen und aus `checks` entfernen.
5. **F3:** `stop` einmal vor `dst.reserve(src.size())` prüfen. Das spart bei schon gesetztem Flag ein unnötiges mmap/munmap (CA:125, lazy mmap).

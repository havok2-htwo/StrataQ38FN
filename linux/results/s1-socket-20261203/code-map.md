# S1 code map: a warm short chat turn in the p1pace engine (BGEN -> first token -> slot free)

Engine source: `Strata-212q50-p1pace` HEAD 0783b1fc (prod binary strata-212q50-p1pace-43299e95 since 2026-12-03 04:00).
Prod config: `linux/configs/T16-212q-v31-prod262r-vision-cpu-perf3.json` (12 slots, split 12,25,37, `--kv-resident 28672`,
`--prompt-cache 12 --prompt-cache-every 8192`, no `--short-read` so the default 64 applies (generate.cpp:1277),
`STRATA_SLOT_COPY_DIRECT=1 STRATA_SLOT_COPY_BATCHSYNC=1 STRATA_CKPT_POOL=1 STRATA_CKPT_THREADS=1 STRATA_SLOT_CKPT_MOVE=1
STRATA_SLOT_PARK=1 STRATA_PARK_CAPTURE=1 STRATA_SLOT_CHAIN_REUSE=1 STRATA_GIVEBACK_CHECKS=1 STRATA_KV_PREFETCH=1
STRATA_PIPE_OVERLAP_MIN=8192 STRATA_SPEC_LANES=4`; `STRATA_CKPT_ASYNC` unset; no `--batch-mtp`).

Abbreviations: G = src/program/generate.cpp, CS = src/core/conversation_state.cpp, SN = src/core/conversation_snapshot.cpp,
CC = src/core/conversation_copy.hpp, P = src/prefill/prefill.cpp, KS = src/kernels/cuda/kv_stream.cu,
RY = include/strata/program/read_yield.hpp. Tags: [M] measured (log), [C] read in code, [I] inferred.

Measurement sources (all read-only, no GPU):
- OLD = prod log lines 12,000,000-12,567,808 (engine 8b46bbdf, split 14,26,37, up to 2026-12-03 03:58): 27.1k requests.
- NEW = prod log from line 12,567,809 (p1pace, 12,25,37): only 32 batch admissions so far, used as a sanity check.
- BENCH = decide2-window-20261203-031250/{SPLIT,SPLIT2,PRIO1S,BG2,NEW}/engine.log (p1pace, 12,25,37).
- Scripts: scratchpad copies.py / fit.py / resid.py / cnt.py (regex over the log lines quoted below).

## 0. The key fact about the K/V layout [C]

Every main-layer QSA state runs in `kv_mode == 1` ("KV streaming", log line `strata serve: KV streaming: ...% of N block
reads hit VRAM`): the authoritative K/V of main AND slot sessions is in pinned, mapped host memory; VRAM holds only a
residency cache of 28672 tokens' blocks (`--kv-resident`). Consequences:
- a "device-direct" slot copy (`conversation_kv_copy`, SN:468-497) is a cudaMemcpyAsync between two host pools
  (CC:144-157, cudaMemcpyDefault), i.e. a DMA host->host through the GPU's copy engine/PCIe, then
  `refresh_residency` -> `kv_stream_reset` (SN:452-453) empties the destination's VRAM residency map;
- the batched prompt path must stage the whole host prefix [0,p0) of each QSA layer into a VRAM staging pool per chunk
  (P:4357-4368, prefetch P:3729-3755, KS:254-261).
- The running state that is NOT context-sized: GDN recurrent state ~118 MB for the whole model (commit 0f7224d1 text,
  "about 120 MB a checkpoint" G:20127), so ~30 MB per stage, plus small indexer pieces (CS:113-135).

## 1. Timeline of a warm short turn (BGEN, same conversation continues in its own idle slot)

`#` = order. Columns: scales with context? / inside prompt_ms? / before first token? / blocks next admission?
(The serve loop is one thread: anything before `BADM` (G:24277) blocks the next BGEN; the server also waits for BADM
before it treats the slot as busy, server.py:3707-3713.)

| # | Step | Code | Ctx-scaling | in prompt_ms | before T | blocks next adm. |
|---|------|------|------|------|------|------|
| 1 | `pipe_drain()` before a non-BSTOP/BYIELD line: every in-flight group window of the other slots finishes | G:18708-18713 | no (depends on other slots' window time) | no (before r0) | yes | n/a (it is the admission) |
| 2 | `adapt_tick(true)`: async expert-tier round lands | G:18774 | no | no | yes | - |
| 3 | `cudaMemGetInfo` | G:18817 | no | no | yes | - |
| 4 | **r0** (`prompt_ms` starts), `conversation_checkpoint_join` (no-op with ASYNC off), `ver.wait_commit` | G:19398-19417 | no | starts | yes | - |
| 5 | `slot_chain_settle()`: waits `park_threads` if the LAST admission's chain copy (`slot_chain_start`, G:17770-17818) is still running, or copies `checks` into that slot's chain on the serve thread | G:19534 -> G:17954-18011 | **yes: copies up to 12 checkpoints (~120 MB each, host->host) [C]; checkpoint count grows with context (every 8192 tokens, cap 12)** | yes | yes | - |
| 6 | `slot_park_flush()`: idle slots written by pad rows put their pending capture into the cache (`slot_park_put`, waits the capture) | G:19535 -> G:17219-17235, 17067-17179 | yes (capture of a slot's K/V) | yes | yes | - |
| 7 | source search: live / checks / lent slot ckpt / idle slot (`scan_slot`) / yield pin / parked best / SSD tier load | G:19538-19723 | tier load: yes | yes | yes | - |
| 8 | park decision: slot_park_owner -> "not parked here"; or `park_capture_take(due)`: waits for the post-request capture (cancel when not due) | G:19850-19893, 18015-18118 | **yes**: capture_ms 400-1400 ms at 80-150k [M]; the cancel is block-granular only for K/V, the checkpoint stage copy at G:17725 is not cancellable [C] | yes | yes | - |
| 9 | **slot -> main give-back** `copy_from_slot` | G:19900 -> G:16212-16300; direct path G:16095-16126 | **yes** | yes | yes | - |
| 9a | `sync_all`: cudaDeviceSynchronize on all 4 devices (waits also for any slot-park capture copies queued on those devices) | G:16096-16103, 16107 | no | yes | yes | - |
| 9b | per stage: `conversation_checkpoint_copy` (GDN ~30 MB D2D, queued) + per QSA layer `conversation_kv_copy` host pool -> host pool [0,upto) + `kv_stream_reset` | G:16110-16118, SN:468-497 | **yes, ~1.1 ms/1k tokens [M]** | yes | yes | - |
| 9c | `sync_all` again; STRATA_SPEC_LANES give-back of the lane drafter's K/V (+ cudaDeviceSynchronize) | G:16123, 16276-16297 | yes (draft K/V, 1 layer) | yes | yes | - |
| 9d | the slot's checkpoints come along: moved (`admit_slot == slot_source`) or **copied** (`checks.push_back(*first)` / `*it`) | G:19949-19985 | copy: ~120 MB per checkpoint [C] | yes | yes | - |
| 9e | `slot_park_discard(slot_source)`: cancel + wait the slot's own capture thread; chain moves | G:20032 -> G:17008-17018 | wait up to one staging block [C] | yes | yes | - |
| 10 | (alternative source) RAM-cache restore `conversation_snapshot_restore` (+ per stage cudaDeviceSynchronize) | G:20092-20118 | **yes, ~0.95 ms/1k + ~150 ms [M]** | yes | yes | - |
| 11 | `off_path` erase (pool give-back), cvec, `kvg` off; `resume==0` zero / `!from_live` checkpoint restore (GDN H2D ~118 MB) | G:20205-20260 | no | yes | yes | - |
| 12 | cuts: turn_at (last `<|im_start|>` past resume), message_at (`STRATA_MSG_CKPT_TAIL=8192`), root, pin, n-1 | G:22257-22320 | no | yes | yes | - |
| 13 | per part: `windows_ok` (<= 64 new tokens, no image rows) -> `read_windows` (verify windows, 8 tokens each, solo verifier on the main sessions, MTP prefill per window); else `lend` + `read_part` (batched prefill) | G:20395-20401, 20539-20600, 22346-22370 | windows: residency map was reset at 9b -> first windows read more blocks from host (60-64 % VRAM hits right after a give-back vs 97 % steady, NEW:4566/4572/4914 [M]); batched: **K/V staging of [0,p0)** (row 15) | yes | yes | - |
| 14 | `checkpoint_at(turn_at)` between the two parts: STRATA_CKPT_THREADS -> 4 threads, each `cudaDeviceSynchronize` + `checkpoint_save` (GDN ~30 MB D2H + 1+3x3 small copies, each a synchronous copy) into pooled vectors | G:22408-22409 -> G:13950-14025 (sync G:13987, save G:13995), CS:284-386 | no (fixed ~30 MB/stage) | yes | yes | - |
| 15 | batched path only (65+ new tokens): per QSA layer `kv_stage_from_host` [0,p0) -> staging pool (prefetch one layer ahead on `m.kv_copy`) | P:4357-4368, P:3729-3755, KS:254-261 | **yes: p0 x ~1 KB per layer, 3 layers per stage, every stage, every chunk** | yes | yes | - |
| 16 | `refill` lent slots, `room_close`, `head_restore`; **prompt_ms ends**; `REUSED` | G:22424-22442 | no | ends | yes | - |
| 17 | first verify window (STRATA_ADMIT_MERGE_FIRST may merge the last prompt tokens into it) -> **`T <tok>` = first token** | G:22325-22345 (merge_from), G:23762 | no | no | **is the first token** | - |
| 18 | `DONE ... prompt_ms ...` | G:24104 | - | - | after | yes |
| 19 | BADM: `slot_park_put(admit_slot)` (waits the slot's capture of the conversation it held; no-op when step 9e discarded it), `park_slot` (returns early: "no per-slot draft K/V without --batch-mtp") | G:24117-24124 | yes when a capture is pending | no | after | **yes** |
| 20 | **main -> slot** `copy_to_slot(admit_slot, live)`: sync_all, GDN D2D + K/V host->host [0,n) + residency reset, sync_all; lane drafter K/V copy + sync | G:24125 -> G:16128-16207 | **yes, ~0.75 ms/1k + 28 ms [M]** | no | after | **yes** |
| 21 | slot setup, turn checkpoint **moved** into the slot (SLOT_CKPT_MOVE) or copied (ckpt_pool) ; log `slot N takes` (tc0..tc4) | G:24129-24259 | copy case: ~120 MB | no | after | **yes** |
| 22 | `BADM` printed | G:24277 | - | - | - | releases |
| 23 | after the request: `park_capture_start` -> `slot_chain_start`: the chain (all complete checkpoints of `checks`, deep host copies) on the park threads, beside the slots | G:24487 -> G:17820-17827, 17770-17818, job G:17720-17731 | **yes (checkpoint count)** | no | after | **the NEXT request waits for it at step 5** |
| 24 | slot ends (BDONE): `slot_park_start` -> per-stage capture of the slot's K/V into RAM (StagedCopy, cancellable per block) | G:16922-17006, job G:16898-16918 | yes | no | - | its queued copies are waited by any `cudaDeviceSynchronize` on that device (9a, 14, 20) |

Line evidence for the order 9 -> prompt -> 20 -> BADM [M]: NEW:4561-4567 (`slot 0 gave back 82656 ... in 366.7 ms`, then
`prompt 82657 = 82656 reused + 1 read in 372 ms`, then `slot 0 takes 82662 tokens (copied in 80.4 ms)` for the next one);
NEW:4909-4916 (54806 tokens: give-back 250.1 ms, prompt 254 ms; take 58.8 ms).

## 2. What the copies cost [M]

OLS over OLD (requests with >= 16k reused tokens; ms = a + b x tokens/1000):

| log line | meaning | n | a (ms) | b (ms/1k) | p50 at 128k+ |
|---|---|---|---|---|---|
| `slot N takes ... (copied in X ms)` | step 19-21, after the first token, blocks the next admission | 14,376 | 28 | 0.75 | 153 ms |
| `gave back ... (..., moved)` | step 9 when the request continues in its own slot | 5,115 | 122 | 1.10 | 311 ms |
| `gave back ... (all it holds, and 1 checkpoint of its own)` | step 9 + one ~120 MB checkpoint copied (solo continuations, other slot) | 4,759 | 255 | 1.38 | 503 ms |
| `gave back ... (its turn checkpoint)` | `copy_from_slot` with `at != nullptr`: the HOST ROUND TRIP path (`conversation_kv_save` + sync + `conversation_kv_restore` per layer, G:16225-16246) | 529 | 152 | **9.65** | 1844 ms |
| `gave back ... (a checkpoint of its chain)` | same host path + chain checkpoint copies | 139 | 292 | **12.8** | 1894 ms |
| `restored N of M tokens (live)` | RAM cache restore | 2,918 | 166 | 0.97 | 334 ms |
| `restored N of M tokens (checkpoint)` | RAM cache restore at a checkpoint | 1,110 | 141 | 0.94 | 309 ms |
| `borrowed ...` | borrow (whole image on a split) | 169 (8-32k) | - | - | 259 ms p50 |

NEW (p1pace) agrees where it has data: take 0.84-1.56 ms/1k, give-back(all) 250 ms at 54.8k / 367 ms at 82.7k.

Per-turn composition, OLD, warm requests with 1-64 new tokens (resid.py; "rest" = prompt_ms - copy - park wait):

| source of state | kind | ctx | n | prompt_ms p50 | copy p50 | rest p50 | take after T p50 |
|---|---|---|---|---|---|---|---|
| own slot (moved) | BGEN | 32-64k | 14 | 503 | 204 | 298 | 54 |
| own slot (moved) | BGEN | 64-128k | 48 | 552 | 240 | 306 | 91 |
| own slot (moved) | BGEN | 128k+ | 95 | 664 | 318 | 327 | 151 |
| main live (no copy) | BGEN | 8-32k | 287 | 117 | 0 | 117 | 32 |
| main live (no copy) | BGEN | 32-64k | 669 | 311 | 0 | 311 | 65 |
| main live (no copy) | BGEN | 128k+ | 2,084 | 298 | 0 | 298 | 163 |
| slot, all + ckpt copy | GEN (solo) | 64-128k | 1,443 | 498 | 386 | 100 | - |
| slot, all + ckpt copy | GEN (solo) | 128k+ | 1,997 | 678 | 514 | 140 | - |
| RAM cache | BGEN | 128k+ | 35 | 825 | 330 | 498 | 146 |

Request mix in OLD (cnt.py) [M]: 27,118 prompt lines; **9,306 (34 %) read exactly 1 new token** (p50 prompt_ms 321 ms);
577 read 2-64; 6,401 read 65-512 (p50 646 ms); 6,575 read 513-2048; 2,028 > 2048; 2,231 cold. The 1-token reads are not
user turns: they are the server's solo <-> batch switches of a running reply (prompt = previous prompt + generated so far:
e.g. OLD:645-651 `prompt 18771 ... 3 generated` then `prompt 18774 = 18773 reused + 1 read in 163 ms`; OLD:25-26
`gave back 65444 ... in 256.4 ms` then `prompt 65445 = 65444 reused + 1 read in 261 ms, 60 generated`). So most of the
"~14k short requests/day" that Fable counts are switch re-admissions, whose whole prompt_ms is overhead.

### 2a. The large "rest" (~300 ms flat above ~32k) [M] + [I]

For BGEN warm reads with no copy at all (main holds the state live, 1 new token through one verify window) prompt_ms is
47 ms (<8k), 117 (8-32k), 311 (32-64k), 311 (64-128k), 298 (128k+) - flat once the checkpoint count saturates at 12
(the prompt lines show `12 checkpoints` from ~65k on, `4-6 checkpoints` at ~19k: OLD:5, 191, 651). The same ~300 ms is in
the own-slot turns on top of the copy. One window is ~12-30 ms (`1 generated in 12 ms`), so ~250-280 ms is spent
between r0 and the read. Not logged (STRATA_TRACE off). The code points that scale with the CHECKPOINT COUNT, not the
token count, and sit inside prompt_ms:
- H1 (strongest) step 5: `slot_chain_settle` -> `park_threads.wait()` (G:17956) for the previous admission's
  `slot_chain_start` job, which deep-copies every complete checkpoint's stage part on 4 threads
  (`conversation_checkpoints_stage_copy`, G:17725): up to 12 x ~120 MB = ~1.4 GB host memcpy into fresh mmap'd vectors
  (STRATA_CONV_MMAP: first touch faults every page). If that job did not run, the serve thread copies them itself
  (G:17998-18000).
- H1b step 8 (solo -> batch switch case, previous request was a solo GEN): `park_capture_take(due=false)` cancels the
  post-request capture, but the capture job copies the checkpoints first (G:17725) - not cancellable - and the wait is
  not logged (only the `due` branch prints wait_ms, G:18108-18113).
- H2 the residency reset (`kv_stream_reset`) after a copy - but the no-copy live case has the same rest, so H2 is minor.
This is the single largest context-dependent item on the warm path and it is NOT a K/V copy. It must be confirmed with a
bench trace before anyone builds on it (section 4).

## 3. Levers

### (A) STRATA_CKPT_ASYNC=1 - exact, but unsafe in the prod config and worth ~nothing here

What it does [C]: `checkpoint_save` copies the GDN state D2D into one VRAM stage buffer, then a `std::async` thread moves
it D2H in 4 MiB pieces into the checkpoint's vector (CS:302-360); readers join first (CS:272-280; joins at G:19400,
G:17793, G:17848, G:17976, G:18891). Small pieces stay synchronous (CS:363-386). STRATA_CKPT_VRAM_SLOTS keeps GDN states in
VRAM for D2D restores.

Why it must stay off with this config [C]:
1. ONE process-wide `CkptAsync` (CS:172-182: one `stage`, `host`, `stream`, `dev`, one `pending` future). With
   `STRATA_CKPT_THREADS=1` the four stage saves run concurrently on four threads (G:13981-14011, threads G:14004 -> G:2561 ->
   `conversation_checkpoint_save`); each does `conversation_checkpoint_join` and then, OUTSIDE the mutex (the lock is
   taken only at CS:340), frees and reallocates `a.stage/a.host/a.stream` when `a.dev != dev` (CS:309-319). Four devices
   -> a data race and use-after-free on the staging buffer and stream.
2. Even serially (CKPT_THREADS off) a layer split alternates devices: every save frees and re-mallocs the stage and the
   pinned buffer (cudaFree / cudaFreeHost synchronize) and joins the previous stage's whole D2H first (CS:288) - slower
   than the synchronous path.
3. STRATA_PARK_CAPTURE's capture never uses it (CS:399-401); every capture and chain start joins first.
Expected saving if made per-device [I]: ~30 MB/stage D2H at PCIe 4 speed is ~2-3 ms per stage, and the
`cudaDeviceSynchronize` before the save (G:13987) stays (the read must be done). Upstream's own data: 73 -> 62 ms on a
single 3090 PCIe 3 x16 (commit 0f7224d1). For 4 parallel stage parts: <10 ms per turn checkpoint. Exact (same bytes).
Verdict: not worth the work; do not enable as is.

### (B) Read the warm turn in its own slot (the narrow P3 cut)

Saving it targets [M]: the give-back (122 ms + 1.1 ms/1k; 311 ms p50 at 128k+) before the first token, and the take
(28 ms + 0.75 ms/1k; 153 ms at 128k+) after it - together ~300-460 ms per same-slot turn at 128k+, ~250 ms at 32-64k.

What makes it hard [C]:
- The whole prompt path is written against the MAIN sessions and the solo verifier: `read_windows` runs `ver.run` on
  `ss`/`stages[k]->ss` (G:20539-20600), `read_part` -> `Prefill::run` on the main sessions, `checkpoint_at` saves from
  `ss` (G:13995), `live`/`checks`/`from_live`/`main_slot` bookkeeping, park decisions (G:19850-19893), MTP prefill on the
  solo drafter (`mtp`, G:20592), lane drafters (G:16187-16207), cancel/yield (`pp_exact`, YIELDED), PP progress.
- Slot sessions are written only by `copy_to_slot`, by batch group windows (decode rows) and by BCO co-reads
  (G:16061-16066, the prefill path can already target `bslot_ss` - but co-reads read from 0 and are excluded).
- Captured CUDA graphs ("zero-doorbell graph") bake session pointers, so the solo verifier cannot simply be pointed at a
  slot session; a pointer swap of main <-> slot SessionState has the same problem.
- Checkpoints for the slot would need a `checkpoint_at` variant over `bslot_ss[k][b]`.
Exactness of the in-slot finish [I]: the first token would come from a batch window row instead of the solo window.
`batch_rows_parity.cpp` proves the batch kernels bitwise equal to per-row launches, and decide2 conc-ident (86/86
identical, SPLIT/conc-ident.txt) shows slot decode matches across arms, but no test compares a solo verify window with a
batch row for the SAME prompt read; STRATA_ADMIT_MERGE_FIRST already shows the code treats window composition as exact
only under listed conditions (G:22325-22345). Needs a dedicated parity check before it counts as exact.
Verdict: large and invasive; do the cheaper exact pieces first (D1, E1, E2), which take most of the same milliseconds.

### (C) Avoid full K/V staging for short batched reads (65-512 new tokens)

Mechanism [C]: per chunk and per QSA layer, `kv_stage_from_host` copies blocks [0, ceil(p0/4)) of K, V, scales from the
host pool into the identity staging pool (KS:254-261; P:4365-4367; prefetch P:3742-3744, one layer ahead). With
prefill 512 a 65-512-token read is one chunk, so per stage 3 layers x p0 x ~1.04 KB (int8 K+V, 2 KV heads x 256, plus
scales) = ~400 MB at 128k per stage, ~1.6 GB per read over the four stages, which run one after the other for a single
chunk [I]. At 12-24 GB/s that is ~70-130 ms at 128k and ~150-260 ms at 256k, consistent with Gemini's 471 -> 700 ms jump
[I]. Prefetch cannot hide it: the compute per layer for T <= 512 is short.
Exact options:
- C1 stage only what the chunk's attention reads: the attention reads the per-query top-k selection (`idx_top_k` 2048
  cells = 512 blocks of 4, include/strata/kernels/qsa.hpp:104-115) plus its own tail. Run selection first, gather the
  union of selected blocks (copy into the same identity positions of the staging pool, or read them zero-copy from the
  mapped host pool). Same bytes at the same addresses -> bit-identical. Must verify the attention kernel touches no
  unselected block (P:4460-4480 selection, then attention). Saving [I]: union for <= 512 queries is likely 10-30 % of p0
  at 128k -> 50-100 ms per read; costs a dependency (selection -> gather -> attention) per layer.
- C2 copy the blocks that are VRAM-resident (residency map, 28672 tokens) device-to-device instead of over PCIe: <= 22 %
  of the bytes at 128k, smaller at 256k. Exact, simple, small.
- Raising `--short-read` above 64 is NOT exact: the windows path and the batched path are different kernels, and the code
  says so itself (RY:34-38: "the rest of a segment that short would go through the verify windows instead: another path,
  so another result"). Flag as numerics-changing.

### (D) Take the post-token main -> slot copy off the next admission's critical path

Current cost [M]: 28 ms + 0.75 ms/1k (153 ms p50 at 128k+), after `T`, before `BADM` (G:24117-24277), so it delays the
next BGEN by that much and adds to every queued request's wait, not to this request's TTFT (Codex is right).
- D1 (exact, recommended) delta copy: when `slot_source == admit_slot` and the slot is still `cached` (nothing wrote it
  since step 9; pad rows clear `cached`), the slot already holds cells [0, resume) of this conversation. Copy only cells
  [resume, n) of each QSA layer (+ indexer pooled rows from resume/4, + the full GDN/indexer running state ~30 MB/stage
  D2D) and do NOT reset the slot's residency map for cells < resume. Same bytes in the same places as the full copy.
  Saving [M-derived]: ~0.75 ms/1k x resume -> ~100-140 ms per same-slot admission at 128k+, ~40 ms at 48k. Needs an
  offset form of `conversation_kv_copy` (today it always copies from 0: SN:483-491).
- D1' the same idea for the give-back (step 9) when the MAIN sessions still hold [0, L1) of this conversation (no other
  request used main since this conversation's admission: `main_slot`/`live` tell). Copy [L1, slot end) only. Frequency
  is low under load (every admission overwrites main), higher at low concurrency [I].
- D2 asynchronous copy (queue it, BADM at once, the slot's first window waits on an event): the next request writes the
  main sessions from its own resume (often 0 cells kept) while the copy still reads them, so it would have to wait for
  the copy before its first write anyway; little gain, much risk. Not recommended.
- D3 the checkpoint copy inside tc3..tc4 (G:24245-24258) is a move with SLOT_CKPT_MOVE; leave it.

### (E) Other findings

- E1 (exact, likely the biggest) stop deep-copying checkpoints on the request path: `slot_chain_start`/`park_capture_job`
  copy every complete checkpoint (up to 12 x ~120 MB) for the slot's chain (G:17725, G:17998-18000), and the next request
  waits for it (G:17956); a give-back that keeps the slot's checkpoint copies ~120 MB (`checks.push_back(*first)`,
  G:19969/19981: OLS intercept 255 vs 122 ms for moved). Checkpoints are immutable once saved: shared ownership
  (refcounted payloads, copy-on-write against CKPT_POOL reuse) makes these copies O(1). Expected [I]: most of the ~300 ms
  "rest" and ~130 ms per solo continuation. Confirm H1 first (section 4).
- E2 (exact) the host round-trip give-back: `copy_from_slot` with a checkpoint (`at != nullptr`) does not use the direct
  path (`slot_copy_direct && at == nullptr`, G:16221) and goes through `conversation_kv_save` -> cudaDeviceSynchronize ->
  `conversation_kv_restore` per layer (G:16225-16247): 9.6-12.8 ms/1k, 1.8-1.9 s at 128k+, ~670/day [M]. A direct copy of
  [0, at->ids.size()) plus the checkpoint's running-state restore is the same bytes: ~1.1 ms/1k -> saves ~1.5 s each.
- E3 (server policy, exact) the 1-token solo <-> batch switches are 34 % of all requests and each costs a give-back or a
  take plus the ~300 ms rest (prompt_ms p50 321 ms, give-back 330-514 ms at >= 32k) [M]. Already flagged by S0a (switch
  p50 0.46 s); fewer switches (hysteresis) would remove whole requests from the admission queue.
- E4 (exact) `sync_all` before the direct copy waits for every queued copy on all 4 devices, including an in-flight slot
  capture (step 24) [C]; skipping the leading sync when the source/target streams are already ordered (events) would
  shave the wait [I, small].
- E5 the residency reset after every slot copy (SN:453) makes the first windows of a turn read 36-40 % of blocks from host
  (NEW:4566, 4572, 4914) [M]; D1 keeps the map valid below resume.
- E6 Gemini's point 3 checks out [C]: with STRATA_PIPE_OVERLAP_MIN=8192 (G:376-386, gate G:21041) a short read never overlaps, so the
  BGEN line first drains every in-flight group (G:18708-18713, before r0, not in prompt_ms) - TTFT and queue time, not
  prompt_ms.

## 4. Advisor claims, checked

- Fable: context-dependent ~330-385 ms per turn = state copies. Partly [M]: copies are ~1.1 ms/1k before the token
  (give-back) and ~0.75 ms/1k after it (take); a similar-sized ~300 ms component is present even with NO copy (main live,
  1 token) and is flat above ~32k -> it follows the checkpoint count, not the token count (H1). RAM restore is 0.95 ms/1k
  + ~150 ms, i.e. ~2 ms/1k average at 128k, matching his 2.2. "Why through main": section 3B.
- Gemini: (1) sync cut checkpoints exist as described (G:13987/13995, G:22408) but cost ~30 MB/stage, so small;
  CKPT_ASYNC is unsafe with CKPT_THREADS (3A). (2) full [0,p0) staging per QSA layer for >64 new tokens: confirmed
  (P:4357-4368); raising --short-read is numerics-changing (RY:34-38). (3) confirmed (E6).
- Codex: prompt_ms span r0 (G:19398) -> prompt done (G:22441) confirmed; first token `T` (G:23762) precedes DONE (G:24104)
  and the slot copy (G:24125); the copy delays the next admission. Background capture mostly overlaps: OLD
  `capture=slot ... wait_ms` p50 0.0 at every size [M]; `capture=async wait_ms` p50 0 but p90 385-545 ms at >= 64k [M].

## 5. Next measurement (bench on 127.0.0.1:8091, not prod)

One bench arm with `STRATA_TRACE=1 STRATA_PARK_TRACE=1` (both only add stderr lines): `tr("r0")` (G:19399),
`tr("request")` (G:20313), `tr("prompt start")` (G:22248), `tr("prompt done")` (G:22437), the per-checkpoint
`strata trace: checkpoint at` lines (G:14028) and the admission phase line (G:24267) split prompt_ms into
park/settle (r0 -> request), cut setup, read, checkpoint and slot copy. That decides H1 vs H2 and sizes E1 before any code.
Remember the tier-fingerprint hazard: STRATA_* env changes cold-start the SSD tier (bench engine only).

## 6. Ranking (exact levers, saving per affected turn at 128k+, [I] unless marked)

1. E1 shared checkpoints: up to ~250-300 ms in prompt_ms on most warm turns incl. switches; needs H1 confirmed.
2. E2 direct give-back at a checkpoint: ~1.5 s on ~670 turns/day [M-derived].
3. D1 delta main -> slot copy: ~100-140 ms off the next admission's path per same-slot turn [M-derived].
4. E3 fewer solo <-> batch switches (server): removes 1-token requests (34 % of requests).
5. C1/C2 sparse / resident-aware staging for 65-512-token reads: ~50-100 ms per read at 128k, more at 256k.
6. B (P3) in-slot read: ~300-460 ms per same-slot turn but invasive, and its exactness needs a parity test.
7. A CKPT_ASYNC: < 10 ms; unsafe with CKPT_THREADS as written.
Non-exact (flag): `--short-read` > 64; COALESCE_PREFILL (excluded).

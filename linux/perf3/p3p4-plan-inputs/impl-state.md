## Audit: state in Prefill::Impl that one chunk hands to the next (p1pace @0783b1fc)

P = src/prefill/prefill.cpp, PH = include/strata/prefill/prefill.hpp, G = src/program/generate.cpp, all in /media/raid0/StrataQ38FN/Strata-212q50-p1pace. ll7 = /media/raid0/StrataQ38FN/Strata-ll7-reads2. This was read-only: nothing edited, built or started.

**Verdict:**
- No device-side carry-over in Impl breaks exactness, provided two things hold. Each stage processes chunks one at a time and in FIFO order. Each chunk is aimed at the right session and keeps its read's own chunk grid.
- The real per-read state sits in five places, and none of them is a GPU buffer:
  1. The session pointer `m.ss`, fixed at init.
  2. The run-local variables of stage 0's `run_impl`: the PLE lookahead, `prev`, `C`, `single_chunk`, `pipe_chunked`.
  3. The job fields the stage before writes into a later stage's members.
  4. The callbacks, which only receive a position.
  5. A few results, per run or per instance.
- Today a run boundary means the whole chain drains: `run()` calls `drain_pipeline` (P:8072-8073). So switching reads at run granularity (ll7 style) is safe. Switching without a drain (design §2C) needs all of the job-carried state below.

### 1. How chunks flow (proven)
- Stage 0 loops over chunks inside a single `run_impl` (P:3520-6426).
- After each chunk it writes job data into the next stage's members: `next_->hand_in_`, `hand_ev_`, `hand_pieces_`, `single_chunk_`, `pipe_chunked_` (P:6347-6351).
- It then starts `next_->run_impl(tokens + c0, T, p0)` as one call per chunk. That runs on the HandWorker thread when `STRATA_HANDOFF_PIPE` is set, otherwise through `std::async` (P:6352-6368).
- So a later stage's run-local variables live for one chunk only. Its member variables persist.
- `ss` is `*m.ss`, the init session (P:3369; set at P:1812). Every later stage reads and writes its own init session (`stages[k]->ss`).

### 2. Item by item

**A. Per session (correct once the bind is right)**
- GDN recurrence and conv state: `ss.gdn_state + (gdn_index - ss.gdn_ord0)*gdn_floats` (P:4286).
- QSA K/V pools, page_table, host copy and indexer state (`idx_tail/dead/pooled/block_pos`): `ss.qsa_states[qsa_index]` (P:4330, 4429), prefetch at P:3733.
- `ple_prev`: read at run start (P:3427), advanced on the host (P:3717), written back at run end (P:6428-6429).
  - Stage 0 writes it once per run. Later stages write it once per chunk (their run is one chunk).
- PLE history: `ss.ple.hist` (P:4154, 4167, 4170). PLE weights, table and consts are also taken from `ss.ple` (P:3481, 3489, 3494, 4126).
  - Hazard (proven): slot sessions get `ple` wired only for spec-lane slots (G:12972-12977). A plain swap of `ss` therefore loses or breaks the PLE table and weights on a non-lane slot. ll7 solved this by splitting history from weights (see §3).
- `ss.ple.scratch` (P:4168): used only by the token-by-token PLE path. It is shared with the main session, and `overlap_safe` already refuses that path (P:3349-3352).
- Inferred: M-RoPE. Prefill always ropes at `p0` against the global table region 0 (P:4349/4352) and never reads `ss.mrope_base`.
  - production.json sets `STRATA_MROPE_SLOTS=1`, so slot sessions have their own base (G:7600).
  - Text rows are identical, because the regions are identity copies (G:7570-7572). An image prompt read in place would rotate wrongly.

**B. Shared scratch, rewritten every chunk (fine if each stage is serialized)**
- Activation, GDN, QSA and MoE buffers: P:1130-1185.
- `steps_host/steps_up` (P:1145-1147, upload P:3719-3723; the upload is event-guarded at P:1047-1052).
- `tok_host/tok_up` (P:1269-1271, P:3598-3613), `up_ring` (P:1272), grouping tables `grp_host` (P:1219), `bounds_host`/`ids_host`/`xoff_host`/`sub`.
- MMQ fixup context `mmq_ctx` (P:1181; one per path, stream-ordered), `region` (P:1252).
- KV staging pool `m.stage` / `kv_copy` / `kv_ready` / `kv_released` (P:1256-1259).
  - It is restaged with [0,p0) for every (chunk, layer) (P:4359-4369, P:3742), never cached across chunks.
  - `kv_pending` is a local inside the chunk (P:3727) and is consumed in the same chunk (P:4359-4364).
  - Sizing comes from `m.ss`'s primary QSA state (`take_stage` P:1309-1335, carve P:2044). Slot sessions are carved with the same `max_context` and layer range (G:7494-7502), so the size matches. A bind must still check this.
- `ids_identity` (P:1163): constant iota, rewritten at the start of every `run_impl` (P:3468; lm path P:6955).
  - It goes stale only with borrowed cache slots, and `overlap_safe` refuses those (P:3327).
- Streamed-expert ring occupancy `stage_live` / `used` / `used_of` / `copied` (P:1236-1240), used at P:3863/3986/5777/5783.
  - These carry across chunks, but they only order slot reuse, never data. They are valid for any read as long as the stage stays FIFO.
- Hand-off double buffer `m.hand[2]`, `hand_done`, `hand_ev[2][16]` (P:1262-1266) and `hand_buf_` (PH:410; flipped at P:6369).
  - This is cross-chunk parity. Its safety relies on "slot used two chunks ago" plus the wait on `next_run_` (P:6345). It survives across reads only while each stage keeps exactly one chunk in flight to its successor, in order.
  - `next_run_` / `next_err_` (PH:408-409): one future per successor, FIFO.

**C. Run-local or cross-chunk state that must become per read (job)**
1. PLE lookahead:
   - The `ple_gather` lambda captures this run's `tokens`, `n`, `prev0` and `C` (P:3477-3495). It fills `m.ple_emb_host[ple_buf^1]` / `ple_rows` / `ple_compact` for chunk c0+C of the same run (P:3702-3711; first chunk P:3660-3664).
   - `ple_next`, `ple_buf` and `ple_next_err` are locals of stage 0's run (P:3496-3498).
   - Chunk-level interleaving inside one loop would land read A's prefetched rows on read B's chunk. Exactness breaks.
   - At a run boundary it is safe (proven): stage 0 synchronizes its stream before every hand-off (P:6333 / P:6338), and `ple_drain` syncs `ple_copy` (P:3423).
2. Chunk grid:
   - `C`, `single_chunk`, `pipe_chunked` come from `force_chunk_` / `force_single_` / `force_planned_` (PH:399-400; consumed at P:3364-3365) or from `plan_chunk(n)` (P:2846-2851).
   - `plan_chunk` depends on the global `g_pipe_req` (P:2789-2802; set per request at G:19200) and on `m.T`.
   - The grid must be fixed per read at admission. `m.T` must not be relaid out while reads are in flight (`relayout` P:2197).
3. `prev[2]` is accumulated across stage 0's chunks and written back at run end (P:3427, 3717, 6428).
4. Job fields of later stages, written into members by the stage before:
   - `hand_in_`, `hand_ev_`, `hand_pieces_`, `single_chunk_`, `pipe_chunked_` (PH:393, 398, 402-406; P:6347-6351).
   - The bound session must travel the same way.
5. `tokens` lifetime: the hand-off lambda captures this run's `tokens` pointer (P:6354, 6362). Later stages read it for `prev` (P:3717) and the dumps. The read's token buffer must outlive its last chunk on the last stage.
6. KVA state (off in prod):
   - `kva_floor_` (PH:397; reset P:3394, raised P:3548-3552; read by on_chunk G:14124).
   - Static `kva_capture` / `kva_oracle` (P:3392-3393) with per-layer `next_pos` (P:3218-3224). Interleaving errors out rather than silently corrupting.
7. CPU-share adaptive state:
   - `cpu_layers`, `cpu_gate`, `cpu_ratio`, `cpu_share_now`, `cpu_pend`, `pend_*`, `last_*` (P:1182-1214; used at P:4951-5032, 6162-6185).
   - History-dependent and not bit-exact by design. Off in overlap (`overlap_safe` P:3326). It must stay off.
8. `warm_prev` (P:1235, 5749-5753): page warming only, never changes bits.
9. Results per run or per instance:
   - `stopped_at_` / `yielded_at_` (PH:394-395; P:3500, 3523-3532, 8004).
   - `chunk_t0_` (PH:396, P:3534; read by the floor wait G:14214).
   - `stats_` (PH:416).
   - `cuda_err_`: reset for the whole chain at every `run()` (P:8070), which would wipe another read's in-flight fault.
10. Per-prompt switches:
    - `ring_room_active_` (PH:380, P:2237): the MTP drafter's bytes are lent for one prompt.
    - helper / `pp` swap (P:3448-3461); off in overlap.
    - `lm_*` layer-major (PH:374-376, P:1282-1300); off by default, and it declines `should_yield`.
    - DFlash2 `tap_first_` / `tap_cap_` (PH:389).
    - `embd_rows` (PH:277).

**D. Callbacks: per read, but they receive only a position**
- `on_chunk(R, T, p0)` (PH:222; P:6421) and `on_stage_chunk(done)` (PH:237; P:6344, 6420).
- In prod they write the main MTP drafter's K/V (`draft_kv`, G:14121-14140; `STRATA_SPLIT_MTP_BATCH=1`), track `pp_*` progress, save checkpoints of the main `stage_ss`, keep the `part_next[i]` / `part_at` maps (G:14275-14300), and run the floor wait.
- `should_stop`, `should_yield`, `stop_at_chunk` (PH:240-258) are also set per request at G:21224 and G:21892-21893.
- With two reads in the pipeline, a position does not identify the read. Each callback needs a read id or a per-job closure.

### 3. ll7 `bind_session` (7b731a76)
**What it covers (proven by the diff):**
- One `bind_ss_` per stage, swapped in for `ss` in `run_impl`. That redirects GDN/QSA/indexer/host K/V and `ple_prev`.
- PLE history from `bound.ple_hist`; PLE weights, table, consts and scratch from the init session `m.ss->ple`. This solves the slot-PLE wiring hazard.

**What it misses:**
1. It is chain-wide and per run ("set on every stage … with no run in flight"; ll7 G:13950-13970). A read switch therefore needs a full drain. The bind is not carried with the hand-off, so the design's "no drain between reads" is impossible with it.
2. The PLE lookahead and the chunk grid remain stage-0 run locals. They are fine only per run.
3. It neither checks the bound session's geometry (kv_mode, n_pages, `layer_lo/hi`, `gdn_ord0`, `max_cells`) against `m.stage`/`ident_table` nor recarves the staging pool.
4. No `mrope_base`, so image reads into a slot are wrong (inferred).
5. It predates features p1pace has: the `ple_compact` / `ple_copy` stream (P:3486-3491, 3679-3699), KVA, routed stream and `chunk_t0_`.
   - A port must also route `ss.ple.table->gather_raw_iq4nl` (P:3489) to the init session.
   - ll7 already has `kv_prefetch_after` and the hand-off pipe.
6. The rest stays caller-level: `cuda_err_`, `stats_`, `kva_floor_`, `yielded_at_`, `ring_room`.
   - ll7's caller rebinds `on_chunk` / `on_stage_chunk` / `should_stop` per read and clears `embd_rows` (ll7 G:13943-14000).
   - It drops draft K/V for background reads, so MTP drafts get poorer after the finish; the tokens do not change.

### 4. Table
| Item | file:line | Holds | Lifetime | Class |
|---|---|---|---|---|
| m.ss | P:1120,1812,3369 | target session | instance | **cross-chunk: per job** (bind) |
| gdn_state / conv | P:4286 | recurrence | session | per session |
| qsa_states (KV, page_table, host, indexer) | P:4330,4429,3733 | K/V + indexer | session | per session |
| ple_prev / prev[2] | P:3427,3717,6428 | last 2 tokens | run (stage 0) / chunk (later) | per session + **per-job local** |
| ss.ple.hist / w / table / consts | P:4126-4170,3481-3494 | PLE history / weights | session / global | history per session, weights from init (ll7 split) |
| ss.ple.scratch | P:4168 | per-token PLE scratch | shared with main | refused by overlap_safe |
| ple_next / ple_buf / ple_gather, ple_emb_host[2], ple_rows, ple_compact, ple_copied | P:3477-3498,3660-3711,1242-1250 | next chunk's PLE rows | run (stage 0) | **cross-chunk: per job** |
| C / single_chunk / pipe_chunked, force_chunk_* | P:3364-3447, PH:399-400 | chunk grid | run | **per job** |
| hand_in_/hand_ev_/hand_pieces_/single_chunk_/pipe_chunked_ (next_) | PH:393-406, P:6347-6351 | job descriptor to the successor | chunk | **per job** (add bind) |
| tokens ptr in hand-off lambda | P:6354,6362 | token buffer | until last stage done | **per job (lifetime)** |
| hand[2], hand_buf_, hand_done, hand_ev | P:1262-1266, PH:410 | hand-off ring | stage | shared, FIFO-serialized |
| next_run_/next_err_ | PH:408-409 | successor future | stage | shared, FIFO |
| stage / ident_table / kv_copy / kv_ready / kv_released, kv_pending | P:1256-1259,3727-3756,4359 | K/V staging | chunk×layer | shared scratch (size check vs bound ss) |
| ids_identity | P:1163,3468 | iota | constant (no borrow) | shared |
| stage_live/used/used_of/copied | P:1236-1240 | ring-slot order | stage | shared, order only |
| steps/tok/up_ring/grp/bounds/mmq_ctx/region | P:1145-1272 | per-chunk scratch | chunk/layer | shared scratch |
| cpu_* adaptive | P:1182-1214 | CPU share history | instance | cross-chunk, must stay off |
| warm_prev | P:1235,5749 | page warming | instance | harmless |
| kva_floor_, kva_capture/oracle | PH:397, P:3392-3399 | KVA | run / process | per job (off in prod) |
| stopped_at_/yielded_at_/chunk_t0_/stats_/cuda_err_ | PH:394-416,360; P:8070 | results | run/instance | **per job result** |
| ring_room_active_, pp/help_pp, lm_*, tap_*, embd_rows | PH:374-390,277,380 | per-prompt switches | run | per job or forbidden |
| g_pipe_req, m.T | P:2789-2802,2846 | plan input | global / layout | fix per job, no relayout |
| on_chunk/on_stage_chunk/should_* | PH:222-258, G:14121-14300 | drafter, checkpoints, progress | per request | **per job closure / read id** |
| mrope_base (unused) | G:7600, P:4349 | slot rope region | session | per job (images) (inferred) |

### 5. Minimal fields a ChunkJob / ReadCtx must own
- **Per read (ReadCtx):**
  - `read_id`
  - `stage_ss[n_stages]` (bound sessions, geometry-checked against each stage's `m.stage` / `gdn_ord0` / `qsa_ord0`)
  - a stable `tokens` buffer and `pos0` / `n`
  - the fixed chunk grid `C`, `single`, `planned` (from `plan_chunk` under the read's own pipe value, `m.T` frozen)
  - PLE lookahead state: `prev0`, `ple_next`, `ple_buf`, and either its own `ple_emb_host` / `ple_rows` / `ple_compact` / `ple_copied` pair, or the rule "prefetch only when the next stage-0 job is the same read"
  - stage 0's `prev[2]` running value
  - `embd_rows` and `mrope_base` (or "text only")
  - callbacks `on_chunk` / `on_stage_chunk` / `should_stop` / `should_yield` as closures over the read (its drafter policy, checkpoint `part_next[k]` / `part_at`, progress counters)
  - result slots: `yielded_at`, `stopped_at`, `kva_floor`, `cuda_err`, stats delta
  - flags `ring_room` / taps / KVA kept off, or per read
- **Per chunk (ChunkJob, carried through the hand-off at P:6347-6366):**
  - `read*`, `c0`, `T`, `p0`
  - `ss` for the receiving stage (replaces the members `bind_ss_` / `single_chunk_` / `pipe_chunked_`)
  - the hand-off slot / events (`hand_in`, `hand_ev`, `hand_pieces`)
  - a `last_of_read` flag so `ple_prev` is written back and the per-read fence fires
- **Keep shared, with the invariant "each stage FIFO, one chunk in flight to its successor":** all Impl scratch, the staging pool, `hand[2]` / `hand_buf_`, `next_run_`, the ring-slot events, `ids_identity` (own buffers, no relayout or borrow while any read is in flight).

**Production relevance:** production.json (/media/raid0/StrataQ38FN/linux/configs/production.json, which has uncommitted changes in git) sets these, so the matching paths above are live in prod:
- `STRATA_HANDOFF_PIPE=8`: the hand_ev pieces and HandWorker.
- `STRATA_KV_PREFETCH=1`: `kv_pending`.
- `STRATA_PIPE_OVERLAP_KVS=1`: the staging pool.
- `STRATA_MROPE_SLOTS=1`: the `mrope_base` gap.
- `STRATA_SPLIT_MTP_BATCH=1`: `draft_kv` in `on_chunk`.
- `STRATA_MMQ_DIRECT=1`, `STRATA_READ_YIELD=1`.

**Inferred, not read in code:** that slot sessions get their own K/V host copies through the same `qsa_state_init` path. That the prefill rope reads region 0 of `mrope_table()`. That Gemm/cuBLAS keeps no history-dependent algorithm choice.
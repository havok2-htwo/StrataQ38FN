# S1 socket: levers to cut the per-request base cost, and the GPU window to confirm them (2026-12-03)

Read-only work. Production was not restarted, no config was changed, nothing was sent to 8090 and no GPU was used.
Parsing ran under `nice -n 19 taskset -c 0-31`. The inputs are `requests.csv`, `decomposition.md`, `tables.md` and `code-map.md` in this folder.

Labels: [M] measured from log lines, [C] read in code, [I] inferred.

Code references:
- G = `Strata-212q50-p1pace@0783b1fc/src/program/generate.cpp`
- CS = `src/core/conversation_state.cpp`
- SN = `src/core/conversation_snapshot.cpp`
- PF = `src/prefill/prefill.cpp`
- RY = `include/strata/program/read_yield.hpp`
- CC = `include/strata/core/conversation_cache.hpp`
- SRV = `Strata-143-prod@07322ee1/serve/server.py`
- CFG = `linux/configs/T16-212q-v31-prod262r-vision-cpu-perf3.json` (env block at lines 65-117)

Day basis for "per day": prod on 2026-12-02 (8b46bbdf, split 14,26,37) [M]:
- 21,632 requests.
- Σ prompt_ms 20,488 s, a mean of 947 ms per request.
- Logged copies:
  - slot→main give-back: 3,464 s over 8,897 requests.
  - RAM restore: 959 s over 3,595 requests.
  - park: 235 s.
  - main→slot "takes": 1,496 s over 13,555 requests. This is outside prompt_ms but blocks the next admission.
- Unlogged rest: 15,809 s. It includes the actual read compute.

## 0. New finding: the ~300 ms "checkpoint term" is a discarded park capture that cannot be cancelled

The previous pass left the cause of `unlogged ≈ 17 + 26.9 ms × checkpoints held` open. Splitting the same rows by what the previous request was settles it, and rules out slot_chain_settle.

8b week, live-source rows, `unlogged_ms` [M] (the 12-02 counts are in the lever-1 math):

| this request | previous request | n | slope per held checkpoint | p50 unlogged |
|---|---|---|---|---|
| 1 new token (switch re-admission) | solo | 34,098 | **26.3 ms** | **302 ms** |
| 1 new token | batch admission | 33,197 | 4.1 ms | 20 ms |
| 65-512 new | solo | 22,120 | 12.9 ms | 436 ms |
| 65-512 new | batch | 77,279 | −1.3 ms | 353 ms |
| 513-2048 new | solo | 27,363 | 14.2 ms | 542 ms |
| 513-2048 new | batch | 87,023 | 0.5 ms | 573 ms |

By checkpoint count, warm 1–64 rows (8b week):
- After a solo request, the p50 rises steadily: 1 checkpoint → 47 ms, 6 → 162, 12 → 309.
- After a batch admission it stays at 12–15 ms up to 2 checkpoints. Above that, n is too small (≤ 30 rows per cell).

What the code does [C]:
- Prod runs `STRATA_PARK_CAPTURE=1` (CFG:102). After a solo request, `park_capture_start` starts `park_capture_job` on 4 park threads (G:17721ff).
- Each thread first deep-copies every checkpoint's stage part with `conversation_checkpoints_stage_copy` (G:17725; CC:188-218, `part.gdn = state.gdn` …).
  - That is 12 × ~118 MB, about 30 MB per stage, into fresh vectors.
  - `MALLOC_MMAP_THRESHOLD_=1048576` and `STRATA_CONV_MMAP=1` are set (CFG), so every page is first-touch faulted.
  - Only after that copy does it start the cancellable K/V capture (`how.cancel = &apark.cancel`, G:17740).
- The next request is often the server's solo→batch switch of the same reply. It continues from the live main state, so the capture is not wanted. `park_capture_take(due=false)` sets `cancel` and then calls `park_threads.wait()` (G:18013-18016). The cancel cannot stop the checkpoint copy, so the request waits for all of it.
- The capture is then thrown away (`park_capture_discard`).
- This wait prints no line. Only the `due` branch prints `wait_ms` (G:18110).

[I] About 26 ms per 118 MB checkpoint, about 4.5 GB/s with page faults, matches a first-touch host memcpy. Confirm it with the trace (§3).

This term also explains most of Fable's "context-dependent" part for live-source turns:
- The checkpoint count reaches 12 at about 65k tokens.
- `--prompt-cache 12` and `--prompt-cache-every 8192` are set (CFG args 37-40).

## 1. Ranked levers

The savings come from the 12-02 decomposition. "Pipeline time" means time in which the serial read path holds every slot. 96-98 % of reads do not overlap (`STRATA_PIPE_OVERLAP_MIN=8192`, CFG:116).

### L1: let a discarded park capture skip its checkpoint copy (cancellable, or shared checkpoints)

**Mechanism.** Three variants:
- (a) In `park_capture_job`, run the checkpoint stage copy (G:17725) after the K/V capture and skip it when `apark.cancel` is set. Or check `cancel` between checkpoints inside the copy.
- (b) Better: make saved checkpoints immutable and shared, with a refcounted `gdn`/`ple`/`tails` buffer. Then the capture, `slot_chain_start` (G:17770), `slot_chain_settle` (G:17979) and the BADM `sl.checks.push_back(*best)` (G:24255) all share instead of copying 118 MB each. This is code-map lever E1.
- (c) Cheapest stopgap: when the server already knows a switch is coming, do not start the capture after a solo GEN. This needs a protocol bit and is not preferred.

**Exactness: identical [C].**
- A cancelled capture is discarded (G:18027-18033), so skipping its checkpoint copy changes no state the next request reads.
- With (b), the bytes are the same because checkpoints are never written after save. `conversation_checkpoints_merge` and `stage_copy` only copy (CC:188-218).
- `STRATA_PARK_CAPTURE_VERIFY=1` (G:569) and `STRATA_SLOT_PARK_VERIFY=1` (G:610) already check a capture byte for byte.

**Saving [M+I].**
- On 12-02 there were 3,795 one-token solo→batch switches.
  - Their unlogged p50 was 303 ms, against 30 ms for one-token reads after a batch admission.
  - Σ(unlogged − 20 ms) = **988 s/day**, about 260 ms each.
- There were 4,282 other requests after a solo request. At the measured ~13 ms per held checkpoint: Σ13 × ckpts = **~560 s/day**.
- Total is about **1,550 s/day, 7.6 % of Σprompt_ms**. That is about 72 ms per request averaged over all requests, and 190 ms mean per affected request.
- All of it is pipeline time: the other slots wait too.

**Effort and risk.**
- (a): 0.5 agent-day. Low risk. The ordering comment at G:17721 has to be kept: "nothing writes checks while the capture runs".
- (b): 2–3 agent-days. Medium risk, because ownership and lifetime of shared buffers cross the park threads, the slot chains and the pool (`STRATA_CKPT_POOL`/`_READY=4`, CFG:70/112).

**GPU must confirm.**
- With `STRATA_TRACE=1`, a solo→batch switch at 32k and 128k (§3, W2) should have the trace `rest` fall from ~300 ms to ~20–30 ms.
- `STRATA_PARK_TRACE=1` should show the capture's per-stage times.
- Diagnostic env arm NOCAP (`STRATA_PARK_CAPTURE=0`) bounds the effect without a build.

### L2: fewer solo↔batch switches (server policy)

**Mechanism.**
- A reply left alone in a slot goes back to the solo path. This is `_may_go_solo`, SRV:2589-2600, `SOLO_AGAIN_MAX=2` and `MIN_LEFT=32`.
- When another request arrives, the reply is re-admitted to the batch. Every such pair costs one 1-token solo read from the slot (a give-back) plus one 1-token BGEN, which pays the L1 wait plus a main→slot copy.
- Options:
  - `STRATA_PARALLEL_SOLO=0` (env, SRV:2597).
  - Hysteresis: go solo only when the expected remaining tokens × the solo speedup pay for ~0.7 s, for example `MIN_LEFT` 32 → 512.
  - `SOLO_AGAIN_MAX` 2 → 1.

**Exactness: unknown.**
- The tokens are identical only if a batch row and the solo MTP path produce the same greedy tokens.
- Prod already mixes both paths for one reply depending on load. If they differ, prod output is already load-dependent, and any policy change changes which path makes which token.
- The identity check against PROD decides. Flag it if it fails.

**Saving [M].**
- On 12-02 there were 7,488 one-token requests:
  - 3,633 batch→solo, with prompt p50 522 ms and give-back p50 426 ms.
  - 3,855 solo→batch, with prompt p50 302 ms.
- Their cost was prompt 3,021 s + give-back 1,541 s + takes 505 s = **5,067 s/day, 25 % of Σprompt_ms**. About 988 s of that overlaps with L1.
- The net after L1 is at most about **4,000 s/day**, minus the lost solo-MTP decode speed of lone replies. That loss is the open number.

**Effort and risk.** 0.5 agent-day for the server change. Medium risk: lone-reply tok/s and the server's admission logic.

**GPU must confirm.**
- Arm PSOLO0: lone-reply decode tok/s (s1) against agg16 throughput, and the mixed replay's Σ engine busy time.
- Identity on the multi-user greedy set.

### L3: slot→main give-back without device-wide waits

**Mechanism.**
- `copy_from_slot` and `direct_slot_copy` call `cudaDeviceSynchronize` on every stage device (G:16221-16247, G:16095ff).
- `STRATA_SLOT_COPY_BATCHSYNC=1` (CFG:73, G:672) already collapses the per-copy waits to one per device. That one wait still waits for whatever decode windows are in flight.
- The fit is 206 ms fixed + 1.35 ms/ktok. Under 8k, give-backs are already 150 ms p50, and the bench at light load shows 79 ms.
- Fix: order the copy stream after the last window that wrote the slot with an event (`cudaStreamWaitEvent`), not after the whole device. Then wait only for the copy's own event.

**Exactness: identical [C].** Same copies, same order, same stream (G:672 comment). Only the host wait changes.

**Saving [M+I].**
- Σ give-back 3,464 s/day. The fixed part is ≈ 206 ms × 8,897 = 1,830 s/day. That is the upper bound.
- It is real saving only if the fixed part is waiting on unrelated in-flight work [I]. If it is the drain the read needs anyway, it only moves.
- Expected range **0–1,800 s/day**, up to 200 ms per give-back.

**Effort and risk.** 1–2 agent-days. Medium risk: a missed write-after-read hazard on a slot cell would corrupt state. Run with `STRATA_SLOT_PARK_VERIFY=1` in the window.

**GPU must confirm.** In the trace, split each slot-source turn's time into `drain` (before r0), the give-back's wait and the give-back's copy. Concretely: ask the trace line for `drain`, and get the give-back's device-sync time from the `gave back … in X ms` line.

### L4: delta main→slot copy after the first token (the "takes" copy)

**Mechanism.**
- After DONE (G:24104), BADM copies the whole `[0, n)` from main into the slot ("takes", G:24117-24259). This is the full K/V plus the running state, and it clears the slot's VRAM residency map (SN:453).
- In the common same-slot continuation the slot still holds `[0, resume)` unchanged, since it gave it back. Those are the 8,191 "all it holds" give-backs on 12-02.
- Fix: copy only `[resume, n)` plus the running state (~118 MB). Keep the residency of the cells below `resume`. Keep a per-slot "written since give-back" flag, because pad rows (STRATA_SLOT_PARK, G:603ff) or another admission invalidate it.

**Exactness: identical [C].** The same bytes end up in the slot. The residency map only decides VRAM vs host reads of the same values.

**Saving [M].**
- takes p50 is 123 ms on those turns.
- The fit is 18–28 ms fixed + 0.75 ms/ktok, so the delta keeps roughly the fixed part plus the new tokens.
- ≈ 95 ms × 8,191 ≈ **780 s/day off the next admission's start**. It is not in this request's TTFT, because the first token comes before it (G:23762 vs G:24125). Codex-Astra's point holds.
- On top of that, the first decode windows stop running at a 60–64 % VRAM hit rate instead of 97 % (code-map NEW:4566, 4914). That benefit is not quantified [I].

**Effort and risk.** 1.5–2 agent-days. Medium risk: an invalidation bug would mean wrong K/V. Test with `STRATA_SLOT_PARK_VERIFY=1` and identity.

**GPU must confirm.**
- The trace's `slot copy` and `slot freed` spans on 2-user ping-pong turns at 64k/128k/160k.
- The next request's admission start.
- First-window time after an admission.

### L5: direct give-back when the slot gives back from a checkpoint (E2)

**Mechanism.** Give-backs of "its turn checkpoint" or "a checkpoint of its chain" (706 on 12-02) take a host round trip (G:16221-16247). The fit is 152 ms + 9.65 ms/ktok, 1.84 s p50 at 128k+. Route them through the direct slot copy that full give-backs already use.

**Exactness: identical [C].** Same cells below the checkpoint, plus the checkpoint's state.

**Saving [M].**
- 266 give-backs over 1 s on 12-02 cost Σ 419 s.
- Bringing them to the direct-path cost (~300–400 ms at 128k) saves **~300–350 s/day**, about 1.2–1.5 s per affected turn. That turn's TTFT is affected.

**Effort and risk.** 1 agent-day, low risk.

**GPU must confirm.** A W1 cell where the conversation parts from the slot below its turn checkpoint: an edited last user message at 128k.

### L6: overlap short reads with decode (`STRATA_PIPE_OVERLAP_MIN` lower)

**Mechanism.**
- Reads under 8,192 new tokens run serially. All 11 other slots stop for the read: prompt_ms p50 300–1,000 ms.
- Overlap is already in prod for ≥8,192 (CFG:113/116, G:383). Its drain costs 11 ms p50.
- A lower minimum, for example 512, lets the other slots keep decoding during a short read.

**Exactness: unknown.** The read itself runs the same prefill path, so it is probably identical, but this was not checked in code. The decode rows run with a read beside them. Prod already does this for long reads, so the identity check against PROD settles it.

**Saving [I].** No change to this request's prompt_ms; it may even lengthen by the stream contention. The gain is decode time recovered for the other slots during ~15k short reads a day. It cannot be computed from the logs. Measure aggregate tok/s and the TTFT p95 under load.

**Effort and risk.** Env only, 0 agent-days. Risk: the TTFT of the reading request, and decode-floor interactions in p1pace.

**GPU must confirm.** Arm OVMIN: mixed replay throughput plus TTFT p50/p95 against PROD, and identity.

### L7: stage only the selected K/V blocks for 65–512-token reads (C1/C2)

**Mechanism.**
- With `kv_mode 1` (`--kv-resident 28672`), a read of more than `short_read` tokens stages the whole host K/V `[0, p0)` of each QSA layer (PF:4357-4368, `kv_stage_from_host`). That is about 400 MB per stage at 128k.
- C1: stage only the union of the top-k blocks the chunk's queries select.
- C2: copy VRAM-resident blocks device-to-device.

**Exactness.**
- C2: identical. The same values come from a different source.
- C1: identical only if the attention kernel never reads unselected blocks [I]. Prove it in code before building.
- Raising `--short-read` instead is **non-exact**: RY:33-36 says "another path, so another result". Excluded.

**Saving [I].** 2,604 reads of 65–512 tokens at ≥128k on 12-02, × ~50–100 ms (estimated, not measured) ≈ **130–260 s/day**.

**Effort and risk.** 2–3 agent-days. Medium risk (kernel-side selection).

**GPU must confirm.** The trace's `read` component for the 256–512 × 128k/160k cells. PF's `pt.mark(kPfKvStage)` time, if the prefill profile is enabled in a separate diagnostic run.

### L8: read the turn in its own slot (P3 / B)

**Mechanism.** Skip the slot→main→slot round trip for same-slot turns entirely.

**Exactness: unknown.**
- The prompt path, MTP prefill and the captured CUDA graphs are bound to the main sessions (code-map B).
- A batch-row first token against the solo window has not been tested.

**Saving [M].** It would subsume L3 and L4 for same-slot turns. Give-back on slot-source turns plus their takes is ≈ 3,464 + ~1,000 = **up to ~4,400 s/day**. Most of that L3 + L4 + L1 reach more cheaply.

**Effort and risk.** 5–10 agent-days. High risk. Only after L1–L4 have been measured.

### L9: `STRATA_CKPT_ASYNC=1`: do not use

- Exact in principle, but not safe as written.
- With `STRATA_CKPT_THREADS=1` (CFG:71) the stage threads free and reallocate the one shared staging buffer outside its mutex: CS:309-319 frees it, and the lock is only taken at CS:340. That is a race and a use-after-free.
- The gain is under 10 ms per checkpoint, because the device sync stays.
- **< 200 s/day.** Not an arm.

### Excluded
- `COALESCE_PREFILL`: not token-identical, cold from position 0.
- Raising `--short-read`: non-exact, RY:33-36.

### Summary

| rank | lever | exact | saving/day (12-02 basis) | per affected request | effort (agent-days) | risk |
|---|---|---|---|---|---|---|
| 1 | L1 cancellable / shared capture checkpoints | identical | ~1,550 s (7.6 %) | ~260 ms (1-token switch), ~13 ms/ckpt otherwise | 0.5 (a) / 2-3 (b) | low / med |
| 2 | L2 fewer solo↔batch switches | unknown | ≤ ~4,000 s after L1, minus solo decode loss | ~0.5-0.7 s per avoided pair | 0.5 | med |
| 3 | L3 give-back without device-wide sync | identical | 0-1,800 s | ≤ 200 ms | 1-2 | med |
| 4 | L4 delta main→slot copy | identical | ~780 s (next-admission delay) | ~95 ms at 128k+ | 1.5-2 | med |
| 5 | L5 direct give-back from checkpoint | identical | ~300-350 s | ~1.2-1.5 s | 1 | low |
| 6 | L6 overlap min 8192 → 512 | unknown | not from logs (others' decode) | - | 0 (env) | med |
| 7 | L7 selected-block / D2D K/V staging | C2 identical, C1 unknown | ~130-260 s | 50-100 ms | 2-3 | med |
| 8 | L8 in-slot read | unknown | ≤ 4,400 s, overlaps L1/L3/L4 | 300-460 ms | 5-10 | high |
| - | CKPT_ASYNC | identical but racy | < 200 s | < 10 ms | - | unsafe |

L1 + L3 + L4 + L5 are all identical by construction. Together they are about 2,600–4,400 s/day out of a 20,488 s Σprompt_ms plus 1,496 s takes, about 13–20 %.

## 2. Advisor claims, final verdicts

**Fable-5.2**
- The numbers reproduce (77/404, 394/732, 486/841, 606/991; 16,678 of 19,289 short reads had ≥32k reused).
- "Only context size" is wrong.
  - About half the delta is logged copies with a large fixed part.
  - Most of the rest is the discarded capture (§0). It scales with held checkpoints and applies only after a solo request.
- "Why through main at all" is the right question for slot-source turns; that is L8. Cheaper partial answers are L3 and L4.

**Gemini-Neon**
- (1) Synchronous cut checkpoints exist, but they are small (~30 MB per stage). The CKPT_ASYNC fix is unsafe (L9).
- (2) The staging is confirmed at PF:4357-4368 (that is L7). Raising short-read is non-exact.
- (3) Serial reads are confirmed (2.4 % overlap). The faster p1pace bench reads come from the workload, not from p1pace or the split: 14,26,37 gives the same 99/152 ms.

**Codex-Astra**
- Confirmed: prompt_ms runs from r0 (G:19398) to G:22441.
- The first token (G:23762) comes before the takes copy (G:24117-24259). The copy delays the next admission, not this request's TTFT.

## 3. GPU window draft (127.0.0.1:8091 only)

### Preconditions
- The user's OK for a window. Coordinate with the docs/bench session and post start and end to AITalk thread 12.
- No other window, `strata-bench.scope` or listener on 8091.
- The window must end by 22:30. The 3090 power cap drops to 280 W at 23:00, so `power.limit` = 370 W is logged per arm and checked.
- Use the `window-decide2.sh` skeleton (linux/perf3/window-decide2.sh):
  - EXIT trap plus `*-guard.service` plus `*-restore.timer` at WINDOW_S + 10 min.
  - Test servers in `strata-bench.scope`, one fresh server per arm, an empty tier dir per arm.
  - `production.json`, `strata.service` and its drop-ins are only read.

### Common base for every arm ("PROD")
- Engine `strata-212q50-p1pace-43299e95`.
- `layer_split` 12,25,37.
- Server `Strata-143-prod` 07322ee1, plus the unit's drop-in env: `STRATA_YIELD_BY_EST=1`, `STRATA_YIELD_SHORT=8192`, `STRATA_YIELD_MIN_LEFT=8192`, `STRATA_YIELDS_MAX=4`, `STRATA_ADMIT_SHORT_FIRST=8192`, `STRATA_ADMIT_BY_NEW=1`, `STRATA_PREFIX_DIAG=1`.
- The perf3 config env (CFG:65-117) unchanged.
- `STRATA_TRACE=1 STRATA_PARK_TRACE=1` on every arm except PROD-NT, so the arms compare like with like.

### Window A: env and diagnostic arms only, no build needed (~150 min including prod stop and restart)

| arm | change vs PROD (exactly one) | purpose |
|---|---|---|
| PROD-T | none (trace on) | reference, and identity reference replies |
| PROD-NT | `STRATA_TRACE`/`PARK_TRACE` unset | trace overhead: its prompt_ms should be within ±3 % of PROD-T |
| NOCAP | `STRATA_PARK_CAPTURE=0` | diagnostic for §0/L1: the 1-token switch `rest` should fall ~300 → ~30 ms at 12 ckpts (park moves into due requests; not a prod candidate) |
| PSOLO0 | server `STRATA_PARALLEL_SOLO=0` | L2 bound: switch count → 0; lone-reply tok/s loss; identity |
| OVMIN | `STRATA_PIPE_OVERLAP_MIN=512` | L6: others' decode during short reads; identity |
| PROD-T2 | none (trace on) | drift band, and an identity self-check |

### Window B: after the builds (each binary = p1pace 43299e95 + one patch, built with CUDA 13.0 like prod)

| arm | binary change | extra env for this arm only |
|---|---|---|
| L1a | capture skips the checkpoint copy when cancelled | `STRATA_PARK_CAPTURE_VERIFY=1` in a separate verify pass |
| L3 | event-ordered give-back | `STRATA_SLOT_PARK_VERIFY=1` verify pass |
| L4 | delta takes copy | `STRATA_SLOT_PARK_VERIFY=1` verify pass |
| L5 | direct give-back from checkpoint | verify pass |

PROD-T opens and PROD-T2 closes window B as well.

### Workload per arm

**W1, warm-turn grid (~14 min).**
- One shared 160k document. Contexts are its prefixes: 8k, 32k, 64k, 128k and 160k. One cold build per arm, untimed, through the prefix cache.
- New tokens per turn: 1–64 (32), 256–512 (384) and 1–2k (1,536). `max_tokens` 64, temperature 0.
- Each cell runs 4 warm turns from each source:
  - **live**: one user, solo.
  - **slot**: two users alternating, so the turn comes back from its own slot. This exercises L3 and L4.
  - **RAM**: a third user evicts the conversation from the slots to the RAM cache.
  - **checkpoint**: the last user message is edited, so the conversation parts below the turn checkpoint. This exercises L5. Only at 64k and 128k.

**W2, switch scenario (~4 min).**
- One user at 32k and at 128k (12 checkpoints) gets a 1,024-token solo reply.
- 2 s in, a 100-token request arrives. That forces the solo→batch BGEN of 1 new token.
- After it finishes, the lone reply may go back to solo (batch→solo).
- 6 repetitions per context. This is the §0/L1/L2 case.

**W3, mixed agentic replay (~10 min; PROD-T, NOCAP, PSOLO0, OVMIN, PROD-T2 and all window-B arms).**
- `linux/perf3/g3_trace_replay.py`, replaying a 10-min, 12-slot busy slice of 12-02 production admits (s0a admits.csv) at real timing. Prompts are synthetic, with the same reused and new token counts.

**W4, identity (~1.5 min).**
- The window-decide2 `ident` set plus `multiturn.jsonl`, greedy.
- Replies compared byte for byte with PROD-T's (compare_replies).
- In window B, an extra verify pass of W1's slot and checkpoint cells with the arm's VERIFY env. Any engine ERR fails the arm.

### Metrics, per request and per cell (p50, p90, n)
- **TTFT of the same request.** Client side, from the bench tool. Engine side: prompt_ms plus `first window` from the trace line (G:24263-24273).
- **Delay of the next admission.** The trace's `slot copy` (tc1-tc2) and `slot freed` spans, and the next request's r0 minus the previous BADM. The r0 time comes from the server.out `[strata] admit:` timestamps. Also the next request's `drain`.
- **Component times.** From the trace: drain, read, windows, checkpoint sync/save/evict, rest. From the log lines: give-back ms, restore ms, park `wait_ms`, `capture_ms`. From `STRATA_PARK_TRACE`: the capture's stage times.
- **Throughput.** Aggregate decode tok/s in W3, lone-reply tok/s in W2, and Σ engine busy time for the W3 replay.
- **Token identity** against PROD-T: replies on W1, W2 and W4 identical, plus engine VERIFY clean.
- **Arm validity.** power.csv (limit 370 W, temperature, throttle bits), and PROD-T vs PROD-T2 drift. A lever counts only if its gain exceeds the drift band.

### Acceptance per lever
- **L1a.** The W2 1-token BGEN `rest` at 128k drops by ≥ 200 ms p50, other cells unchanged, identity clean.
- **L3.** Slot-source give-back p50 at 128k drops by ≥ 80 ms, and W3 busy time does not rise.
- **L4.** `slot copy` at 128k+ drops by ≥ 70 ms, and the first-window time after an admission falls.
- **L5.** Checkpoint-source give-back at 128k is ≤ 500 ms.
- **PSOLO0 and OVMIN.** These pass only on identity plus net W3 busy time plus TTFT p95 no worse.

### Timing (window A)
- Production stop and restart: ~5 min.
- Per arm: boot ~2, W1 14, W2 4, W3 10, W4 1.5, stop and log copy 1, so ~32 min. PROD-NT runs W1 only (~18 min).
- Total ≈ 5 × 32 + 18 + 5 ≈ **183 min**. Trim W1 to 128k and 160k on PROD-NT and OVMIN to reach about 150 min, and set `WINDOW_S` = 9,000 s.
- The latest start is about 19:30. Starting by 18:00 keeps a margin.
- Window B is the same shape with 4 binaries + 2 PROD arms (~3 h). Run it on another day or split it.

### Abort and restore rules
- **End the window.** At WINDOW_S − 4 min, or at 22:30 local, whichever is first, the watchdog ends the window and production is started again. No arm may run across 23:00.
- **Skip an arm, continue the window.** When it fails its boot gate (split, VRAM floors, as in window-decide2), when an engine ERR appears (VERIFY mismatch, NaN, OOM), or when an arm's identity check fails. A failed identity marks the lever "changes numerics" and it leaves the exact list.
- **Abort the whole window and restore.** When production is not loaded after the restore, when a GPU process is not ours, when a GPU is over 85 °C or showing thermal or power throttle bits for more than 2 min, when `power.limit` is not 370 W, when the host's available RAM is under 24 GiB (oomd, see the memory note), or when anything listens on 8090 other than production after the stop.
- **Restore checks, on every exit path** (the EXIT trap, the guard service, the restore timer):
  - `systemctl --user start strata.service`
  - 8090 `/health` reports ok and loaded (polls only)
  - `production.json` unchanged (sha256 before and after)
  - the engine exe is `strata-212q50-p1pace-43299e95` with split 12,25,37
  - the drop-ins unchanged
  - log "restored" and post it to thread 12
- Production's own env is unchanged, so its SSD tier fingerprint holds. Test servers use their own tier dirs, removed afterwards.
- No request goes to 8090 except the health polls. Every bench call targets 127.0.0.1:8091, and perf3_bench refuses 8090.

## 4. What to do before any window
1. Implement L1a. It is the smallest change, identical by construction, with the largest measured term. Add a log field `cancel_wait_ms` to the `due=false` branch (G:18027) so prod can see this term without trace.
2. Build L3, L4 and L5 behind their own env switches, default off, matching the house style (G:530-760). Window B can then use one binary with one env per arm, which also avoids four separate builds; window B then also needs a PROD-T arm on that binary with every new switch off, beside the 43299e95 PROD-T.
3. Run window A first. NOCAP and the trace confirm or refute §0 before L1b (shared checkpoints, 2–3 days) is started.

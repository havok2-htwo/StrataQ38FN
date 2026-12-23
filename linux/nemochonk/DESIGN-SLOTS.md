# Several requests at once on the 4-card NemoChonk pipeline (design, 2026-12-23)

Tree: `Strata-236-slots`, branch `nemochonk-slots`, from 95fa664ef. Nothing here is measured for several requests yet; every speed is a model value.

## Decision
- One window (at most 8 rows) holds rows of ONE conversation. Parallelism = windows of different slots on different cards at the same time.
- All per-conversation state exists once per slot and is switched by pointer (`Engine::bind(slot)`), trunk and MTP graphs included.
- `--slots N` (default 1). With 1, today's code path runs unchanged; that is the way back.
- KV is fixed per slot, allocated at load before `setup_experts`. No elastic KV under a split.
- Phase 2 (own switches): final norm + LM head on the last card, split 12,22,32. Phase 3: two requests per window from the 5th active one on.

## Rules that keep a request's tokens independent of the others
1. A window or prefill chunk never mixes conversations (phase 3 changes this only behind a bit-equality test).
2. Every stage job names its slot and binds it on the stage's own thread. The front thread never sets another stage's fields.
3. Per slot, jobs run in issue order on every stage: window, commit, checkpoint, park. Overtaking happens only between slots.
4. A slot has at most one window in flight; everything read after a window started is per slot (GDP state, ver_fused, commit table, pos, KV, graphs, MTP ring, h_prev, anchors, proxy tail).
5. Shared scratch is dead wherever another slot may run.
6. Chunk cuts depend on the prompt, the resume point and the fixed `--tmax`, never on load.
7. Window length in slot mode never comes from the clock: fixed cost table, acceptance bins start from fixed priors per request.
8. Sampling: one draw per token keyed by (seed, absolute position); a draft is accepted exactly when it equals that draw.
Limit: a different resume point (cache hit or cold) can change low bits, as today. Guarantee: same prompt, same resume point, same tokens.

## Order of work
1. Stage queue (CPU, `ncx_stageq.hpp`), keyed sampling (CPU), server side (slot path for nemochonk).
2. Slot contexts + `bind()` + `slotident`; then overlapping windows (`StageJob`).
3. GPU window: row equality on the 3090s, slots against run-alone, stage timings, chunk 1024/2048, splits.
4. Serve loop with slots (`ncx_serve_slots.inc`), prefill that gives way between blocks (30 % floor), cache across slots.
5. Phase 2 and 3, each judged alone. Comparison value: Merlin (vLLM 0.35) on 4x RTX 3090 without P2P states 438.8 tok/s for 8 streams at 4K, 132.6 for one (220 W, its own bench card).

## Idea for one fast chat: two layouts over one copy of the experts (owner's idea, 2026-12-23; nothing built or measured)
Each card keeps its pipeline quarter in full and additionally 1/4 of every other card's layers, so the engine can switch per step between
pipeline (many chats, reading) and all cards on the same layer (one chat). Taken literally: 7/16 of the model per card (1.75x in total, not 2x).
In this model only the trunk needs the second layout: it is about 9 % of the bytes and about 5/6 of what one token reads (10 of 512 experts
are read per MoE layer). Extra cost then about 0.8 GiB per card. Experts and attention KV stay on their home card.
Deciding unknown: the time of one small all-gather between four cards through pinned host memory (no P2P), about 88 per token.
Test first: a kernel-only latency test with 4 cards (6-12 KB per exchange, mailbox polled inside kernels as in ncx_peer.cu direct mode).

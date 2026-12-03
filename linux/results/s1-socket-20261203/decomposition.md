# S1 socket: per-request decomposition of prompt_ms (prod engine log + decide2 bench)

Stand 2026-12-03. Read-only: nothing restarted, no config touched, no request to 8090, no GPU use; all parsing ran under `nice -n 19 taskset -c 0-31`. Files: `requests.csv` (344,219 rows, one per `strata serve: prompt` line), `parse_requests.py` (the join), `build_csv.py` (timestamps + bench arms), `analyze.py` -> `tables.md` (all tables below).

Labels: **[M]** measured from log lines, **[C]** from code (P = Strata-212q50-p1pace @0783b1fc `src/program/generate.cpp`; the 8b46bbdf binary is Strata-212q50 @85277f09, linux/deploy-v31.sh:18), **[I]** inferred.

## How a request is joined [C]

- `prompt_ms` runs from r0 (P:19398) to P:22441. It does not include the server queue or the drain before the line (`line_drain_ms`, P:18792).
- Lines printed between two `strata serve: prompt` lines belong to the later request. All of the following happen inside its prompt_ms:
  - **park(prev conv)**: `conversation cache: parked … capture=async … wait_ms`. This is park_capture_take at this request's start (P:19882 -> P:18013, printed at P:18110). The `in X ms` value includes `wait_ms`.
  - **slot park flush**: `parked … capture=slot N` for a slot other than this request's admit slot (slot_park_flush, P:19535).
  - **slot->main**: `slot N gave back … in X ms` (copy_from_slot / direct_slot_copy, P:19900-20049).
  - **RAM/tier restore**: `restored T tokens (live|checkpoint) in X ms` (P:20190), plus `conversation tier: restored … from disk` (tier->load, which runs before it).
  - **unlogged rest**: prompt_ms minus the four logged parts above. It holds the read itself (windows or read_part), the checkpoint saves (checkpoint_at, P:22403), lend/refill, syncs, and any work that prints no line.
- **main->slot (after)**: `slot N takes T tokens (copied in X ms)`. It runs from tc0 to tc4 (P:24117-24259) and includes slot_park_put, park_slot, copy_to_slot and the checkpoint copy.
  - It comes after DONE is printed (P:24104), so it is not part of prompt_ms or of this request's first token.
  - It is printed before the prompt line, and the engine starts the next line only after it, so it delays the next admission (Codex-Astra's point holds).
- Timestamps: each prompt total was aligned to the journal's `[strata] admit: total T` lines (s0a admits.csv). All 269,295 admits from 11-09 20:21 on matched. The other 73,972 engine requests (resumes, re-requests after a give-way) got interpolated times.
- Eras by engine start line in the log:
  - 8b46bbdf, split 14,26,37: log lines 5406430-12567703.
  - p1pace-43299e95, split 12,25,37: from log line 12567704 (2026-12-03 03:58:50). This is only 263 whole reads at near-idle load, so its cells are thin.
- Bench: decide2 SPLIT, PRIO1S and SPLIT2 (p1pace, 12,25,37) and NEW and BG2 (p1pace, 14,26,37), each `engine.log`.
- STRATA_TRACE was off everywhere, so the "unlogged rest" cannot be split further from these logs.

## Key results

1. **Fable's numbers reproduce [M]. His explanation is only half right.**
   - On 2026-12-02, prompt_ms p50 with <8k reused vs >=128k reused, for 1-64 / 257-512 / 513-1024 / 1025-2048 new tokens: 71 vs 428, 378 vs 734, 476 vs 844, 575 vs 994 ms.
   - Fable had 77/404, 394/732, 486/841 and 606/991.
   - The context-dependent delta is +356 to +418 ms (p50).
   - The mean delta for 1-64 new is +348 ms. It splits into:
     - slot->main copy: +188 ms
     - RAM restore: -20 ms
     - unlogged rest: +184 ms
     - park: about 0
   - For 257-512 new, the split is +142 slot->main, +120 restore and +65 unlogged.
   - So the logged state copies explain about 50-75 % of the term; the rest is not a logged copy.
   - On top of that, main->slot after the read is 13 vs 162 ms p50. That is outside prompt_ms but blocks the next admission.
2. **The copies are mostly fixed cost, not ms/ktok [M].** Least squares over the 8b week:
   - slot->main = 206 ms + 1.35 ms/ktok (p50 299, p90 573)
   - RAM restore = 172 ms + 1.02 ms/ktok (p50 286)
   - main->slot = 18 ms + 0.76 ms/ktok (p50 107)
   - Fable's "~2.2 ms/1k" only holds as an average at ~150k.
   - Even <8k gave-backs cost 150 ms p50 (1-64 new, slot source).
   - [C] copy_from_slot / direct_slot_copy run cudaDeviceSynchronize on each device (P:16228-16247, P:16095ff), and STRATA_SLOT_COPY_DIRECT=1 is set in prod. [I] The fixed ~150-200 ms is most likely waiting for the pipelined decode windows in flight on the GPUs, not bytes moved.
   - The p1pace bench (light, short contexts) gives slot->main p50 79 ms.
3. **The unlogged context term tracks held checkpoints, not context [M].**
   - Warm reads of 1-64 tokens from the live main session (16,965 rows) fit: unlogged = 17 + 26.9 ms × checkpoints held − 0.14 ms/ktok.
   - Per checkpoint count, the p50 is the same below and above 32k: 1 ckpt 47 ms, 6 → 171, 9 → 249, 12 → 307-327.
   - The step from 47 to ~310 ms between 8k and 44k is only the checkpoint count reaching its cap of 12 (`--prompt-cache 12`). Above that it is flat or slightly falling with context.
   - The same slope shows in the p1pace bench (11k/2 ckpt 71 ms, 15k/4 → 118, 19.7k/6 → 168) and in p1pace prod (12 ckpt → 295-304). **p1pace does not change it.**
   - [I] Something in r0..P:22441 costs ~25 ms per held checkpoint and prints no line.
   - Ruled out by the data: slot_chain_settle (P:17954; rows without it show the same slope).
   - Candidates: park_capture_take with due=false (P:18013-18035, cancel + park_threads.wait(), no log line) waiting for the background capture of the previous turn (live + all checkpoints); checkpoint pool churn; checkpoint_at sync/save/evict.
   - Needs one STRATA_TRACE bench run (the trace line splits read/windows/ckpt sync/save/evict/rest, P:24263-24273).
4. **Shares of total prompt_ms per day [M]** (prod, whole reads; table below):
   - slot->main: 22-29 % on 11-26..11-29, then 16-17 % on 11-30..12-02.
   - RAM/tier restore: 4-8 %.
   - park: 0-2 %.
   - Unlogged rest: 65-77 %.
   - main->slot after the read adds another 7-11 % on top (not inside prompt_ms).
   - On 12-02 the logged copies (slot->main 3464 s + restore 980 s + park 235 s + main->slot 1496 s) were 6174 s, **286 ms per request** over 21,625 requests.
   - 16,678 of 19,289 reads with ≤2048 new tokens had ≥32k reused (Fable: ~14k of ~18.7k).
5. **Gemini's p1pace claims are partly confirmed, but not as a p1pace or split effect [M].**
   - Bench cold reads: 1-64 new p50 99 ms; 65-512 new p50 152 ms.
   - The same p1pace engine with split **14,26,37** in the same window gives the same numbers (99 / 152). The gain is therefore neither split 12,25,37 nor p1pace; it comes from the bench workload (short synthetic prompts, 1 checkpoint).
   - Prod cold reads: 8b week 166 ms (n=26) / 363 ms (n=1150). p1pace prod: 103 (n=2) / 346 (n=8).
   - Overlap (Gemini point 3) is confirmed: in the 8b week only 2.4 % of reads overlapped (4169 of 171,613), all of them with ≥8192 new tokens (STRATA_PIPE_OVERLAP_MIN=8192 in the prod config). Overlap drain p50 is 11 ms, p90 17 ms.
   - STRATA_CKPT_ASYNC is not in the prod env (config check) [C]. The synchronous checkpoint cost cannot be separated without trace.
6. **Park inside prompt_ms in the p1pace era [M].**
   - At near-idle load most requests are solo, and the previous conversation's async capture is taken at the next request's start. Park p50 is 160-242 ms in warm 64k+ cells, and wait_ms reaches 850 ms (log tail).
   - In the 8b era (batch admissions, the slot parks with its reply) park was ~0.
7. **Token-identity.**
   - Every lever named here (skip the slot->main round trip by reading in the slot, async or deferred copies, CKPT_ASYNC, not waiting on a discarded capture) moves the same bytes or skips copies. [I] Token-identical by construction, to be verified with the usual parity check.
   - COALESCE_PREFILL stays excluded.

---

# Tables (analyze.py output)

## Populations

- 8b46bbdf prod 11-26..12-03 03:58: 171613 whole reads; source {'slot': 96422, 'ram': 31960, 'live': 31795, 'cold': 11025, 'tier': 411}; kind {'batch': 135386, 'solo': 36227}
- p1pace prod 12-03 03:58..: 263 whole reads; source {'cold': 111, 'live': 98, 'ram': 38, 'slot': 16}; kind {'solo': 231, 'batch': 32}
- p1pace bench split 12,25,37 (SPLIT, PRIO1S, SPLIT2): 517 whole reads; source {'cold': 383, 'live': 29, 'slot': 50, 'ram': 55}; kind {'solo': 79, 'batch': 438}
- p1pace bench split 14,26,37 (NEW, BG2): 313 whole reads; source {'cold': 235, 'live': 16, 'slot': 32, 'ram': 30}; kind {'solo': 53, 'batch': 260}

## Per cell (ms): p50/p90 of each component, inside prompt_ms unless marked "after"

#### 8b46bbdf era, prod, 2026-11-26 .. 2026-12-03 03:58 (split 14,26,37)

| new \ reused | n | prompt p50/p90 | park(prev conv) p50/p90 | slot park flush p50/p90 | slot->main p50/p90 | RAM/tier restore p50/p90 | unlogged rest p50/p90 | main->slot (after) p50/p90 [n] | mean prompt = park + slotpark + s->m + restore + unlogged |
|---|---|---|---|---|---|---|---|---|---|
| 1-64 \ <8k | 2398 | 79/408 | 0.0/0.0 | 0.0/0.0 | 0.0/225 | 0.0/170 | 36/198 | 13/48 [1596] | 161 = 5.1 + 0.0 + 64 + 41 + 50 |
| 1-64 \ 8-32k | 1697 | 180/491 | 0.0/0.0 | 0.0/0.0 | 0.0/354 | 0.0/0.0 | 96/234 | 33/159 [924] | 240 = 1.7 + 0.2 + 117 + 19 + 102 |
| 1-64 \ 32-64k | 5614 | 329/560 | 0.0/0.0 | 0.0/0.0 | 153/409 | 0.0/0.0 | 213/332 | 60/90 [3131] | 370 = 0.4 + 0.1 + 169 + 4.9 + 196 |
| 1-64 \ 64-128k | 12130 | 385/648 | 0.0/0.0 | 0.0/0.0 | 213/447 | 0.0/0.0 | 297/346 | 96/124 [6903] | 434 = 0.2 + 0.1 + 195 + 8.2 + 230 |
| 1-64 \ >=128k | 16608 | 484/841 | 0.0/0.0 | 0.0/0.0 | 288/597 | 0.0/0.0 | 292/362 | 162/200 [9515] | 514 = 0.5 + 0.0 + 259 + 9.5 + 245 |
| 65-256 \ <8k | 234 | 186/412 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 182/364 | 3.4/4.7 [224] | 253 = 0.6 + 0.0 + 5.8 + 5.1 + 242 |
| 65-256 \ 8-32k | 257 | 492/920 | 0.0/47 | 0.0/0.0 | 0.0/372 | 0.0/178 | 384/576 | 24/65 [192] | 555 = 13 + 0.1 + 121 + 39 + 382 |
| 65-256 \ 32-64k | 2071 | 507/795 | 0.0/0.0 | 0.0/0.0 | 182/265 | 0.0/214 | 322/532 | 48/59 [1769] | 555 = 6.7 + 0.2 + 164 + 42 + 342 |
| 65-256 \ 64-128k | 4968 | 556/769 | 0.0/0.0 | 0.0/0.0 | 221/287 | 0.0/253 | 334/544 | 86/108 [4116] | 586 = 1.2 + 0.3 + 176 + 45 + 363 |
| 65-256 \ >=128k | 7289 | 677/880 | 0.0/0.0 | 0.0/0.0 | 302/389 | 0.0/318 | 352/542 | 148/180 [6284] | 693 = 1.0 + 0.2 + 245 + 55 + 392 |
| 257-512 \ <8k | 976 | 392/644 | 0.0/1.5 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 377/619 | 4.1/8.6 [761] | 443 = 19 + 0.0 + 1.1 + 2.5 + 420 |
| 257-512 \ 8-32k | 342 | 638/950 | 0.0/84 | 0.0/0.0 | 0.0/404 | 0.0/195 | 412/578 | 25/36 [250] | 646 = 20 + 0.0 + 143 + 54 + 429 |
| 257-512 \ 32-64k | 4567 | 541/797 | 0.0/0.0 | 0.0/0.0 | 175/252 | 0.0/226 | 342/547 | 48/59 [3913] | 602 = 4.7 + 0.1 + 145 + 65 + 388 |
| 257-512 \ 64-128k | 11265 | 599/819 | 0.0/0.0 | 0.0/0.0 | 208/281 | 0.0/280 | 355/554 | 87/109 [9509] | 641 = 4.0 + 0.2 + 151 + 83 + 403 |
| 257-512 \ >=128k | 18122 | 734/940 | 0.0/0.0 | 0.0/0.0 | 279/374 | 0.0/355 | 398/590 | 148/179 [15547] | 758 = 4.4 + 0.3 + 207 + 102 + 444 |
| 513-1024 \ <8k | 3107 | 441/700 | 0.0/62 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 423/681 | 4.8/12 [2319] | 488 = 25 + 0.0 + 1.0 + 1.6 + 461 |
| 513-1024 \ 8-32k | 396 | 660/1014 | 0.0/62 | 0.0/0.0 | 0.0/366 | 0.0/188 | 525/681 | 24/52 [275] | 708 = 17 + 0.0 + 101 + 53 + 537 |
| 513-1024 \ 32-64k | 3884 | 639/928 | 0.0/0.0 | 0.0/0.0 | 177/247 | 0.0/222 | 464/655 | 48/59 [3404] | 706 = 4.6 + 0.0 + 148 + 55 + 498 |
| 513-1024 \ 64-128k | 9963 | 708/982 | 0.0/0.0 | 0.0/0.0 | 215/297 | 0.0/267 | 506/680 | 87/108 [8467] | 785 = 6.2 + 0.4 + 191 + 63 + 524 |
| 513-1024 \ >=128k | 15946 | 857/1130 | 0.0/0.0 | 0.0/0.0 | 289/390 | 0.0/338 | 550/747 | 148/180 [13963] | 934 = 5.8 + 0.3 + 276 + 74 + 577 |
| 1025-2048 \ <8k | 3959 | 520/827 | 0.0/64 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 503/788 | 6.3/34 [2482] | 580 = 28 + 0.0 + 0.5 + 0.5 + 551 |
| 1025-2048 \ 8-32k | 576 | 840/1199 | 0.0/109 | 0.0/0.0 | 0.0/388 | 0.0/191 | 655/836 | 25/85 [387] | 871 = 28 + 0.0 + 109 + 52 + 682 |
| 1025-2048 \ 32-64k | 4083 | 812/1350 | 0.0/0.0 | 0.0/0.0 | 174/642 | 0.0/225 | 635/824 | 50/60 [3566] | 904 = 12 + 0.6 + 183 + 65 + 643 |
| 1025-2048 \ 64-128k | 8003 | 860/1396 | 0.0/0.0 | 0.0/0.0 | 215/362 | 0.0/269 | 650/847 | 86/108 [7012] | 968 = 9.6 + 0.3 + 233 + 66 + 659 |
| 1025-2048 \ >=128k | 11470 | 1014/1788 | 0.0/0.0 | 0.0/0.0 | 290/572 | 0.0/339 | 723/961 | 148/181 [10288] | 1193 = 10 + 0.3 + 368 + 76 + 739 |
| 2049-8192 \ <8k | 2156 | 1170/1543 | 0.0/9.8 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 1156/1509 | 8.4/13 [1660] | 1160 = 20 + 0.3 + 0.7 + 0.5 + 1139 |
| 2049-8192 \ 8-32k | 1285 | 1308/1953 | 0.0/1.5 | 0.0/0.0 | 0.0/421 | 0.0/196 | 1121/1754 | 24/36 [896] | 1370 = 13 + 0.0 + 92 + 69 + 1196 |
| 2049-8192 \ 32-64k | 3216 | 1395/2052 | 0.0/0.0 | 0.0/0.0 | 159/665 | 0.0/230 | 1107/1710 | 50/61 [2791] | 1454 = 9.1 + 0.1 + 190 + 77 + 1178 |
| 2049-8192 \ 64-128k | 4591 | 1450/2301 | 0.0/0.0 | 0.0/0.0 | 210/1051 | 0.0/275 | 1100/1698 | 84/109 [4087] | 1577 = 15 + 0.3 + 302 + 84 + 1175 |
| 2049-8192 \ >=128k | 4901 | 1642/3099 | 0.0/0.0 | 0.0/0.0 | 284/1817 | 0.0/350 | 1209/1847 | 145/179 [4531] | 1885 = 14 + 0.2 + 480 + 103 + 1288 |

#### 8b46bbdf era, prod, 2026-12-02 only (Fable's day)

| new \ reused | n | prompt p50/p90 | park(prev conv) p50/p90 | slot park flush p50/p90 | slot->main p50/p90 | RAM/tier restore p50/p90 | unlogged rest p50/p90 | main->slot (after) p50/p90 [n] | mean prompt = park + slotpark + s->m + restore + unlogged |
|---|---|---|---|---|---|---|---|---|---|
| 1-64 \ <8k | 527 | 71/408 | 0.0/0.0 | 0.0/0.0 | 0.0/244 | 0.0/80 | 36/171 | 13/62 [329] | 145 = 5.1 + 0.0 + 65 + 23 + 52 |
| 1-64 \ 8-32k | 547 | 176/509 | 0.0/0.0 | 0.0/0.0 | 0.0/348 | 0.0/0.0 | 96/226 | 32/143 [288] | 237 = 2.1 + 0.0 + 119 + 18 + 98 |
| 1-64 \ 32-64k | 1121 | 323/557 | 0.0/0.0 | 0.0/0.0 | 0.0/402 | 0.0/0.0 | 206/327 | 65/131 [567] | 358 = 0.0 + 0.0 + 168 + 0.8 + 189 |
| 1-64 \ 64-128k | 2443 | 332/633 | 0.0/0.0 | 0.0/0.0 | 0.0/447 | 0.0/0.0 | 297/328 | 98/127 [1261] | 411 = 0.0 + 0.0 + 191 + 2.5 + 217 |
| 1-64 \ >=128k | 3323 | 428/843 | 0.0/0.0 | 0.0/0.0 | 0.0/580 | 0.0/0.0 | 292/341 | 162/200 [1740] | 493 = 0.7 + 0.0 + 253 + 2.9 + 236 |
| 65-256 \ <8k | 17 | 208/212 | 0.0/1.3 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 207/211 | 11/25 [8] | 224 = 0.6 + 0.0 + 14 + 0.0 + 210 |
| 65-256 \ 8-32k | 47 | 449/957 | 0.0/1.6 | 0.0/0.0 | 0.0/414 | 0.0/122 | 369/580 | 23/72 [38] | 526 = 6.0 + 0.0 + 119 + 28 + 373 |
| 65-256 \ 32-64k | 191 | 558/865 | 0.0/2.5 | 0.0/0.0 | 0.0/222 | 0.0/229 | 436/579 | 52/58 [112] | 601 = 22 + 0.4 + 105 + 47 + 426 |
| 65-256 \ 64-128k | 619 | 564/808 | 0.0/0.0 | 0.0/0.0 | 0.0/284 | 0.0/253 | 481/572 | 93/109 [344] | 634 = 3.0 + 0.0 + 131 + 45 + 455 |
| 65-256 \ >=128k | 792 | 672/887 | 0.0/0.0 | 0.0/0.0 | 229/381 | 0.0/330 | 456/555 | 147/179 [581] | 690 = 1.2 + 0.0 + 183 + 71 + 436 |
| 257-512 \ <8k | 188 | 378/620 | 0.0/1.3 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 370/616 | 4.3/16 [150] | 417 = 4.1 + 0.0 + 3.9 + 4.1 + 405 |
| 257-512 \ 8-32k | 49 | 755/1072 | 0.0/99 | 0.0/0.0 | 0.0/465 | 0.0/194 | 457/591 | 24/31 [33] | 732 = 35 + 0.0 + 174 + 47 + 476 |
| 257-512 \ 32-64k | 334 | 578/817 | 0.0/1.5 | 0.0/0.0 | 0.0/212 | 0.0/229 | 454/584 | 51/59 [185] | 620 = 18 + 0.0 + 101 + 59 + 443 |
| 257-512 \ 64-128k | 1073 | 584/819 | 0.0/1.3 | 0.0/0.0 | 0.0/259 | 0.0/286 | 458/578 | 91/110 [601] | 627 = 9.9 + 0.0 + 92 + 81 + 443 |
| 257-512 \ >=128k | 1812 | 734/938 | 0.0/1.4 | 0.0/0.0 | 0.0/359 | 0.0/369 | 481/591 | 153/180 [1212] | 750 = 10 + 0.0 + 146 + 125 + 469 |
| 513-1024 \ <8k | 574 | 476/719 | 0.0/53 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 456/686 | 5.4/11 [444] | 529 = 35 + 0.0 + 1.4 + 4.4 + 488 |
| 513-1024 \ 8-32k | 88 | 666/1017 | 0.0/63 | 0.0/0.0 | 0.0/358 | 0.0/190 | 528/689 | 22/52 [58] | 711 = 26 + 0.0 + 80 + 53 + 552 |
| 513-1024 \ 32-64k | 319 | 682/866 | 0.0/0.0 | 0.0/0.0 | 0.0/203 | 0.0/230 | 588/667 | 51/59 [216] | 718 = 11 + 0.0 + 89 + 60 + 559 |
| 513-1024 \ 64-128k | 1001 | 698/966 | 0.0/0.0 | 0.0/0.0 | 0.0/272 | 0.0/265 | 589/701 | 88/109 [685] | 768 = 11 + 0.0 + 135 + 63 + 558 |
| 513-1024 \ >=128k | 1654 | 844/1062 | 0.0/0.0 | 0.0/0.0 | 251/372 | 0.0/338 | 622/735 | 150/180 [1238] | 879 = 7.3 + 0.0 + 196 + 79 + 596 |
| 1025-2048 \ <8k | 467 | 575/892 | 0.0/93 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 544/799 | 6.3/14 [341] | 635 = 44 + 0.0 + 4.0 + 3.8 + 583 |
| 1025-2048 \ 8-32k | 107 | 870/1200 | 0.0/1.8 | 0.0/0.0 | 0.0/391 | 0.0/195 | 709/844 | 24/85 [73] | 897 = 8.7 + 0.0 + 106 + 68 + 714 |
| 1025-2048 \ 32-64k | 347 | 866/1240 | 0.0/181 | 0.0/0.0 | 0.0/265 | 0.0/226 | 696/846 | 54/62 [235] | 905 = 35 + 0.0 + 119 + 55 + 696 |
| 1025-2048 \ 64-128k | 687 | 839/1178 | 0.0/0.0 | 0.0/0.0 | 0.0/284 | 0.0/252 | 703/856 | 87/110 [462] | 916 = 18 + 0.0 + 156 + 47 + 695 |
| 1025-2048 \ >=128k | 962 | 994/1436 | 0.0/0.0 | 0.0/0.0 | 0.0/379 | 0.0/333 | 758/978 | 149/179 [701] | 1121 = 25 + 0.0 + 250 + 75 + 771 |
| 2049-8192 \ <8k | 479 | 1272/1627 | 0.0/1.5 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 1243/1598 | 9.4/15 [351] | 1236 = 20 + 0.0 + 2.8 + 0.9 + 1212 |
| 2049-8192 \ 8-32k | 206 | 1402/1962 | 0.0/1.3 | 0.0/0.0 | 0.0/447 | 40/196 | 1181/1684 | 24/38 [142] | 1426 = 12 + 0.0 + 111 + 68 + 1235 |
| 2049-8192 \ 32-64k | 281 | 1472/2164 | 0.0/1.4 | 0.0/0.0 | 0.0/717 | 0.0/230 | 1187/1867 | 53/61 [202] | 1521 = 13 + 0.0 + 145 + 89 + 1274 |
| 2049-8192 \ 64-128k | 344 | 1513/2447 | 0.0/284 | 0.0/0.0 | 0.0/1099 | 0.0/274 | 1152/1781 | 91/112 [221] | 1637 = 53 + 0.0 + 252 + 100 + 1232 |
| 2049-8192 \ >=128k | 298 | 1560/2964 | 0.0/0.0 | 0.0/0.0 | 0.0/1791 | 0.0/343 | 1197/1763 | 141/179 [235] | 1767 = 31 + 0.0 + 353 + 128 + 1255 |

#### p1pace era, prod, 2026-12-03 03:58 .. (split 12,25,37; near-idle load)

| new \ reused | n | prompt p50/p90 | park(prev conv) p50/p90 | slot park flush p50/p90 | slot->main p50/p90 | RAM/tier restore p50/p90 | unlogged rest p50/p90 | main->slot (after) p50/p90 [n] | mean prompt = park + slotpark + s->m + restore + unlogged |
|---|---|---|---|---|---|---|---|---|---|
| 1-64 \ <8k | 18 | 148/477 | 0.0/218 | 0.0/0.0 | 0.0/25 | 97/222 | 38/102 | 18/18 [3] | 201 = 50 + 0.1 + 13 + 86 + 52 |
| 1-64 \ 32-64k | 12 | 218/270 | 0.0/0.0 | 0.0/0.0 | 100/267 | 0.0/0.0 | 152/223 | 58/60 [6] | 236 = 0.0 + 0.0 + 120 + 0.0 + 116 |
| 65-256 \ 64-128k | 5 | 661/852 | 239/406 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 440/452 | - | 711 = 288 + 0.0 + 0.0 + 0.0 + 423 |
| 257-512 \ <8k | 8 | 342/368 | 1.1/21 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 307/367 | 22/23 [2] | 315 = 9.0 + 0.0 + 0.0 + 0.0 + 306 |
| 257-512 \ 32-64k | 7 | 363/481 | 1.4/61 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 360/415 | - | 397 = 23 + 0.0 + 0.0 + 0.0 + 375 |
| 513-1024 \ <8k | 34 | 362/712 | 1.2/234 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 361/481 | 10/14 [3] | 464 = 61 + 0.0 + 8.1 + 0.0 + 394 |
| 513-1024 \ 64-128k | 7 | 706/825 | 160/212 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 616/649 | - | 718 = 110 + 0.0 + 0.0 + 0.0 + 608 |
| 1025-2048 \ <8k | 36 | 448/826 | 1.1/224 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 448/569 | 20/32 [2] | 535 = 71 + 0.0 + 0.0 + 0.0 + 464 |
| 1025-2048 \ 8-32k | 5 | 640/766 | 1.4/1.6 | 0.0/0.0 | 0.0/0.0 | 73/100 | 628/669 | - | 683 = 1.2 + 0.0 + 0.0 + 53 + 629 |
| 1025-2048 \ 32-64k | 11 | 839/944 | 171/221 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 659/690 | - | 808 = 145 + 0.0 + 0.0 + 10 + 653 |
| 1025-2048 \ 64-128k | 13 | 945/1041 | 242/282 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 693/784 | - | 922 = 209 + 0.0 + 0.0 + 0.0 + 713 |
| 2049-8192 \ <8k | 18 | 1052/1469 | 0.6/60 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 1050/1443 | 9.6/12 [5] | 1144 = 26 + 0.0 + 0.0 + 0.0 + 1118 |
| 2049-8192 \ 32-64k | 14 | 1420/1674 | 1.2/1.6 | 0.0/0.0 | 0.0/0.0 | 89/93 | 1391/1673 | - | 1411 = 1.3 + 0.0 + 0.0 + 52 + 1358 |
| 2049-8192 \ 64-128k | 13 | 1193/1775 | 1.6/212 | 0.0/0.0 | 0.0/0.0 | 0.0/126 | 1039/1673 | - | 1358 = 133 + 0.0 + 0.0 + 38 + 1186 |

#### p1pace bench decide2, split 12,25,37 (SPLIT + PRIO1S + SPLIT2, loaded)

| new \ reused | n | prompt p50/p90 | park(prev conv) p50/p90 | slot park flush p50/p90 | slot->main p50/p90 | RAM/tier restore p50/p90 | unlogged rest p50/p90 | main->slot (after) p50/p90 [n] | mean prompt = park + slotpark + s->m + restore + unlogged |
|---|---|---|---|---|---|---|---|---|---|
| 1-64 \ <8k | 79 | 92/194 | 0.0/0.0 | 0.0/0.0 | 0.0/78 | 0.0/0.0 | 85/188 | 4.7/12 [48] | 92 = 3.3 + 0.0 + 11 + 0.0 + 77 |
| 1-64 \ 8-32k | 9 | 125/169 | 0.0/0.0 | 0.0/0.5 | 93/136 | 0.0/0.0 | 21/128 | 69/72 [4] | 123 = 0.0 + 0.3 + 71 + 0.0 + 52 |
| 65-256 \ <8k | 178 | 149/169 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 149/169 | 2.0/4.6 [158] | 155 = 0.0 + 0.0 + 0.0 + 0.0 + 155 |
| 257-512 \ <8k | 45 | 210/340 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 210/340 | 4.7/5.9 [36] | 234 = 0.1 + 0.3 + 0.0 + 0.0 + 234 |
| 1025-2048 \ <8k | 64 | 385/389 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 385/389 | 4.0/5.7 [62] | 382 = 0.0 + 0.0 + 0.0 + 0.0 + 382 |
| 2049-8192 \ <8k | 10 | 1194/1352 | 0.0/0.0 | 0.0/0.1 | 10/40 | 0.0/0.0 | 1161/1315 | 13/14 [10] | 971 = 0.0 + 0.1 + 19 + 0.0 + 952 |
| 2049-8192 \ 8-32k | 64 | 919/979 | 0.0/0.0 | 0.0/1.1 | 0.0/100 | 78/107 | 836/871 | 17/22 [61] | 912 = 0.0 + 0.3 + 18 + 61 + 833 |

#### p1pace bench decide2, split 14,26,37 (NEW + BG2)

| new \ reused | n | prompt p50/p90 | park(prev conv) p50/p90 | slot park flush p50/p90 | slot->main p50/p90 | RAM/tier restore p50/p90 | unlogged rest p50/p90 | main->slot (after) p50/p90 [n] | mean prompt = park + slotpark + s->m + restore + unlogged |
|---|---|---|---|---|---|---|---|---|---|
| 1-64 \ <8k | 74 | 98/180 | 0.0/0.0 | 0.0/0.0 | 0.0/77 | 0.0/0.0 | 90/165 | 3.0/20 [43] | 93 = 3.8 + 0.0 + 9.9 + 0.0 + 79 |
| 1-64 \ 8-32k | 6 | 126/138 | 0.0/0.0 | 0.0/0.0 | 60/128 | 0.0/65 | 16/53 | 69/72 [3] | 108 = 0.0 + 0.0 + 63 + 22 + 24 |
| 65-256 \ <8k | 87 | 148/172 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 148/172 | 2.0/3.3 [79] | 152 = 0.0 + 0.0 + 0.0 + 0.0 + 152 |
| 257-512 \ <8k | 32 | 209/343 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 209/343 | 3.5/5.4 [27] | 234 = 0.1 + 0.0 + 0.0 + 0.0 + 234 |
| 1025-2048 \ <8k | 32 | 393/398 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 0.0/0.0 | 393/398 | 4.0/4.9 [31] | 390 = 0.0 + 0.0 + 0.0 + 0.0 + 390 |
| 2049-8192 \ <8k | 9 | 1139/1202 | 0.0/0.0 | 0.0/0.2 | 0.0/1.0 | 0.0/0.0 | 1138/1201 | 11/14 [9] | 1030 = 0.0 + 0.1 + 0.6 + 0.0 + 1030 |
| 2049-8192 \ 8-32k | 32 | 989/1051 | 0.0/0.0 | 0.0/0.0 | 0.0/112 | 77/102 | 898/958 | 17/22 [32] | 983 = 0.0 + 0.1 + 20 + 61 + 901 |

## Share of total prompt_ms per component, per day (prod)

#### all whole reads

| day | requests | sum prompt_ms (s) | park | slot park flush | slot->main | RAM/tier restore | logged total | unlogged | main->slot after (s, % of prompt) |
|---|---|---|---|---|---|---|---|---|---|
| 2026-11-26 | 30318 | 33585 | 0.0% | 0.0% | 22.6% | 6.5% | 29.2% | 70.8% | 3143 (9.4%) |
| 2026-11-27 | 26811 | 27621 | 0.3% | 0.0% | 22.2% | 7.7% | 30.2% | 69.8% | 2557 (9.3%) |
| 2026-11-28 | 27862 | 24364 | 0.5% | 0.0% | 27.9% | 5.7% | 34.1% | 65.9% | 2616 (10.7%) |
| 2026-11-29 | 25539 | 23006 | 0.4% | 0.0% | 28.6% | 6.2% | 35.2% | 64.8% | 2434 (10.6%) |
| 2026-11-30 | 20592 | 18518 | 1.7% | 0.0% | 17.5% | 4.1% | 23.3% | 76.7% | 1323 (7.1%) |
| 2026-12-01 | 18270 | 16396 | 1.8% | 0.0% | 16.4% | 4.9% | 23.0% | 77.0% | 1134 (6.9%) |
| 2026-12-02 | 21625 | 20418 | 1.1% | 0.0% | 17.0% | 4.8% | 22.9% | 77.1% | 1496 (7.3%) |
| 2026-12-03 | 859 | 1010 | 3.4% | 0.0% | 4.6% | 2.4% | 10.5% | 89.5% | 13 (1.3%) |

## Copy costs per 1k tokens (least squares ms = a + b * ktok), prod 8b46bbdf week / p1pace prod / bench 12,25,37
- 8b week slot->main (gave back): n=96422 ms = 206.3 + 1.35/ktok; p50 299 p90 573
- 8b week RAM restore: n=32371 ms = 171.9 + 1.02/ktok; p50 286 p90 430
- 8b week main->slot (takes, after): n=135386 ms = 17.6 + 0.76/ktok; p50 107 p90 173
- p1pace prod slot->main (gave back): n=16 ms = 247.2 + 1.73/ktok; p50 254 p90 759
- p1pace prod RAM restore: n=38 ms = 94.7 + 0.78/ktok; p50 100 p90 235
- p1pace prod main->slot (takes, after): n=32 ms = 9.6 + 0.85/ktok; p50 22 p90 78
- bench 12,25,37 slot->main (gave back): n=50 ms = 80.7 + -0.46/ktok; p50 79 p90 128
- bench 12,25,37 RAM restore: n=55 ms = 66.3 + 0.77/ktok; p50 85 p90 111
- bench 12,25,37 main->slot (takes, after): n=438 ms = 4.1 + 0.78/ktok; p50 4 p90 22

## Fable check: 2026-12-02, p50 prompt_ms by new x reused (<8k vs >=128k), and what the logged copies explain

| new | n <8k | prompt p50 <8k | n >=128k | prompt p50 >=128k | delta p50 | delta mean prompt | delta mean park | delta mean slot park | delta mean s->m | delta mean restore | delta mean unlogged | main->slot after p50 <8k / >=128k |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1-64 | 527 | 71 | 3323 | 428 | 357 | 348 | -4.4 | 0.0 | 188 | -20 | 184 | 13 / 162 |
| 65-256 | 17 | 208 | 792 | 672 | 464 | 466 | 0.6 | 0.0 | 169 | 71 | 226 | 11 / 147 |
| 257-512 | 188 | 378 | 1812 | 734 | 356 | 333 | 6.0 | 0.0 | 142 | 120 | 65 | 4.3 / 153 |
| 513-1024 | 574 | 476 | 1654 | 844 | 369 | 350 | -28 | 0.0 | 195 | 75 | 108 | 5.4 / 150 |
| 1025-2048 | 467 | 575 | 962 | 994 | 418 | 486 | -19 | 0.0 | 246 | 71 | 188 | 6.3 / 149 |

## 1-64 new tokens by source (8b week): p50 prompt and components

| source | reused | n | prompt p50/p90 | park p50 | s->m p50/p90 | restore p50/p90 | unlogged p50/p90 | main->slot after p50/p90 |
|---|---|---|---|---|---|---|---|---|
| cold | <8k | 26 | 166/254 | 0.0 | 0.0/0.0 | 0.0/0.0 | 166/242 | 3.1/4.6 |
| live | <8k | 831 | 47/52 | 0.0 | 0.0/0.0 | 0.0/0.0 | 47/51 | 13/123 |
| live | 8-32k | 759 | 125/247 | 0.0 | 0.0/0.0 | 0.0/0.0 | 124/246 | 34/199 |
| live | 32-64k | 2569 | 313/339 | 0.0 | 0.0/0.0 | 0.0/0.0 | 313/339 | 63/121 |
| live | 64-128k | 5414 | 311/364 | 0.0 | 0.0/0.0 | 0.0/0.0 | 311/364 | 101/129 |
| live | >=128k | 7392 | 298/345 | 0.0 | 0.0/0.0 | 0.0/0.0 | 298/344 | 167/204 |
| slot | <8k | 906 | 160/444 | 0.0 | 150/373 | 0.0/0.0 | 1.5/187 | 5.2/23 |
| slot | 8-32k | 812 | 264/561 | 0.0 | 225/415 | 0.0/0.0 | 4.6/215 | 30/40 |
| slot | 32-64k | 2925 | 440/608 | 0.0 | 318/485 | 0.0/0.0 | 81/297 | 50/60 |
| slot | 64-128k | 6371 | 523/690 | 0.0 | 372/486 | 0.0/0.0 | 148/314 | 84/106 |
| slot | >=128k | 8769 | 663/911 | 0.0 | 496/644 | 0.0/0.0 | 215/358 | 147/181 |
| ram | <8k | 635 | 203/460 | 0.0 | 0.0/0.0 | 164/295 | 38/238 | 13/25 |
| ram | 8-32k | 70 | 326/586 | 0.0 | 0.0/0.0 | 171/290 | 127/256 | 32/69 |
| ram | 32-64k | 120 | 492/759 | 0.0 | 0.0/0.0 | 215/303 | 271/508 | 48/59 |
| ram | 64-128k | 345 | 646/801 | 0.0 | 0.0/0.0 | 267/445 | 338/507 | 86/107 |
| ram | >=128k | 446 | 712/884 | 0.0 | 0.0/0.0 | 333/469 | 355/514 | 148/176 |
| tier | 8-32k | 56 | 412/662 | 0.0 | 0.0/0.0 | 347/534 | 43/214 | 32/86 |

## Gemini check: cold reads (reused 0), prompt_ms p50 / p90 [n]

| new | 8b prod week | 8b prod 12-02 | p1pace prod | bench 12,25,37 | bench 14,26,37 (p1pace) |
|---|---|---|---|---|---|
| 1-64 | 166 / 254 [26] | 166 / 254 [26] | 103 / 105 [2] | 99 / 195 [44] | 99 / 196 [50] |
| 65-512 | 363 / 625 [1150] | 384 / 618 [170] | 346 / 381 [8] | 152 / 214 [223] | 152 / 218 [119] |
| 513-2048 | 488 / 775 [6963] | 524 / 835 [965] | 414 / 822 [68] | 385 / 389 [64] | 393 / 398 [32] |
| 2049-8192 | 1170 / 1543 [2135] | 1273 / 1630 [466] | 1052 / 1469 [18] | 500 / 504 [4] | 1133 / 1154 [8] |

## Gemini check 2: warm reads by new tokens (all sources, reused > 0), prompt_ms p50 [n] and unlogged p50

| new | reused | 8b week | p1pace prod | bench 12,25,37 |
|---|---|---|---|---|
| 1-64 | <64k | 311 (unl 101) [9683] | 178 (unl 39) [30] | 48 (unl 1.0) [44] |
| 1-64 | 64-128k | 385 (unl 297) [12130] | 300 (unl 150) [4] | - |
| 1-64 | >=128k | 484 (unl 292) [16608] | - | - |
| 65-256 | <64k | 505 (unl 326) [2354] | 599 (unl 420) [5] | - |
| 65-256 | 64-128k | 556 (unl 334) [4968] | 661 (unl 440) [5] | - |
| 65-256 | >=128k | 677 (unl 352) [7289] | - | - |
| 257-512 | <64k | 544 (unl 346) [4943] | 360 (unl 357) [10] | - |
| 257-512 | 64-128k | 599 (unl 355) [11265] | 644 (unl 406) [1] | - |
| 257-512 | >=128k | 734 (unl 398) [18122] | - | - |
| 513-1024 | <64k | 638 (unl 475) [4350] | 535 (unl 488) [3] | - |
| 513-1024 | 64-128k | 708 (unl 506) [9963] | 706 (unl 616) [7] | - |
| 513-1024 | >=128k | 857 (unl 550) [15946] | - | - |
| 1025-2048 | <64k | 815 (unl 639) [4692] | 778 (unl 645) [17] | - |
| 1025-2048 | 64-128k | 860 (unl 650) [8003] | 945 (unl 693) [13] | - |
| 1025-2048 | >=128k | 1014 (unl 723) [11470] | - | - |
| 2049-8192 | <64k | 1367 (unl 1110) [4522] | 1392 (unl 1353) [16] | 926 (unl 837) [70] |
| 2049-8192 | 64-128k | 1450 (unl 1100) [4591] | 1193 (unl 1039) [13] | - |
| 2049-8192 | >=128k | 1642 (unl 1209) [4901] | 1866 (unl 1569) [4] | 1092 (unl 904) [4] |

## Unlogged rest regression (8b week, whole reads without an overlapped read, new <= 8192): unlogged_ms = a + b*new_ktok + c*reused_ktok + d*ckpts
- all: n=166074 unlogged = 211 + 239*new_ktok + 0.82*reused_ktok
- new <= 64: n=38447 unlogged = 123 + 2689*new_ktok + 0.59*reused_ktok
- new 65-512: n=50091 unlogged = 285 + 225*new_ktok + 0.43*reused_ktok

- overlapped reads (8b week): 4169 of 171613 (2.4%), new p50 12541; drain p50 11.0 ms p90 16.9
- 8b week: reads with new >= 8192: 5539, overlapped 4169; all reads overlapped 4169 of 171613
- p1pace prod: reads with new >= 8192: 39, overlapped 5; all reads overlapped 5 of 263
- bench 12,25,37: reads with new >= 8192: 64, overlapped 55; all reads overlapped 55 of 517

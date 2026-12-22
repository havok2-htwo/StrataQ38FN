# NemoChonk-Nano-95B-A7B (Ultra pack) on Galactica: first measurements, 2026-12-23

4x RTX 3090 (380 W, no P2P, no NVLink; GPU 0/1 PCIe Gen3 x16, GPU 2/3 Gen4 x8), context 262,144, KV bf16. One run per number unless noted.
Raw data: `linux/results/nemochonk-win1-20261223-002527`, `linux/results/nemochonk-win2-20261223-005136`.

## Variants (HTTP, one request at a time)

| | pipeline, 4 cards | layer split, 2 cards (PR #10694) | peer pool, 2 cards |
|---|---|---|---|
| read ~32K tokens | 11,948 tok/s | 6,024 | 3,422 |
| read ~211K tokens | 8,496 tok/s (24.9 s) | 4,562 | 2,252 |
| write, chat, greedy | 128 tok/s | 113 | 125 |
| write, code, greedy | 222 / 228 tok/s | 184 / 199 | 207 / 250 |
| experts in VRAM | 100 % | not all | 87 % |

The ~211K prompts of the two 2-card variants ran at the same time (one pair each). `NCX_PEER_SUM=1` (engine bench, 32K, peer pool): 3,785 -> 4,614 tok/s.

## Pipeline with conversation cache (engine 95fa664e)

| | first token |
|---|---|
| 53K-token chat, cold | 4.53 s |
| the same chat after another one, from RAM (53,371 of 53,396 tokens reused) | 0.29 s |
| after an engine restart, from the SSD | 0.76 s |
| another chat with the same system prompt (3,259 of 3,277 reused) | 0.20 s |
| follow-up on ~211K tokens | 0.35 s |
| picture (vision encoder on GPU 0; 5.1 s on the CPU in the peer variant) | 0.43 s |

- A parked chat costs about 10 KiB per token: 607 MiB at 53K, 2.15 GiB at 211K.
- Prefill chunk 4096 is no gain here: 32K 10,982 against 11,849 tok/s, 211K the same. Keep 2048.
- With vision on the GPU, serve lowers `--vram-gib` to 21.75; below 22 the engine loads only 64 of the 512 drafter experts (code 157-164 instead of
  222-228 tok/s). `NCX_MTP_HOT_EXPERTS=512` is set in the configs since; **not measured yet**.

## Open

- One request at a time (`parallel` 1). While writing, only one card works.
- Not run on a GPU yet: a restart whose first chunk has 2..8 tokens (the abort fixed in 95fa664e).
- `strata_delta` is on in the config, only unit-tested here.
- BF16/TF32 phases (`g_fast_pp`, `dsa_idx`, `dsa_mqa`) are 28 % of the timed prefill at 32K in the peer variant: the bound for a GPU unlock.

# vLLM Qwen4-35B-A3B-FP8 test window (vllm-qwen4-20261205-003700)

- vLLM 0.35.0rc1.dev272+g98c7ff973, model Qwen/Qwen4-35B-A3B-FP8 @ 4d35041fcd01, TP 4, max-model-len 131072, max-num-seqs 64, gpu-memory-utilization 0.90, kv-cache-dtype auto
- power.limit at the start: 380 380 380 380  W; window start 2026-12-05 00:37:11

| arm | ready | eager | KV cache tokens | max conc @ len | smoke (de / tool / reasoning) | decode agg tok/s c=1 / 4 / 8 | per-stream tok/s c=1 / 4 / 8 | TTFT c=1 s | prefill tok/s (TTFT s) | MTP accept |
|---|---|---|---|---|---|---|---|---|---|---|
| plain | 301 s | no | 784,800 | 5.99x @ 131,072 | PASS / PASS / PASS | 128.49 / 394.03 / 647.47 | 129.74 / 101.78 / 83.14 | 0.045 | 8k 5233.7 (1.534), 32k 5433.3 (5.894), 100k 5336.0 (18.746) | - |
| mtp | 101 s | no | 482,324 | 3.68x @ 131,072 | PASS / PASS / PASS | 162.33 / 412.0 / 556.28 | 164.7 / 110.58 / 73.98 | 0.051 | 8k 5195.7 (1.545), 32k 5128.3 (6.245), 100k 5041.3 (19.841) | 34 %, len 2.01 |

## Notes

- plain: model loading 9.66 GiB in 29.414250 s; init engine 224.03 s; KV memory 10.6 GiB
- plain ready: G0 20747/24576 MiB; G1 20476/24576 MiB; G2 20472/24576 MiB; G3 20476/24576 MiB; 
- plain end: G0 21790/24576 MiB; G1 21516/24576 MiB; G2 21512/24576 MiB; G3 21516/24576 MiB; 
- plain power.limit per GPU at the arm start: 380 380 380 380  W
- mtp: model loading 9.93 GiB in 25.834257 s; init engine 34.60 s; KV memory 10.28 GiB
- mtp ready: G0 20762/24576 MiB; G1 20489/24576 MiB; G2 20489/24576 MiB; G3 20499/24576 MiB; 
- mtp end: G0 21796/24576 MiB; G1 21523/24576 MiB; G2 21523/24576 MiB; G3 21533/24576 MiB; 
- mtp power.limit per GPU at the arm start: 380 380 380 380  W

## Production restore

- health {"status": "ok", "max_context": 262144, "model": "qwen3.8-flash-next-unsloth-ud-iq4_xs", "images": true, "api_key": false, "image_generation": false, "loaded": ; production.json -> T16-212q-v31-prod262r-vision-cpu-l1a.json sha256 c299ebdcae655880 (start T16-212q-v31-prod262r-vision-cpu-l1a.json c299ebdcae655880); unit env/drop-ins/ExecStart 24b6509c0bd2077e (start 24b6509c0bd2077e); engine /media/raid0/StrataQ38FN/Strata/engine/strata-vision-cpu /media/raid0/StrataQ38FN/Strata/engine/strata-212q50-l1a-ba7a7d32  --layer-split 12,25,37: PASS

Method: decode = chat completions, thinking off, temperature 0, ignore_eos, max_tokens per stream as in decode.json; agg = sum of completion tokens / wall of the round; per-stream = (tokens-1) / (last-first token). Prefill = /v1/completions, one cold random-word prompt per size (never seen: no prefix-cache hit), max_tokens 1, TTFT; warm = the same prompt again. MTP acceptance from /metrics deltas over the decode block.

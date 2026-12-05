# vLLM KV-offload window (vllm-kv-20261205-020800)

- vLLM 0.35.0rc1.dev272+g98c7ff973 (/media/raid0/vllm-latest/.venv-lmcache), arms q4-lmc, power.limit at the start 380 380 380 380  W, window start 2026-12-05 02:08:21

## Arms

| arm | ready | KV cache tokens (GPU) | smoke de/tool/reas | decode agg tok/s c=1/2/4/8/16/32/64 | per-stream c=1 / c=64 | prefill tok/s (TTFT s) |
|---|---|---|---|---|---|---|
| baseline: Qwen4 no connector (vllm-qwen4-20261205-003700/plain) | - | 784,800 | - | 128.49 / 225.73 / 394.03 / 647.47 / 975.18 / 1296.3 / 1801.85 | 129.74 / 29.3 | 8k 5233.7 (1.534), 32k 5433.3 (5.894), 100k 5336.0 (18.746) |
| q4-lmc | no (unit ended after 10 s (result exit-code)) | ? | - / - / - | - / - / - / - / - / - / - | - / - | - |

## Conversation cache (TTFT of the returning turn by where its prefix came from)

| arm | phase | class | n | TTFT median s | TTFT p90 s | prompt tokens median | share gpu / ram / ssd (median) | probe == first answer | probe == cold cache_salt recompute |
|---|---|---|---|---|---|---|---|---|---|

## Returning users at once (conv storm) with background decode streams

| arm | phase | users at once | TTFT p50 s | TTFT p90 s | TTFT max s | phase tokens gpu / ram / ssd | bg gap before median / p99 / max ms | bg gap during median / p99 / max ms | bg tok/s during | errors |
|---|---|---|---|---|---|---|---|---|---|---|
| - | no storm phase ran | | | | | | | | | |

## Notes

- q4-lmc vs the no-connector baseline: decode agg c=1 -, c=8 -, c=64 -; prefill ; GPU KV pool ? tokens vs 784,800 (an LMCache server on the GPUs shrinks it)
- q4-lmc starts: [{'at': '02:10:05', 'ready_s': None, 'eager': 0, 'len': 131072, 'fail': 'unit ended after 10 s (result exit-code)'}]
- q4-lmc tier_dir: /media/raid0/lmcache-disk
- q4-lmc srv_vram_mib: 256
- q4-lmc util_used: 0,900

## Production restore

- health {"status": "ok", "max_context": 262144, "model": "qwen3.8-flash-next-unsloth-ud-iq4_xs", "images": true, "api_key": false, "image_generation": false, "loaded": ; production.json -> T16-212q-v31-prod262r-vision-cpu-l1amq.json sha256 c0815e5d7f9415f5 (start T16-212q-v31-prod262r-vision-cpu-l1amq.json c0815e5d7f9415f5); unit env/drop-ins/ExecStart 24b6509c0bd2077e (start 24b6509c0bd2077e); engine /media/raid0/StrataQ38FN/Strata/engine/strata-vision-cpu /media/raid0/StrataQ38FN/Strata/engine/strata-212q50-l1amq-ba7a7d32  --layer-split 12,25,37; /dev/shm 35 MiB before the start (window start 37 MiB): PASS: PASS

Classes: from vllm:prompt_tokens_cached_by_source{source=device|host|disk} deltas (vLLM's exact per-tier token split): gpu / ram / ssd = that tier supplied >= 50 % of the prompt; mixed = the tiers together >= 50 % (mixed-ssd: SSD >= 10 %); cold = else. LMCache (source external_unspecified): ssd tokens = lmcache_mp l2_prefetch_load_completed chunks x chunk tokens (capped), the rest ram. Requests are sent one at a time in revisit phases, so the deltas belong to the request; storm phases use the phase's aggregate deltas. Probe = the conversation's first request again, byte-identical; its greedy output is compared with the first answer (seq-filled = computed alone) and with a cold recompute of the same request under a random cache_salt (no prefix from any tier). A restored prefix changes the prefill chunking, so a late DIFF can be numerics; EARLY DIVERGENCE (< 40 chars / 25 % in common with the cold answer) points at corrupted KV.

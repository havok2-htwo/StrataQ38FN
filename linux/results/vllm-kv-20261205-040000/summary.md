# vLLM KV-offload window (vllm-kv-20261205-040000)

- vLLM 0.35.0rc1.dev272+g98c7ff973 (/media/raid0/vllm-latest/.venv-lmcache), arms q4-lmc, power.limit at the start 380 380 380 380  W, window start 2026-12-05 04:00:21

## Arms

| arm | ready | KV cache tokens (GPU) | smoke de/tool/reas | decode agg tok/s c=1/2/4/8/16/32/64 | per-stream c=1 / c=64 | prefill tok/s (TTFT s) |
|---|---|---|---|---|---|---|
| baseline: Qwen4 no connector (vllm-qwen4-20261205-003700/plain) | - | 784,800 | - | 128.49 / 225.73 / 394.03 / 647.47 / 975.18 / 1296.3 / 1801.85 | 129.74 / 29.3 | 8k 5233.7 (1.534), 32k 5433.3 (5.894), 100k 5336.0 (18.746) |
| q4-lmc | 90 s | 785,344 | PASS / PASS / PASS | 130.69 / 226.11 / 394.54 / 646.3 / 993.68 / 1302.91 / 1809.38 | 132.12 / 29.62 | 8k 5288.4 (1.518), 32k 5324.9 (6.014), 100k 5228.9 (19.13) |

## Conversation cache (TTFT of the returning turn by where its prefix came from)

| arm | phase | class | n | TTFT median s | TTFT p90 s | prompt tokens median | share gpu / ram / ssd (median) | probe == first answer | probe == cold cache_salt recompute |
|---|---|---|---|---|---|---|---|---|---|
| q4-lmc | after-both [main] probe | ssd | 44 | 0.496 | 0.593 | 32082 | 0.0 / 0.0 / 0.97 | 1/44 (seq-filled 1/4) | 0/12, common prefix median 33 chars, EARLY DIVERGENCE 7 |
| q4-lmc | after-vllm [main] probe | ram | 44 | 0.284 | 0.382 | 32082 | 0.0 / 0.97 / 0.0 | 0/44 (seq-filled 0/4) | 0/12, common prefix median 33 chars, EARLY DIVERGENCE 9 |
| q4-lmc | fill [main] | cold-control | 4 | 6.08 | - | 32082 | - | - | - |
| q4-lmc | hot [main] turn | gpu | 4 | 0.145 | 0.149 | 32193 | 0.984 / 0.0 / 0.0 | - | - |
| q4-lmc | lru [main] turn | ram | 21 | 0.303 | 0.401 | 32185 | 0.0 / 0.966 / 0.0 | - | - |
| q4-lmc | lru [main] turn | ssd | 23 | 0.787 | 0.933 | 32192 | 0.0 / 0.0 / 0.966 | - | - |
| q4-lmc | probe [main] probe | ram | 1 | 0.284 | 0.284 | 32082 | 0.0 / 0.97 / 0.0 | 0/1 (seq-filled 0/1) | 0/1, common prefix median 39 chars, EARLY DIVERGENCE 1 |
| q4-lmc | probe [main] probe | ssd | 43 | 0.725 | 0.897 | 32082 | 0.0 / 0.0 / 0.97 | 0/43 (seq-filled 0/3) | 0/11, common prefix median 33 chars, EARLY DIVERGENCE 6 |
| q4-lmc | probehot [main] probe | gpu | 4 | 0.124 | 0.131 | 32082 | 0.987 / 0.0 / 0.0 | 0/4 (seq-filled 0/4) | 0/4, common prefix median 33 chars, EARLY DIVERGENCE 3 |

## Returning users at once (conv storm) with background decode streams

| arm | phase | users at once | TTFT p50 s | TTFT p90 s | TTFT max s | phase tokens gpu / ram / ssd | bg gap before median / p99 / max ms | bg gap during median / p99 / max ms | bg tok/s during | errors |
|---|---|---|---|---|---|---|---|---|---|---|
| q4-lmc | storm [main] | 4 | 0.77 | 0.937 | 0.939 | 0.0 / 0.971 / 0.0 | 11.8 / 13.5 / 114.4 | 14.7 / 322.0 / 322.1 | 328.6 | 0 |
| q4-lmc | storm [main] | 8 | 1.609 | 2.107 | 2.204 | 0.0 / 0.962 / 0.0 | 11.8 / 12.7 / 108.0 | 15.7 / 335.0 / 335.2 | 199.1 | 0 |
| q4-lmc | storm [main] | 16 | 1.962 | 3.18 | 3.438 | 0.0 / 0.968 / 0.0 | 11.8 / 13.3 / 113.9 | 19.6 / 355.7 / 356.0 | 143.3 | 0 |

## Notes

- q4-lmc vs the no-connector baseline: decode agg c=1 +1.7 %, c=8 -0.2 %, c=64 +0.4 %; prefill 8k +1.0 %, 32k -2.0 %, 100k -2.0 %; GPU KV pool 785,344 tokens vs 784,800 (an LMCache server on the GPUs shrinks it)
- q4-lmc: `serve Qwen/Qwen4-35B-A3B-FP8 --host 127.0.0.1 --port 8091 --served-model-name qwen4-35b-a3b --trust-remote-code --tensor-parallel-size 4 --language-model-only --max-model-len 131072 --max-num-seqs 64 --gpu-memory-utilization 0.900 --kv-cache-dtype auto --disable-custom-all-reduce --enable-prefix-caching --reasoning-parser qwen4 --enable-auto-tool-choice --tool-call-parser qwen4 --kv-transfer-config \{\"kv_connector\":\"LMCacheMPConnector\"\,\"kv_role\":\"kv_both\"\,\"kv_connector_extra_config\":\{\"lmcache.mp.host\":\"grpc://127.0.0.1\"\,\"lmcache.mp.port\":5555\,\"lmcache.mp.save_decode_cache\":true\}\} `
- q4-lmc max_model_len: 131072
- q4-lmc eager: False
- q4-lmc restarts: [{'kind': 'vllm', 'ready_s': 111, 'stop_to_ready_s': 122}, {'kind': 'both', 'ready_s': 80, 'stop_to_ready_s': 192}]
- q4-lmc starts: [{'at': '04:03:27', 'ready_s': 90, 'eager': 0, 'len': 131072}, {'at': '04:18:00', 'ready_s': 111, 'eager': 0, 'len': 131072}, {'at': '04:22:33', 'ready_s': 80, 'eager': 0, 'len': 131072}]
- q4-lmc tier_dir: /media/raid0/lmcache-disk
- q4-lmc footprint: 04:24:06,after-both,157737877504,94,44,101,718,44,0.00/0.00
- q4-lmc srv_vram_mib: 256
- q4-lmc util_used: 0.9
- q4-lmc shm_used_mib_ready: 40
- q4-lmc footprint (phase, tier bytes, MemAvailable GiB, unit memory):
    time,phase,tier_bytes,memavail_gib,vllm_unit_gib,lmcache_unit_gib,disk_free_gib,shm_used_mib,user_pressure_some_full_avg10
    04:03:28,ready,0,94,89,101,865,40,0.03/0.03
    04:05:57,after-bench,11243208704,94,89,101,855,42,0.00/0.00
    04:10:33,conv-fill,92068704256,94,89,101,779,47,0.00/0.00
    04:15:21,conv-probe,142282543104,94,89,101,733,46,0.00/0.00
    04:15:58,conv-storm,148762980352,94,89,101,727,44,0.00/0.00
    04:16:09,restart-vllm-down,150721216512,138,0,101,725,41,0.00/0.00
    04:19:21,after-vllm,157737877504,94,50,101,718,45,0.00/0.00
    04:21:12,restart-both-down,157737877504,140,0,100,718,44,0.00/0.00
    04:24:06,after-both,157737877504,94,44,101,718,44,0.00/0.00

## Production restore

- health {"status": "ok", "max_context": 262144, "model": "qwen3.8-flash-next-unsloth-ud-iq4_xs", "images": true, "api_key": false, "image_generation": false, "loaded": ; production.json -> T16-212q-v31-prod262r-vision-cpu-l1amq.json sha256 c0815e5d7f9415f5 (start T16-212q-v31-prod262r-vision-cpu-l1amq.json c0815e5d7f9415f5); unit env/drop-ins/ExecStart 24b6509c0bd2077e (start 24b6509c0bd2077e); engine /media/raid0/StrataQ38FN/Strata/engine/strata-vision-cpu /media/raid0/StrataQ38FN/Strata/engine/strata-212q50-l1amq-ba7a7d32  --layer-split 12,25,37; /dev/shm 44 MiB before the start (window start 39 MiB): PASS: PASS

Classes: from vllm:prompt_tokens_cached_by_source{source=device|host|disk} deltas (vLLM's exact per-tier token split): gpu / ram / ssd = that tier supplied >= 50 % of the prompt; mixed = the tiers together >= 50 % (mixed-ssd: SSD >= 10 %); cold = else. LMCache (source external_unspecified): ssd tokens = lmcache_mp l2_prefetch_load_completed chunks x chunk tokens (capped), the rest ram. Requests are sent one at a time in revisit phases, so the deltas belong to the request; storm phases use the phase's aggregate deltas. Probe = the conversation's first request again, byte-identical; its greedy output is compared with the first answer (seq-filled = computed alone) and with a cold recompute of the same request under a random cache_salt (no prefix from any tier). A restored prefix changes the prefill chunking, so a late DIFF can be numerics; EARLY DIVERGENCE (< 40 chars / 25 % in common with the cold answer) points at corrupted KV.

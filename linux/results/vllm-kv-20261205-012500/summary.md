# vLLM KV-offload window (vllm-kv-20261205-012500)

- vLLM 0.35.0rc1.dev272+g98c7ff973 (/media/raid0/vllm-latest/.venv-lmcache), arms q4-offram q4-offssd q4-lmc, power.limit at the start 380 380 380 380  W, window start 2026-12-05 01:25:21

## Arms

| arm | ready | KV cache tokens (GPU) | smoke de/tool/reas | decode agg tok/s c=1/2/4/8/16/32/64 | per-stream c=1 / c=64 | prefill tok/s (TTFT s) |
|---|---|---|---|---|---|---|
| baseline: Qwen4 no connector (vllm-qwen4-20261205-003700/plain) | - | 784,800 | - | 128.49 / 225.73 / 394.03 / 647.47 / 975.18 / 1296.3 / 1801.85 | 129.74 / 29.3 | 8k 5233.7 (1.534), 32k 5433.3 (5.894), 100k 5336.0 (18.746) |
| q4-offram | 181 s | 784,800 | PASS / PASS / PASS | 129.56 / 227.67 / 393.42 / 648.78 / 988.97 / 1316.38 / 1799.57 | 130.82 / 29.14 | 8k 5462.2 (1.469), 32k 5424.8 (5.904), 100k 5322.5 (18.793) |
| q4-offssd | 75 s | 784,800 | PASS / PASS / PASS | 129.62 / 228.28 / 399.77 / 658.85 / 1003.93 / 1319.9 / 1823.95 | 130.89 / 29.55 | 8k 5437.5 (1.476), 32k 5389.7 (5.942), 100k 5275.0 (18.962) |
| q4-lmc | no (LMCache server unit ended after 3 s) | ? | - / - / - | - / - / - / - / - / - / - | - / - | - |

## Conversation cache (TTFT of the returning turn by where its prefix came from)

| arm | phase | class | n | TTFT median s | TTFT p90 s | prompt tokens median | share gpu / ram / ssd (median) | probe == first answer | probe == cold cache_salt recompute |
|---|---|---|---|---|---|---|---|---|---|
| q4-offram | fill [main] | cold-control | 4 | 5.985 | - | 32082 | - | - | - |
| q4-offram | hot [main] turn | gpu | 4 | 0.132 | 0.137 | 32179 | 0.984 / 0.0 / 0.0 | - | - |
| q4-offram | lru [main] turn | ram | 44 | 0.165 | 0.174 | 32185 | 0.0 / 0.984 / 0.0 | - | - |
| q4-offram | probe [main] probe | ram | 44 | 0.148 | 0.155 | 32082 | 0.0 / 0.987 / 0.0 | 0/44 (seq-filled 0/4) | 0/12, common prefix median 39 chars, EARLY DIVERGENCE 6 |
| q4-offram | probehot [main] probe | gpu | 4 | 0.116 | 0.121 | 32082 | 0.987 / 0.0 / 0.0 | 0/4 (seq-filled 0/4) | 0/4, common prefix median 45 chars |
| q4-offssd | after-vllm [main] probe | ssd | 44 | 0.345 | 0.694 | 32082 | 0.0 / 0.0 / 0.987 | 0/44 (seq-filled 0/4) | 0/12, common prefix median 42 chars, EARLY DIVERGENCE 4 |
| q4-offssd | fill [main] | cold-control | 4 | 6.093 | - | 32082 | - | - | - |
| q4-offssd | hot [main] turn | gpu | 4 | 0.133 | 0.14 | 32193 | 0.984 / 0.0 / 0.0 | - | - |
| q4-offssd | lru [main] turn | ssd | 44 | 0.341 | 0.367 | 32187 | 0.0 / 0.0 / 0.984 | - | - |
| q4-offssd | probe [main] probe | ssd | 44 | 0.349 | 0.621 | 32082 | 0.0 / 0.0 / 0.987 | 0/44 (seq-filled 0/4) | 0/12, common prefix median 40 chars, EARLY DIVERGENCE 6 |
| q4-offssd | probehot [main] probe | gpu | 4 | 0.125 | 0.126 | 32082 | 0.987 / 0.0 / 0.0 | 0/4 (seq-filled 0/4) | 0/4, common prefix median 41 chars, EARLY DIVERGENCE 1 |

## Returning users at once (conv storm) with background decode streams

| arm | phase | users at once | TTFT p50 s | TTFT p90 s | TTFT max s | phase tokens gpu / ram / ssd | bg gap before median / p99 / max ms | bg gap during median / p99 / max ms | bg tok/s during | errors |
|---|---|---|---|---|---|---|---|---|---|---|
| q4-offram | storm [main] | 4 | 0.499 | 0.574 | 0.603 | 0.0 / 0.984 / 0.0 | 11.8 / 13.4 / 111.5 | 14.7 / 317.1 / 317.2 | 375.5 | 0 |
| q4-offram | storm [main] | 8 | 0.833 | 1.036 | 1.044 | 0.0 / 0.984 / 0.0 | 11.8 / 13.0 / 102.5 | 15.7 / 299.0 / 299.0 | 274.5 | 0 |
| q4-offram | storm [main] | 16 | 1.271 | 1.821 | 1.918 | 0.0 / 0.984 / 0.0 | 11.9 / 13.0 / 95.9 | 19.6 / 439.2 / 439.3 | 191.4 | 0 |
| q4-offssd | storm [main] | 4 | 1.163 | 1.179 | 1.183 | 0.0 / 0.0 / 0.984 | 11.9 / 13.3 / 112.2 | 14.0 / 136.9 / 295.7 | 477.6 | 0 |
| q4-offssd | storm [main] | 8 | 1.861 | 2.108 | 2.204 | 0.0 / 0.0 / 0.984 | 12.0 / 13.1 / 102.9 | 14.2 / 205.1 / 309.3 | 375.5 | 0 |
| q4-offssd | storm [main] | 16 | 7.359 | 8.128 | 8.197 | 0.0 / 0.0 / 0.922 | 11.9 / 12.8 / 113.4 | 14.2 / 372.7 / 382.0 | 190.0 | 0 |

## Notes

- q4-offram vs the no-connector baseline: decode agg c=1 +0.8 %, c=8 +0.2 %, c=64 -0.1 %; prefill 8k +4.4 %, 32k -0.2 %, 100k -0.3 %; GPU KV pool 784,800 tokens vs 784,800 (an LMCache server on the GPUs shrinks it)
- q4-offram: `serve Qwen/Qwen4-35B-A3B-FP8 --host 127.0.0.1 --port 8091 --served-model-name qwen4-35b-a3b --trust-remote-code --tensor-parallel-size 4 --language-model-only --max-model-len 131072 --max-num-seqs 64 --gpu-memory-utilization 0.90 --kv-cache-dtype auto --disable-custom-all-reduce --enable-prefix-caching --reasoning-parser qwen4 --enable-auto-tool-choice --tool-call-parser qwen4 --kv-offloading-size 100 --kv-offloading-backend native `
- q4-offram max_model_len: 131072
- q4-offram eager: False
- q4-offram starts: [{'at': '01:28:45', 'ready_s': 181, 'eager': 0, 'len': 131072}]
- q4-offram footprint: 01:40:21,conv-storm,0,96,143,0,865,102431,0.00/0.00
- q4-offram offload_log: (Worker_TP2 pid=2533075) INFO 12-05 01:28:01 [shared_offload_region.py:263] Created mmap file /dev/shm/vllm_offload_19a1dd51-76b0-4126-abe3-11626c886a9f_2.mmap (26.84 GB)
(Worker_TP0 pid=2533074) INFO 12-05 01:28:01 [shared_offload_region.py:263] Created mmap file /dev/shm/vllm_offload_19a1dd51-76b0-4126-abe3-11626c886a9f_0.mmap (26.84 GB)
(Worker_TP1 pid=2533077) INFO 12-05 01:28:01 [shared_offload_region.py:263] Created mmap file /dev/shm/vllm_offload_19a1dd51-76b0-4126-abe3-11626c886a9f_1.mmap (26.84 GB)
(Worker_TP3 pid=2533076) INFO 12-05 01:28:01 [shared_offload_region.py:263] Created mmap file /dev/shm/vllm_offload_19a1dd51-76b0-4126-abe3-11626c886a9f_3.mmap (26.84 GB)
(Worker_TP1 pid=2533077) INFO 12-05 01:28:23 [worker.py:222] Registering full CPU offload region rank=0 (row=6266880, slot=6266880 bytes): less than 3145728 bytes saved per row
(Worker_TP2 pid=2533075) INFO 12-05 01:28:23 [worker.py:222] Registering full CPU offload region rank=0 (row=6266880, slot=6266880 bytes): less than 3145728 bytes saved per row
(Worker_TP3 pid=2533076) INFO 12-05 01:28:23 [worker.py:222] Registering full CPU offload region rank=0 (row=6266880, slot=6266880 bytes): less than 3145728 bytes saved per row
(Worker_TP0 pid=2533074) INFO 12-05 01:28:23 [worker.py:222] Registering full CPU offload region rank=0 (row=6266880, slot=6266880 bytes): less than 3145728 bytes saved per row
- q4-offram shm_used_mib_ready: 102427
- q4-offram footprint (phase, tier bytes, MemAvailable GiB, unit memory):
    time,phase,tier_bytes,memavail_gib,vllm_unit_gib,lmcache_unit_gib,disk_free_gib,shm_used_mib,user_pressure_some_full_avg10
    01:28:46,ready,0,96,143,0,865,102427,0.83/0.83
    01:31:14,after-bench,0,96,143,0,865,102430,0.00/0.00
    01:35:46,conv-fill,0,96,143,0,865,102423,0.00/0.00
    01:39:47,conv-probe,0,96,143,0,865,102427,0.00/0.00
    01:40:21,conv-storm,0,96,143,0,865,102431,0.00/0.00
- q4-offssd vs the no-connector baseline: decode agg c=1 +0.9 %, c=8 +1.8 %, c=64 +1.2 %; prefill 8k +3.9 %, 32k -0.8 %, 100k -1.1 %; GPU KV pool 784,800 tokens vs 784,800 (an LMCache server on the GPUs shrinks it)
- q4-offssd: `serve Qwen/Qwen4-35B-A3B-FP8 --host 127.0.0.1 --port 8091 --served-model-name qwen4-35b-a3b --trust-remote-code --tensor-parallel-size 4 --language-model-only --max-model-len 131072 --max-num-seqs 64 --gpu-memory-utilization 0.90 --kv-cache-dtype auto --disable-custom-all-reduce --enable-prefix-caching --reasoning-parser qwen4 --enable-auto-tool-choice --tool-call-parser qwen4 --kv-transfer-config \{\"kv_connector\":\"OffloadingConnector\"\,\"kv_role\":\"kv_both\"\,\"kv_connector_extra_config\":\{\"spec_name\":\"TieringOffloadingSpec\"\,\"cpu_bytes_to_use\":17179869184\,\"eviction_policy\":\"lru\"\,\"secondary_tiers\":\[\{\"type\":\"fs\"\,\"root_dir\":\"/media/raid0/vllm-kvtier\"\,\"n_read_threads\":16\,\"n_write_threads\":8\}\]\}\} `
- q4-offssd max_model_len: 131072
- q4-offssd eager: False
- q4-offssd restarts: [{'kind': 'vllm', 'ready_s': 71, 'stop_to_ready_s': 81}]
- q4-offssd starts: [{'at': '01:42:03', 'ready_s': 75, 'eager': 0, 'len': 131072}, {'at': '01:55:35', 'ready_s': 71, 'eager': 0, 'len': 131072}]
- q4-offssd tier_dir: /media/raid0/vllm-kvtier
- q4-offssd footprint: 01:57:05,after-vllm,89666522793,181,58,0,782,16416,0.00/0.00
- q4-offssd offload_log: (Worker_TP0 pid=2541636) INFO 12-05 01:41:52 [shared_offload_region.py:263] Created mmap file /dev/shm/vllm_offload_8f6fdfc3-c212-4adc-937b-a1082f0e9402.mmap (17.17 GB)
(EngineCore pid=2541325) WARNING 12-05 01:41:58 [spec.py:529] Secondary-tier KV is only valid for engines with the same parallel configuration; sharing it across TP sizes needs canonical_layout=true in kv_connector_extra_config, parallelism
- q4-offssd shm_used_mib_ready: 16415
- q4-offssd footprint (phase, tier bytes, MemAvailable GiB, unit memory):
    time,phase,tier_bytes,memavail_gib,vllm_unit_gib,lmcache_unit_gib,disk_free_gib,shm_used_mib,user_pressure_some_full_avg10
    01:42:04,ready,3753,181,75,0,865,16415,0.00/0.00
    01:44:31,after-bench,6342086313,181,75,0,859,16416,0.00/0.00
    01:49:06,conv-fill,71417368233,181,75,0,799,16414,0.00/0.00
    01:53:29,conv-probe,89541185193,181,75,0,782,16416,0.00/0.00
    01:54:14,conv-storm,89666522793,181,75,0,782,16418,0.00/0.00
    01:54:24,restart-vllm-down,89666522793,241,0,0,782,43,0.00/0.00
    01:57:05,after-vllm,89666522793,181,58,0,782,16416,0.00/0.00
- q4-lmc vs the no-connector baseline: decode agg c=1 -, c=8 -, c=64 -; prefill ; GPU KV pool ? tokens vs 784,800 (an LMCache server on the GPUs shrinks it)
- q4-lmc tier_dir: /media/raid0/lmcache-disk

## Production restore

- health {"status": "ok", "max_context": 262144, "model": "qwen3.8-flash-next-unsloth-ud-iq4_xs", "images": true, "api_key": false, "image_generation": false, "loaded": ; production.json -> T16-212q-v31-prod262r-vision-cpu-l1amq.json sha256 c0815e5d7f9415f5 (start T16-212q-v31-prod262r-vision-cpu-l1amq.json c0815e5d7f9415f5); unit env/drop-ins/ExecStart 24b6509c0bd2077e (start 24b6509c0bd2077e); engine /media/raid0/StrataQ38FN/Strata/engine/strata-vision-cpu /media/raid0/StrataQ38FN/Strata/engine/strata-212q50-l1amq-ba7a7d32  --layer-split 12,25,37; /dev/shm 39 MiB before the start (window start 35 MiB): PASS: PASS

Classes: from vllm:prompt_tokens_cached_by_source{source=device|host|disk} deltas (vLLM's exact per-tier token split): gpu / ram / ssd = that tier supplied >= 50 % of the prompt; mixed = the tiers together >= 50 % (mixed-ssd: SSD >= 10 %); cold = else. LMCache (source external_unspecified): ssd tokens = lmcache_mp l2_prefetch_load_completed chunks x chunk tokens (capped), the rest ram. Requests are sent one at a time in revisit phases, so the deltas belong to the request; storm phases use the phase's aggregate deltas. Probe = the conversation's first request again, byte-identical; its greedy output is compared with the first answer (seq-filled = computed alone) and with a cold recompute of the same request under a random cache_salt (no prefix from any tier). A restored prefix changes the prefill chunking, so a late DIFF can be numerics; EARLY DIVERGENCE (< 40 chars / 25 % in common with the cold answer) points at corrupted KV.

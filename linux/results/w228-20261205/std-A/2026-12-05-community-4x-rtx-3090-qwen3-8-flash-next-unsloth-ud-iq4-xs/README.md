# Community benchmark on NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090

Measured on 2026-12-05 with `tools/strata_bench.py` (suite 1, 2 runs per test, medians with ranges). Speeds are the engine's own timings; first-token times are measured by the client over HTTP. Speed only: no correctness check was run.

## Hardware and software

- GPU and VRAM: NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090, 96 GiB VRAM
- CPU: AMD Ryzen Threadripper 3990X 64-Core Processor (64 cores, 128 threads); installed RAM: 251.5 GiB; storage: sda     Samsung SSD 860 EVO 500GB sata; nvme1n1 CT1000P310SSD8            nvme; nvme2n1 CT1000P310SSD8            nvme; nvme0n1 CT1000P310SSD8            nvme
- OS: Linux 7.0.0-38-generic; GPU driver: 580.196.07; CUDA (driver supports up to): 13.0
- Strata: project 0.1.75.0, commit not a git checkout; engine 0.1.58
- GPU detail (after the run, near idle): power_limit_w=380.00, power_draw_w=309.57, pcie=gen3 x16, pstate=P2, temp_c=74
- GPU detail (after the run, near idle): power_limit_w=380.00, power_draw_w=355.56, pcie=gen3 x16, pstate=P2, temp_c=73
- GPU detail (after the run, near idle): power_limit_w=380.00, power_draw_w=347.09, pcie=gen4 x8, pstate=P2, temp_c=70
- GPU detail (after the run, near idle): power_limit_w=380.00, power_draw_w=336.04, pcie=gen4 x8, pstate=P2, temp_c=77
- Background workloads: not recorded (GPU power limit/draw read above)

## Model and configuration

- Model and quantization: qwen3.8-flash-next-unsloth-ud-iq4_xs
- Context: 262144 tokens; parallel slots: 12
- Settings: the install's own configuration, unchanged; thinking off for the suite; temperature 0

```text
strata-212q50-l6-75c2f059 --pack unsloth-ud-iq4_xs-v31 --native Qwen3.8-Flash-Next-UD-IQ4_XS-00001-of-00004.gguf --expert-profile expert-profile.bin --expert-cache auto --prefill 512 --spec 4 --spec-min-p 0.5 --mtp rt --max-context 262144 --kv int8 --resident-experts --trim-stage-weights --ple-io ram --aux-cpus 65-127 --conversation-cache-mib 126976 --conversation-cache-slots 448 --kv-resident 28672 --conversation-cache-min-free-mib 16384 --conversation-cache-min-tokens 1024 --vision --prompt-cache-every 8192 --prompt-cache 12
```

Environment of the config: `STRATA_MMQ_DIRECT=1`, `STRATA_SLOT_COPY_DIRECT=1`, `STRATA_PIPE_BYIELD_NODRAIN=1`, `STRATA_ADMIT_MERGE_FIRST=1`, `STRATA_CKPT_POOL=1`, `STRATA_CKPT_THREADS=1`, `STRATA_SLOT_CKPT_MOVE=1`, `STRATA_SLOT_COPY_BATCHSYNC=1`, `STRATA_SPLIT_MTP_BATCH=1`, `STRATA_MMQ_GROUP_SORT=1`, `STRATA_BATCH_SELF_COMMIT=1`, `STRATA_NAN_GUARD=0`, `STRATA_QSA_SLOTS=1`, `STRATA_HANDOFF_PIPE=8`, `STRATA_SLOT_PARK=1`, `STRATA_CONV_TIER_DIR=strata-kvspill-w228a`, `STRATA_KV_PREFETCH=1`, `STRATA_CONV_TIER_WARM=1`, `STRATA_CONV_TIER_WRITE_GB_DAY=1000`, `STRATA_MROPE_SLOTS=1`, `STRATA_SLOT_CHAIN_REUSE=1`, `STRATA_GIVEBACK_CHECKS=1`, `STRATA_MSG_CKPT_TAIL=8192`, `STRATA_QSA_SLOTS_STREAM=1`, `STRATA_GR_FAST=1`, `STRATA_GR_DOWN_PF=2`, `STRATA_GR_NORM_FAST=1`, `STRATA_EARLY_SAMPLE=1`, `STRATA_MMVF_ROWS=1`, `STRATA_CONV_TIER_CAP_GB=500`, `STRATA_PARK_BORROW=1`, `STRATA_CONV_MMAP=1`, `STRATA_GATE_EVICT=1`, `STRATA_PARK_CAPTURE=1`, `STRATA_SERVE_STOP_BOUND=1`, `STRATA_GDN_TC=0`, `STRATA_GDN_CONVL2=0`, `STRATA_PROMPT_ATTN_IMMA=0`, `STRATA_AUTO_NOBORROW=0`, `STRATA_PF_W16_CACHE_MIB=0`, `STRATA_MMQ_KQ=0`, `STRATA_BATCH_GDN_GROUPS=1`, `STRATA_BATCH_ATTN_ROWS=1`, `STRATA_CKPT_POOL_READY=4`, `STRATA_ATTN_DAILY=0`, `STRATA_PIPE_OVERLAP=1`, `STRATA_PIPE_OVERLAP_KVS=1`, `STRATA_SPEC_LANES=4`, `STRATA_SOLO_PIPELINE=1`, `STRATA_READ_YIELD=1`, `STRATA_PIPE_OVERLAP_MIN=8192`, `STRATA_PIPE_OVERLAP_PRIO=0`, `STRATA_PARK_CKPT_CANCEL=1`, `STRATA_SLOT_GIVEBACK_DIRECT=1`, `STRATA_GIVEBACK_MOVE=1`

## Method

Run by `python tools/strata_bench.py --clients 16 --long --runs 2` against the HTTP API of a Strata server (already running); model loading is not timed. One warm-up chat and a 1K prompt are discarded first. Every prompt starts with a unique tag, so the conversation cache cannot help the fresh-prompt tests.

- short chat: the three questions of `tools/ab_engine.py`, up to 100 new tokens, 2 runs
- 4K / 16K prompts: generated word lists sized by a calibration request, 24 new tokens, 2 fresh prompts each
- agent session: system prompt and four tools, then 5 turns that each add about 1500 words of a project file and continue from the model's own earlier answers (the way agent clients resend a conversation), 64 new tokens per turn, 2 sessions; the cache numbers come from the answer's usage (`cached_tokens`) and timings (`prompt_n`)
- concurrency (when run): N requests sent at the same moment, total tokens over the wall time of the burst, latency over all requests

## Results

| Configuration | Actual prompt tokens | Reused tokens | Generated tokens | Runs | Prompt tok/s median and range | Decode tok/s median and range | TTFT seconds median and range |
| --- | ---: | ---: | ---: | ---: | --- | --- | --- |
| short chat | 46 (43-51) | 0 | 100 (100-100) | 6 | not measured | 138.6 (118.1-221.0) | 0.20 (0.18-0.26) |
| 4K prompt, fresh | 4019 (4019-4019) | 0 (0-0) | 24 cap | 2 | 5767.1 (5603.7-5930.4) | not measured | 0.72 (0.70-0.74) |
| 16K prompt, fresh | 16058 (16058-16058) | 0 (0-0) | 24 cap | 2 | 7100.7 (7007.6-7193.8) | not measured | 2.29 (2.26-2.32) |
| 32K prompt, fresh | 32049 (32049-32049) | 0 (0-0) | 24 cap | 2 | 7341.9 (7245.5-7438.4) | not measured | 4.41 (4.35-4.46) |
| agent session, follow-up turns | 15665 (15661-15669) at the last turn | see below | up to 64 | 2 | see below | 148.5 (122.8-197.8) | 0.77 (0.48-1.03) |

Ranges are the lowest and highest of the runs; `Runs` counts requests that returned a token.

### Agent session (conversation cache)

Cache hit over the follow-up turns: 71.5 % (71.5-71.5); earlier-turn tokens read again per session: 5 (5-5) (earlier turns that the cache did not hold; the 14831 (14831-14831) new tokens of the files are read once); first turn (nothing cached) first token: 0.50 s (0.42-0.57). Corpus: `repo_docs` (af07add01e94) [README.md, docs/HOW_IT_WORKS.md, docs/DETAILS.md, docs/INSTALL.md, docs/MODELS.md].

| Turn (run 1) | Prompt tokens | Reused | Read | Prompt tok/s | First token (s) | Decode tok/s |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 609 | 0 | 609 | 1509.3 | 0.421 | 120.9 |
| 1 | 5752 | 621 | 5131 | 5098.4 | 1.035 | 182.4 |
| 2 | 7288 | 5815 | 1473 | 3187.6 | 0.485 | 152.7 |
| 3 | 10585 | 7351 | 3234 | 4360.8 | 0.767 | 145.6 |
| 4 | 12710 | 10640 | 2070 | 3325.8 | 0.647 | 125.4 |
| 5 | 15661 | 12733 | 2928 | 3882.3 | 0.781 | 197.8 |

### Concurrency: 16 clients

Total 230.2 tok/s (224.9-235.5); first token p50 2.707 s, p95 7.135 s; request latency p50 7.371 s, p95 8.911 s; errors 0. Server parallel slots: 12 (requests beyond that wait their turn).

Per-request data: `results.json`. Engine log lines from the start: `engine-log-excerpt.txt` (when this run started the server).

## Correctness and limitations

Not measured: this is a speed suite. The conversation uses the model's own replies, so token counts differ a little between runs. Machine details come from the server, `nvidia-smi`/`rocm-smi` and the OS; background load is not recorded. Total time of the suite: 53 s.

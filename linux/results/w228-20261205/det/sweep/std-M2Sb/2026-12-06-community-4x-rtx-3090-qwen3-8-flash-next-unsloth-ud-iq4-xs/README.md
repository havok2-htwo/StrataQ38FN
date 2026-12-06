# Community benchmark on NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090

Measured on 2026-12-06 with `tools/strata_bench.py` (suite 1, 2 runs per test, medians with ranges). Speeds are the engine's own timings; first-token times are measured by the client over HTTP. Speed only: no correctness check was run.

## Hardware and software

- GPU and VRAM: NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090, 96 GiB VRAM
- CPU: AMD Ryzen Threadripper 3990X 64-Core Processor (64 cores, 128 threads); installed RAM: 251.5 GiB; storage: sda     Samsung SSD 860 EVO 500GB sata; nvme1n1 CT1000P310SSD8            nvme; nvme2n1 CT1000P310SSD8            nvme; nvme0n1 CT1000P310SSD8            nvme
- OS: Linux 7.0.0-38-generic; GPU driver: 580.196.07; CUDA (driver supports up to): 13.0
- Strata: project 0.1.75.0, commit not a git checkout; engine 0.1.75.0
- GPU detail (after the run, near idle): power_limit_w=380.00, power_draw_w=323.85, pcie=gen3 x16, pstate=P2, temp_c=73
- GPU detail (after the run, near idle): power_limit_w=380.00, power_draw_w=371.86, pcie=gen3 x16, pstate=P2, temp_c=76
- GPU detail (after the run, near idle): power_limit_w=380.00, power_draw_w=351.14, pcie=gen4 x8, pstate=P2, temp_c=67
- GPU detail (after the run, near idle): power_limit_w=380.00, power_draw_w=332.92, pcie=gen4 x8, pstate=P2, temp_c=75
- Background workloads: not recorded (GPU power limit/draw read above)

## Model and configuration

- Model and quantization: qwen3.8-flash-next-unsloth-ud-iq4_xs
- Context: 262144 tokens; parallel slots: 12
- Settings: the install's own configuration, unchanged; thinking off for the suite; temperature 0

```text
strata-228m2-fnd --pack unsloth-ud-iq4_xs-v31 --native Qwen3.8-Flash-Next-UD-IQ4_XS-00001-of-00004.gguf --expert-profile expert-profile.bin --expert-cache auto --prefill 512 --spec 4 --spec-min-p 0.5 --mtp rt --max-context 262144 --kv int8 --resident-experts --trim-stage-weights --ple-io ram --aux-cpus 65-127 --conversation-cache-mib 126976 --conversation-cache-slots 448 --kv-resident 28672 --conversation-cache-min-free-mib 16384 --conversation-cache-min-tokens 1024 --vision --prompt-cache-every 8192 --prompt-cache 12
```

Environment of the config: `STRATA_MMQ_DIRECT=1`, `STRATA_SLOT_COPY_DIRECT=1`, `STRATA_PIPE_BYIELD_NODRAIN=1`, `STRATA_ADMIT_MERGE_FIRST=1`, `STRATA_CKPT_POOL=1`, `STRATA_CKPT_THREADS=1`, `STRATA_SLOT_CKPT_MOVE=1`, `STRATA_SLOT_COPY_BATCHSYNC=1`, `STRATA_SPLIT_MTP_BATCH=1`, `STRATA_MMQ_GROUP_SORT=1`, `STRATA_BATCH_SELF_COMMIT=1`, `STRATA_NAN_GUARD=0`, `STRATA_QSA_SLOTS=1`, `STRATA_HANDOFF_PIPE=8`, `STRATA_SLOT_PARK=1`, `STRATA_CONV_TIER_DIR=strata-kvspill-w228m2s`, `STRATA_KV_PREFETCH=1`, `STRATA_CONV_TIER_WARM=1`, `STRATA_CONV_TIER_WRITE_GB_DAY=1000`, `STRATA_MROPE_SLOTS=1`, `STRATA_SLOT_CHAIN_REUSE=1`, `STRATA_GIVEBACK_CHECKS=1`, `STRATA_MSG_CKPT_TAIL=8192`, `STRATA_QSA_SLOTS_STREAM=1`, `STRATA_GR_FAST=1`, `STRATA_GR_DOWN_PF=2`, `STRATA_GR_NORM_FAST=1`, `STRATA_EARLY_SAMPLE=1`, `STRATA_MMVF_ROWS=1`, `STRATA_CONV_TIER_CAP_GB=500`, `STRATA_PARK_BORROW=1`, `STRATA_CONV_MMAP=1`, `STRATA_GATE_EVICT=1`, `STRATA_PARK_CAPTURE=1`, `STRATA_SERVE_STOP_BOUND=1`, `STRATA_GDN_TC=0`, `STRATA_GDN_CONVL2=0`, `STRATA_PROMPT_ATTN_IMMA=0`, `STRATA_AUTO_NOBORROW=0`, `STRATA_PF_W16_CACHE_MIB=0`, `STRATA_MMQ_KQ=0`, `STRATA_BATCH_GDN_GROUPS=1`, `STRATA_BATCH_ATTN_ROWS=1`, `STRATA_CKPT_POOL_READY=4`, `STRATA_ATTN_DAILY=0`, `STRATA_PIPE_OVERLAP=1`, `STRATA_PIPE_OVERLAP_KVS=1`, `STRATA_SPEC_LANES=4`, `STRATA_SOLO_PIPELINE=1`, `STRATA_READ_YIELD=1`, `STRATA_PIPE_OVERLAP_MIN=8192`, `STRATA_PIPE_OVERLAP_PRIO=0`, `STRATA_PARK_CKPT_CANCEL=1`, `STRATA_SLOT_GIVEBACK_DIRECT=1`, `STRATA_GIVEBACK_MOVE=1`, `STRATA_ADAPT_NOWAIT=1`, `STRATA_SERVE_STOP_SKIP=0`

## Method

Run by `python tools/strata_bench.py --clients 16 --long --runs 2` against the HTTP API of a Strata server (already running); model loading is not timed. One warm-up chat and a 1K prompt are discarded first. Every prompt starts with a unique tag, so the conversation cache cannot help the fresh-prompt tests.

- short chat: the three questions of `tools/ab_engine.py`, up to 100 new tokens, 2 runs
- 4K / 16K prompts: generated word lists sized by a calibration request, 24 new tokens, 2 fresh prompts each
- agent session: system prompt and four tools, then 5 turns that each add about 1500 words of a project file and continue from the model's own earlier answers (the way agent clients resend a conversation), 64 new tokens per turn, 2 sessions; the cache numbers come from the answer's usage (`cached_tokens`) and timings (`prompt_n`)
- concurrency (when run): N requests sent at the same moment, total tokens over the wall time of the burst, latency over all requests

## Results

| Configuration | Actual prompt tokens | Reused tokens | Generated tokens | Runs | Prompt tok/s median and range | Decode tok/s median and range | TTFT seconds median and range |
| --- | ---: | ---: | ---: | ---: | --- | --- | --- |
| short chat | 46 (43-51) | 0 | 100 (100-100) | 6 | not measured | 164.2 (142.8-236.1) | 0.19 (0.17-0.24) |
| 4K prompt, fresh | 4019 (4019-4019) | 0 (0-0) | 24 cap | 2 | 5854.2 (5626.5-6082.0) | not measured | 0.71 (0.68-0.73) |
| 16K prompt, fresh | 16058 (16058-16058) | 0 (0-0) | 24 cap | 2 | 7236.8 (7143.9-7329.7) | not measured | 2.25 (2.22-2.28) |
| 32K prompt, fresh | 32049 (32049-32049) | 0 (0-0) | 24 cap | 2 | 7434.2 (7302.5-7566.0) | not measured | 4.35 (4.28-4.43) |
| agent session, follow-up turns | 15694 (15682-15707) at the last turn | see below | up to 64 | 2 | see below | 160.0 (136.3-194.3) | 0.75 (0.47-1.02) |

Ranges are the lowest and highest of the runs; `Runs` counts requests that returned a token.

### Agent session (conversation cache)

Cache hit over the follow-up turns: 71.5 % (71.5-71.5); earlier-turn tokens read again per session: 5 (5-5) (earlier turns that the cache did not hold; the 14832 (14832-14832) new tokens of the files are read once); first turn (nothing cached) first token: 0.50 s (0.43-0.57). Corpus: `repo_docs` (af07add01e94) [README.md, docs/HOW_IT_WORKS.md, docs/DETAILS.md, docs/INSTALL.md, docs/MODELS.md].

| Turn (run 1) | Prompt tokens | Reused | Read | Prompt tok/s | First token (s) | Decode tok/s |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 609 | 0 | 609 | 1481.0 | 0.428 | 131.6 |
| 1 | 5752 | 621 | 5131 | 5188.6 | 1.018 | 168.6 |
| 2 | 7288 | 5815 | 1473 | 3270.4 | 0.472 | 163.8 |
| 3 | 10585 | 7351 | 3234 | 4421.1 | 0.756 | 142.6 |
| 4 | 12719 | 10648 | 2071 | 3408.5 | 0.632 | 136.3 |
| 5 | 15682 | 12754 | 2928 | 3957.8 | 0.764 | 159.2 |

### Concurrency: 16 clients

Total 246.7 tok/s (241.3-252.1); first token p50 2.578 s, p95 6.7 s; request latency p50 6.92 s, p95 8.444 s; errors 0. Server parallel slots: 12 (requests beyond that wait their turn).

Per-request data: `results.json`. Engine log lines from the start: `engine-log-excerpt.txt` (when this run started the server).

## Correctness and limitations

Not measured: this is a speed suite. The conversation uses the model's own replies, so token counts differ a little between runs. Machine details come from the server, `nvidia-smi`/`rocm-smi` and the OS; background load is not recorded. Total time of the suite: 51 s.

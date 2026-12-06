# Community benchmark on NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090

Measured on 2026-12-06 with `tools/strata_bench.py` (suite 1, 2 runs per test, medians with ranges). Speeds are the engine's own timings; first-token times are measured by the client over HTTP. Speed only: no correctness check was run.

## Hardware and software

- GPU and VRAM: NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090, 96 GiB VRAM
- CPU: AMD Ryzen Threadripper 3990X 64-Core Processor (64 cores, 128 threads); installed RAM: 251.5 GiB; storage: sda     Samsung SSD 860 EVO 500GB sata; nvme1n1 CT1000P310SSD8            nvme; nvme2n1 CT1000P310SSD8            nvme; nvme0n1 CT1000P310SSD8            nvme
- OS: Linux 7.0.0-38-generic; GPU driver: 580.196.07; CUDA (driver supports up to): 13.0
- Strata: project 0.1.75.0, commit not a git checkout; engine 0.1.75.0
- GPU detail (after the run, near idle): power_limit_w=380.00, power_draw_w=322.00, pcie=gen3 x16, pstate=P2, temp_c=70
- GPU detail (after the run, near idle): power_limit_w=380.00, power_draw_w=319.74, pcie=gen3 x16, pstate=P2, temp_c=68
- GPU detail (after the run, near idle): power_limit_w=380.00, power_draw_w=316.05, pcie=gen4 x8, pstate=P2, temp_c=62
- GPU detail (after the run, near idle): power_limit_w=380.00, power_draw_w=328.20, pcie=gen4 x8, pstate=P2, temp_c=74
- Background workloads: not recorded (GPU power limit/draw read above)

## Model and configuration

- Model and quantization: qwen3.8-flash-next-unsloth-ud-iq4_xs
- Context: 262144 tokens; parallel slots: 12
- Settings: the install's own configuration, unchanged; thinking off for the suite; temperature 0

```text
strata-228-stock --pack unsloth-ud-iq4_xs-v31 --native Qwen3.8-Flash-Next-UD-IQ4_XS-00001-of-00004.gguf --expert-profile expert-profile.bin --expert-cache auto --prefill 512 --spec 4 --spec-min-p 0.5 --mtp rt --max-context 262144 --kv int8 --resident-experts --trim-stage-weights --ple-io ram --aux-cpus 65-127 --conversation-cache-mib 126976 --conversation-cache-slots 448 --kv-resident 28672 --conversation-cache-min-free-mib 16384 --conversation-cache-min-tokens 1024 --vision --prompt-cache-every 8192 --prompt-cache 12 --conversation-spill-dir strata-kvspill-w228 --conversation-spill-mib 512000
```

Environment of the config: `STRATA_MMQ_DIRECT=1`, `STRATA_SLOT_COPY_DIRECT=1`, `STRATA_PIPE_BYIELD_NODRAIN=1`, `STRATA_ADMIT_MERGE_FIRST=1`, `STRATA_CKPT_POOL=1`, `STRATA_CKPT_THREADS=1`, `STRATA_SLOT_CKPT_MOVE=1`, `STRATA_SLOT_COPY_BATCHSYNC=1`, `STRATA_SPLIT_MTP_BATCH=1`, `STRATA_MMQ_GROUP_SORT=1`, `STRATA_BATCH_SELF_COMMIT=1`, `STRATA_NAN_GUARD=0`, `STRATA_QSA_SLOTS=1`, `STRATA_HANDOFF_PIPE=8`, `STRATA_KV_PREFETCH=1`, `STRATA_GR_FAST=1`, `STRATA_GR_NORM_FAST=1`, `STRATA_MMVF_ROWS=1`, `STRATA_SERVE_STOP_BOUND=1`, `STRATA_GDN_TC=0`, `STRATA_GDN_CONVL2=0`, `STRATA_PROMPT_ATTN_IMMA=0`, `STRATA_AUTO_NOBORROW=0`, `STRATA_PF_W16_CACHE_MIB=0`, `STRATA_MMQ_KQ=0`, `STRATA_BATCH_GDN_GROUPS=1`, `STRATA_BATCH_ATTN_ROWS=1`, `STRATA_CKPT_POOL_READY=4`, `STRATA_ATTN_DAILY=0`

## Method

Run by `python tools/strata_bench.py --clients 16 --long --runs 2` against the HTTP API of a Strata server (already running); model loading is not timed. One warm-up chat and a 1K prompt are discarded first. Every prompt starts with a unique tag, so the conversation cache cannot help the fresh-prompt tests.

- short chat: the three questions of `tools/ab_engine.py`, up to 100 new tokens, 2 runs
- 4K / 16K prompts: generated word lists sized by a calibration request, 24 new tokens, 2 fresh prompts each
- agent session: system prompt and four tools, then 5 turns that each add about 1500 words of a project file and continue from the model's own earlier answers (the way agent clients resend a conversation), 64 new tokens per turn, 2 sessions; the cache numbers come from the answer's usage (`cached_tokens`) and timings (`prompt_n`)
- concurrency (when run): N requests sent at the same moment, total tokens over the wall time of the burst, latency over all requests

## Results

| Configuration | Actual prompt tokens | Reused tokens | Generated tokens | Runs | Prompt tok/s median and range | Decode tok/s median and range | TTFT seconds median and range |
| --- | ---: | ---: | ---: | ---: | --- | --- | --- |
| short chat | 46 (43-51) | 0 | 100 (100-100) | 6 | not measured | 143.3 (121.0-195.4) | 0.20 (0.17-0.33) |
| 4K prompt, fresh | 4019 (4019-4019) | 0 (0-0) | 24 cap | 2 | 5023.4 (4584.8-5462.1) | not measured | 0.82 (0.75-0.90) |
| 16K prompt, fresh | 16058 (16058-16058) | 0 (0-0) | 24 cap | 2 | 6205.1 (6026.6-6383.6) | not measured | 2.62 (2.54-2.69) |
| 32K prompt, fresh | 32049 (32049-32049) | 0 (0-0) | 24 cap | 2 | 6489.4 (6096.3-6882.6) | not measured | 5.00 (4.69-5.29) |
| agent session, follow-up turns | 15680 (15678-15683) at the last turn | see below | up to 64 | 2 | see below | 135.9 (128.4-161.9) | 0.83 (0.53-1.20) |

Ranges are the lowest and highest of the runs; `Runs` counts requests that returned a token.

### Agent session (conversation cache)

Cache hit over the follow-up turns: 71.5 % (71.5-71.5); earlier-turn tokens read again per session: 5 (5-5) (earlier turns that the cache did not hold; the 14832 (14831-14832) new tokens of the files are read once); first turn (nothing cached) first token: 0.83 s (0.71-0.94). Corpus: `repo_docs` (af07add01e94) [README.md, docs/HOW_IT_WORKS.md, docs/DETAILS.md, docs/INSTALL.md, docs/MODELS.md].

| Turn (run 1) | Prompt tokens | Reused | Read | Prompt tok/s | First token (s) | Decode tok/s |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 609 | 0 | 609 | 872.5 | 0.715 | 106.2 |
| 1 | 5749 | 618 | 5131 | 4354.9 | 1.204 | 135.8 |
| 2 | 7285 | 5812 | 1473 | 2870.2 | 0.535 | 150.9 |
| 3 | 10582 | 7348 | 3234 | 3799.3 | 0.875 | 154.4 |
| 4 | 12716 | 10645 | 2071 | 3195.0 | 0.673 | 129.7 |
| 5 | 15683 | 12755 | 2928 | 3629.6 | 0.831 | 161.9 |

### Concurrency: 16 clients

Total 238.8 tok/s (227.2-250.3); first token p50 2.661 s, p95 7.109 s; request latency p50 6.734 s, p95 9.006 s; errors 0. Server parallel slots: 12 (requests beyond that wait their turn).

Per-request data: `results.json`. Engine log lines from the start: `engine-log-excerpt.txt` (when this run started the server).

## Correctness and limitations

Not measured: this is a speed suite. The conversation uses the model's own replies, so token counts differ a little between runs. Machine details come from the server, `nvidia-smi`/`rocm-smi` and the OS; background load is not recorded. Total time of the suite: 57 s.

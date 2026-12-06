# Community benchmark on NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090

Measured on 2026-12-06 with `tools/strata_bench.py` (suite 1, 2 runs per test, medians with ranges). Speeds are the engine's own timings; first-token times are measured by the client over HTTP. Speed only: no correctness check was run.

## Hardware and software

- GPU and VRAM: NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090, 96 GiB VRAM
- CPU: AMD Ryzen Threadripper 3990X 64-Core Processor (64 cores, 128 threads); installed RAM: 251.5 GiB; storage: sda     Samsung SSD 860 EVO 500GB sata; nvme1n1 CT1000P310SSD8            nvme; nvme2n1 CT1000P310SSD8            nvme; nvme0n1 CT1000P310SSD8            nvme
- OS: Linux 7.0.0-38-generic; GPU driver: 580.196.07; CUDA (driver supports up to): 13.0
- Strata: project 0.1.75.0, commit not a git checkout; engine 0.1.75.0
- GPU detail (after the run, near idle): power_limit_w=380.00, power_draw_w=324.67, pcie=gen3 x16, pstate=P2, temp_c=69
- GPU detail (after the run, near idle): power_limit_w=380.00, power_draw_w=337.19, pcie=gen3 x16, pstate=P2, temp_c=64
- GPU detail (after the run, near idle): power_limit_w=380.00, power_draw_w=352.36, pcie=gen4 x8, pstate=P2, temp_c=63
- GPU detail (after the run, near idle): power_limit_w=380.00, power_draw_w=365.59, pcie=gen4 x8, pstate=P2, temp_c=77
- Background workloads: not recorded (GPU power limit/draw read above)

## Model and configuration

- Model and quantization: qwen4-35b-a3b-ud-q8_k_xl
- Context: 262144 tokens; parallel slots: 16
- Settings: the install's own configuration, unchanged; thinking off for the suite; temperature 0

```text
strata-228m2-q4lite --pack qwen4-35b-a3b-ud-q8_k_xl --native trunk40.gguf --native-dense-gguf trunk40.gguf --ple-gguf Qwen4-35B-A3B-UD-Q8_K_XL-00002-of-00002.gguf --expert-profile expert-profile-40x256.bin --expert-cache auto --prefill 2048 --vram-reserve-mib 512 --kv int8 --spec 2 --max-context 262144 --kv-resident 20480 --conversation-spill-dir strata-kvspill-w228q8m2 --conversation-cache-mib 98304 --conversation-cache-slots 448 --conversation-cache-min-free-mib 16384 --conversation-cache-min-tokens 1024
```

Environment of the config: `STRATA_PIPED_CONCURRENT=1`, `STRATA_NO_ARENA_THP=1`, `STRATA_SLOT_COPY_DIRECT=1`, `STRATA_PIPE_BYIELD_NODRAIN=1`, `STRATA_ADMIT_MERGE_FIRST=1`, `STRATA_CKPT_POOL=1`, `STRATA_CKPT_THREADS=1`, `STRATA_SLOT_CKPT_MOVE=1`, `STRATA_SLOT_COPY_BATCHSYNC=1`, `STRATA_SPLIT_MTP_BATCH=1`, `STRATA_BATCH_SELF_COMMIT=1`, `STRATA_NAN_GUARD=0`, `STRATA_QSA_SLOTS=1`, `STRATA_HANDOFF_PIPE=8`, `STRATA_SLOT_PARK=1`, `STRATA_KV_PREFETCH=1`, `STRATA_SLOT_CHAIN_REUSE=1`, `STRATA_GIVEBACK_CHECKS=1`, `STRATA_MSG_CKPT_TAIL=8192`, `STRATA_QSA_SLOTS_STREAM=1`, `STRATA_GR_FAST=1`, `STRATA_GR_DOWN_PF=2`, `STRATA_GR_NORM_FAST=1`, `STRATA_EARLY_SAMPLE=1`, `STRATA_MMVF_ROWS=1`, `STRATA_PARK_BORROW=1`, `STRATA_CONV_MMAP=1`, `STRATA_GATE_EVICT=1`, `STRATA_PARK_CAPTURE=1`, `STRATA_SERVE_STOP_BOUND=1`, `STRATA_GDN_TC=0`, `STRATA_GDN_CONVL2=0`, `STRATA_PROMPT_ATTN_IMMA=0`, `STRATA_AUTO_NOBORROW=0`, `STRATA_PF_W16_CACHE_MIB=0`, `STRATA_BATCH_GDN_GROUPS=1`, `STRATA_BATCH_ATTN_ROWS=1`, `STRATA_CKPT_POOL_READY=4`, `STRATA_ATTN_DAILY=0`, `STRATA_PIPE_OVERLAP=1`, `STRATA_PIPE_OVERLAP_KVS=1`, `STRATA_SPEC_LANES=4`, `STRATA_SOLO_PIPELINE=1`, `STRATA_READ_YIELD=1`, `STRATA_PIPE_OVERLAP_MIN=8192`, `STRATA_PIPE_OVERLAP_PRIO=0`, `STRATA_PARK_CKPT_CANCEL=1`, `STRATA_SLOT_GIVEBACK_DIRECT=1`, `STRATA_GIVEBACK_MOVE=1`, `STRATA_CONV_TIER_DIR=strata-kvspill-w228q8m2`, `STRATA_CONV_TIER_WRITE_GB_DAY=1000`, `STRATA_CONV_TIER_CAP_GB=500`

## Method

Run by `python tools/strata_bench.py --clients 16 --long --runs 2` against the HTTP API of a Strata server (already running); model loading is not timed. One warm-up chat and a 1K prompt are discarded first. Every prompt starts with a unique tag, so the conversation cache cannot help the fresh-prompt tests.

- short chat: the three questions of `tools/ab_engine.py`, up to 100 new tokens, 2 runs
- 4K / 16K prompts: generated word lists sized by a calibration request, 24 new tokens, 2 fresh prompts each
- agent session: system prompt and four tools, then 5 turns that each add about 1500 words of a project file and continue from the model's own earlier answers (the way agent clients resend a conversation), 64 new tokens per turn, 2 sessions; the cache numbers come from the answer's usage (`cached_tokens`) and timings (`prompt_n`)
- concurrency (when run): N requests sent at the same moment, total tokens over the wall time of the burst, latency over all requests

## Results

| Configuration | Actual prompt tokens | Reused tokens | Generated tokens | Runs | Prompt tok/s median and range | Decode tok/s median and range | TTFT seconds median and range |
| --- | ---: | ---: | ---: | ---: | --- | --- | --- |
| short chat | 57 (54-62) | 0 | 100 (100-100) | 6 | not measured | 184.8 (181.1-234.1) | 0.16 (0.14-0.19) |
| 4K prompt, fresh | 4020 (4020-4020) | 0 (0-0) | 24 cap | 2 | 7173.6 (7149.2-7197.9) | not measured | 0.58 (0.57-0.58) |
| 16K prompt, fresh | 16058 (16058-16058) | 0 (0-0) | 24 cap | 2 | 12825.6 (12675.0-12976.2) | not measured | 1.28 (1.26-1.29) |
| 32K prompt, fresh | 32049 (32049-32049) | 0 (0-0) | 24 cap | 2 | 14503.5 (14273.8-14733.1) | not measured | 2.25 (2.21-2.28) |
| agent session, follow-up turns | 15601 (15592-15610) at the last turn | see below | up to 64 | 2 | see below | 188.9 (177.4-212.1) | 0.58 (0.45-0.67) |

Ranges are the lowest and highest of the runs; `Runs` counts requests that returned a token.

### Agent session (conversation cache)

Cache hit over the follow-up turns: 71.3 % (71.3-71.3); earlier-turn tokens read again per session: 5 (5-5) (earlier turns that the cache did not hold; the 14819 (14819-14819) new tokens of the files are read once); first turn (nothing cached) first token: 0.31 s (0.28-0.34). Corpus: `repo_docs` (af07add01e94) [README.md, docs/HOW_IT_WORKS.md, docs/DETAILS.md, docs/INSTALL.md, docs/MODELS.md].

| Turn (run 1) | Prompt tokens | Reused | Read | Prompt tok/s | First token (s) | Decode tok/s |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 546 | 0 | 546 | 2061.9 | 0.277 | 198.9 |
| 1 | 5688 | 559 | 5129 | 7900.5 | 0.67 | 200.4 |
| 2 | 7209 | 5739 | 1470 | 3254.4 | 0.469 | 188.3 |
| 3 | 10500 | 7269 | 3231 | 5772.7 | 0.579 | 202.8 |
| 4 | 12622 | 10554 | 2068 | 3998.5 | 0.536 | 208.6 |
| 5 | 15592 | 12666 | 2926 | 5162.3 | 0.587 | 178.6 |

### Concurrency: 16 clients

Total 538.7 tok/s (523.4-554.0); first token p50 1.098 s, p95 1.955 s; request latency p50 3.769 s, p95 3.904 s; errors 0. Server parallel slots: 16 (requests beyond that wait their turn).

Per-request data: `results.json`. Engine log lines from the start: `engine-log-excerpt.txt` (when this run started the server).

## Correctness and limitations

Not measured: this is a speed suite. The conversation uses the model's own replies, so token counts differ a little between runs. Machine details come from the server, `nvidia-smi`/`rocm-smi` and the OS; background load is not recorded. Total time of the suite: 31 s.

# Community benchmark on NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090

Measured on 2026-12-06 with `tools/strata_bench.py` (suite 1, 2 runs per test, medians with ranges). Speeds are the engine's own timings; first-token times are measured by the client over HTTP. Speed only: no correctness check was run.

## Hardware and software

- GPU and VRAM: NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090, 96 GiB VRAM
- CPU: AMD Ryzen Threadripper 3990X 64-Core Processor (64 cores, 128 threads); installed RAM: 251.5 GiB; storage: sda     Samsung SSD 860 EVO 500GB sata; nvme1n1 CT1000P310SSD8            nvme; nvme2n1 CT1000P310SSD8            nvme; nvme0n1 CT1000P310SSD8            nvme
- OS: Linux 7.0.0-38-generic; GPU driver: 580.196.07; CUDA (driver supports up to): 13.0
- Strata: project 0.1.75.0, commit not a git checkout; engine 0.1.75.0
- GPU detail (after the run, near idle): power_limit_w=380.00, power_draw_w=236.90, pcie=gen3 x16, pstate=P2, temp_c=65
- GPU detail (after the run, near idle): power_limit_w=380.00, power_draw_w=285.40, pcie=gen3 x16, pstate=P2, temp_c=65
- GPU detail (after the run, near idle): power_limit_w=380.00, power_draw_w=294.66, pcie=gen4 x8, pstate=P2, temp_c=59
- GPU detail (after the run, near idle): power_limit_w=380.00, power_draw_w=362.55, pcie=gen4 x8, pstate=P2, temp_c=75
- Background workloads: not recorded (GPU power limit/draw read above)

## Model and configuration

- Model and quantization: qwen4-35b-a3b-ud-q4_k_xl
- Context: 262144 tokens; parallel slots: 16
- Settings: the install's own configuration, unchanged; thinking off for the suite; temperature 0

```text
strata-228-q4lite --pack qwen4-35b-a3b-ud-q4_k_xl --native trunk40.gguf --native-dense-gguf trunk40.gguf --ple-gguf Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf --expert-profile expert-profile-40x256.bin --expert-cache auto --prefill 2048 --vram-reserve-mib 512 --kv int8 --spec 2 --max-context 262144 --kv-resident 20480 --conversation-spill-dir strata-kvspill-w228q4
```

Environment of the config: `STRATA_PIPED_CONCURRENT=1`, `STRATA_NO_ARENA_THP=1`

## Method

Run by `python tools/strata_bench.py --clients 16 --long --runs 2` against the HTTP API of a Strata server (already running); model loading is not timed. One warm-up chat and a 1K prompt are discarded first. Every prompt starts with a unique tag, so the conversation cache cannot help the fresh-prompt tests.

- short chat: the three questions of `tools/ab_engine.py`, up to 100 new tokens, 2 runs
- 4K / 16K prompts: generated word lists sized by a calibration request, 24 new tokens, 2 fresh prompts each
- agent session: system prompt and four tools, then 5 turns that each add about 1500 words of a project file and continue from the model's own earlier answers (the way agent clients resend a conversation), 64 new tokens per turn, 2 sessions; the cache numbers come from the answer's usage (`cached_tokens`) and timings (`prompt_n`)
- concurrency (when run): N requests sent at the same moment, total tokens over the wall time of the burst, latency over all requests

## Results

| Configuration | Actual prompt tokens | Reused tokens | Generated tokens | Runs | Prompt tok/s median and range | Decode tok/s median and range | TTFT seconds median and range |
| --- | ---: | ---: | ---: | ---: | --- | --- | --- |
| short chat | 57 (54-62) | 0 | 100 (100-100) | 6 | not measured | 226.2 (202.3-268.3) | 0.16 (0.16-0.17) |
| 4K prompt, fresh | 4020 (4020-4020) | 0 (0-0) | 24 cap | 2 | 6127.9 (6083.5-6172.3) | not measured | 0.67 (0.67-0.67) |
| 16K prompt, fresh | 16058 (16058-16058) | 0 (0-0) | 24 cap | 2 | 10005.0 (9944.3-10065.8) | not measured | 1.63 (1.62-1.64) |
| 32K prompt, fresh | 32049 (32049-32049) | 0 (0-0) | 24 cap | 2 | 10921.5 (10771.0-11072.0) | not measured | 2.97 (2.93-3.01) |
| agent session, follow-up turns | 15584 (15580-15587) at the last turn | see below | up to 64 | 2 | see below | 220.4 (197.7-232.3) | 0.65 (0.47-0.78) |

Ranges are the lowest and highest of the runs; `Runs` counts requests that returned a token.

### Agent session (conversation cache)

Cache hit over the follow-up turns: 71.3 % (71.3-71.3); earlier-turn tokens read again per session: 5 (5-5) (earlier turns that the cache did not hold; the 14819 (14819-14819) new tokens of the files are read once); first turn (nothing cached) first token: 0.36 s (0.28-0.44). Corpus: `repo_docs` (af07add01e94) [README.md, docs/HOW_IT_WORKS.md, docs/DETAILS.md, docs/INSTALL.md, docs/MODELS.md].

| Turn (run 1) | Prompt tokens | Reused | Read | Prompt tok/s | First token (s) | Decode tok/s |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 546 | 0 | 546 | 2019.2 | 0.282 | 231.4 |
| 1 | 5688 | 559 | 5129 | 6728.3 | 0.781 | 225.6 |
| 2 | 7211 | 5741 | 1470 | 3229.3 | 0.47 | 232.3 |
| 3 | 10497 | 7266 | 3231 | 5065.1 | 0.656 | 197.7 |
| 4 | 12616 | 10548 | 2068 | 3771.7 | 0.565 | 222.5 |
| 5 | 15587 | 12661 | 2926 | 4491.9 | 0.67 | 209.1 |

### Concurrency: 16 clients

Total 452.7 tok/s (436.3-469.2); first token p50 1.593 s, p95 2.832 s; request latency p50 4.0 s, p95 4.597 s; errors 0. Server parallel slots: 16 (requests beyond that wait their turn).

Per-request data: `results.json`. Engine log lines from the start: `engine-log-excerpt.txt` (when this run started the server).

## Correctness and limitations

Not measured: this is a speed suite. The conversation uses the model's own replies, so token counts differ a little between runs. Machine details come from the server, `nvidia-smi`/`rocm-smi` and the OS; background load is not recorded. Total time of the suite: 35 s.

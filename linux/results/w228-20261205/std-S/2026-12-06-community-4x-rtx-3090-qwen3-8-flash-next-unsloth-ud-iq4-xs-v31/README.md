# Community benchmark on NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090

Measured on 2026-12-06 with `tools/strata_bench.py` (suite 1, 2 runs per test, medians with ranges). Speeds are the engine's own timings; first-token times are measured by the client over HTTP. Speed only: no correctness check was run.

## Hardware and software

- GPU and VRAM: NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090 + NVIDIA GeForce RTX 3090, 96 GiB VRAM
- CPU: AMD Ryzen Threadripper 3990X 64-Core Processor (64 cores, 128 threads); installed RAM: 251.5 GiB; storage: sda     Samsung SSD 860 EVO 500GB sata; nvme1n1 CT1000P310SSD8            nvme; nvme2n1 CT1000P310SSD8            nvme; nvme0n1 CT1000P310SSD8            nvme
- OS: Linux 7.0.0-38-generic; GPU driver: 580.196.07; CUDA (driver supports up to): 13.0
- Strata: project 0.1.75.0, commit not a git checkout; engine 0.1.75.0
- GPU detail (after the run, near idle): power_limit_w=380.00, power_draw_w=138.12, pcie=gen3 x16, pstate=P2, temp_c=61
- GPU detail (after the run, near idle): power_limit_w=380.00, power_draw_w=171.83, pcie=gen3 x16, pstate=P2, temp_c=58
- GPU detail (after the run, near idle): power_limit_w=380.00, power_draw_w=193.73, pcie=gen4 x8, pstate=P2, temp_c=50
- GPU detail (after the run, near idle): power_limit_w=380.00, power_draw_w=349.25, pcie=gen4 x8, pstate=P2, temp_c=68
- Background workloads: not recorded (GPU power limit/draw read above)

## Model and configuration

- Model and quantization: qwen3.8-flash-next-unsloth-ud-iq4_xs-v31
- Context: 131072 tokens; parallel slots: 1
- Settings: the install's own configuration, unchanged; thinking off for the suite; temperature 0

```text
strata-228-stock --pack unsloth-ud-iq4_xs-v31 --native Qwen3.8-Flash-Next-UD-IQ4_XS-00001-of-00004.gguf --expert-profile expert-profile.bin --expert-cache auto --prefill auto --spec 4 --spec-min-p 0.5 --mtp rt --max-context 131072 --kv int8 --ple-io ram --kv-resident 32768 --vision --conversation-spill-dir strata-kvspill-w228s
```

Environment of the config: `STRATA_ROUTE_TAIL_SKIP=0`

## Method

Run by `python tools/strata_bench.py --clients 16 --long --runs 2` against the HTTP API of a Strata server (already running); model loading is not timed. One warm-up chat and a 1K prompt are discarded first. Every prompt starts with a unique tag, so the conversation cache cannot help the fresh-prompt tests.

- short chat: the three questions of `tools/ab_engine.py`, up to 100 new tokens, 2 runs
- 4K / 16K prompts: generated word lists sized by a calibration request, 24 new tokens, 2 fresh prompts each
- agent session: system prompt and four tools, then 5 turns that each add about 1500 words of a project file and continue from the model's own earlier answers (the way agent clients resend a conversation), 64 new tokens per turn, 2 sessions; the cache numbers come from the answer's usage (`cached_tokens`) and timings (`prompt_n`)
- concurrency (when run): N requests sent at the same moment, total tokens over the wall time of the burst, latency over all requests

## Results

| Configuration | Actual prompt tokens | Reused tokens | Generated tokens | Runs | Prompt tok/s median and range | Decode tok/s median and range | TTFT seconds median and range |
| --- | ---: | ---: | ---: | ---: | --- | --- | --- |
| short chat | 46 (43-51) | 0 | 100 (100-100) | 6 | not measured | 148.9 (135.3-203.8) | 0.24 (0.21-0.25) |
| 4K prompt, fresh | 4019 (4019-4019) | 0 (0-0) | 24 cap | 2 | 2653.6 (2635.2-2672.0) | not measured | 1.53 (1.52-1.54) |
| 16K prompt, fresh | 16058 (16058-16058) | 0 (0-0) | 24 cap | 2 | 4387.1 (4382.6-4391.6) | not measured | 3.68 (3.68-3.69) |
| 32K prompt, fresh | 32049 (32049-32049) | 0 (0-0) | 24 cap | 2 | 5945.1 (5884.8-6005.4) | not measured | 5.43 (5.37-5.48) |
| agent session, follow-up turns | 15685 (15683-15687) at the last turn | see below | up to 64 | 2 | see below | 151.1 (136.1-184.5) | 1.25 (0.75-1.95) |

Ranges are the lowest and highest of the runs; `Runs` counts requests that returned a token.

### Agent session (conversation cache)

Cache hit over the follow-up turns: 71.5 % (71.5-71.5); earlier-turn tokens read again per session: 5 (5-5) (earlier turns that the cache did not hold; the 14832 (14832-14832) new tokens of the files are read once); first turn (nothing cached) first token: 0.64 s (0.52-0.76). Corpus: `repo_docs` (af07add01e94) [README.md, docs/HOW_IT_WORKS.md, docs/DETAILS.md, docs/INSTALL.md, docs/MODELS.md].

| Turn (run 1) | Prompt tokens | Reused | Read | Prompt tok/s | First token (s) | Decode tok/s |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 609 | 0 | 609 | 1209.5 | 0.518 | 113.0 |
| 1 | 5749 | 618 | 5131 | 2662.3 | 1.95 | 158.3 |
| 2 | 7285 | 5812 | 1473 | 1875.5 | 0.803 | 146.4 |
| 3 | 10582 | 7348 | 3234 | 2390.1 | 1.374 | 136.1 |
| 4 | 12716 | 10645 | 2071 | 2063.8 | 1.024 | 139.8 |
| 5 | 15683 | 12755 | 2928 | 2350.9 | 1.267 | 164.6 |

### Concurrency: 16 clients

Total 98.6 tok/s (97.4-99.7); first token p50 10.28 s, p95 19.055 s; request latency p50 11.262 s, p95 20.095 s; errors 0. Server parallel slots: 1 (requests beyond that wait their turn).

Per-request data: `results.json`. Engine log lines from the start: `engine-log-excerpt.txt` (when this run started the server).

## Correctness and limitations

Not measured: this is a speed suite. The conversation uses the model's own replies, so token counts differ a little between runs. Machine details come from the server, `nvidia-smi`/`rocm-smi` and the OS; background load is not recorded. Total time of the suite: 89 s.

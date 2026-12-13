# Qwen4-35B-A3B UD-Q4_K_XL on the RTX 5090 (Windows), 2026-12-07

First run of Qwen4 on the local PC (1x RTX 5090 32 GB, 64 GB RAM, Windows 11), compared with Qwen3.8 Flash-Next
UD-IQ4_XS v3.1 (preset v31-5090) on the same card.

## Setup

- Engine: `merge-228-l6b` (Niko1221/Strata v0.2.28 e654c3151 + `linux/patches/v0.2.28-merge`), built on Windows with
  `windows/build-q4lite-sm120.bat`: `-DSTRATA_GEOMETRY=q4_lite`, `CMAKE_CUDA_ARCHITECTURES=120`, NATIVE_EXPERTS, Q6K_EXPERTS.
  **CUDA 12.8** (production on Linux uses CUDA 13.0), MSVC 19.35, CMake 4.5 from pip (VS 2022's CMake 3.25 has no CUDA20 dialect).
- Server: `Strata-228m/terminal/serve/server.py` with the existing `Strata/.venv` (via `_run-strata-228m.cmd`).
- Model prep: `windows/prep-qwen4-win.sh` (port of `linux/prep-qwen4.sh`): trunk40.gguf (24.1 GB), pack (783 MB, compat-bf16),
  MTP runtime from Unsloth's `mtp-Qwen4-35B-A3B-Q8_0.gguf` (1.9 GB), uniform 40x256 expert profile.
- Run config: `strata-configs/strata-qwen4-ud-q4_k_xl.json`: `--spec 2`, `--prefill 2048`, `--kv int8`, 128K context,
  `--kv-resident 32768`, conversation cache 8 GiB / 24 slots, `parallel` 8, MTP (`qwen4_mtp_mode` on, spec 3),
  vision on the CPU (own-tower `strata-vision`, `windows/build-vision.bat`), `STRATA_PIPED_CONCURRENT=1`.
- VRAM: 9,165 of 10,240 expert slots (17.8 GiB) in the expert cache, ~1.1 GiB free with everything loaded.
- **At most 8 parallel slots**: this build's batch/verify window holds 8 rows ("--batch 16: ... so 8 slots"); more than 8
  needs a layer split (several GPUs). 16 users therefore queue (TTFT p50 ~10 s at 16 users).
- `STRATA_HC_Q8` was left at the engine default (1): no "verify: layer 0 never rang" in ~200 requests, unlike engine 0.1.66.

## Smoke test

Chat (DE) correct; thinking levels low / medium / xhigh honoured (18 / 116 / 129 reasoning tokens on the test prompts);
vision: four-quadrant test picture read correctly ("Oben links: Rot | Oben rechts: Grün / Unten links: Blau | Unten rechts: Gelb").

## Throughput

`linux/bench_concurrency.py`, 2 requests per user, 512 output tokens, greedy, thinking off (bench default). agg = total
output tok/s, dec = decode tok/s per user (p50), TTFT p50 in s. Raw: `*.jsonl` / `*.requests.jsonl` in this folder.

Short prompt (~170 tokens):

| Users | Qwen4 Q4_K_XL + MTP | Qwen4 Q4_K_XL, no MTP | Qwen3.8 IQ4_XS v3.1 (preset, 1 slot, DFlash2) |
| ---: | --- | --- | --- |
| 1 | agg 307, dec **336**, TTFT 0.14 | agg 245, dec 262, TTFT 0.14 | agg 159, dec 179, TTFT 0.36 |
| 4 | agg 375, dec 101 | agg **411**, dec 109 | agg 157 (queued, TTFT 7.1) |
| 8 | – | agg **419**, dec 56 | agg 160 (queued, TTFT 9.9) |
| 16 | agg 396 (8 slots, 16 asked) | agg 421 (8 slots) | – |

Long prompt (~1,230 tokens):

| Users | Qwen4 Q4_K_XL + MTP | Qwen4 Q4_K_XL, no MTP | Qwen3.8 IQ4_XS v3.1 |
| ---: | --- | --- | --- |
| 1 | agg 264, dec **340**, TTFT 0.43 | agg 213, dec 261, TTFT 0.45 | agg 141, dec 176, TTFT 0.73 |
| 4 | agg 311, dec 90 | agg 318, dec 93 | agg 143 (queued) |
| 8 | – | agg 286, dec 39 | agg 139 (queued) |
| 16 | agg 325 (8 slots) | agg 283 (8 slots) | – |

## Verdict

- Qwen4 Q4_K_XL is ~2.1x faster than Qwen3.8 v3.1 for one user (336 vs 179 tok/s decode) and ~2.6x in total with 4-8
  users, because the v3.1 preset serves one request at a time.
- MTP: +28 % for one user (336 vs 262), -9 % / -6 % total at 4 / 16 users with short prompts (long prompts: -2 % at 4, +15 % at 16); kept **on** (single chats
  dominate). With mostly parallel batch traffic, `qwen4_mtp_mode: "off"` is the better setting.
- Not measured yet: answer quality vs Flash-Next on this card (the Linux quality set covers Q8 vs Flash-Next).

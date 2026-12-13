# Qwen4 on Windows with an RTX 4090

This profile runs Qwen4-35B-A3B Compact v3 on a single RTX 4090 with 24 GB of dedicated VRAM and 96 GiB of system RAM. The Compact v3 weights, Q8_0 lookup table and MTP sidecar total 37,398,263,664 bytes (34.83 GiB). Balanced v3 is available as an optional quality comparison and adds 24,869,666,816 bytes (23.16 GiB). The two builds share the lookup table, tokenizer and drafter. [Strata v0.2.30 release](https://github.com/Niko1221/Strata/releases/tag/v0.2.30)

## Install and start

Use Windows x64, an NVIDIA driver that supports CUDA 13, Git, Python 3.12 and curl 7.84 or newer. Allow at least 42 GB of free NVMe space for Compact, or 67 GB with Balanced. The verified CUDA package includes an Ada `sm_89` build and its CUDA runtime libraries. [Strata v0.2.30 engine packages](https://github.com/Niko1221/Strata/releases/tag/v0.2.30#downloads)

```powershell
py -3.12 windows\qwen4-rtx4090\setup.py
.\Start-Qwen4-RTX4090.bat
```

The installer pins the Strata source (`68d642db54d4e41054f74ff09d9d173dbcaa446d`) and Windows CUDA 13 engine 0.1.79. It verifies the engine archive, weights, MTP sidecar, Q8_0 PLE table and tokenizer. The model revision is `7075570aadec5c33168c9295521d032bc2b83c48`. Downloads use resumable ranges for large files and reuse verified local files. Use `setup.py --balanced` to add the Balanced v3 weights. `--data` and `--source` on setup, launch and benchmark commands select alternative local paths. The data folder defaults to `Strata-data/qwen4-rtx4090/` and the Strata checkout to `Strata-Qwen4-230/`. [Strata model packs](https://huggingface.co/strata-engine/Qwen4-35B-A3B-Strata)

The launcher defaults to Compact v3, 65,536 tokens, INT8 KV and one inference slot. It selects DFlash2 for Compact v3 with one slot and up to 65,536 tokens when the pack is installed. It selects MTP for long contexts and parallel slots. Setup fetches and verifies both drafters. The DFlash2 download is 0.79 GB and converts to a 222.7 MB selector pack. Use `setup.py --skip-dflash2` for an installation with MTP alone. [RadixArk DFlash2 weights](https://huggingface.co/RadixArk/Qwen4-35B-A3B-Dflash2)

Reasoning effort defaults to `off`. Use `--effort low`, `--effort high` or an explicit API request setting for reasoning tasks. The server binds to loopback. Its OpenAI-compatible base URL is `http://127.0.0.1:8190/v1` and its model ID is `qwen4-35b-a3b-compact`. Use `--port` for another local port and `--gpu` if more than one RTX 4090 is available.

```powershell
.\Start-Qwen4-RTX4090.bat --context 262144
.\Start-Qwen4-RTX4090.bat --tier Balanced --effort high
.\Start-Qwen4-RTX4090.bat --draft mtp --slots 4
```

Use one of these commands per local port. `--config-only` writes the resolved run configuration without starting the server. The engine places PLE in RAM when it fits. Its 12 GiB RAM reserve leaves room for Windows and other processes. `--slots 2`, `--slots 4` and `--slots 8` partition session state for overlapping requests. The maximum context includes template and output tokens. Context limits above the largest benchmark case are available for separate testing.

## RAM KV and NVMe conversation cache

For two agents with large, recurring contexts, use the native `strata.exe` launcher. It prepares the dense tensors and MTP sidecar from the installed Compact v3 files and maps experts from the original `.strata` file. Allow at least 8 GiB for these additional files and another 32 GiB of NVMe headroom for cached sessions. Place `--data` on the NVMe drive if the checkout is elsewhere. The same custom `--data` and `--source` paths apply during preparation and startup.

```powershell
.\Start-Qwen4-RTX4090-Tiered.bat --prepare-only
.\Start-Qwen4-RTX4090-Tiered.bat
```

The tiered launcher keeps all 10,240 Compact experts on the measured RTX 4090, uses the mapped expert file for CPU fallback if VRAM is under pressure and locks the Q8_0 PLE table into system RAM. Each slot has a 262,144-token limit with INT8 KV. Attention uses a 32,768-token GPU window and accesses the rest of the live KV in pinned host memory. The launcher reserves separate prompt buffers so prefill can keep its experts on the GPU. This path uses MTP. [Strata Qwen4 main engine](https://github.com/Niko1221/Strata/blob/v0.2.30/docs/QWEN4_35B.md)

Idle conversation snapshots accumulate on demand. The 22 GiB RAM budget is a ceiling for up to 16 snapshots, with a 16 GiB admission floor for available memory and a separate commit check. Use `--park-ram-mib` to tune the ceiling for a different Windows workload. Evicted snapshots can spill to a 32 GiB cache under `conversation-spill/qwen4-compact-v3/` in the data directory and can be restored in the same engine session. Active context is limited by the slot's RAM and VRAM allocation. The Windows pagefile configuration is independent of the NVMe cache. [Strata cache implementation](https://github.com/Niko1221/Strata/blob/v0.2.30/engine/src/program/generate.cpp)

Keep the full, matching message prefix on the next turn to benefit from reuse. An unrelated prompt, or an edit before the matching prefix ends, requires fresh prefill for new tokens. For an SSD spill test, use a separate engine run with `--context 65536 --park-ram-mib 1280`. Send one roughly 36K-token conversation, send unrelated roughly 24K-token prompts until its snapshot spills, then append a turn to the original conversation. The engine log should show `spilled … tokens to the SSD tier` and `read … tokens back from the SSD tier`. Restore the normal cache budget for sustained use.

The two-slot profile processed a fresh 261,933-token input and retrieved a marker from the start. With 96 output tokens, it measured 6,717 prefill tok/s, 201.8 decode tok/s and 39.17 s TTFT. The engine reported 208 MiB of KV reads from RAM during decode and subsequently parked 262,028 tokens in 3.58 GiB of RAM. A short two-client burst measured 166.1 aggregate output tok/s and 0.269 s median TTFT. Replaying a 3,898-token prompt reused 3,893 tokens with 0.030 s TTFT. These are individual runs. The separate 64K spill test restored 36,740 tokens from NVMe in 366 ms. Its continuation read 27 new tokens, returned the correct marker and reached the first token in 0.570 s.

## Reproduce the benchmarks

Run the API, then execute the benchmark in a second terminal. The engine and benchmark must use the same `--data`, `--source` and port. Use a fresh server for each A/B arm and change one launch flag at a time. Use `--draft mtp --chunk 1024` to reproduce the MTP baseline below.

```powershell
$listener = (Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 8190 -State Listen).OwningProcess
.\Strata-data\qwen4-rtx4090\.venv\Scripts\python.exe windows\qwen4-rtx4090\bench.py compact-mtp --server-pid $listener --runs 3 --contexts 4096 8192 16384 32768 65536 --quality --prefix-hits --turns 5 --sustained
```

The benchmark records actual prompt, reused and completion tokens. It separates fresh requests from prefix hits and records engine prefill/decode, client TTFT/end-to-end latency and available engine counters. Windows samples capture process working set and private bytes, system commit and cache, physical memory, GPU telemetry and per-disk I/O. `pagefile.json` records allocated, current and peak pagefile usage before and after each arm. Disk reads may be model reads or file-backed hard faults. The process page-fault count includes soft faults. [Windows memory counters](https://learn.microsoft.com/en-us/windows/win32/api/psapi/ns-psapi-performance_information)

The standalone host can reuse the resident sequence when a follow-up extends it. Replaying a shorter prompt after generation requires a new prefill because the recurrent state has advanced. Use `reused_tokens` to identify a hit. For the arithmetic reasoning case, start the API with `--effort low` or higher. The benchmark requests effort off for the other cases. [Strata standalone session implementation](https://github.com/Niko1221/Strata/blob/v0.2.30/engine/src/q4lite/q4_serve.hpp)

## Provenance

The CUDA binaries and matched API server come from Strata under MIT. Strata's Qwen4 builds and the original model are distributed under Apache-2.0. The profile uses Strata's existing expert placement, PLE and drafting implementations. StrataQ38FN supplies the pinned installer, the RTX 4090 launcher and the benchmark harness. Model files, binaries and machine-local telemetry stay in the local data folder. [Strata license](https://github.com/Niko1221/Strata/blob/v0.2.30/LICENSE) · [Qwen model card](https://huggingface.co/Qwen/Qwen4-35B-A3B) · [Strata pack license](https://huggingface.co/strata-engine/Qwen4-35B-A3B-Strata/blob/main/README.md#licence)

## Test machine

The December 13, 2026 run used Windows 11 Pro x64 build 26300.9974, a Ryzen 9 5900X (Zen 3, 12 cores and 24 threads), an ASRock X570 Phantom Gaming 4, and 96 GiB of DDR4-3200 (2×32 GiB on channel A and 2×16 GiB on B, as reported by SMBIOS). A four-worker 1 GiB memory copy measured 24.85 GB/s aggregate reads plus writes. The display-attached RTX 4090 reported 24,564 MiB dedicated VRAM, driver 610.88 and PCIe 4.0 ×16 under load. Pinned transfers measured 25.49–26.14 GB/s host to device and 25.66–26.31 GB/s device to host.

The weights were on a 2 TB Corsair Force MP600 NVMe. Unbuffered DiskSpd sequential reads measured 2,295 MiB/s at queue depth 1 and 3,599 MiB/s at queue depth 8. The 500 GB SATA system disk hosted a system-managed 6,144 MiB pagefile. The pagefile configuration stayed the same throughout the run.

## Inference measurements

Compact v3 put all 10,240 experts (11.34 GiB) on the GPU. The trunk used 2.77 GiB and the Q8_0 lookup table was locked in 20.3 GiB of RAM. These are engine allocation figures. The Windows samples cover the entire system where noted.

### Drafter baseline and context sweep

Both arms used INT8 KV, one slot and the engine's default 1,024-token prefill chunk. Each row is the median of three fresh requests with 96 output tokens. The first request after loading the MTP server took 0.290 s to the first token. The API was ready after 28.0 s in that arm. Its warm-chat median was 0.074 s TTFT and 236.6 decode tok/s, versus 0.104 s and 177.4 tok/s without drafting.

| Actual input tokens | Prefill without draft tok/s | Decode without draft tok/s | TTFT / E2E without draft s | Prefill MTP tok/s | Decode MTP tok/s | TTFT / E2E MTP s | MTP acceptance |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 3,898 | 7,787 | 170.1 | 0.506 / 1.073 | 6,823 | 251.5 | 0.577 / 0.959 | 77.5% |
| 7,994 | 7,578 | 170.3 | 1.064 / 1.628 | 6,512 | 265.8 | 1.235 / 1.598 | 85.5% |
| 16,187 | 7,542 | 169.9 | 2.158 / 2.723 | 6,419 | 252.4 | 2.538 / 2.919 | 80.9% |
| 32,571 | 7,488 | 169.0 | 4.382 / 4.951 | 6,355 | 258.3 | 5.153 / 5.528 | 84.8% |
| 65,339 | 7,379 | 164.8 | 8.909 / 9.492 | 6,266 | 247.4 | 10.482 / 10.885 | 80.0% |

At 65,339 input tokens, the MTP arm peaked at 20,857 MiB of dedicated GPU memory, 37.05 GiB of physical RAM used and 60.65 GiB of system commit. The engine reached 21.68 GiB of working set and 20.85 GiB of private bytes. Median measured utilization was 99% GPU and 6.1% CPU, with 415 W GPU draw. Median observed physical reads on the model NVMe were 0 MiB within the sampled request windows. Pagefile usage stayed at 156 MiB before and after the arm. Exact replays reused zero tokens. The fifth turn of an append-only conversation reused a median of 43,475 tokens out of 52,149, with 1.410 s TTFT. Three sustained requests each produced 1,024 output tokens at a median of 214.5 decode tok/s.

The no-draft and MTP arms each passed the three arithmetic checks, three Python checks and all 15 fresh long-code retrieval checks. Exact replays also found the marker. In the 64K MTP arm, three five-turn conversations ran to completion and the model returned the archive code on 3 of 12 follow-up checks. Stable session execution and correct recall are measured separately. Startup and first-request timing refer to a fresh server process with the current Windows file-cache state.

### Long context

The 262,144-token engine configuration used INT8 KV, MTP and the default 1,024-token chunk. Both fresh code prompts requested 96 output tokens and retrieved the marker from the start.

| Actual input tokens | Prefill tok/s | Decode tok/s | TTFT s | E2E s | Acceptance | Peak VRAM MiB | Physical RAM used GiB | Commit GiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 130,876 | 6,029 | 235.4 | 21.785 | 22.193 | 82.6% | 22,097 | 38.96 | 63.77 |
| 261,948 | 5,664 | 197.6 | 46.476 | 46.962 | 72.2% | 23,422 | 38.97 | 65.14 |

During the 261,948-token request, private bytes peaked at 25.39 GiB and the engine working set at 23.60 GiB. Median GPU readings were 99% utilization and 410 W. CPU utilization was 6.0%. The measured model NVMe read delta was 0 MiB. The system SATA disk read 8.32 MiB during the sample interval. Disk bytes alone do not identify paging activity.

### Concurrent requests

The 64K engine configured with four slots and MTP completed all two- and four-request bursts. Each request generated 96 output tokens. Medians across three bursts were 115.9 aggregate tok/s and 0.132 s TTFT for two clients, and 163.9 aggregate tok/s and 0.220 s TTFT for four clients. These bursts used short prompts. The single-slot arm delivered higher throughput per request. Pagefile usage stayed at 156 MiB in both the long-context and four-slot arms.

### DFlash2 and prefill chunk size

The engine confirmed that the RadixArk drafter was active with the Q4_0 selector and confidence 0.50. At the default 1,024-token chunk it passed all three arithmetic, three Python and nine fresh code retrieval checks. Warm-chat decode was 224.7 tok/s at 0.103 s median TTFT. The reasoning and coding cases measured 359.8 and 327.1 decode tok/s. The MTP and DFlash2 draft acceptance denominators reflect their different proposal patterns.

| Actual input tokens | Chunk | Prefill tok/s | Decode tok/s | TTFT s | E2E s |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 3,898 | 1,024 | 7,547 | 232.6 | 0.522 | 0.932 |
| 16,187 | 1,024 | 7,324 | 294.3 | 2.223 | 2.554 |
| 65,339 | 1,024 | 7,177 | 270.1 | 9.149 | 9.503 |
| 3,898 | 2,048 | 7,371 | 221.3 | 0.535 | 0.969 |
| 16,187 | 2,048 | 7,239 | 283.4 | 2.248 | 2.593 |
| 65,339 | 2,048 | 7,117 | 285.0 | 9.234 | 9.578 |
| 3,898 | 4,096 | 7,249 | 213.8 | 0.545 | 0.994 |
| 16,187 | 4,096 | 7,241 | 279.8 | 2.249 | 2.605 |
| 65,339 | 4,096 | 7,103 | 280.5 | 9.242 | 9.578 |

The 1,024-token chunk gave the lowest median TTFT and end-to-end time at all three tested lengths. At 65,339 tokens, 4,096-token chunks also raised measured GPU memory from 20,151 to 22,508 MiB. The launcher pins the 1,024-token chunk. At that setting the DFlash2 arm peaked at 37.01 GiB physical RAM used, 59.85 GiB commit, 21.67 GiB engine working set and 20.06 GiB private bytes for the 64K case. The median GPU draw was 424 W, GPU utilization 99%, and CPU utilization 5.6%. The model NVMe recorded a median 0 MiB of reads during the sampled request windows.

A single FP16 KV arm with MTP passed both fresh long-code retrieval checks. At 65,339 input tokens it measured 5,039 prefill tok/s, 244.2 decode tok/s and 13.014 s TTFT. It returned the archive code on zero of four follow-ups in that run. INT8 is the profile default. The measurements cover Compact v3, which kept all experts resident. Balanced v3 is an optional install. The largest context tested was 262,144 with one MTP slot.

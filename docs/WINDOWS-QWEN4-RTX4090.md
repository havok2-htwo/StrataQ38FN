# Qwen4 on Windows with an RTX 4090

This profile runs Qwen4-35B-A3B Compact v3 on a single RTX 4090 with 24 GB of dedicated VRAM and 96 GiB of system RAM. The Compact v3 weights, Q8_0 lookup table and MTP sidecar total 37,398,263,664 bytes (34.83 GiB). Balanced v3 is available as an optional quality comparison and adds 24,869,666,816 bytes (23.16 GiB). The two builds share the lookup table, tokenizer and drafter. [Strata v0.2.30 release](https://github.com/Niko1221/Strata/releases/tag/v0.2.30)

## Install and start

Use Windows x64, an NVIDIA driver that supports CUDA 13, Git, Python 3.12 and curl 7.84 or newer. Allow at least 42 GB of free NVMe space for Compact, or 67 GB with Balanced. The verified CUDA package includes an Ada `sm_89` build and its CUDA runtime libraries. [Strata v0.2.30 engine packages](https://github.com/Niko1221/Strata/releases/tag/v0.2.30#downloads)

```powershell
py -3.12 windows\qwen4-rtx4090\setup.py
.\Start-Qwen4-RTX4090.bat
```

The installer pins the Strata source (`68d642db54d4e41054f74ff09d9d173dbcaa446d`) and Windows CUDA 13 engine 0.1.79. It verifies the engine archive, weights, MTP sidecar, Q8_0 PLE table and tokenizer. The model revision is `7075570aadec5c33168c9295521d032bc2b83c48`. Downloads use resumable ranges for large files and reuse verified local files. Use `setup.py --balanced` to add the Balanced v3 weights. `--data` and `--source` on setup, launch and benchmark commands select alternative local paths. The data folder defaults to `Strata-data/qwen4-rtx4090/` and the Strata checkout to `Strata-Qwen4-230/`. [Strata model packs](https://huggingface.co/strata-engine/Qwen4-35B-A3B-Strata)

The launcher defaults to Compact v3, 65,536 tokens, INT8 KV, MTP and one inference slot. Reasoning effort defaults to `off`. Use `--effort low`, `--effort high` or an explicit API request setting for reasoning tasks. The server binds to loopback. Its OpenAI-compatible base URL is `http://127.0.0.1:8190/v1` and its model ID is `qwen4-35b-a3b-compact`. Use `--port` for another local port and `--gpu` if more than one RTX 4090 is available.

```powershell
.\Start-Qwen4-RTX4090.bat --context 262144
.\Start-Qwen4-RTX4090.bat --tier Balanced --effort high
.\Start-Qwen4-RTX4090.bat --draft off
```

Use one of these commands per local port. `--config-only` writes the resolved run configuration without starting the server. The engine places PLE in RAM when it fits. Its 12 GiB RAM reserve leaves room for Windows and other processes. `--slots 2`, `--slots 4` and `--slots 8` partition session state for overlapping requests. The maximum context includes template and output tokens. Context limits above the largest benchmark case are available for separate testing.

## Reproduce the benchmarks

Run the API, then execute the benchmark in a second terminal. The engine and benchmark must use the same `--data`, `--source` and port. Use a fresh server for each A/B arm and change one launch flag at a time.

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

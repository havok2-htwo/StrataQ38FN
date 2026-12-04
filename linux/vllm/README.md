# vLLM Qwen4-35B-A3B-FP8 test window (4x RTX 3090)

`window-vllm-qwen4.sh` stops production Strata for the length of the window and runs vLLM nightly
(0.35.0rc1.dev272, `/media/raid0/vllm-latest/.venv-nightly`) with `Qwen/Qwen4-35B-A3B-FP8` on all four GPUs
(TP 4) at `127.0.0.1:8091`. It measures two arms and then restarts `strata.service` exactly as it was: the
script only stops and starts the unit and changes no config, env or binary, so the SSD tier keeps its
fingerprint.

| file | what |
|---|---|
| `window-vllm-qwen4.sh` | the window: checks, `--dry`, `--arm HH:MM`, `--disarm`, the run (restore trap + guard + restore timer) |
| `vllm_bench.py` | stdlib OpenAI client: `smoke`, `decode`, `prefill`, `metrics`, `summary`, `--self-test` (refuses port 8090) |

## Arms

- **plain**: `vllm serve Qwen/Qwen4-35B-A3B-FP8 --tensor-parallel-size 4 --language-model-only --max-model-len 131072
  --max-num-seqs 8 --gpu-memory-utilization 0.90 --kv-cache-dtype auto --disable-custom-all-reduce
  --enable-prefix-caching --reasoning-parser qwen4 --enable-auto-tool-choice --tool-call-parser qwen4 --trust-remote-code`
  (HF_HUB_CACHE=/media/raid0/Models, HF_HUB_OFFLINE=1, CUDA_DEVICE_ORDER=PCI_BUS_ID, CUDA_VISIBLE_DEVICES=0,1,2,3).
- **mtp**: the same plus
  `--speculative-config '{"method":"mtp","num_speculative_tokens":3,"index_share_for_mtp_iteration":true}'`.
- If a start fails with a CUDA out-of-memory line, the arm is retried once with `--enforce-eager`.

Each arm runs as its own transient unit `vllm-qwen4-<arm>.service` with `ManagedOOMPreference=none`,
`MemoryMax=160G` and `MemorySwapMax=0`. No `MemoryHigh` is set, because of the oomd hazard.

## Per arm

1. Wait until `/v1/models` lists the model (timeout 20 min). The arm ends early if the unit fails.
2. Record the vLLM log lines for KV cache size, maximum concurrency, model loading and init time, plus nvidia-smi
   memory and `power.limit` per GPU.
3. `smoke`: one German answer, one `get_weather` tool call through the qwen4 tool parser, and one reasoning check
   (the reasoning field is filled and the content has no `<think>` tags).
4. `decode`: 1, 4 and 8 concurrent streams, 512 tokens each, 2 rounds. Reports aggregate tok/s, per-stream tok/s
   and TTFT, plus the MTP acceptance computed from `/metrics` deltas.
5. `prefill`: one cold prompt each of ~8k, 32k and 100k tokens, giving TTFT and prompt tok/s. The same prompt is
   then sent again to measure a prefix-cache hit.
6. Take a `/metrics` snapshot and stop the unit. The GPUs must be free before the next arm starts.

Results go to `linux/results/vllm-qwen4-<timestamp>/`: `window.log`, `summary.md`, `restore.json`, and one directory
per arm. The summary is written after production is back.

## Safety

- **Start conditions:** production is stopped only after it reports loaded and every GPU process is its engine.
- **Restore paths:** production is restored on every exit:
  - the EXIT/INT/TERM trap;
  - `vllmq4-guard.service`, which waits for the script's PID and covers a SIGKILL;
  - `vllmq4-restore.timer` at start + WINDOW_S + 5 min, which stops `vllm-qwen4-*`, waits for free GPUs and
    starts `strata.service`. Its service also has `RuntimeMaxSec=600` and an `ExecStopPost` that starts
    `strata.service`, so the start runs even when the restore itself is cut off.
- **No unbounded nvidia-smi:** every nvidia-smi call runs under `timeout -k 2 10`, and a call that fails or hangs
  counts as "GPUs busy". The waits for free GPUs are limited by wall-clock time, not by a loop count. In the
  restore command, the stop (150 s), the whole GPU wait loop (200 s) and each nvidia-smi call (10 s) are time-limited,
  and `systemctl --user start strata.service` always runs at the end. A hung driver therefore cannot keep
  production down.
- **Health check after the restore:** `GET 8090/health` must report ok and loaded, `production.json` (target and
  sha256) and the strata.service env, drop-ins and ExecStart must be unchanged, and production's engine and layer
  split must be running.
- **Time window:** the script refuses to start unless start + WINDOW_S (90 min, restore included) ends by 22:50
  and the start is after 07:00. With the defaults, the latest start is 21:20. When the clock passes
  min(22:50, start + WINDOW_S − 15 min), the guardian stops the benchmarks and production is restored.
- **Power:** `power.limit` must be 380 W and equal on all 4 GPUs. It is logged at the start and for every arm, and a
  change ends the window.
- **Guardian:** checks every 15 s for heat, MemAvailable below 16 GiB, a foreign GPU process, a power change,
  the clock, and whether `strata.service` has become active again (someone else started production during the
  window). Only the production engine PIDs recorded right before the stop count as "own". A Strata engine that
  appears after the stop is foreign, whatever its exe path.
- **Before each vLLM start** (including the `--enforce-eager` retry): `strata.service` must still be down and the
  GPUs must be empty. Otherwise the window ends and production is restored, so vLLM never shares the GPUs with
  Strata.
- **Memory gate:** after the stop, MemAvailable must be at least 64 GiB before vLLM starts.
- **Conflicts:** the script refuses to run alongside another window, deploy, bench scope, vLLM test unit or a
  listener on 8091.
- **Hub:** nothing is posted to the AITalk hub.

## Use

Write the script's file name only in the commands below, and never in a shell that is open while some other
window starts (see the process-check hazard):

```
cd /media/raid0/StrataQ38FN/linux/vllm
./window-vllm-qwen4.sh --dry              # all checks + rendered commands, touches nothing
./window-vllm-qwen4.sh --arm 19:30        # or --arm '2026-12-05 19:30'; env overrides are passed on
systemctl --user list-timers --all | grep strata-window-vllmq4
./window-vllm-qwen4.sh --disarm           # remove the timer before it fires
systemctl --user stop strata-window-vllmq4.service   # end a running window (production comes back)
journalctl --user -fu strata-window-vllmq4
```

- Coordinate with the docs/bench session before the window.
- Stopping production drops the ~124 GiB RAM conversation cache.

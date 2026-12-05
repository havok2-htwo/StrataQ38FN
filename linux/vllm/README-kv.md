# vLLM KV offload window: RAM and SSD tiers, Qwen4 and our 38 FN model (4x RTX 3090)

`window-vllm-kv.sh` is the vLLM version of what Strata does in production: a GPU KV cache, plus a large RAM
conversation cache, plus an SSD tier that brings back whole conversations when their users return.

The window works like `window-vllm-qwen4.sh` and uses the same safety machinery. It stops production Strata, runs
one vLLM process per arm on `127.0.0.1:8091`, and then restarts `strata.service` exactly as it was. "Exactly" means
the script only stops and starts the unit, so the SSD tier keeps its fingerprint.

The venv is `/media/raid0/vllm-latest/.venv-lmcache`: a clone of `.venv-nightly` (vLLM 0.35.0rc1.dev272, torch
2.14+cu130) with lmcache 0.5.9 added. `.venv-nightly` itself is not used.

| file | what |
|---|---|
| `window-vllm-kv.sh` | the window: checks, `--dry`, `--arm HH:MM`, `--disarm`, the run (restore trap + guard + restore timer) |
| `vllm_kvbench.py` | stdlib conversation-cache bench: `conv fill`, `conv revisit`, `summary`, `--self-test` (refuses 8090); imports `vllm_bench.py` read-only |
| `vllm_bench.py` | unchanged: `smoke`, `decode`, `prefill`, `metrics` |
| `lmcache/` | connector JSON + LMCache server args (`lmc.kvt.json`, `lmc-server.args`, `lmc-server-ourmodel.args`; see `lmcache/README.md`) |

## Arms

The default is `ARMS="q4-offram q4-offssd q4-lmc q38fn"`: the cheap RAM-only answer first, our model last. Each arm runs in its own transient unit
`vllm-kv-<arm>.service`.

The common Qwen4 base is `vllm serve Qwen/Qwen4-35B-A3B-FP8` with:
`--tensor-parallel-size 4 --language-model-only --max-model-len 131072 --max-num-seqs 64 --gpu-memory-utilization 0.90 --kv-cache-dtype auto --disable-custom-all-reduce --enable-prefix-caching --reasoning-parser qwen4 --enable-auto-tool-choice --tool-call-parser qwen4 --trust-remote-code`

| arm | KV offload | tiers | restart test | MemoryMax |
|---|---|---|---|---|
| `q4-offram` | native `--kv-offloading-size 100 --kv-offloading-backend native` (OffloadingConnector, 100 GiB in total over the 4 ranks) | RAM | none (the RAM tier dies with the process) | 200G |
| `q4-offssd` | native `TieringOffloadingSpec`: 16 GiB pinned RAM (`OFFSSD_RAM_GIB`) + `fs` tier `/media/raid0/vllm-kvtier` | RAM → SSD | vLLM restart, then everything must come from SSD | 140G |
| `q4-lmc` | `LMCacheMPConnector` → LMCache MP server (`vllm-kv-lmcsrv.service`, gRPC 127.0.0.1:5555, prometheus 127.0.0.1:9095 via `lmcache/lmc_server_local.py`): L1 100 GiB RAM (`LMC_L1_GIB`) + L2 `fs_native` `/media/raid0/lmcache-disk` (200 GB, LRU) | RAM → SSD, in a separate process | 1) vLLM only: L1 survives in the server; 2) both: only L2 (SSD) is left | vLLM 90G, server 130G |
| `q38fn` | our model, native tiering: 64 GiB RAM (`Q38_RAM_GIB`) + fs tier `/media/raid0/vllm-kvtier-fn` | RAM → SSD | vLLM restart | 214G |
| `q38fn-lmc` | our model + LMCache (`lmc-server-ourmodel.args`: L1 64 GiB, L2 `/media/raid0/lmcache-disk-38fn`). **Not in the default ARMS** (time) | RAM → SSD | vLLM only, then both | vLLM 160G, server 94G |

`q38fn` uses `vllm serve VnimanieAI/Qwen3.8-Flash-Next-W4A16` with:
`--tensor-parallel-size 4 --enable-expert-parallel --language-model-only --max-model-len 262144 --max-num-seqs 64 --gpu-memory-utilization 0.94 --kv-cache-dtype fp8 --disable-custom-all-reduce --enable-prefix-caching --reasoning-parser qwen3 --enable-auto-tool-choice --tool-call-parser qwen3_coder`
It also sets `PYTORCH_ALLOC_CONF=pinned_max_round_threshold_mb:1024`, because otherwise the 95 GiB pinned n-gram
table is rounded up to 128 GiB.

Start fallbacks:
- If a start fails with a CUDA out-of-memory line, the arm is retried once with `--enforce-eager`.
- For `q38fn`, if the start is refused because the KV cache cannot hold the requested length, it is retried with
  `Q38_FALLBACK_LENS` (196608, then 131072). The prefill sizes and the long-context length are then cut down to fit.

The exact commands, with every flag, are printed by `--dry` and stored in `<arm>/cmd.txt` and `arm.json`.

## Per arm

1. **Start.** For the LMCache arms, the LMCache server starts first; the arm continues once it listens on 5555 and its
   metrics port is bound to 127.0.0.1 only (lmcache 0.5.9 itself binds 0.0.0.0; `lmcache/lmc_server_local.py` patches
   that, and the window refuses the arm if the port is bound anywhere else). The server opens CUDA on all four GPUs, so
   its per-GPU VRAM is logged and vLLM's `--gpu-memory-utilization` is lowered by it (`util_used` in `arm.json`);
   compare the GPU KV pool in `summary.md`. Then vLLM starts and must list the model in `/v1/models`. Every start
   attempt's load time goes into `arm.json` (`starts`), and the vLLM lines for KV cache size, concurrency and the
   measured RAM-tier size (`offload_log`) are logged.
2. **`vllm_bench.py` (unchanged).**
   - `smoke`: a German answer, a tool call and a reasoning check.
   - `decode`: 1, 2, 4, 8, 16, 32 and 64 streams × 512 tokens, 2 rounds.
   - `prefill`: 8k, 32k and 100k, plus 250k for `q38fn`; each cold, then warm.
   - Compared with the same steps in the `vllm-qwen4` window, this shows what offloading costs during stores.
3. **`conv-fill`.** 40 conversations (24 for `q38fn`) of about 32k tokens each are filled 8 at a time: a document
   plus a task, temperature 0, 256 tokens out. That is 1.28M tokens for Qwen4 against a GPU pool of 784,800 tokens,
   so most of them get evicted. Then 4 more cold-control conversations run one at a time, which gives a clean cold
   TTFT and the strict correctness reference.
4. **`conv-lru`.** Every conversation comes back, oldest first: the old history, the first answer and a new
   question. With LRU on the GPU, each return evicts the next-oldest conversation, so nearly every return has to
   come from the tier.
5. **`conv-hot`.** The 4 most recently used conversations come back, which gives GPU prefix hits as the baseline.
6. **`conv-probehot`, `conv-probe`.** Each conversation's first request is sent again, byte-identical: first the 4
   most recent (GPU-hit path), then every conversation oldest first (RAM / SSD path). The greedy output is compared
   with the first answer and, for up to `CONV_REF_N` (8) conversations, with a **cold recompute of the same request
   under a random `cache_salt`** (no prefix from any tier; made once per conversation, kept in the state for the
   after-restart probes). This checks the correctness of KV restored from GPU, RAM or SSD.
   - NVIDIA QSA declares `supports_kv_connector() = False`, but this is not enforced, so correctness is open
     upstream.
   - A restored prefix changes the prefill chunking (only the tail is recomputed), and a batched first answer has
     batch variance, so a late DIFF can be numerics. **EARLY DIVERGENCE** (< 40 characters / 25 % in common with the
     cold answer) is flagged FAIL: that points at corrupted KV.
   - Each salted reference stores about `CONV_CTX` tokens of extra KV in the tiers, which is why it is capped.
7. **`conv-storm`.** Several users return **at once** (`CONV_STORM` = 4, 8, 16 for Qwen4; 4, 8 for our model; LRU
   conversations, turn mode) while `STORM_BG` (8) background streams decode. Reported per level: TTFT p50 / p90 /
   max of the returning users, the background streams' inter-token gap median / p99 / max before vs during the
   storm (the stall running users see while RAM/SSD promotions compete with decodes, the vLLM counterpart of
   Strata's switch stall), and the phase's per-tier token split.
8. **`q38fn` only: long contexts.** 3 contexts of about 200k tokens are filled one at a time (cold TTFT), then probed
   oldest first. Only about 330k fp8 tokens fit in the GPU, so the older ones have to come back from RAM or SSD.
   Then `conv-longstorm`: all 3 return at once with 4 background streams (together about 600k tokens, about twice
   the GPU pool). This is the "full context, several users" case.
9. **Restarts.** vLLM is restarted, and for LMCache the server too, while the tier directory is kept. Then come
   `conv-after-<kind>` probes: right after the restart the GPU and the native RAM tier are empty, so these measure
   SSD hits, how long the first hit takes, and the correctness of the restored KV.
10. **Wrap-up.** `/metrics` snapshots for vLLM and LMCache, and `footprint.csv` after every phase: tier bytes on disk,
   MemAvailable, `/dev/shm` use, unit memory, free disk space and the user@1000 memory pressure (systemd-oomd's
   input). The arm then stops, leftover `/dev/shm` RAM-tier files are removed, and the tier directory is deleted
   unless `KEEP_TIER=1`.

Each returning request in a revisit phase is sent one at a time. Its class comes from the
`vllm:prompt_tokens_cached_by_source{source=…}` deltas, vLLM's exact per-tier token split (it sums to the GPU and
connector prefix hits):

| class | rule |
|---|---|
| `gpu` | `device` tokens ≥ 50 % of the prompt |
| `ram` | `host` tokens ≥ 50 % (LMCache: `external_unspecified` minus its SSD part) |
| `ssd` | `disk` tokens ≥ 50 % (LMCache: `lmcache_mp` `l2_prefetch_load_completed` chunks × 256 tokens, capped) |
| `mixed` / `mixed-ssd` | the tiers together ≥ 50 %; `-ssd` when SSD supplied ≥ 10 % |
| `cold` | everything else |

Every record also keeps the shares (`gpu / ram / ssd`), the native tier's read bytes and the LMCache counters that
moved (`lmc_moved`) as a cross-check. LMCache's L2 *lookup* counters are not an SSD signal: lookups are submitted for
every chunk missing in L1, including the uncached tail of each request. The chunk size (256) is LMCache's default
`--chunk-size`; if the connector resolves a larger chunk, the SSD share is undercounted (shown as `mixed-ssd`), and
the raw chunk counts are in the record.

`summary.md` reports, per arm:
- decode scaling;
- prefill;
- for every phase and class: n, median and p90 TTFT, and the probe matches;
- the footprint;
- the production restore line.

## Time plan (estimates)

| arm | ~min |
|---|---|
| q4-offram | 30 |
| q4-offssd | 40 |
| q4-lmc | 50 |
| q38fn | 100 (two starts of up to 30 min each: 168 GB checkpoint, 95 GiB pinned n-gram table, compile, length fallbacks) |
| prep + restore reserve | 17 |

- A Qwen4 start took 301 s cold and 101 s warm (compile cache) in the 2026-12-05 window.
- The default `WINDOW_S` is 15000 (250 min, plan ~237 min). An arm starts only with `ARM_MIN_S` (1500 s) left. The
  time gate then allows starts from 07:00 to 18:40.
- Split into two shorter outages (recommended):
  - Qwen4 only: `ARMS="q4-offram q4-offssd q4-lmc" WINDOW_S=9000` (150 min, plan ~137 min).
  - Our model only: `ARMS=q38fn WINDOW_S=7200` (120 min, plan ~117 min).
- `summary.md` puts the 00:37 `vllm-qwen4` window's no-connector `plain` arm (same base flags) next to each q4 arm,
  with deltas (`QWEN4_BASELINE`). Our model has no baseline without a connector in this window; the summary says so.

## Memory and disk

- With Strata stopped, about 210–240 GiB is available.
- The dry run's projection adds only what the stop frees beyond MemAvailable (Strata's anon + shmem). It is an
  estimate; the real gates are `START_AVAIL_GIB` after the stop and each arm's own check.
- Each arm checks its own need before it starts: the RAM tier plus model and process. That is about 66 GiB for
  q4-offssd, 150 for q4-offram and q4-lmc, and 194 for q38fn (95 GiB n-gram table + 64 GiB tier + process). If
  there is not enough, the arm is skipped. Native arms also need their RAM tier + 8 GiB free in `/dev/shm` (126 GiB
  tmpfs).
- The RAM-tier token capacity is measured, not estimated: `offload_log` in `arm.json` has vLLM's offload lines. With
  2 KV heads at TP4, the tiering spec divides copies by `canonical_kv_replicas`, so the tier may hold each head only
  once, which is about twice the earlier estimate.
- The guardian ends the window when MemAvailable stays below 16 GiB, when `/media/raid0` drops below 100 GiB free, or
  on memory pressure (see above). The native fs tier has no cap or eviction of its own. At the start, 550 GiB must
  be free.
- Tier directories come from a fixed allow-list: `/media/raid0/{vllm-kvtier,vllm-kvtier-fn,lmcache-disk,lmcache-disk-38fn}`.
  Nothing else is ever created or deleted.

## Our model (38 FN) in vLLM: what this can and cannot show

- **GGUF:** the production GGUF (unsloth UD-IQ4_XS, 88 GB, `/media/raid0/Models/Strata-GGUF/unsloth-UD-IQ4_XS-v31`)
  has no vLLM path. vLLM 0.35 has no GGUF loader for this architecture.
- **Checkpoint:** the arm uses the W4A16 safetensors checkpoint `VnimanieAI/Qwen3.8-Flash-Next-W4A16`, 167.5 GiB,
  architecture `Qwen4ExpForConditionalGeneration`, which is in vLLM's registry.
- **Weights per GPU:** about 17.6 GiB at TP4 with expert parallel, against 9.7 GiB for Qwen4-35B. Only about
  2.3–2.4 GiB per GPU is left for KV at util 0.94.
- **GPU KV pool:** fp8 KV is about 330k tokens. That is one full 262k session plus short ones. At util 0.90, 262k
  does not fit at all.
- **Several users at full context cannot all be active in the GPU.** The RAM and SSD tiers only keep *idle*
  conversations, and bring them back when a user returns. That is what `conv-*` and the long-context phase measure.
- **Earlier runs:** in October, vLLM 0.29 and 0.31 measured 80 tok/s for 1 user and 640 tok/s at 16 users with
  short prompts, and prefill at about 3.5k tok/s.
- **Open risks, which only a GPU run can answer:**
  - QSA (sparse, indexer top-k) together with GDN under the offloading connector is untested.
  - fp8 KV runs with scale 1.0 and no calibration.
  - torch.compile on Ampere may hang. In that case set
    `Q38_EXTRA='--compilation-config {"mode":0,"cudagraph_mode":"FULL_DECODE_ONLY"}'`.

## Not covered

- **In-process LMCache (`LMCacheConnectorV1`):** its vLLM adapter fails to import with lmcache 0.5.9, and the
  connector is not HMA, so hybrid models cannot use it.
- **Pipeline parallel for our model:** TP2×PP2 would roughly double the GPU KV per token. It is not an arm yet, but
  `EXTRA_ARGS` or a new arm can add it.

## Use

Write the script's file name only in the commands below, and never in a shell that stays open while another
window starts (see the process-check hazard). A dry run while another window runs belongs in a neutral symlink:

```
cd /media/raid0/StrataQ38FN/linux/vllm
./window-vllm-kv.sh --dry                 # all checks + rendered commands, touches nothing
LATEST_END=06:30 EARLIEST_START=00:00 ./window-vllm-kv.sh --arm 01:30   # night window (only when power stays 380 W)
systemctl --user list-timers --all | grep strata-window-vllmkv
./window-vllm-kv.sh --disarm              # remove the timer before it fires
systemctl --user stop strata-window-vllmkv.service   # end a running window (production comes back)
journalctl --user -fu strata-window-vllmkv
```

Safety, as in `README.md` for the qwen4 window, with these changes:
- **Unit names:** `strata-window-vllmkv`, `vllmkv-guard`, `vllmkv-restore`, `vllm-kv-<arm>` and `vllm-kv-lmcsrv`.
- **Restore paths:** all three (trap, guard, timer) stop every `vllm-kv-*` unit, including the LMCache server,
  before `strata.service` starts.
- **GPU ownership:** the LMCache server counts as the window's own GPU process (cgroup `vllm-kv-*`).
- **Conflict check:** also refuses while `vllm-qwen4-*` units are active or 5555 / 9095 are in use.
- **Cleanup before production starts, on every path:** `back()` (trap) removes leftover
  `/dev/shm/vllm_offload_*.mmap[.i]` and `/dev/shm/lmcache_l1_pool_*` and the four fixed tier directories before
  `systemctl --user start strata.service`, and logs MemAvailable, `/dev/shm` use and the memory pressure. The guard
  and the restore timer run the same fixed-path `rm` (bounded to 120 s) before their start. vLLM's native RAM tier
  with `TieringOffloadingSpec` is a `/dev/shm` file that only a graceful shutdown removes, so any SIGKILL or crash
  would otherwise leave up to 64–100 GiB of RAM-backed tmpfs behind for production. If `/dev/shm` use is still more
  than 1 GiB above its window-start value, the restore is recorded as FAIL.
- **Window unit stop timeout:** `TimeoutStopSec` = 2 × `PROD_LOAD_S` + 900 (2700 s), so a `systemctl --user stop` of a
  running window cannot cut `back()` off during production's two load attempts.
- **Memory pressure:** `ManagedOOMPreference=none` is the systemd default and protects nothing. The guardian reads
  `user@1000.service/memory.pressure` every 15 s, logs it, and ends the window when `full avg10` ≥ `PRESSURE_ABORT`
  (40 %) twice in a row (systemd-oomd kills at 50 %).
- **Disk:** the LMCache L2 caps are 200 GB. The start gate wants `TIER_MIN_FREE_GIB` (550 GiB) free: twice the L2 cap
  (the usage count restarts at 0 after the server restart), plus `DISK_MIN_GIB` (100), plus margin. On 2026-12-05,
  865 GiB were free.
- **Before you start:**
  - Coordinate with the docs/bench session first.
  - Stopping production drops the ~124 GiB RAM conversation cache.
  - Get the owner's OK for the outage (about 4 h for all arms; see the time plan).
  - No hub posts.

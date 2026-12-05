# KV offload arms for vLLM 0.35 nightly (RAM / SSD), prepared 2026-12-05, not yet run on GPU

Venv: `/media/raid0/vllm-latest/.venv-lmcache` = `cp -a` clone of `.venv-nightly` (vLLM 0.35.0rc1.dev272+g98c7ff973,
torch 2.14.0+cu130, shebangs rewritten) + `lmcache==0.5.9` (PyPI cp312 manylinux wheel, installed `--no-deps`)
+ aiofile aiofiles caio cufile-python cupy-cuda13x fastrlock redis sortedcontainers awscrt (`--no-deps`).
lmcache's own pins (numpy<=2.2.6, opentelemetry<=1.40, protobuf<7, grpcio==1.78) were NOT applied: they conflict with
vLLM's (opentelemetry>=1.45.1). CPU-only imports verified (CUDA_VISIBLE_DEVICES=""): vllm, lmcache, lmcache.cuda_ops,
lmcache.integration.vllm.lmcache_mp_connector, LMCache server arg parsing of both .args files.

| arm | connector | files | HMA (hybrid) |
|---|---|---|---|
| offram | vLLM native OffloadingConnector, CPUOffloadingSpec, 100 GiB pinned RAM | `offram.kvt.json` or `--kv-offloading-size 100` | yes |
| offssd | native OffloadingConnector, TieringOffloadingSpec: 100 GiB RAM + `fs` tier `/media/raid0/vllm-kvtier` | `offssd.kvt.json` | yes |
| lmc | LMCacheMPConnector (external, lmcache 0.5.9) -> LMCache MP server: L1 100 GiB RAM + L2 fs_native `/media/raid0/lmcache-disk` 200 GB LRU | `lmc.kvt.json` + `lmc-server.args` | yes |

`lmcache-inproc.yaml` is the legacy LMCACHE_CONFIG_FILE shape only; that path (LMCacheConnectorV1) is unusable here.

## Commands (base flags = the window's: TP4, --language-model-only, --enable-prefix-caching, --disable-custom-all-reduce ...)

```
V=/media/raid0/vllm-latest/.venv-lmcache/bin
# offram
$V/vllm serve Qwen/Qwen4-35B-A3B-FP8 <base flags> --kv-transfer-config "$(cat offram.kvt.json)"
# offssd  (fs tier has NO size cap / eviction: rm -rf /media/raid0/vllm-kvtier before, watch df)
$V/vllm serve Qwen/Qwen4-35B-A3B-FP8 <base flags> --kv-transfer-config "$(cat offssd.kvt.json)"
# lmc: server first (own transient unit, it opens CUDA on all 4 GPUs via CUDA IPC), then vLLM
mapfile -t A < lmc-server.args
CUDA_DEVICE_ORDER=PCI_BUS_ID CUDA_VISIBLE_DEVICES=0,1,2,3 $V/python lmc_server_local.py "${A[@]}"   # = -m lmcache.v1.multiprocess.server, metrics on 127.0.0.1 (lmcache binds 0.0.0.0)
env -u LMCACHE_USE_UPSTREAM_MP $V/vllm serve Qwen/Qwen4-35B-A3B-FP8 <base flags> --kv-transfer-config "$(cat lmc.kvt.json)"
```
Env for all: CUDA_DEVICE_ORDER=PCI_BUS_ID CUDA_VISIBLE_DEVICES=0,1,2,3 HF_HUB_CACHE=/media/raid0/Models HF_HUB_OFFLINE=1;
PYTHONHASHSEED unset (fixed seed "vllm-none-hash" keeps native FS-tier file names stable across restarts).
Unit MemoryMax: offram/offssd >= 200G for Qwen4-35B (19 GiB pinned n-gram table + 100 GiB pinned KV + process);
lmc: vLLM 60G + LMCache server 120G. Our 38 FN model: use `lmc-server-ourmodel.args` (64 GiB L1) / 64 GiB native,
because its n-gram table alone is 95 GiB pinned host RAM.

`lmc_server_local.py`: runs `lmcache.v1.multiprocess.server` with `prometheus_client.start_http_server` bound to
127.0.0.1 (lmcache 0.5.9 has no host option for `--prometheus-port` and binds 0.0.0.0). L2 caps are 200 GB
(`max_capacity_gb`; the usage count starts at 0 again after a server restart, so plan for twice that on disk).
Native RAM tiers live in `/dev/shm/vllm_offload_<engine>.mmap[.i]`; the tiering spec removes them only on a graceful
shutdown, so the window deletes leftovers after every stop and before production starts.

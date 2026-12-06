# W228 bench configs (window 2026-12-05 ~23:05)

These configs compare stock v0.2.28 (`Strata-228`, e654c3151) and the merged tree (`Strata-228m`, v0.2.28 plus our series) against production L6. Every config uses port 8091 on 127.0.0.1.

**Production must be stopped before any of these starts.** All configs use the four 3090s. W228-C and W228-M also keep production's 124 GiB conversation cache, and the box has only about 31 GiB available while production runs.

## Start commands

Use the python at `/media/raid0/StrataQ38FN/Strata/.venv/bin/python` (checked: `serve/server.py --help` runs in both trees). Set `CFG=/media/raid0/StrataQ38FN/linux/configs`.

| Config | cwd | Command |
| --- | --- | --- |
| W228-C | `/media/raid0/StrataQ38FN/Strata-228/terminal` | `.../.venv/bin/python serve/server.py --engine strata --config $CFG/W228-C.json --port 8091 --host 127.0.0.1` |
| W228-S | `/media/raid0/StrataQ38FN/Strata-228/terminal` | same, `--config $CFG/W228-S.json` |
| W228-Q4S | `/media/raid0/StrataQ38FN/Strata-228/terminal` | same, `--config $CFG/W228-Q4S.json` |
| W228-M | `/media/raid0/StrataQ38FN/Strata-228m/terminal` | same, `--config $CFG/W228-M.json` |
| W228-Q4M | `/media/raid0/StrataQ38FN/Strata-228m/terminal` | same, `--config $CFG/W228-Q4M.json` |

Benchmark tool: `<tree>/terminal/tools/strata_bench.py`.

Engines:
- `Strata/engine/strata-228-stock`: sha256 b0c6f5d5…cbcc, built 22:44.
- `Strata/engine/strata-228-q4lite`: being built at 22:46 (build-q4, log `results/build-strata-228-q4lite.log`).
- `strata-228m-fn` and `strata-228m-q4lite`: produced by the merge job; they do not exist yet.

### What the server passes to the engine

These argv were produced by v0.2.28 `serve.server.engine_args` (dry run, CPU only):
- **C:** production args, then `--conversation-spill-dir /media/raid0/strata-kvspill-w228 --conversation-spill-mib 512000 --layer-split 12,25,37 --batch 12`.
- **S:** `--pack … --native shard1 --expert-profile <228>/terminal/data/expert-profile.bin --expert-cache auto --prefill auto --spec 4 --spec-min-p 0.5 --mtp Strata-data/mtp/rt --max-context 131072 --kv int8 --ple-io ram --kv-resident 32768 --vision --conversation-spill-dir /media/raid0/strata-kvspill-w228s --layer-split auto --conversation-cache-mib 9472` (the last value is the server's RAM-based default). There is no `--batch`, so it serves one request at a time, as setup writes it. The server's `--parallel 12` gives slots.
- **Q4S:** `--pack packs/qwen4-35b-a3b-ud-q4_k_xl --native trunk40 --native-dense-gguf trunk40 --ple-gguf shard2 --expert-profile 40x256 --expert-cache auto --prefill 2048 --vram-reserve-mib 512 --kv int8 --max-context 262144 --kv-resident 20480 --conversation-spill-dir /media/raid0/strata-kvspill-w228q4 --layer-split auto --batch 16 --mtp prepared/UD-Q4_K_XL/mtp-rt --spec 3 --spec-min-p 0.5`.

## W228-C / W228-M: production translated to v0.2.28

**Args:** I checked every production arg against the 0.2.28 option parser (engine/src/program/generate.cpp) and against the strings in the binary. All 30 are accepted and kept unchanged: pack, native, expert-profile, expert-cache, prefill 512, spec 4, spec-min-p, mtp, max-context 262144, kv int8, resident-experts, trim-stage-weights, ple-io ram, aux-cpus 65-127, conversation-cache-*, kv-resident 28672, vision, prompt-cache-every 8192, prompt-cache 12.

**Kept as is:**
- **Prepared files:** pack `Strata-data/packs/unsloth-ud-iq4_xs-v31` (v0.2.12). Its index is format v3, and iq_pack's Flash-Next output has not changed since then; `prepared_files.REQUIRED` is 0, so no new pack is needed. The MTP runtime `Strata-data/mtp/rt` and `Strata/data/expert-profile.bin` are unchanged too. All are read-only and shared with production.
- **Config keys:** `layer_split` 12,25,37 (a manual split, so the card order stays 0-3), `parallel` 12, `drafting` mtp, `sampling` {temperature 0, presence_penalty 0}, `vision` (`strata-vision-cpu`, 32 threads), `tool_call_recovery` false, `answer_room` false.
- **Added:** `gpu_order` as_given and `host`.

**Env kept (31):**
- MMQ_DIRECT, SLOT_COPY_DIRECT, PIPE_BYIELD_NODRAIN, ADMIT_MERGE_FIRST, CKPT_POOL, CKPT_THREADS, SLOT_CKPT_MOVE, SLOT_COPY_BATCHSYNC
- SPLIT_MTP_BATCH, MMQ_GROUP_SORT, BATCH_SELF_COMMIT, NAN_GUARD, QSA_SLOTS, HANDOFF_PIPE, KV_PREFETCH, GR_FAST, GR_NORM_FAST, MMVF_ROWS
- SERVE_STOP_BOUND, GDN_TC, GDN_CONVL2, PROMPT_ATTN_IMMA, AUTO_NOBORROW, PF_W16_CACHE_MIB, MMQ_KQ, BATCH_GDN_GROUPS, BATCH_ATTN_ROWS, CKPT_POOL_READY, ATTN_DAILY
- MALLOC_MMAP_THRESHOLD_, MALLOC_TRIM_THRESHOLD_

**Translated (SSD conversation tier):**
- `STRATA_CONV_TIER_DIR` becomes `--conversation-spill-dir /media/raid0/strata-kvspill-w228` (`…-w228m` for M). Without this flag the engine would use `Strata-data/conversation-spill`, next to production's pack.
- `STRATA_CONV_TIER_CAP_GB=500` becomes `--conversation-spill-mib 512000`.
- `STRATA_CONV_TIER_WARM=1` has a counterpart, `--conversation-spill-persist`, but I left it out on purpose: a fresh tier on every start keeps the arms independent.

**Dropped (0.2.28 does not read them; checked in engine and server):**
- SLOT_PARK, CONV_TIER_MIN_TOKENS, CONV_TIER_WRITE_GB_DAY, MROPE_SLOTS, SLOT_CHAIN_REUSE, GIVEBACK_CHECKS, MSG_CKPT_TAIL, QSA_SLOTS_STREAM, GR_DOWN_PF
- EARLY_SAMPLE, PARK_BORROW, CONV_MMAP, GATE_EVICT, PARK_CAPTURE, PIPE_OVERLAP, PIPE_OVERLAP_KVS, PIPE_OVERLAP_MIN, PIPE_OVERLAP_PRIO
- SPEC_LANES, SOLO_PIPELINE, READ_YIELD, PARK_CKPT_CANCEL, SLOT_GIVEBACK_DIRECT, GIVEBACK_MOVE

These are our L1a/L5/L6/perf3/ll10b levers. Stock C runs without them by design. **For M, check them against the merged tree's source once it exists**: if the merge carries them, add them back to W228-M.

## W228-S: the config v0.2.28 setup would write

I produced it by running the real `setup_config.config_for` with the inputs `--yes` gives on this box (4 GPUs). Nothing was written into an install. The script is `/tmp/claude-1000/-media-raid0-StrataQ38FN/df6f912b-85ff-4ff0-b40e-51d7d6e125ed/scratchpad/sim.py`.

**What setup chooses:**
- **Context and memory:** context 131072 (setup's recommendation), `--prefill auto`, `--kv-resident 32768`, `--ple-io ram`. No resident-experts or trim, no conversation-cache args, no `parallel`.
- **GPUs:** `gpu_roles` with GPUs 0-2 as helpers and GPU 3 as main (engine order stays 0,1,2,3), split auto.
- **Env:** `STRATA_ROUTE_TAIL_SKIP=0`.
- **Vision:** CPU reader, 16 threads, 300 tokens.

**Assumptions to keep in mind:**
- Setup picks the CPU reader because production holds the cards right now. On an idle box it would pick the GPU reader (`gpu: true`, `max_tokens` 1024, `--vram-reserve-mib 700`); `sim.py` with `VIS=gpu` writes that variant.
- On a fresh box setup would choose DFlash2 and download it. Here the MTP runtime exists, so it stays MTP.
- The spill dir `/media/raid0/strata-kvspill-w228s` was added by hand.

**To use slots:** add `--parallel 12` to the server command line. That matches what setup itself writes as `"parallel": 12`.

## W228-Q4S / W228-Q4M: Qwen4-35B-A3B UD-Q4_K_XL on 4x3090 (q4_lite)

I followed `qwen4_family.gguf_engine_args` and setup's `install_qwen4_gguf`:
- **Model files:** trunk view, pack `--compat-bf16`, shard 2 as `--ple-gguf`, and the uniform 40x256 profile.
- **Speed settings:** int8 KV (setup's default), `--prefill 2048` and `--kv-resident 20480` (QWEN4_35B.md sections 8 and 12), `parallel` 16, split auto over 4 cards.
- **Env:** `STRATA_PIPED_CONCURRENT=1` (section 10, writers do not stall behind a reader) and `STRATA_NO_ARENA_THP=1` (doc recipe).
- **MTP:** set through the config keys `qwen4_mtp`/`qwen4_mtp_mode` on, and `qwen4_mtp_spec` 3 (setup's K), not in the args. `arch: qwen4exp_q4_lite` is required: the exe name `strata-228-q4lite` does not mark the config as Qwen4 by itself.

**Prep state:**
- Done at 22:48: `mtp-rt` from Unsloth's MTP sidecar via `tools/mtp_qwen4_rt.py` (dense 1.15 GB plus experts 0.86 GB, Q8_0) and `expert-profile-40x256.bin` (81,944 B), both under `Strata-data/models/qwen4-35b-a3b/prepared/UD-Q4_K_XL/`.
- Open: the trunk view (about 24 GB) and the pack. `/media/raid0/StrataQ38FN/linux/prep-qwen4.sh --wait` makes them once both shards are complete. It is idempotent, CPU only (nice 19, CPUs 0-63, MemoryMax 24G) and logs to `results/prep-qwen4.log`.
- Do not run `prep-qwen4.sh` during a GPU measurement: it reads and writes about 50 GB on the RAID.

**Sampling and thinking (pin these in the bench):**
- The v0.2.28 server applies the model card when a request names nothing. For `qwen4exp_q4_lite`: thinking uses temperature 1.0 / top_p 0.95 / top_k 20; non-thinking uses 0.7 / 0.8 / 20 **with presence_penalty 1.5**.
- Setup's default effort is **high**, so thinking is on (`effort: high`, `thinking: on` in the config); requests get `reasoning_effort` high unless they name one.
- The configs carry `sampling: {temperature 0, presence_penalty 0}`. Because that is greedy, the card's penalties are dropped. Still send `temperature: 0`, `presence_penalty: 0` and an explicit thinking/effort choice (e.g. `reasoning_effort: "none"` or the bench's thinking-off) in every request.
- Flash-Next configs without an `arch` key get the `qwen4exp` card (instruct presence_penalty 1.5). W228-C and W228-M carry production's sampling block; **W228-S does not** (setup writes none), so the bench must send temperature 0 and presence_penalty 0 for S.

## Open risks

1. **`strata-228-stock --help` segfaults (rc 139).** The usage text at generate.cpp:1458 contains "about 3% slower", and `% s` is read as a format specifier. This is an upstream bug that only affects `--help`; the server and the option parser are not involved. It is worth an upstream issue, with text approval first.
2. **MTP with slots on a layer split.** Stock 0.2.28 runs no per-slot drafts on pipelined split groups (QWEN4_35B.md sections 11 and 13), so with 12 or 16 slots MTP may only help single-stream turns. Our `STRATA_SPLIT_MTP_BATCH` is accepted by the stock engine (the name exists), but check that the drafts/accept counters move.
3. **Vision reader.** All Flash-Next configs use our `strata-vision-cpu` (built in the 0.2.12 era) with the 0.2.28 server. The protocol was not tested; if the start fails on the reader, remove the `vision` section and `--vision`. The Qwen4 configs have no vision: the mmproj is not being downloaded.
4. **Q4 `--max-context` is per slot** on this engine path. 16 x 256K int8 pins about 41 GiB of RAM for K/V (community 3090 report). That is fine with production stopped and impossible beside it. If RAM is tight, use 16 x 131072, the doc's tuned profile.
5. **Q4 split.** Auto split over 4 cards is my choice. The doc's best 16-slot profile was a manual split over 3 V100s; on 4x24 GB every expert should be resident either way. Try `"layer_split": "10,20,30"` if auto is unbalanced.
6. **Qwen4 MTP route.** Setup 0.2.28 builds the drafter from Qwen's BF16 `mtp.*` tensors (download, 923 MiB runtime). These configs use Unsloth's sidecar through `mtp_qwen4_rt.py`, the documented route in QWEN4_35B.md section 9 and the community 3090 runs (about 2 GB of VRAM on stage 0). The community 3090 found `--spec 2` faster than 4; I used setup's K=3.
7. **W228-M and W228-Q4M** cannot run until the merge job delivers `strata-228m-fn` and `strata-228m-q4lite`. Re-check the M env list against the merged source.
8. **Tier fingerprint hazard:** none. All spill dirs are new and production's `/media/raid0/strata-kvspill` is not referenced.
9. **A foreign `W228-A.json` / `W228-A.env`** (22:42, another session) sits in this folder. I did not touch them.

## W228-M2 / W228-Q4M2: second merge round (branch merge-228-l6b, worktree `Strata-228m2`)

Merge of merge-228-l6 + merge-228-mmq (llama.cpp MMQ prompt path as build option) + merge-228-dup (ours runs, upstream's equivalent off) + merge-228-srv (production server features: DELTA, YIELD_BY_EST, READ_RR, YIELD_REFUSED_S, BDROP).

| Config | cwd | Command |
| --- | --- | --- |
| W228-M2 | `/media/raid0/StrataQ38FN/Strata-228m2/terminal` | `env $(cat $CFG/W228-M2.env) .../.venv/bin/python serve/server.py --engine strata --config $CFG/W228-M2.json --port 8091 --host 127.0.0.1` |
| W228-Q4M2 | `/media/raid0/StrataQ38FN/Strata-228m2/terminal` | same, `W228-Q4M2.env` / `W228-Q4M2.json` |

- **W228-M2** = W228-M with exe `strata-228m2-fn` (STRATA_MMQ=ON, MMQ_TAB, ORCA_Q4KS_MMQ, MMQ_KQUANTS ON as production's build-212.sh; rebuilt 2026-12-06 01:23 at 108f9056e, sha256 2cf5c0b9; libstrata_kq.so not installed, like production; STRATA_MMQ_KQ=0 in both configs), tier dir `/media/raid0/strata-kvspill-w228m2`, plus `STRATA_ADAPT_NOWAIT=1` (production's sm_86 default, removed upstream in 0.2.15). The `--conversation-spill-dir/-mib` pair of W228-M is dropped: production does not pass it, and with STRATA_CONV_TIER_DIR set upstream's tier stays closed anyway. The engine argv from the merged `serve.server.engine_args` is identical to production's (W228-A via Strata-143-prod's engine_args).
- **W228-Q4M2** = W228-Q4M with exe `strata-228m2-q4lite` (no MMQ: the Qwen4 pack's experts are Q4_K/Q5_K, which the pointer-table MMQ does not cover, and the MMQ shapes are only checked for flash_next), tier dir `/media/raid0/strata-kvspill-w228q4m2`.
- Env files: W228-M2.env = W228-Q4M2.env = W228-A.env + `STRATA_ARENA_CAP=0` (merged server, 108f9056e: no MALLOC_ARENA_MAX=2 for the server process; production never sets it. The engine gets none either, because both configs set MALLOC_* themselves). On this server STRATA_DELTA and STRATA_YIELD_BY_EST now take effect (they did not on merge-228-l6).
- Our load figure moved to `GET /v1/server_load` (`GET /load` still answers; `GET /v1/load` is 404 on the merged server).

#!/usr/bin/env bash
# GPU test window "vllm-kv": vLLM nightly (0.35.0rc1.dev272, torch 2.14+cu130) with the KV cache offloaded to host RAM
# and to SSD - the vLLM counterpart of Strata's GPU KV + RAM conversation cache + SSD tier - on all four RTX 3090
# (TP 4, PCIe, no P2P: --disable-custom-all-reduce).  venv /media/raid0/vllm-latest/.venv-lmcache (a clone of
# .venv-nightly + lmcache 0.5.9; .venv-nightly itself is not used or changed).
# Production Strata (strata.service, 8090) holds all four GPUs, so the window stops it for the duration and brings it
# back EXACTLY as it was: only `systemctl --user stop/start strata.service` - no unit, drop-in, env, config or binary
# change (any STRATA_* / binary change would cold-start the SSD tier).
#
# Arms (ARMS, default "q4-offram q4-offssd q4-lmc q38fn"), each a fresh vLLM process in its own transient user unit
# vllm-kv-<arm>.service on 127.0.0.1:8091 (never 8090), MemoryMax per arm and no MemoryHigh (MemoryHigh throttling beside
# a big process drives user@1000 memory pressure into systemd-oomd's 50 % kill limit; ManagedOOMPreference=none is set
# only because it is the default - it protects nothing: oomd can still kill these units, the guardian logs and acts on
# user@1000 memory.pressure instead):
#   q4-offram  Qwen/Qwen4-35B-A3B-FP8 (TP4, bf16 KV) + native OffloadingConnector: --kv-offloading-size Q4_RAM_GIB (100,
#              total over the 4 ranks) --kv-offloading-backend native                         (RAM only, no restart)
#   q4-offssd  Qwen4 + native TieringOffloadingSpec: OFFSSD_RAM_GIB (16) pinned RAM + fs tier /media/raid0/vllm-kvtier
#              (no cap / no eviction in vLLM: the window watches the disk);   restart test: vLLM restart -> SSD hits
#   q4-lmc     Qwen4 + LMCache MP: server unit vllm-kv-lmcsrv.service (lmcache/lmc-server.args: L1 LMC_L1_GIB RAM +
#              L2 fs_native /media/raid0/lmcache-disk 200 GB LRU, gRPC 127.0.0.1:5555, prometheus 127.0.0.1:9095 via
#              lmcache/lmc_server_local.py - lmcache itself binds 0.0.0.0) + vLLM with
#              LMCacheMPConnector (lmcache/lmc.kvt.json);  restart tests: vLLM only (L1 RAM survives) -> both (L2/SSD)
#   q38fn      OUR model VnimanieAI/Qwen3.8-Flash-Next-W4A16 (TP4 + expert parallel, --max-model-len Q38_MAX_MODEL_LEN
#              262144, fp8 KV, util 0.94, n-gram table 95 GiB pinned host RAM) + native tiering Q38_RAM_GIB (64) RAM +
#              fs tier /media/raid0/vllm-kvtier-fn; a start refused for the KV size retries Q38_FALLBACK_LENS
#              (196608 131072); restart test: vLLM restart -> SSD hits; plus LONG_N x LONG_CTX (3 x 200k) contexts
#   q38fn-lmc  (not in the default ARMS) our model + LMCache MP (lmcache/lmc-server-ourmodel.args: L1 64 GiB,
#              L2 /media/raid0/lmcache-disk-38fn);  restart tests as q4-lmc
#   a start that fails with a CUDA out-of-memory line is retried once with --enforce-eager (EAGER_FALLBACK=1).
# Per arm (vllm_bench.py, unchanged + vllm_kvbench.py): smoke (German / tool / reasoning), decode scaling
#   DECODE_LEVELS (1..64) x 512 tokens x 2 rounds, prefill 8k/32k/100k (+250k for q38fn) cold + warm, then the
#   conversation cache: conv-fill (CONV_N x CONV_CTX-token conversations, CONV_C at a time, + CONV_COLD sequential cold
#   controls; together > the GPU KV pool), conv-lru (every conversation returns, oldest first: new question on the old
#   history), conv-hot (4 most recent: GPU hits), conv-probe (first request replayed byte-identical: output must equal
#   the first answer AND a cold recompute of the same request under a random cache_salt, for up to CONV_REF_N
#   conversations; recent:4 probe first = GPU-hit path), conv-storm (CONV_STORM levels: that many LRU conversations
#   return AT ONCE while STORM_BG background decode streams run: returning-user TTFT p50/p90 + background ITL / max
#   gap; q38fn also LONG_N long contexts at once), the restarts with conv-after-<kind> probes (tier hits right after a
#   restart, time to the first hit), metrics; footprint.csv (tier bytes, MemAvailable, /dev/shm, unit memory,
#   user@1000 memory pressure) after every phase.  TTFT per request is classed gpu / ram / ssd / mixed / cold from
#   vllm:prompt_tokens_cached_by_source{device,host,disk} deltas (requests one at a time; LMCache: L2 loaded chunks).
#
# Safety (the machinery of window-vllm-qwen4.sh, unit names changed):
#   * production is stopped only after it reports loaded and every GPU process is its engine; restore on EVERY exit
#     path: EXIT/INT/TERM trap (back), the transient vllmkv-guard.service (restores within seconds when this script
#     dies without its trap, e.g. SIGKILL), and the independent timer vllmkv-restore.timer at the hard deadline
#     (start + WINDOW_S + 300 s): stops every vllm-kv-* unit (vLLM and the LMCache server), waits for free GPUs,
#     starts strata.service.
#   * after the restore: GET 8090/health (status ok + loaded), production.json target + sha256 unchanged,
#     strata.service env / drop-ins / ExecStart unchanged (tier fingerprint inputs), its engine runs production's exe
#     (+ layer split) -> restore.json + summary.md + window.log ("[prod] ==> ... PASS|FAIL").
#   * time: refuses to start unless start + WINDOW_S (outage cap incl. the restore) ends by LATEST_END (default 22:50;
#     23:00 = night power limit) and the start is after EARLIEST_START (07:00); the guardian aborts the benchmarks
#     (restore at once) when the clock passes min(LATEST_END, start + WINDOW_S - RESERVE).
#   * power: every GPU's power.limit must be POWER_WANT (380) and equal at the start; logged at the start and per arm;
#     a change ends the window.  Guardian (15 s): GPU > MAX_TEMP_C for HOT_S s, MemAvailable < MIN_AVAIL_GIB twice,
#     free space on the tier disk < DISK_MIN_GIB, a GPU process that is neither in a vllm-kv-* unit nor a pre-stop
#     production engine PID, a power.limit change, strata.service becoming active.
#   * conflicts (a real run / --arm refuse, --dry reports): a listener on 8091 / 5555 / 9095, strata-bench.scope,
#     another strata-window* / *-restore.* / *-guard.service / vllm-kv-* / vllm-qwen4-* unit (own unit + own .timer
#     excepted), another process with a window-*.sh / deploy-*.sh in its command line.  No AITalk posts.
#   * per arm: MemAvailable >= the arm's need (RAM tier + model host RAM) before vLLM starts, else the arm is skipped.
#   * tier directories: only the four fixed paths below are ever created / deleted (allow-list); emptied before the
#     arm, deleted after it unless KEEP_TIER=1, and deleted again by every restore path (trap, guard, restore timer)
#     BEFORE strata.service starts (fixed paths in the restore string; KEEP_TIER=1 leaves them and summary.md names
#     their sizes).  The start gate wants TIER_MIN_FREE_GIB (550) free: 2 x the LMCache L2 cap (200 GB; the cap is
#     re-counted from 0 after a server restart) + DISK_MIN_GIB + margin.
#   * /dev/shm: vLLM's native RAM tier is a /dev/shm/vllm_offload_<engine>.mmap[.i] file (TieringOffloadingSpec: kept
#     until a graceful shutdown) - every vllm_down and every restore path removes /dev/shm/vllm_offload_* and
#     /dev/shm/lmcache_l1_pool_* (fixed globs; Strata's strata-vision-*.sve never match) before production starts;
#     /dev/shm must have the arm's RAM tier + 8 GiB free.
#
# Usage (no hyphenated script names in the launching shell around a window start - see the process-check hazard):
#   ./window-vllm-kv.sh --dry          every check (flags of every arm via `vllm serve --help=all` with no GPU visible,
#                                      model snapshots, connector JSON, LMCache server args parsed CPU-only, RAM, disk,
#                                      time window, conflicts, power) + the exact commands / timers rendered +
#                                      self-tests; stops nothing, no GPU work, no unit, no request to 8090 or 8091
#   ./window-vllm-kv.sh --arm HH:MM    (or --arm 'YYYY-MM-DD HH:MM') the same checks for that start time, then a
#                                      transient user timer strata-window-vllmkv.timer starts the window then
#                                      (env overrides set now are passed on with --setenv)
#   ./window-vllm-kv.sh --disarm       removes that timer (not a running window: systemctl --user stop
#                                      strata-window-vllmkv.service ends it and restores production)
#   (no argument)                      the window itself; refuses outside its unit unless WINDOW_ATTACHED_OK=1
#   follow: journalctl --user -fu strata-window-vllmkv  or  tail -f linux/results/vllm-kv-*/window.log
#   env: see TUNABLES below (ARMS, WINDOW_S, LATEST_END, EARLIEST_START, Q4_RAM_GIB, OFFSSD_RAM_GIB, LMC_L1_GIB,
#        Q38_*, CONV_*, LONG_*, DECODE_*, PREFILL_*, KEEP_TIER, ...)
#   results: linux/results/vllm-kv-<timestamp>/ (window.log, window.json, summary.md, restore.json,
#            <arm>/{cmd.txt,vllm.log,lmcache-server.log,arm.json,smoke.json,decode.json,prefill.json,conv-*.json,
#            conv-state*.json,footprint.csv,metrics.txt,lmc-metrics.txt,smi-*.csv,*.txt})
#   Cost: the production stop drops the ~124 GiB RAM conversation cache; coordinate with the docs/bench session first.
set -u
export LC_NUMERIC=C   # awk printf %.3f gave "0,900" under the German locale (q4-lmc start failed 2026-12-05 02:10)
R=/media/raid0/StrataQ38FN; L=$R/linux; C=$L/configs; HERE=$L/vllm
SELF=$(readlink -f "${BASH_SOURCE[0]}")
URL=http://127.0.0.1:8090; TPORT=8091; TURL=http://127.0.0.1:$TPORT
VENV=/media/raid0/vllm-latest/.venv-lmcache; VLLM_BIN=$VENV/bin/vllm; VPY=$VENV/bin/python; VLLM_WANT=0.35.0rc1.dev272
SITE=$VENV/lib/python3.12/site-packages
BENCH=$HERE/vllm_bench.py; KVB=$HERE/vllm_kvbench.py; BPY=/usr/bin/python3; LMCD=$HERE/lmcache
HFC=/media/raid0/Models; CUDA_DIR=/usr/local/cuda-13.0
Q4_ID=Qwen/Qwen4-35B-A3B-FP8; Q4_SNAP=4d35041fcd017a5608bd83bb65388757919d029c; Q4_SERVED=qwen4-35b-a3b
FN_ID=VnimanieAI/Qwen3.8-Flash-Next-W4A16; FN_SNAP=142456d8a06f068f4752630a9f18d9739ca78efc; FN_SERVED=qwen3.8-flash-next
TIER_Q4=/media/raid0/vllm-kvtier; TIER_FN=/media/raid0/vllm-kvtier-fn
TIER_ALLOW="/media/raid0/vllm-kvtier /media/raid0/vllm-kvtier-fn /media/raid0/lmcache-disk /media/raid0/lmcache-disk-38fn"
LMC_PORT=5555; LMC_PROM=9095; LMC_URL=http://127.0.0.1:$LMC_PROM/metrics
WUNIT=strata-window-vllmkv; RUNIT=vllmkv-restore; GUNIT=vllmkv-guard; VUNIT=vllm-kv; SRVU=vllm-kv-lmcsrv
ALL_ARMS="q4-offram q4-offssd q4-lmc q38fn q38fn-lmc"
TUNABLES="ARMS WINDOW_S RESERVE READY_S Q38_READY_S SRV_READY_S LATEST_END EARLIEST_START POWER_WANT MAX_MODEL_LEN MAX_NUM_SEQS GPU_UTIL EXTRA_ARGS EAGER_FALLBACK Q4_RAM_GIB OFFSSD_RAM_GIB LMC_L1_GIB Q38_MAX_MODEL_LEN Q38_FALLBACK_LENS Q38_MAX_NUM_SEQS Q38_UTIL Q38_KV_DTYPE Q38_RAM_GIB Q38_LMC_L1_GIB Q38_EXTRA Q38_PREFILL_SIZES Q38_CONV_N DECODE_LEVELS DECODE_TOKENS DECODE_ROUNDS DECODE_STEP_S PREFILL_SIZES PREFILL_REPS CONV_N CONV_CTX CONV_OUT CONV_C CONV_COLD CONV_PROBE_N CONV_RESTART_N CONV_REF_N CONV_STORM Q38_CONV_STORM STORM_BG LONG_N LONG_CTX START_AVAIL_GIB MIN_AVAIL_GIB MAX_TEMP_C HOT_S PRESSURE_ABORT PROD_LOAD_S ARM_MIN_S TIER_MIN_FREE_GIB DISK_MIN_GIB KEEP_TIER QWEN4_BASELINE"

MODE=run; ARM_AT=
while [ $# -gt 0 ]; do
    case $1 in
        --dry|--dry-run) MODE=dry; shift ;;
        --arm) [ $# -ge 2 ] || { echo "--arm wants HH:MM or 'YYYY-MM-DD HH:MM'"; exit 2; }; MODE=arm; ARM_AT=$2; shift 2 ;;
        --disarm) MODE=disarm; shift ;;
        -h|--help) sed -n '2,/^set -u/p' "$SELF" | sed '$d'; exit 0 ;;
        *) echo "unknown argument $1 (--dry | --arm HH:MM | --disarm | --help)"; exit 2 ;;
    esac
done

ARMS=${ARMS:-q4-offram q4-offssd q4-lmc q38fn}   # cheapest direct "KV on RAM" answer first
WINDOW_S=${WINDOW_S:-15000}       # outage cap: strata stop -> strata loaded again (the restore is inside it)
RESERVE=${RESERVE:-900}           # kept for the restore (vLLM stop + production load) at the end of WINDOW_S
READY_S=${READY_S:-1200}          # a Qwen4 vLLM start that is not ready by then failed
Q38_READY_S=${Q38_READY_S:-1800}  # our model: 168 GB checkpoint + 95 GiB pinned n-gram table
SRV_READY_S=${SRV_READY_S:-600}   # LMCache server: L1 pinned up front (--no-l1-use-lazy)
LATEST_END=${LATEST_END:-22:50}; EARLIEST_START=${EARLIEST_START:-07:00}
POWER_WANT=${POWER_WANT:-380}
MAX_MODEL_LEN=${MAX_MODEL_LEN:-131072}; MAX_NUM_SEQS=${MAX_NUM_SEQS:-64}; GPU_UTIL=${GPU_UTIL:-0.90}
EXTRA_ARGS=${EXTRA_ARGS:-}; EAGER_FALLBACK=${EAGER_FALLBACK:-1}
Q4_RAM_GIB=${Q4_RAM_GIB:-100}; OFFSSD_RAM_GIB=${OFFSSD_RAM_GIB:-16}; LMC_L1_GIB=${LMC_L1_GIB:-100}
Q38_MAX_MODEL_LEN=${Q38_MAX_MODEL_LEN:-262144}; Q38_FALLBACK_LENS=${Q38_FALLBACK_LENS:-196608 131072}
Q38_MAX_NUM_SEQS=${Q38_MAX_NUM_SEQS:-64}; Q38_UTIL=${Q38_UTIL:-0.94}; Q38_KV_DTYPE=${Q38_KV_DTYPE:-fp8}
Q38_RAM_GIB=${Q38_RAM_GIB:-64}; Q38_LMC_L1_GIB=${Q38_LMC_L1_GIB:-64}; Q38_EXTRA=${Q38_EXTRA:-}
Q38_PREFILL_SIZES=${Q38_PREFILL_SIZES:-8000,32000,100000,250000}; Q38_CONV_N=${Q38_CONV_N:-24}
DECODE_LEVELS=${DECODE_LEVELS:-1,2,4,8,16,32,64}; DECODE_TOKENS=${DECODE_TOKENS:-512}; DECODE_ROUNDS=${DECODE_ROUNDS:-2}
DECODE_STEP_S=${DECODE_STEP_S:-1800}
PREFILL_SIZES=${PREFILL_SIZES:-8000,32000,100000}; PREFILL_REPS=${PREFILL_REPS:-1}
CONV_N=${CONV_N:-40}; CONV_CTX=${CONV_CTX:-32000}; CONV_OUT=${CONV_OUT:-256}; CONV_C=${CONV_C:-8}; CONV_COLD=${CONV_COLD:-4}
CONV_PROBE_N=${CONV_PROBE_N:-0}; CONV_RESTART_N=${CONV_RESTART_N:-0}     # 0 = every conversation
CONV_REF_N=${CONV_REF_N:-8}       # probes that also get a cold cache_salt reference (each pollutes the tier with ~CONV_CTX)
CONV_STORM=${CONV_STORM:-4,8,16}; Q38_CONV_STORM=${Q38_CONV_STORM:-4,8}; STORM_BG=${STORM_BG:-8}
LONG_N=${LONG_N:-3}; LONG_CTX=${LONG_CTX:-200000}
START_AVAIL_GIB=${START_AVAIL_GIB:-64}; MIN_AVAIL_GIB=${MIN_AVAIL_GIB:-16}; MAX_TEMP_C=${MAX_TEMP_C:-85}; HOT_S=${HOT_S:-120}
PRESSURE_ABORT=${PRESSURE_ABORT:-40}   # user@1000 memory.pressure full avg10 % on two guardian checks in a row ends the window
PROD_LOAD_S=${PROD_LOAD_S:-900}
TIER_MIN_FREE_GIB=${TIER_MIN_FREE_GIB:-550}; DISK_MIN_GIB=${DISK_MIN_GIB:-100}; KEEP_TIER=${KEEP_TIER:-0}
QWEN4_BASELINE=${QWEN4_BASELINE:-$L/results/vllm-qwen4-20261205-003700/plain}   # no-connector Qwen4 run (same base flags)
UPRESS=/sys/fs/cgroup/user.slice/user-$(id -u).slice/user@$(id -u).service/memory.pressure   # what systemd-oomd watches
RESTORE_SLACK=300                 # the restore timer fires this long after the outage cap
ARM_MIN_S=${ARM_MIN_S:-1500}      # an arm starts only with this much time left before the abort point
SMIQ=index,power.limit,power.draw,temperature.gpu,clocks.sm,memory.used,memory.total,utilization.gpu

STAMP=$(date +%Y%m%d-%H%M%S)
if [ "$MODE" = run ]; then OUT=$L/results/vllm-kv-$STAMP; else OUT=$(mktemp -d "${TMPDIR:-/tmp}/vllm-kv-$MODE.XXXXXX"); fi
CHK=$(mktemp -d "${TMPDIR:-/tmp}/vllm-kv-checks.XXXXXX")   # check artifacts (help text, self-test), copied into OUT by a run
STOPPED=0; ARMED=0; BACK_DONE=0; STEP_PID=; GD=; T0=$(date +%s); DONE_ARMS=; PROD_HEALTH=unknown; TIERS_MADE=; UTIL_OVR=; SHM0=0; SHM_END=0
[ "$TPORT" != 8090 ] || { echo "the test port must never be 8090"; exit 1; }

log() { if [ "$MODE" = run ] && [ -d "$OUT" ]; then echo "[$(date +%T)] $*" | tee -a "$OUT/window.log"; else echo "[$(date +%T)] $*"; fi; }
# smi: every nvidia-smi call is time-limited (a hung driver, e.g. a long teardown of a crashed TP-4 context or an Xid,
# must never block a restore path before `systemctl --user start strata.service`)
SMI_T=${SMI_T:-10}
smi() { timeout -k 2 "$SMI_T" nvidia-smi "$@"; }
# gpu_apps: the GPU PIDs, one per line; exit 1 (and no output) when nvidia-smi fails or times out = treat as busy
gpu_apps() { local o; o=$(smi --query-compute-apps=pid --format=csv,noheader 2>/dev/null) || return 1
    printf '%s\n' "$o" | tr -d ' ' | sed '/^$/d'; return 0; }
limits() { smi --query-gpu=power.limit --format=csv,noheader,nounits 2>/dev/null |   # nothing unless 4 numeric readings
    LC_ALL=C awk '$1 ~ /^[0-9]+([.][0-9]+)?$/ {s = s sprintf("%d ", $1 + 0.5); n++} END {if (n == 4) printf "%s", s}'; }
pwr() { smi --query-gpu=index,power.limit,power.draw,temperature.gpu,clocks.sm --format=csv,noheader,nounits 2>/dev/null |
        awk -F', *' '{printf "G%s %s W limit / %s W / %s C / %s MHz; ", $1, $2, $3, $4, $5}'; }
vram() { smi --query-gpu=index,memory.used,memory.total --format=csv,noheader,nounits 2>/dev/null |
         awk -F', *' '{printf "G%s %s/%s MiB; ", $1, $2, $3}'; }
smi_csv() { smi --query-gpu="$SMIQ" --format=csv,nounits 2>/dev/null; }
memav() { awk '/^MemAvailable:/ {printf "%d", $2 / 1048576}' /proc/meminfo; }
diskfree() { df -BG --output=avail /media/raid0 2>/dev/null | tail -1 | tr -dc 0-9; }
shmfree() { df -BG --output=avail /dev/shm 2>/dev/null | tail -1 | tr -dc 0-9; }
shmused() { df -BM --output=used /dev/shm 2>/dev/null | tail -1 | tr -dc 0-9; }   # MiB
# upress: user@1000 memory.pressure "some/full" avg10 (systemd-oomd's input), e.g. "0.00/0.00"
upress() { awk '$1 == "some" {split($2, a, "="); s = a[2]} $1 == "full" {split($2, b, "="); f = b[2]} END {printf "%s/%s", s, f}' "$UPRESS" 2>/dev/null; }
upress_full() { awk '$1 == "full" {split($2, b, "="); printf "%d", b[2]}' "$UPRESS" 2>/dev/null; }
# shm_clean: vLLM native RAM-tier files + LMCache SHM pools left in /dev/shm by an unclean vLLM end (fixed globs only;
# call only after the vllm-kv-* units are stopped)
SHM_GLOBS="/dev/shm/vllm_offload_*.mmap /dev/shm/vllm_offload_*.mmap.* /dev/shm/lmcache_l1_pool_*"
shm_clean() { local f n=0; for f in $SHM_GLOBS; do [ -e "$f" ] || continue; rm -f -- "$f" && n=$((n + 1)); done
    [ "$n" = 0 ] || log "  /dev/shm: removed $n leftover vLLM / LMCache file(s); /dev/shm now $(shmused) MiB used"; return 0; }
prod_loaded() { curl -s -m 3 "$URL/health" | grep -q '"loaded": *true'; }
prod_ok() { local h; h=$(curl -s -m 5 "$URL/health"); echo "$h" | grep -q '"status": *"ok"' && echo "$h" | grep -q '"loaded": *true'; }
# unit_fp: strata.service's env + drop-ins + ExecStart path/argv (the SSD tier fingerprint inputs outside the config)
unit_fp() { { systemctl --user show strata.service -p Environment -p DropInPaths --value 2>/dev/null
              systemctl --user show strata.service -p ExecStart --value 2>/dev/null | grep -oE '(path|argv\[\])=[^;}]*'
              for f in $(systemctl --user show strata.service -p DropInPaths --value 2>/dev/null); do cat "$f" 2>/dev/null; done; } | sha256sum | cut -c1-16; }
# own_pid <pid>: 0 when the GPU process belongs to a vllm-kv-* unit (vLLM or the LMCache server; arm names contain '-')
# or is one of the OLD production engine PIDs seen on the GPUs right before the stop (PROD_PIDS, seeded into $own).
# A Strata engine that appears AFTER the stop is foreign (production restarted by someone else during the window).
# uses / extends $own
own_pid() { local p=$1; case "$own" in *" $p "*) return 0 ;; esac
    grep -qE "/$VUNIT-[A-Za-z0-9_-]+[.]service" "/proc/$p/cgroup" 2>/dev/null && { own="$own$p "; return 0; }
    [ -e "/proc/$p" ] || return 0                                   # gone meanwhile
    return 1; }
# srv_pid <pid>: 0 when the process is in the LMCache server unit
srv_pid() { grep -qE "/$SRVU[.]service" "/proc/$1/cgroup" 2>/dev/null; }
# prod_state: strata.service ActiveState; prod_up: 0 when it is (re)starting or running
prod_state() { timeout -k 2 10 systemctl --user show -p ActiveState --value strata.service 2>/dev/null; }
prod_up() { case $(prod_state) in active|activating|reloading|deactivating) return 0 ;; esac; return 1; }
# ts_at <YYYY-MM-DD> <HH:MM>
ts_at() { date -d "$1 $2" +%s 2>/dev/null; }
# time_gate <start epoch>: 0 when [start, start + WINDOW_S] lies inside EARLIEST_START .. LATEST_END of that day
time_gate() { local s=$1 day lim early; day=$(date -d "@$s" +%F); lim=$(ts_at "$day" "$LATEST_END"); early=$(ts_at "$day" "$EARLIEST_START")
    [ -n "$lim" ] && [ -n "$early" ] || { TG_WHY="LATEST_END $LATEST_END / EARLIEST_START $EARLIEST_START do not parse"; return 1; }
    if [ "$s" -lt "$early" ]; then TG_WHY="start $(date -d "@$s" '+%F %H:%M') before EARLIEST_START $EARLIEST_START (night power limits)"; return 1; fi
    if [ $(( s + WINDOW_S )) -gt "$lim" ]; then TG_WHY="start $(date -d "@$s" '+%F %H:%M') + WINDOW_S $(( WINDOW_S / 60 )) min (incl. the restore) ends $(date -d "@$(( s + WINDOW_S ))" +%H:%M), after LATEST_END $LATEST_END (23:00: 280 W night limit); latest start $(date -d "@$(( lim - WINDOW_S ))" +%H:%M)"; return 1; fi
    TG_WHY="start $(date -d "@$s" '+%F %H:%M'), outage cap ends $(date -d "@$(( s + WINDOW_S ))" +%H:%M) <= $LATEST_END"; return 0; }

# ---- arm definitions -------------------------------------------------------------------------------------------------------
# tier_json <RAM GiB> <dir>: native OffloadingConnector, CPU primary tier + fs secondary tier (TieringOffloadingSpec)
tier_json() { printf '{"kv_connector":"OffloadingConnector","kv_role":"kv_both","kv_connector_extra_config":{"spec_name":"TieringOffloadingSpec","cpu_bytes_to_use":%d,"eviction_policy":"lru","secondary_tiers":[{"type":"fs","root_dir":"%s","n_read_threads":16,"n_write_threads":8}]}}' \
                  $(( $1 * 1073741824 )) "$2"; }
# srv_args <args file> <L1 GiB> -> SRV_ARGS (the file's argv, --l1-size-gb replaced); SRV_TIER = the L2 base_path
srv_args() { local i; mapfile -t SRV_ARGS < "$1"
    for i in "${!SRV_ARGS[@]}"; do [ "${SRV_ARGS[$i]}" = --l1-size-gb ] && SRV_ARGS[$((i + 1))]=$2; done
    SRV_TIER=$(for i in "${!SRV_ARGS[@]}"; do [ "${SRV_ARGS[$i]}" = --l2-adapter ] && printf '%s' "${SRV_ARGS[$((i + 1))]}"; done |
               "$BPY" -I -c 'import json,sys; print(json.load(sys.stdin)["base_path"])' 2>/dev/null)
    SRV_CAP=$(for i in "${!SRV_ARGS[@]}"; do [ "${SRV_ARGS[$i]}" = --l2-adapter ] && printf '%s' "${SRV_ARGS[$((i + 1))]}"; done |
               "$BPY" -I -c 'import json,sys; print(int(json.load(sys.stdin).get("max_capacity_gb") or 0))' 2>/dev/null); SRV_CAP=${SRV_CAP:-0}; }
# arm_def <arm>: A_* for that arm; 1 for an unknown arm
arm_def() { A_KV=(); A_SRV=0; A_TIER=; A_SRV_MEMMAX=; A_RESTARTS=; A_LONG=0; A_ENV=(); A_EXTRA=$EXTRA_ARGS; A_SHM=0; SRV_ARGS=(); SRV_CAP=0
    case $1 in
        q4-*) A_FAM=q4; A_MODEL=$Q4_ID; A_SNAP=$Q4_SNAP; A_SERVED=$Q4_SERVED; A_LEN=$MAX_MODEL_LEN; A_SEQS=$MAX_NUM_SEQS
              A_UTIL=$GPU_UTIL; A_KVDT=auto; A_PAR=(--tensor-parallel-size 4); A_PARSE=(--reasoning-parser qwen4 --enable-auto-tool-choice --tool-call-parser qwen4)
              A_PREFILL=$PREFILL_SIZES; A_CONV_N=$CONV_N; A_READY=$READY_S; A_BASE_GIB=50; A_FALLBACK= ;;
        q38fn|q38fn-*) A_FAM=fn; A_MODEL=$FN_ID; A_SNAP=$FN_SNAP; A_SERVED=$FN_SERVED; A_LEN=$Q38_MAX_MODEL_LEN; A_SEQS=$Q38_MAX_NUM_SEQS
              A_UTIL=$Q38_UTIL; A_KVDT=$Q38_KV_DTYPE; A_PAR=(--tensor-parallel-size 4 --enable-expert-parallel)
              A_PARSE=(--reasoning-parser qwen3 --enable-auto-tool-choice --tool-call-parser qwen3_coder)
              A_PREFILL=$Q38_PREFILL_SIZES; A_CONV_N=$Q38_CONV_N; A_READY=$Q38_READY_S; A_BASE_GIB=130; A_LONG=1
              A_FALLBACK=$Q38_FALLBACK_LENS; A_EXTRA="$EXTRA_ARGS $Q38_EXTRA"
              # the pinned host allocator rounds every block up to a power of two (4 x 25.6 GB n-gram shards -> 128 GiB)
              A_ENV=(--setenv=PYTORCH_ALLOC_CONF=pinned_max_round_threshold_mb:1024) ;;
        *) return 1 ;;
    esac
    case $1 in
        q4-offram) A_RAM=$Q4_RAM_GIB; A_SHM=$Q4_RAM_GIB; A_KV=(--kv-offloading-size "$Q4_RAM_GIB" --kv-offloading-backend native); A_MEMMAX=200G ;;
        q4-offssd) A_RAM=$OFFSSD_RAM_GIB; A_SHM=$OFFSSD_RAM_GIB; A_TIER=$TIER_Q4; A_KV=(--kv-transfer-config "$(tier_json "$OFFSSD_RAM_GIB" "$TIER_Q4")"); A_MEMMAX=140G; A_RESTARTS=vllm ;;
        q4-lmc) A_RAM=$LMC_L1_GIB; A_SRV=1; srv_args "$LMCD/lmc-server.args" "$LMC_L1_GIB"; A_TIER=$SRV_TIER
                A_KV=(--kv-transfer-config "$(cat "$LMCD/lmc.kvt.json")"); A_MEMMAX=90G; A_SRV_MEMMAX=$(( LMC_L1_GIB + 30 ))G; A_RESTARTS="vllm both" ;;
        q38fn) A_RAM=$Q38_RAM_GIB; A_SHM=$Q38_RAM_GIB; A_TIER=$TIER_FN; A_KV=(--kv-transfer-config "$(tier_json "$Q38_RAM_GIB" "$TIER_FN")"); A_MEMMAX=$(( Q38_RAM_GIB + 150 ))G; A_RESTARTS=vllm ;;
        q38fn-lmc) A_RAM=$Q38_LMC_L1_GIB; A_SRV=1; srv_args "$LMCD/lmc-server-ourmodel.args" "$Q38_LMC_L1_GIB"; A_TIER=$SRV_TIER
                A_KV=(--kv-transfer-config "$(cat "$LMCD/lmc.kvt.json")"); A_MEMMAX=160G; A_SRV_MEMMAX=$(( Q38_LMC_L1_GIB + 30 ))G; A_RESTARTS="vllm both" ;;
        *) return 1 ;;
    esac
    A_NEED=$(( A_RAM + A_BASE_GIB )); return 0; }
# estimates incl. start(s), benches, conv phases + storm, restart(s), stop.  q38fn: up to Q38_READY_S per start (168 GB
# checkpoint, 95 GiB pinned n-gram table, compile) x 2 starts (restart test) + 3 x 200k contexts
arm_est_s() { case $1 in q4-offram) echo 1800 ;; q4-offssd) echo 2400 ;; q4-lmc) echo 3000 ;; q38fn) echo 6000 ;; q38fn-lmc) echo 6300 ;; *) echo 0 ;; esac; }

# ---- the vLLM command of an arm (UNIT_CMD: the systemd-run line) ---------------------------------------------------------
vllm_args() {   # vllm_args <arm> <eager 0|1> <max-model-len> -> VARGS (arm_def must have run)
    VARGS=(serve "$A_MODEL" --host 127.0.0.1 --port "$TPORT" --served-model-name "$A_SERVED" --trust-remote-code
           "${A_PAR[@]}" --language-model-only --max-model-len "$3" --max-num-seqs "$A_SEQS"
           --gpu-memory-utilization "${UTIL_OVR:-$A_UTIL}" --kv-cache-dtype "$A_KVDT" --disable-custom-all-reduce --enable-prefix-caching
           "${A_PARSE[@]}" "${A_KV[@]}")
    [ "$2" = 1 ] && VARGS+=(--enforce-eager)
    # shellcheck disable=SC2206   # EXTRA_ARGS / Q38_EXTRA: whitespace-separated extra flags by design
    [ -n "${A_EXTRA// /}" ] && VARGS+=($A_EXTRA)
    return 0; }
unit_cmd() {    # unit_cmd <arm> <eager> <len> <arm dir> -> UNIT_CMD
    arm_def "$1" || return 1; vllm_args "$1" "$2" "$3"
    UNIT_CMD=(systemd-run --user --quiet --expand-environment=no --unit="$VUNIT-$1" -p ManagedOOMPreference=none -p MemoryMax="$A_MEMMAX"
              -p MemorySwapMax=0 -p LimitNOFILE=65536 -p KillMode=control-group -p TimeoutStopSec=90
              -p WorkingDirectory="$4" -p StandardOutput="append:$4/vllm.log" -p StandardError="append:$4/vllm.log"
              --setenv=PATH="$CUDA_DIR/bin:/usr/local/bin:/usr/bin:/bin" --setenv=CUDA_HOME="$CUDA_DIR" --setenv=HOME="$HOME"
              --setenv=HF_HUB_CACHE="$HFC" --setenv=HF_HUB_OFFLINE=1 --setenv=TRANSFORMERS_OFFLINE=1
              --setenv=CUDA_DEVICE_ORDER=PCI_BUS_ID --setenv=CUDA_VISIBLE_DEVICES=0,1,2,3
              --setenv=VLLM_NO_USAGE_STATS=1 --setenv=DO_NOT_TRACK=1 --setenv=PYTHONUNBUFFERED=1 "${A_ENV[@]}"
              "$VLLM_BIN" "${VARGS[@]}"); }
srv_cmd() {     # srv_cmd <arm> <arm dir> -> SCMD (the LMCache MP server; it opens CUDA on all 4 GPUs via CUDA IPC)
    arm_def "$1" || return 1
    SCMD=(systemd-run --user --quiet --expand-environment=no --unit="$SRVU" -p ManagedOOMPreference=none -p MemoryMax="$A_SRV_MEMMAX"
          -p MemorySwapMax=0 -p LimitNOFILE=65536 -p KillMode=control-group -p TimeoutStopSec=90
          -p WorkingDirectory="$2" -p StandardOutput="append:$2/lmcache-server.log" -p StandardError="append:$2/lmcache-server.log"
          --setenv=PATH="$CUDA_DIR/bin:/usr/local/bin:/usr/bin:/bin" --setenv=CUDA_HOME="$CUDA_DIR" --setenv=HOME="$HOME"
          --setenv=CUDA_DEVICE_ORDER=PCI_BUS_ID --setenv=CUDA_VISIBLE_DEVICES=0,1,2,3 --setenv=PYTHONUNBUFFERED=1
          "$VPY" "$LMCD/lmc_server_local.py" "${SRV_ARGS[@]}"); }   # = python -m lmcache.v1.multiprocess.server, metrics on 127.0.0.1
# the restore both backstops run (no window script name in it): stop every vLLM test unit (and the LMCache server),
# wait for free GPUs, remove the leftover /dev/shm RAM-tier files and (KEEP_TIER=0) the four fixed tier directories,
# start production as it is configured
# every step before the start is time-bounded: the stop (150 s), the whole GPU wait loop (200 s; an nvidia-smi that
# fails or hangs counts as busy and is cut after 10 s), the cleanup (120 s), then the start runs unconditionally
# (the restore timer's RuntimeMaxSec=600 + ExecStopPost start strata.service even if all of these hang)
RESTORE_RM="rm -f /dev/shm/vllm_offload_*.mmap /dev/shm/vllm_offload_*.mmap.* /dev/shm/lmcache_l1_pool_*"
[ "${KEEP_TIER:-0}" = 1 ] || RESTORE_RM="$RESTORE_RM; rm -rf /media/raid0/vllm-kvtier /media/raid0/vllm-kvtier-fn /media/raid0/lmcache-disk /media/raid0/lmcache-disk-38fn"
RESTORE_SH="timeout -k 5 150 systemctl --user stop '$VUNIT-*.service'; timeout -k 5 20 systemctl --user kill -s KILL '$VUNIT-*.service' 2>/dev/null; timeout -k 5 200 /bin/sh -c 'i=0; while [ \$i -lt 90 ]; do o=\$(timeout -k 2 10 nvidia-smi --query-compute-apps=pid --format=csv,noheader 2>/dev/null) && [ -z \"\$o\" ] && break; sleep 2; i=\$((i+1)); done'; timeout -k 5 120 /bin/sh -c '$RESTORE_RM'; systemctl --user start strata.service"
restore_cmd() { RCMD=(systemd-run --user --quiet --expand-environment=no --unit="$RUNIT" --on-calendar="$(date -d "@$1" '+%F %T')"
                      --timer-property=AccuracySec=1s -p RuntimeMaxSec=600 -p ExecStopPost="/usr/bin/systemctl --user start strata.service"
                      /bin/sh -c "$RESTORE_SH"); }
guard_cmd() { GCMD=(systemd-run --user --quiet --expand-environment=no --collect --unit="$GUNIT" /bin/sh -c "tail --pid=$1 -f /dev/null; $RESTORE_SH"); }
arm_timer_cmd() { local k; ACMD=(systemd-run --user --expand-environment=no --unit="$WUNIT" --on-calendar="$(date -d "@$1" '+%F %T')"
                      --timer-property=AccuracySec=1s -p KillMode=mixed -p TimeoutStopSec=$(( 2 * PROD_LOAD_S + 900 )) -p ManagedOOMPreference=none
                      --setenv=PATH="$CUDA_DIR/bin:/usr/local/bin:/usr/bin:/bin" --setenv=WINDOW_ARMED_AT="$1")
    for k in $TUNABLES; do [ -n "${!k+x}" ] && [ "$(printenv "$k" 2>/dev/null)" != "" ] && ACMD+=(--setenv="$k=${!k}"); done
    ACMD+=("$SELF"); }
# tier_ok <dir>: 0 only for the allow-listed tier directories
tier_ok() { case " $TIER_ALLOW " in *" $1 "*) [ -n "$1" ] && return 0 ;; esac; return 1; }
tier_reset() { tier_ok "$1" || { log "tier dir '$1' not in the allow-list: refusing"; return 1; }
    rm -rf -- "$1" && mkdir -p -- "$1" && case " $TIERS_MADE " in *" $1 "*) ;; *) TIERS_MADE="$TIERS_MADE $1" ;; esac; }
tier_drop() { tier_ok "$1" || return 1; rm -rf -- "$1"; }

# ---- checks (read only; shared by --dry / --arm / the run) ---------------------------------------------------------------
FAILS=; WARNS=; CONFLICT=
fail() { FAILS="${FAILS}  - $1"$'\n'; }
warn() { WARNS="${WARNS}  - $1"$'\n'; }
ok() { echo "  ok: $1"; }
snap_check() {  # snap_check <repo id> <snapshot>
    local mdir=$HFC/models--${1//\//--} v n
    [ "$(cat "$mdir/refs/main" 2>/dev/null)" = "$2" ] && ok "$1: HF cache refs/main = ${2:0:12}" || fail "$mdir/refs/main is not $2"
    v=$("$BPY" -I - "$mdir/snapshots/$2" <<'PY'
import json, os, sys
d = sys.argv[1]
try:
    idx = json.load(open(os.path.join(d, "model.safetensors.index.json")))
    cfg = json.load(open(os.path.join(d, "config.json")))
except (OSError, ValueError) as e:
    print(f"FAIL {e}"); sys.exit()
shards = sorted(set(idx["weight_map"].values()))
miss = [s for s in shards if not os.path.isfile(os.path.join(d, s))]
size = sum(os.path.getsize(os.path.join(d, s)) for s in shards if s not in miss)
arch = (cfg.get("architectures") or ["?"])[0]
print(("FAIL missing " + ",".join(miss[:5])) if miss else f"OK {len(shards)} shards {size / 2**30:.1f} GiB, {arch}")
PY
)
    case $v in OK*) ok "$1 snapshot ${v#OK }" ;; *) fail "$1 snapshot: ${v#FAIL }" ;; esac
    n=$(find "$mdir/blobs" -name '*.incomplete' 2>/dev/null | wc -l); [ "$n" = 0 ] || fail "$n .incomplete blobs in $mdir/blobs"; }
checks() {
    local f n v a fams= need=0 srv=0 es shmneed=0 cap=0
    echo "checks ($MODE):"
    for a in $ARMS; do arm_def "$a" || { fail "unknown arm $a ($ALL_ARMS)"; continue; }
        case " $fams " in *" $A_FAM "*) ;; *) fams="$fams $A_FAM" ;; esac
        [ "$A_NEED" -gt "$need" ] && need=$A_NEED; [ "$A_SRV" = 1 ] && srv=1
        [ "$A_SHM" -gt "$shmneed" ] && shmneed=$A_SHM; [ "$SRV_CAP" -gt "$cap" ] && cap=$SRV_CAP; done
    # the vLLM venv (clone of the nightly + lmcache)
    if [ -x "$VLLM_BIN" ] && [ -x "$VPY" ]; then
        v=$(find "$SITE" -maxdepth 1 -name 'vllm-*.dist-info' -printf '%f\n' 2>/dev/null | sed 's/^vllm-//; s/[.]dist-info$//' | head -1)
        case $v in "$VLLM_WANT"*) ok "vLLM $v in $VENV" ;; *) fail "vLLM in $VENV is '$v', want $VLLM_WANT*" ;; esac
        VLLM_VER=$v
        v=$(find "$SITE" -maxdepth 1 -name 'lmcache-*.dist-info' -printf '%f\n' 2>/dev/null | sed 's/^lmcache-//; s/[.]dist-info$//' | head -1)
        [ -n "$v" ] && ok "lmcache $v in $VENV" || { [ "$srv" = 1 ] && fail "lmcache not installed in $VENV" || warn "lmcache not installed in $VENV"; }
    else fail "$VLLM_BIN / $VPY missing"; VLLM_VER=?; fi
    [ -d "$CUDA_DIR/bin" ] && ok "CUDA $CUDA_DIR" || fail "$CUDA_DIR missing"
    # every flag of every arm in `vllm serve --help=all` (no GPU visible: CPU only, niced)
    HELP=$CHK/vllm-help.txt
    CUDA_VISIBLE_DEVICES= HF_HUB_OFFLINE=1 nice -n 19 timeout 300 "$VLLM_BIN" serve --help=all > "$HELP" 2>&1 || fail "vllm serve --help=all failed (see $HELP)"
    n=0
    for a in $ARMS; do arm_def "$a" || continue; vllm_args "$a" 1 "$A_LEN"
        for f in "${VARGS[@]}"; do case $f in --*) grep -qE -- "(^|[ ,])${f%%=*}([ ,=]|$)" "$HELP" || { fail "$a: flag $f not in vllm serve --help=all"; n=$((n+1)); } ;; esac
            case $f in *'$'*|*%*) fail "$a: argument '$f' contains \$ or % (systemd would expand it)" ;; esac; done
        for f in "${SRV_ARGS[@]:-}"; do [ "$A_SRV" = 1 ] || break; case $f in *'$'*|*%*) fail "$a: LMCache server argument '$f' contains \$ or %" ;; esac; done
        grep -- '--kv-cache-dtype \[' "$HELP" | grep -q "'$A_KVDT'" || fail "$a: --kv-cache-dtype $A_KVDT not a choice"; done
    [ "$n" = 0 ] && ok "every flag of every arm ($ARMS; + --enforce-eager$([ -n "${EXTRA_ARGS}${Q38_EXTRA}" ] && echo ", extra args")) is in vllm serve --help=all"
    case " $fams " in *" q4 "*) grep -A2 -- '--tool-call-parser {' "$HELP" | grep -q 'qwen4' && grep -q '"qwen4"' "$SITE/vllm/reasoning/__init__.py" 2>/dev/null \
        && ok "parsers qwen4 (tool + reasoning) registered" || fail "qwen4 tool / reasoning parser missing" ;; esac
    case " $fams " in *" fn "*) grep -A2 -- '--tool-call-parser {' "$HELP" | grep -q 'qwen3_coder' && grep -q '"qwen3"' "$SITE/vllm/reasoning/__init__.py" 2>/dev/null \
        && ok "parsers qwen3_coder (tool) + qwen3 (reasoning) registered" || fail "qwen3_coder / qwen3 parser missing" ;; esac
    # the connectors (CPU only)
    for a in $ARMS; do arm_def "$a" || continue
        for f in "${!A_KV[@]}"; do [ "${A_KV[$f]}" = --kv-transfer-config ] || continue
            "$BPY" -I -c 'import json,sys; d=json.loads(sys.argv[1]); assert d["kv_connector"] in ("OffloadingConnector","LMCacheMPConnector")' "${A_KV[$((f + 1))]}" 2>/dev/null \
                && ok "$a: --kv-transfer-config parses ($(echo "${A_KV[$((f + 1))]}" | cut -c1-150)...)" || fail "$a: --kv-transfer-config is not valid JSON / connector"; done
        if [ "$A_SRV" = 1 ]; then
            v=$(CUDA_VISIBLE_DEVICES= nice -n 19 timeout 300 "$VPY" -I -c 'import sys; sys.argv = ["lmcache-server"] + sys.argv[1:]
from lmcache.v1.multiprocess.server import parse_args
a = parse_args(); print("OK", getattr(a, "l1_size_gb", "?"), getattr(a, "port", "?"))
from lmcache.integration.vllm.lmcache_mp_connector import LMCacheMPConnector; print("CONN", LMCacheMPConnector.__name__)' "${SRV_ARGS[@]}" 2>&1 | grep -E '^(OK|CONN)' | tr '\n' ' ')
            case $v in "OK $A_RAM"*CONN*) ok "$a: LMCache server args parse (L1 $A_RAM GiB, port $LMC_PORT), LMCacheMPConnector imports; L2 dir $A_TIER" ;;
                *) fail "$a: LMCache server args / connector import: '${v:-no output}'" ;; esac
            # the launcher that binds the LMCache prometheus port to 127.0.0.1 (lmcache 0.5.9 binds 0.0.0.0)
            v=$(CUDA_VISIBLE_DEVICES= nice -n 19 timeout 120 "$VPY" -I -c 'import sys, prometheus_client, inspect
src = open(sys.argv[1]).read(); compile(src, sys.argv[1], "exec")
assert "addr" in inspect.signature(prometheus_client.start_http_server).parameters
import lmcache.v1.mp_observability.otel_init as o; assert "prometheus_client.start_http_server(" in inspect.getsource(o)
print("LOCAL-OK")' "$LMCD/lmc_server_local.py" 2>&1 | tail -1)
            [ "$v" = LOCAL-OK ] && ok "$a: lmcache/lmc_server_local.py compiles; prometheus_client.start_http_server takes addr; lmcache calls it via the module (patch applies)" \
                || fail "$a: lmc_server_local.py / prometheus bind patch: '$v'"
        fi
        [ -z "$A_TIER" ] || tier_ok "$A_TIER" || fail "$a: tier dir '$A_TIER' not in the allow-list ($TIER_ALLOW)"; done
    grep -q 'TieringOffloadingSpec' "$SITE/vllm/v1/kv_offload/factory.py" 2>/dev/null && grep -q '"fs"' "$SITE/vllm/v1/kv_offload/tiering/factory.py" 2>/dev/null \
        && ok "native TieringOffloadingSpec + fs tier present in vLLM" || fail "TieringOffloadingSpec / fs tier not found in vLLM"
    v=$(systemctl --user show-environment 2>/dev/null | grep -E '^(PYTHONHASHSEED|LMCACHE_USE_UPSTREAM_MP|PYTORCH_CUDA_ALLOC_CONF|PYTORCH_ALLOC_CONF)=' | tr '\n' ' ')
    [ -z "$v" ] && ok "user manager env: no PYTHONHASHSEED (stable native fs-tier file names across restarts), no LMCACHE_USE_UPSTREAM_MP, no PYTORCH_*ALLOC_CONF" \
        || fail "user manager env sets $v (would change tier hashing / the LMCache connector / the allocator)"
    # the model snapshots (offline: HF_HUB_OFFLINE=1)
    case " $fams " in *" q4 "*) snap_check "$Q4_ID" "$Q4_SNAP" ;; esac
    case " $fams " in *" fn "*) snap_check "$FN_ID" "$FN_SNAP" ;; esac
    # bench clients
    "$BPY" -I -B "$BENCH" --self-test > "$CHK/bench-selftest.txt" 2>&1 && ok "vllm_bench.py self-test ($(grep -c PASS "$CHK/bench-selftest.txt") checks)" || fail "vllm_bench.py self-test: $(grep -v PASS "$CHK/bench-selftest.txt" | head -3 | tr '\n' ' ')"
    "$BPY" -I -B "$KVB" --self-test > "$CHK/kvbench-selftest.txt" 2>&1 && ok "vllm_kvbench.py self-test ($(grep -c PASS "$CHK/kvbench-selftest.txt") checks)" || fail "vllm_kvbench.py self-test: $(grep -v PASS "$CHK/kvbench-selftest.txt" | head -3 | tr '\n' ' ')"
    # host RAM / disk
    MEMTOT=$(awk '/^MemTotal:/ {printf "%d", $2 / 1048576}' /proc/meminfo); MEMAV0=$(memav)
    # projection: MemAvailable already counts Strata's reclaimable page cache (GGUF, mmap conversation cache), so only
    # what the stop frees on top of it is added: the unit's anon + shmem (memory.stat), capped at MemTotal.  This is
    # an estimate; the real gates are START_AVAIL_GIB after the stop and each arm's MemAvailable >= need.
    local cg anon=0 shm=0
    cg=$(systemctl --user show strata.service -p ControlGroup --value 2>/dev/null)
    [ -n "$cg" ] && [ -r "/sys/fs/cgroup$cg/memory.stat" ] && { anon=$(awk '$1 == "anon" {print $2}' "/sys/fs/cgroup$cg/memory.stat"); shm=$(awk '$1 == "shmem" {print $2}' "/sys/fs/cgroup$cg/memory.stat"); }
    v=$(( MEMAV0 + (${anon:-0} + ${shm:-0}) / 1073741824 )); [ "$v" -gt "$MEMTOT" ] && v=$MEMTOT
    echo "  info: MemTotal $MEMTOT GiB, MemAvailable now $MEMAV0 GiB, strata.service anon $(( ${anon:-0} / 1073741824 )) + shmem $(( ${shm:-0} / 1073741824 )) GiB -> ~$v GiB available once production is stopped (estimate; the 2026-12-05 00:37 vllm-qwen4 window measured its value after the stop in its window.log)"
    for a in $ARMS; do arm_def "$a" && echo "  info: $a needs ~$A_NEED GiB (RAM tier $A_RAM + model/process ~$A_BASE_GIB), /dev/shm ${A_SHM} GiB, vLLM MemoryMax $A_MEMMAX$([ "$A_SRV" = 1 ] && echo ", LMCache server MemoryMax $A_SRV_MEMMAX, L2 cap $SRV_CAP GB")"; done
    [ "$v" -ge $(( need + 8 )) ] || fail "projected MemAvailable after the stop ~$v GiB < the largest arm need $need + 8 GiB"
    [ "$v" -ge $(( START_AVAIL_GIB + 8 )) ] || fail "projected MemAvailable after the stop ~$v GiB < START_AVAIL_GIB $START_AVAIL_GIB + 8"
    v=$(df -BG --output=avail "$L/results" | tail -1 | tr -dc 0-9); [ "${v:-0}" -ge 5 ] && ok "results disk $v GiB free" || fail "results disk only ${v:-?} GiB free"
    # tier disk: an LMCache L2 can hold its cap twice (usage is re-counted from 0 after the 'both' restart); the native
    # fs tier has no cap at all (the guardian watches DISK_MIN_GIB)
    [ "$TIER_MIN_FREE_GIB" -ge $(( 2 * cap + DISK_MIN_GIB + 50 )) ] || fail "TIER_MIN_FREE_GIB $TIER_MIN_FREE_GIB < 2 x LMCache L2 cap $cap + DISK_MIN_GIB $DISK_MIN_GIB + 50"
    v=$(diskfree); [ "${v:-0}" -ge "$TIER_MIN_FREE_GIB" ] && ok "tier disk /media/raid0 $v GiB free (>= TIER_MIN_FREE_GIB $TIER_MIN_FREE_GIB = room for 2 x L2 cap $cap GB + DISK_MIN_GIB $DISK_MIN_GIB; guardian ends the window below $DISK_MIN_GIB)" || fail "tier disk /media/raid0 only ${v:-?} GiB free (< TIER_MIN_FREE_GIB $TIER_MIN_FREE_GIB)"
    for f in $TIER_ALLOW; do [ -e "$f" ] && warn "$f exists already ($(du -sh "$f" 2>/dev/null | cut -f1)): the arm using it empties it first"; done
    v=$(df -BG --output=avail "$HOME" | tail -1 | tr -dc 0-9); [ "${v:-0}" -ge 10 ] && ok "\$HOME (torch.compile cache ~/.cache/vllm) $v GiB free" || warn "\$HOME only ${v:-?} GiB free (torch.compile / flashinfer caches)"
    v=$(shmfree); [ "${v:-0}" -ge $(( shmneed + 8 )) ] && ok "/dev/shm $v GiB free (>= largest native RAM tier $shmneed + 8 GiB)" || fail "/dev/shm only ${v:-?} GiB free (< largest native RAM tier $shmneed + 8 GiB)"
    n=0; for f in $SHM_GLOBS; do [ -e "$f" ] && n=$((n + 1)); done; [ "$n" = 0 ] || warn "$n leftover vLLM / LMCache file(s) in /dev/shm (removed after the stop)"
    [ -r "$UPRESS" ] && ok "user@1000 memory.pressure readable (some/full avg10 $(upress) %; guardian ends the window at full avg10 >= $PRESSURE_ABORT twice)" || warn "$UPRESS not readable: no memory-pressure guard"
    # GPUs (read-only nvidia-smi queries)
    LIM0=$(limits)
    if [ "$(echo "$LIM0" | wc -w)" != 4 ]; then fail "power limits '$LIM0': not 4 numeric readings"
    elif [ "$(echo "$LIM0" | tr ' ' '\n' | grep . | sort -u | wc -l)" != 1 ]; then fail "power limits differ between the GPUs ($LIM0 W)"
    elif [ "$POWER_WANT" != any ] && [ "$(echo "$LIM0" | awk '{print $1}')" != "$POWER_WANT" ]; then fail "power limits $LIM0 W, not $POWER_WANT (night mode? POWER_WANT=any to override)"
    else ok "power.limit ${LIM0% } W on every GPU"; fi
    v=$(smi --query-gpu=compute_cap --format=csv,noheader 2>/dev/null | sort -u | tr '\n' ' ')
    echo "  info: compute capability $v; power $(pwr)"
    # production (strata.service) - read only, no request to 8090
    PRODSRC=$(readlink -f "$C/production.json"); PTARGET=$(readlink "$C/production.json")
    PEXE=$("$BPY" -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["exe"])' "$PRODSRC" 2>/dev/null)
    PSPLIT=$("$BPY" -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("layer_split") or "")' "$PRODSRC" 2>/dev/null)
    PRODCFG_SHA=$(sha256sum "$PRODSRC" 2>/dev/null | cut -c1-16); UNIT_FP=$(unit_fp)
    [ -x "$PEXE" ] && ok "production.json -> $PTARGET (sha256 $PRODCFG_SHA), exe $(basename "$PEXE"), split ${PSPLIT:-none}; strata.service env/drop-ins/ExecStart fp $UNIT_FP" || fail "production's exe '$PEXE' missing"
    systemctl --user is-active -q strata.service && ok "strata.service active (MainPID $(systemctl --user show -p MainPID --value strata.service))" || fail "strata.service is not active"
    ss -Hltn 'sport = :8090' 2>/dev/null | grep -q . && ok "production listens on 8090 (socket only, no request)" || warn "no listener on 8090"
    n=; for p in $(gpu_apps); do [ "$(readlink -f "/proc/$p/exe" 2>/dev/null)" = "$(readlink -f "$PEXE")" ] || n="$n $p($(readlink -f "/proc/$p/exe" 2>/dev/null || echo ?))"; done
    [ -z "$n" ] && ok "every GPU process is production's engine ($(gpu_apps | sort -u | tr '\n' ' '))" || fail "GPU process(es) that are not production's engine:$n"
    v=$(systemctl --user show strata.service -p ManagedOOMPreference --value); echo "  info: strata.service ManagedOOMPreference=$v (the vLLM / LMCache units: no MemoryHigh; ManagedOOMPreference=none there is only the default - the guardian watches user@1000 memory pressure)"
    # conflicts
    for v in "$TPORT" "$LMC_PORT" "$LMC_PROM"; do ss -Hltn "sport = :$v" 2>/dev/null | grep -q . && CONFLICT="${CONFLICT}port $v has a listener; "; done
    systemctl --user is-active -q strata-bench.scope && CONFLICT="${CONFLICT}strata-bench.scope is active; "
    local MYU u; MYU=$(sed -n 's#.*/##p' /proc/$$/cgroup | head -1)
    for u in $(systemctl --user list-units --state=active,activating --plain --no-legend 'strata-window*' '*-restore.timer' '*-restore.service' '*-guard.service' "$VUNIT-*" 'vllm-qwen4-*' 2>/dev/null | awk '{print $1}'); do
        [ "$u" = "$MYU" ] || [ "$u" = "${MYU%.service}.timer" ] || CONFLICT="${CONFLICT}$u is active; "; done
    local MYPG ANC p OTHER; MYPG=$(ps -o pgid= -p $$ | tr -d ' '); ANC=" $$ "; p=$$
    while p=$(ps -o ppid= -p "$p" 2>/dev/null | tr -d ' '); [ -n "$p" ] && [ "$p" -gt 1 ]; do ANC="$ANC$p "; done
    OTHER=$(ps -eo pid=,pgid=,args= | awk -v pg="$MYPG" -v anc="$ANC" '$2 != pg && index(anc, " " $1 " ") == 0 && $0 ~ /(window|deploy)-[A-Za-z0-9_-]+[.]sh/ {print $1}' | tr '\n' ' ')
    [ -n "$OTHER" ] && CONFLICT="${CONFLICT}another window / deploy script runs (PIDs $OTHER); "
    [ -z "$CONFLICT" ] && ok "no other window / bench / vLLM unit / 8091 5555 9095 listener / window or deploy script"
    # the plan's time
    PLAN_S=$(( 120 + RESERVE )); es=
    for a in $ARMS; do PLAN_S=$(( PLAN_S + $(arm_est_s "$a") )); es="$es $a ~$(( $(arm_est_s "$a") / 60 ))"; done
    [ "$PLAN_S" -le "$WINDOW_S" ] && ok "plan ~$(( PLAN_S / 60 )) min (arms:$es min, each incl. start(s) + benches + stop; + restore reserve $(( RESERVE / 60 )) min) fits WINDOW_S $(( WINDOW_S / 60 )) min" \
        || warn "plan ~$(( PLAN_S / 60 )) min > WINDOW_S $(( WINDOW_S / 60 )) min: the last arm(s) may be skipped (ARM_MIN_S $ARM_MIN_S)"
    for v in WINDOW_S RESERVE READY_S Q38_READY_S SRV_READY_S MAX_MODEL_LEN MAX_NUM_SEQS Q38_MAX_MODEL_LEN Q38_MAX_NUM_SEQS Q4_RAM_GIB OFFSSD_RAM_GIB LMC_L1_GIB Q38_RAM_GIB Q38_LMC_L1_GIB \
             DECODE_TOKENS DECODE_ROUNDS PREFILL_REPS CONV_N CONV_CTX CONV_OUT CONV_C CONV_COLD CONV_PROBE_N CONV_RESTART_N Q38_CONV_N LONG_N LONG_CTX START_AVAIL_GIB MIN_AVAIL_GIB \
             TIER_MIN_FREE_GIB DISK_MIN_GIB ARM_MIN_S CONV_REF_N STORM_BG PRESSURE_ABORT PROD_LOAD_S; do
        case ${!v} in ''|*[!0-9]*) fail "$v '${!v}' is not a whole number" ;; esac; done
    for v in "$CONV_STORM" "$Q38_CONV_STORM"; do case $v in ''|*[!0-9,]*) fail "CONV_STORM / Q38_CONV_STORM '$v' must be a comma list of whole numbers" ;; esac; done
    [ -s "$QWEN4_BASELINE/decode.json" ] && ok "Qwen4 no-connector baseline for summary.md: $QWEN4_BASELINE" || warn "no Qwen4 baseline at $QWEN4_BASELINE (summary shows no offload deltas)"
    for v in $Q38_FALLBACK_LENS; do case $v in ''|*[!0-9]*) fail "Q38_FALLBACK_LENS '$Q38_FALLBACK_LENS' must be whole numbers" ;; esac; done
    v=$(echo "$PREFILL_SIZES" | tr ',' '\n' | sort -n | tail -1); [ "$(( v + 64 ))" -le "$MAX_MODEL_LEN" ] || fail "PREFILL_SIZES max $v does not fit MAX_MODEL_LEN $MAX_MODEL_LEN"
    [ $(( CONV_CTX + CONV_OUT + 1024 )) -le "$MAX_MODEL_LEN" ] || fail "CONV_CTX $CONV_CTX + answers does not fit MAX_MODEL_LEN $MAX_MODEL_LEN"
    return 0; }

# ---- the restore (every exit path after the stop) --------------------------------------------------------------------------
gpus_free() { local end o; end=$(( $(date +%s) + $1 ))    # gpus_free <s>: 0 once nvidia-smi answers with no process
    while :; do o=$(gpu_apps) && [ -z "$o" ] && return 0; [ "$(date +%s)" -ge "$end" ] && return 1; sleep 2; done; }
# gpus_free_but_srv <s>: 0 once every GPU process (if any) is in the LMCache server unit
gpus_free_but_srv() { local end o p bad; end=$(( $(date +%s) + $1 ))
    while :; do if o=$(gpu_apps); then bad=; for p in $o; do srv_pid "$p" || bad=1; done; [ -z "$bad" ] && return 0; fi
        [ "$(date +%s)" -ge "$end" ] && return 1; sleep 2; done; }
stop_vllm() { local u; for u in $(systemctl --user list-units --all --plain --no-legend "$VUNIT-*.service" 2>/dev/null | awk '{print $1}'); do
        systemctl --user stop "$u" 2>/dev/null; systemctl --user reset-failed "$u" 2>/dev/null; done; }
start_prod() { log "starting production as it was (systemctl --user start strata.service; production.json -> $(readlink "$C/production.json"))"
    systemctl --user start strata.service; local t0; t0=$(date +%s)
    until prod_loaded; do
        systemctl --user is-active -q strata.service || { log "strata.service is not active during its start FAIL"; return 1; }
        [ $(( $(date +%s) - t0 )) -gt "$PROD_LOAD_S" ] && { log "production not loaded after $PROD_LOAD_S s FAIL"; return 1; }; sleep 5; done
    log "production loaded after $(( $(date +%s) - t0 )) s"; }
disarm_backstops() { systemctl --user stop "$RUNIT.timer" 2>/dev/null; systemctl --user reset-failed "$RUNIT.timer" "$RUNIT.service" 2>/dev/null
    systemctl --user stop "$GUNIT.service" 2>/dev/null; systemctl --user reset-failed "$GUNIT.service" 2>/dev/null; }
back() { [ "$BACK_DONE" = 1 ] && return 0; BACK_DONE=1; trap '' INT TERM HUP
    [ -n "$GD" ] && { pkill -P "$GD" 2>/dev/null; kill "$GD" 2>/dev/null; }
    if [ -n "$STEP_PID" ] && kill -0 "$STEP_PID" 2>/dev/null; then
        kill -INT -- -"$STEP_PID" 2>/dev/null || kill -INT "$STEP_PID" 2>/dev/null
        for _ in $(seq 15); do kill -0 "$STEP_PID" 2>/dev/null || break; sleep 1; done
        kill -KILL -- -"$STEP_PID" 2>/dev/null; fi
    [ "$STOPPED" = 1 ] || return 0
    log "restore: stopping the vLLM test unit(s) and the LMCache server"; stop_vllm
    if ! gpus_free 120; then log "restore: GPUs still busy ($(gpu_apps | tr '\n' ' ')): SIGKILL to $VUNIT-* units"
        systemctl --user kill -s KILL "$VUNIT-*.service" 2>/dev/null; gpus_free 60 || log "restore: GPUs still busy - starting production anyway WARN"; fi
    # cleanup BEFORE production starts (so it can neither be skipped by a cut-off back() nor run beside Strata's boot):
    # /dev/shm RAM-tier leftovers, then the tier directories (allow-listed fixed paths; KEEP_TIER=1 keeps and lists them)
    shm_clean; local t sz
    if [ "$KEEP_TIER" != 1 ]; then
        for t in $TIER_ALLOW; do [ -e "$t" ] || continue; tier_ok "$t" || continue
            timeout -k 5 300 rm -rf -- "$t" && log "restore: tier dir $t removed (KEEP_TIER=0)" || log "restore: tier dir $t not (fully) removed within 300 s WARN"; done
    else
        for t in $TIER_ALLOW; do [ -e "$t" ] || continue; sz=$(timeout -k 2 60 du -sh "$t" 2>/dev/null | cut -f1)
            log "restore: KEEP_TIER=1 - $t kept (${sz:-?}): delete it by hand (rm -rf $t)"; echo "$t ${sz:-?}" >> "$OUT/tier-left.txt"; done
    fi
    SHM_END=$(shmused)
    log "restore: before the production start: MemAvailable $(memav) GiB, /dev/shm $SHM_END MiB used (window start $SHM0 MiB), user@1000 memory pressure some/full avg10 $(upress) %, disk free $(diskfree) GiB"
    if start_prod || { log "production start failed: one more try (restart)"; systemctl --user restart strata.service; start_prod; }; then
        disarm_backstops; log "$RUNIT.timer and $GUNIT.service removed"
    else log "PRODUCTION DID NOT COME BACK - check strata.service now ($RUNIT.timer / $GUNIT.service left armed)"; fi
    local P PE PC NOWCFG NOWFP NOWT ok=0 h; P=$(systemctl --user show -p MainPID --value strata.service)
    PE=$(for c in $(pgrep -P "$P" 2>/dev/null); do readlink "/proc/$c/exe"; done | tr '\n' ' ')
    PC=$(for c in $(pgrep -P "$P" 2>/dev/null); do tr '\0' ' ' < "/proc/$c/cmdline"; echo; done | grep -o -- "--layer-split[ =][0-9,]*" | head -1)
    NOWCFG=$(sha256sum "$(readlink -f "$C/production.json")" | cut -c1-16); NOWT=$(readlink "$C/production.json"); NOWFP=$(unit_fp)
    h=$(curl -s -m 5 "$URL/health" | cut -c1-160)
    prod_ok && [ "$NOWCFG" = "$PRODCFG_SHA" ] && [ "$NOWT" = "$PTARGET" ] && [ "$NOWFP" = "$UNIT_FP" ] && echo "$PE" | grep -q "$(basename "$PEXE")" \
        && { [ -z "$PSPLIT" ] || echo "$PC" | grep -q -- "$PSPLIT"; } && ok=1
    # /dev/shm left above its window-start use (+1 GiB) = RAM the restored production does not get back: restore FAIL
    local shmok=PASS; [ "${SHM_END:-0}" -le $(( ${SHM0:-0} + 1024 )) ] || { shmok=FAIL; ok=0; }
    PROD_HEALTH=$([ $ok = 1 ] && echo PASS || echo FAIL)
    local line="health $h; production.json -> $NOWT sha256 $NOWCFG (start $PTARGET $PRODCFG_SHA); unit env/drop-ins/ExecStart $NOWFP (start $UNIT_FP); engine ${PE:-?} ${PC:-no --layer-split}; /dev/shm $SHM_END MiB before the start (window start $SHM0 MiB): $shmok: $PROD_HEALTH"
    log "    [prod] ==> $line"
    "$BPY" -I -c 'import json,sys; json.dump({"ok": sys.argv[1] == "PASS", "line": sys.argv[2], "outage_min": int(sys.argv[3]), "shm_ok": sys.argv[5] == "PASS"}, open(sys.argv[4], "w"), indent=1)' \
        "$PROD_HEALTH" "$line" $(( ($(date +%s) - T0) / 60 )) "$OUT/restore.json" "$shmok"
    log "power after the window: $(pwr)"
    log "window done after $(( ($(date +%s) - T0) / 60 )) min of production outage"; }
final() {
    rm -rf -- "$CHK"
    if [ "$STOPPED" != 1 ]; then
        [ "$ARMED" = 1 ] && { disarm_backstops; echo "$RUNIT.timer / $GUNIT.service disarmed (production was not stopped)"; }
        [ "$MODE" != run ] && rm -rf -- "$OUT"
        return 0; fi
    back      # removes /dev/shm leftovers + tier dirs before production starts
    "$BPY" -I -B "$KVB" summary --dir "$OUT" --baseline "$QWEN4_BASELINE" > /dev/null 2>&1 || log "summary failed"
    log "summary: $OUT/summary.md (production health after the restore: $PROD_HEALTH)"; }
on_sig() { log "window aborted: ${1:-signal}$([ -s "$OUT/abort.reason" ] && echo " ($(cat "$OUT/abort.reason"))")"; exit 130; }
trap final EXIT

# step <name> <arm> <cap s> <cmd...>: runs in its own process group under timeout (cap cut to the abort point), output
# -> <arm>/<name>.txt, its '==>' lines into window.log.  (No job control is needed for the group: GNU timeout calls
# setpgid(0, 0) itself unless --foreground, so $! = the group id and back()'s kill -- -PID reaches the bench; tested.)
step() { local name=$1 a=$2 cap=$3 rc left; shift 3; left=$(( ABORT_TS - $(date +%s) ))
    if [ "$left" -lt 30 ]; then log "  [$a] $name: SKIP (abort point in $left s)"; return 1; fi
    [ "$cap" -gt "$left" ] && cap=$left
    log "  [$a] $name: start (cap $cap s); power.limit $(limits)W"
    timeout -s INT -k 30 "$cap" "$@" > "$OUT/$a/$name.txt" 2>&1 < /dev/null &
    STEP_PID=$!; wait "$STEP_PID"; rc=$?; STEP_PID=
    [ $rc = 124 ] && log "  [$a] $name: TIMEOUT after $cap s FAIL"
    grep -a '^==>' "$OUT/$a/$name.txt" | cut -c1-400 | sed "s/^/    [$a $name] /" | tee -a "$OUT/window.log" > /dev/null
    log "  [$a] $name: exit $rc"; return $rc; }
arm_json() { "$BPY" -I - "$OUT/$1/arm.json" "$@" <<'PY'
import json, sys
p, kv = sys.argv[1], sys.argv[3:]
try:
    d = json.load(open(p))
except (OSError, ValueError):
    d = {"arm": sys.argv[2]}
for x in kv:
    k, v = x.split("=", 1)
    try:
        v = json.loads(v)
    except ValueError:
        pass
    if k in ("restarts", "starts"):
        d.setdefault(k, []).append(v)
    else:
        d[k] = v
json.dump(d, open(p, "w"), indent=1)
PY
}
# last_attempt <log>: the log lines after the last '=====' start marker
last_attempt() { awk '/^===== /{buf=""} {buf = buf $0 "\n"} END {printf "%s", buf}' "$1" 2>/dev/null; }
# footprint <arm> <phase>: tier bytes on disk, MemAvailable, unit memory -> <arm>/footprint.csv
footprint() { local a=$1 d=$OUT/$1 tb=0 vm sm
    [ -n "$A_TIER" ] && [ -d "$A_TIER" ] && tb=$(timeout -k 2 60 du -sb "$A_TIER" 2>/dev/null | cut -f1)
    vm=$(systemctl --user show "$VUNIT-$a.service" -p MemoryCurrent --value 2>/dev/null); case $vm in ''|*[!0-9]*) vm=0 ;; esac
    sm=$(systemctl --user show "$SRVU.service" -p MemoryCurrent --value 2>/dev/null); case $sm in ''|*[!0-9]*) sm=0 ;; esac
    [ -s "$d/footprint.csv" ] || echo "time,phase,tier_bytes,memavail_gib,vllm_unit_gib,lmcache_unit_gib,disk_free_gib,shm_used_mib,user_pressure_some_full_avg10" > "$d/footprint.csv"
    echo "$(date +%T),$2,${tb:-0},$(memav),$(( vm / 1073741824 )),$(( sm / 1073741824 )),$(diskfree),$(shmused),$(upress)" >> "$d/footprint.csv"
    log "  [$a] footprint $2: tier $(( ${tb:-0} / 1048576 )) MiB on disk, MemAvailable $(memav) GiB, vLLM unit $(( vm / 1073741824 )) GiB, LMCache unit $(( sm / 1073741824 )) GiB, disk free $(diskfree) GiB, /dev/shm $(shmused) MiB, user@1000 pressure some/full avg10 $(upress) %"; }
# srv_up <arm>: the LMCache MP server unit; 0 once it listens on LMC_PORT
srv_up() { local a=$1 d=$OUT/$1 t0
    srv_cmd "$a" "$d" || return 1
    systemctl --user reset-failed "$SRVU.service" 2>/dev/null
    echo "===== $(date '+%F %T') start" >> "$d/lmcache-server.log"
    printf '%q ' "${SCMD[@]}" >> "$d/cmd.txt"; echo >> "$d/cmd.txt"
    log "  [$a] LMCache server start: $(printf '%q ' "${SRV_ARGS[@]}" | cut -c1-400)"
    "${SCMD[@]}" || { FAIL_WHY="systemd-run (LMCache server) failed"; return 1; }
    t0=$(date +%s)
    until ss -Hltn "sport = :$LMC_PORT" 2>/dev/null | grep -q .; do
        systemctl --user is-active -q "$SRVU.service" || { FAIL_WHY="LMCache server unit ended after $(( $(date +%s) - t0 )) s"; return 1; }
        [ $(( $(date +%s) - t0 )) -gt "$SRV_READY_S" ] && { FAIL_WHY="LMCache server not listening after $SRV_READY_S s"; return 1; }
        [ "$(date +%s)" -ge "$ABORT_TS" ] && { FAIL_WHY="abort point reached while the LMCache server started"; return 1; }
        sleep 3; done
    log "  [$a] LMCache server listens on $LMC_PORT after $(( $(date +%s) - t0 )) s; MemAvailable $(memav) GiB; VRAM $(vram)"
    # its prometheus port must be loopback-only (lmc_server_local.py); wait up to 60 s for it to appear
    local b=; for _ in $(seq 20); do b=$(ss -Hltn "sport = :$LMC_PROM" 2>/dev/null | awk '{print $4}' | tr '\n' ' '); [ -n "$b" ] && break; sleep 3; done
    case "$b" in 127.0.0.1:"$LMC_PROM"" ") log "  [$a] LMCache metrics bound to $b(loopback only)" ;;
        "") FAIL_WHY="LMCache metrics port $LMC_PROM not listening"; return 1 ;;
        *) FAIL_WHY="LMCache metrics port bound to '$b' (not 127.0.0.1 only)"; return 1 ;; esac
    srv_vram "$a"; return 0; }
# srv_vram <arm>: the LMCache server's per-GPU VRAM (it opens CUDA on every GPU) -> log + smi-srv.csv; UTIL_OVR = the
# arm's --gpu-memory-utilization minus the server's largest share (+0.4 GiB), so vLLM's free-memory check still passes
srv_vram() { local a=$1 mx=0 tot u p m
    smi --query-compute-apps=pid,gpu_uuid,used_memory --format=csv,noheader,nounits > "$OUT/$a/smi-srv-$(date +%H%M%S).csv" 2>/dev/null
    while IFS=', ' read -r p _ m; do [ -n "$p" ] && srv_pid "$p" && [ "${m:-0}" -gt "$mx" ] 2>/dev/null && mx=$m; done < <(smi --query-compute-apps=pid,gpu_uuid,used_memory --format=csv,noheader,nounits 2>/dev/null | tr -d ' ' | tr ',' ' ')
    tot=$(smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null | sort -n | head -1); tot=${tot:-24576}
    u=$(awk -v t="$tot" -v m="$mx" -v w="$A_UTIL" 'BEGIN {x = (t - m - 410) / t; if (x > w) x = w; printf "%.3f", x}')
    UTIL_OVR=$u
    log "  [$a] LMCache server VRAM: max $mx MiB per GPU (of $tot) -> vLLM --gpu-memory-utilization $u (arm default $A_UTIL)"
    arm_json "$a" "srv_vram_mib=$mx" "util_used=$u"; }
# vllm_up <arm> <eager> <len>: 0 ready, 1 failed (FAIL_WHY)
vllm_up() { local a=$1 e=$2 d=$OUT/$1 u=$VUNIT-$1 t0 last=0 now o p x
    unit_cmd "$a" "$e" "$3" "$d" || { FAIL_WHY="unknown arm"; return 1; }
    # pre-launch gate: production must still be down and the GPUs empty (but for our own LMCache server), else the
    # window ends (restore) - never run vLLM beside a Strata engine someone else started
    prod_up && { echo "strata.service became $(prod_state) during the window (before the $a start)" > "$OUT/abort.reason"; on_sig "$(cat "$OUT/abort.reason")"; }
    if ! gpus_free_but_srv 60; then o=$(gpu_apps) || o="nvidia-smi did not answer"; p=
        for x in $o; do own_pid "$x" || p="$p $x($(readlink -f "/proc/$x/exe" 2>/dev/null || echo ?))"; done
        echo "GPUs not free before the $a start: ${p:+foreign$p; }${o//$'\n'/ }" > "$OUT/abort.reason"; on_sig "$(cat "$OUT/abort.reason")"; fi
    systemctl --user reset-failed "$u.service" 2>/dev/null
    echo "===== $(date '+%F %T') start eager=$e max-model-len=$3" >> "$d/vllm.log"
    printf '%q ' "${UNIT_CMD[@]}" >> "$d/cmd.txt"; echo >> "$d/cmd.txt"
    log "  [$a] vLLM start (eager=$e, max-model-len $3): $(printf '%q ' "${VARGS[@]}" | cut -c1-900)"
    "${UNIT_CMD[@]}" || { FAIL_WHY="systemd-run failed"; return 1; }
    t0=$(date +%s)
    until curl -s -m 5 "$TURL/v1/models" 2>/dev/null | grep -q "\"$A_SERVED\""; do
        now=$(date +%s)
        systemctl --user is-active -q "$u.service" || { FAIL_WHY="unit ended after $(( now - t0 )) s (result $(systemctl --user show -p Result --value "$u.service"))"; return 1; }
        [ $(( now - t0 )) -gt "$A_READY" ] && { FAIL_WHY="not ready after $A_READY s"; return 1; }
        [ "$now" -ge "$ABORT_TS" ] && { FAIL_WHY="abort point reached while loading"; return 1; }
        [ "$A_SRV" = 1 ] && ! systemctl --user is-active -q "$SRVU.service" && { FAIL_WHY="LMCache server unit ended while vLLM loaded"; return 1; }
        if [ $(( now - last )) -ge 60 ]; then last=$now
            log "  [$a] loading $(( now - t0 )) s: VRAM $(vram)MemAvailable $(memav) GiB; $(grep -av '^=====' "$d/vllm.log" | tail -1 | cut -c1-160)"; fi
        sleep 5; done
    READY_AFTER=$(( $(date +%s) - t0 ))
    arm_json "$a" "starts={\"at\":\"$(date +%T)\",\"ready_s\":$READY_AFTER,\"eager\":$e,\"len\":$3}"; return 0; }
vllm_stop() { local u=$VUNIT-$1; systemctl --user stop "$u.service" 2>/dev/null; systemctl --user reset-failed "$u.service" 2>/dev/null; }
srv_stop() { systemctl --user stop "$SRVU.service" 2>/dev/null; systemctl --user reset-failed "$SRVU.service" 2>/dev/null; }
vllm_down() { local a=$1
    vllm_stop "$a"; srv_stop
    gpus_free 120 || { log "  [$a] GPUs busy after the stop ($(gpu_apps | tr '\n' ' ')): SIGKILL"; systemctl --user kill -s KILL "$VUNIT-$a.service" "$SRVU.service" 2>/dev/null; gpus_free 60; }
    systemctl --user is-active -q "$VUNIT-$a.service" "$SRVU.service" || shm_clean; }
# arm_start <arm>: LMCache server (if any) + vLLM with the eager / max-model-len fallbacks; sets A_E A_LEN_USED
arm_start() { local a=$1 d=$OUT/$1 lens len tail
    A_E=0; lens="$A_LEN $A_FALLBACK"
    for len in $lens; do
        [ "$A_SRV" = 1 ] && { srv_up "$a" || { log "arm $a: $FAIL_WHY FAIL"; tail -5 "$d/lmcache-server.log" 2>/dev/null | cut -c1-300 | sed "s/^/    [$a lmcache] /" | tee -a "$OUT/window.log" > /dev/null; return 1; }; }
        if vllm_up "$a" "$A_E" "$len"; then A_LEN_USED=$len; return 0; fi
        log "arm $a: vLLM not ready (max-model-len $len, eager $A_E): $FAIL_WHY FAIL"; tail=$(last_attempt "$d/vllm.log")
        arm_json "$a" "starts={\"at\":\"$(date +%T)\",\"ready_s\":null,\"eager\":$A_E,\"len\":$len,\"fail\":$("$BPY" -I -c 'import json,sys; print(json.dumps(sys.argv[1]))' "$FAIL_WHY")}"
        vllm_down "$a"
        [ $(( ABORT_TS - $(date +%s) )) -ge "$ARM_MIN_S" ] || return 1
        if [ "$EAGER_FALLBACK" = 1 ] && [ "$A_E" = 0 ] && echo "$tail" | grep -aqE 'CUDA out of memory|OutOfMemoryError'; then
            A_E=1; log "arm $a: out-of-memory in vllm.log -> one retry with --enforce-eager"
            [ "$A_SRV" = 1 ] && { srv_up "$a" || return 1; }
            if vllm_up "$a" 1 "$len"; then A_LEN_USED=$len; return 0; fi
            log "arm $a: --enforce-eager start failed too: $FAIL_WHY FAIL"; tail=$(last_attempt "$d/vllm.log"); vllm_down "$a"
            [ $(( ABORT_TS - $(date +%s) )) -ge "$ARM_MIN_S" ] || return 1
        fi
        echo "$tail" | grep -aqiE 'KV cache is needed|larger than the maximum number of tokens|max_model_len.*(too large|exceeds|greater)|estimated maximum model length' || return 1
        log "arm $a: the KV cache does not hold max-model-len $len -> next of '$A_FALLBACK'"
    done; return 1; }
# arm_restart <arm> vllm|both: stop vLLM (and the LMCache server for 'both'), start again; tier dirs are kept
arm_restart() { local a=$1 k=$2 t0; t0=$(date +%s)
    log "arm $a: restart ($k): stopping vLLM$([ "$k" = both ] && echo " + the LMCache server"); tier dir kept"
    vllm_stop "$a"
    if [ "$k" = both ]; then srv_stop; gpus_free 120 || return 1; [ "$A_SRV" = 1 ] && { srv_up "$a" || return 1; }
    else gpus_free_but_srv 120 || return 1; [ "$A_SRV" = 1 ] && srv_vram "$a"; fi   # server VRAM back to idle after vLLM left?
    footprint "$a" "restart-$k-down"
    vllm_up "$a" "$A_E" "$A_LEN_USED" || { log "arm $a: restart ($k): $FAIL_WHY FAIL"; return 1; }
    log "arm $a: restart ($k): ready again after $READY_AFTER s (stop -> ready $(( $(date +%s) - t0 )) s)"
    arm_json "$a" "restarts={\"kind\":\"$k\",\"ready_s\":$READY_AFTER,\"stop_to_ready_s\":$(( $(date +%s) - t0 ))}"; return 0; }
run_arm() { local a=$1 d=$OUT/$1 left dl lmc=() sizes longctx k cn storm
    left=$(( ABORT_TS - $(date +%s) ))
    if [ "$left" -lt "$ARM_MIN_S" ]; then log "arm $a: SKIP (${left} s to the abort point < ARM_MIN_S $ARM_MIN_S)"; return 1; fi
    arm_def "$a" || { log "arm $a: unknown"; return 1; }
    mkdir -p "$d"; DONE_ARMS="$DONE_ARMS $a"
    local l; l=$(limits); log "arm $a: start; power.limit $l W (start $LIM0 W); power $(pwr)"
    smi_csv > "$d/smi-start.csv"; arm_json "$a" "arm=\"$a\"" "power=\"$l\"" "model=\"$A_MODEL\"" "tier_dir=\"$A_TIER\"" "need_gib=$A_NEED"
    [ -n "$l" ] && [ "$l" != "$LIM0" ] && { log "arm $a: POWER LIMIT CHANGED ($l W, start $LIM0 W): not measuring"; return 1; }
    [ "$(memav)" -ge "$A_NEED" ] || { log "arm $a: MemAvailable $(memav) GiB < the arm's need $A_NEED GiB: SKIP"; arm_json "$a" "fail=\"MemAvailable $(memav) < $A_NEED\""; return 1; }
    [ "$(diskfree)" -ge "$TIER_MIN_FREE_GIB" ] || { log "arm $a: tier disk $(diskfree) GiB free < TIER_MIN_FREE_GIB: SKIP"; return 1; }
    shm_clean; [ "$(shmfree)" -ge $(( A_SHM + 8 )) ] || { log "arm $a: /dev/shm $(shmfree) GiB free < RAM tier $A_SHM + 8 GiB: SKIP"; arm_json "$a" "fail=\"/dev/shm $(shmfree) GiB\""; return 1; }
    UTIL_OVR=
    if [ -n "$A_TIER" ]; then tier_reset "$A_TIER" || { arm_json "$a" "fail=\"tier dir\""; return 1; }; log "arm $a: tier dir $A_TIER emptied"; fi
    if ! arm_start "$a"; then arm_json "$a" "fail=\"$FAIL_WHY\""; vllm_down "$a"; return 1; fi
    log "arm $a: ready after $READY_AFTER s (eager=$A_E, max-model-len $A_LEN_USED); VRAM $(vram)MemAvailable $(memav) GiB"
    last_attempt "$d/vllm.log" | grep -aE 'KV cache size:|Maximum concurrency|Available KV cache memory|Model loading took|init engine \(profile|[Gg]raph capturing finished|out of memory|Offloading|offload|LMCache|ERROR' \
        | cut -c1-300 | tail -24 | sed "s/^/    [$a vllm.log] /" | tee -a "$OUT/window.log" > /dev/null
    # measured RAM-tier size (replaces the estimate: canonical_kv_replicas / replicated layout may store each KV head once)
    local offl; offl=$(last_attempt "$d/vllm.log" | grep -aiE 'mmap file .*GB|Created mmap|cpu offload|kv_offload|num_chunks|chunks fit|canonical|replicated' | cut -c1-240 | tail -8)
    [ -n "$offl" ] && { echo "$offl" | sed "s/^/    [$a offload] /" | tee -a "$OUT/window.log" > /dev/null
        arm_json "$a" "offload_log=$("$BPY" -I -c 'import json,sys; print(json.dumps(sys.argv[1]))' "$offl")"; }
    arm_json "$a" "shm_used_mib_ready=$(shmused)"
    smi_csv > "$d/smi-ready.csv"
    arm_json "$a" "ready_s=$READY_AFTER" "eager=$([ "$A_E" = 1 ] && echo true || echo false)" "max_model_len=$A_LEN_USED" "smi_ready=\"$(vram)\"" \
        "cmd=$("$BPY" -I -c 'import json,sys; print(json.dumps(sys.argv[1]))' "$(printf '%q ' "${VARGS[@]}")")"
    footprint "$a" ready
    dl=$(( ABORT_TS - 10 ))
    [ "$A_SRV" = 1 ] && lmc=(--lmc-metrics "$LMC_URL")
    sizes=$(echo "$A_PREFILL" | tr ',' '\n' | awk -v m="$A_LEN_USED" '$1 + 64 <= m' | paste -sd, -)
    longctx=$LONG_CTX; [ $(( longctx + CONV_OUT + 2048 )) -gt "$A_LEN_USED" ] && longctx=$(( A_LEN_USED - CONV_OUT - 2048 ))
    storm=$CONV_STORM; [ "$A_FAM" = fn ] && storm=$Q38_CONV_STORM
    step smoke "$a" 600 "$BPY" -I -B "$BENCH" smoke --url "$TURL" --model "$A_SERVED" --deadline "$dl" --out "$d/smoke.json"
    step decode "$a" "$DECODE_STEP_S" "$BPY" -I -B "$BENCH" decode --url "$TURL" --model "$A_SERVED" --deadline "$dl" --levels "$DECODE_LEVELS" \
        --max-tokens "$DECODE_TOKENS" --rounds "$DECODE_ROUNDS" --out "$d/decode.json"
    step prefill "$a" 1200 "$BPY" -I -B "$BENCH" prefill --url "$TURL" --model "$A_SERVED" --deadline "$dl" --sizes "$sizes" \
        --reps "$PREFILL_REPS" --out "$d/prefill.json"
    footprint "$a" after-bench
    # the conversation cache: fill > GPU KV, returning users oldest first, hot set, byte-identical probes
    step conv-fill "$a" 2400 "$BPY" -I -B "$KVB" conv fill --url "$TURL" --model "$A_SERVED" --deadline "$dl" "${lmc[@]}" \
        --state "$d/conv-state.json" --tag main --n "$A_CONV_N" --ctx "$CONV_CTX" --out-tokens "$CONV_OUT" --concurrency "$CONV_C" \
        --cold-control "$CONV_COLD" --out "$d/conv-fill.json"
    footprint "$a" conv-fill
    if [ -s "$d/conv-state.json" ]; then
        step conv-lru "$a" 1500 "$BPY" -I -B "$KVB" conv revisit --url "$TURL" --model "$A_SERVED" --deadline "$dl" "${lmc[@]}" \
            --state "$d/conv-state.json" --phase lru --order lru --mode turn --out "$d/conv-lru.json"
        step conv-hot "$a" 600 "$BPY" -I -B "$KVB" conv revisit --url "$TURL" --model "$A_SERVED" --deadline "$dl" "${lmc[@]}" \
            --state "$d/conv-state.json" --phase hot --order recent:4 --mode turn --out "$d/conv-hot.json"
        step conv-probehot "$a" 600 "$BPY" -I -B "$KVB" conv revisit --url "$TURL" --model "$A_SERVED" --deadline "$dl" "${lmc[@]}" \
            --state "$d/conv-state.json" --phase probehot --order recent:4 --mode probe --ref-n 4 --out "$d/conv-probehot.json"
        step conv-probe "$a" 1800 "$BPY" -I -B "$KVB" conv revisit --url "$TURL" --model "$A_SERVED" --deadline "$dl" "${lmc[@]}" \
            --state "$d/conv-state.json" --phase probe --order lru --mode probe --limit "$CONV_PROBE_N" --ref-n "$CONV_REF_N" --out "$d/conv-probe.json"
        footprint "$a" conv-probe
        # several users return AT ONCE while others decode (RAM/SSD promotions vs running decodes; Strata's switch stall)
        step conv-storm "$a" 1200 "$BPY" -I -B "$KVB" conv storm --url "$TURL" --model "$A_SERVED" --deadline "$dl" "${lmc[@]}" \
            --state "$d/conv-state.json" --phase storm --levels "$storm" --bg "$STORM_BG" --out "$d/conv-storm.json"
        footprint "$a" conv-storm
    fi
    if [ "$A_LONG" = 1 ] && [ "$LONG_N" -gt 0 ]; then
        step conv-longfill "$a" 1800 "$BPY" -I -B "$KVB" conv fill --url "$TURL" --model "$A_SERVED" --deadline "$dl" "${lmc[@]}" \
            --state "$d/conv-state-long.json" --tag long --n 0 --ctx "$longctx" --out-tokens "$CONV_OUT" --concurrency 1 \
            --cold-control "$LONG_N" --out "$d/conv-longfill.json"
        [ -s "$d/conv-state-long.json" ] && step conv-longprobe "$a" 1200 "$BPY" -I -B "$KVB" conv revisit --url "$TURL" --model "$A_SERVED" \
            --deadline "$dl" "${lmc[@]}" --state "$d/conv-state-long.json" --phase longprobe --order lru --mode probe --ref-n 1 --out "$d/conv-longprobe.json"
        # the long users all come back at once (> the GPU KV pool together), with background decodes
        [ -s "$d/conv-state-long.json" ] && step conv-longstorm "$a" 1500 "$BPY" -I -B "$KVB" conv storm --url "$TURL" --model "$A_SERVED" \
            --deadline "$dl" "${lmc[@]}" --state "$d/conv-state-long.json" --phase longstorm --levels "$LONG_N" --bg 4 --out "$d/conv-longstorm.json"
        footprint "$a" conv-long
    fi
    step metrics "$a" 60 "$BPY" -I -B "$BENCH" metrics --url "$TURL" --out "$d/metrics.txt"
    [ "$A_SRV" = 1 ] && curl -s -m 10 "$LMC_URL" > "$d/lmc-metrics.txt" 2>/dev/null
    # restarts: what survives a vLLM restart (native fs tier / LMCache server L1) and a restart of both (LMCache L2)
    for k in $A_RESTARTS; do
        [ -s "$d/conv-state.json" ] || break
        [ $(( ABORT_TS - $(date +%s) )) -ge 900 ] || { log "arm $a: restart ($k): SKIP (less than 15 min to the abort point)"; break; }
        arm_restart "$a" "$k" || { arm_json "$a" "restart_fail=\"$k: $FAIL_WHY\""; break; }
        cn=$CONV_RESTART_N
        step "conv-after-$k" "$a" 1500 "$BPY" -I -B "$KVB" conv revisit --url "$TURL" --model "$A_SERVED" --deadline "$dl" "${lmc[@]}" \
            --state "$d/conv-state.json" --phase "after-$k" --order lru --mode probe --limit "$cn" --out "$d/conv-after-$k.json"
        [ "$A_LONG" = 1 ] && [ -s "$d/conv-state-long.json" ] && step "conv-longafter-$k" "$a" 1200 "$BPY" -I -B "$KVB" conv revisit --url "$TURL" \
            --model "$A_SERVED" --deadline "$dl" "${lmc[@]}" --state "$d/conv-state-long.json" --phase "longafter-$k" --order lru --mode probe \
            --out "$d/conv-longafter-$k.json"
        footprint "$a" "after-$k"
    done
    step metrics-end "$a" 60 "$BPY" -I -B "$BENCH" metrics --url "$TURL" --out "$d/metrics-end.txt"
    [ "$A_SRV" = 1 ] && curl -s -m 10 "$LMC_URL" > "$d/lmc-metrics-end.txt" 2>/dev/null
    smi_csv > "$d/smi-end.csv"; arm_json "$a" "smi_end=\"$(vram)\"" "power_end=\"$(limits)\"" "footprint=\"$(tail -1 "$d/footprint.csv" 2>/dev/null)\""
    log "arm $a: done; power $(pwr)"
    vllm_down "$a"
    if [ -n "$A_TIER" ] && [ "$KEEP_TIER" != 1 ]; then tier_drop "$A_TIER" && log "arm $a: tier dir $A_TIER removed (KEEP_TIER=0)"; fi
    return 0; }

# ==== modes ==================================================================================================================
if [ "$MODE" = disarm ]; then
    if systemctl --user is-active -q "$WUNIT.service"; then echo "$WUNIT.service is RUNNING: end it with  systemctl --user stop $WUNIT.service  (that restores production)"; exit 1; fi
    systemctl --user stop "$WUNIT.timer" 2>/dev/null; systemctl --user reset-failed "$WUNIT.timer" "$WUNIT.service" 2>/dev/null
    systemctl --user list-timers --all --no-pager 2>/dev/null | grep -q "$WUNIT" && { echo "$WUNIT.timer still listed"; exit 1; }
    echo "$WUNIT.timer removed (or was not armed)"; exit 0
fi

checks
START_TS=$(date +%s)
if [ "$MODE" = arm ]; then
    case $ARM_AT in [0-9][0-9]:[0-9][0-9]|[0-9]:[0-9][0-9]) START_TS=$(ts_at "$(date +%F)" "$ARM_AT") ;; *) START_TS=$(date -d "$ARM_AT" +%s 2>/dev/null) ;; esac
    [ -n "$START_TS" ] || { echo "--arm $ARM_AT does not parse"; exit 2; }
    [ "$START_TS" -gt $(( $(date +%s) + 60 )) ] || { echo "--arm $ARM_AT ($(date -d "@$START_TS" '+%F %H:%M')) is not at least 1 min in the future"; exit 2; }
fi
time_gate "$START_TS" && ok "time: $TG_WHY" || fail "time: $TG_WHY"
[ "$MODE" != run ] || [ -z "${WINDOW_ARMED_AT:-}" ] || [ $(( $(date +%s) - WINDOW_ARMED_AT )) -le 600 ] || fail "armed for $(date -d "@$WINDOW_ARMED_AT" '+%F %T'), started $(( ($(date +%s) - WINDOW_ARMED_AT) / 60 )) min late (stale timer)"
[ -n "$WARNS" ] && printf 'warnings:\n%s' "$WARNS"
[ -n "$CONFLICT" ] && echo "conflicts: $CONFLICT"

if [ "$MODE" = dry ] || [ "$MODE" = arm ]; then
    echo "rendered (nothing of this runs in --dry):"
    for a in $ARMS; do arm_def "$a" || continue
        [ "$A_SRV" = 1 ] && srv_cmd "$a" "\$OUT/$a" && echo "  LMCache server for $a:  $(printf '%q ' "${SCMD[@]}")"
        unit_cmd "$a" 0 "$A_LEN" "\$OUT/$a" && echo "  vLLM $a:  $(printf '%q ' "${UNIT_CMD[@]}")"
        echo "    $a: need ~$A_NEED GiB MemAvailable, tier dir ${A_TIER:-none}, restarts: ${A_RESTARTS:-none}$([ -n "$A_FALLBACK" ] && echo ", max-model-len fallbacks $A_FALLBACK")"; done
    echo "  fallback on a CUDA out-of-memory start: the same + --enforce-eager (EAGER_FALLBACK=$EAGER_FALLBACK)"
    restore_cmd $(( START_TS + WINDOW_S + RESTORE_SLACK )); echo "  restore timer: $(printf '%q ' "${RCMD[@]}")"
    guard_cmd '<window PID>'; echo "  guard:         $(printf '%q ' "${GCMD[@]}")"
    arm_timer_cmd "$START_TS"; echo "  --arm for this start time would run: $(printf '%q ' "${ACMD[@]}")"
    echo "  benches per arm: vllm_bench.py smoke | decode --levels $DECODE_LEVELS --max-tokens $DECODE_TOKENS --rounds $DECODE_ROUNDS | prefill --sizes $PREFILL_SIZES (q38fn: $Q38_PREFILL_SIZES)"
    echo "                   vllm_kvbench.py conv fill --n $CONV_N (q38fn: $Q38_CONV_N) --ctx $CONV_CTX --out-tokens $CONV_OUT --concurrency $CONV_C --cold-control $CONV_COLD"
    echo "                   | revisit lru (turn) | hot recent:4 (turn) | probe recent:4 + lru (cold cache_salt refs for $CONV_REF_N) | storm $CONV_STORM (q38fn: $Q38_CONV_STORM) users at once + $STORM_BG bg streams"
    echo "                   | [q38fn: long fill ${LONG_N} x ${LONG_CTX} + probe + longstorm ${LONG_N} at once] | restarts -> after-<kind> probes"
    ABORT_TS=$(( START_TS + WINDOW_S - RESERVE )); x=$(ts_at "$(date -d "@$START_TS" +%F)" "$LATEST_END"); [ -n "$x" ] && [ "$x" -lt "$ABORT_TS" ] && ABORT_TS=$x
    echo "  timeline for a start at $(date -d "@$START_TS" '+%F %H:%M'): benchmarks abort at $(date -d "@$ABORT_TS" +%H:%M), outage cap $(date -d "@$(( START_TS + WINDOW_S ))" +%H:%M), restore timer $(date -d "@$(( START_TS + WINDOW_S + RESTORE_SLACK ))" +%H:%M)"
    # self-tests (CPU only, nothing started)
    st=0
    ( WINDOW_S=3600 LATEST_END=22:50 EARLIEST_START=07:00; time_gate "$(ts_at 2026-12-05 21:40)" ) && st=1
    ( WINDOW_S=3600 LATEST_END=22:50 EARLIEST_START=07:00; time_gate "$(ts_at 2026-12-05 21:51)" ) || st=$((st + 1))
    ( WINDOW_S=3600 LATEST_END=22:50 EARLIEST_START=07:00; time_gate "$(ts_at 2026-12-05 06:30)" ) || st=$((st + 1))
    [ "$st" = 3 ] && echo "  self-test: time gate (21:40 + 60 min ok, 21:51 + 60 min refused, 06:30 refused): PASS" || fail "self-test: time gate ($st of 3)"
    n=0; for a in $ALL_ARMS; do unit_cmd "$a" 0 131072 /x || { n=$((n + 1)); continue; }; s=$(printf '%s\n' "${UNIT_CMD[@]}")
        { echo "$s" | grep -qx -- "--port" && echo "$s" | grep -qx 8091 && ! echo "$s" | grep -q 8090 && ! echo "$s" | grep -qi memoryhigh \
          && echo "$s" | grep -qx -- "--unit=$VUNIT-$a" \
          && { [ "${A_KV[0]}" != --kv-transfer-config ] || echo "$s" | grep -Fqx -- "${A_KV[1]}"; }; } || n=$((n + 1)); done
    [ "$n" = 0 ] && echo "  self-test: every arm's vLLM unit: port 8091, no 8090, no MemoryHigh, unit $VUNIT-<arm>, connector JSON one argv element: PASS" || fail "self-test: $n arm unit command(s)"
    srv_cmd q4-lmc /x && s=$(printf '%s\n' "${SCMD[@]}") && echo "$s" | grep -qx -- "--unit=$SRVU" && ! echo "$s" | grep -q 8090 \
        && echo "$s" | grep -qx "$LMC_PORT" && [ "$SRV_TIER" = /media/raid0/lmcache-disk ] && echo "$s" | grep -qx "$LMCD/lmc_server_local.py" && [ "$SRV_CAP" -gt 0 ] \
        && echo "  self-test: LMCache server unit $SRVU (inside $VUNIT-*: stopped by the restore, own for the guardian) via lmc_server_local.py, port $LMC_PORT, L2 /media/raid0/lmcache-disk cap $SRV_CAP GB: PASS" || fail "self-test: LMCache server unit"
    s=$(arm_def q4-lmc; srv_args "$LMCD/lmc-server.args" 7; printf '%s\n' "${SRV_ARGS[@]}" | grep -A1 -x -- --l1-size-gb | tail -1)
    [ "$s" = 7 ] && echo "  self-test: --l1-size-gb override in the LMCache server argv: PASS" || fail "self-test: L1 override ($s)"
    echo "/user.slice/user-1000.slice/user@1000.service/app.slice/$VUNIT-q4-offssd.service" | grep -qE "/$VUNIT-[A-Za-z0-9_-]+[.]service" \
        && echo "/x/$SRVU.service" | grep -qE "/$VUNIT-[A-Za-z0-9_-]+[.]service" && ! echo "/x/vllm-qwen4-plain.service" | grep -qE "/$VUNIT-[A-Za-z0-9_-]+[.]service" \
        && echo "  self-test: own-unit pattern matches hyphenated arm units + the LMCache server, not vllm-qwen4-*: PASS" || fail "self-test: own-unit pattern"
    s=$(own=" "; own_pid $$ && echo own || echo foreign); [ "$s" = foreign ] && echo "  self-test: own_pid flags a process outside vllm-kv-* as foreign: PASS" || fail "self-test: own_pid"
    s=$(own=" $$ "; own_pid $$ && echo own || echo foreign); [ "$s" = own ] && echo "  self-test: own_pid accepts a seeded pre-stop production PID: PASS" || fail "self-test: own_pid seed"
    s=; for p in $(gpu_apps); do s=$(own=" "; own_pid "$p" && echo own || echo foreign); [ "$s" = foreign ] || break; done
    [ "${s:-foreign}" = foreign ] && echo "  self-test: a running Strata engine NOT seeded as a pre-stop PID counts as foreign (no exe-path rule): PASS" || fail "self-test: unseeded Strata engine counted as own"
    { tier_ok /media/raid0/vllm-kvtier && ! tier_ok / && ! tier_ok /media/raid0 && ! tier_ok "" && ! tier_ok /media/raid0/StrataQ38FN; } \
        && echo "  self-test: tier allow-list (accepts the 4 tier dirs only; refuses /, /media/raid0, empty, the repo): PASS" || fail "self-test: tier allow-list"
    mkdir -p "$CHK/fakesmi"; printf '#!/bin/sh\nexec sleep 30\n' > "$CHK/fakesmi/nvidia-smi"; chmod +x "$CHK/fakesmi/nvidia-smi"
    s=$(SMI_T=1; PATH="$CHK/fakesmi:$PATH"; t0=$(date +%s); if o=$(gpu_apps); then echo "free[$o]"; else echo busy; fi; echo "$(( $(date +%s) - t0 ))")
    case $(echo $s) in "busy "[0-4]) echo "  self-test: gpu_apps with a hanging nvidia-smi returns busy after the time limit ($(echo $s | cut -d' ' -f2) s): PASS" ;; *) fail "self-test: gpu_apps hang handling ($(echo $s))" ;; esac
    case "$RESTORE_SH" in "timeout -k 5 150 systemctl --user stop"*"timeout -k 5 200 /bin/sh -c"*"timeout -k 2 10 nvidia-smi"*"done'; timeout -k 5 120 /bin/sh -c '"*"'; systemctl --user start strata.service") echo "  self-test: the restore bounds the stop, the GPU wait loop, each nvidia-smi and the cleanup, then starts strata.service unconditionally: PASS" ;; *) fail "self-test: restore not time-bounded" ;; esac
    s=$(printf '%s' "$RESTORE_RM" | grep -oE '/[^ ;]+' | sort -u | tr '\n' ' ')
    n=0; for f in $s; do case $f in /dev/shm/vllm_offload_*|/dev/shm/lmcache_l1_pool_*) ;; *) tier_ok "$f" || n=$((n + 1)) ;; esac; done
    [ "$n" = 0 ] && case "$RESTORE_SH" in *"/dev/shm/vllm_offload_"*"$([ "$KEEP_TIER" = 1 ] && echo strata.service || echo /media/raid0/lmcache-disk-38fn)"*) true ;; *) false ;; esac \
        && echo "  self-test: restore cleanup touches only /dev/shm/vllm_offload_* / lmcache_l1_pool_* and the 4 allow-listed tier dirs (KEEP_TIER=$KEEP_TIER), before the strata.service start: PASS" || fail "self-test: restore cleanup paths ($s)"
    mkdir -p "$CHK/shm"; : > "$CHK/shm/vllm_offload_abc.mmap"; : > "$CHK/shm/vllm_offload_abc.mmap.1"; : > "$CHK/shm/lmcache_l1_pool_x"; : > "$CHK/shm/strata-vision-1-req-x.sve"; : > "$CHK/shm/vllm_other"
    ( SHM_GLOBS="$CHK/shm/vllm_offload_*.mmap $CHK/shm/vllm_offload_*.mmap.* $CHK/shm/lmcache_l1_pool_*"; shm_clean > /dev/null )
    [ "$(ls "$CHK/shm" | sort | tr '\n' ' ')" = "strata-vision-1-req-x.sve vllm_other " ] && echo "  self-test: shm_clean removes vllm_offload_*.mmap[.i] + lmcache_l1_pool_*, keeps strata-vision-*.sve and others: PASS" || fail "self-test: shm_clean ($(ls "$CHK/shm" | tr '\n' ' '))"
    arm_timer_cmd "$(date +%s)"; s=$(printf '%s\n' "${ACMD[@]}" | sed -n 's/^TimeoutStopSec=//p')
    [ "${s:-0}" -ge $(( 2 * PROD_LOAD_S + 600 )) ] && echo "  self-test: window unit TimeoutStopSec $s s >= 2 x PROD_LOAD_S + 600 (back() cannot be cut off): PASS" || fail "self-test: TimeoutStopSec $s"
    restore_cmd "$(date +%s)"; printf '%s\n' "${RCMD[@]}" | grep -qx 'ExecStopPost=/usr/bin/systemctl --user start strata.service' && printf '%s\n' "${RCMD[@]}" | grep -qx 'RuntimeMaxSec=600' \
        && echo "  self-test: restore service has RuntimeMaxSec=600 + ExecStopPost start of strata.service: PASS" || fail "self-test: restore service properties"
    case "$RESTORE_SH" in *strata.service*"$VUNIT"*|*"$VUNIT"*strata.service*) echo "  self-test: the restore stops $VUNIT-* (vLLM + LMCache server) and starts strata.service, no window script name in it: PASS" ;; *) fail "self-test: restore command" ;; esac
    echo "$RESTORE_SH" | grep -qE '(window|deploy)-[A-Za-z0-9_-]+[.]sh' && fail "self-test: the restore command names a window script"
    grep -nE 'systemctl --user (stop|start|restart) strata' "$SELF" | grep -vE '^[0-9]+: *#' | awk -F: '{print $1}' | tr '\n' ' ' | sed 's/^/  info: lines that stop \/ start strata.service (restore string, start_prod, back, the run after the checks): /'; echo
fi

if [ -n "$FAILS" ]; then printf 'FAILED checks:\n%s' "$FAILS"; fi
if [ "$MODE" = dry ]; then
    if [ -z "$FAILS" ] && [ -z "$CONFLICT" ]; then echo "dry run: PASS - a real start now would pass every check"
    else echo "dry run: a real start now would REFUSE ($( [ -n "$FAILS" ] && echo "failed checks" )$( [ -n "$FAILS" ] && [ -n "$CONFLICT" ] && echo " + " )$( [ -n "$CONFLICT" ] && echo "conflicts"))"; fi
    echo "dry run: nothing stopped, no GPU work, no unit / timer created, no request to 8090 / 8091"
    exit 0
fi
[ -z "$FAILS" ] || { echo "not starting: failed checks"; exit 1; }
[ -z "$CONFLICT" ] || { echo "not starting: $CONFLICT"; exit 1; }

if [ "$MODE" = arm ]; then
    systemctl --user is-active -q "$WUNIT.timer" && { echo "$WUNIT.timer is already armed: --disarm first"; exit 1; }
    systemctl --user reset-failed "$WUNIT.timer" "$WUNIT.service" 2>/dev/null
    arm_timer_cmd "$START_TS"
    echo "arming: $(printf '%q ' "${ACMD[@]}")"
    "${ACMD[@]}" || { echo "systemd-run failed: not armed"; exit 1; }
    systemctl --user list-timers --all --no-pager 2>/dev/null | grep -- "$WUNIT" || true
    echo "armed: the window starts at $(date -d "@$START_TS" '+%F %H:%M') (outage cap until $(date -d "@$(( START_TS + WINDOW_S ))" +%H:%M)); remove with --disarm"
    exit 0
fi

# ==== the window (MODE=run) =====================================================================================================
grep -qE "/$WUNIT[.]service\$" /proc/$$/cgroup 2>/dev/null || [ "${WINDOW_ATTACHED_OK:-0}" = 1 ] \
    || { echo "not in $WUNIT.service: arm it (--arm HH:MM) or set WINDOW_ATTACHED_OK=1"; exit 1; }
mkdir -p "$OUT"
log "window vllm-kv prep: arms $ARMS; vLLM $VLLM_VER ($VENV); power.limit $LIM0 W; $(pwr)"
log "production: production.json -> $PTARGET sha256 $PRODCFG_SHA, exe $(basename "$PEXE"), unit fp $UNIT_FP; MemAvailable $(memav) GiB; tier disk $(diskfree) GiB free"
"$BPY" -I -c 'import json,sys; json.dump(dict(zip(sys.argv[2::2], sys.argv[3::2])), open(sys.argv[1], "w"), indent=1)' "$OUT/window.json" \
    vllm_version "$VLLM_VER" venv "$VENV" arms "$ARMS" power_limits "$LIM0" start "$(date '+%F %T')" extra_args "$EXTRA_ARGS" \
    q4_ram_gib "$Q4_RAM_GIB" offssd_ram_gib "$OFFSSD_RAM_GIB" lmc_l1_gib "$LMC_L1_GIB" q38_ram_gib "$Q38_RAM_GIB" q38_max_model_len "$Q38_MAX_MODEL_LEN" \
    conv "n $CONV_N / q38 $Q38_CONV_N, ctx $CONV_CTX, out $CONV_OUT, concurrency $CONV_C, cold $CONV_COLD; long $LONG_N x $LONG_CTX"
"$BPY" -I -c 'import json,sys; json.dump(sys.argv[2:], open(sys.argv[1], "w"))' "$OUT/arms.json" $ARMS
cp "$CHK/vllm-help.txt" "$CHK/bench-selftest.txt" "$CHK/kvbench-selftest.txt" "$OUT/" 2>/dev/null
for _ in $(seq 180); do prod_loaded && break; sleep 5; done
prod_loaded || { log "production does not report loaded: not stopping it"; exit 1; }
time_gate "$(date +%s)" || { log "time: $TG_WHY - not stopping production"; exit 1; }
PROD_PIDS=$(gpu_apps) || { log "nvidia-smi did not answer: not stopping production"; exit 1; }
PROD_PIDS=$(echo $PROD_PIDS)   # the old engine PIDs: the only Strata processes the guardian accepts after the stop
[ -n "$PROD_PIDS" ] || { log "no GPU process before the stop (production engine expected): not starting"; exit 1; }
for p in $PROD_PIDS; do [ "$(readlink -f "/proc/$p/exe" 2>/dev/null)" = "$(readlink -f "$PEXE")" ] || { log "GPU process $p is not production's engine: not starting"; exit 1; }; done
NOW=$(date +%s); RESTORE_TS=$(( NOW + WINDOW_S + RESTORE_SLACK ))
ABORT_TS=$(( NOW + WINDOW_S - RESERVE )); x=$(ts_at "$(date +%F)" "$LATEST_END"); [ "$x" -lt "$ABORT_TS" ] && ABORT_TS=$x
ARMED=1
restore_cmd "$RESTORE_TS"; disarm_backstops
"${RCMD[@]}" && systemctl --user is-active -q "$RUNIT.timer" || { log "could not arm $RUNIT.timer: production left running"; exit 1; }
guard_cmd $$; "${GCMD[@]}" && sleep 2 && systemctl --user is-active -q "$GUNIT.service" || { log "could not arm $GUNIT.service: production left running"; exit 1; }
log "production engine PID(s) before the stop: $PROD_PIDS"
log "window start: $RUNIT.timer at $(date -d "@$RESTORE_TS" '+%F %T'), $GUNIT.service waits for PID $$, benchmarks abort at $(date -d "@$ABORT_TS" +%H:%M); power $(pwr)"
SHM0=$(shmused); log "stopping strata.service (/dev/shm $SHM0 MiB used, user@1000 pressure some/full avg10 $(upress) %)"
trap '' INT TERM HUP
systemctl --user stop strata.service
STOPPED=1; T0=$(date +%s)
trap 'on_sig signal' INT TERM HUP
for _ in $(seq 60); do ss -Hltn 'sport = :8090' | grep -q . || break; sleep 2; done
gpus_free 180 || { own=" $PROD_PIDS "; for p in $(gpu_apps); do own_pid "$p" || { echo "foreign GPU process $p" > "$OUT/abort.reason"; on_sig "foreign GPU process $p"; }; done; on_sig "GPUs not free 180 s after the stop"; }
log "production stopped, GPUs free; MemAvailable $(memav) GiB; VRAM $(vram)"; shm_clean
[ "$(memav)" -ge "$START_AVAIL_GIB" ] || on_sig "MemAvailable $(memav) GiB < START_AVAIL_GIB $START_AVAIL_GIB after the stop"
# guardian: time (abort point), heat, host RAM, tier disk, foreign GPU process, power.limit change -> TERM to this script (restore)
MAIN_ST=$(awk '{print $22}' /proc/$$/stat)
( me=$$; own=" $PROD_PIDS "; hot=0; low=0; hp=0
  while sleep 15; do why=
    [ "$(date +%s)" -ge "$ABORT_TS" ] && why="clock $(date +%H:%M) passed the abort point $(date -d "@$ABORT_TS" +%H:%M) (LATEST_END $LATEST_END / outage cap)"
    t=$(smi --query-gpu=temperature.gpu --format=csv,noheader,nounits 2>/dev/null | sort -n | tail -1)
    if [ -n "$t" ] && [ "$t" -gt "$MAX_TEMP_C" ]; then hot=$((hot + 15)); else hot=0; fi
    [ "$hot" -ge "$HOT_S" ] && why="a GPU above $MAX_TEMP_C C for $hot s ($t C)"
    m=$(memav); if [ "$m" -lt "$MIN_AVAIL_GIB" ]; then low=$((low + 1)); else low=0; fi
    [ "$low" -ge 2 ] && why="MemAvailable $m GiB < $MIN_AVAIL_GIB GiB"
    df=$(diskfree); [ -n "$df" ] && [ "$df" -lt "$DISK_MIN_GIB" ] && why="tier disk /media/raid0 only $df GiB free (< DISK_MIN_GIB $DISK_MIN_GIB)"
    pf=$(upress_full); if [ -n "$pf" ] && [ "$pf" -ge "$PRESSURE_ABORT" ]; then hp=$((hp + 1)); echo "[$(date +%T)] guardian: user@1000 memory pressure some/full avg10 $(upress) % (MemAvailable $m GiB)" >> "$OUT/window.log"; else hp=0; fi
    [ "$hp" -ge 2 ] && why="user@1000 memory pressure full avg10 >= $PRESSURE_ABORT % twice ($(upress) %): systemd-oomd kills at 50 %"
    for p in $(gpu_apps); do own_pid "$p" || why="foreign GPU process $p ($(readlink -f "/proc/$p/exe" 2>/dev/null || echo ?))"; done
    prod_up && why="strata.service became $(prod_state) during the window (vLLM and Strata must never share the GPUs)"
    l=$(limits); [ -n "$l" ] && [ "$l" != "$LIM0" ] && why="power.limit changed: $l W (start $LIM0 W)"
    if [ -n "$why" ]; then echo "$why" > "$OUT/abort.reason"; echo "[$(date +%T)] guardian: $why - ending the window" >> "$OUT/window.log"
        [ "$(awk '{print $22}' "/proc/$me/stat" 2>/dev/null)" = "$MAIN_ST" ] && kill -TERM "$me"; exit 0; fi
  done ) 2>/dev/null & GD=$!
for a in $ARMS; do
    [ "$(date +%s)" -ge "$ABORT_TS" ] && { log "abort point reached: no further arm"; break; }
    run_arm "$a"
done
exit 0      # -> EXIT trap: final -> back (restore + health) -> tier cleanup -> summary

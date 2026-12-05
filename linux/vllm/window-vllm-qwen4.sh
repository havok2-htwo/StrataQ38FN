#!/usr/bin/env bash
# GPU test window "vllm-qwen4": vLLM nightly (0.35.0rc1.dev272, torch 2.14+cu130) serving Qwen/Qwen4-35B-A3B-FP8 on all
# four RTX 3090 (TP 4, PCIe, no P2P: --disable-custom-all-reduce; FP8 runs as Marlin W8A16 on sm_86; KV cache auto =
# bf16, nvfp4 needs sm_89+; the 20B n-gram table, ~20.5 GB, sits in pinned host RAM, ETP-sharded over the 4 ranks).
# Production Strata (strata.service, 8090) holds all four GPUs, so the window stops it for the duration and brings it
# back EXACTLY as it was: only `systemctl --user stop/start strata.service` - no unit, drop-in, env, config or binary
# change (any STRATA_* / binary change would cold-start the SSD tier).
#
# Arms (ARMS, default "plain mtp"), each a fresh vLLM process in its own transient user unit vllm-qwen4-<arm>.service
# on 127.0.0.1:8091 (never 8090), ManagedOOMPreference=none, MemoryMax $VLLM_MEMMAX, no MemoryHigh (oomd hazard):
#   plain  the launch below
#   mtp    + --speculative-config '{"method":"mtp","num_speculative_tokens":3,"index_share_for_mtp_iteration":true}'
#   a start that fails with a CUDA out-of-memory line is retried once with --enforce-eager (EAGER_FALLBACK=1).
# Per arm: wait for /v1/models (READY_S, default 1200 s; the unit failing or the timeout ends the arm), log the vLLM
# lines (KV cache size / maximum concurrency / load / init), nvidia-smi memory + power.limit per GPU, then
#   smoke    German answer, one tool call (qwen4 tool parser), reasoning parser (vllm_bench.py smoke)
#   decode   c = 1, 4, 8 streams x 512 tokens, 2 rounds (agg tok/s, per-stream tok/s, TTFT, MTP acceptance)
#   prefill  one cold prompt of ~8k, 32k, 100k tokens (TTFT, prompt tok/s) + the same again (prefix-cache hit)
#   metrics  /metrics snapshot;   then the unit is stopped and the GPUs must be free before the next arm.
#
# Safety:
#   * production is stopped only after it reports loaded and every GPU process is its engine; restore on EVERY exit
#     path: EXIT/INT/TERM trap (back), the transient vllmq4-guard.service (restores within seconds when this script
#     dies without its trap, e.g. SIGKILL), and the independent timer vllmq4-restore.timer at the hard deadline
#     (start + WINDOW_S + 300 s): stops every vllm-qwen4-* unit, waits for free GPUs, starts strata.service.
#   * after the restore: GET 8090/health (status ok + loaded), production.json target + sha256 unchanged,
#     strata.service env / drop-ins / ExecStart unchanged (tier fingerprint inputs), its engine runs production's exe
#     (+ layer split) -> restore.json + summary.md + window.log ("[prod] ==> ... PASS|FAIL").
#   * time: refuses to start unless start + WINDOW_S (outage cap incl. the restore) ends by LATEST_END (default 22:50;
#     23:00 = night power limit) and the start is after EARLIEST_START (07:00); the guardian aborts the benchmarks
#     (restore at once) when the clock passes min(LATEST_END, start + WINDOW_S - RESERVE).
#   * power: every GPU's power.limit must be POWER_WANT (380) and equal at the start; logged at the start and per arm;
#     a change ends the window.  Guardian (15 s): GPU > MAX_TEMP_C for HOT_S s, MemAvailable < MIN_AVAIL_GIB twice,
#     a GPU process that is neither in a vllm-qwen4-* unit nor a $R/Strata* engine, a power.limit change.
#   * conflicts (a real run / --arm refuse, --dry reports): a listener on 8091, strata-bench.scope, another
#     strata-window* / *-restore.* / *-guard.service / vllm-qwen4-* unit (own unit + own .timer excepted), another
#     process with a window-*.sh / deploy-*.sh in its command line.  No AITalk posts.
#   * after the stop: MemAvailable >= START_AVAIL_GIB (default 64) before vLLM starts, else restore.
#
# Usage (no hyphenated script names in the launching shell around a window start - see the process-check hazard):
#   ./window-vllm-qwen4.sh --dry          every check (flags via `vllm serve --help=all` with no GPU visible, model
#                                         snapshot, RAM, disk, time window, conflicts, power) + the exact commands /
#                                         timers rendered + self-tests; stops nothing, no GPU work, no unit, no request
#                                         to 8090 or 8091
#   ./window-vllm-qwen4.sh --arm HH:MM    (or --arm 'YYYY-MM-DD HH:MM') the same checks for that start time, then a
#                                         transient user timer strata-window-vllmq4.timer starts the window then
#                                         (env overrides set now are passed on with --setenv)
#   ./window-vllm-qwen4.sh --disarm       removes that timer (not a running window: systemctl --user stop
#                                         strata-window-vllmq4.service ends it and restores production)
#   (no argument)                         the window itself; refuses outside its unit unless WINDOW_ATTACHED_OK=1
#   follow: journalctl --user -fu strata-window-vllmq4  or  tail -f linux/results/vllm-qwen4-*/window.log
#   env: ARMS, WINDOW_S, RESERVE, READY_S, LATEST_END, EARLIEST_START, POWER_WANT, MAX_MODEL_LEN, MAX_NUM_SEQS,
#        GPU_UTIL, EXTRA_ARGS, EAGER_FALLBACK, MTP_SPEC, DECODE_LEVELS, DECODE_TOKENS, DECODE_ROUNDS, PREFILL_SIZES,
#        PREFILL_REPS, START_AVAIL_GIB, MIN_AVAIL_GIB, MAX_TEMP_C, HOT_S, VLLM_MEMMAX, PROD_LOAD_S
#   results: linux/results/vllm-qwen4-<timestamp>/ (window.log, window.json, summary.md, restore.json,
#            <arm>/{cmd.txt,vllm.log,arm.json,smoke.json,decode.json,prefill.json,metrics.txt,smi-*.csv,*.txt})
#   Cost: the production stop drops the ~124 GiB RAM conversation cache; coordinate with the docs/bench session first.
set -u
export LC_NUMERIC=C   # awk printf %.3f gave "0,900" under the German locale (q4-lmc start failed 2026-12-05 02:10)
R=/media/raid0/StrataQ38FN; L=$R/linux; C=$L/configs; HERE=$L/vllm
SELF=$(readlink -f "${BASH_SOURCE[0]}")
URL=http://127.0.0.1:8090; TPORT=8091; TURL=http://127.0.0.1:$TPORT
VENV=/media/raid0/vllm-latest/.venv-nightly; VLLM_BIN=$VENV/bin/vllm; VLLM_WANT=0.35.0rc1.dev272
SITE=$VENV/lib/python3.12/site-packages
BENCH=$HERE/vllm_bench.py; BPY=/usr/bin/python3
HFC=/media/raid0/Models; MODEL_ID=Qwen/Qwen4-35B-A3B-FP8; SNAP=4d35041fcd017a5608bd83bb65388757919d029c
MDIR=$HFC/models--Qwen--Qwen4-35B-A3B-FP8; SNAPDIR=$MDIR/snapshots/$SNAP
SERVED=qwen4-35b-a3b; CUDA_DIR=/usr/local/cuda-13.0
WUNIT=strata-window-vllmq4; RUNIT=vllmq4-restore; GUNIT=vllmq4-guard; VUNIT=vllm-qwen4
TUNABLES="DECODE_STEP_S ARMS WINDOW_S RESERVE READY_S LATEST_END EARLIEST_START POWER_WANT MAX_MODEL_LEN MAX_NUM_SEQS GPU_UTIL EXTRA_ARGS EAGER_FALLBACK MTP_SPEC DECODE_LEVELS DECODE_TOKENS DECODE_ROUNDS PREFILL_SIZES PREFILL_REPS START_AVAIL_GIB MIN_AVAIL_GIB MAX_TEMP_C HOT_S VLLM_MEMMAX PROD_LOAD_S"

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

ARMS=${ARMS:-plain mtp}
WINDOW_S=${WINDOW_S:-5400}        # outage cap: strata stop -> strata loaded again (the restore is inside it)
RESERVE=${RESERVE:-900}           # kept for the restore (vLLM stop + production load) at the end of WINDOW_S
READY_S=${READY_S:-1200}          # a vLLM start that is not ready by then failed
LATEST_END=${LATEST_END:-22:50}; EARLIEST_START=${EARLIEST_START:-07:00}
POWER_WANT=${POWER_WANT:-380}
MAX_MODEL_LEN=${MAX_MODEL_LEN:-131072}; MAX_NUM_SEQS=${MAX_NUM_SEQS:-8}; GPU_UTIL=${GPU_UTIL:-0.90}
EXTRA_ARGS=${EXTRA_ARGS:-}; EAGER_FALLBACK=${EAGER_FALLBACK:-1}
MTP_SPEC=${MTP_SPEC:-'{"method":"mtp","num_speculative_tokens":3,"index_share_for_mtp_iteration":true}'}
DECODE_LEVELS=${DECODE_LEVELS:-1,4,8}; DECODE_TOKENS=${DECODE_TOKENS:-512}; DECODE_ROUNDS=${DECODE_ROUNDS:-2}
PREFILL_SIZES=${PREFILL_SIZES:-8000,32000,100000}; PREFILL_REPS=${PREFILL_REPS:-1}
START_AVAIL_GIB=${START_AVAIL_GIB:-64}; MIN_AVAIL_GIB=${MIN_AVAIL_GIB:-16}; MAX_TEMP_C=${MAX_TEMP_C:-85}; HOT_S=${HOT_S:-120}
VLLM_MEMMAX=${VLLM_MEMMAX:-160G}; PROD_LOAD_S=${PROD_LOAD_S:-900}
RESTORE_SLACK=300                 # the restore timer fires this long after the outage cap
ARM_MIN_S=${ARM_MIN_S:-900}       # an arm starts only with this much time left before the abort point
SMIQ=index,power.limit,power.draw,temperature.gpu,clocks.sm,memory.used,memory.total,utilization.gpu

STAMP=$(date +%Y%m%d-%H%M%S)
if [ "$MODE" = run ]; then OUT=$L/results/vllm-qwen4-$STAMP; else OUT=$(mktemp -d "${TMPDIR:-/tmp}/vllm-qwen4-$MODE.XXXXXX"); fi
CHK=$(mktemp -d "${TMPDIR:-/tmp}/vllm-qwen4-checks.XXXXXX")   # check artifacts (help text, self-test), copied into OUT by a run
STOPPED=0; ARMED=0; BACK_DONE=0; STEP_PID=; GD=; T0=$(date +%s); DONE_ARMS=; PROD_HEALTH=unknown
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
prod_loaded() { curl -s -m 3 "$URL/health" | grep -q '"loaded": *true'; }
prod_ok() { local h; h=$(curl -s -m 5 "$URL/health"); echo "$h" | grep -q '"status": *"ok"' && echo "$h" | grep -q '"loaded": *true'; }
# unit_fp: strata.service's env + drop-ins + ExecStart path/argv (the SSD tier fingerprint inputs outside the config)
unit_fp() { { systemctl --user show strata.service -p Environment -p DropInPaths --value 2>/dev/null
              systemctl --user show strata.service -p ExecStart --value 2>/dev/null | grep -oE '(path|argv\[\])=[^;}]*'
              for f in $(systemctl --user show strata.service -p DropInPaths --value 2>/dev/null); do cat "$f" 2>/dev/null; done; } | sha256sum | cut -c1-16; }
# own_pid <pid>: 0 when the GPU process belongs to a vllm-qwen4-* unit or is one of the OLD production engine PIDs seen
# on the GPUs right before the stop (PROD_PIDS, seeded into $own; an ending engine keeps its PID even with an unreadable
# exe). A Strata engine that appears AFTER the stop is foreign (production restarted by someone else during the window).
# uses / extends $own
own_pid() { local p=$1; case "$own" in *" $p "*) return 0 ;; esac
    grep -qE "/$VUNIT-[A-Za-z0-9_]+[.]service" "/proc/$p/cgroup" 2>/dev/null && { own="$own$p "; return 0; }
    [ -e "/proc/$p" ] || return 0                                   # gone meanwhile
    return 1; }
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

# ---- the vLLM command of an arm (UNIT_CMD: the systemd-run line) ---------------------------------------------------------
vllm_args() {   # vllm_args <arm> <eager 0|1> -> VARGS
    VARGS=(serve "$MODEL_ID" --host 127.0.0.1 --port "$TPORT" --served-model-name "$SERVED" --trust-remote-code
           --tensor-parallel-size 4 --language-model-only --max-model-len "$MAX_MODEL_LEN" --max-num-seqs "$MAX_NUM_SEQS"
           --gpu-memory-utilization "$GPU_UTIL" --kv-cache-dtype auto --disable-custom-all-reduce --enable-prefix-caching
           --reasoning-parser qwen4 --enable-auto-tool-choice --tool-call-parser qwen4)
    case $1 in plain) ;; mtp) VARGS+=(--speculative-config "$MTP_SPEC") ;; *) return 1 ;; esac
    [ "$2" = 1 ] && VARGS+=(--enforce-eager)
    # shellcheck disable=SC2206   # EXTRA_ARGS: whitespace-separated extra flags by design
    [ -n "$EXTRA_ARGS" ] && VARGS+=($EXTRA_ARGS)
    return 0; }
unit_cmd() {    # unit_cmd <arm> <eager> <arm dir> -> UNIT_CMD
    vllm_args "$1" "$2" || return 1
    UNIT_CMD=(systemd-run --user --quiet --expand-environment=no --unit="$VUNIT-$1" -p ManagedOOMPreference=none -p MemoryMax="$VLLM_MEMMAX"
              -p MemorySwapMax=0 -p LimitNOFILE=65536 -p KillMode=control-group -p TimeoutStopSec=90
              -p WorkingDirectory="$3" -p StandardOutput="append:$3/vllm.log" -p StandardError="append:$3/vllm.log"
              --setenv=PATH="$CUDA_DIR/bin:/usr/local/bin:/usr/bin:/bin" --setenv=CUDA_HOME="$CUDA_DIR" --setenv=HOME="$HOME"
              --setenv=HF_HUB_CACHE="$HFC" --setenv=HF_HUB_OFFLINE=1 --setenv=TRANSFORMERS_OFFLINE=1
              --setenv=CUDA_DEVICE_ORDER=PCI_BUS_ID --setenv=CUDA_VISIBLE_DEVICES=0,1,2,3
              --setenv=VLLM_NO_USAGE_STATS=1 --setenv=DO_NOT_TRACK=1 --setenv=PYTHONUNBUFFERED=1
              "$VLLM_BIN" "${VARGS[@]}"); }
# the restore both backstops run (no window script name in it): stop every vLLM test unit, wait for free GPUs, start
# production as it is configured
# every step before the start is time-bounded: the stop (150 s), the whole GPU wait loop (200 s; an nvidia-smi that
# fails or hangs counts as busy and is cut after 10 s), then the start runs unconditionally
RESTORE_SH="timeout -k 5 150 systemctl --user stop '$VUNIT-*.service'; timeout -k 5 20 systemctl --user kill -s KILL '$VUNIT-*.service' 2>/dev/null; timeout -k 5 200 /bin/sh -c 'i=0; while [ \$i -lt 90 ]; do o=\$(timeout -k 2 10 nvidia-smi --query-compute-apps=pid --format=csv,noheader 2>/dev/null) && [ -z \"\$o\" ] && break; sleep 2; i=\$((i+1)); done'; systemctl --user start strata.service"
restore_cmd() { RCMD=(systemd-run --user --quiet --expand-environment=no --unit="$RUNIT" --on-calendar="$(date -d "@$1" '+%F %T')"
                      --timer-property=AccuracySec=1s -p RuntimeMaxSec=600 -p ExecStopPost="/usr/bin/systemctl --user start strata.service"
                      /bin/sh -c "$RESTORE_SH"); }
guard_cmd() { GCMD=(systemd-run --user --quiet --expand-environment=no --collect --unit="$GUNIT" /bin/sh -c "tail --pid=$1 -f /dev/null; $RESTORE_SH"); }
arm_timer_cmd() { local k; ACMD=(systemd-run --user --expand-environment=no --unit="$WUNIT" --on-calendar="$(date -d "@$1" '+%F %T')"
                      --timer-property=AccuracySec=1s -p KillMode=mixed -p TimeoutStopSec=1800 -p ManagedOOMPreference=none
                      --setenv=PATH="$CUDA_DIR/bin:/usr/local/bin:/usr/bin:/bin" --setenv=WINDOW_ARMED_AT="$1")
    for k in $TUNABLES; do [ -n "${!k+x}" ] && [ "$(printenv "$k" 2>/dev/null)" != "" ] && ACMD+=(--setenv="$k=${!k}"); done
    ACMD+=("$SELF"); }

# ---- checks (read only; shared by --dry / --arm / the run) ---------------------------------------------------------------
FAILS=; WARNS=; CONFLICT=
fail() { FAILS="${FAILS}  - $1"$'\n'; }
warn() { WARNS="${WARNS}  - $1"$'\n'; }
ok() { echo "  ok: $1"; }
checks() {
    local f n v
    echo "checks ($MODE):"
    # the vLLM nightly
    if [ -x "$VLLM_BIN" ]; then
        v=$(find "$SITE" -maxdepth 1 -name 'vllm-*.dist-info' -printf '%f\n' 2>/dev/null | sed 's/^vllm-//; s/[.]dist-info$//' | head -1)
        case $v in "$VLLM_WANT"*) ok "vLLM $v in $VENV" ;; *) fail "vLLM in $VENV is '$v', want $VLLM_WANT*" ;; esac
        VLLM_VER=$v
    else fail "$VLLM_BIN missing"; VLLM_VER=?; fi
    [ -d "$CUDA_DIR/bin" ] && ok "CUDA $CUDA_DIR" || fail "$CUDA_DIR missing"
    # every flag of both arms in `vllm serve --help=all` (no GPU visible: CPU only, niced)
    HELP=$CHK/vllm-help.txt
    CUDA_VISIBLE_DEVICES= HF_HUB_OFFLINE=1 nice -n 19 timeout 300 "$VLLM_BIN" serve --help=all > "$HELP" 2>&1 || fail "vllm serve --help=all failed (see $HELP)"
    n=0
    for a in plain mtp; do vllm_args "$a" 1 || continue
        for f in "${VARGS[@]}"; do case $f in --*) grep -qE -- "(^|[ ,])${f%%=*}([ ,=]|$)" "$HELP" || { fail "flag $f not in vllm serve --help=all"; n=$((n+1)); } ;; esac
            case $f in *'$'*|*%*) fail "argument '$f' contains \$ or % (systemd would expand it)" ;; esac; done; done
    [ "$n" = 0 ] && ok "every flag of both arms (+ --enforce-eager$([ -n "$EXTRA_ARGS" ] && echo ", EXTRA_ARGS $EXTRA_ARGS")) is in vllm serve --help=all"
    grep -A2 -- '--tool-call-parser {' "$HELP" | grep -q 'qwen4' && ok "tool-call parser qwen4 listed" || fail "tool-call parser qwen4 not in the help choices"
    grep -q '"qwen4"' "$SITE/vllm/reasoning/__init__.py" 2>/dev/null && ok "reasoning parser qwen4 registered" || fail "reasoning parser qwen4 not registered in vllm/reasoning/__init__.py"
    grep -q "'auto'" <(grep -- '--kv-cache-dtype \[' "$HELP") && ok "--kv-cache-dtype auto is a choice" || fail "--kv-cache-dtype auto not a choice"
    "$BPY" -I -c 'import json,sys; d=json.loads(sys.argv[1]); assert d["method"]=="mtp" and int(d["num_speculative_tokens"])>0' "$MTP_SPEC" 2>/dev/null \
        && grep -q 'index_share_for_mtp_iteration: bool' "$SITE/vllm/config/speculative.py" && grep -q '"mtp",' "$SITE/vllm/config/speculative.py" \
        && ok "MTP_SPEC $MTP_SPEC parses; SpeculativeConfig has method mtp + index_share_for_mtp_iteration" || fail "MTP_SPEC '$MTP_SPEC' invalid or a key unknown to SpeculativeConfig"
    # the model snapshot (offline: HF_HUB_OFFLINE=1)
    [ "$(cat "$MDIR/refs/main" 2>/dev/null)" = "$SNAP" ] && ok "HF cache refs/main = $SNAP" || fail "$MDIR/refs/main is not $SNAP"
    v=$("$BPY" -I - "$SNAPDIR" <<'PY'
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
    case $v in OK*) ok "snapshot ${v#OK }" ;; *) fail "snapshot $SNAPDIR: ${v#FAIL }" ;; esac
    n=$(find "$MDIR/blobs" -name '*.incomplete' 2>/dev/null | wc -l); [ "$n" = 0 ] && ok "no .incomplete blobs" || fail "$n .incomplete blobs in $MDIR/blobs"
    # bench client
    "$BPY" -I -B "$BENCH" --self-test > "$CHK/bench-selftest.txt" 2>&1 && ok "vllm_bench.py self-test ($(grep -c PASS "$CHK/bench-selftest.txt") checks)" || fail "vllm_bench.py self-test: $(grep -v PASS "$CHK/bench-selftest.txt" | head -3 | tr '\n' ' ')"
    # host RAM / disk
    MEMTOT=$(awk '/^MemTotal:/ {printf "%d", $2 / 1048576}' /proc/meminfo); MEMAV0=$(memav)
    PCUR=$(systemctl --user show strata.service -p MemoryCurrent --value 2>/dev/null); case $PCUR in ''|*[!0-9]*) PCUR=0 ;; esac
    v=$(( MEMAV0 + PCUR / 1073741824 ))
    echo "  info: MemTotal $MEMTOT GiB, MemAvailable now $MEMAV0 GiB, strata.service MemoryCurrent $(( PCUR / 1073741824 )) GiB -> ~$v GiB available once production is stopped (vLLM: ~20.5 GB pinned n-gram table + ~4-8 GB per rank; gate after the stop: >= $START_AVAIL_GIB GiB)"
    [ "$v" -ge $(( START_AVAIL_GIB + 8 )) ] || fail "projected MemAvailable after the stop ~$v GiB < START_AVAIL_GIB $START_AVAIL_GIB + 8"
    v=$(df -BG --output=avail "$L/results" | tail -1 | tr -dc 0-9); [ "${v:-0}" -ge 5 ] && ok "results disk $v GiB free" || fail "results disk only ${v:-?} GiB free"
    v=$(df -BG --output=avail "$HOME" | tail -1 | tr -dc 0-9); [ "${v:-0}" -ge 10 ] && ok "\$HOME (torch.compile cache ~/.cache/vllm) $v GiB free" || warn "\$HOME only ${v:-?} GiB free (torch.compile / flashinfer caches)"
    v=$(df -BG --output=avail /dev/shm | tail -1 | tr -dc 0-9); [ "${v:-0}" -ge 16 ] && ok "/dev/shm $v GiB free" || fail "/dev/shm only ${v:-?} GiB free"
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
    v=$(systemctl --user show strata.service -p ManagedOOMPreference --value); echo "  info: strata.service ManagedOOMPreference=$v (the vLLM unit gets none, no MemoryHigh)"
    # conflicts
    ss -Hltn "sport = :$TPORT" 2>/dev/null | grep -q . && CONFLICT="${CONFLICT}port $TPORT has a listener; "
    systemctl --user is-active -q strata-bench.scope && CONFLICT="${CONFLICT}strata-bench.scope is active; "
    local MYU u; MYU=$(sed -n 's#.*/##p' /proc/$$/cgroup | head -1)
    for u in $(systemctl --user list-units --state=active,activating --plain --no-legend 'strata-window*' '*-restore.timer' '*-restore.service' '*-guard.service' "$VUNIT-*" 2>/dev/null | awk '{print $1}'); do
        [ "$u" = "$MYU" ] || [ "$u" = "${MYU%.service}.timer" ] || CONFLICT="${CONFLICT}$u is active; "; done
    local MYPG ANC p OTHER; MYPG=$(ps -o pgid= -p $$ | tr -d ' '); ANC=" $$ "; p=$$
    while p=$(ps -o ppid= -p "$p" 2>/dev/null | tr -d ' '); [ -n "$p" ] && [ "$p" -gt 1 ]; do ANC="$ANC$p "; done
    OTHER=$(ps -eo pid=,pgid=,args= | awk -v pg="$MYPG" -v anc="$ANC" '$2 != pg && index(anc, " " $1 " ") == 0 && $0 ~ /(window|deploy)-[A-Za-z0-9_-]+[.]sh/ {print $1}' | tr '\n' ' ')
    [ -n "$OTHER" ] && CONFLICT="${CONFLICT}another window / deploy script runs (PIDs $OTHER); "
    [ -z "$CONFLICT" ] && ok "no other window / bench / vLLM unit / 8091 listener / window or deploy script"
    # the plan's time
    PLAN_S=$(( 120 + RESERVE )); for a in $ARMS; do PLAN_S=$(( PLAN_S + 900 + 420 )); done
    [ "$PLAN_S" -le "$WINDOW_S" ] && ok "plan ~$(( PLAN_S / 60 )) min (arms ~$(( (PLAN_S - 120 - RESERVE) / 60 )) min incl. ~15 min start each + ~2 min stop + restore reserve $(( RESERVE / 60 )) min) fits WINDOW_S $(( WINDOW_S / 60 )) min" \
        || warn "plan ~$(( PLAN_S / 60 )) min > WINDOW_S $(( WINDOW_S / 60 )) min: the last arm may be skipped"
    for a in $ARMS; do case $a in plain|mtp) ;; *) fail "unknown arm $a (plain mtp)" ;; esac; done
    for v in WINDOW_S RESERVE READY_S MAX_MODEL_LEN MAX_NUM_SEQS DECODE_TOKENS DECODE_ROUNDS PREFILL_REPS START_AVAIL_GIB MIN_AVAIL_GIB; do
        case ${!v} in ''|*[!0-9]*) fail "$v '${!v}' is not a whole number" ;; esac; done
    v=$(echo "$PREFILL_SIZES" | tr ',' '\n' | sort -n | tail -1); [ "$(( v + 64 ))" -le "$MAX_MODEL_LEN" ] || fail "PREFILL_SIZES max $v does not fit MAX_MODEL_LEN $MAX_MODEL_LEN"
    return 0; }

# ---- the restore (every exit path after the stop) --------------------------------------------------------------------------
gpus_free() { local end o; end=$(( $(date +%s) + $1 ))    # gpus_free <s>: 0 once nvidia-smi answers with no process
    while :; do o=$(gpu_apps) && [ -z "$o" ] && return 0; [ "$(date +%s)" -ge "$end" ] && return 1; sleep 2; done; }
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
    log "restore: stopping the vLLM test unit(s)"; stop_vllm
    if ! gpus_free 120; then log "restore: GPUs still busy ($(gpu_apps | tr '\n' ' ')): SIGKILL to $VUNIT-* units"
        systemctl --user kill -s KILL "$VUNIT-*.service" 2>/dev/null; gpus_free 60 || log "restore: GPUs still busy - starting production anyway WARN"; fi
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
    PROD_HEALTH=$([ $ok = 1 ] && echo PASS || echo FAIL)
    local line="health $h; production.json -> $NOWT sha256 $NOWCFG (start $PTARGET $PRODCFG_SHA); unit env/drop-ins/ExecStart $NOWFP (start $UNIT_FP); engine ${PE:-?} ${PC:-no --layer-split}: $PROD_HEALTH"
    log "    [prod] ==> $line"
    "$BPY" -I -c 'import json,sys; json.dump({"ok": sys.argv[1] == "PASS", "line": sys.argv[2], "outage_min": int(sys.argv[3])}, open(sys.argv[4], "w"), indent=1)' \
        "$PROD_HEALTH" "$line" $(( ($(date +%s) - T0) / 60 )) "$OUT/restore.json"
    log "power after the window: $(pwr)"
    log "window done after $(( ($(date +%s) - T0) / 60 )) min of production outage"; }
final() {
    rm -rf -- "$CHK"
    if [ "$STOPPED" != 1 ]; then
        [ "$ARMED" = 1 ] && { disarm_backstops; echo "$RUNIT.timer / $GUNIT.service disarmed (production was not stopped)"; }
        [ "$MODE" != run ] && rm -rf -- "$OUT"
        return 0; fi
    back
    "$BPY" -I -B "$BENCH" summary --dir "$OUT" > /dev/null 2>&1 || log "summary failed"
    log "summary: $OUT/summary.md (production health after the restore: $PROD_HEALTH)"; }
on_sig() { log "window aborted: ${1:-signal}$([ -s "$OUT/abort.reason" ] && echo " ($(cat "$OUT/abort.reason"))")"; exit 130; }
trap final EXIT

# step <name> <arm> <cap s> <cmd...>: runs in its own process group under timeout (cap cut to the abort point), output
# -> <arm>/<name>.txt, its '==>' lines into window.log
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
    d[k] = v
json.dump(d, open(p, "w"), indent=1)
PY
}
# vllm_up <arm> <eager>: 0 ready, 1 failed (FAIL_WHY)
vllm_up() { local a=$1 e=$2 d=$OUT/$1 u=$VUNIT-$1 t0 last=0 now o p
    unit_cmd "$a" "$e" "$d" || { FAIL_WHY="unknown arm"; return 1; }
    # pre-launch gate: production must still be down and the GPUs empty, else the window ends (restore) - never run vLLM
    # beside a Strata engine someone else started (docs/bench session, a deploy, a manual start)
    prod_up && { echo "strata.service became $(prod_state) during the window (before the $a start)" > "$OUT/abort.reason"; on_sig "$(cat "$OUT/abort.reason")"; }
    if ! gpus_free 60; then o=$(gpu_apps) || o="nvidia-smi did not answer"; p=
        for x in $o; do own_pid "$x" || p="$p $x($(readlink -f "/proc/$x/exe" 2>/dev/null || echo ?))"; done
        echo "GPUs not free before the $a start: ${p:+foreign$p; }${o//$'\n'/ }" > "$OUT/abort.reason"; on_sig "$(cat "$OUT/abort.reason")"; fi
    systemctl --user reset-failed "$u.service" 2>/dev/null
    echo "===== $(date '+%F %T') start eager=$e" >> "$d/vllm.log"
    printf '%q ' "${UNIT_CMD[@]}" > "$d/cmd.txt"; echo >> "$d/cmd.txt"
    log "  [$a] vLLM start (eager=$e): $(printf '%q ' "${VARGS[@]}" | cut -c1-600)"
    "${UNIT_CMD[@]}" || { FAIL_WHY="systemd-run failed"; return 1; }
    t0=$(date +%s)
    until curl -s -m 5 "$TURL/v1/models" 2>/dev/null | grep -q "\"$SERVED\""; do
        now=$(date +%s)
        systemctl --user is-active -q "$u.service" || { FAIL_WHY="unit ended after $(( now - t0 )) s (result $(systemctl --user show -p Result --value "$u.service"))"; return 1; }
        [ $(( now - t0 )) -gt "$READY_S" ] && { FAIL_WHY="not ready after $READY_S s"; return 1; }
        [ "$now" -ge "$ABORT_TS" ] && { FAIL_WHY="abort point reached while loading"; return 1; }
        if [ $(( now - last )) -ge 60 ]; then last=$now
            log "  [$a] loading $(( now - t0 )) s: VRAM $(vram)MemAvailable $(memav) GiB; $(grep -av '^=====' "$d/vllm.log" | tail -1 | cut -c1-160)"; fi
        sleep 5; done
    READY_AFTER=$(( $(date +%s) - t0 )); return 0; }
vllm_down() { local a=$1 u=$VUNIT-$1
    systemctl --user stop "$u.service" 2>/dev/null; systemctl --user reset-failed "$u.service" 2>/dev/null
    gpus_free 120 || { log "  [$a] GPUs busy after the stop ($(gpu_apps | tr '\n' ' ')): SIGKILL"; systemctl --user kill -s KILL "$u.service" 2>/dev/null; gpus_free 60; }; }
run_arm() { local a=$1 d=$OUT/$1 e=0 left rc dl
    left=$(( ABORT_TS - $(date +%s) ))
    if [ "$left" -lt "$ARM_MIN_S" ]; then log "arm $a: SKIP (${left} s to the abort point < ARM_MIN_S $ARM_MIN_S)"; return 1; fi
    mkdir -p "$d"; DONE_ARMS="$DONE_ARMS $a"
    local l; l=$(limits); log "arm $a: start; power.limit $l W (start $LIM0 W); power $(pwr)"
    smi_csv > "$d/smi-start.csv"; arm_json "$a" "arm=\"$a\"" "power=\"$l\""
    [ -n "$l" ] && [ "$l" != "$LIM0" ] && { log "arm $a: POWER LIMIT CHANGED ($l W, start $LIM0 W): not measuring"; return 1; }
    [ "$(memav)" -ge "$START_AVAIL_GIB" ] || { log "arm $a: MemAvailable $(memav) GiB < START_AVAIL_GIB $START_AVAIL_GIB: not starting vLLM"; return 1; }
    if ! vllm_up "$a" 0; then
        log "arm $a: vLLM not ready: $FAIL_WHY FAIL"; vllm_down "$a"
        if [ "$EAGER_FALLBACK" = 1 ] && grep -aqE 'CUDA out of memory|OutOfMemoryError' "$d/vllm.log" && [ $(( ABORT_TS - $(date +%s) )) -ge "$ARM_MIN_S" ]; then
            e=1; log "arm $a: out-of-memory in vllm.log -> one retry with --enforce-eager"
            vllm_up "$a" 1 || { log "arm $a: --enforce-eager start failed too: $FAIL_WHY FAIL"; arm_json "$a" "fail=\"$FAIL_WHY\"" "eager=true"; vllm_down "$a"; return 1; }
        else arm_json "$a" "fail=\"$FAIL_WHY\""; return 1; fi
    fi
    log "arm $a: ready after $READY_AFTER s (eager=$e); VRAM $(vram)MemAvailable $(memav) GiB"
    grep -aE 'KV cache size:|Maximum concurrency|Available KV cache memory|Model loading took|init engine \(profile|CUDA graph|[Gg]raph capturing finished|out of memory|Marlin|ERROR' "$d/vllm.log" \
        | grep -av '^=====' | cut -c1-300 | tail -20 | sed "s/^/    [$a vllm.log] /" | tee -a "$OUT/window.log" > /dev/null
    smi_csv > "$d/smi-ready.csv"
    arm_json "$a" "ready_s=$READY_AFTER" "eager=$([ $e = 1 ] && echo true || echo false)" "smi_ready=\"$(vram)\""
    dl=$(( ABORT_TS - 10 ))
    step smoke "$a" 600 "$BPY" -I -B "$BENCH" smoke --url "$TURL" --model "$SERVED" --deadline "$dl" --out "$d/smoke.json"
    step decode "$a" ${DECODE_STEP_S:-1800} "$BPY" -I -B "$BENCH" decode --url "$TURL" --model "$SERVED" --deadline "$dl" --levels "$DECODE_LEVELS" \
        --max-tokens "$DECODE_TOKENS" --rounds "$DECODE_ROUNDS" --out "$d/decode.json"
    step prefill "$a" 900 "$BPY" -I -B "$BENCH" prefill --url "$TURL" --model "$SERVED" --deadline "$dl" --sizes "$PREFILL_SIZES" \
        --reps "$PREFILL_REPS" --out "$d/prefill.json"
    step metrics "$a" 60 "$BPY" -I -B "$BENCH" metrics --url "$TURL" --out "$d/metrics.txt"
    smi_csv > "$d/smi-end.csv"; arm_json "$a" "smi_end=\"$(vram)\"" "power_end=\"$(limits)\""
    grep -aE 'Mean acceptance length|SpecDecoding' "$d/vllm.log" | tail -3 | cut -c1-300 | sed "s/^/    [$a vllm.log] /" | tee -a "$OUT/window.log" > /dev/null
    log "arm $a: done; power $(pwr)"
    vllm_down "$a"; rc=0; return $rc; }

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
    for a in $ARMS; do unit_cmd "$a" 0 "\$OUT/$a" && echo "  vLLM $a:  $(printf '%q ' "${UNIT_CMD[@]}")"; done
    echo "  fallback on a CUDA out-of-memory start: the same + --enforce-eager (EAGER_FALLBACK=$EAGER_FALLBACK)"
    restore_cmd $(( START_TS + WINDOW_S + RESTORE_SLACK )); echo "  restore timer: $(printf '%q ' "${RCMD[@]}")"
    guard_cmd '<window PID>'; echo "  guard:         $(printf '%q ' "${GCMD[@]}")"
    arm_timer_cmd "$START_TS"; echo "  --arm for this start time would run: $(printf '%q ' "${ACMD[@]}")"
    echo "  benches: vllm_bench.py smoke | decode --levels $DECODE_LEVELS --max-tokens $DECODE_TOKENS --rounds $DECODE_ROUNDS | prefill --sizes $PREFILL_SIZES --reps $PREFILL_REPS | metrics  (all --url $TURL)"
    ABORT_TS=$(( START_TS + WINDOW_S - RESERVE )); x=$(ts_at "$(date -d "@$START_TS" +%F)" "$LATEST_END"); [ -n "$x" ] && [ "$x" -lt "$ABORT_TS" ] && ABORT_TS=$x
    echo "  timeline for a start at $(date -d "@$START_TS" '+%F %H:%M'): benchmarks abort at $(date -d "@$ABORT_TS" +%H:%M), outage cap $(date -d "@$(( START_TS + WINDOW_S ))" +%H:%M), restore timer $(date -d "@$(( START_TS + WINDOW_S + RESTORE_SLACK ))" +%H:%M)"
    # self-tests (CPU only, nothing started)
    st=0
    ( WINDOW_S=3600 LATEST_END=22:50 EARLIEST_START=07:00; time_gate "$(ts_at 2026-12-05 21:40)" ) && st=1
    ( WINDOW_S=3600 LATEST_END=22:50 EARLIEST_START=07:00; time_gate "$(ts_at 2026-12-05 21:51)" ) || st=$((st + 1))
    ( WINDOW_S=3600 LATEST_END=22:50 EARLIEST_START=07:00; time_gate "$(ts_at 2026-12-05 06:30)" ) || st=$((st + 1))
    [ "$st" = 3 ] && echo "  self-test: time gate (21:40 + 60 min ok, 21:51 + 60 min refused, 06:30 refused): PASS" || fail "self-test: time gate ($st of 3)"
    unit_cmd mtp 0 /x; s=$(printf '%s\n' "${UNIT_CMD[@]}")
    { echo "$s" | grep -qx -- "--port" && echo "$s" | grep -qx 8091 && ! echo "$s" | grep -q 8090 && ! echo "$s" | grep -qi memoryhigh \
        && echo "$s" | grep -qx 'ManagedOOMPreference=none' && echo "$s" | grep -qx -- "$MTP_SPEC"; } \
        && echo "  self-test: vLLM unit: port 8091, no 8090, no MemoryHigh, ManagedOOMPreference=none, MTP spec one argv element: PASS" || fail "self-test: vLLM unit command"
    s=$(own=" "; own_pid $$ && echo own || echo foreign); [ "$s" = foreign ] && echo "  self-test: own_pid flags a process outside vllm-qwen4-* as foreign: PASS" || fail "self-test: own_pid"
    s=$(own=" $$ "; own_pid $$ && echo own || echo foreign); [ "$s" = own ] && echo "  self-test: own_pid accepts a seeded pre-stop production PID: PASS" || fail "self-test: own_pid seed"
    s=; for p in $(gpu_apps); do s=$(own=" "; own_pid "$p" && echo own || echo foreign); [ "$s" = foreign ] || break; done
    [ "${s:-foreign}" = foreign ] && echo "  self-test: a running Strata engine NOT seeded as a pre-stop PID counts as foreign (no exe-path rule): PASS" || fail "self-test: unseeded Strata engine counted as own"
    mkdir -p "$CHK/fakesmi"; printf '#!/bin/sh\nexec sleep 30\n' > "$CHK/fakesmi/nvidia-smi"; chmod +x "$CHK/fakesmi/nvidia-smi"
    s=$(SMI_T=1; PATH="$CHK/fakesmi:$PATH"; t0=$(date +%s); if o=$(gpu_apps); then echo "free[$o]"; else echo busy; fi; echo "$(( $(date +%s) - t0 ))")
    case $(echo $s) in "busy "[0-4]) echo "  self-test: gpu_apps with a hanging nvidia-smi returns busy after the time limit ($(echo $s | cut -d' ' -f2) s): PASS" ;; *) fail "self-test: gpu_apps hang handling ($(echo $s))" ;; esac
    case "$RESTORE_SH" in "timeout -k 5 150 systemctl --user stop"*"timeout -k 5 200 /bin/sh -c"*"timeout -k 2 10 nvidia-smi"*"done'; systemctl --user start strata.service") echo "  self-test: the restore bounds the stop, the GPU wait loop and each nvidia-smi, then starts strata.service unconditionally: PASS" ;; *) fail "self-test: restore not time-bounded" ;; esac
    restore_cmd "$(date +%s)"; printf '%s\n' "${RCMD[@]}" | grep -qx 'ExecStopPost=/usr/bin/systemctl --user start strata.service' && printf '%s\n' "${RCMD[@]}" | grep -qx 'RuntimeMaxSec=600' \
        && echo "  self-test: restore service has RuntimeMaxSec=600 + ExecStopPost start of strata.service: PASS" || fail "self-test: restore service properties"
    case "$RESTORE_SH" in *strata.service*"$VUNIT"*|*"$VUNIT"*strata.service*) echo "  self-test: the restore stops $VUNIT-* and starts strata.service, no window script name in it: PASS" ;; *) fail "self-test: restore command" ;; esac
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
log "window vllm-qwen4 prep: arms $ARMS; vLLM $VLLM_VER; model $MODEL_ID @ ${SNAP:0:12}; power.limit $LIM0 W; $(pwr)"
log "production: production.json -> $PTARGET sha256 $PRODCFG_SHA, exe $(basename "$PEXE"), unit fp $UNIT_FP; MemAvailable $(memav) GiB"
"$BPY" -I -c 'import json,sys; json.dump(dict(zip(sys.argv[2::2], sys.argv[3::2])), open(sys.argv[1], "w"), indent=1)' "$OUT/window.json" \
    vllm_version "$VLLM_VER" model "$MODEL_ID" snapshot "$SNAP" max_model_len "$MAX_MODEL_LEN" max_num_seqs "$MAX_NUM_SEQS" \
    gpu_util "$GPU_UTIL" power_limits "$LIM0" start "$(date '+%F %T')" arms "$ARMS" extra_args "$EXTRA_ARGS"
"$BPY" -I -c 'import json,sys; json.dump(sys.argv[2:], open(sys.argv[1], "w"))' "$OUT/arms.json" $ARMS
cp "$CHK/vllm-help.txt" "$CHK/bench-selftest.txt" "$OUT/" 2>/dev/null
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
log "stopping strata.service"
trap '' INT TERM HUP
systemctl --user stop strata.service
STOPPED=1; T0=$(date +%s)
trap 'on_sig signal' INT TERM HUP
for _ in $(seq 60); do ss -Hltn 'sport = :8090' | grep -q . || break; sleep 2; done
gpus_free 180 || { own=" $PROD_PIDS "; for p in $(gpu_apps); do own_pid "$p" || { echo "foreign GPU process $p" > "$OUT/abort.reason"; on_sig "foreign GPU process $p"; }; done; on_sig "GPUs not free 180 s after the stop"; }
log "production stopped, GPUs free; MemAvailable $(memav) GiB; VRAM $(vram)"
[ "$(memav)" -ge "$START_AVAIL_GIB" ] || on_sig "MemAvailable $(memav) GiB < START_AVAIL_GIB $START_AVAIL_GIB after the stop"
# guardian: time (abort point), heat, host RAM, foreign GPU process, power.limit change -> TERM to this script (restore)
MAIN_ST=$(awk '{print $22}' /proc/$$/stat)
( me=$$; own=" $PROD_PIDS "; hot=0; low=0
  while sleep 15; do why=
    [ "$(date +%s)" -ge "$ABORT_TS" ] && why="clock $(date +%H:%M) passed the abort point $(date -d "@$ABORT_TS" +%H:%M) (LATEST_END $LATEST_END / outage cap)"
    t=$(smi --query-gpu=temperature.gpu --format=csv,noheader,nounits 2>/dev/null | sort -n | tail -1)
    if [ -n "$t" ] && [ "$t" -gt "$MAX_TEMP_C" ]; then hot=$((hot + 15)); else hot=0; fi
    [ "$hot" -ge "$HOT_S" ] && why="a GPU above $MAX_TEMP_C C for $hot s ($t C)"
    m=$(memav); if [ "$m" -lt "$MIN_AVAIL_GIB" ]; then low=$((low + 1)); else low=0; fi
    [ "$low" -ge 2 ] && why="MemAvailable $m GiB < $MIN_AVAIL_GIB GiB"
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
exit 0      # -> EXIT trap: final -> back (restore + health) -> summary

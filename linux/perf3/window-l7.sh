#!/usr/bin/env bash
# GPU A/B window "l7" (Performance3.0, README-l7.md, pre-registered 2026-12-05 before any data of this window): the candidate
# L7 = Strata/engine/strata-212q50-l7-b873f022 (sha256 d6fe7648; branch g3-212-q50-l7, worktree Strata-212q50-l7 = production's
# l6 source 75c2f059 + the l6i log commit 067269c0 + c48fb9eb, 35c77705 (test only), 66f66e3f, b873f022 (review fixes);
# patches linux/patches/v0.2.12-l7/; amended before any data, 2026-12-05: the rebuilt candidate) against production's l6
# binary strata-212q50-l6-75c2f059 (sha c80bb794) on production's l6 config (STRATA_GIVEBACK_MOVE=1 already in it).
# L7 = the l6i log lines ('read cuts', 'give-back split') + STRATA_CHECKS_FREE_DEFER=1 (off by default): main checkpoints a
# request drops and the pool does not keep are destroyed on a bounded background thread ("strata-free"), not on the serve
# thread.  Its lines: 'strata serve: checkpoint drop: where=<cold|giveback|other> main_before= dropped= pooled= deferred=
# sync_freed= serve_ms= zero_ms= queue= site=' (both switch states), 'checkpoint free drain: ...', 'checkpoint free queue
# full: ...', startup 'strata batch: STRATA_CHECKS_FREE_DEFER=1 (...)'.
# A copy of window-l6i.sh (unchanged) with every safety mechanism kept (restore timer, guard service, guardian, watchdog,
# time / power / conflict gates, production health check, tier fingerprint, detached start), and:
#   arms    ARMS "BASE L7OFF L7ON BASE2 L7ON2 L7OFF2 VL7ON HBASE" - all eight mandatory and in this FIXED order (a real run
#           refuses another list; Codex-Astra #23681 / #23682: the second ON / OFF pair in reverse order), each a fresh server
#           BASE / BASE2    production's binary + production.json exactly (timed)
#           L7OFF / L7OFF2  exe -> L7_EXE, same env (timed: the build, switch off)
#           L7ON / L7ON2    exe -> L7_EXE + STRATA_CHECKS_FREE_DEFER=1 (timed: the switch)
#           VL7ON / HBASE   L7ON / BASE + STRATA_STATE_HASH=1 (untimed: the STATE_HASH pair)
#   per timed arm: speed sanity (l6s_giveback_bench.py speed, SPEED_REPS 3), the gb bench l6s_giveback_bench.py run
#           (UNCHANGED: T2 turn / chain + full controls at GB_SIZES "128000,32000" x GB_REPS 5 (+ the priming rep) /
#           GB_FULL_REPS 5, then the sibling cell at SIB_SIZES 32000 x SIB_REPS 5), the message-cut workload diag_bench.py pb
#           (UNCHANGED, PB_RS 12000 x PB_NS 900 x PB_REPS 5, users A/B), then the L7 cell l7_cold_bench.py run (CK_SIZE 128000:
#           a long conversation D read once, then CK_REPS 5 (+ a priming rep) x [A_r = D + turn r (restored: >= 9 main
#           checkpoints), X_r = a never-seen cold read of CK_X_TOKENS 900 ('cold after many checkpoints', Codex-Astra #23676),
#           Y_r = another never-seen cold read right after X_r ('cold after <= 1 checkpoint', the control)])
#   per untimed arm: the gb bench only, GB_VSIZES 32000 x GB_VREPS 1 (+ prime) / GB_VFULL_REPS 2, no sibling (SIB_VREPS 0)
#   the first arm runs the gb bench's early probe (--probe: no turn / chain give-back in the first size -> exit 3, stop)
#   BASE gate (l7_summary.py --base-gate): right after BASE; the l6i gate (>= 1 valid turn / chain / own full per size,
#           sibling and P-B data, MMQ 48/48) + the L7 cell (ALL CK_REPS counted reps valid for the many cell AND the control:
#           A >= 9 checkpoints, X / Y their own cold 500-1500-token prompt lines; amended before any data, 2026-12-05, as l6s's
#           sibling gate) + 0 l6i / l7 lines - else the window stops and gives production back
#   names   unit strata-window-l7, results linux/results/l7-window-<ts>, tier /media/raid0/strata-kvspill-bench/l7,
#           l7-restore.timer / l7-guard.service
#   time    WINDOW_S 5400 (90 min incl. the restore), RESERVE 900 (abort point 75 min, restore timer 85 min; README-l7.md
#           'Time'), plan <= PLAN_MAX_PCT 80 %, the last arm planned to end >= PLAN_SPARE_MIN 120 s before the abort point; the
#           plan scales the benches' estimates by PLAN_SCALE 72 % (the l6 / l6s / l6i windows' BASE gb (+ pb) took 72.1 / 67.3
#           / 68.5 % of the estimate); after BASE, rescale_after_base re-derives it from BASE's real time (floor PLAN_SCALE;
#           amended before any data, 2026-12-05, Gemini-Neon #23700: the floor was 80 %)
#   decision  l7_summary.py summary: (c) identity over the six timed arms + STATE_HASH VL7ON vs HBASE, (drift) BASE vs BASE2,
#           (b'') OFF pooled vs BASE pooled, (b-on) ON pooled vs OFF pooled and BASE pooled, (gain) the cold read after many
#           checkpoints, (log) the L7 + l6i lines, (global) -> '==> decide L7 (l7, STRATA_CHECKS_FREE_DEFER): ...'
# Process-name hazard (window-start-proc-check): other windows / deploys refuse while ANY process has a window-<x>.sh /
# deploy-<x>.sh name in its command line.  So this window is launched through a NEUTRAL SYMLINK (README-l7.md 'Commands'),
# and a real run refuses when its own command line carries such a name (WINDOW_NAME_OK=1 overrides; a dry run reports).
#   dry run:  <neutral link> --dry-run      (checks, configs, plan, self-tests; no GPU, no request to 8090 / 8091, no unit, no post)
#   real run: systemctl --user reset-failed strata-window-l7 2>/dev/null
#             systemd-run --user --unit=strata-window-l7 --collect -p KillMode=mixed -p TimeoutStopSec=1200 \
#                 -p Environment=PATH=/usr/local/cuda-13.0/bin:/usr/local/bin:/usr/bin:/bin \
#                 --setenv=EARLIEST_START=09:00 --setenv=LATEST_END=22:30 /run/user/1000/strata-l7/l7-go.sh
#             journalctl --user -fu strata-window-l7      (a separate call that names no window script)
#   (needs the user's GPU-window approval; coordinate with the docs/bench session first.  Another window - e.g. w200k, queued
#   by strata-w200k-chain - is handled by the existing conflict machinery: this window waits up to CONFLICT_WAIT_S for any
#   strata-window* / *-restore / *-guard / strata-deploy* unit, and its own unit strata-window-l7 holds the chain back)
#   env: L7_EXE, L7_SHA_WANT, DRY_DIR, ARMS, WINDOW_S, RESERVE, ARM_CAP, POWER_WANT, EARLIEST_START, LATEST_END, PLAN_MAX_PCT,
#        PLAN_SPARE_MIN, PLAN_SCALE, CONFLICT_WAIT_S, GB_SIZES, GB_REPS, GB_FULL_REPS, SIB_SIZES, SIB_REPS, GB_VSIZES, GB_VREPS,
#        GB_VFULL_REPS, SIB_VREPS, PB_RS, PB_NS, PB_REPS, PB_USERS, CK_SIZE, CK_REPS, CK_X_TOKENS, CK_TOKENS, CK_PAUSE, GB_PAUSE,
#        GB_HOLD, GB_T1_TOK, GB_B_TOK, GB_B_AFTER, GB_FU_TOK, GB_A_TOK, GB_FB_TOK, SPEED_REPS, SPEED_TOK, BASE_GATE,
#        PRESSURE_ABORT, MIN_DISK_RUN_GIB, MIN_AVAIL_GIB, MAX_TEMP_C, HOT_S, MIN_DISK_GIB, SRV, T_BOOT, T_END, T_SPEED,
#        WINDOW_NAME_OK, WINDOW_ATTACHED_OK
#   results: linux/results/l7-window-<timestamp>/ (window.log, summary.md, <arm>/{config.json,arm.json,gate.json,power.csv,
#            power-load.csv,marks.txt,speed.json,gb.json,pb.json,ck.json,engine.log,server.out,...})
# The l6s / l6 windows' own description of the shared machinery (window-l6s.sh header) applies unchanged: production is
# stopped only after it reports loaded and every GPU process is its engine; it is started again on EVERY exit path (EXIT
# trap, the transient l7-guard.service on a SIGKILL of this script, l7-restore.timer at T0 + WINDOW_S - 300 s); then
# checked healthy (8090/health ok + loaded, production.json unchanged, its engine running with split 12,25,37, unit env /
# drop-ins unchanged = the tier fingerprint).  Guardian every 15 s (temperature, MemAvailable, user@1000 memory pressure,
# disk, production back, a GPU process outside strata-bench.scope, a power.limit change); watchdog at the abort point;
# NIGHT_CUT 23:00 always.  Nothing is sent to 8090 while production is stopped except the restore's health polls; the
# benches refuse any URL but 127.0.0.1:8091.  production.json, strata.service and its drop-ins are only read.  No bare
# 'wait' and no '>(tee)'.  Cost for users: the production stop drops the ~124 GiB RAM conversation cache; the SSD tier
# never restores >= 160K.
set -u
export LC_NUMERIC=C   # awk printf %.3f gave "0,900" under the German locale (q4-lmc start failed 2026-12-05 02:10)
R=/media/raid0/StrataQ38FN; L=$R/linux; C=$L/configs; P3=$L/perf3
URL=http://127.0.0.1:8090; TPORT=8091; PY=$R/Strata/.venv/bin/python
DS=/media/raid0/StrataQ38FN/linux/perf3/decide_summary.py
GBB=/media/raid0/StrataQ38FN/linux/perf3/l6s_giveback_bench.py  # (unchanged: T2 / full cells + the sibling cell with the fixed recipe)
PBB=/media/raid0/StrataQ38FN/linux/perf3/diag_bench.py          # (unchanged: the P-B message-cut workload)
SUM=/media/raid0/StrataQ38FN/linux/perf3/l7_summary.py          # (the l7 rules; imports l6i_summary.py -> l6s_summary.py)
CKB=/media/raid0/StrataQ38FN/linux/perf3/l7_cold_bench.py       # (the L7 cell: cold after many checkpoints + the control)
L6SUM=/media/raid0/StrataQ38FN/linux/perf3/l6i_summary.py       # (unchanged: the l6i lines' parser, used by l7_summary)
PROD_CFG_WANT=$C/T16-212q-v31-prod262r-vision-cpu-l6.json                    # production since 2026-12-05 13:32
PROD_EXE_WANT=$R/Strata/engine/strata-212q50-l6-75c2f059; PROD_EXE_SHA=c80bb794
L7_EXE=${L7_EXE:-$R/Strata/engine/strata-212q50-l7-b873f022}; L7_SHA_WANT=${L7_SHA_WANT:-d6fe7648}   # the L7 binary; its sha256 prefix (a real run refuses any other)
L7_TREE=$R/Strata-212q50-l7; L7_BRANCH=g3-212-q50-l7; L7_PARENT=75c2f059   # L7 sits on production's source (l6)
L7_LOGC=067269c0; L7_TIP=b873f022; L7_NCOMMITS=5                           # the l6i log commit under it; the candidate contains b873f022
                                                                           # (75c2f059..L7 = 5 commits: 067269c0 c48fb9eb 35c77705 66f66e3f b873f022)
L7_SHA_FULL=d6fe7648bfa63c195808c24148a3fe0d784b016631cc4f0303f082e41e6e7c98   # the candidate's full sha256 (= Strata-212q50-l7/build/strata)
SRV=${SRV:-$R/Strata-143-win}; SRV_COMMIT=07322ee1                          # pinned copy of production's server 07322ee1
SPLIT_PROD=12,25,37
HUB=http://192.168.20.119:7420/api/threads/12/messages
DRY=0
while [ $# -gt 0 ]; do
    case $1 in
        --dry-run|--dry) DRY=1; shift ;;
        -h|--help) sed -n '2,/^set -u/p' "$0" | sed '$d'; exit 0 ;;
        *) echo "unknown argument $1 (--dry-run)"; exit 2 ;;
    esac
done
ARMS_FIXED="BASE L7OFF L7ON BASE2 L7ON2 L7OFF2 VL7ON HBASE"    # the pre-registered order (Codex-Astra #23681 / #23682)
ARMS=${ARMS:-$ARMS_FIXED}                                     # all eight mandatory, in this order (a real run refuses another list)
WINDOW_S=${WINDOW_S:-5400}; RESERVE=${RESERVE:-900}           # outage cap incl. the restore (90 min); no step after WINDOW_S - RESERVE
                                                              # (the restore timer 600 s after the abort point)
ARM_CAP=${ARM_CAP:-1200}                                      # per arm hard cap (s); expected times: arm_est
SRV_START_S=${SRV_START_S:-480}                               # a test server that has not loaded by then failed
MEMMAX=${MEMMAX:-224G}                                        # strata-bench.scope, as production's unit
POWER_WANT=${POWER_WANT:-380}                                 # every GPU's power.limit at the start (W), or "any"
EARLIEST_START=${EARLIEST_START:-04:00}; LATEST_END=${LATEST_END:-10:00}   # start >= EARLIEST_START, start + WINDOW_S <= LATEST_END
NIGHT_CUT=23:00                                               # fixed (no env): the night power limit; start + WINDOW_S <= it, no step after it - RESERVE
PLAN_MAX_PCT=${PLAN_MAX_PCT:-80}                             # (time model = the bench's estimates, the arm overheads below)
PLAN_SPARE_MIN=${PLAN_SPARE_MIN:-120}                        # the planned arms must end >= this long before the abort point (a real run refuses less)
PLAN_SCALE=${PLAN_SCALE:-72}                                  # % of the benches' estimates in the plan (l6 / l6s / l6i BASE: 72.1 / 67.3 / 68.5 %)
CONFLICT_WAIT_S=${CONFLICT_WAIT_S:-1800}                      # real run: wait this long for another window to end
MIN_AVAIL_GIB=${MIN_AVAIL_GIB:-24}; MAX_TEMP_C=${MAX_TEMP_C:-85}; HOT_S=${HOT_S:-120}   # guardian
PRESSURE_ABORT=${PRESSURE_ABORT:-40}   # guardian: user@1000 memory.pressure full avg10 >= this on two checks in a row ends the window (oomd kills at 50 %)
UPRESS=/sys/fs/cgroup/user.slice/user-$(id -u).slice/user@$(id -u).service/memory.pressure
MIN_DISK_GIB=${MIN_DISK_GIB:-550}                             # free on the tier's file system at the start (the arms inherit STRATA_CONV_TIER_CAP_GB=500)
MIN_DISK_RUN_GIB=${MIN_DISK_RUN_GIB:-100}                     # guardian: less free on /media/raid0 during the window ends it
SPLIT_MIN_FREE_MIB=${SPLIT_MIN_FREE_MIB:-1100}                # boot gate (logged: production's split, not strict)
KILL_GRACE=${KILL_GRACE:-150}
GB_SIZES=${GB_SIZES:-128000,32000}; GB_REPS=${GB_REPS:-5}; GB_FULL_REPS=${GB_FULL_REPS:-5}   # timed arms: T2 + full cells (n >= 5 per class)
SIB_SIZES=${SIB_SIZES:-32000}; SIB_REPS=${SIB_REPS:-5}       # timed arms: the sibling cell (fixed recipe)
GB_VSIZES=${GB_VSIZES:-32000}; GB_VREPS=${GB_VREPS:-1}; GB_VFULL_REPS=${GB_VFULL_REPS:-2}; SIB_VREPS=${SIB_VREPS:-0}   # untimed VL7ON / HBASE (small: fits the plan)
PB_RS=${PB_RS:-12000}; PB_NS=${PB_NS:-900}; PB_REPS=${PB_REPS:-5}; PB_USERS=${PB_USERS:-2}   # timed arms: the message-cut workload
GB_PAUSE=${GB_PAUSE:-2.0}; GB_HOLD=${GB_HOLD:-0.8}; GB_T1_TOK=${GB_T1_TOK:-64}; GB_B_TOK=${GB_B_TOK:-128}; GB_B_AFTER=${GB_B_AFTER:-0.1}
GB_FU_TOK=${GB_FU_TOK:-32}; GB_A_TOK=${GB_A_TOK:-160}; GB_FB_TOK=${GB_FB_TOK:-16}
SPEED_REPS=${SPEED_REPS:-3}; SPEED_TOK=${SPEED_TOK:-14000}   # timed arms only
GB_COMMON="--pause $GB_PAUSE --hold $GB_HOLD --t1-tokens $GB_T1_TOK --b-tokens $GB_B_TOK --b-after $GB_B_AFTER --fu-tokens $GB_FU_TOK --a-tokens $GB_A_TOK --fb-tokens $GB_FB_TOK"
GB_ARGS_T="$GB_COMMON --sizes $GB_SIZES --reps $GB_REPS --full-reps $GB_FULL_REPS --sib-sizes $(echo $SIB_SIZES | tr ' ' ,) --sib-reps $SIB_REPS"   # timed arms
GB_ARGS_U="$GB_COMMON --sizes $GB_VSIZES --reps $GB_VREPS --full-reps $GB_VFULL_REPS --sib-sizes $(echo $SIB_SIZES | tr ' ' ,) --sib-reps $SIB_VREPS"   # untimed arms
PB_ARGS="--rs $PB_RS --ns $PB_NS --reps $PB_REPS --users $PB_USERS"                          # timed arms (diag_bench.py pb)
CK_SIZE=${CK_SIZE:-128000}; CK_REPS=${CK_REPS:-5}; CK_X_TOKENS=${CK_X_TOKENS:-900}; CK_TOKENS=${CK_TOKENS:-8}; CK_PAUSE=${CK_PAUSE:-1.5}   # timed arms: the L7 cell
CK_ARGS="--size $CK_SIZE --reps $CK_REPS --x-tokens $CK_X_TOKENS --tokens $CK_TOKENS --pause $CK_PAUSE --hold $GB_HOLD"   # (l7_cold_bench.py run)
BASE_GATE=${BASE_GATE:-1}
SMIQ=index,power.limit,power.draw,temperature.gpu,clocks.sm,memory.used,memory.free,utilization.gpu,clocks_event_reasons.active
STAMP=$(date +%Y%m%d-%H%M%S); TAG=l7$(date +%m%d%H%M)       # TAG: prompt key (same for every arm)
DRY_DIR=${DRY_DIR:-$L/results/l7-dryrun}                       # (a dry run's temp dir lives here, removed on exit)
if [ "$DRY" = 1 ]; then mkdir -p "$DRY_DIR"; OUT=$(mktemp -d "$DRY_DIR/dry.XXXXXX"); else OUT=$L/results/l7-window-$STAMP; fi
TIER=/media/raid0/strata-kvspill-bench/l7                     # (other windows' tier dirs: never shared)
RUNIT=l7-restore; GUNIT=l7-guard
for v in $(compgen -e | grep '^STRATA_'); do unset "$v"; done   # nothing of ours from the calling shell
STOPPED=0; ARMED=0
ME_START=$(ps -o lstart= -p $$ 2>/dev/null)                    # (the watchdog / guardian kill only this process, not a reused PID)
trap 'echo "window aborted before production was stopped"; exit 1' INT TERM HUP
trap final EXIT

[ "$TPORT" != 8090 ] || { echo "the test port must never be 8090"; exit 1; }
log() { if [ -d "$OUT" ]; then echo "[$(date +%T)] $*" | tee -a "$OUT/window.log"; else echo "[$(date +%T)] $*"; fi; }
post() {   # AITalk hub thread 12, best effort (dry run: printed only)
    if [ "$DRY" = 1 ]; then echo "  [hub post, not sent] $(echo "$1" | head -c 300)"; return 0; fi
    python3 -I -c 'import json,sys;print(json.dumps({"sender":"Claude-Strata","content":sys.argv[1]}))' "$1" |
        curl -sS -m 10 -X POST -H 'Content-Type: application/json' --data-binary @- -o /dev/null "$HUB" 2>/dev/null || true; }
gpu_apps() { nvidia-smi --query-compute-apps=pid --format=csv,noheader; }
# "own" GPU process = a process inside strata-bench.scope's cgroup (the test server and its engine), never by exe path:
# production's engine runs the same $R/Strata/... binaries, and one started by another actor must count as foreign
OWN_CG=${OWN_CG:-strata-bench.scope}
cg_of() { sed -n 's#^0::##p' "/proc/$1/cgroup" 2>/dev/null; }
gpu_pid_check() { local p=$1 c; case "$own" in *" $p "*) return 0 ;; esac
    c=$(cg_of "$p")
    if [ -z "$c" ]; then sleep 2; c=$(cg_of "$p")
        [ -z "$c" ] && { ps -p "$p" > /dev/null 2>&1 || return 0; c="unreadable cgroup, user $(ps -o user= -p "$p" 2>/dev/null | tr -d ' '), $(ps -o comm= -p "$p" 2>/dev/null)"; }
    fi
    case "$c" in */"$OWN_CG"|*/"$OWN_CG"/*) own="$own$p "; return 0 ;; esac
    why="foreign GPU process $p (cgroup $c, exe $(readlink -f "/proc/$p/exe" 2>/dev/null))"; }
# prod_back: production (strata.service) is up again while the window holds the GPUs - prints why, returns 0.  The 8090
# listener counts only once $OUT/prod.down exists (written after the stop's listener wait).
prod_back() { local st; st=$(systemctl --user is-active strata.service 2>/dev/null)
    case $st in active|activating|reloading|deactivating) echo "strata.service is $st again during the window"; return 0 ;; esac
    [ -e "$OUT/prod.down" ] && ss -Hltn 'sport = :8090' 2>/dev/null | grep -q . && { echo "a listener on 8090 during the window"; return 0; }
    return 1; }
upress() { awk '$1 == "some" {split($2, a, "="); s = a[2]} $1 == "full" {split($2, b, "="); f = b[2]} END {printf "%s/%s", s, f}' "$UPRESS" 2>/dev/null; }
upress_full() { awk '$1 == "full" {split($2, b, "="); printf "%d", b[2]}' "$UPRESS" 2>/dev/null; }
diskfree() { df -BG --output=avail /media/raid0 2>/dev/null | tail -1 | tr -dc 0-9; }
vram() { nvidia-smi --query-gpu=index,memory.used,memory.free --format=csv,noheader | tr '\n' ';'; }
pwr() { nvidia-smi --query-gpu=index,power.limit,power.draw,temperature.gpu,clocks.sm,clocks_event_reasons.active --format=csv,noheader,nounits 2>/dev/null |
        awk -F', *' '{printf "G%s %s W limit / %s W / %s C / %s MHz / reasons %s; ", $1, $2, $3, $4, $5, $6}'; }
limits() { nvidia-smi --query-gpu=power.limit --format=csv,noheader,nounits 2>/dev/null |   # nothing unless 4 numeric readings
    LC_ALL=C awk '$1 ~ /^[0-9]+([.][0-9]+)?$/ {s = s sprintf("%d ", $1 + 0.5); n++} END {if (n == 4) printf "%s", s}'; }
free_gpus() { local i p c; for i in $(seq 45); do [ -z "$(gpu_apps)" ] && return 0; sleep 2; done
    for p in $(gpu_apps); do c=$(cg_of "$p")            # only test-server processes (strata-bench.scope), never production's
        case "$c" in */"$OWN_CG"|*/"$OWN_CG"/*) kill "$p" ;; esac; done
    for i in $(seq 30); do [ -z "$(gpu_apps)" ] && return 0; sleep 2; done; return 1; }
prod_loaded() { curl -s -m 3 "$URL/health" | grep -q '"loaded": *true'; }
prod_ok() { local h; h=$(curl -s -m 5 "$URL/health"); echo "$h" | grep -q '"status": *"ok"' && echo "$h" | grep -q '"loaded": *true'; }
start_prod() { log "starting production as before (production.json -> $(readlink "$C/production.json"))"
    systemctl --user start strata.service; local t0; t0=$(date +%s)
    until prod_loaded; do
        systemctl --user is-active -q strata.service || { log "strata.service died during the start FAIL"; return 1; }
        [ $(( $(date +%s) - t0 )) -gt 900 ] && { log "production start timeout FAIL"; return 1; }; sleep 5; done
    log "production loaded after $(( $(date +%s) - t0 )) s: $(curl -s -m 5 "$URL/health" | cut -c1-200)"; }
bench_down() { systemctl --user stop strata-bench.scope 2>/dev/null; systemctl --user reset-failed strata-bench.scope 2>/dev/null
    free_gpus || log "GPUs busy after $1"; }
disarm_restore() { systemctl --user stop "$RUNIT.timer" 2>/dev/null
    systemctl --user reset-failed "$RUNIT.timer" "$RUNIT.service" 2>/dev/null; }
arm_restore() {   # an independent backstop outside this process: starts production at $1 even after a SIGKILL
    disarm_restore
    systemd-run --user --quiet --unit="$RUNIT" --on-calendar="$(date -d "@$1" '+%F %T')" \
        --timer-property=AccuracySec=1s /bin/sh -c 'systemctl --user stop strata-bench.scope; rm -rf -- /media/raid0/strata-kvspill-bench/l7; systemctl --user start strata.service' \
        && systemctl --user is-active -q "$RUNIT.timer"; }
disarm_guard() { systemctl --user stop "$GUNIT.service" 2>/dev/null; systemctl --user reset-failed "$GUNIT.service" 2>/dev/null; }
arm_guard() {   # restores production within seconds when this script dies without its EXIT trap (SIGKILL, OOM kill)
    disarm_guard
    systemd-run --user --quiet --collect --unit="$GUNIT" /bin/sh -c 'tail --pid="$1" -f /dev/null
        g=$(cat "$2" 2>/dev/null); [ -n "$g" ] && [ "$(ps -o comm= -p "$g" 2>/dev/null)" = timeout ] && /bin/kill -s KILL -- "-$g"
        systemctl --user stop strata-bench.scope; rm -rf -- /media/raid0/strata-kvspill-bench/l7; systemctl --user start strata.service' sh "$$" "$OUT/step.pgid" || return 1
    sleep 2; systemctl --user is-active -q "$GUNIT.service"; }
unit_fp() { { systemctl --user show strata.service -p Environment -p DropInPaths --value 2>/dev/null
              systemctl --user show strata.service -p ExecStart --value 2>/dev/null | grep -oE '(path|argv\[\])=[^;}]*'
              for f in $(systemctl --user show strata.service -p DropInPaths --value 2>/dev/null); do cat "$f" 2>/dev/null; done; } | sha256sum | cut -c1-16; }
# me_alive: this script (PID $$ with its own start time) still runs - the watchdog / guardian never signal a reused PID
me_alive() { [ -n "$ME_START" ] && [ "$(ps -o lstart= -p "$1" 2>/dev/null)" = "$ME_START" ]; }
# ts_at <YYYY-MM-DD> <HH:MM>: epoch, or nothing
ts_at() { date -d "$1 $2" +%s 2>/dev/null; }
# time_gate <start epoch>: 0 when start >= EARLIEST_START and start + WINDOW_S <= LATEST_END of that day ('none' = no bound)
# and, always, start + WINDOW_S <= NIGHT_CUT (23:00) of that day
time_gate() { local s=$1 day lim early night; day=$(date -d "@$s" +%F)
    night=$(ts_at "$day" "$NIGHT_CUT"); [ -n "$night" ] || { TG_WHY="NIGHT_CUT $NIGHT_CUT does not parse"; return 1; }
    [ $(( s + WINDOW_S )) -le "$night" ] || { TG_WHY="start $(date -d "@$s" '+%F %H:%M') + WINDOW_S $(( WINDOW_S / 60 )) min (incl. the restore) ends $(date -d "@$(( s + WINDOW_S ))" '+%F %H:%M'), after $NIGHT_CUT (night power limit, always enforced); latest start $(date -d "@$(( night - WINDOW_S ))" +%H:%M)"; return 1; }
    if [ "$EARLIEST_START" != none ]; then early=$(ts_at "$day" "$EARLIEST_START")
        [ -n "$early" ] || { TG_WHY="EARLIEST_START $EARLIEST_START does not parse"; return 1; }
        [ "$s" -ge "$early" ] || { TG_WHY="start $(date -d "@$s" '+%F %H:%M') before EARLIEST_START $EARLIEST_START"; return 1; }; fi
    if [ "$LATEST_END" != none ]; then lim=$(ts_at "$day" "$LATEST_END")
        [ -n "$lim" ] || { TG_WHY="LATEST_END $LATEST_END does not parse"; return 1; }
        [ $(( s + WINDOW_S )) -le "$lim" ] || { TG_WHY="start $(date -d "@$s" '+%F %H:%M') + WINDOW_S $(( WINDOW_S / 60 )) min (incl. the restore) ends $(date -d "@$(( s + WINDOW_S ))" +%H:%M), after LATEST_END $LATEST_END; latest start $(date -d "@$(( lim - WINDOW_S ))" +%H:%M)"; return 1; }; fi
    TG_WHY="start $(date -d "@$s" '+%F %H:%M'), outage cap ends $(date -d "@$(( s + WINDOW_S ))" +%H:%M) (EARLIEST_START $EARLIEST_START, LATEST_END $LATEST_END, night cut $NIGHT_CUT)"; return 0; }
# end_ts: the abort point (no step starts after it): T0 + WINDOW_S - RESERVE, earlier when LATEST_END - RESERVE or
# NIGHT_CUT - RESERVE (always) is
end_ts() { local e=$(( T0 + WINDOW_S - RESERVE )) x
    if [ "$LATEST_END" != none ]; then x=$(ts_at "$(date -d "@$T0" +%F)" "$LATEST_END"); [ -n "$x" ] && [ $(( x - RESERVE )) -lt "$e" ] && e=$(( x - RESERVE )); fi
    x=$(ts_at "$(date -d "@$T0" +%F)" "$NIGHT_CUT"); [ -n "$x" ] && [ $(( x - RESERVE )) -lt "$e" ] && e=$(( x - RESERVE ))
    echo "$e"; }

STEP_PID=; WD=; GD=; BACK_DONE=0; T0=$(date +%s); PROD_HEALTH=unknown; DONE_ARMS=; STEP_KEEP=0; LIM0=
back() { [ "$BACK_DONE" = 1 ] && return 0; BACK_DONE=1; trap '' INT TERM HUP
    [ -n "$WD" ] && { pkill -P "$WD" 2>/dev/null; kill "$WD" 2>/dev/null; }
    [ -n "$GD" ] && { pkill -P "$GD" 2>/dev/null; kill "$GD" 2>/dev/null; }
    if [ -n "$STEP_PID" ] && kill -0 "$STEP_PID" 2>/dev/null; then
        kill -INT -- -"$STEP_PID" 2>/dev/null || kill -INT "$STEP_PID" 2>/dev/null
        for _ in $(seq 30); do kill -0 "$STEP_PID" 2>/dev/null || break; sleep 1; done
        kill -KILL -- -"$STEP_PID" 2>/dev/null; fi
    [ "$STOPPED" = 1 ] || return 0
    bench_down end
    if start_prod || { log "production start failed: one more try"; systemctl --user restart strata.service; start_prod; }; then
        disarm_restore; disarm_guard; log "$RUNIT.timer and $GUNIT.service removed"
    else log "PRODUCTION DID NOT COME BACK - check strata.service now ($RUNIT.timer and $GUNIT.service left armed)"; fi
    local P PE PC NOWCFG NOWFP ok=0; P=$(systemctl --user show -p MainPID --value strata.service)
    PE=$(for c in $(pgrep -P "$P" 2>/dev/null); do readlink "/proc/$c/exe"; done | tr '\n' ' ')
    PC=$(for c in $(pgrep -P "$P" 2>/dev/null); do tr '\0' ' ' < "/proc/$c/cmdline"; echo; done | grep -o -- "--layer-split[ =][0-9,]*" | head -1)
    NOWCFG=$(sha256sum "$(readlink -f "$C/production.json")" | cut -c1-16); NOWFP=$(unit_fp)
    prod_ok && [ "$NOWCFG" = "$PRODCFG_SHA" ] && [ "$NOWFP" = "$UNIT_FP" ] && echo "$PE" | grep -q "$(basename "$PEXE")" \
        && echo "$PC" | grep -q -- "$SPLIT_PROD" && ok=1
    PROD_HEALTH=$([ $ok = 1 ] && echo ok || echo NOT-OK)
    log "    [prod] ==> health $(curl -s -m 5 "$URL/health" | cut -c1-120), production.json sha256 $NOWCFG (at the start $PRODCFG_SHA), unit env/drop-ins $NOWFP (at the start $UNIT_FP), engine running: ${PE:-?} ${PC:-no --layer-split}: $([ $ok = 1 ] && echo PASS || echo FAIL)"
    log "power after the window: $(pwr)"
    rm -rf -- "$TIER"
    local OUTAGE=$(( $(date +%s) - T0 ))
    log "window done after $(( OUTAGE / 60 )) min of production outage (counted from before the stop; cap $(( WINDOW_S / 60 )) min incl. the restore): $([ "$OUTAGE" -le "$WINDOW_S" ] && echo "within the cap" || echo "OVER THE CAP by $(( (OUTAGE - WINDOW_S) / 60 )) min WARN")"; }
# verdict_lines: the lines of the closing hub post - production's health, the verdict, every decision line of the summary
# ((c) identity / hash, (drift) / (b'') / (b-on) per class, (gain), (log), (global)), any other INCONCLUSIVE / FAIL line, the
# window's SKIP / TIMEOUT / guardian / gate lines (l7: up to 160 lines - three judged lines per class)
verdict_lines() { { grep -E '\[prod\] ==>' "$OUT/window.log"; grep -E '^==> decide' "$OUT/summary.md"
                    grep -E '^==> \((c|b[^)]*|drift|gain|log|global)\)|^==> [^ ]+ .*(INCONCLUSIVE|FAIL)$' "$OUT/summary.md" | grep -v '^==> decide'
                    grep -E 'step [^ ]+: (SKIP|TIMEOUT)|did not load|POWER LIMIT|guardian:|BASE gate failed|early probe|MMQ in place|OVER THE CAP' "$OUT/window.log"; } 2>/dev/null |
                  sed 's/^\[[0-9:]*\] *//' | awk '!seen[$0]++' | vshort | head -160; }
# vshort: a line longer than 240 characters keeps its first 180 and its last 55 (the trailing status word PASS / FAIL /
# INCONCLUSIVE / INFO and what leads up to it) with ' ... ' between: the middle is shortened, never the verdict word
# (amended before any data, round 4, 2026-12-05: 'cut -c1-240' cut it off)
vshort() { awk '{ if (length($0) > 240) $0 = substr($0, 1, 180) " ... " substr($0, length($0) - 54); print }'; }
final() {
    if [ "$STOPPED" != 1 ]; then
        if [ "$ARMED" = 1 ]; then disarm_restore; disarm_guard; echo "$RUNIT.timer / $GUNIT.service disarmed (production was not stopped)"; fi
        [ "$DRY" = 1 ] && rm -rf -- "$OUT"
        return 0; fi
    back
    summarize
    local v; v=$(verdict_lines)
    post "**GPU-Messfenster l7 ($(basename "$L7_EXE"): STRATA_CHECKS_FREE_DEFER - verworfene Checkpoints werden im Hintergrund freigegeben) beendet ($(date +%H:%M)), Produktion: $(systemctl --user is-active strata.service), Health: $PROD_HEALTH.** Ergebnisse: $OUT/summary.md
\`\`\`
${v:-keine Urteilszeilen - siehe $OUT/window.log}
\`\`\`"; }
on_sig() { log "window aborted: ${1:-signal}$([ -s "$OUT/abort.reason" ] && echo " ($(cat "$OUT/abort.reason"))")"; exit 130; }
left() { echo $(( $(end_ts) - $(date +%s) )); }
# step <name> <expected s> <cap s> <cmd...> (as window-l1a.sh): skipped when the expected time (+ STEP_KEEP) no longer fits
step() { local name=$1 est=$2 limit=$3; shift 3; local l rc lim; l=$(( $(left) - STEP_KEEP ))
    if [ "$l" -lt "$est" ]; then log "step $name: SKIP (needs ~${est} s, ${l} s left in the window$([ "$STEP_KEEP" -gt 0 ] && echo " after ${STEP_KEEP} s kept for BASE2"))"; echo skip > "$OUT/rc_$name"; return 1; fi
    [ "$limit" -gt "$l" ] && limit=$l
    if [ "$STEP_KEEP" -gt 0 ] && [ "$limit" -gt $(( l - KILL_GRACE )) ]; then
        limit=$(( l - KILL_GRACE )); [ "$limit" -lt "$est" ] && limit=$est; fi
    lim=$(limits)
    log "step $name: start (expected ~${est} s, cap ${limit} s); VRAM (index, used, free): $(vram); power: $(pwr)"
    [ -z "$lim" ] || [ "$lim" = "$LIM0" ] || log "step $name: POWER LIMIT CHANGED: now $lim W, at the window start $LIM0 W - this arm is not comparable WARN"
    ARM_DEADLINE=$(( $(date +%s) + limit - 20 )) timeout -s INT -k 120 "$limit" bash -c '"$@"' "$name" "$@" > "$OUT/$name.txt" 2>&1 < /dev/null &
    STEP_PID=$!; echo "$STEP_PID" > "$OUT/step.pgid"; wait "$STEP_PID"; rc=$?; STEP_PID=; : > "$OUT/step.pgid"
    echo $rc > "$OUT/rc_$name"
    [ $rc -eq 124 ] && log "step $name: TIMEOUT after ${limit} s FAIL"
    grep -aE '^==>' "$OUT/$name.txt" | cut -c1-700 | sed "s/^/    [$name] /" >> "$OUT/window.log"
    grep -aE '^==>' "$OUT/$name.txt" | cut -c1-700 | sed "s/^/    [$name] /"
    log "step $name: exit $rc"
    bench_down "$name"
    case $name in arm_*) rm -rf -- "${TIER:?}/${name#arm_}" ;; esac
    return $rc; }

# ---- the plan of one arm (main shell and step shell) ---------------------------------------------------------------------
inl() { case " $2 " in *" $1 "*) return 0 ;; esac; return 1; }
untimed() { case $1 in VL7ON|HBASE) return 0 ;; esac; return 1; }
gb_args() { if untimed "$1"; then echo "$GB_ARGS_U"; else echo "$GB_ARGS_T"; fi; }
gb_est() { if untimed "$1"; then echo "$GB_EST_U"; else echo $(( GB_EST_T + PB_EST + CK_EST )); fi; }   # timed: gb + the P-B workload + the L7 cell
# arm overheads (s; measured 2026-12-05 in the l6 / l6s windows: server start to loaded 81-128 s, end of gb to the next arm
# 22-32 s, a 3-rep speed step 9-11 s (l6: 9 / 9 / 9 / 11 s)): boot 130, end 40, speed 15 (timed arms only; 0 with SPEED_REPS=0)
# (amended before any data, 2026-12-05: speed 25 -> 15, still 4 s above the slowest measured step; with 25 the n >= 5 plan
#  ends 105 s before the abort point, below PLAN_SPARE_MIN)
T_BOOT=${T_BOOT:-130}; T_END=${T_END:-40}; T_SPEED=${T_SPEED:-$([ "$SPEED_REPS" -gt 0 ] && echo 15 || echo 0)}
EST_SCALE=$PLAN_SCALE                          # % applied to the gb (+ pb + ck) estimate: PLAN_SCALE (72) in the plan; re-derived from
                                               # BASE's real time after BASE (rescale_after_base, floor PLAN_SCALE - amended before any
                                               # data, 2026-12-05, Gemini-Neon #23700: a floor of 80 % above the plan's 72 % would skip
                                               # planned arms although BASE ran as planned)
arm_est() { echo $(( T_BOOT + T_END + $(untimed "$1" && echo 0 || echo "$T_SPEED") + 5 + $(gb_est "$1") * EST_SCALE / 100 )); }

# ---- what one arm runs (exported: step runs it under timeout through bash -c) ------------------------------------------
tup() { curl -s -m 3 "http://127.0.0.1:$TPORT/health" | grep -q '"loaded": *true'; }
bench_cg() { local cg; cg=$(systemctl --user show -p ControlGroup --value strata-bench.scope 2>/dev/null); [ -n "$cg" ] && echo "/sys/fs/cgroup$cg"; }
rss_peak() { local cg; cg=$(bench_cg)
    if [ -n "$cg" ] && [ -r "$cg/memory.peak" ]; then
        echo "$(awk '{printf "%.2f", $1 / 1073741824}' "$cg/memory.peak") / $(awk '{printf "%.2f", $1 / 1073741824}' "$cg/memory.current")"
    else echo "?"; fi; }
bench_reclaim() { local cg k=$((8 << 30)) st=$((8 << 30)) f0 f a n; cg=$(bench_cg) || return 0; [ -f "$cg/memory.reclaim" ] || return 0
    fl() { awk '/^(active|inactive)_file /{s+=$2} END{print s+0}' "$cg/memory.stat"; }
    f0=$(fl); for n in $(seq 16); do f=$(fl); [ "$f" -le "$k" ] && break; a=$((f - k)); [ "$a" -gt "$st" ] && a=$st
        echo "$a" > "$cg/memory.reclaim" 2>/dev/null; done
    echo "file LRU $((f0 >> 30)) -> $(( $(fl) >> 30 )) GiB"; }
smi_rows() { local t; t=$(date +%s)
    nvidia-smi --query-gpu="$SMIQ" --format=csv,noheader,nounits 2>/dev/null | tr -d ' ' | sed "s/^/$t,$1,/"; }
mark() { echo "$(date +%s) $2" >> "$OUT/$1/marks.txt"; smi_rows "$2" >> "$OUT/$1/power.csv"; }
# mmq_check <engine.log>: 0 when the last 'reads resident experts in place' line says 48 of 48; prints that line's tail
mmq_check() { local x; x=$(grep -aoE 'reads resident experts in place.*: [0-9]+ of [0-9]+ layers' "$1" 2>/dev/null | tail -1)
    echo "${x:-no 'reads resident experts in place' line}"; case $x in *": 48 of 48 layers") return 0 ;; esac; return 1; }
gate_fix() { python3 - "$@" <<'PYEOF'
import csv, json, sys
arm, p, up, plc = sys.argv[1], sys.argv[2], sys.argv[3] == "1", sys.argv[4]
try:
    g = json.load(open(p))
except (OSError, ValueError):
    g = {"arm": arm, "verdict": "FAIL", "why": ["no gate.json from decide_summary gate"]}
why = g.setdefault("why", []); add = []
lm = {}
try:
    for r in csv.reader(open(plc)):
        if len(r) >= 9:
            try:
                lm[int(r[2])] = min(lm.get(int(r[2]), 1 << 30), int(float(r[8])))
            except ValueError:
                pass
except OSError:
    pass
g["load_min"] = [lm.get(i) for i in range(4)] if lm else None
if not up:
    add.append("server/engine did not load (see server.out)")
if add:
    why += add; g["verdict"] = "FAIL"; g["gate_fix"] = add
    print(f"==> {arm}: gate amended: {'; '.join(add)} FAIL")
json.dump(g, open(p, "w"), indent=1)
PYEOF
}
srv_up() { local a=$1 d=$OUT/$1 sdir t0 x; sdir=$(sed -n 's/^SERVER_DIR=//p' "$d/server.env")
    systemctl --user stop strata-bench.scope 2>/dev/null; systemctl --user reset-failed strata-bench.scope 2>/dev/null
    rm -rf -- "${TIER:?}/$a"; mkdir -p "$TIER/$a"; : > "$d/engine.log"
    local rt=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
    ( cd "$sdir" && ulimit -n 65536 && exec env -i HOME="$HOME" USER="$(id -un)" LOGNAME="$(id -un)" SHELL=/bin/bash \
        LANG="${LANG:-de_DE.UTF-8}" XDG_RUNTIME_DIR="$rt" DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=$rt/bus}" \
        PATH=/usr/local/cuda-13.0/bin:/usr/bin:/bin $(grep '^STRATA_' "$d/server.env") \
        systemd-run --user --scope --unit=strata-bench -p MemoryMax="$MEMMAX" -p MemorySwapMax=0 \
        "$PY" "$sdir/serve/server.py" --engine strata --config "$d/config.json" --port "$TPORT" --host 127.0.0.1 ) \
        > "$d/server.out" 2>&1 < /dev/null &
    sleep 5; t0=$(date +%s)
    until tup; do
        systemctl --user is-active -q strata-bench.scope || { echo "==> $a: the test server died during its start FAIL"; tail -20 "$d/server.out"; return 1; }
        x=$(grep -ahoE 'the engine ended before it was ready[^(]*' "$d/engine.log" 2>/dev/null | head -1)
        [ -z "$x" ] && x=$(grep -ahoE 'the engine exited before it was ready|did not report READY within [0-9]+ s|the engine did not start \(try [0-9]+|starting again without a drafter|starting again with the MTP' "$d/server.out" 2>/dev/null | head -1)
        [ -n "$x" ] && { echo "==> $a: the engine did not load as configured ($x) after $(( $(date +%s) - t0 + 5 )) s: not waiting any longer FAIL"; tail -5 "$d/engine.log"; return 1; }
        [ $(( $(date +%s) - t0 )) -gt "$SRV_START_S" ] && { echo "==> $a: test server start timeout (${SRV_START_S} s) FAIL"; tail -5 "$d/engine.log"; return 1; }; sleep 5; done
    echo "==> $a: test server loaded after $(( $(date +%s) - t0 + 5 )) s ($(curl -s -m 3 "http://127.0.0.1:$TPORT/health" | cut -c1-120)) INFO"
    local cg p lim; cg=$(bench_cg); p=$(head -1 "$cg/cgroup.procs" 2>/dev/null)
    lim=$(awk '/^Max open files|^Max locked memory/ {print $(NF-2)}' "/proc/${p:-0}/limits" 2>/dev/null | tr '\n' ' ')
    { echo "pid $p limits (nofile memlock): $lim"; echo "production: $PROD_LIMITS"; tr '\0' '\n' < "/proc/${p:-0}/environ" 2>/dev/null | cut -c1-200; } > "$d/server.limits-env"
    echo "==> $a: server limits nofile/memlock $lim (production $PROD_LIMITS) $([ "$lim" = "$PROD_LIMITS" ] && echo INFO || echo WARN)"
    echo "==> $a: reclaim after load: $(bench_reclaim) INFO"; }
fits() { [ $(( ${ARM_DEADLINE:-0} - $(date +%s) )) -ge "$1" ]; }
arm_run() { local a=$1 d=$OUT/$1 rc=0 x up=1 SP= cap m
    mark "$a" boot
    ( while :; do ph=$(tail -1 "$d/marks.txt" 2>/dev/null | cut -d' ' -f2)
        if [ "$ph" = boot ]; then smi_rows load >> "$d/power-load.csv"; sleep 5
        else smi_rows "$ph" >> "$d/power.csv"; sleep 30; fi; done ) &
    SP=$!; trap 'kill '"$SP"' 2>/dev/null' EXIT
    srv_up "$a" || up=0
    "$PY" -I "$DS" gate --log "$d/engine.log" --arm "$a" --split "$(cat "$d/split")" --min-free "$SPLIT_MIN_FREE_MIB" --out "$d/gate.json"
    gate_fix "$a" "$d/gate.json" "$up" "$d/power-load.csv"
    if [ "$up" = 0 ]; then
        echo "==> $a: the server / engine did not load: not measured FAIL"; mark "$a" end; sleep 2; systemctl --user stop strata-bench.scope; return 1; fi
    [ "$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("verdict"))' "$d/gate.json" 2>/dev/null)" = PASS ] \
        || echo "==> $a: boot gate failed on production's split: logged only, the arm is measured WARN"
    # the engine as configured: its env from /proc (the variables this window is about)
    x=$(tr '\0' '\n' < "/proc/$(pgrep -f "$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["exe"])' "$d/config.json")" | head -1)/environ" 2>/dev/null | grep -E '^STRATA_(SLOT_GIVEBACK_|GIVEBACK_|STATE_HASH|SLOT_COPY_DIRECT=|PARK_CKPT_CANCEL=|CKPT_POOL|CHECKS_FREE_DEFER)' | tr '\n' ' ')
    echo "==> $a: engine env: ${x:-not readable} INFO"
    echo "==> $a: temperatures at the start (C) $(nvidia-smi --query-gpu=index,temperature.gpu,clocks.sm --format=csv,noheader,nounits 2>/dev/null | awk -F', *' '{printf "G%s %s C %s MHz; ", $1, $2, $3}') INFO"
    m=$(mmq_check "$d/engine.log") && echo "==> $a: MMQ in place at boot: $m PASS"
    mark "$a" speed
    if [ "${SPEED_REPS:-0}" -gt 0 ] && ! untimed "$a"; then   # timed arms only (the summary: within 15 % of BASE)
        timeout -s INT -k 30 300 "$PY" -I -B "$GBB" speed --url "http://127.0.0.1:$TPORT" --label "$a" --speed-reps "$SPEED_REPS" \
            --speed-tokens "$SPEED_TOK" --out "$d/speed.json" > "$d/speed.txt" 2>&1 || { x=$?; echo "==> $a speed: exit $x (see $d/speed.txt) WARN"; }
        grep -a '^==>' "$d/speed.txt" | sed "s/^==> /==> $a /"
    else echo "==> $a speed: not run ($(untimed "$a" && echo "untimed arm" || echo "SPEED_REPS=0")) INFO"; fi
    # lesson 2026-12-05 (a build without STRATA_ORCA_Q4KS_MMQ reads 15 of 48 layers in place): not 48 of 48 -> not measured
    if ! m=$(mmq_check "$d/engine.log"); then
        echo "==> $a: MMQ in place: $m (want 48 of 48 layers): the arm is not measured FAIL"
        mark "$a" end; sleep 2; systemctl --user stop strata-bench.scope; return 4; fi
    tup || { echo "==> $a: the test server is gone before gb FAIL"; mark "$a" end; systemctl --user stop strata-bench.scope; return 1; }
    mark "$a" gb
    # (timed arms: the P-B workload's and the L7 cell's expected times are kept after gb)
    cap=$(( ARM_DEADLINE - $(date +%s) - T_END - $(untimed "$a" && echo 0 || echo $(( PB_EST + CK_EST ))) )); [ "$cap" -lt 60 ] && cap=60
    timeout -s INT -k 30 "$cap" "$PY" -I -B "$GBB" run --url "http://127.0.0.1:$TPORT" --run-id "$TAG" --label "$a" \
        --engine-log "$d/engine.log" --out "$d/gb.json" --deadline "$(( $(date +%s) + cap - 10 ))" $(gb_args "$a") \
        $([ "$a" = "$PROBE_ARM" ] && echo --probe) > "$d/gb.txt" 2>&1 \
        || { x=$?; rc=1; echo "==> $a gb: exit $x$([ $x = 124 ] && echo " (timeout ${cap} s; partial results kept)")$([ $x = 3 ] && echo " (early probe failed: no turn / chain give-back of its class in the first size's reps)") (see $d/gb.txt) FAIL"; }
    grep -a '^==>' "$d/gb.txt" | sed "s/^==> /==> $a /"
    # the message-cut workload (timed arms): diag_bench.py pb, unchanged - D(u,R) + a re-rendered assistant answer + a tool
    # message: the engine cuts the read at the tool message ('read cuts' line with a 'message' part in the l7 binary too)
    if ! untimed "$a" && ! grep -qa 'early probe failed\|probe failed' "$d/gb.txt"; then
        mark "$a" pb
        cap=$(( ARM_DEADLINE - $(date +%s) - T_END - CK_EST )); [ "$cap" -lt 30 ] && cap=30
        if tup; then
            timeout -s INT -k 30 "$cap" "$PY" -I -B "$PBB" pb --url "http://127.0.0.1:$TPORT" --run-id "$TAG" --label "$a" \
                --engine-log "$d/engine.log" --out "$d/pb.json" --deadline "$(( $(date +%s) + cap - 10 ))" $PB_ARGS > "$d/pb.txt" 2>&1 \
                || { x=$?; rc=1; echo "==> $a pb: exit $x$([ $x = 124 ] && echo " (timeout ${cap} s; partial results kept)") (see $d/pb.txt) FAIL"; }
            grep -a '^==>' "$d/pb.txt" | sed "s/^==> /==> $a /"
        else echo "==> $a: the test server is gone before pb FAIL"; rc=1; fi
        # the L7 cell (timed arms): l7_cold_bench.py run - D (CK_SIZE) read once, then per rep A_r (D + turn r, restored:
        # >= 9 main checkpoints) -> X_r (a never-seen cold read: 'cold after many checkpoints') -> Y_r (the control)
        mark "$a" ck
        cap=$(( ARM_DEADLINE - $(date +%s) - T_END )); [ "$cap" -lt 30 ] && cap=30
        if tup; then
            timeout -s INT -k 30 "$cap" "$PY" -I -B "$CKB" run --url "http://127.0.0.1:$TPORT" --run-id "$TAG" --label "$a" \
                --engine-log "$d/engine.log" --out "$d/ck.json" --deadline "$(( $(date +%s) + cap - 10 ))" $CK_ARGS > "$d/ck.txt" 2>&1 \
                || { x=$?; rc=1; echo "==> $a ck: exit $x$([ $x = 124 ] && echo " (timeout ${cap} s; partial results kept)") (see $d/ck.txt) FAIL"; }
            grep -a '^==>' "$d/ck.txt" | sed "s/^==> /==> $a /"
        else echo "==> $a: the test server is gone before ck FAIL"; rc=1; fi
    fi
    mark "$a" end; kill "$SP" 2>/dev/null
    x=$(awk -F, '$2 != "boot" && $2 != "end" && NF >= 10 {print $4}' "$d/power.csv" 2>/dev/null | sort -u | tr '\n' ' ')
    [ "$(echo $x | wc -w)" -gt 1 ] && echo "==> $a: POWER LIMIT CHANGED during the arm: limits $x W - not comparable WARN"
    python3 -c 'import csv, statistics, sys
n, c, T, S = {}, {}, {}, {}
for r in csv.reader(open(sys.argv[1])):
    if len(r) < 11 or r[1] in ("boot", "end"):
        continue
    i = r[2]
    try:
        T.setdefault(i, []).append(float(r[5])); S.setdefault(i, []).append(float(r[6]))
        v = int(r[10], 16)
    except ValueError:
        continue
    n[i] = n.get(i, 0) + 1; k = c.setdefault(i, [0, 0, 0])
    k[0] += bool(v & 0x4); k[1] += bool(v & 0x68); k[2] += bool(v & 0x80)
a = sys.argv[2]
print(f"==> {a}: throttle reasons (rows): " + (" ".join(f"G{i} pcap {c[i][0]} thermal/hw {c[i][1]} brake {c[i][2]} of {n[i]};" for i in sorted(n)) or "none") + " INFO")
print(f"==> {a}: temperature first/max C, SM MHz min/median: " + (" ".join(f"G{i} {T[i][0]:.0f}/{max(T[i]):.0f} C {min(S[i]):.0f}/{statistics.median(S[i]):.0f} MHz;" for i in sorted(T)) or "none") + " INFO")' "$d/power.csv" "$a" 2>/dev/null
    echo "$(rss_peak)" > "$d/rss.txt"
    x=$(grep -acE 'the engine had stopped|the engine did not start|the server ended the engine' "$d/server.out")
    [ "${x:-0}" != 0 ] && echo "==> $a: $x engine restart line(s) in $d/server.out WARN"
    sleep 2; systemctl --user stop strata-bench.scope
    local e=$d/engine.log
    echo "==> $a: give-back lines: $(grep -ac 'gave back' "$e") (turn $(grep -ac '(its turn checkpoint)' "$e"), chain $(grep -ac '(a checkpoint of its chain)' "$e"), full $(grep -ac '(all it holds' "$e"): with own checkpoints $(grep -acE '\(all it holds, and [0-9]+ checkpoints? of its own' "$e"), moved $(grep -ac 'of its own, moved)' "$e")); path= direct-ckpt $(grep -ac 'path=direct-ckpt' "$e"), host-ckpt $(grep -ac 'path=host-ckpt' "$e"), direct $(grep -ac 'path=direct copy' "$e"), host $(grep -ac 'path=host copy' "$e"); STATE_HASH $(grep -ac 'STATE_HASH L=' "$e"); slot restore failed $(grep -acE 'restoring slot [0-9]+ failed' "$e"); CUDA error $(grep -aci 'cuda error' "$e") INFO"
    echo "==> $a: l6i lines: read cuts $(grep -ac 'strata serve: read cuts:' "$e") (with a message part $(grep -a 'strata serve: read cuts:' "$e" | grep -c ' message' || true)), give-back split $(grep -ac 'give-back split:' "$e") ($(case $a in BASE|BASE2|HBASE) echo "production's binary: want 0" ;; *) echo "the l7 binary: want >= 1 each" ;; esac)) INFO"
    echo "==> $a: l7 lines: checkpoint drop $(grep -ac 'strata serve: checkpoint drop:' "$e") (where=cold $(grep -ac 'checkpoint drop: where=cold' "$e"), with deferred >= 1 $(grep -acE 'checkpoint drop: .* deferred=[1-9]' "$e")), drain $(grep -ac 'checkpoint free drain:' "$e"), queue full $(grep -ac 'checkpoint free queue full:' "$e"), startup $(grep -ac 'STRATA_CHECKS_FREE_DEFER=1 (' "$e") ($(case $a in BASE|BASE2|HBASE) echo "production's binary: want 0" ;; L7OFF|L7OFF2) echo "switch off: drop lines with deferred=0, no startup" ;; *) echo "switch on: startup 1, deferred >= 1" ;; esac)) INFO"
    echo "==> $a: startup lines: $(grep -aoE 'STRATA_SLOT_GIVEBACK_DIRECT=[01] \(verify=[01], slot copy direct=[01]\)|STRATA_SLOT_GIVEBACK_DIRECT=1 ignored' "$e" | head -1 || true); $(grep -aoE 'STRATA_GIVEBACK_MOVE=1 \([^)]*\)' "$e" | head -1 || true); $(grep -aoE 'STRATA_CHECKS_FREE_DEFER=1 \(a dropped checkpoint[^;]*' "$e" | head -1 || true) INFO"
    echo "==> $a: memory peak / now $(cat "$d/rss.txt") GiB, engine log $e INFO"
    return $rc; }
export -f tup bench_cg rss_peak bench_reclaim smi_rows mark mmq_check gate_fix srv_up arm_run fits untimed gb_args gb_est
export PY DS GBB PBB CKB L OUT TIER TPORT TAG MEMMAX PROD_LIMITS SPLIT_MIN_FREE_MIB SMIQ SRV_START_S GB_ARGS_T GB_ARGS_U GB_EST_T GB_EST_U \
    PB_ARGS PB_EST CK_ARGS CK_EST SPEED_REPS SPEED_TOK T_END PROBE_ARM

# ---- after the window (no GPU, production serving again) -----------------------------------------------------------------
summarize() {
    "$PY" -I -B "$SUM" summary --dir "$OUT" --arms "$DONE_ARMS" --planned "$RUN_ARMS" --tag "$TAG" > "$OUT/summary.md" 2>&1 \
        || log "l7_summary failed (see $OUT/summary.md)"
    { echo; echo "Limits of this window: each arm starts a fresh test server with an empty tier dir (far from production's RAM floor and its checkpoint-pool history); a 90-minute outage holds 5 values per class and timed arm (T2 5 + the priming rep, 5 fulls per size, 5 sibling reps, 5 P-B requests, 5 L7-cell reps + the priming rep), pooled to 10 per group (BASE + BASE2, L7OFF + L7OFF2, L7ON + L7ON2; a class with pooled n < 10 is INCONCLUSIVE); VL7ON / HBASE hold 32K x 1 (+ prime) and 2 fulls; full A / B and the sibling setups run batch (timing only, no identity); STATE_HASH covers stage 0 only; the P-B workload and the L7 cell run solo and greedy, not production's concurrency; the L7 cell's long conversation is one synthetic 128K chat whose turns restore it from the RAM cache, so its RAM-floor drains (checkpoint free drain) are rarely exercised here."; } >> "$OUT/summary.md"
    cat "$OUT/summary.md" >> "$OUT/window.log"
    grep -E '^==> (decide|\((c|b[^)]*|drift|gain|log|global)\))' "$OUT/summary.md" | sed 's/^/    /' | tee -a "$OUT/window.log"
    log "summary: $OUT/summary.md"; }

# base_gate_check: after BASE - does the bench produce the give-backs at all?  0 = go on; 1 = stop measuring (the caller
# breaks the arm loop -> EXIT trap -> final -> back: the normal restore).  An erroring check counts as failed.
base_gate_check() { local out rc why
    if [ "$BASE_GATE" != 1 ]; then log "BASE gate: off (BASE_GATE=$BASE_GATE)"; return 0; fi
    out=$(timeout 120 "$PY" -I -B "$SUM" --base-gate "$OUT/BASE" 2>&1); rc=$?
    echo "$out" > "$OUT/base-gate.txt"
    echo "$out" | grep -a '^==> BASE gate \(info\|note\)' | cut -c1-700 | while IFS= read -r x; do log "    [gate] $x"; done
    log "    [gate] $(echo "$out" | grep -a '^==> BASE gate:' | head -1 | cut -c1-700)"
    [ $rc = 0 ] && return 0
    why=$(echo "$out" | sed -n 's/^why: //p' | head -1)
    { [ $rc = 1 ] && [ -n "$why" ]; } || why="gate check error (rc $rc): $(echo "$out" | tail -1 | cut -c1-200)"
    echo "BASE gate failed: $why" > "$OUT/abort.reason"
    log "BASE gate failed: $why - stopping the measurement now ($(echo " $RUN_ARMS " | sed 's/ BASE / /; s/^ *//; s/ *$//') not run); production comes back through the normal restore path"
    post "BASE gate failed: $why - GPU-Messfenster l7 bricht nach BASE ab (die Arme danach entfallen), Produktion startet jetzt wieder."
    return 1; }

# rescale_after_base: BASE's real gb + pb + ck time against the estimate -> EST_SCALE for the later arms' step estimates
# (skip decisions; floor PLAN_SCALE (72 %): amended before any data, 2026-12-05, Gemini-Neon #23700 - the l6 / l6s / l6i
# windows' 80 % floor sat above this window's planning scale, so a BASE as fast as planned would have skipped later arms)
rescale_after_base() { local g e d need=0 x rem
    g=$(awk '$2 == "gb" {print $1}' "$OUT/BASE/marks.txt" 2>/dev/null | tail -1); e=$(awk '$2 == "end" {print $1}' "$OUT/BASE/marks.txt" 2>/dev/null | tail -1)
    { [ -n "$g" ] && [ -n "$e" ] && [ "$GB_EST_T" -gt 0 ]; } || { log "rescale: no gb / end mark in BASE - estimates unchanged"; return 0; }
    d=$(( e - g )); EST_SCALE=$(( d * 100 / (GB_EST_T + PB_EST + CK_EST) )); [ "$EST_SCALE" -lt "$PLAN_SCALE" ] && EST_SCALE=$PLAN_SCALE; [ "$EST_SCALE" -gt 200 ] && EST_SCALE=200
    rem=$(echo " $RUN_ARMS " | sed 's/.* BASE //; s/^ *//; s/ *$//')
    for x in $rem; do need=$(( need + $(arm_est "$x") )); done
    log "rescale: BASE's gb + pb + ck took $d s (estimate $(( GB_EST_T + PB_EST + CK_EST )) s, planned at x$PLAN_SCALE %): estimates now x$EST_SCALE %; the arms after BASE ($rem) need ~$(( need / 60 )) min, $(( $(left) / 60 )) min left before the abort point$([ "$need" -gt "$(left)" ] && echo " WARN: the last arm(s) will be skipped (BASE2's time is kept)")"; }

# ---- prep (no GPU; production keeps serving) ------------------------------------------------------------------------------
CONFLICT=
refuse() { if [ "$DRY" = 1 ]; then CONFLICT="${CONFLICT}$1; "; else echo "$1"; exit 1; fi; }   # a dry run only reports
PRODSRC=$(readlink -f "$C/production.json")
cfg_exe() { python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['exe'])" "$1"; }
[ -n "$L7_EXE" ] || { echo "L7_EXE is empty: the L7 binary (Strata/engine/strata-212q50-l7-<8-hex commit>; a dry run may name a stand-in)"; exit 1; }
for f in "$DS" "$GBB" "$PBB" "$SUM" "$CKB" "$L6SUM" "$L/perf3/perf3_bench.py" "$L/perf3/l6s_summary.py" "$PRODSRC" "$L7_EXE" "$SRV/serve/server.py"; do
    [ -e "$f" ] || { echo "missing $f"; exit 1; }; done
[ "$PRODSRC" = "$PROD_CFG_WANT" ] || { echo "production.json -> $PRODSRC, not $PROD_CFG_WANT: production changed since this window was written"; exit 1; }
PEXE=$(cfg_exe "$PRODSRC")
[ "$PEXE" = "$PROD_EXE_WANT" ] || { echo "production.json's exe is $PEXE, not $PROD_EXE_WANT"; exit 1; }
[ -x "$PEXE" ] || { echo "production's exe $PEXE missing"; exit 1; }
[ "$(sha256sum "$PEXE" | cut -c1-8)" = "$PROD_EXE_SHA" ] || { echo "production's exe $PEXE sha256 is not $PROD_EXE_SHA..."; exit 1; }
MODEL=$(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['model_name'])" "$PRODSRC")
python3 - "$PRODSRC" "$SPLIT_PROD" <<'PYEOF' || exit 1
import json, sys
c = json.load(open(sys.argv[1]))
e = c.get("env") or {}
bad = []
if c.get("layer_split") != sys.argv[2] or c.get("parallel") != 12 or "--layer-split" in c["args"]:
    bad.append(f"layer_split {c.get('layer_split')} (want {sys.argv[2]}), parallel {c.get('parallel')} (want 12), --layer-split in args")
for k, v in (("STRATA_SLOT_COPY_DIRECT", "1"), ("STRATA_SLOT_GIVEBACK_DIRECT", "1"), ("STRATA_GIVEBACK_CHECKS", "1"),
             ("STRATA_CKPT_POOL", "1"), ("STRATA_SLOT_PARK", "1"), ("STRATA_SLOT_CHAIN_REUSE", "1"), ("STRATA_PARK_CKPT_CANCEL", "1")):
    if e.get(k) != v:   # (GIVEBACK_CHECKS: STRATA_GIVEBACK_MOVE needs it; CKPT_POOL: the pool whose starvation this window measures)
        bad.append(f"{k} is not {v} (production's state this window expects)")
if not e.get("STRATA_MSG_CKPT_TAIL"):
    bad.append("no STRATA_MSG_CKPT_TAIL: the chain checkpoint in front of the last message is missing")
if e.get("STRATA_GIVEBACK_MOVE") != "1":
    bad.append("STRATA_GIVEBACK_MOVE is not 1 (production's l6 config has it since 2026-12-05 13:32)")
for k in ("STRATA_SLOT_GIVEBACK_VERIFY", "STRATA_STATE_HASH", "STRATA_CHECKS_FREE_DEFER"):
    if k in e:
        bad.append(f"{k} already in production.json's env")
if "--prompt-cache" not in c["args"]:
    bad.append("no --prompt-cache in args: no checkpoints")
if bad:
    sys.exit("production.json: " + "; ".join(bad))
PYEOF
# the L7 binary (L7_EXE): a real run refuses every finding below; a dry run (maybe with a stand-in) reports them as WARN
L7_WARN=
l7req() { if [ "$DRY" = 1 ]; then L7_WARN="${L7_WARN}$1; "; else echo "$1"; exit 1; fi; }
[ -x "$L7_EXE" ] || { echo "$L7_EXE is not executable"; exit 1; }
EXE_SHA=$(sha256sum "$L7_EXE" | cut -c1-8)                                     # recorded in the prep line / arm.json
case $L7_SHA_WANT in [0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]) ;; *) echo "L7_SHA_WANT '$L7_SHA_WANT': 8 hex digits (default d6fe7648)"; exit 1 ;; esac
[ "$EXE_SHA" = "$L7_SHA_WANT" ] || l7req "$L7_EXE sha256 $EXE_SHA, not L7_SHA_WANT $L7_SHA_WANT (rebuilt / replaced / a stand-in?)"
L7_COMMIT=$(basename "$L7_EXE" | sed -n 's/^strata-212q50-l7-\([0-9a-f]\{8\}\)$/\1/p')
[ -n "$L7_COMMIT" ] || l7req "L7_EXE $(basename "$L7_EXE") is not named strata-212q50-l7-<8-hex commit>"
case $L7_EXE in "$R/Strata/engine/"*) ;; *) l7req "L7_EXE $L7_EXE is not under $R/Strata/engine/" ;; esac
[ "$(readlink -f "$L7_EXE")" != "$(readlink -f "$PEXE")" ] && [ "$EXE_SHA" != "$PROD_EXE_SHA" ] || l7req "L7_EXE is production's binary (sha $EXE_SHA): no l6i / l7 line in it (stand-in?)"
# the l6i log lines' format strings (in the l7 binary too; the window's self-test printf's them and parses them with
# l6i_summary.py) and the l7 lines' (printf'ed and parsed with l7_summary.py / l7_cold_bench.py)
FMT_SPLIT='give-back split: tokens=%lld total_ms=%.1f copy_ms=%.1f lane_ms=%.1f lane_give=%lld discard_ms=%.1f rest_ms=%.1f'
FMT_CUTS='strata serve: read cuts: n=%lld resume=%lld parts=%zu'; FMT_PART=' [%lld-%lld %s %s ck=%s ms=%.1f ck_ms=%.1f]'
FMT_DROP='strata serve: checkpoint drop: where=%s main_before=%zu dropped=%zu pooled=%zu '        # (+ the continuation below)
FMT_DROP2='deferred=%zu sync_freed=%zu serve_ms=%.2f zero_ms=%.2f queue=%zu site=%s'
FMT_DRAIN='strata serve: checkpoint free drain: site=%s items=%zu mib=%zu ms=%.2f'
FMT_QFULL='strata serve: checkpoint free queue full: site=%s sync_freed=%zu queue=%zu '
FMT_DEFER='strata batch: STRATA_CHECKS_FREE_DEFER=1 (a dropped checkpoint the pool does not keep '
for k in "$FMT_SPLIT" "$FMT_CUTS" "$FMT_PART" STRATA_GIVEBACK_MOVE "a give-back of all it holds moves its own checkpoints" "checkpoint%s of its own%s" \
         STRATA_SLOT_GIVEBACK_DIRECT " path=%s copy_ms=%.1f" "STATE_HASH L=" "reads resident experts in place" \
         "conversation cache: restored %lld%s tokens (%s) in %.1f ms" "conversation cache: %s %zu tokens in" "its turn checkpoint" \
         "slot %d gave back %lld tokens of this conversation (%s) in %.1f ms%s" "$FMT_DROP" "$FMT_DROP2" "$FMT_DRAIN" "$FMT_QFULL" "$FMT_DEFER"; do
    grep -qaF -- "$k" "$L7_EXE" || l7req "$L7_EXE lacks '$k'"; done
for k in "$FMT_SPLIT" "$FMT_CUTS" "$FMT_PART" "checkpoint drop: where=" "checkpoint free drain:" "STRATA_CHECKS_FREE_DEFER"; do
    grep -qaF -- "$k" "$PEXE" && { echo "production's engine already logs '$k': not the expected production (l6) binary"; exit 1; }; done
for k in "a give-back of all it holds moves its own checkpoints" " path=%s copy_ms=" "STATE_HASH L=" "slot %d gave back %lld tokens of this conversation (%s) in %.1f ms%s"; do
    grep -qaF -- "$k" "$PEXE" || { echo "production's engine lacks '$k': not the l6 binary"; exit 1; }; done
grep -qa -- "pooled_full=%016llx ple_prev=%d,%d" "$PEXE" || { echo "production's engine's STATE_HASH line lacks ple_prev (HBASE)"; exit 1; }
grep -qa -- "pooled_full=%016llx ple_prev=%d,%d" "$L7_EXE" || l7req "$L7_EXE's STATE_HASH line lacks ple_prev"
for k in "conversation cache: restored %lld%s tokens (%s) in %.1f ms" "conversation cache: %s %zu tokens in" "its turn checkpoint"; do   # (the sibling cell's source lines)
    grep -qa -- "$k" "$PEXE" || { echo "production's engine lacks '$k' (the sibling cell's source / park lines)"; exit 1; }; done
TREE_NOTE="$L7_TREE ($(git -C "$L7_TREE" branch --show-current 2>/dev/null)) @$(git -C "$L7_TREE" rev-parse --short=8 HEAD 2>/dev/null)"
[ "$(git -C "$L7_TREE" branch --show-current 2>/dev/null)" = "$L7_BRANCH" ] || TREE_NOTE="$TREE_NOTE (WARN: not on $L7_BRANCH)"
[ -z "$(git -C "$L7_TREE" status --porcelain --untracked-files=no 2>/dev/null)" ] || TREE_NOTE="$TREE_NOTE (WARN: uncommitted changes in the worktree)"
if [ -n "$L7_COMMIT" ]; then
    git -C "$L7_TREE" merge-base --is-ancestor "$L7_PARENT" "$L7_COMMIT" 2>/dev/null || l7req "$L7_TREE: $L7_COMMIT does not sit on $L7_PARENT (production's source)"
    TREE_NOTE="$TREE_NOTE, $(git -C "$L7_TREE" rev-list --count "$L7_PARENT..$L7_COMMIT" 2>/dev/null || echo ?) commit(s) $L7_PARENT..$L7_COMMIT"; fi
[ -e "$L7_TREE/build/strata" ] && { [ "$(sha256sum "$L7_TREE/build/strata" | cut -c1-8)" = "$EXE_SHA" ] && TREE_NOTE="$TREE_NOTE, build/strata = L7_EXE" || TREE_NOTE="$TREE_NOTE (WARN: build/strata differs from L7_EXE - rebuilt since?)"; }
[ -n "$L7_COMMIT" ] && [ "$(git -C "$L7_TREE" rev-list --count "$L7_PARENT..$L7_COMMIT" 2>/dev/null)" != "$L7_NCOMMITS" ] && l7req "$L7_TREE: $L7_PARENT..$L7_COMMIT is not exactly $L7_NCOMMITS commits (067269c0 c48fb9eb 35c77705 66f66e3f b873f022)"
[ -n "$L7_COMMIT" ] && { git -C "$L7_TREE" merge-base --is-ancestor "$L7_LOGC" "$L7_COMMIT" 2>/dev/null || l7req "$L7_TREE: $L7_COMMIT does not sit on the l6i log commit $L7_LOGC"; }
[ -n "$L7_COMMIT" ] && { git -C "$L7_TREE" merge-base --is-ancestor "$L7_TIP" "$L7_COMMIT" 2>/dev/null || l7req "$L7_TREE: $L7_COMMIT does not contain the review fixes $L7_TIP"; }
[ "$(sha256sum "$L7_EXE" | cut -c1-64)" = "$L7_SHA_FULL" ] || l7req "$L7_EXE full sha256 is not $L7_SHA_FULL (the candidate)"
git -C "$SRV" diff --quiet HEAD -- serve || { echo "$SRV has uncommitted changes under serve/: the server is not HEAD"; exit 1; }
[ -z "$(git -C "$SRV" status --porcelain --untracked-files=all -- serve)" ] || { echo "$SRV has untracked / unstaged files under serve/"; exit 1; }
SRV_HEAD=$(git -C "$SRV" rev-parse --short=8 HEAD)
[ "$SRV_HEAD" = "$SRV_COMMIT" ] || { echo "$SRV is at $SRV_HEAD, not production's server $SRV_COMMIT"; exit 1; }
PSRV=$(systemctl --user show strata.service -p WorkingDirectory --value 2>/dev/null)
[ "$(git -C "$PSRV" rev-parse --short=8 HEAD 2>/dev/null)" = "$SRV_COMMIT" ] || { echo "production's server $PSRV is not at $SRV_COMMIT"; exit 1; }
for f in "$DS" "$SUM" "$GBB" "$PBB" "$CKB"; do "$PY" -I -B "$f" --help > /dev/null 2>&1 || { echo "$f does not load"; exit 1; }; done
GB_EST_T=$("$PY" -I -B "$GBB" --estimate $GB_ARGS_T) || { echo "GB_* parameters rejected by $GBB: $GB_ARGS_T"; exit 1; }
GB_EST_U=$("$PY" -I -B "$GBB" --estimate $GB_ARGS_U) || { echo "GB_* parameters rejected by $GBB: $GB_ARGS_U"; exit 1; }
PB_EST=$("$PY" -I -B "$PBB" pb --estimate $PB_ARGS) || { echo "PB_* parameters rejected by $PBB: $PB_ARGS"; exit 1; }
CK_EST=$("$PY" -I -B "$CKB" --estimate $CK_ARGS) || { echo "CK_* parameters rejected by $CKB: $CK_ARGS"; exit 1; }
case $PLAN_SCALE in [4-9][0-9]|100) ;; *) echo "PLAN_SCALE $PLAN_SCALE: 40-100 (% of the benches' estimates in the plan)"; exit 1 ;; esac
for x in $(echo "$PB_RS" | tr , ' '); do [ "$x" -ge 12000 ] 2>/dev/null || { echo "PB_RS $x < 12000: the tool message would start below 8192 (no message cut)"; exit 1; }; done
case $BASE_GATE in 0|1) ;; *) echo "BASE_GATE $BASE_GATE: 1 (default) or 0"; exit 1 ;; esac
# another window / bench (a real run waits up to CONFLICT_WAIT_S for it to end, then refuses; a dry run reports)
MYU=$(sed -n 's#.*/##p' /proc/$$/cgroup | head -1)
MYPG=$(ps -o pgid= -p $$ | tr -d ' '); ANC=" $$ "; p=$$
while p=$(ps -o ppid= -p "$p" 2>/dev/null | tr -d ' '); [ -n "$p" ] && [ "$p" -gt 1 ]; do ANC="$ANC$p "; done
# conflicts: as the vLLM window's check - units active OR activating (a restore service still running its production
# start, a vLLM / LMCache unit left over), listeners on 8091 / 5555 / 9095, vLLM RAM-tier files in /dev/shm
CF_UNITS="strata-window* *-restore.timer *-restore.service *-guard.service vllm-kv-* vllm-qwen4-* strata-diagchain* strata-window-diag* diag-restore* diag-guard* strata-deploy*"
# (as l6s: the diag chain / diag window's units are conflicts; as l6i: a detached deploy unit (strata-deploy-*) too; a w200k
# window launched by strata-w200k-chain is strata-window-w200k and its w200k-restore / w200k-guard units: covered)
conflicts() { local u o c= v f
    for v in "$TPORT" 5555 9095; do ss -Hltn "sport = :$v" 2>/dev/null | grep -q . && c="${c}port $v has a listener; "; done
    systemctl --user is-active -q strata-bench.scope && c="${c}strata-bench.scope is active; "
    for f in /dev/shm/vllm_offload_*; do [ -e "$f" ] && { c="${c}$f exists (a vLLM RAM tier left over); "; break; }; done
    for u in $(set -f; systemctl --user list-units --state=active,activating --plain --no-legend $CF_UNITS 2>/dev/null | awk '{print $1}'); do
        case $u in "$RUNIT.timer"|"$RUNIT.service"|"$GUNIT.service") c="${c}$u is active (a previous l7 run?); " ;;
            *) [ "$u" = "$MYU" ] || [ "$u" = "${MYU%.service}.timer" ] || c="${c}$u is active; " ;; esac; done
    o=$(ps -eo pid=,pgid=,args= | awk -v pg="$MYPG" -v anc="$ANC" '$2 != pg && index(anc, " " $1 " ") == 0 && $0 ~ /(window|deploy)-[A-Za-z0-9_-]+[.]sh/ {print $1}' | tr '\n' ' ')
    [ -n "$o" ] && c="${c}another window / deploy script runs (PIDs $o); "
    echo "$c"; }
CF=$(conflicts)
if [ -n "$CF" ] && [ "$DRY" != 1 ]; then
    echo "[$(date +%T)] waiting up to $CONFLICT_WAIT_S s for: $CF"; t_cf=$(date +%s)
    while [ -n "$CF" ] && [ $(( $(date +%s) - t_cf )) -lt "$CONFLICT_WAIT_S" ]; do sleep 30; CF=$(conflicts); done
fi
[ -n "$CF" ] && refuse "another window / bench: $CF"
# the power limit: one level for every GPU and every arm
LIM0=$(limits)
[ "$(echo $LIM0 | wc -w)" = 4 ] || { echo "power limits '$LIM0': not 4 GPUs"; exit 1; }
[ "$(echo $LIM0 | tr ' ' '\n' | sort -u | wc -l)" = 1 ] || refuse "power limits differ between the GPUs ('$LIM0' W)"
if [ "$POWER_WANT" != any ]; then
    for w in $LIM0; do [ "$w" = "$POWER_WANT" ] || { refuse "power limits are '$LIM0' W, not $POWER_WANT on every GPU (night mode? POWER_WANT=any to run anyway)"; break; }; done
fi
time_gate "$(date +%s)" || refuse "time gate: $TG_WHY"
TG_NOW=$TG_WHY
MEMAV=$(awk '/^MemAvailable:/ {printf "%d", $2 / 1048576}' /proc/meminfo)
DISK=$(df -BG --output=avail /media/raid0 | tail -1 | tr -dc 0-9)          # (the tier dir's file system)
[ "${DISK:-0}" -ge "$MIN_DISK_GIB" ] || refuse "/media/raid0: ${DISK} GiB free < MIN_DISK_GIB $MIN_DISK_GIB"
SRVENV=$(systemctl --user show strata.service -p Environment --value | tr ' ' '\n' | grep '^STRATA_' | tr '\n' ' ')
for k in STRATA_ADMIT_BY_NEW STRATA_YIELD_SHORT STRATA_YIELD_MIN_LEFT STRATA_YIELDS_MAX STRATA_ADMIT_SHORT_FIRST STRATA_YIELD_BY_EST; do
    case " $SRVENV " in *" $k="*) ;; *) echo "production's server env lacks $k (drop-ins changed?): $SRVENV"; exit 1 ;; esac; done
case " $SRVENV " in *" STRATA_SLOT_GIVEBACK_"*|*" STRATA_GIVEBACK_"*|*" STRATA_STATE_HASH"*|*" STRATA_CKPT_POOL"*|*" STRATA_CHECKS_FREE_DEFER"*) echo "production's unit env sets a give-back / pool / hash / free-defer variable: $SRVENV"; exit 1 ;; esac
PRODCFG_SHA=$(sha256sum "$PRODSRC" | cut -c1-16); PROD_SHA=$(sha256sum "$PEXE" | cut -c1-16); UNIT_FP=$(unit_fp)
PMAIN=$(systemctl --user show -p MainPID --value strata.service 2>/dev/null)
PROD_LIMITS=$(awk '/^Max open files|^Max locked memory/ {print $(NF-2)}' "/proc/${PMAIN:-0}/limits" 2>/dev/null | tr '\n' ' ')
PROD_LIMITS=${PROD_LIMITS:-"? ? "}
DETACHED=
grep -qE '/strata-window-[^/]*[.]service$' /proc/$$/cgroup 2>/dev/null && DETACHED="unit $MYU"
[ -z "$DETACHED" ] && [ $(( 0x$(awk '/^SigIgn:/ {print $2}' /proc/$$/status) & 1 )) = 1 ] && DETACHED="nohup (SIGHUP ignored)"
if [ -z "$DETACHED" ]; then
    if [ "${WINDOW_ATTACHED_OK:-0}" = 1 ]; then DETACHED="attached (WINDOW_ATTACHED_OK=1)"
    elif [ "$DRY" != 1 ]; then echo "not detached: start it with systemd-run --user --unit=strata-window-l7 ... (see --help) or nohup, or set WINDOW_ATTACHED_OK=1"; exit 1
    else DETACHED="NOT detached (a real run would refuse: see --help)"; fi
fi
# the process-name hazard: other windows / deploys refuse while any process has a window-<x>.sh / deploy-<x>.sh name in its
# command line - this window's own command line must not carry one (launch it through the neutral symlink, README-l7.md)
MYCMD=$(tr '\0' ' ' < /proc/$$/cmdline 2>/dev/null)
NAME_NOTE="own command line neutral ($(basename "$0"))"
if echo "$MYCMD" | grep -qE '(window|deploy)-[A-Za-z0-9_-]+[.]sh'; then
    if [ "${WINDOW_NAME_OK:-0}" = 1 ]; then NAME_NOTE="own command line names a window- script (WINDOW_NAME_OK=1) WARN"
    elif [ "$DRY" != 1 ]; then echo "this window's command line ($MYCMD) names a window- / deploy- script: other windows and deploys would refuse while it runs - launch it through the neutral symlink (README-l7.md 'Commands') or set WINDOW_NAME_OK=1"; exit 1
    else NAME_NOTE="own command line names a window- script (a real run refuses: launch through the neutral symlink, README-l7.md)"; fi
fi
mkdir -p "$OUT"
log "window prep $TAG ($DETACHED; production's limits nofile/memlock: $PROD_LIMITS): arms $ARMS; power $(pwr); production $(basename "$PRODSRC") sha256 $PRODCFG_SHA, exe $(basename "$PEXE") sha256 $PROD_SHA, split $SPLIT_PROD, unit env/drop-ins $UNIT_FP (server $PSRV); l7 $L7_EXE sha256 $EXE_SHA ($TREE_NOTE)$([ -n "$L7_WARN" ] && echo " WARN: $L7_WARN"); server $SRV @$SRV_HEAD; model $MODEL; MemAvailable $MEMAV GiB; disk ${DISK} GiB; gb timed: $GB_ARGS_T (~$GB_EST_T s) + pb $PB_ARGS (~$PB_EST s) + ck $CK_ARGS (~$CK_EST s), untimed: $GB_ARGS_U (~$GB_EST_U s); plan scale $PLAN_SCALE %; time: $TG_NOW; $NAME_NOTE; production's server env: $SRVENV"

# per-arm files: config.json (production.json with exe / env / log / port changed), server.env, arm.json, split
mkarm() {   # $1 arm, $2 exe, then engine env changes (K=V sets, -K drops)
    local a=$1 exe=$2; shift 2; local d=$OUT/$a; mkdir -p "$d"
    python3 - "$PRODSRC" "$d/config.json" "$exe" "$TIER/$a" "$d/engine.log" "$TPORT" "$d/arm.json" "$a" "$@" <<'PYEOF' || return 1
import json, os, sys
src, dst, exe, tier, log, port, meta, arm = sys.argv[1:9]
c = json.load(open(src)); p = json.load(open(src))
c["exe"] = exe; c["log"] = log; c["port"] = int(port); e = c["env"]
e["STRATA_CONV_TIER_DIR"] = tier
for kv in sys.argv[9:]:
    if kv.startswith("-"):
        e.pop(kv[1:], None)
    else:
        k, v = kv.split("=", 1); e[k] = v
json.dump(c, open(dst, "w"), indent=1)
ch = [f"{k}={e[k]}" for k in e if p["env"].get(k) != e[k] and k != "STRATA_CONV_TIER_DIR"] + [f"-{k}" for k in p["env"] if k not in e]
if exe != p["exe"]:
    ch.append("exe " + os.path.basename(exe))
json.dump({"arm": arm, "exe": exe, "exe_name": os.path.basename(exe), "split": c.get("layer_split"),
           "changes": " ".join(ch) or "none"}, open(meta, "w"), indent=1)
PYEOF
    { echo "SERVER_DIR=$SRV"; for kv in $SRVENV; do echo "$kv"; done; } > "$d/server.env"
    echo "$SPLIT_PROD" > "$d/split"
    return 0; }
cfg_line() { log "    [cfg] $1: exe $(basename "$(cfg_exe "$OUT/$1/config.json")"), server $(sed -n 's/^SERVER_DIR=//p' "$OUT/$1/server.env"), split $(cat "$OUT/$1/split"), changes vs production: $(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["changes"])' "$OUT/$1/arm.json"); gb: $(untimed "$1" && echo "untimed (STATE_HASH; T2 + full $GB_VSIZES x $GB_VREPS (+ prime) / $GB_VFULL_REPS fulls, sibling x $SIB_VREPS; no speed, no P-B)" || echo "timed (speed x $SPEED_REPS; T2 + full $GB_SIZES x $GB_REPS (+ prime) / $GB_FULL_REPS fulls, sibling $SIB_SIZES x $SIB_REPS; P-B R $PB_RS x N $PB_NS x $PB_REPS; L7 cell $CK_SIZE x $CK_REPS (+ prime), cold reads ~$CK_X_TOKENS tokens)")"; }
mkarm_named() {
    case $1 in
        BASE|BASE2)   mkarm "$1"  "$PEXE" ;;
        L7OFF|L7OFF2) mkarm "$1"  "$L7_EXE" ;;                     # (production's env: STRATA_GIVEBACK_MOVE=1 already; switch off)
        L7ON|L7ON2)   mkarm "$1"  "$L7_EXE" STRATA_CHECKS_FREE_DEFER=1 ;;
        VL7ON)        mkarm VL7ON "$L7_EXE" STRATA_CHECKS_FREE_DEFER=1 STRATA_STATE_HASH=1 ;;
        HBASE)        mkarm HBASE "$PEXE" STRATA_STATE_HASH=1 ;;
        *) echo "unknown arm $1 ($ARMS_FIXED)"; return 1 ;;
    esac; }
RUN_ARMS=
for a in $ARMS; do
    case " $RUN_ARMS " in *" $a "*) echo "arm $a listed twice"; exit 1 ;; esac
    mkarm_named "$a" || exit 1
    RUN_ARMS="$RUN_ARMS $a"
done
RUN_ARMS=${RUN_ARMS# }
PROBE_ARM=${RUN_ARMS%% *}                        # the first arm runs the bench's early probe (--probe)
case " $RUN_ARMS " in *" BASE "*) ;; *) log "note: no BASE arm - no reference, no BASE gate" ;; esac
# all eight arms are mandatory and in the pre-registered order (Codex-Astra #23681 / #23682): without one of them a rule has
# no data and the verdict is at best INCONCLUSIVE; another order breaks the drift / reverse-order design - a real run refuses
# (a dry run reports)
for a in $ARMS_FIXED; do
    case " $RUN_ARMS " in *" $a "*) ;; *) refuse "ARMS '$RUN_ARMS' lacks $a (l7: $ARMS_FIXED are mandatory; the summary would be INCONCLUSIVE)" ;; esac
done
[ "$RUN_ARMS" = "$ARMS_FIXED" ] || refuse "ARMS '$RUN_ARMS' is not the pre-registered order '$ARMS_FIXED'"
for a in $RUN_ARMS; do cfg_line "$a"; done
python3 - "$PRODSRC" "$OUT" "$L7_EXE" "$PEXE" $RUN_ARMS <<'PYEOF' || { echo "config check FAIL"; exit 1; }
import json, sys
src, out, l7, pexe, arms = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5:]
p = json.load(open(src))
M, H, D = "STRATA_GIVEBACK_MOVE", "STRATA_STATE_HASH", "STRATA_CHECKS_FREE_DEFER"
want = {"BASE": ({}, pexe), "BASE2": ({}, pexe), "L7OFF": ({}, l7), "L7OFF2": ({}, l7), "L7ON": ({D: "1"}, l7), "L7ON2": ({D: "1"}, l7),
        "VL7ON": ({D: "1", H: "1"}, l7), "HBASE": ({H: "1"}, pexe)}
if D in p["env"]:
    print(f"==> config check: production.json already sets {D} FAIL"); sys.exit(1)
bad = []
if p["env"].get(M) != "1":
    bad.append(f"production.json's env lacks {M}=1")
for a in arms:
    c = json.load(open(f"{out}/{a}/config.json"))
    e = dict(c["env"]); pe = dict(p["env"])
    if e.pop("STRATA_CONV_TIER_DIR", None) != f"/media/raid0/strata-kvspill-bench/l7/{a}":
        bad.append(f"{a}: tier dir")
    pe.pop("STRATA_CONV_TIER_DIR", None)
    extra = {k: v for k, v in e.items() if pe.get(k) != v}
    gone = [k for k in pe if k not in e]
    if extra != want[a][0] or gone:
        bad.append(f"{a}: env changes {extra} / dropped {gone}, want {want[a][0]}")
    if c["exe"] != want[a][1]:
        bad.append(f"{a}: exe {c['exe']}")
    if c["port"] != 8091:
        bad.append(f"{a}: port {c['port']}")
    for k in p:
        if k not in ("exe", "env", "log", "port") and c.get(k) != p[k]:
            bad.append(f"{a}: {k} differs from production.json")
    for k in ("STRATA_SLOT_COPY_DIRECT", "STRATA_SLOT_GIVEBACK_DIRECT", "STRATA_GIVEBACK_CHECKS", "STRATA_CKPT_POOL", M):
        if e.get(k) != "1":
            bad.append(f"{a}: {k} not 1")
print("==> config check: " + ("; ".join(bad) + " FAIL" if bad else f"{len(arms)} arm configs = production.json + log / port 8091 / tier dir (+ exe on the L7 arms) + STRATA_CHECKS_FREE_DEFER=1 on L7ON / L7ON2 / VL7ON only + STRATA_STATE_HASH on VL7ON / HBASE only (BASE / BASE2 = production's binary and config exactly, L7OFF / L7OFF2 = only the exe) PASS"))
sys.exit(1 if bad else 0)
PYEOF
NEED_S=240; for a in $RUN_ARMS; do NEED_S=$(( NEED_S + $(arm_est "$a") )); done      # (+ ~4 min production stop / restart)
keep_for() { local k; for k in BASE2; do case " $RUN_ARMS " in *" $k "*) [ "$1" != $k ] && [ ! -e "$OUT/rc_arm_$k" ] && { arm_est $k; return; } ;; esac; done; echo 0; }
BUDGET_S=$(( WINDOW_S - RESERVE ))
log "budget: arms + stop/restart ~$(( NEED_S / 60 )) min ($NEED_S s) of $(( BUDGET_S / 60 )) min for arm starts (WINDOW_S $WINDOW_S - RESERVE $RESERVE); per arm: $(for a in $RUN_ARMS; do printf '%s %d s (~%d min), ' "$a" "$(arm_est "$a")" $(( ($(arm_est "$a") + 30) / 60 )); done | sed 's/, $//')"
for a in $RUN_ARMS; do [ "$(arm_est "$a")" -gt "$ARM_CAP" ] && log "WARN: $a expects $(arm_est "$a") s > ARM_CAP $ARM_CAP s: its gb block will be cut"; done
PLAN_PCT=$(( (NEED_S * 100 + WINDOW_S - 1) / WINDOW_S ))
log "outage estimate: ~$(( NEED_S / 60 )) min = ${PLAN_PCT} % of the outage cap $(( WINDOW_S / 60 )) min incl. the restore (at most ${PLAN_MAX_PCT} %); no step after $(( (WINDOW_S - RESERVE) / 60 )) min, restore timer at $(( (WINDOW_S - 300) / 60 )) min"
ARMS_S=0; for a in $RUN_ARMS; do ARMS_S=$(( ARMS_S + $(arm_est "$a") )); done
PLAN_SPARE=$(( BUDGET_S - ARMS_S - 120 ))
log "arm starts: all arms end ~$(( (ARMS_S + 120) / 60 )) min after T0 (arms $ARMS_S s + ~120 s stop), the last step must END by $(( BUDGET_S / 60 )) min (WINDOW_S - RESERVE): $([ "$PLAN_SPARE" -ge 0 ] && echo "fits, $PLAN_SPARE s spare (want >= PLAN_SPARE_MIN $PLAN_SPARE_MIN s)" || echo "WARN: the last arm would be skipped")"
[ "$PLAN_SPARE" -ge "$PLAN_SPARE_MIN" ] || refuse "the planned arms end ${PLAN_SPARE} s before the abort point, less than PLAN_SPARE_MIN ${PLAN_SPARE_MIN} s: fewer reps / a larger WINDOW_S (<= 3600) or PLAN_SPARE_MIN=0"
[ "$PLAN_PCT" -le "$PLAN_MAX_PCT" ] || refuse "the plan needs ${PLAN_PCT} % of WINDOW_S (${NEED_S} of ${WINDOW_S} s), more than PLAN_MAX_PCT ${PLAN_MAX_PCT} %: fewer GB_REPS / GB_SIZES / arms (or PLAN_MAX_PCT=100)"

if [ "$DRY" = 1 ]; then
    echo "launch: $DETACHED"
    [ -n "$CONFLICT" ] && echo "dry run: a real run would wait up to $CONFLICT_WAIT_S s / refuse now: $CONFLICT" || echo "dry run: no conflicting window / bench / unit / 8091 listener; power and time gates ok ($TG_NOW)"
    echo "dry run: prep checks and configs ok (written to $OUT, removed on exit); production untouched; nothing posted; no unit armed"
    [ -n "$L7_WARN" ] && echo "dry run: L7 binary findings (a real run refuses them): $L7_WARN WARN" || echo "dry run: L7 binary $(basename "$L7_EXE") sha256 $EXE_SHA: name, strings (the l6i and l7 format strings), tree checks ok ($TREE_NOTE)"
    echo "dry run: $NAME_NOTE"
    echo "plan: outage expected ~$(( NEED_S / 60 )) min; cap $(( WINDOW_S / 60 )) min incl. restore; no step after $(( (WINDOW_S - RESERVE) / 60 )) min ($(( $(keep_for x) / 60 )) min of it kept for BASE2); $RUNIT.timer at +$(( (WINDOW_S - 300) / 60 )) min"
    echo "  power now: $(pwr)(start check: $POWER_WANT W on every GPU, all equal); MemAvailable now $MEMAV GiB (guardian floor $MIN_AVAIL_GIB GiB after the stop)"
    echo "  1 checks: production loaded, every GPU process its engine, conflicts again; $RUNIT.timer + $GUNIT.service armed; strata.service stopped; GPUs free; guardian (temp > $MAX_TEMP_C C for $HOT_S s, MemAvailable < $MIN_AVAIL_GIB GiB, user@1000 pressure full >= $PRESSURE_ABORT twice, disk < $MIN_DISK_RUN_GIB GiB, production back, GPU process outside strata-bench.scope, power.limit change) and watchdog (the abort point) started; first arm $PROBE_ARM with the early probe"
    post "**GPU-Messfenster l7 (STRATA_CHECKS_FREE_DEFER) läuft seit HH:MM:** Produktion pausiert ~$(( NEED_S / 60 )) min (max. $(( WINDOW_S / 60 ))), Arme $RUN_ARMS ... (sent only after the stop)"
    for a in $RUN_ARMS; do
        echo "  step arm_$a (expected ~$(( ($(arm_est "$a") + 30) / 60 )) min = $(arm_est "$a") s, cap $(( ARM_CAP / 60 )) min; skipped when it no longer fits):"
        echo "    server $SRV/serve/server.py on 127.0.0.1:$TPORT in strata-bench.scope (MemoryMax $MEMMAX), tier $TIER/$a (fresh), exe $(basename "$(cfg_exe "$OUT/$a/config.json")"), split $(cat "$OUT/$a/split")"
        echo "    changes: $(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["changes"])' "$OUT/$a/arm.json")"
        echo "    boot gate (decide_summary gate, floor $SPLIT_MIN_FREE_MIB MiB) logged; MMQ gate '48 of 48 layers' (else not measured)"
        [ "$SPEED_REPS" -gt 0 ] && ! untimed "$a" && echo "      [speed ~$T_SPEED s] l6s_giveback_bench.py speed: $SPEED_REPS cold ~${SPEED_TOK}-token reads (median tok/s; summary: within 15 % of BASE)"
        "$PY" -I -B "$GBB" run --dry-run --run-id "$TAG" --url "http://127.0.0.1:$TPORT" --engine-log "\$OUT/$a/engine.log" $(gb_args "$a") | sed "s/^  \[gb\]/      [gb]/"
        untimed "$a" || "$PY" -I -B "$PBB" pb --dry-run --run-id "$TAG" --url "http://127.0.0.1:$TPORT" --engine-log "\$OUT/$a/engine.log" $PB_ARGS | sed "s/^  \[pb\]/      [pb]/"
        untimed "$a" || "$PY" -I -B "$CKB" --dry-run --run-id "$TAG" --url "http://127.0.0.1:$TPORT" $CK_ARGS | sed "s/^  \[ck\]/      [ck]/"
    done
    [ "$BASE_GATE" = 1 ] && echo "  after arm_BASE: BASE gate (l7_summary.py --base-gate \$OUT/BASE: gb.json + probe ok, MMQ 48/48, >= 1 valid turn / chain / own full per size, a counted sibling rep, a valid P-B request, ck.json with ALL $CK_REPS counted reps valid for the many cell and the control, 0 l6i / l7 lines): fail -> log + hub post 'BASE gate failed: <why>', no further arm, production back at once" || echo "  BASE gate: off"
    echo "  then: production restarted (EXIT trap / $GUNIT.service / $RUNIT.timer), health checked (production.json + unit env/drop-ins unchanged, engine $(basename "$PEXE") with --layer-split $SPLIT_PROD); l7_summary.py summary -> summary.md; hub post"
    # self-tests (CPU only)
    miss=$(bash -c 'for f in tup bench_cg rss_peak bench_reclaim smi_rows mark mmq_check gate_fix srv_up arm_run fits untimed gb_args gb_est; do declare -F "$f" > /dev/null || echo "function $f"; done
        for v in PY DS GBB PBB CKB L OUT TIER TPORT TAG MEMMAX PROD_LIMITS SPLIT_MIN_FREE_MIB SMIQ SRV_START_S GB_ARGS_T GB_ARGS_U GB_EST_T GB_EST_U PB_ARGS PB_EST CK_ARGS CK_EST SPEED_REPS SPEED_TOK T_END; do [ -n "${!v:-}" ] || echo "variable $v"; done
        [ "$(gb_args VL7ON)" = "$GB_ARGS_U" ] && [ "$(gb_args HBASE)" = "$GB_ARGS_U" ] && for x in BASE L7OFF L7ON BASE2 L7ON2 L7OFF2; do [ "$(gb_args $x)" = "$GB_ARGS_T" ] || exit 1; done || echo "gb_args"
        [ "$(gb_est L7ON2)" = $(( GB_EST_T + PB_EST + CK_EST )) ] && [ "$(gb_est L7OFF)" = $(( GB_EST_T + PB_EST + CK_EST )) ] && [ "$(gb_est VL7ON)" = "$GB_EST_U" ] || echo "gb_est"' | tr '\n' ' ')
    [ -z "$miss" ] && echo "  self-test: every function / variable arm_run needs is exported (step shell), untimed args for VL7ON / HBASE, timed args for the six timed arms, timed estimate = gb + P-B + L7 cell: PASS" || { echo "  self-test: missing in the step shell: $miss FAIL"; exit 1; }
    st=$(bash -c 'mkdir -p "$OUT/selftest"; smi_rows selftest' | head -1)
    [ -n "$st" ] && echo "  self-test: power row '$st' ($(echo "$st" | tr ',' '\n' | wc -l) columns, want 11): $([ "$(echo "$st" | tr ',' '\n' | wc -l)" = 11 ] && echo PASS || echo FAIL)" || echo "  self-test: no power row from nvidia-smi WARN"
    r=$(bash -c 'nvidia-smi() { printf "380.00\n[N/A]\n380.00\n380.00\n"; }; '"$(declare -f limits)"'; limits'):$(bash -c 'nvidia-smi() { printf "380.00\n380.00\n379.6\n380\n"; }; '"$(declare -f limits)"'; limits')
    [ "$r" = ":380 380 380 380 " ] && echo "  self-test: limits() gives nothing on an [N/A] reading: PASS" || { echo "  self-test: limits() gave '$r' FAIL"; exit 1; }
    r=$( own=" "; why=; sleep 6 & c=$!; sleep 0.3
        OWN_CG=$(cg_of "$c" | sed 's#.*/##'); gpu_pid_check "$c"; a1="$why"
        why=; gpu_pid_check "$c"; a2="$why"                                  # (cached as own)
        own=" "; why=; OWN_CG=strata-bench.scope gpu_pid_check "$c"; a3="$why"   # same process, not in the bench scope
        kill "$c" 2>/dev/null; own=" "; why=; gpu_pid_check 999999999; a4="$why"
        echo "[$a1][$a2][${a3:+foreign}][$a4]" )
    [ "$r" = "[][][foreign][]" ] && echo "  self-test: guardian: own = inside strata-bench.scope's cgroup (not by exe path), a process elsewhere (production's engine started by another actor) is foreign, a vanished PID is ignored: PASS" \
        || { echo "  self-test: guardian own-PID check gave '$r', want '[][][foreign][]' FAIL"; exit 1; }
    r=$( systemctl() { echo activating; }; prod_back > /dev/null && echo 1 || echo 0
         systemctl() { echo inactive; }; prod_back > /dev/null && echo 1 || echo 0
         systemctl() { echo inactive; }; ss() { echo "LISTEN 0 128 0.0.0.0:8090"; }; OUT=$OUT/selftest; : > "$OUT/prod.down"; prod_back > /dev/null && echo 1 || echo 0
         rm -f "$OUT/prod.down"; prod_back > /dev/null && echo 1 || echo 0 )
    [ "$(echo $r)" = "1 0 1 0" ] && echo "  self-test: guardian's prod_back (strata.service activating -> abort; inactive -> none; 8090 listener only after prod.down): PASS" \
        || { echo "  self-test: prod_back gave '$(echo $r)', want '1 0 1 0' FAIL"; exit 1; }
    [ -r "$UPRESS" ] && [ -n "$(upress_full)" ] && echo "  self-test: user@1000 memory.pressure readable (some/full avg10 $(upress) %; the guardian ends the window at full >= $PRESSURE_ABORT twice): PASS" \
        || echo "  self-test: $UPRESS not readable: no memory-pressure guard WARN"
    r=$(grep -c "rm -rf -- /media/raid0/strata-kvspill-bench/l7; systemctl --user start strata.service" "$0")
    [ "$r" -ge 2 ] && [ "$TIER" = /media/raid0/strata-kvspill-bench/l7 ] && echo "  self-test: $RUNIT.timer and $GUNIT.service remove the fixed tier dir $TIER before production's start: PASS" \
        || { echo "  self-test: restore paths do not remove the tier dir ($r) FAIL"; exit 1; }
    r=$(T0=$(ts_at 2026-12-05 04:05); WINDOW_S=9000 RESERVE=900 LATEST_END=10:00; echo "$(( T0 + WINDOW_S - 300 - $(end_ts) ))")
    [ "$r" = 600 ] && echo "  self-test: the restore timer fires 600 s after the abort point (both from the pre-stop T0): PASS" || { echo "  self-test: restore timer vs abort point $r s FAIL"; exit 1; }
    # l7: RESERVE 900 (WINDOW_S 5400): the abort point 75 min, the restore timer 600 s
    # later; the normal restore path after the abort point (step INT + 30 s, free_gpus <= 150 s, production's load <= 120 s;
    # measured 85-115 s) needs <= 300 s
    r=$(T0=$(ts_at 2026-12-05 12:00); LATEST_END=none; echo "$(( T0 + WINDOW_S - 300 - $(end_ts) )) $(( $(end_ts) - T0 ))")
    [ "$r" = "$(( RESERVE - 300 )) $(( WINDOW_S - RESERVE ))" ] && [ "$RESERVE" -ge 600 ] && [ $(( 30 + 150 + 120 )) -le $(( RESERVE - 300 )) ] \
        && echo "  self-test: RESERVE $RESERVE: abort point at $(( (WINDOW_S - RESERVE) / 60 )) min, restore timer $(( RESERVE - 300 )) s later (>= the normal restore path's 300 s), outage cap $(( WINDOW_S / 60 )) min: PASS" \
        || { echo "  self-test: RESERVE $RESERVE / restore timer ($r) FAIL"; exit 1; }
    r=$(systemctl --user show strata.service -p ExecStart --value 2>/dev/null | grep -oE '(path|argv\[\])=[^;}]*' | grep -c .)
    [ "$r" = 2 ] && echo "  self-test: unit_fp hashes ExecStart's path + argv only: PASS" || { echo "  self-test: unit_fp ExecStart fields $r, want 2 FAIL"; exit 1; }
    me_alive $$ && ! me_alive 1 && echo "  self-test: me_alive (own start time; a reused PID is not this script): PASS" || { echo "  self-test: me_alive FAIL"; exit 1; }
    r=$(sed -n "/^L7_EXE=/p; /^ARMS_FIXED=/p; /^ARMS=/p; /^WINDOW_S=/p; /^POWER_WANT=/p; /^EARLIEST_START=/p; /^NIGHT_CUT=/p; /^PLAN_SPARE_MIN=/p; /^PLAN_SCALE=/p; /^GB_SIZES=/p; /^SIB_SIZES=/p; /^GB_VSIZES=/p; /^PB_RS=/p; /^CK_SIZE=/p; /^CK_ARGS=/p; /^SPEED_REPS=/p; /^GB_ARGS_T=/p; /^GB_ARGS_U=/p; /^BASE_GATE=/p; /^T_BOOT=/p" "$0" | tr '\n' ' ')
    case $r in *'strata-212q50-l7-b873f022}'*'L7_SHA_WANT:-d6fe7648}'*'ARMS_FIXED="BASE L7OFF L7ON BASE2 L7ON2 L7OFF2 VL7ON HBASE"'*'ARMS:-$ARMS_FIXED}'*'WINDOW_S:-5400}'*'RESERVE:-900}'*'POWER_WANT:-380}'*'EARLIEST_START:-04:00}'*'LATEST_END:-10:00}'*'NIGHT_CUT=23:00 '*'PLAN_SPARE_MIN:-120}'*'PLAN_SCALE:-72}'*'GB_SIZES:-128000,32000}'*'GB_REPS:-5}'*'GB_FULL_REPS:-5}'*'SIB_SIZES:-32000}'*'SIB_REPS:-5}'*'GB_VSIZES:-32000}'*'GB_VREPS:-1}'*'GB_VFULL_REPS:-2}'*'SIB_VREPS:-0}'*'PB_RS:-12000}'*'PB_NS:-900}'*'PB_REPS:-5}'*'PB_USERS:-2}'*'SPEED_REPS:-3}'*'GB_ARGS_T="$GB_COMMON --sizes $GB_SIZES --reps $GB_REPS --full-reps $GB_FULL_REPS --sib-sizes'*'GB_ARGS_U="$GB_COMMON --sizes $GB_VSIZES --reps $GB_VREPS --full-reps $GB_VFULL_REPS --sib-sizes'*'CK_SIZE:-128000}'*'CK_REPS:-5}'*'CK_X_TOKENS:-900}'*'CK_TOKENS:-8}'*'CK_PAUSE:-1.5}'*'CK_ARGS="--size $CK_SIZE --reps $CK_REPS --x-tokens $CK_X_TOKENS --tokens $CK_TOKENS --pause $CK_PAUSE --hold $GB_HOLD"'*'BASE_GATE:-1}'*'T_BOOT:-130}'*'T_END:-40}'*'echo 15 || echo 0)}'*)
        echo "  self-test: defaults (l7, pre-registered 2026-12-05) L7_EXE strata-212q50-l7-b873f022 / sha d6fe7648, ARMS '$ARMS_FIXED' (all mandatory, fixed order), WINDOW_S 5400 (90 min incl. restore), RESERVE 900, PLAN_SPARE_MIN 120 s, PLAN_SCALE 72 %, 380 W, 04:00-10:00, night cut 23:00 (fixed), timed: speed x 3, T2 + full 128K 32K x 5 (+ prime) / 5 fulls, sibling 32K x 5, P-B 12K N900 x 5 (2 users), L7 cell 128K x 5 (+ prime) with ~900-token cold reads; untimed: 32K x 1 (+ prime) / 2 fulls, no sibling; overheads boot 130 / end 40 / speed 15 s: PASS" ;;
        *) echo "  self-test: defaults not as decided ($r) FAIL"; exit 1 ;; esac
    case " $GB_ARGS_T $GB_ARGS_U " in *" --sib-only "*|*" --full32-reps "*) echo "  self-test: --sib-only / --full32-reps in the gb args FAIL"; exit 1 ;;
        *) echo "  self-test: the gb args carry --sizes (T2 + full cells) and neither --sib-only nor --full32-reps (the bench's default mode): PASS" ;; esac
    # the neutral launch: the documented symlink and the systemd-run line match neither peer pattern (the windows' conflict
    # check and deploy-*.sh's pgrep); the script's own name does (so a direct start is refused in a real run)
    LNK=/run/user/1000/strata-l7/l7-go.sh
    LCMD="systemd-run --user --unit=strata-window-l7 --collect -p KillMode=mixed -p TimeoutStopSec=1200 -p Environment=PATH=/usr/local/cuda-13.0/bin:/usr/local/bin:/usr/bin:/bin --setenv=EARLIEST_START=09:00 --setenv=LATEST_END=22:30 $LNK"
    MK="python3 -c 'import os; d=\"/run/user/1000/strata-l7\"; os.makedirs(d, exist_ok=True); os.path.lexists(d + \"/l7-go.sh\") or os.symlink(\"$P3/win\" + \"dow-l7.sh\", d + \"/l7-go.sh\")'"
    nm=0; for x in "$LCMD" "/bin/bash $LNK" "$MK"; do echo "$x" | grep -qE '(window|deploy)-[A-Za-z0-9_-]+[.]sh' && nm=$((nm + 1)); echo "$x" | grep -qE 'window-[A-Za-z0-9_-]*\.sh' && nm=$((nm + 1)); done
    echo "/bin/bash $P3/window-l7.sh" | grep -qE '(window|deploy)-[A-Za-z0-9_-]+[.]sh' || nm=$((nm + 10))
    grep -qF "if echo \"\$MYCMD\" | grep -qE '(window|deploy)-[A-Za-z0-9_-]+[.]sh'; then" "$0" || nm=$((nm + 100))
    [ "$nm" = 0 ] && echo "  self-test: neutral launch: the symlink $LNK, its systemd-run line and the link-making python line match neither peer pattern, a direct start by name does (refused in a real run): PASS" \
        || { echo "  self-test: neutral launch check ($nm) FAIL"; exit 1; }
    # the diag chain and the diag window's units (as l6s) and a detached deploy unit are conflicts
    r=0; for u in 'strata-window*' '*-restore.timer' '*-restore.service' '*-guard.service' 'vllm-kv-*' 'vllm-qwen4-*' \
                  'strata-diagchain*' 'strata-window-diag*' 'diag-restore*' 'diag-guard*' 'strata-deploy*'; do
        case " $CF_UNITS " in *" $u "*) r=$((r + 1)) ;; esac; done
    rr=$( systemctl() { case "$*" in *list-units*) printf '%s loaded active running x\n' strata-diagchain.service diag-restore.timer diag-guard.service strata-window-diag.service strata-deploy-l6i.service strata-window-w200k.service w200k-restore.timer strata-window-l7.service ;; *) return 1 ;; esac; }
          ss() { :; }; MYU=strata-window-l7.service; conflicts )
    [ "$r" = 11 ] && case $rr in *"strata-diagchain.service is active"*"diag-restore.timer is active"*"diag-guard.service is active"*"strata-window-diag.service is active"*"strata-deploy-l6i.service is active"*"strata-window-w200k.service is active"*"w200k-restore.timer is active"*) true ;; *) false ;; esac \
        && ! echo "$rr" | grep -q 'strata-window-l7.service is active' \
        && echo "  self-test: conflict units include strata-diagchain*, strata-window-diag*, diag-restore*, diag-guard*, strata-deploy* (and the earlier six); stubbed active units are reported (a running w200k window and its restore timer too), the window's own unit is not: PASS" \
        || { echo "  self-test: conflict pattern list ($r of 11) / stub '$rr' FAIL"; exit 1; }
    # time gate (synthetic days): 04:05 + 150 min ok; 03:50 too early; 08:00 + 150 min > 10:00; overrides
    st=0
    ( WINDOW_S=9000 EARLIEST_START=04:00 LATEST_END=10:00; time_gate "$(ts_at 2026-12-05 04:05)" ) && st=$((st + 1))
    ( WINDOW_S=9000 EARLIEST_START=04:00 LATEST_END=10:00; time_gate "$(ts_at 2026-12-05 03:50)" ) || st=$((st + 1))
    ( WINDOW_S=9000 EARLIEST_START=04:00 LATEST_END=10:00; time_gate "$(ts_at 2026-12-05 08:00)" ) || st=$((st + 1))
    ( WINDOW_S=9000 EARLIEST_START=none LATEST_END=22:30; time_gate "$(ts_at 2026-12-05 03:50)" ) && st=$((st + 1))
    ( WINDOW_S=9000 EARLIEST_START=04:00 LATEST_END=none; time_gate "$(ts_at 2026-12-05 19:00)" ) && st=$((st + 1))
    # the night cut (23:00) holds whatever the overrides say: 21:00 + 150 min, LATEST_END=none / 23:59 -> refused; 20:30 + 150 = 23:00 ok
    ( WINDOW_S=9000 EARLIEST_START=04:00 LATEST_END=none; time_gate "$(ts_at 2026-12-05 21:00)" ) || st=$((st + 1))
    ( WINDOW_S=9000 EARLIEST_START=none LATEST_END=23:59; time_gate "$(ts_at 2026-12-05 21:00)" ) || st=$((st + 1))
    ( WINDOW_S=9000 EARLIEST_START=none LATEST_END=none; time_gate "$(ts_at 2026-12-05 20:30)" ) && st=$((st + 1))
    ( WINDOW_S=9000 EARLIEST_START=09:00 LATEST_END=22:30; time_gate "$(ts_at 2026-12-05 10:00)" ) && st=$((st + 1))
    ( WINDOW_S=9000 EARLIEST_START=09:00 LATEST_END=22:30; time_gate "$(ts_at 2026-12-05 20:30)" ) || st=$((st + 1))
    [ "$st" = 10 ] && echo "  self-test: time gate (04:05 ok, 03:50 / 08:00 refused, EARLIEST_START=none / LATEST_END=none override; night cut 23:00 always: 21:00 + 150 min refused even with LATEST_END=none / 23:59, 20:30 ok; daytime 09:00-22:30: 10:00 ok, 20:30 refused): PASS" || { echo "  self-test: time gate $st of 10 FAIL"; exit 1; }
    r=$(T0=$(ts_at 2026-12-05 21:00); WINDOW_S=9000 RESERVE=900 LATEST_END=none; end_ts)
    [ "$r" = "$(( $(ts_at 2026-12-05 23:00) - 900 ))" ] && echo "  self-test: the abort point is NIGHT_CUT - RESERVE (22:45) even with LATEST_END=none: PASS" || { echo "  self-test: end_ts with the night cut $r FAIL"; exit 1; }
    r=$(T0=$(ts_at 2026-12-05 08:30); WINDOW_S=9000 RESERVE=900 LATEST_END=10:00; end_ts)
    [ "$r" = "$(( $(ts_at 2026-12-05 10:00) - 900 ))" ] && echo "  self-test: the abort point is LATEST_END - RESERVE when that is earlier than the cap: PASS" || { echo "  self-test: end_ts $r FAIL"; exit 1; }
    # lesson 2026-12-05: no bare wait (it also waits for '>(tee)' process substitutions), and no process substitution with tee
    r=$(grep -nE '(^|[;&|({[:space:]])wait([[:space:]]*($|;|&&|[|][|]|[)]))' "$0" | grep -vE '^[0-9]+:[[:space:]]*#|NO_BARE_WAIT_CHECK')
    t=$(grep -nE '>[(] *tee' "$0" | grep -vE '^[0-9]+:[[:space:]]*#|NO_BARE_WAIT_CHECK')
    [ -z "$r$t" ] && echo "  self-test: no bare 'wait' and no '>(tee ...)' in this script: PASS" || { echo "  self-test: bare wait / tee substitution: $r $t FAIL"; exit 1; }   # NO_BARE_WAIT_CHECK
    # the MMQ gate on synthetic logs (48 of 48 / 15 of 48 / none)
    printf 'strata: prompt MMQ reads resident experts in place (STRATA_MMQ_DIRECT=1): 48 of 48 layers\n' > "$OUT/selftest/m48.log"
    printf 'strata: prompt MMQ reads resident experts in place (STRATA_MMQ_DIRECT=1): 15 of 48 layers\n' > "$OUT/selftest/m15.log"
    : > "$OUT/selftest/m0.log"
    mmq_check "$OUT/selftest/m48.log" > /dev/null && ! mmq_check "$OUT/selftest/m15.log" > /dev/null && ! mmq_check "$OUT/selftest/m0.log" > /dev/null \
        && echo "  self-test: MMQ gate (48 of 48 passes, 15 of 48 / no line fail): PASS" || { echo "  self-test: MMQ gate FAIL"; exit 1; }
    G=$L/results/l1a-window-20261203-193953/BASE/engine.log          # the l1a build that read 15 of 48 in place
    [ -f "$G" ] && { mmq_check "$G" > /dev/null && { echo "  self-test: the l1a window's BASE log (15 of 48) passed the MMQ gate FAIL"; exit 1; } || echo "  self-test: the l1a window's BASE log ('$(mmq_check "$G")') fails the MMQ gate: PASS"; }
    G=$L/results/decide2-window-20261203-031250/SPLIT/engine.log
    if [ -f "$G" ]; then
        "$PY" -I -B "$DS" gate --log "$G" --arm selftest --split "$SPLIT_PROD" --min-free "$SPLIT_MIN_FREE_MIB" --out "$OUT/selftest/gate.json" | sed 's/^/  self-test (decide2 SPLIT engine.log): /'
    fi
    "$PY" -I -B "$GBB" --self-test | grep -E '^==>|FAIL' | sed 's/^/  self-test: /'
    "$PY" -I -B "$GBB" --self-test > /dev/null || { echo "  self-test: l6s_giveback_bench FAIL"; exit 1; }
    "$PY" -I -B "$GBB" --url "http://127.0.0.1:8090" --dry-run > /dev/null; [ $? = 2 ] && echo "  self-test: l6s_giveback_bench refuses 8090: PASS" || { echo "  self-test: l6s_giveback_bench does not refuse 8090 FAIL"; exit 1; }
    "$PY" -I -B "$PBB" pb --url "http://127.0.0.1:8090" --dry-run > /dev/null; [ $? = 2 ] && echo "  self-test: diag_bench refuses 8090: PASS" || { echo "  self-test: diag_bench does not refuse 8090 FAIL"; exit 1; }
    "$PY" -I -B "$PBB" --self-test > /dev/null && echo "  self-test: diag_bench --self-test: PASS" || { echo "  self-test: diag_bench --self-test FAIL"; exit 1; }
    "$PY" -I -B "$CKB" --url "http://127.0.0.1:8090" --dry-run > /dev/null; [ $? = 2 ] && echo "  self-test: l7_cold_bench refuses 8090: PASS" || { echo "  self-test: l7_cold_bench does not refuse 8090 FAIL"; exit 1; }
    "$PY" -I -B "$CKB" --self-test | grep -E '^==>|^  FAIL:' | sed 's/^/  self-test: /'
    "$PY" -I -B "$CKB" --self-test > /dev/null || { echo "  self-test: l7_cold_bench FAIL"; exit 1; }
    "$PY" -I -B "$L6SUM" --self-test > /dev/null && echo "  self-test: l6i_summary --self-test (unchanged; l7_summary builds on it): PASS" || { echo "  self-test: l6i_summary FAIL"; exit 1; }
    "$PY" -I -B "$SUM" --self-test | grep -E '^==>|^  FAIL:' | sed 's/^/  self-test: /'
    "$PY" -I -B "$SUM" --self-test > /dev/null || { echo "  self-test: l7_summary FAIL"; exit 1; }
    # the binaries' format strings: production's (l6) give-back line with path= (turn / chain / full with own checkpoints,
    # moved or not), its GIVEBACK_DIRECT startup line and L7_EXE's GIVEBACK_MOVE startup line, printf'ed as the engine
    # does, go through l6s_summary's parser (Arm: kinds, own_moved, move_startup)
    fmt=$(grep -aoE 'slot %d gave back %lld tokens of this conversation \(%s\) in %\.1f ms%s' "$PEXE" | head -1)
    fp=$(grep -aoE ' path=%s copy_ms=%\.1f' "$PEXE" | head -1)
    fo=$(grep -aoE 'all it holds, and %zu checkpoint%s of its own%s' "$PEXE" | head -1 | sed 's/%zu/%d/')
    fmv=$(grep -aoE 'STRATA_GIVEBACK_MOVE=1 \(%s\)' "$L7_EXE" | head -1)
    fmvt=$(grep -aoE 'a give-back of all it holds moves its own checkpoints' "$L7_EXE" | head -1)
    mkdir -p "$OUT/selftest/FMT"
    { LC_ALL=C printf "strata batch: ${fmt:-MISSING}\n" 0 131072 "$(LC_ALL=C printf "${fo:-MISSING}" 1 "" ", moved")" 300.15 "$(LC_ALL=C printf "${fp:-MISSING}" direct 140.24)"
      LC_ALL=C printf "strata batch: ${fmt:-MISSING}\n" 0 131072 "$(LC_ALL=C printf "${fo:-MISSING}" 2 "s" "")" 350.05 "$(LC_ALL=C printf "${fp:-MISSING}" direct 190.0)"
      LC_ALL=C printf "strata batch: ${fmt:-MISSING}\n" 3 65536 "its turn checkpoint" 140.05 "$(LC_ALL=C printf "${fp:-MISSING}" direct-ckpt 81.26)"
      LC_ALL=C printf "strata batch: $(grep -aoE 'STRATA_SLOT_GIVEBACK_DIRECT=%d \(verify=%d, slot copy direct=%d\)' "$PEXE" | head -1)\n" 1 0 1
      [ -n "$fmv" ] && [ -n "$fmvt" ] && LC_ALL=C printf "strata batch: $fmv\n" "$fmvt"; } > "$OUT/selftest/FMT/engine.log" 2>/dev/null
    "$PY" -I -B -c 'import importlib.util,sys
s=importlib.util.spec_from_file_location("l6s", sys.argv[1]); m=importlib.util.module_from_spec(s); s.loader.exec_module(m)
a=m.Arm(sys.argv[2], "FMT"); g=a.kinds("gb")
ok = len(g) == 3 and [m.own_moved(x["what"]) for x in g] == [True, False, None] and g[0]["total_ms"] == 300.1 \
     and g[0]["path"] == "direct" and g[0]["copy_ms"] == 140.2 and g[0]["tokens"] == 131072 and g[2]["cls"] == "turn" \
     and g[2]["path"] == "direct-ckpt" and a.startup() == (1, 0, 1)
want_mv = sys.argv[3] == "1"
ok = ok and (a.move_startup == "on" if want_mv else a.move_startup is None)
sys.exit(0 if ok else 1)' "$P3/l6s_summary.py" "$OUT/selftest" "$([ -n "$fmv" ] && [ -n "$fmvt" ] && echo 1 || echo 0)" \
        && echo "  self-test: the binaries' format strings (production's give-back line with path= for turn / full own checkpoints moved and not, GIVEBACK_DIRECT startup$([ -n "$fmv" ] && echo ", L7_EXE's GIVEBACK_MOVE startup")) parse through l6s_summary (which l6i_summary builds on): PASS" \
        || { echo "  self-test: format strings from the binaries do not parse ($(head -3 "$OUT/selftest/FMT/engine.log" | tr '\n' '|')) FAIL"; exit 1; }
    # the sibling cell's source / park lines, printf'ed from both binaries' format strings, through the bench's parser + sib_source
    for b in "$PEXE" "$L7_EXE"; do
        fr=$(grep -aoE 'conversation cache: restored %lld%s tokens \(%s\) in %\.1f ms; parked=%zu bytes=%zu%s%s' "$b" | head -1)
        fk=$(grep -aoE 'conversation cache: %s %zu tokens in %\.1f ms; parked=%zu bytes=%zu evictions=%zu snapshot_bytes=%zu reused_kv_bytes=%zu capture=async capture_ms=%\.1f wait_ms=%\.1f' "$b" | head -1)
        { LC_ALL=C printf "strata serve: ${fr:-MISSING}\n" 32150 "" checkpoint 70.04 1 99 "" ""
          LC_ALL=C printf "strata serve: ${fk:-MISSING}\n" parked 32211 41.26 2 99 0 98 0 40.0 0.0
          LC_ALL=C printf "strata batch: ${fmt:-MISSING}\n" 3 32100 "its turn checkpoint" 50.05 "$(LC_ALL=C printf "${fp:-MISSING}" direct-ckpt 40.0)"; } > "$OUT/selftest/sibfmt.log" 2>/dev/null
        "$PY" -I -B -c 'import importlib.util,sys
s=importlib.util.spec_from_file_location("gb6", sys.argv[1]); m=importlib.util.module_from_spec(s); s.loader.exec_module(m)
L=[m.parse_line(x) for x in open(sys.argv[2])]
ok = len(L) == 3 and all(L) and L[0]["kind"] == "cache" and L[0]["src"] == "checkpoint" and L[0]["tokens"] == 32150 \
     and L[1]["kind"] == "park" and L[1]["stored"] and L[1]["tokens"] == 32211 and L[1]["slot"] is None \
     and m.sib_source([L[2]], 3)[0] == "slot-turn-same-slot" and m.sib_source([L[0]], 3)[0] == "cache-restore"
sys.exit(0 if ok else 1)' "$GBB" "$OUT/selftest/sibfmt.log" \
            && echo "  self-test: $(basename "$b")'s cache restore / park / turn give-back formats parse into the sibling source classes: PASS" \
            || { echo "  self-test: $(basename "$b")'s sibling-cell formats do not parse ($(tr '\n' '|' < "$OUT/selftest/sibfmt.log" | cut -c1-300)) FAIL"; exit 1; }
    done
    # round 3 (C1): the STATE_HASH line, printf'ed from each binary's own format string (ple_prev=%d,%d, negative values
    # too), parses with every field through the bench's parser (l6s_summary compares all of them but mtp)
    for b in "$PEXE" "$L7_EXE"; do
        fh=$(grep -aoE 'STATE_HASH L=%lld gdn=%016llx ple=%016llx tail=%016llx pooled=%016llx kv=%016llx mtp=%016llx stale=%016llx dead=%016llx pooled_full=%016llx ple_prev=%d,%d' "$b" | head -1)
        LC_ALL=C printf "strata serve: ${fh:-MISSING}\n" 14087 1 2 3 4 5 6 7 8 9 248069 -271 > "$OUT/selftest/hashfmt.log" 2>/dev/null
        "$PY" -I -B -c 'import importlib.util,sys
s=importlib.util.spec_from_file_location("gb6", sys.argv[1]); m=importlib.util.module_from_spec(s); s.loader.exec_module(m)
L=[m.parse_line(x) for x in open(sys.argv[2])]
ok = len(L) == 1 and L[0] and L[0]["kind"] == "hash" and set(L[0]) - {"kind"} == set(m.HASH_KEYS) and L[0]["ple_prev"] == [248069, -271] \
     and L[0]["L"] == 14087 and L[0]["kv"] == "0000000000000005" and L[0]["pooled_full"] == "0000000000000009"
sys.exit(0 if ok else 1)' "$GBB" "$OUT/selftest/hashfmt.log" \
            && echo "  self-test: $(basename "$b")'s STATE_HASH format parses with all fields incl. ple_prev (two signed ints): PASS" \
            || { echo "  self-test: $(basename "$b")'s STATE_HASH format does not parse ($(cut -c1-300 "$OUT/selftest/hashfmt.log")) FAIL"; exit 1; }
    done
    [ -n "$fmv" ] && [ -n "$fmvt" ] || echo "  self-test: $(basename "$L7_EXE") has no 'STRATA_GIVEBACK_MOVE=1 (%s)' startup format (a stand-in? a real run refuses it) WARN"
    # l6i: the two new lines, printf'ed from L7_EXE's own format strings (the give-back line from its own format, then the
    # split line; a read cuts line with two parts and a cancelled one), go through l6i_summary.py's scan: every line parses,
    # the split pairs with the give-back line, GB_RE still matches the give-back line; production's binary has neither format
    fg=$(grep -aoE 'slot %d gave back %lld tokens of this conversation \(%s\) in %\.1f ms%s' "$L7_EXE" | head -1)
    fs=$(grep -aoE 'slot %d give-back split: tokens=%lld total_ms=%\.1f copy_ms=%\.1f lane_ms=%\.1f lane_give=%lld discard_ms=%\.1f rest_ms=%\.1f' "$L7_EXE" | head -1)
    fc=$(grep -aoF "$FMT_CUTS" "$L7_EXE" | head -1); fpt=$(grep -aoF "$FMT_PART" "$L7_EXE" | head -1)
    { LC_ALL=C printf "strata batch: ${fg:-MISSING}\n" 3 131072 "$(LC_ALL=C printf "${fo:-MISSING}" 1 "" ", moved")" 101.54 "$(LC_ALL=C printf "${fp:-MISSING}" direct 80.21)"
      LC_ALL=C printf "strata batch: ${fs:-MISSING}\n" 3 131072 101.54 80.21 12.0 131072 0.0 9.33
      LC_ALL=C printf "${fc:-MISSING}%s%s\n" 32100 100 2 "$(LC_ALL=C printf "${fpt:-MISSING}" 100 32093 batched message+turn ok 900.04 12.5)" "$(LC_ALL=C printf "${fpt:-MISSING}" 32093 32099 windows end skip 40.0 0.0)"
      LC_ALL=C printf "${fc:-MISSING}%s cancelled\n" 9000 8192 1 "$(LC_ALL=C printf "${fpt:-MISSING}" 8192 8990 batched turn fail 300.0 1.0)"
      LC_ALL=C printf "strata serve: prompt 32100 tokens = 100 reused + 32000 read in 5000 ms (6400.0 tok/s), 1 generated in 10 ms (100.0 tok/s), drafts accepted 0 of 0, 3 checkpoints\n"; } > "$OUT/selftest/l6ifmt.log" 2>/dev/null
    "$PY" -I -B -c 'import importlib.util,sys
s=importlib.util.spec_from_file_location("l6i", sys.argv[1]); m=importlib.util.module_from_spec(s); s.loader.exec_module(m)
sc=m.scan(sys.argv[2]); st, txt = m.log_rule("fmt", sc, True)
x = sc["split"][0] if sc["split"] else {}
ok = st == "PASS" and sc["gb"] == 1 and not sc["gb_bad"] and len(sc["split"]) == 1 and sc["split_paired"] == 1 and sc["split_copy_eq"] == 1 \
     and x.get("tokens") == 131072 and x.get("rest_ms") == 9.3 and len(sc["cuts"]) == 2 and not sc["cuts_bad"] and sc["msg_cuts"] == 1 \
     and sc["cancelled"] == 1 and sc["ck_fail"] == 1 and sc["cuts"][0]["parts"][0]["kinds"] == ["message", "turn"]
print(txt); sys.exit(0 if ok else 1)' "$L6SUM" "$OUT/selftest/l6ifmt.log" > "$OUT/selftest/l6ifmt.txt" 2>&1 \
        && echo "  self-test: $(basename "$L7_EXE")'s give-back line + 'give-back split' line + 'read cuts' lines (printf'ed from its own format strings) parse through l6i_summary's scan (split paired, copy_ms equal, kinds message+turn, cancelled, ck=fail): PASS" \
        || { echo "  self-test: the l6i format strings do not parse ($(cat "$OUT/selftest/l6ifmt.txt" | tail -2 | tr '\n' '|'); $(tr '\n' '|' < "$OUT/selftest/l6ifmt.log" | cut -c1-400)) FAIL"; exit 1; }
    for k in "$FMT_SPLIT" "$FMT_CUTS" "$FMT_PART"; do grep -qaF -- "$k" "$PEXE" && { echo "  self-test: production's binary has '$k' FAIL"; exit 1; }; done
    echo "  self-test: production's binary $(basename "$PEXE") has neither l6i format string (BASE / BASE2 / HBASE must log 0 such lines): PASS"
    # l7: the drop / drain / queue full / startup lines, printf'ed from L7_EXE's own format strings, go through l7_summary's
    # scan7 + log7_rule (as a switch-on arm: PASS; as switch-off: FAIL on the startup line and deferred >= 1) and the L7
    # cell's parser; production's binary has none of them
    fd=$(grep -aoE 'strata serve: checkpoint drop: where=%s main_before=%zu dropped=%zu pooled=%zu deferred=%zu sync_freed=%zu serve_ms=%\.2f zero_ms=%\.2f queue=%zu site=%s' "$L7_EXE" | head -1)
    fr=$(grep -aoE 'strata serve: checkpoint free drain: site=%s items=%zu mib=%zu ms=%\.2f' "$L7_EXE" | head -1)
    fq=$(grep -aoE 'strata serve: checkpoint free queue full: site=%s sync_freed=%zu queue=%zu queue_mib=%zu' "$L7_EXE" | head -1)
    fu=$(grep -aoE 'strata batch: STRATA_CHECKS_FREE_DEFER=1 \(a dropped checkpoint the pool does not keep is freed on a background thread; queue cap %zu checkpoints / %zu MiB, a full queue frees synchronously; RAM-floor decisions drain it first\)' "$L7_EXE" | head -1)
    fd=${fd//%zu/%d}; fr=${fr//%zu/%d}; fq=${fq//%zu/%d}; fu=${fu//%zu/%d}
    { LC_ALL=C printf "${fu:-MISSING}\n" 64 8192
      LC_ALL=C printf "${fd:-MISSING}\n" cold 12 12 4 8 0 0.314 2.051 8 offpath
      LC_ALL=C printf "${fd:-MISSING}\n" other 3 2 0 2 0 0.02 0.0 10 cvec
      LC_ALL=C printf "${fr:-MISSING}\n" slot_park_start 10 900 12.5
      LC_ALL=C printf "${fq:-MISSING}\n" offpath 2 64 8190; } > "$OUT/selftest/l7fmt.log" 2>/dev/null
    "$PY" -I -B -c 'import importlib.util,sys
s=importlib.util.spec_from_file_location("l7s", sys.argv[1]); m=importlib.util.module_from_spec(s); s.loader.exec_module(m)
t=m.scan7(sys.argv[2]); on=m.log7_rule("L7ON", dict(t, qfull=[])); onq=m.log7_rule("L7ON", t); vq=m.log7_rule("VL7ON", t); off=m.log7_rule("L7OFF", t); base=m.log7_rule("BASE", t)
L=[m.CKB.parse_any(x) for x in open(sys.argv[2])]
ok = on[0] == "PASS" and onq[0] == "FAIL" and "queue full" in onq[1] and vq[0] == "FAIL" and off[0] == "FAIL" and base[0] == "FAIL" and t["startup"] == 1 and len(t["drops"]) == 2 and not t["bad"]      and t["drops"][0] == {"where": "cold", "main_before": 12, "dropped": 12, "pooled": 4, "deferred": 8, "sync_freed": 0, "serve_ms": 0.31, "zero_ms": 2.05, "queue": 8, "site": "offpath"}      and len(t["drains"]) == 1 and len(t["qfull"]) == 1 and [x["kind"] for x in L if x] == ["drop", "drop", "drain", "qfull"]
print(on[1]); sys.exit(0 if ok else 1)' "$SUM" "$OUT/selftest/l7fmt.log" > "$OUT/selftest/l7fmt.txt" 2>&1 \
        && echo "  self-test: $(basename "$L7_EXE")'s startup / checkpoint drop / drain / queue full lines (printf'ed from its own format strings) parse through l7_summary's scan (switch-on rule PASS without the queue full line, FAIL with it in L7ON and VL7ON - Codex-Astra #23696; switch-off and production rules FAIL) and the L7 cell's parser: PASS" \
        || { echo "  self-test: the l7 format strings do not parse ($(tail -2 "$OUT/selftest/l7fmt.txt" | tr '\n' '|'); $(tr '\n' '|' < "$OUT/selftest/l7fmt.log" | cut -c1-400)) FAIL"; exit 1; }
    for k in "checkpoint drop: where=" "checkpoint free drain:" "checkpoint free queue full:" "STRATA_CHECKS_FREE_DEFER"; do grep -qaF -- "$k" "$PEXE" && { echo "  self-test: production's binary has '$k' FAIL"; exit 1; }; done
    echo "  self-test: production's binary $(basename "$PEXE") has no l7 format string (BASE / BASE2 / HBASE must log 0 such lines): PASS"
    # the BASE gate: wired right after BASE; on a BASE without gb.json it fails closed (rc 1, why, post printed)
    grep -qxF '    if [ "$a" = BASE ]; then base_gate_check || break; rescale_after_base; fi' "$0" && grep -q "^    if grep -qa 'early probe failed'" "$0" \
        && echo "  self-test: early-probe stop after every arm and BASE gate + rescale after arm_BASE wired (break -> EXIT trap -> back: the normal restore): PASS" || { echo "  self-test: BASE gate not wired FAIL"; exit 1; }
    mkdir -p "$OUT/selftest/BASE"
    r=$( (OUT=$OUT/selftest; base_gate_check) 2>&1); rc=$?
    { [ $rc = 1 ] && echo "$r" | grep -q '\[hub post, not sent\] BASE gate failed: no gb.json' && grep -q '^BASE gate failed: no gb.json' "$OUT/selftest/abort.reason"; } \
        && echo "  self-test: base_gate_check on a BASE without data -> rc 1, abort.reason, hub post 'BASE gate failed: no gb.json': PASS" \
        || { echo "  self-test: base_gate_check fail path gave rc $rc ($r) FAIL"; exit 1; }
    # the closing hub post carries the verdict, every (c) / (drift) / (b'') / (b-on) / (gain) / (log) / (global) decision line, no INFO line
    mkdir -p "$OUT/selftest/PL"
    { echo "==> (global) L7ON: MMQ 48 of 48, startup lines, one power.limit, no restart, speed within 15 % PASS"
      echo "==> (log) l7 lines L7ON: startup 1, drop lines 40 (deferred >= 1: 12), drain 0, queue full 0, bad 0 PASS"
      echo "==> (log) l6i lines L7ON: read cuts lines 40 (all parse, parts consistent: yes), split lines 17 (all parse, rest_ms >= -1: yes; rest_ms min 0.3) PASS"
      echo "==> info (log) L7ON drop lines: where=cold 14 ... INFO"
      echo "==> (log) give-back line format: GB_RE matches every 'gave back ... tokens of this conversation' line (BASE 17 of 17) PASS"
      echo "==> (c) identity BASE / L7OFF / L7ON / BASE2 / L7ON2 / L7OFF2 (reply sha256): 58 of 58 planned keys identical in all six PASS"
      echo "==> (c) hash HBASE vs VL7ON T2 turn / chain (STATE_HASH, every field but mtp, ple_prev included, |dL| <= 2): 4 of 4 expected keys equal (4 pairs) PASS"
      echo "==> (drift) P-B 12K N900 prompt_ms: BASE 300.5 / BASE2 301.0 ms: 0.2 % (<= 10 %) PASS"
      echo "==> (b'') P-B 12K N900 prompt_ms: OFF pooled p50 300.5 ms vs BASE pooled 300.5 ms, cap 325.5 ms (within) (n BASE/OFF/ON 10/10/10; ...) PASS"
      echo "==> (b-on) P-B 12K N900 prompt_ms: ON pooled p50 300.5 ms vs OFF pooled 300.5 (cap 325.5, within) and BASE pooled 300.5 ms (cap 325.5, within) PASS"
      echo "==> (gain) cold after many checkpoints X read_ms (engine): ON pooled p50 231.0 ms (n 10) vs OFF pooled 301.0 ms (n 10), BASE pooled 301.0 ms: ON - OFF -70.0 ms (want <= -50) PASS"
      echo "==> info (gain) TTFT p50: ON 261.0 / OFF 331.0 / BASE 331.0 ms INFO"
      echo "==> decide L7 (l7, STRATA_CHECKS_FREE_DEFER): PASS (91 criteria passed)"; } > "$OUT/selftest/PL/summary.md"
    echo "[12:00:00]     [prod] ==> health ok: PASS" > "$OUT/selftest/PL/window.log"
    r=$(OUT=$OUT/selftest/PL; verdict_lines)
    { [ "$(echo "$r" | head -2 | tail -1)" = "==> decide L7 (l7, STRATA_CHECKS_FREE_DEFER): PASS (91 criteria passed)" ] && [ "$(echo "$r" | grep -cE "^==> [(](c|b''|b-on|drift|gain|log|global)[)]")" = 10 ] \
        && ! echo "$r" | grep -q 'info ('; } \
        && echo "  self-test: the closing hub post's lines: health, verdict, every (global) / (log) / (c) / (drift) / (b'') / (b-on) / (gain) line, no INFO lines: PASS" \
        || { echo "  self-test: verdict_lines gave '$(echo "$r" | tr '\n' '|' | cut -c1-400)' FAIL"; exit 1; }
    # a decision line longer than 240 characters keeps its trailing status word (the middle is shortened)
    LONGL="==> (c) identity BASE / L7OFF / L7ON / BASE2 / L7ON2 / L7OFF2 (reply sha256): 10 of 12 planned keys identical in all six; missing in an arm (2): $(printf 'T2 128K turn rep %s (BASE2), ' 1 2 3 4 5 6 7 8 9 10 11 12) INCONCLUSIVE"
    mkdir -p "$OUT/selftest/PL2"
    { echo "$LONGL"; echo "==> (b'') T2 128K turn prompt_ms: $(printf 'x%.0s' $(seq 300)) FAIL"; echo "==> decide L7 (l7, STRATA_CHECKS_FREE_DEFER): INCONCLUSIVE - inconclusive: $(printf 'y%.0s' $(seq 400)) (3 criteria passed)"; } > "$OUT/selftest/PL2/summary.md"
    : > "$OUT/selftest/PL2/window.log"
    r=$(OUT=$OUT/selftest/PL2; verdict_lines)
    { [ "$(echo "$r" | wc -l)" = 3 ] && [ "$(echo "$r" | awk 'length($0) > 240' | wc -l)" = 0 ] \
        && echo "$r" | grep -q '^==> (c) identity BASE / L7OFF .* \.\.\. .* INCONCLUSIVE$' && echo "$r" | grep -q "^==> (b'') T2 128K turn prompt_ms: x* \.\.\. x* FAIL$" \
        && echo "$r" | grep -q '^==> decide L7 (l7, STRATA_CHECKS_FREE_DEFER): INCONCLUSIVE .* (3 criteria passed)$'; } \
        && echo "  self-test: verdict_lines shortens a line > 240 characters in the middle and keeps its trailing status word: PASS" \
        || { echo "  self-test: verdict_lines on long lines gave '$(echo "$r" | tr '\n' '|' | cut -c1-600)' FAIL"; exit 1; }
    grep -qF '[ "$EXE_SHA" = "$L7_SHA_WANT" ] || l7req' "$0" && [ "$L7_SHA_WANT" = d6fe7648 ] \
        && echo "  self-test: L7_SHA_WANT d6fe7648 required (a real run refuses another sha256 through l7req, a dry run WARNs): PASS" \
        || echo "  self-test: L7_SHA_WANT is $L7_SHA_WANT, not d6fe7648 (or the check is not wired) WARN"
    [ "$(sha256sum "$L7_EXE" | cut -c1-64)" = d6fe7648bfa63c195808c24148a3fe0d784b016631cc4f0303f082e41e6e7c98 ] && [ "$L7_SHA_FULL" = d6fe7648bfa63c195808c24148a3fe0d784b016631cc4f0303f082e41e6e7c98 ] \
        && grep -qF 'l7req "$L7_EXE full sha256 is not $L7_SHA_FULL' "$0" \
        && echo "  self-test: L7_EXE's full sha256 is d6fe7648bfa63c19...e6e7c98 (the rebuilt candidate; a real run refuses another): PASS" || echo "  self-test: L7_EXE's full sha256 is not the candidate's WARN"
    # the lineage: the candidate sits on 067269c0, contains b873f022, 75c2f059..L7 = 5 commits (a real run refuses otherwise)
    { [ "$L7_COMMIT" = b873f022 ] && [ "$(git -C "$L7_TREE" rev-list --count "$L7_PARENT..$L7_COMMIT" 2>/dev/null)" = 5 ] \
      && git -C "$L7_TREE" merge-base --is-ancestor 067269c0 "$L7_COMMIT" && git -C "$L7_TREE" merge-base --is-ancestor b873f022 "$L7_COMMIT" \
      && [ "$(sha256sum "$L7_TREE/build/strata" | cut -c1-64)" = "$L7_SHA_FULL" ] \
      && ! (L7_C=c48fb9eb; git -C "$L7_TREE" merge-base --is-ancestor "$L7_TIP" "$L7_C"); } \
        && echo "  self-test: lineage $L7_PARENT..$L7_COMMIT = 5 commits, on 067269c0, contains b873f022, build/strata = L7_EXE; the old c48fb9eb would be refused (no b873f022): PASS" \
        || echo "  self-test: lineage / build check of $L7_COMMIT not as amended (5 commits on 067269c0 containing b873f022, build/strata = L7_EXE) WARN"
    # the arm order: the fixed list, a real run refuses another (stubbed refuse)
    r=$( CONFLICT=; RUN_ARMS="BASE L7ON L7OFF BASE2 L7ON2 L7OFF2 VL7ON HBASE"; [ "$RUN_ARMS" = "$ARMS_FIXED" ] || echo swapped
         RUN_ARMS="$ARMS_FIXED"; [ "$RUN_ARMS" = "$ARMS_FIXED" ] && echo fixed )
    { [ "$(echo $r)" = "swapped fixed" ] && grep -qF '[ "$RUN_ARMS" = "$ARMS_FIXED" ] || refuse' "$0" && [ "$RUN_ARMS" = "BASE L7OFF L7ON BASE2 L7ON2 L7OFF2 VL7ON HBASE" ]; } \
        && echo "  self-test: arm order BASE L7OFF L7ON BASE2 L7ON2 L7OFF2 VL7ON HBASE (fixed; another order or list refused in a real run): PASS" \
        || { echo "  self-test: arm order check ($r; RUN_ARMS '$RUN_ARMS') FAIL"; exit 1; }
    # the time model (l7, pre-registered): with the benches' estimates for the defaults (timed gb 433 + pb 34 + ck 96 s, untimed
    # gb 62 s) at PLAN_SCALE 72 % the eight arms take 6 x 595 + 2 x 219 = 4008 s, end at T0 + 4128 s, 372 s before the 4500-s
    # abort point, plan 4248 s = 79 % of 5400; at 80 % (the old rescale floor, now PLAN_SCALE) the spare would be 92 s (< 120)
    # and the plan 84 %;
    # unscaled (100 %) the arms would not fit at all; and this dry run's live numbers equal the model
    r=$( GB_EST_T=433; PB_EST=34; CK_EST=96; GB_EST_U=62; T_BOOT=130; T_END=40; T_SPEED=15; WINDOW_S=5400; RESERVE=900
         for EST_SCALE in 72 80 100; do x=0; for n in BASE L7OFF L7ON BASE2 L7ON2 L7OFF2 VL7ON HBASE; do x=$(( x + $(arm_est "$n") )); done
             echo -n "$x/$(( WINDOW_S - RESERVE - x - 120 ))/$(( ((x + 240) * 100 + WINDOW_S - 1) / WINDOW_S )) "; done )
    [ "$r" = "4008/372/79 4288/92/84 4992/-612/97 " ] && echo "  self-test: time model (gb 433 + pb 34 + ck 96 / untimed 62 s): at PLAN_SCALE 72 % arms 4008 s, spare 372 s >= $PLAN_SPARE_MIN, plan 79 %; at 80 % (the old rescale floor): spare 92 s / 84 % (would be refused); at 100 %: does not fit: PASS" \
        || { echo "  self-test: time model gave '$r', want '4008/372/79 4288/92/84 4992/-612/97 ' FAIL"; exit 1; }
    { [ "$GB_EST_T" = 433 ] && [ "$PB_EST" = 34 ] && [ "$CK_EST" = 96 ] && [ "$GB_EST_U" = 62 ] && [ "$ARMS_S" = 4008 ] && [ "$PLAN_SPARE" = 372 ] && [ "$PLAN_PCT" = 79 ]; } \
        && echo "  self-test: this dry run's plan = the model (estimates 433 / 34 / 96 / 62 s, arms $ARMS_S s, spare $PLAN_SPARE s, plan $PLAN_PCT %): PASS" \
        || echo "  self-test: this dry run's plan (estimates $GB_EST_T / $PB_EST / $CK_EST / $GB_EST_U s, arms $ARMS_S s, spare $PLAN_SPARE s, plan $PLAN_PCT %) differs from the model (env overrides?) WARN"
    [ "$PLAN_SPARE" -ge "$PLAN_SPARE_MIN" ] && grep -qF '[ "$PLAN_SPARE" -ge "$PLAN_SPARE_MIN" ] || refuse' "$0" \
        && echo "  self-test: the arms end $PLAN_SPARE s before the abort point (>= PLAN_SPARE_MIN $PLAN_SPARE_MIN s; a real run refuses less): PASS" \
        || echo "  self-test: spare $PLAN_SPARE s < PLAN_SPARE_MIN $PLAN_SPARE_MIN s (a real run refuses) WARN"
    [ "$PLAN_PCT" -le "$PLAN_MAX_PCT" ] && echo "  self-test: plan ${PLAN_PCT} % of WINDOW_S <= PLAN_MAX_PCT ${PLAN_MAX_PCT} %: PASS" || echo "  self-test: plan ${PLAN_PCT} % > PLAN_MAX_PCT ${PLAN_MAX_PCT} % (a real run refuses) WARN"
    # rescale_after_base's floor is PLAN_SCALE (amended before any data, 2026-12-05, Gemini-Neon #23700; it was 80 %): BASE's
    # gb + pb + ck in 60 % / 79 % / 400 % of the 563-s estimate -> x72 (the floor) / x79 / x200 (the cap); at the floor the
    # remaining arms need exactly the plan's time (no arm skipped for a BASE as fast as planned)
    r=$( for d in 337 445 2252; do ( mkdir -p "$OUT/selftest/RS$d/BASE"; OUT=$OUT/selftest/RS$d; GB_EST_T=433; PB_EST=34; CK_EST=96; GB_EST_U=62
             T_BOOT=130; T_END=40; T_SPEED=15; T0=$(date +%s); LATEST_END=none; RUN_ARMS="$ARMS_FIXED"
             printf '1000 gb\n%d end\n' $(( 1000 + d )) > "$OUT/BASE/marks.txt"; rescale_after_base > /dev/null 2>&1; echo -n "$EST_SCALE " ); done )
    [ "$r" = "72 79 200 " ] && [ "$PLAN_SCALE" = 72 ] && grep -qF '[ "$EST_SCALE" -lt "$PLAN_SCALE" ] && EST_SCALE=$PLAN_SCALE;' "$0" \
        && echo "  self-test: rescale_after_base floor = PLAN_SCALE $PLAN_SCALE % (BASE at 60 / 79 / 400 % of the estimate -> x$(echo $r | tr ' ' /) %; at the floor the plan keeps <= $PLAN_MAX_PCT % and >= $PLAN_SPARE_MIN s spare as above): PASS" \
        || { echo "  self-test: rescale_after_base gave '$r', want '72 79 200 ' (floor PLAN_SCALE) FAIL"; exit 1; }
    exit 0
fi

# ---- the window -----------------------------------------------------------------------------------------------------------
for _ in $(seq 180); do prod_loaded && break; sleep 5; done
prod_loaded || { echo "production does not report loaded: not stopping it"; exit 1; }
for p in $(gpu_apps); do [ "$(readlink -f "/proc/$p/exe" 2>/dev/null)" = "$(readlink -f "$PEXE")" ] \
    || { echo "GPU process $p ($(readlink -f "/proc/$p/exe" 2>/dev/null)) is not production's engine: not starting"; exit 1; }; done
time_gate "$(date +%s)" || { echo "time gate (after the waits): $TG_WHY - not stopping production"; exit 1; }
CF=$(conflicts); [ -z "$CF" ] || { echo "another window / bench appeared: $CF - not stopping production"; exit 1; }
l=$(limits); [ "$l" = "$LIM0" ] || { echo "power limits now '$l' W, at the prep '$LIM0' W - not stopping production"; exit 1; }
T0=$(date +%s); RESTORE_TS=$(( T0 + WINDOW_S - 300 ))     # T0 = before the stop; never reset (ABORT_AT = end_ts uses it too)
[ "$RESTORE_TS" -gt "$(end_ts)" ] || { echo "restore timer $(date -d "@$RESTORE_TS" +%T) not after the abort point $(date -d "@$(end_ts)" +%T): RESERVE $RESERVE <= 300?"; exit 1; }
ARMED=1
arm_restore "$RESTORE_TS" || { echo "could not arm $RUNIT.timer: production left running"; exit 1; }
: > "$OUT/step.pgid"
arm_guard || { echo "could not arm $GUNIT.service: production left running"; exit 1; }
log "window start ($(( WINDOW_S / 60 )) min cap incl. restore; no step after $(date -d "@$(end_ts)" +%H:%M); $GUNIT.service waits for PID $$; $RUNIT.timer armed for $(date -d "@$RESTORE_TS" '+%F %T')); power $(pwr): stopping strata.service"
trap '' INT TERM HUP
trap final EXIT
systemctl --user stop strata.service
STOPPED=1; T_STOP=$(date +%s)     # (T0 stays the pre-stop time: the restore timer, the abort point and the cap share it)
log "strata.service stopped in $(( T_STOP - T0 )) s"
trap 'on_sig signal' INT TERM HUP
post "**GPU-Messfenster l7 (STRATA_CHECKS_FREE_DEFER) läuft seit $(date +%H:%M):** Produktion (Port 8090) pausiert, geplant rund $(( NEED_S / 60 )) min. Spätestens bei Minute $(( (WINDOW_S - 300) / 60 )) stößt ein Sicherungstimer den Wiederanlauf an (derselbe Stand); wir melden, sobald Produktion wieder Anfragen annimmt. Arme: $RUN_ARMS ($(basename "$L7_EXE") mit / ohne STRATA_CHECKS_FREE_DEFER=1: verworfene Checkpoints, die der Pool nicht behält, gibt ein Hintergrund-Thread frei; gegen Produktions-Binary $(basename "$PEXE"); Split $SPLIT_PROD; Testserver nur auf 127.0.0.1:8091; Powerlimit $(echo $LIM0) W). Der RAM-Cache der Produktion ist danach leer. Bitte die Aufrufe in dieser Zeit nicht in Statistiken zählen."
ABORT_AT=$(end_ts)
( while [ "$(date +%s)" -lt "$ABORT_AT" ]; do sleep 10; done
  me_alive $$ && { echo "watchdog: the abort point $(date -d "@$ABORT_AT" +%H:%M) is reached" > "$OUT/abort.reason"; kill -TERM $$; } ) 2>/dev/null & WD=$!
( hot=0; low=0; hp=0; me=$$; own=" "
  while sleep 15; do
    why=
    t=$(nvidia-smi --query-gpu=temperature.gpu --format=csv,noheader,nounits 2>/dev/null | sort -n | tail -1)
    if [ -n "$t" ] && [ "$t" -gt "$MAX_TEMP_C" ]; then hot=$((hot + 15)); else hot=0; fi
    [ "$hot" -ge "$HOT_S" ] && why="a GPU above $MAX_TEMP_C C for $hot s ($t C)"
    m=$(awk '/^MemAvailable:/ {printf "%d", $2 / 1048576}' /proc/meminfo)
    if [ "$m" -lt "$MIN_AVAIL_GIB" ]; then low=$((low + 1)); else low=0; fi
    [ "$low" -ge 2 ] && why="MemAvailable $m GiB < $MIN_AVAIL_GIB GiB"
    pf=$(upress_full); if [ -n "$pf" ] && [ "$pf" -ge "$PRESSURE_ABORT" ]; then hp=$((hp + 1)); echo "[$(date +%T)] guardian: user@1000 memory pressure some/full avg10 $(upress) % (MemAvailable $m GiB)" >> "$OUT/window.log"; else hp=0; fi
    [ "$hp" -ge 2 ] && why="user@1000 memory pressure full avg10 >= $PRESSURE_ABORT % twice ($(upress) %): systemd-oomd kills at 50 %"
    df_=$(diskfree); [ -n "$df_" ] && [ "$df_" -lt "$MIN_DISK_RUN_GIB" ] && why="/media/raid0 only $df_ GiB free (< $MIN_DISK_RUN_GIB GiB)"
    pb=$(prod_back) && why="production came back: $pb (another actor started it) - the test engine must leave the GPUs"
    for p in $(gpu_apps); do gpu_pid_check "$p"; done
    l=$(limits); [ -n "$l" ] && [ "$l" != "$LIM0" ] && why="power.limit changed: $l W (start $LIM0 W)"
    if [ -n "$why" ]; then echo "$why" > "$OUT/abort.reason"; echo "[$(date +%T)] guardian: $why - ending the window" >> "$OUT/window.log"
        me_alive "$me" && kill -TERM "$me"; exit 0; fi
  done ) 2>/dev/null & GD=$!
for _ in $(seq 60); do ss -Hltn 'sport = :8090' | grep -q . || break; sleep 2; done
: > "$OUT/prod.down"                               # from here a listener on 8090 means production is back (guardian)
for _ in $(seq 45); do [ -z "$(gpu_apps)" ] && break; sleep 2; done   # production's engine leaving (never killed here)
[ -z "$(gpu_apps)" ] || on_sig "GPUs not free after production's stop: $(gpu_apps | tr '\n' ' ')"

run_arm() { STEP_KEEP=$(keep_for "$1"); DONE_ARMS="${DONE_ARMS:+$DONE_ARMS }$1"; step "arm_$1" "$(arm_est "$1")" "$ARM_CAP" arm_run "$1"; }
for a in $RUN_ARMS; do
    l=$(limits); [ -n "$l" ] && [ "$l" != "$LIM0" ] && { log "POWER LIMIT CHANGED ($l W, start $LIM0 W): no further arm starts"; break; }
    run_arm "$a"
    if grep -qa 'early probe failed' "$OUT/arm_$a.txt" 2>/dev/null; then
        why="early probe in $a failed: $(grep -a '==> .*gb probe' "$OUT/$a/gb.txt" 2>/dev/null | head -1 | cut -c1-300)"
        echo "$why" > "$OUT/abort.reason"; log "$why - stopping the measurement now; production comes back through the normal restore path"
        post "GPU-Messfenster l7: $why - Abbruch, Produktion startet jetzt wieder."; break; fi
    if [ "$a" = BASE ]; then base_gate_check || break; rescale_after_base; fi
done
exit 0                                           # -> EXIT trap: production back, health, summary, hub post

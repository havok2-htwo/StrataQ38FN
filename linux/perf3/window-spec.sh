#!/usr/bin/env bash
# GPU measurement window "spec" (README-spec.md, 2026-12-05): the owner saw "a dip at 4 but a jump up at 5-6" draft tokens.
# DIAGNOSTIC, no build, config-only arms, no deploy decision: decode on REALISTIC text at --spec 3 / 4 / 5 / 6 / 7.
#   arms    S4 S3 S5 S6 S7 S4b (fixed order), each a FRESH test server = production.json's exe + config UNCHANGED (whatever
#           production.json points to at the run: the l6 config or, after deploy-l7, the l7 one) except the VALUE after
#           '--spec' (S3 3, S4 4, S5 5, S6 6, S7 7, S4b 4 = production again: the drift control; --spec-min-p kept), port
#           8091, its own engine log and a fresh tier dir /media/raid0/strata-kvspill-bench/spec (STRATA_CONV_TIER_DIR)
#   --spec  generate.cpp:1482: the MTP verify window T (the current token + up to N-1 drafts); the suffix drafter makes the
#           solo windows up to min(N+2, 8) (generate.cpp:4798); the lanes' MTP windows are capped at N (lane graphs 'up to
#           N rows'); plain batch windows (non-lane slots, > 4 users) do not use it (README-spec.md 'What --spec does')
#   bench   spec_bench.py: one prompt set built ONCE in the prep (prompts.json = the prompt manifest, sha256 checked by every
#           arm): agent system prompt + a dossier of Strata docs + C++ source (git 75c2f059); 10K and 32K contexts (1, 2, 4
#           users) + the long pair cell ~100K (1 user, prose + code); one context per (size, user), distinct prefixes; WARM
#           BY CONSTRUCTION: every context's last-message checkpoint sits at >= 8400 (> 8192, STRATA_MSG_CKPT_TAIL), so a
#           timed request reads only its question (checked with production's tokenizer in the prep and at run time); tasks
#           German prose / code / agentic tool JSON (JSON in text); max_tokens 256 (finish 'length' required), temperature 0,
#           thinking off; 3 reps; every context primed (warm + park) before the timed runs
#   metric  per stream: 1 user the request's own engine line; N users the lanes lines in which N different lane slots
#           generated (MIXED lines - a KEEP single-stream tail, window counts apart, Codex #23726 a - enter with their
#           estimated all-N part: tokens x W_min / W_i over ms x W_min / W_max, the run labelled 'estimated', round 3); each
#           slot's own tokens / the overlap ms; tokens / ms / offered per window from the counters
#   gates   FULL boot gate (spec_summary.py gate): '--spec N --spec-min-p P', lane graphs 'up to N rows', MMQ 48 of 48 (else
#           not measured); 100 % resident + hit path 24576, no loan on 4 cards, no borrow, prefill chunk unchanged, >= 1100
#           MiB free per card, no 'keeping it in VRAM', lanes 4 of 4 FINAL (after the capture's drops, Codex #23720), one
#           start (else measured, never a candidate; an S4 reference without it -> every readout INCONCLUSIVE); END-OF-ARM
#           gate over the whole arm log (spec_summary.py endgate, Codex #23726 b: one start, no late WARNING / LOW, lane
#           drop / wait / error, loan / borrow / chunk change; same consequences); decide_summary gate logged; a failed or
#           skipped test arm touches no other arm's readout (Codex #23726 c)
#   readout pre-registered in README-spec.md (round 3: 1 user primary per text type + TTFT, 2 / 4 users a guard - a decidable
#           regression > 3 % -> NOT, undecidable -> 'CANDIDATE (1 user); multi-user unproven'; ~100K pair INFO; rep-keyed
#           pairing; CANDIDATE / NOT A CANDIDATE / INCONCLUSIVE per test arm; identity over all planned requests; drift S4 vs
#           S4b); spec_summary.py summary -> summary.md
#   names   unit strata-window-spec, results linux/results/spec-window-<ts>, tier /media/raid0/strata-kvspill-bench/spec,
#           spec-restore.timer / spec-guard.service, neutral symlink /run/user/1000/strata-spec/spec-go.sh
#   time    WINDOW_S 5100 (85 min incl. the restore; a real run refuses more than 5400), RESERVE 900 (abort point 70 min,
#           restore timer 80 min), plan <= PLAN_MAX_PCT 80 %, spare >= 120 s; after S4 the later arms' estimates are
#           rescaled from S4's real bench time (floor = spec_bench --estimate-floor: production's median rates / the plan's);
#           S4b's time is kept free while S3 / S5 / S6 / S7 start (the drift control runs)
# The machinery is window-w200k.sh's (window-l6i.sh's): production is stopped only after it reports loaded and every GPU
# process is its engine; it is started again on EVERY exit path (EXIT trap, the transient spec-guard.service on a SIGKILL of
# this script, spec-restore.timer at T0 + WINDOW_S - 300 s), then checked healthy (8090/health ok + loaded, production.json
# unchanged, its engine running with split 12,25,37, unit env / drop-ins unchanged = the tier fingerprint).  Guardian every
# 15 s (temperature, MemAvailable, user@1000 memory pressure, disk, production back, a GPU process outside
# strata-bench.scope, a power.limit change); watchdog at the abort point; NIGHT_CUT 23:00 always.  Nothing is sent to 8090
# while production is stopped except the restore's health polls; the bench refuses any URL but 127.0.0.1:8091.
# production.json, strata.service and its drop-ins are only read.  No bare 'wait' and no '>(tee)'.  Cost for users: the
# production stop drops the ~124 GiB RAM conversation cache.
# Process-name hazard (window-start-proc-check): launched through a NEUTRAL SYMLINK; a real run refuses when its own command
# line carries a window-<x>.sh / deploy-<x>.sh name (WINDOW_NAME_OK=1 overrides; a dry run reports).
#   dry run:  EARLIEST_START=09:00 LATEST_END=22:30 /run/user/1000/strata-spec/spec-go.sh --dry-run
#   real run: systemctl --user reset-failed strata-window-spec 2>/dev/null
#             systemd-run --user --unit=strata-window-spec --collect -p KillMode=mixed -p TimeoutStopSec=1200 \
#                 -p Environment=PATH=/usr/local/cuda-13.0/bin:/usr/local/bin:/usr/bin:/bin \
#                 --setenv=EARLIEST_START=09:00 --setenv=LATEST_END=22:30 /run/user/1000/strata-spec/spec-go.sh
#             (only after strata-window-l7 and strata-deploy-l7 are inactive and production is loaded)
#   (needs the user's GPU-window approval; coordinate with the docs/bench session first)
#   env: PROD_CFG_OK, PROD_EXE_OK, PROD_ANY, DRY_DIR, WINDOW_S, RESERVE, ARM_CAP, POWER_WANT, EARLIEST_START, LATEST_END,
#        PLAN_MAX_PCT, PLAN_SPARE_MIN, CONFLICT_WAIT_S, SP_SIZES, SP_USERS, SP_TASKS, SP_SKIP, SP_LONG, SP_LONG_TASKS, SP_REPS,
#        SP_MAX_TOKENS, SP_PAUSE, SP_HOLD, PRESSURE_ABORT, MIN_DISK_RUN_GIB, MIN_AVAIL_GIB, MAX_TEMP_C, HOT_S, MIN_DISK_GIB, SRV,
#        T_BOOT, T_END, WINDOW_NAME_OK, WINDOW_ATTACHED_OK
#   results: linux/results/spec-window-<timestamp>/ (window.log, summary.md, prompts.json, <ARM>/{config.json,arm.json,
#            gate.json,gate_spec.json,power.csv,power-load.csv,marks.txt,spec.json,spec.txt,engine.log,server.out,rss.txt,...})
set -u
export LC_NUMERIC=C   # awk printf %.3f gave "0,900" under the German locale (q4-lmc start failed 2026-12-05 02:10)
R=/media/raid0/StrataQ38FN; L=$R/linux; C=$L/configs; P3=$L/perf3
URL=http://127.0.0.1:8090; TPORT=8091; PY=$R/Strata/.venv/bin/python
DS=/media/raid0/StrataQ38FN/linux/perf3/decide_summary.py        # (the boot gate)
SB=/media/raid0/StrataQ38FN/linux/perf3/spec_bench.py            # the workload (imports w200k_bench / l6s_giveback_bench / perf3_bench)
SUM=/media/raid0/StrataQ38FN/linux/perf3/spec_summary.py         # the spec boot gate + the summary / readout
# production at the run: the l6 config (since 2026-12-05 13:32) or, after the l7 window + deploy-l7, the l7 one
PROD_CFG_OK=${PROD_CFG_OK:-"$C/T16-212q-v31-prod262r-vision-cpu-l6.json $C/T16-212q-v31-prod262r-vision-cpu-l7.json"}
PROD_EXE_OK=${PROD_EXE_OK:-"strata-212q50-l6-75c2f059:c80bb794 strata-212q50-l7-b873f022:d6fe7648"}   # exe basename:sha256 prefix
PROD_ANY=${PROD_ANY:-0}                                            # 1: accept any production.json / exe (still recorded)
SRV=${SRV:-$R/Strata-143-win}; SRV_COMMIT=07322ee1                 # pinned copy of production's server 07322ee1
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
ARMS_FIXED="S4 S3 S5 S6 S7 S4b"                                # fixed order (README-spec.md); S4 / S4b = production's --spec 4
spec_of() { case $1 in S3) echo 3 ;; S4|S4b) echo 4 ;; S5) echo 5 ;; S6) echo 6 ;; S7) echo 7 ;; *) return 1 ;; esac; }
WINDOW_S=${WINDOW_S:-5100}; RESERVE=${RESERVE:-900}           # outage cap incl. the restore (85 min); no step after WINDOW_S - RESERVE
WINDOW_S_MAX=5400                                             # fixed: the outage cap for this window (a real run refuses more)
ARM_CAP=${ARM_CAP:-900}                                       # each arm's hard cap (s); expected time: arm_est
SRV_START_S=${SRV_START_S:-480}                               # a test server that has not loaded by then failed
MEMMAX=${MEMMAX:-224G}                                        # strata-bench.scope, as production's unit
POWER_WANT=${POWER_WANT:-380}                                 # every GPU's power.limit at the start (W), or "any"
EARLIEST_START=${EARLIEST_START:-04:00}; LATEST_END=${LATEST_END:-10:00}   # start >= EARLIEST_START, start + WINDOW_S <= LATEST_END
NIGHT_CUT=23:00                                               # fixed (no env): the night power limit; start + WINDOW_S <= it, no step after it - RESERVE
PLAN_MAX_PCT=${PLAN_MAX_PCT:-80}                             # (time model = the bench's estimate + the arm overheads below)
PLAN_SPARE_MIN=${PLAN_SPARE_MIN:-120}                        # the planned arm must end >= this long before the abort point (a real run refuses less)
CONFLICT_WAIT_S=${CONFLICT_WAIT_S:-1800}                      # real run: wait this long for another window to end
MIN_AVAIL_GIB=${MIN_AVAIL_GIB:-24}; MAX_TEMP_C=${MAX_TEMP_C:-85}; HOT_S=${HOT_S:-120}   # guardian
PRESSURE_ABORT=${PRESSURE_ABORT:-40}   # guardian: user@1000 memory.pressure full avg10 >= this on two checks in a row ends the window (oomd kills at 50 %)
UPRESS=/sys/fs/cgroup/user.slice/user-$(id -u).slice/user@$(id -u).service/memory.pressure
MIN_DISK_GIB=${MIN_DISK_GIB:-550}                             # free on the tier's file system at the start (the arm inherits STRATA_CONV_TIER_CAP_GB=500)
MIN_DISK_RUN_GIB=${MIN_DISK_RUN_GIB:-100}                     # guardian: less free on /media/raid0 during the window ends it
SPLIT_MIN_FREE_MIB=${SPLIT_MIN_FREE_MIB:-1100}                # full boot gate: free VRAM floor per card (spec_summary gate; decide gate logged)
KILL_GRACE=${KILL_GRACE:-150}
SP_SIZES=${SP_SIZES:-10240,32768}; SP_USERS=${SP_USERS:-1,2,4}; SP_TASKS=${SP_TASKS:-prose,code,tool}; SP_SKIP=${SP_SKIP:-none}
SP_LONG=${SP_LONG:-102400}; SP_LONG_TASKS=${SP_LONG_TASKS:-prose,code}   # the long pair cell (1 user; Codex #23710 / #23711)
SP_REPS=${SP_REPS:-3}; SP_MAX_TOKENS=${SP_MAX_TOKENS:-256}; SP_PAUSE=${SP_PAUSE:-0.6}; SP_HOLD=${SP_HOLD:-0.8}
SP_ARGS="--sizes $SP_SIZES --users $SP_USERS --tasks $SP_TASKS --skip-cells $SP_SKIP --long $SP_LONG --long-tasks $SP_LONG_TASKS --reps $SP_REPS --max-tokens $SP_MAX_TOKENS --pause $SP_PAUSE --hold $SP_HOLD"
SMIQ=index,power.limit,power.draw,temperature.gpu,clocks.sm,memory.used,memory.free,utilization.gpu,clocks_event_reasons.active
STAMP=$(date +%Y%m%d-%H%M%S); TAG=spec$(date +%m%d%H%M)
DRY_DIR=${DRY_DIR:-$L/results/spec-dryrun}                      # (a dry run's temp dir lives here, removed on exit)
if [ "$DRY" = 1 ]; then mkdir -p "$DRY_DIR"; OUT=$(mktemp -d "$DRY_DIR/dry.XXXXXX"); else OUT=$L/results/spec-window-$STAMP; fi
TIER=/media/raid0/strata-kvspill-bench/spec                    # (other windows' tier dirs: never shared)
RUNIT=spec-restore; GUNIT=spec-guard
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
# production's engine runs the same $R/Strata/... binary, and one started by another actor must count as foreign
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
        --timer-property=AccuracySec=1s /bin/sh -c 'systemctl --user stop strata-bench.scope; rm -rf -- /media/raid0/strata-kvspill-bench/spec; systemctl --user start strata.service' \
        && systemctl --user is-active -q "$RUNIT.timer"; }
disarm_guard() { systemctl --user stop "$GUNIT.service" 2>/dev/null; systemctl --user reset-failed "$GUNIT.service" 2>/dev/null; }
arm_guard() {   # restores production within seconds when this script dies without its EXIT trap (SIGKILL, OOM kill)
    disarm_guard
    systemd-run --user --quiet --collect --unit="$GUNIT" /bin/sh -c 'tail --pid="$1" -f /dev/null
        g=$(cat "$2" 2>/dev/null); [ -n "$g" ] && [ "$(ps -o comm= -p "$g" 2>/dev/null)" = timeout ] && /bin/kill -s KILL -- "-$g"
        systemctl --user stop strata-bench.scope; rm -rf -- /media/raid0/strata-kvspill-bench/spec; systemctl --user start strata.service' sh "$$" "$OUT/step.pgid" || return 1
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
# verdict_lines: the lines of the closing hub post - production's health, the summary's gate / readout / identity / drift /
# (global) lines, the window's SKIP / TIMEOUT / guardian / gate lines
verdict_lines() { { grep -E '\[prod\] ==>' "$OUT/window.log"
                    grep -E '^==> (\(global\)|gate |end gate |runs |readout |identity |drift |long )' "$OUT/summary.md"
                    grep -E 'step [^ ]+: (SKIP|TIMEOUT)|did not load|POWER LIMIT|guardian:|MMQ in place:.*FAIL|spec gate.*FAIL|full boot gate missed|rescale:|OVER THE CAP' "$OUT/window.log"; } 2>/dev/null |
                  sed 's/^\[[0-9:]*\] *//' | awk '!seen[$0]++' | vshort | head -60; }
# vshort: a line longer than 240 characters keeps its first 180 and its last 55 with ' ... ' between
vshort() { awk '{ if (length($0) > 240) $0 = substr($0, 1, 180) " ... " substr($0, length($0) - 54); print }'; }
final() {
    if [ "$STOPPED" != 1 ]; then
        if [ "$ARMED" = 1 ]; then disarm_restore; disarm_guard; echo "$RUNIT.timer / $GUNIT.service disarmed (production was not stopped)"; fi
        [ "$DRY" = 1 ] && rm -rf -- "$OUT"
        return 0; fi
    back
    summarize
    local v; v=$(verdict_lines)
    post "**GPU-Messfenster spec (Diagnose --spec 3/4/5/6/7, keine Deploy-Entscheidung) beendet ($(date +%H:%M)), Produktion: $(systemctl --user is-active strata.service), Health: $PROD_HEALTH.** Ergebnisse: $OUT/summary.md
\`\`\`
${v:-keine Zeilen - siehe $OUT/window.log}
\`\`\`"; }
on_sig() { log "window aborted: ${1:-signal}$([ -s "$OUT/abort.reason" ] && echo " ($(cat "$OUT/abort.reason"))")"; exit 130; }
left() { echo $(( $(end_ts) - $(date +%s) )); }
# step <name> <expected s> <cap s> <cmd...> (as window-l6i.sh): skipped when the expected time no longer fits
step() { local name=$1 est=$2 limit=$3; shift 3; local l rc lim; l=$(( $(left) - STEP_KEEP ))
    if [ "$l" -lt "$est" ]; then log "step $name: SKIP (needs ~${est} s, ${l} s left in the window)"; echo skip > "$OUT/rc_$name"; return 1; fi
    [ "$limit" -gt "$l" ] && limit=$l
    lim=$(limits)
    log "step $name: start (expected ~${est} s, cap ${limit} s); VRAM (index, used, free): $(vram); power: $(pwr)"
    [ -z "$lim" ] || [ "$lim" = "$LIM0" ] || log "step $name: POWER LIMIT CHANGED: now $lim W, at the window start $LIM0 W WARN"
    ARM_DEADLINE=$(( $(date +%s) + limit - 20 )) timeout -s INT -k 120 "$limit" bash -c '"$@"' "$name" "$@" > "$OUT/$name.txt" 2>&1 < /dev/null &
    STEP_PID=$!; echo "$STEP_PID" > "$OUT/step.pgid"; wait "$STEP_PID"; rc=$?; STEP_PID=; : > "$OUT/step.pgid"
    echo $rc > "$OUT/rc_$name"
    [ $rc -eq 124 ] && log "step $name: TIMEOUT after ${limit} s FAIL"
    grep -aE '^==>' "$OUT/$name.txt" | cut -c1-700 | sed "s/^/    [$name] /" >> "$OUT/window.log"
    grep -aE '^==>' "$OUT/$name.txt" | cut -c1-700 | sed "s/^/    [$name] /"
    log "step $name: exit $rc"
    bench_down "$name"
    case $name in arm_*) rm -rf -- "${TIER:?}" ;; esac
    return $rc; }

# ---- the plan of the arm (main shell and step shell) ---------------------------------------------------------------------
# arm overheads (s; measured 2026-12-05 in the l6 / l6s / l6i windows: server start to loaded 81-128 s, the end of the bench to
# the restore 22-32 s): boot 130, end 40
T_BOOT=${T_BOOT:-130}; T_END=${T_END:-40}
EST_SCALE=100                                  # % applied to the bench estimate: 100 in the plan (spec_bench's plan rates = the 10th
                                               # percentiles of production's own log); after S4 rescale_after_s4 re-derives it from
                                               # S4's real bench time, floor SP_FLOOR (spec_bench --estimate-floor: the same run at
                                               # production's MEDIAN rates / at the plan rates), cap 200
arm_est() { echo $(( T_BOOT + T_END + 5 + SP_EST * EST_SCALE / 100 )); }

# ---- what the arm runs (exported: step runs it under timeout through bash -c) ------------------------------------------
tup() { curl -s -m 3 "http://127.0.0.1:$TPORT/health" | grep -q '"loaded": *true'; }
bench_cg() { local cg; cg=$(systemctl --user show -p ControlGroup --value strata-bench.scope 2>/dev/null); [ -n "$cg" ] && echo "/sys/fs/cgroup$cg"; }
rss_peak() { local cg; cg=$(bench_cg)
    if [ -n "$cg" ] && [ -r "$cg/memory.peak" ]; then
        echo "$(awk '{printf "%.2f", $1 / 1073741824}' "$cg/memory.peak") / $(awk '{printf "%.2f", $1 / 1073741824}' "$cg/memory.current")"
    else echo "?"; fi; }
# (no bench_reclaim here: the l6x windows reclaimed the scope's file LRU after the load so that A/B arms start alike; this
# one-arm window measures absolute values with the page cache as production has it - page_cache only reports it)
page_cache() { local cg; cg=$(bench_cg) || { echo "?"; return 0; }
    awk '/^(active|inactive)_file /{s+=$2} END{printf "%.1f GiB", s / 1073741824}' "$cg/memory.stat" 2>/dev/null; }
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
    rm -rf -- "${TIER:?}"; mkdir -p "$TIER"; : > "$d/engine.log"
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
    echo "==> $a: page cache charged to the test server after load: $(page_cache) (NOT reclaimed: host RAM as production); host MemAvailable $(awk '/^MemAvailable:/ {printf "%.1f", $2 / 1048576}' /proc/meminfo) GiB, Cached $(awk '/^Cached:/ {printf "%.1f", $2 / 1048576}' /proc/meminfo) GiB INFO"; }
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
    echo "==> $a: temperatures at the start (C) $(nvidia-smi --query-gpu=index,temperature.gpu,clocks.sm --format=csv,noheader,nounits 2>/dev/null | awk -F', *' '{printf "G%s %s C %s MHz; ", $1, $2, $3}') INFO"
    echo "==> $a: VRAM after load (index, used, free MiB): $(vram) INFO"
    # lesson 2026-12-05 (a build without STRATA_ORCA_Q4KS_MMQ reads 15 of 48 layers in place): not 48 of 48 -> not measured
    if ! m=$(mmq_check "$d/engine.log"); then
        echo "==> $a: MMQ in place: $m (want 48 of 48 layers): the arm is not measured FAIL"
        mark "$a" end; sleep 2; systemctl --user stop strata-bench.scope; return 4; fi
    echo "==> $a: MMQ in place at boot: $m PASS"
    # the FULL boot gate (spec_summary.py gate, Gemini #23712): HARD (exit 4) -> not measured; exit 3 (resident / loan / borrow /
    # prefill chunk / VRAM floor / drafter in VRAM / lanes / restart) -> measured, never a candidate (an S4 reference: every
    # readout INCONCLUSIVE); the line goes to the window log either way
    "$PY" -I -B "$SUM" gate --log "$d/engine.log" --spec "$(cat "$d/spec")" --min-p "$MINP" --min-free "$SPLIT_MIN_FREE_MIB" \
        --prefill "$PREFILL" --arm "$a" --out "$d/gate_spec.json"; x=$?
    case $x in 0) ;; 3) echo "==> $a: full boot gate missed: measured, never a candidate$(case $a in S4|S4b) echo " (a reference: every readout INCONCLUSIVE)" ;; esac) WARN" ;;
        *) echo "==> $a: spec gate FAIL (exit $x): the arm is not measured"; mark "$a" end; sleep 2; systemctl --user stop strata-bench.scope; return 4 ;; esac
    tup || { echo "==> $a: the test server is gone before the bench FAIL"; mark "$a" end; systemctl --user stop strata-bench.scope; return 1; }
    mark "$a" spec
    cap=$(( ARM_DEADLINE - $(date +%s) - T_END )); [ "$cap" -lt 60 ] && cap=60
    timeout -s INT -k 30 "$cap" "$PY" -I -B "$SB" run --url "http://127.0.0.1:$TPORT" --prompts "$OUT/prompts.json" --label "$a" \
        --engine-log "$d/engine.log" --out "$d/spec.json" --deadline "$(( $(date +%s) + cap - 10 ))" \
        --exe "$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["exe"])' "$d/config.json")" --cgroup "$(bench_cg)" \
        $SP_ARGS > "$d/spec.txt" 2>&1 \
        || { x=$?; rc=1; echo "==> $a spec: exit $x$([ $x = 124 ] && echo " (timeout ${cap} s; partial results kept)") (see $d/spec.txt) FAIL"; }
    grep -a '^==>' "$d/spec.txt" | sed "s/^==> /==> $a /"
    mark "$a" end; kill "$SP" 2>/dev/null
    x=$(awk -F, '$2 != "boot" && $2 != "end" && NF >= 10 {print $4}' "$d/power.csv" 2>/dev/null | sort -u | tr '\n' ' ')
    [ "$(echo $x | wc -w)" -gt 1 ] && echo "==> $a: POWER LIMIT CHANGED during the arm: limits $x W WARN"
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
    # the END-OF-ARM gate over the whole arm log (Codex #23726 b; the summary re-runs it and the readout uses it)
    "$PY" -I -B "$SUM" endgate --log "$d/engine.log" --arm "$a" --out "$d/gate_end.json" \
        || echo "==> $a: end-of-arm gate FAIL: never a candidate$(case $a in S4|S4b) echo " (a reference: every readout INCONCLUSIVE)" ;; esac) WARN"
    local e=$d/engine.log
    echo "==> $a: engine lines: engine started $(grep -ac 'engine started:' "$e"), lanes ran $(grep -ac 'STRATA_SPEC_LANES: lanes ran' "$e"), suffix drafts $(grep -ac 'suffix drafts:' "$e"), restored $(grep -ac 'conversation cache: restored' "$e"), parked $(grep -ac 'conversation cache: parked' "$e"), takes $(grep -ac ' takes .*copied in' "$e"), windows captured after boot $(grep -ac 'captured the' "$e") lines in all; slot restore failed $(grep -acE 'restoring slot [0-9]+ failed' "$e"); CUDA error $(grep -aci 'cuda error' "$e") INFO"
    echo "==> $a: memory peak / now $(cat "$d/rss.txt") GiB (strata-bench.scope), engine log $e INFO"
    return $rc; }
export -f tup bench_cg rss_peak page_cache smi_rows mark mmq_check gate_fix srv_up arm_run vram
export PY DS SB SUM L OUT TIER TPORT TAG MEMMAX PROD_LIMITS SPLIT_MIN_FREE_MIB SMIQ SRV_START_S SP_ARGS T_END MINP PREFILL

# ---- after the window (no GPU, production serving again) -----------------------------------------------------------------
summarize() {
    "$PY" -I -B "$SUM" summary --dir "$OUT" --arms "$RUN_ARMS" > "$OUT/summary.md" 2>&1 || log "spec_summary failed (see $OUT/summary.md)"
    cat "$OUT/summary.md" >> "$OUT/window.log"
    grep -E '^==> ' "$OUT/summary.md" | sed 's/^/    /' | tee -a "$OUT/window.log"
    log "summary: $OUT/summary.md"; }

# rescale_after_s4: S4's real bench time (mark spec -> end) against the estimate -> EST_SCALE for the later arms' step
# estimates (skip decisions; floor SP_FLOOR, cap 200)
rescale_after_s4() { local g e d need=0 x rem
    g=$(awk '$2 == "spec" {print $1}' "$OUT/S4/marks.txt" 2>/dev/null | tail -1); e=$(awk '$2 == "end" {print $1}' "$OUT/S4/marks.txt" 2>/dev/null | tail -1)
    { [ -n "$g" ] && [ -n "$e" ] && [ "$SP_EST" -gt 0 ]; } || { log "rescale: no spec / end mark in S4 - estimates unchanged"; return 0; }
    d=$(( e - g )); EST_SCALE=$(( d * 100 / SP_EST )); [ "$EST_SCALE" -lt "$SP_FLOOR" ] && EST_SCALE=$SP_FLOOR; [ "$EST_SCALE" -gt 200 ] && EST_SCALE=200
    rem=$(echo " $RUN_ARMS " | sed 's/.* S4 //; s/^ *//; s/ *$//')
    for x in $rem; do need=$(( need + $(arm_est "$x") )); done
    log "rescale: S4's bench took $d s (estimate $SP_EST s): estimates now x$EST_SCALE % (floor $SP_FLOOR %); the arms after S4 ($rem) need ~$(( need / 60 )) min, $(( $(left) / 60 )) min left before the abort point$([ "$need" -gt "$(left)" ] && echo " WARN: the last test arm(s) will be skipped (S4b's time is kept)")"; }

# ---- prep (no GPU; production keeps serving) ------------------------------------------------------------------------------
CONFLICT=
refuse() { if [ "$DRY" = 1 ]; then CONFLICT="${CONFLICT}$1; "; else echo "$1"; exit 1; fi; }   # a dry run only reports
PRODSRC=$(readlink -f "$C/production.json")
cfg_exe() { python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['exe'])" "$1"; }
for f in "$DS" "$SB" "$SUM" "$L/perf3/w200k_bench.py" "$L/perf3/perf3_bench.py" "$L/perf3/l6s_giveback_bench.py" "$PRODSRC" "$SRV/serve/server.py"; do
    [ -e "$f" ] || { echo "missing $f"; exit 1; }; done
PROD_NOTE=
case " $PROD_CFG_OK " in *" $PRODSRC "*) PROD_NOTE="production.json -> $(basename "$PRODSRC") (allowed)" ;;
    *) [ "$PROD_ANY" = 1 ] && PROD_NOTE="production.json -> $(basename "$PRODSRC") (PROD_ANY=1) WARN" \
           || { echo "production.json -> $PRODSRC, not one of: $PROD_CFG_OK (PROD_ANY=1 to measure it anyway)"; exit 1; } ;; esac
PEXE=$(cfg_exe "$PRODSRC")
[ -x "$PEXE" ] || { echo "production's exe $PEXE missing"; exit 1; }
PEXE_SHA=$(sha256sum "$PEXE" | cut -c1-8)
case " $PROD_EXE_OK " in *" $(basename "$PEXE"):$PEXE_SHA "*) PROD_NOTE="$PROD_NOTE, exe $(basename "$PEXE") sha256 $PEXE_SHA (allowed)" ;;
    *) [ "$PROD_ANY" = 1 ] && PROD_NOTE="$PROD_NOTE, exe $(basename "$PEXE") sha256 $PEXE_SHA (PROD_ANY=1) WARN" \
           || { echo "production's exe $(basename "$PEXE") sha256 $PEXE_SHA is not one of: $PROD_EXE_OK (PROD_ANY=1 to measure it anyway)"; exit 1; } ;; esac
MODEL=$(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['model_name'])" "$PRODSRC")
# production's --spec must be 4 (S4 / S4b = production; the arms change only that value), --spec-min-p is kept (MINP)
read -r MAXCTX MINP PREFILL < <(python3 - "$PRODSRC" "$SPLIT_PROD" "$SP_LONG" "$SP_SIZES" <<'PYEOF'
import json, sys
c = json.load(open(sys.argv[1]))
a = c["args"]
bad = []
if c.get("layer_split") != sys.argv[2] or c.get("parallel") != 12 or "--layer-split" in a:
    bad.append(f"layer_split {c.get('layer_split')} (want {sys.argv[2]}), parallel {c.get('parallel')} (want 12), --layer-split in args")
mc = int(a[a.index("--max-context") + 1]) if "--max-context" in a else 0
big = max([int(sys.argv[3] or 0)] + [int(x) for x in sys.argv[4].split(",") if x.strip()])
if mc < big + 4096:
    bad.append(f"--max-context {mc}: a {big}-token context + its replies does not fit")
if a.count("--prefill") != 1:
    bad.append("--prefill: want exactly one (the full gate checks it is unchanged)")
if c.get("env", {}).get("STRATA_MSG_CKPT_TAIL") != "8192" or "--prompt-cache-every" not in a:
    bad.append(f"STRATA_MSG_CKPT_TAIL {c.get('env', {}).get('STRATA_MSG_CKPT_TAIL')} / --prompt-cache-every: the warm-by-construction prompt set assumes 8192")
if a.count("--spec") != 1 or a[a.index("--spec") + 1] != "4":
    bad.append(f"--spec: {a.count('--spec')} occurrence(s), value {a[a.index('--spec') + 1] if '--spec' in a else None} (want exactly one, 4)")
if a.count("--spec-min-p") != 1:
    bad.append("--spec-min-p: want exactly one")
if c.get("env", {}).get("STRATA_SPEC_LANES") != "4":
    bad.append(f"STRATA_SPEC_LANES {c.get('env', {}).get('STRATA_SPEC_LANES')} (want 4)")
if any(x in a for x in ("--mtp-max-t", "--suffix-draft", "--lookup-max-t", "--batch-mtp")):
    bad.append("an arg that changes the window sizes (--mtp-max-t / --suffix-draft / --lookup-max-t / --batch-mtp) is set: the arms' meaning differs")
if bad:
    print("FAIL " + "; ".join(bad))
else:
    print(mc, a[a.index("--spec-min-p") + 1], a[a.index("--prefill") + 1])
PYEOF
)
case $MAXCTX in ''|FAIL) echo "production.json: $MINP"; exit 1 ;; esac
git -C "$SRV" diff --quiet HEAD -- serve || { echo "$SRV has uncommitted changes under serve/: the server is not HEAD"; exit 1; }
[ -z "$(git -C "$SRV" status --porcelain --untracked-files=all -- serve)" ] || { echo "$SRV has untracked / unstaged files under serve/"; exit 1; }
SRV_HEAD=$(git -C "$SRV" rev-parse --short=8 HEAD)
[ "$SRV_HEAD" = "$SRV_COMMIT" ] || { echo "$SRV is at $SRV_HEAD, not production's server $SRV_COMMIT"; exit 1; }
PSRV=$(systemctl --user show strata.service -p WorkingDirectory --value 2>/dev/null)
[ "$(git -C "$PSRV" rev-parse --short=8 HEAD 2>/dev/null)" = "$SRV_COMMIT" ] || { echo "production's server $PSRV is not at $SRV_COMMIT"; exit 1; }
for f in "$DS" "$SUM" "$SB"; do "$PY" -I -B "$f" --help > /dev/null 2>&1 || { echo "$f does not load"; exit 1; }; done
SP_EST=$("$PY" -I -B "$SB" --estimate $SP_ARGS) || { echo "SP_* parameters rejected by $SB: $SP_ARGS"; exit 1; }
SP_FLOOR=$("$PY" -I -B "$SB" --estimate-floor $SP_ARGS) || { echo "SP_* parameters rejected by $SB (floor): $SP_ARGS"; exit 1; }
# another window / bench (a real run waits up to CONFLICT_WAIT_S for it to end, then refuses; a dry run reports)
MYU=$(sed -n 's#.*/##p' /proc/$$/cgroup | head -1)
MYPG=$(ps -o pgid= -p $$ | tr -d ' '); ANC=" $$ "; p=$$
while p=$(ps -o ppid= -p "$p" 2>/dev/null | tr -d ' '); [ -n "$p" ] && [ "$p" -gt 1 ]; do ANC="$ANC$p "; done
# conflicts: units active OR activating (another window, a restore / guard unit, a deploy unit, the diag chain, vLLM
# leftovers), listeners on 8091 / 5555 / 9095, vLLM RAM-tier files in /dev/shm, a window- / deploy- script process
CF_UNITS="strata-window* *-restore.timer *-restore.service *-guard.service vllm-kv-* vllm-qwen4-* strata-diagchain* strata-window-diag* diag-restore* diag-guard* strata-deploy*"
conflicts() { local u o c= v f
    for v in "$TPORT" 5555 9095; do ss -Hltn "sport = :$v" 2>/dev/null | grep -q . && c="${c}port $v has a listener; "; done
    systemctl --user is-active -q strata-bench.scope && c="${c}strata-bench.scope is active; "
    for f in /dev/shm/vllm_offload_*; do [ -e "$f" ] && { c="${c}$f exists (a vLLM RAM tier left over); "; break; }; done
    for u in $(set -f; systemctl --user list-units --state=active,activating --plain --no-legend $CF_UNITS 2>/dev/null | awk '{print $1}'); do
        case $u in "$RUNIT.timer"|"$RUNIT.service"|"$GUNIT.service") c="${c}$u is active (a previous spec run?); " ;;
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
# after a wait production.json may have moved (deploy-l7): read it again, the same rules
if [ "$(readlink -f "$C/production.json")" != "$PRODSRC" ]; then
    # (a deploy moved it while this window waited: the prep runs once more on the new production, the same rules)
    [ "${SPEC_REEXEC:-0}" = 1 ] && { echo "production.json changed again while waiting: not starting"; exit 1; }
    echo "[$(date +%T)] production.json changed while waiting ($PRODSRC -> $(readlink -f "$C/production.json")): prep again"
    trap - EXIT; SPEC_REEXEC=1 exec /bin/bash "$0"; fi
# the power limit: one level for every GPU
LIM0=$(limits)
[ "$(echo $LIM0 | wc -w)" = 4 ] || { echo "power limits '$LIM0': not 4 GPUs"; exit 1; }
[ "$(echo $LIM0 | tr ' ' '\n' | sort -u | wc -l)" = 1 ] || refuse "power limits differ between the GPUs ('$LIM0' W)"
if [ "$POWER_WANT" != any ]; then
    for w in $LIM0; do [ "$w" = "$POWER_WANT" ] || { refuse "power limits are '$LIM0' W, not $POWER_WANT on every GPU (night mode? POWER_WANT=any to run anyway)"; break; }; done
fi
[ "$WINDOW_S" -le "$WINDOW_S_MAX" ] 2>/dev/null || refuse "WINDOW_S $WINDOW_S > $WINDOW_S_MAX (the outage cap of this window: 60 min incl. the restore)"
[ "$RESERVE" -ge 600 ] 2>/dev/null && [ "$RESERVE" -lt "$WINDOW_S" ] || refuse "RESERVE $RESERVE: >= 600 and < WINDOW_S"
time_gate "$(date +%s)" || refuse "time gate: $TG_WHY"
TG_NOW=$TG_WHY
MEMAV=$(awk '/^MemAvailable:/ {printf "%d", $2 / 1048576}' /proc/meminfo)
DISK=$(df -BG --output=avail /media/raid0 | tail -1 | tr -dc 0-9)          # (the tier dir's file system)
[ "${DISK:-0}" -ge "$MIN_DISK_GIB" ] || refuse "/media/raid0: ${DISK} GiB free < MIN_DISK_GIB $MIN_DISK_GIB"
SRVENV=$(systemctl --user show strata.service -p Environment --value | tr ' ' '\n' | grep '^STRATA_' | tr '\n' ' ')
PRODCFG_SHA=$(sha256sum "$PRODSRC" | cut -c1-16); PROD_SHA=$(sha256sum "$PEXE" | cut -c1-16); UNIT_FP=$(unit_fp)
PMAIN=$(systemctl --user show -p MainPID --value strata.service 2>/dev/null)
PROD_LIMITS=$(awk '/^Max open files|^Max locked memory/ {print $(NF-2)}' "/proc/${PMAIN:-0}/limits" 2>/dev/null | tr '\n' ' ')
PROD_LIMITS=${PROD_LIMITS:-"? ? "}
DETACHED=
grep -qE '/strata-window-[^/]*[.]service$' /proc/$$/cgroup 2>/dev/null && DETACHED="unit $MYU"
[ -z "$DETACHED" ] && [ $(( 0x$(awk '/^SigIgn:/ {print $2}' /proc/$$/status) & 1 )) = 1 ] && DETACHED="nohup (SIGHUP ignored)"
if [ -z "$DETACHED" ]; then
    if [ "${WINDOW_ATTACHED_OK:-0}" = 1 ]; then DETACHED="attached (WINDOW_ATTACHED_OK=1)"
    elif [ "$DRY" != 1 ]; then echo "not detached: start it with systemd-run --user --unit=strata-window-spec ... (see --help) or nohup, or set WINDOW_ATTACHED_OK=1"; exit 1
    else DETACHED="NOT detached (a real run would refuse: see --help)"; fi
fi
# the process-name hazard: this window's own command line must not carry a window-<x>.sh / deploy-<x>.sh name
MYCMD=$(tr '\0' ' ' < /proc/$$/cmdline 2>/dev/null)
NAME_NOTE="own command line neutral ($(basename "$0"))"
if echo "$MYCMD" | grep -qE '(window|deploy)-[A-Za-z0-9_-]+[.]sh'; then
    if [ "${WINDOW_NAME_OK:-0}" = 1 ]; then NAME_NOTE="own command line names a window- script (WINDOW_NAME_OK=1) WARN"
    elif [ "$DRY" != 1 ]; then echo "this window's command line ($MYCMD) names a window- / deploy- script: other windows and deploys would refuse while it runs - launch it through the neutral symlink (README-spec.md 'Commands') or set WINDOW_NAME_OK=1"; exit 1
    else NAME_NOTE="own command line names a window- script (a real run refuses: launch through the neutral symlink, README-spec.md)"; fi
fi
mkdir -p "$OUT"
log "window prep $TAG ($DETACHED; production's limits nofile/memlock: $PROD_LIMITS): arms $ARMS_FIXED; power $(pwr); $PROD_NOTE; production.json sha256 $PRODCFG_SHA, exe sha256 $PROD_SHA, split $SPLIT_PROD, max_context $MAXCTX, --spec 4 --spec-min-p $MINP --prefill $PREFILL, unit env/drop-ins $UNIT_FP (server $PSRV); server $SRV @$SRV_HEAD; model $MODEL; MemAvailable $MEMAV GiB; disk ${DISK} GiB; bench: $SP_ARGS (~$SP_EST s per arm, rescale floor $SP_FLOOR %); time: $TG_NOW; $NAME_NOTE; production's server env: $SRVENV"
# the prompt set: built ONCE here (no GPU), every arm sends these bytes (sha256 checked by spec_bench at load)
# (build refuses a set that is not warm by construction: a context whose last-message checkpoint is < 8400 or a timed
# request that would read more than its question)
"$PY" -I -B "$SB" build --out "$OUT/prompts.json" $SP_ARGS > "$OUT/prompts.txt" 2>&1 || { log "prompt set build FAIL: $(tail -3 "$OUT/prompts.txt" | cut -c1-600)"; exit 1; }
log "    [prompts] $(grep -a '^==>' "$OUT/prompts.txt" | cut -c1-900)"

# the arm's files: config.json (production.json with log / port / tier dir changed), server.env, arm.json, split
mkarm() {   # $1 arm, $2 exe, $3 the --spec value
    local a=$1 exe=$2 sp=$3; local d=$OUT/$a; mkdir -p "$d"
    python3 - "$PRODSRC" "$d/config.json" "$exe" "$TIER" "$d/engine.log" "$TPORT" "$d/arm.json" "$a" "$sp" <<'PYEOF' || return 1
import json, os, sys
src, dst, exe, tier, log, port, meta, arm, sp = sys.argv[1:10]
c = json.load(open(src)); p = json.load(open(src))
c["exe"] = exe; c["log"] = log; c["port"] = int(port); e = c["env"]
e["STRATA_CONV_TIER_DIR"] = tier
i = c["args"].index("--spec")
c["args"][i + 1] = str(int(sp))
json.dump(c, open(dst, "w"), indent=1)
ch = [f"{k}={e[k]}" for k in e if p["env"].get(k) != e[k] and k != "STRATA_CONV_TIER_DIR"] + [f"-{k}" for k in p["env"] if k not in e]
if c["args"] != p["args"]:
    ch.append("--spec " + p["args"][i + 1] + " -> " + c["args"][i + 1])
if exe != p["exe"]:
    ch.append("exe " + os.path.basename(exe))
json.dump({"arm": arm, "exe": exe, "exe_name": os.path.basename(exe), "split": c.get("layer_split"), "prod_cfg": os.path.basename(src),
           "changes": " ".join(ch) or "none"}, open(meta, "w"), indent=1)
PYEOF
    { echo "SERVER_DIR=$SRV"; for kv in $SRVENV; do echo "$kv"; done; } > "$d/server.env"
    echo "$SPLIT_PROD" > "$d/split"; echo "$sp" > "$d/spec"
    return 0; }
RUN_ARMS=$ARMS_FIXED
for a in $RUN_ARMS; do
    mkarm "$a" "$PEXE" "$(spec_of "$a")" || exit 1
    log "    [cfg] $a: exe $(basename "$(cfg_exe "$OUT/$a/config.json")"), --spec $(cat "$OUT/$a/spec"), server $(sed -n 's/^SERVER_DIR=//p' "$OUT/$a/server.env"), split $(cat "$OUT/$a/split"), changes vs production: $(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["changes"])' "$OUT/$a/arm.json") (+ port 8091, log, tier $TIER)"
done
python3 - "$PRODSRC" "$OUT" "$PEXE" "$TIER" $RUN_ARMS <<'PYEOF' || { echo "config check FAIL"; exit 1; }
import json, sys
src, out, pexe, tier = sys.argv[1:5]
want = {"S3": "3", "S4": "4", "S5": "5", "S6": "6", "S7": "7", "S4b": "4"}
p = json.load(open(src)); bad = []
for arm in sys.argv[5:]:
    c = json.load(open(f"{out}/{arm}/config.json"))
    e = dict(c["env"]); pe = dict(p["env"])
    if e.pop("STRATA_CONV_TIER_DIR", None) != tier:
        bad.append(f"{arm}: tier dir")
    pe.pop("STRATA_CONV_TIER_DIR", None)
    if e != pe:
        bad.append(f"{arm}: env differs: {sorted(set(e.items()) ^ set(pe.items()))}")
    if c["exe"] != pexe or p["exe"] != pexe:
        bad.append(f"{arm}: exe {c['exe']}")
    if c["port"] != 8091:
        bad.append(f"{arm}: port {c['port']}")
    i = p["args"].index("--spec")
    d = [j for j, (x, y) in enumerate(zip(c["args"], p["args"])) if x != y]
    if len(c["args"]) != len(p["args"]) or c["args"][i + 1] != want[arm] or any(j != i + 1 for j in d):
        bad.append(f"{arm}: args differ beyond the --spec value (positions {d}, --spec {c['args'][i + 1]}, want {want[arm]})")
    if c["args"][c["args"].index("--spec-min-p") + 1] != p["args"][p["args"].index("--spec-min-p") + 1]:
        bad.append(f"{arm}: --spec-min-p changed")
    for k in set(p) | set(c):
        if k not in ("env", "log", "port", "args") and c.get(k) != p.get(k):
            bad.append(f"{arm}: {k} differs from production.json")
print("==> config check: " + ("; ".join(bad) + " FAIL" if bad else "every arm = production.json exactly (exe, env, every arg but the --spec value: "
      + ", ".join(f"{a} {want[a]}" for a in sys.argv[5:]) + ") + log / port 8091 / tier dir " + tier + " PASS"))
sys.exit(1 if bad else 0)
PYEOF
keep_for() { local k; for k in S4b; do case " $RUN_ARMS " in *" $k "*) [ "$1" != $k ] && [ ! -e "$OUT/rc_arm_$k" ] && { arm_est $k; return; } ;; esac; done; echo 0; }
ARMS_S=0; for a in $RUN_ARMS; do ARMS_S=$(( ARMS_S + $(arm_est "$a") )); done
NEED_S=$(( 240 + ARMS_S ))      # (+ ~4 min production stop / restart)
BUDGET_S=$(( WINDOW_S - RESERVE ))
log "budget: arms + stop/restart ~$(( NEED_S / 60 )) min ($NEED_S s) of $(( BUDGET_S / 60 )) min for step starts (WINDOW_S $WINDOW_S - RESERVE $RESERVE); per arm $(arm_est S4) s (boot $T_BOOT + end $T_END + bench ~$SP_EST s) x $(echo $RUN_ARMS | wc -w)"
[ "$(arm_est S4)" -gt "$ARM_CAP" ] && log "WARN: an arm expects $(arm_est S4) s > ARM_CAP $ARM_CAP s: the bench will be cut"
PLAN_PCT=$(( (NEED_S * 100 + WINDOW_S - 1) / WINDOW_S ))
log "outage estimate: ~$(( NEED_S / 60 )) min = ${PLAN_PCT} % of the outage cap $(( WINDOW_S / 60 )) min incl. the restore (at most ${PLAN_MAX_PCT} %); no step after $(( (WINDOW_S - RESERVE) / 60 )) min, restore timer at $(( (WINDOW_S - 300) / 60 )) min"
PLAN_SPARE=$(( BUDGET_S - ARMS_S - 120 ))
log "arm starts: all arms end ~$(( (ARMS_S + 120) / 60 )) min after T0 (arms $ARMS_S s + ~120 s stop), the last step must END by $(( BUDGET_S / 60 )) min (WINDOW_S - RESERVE): $([ "$PLAN_SPARE" -ge 0 ] && echo "fits, $PLAN_SPARE s spare (want >= PLAN_SPARE_MIN $PLAN_SPARE_MIN s)" || echo "WARN: the last arm would be skipped")"
[ "$PLAN_SPARE" -ge "$PLAN_SPARE_MIN" ] || refuse "the planned arms end ${PLAN_SPARE} s before the abort point, less than PLAN_SPARE_MIN ${PLAN_SPARE_MIN} s: fewer SP_REPS / more SP_SKIP cells"
[ "$PLAN_PCT" -le "$PLAN_MAX_PCT" ] || refuse "the plan needs ${PLAN_PCT} % of WINDOW_S (${NEED_S} of ${WINDOW_S} s), more than PLAN_MAX_PCT ${PLAN_MAX_PCT} %: fewer SP_REPS / more SP_SKIP cells"

if [ "$DRY" = 1 ]; then
    echo "launch: $DETACHED"
    [ -n "$CONFLICT" ] && echo "dry run: a real run would wait up to $CONFLICT_WAIT_S s / refuse now: $CONFLICT" || echo "dry run: no conflicting window / bench / unit / 8091 listener; power and time gates ok ($TG_NOW)"
    echo "dry run: prep checks, prompt set and configs ok (written to $OUT, removed on exit); production untouched; nothing posted; no unit armed"
    echo "dry run: $NAME_NOTE"
    echo "plan: outage expected ~$(( NEED_S / 60 )) min ($PLAN_PCT % of the cap); cap $(( WINDOW_S / 60 )) min incl. restore; no step after $(( (WINDOW_S - RESERVE) / 60 )) min; $RUNIT.timer at +$(( (WINDOW_S - 300) / 60 )) min"
    echo "  power now: $(pwr)(start check: $POWER_WANT W on every GPU, all equal); MemAvailable now $MEMAV GiB (guardian floor $MIN_AVAIL_GIB GiB after the stop)"
    echo "  1 checks: production loaded, every GPU process its engine ($(basename "$PEXE")), conflicts again; $RUNIT.timer + $GUNIT.service armed; strata.service stopped; GPUs free; guardian (temp > $MAX_TEMP_C C for $HOT_S s, MemAvailable < $MIN_AVAIL_GIB GiB, user@1000 pressure full >= $PRESSURE_ABORT twice, disk < $MIN_DISK_RUN_GIB GiB, production back, GPU process outside strata-bench.scope, power.limit change) and watchdog (the abort point) started"
    post "**GPU-Messfenster spec (Diagnose --spec 3/4/5/6/7) läuft seit HH:MM:** Produktion pausiert ~$(( NEED_S / 60 )) min (max. $(( WINDOW_S / 60 ))) ... (sent only after the stop)"
    for a in $RUN_ARMS; do
        echo "  step arm_$a (--spec $(cat "$OUT/$a/spec"); expected ~$(( ($(arm_est "$a") + 30) / 60 )) min = $(arm_est "$a") s, cap $(( ARM_CAP / 60 )) min; kept free for later: $(keep_for "$a") s; skipped when it no longer fits)"
    done
    echo "    each: server $SRV/serve/server.py on 127.0.0.1:$TPORT in strata-bench.scope (MemoryMax $MEMMAX), tier $TIER (fresh), exe $(basename "$PEXE"), split $SPLIT_PROD"
    echo "    each: FULL boot gate (spec_summary gate: MMQ 48 of 48 + '--spec N' + lane rows, else not measured; 100 % resident / hit 24576, no loan x4, no borrow, --prefill $PREFILL unchanged, >= $SPLIT_MIN_FREE_MIB MiB free x4, no drafter in VRAM, lanes 4 of 4 final, one start, else measured but never a candidate); end-of-arm gate over the whole log (same consequences); decide_summary gate logged"
    echo "    after arm_S4: rescale_after_s4 (later arms' estimates from S4's real bench time, floor $SP_FLOOR %, cap 200 %)"
    "$PY" -I -B "$SB" run --dry-run --prompts "$OUT/prompts.json" --url "http://127.0.0.1:$TPORT" $SP_ARGS | sed "s/^  \[spec\]/      [spec]/"
    echo "  then: production restarted (EXIT trap / $GUNIT.service / $RUNIT.timer), health checked (production.json + unit env/drop-ins unchanged, engine $(basename "$PEXE") with --layer-split $SPLIT_PROD); spec_summary.py -> summary.md (readout, identity, drift); hub post"
    # self-tests (CPU only)
    miss=$(bash -c 'for f in tup bench_cg rss_peak page_cache smi_rows mark mmq_check gate_fix srv_up arm_run vram; do declare -F "$f" > /dev/null || echo "function $f"; done
        for v in PY DS SB SUM L OUT TIER TPORT TAG MEMMAX PROD_LIMITS SPLIT_MIN_FREE_MIB SMIQ SRV_START_S SP_ARGS T_END MINP; do [ -n "${!v:-}" ] || echo "variable $v"; done' | tr '\n' ' ')
    [ -z "$miss" ] && echo "  self-test: every function / variable arm_run needs is exported (step shell; vram too, empty in the w200k window): PASS" || { echo "  self-test: missing in the step shell: $miss FAIL"; exit 1; }
    r=$(bash -c 'vram' | tr -cd ';' | wc -c)
    [ "$r" = 4 ] && echo "  self-test: vram() in the step shell gives 4 GPUs: PASS" || echo "  self-test: vram() in the step shell gave $r GPUs WARN"
    mkdir -p "$OUT/selftest"
    st=$(bash -c 'smi_rows selftest' | head -1)
    [ -n "$st" ] && echo "  self-test: power row '$st' ($(echo "$st" | tr ',' '\n' | wc -l) columns, want 11): $([ "$(echo "$st" | tr ',' '\n' | wc -l)" = 11 ] && echo PASS || echo FAIL)" || echo "  self-test: no power row from nvidia-smi WARN"
    r=$(bash -c 'nvidia-smi() { printf "380.00\n[N/A]\n380.00\n380.00\n"; }; '"$(declare -f limits)"'; limits'):$(bash -c 'nvidia-smi() { printf "380.00\n380.00\n379.6\n380\n"; }; '"$(declare -f limits)"'; limits')
    [ "$r" = ":380 380 380 380 " ] && echo "  self-test: limits() gives nothing on an [N/A] reading: PASS" || { echo "  self-test: limits() gave '$r' FAIL"; exit 1; }
    r=$( own=" "; why=; sleep 6 & c=$!; sleep 0.3
        OWN_CG=$(cg_of "$c" | sed 's#.*/##'); gpu_pid_check "$c"; a1="$why"
        why=; gpu_pid_check "$c"; a2="$why"                                  # (cached as own)
        own=" "; why=; OWN_CG=strata-bench.scope gpu_pid_check "$c"; a3="$why"   # same process, not in the bench scope
        kill "$c" 2>/dev/null; own=" "; why=; gpu_pid_check 999999999; a4="$why"
        echo "[$a1][$a2][${a3:+foreign}][$a4]" )
    [ "$r" = "[][][foreign][]" ] && echo "  self-test: guardian: own = inside strata-bench.scope's cgroup (not by exe path), a process elsewhere is foreign, a vanished PID is ignored: PASS" \
        || { echo "  self-test: guardian own-PID check gave '$r', want '[][][foreign][]' FAIL"; exit 1; }
    r=$( systemctl() { echo activating; }; prod_back > /dev/null && echo 1 || echo 0
         systemctl() { echo inactive; }; prod_back > /dev/null && echo 1 || echo 0
         systemctl() { echo inactive; }; ss() { echo "LISTEN 0 128 0.0.0.0:8090"; }; OUT=$OUT/selftest; : > "$OUT/prod.down"; prod_back > /dev/null && echo 1 || echo 0
         rm -f "$OUT/prod.down"; prod_back > /dev/null && echo 1 || echo 0 )
    [ "$(echo $r)" = "1 0 1 0" ] && echo "  self-test: guardian's prod_back (strata.service activating -> abort; inactive -> none; 8090 listener only after prod.down): PASS" \
        || { echo "  self-test: prod_back gave '$(echo $r)', want '1 0 1 0' FAIL"; exit 1; }
    [ -r "$UPRESS" ] && [ -n "$(upress_full)" ] && echo "  self-test: user@1000 memory.pressure readable (some/full avg10 $(upress) %; the guardian ends the window at full >= $PRESSURE_ABORT twice): PASS" \
        || echo "  self-test: $UPRESS not readable: no memory-pressure guard WARN"
    r=$(grep -c "rm -rf -- /media/raid0/strata-kvspill-bench/spec; systemctl --user start strata.service" "$0")
    [ "$r" -ge 2 ] && [ "$TIER" = /media/raid0/strata-kvspill-bench/spec ] && grep -qF 'rm -rf -- "${TIER:?}"; mkdir -p "$TIER"' "$0" \
        && echo "  self-test: $RUNIT.timer and $GUNIT.service remove the fixed tier dir $TIER before production's start; the arm starts on a fresh one: PASS" \
        || { echo "  self-test: restore paths do not remove the tier dir ($r) FAIL"; exit 1; }
    r=$(T0=$(ts_at 2026-12-05 12:00); LATEST_END=none; echo "$(( T0 + WINDOW_S - 300 - $(end_ts) )) $(( $(end_ts) - T0 ))")
    [ "$r" = "$(( RESERVE - 300 )) $(( WINDOW_S - RESERVE ))" ] && [ "$RESERVE" -ge 600 ] && [ $(( 30 + 150 + 120 )) -le $(( RESERVE - 300 )) ] \
        && echo "  self-test: RESERVE $RESERVE: abort point at $(( (WINDOW_S - RESERVE) / 60 )) min, restore timer $(( RESERVE - 300 )) s later (>= the normal restore path's 300 s), outage cap $(( WINDOW_S / 60 )) min: PASS" \
        || { echo "  self-test: RESERVE $RESERVE / restore timer ($r) FAIL"; exit 1; }
    r=$(systemctl --user show strata.service -p ExecStart --value 2>/dev/null | grep -oE '(path|argv\[\])=[^;}]*' | grep -c .)
    [ "$r" = 2 ] && echo "  self-test: unit_fp hashes ExecStart's path + argv only: PASS" || { echo "  self-test: unit_fp ExecStart fields $r, want 2 FAIL"; exit 1; }
    me_alive $$ && ! me_alive 1 && echo "  self-test: me_alive (own start time; a reused PID is not this script): PASS" || { echo "  self-test: me_alive FAIL"; exit 1; }
    r=$(sed -n "/^WINDOW_S=/p; /^WINDOW_S_MAX=/p; /^POWER_WANT=/p; /^EARLIEST_START=/p; /^NIGHT_CUT=/p; /^PLAN_MAX_PCT=/p; /^PLAN_SPARE_MIN=/p; /^SP_SIZES=/p; /^SP_LONG=/p; /^SP_REPS=/p; /^T_BOOT=/p; /^TIER=/p; /^ARMS_FIXED=/p" "$0" | tr '\n' ' ')
    case $r in *'WINDOW_S:-5100}'*'RESERVE:-900}'*'WINDOW_S_MAX=5400 '*'POWER_WANT:-380}'*'EARLIEST_START:-04:00}'*'LATEST_END:-10:00}'*'NIGHT_CUT=23:00 '*'PLAN_MAX_PCT:-80}'*'PLAN_SPARE_MIN:-120}'*'SP_SIZES:-10240,32768}'*'SP_USERS:-1,2,4}'*'SP_TASKS:-prose,code,tool}'*'SP_SKIP:-none}'*'SP_LONG:-102400}'*'SP_LONG_TASKS:-prose,code}'*'SP_REPS:-3}'*'SP_MAX_TOKENS:-256}'*'SP_PAUSE:-0.6}'*'SP_HOLD:-0.8}'*'TIER=/media/raid0/strata-kvspill-bench/spec '*'T_BOOT:-130}'*'T_END:-40}'*)
        echo "  self-test: defaults WINDOW_S 5100 (85 min incl. restore, fixed max 5400), RESERVE 900, 380 W, night cut 23:00 (fixed), plan <= 80 %, spare >= 120 s, 10K + 32K with 1 / 2 / 4 users (32Kx4 included), the long pair cell 100K x 1 (prose, code), prose / code / tool, 3 reps, 256 tokens, overheads boot 130 / end 40 s, tier .../spec: PASS" ;;
        *) echo "  self-test: defaults not as decided ($r) FAIL"; exit 1 ;; esac
    grep -q '^ARMS_FIXED="S4 S3 S5 S6 S7 S4b"' "$0" && [ "$RUN_ARMS" = "S4 S3 S5 S6 S7 S4b" ] && [ "$(for a in $RUN_ARMS; do spec_of "$a"; done | tr '\n' ' ')" = "4 3 5 6 7 4 " ] && ! spec_of S8 \
        && echo "  self-test: arms S4 S3 S5 S6 S7 S4b with --spec 4 3 5 6 7 4 (fixed order; an unknown arm has no value): PASS" || { echo "  self-test: arms / spec_of FAIL"; exit 1; }
    r=$(for a in $RUN_ARMS; do python3 -c 'import json,sys; a=json.load(open(sys.argv[1]))["args"]; print(a[a.index("--spec")+1], a[a.index("--spec-min-p")+1], a.count("--spec"))' "$OUT/$a/config.json"; done | tr '\n' '|')
    [ "$r" = "4 $MINP 1|3 $MINP 1|5 $MINP 1|6 $MINP 1|7 $MINP 1|4 $MINP 1|" ] && echo "  self-test: the arms' config.json carry --spec 4 / 3 / 5 / 6 / 7 / 4 and production's --spec-min-p $MINP (one --spec each): PASS" \
        || { echo "  self-test: arm configs '$r' FAIL"; exit 1; }
    r=$( OUT=$OUT; RUN_ARMS="S4 S3 S5 S6 S7 S4b"; echo "$(keep_for S7)/$(keep_for S4b)/$(keep_for S3)"; : > "$OUT/rc_arm_S4b"; echo "/$(keep_for S7)"; rm -f "$OUT/rc_arm_S4b" )
    [ "$(echo $r | tr -d ' ')" = "$(arm_est S4b)/0/$(arm_est S4b)/0" ] && echo "  self-test: keep_for keeps S4b's $(arm_est S4b) s free while S3 / S5 / S6 / S7 start (0 for S4b itself, 0 once it ran): PASS" \
        || { echo "  self-test: keep_for gave '$r' FAIL"; exit 1; }
    r=$( WINDOW_S=5500; DRY=0; refuse() { echo "refused: $1"; }; [ "$WINDOW_S" -le "$WINDOW_S_MAX" ] 2>/dev/null || refuse "WINDOW_S $WINDOW_S > $WINDOW_S_MAX" )
    case $r in "refused: WINDOW_S 5500 > 5400") echo "  self-test: WINDOW_S above 5400 is refused (outage cap 90 min): PASS" ;; *) echo "  self-test: WINDOW_S cap check gave '$r' FAIL"; exit 1 ;; esac
    # rescale_after_s4: S4's bench at 50 / 100 / 400 % of the estimate -> x floor / x100 / x200 (cap); no marks -> unchanged
    r=$( for f in 50 100 400; do ( OUT=$OUT/selftest/RS; mkdir -p "$OUT/S4"; d=$(( SP_EST * f / 100 )); printf '1000 spec\n%d end\n' $(( 1000 + d )) > "$OUT/S4/marks.txt"
            log() { :; }; left() { echo 9999; }; EST_SCALE=100; rescale_after_s4; echo -n "$EST_SCALE " ); done
         ( OUT=$OUT/selftest/RS0; mkdir -p "$OUT/S4"; : > "$OUT/S4/marks.txt"; log() { :; }; EST_SCALE=100; rescale_after_s4; echo -n "$EST_SCALE" ) )
    [ "$r" = "$SP_FLOOR 100 200 100" ] && grep -qxF '    [ "$a" = S4 ] && rescale_after_s4' "$0" \
        && echo "  self-test: rescale_after_s4 (S4 at 50 / 100 / 400 % of the estimate -> x$(echo $r | cut -d' ' -f1-3 | tr ' ' /) %, floor $SP_FLOOR % = production's median rates / the plan's; no marks -> unchanged), wired after arm_S4: PASS" \
        || { echo "  self-test: rescale_after_s4 gave '$r', want '$SP_FLOOR 100 200 100' FAIL"; exit 1; }
    # the neutral launch: the documented symlink, its systemd-run line and the link-making python line match neither peer
    # pattern; the script's own name does (so a direct start is refused in a real run)
    LNK=/run/user/1000/strata-spec/spec-go.sh
    LCMD="systemd-run --user --unit=strata-window-spec --collect -p KillMode=mixed -p TimeoutStopSec=1200 -p Environment=PATH=/usr/local/cuda-13.0/bin:/usr/local/bin:/usr/bin:/bin --setenv=EARLIEST_START=09:00 --setenv=LATEST_END=22:30 $LNK"
    MK="python3 -c 'import os; d=\"/run/user/1000/strata-spec\"; os.makedirs(d, exist_ok=True); os.path.lexists(d + \"/spec-go.sh\") or os.symlink(\"$P3/win\" + \"dow-spec.sh\", d + \"/spec-go.sh\")'"
    nm=0; for x in "$LCMD" "/bin/bash $LNK" "$MK"; do echo "$x" | grep -qE '(window|deploy)-[A-Za-z0-9_-]+[.]sh' && nm=$((nm + 1)); echo "$x" | grep -qE 'window-[A-Za-z0-9_-]*\.sh' && nm=$((nm + 1)); done
    echo "/bin/bash $P3/window-spec.sh" | grep -qE '(window|deploy)-[A-Za-z0-9_-]+[.]sh' || nm=$((nm + 10))
    grep -qF "if echo \"\$MYCMD\" | grep -qE '(window|deploy)-[A-Za-z0-9_-]+[.]sh'; then" "$0" || nm=$((nm + 100))
    [ "$nm" = 0 ] && echo "  self-test: neutral launch: the symlink $LNK, its systemd-run line and the link-making python line match neither peer pattern, a direct start by name does (refused in a real run): PASS" \
        || { echo "  self-test: neutral launch check ($nm) FAIL"; exit 1; }
    if [ -L "$LNK" ] && [ "$(readlink -f "$LNK")" = "$P3/window-spec.sh" ]; then echo "  self-test: $LNK -> window-spec.sh: PASS"
    else echo "  self-test: $LNK missing or not pointing here (README-spec.md 'Commands': make it once) WARN"; fi
    # conflicts: the l7 window / deploy units, their restore / guard units, the w200k window and the diag chain are reported,
    # the window's own unit is not
    rr=$( systemctl() { case "$*" in *list-units*) printf '%s loaded active running x\n' strata-window-l7.service strata-window-l7.timer strata-deploy-l7.service l7-restore.timer l7-guard.service strata-window-w200k.service strata-diagchain.service strata-window-spec.service ;; *) return 1 ;; esac; }
          ss() { :; }; MYU=strata-window-spec.service; conflicts )
    case $rr in *"strata-window-l7.service is active"*"strata-window-l7.timer is active"*"strata-deploy-l7.service is active"*"l7-restore.timer is active"*"l7-guard.service is active"*"strata-window-w200k.service is active"*"strata-diagchain.service is active"*) true ;; *) false ;; esac \
        && ! echo "$rr" | grep -q 'strata-window-spec.service is active' \
        && echo "  self-test: conflicts: stubbed strata-window-l7 (service + timer) / strata-deploy-l7 / l7-restore / l7-guard / strata-window-w200k / strata-diagchain are reported, the window's own unit is not: PASS" \
        || { echo "  self-test: conflict stub '$rr' FAIL"; exit 1; }
    # time gate (synthetic days, WINDOW_S as set = 85 min): 09:00-22:30 daytime; the night cut 23:00 holds whatever the overrides say
    st=0
    ( EARLIEST_START=09:00 LATEST_END=22:30; time_gate "$(ts_at 2026-12-05 15:30)" ) && st=$((st + 1))
    ( EARLIEST_START=09:00 LATEST_END=22:30; time_gate "$(ts_at 2026-12-05 08:50)" ) || st=$((st + 1))
    ( EARLIEST_START=09:00 LATEST_END=22:30; time_gate "$(ts_at 2026-12-05 21:35)" ) || st=$((st + 1))
    ( EARLIEST_START=09:00 LATEST_END=none; time_gate "$(ts_at 2026-12-05 22:05)" ) || st=$((st + 1))
    ( EARLIEST_START=none LATEST_END=none; time_gate "$(ts_at 2026-12-05 21:30)" ) && st=$((st + 1))
    ( EARLIEST_START=none LATEST_END=none; time_gate "$(ts_at 2026-12-05 21:40)" ) || st=$((st + 1))
    [ "$st" = 6 ] && echo "  self-test: time gate with WINDOW_S $WINDOW_S (15:30 ok, 08:50 / 21:35 refused with 09:00-22:30, 22:05 refused by the night cut even with LATEST_END=none, 21:30 ok and 21:40 refused with no bounds: latest start $(date -d "@$(( $(ts_at 2026-12-05 23:00) - WINDOW_S ))" +%H:%M)): PASS" || { echo "  self-test: time gate $st of 6 FAIL"; exit 1; }
    r=$(T0=$(ts_at 2026-12-05 22:05); LATEST_END=none; end_ts)
    [ "$r" = "$(( $(ts_at 2026-12-05 23:00) - RESERVE ))" ] && echo "  self-test: the abort point is NIGHT_CUT - RESERVE even with LATEST_END=none: PASS" || { echo "  self-test: end_ts with the night cut $r FAIL"; exit 1; }
    # lesson 2026-12-05: no bare wait (it also waits for '>(tee)' process substitutions), and no process substitution with tee
    r=$(grep -nE '(^|[;&|({[:space:]])wait([[:space:]]*($|;|&&|[|][|]|[)]))' "$0" | grep -vE '^[0-9]+:[[:space:]]*#|NO_BARE_WAIT_CHECK')
    t=$(grep -nE '>[(] *tee' "$0" | grep -vE '^[0-9]+:[[:space:]]*#|NO_BARE_WAIT_CHECK')
    [ -z "$r$t" ] && echo "  self-test: no bare 'wait' and no '>(tee ...)' in this script: PASS" || { echo "  self-test: bare wait / tee substitution: $r $t FAIL"; exit 1; }   # NO_BARE_WAIT_CHECK
    r=$(grep -nE 'memory[.]reclaim|bench_reclaim *[()]|[$][(]bench_reclaim' "$0" | grep -vE '^[0-9]+:[[:space:]]*#|NO_RECLAIM_CHECK')
    [ -z "$r" ] && echo "  self-test: no page-cache reclaim (host RAM as production in every arm): PASS" || { echo "  self-test: reclaim present ($r) FAIL"; exit 1; }   # NO_RECLAIM_CHECK
    # the MMQ gate on synthetic logs (48 of 48 / 15 of 48 / none)
    printf 'strata: prompt MMQ reads resident experts in place (STRATA_MMQ_DIRECT=1): 48 of 48 layers\n' > "$OUT/selftest/m48.log"
    printf 'strata: prompt MMQ reads resident experts in place (STRATA_MMQ_DIRECT=1): 15 of 48 layers\n' > "$OUT/selftest/m15.log"
    : > "$OUT/selftest/m0.log"
    mmq_check "$OUT/selftest/m48.log" > /dev/null && ! mmq_check "$OUT/selftest/m15.log" > /dev/null && ! mmq_check "$OUT/selftest/m0.log" > /dev/null \
        && echo "  self-test: MMQ gate (48 of 48 passes, 15 of 48 / no line fail): PASS" || { echo "  self-test: MMQ gate FAIL"; exit 1; }
    # the FULL gate on production's REAL engine log (the w200k window, --spec 4), with this window's floor and production's
    # --prefill: PASS as S4; HARD FAIL (exit 4) as S5; exit 3 (full gate missed) with a floor above CUDA1's 1407 MiB
    G=$L/results/w200k-window-20261205-145756/PROD/engine.log
    if [ -f "$G" ]; then
        r=$("$PY" -I -B "$SUM" gate --log "$G" --spec 4 --min-p "$MINP" --min-free "$SPLIT_MIN_FREE_MIB" --prefill "$PREFILL" --arm S4 --out "$OUT/selftest/g4.json"; echo "rc=$?")
        x=$("$PY" -I -B "$SUM" gate --log "$G" --spec 5 --min-p "$MINP" --min-free "$SPLIT_MIN_FREE_MIB" --prefill "$PREFILL" --arm S5 > /dev/null; echo "rc=$?")
        y=$("$PY" -I -B "$SUM" gate --log "$G" --spec 4 --min-p "$MINP" --min-free 1500 --prefill "$PREFILL" --arm S4 > /dev/null; echo "rc=$?")
        case "$r|$x|$y" in *": PASS"*"rc=0|rc=4|rc=3") echo "  self-test: full gate on production's real log: $(echo "$r" | head -1 | cut -c1-200)...; as --spec 5: exit 4 (not measured); floor 1500 MiB: exit 3 (never a candidate): PASS" ;;
            *) echo "  self-test: full gate gave '$r' / '$x' / '$y' FAIL"; exit 1 ;; esac
    else echo "  self-test: $G missing: spec gate not checked on a real log WARN"; fi
    G=$L/results/decide2-window-20261203-031250/SPLIT/engine.log
    if [ -f "$G" ]; then
        "$PY" -I -B "$DS" gate --log "$G" --arm selftest --split "$SPLIT_PROD" --min-free "$SPLIT_MIN_FREE_MIB" --out "$OUT/selftest/gate.json" | sed 's/^/  self-test (decide2 SPLIT engine.log): /'
    fi
    # the bench (parser on real lines, the exe's formats, evaluate, the prompt set's sizes / distinct prefixes), URL guard
    "$PY" -I -B "$SB" --self-test --exe "$PEXE" | sed 's/^/  self-test: /'
    "$PY" -I -B "$SB" --self-test --exe "$PEXE" > /dev/null || { echo "  self-test: spec_bench FAIL"; exit 1; }
    "$PY" -I -B "$SB" --url "http://127.0.0.1:8090" --dry-run > /dev/null; [ $? = 2 ] && echo "  self-test: spec_bench refuses 8090: PASS" || { echo "  self-test: spec_bench does not refuse 8090 FAIL"; exit 1; }
    r=$("$PY" -I -B -c 'import json,sys; P=json.load(open(sys.argv[1])); print(P["sha256"][:16], len(P["contexts"]), len(P["cells"]))' "$OUT/prompts.json")
    case $r in *" 9 20") echo "  self-test: this run's prompt manifest $r (sha256, contexts, cells): PASS" ;; *) echo "  self-test: prompt manifest '$r' (want 9 contexts, 20 cells with the defaults) WARN" ;; esac
    r=$("$PY" -I -B -c '
import json, sys
P = json.load(open(sys.argv[1]))
cp = P["ckpt_plan"]
print(min(x["message_at"] for x in cp.values()), max(y["new"] for x in cp.values() for y in x["questions"].values()),
      all(y["shares_ckpt"] for x in cp.values() for y in x["questions"].values()))' "$OUT/prompts.json")
    set -- $r
    { [ "${1:-0}" -ge 8400 ] && [ "${2:-999}" -le 300 ] && [ "${3:-}" = True ]; } \
        && echo "  self-test: this run's manifest is warm by construction (production's tokenizer): every message checkpoint >= 8400 (lowest $1), every timed request extends it and reads <= $2 new tokens: PASS" \
        || { echo "  self-test: manifest warm check '$r' FAIL"; exit 1; }
    "$PY" -I -B "$SB" build --out "$OUT/selftest/p8.json" --sizes 8192 --users 1 --tasks prose --long 0 --reps 1 > /dev/null 2>&1; x=$?
    [ "$x" = 2 ] && echo "  self-test: spec_bench refuses an 8K context (below the message checkpoint; the review's MAJOR): PASS" || { echo "  self-test: an 8K build gave exit $x, want 2 FAIL"; exit 1; }
    "$PY" -I -B "$SUM" --self-test | sed 's/^/  self-test: /'
    "$PY" -I -B "$SUM" --self-test > /dev/null || { echo "  self-test: spec_summary FAIL"; exit 1; }
    # the summary + the closing hub post's lines on six synthetic arms (S5 candidate + non-exact, S6 / S3 / S7 not)
    mkdir -p "$OUT/selftest/SW"; "$PY" -I -B "$SUM" synth --dir "$OUT/selftest/SW"
    "$PY" -I -B "$SUM" summary --dir "$OUT/selftest/SW" --arms "S4 S3 S5 S6 S7 S4b" > "$OUT/selftest/SW/summary.md"
    echo "[12:00:00]     [prod] ==> health ok: PASS" > "$OUT/selftest/SW/window.log"
    r=$(OUT=$OUT/selftest/SW; verdict_lines)
    { echo "$r" | head -1 | grep -q '^\[prod\] ==> health ok: PASS$' && echo "$r" | grep -q '^==> readout S5: CANDIDATE, NON-EXACT' \
        && echo "$r" | grep -q '^==> readout S6: NOT A CANDIDATE' && echo "$r" | grep -q '^==> readout S3: NOT A CANDIDATE' \
        && echo "$r" | grep -q '^==> readout S7: NOT A CANDIDATE' && echo "$r" | grep -q '^==> long S7: ' \
        && echo "$r" | grep -q '^==> identity floor S4b vs S4: 0 of 132 compared differ (of 132 planned' && echo "$r" | grep -q '^==> gate S7: --spec 7 .*: PASS' && echo "$r" | grep -q '^==> end gate S7 (whole arm log): starts 1, .*: PASS$' \
        && echo "$r" | grep -q '^==> (global) prompt manifest identical in every arm: PASS' && [ "$(echo "$r" | awk 'length($0) > 240' | wc -l)" = 0 ]; } \
        && echo "  self-test: summary + closing hub post on synthetic arms: health, gates, readout (S5 CANDIDATE NON-EXACT, S6 / S3 / S7 NOT), long cell, identity floor over 132 planned requests, manifest: PASS" \
        || { echo "  self-test: verdict_lines gave '$(echo "$r" | tr '\n' '|' | cut -c1-600)' FAIL"; exit 1; }
    # the time model: bench estimate 455 s (defaults) + boot 130 + end 40 + 5 -> arm 630 s; 6 arms 3780 s; plan (3780 + 240) /
    # 5100 = 79 %; spare 4200 - 3780 - 120 = 300 s; this dry run's live numbers equal the model
    r=$( SP_EST=455; EST_SCALE=100; T_BOOT=130; T_END=40; WINDOW_S=5100; RESERVE=900; x=$(arm_est S4)
         echo "$x/$(( WINDOW_S - RESERVE - 6 * x - 120 ))/$(( ((6 * x + 240) * 100 + WINDOW_S - 1) / WINDOW_S ))" )
    [ "$r" = "630/300/79" ] && echo "  self-test: time model (bench 455 s): arm 630 s, 6 arms spare 300 s >= $PLAN_SPARE_MIN, plan 79 % <= $PLAN_MAX_PCT %: PASS" \
        || { echo "  self-test: time model gave '$r', want '630/300/79' FAIL"; exit 1; }
    { [ "$SP_EST" = 455 ] && [ "$ARMS_S" = 3780 ] && [ "$PLAN_SPARE" = 300 ] && [ "$PLAN_PCT" = 79 ] && [ "$SP_FLOOR" = 85 ]; } \
        && echo "  self-test: this dry run's plan = the model (bench $SP_EST s, arms $ARMS_S s, spare $PLAN_SPARE s, plan $PLAN_PCT %, rescale floor $SP_FLOOR %): PASS" \
        || echo "  self-test: this dry run's plan (bench $SP_EST s, arms $ARMS_S s, spare $PLAN_SPARE s, plan $PLAN_PCT %, floor $SP_FLOOR %) differs from the model (env overrides?) WARN"
    [ "$PLAN_PCT" -le "$PLAN_MAX_PCT" ] && [ "$PLAN_SPARE" -ge "$PLAN_SPARE_MIN" ] && echo "  self-test: plan ${PLAN_PCT} % <= ${PLAN_MAX_PCT} %, spare $PLAN_SPARE s >= $PLAN_SPARE_MIN s: PASS" \
        || echo "  self-test: plan ${PLAN_PCT} % / spare $PLAN_SPARE s outside the limits (a real run refuses) WARN"
    # at 1.5x the bench estimate: which arms still start (S4b's time is kept: the drift control is never the one cut)
    r=$(( 6 * (T_BOOT + T_END + 5) + 15 * SP_EST / 10 * 6 ))
    echo "  self-test: at 1.5x the bench estimate the arms need $r s of $(( WINDOW_S - RESERVE - 120 )) s ($([ "$r" -le $(( WINDOW_S - RESERVE - 120 )) ] && echo "all fit" || echo "the last test arm(s) before S4b are skipped, S4b kept")) INFO"
    echo "dry run: PASS (all self-tests above)"
    exit 0
fi

# ---- the window -----------------------------------------------------------------------------------------------------------
for _ in $(seq 180); do prod_loaded && break; sleep 5; done
prod_loaded || { echo "production does not report loaded: not stopping it"; exit 1; }
for p in $(gpu_apps); do [ "$(readlink -f "/proc/$p/exe" 2>/dev/null)" = "$(readlink -f "$PEXE")" ] \
    || { echo "GPU process $p ($(readlink -f "/proc/$p/exe" 2>/dev/null)) is not production's engine: not starting"; exit 1; }; done
[ "$(readlink -f "$C/production.json")" = "$PRODSRC" ] || { echo "production.json changed since the prep: not stopping production"; exit 1; }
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
post "**GPU-Messfenster spec (Diagnose: Decode bei --spec 3/4/5/6/7, keine Deploy-Entscheidung) läuft seit $(date +%H:%M):** Produktion (Port 8090) pausiert, geplant rund $(( NEED_S / 60 )) min (höchstens $(( WINDOW_S / 60 )) min). Spätestens bei Minute $(( (WINDOW_S - 300) / 60 )) stößt ein Sicherungstimer den Wiederanlauf an (derselbe Stand); wir melden, sobald Produktion wieder Anfragen annimmt. Sechs Arme S4 S3 S5 S6 S7 S4b: Produktions-Binary $(basename "$PEXE") + production.json, nur der Wert nach --spec geändert (S4/S4b = Produktion), Testserver auf 127.0.0.1:8091; realistischer Text (deutsche Prosa, Code, Tool-JSON) bei 10K/32K Kontext mit 1/2/4 Nutzern plus ~100K (1 Nutzer, Prosa + Code). Powerlimit $(echo $LIM0) W. Der RAM-Cache der Produktion ist danach leer. Bitte die Aufrufe in dieser Zeit nicht in Statistiken zählen."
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
    [ "$a" = S4 ] && rescale_after_s4
done
exit 0                                           # -> EXIT trap: production back, health, summary, hub post

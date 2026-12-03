#!/usr/bin/env bash
# GPU A/B window "l1a" (Performance3.0, after S1 socket decomposition linux/results/s1-socket-20261203/REPORT.md 2/7/8):
# the solo -> batch switch waits ~300 ms p50 (24.5 ms per checkpoint, up to 12) in park_capture_take(due=false) for a
# background park capture's checkpoint copy that cannot be cancelled, and every decoding slot stalls meanwhile.  Engine
# strata-212q50-l1a-<L1A_BUILD> (branch g3-212-q50-l1a on prod source 0783b1fc; default ba7a7d32 = a328bd11 5d23ddd7
# c8548c2d + logging only: age_ms in both lines, 'park threads: start_wait_ms=X site=capture|slot_chain|park',
# 'conversation cache: discard_ms=..', 'capture dropped; drop_wait_ms=..'; the older builds stay selectable:
# L1A_BUILD=c8548c2d | 469a9ef4 | 5349bfa3)
# adds two opt-in switches (default off) and two always-on log lines (engine stderr = the arm's engine.log):
#   STRATA_PARK_CKPT_CANCEL=1  a cancelled capture for the cache stops its per-stage checkpoint copy
#   STRATA_PARK_FREE_DEFER=1   a cancelled / failed capture's checkpoint copy is freed after the join on a park thread
#   'conversation cache: capture stopped; cancel_wait_ms=X [age_ms=A] capture_ms=Y complete=C retain=R cut=a/b ckpt_cancel=Z'
#   'slot chain: settle_wait_ms=X [age_ms=A] slot=S'
# Arms (ARMS="..." picks and orders them; default "BASE CANCEL BASE2" (AITalk thread 12 #23043-#23047); DEFER and BOTH
# stay selectable, e.g. ARMS="BASE CANCEL BOTH BASE2"; BASE2 keeps its expected time: another arm is skipped when it would
# not leave BASE2 its time).  Every arm: l1a binary, production.json's config (split 12,25,37,
# env, args) + production's server checkout 07322ee1 (the pinned copy Strata-143-win) + production's server env (drop-ins):
#   BASE    both switches off (functionally production + the log lines)
#   CANCEL  STRATA_PARK_CKPT_CANCEL=1
#   DEFER   STRATA_PARK_FREE_DEFER=1
#   BOTH    both
#   BASE2   BASE again (the drift / noise band of every number; identity self-check of BASE)
#   optional PROD: production's engine p1pace-43299e95 (no l1a log lines): ident + conc only (identity / regression ref)
# Per arm (one fresh test server on 127.0.0.1:8091, never 8090; empty tier dir STRATA_CONV_TIER_DIR=$TIER/<arm>; config =
# production.json with exe / env / log / port changed; power-load.csv every 5 s from the server start to the gate,
# power.csv every 30 s and at every scenario start, both with clocks_event_reasons.active; marks.txt):
#   boot ~1.5 min; warm; ident ~0.3 (perf3_bench ident: 8 short + 2 long at once, the 8 shorts at c=1);
#   switch (second: the measurement the decision rests on) l1a_switch_bench.py run: per context size (SW_SIZES, default
#         64K 128K 160K 32K - the rule looks at >= 64K, 32K last: the deadline cuts it first) SW_CONVS conversations
#         warmed (untimed cold reads), one untimed priming
#         switch each, SW_REPS switches (a solo greedy answer A of a warm conversation, B ~100 tokens cold sent 0.5 s
#         into A's stream: solo -> batch), per-chunk arrival of A, B's TTFT, the engine log lines joined by time; strict
#         identity: per conversation a continuation of the switched chain + a fork follow-up ~11; it starts when half of
#         its estimate fits and stops itself (rc 0) at its deadline; a size starts only when warm-up + 12 switches fit;
#         after the switch block of SW_PC_SIZES (64K 128K) the pause continuation (SW_PC_REPS 3 per pause of SW_PC_PAUSES
#         0.1 0.2 1.0 s, 0.1 s: Fable / Gemini #23058 / #23059): a completed solo turn, the pause, the next turn of the
#         same conversation - its start takes the capture the turn left with due=false at age ~ the pause (the !due age
#         classes 50-100 / 100-450 / > 600 ms; the switch hits < 50 ms); T2 TTFT, take, age_ms, blocking waits per pair.
#         A switch is valid only when B delivered a text delta and A still streamed at B's first text (#23057).
#   BASE gate (Fable-5.2 #23058; BASE_GATE=1, the default): right after the BASE arm, l1a_summary.py --base-gate checks
#         that BASE's switch block shows the term: 128K (BASE_GATE_CW_SIZE) switch-window cancel_wait p50 >= 100 ms
#         (BASE_GATE_CW_MIN_MS), >= 12 (BASE_GATE_MIN_N) valid switches with a switch-window cancel line at every size
#         >= 64K, switch-window age_ms p50 < 50 ms (BASE_GATE_AGE_MAX_MS; 0 = off).  If not, the window stops measuring
#         (CANCEL / BASE2 skipped), logs and posts 'BASE gate failed: <why>' and restores production at once through the
#         normal path (EXIT trap -> back -> health check -> summary).  A gate check that errors counts as failed.
#   conc  bench_concurrency --temperature 0 --levels 1,2,4,8,12 --rounds 2 --max-tok 512 --prompt-tok 100 ~1.7
#         (label <tag>-<arm>-conc; compare_replies vs BASE at every level and c=1)
#   mt    bench_multiturn --users 16 --turns 3 --doc 8000 --temperature 0 ~1.7 (label <tag>-<arm>-mt)
#   [BASE without a BASE2 arm: ident2 ~0.3 at the end]; stop + englog ~0.7.  Decision: l1a_summary.py summary; a BASE /
#   BASE2 drift band above MAX_BAND (default 0.10 = 10 %) in any decision metric -> INCONCLUSIVE (reference too noisy).  Every scenario is skipped (logged) when the arm's cap (ARM_CAP,
#   cut to the window) no longer holds its expected time.
# Default ~68 min of arms (~71 min outage, 72 % of WINDOW_S) + ~3 min production stop / restart (the plan may use at most PLAN_MAX_PCT 75 % of WINDOW_S: a
# real run refuses a larger plan, the dry run reports it); WINDOW_S (default 6000 s = 100 min, counted from
# production's stop): an arm that no longer fits is skipped (logged), at WINDOW_S - 4 min a watchdog ends the window,
# production comes back.  A guardian ends the window early (production back) on: a GPU above MAX_TEMP_C for HOT_S s,
# MemAvailable below MIN_AVAIL_GIB twice in a row, a GPU process that is not an engine of $R/Strata*, a power.limit
# change (no further arm starts either).  Never across 23:00 (the 3090s drop to 280 W): it refuses to start when
# the window's hard cap would end after LATEST_END (default 22:30) or a GPU's power.limit is not POWER_WANT (380) / the
# limits differ between GPUs.  Test servers run like production's unit (env -i + unit-like env + production's server
# STRATA_* + the arm's, LimitNOFILE 65536, GGUF page cache reclaimed after load) in strata-bench.scope (MemoryMax $MEMMAX).
# Safety (as window-decide2.sh): production is stopped only after it reports loaded and every GPU process is its engine;
# it is started again on EVERY exit path (EXIT trap, a SIGKILL of this script via the transient l1a-guard.service, and the
# timer l1a-restore.timer at WINDOW_S + 10 min); then checked healthy (8090/health ok + loaded, production.json unchanged,
# its engine running with split 12,25,37, strata.service's env / drop-ins unchanged = the tier fingerprint).  Nothing is
# sent to 8090 while production is stopped except the restore's health polls; every bench call goes to 127.0.0.1:8091
# (perf3_bench and l1a_switch_bench refuse 8090 themselves).  production.json, strata.service and its drop-ins are only
# read.  Start / end are posted to the AITalk hub thread 12.  It refuses to start while another window (any *-restore.timer
# / *-guard.service of the windows, a window-*.sh / deploy-*.sh, strata-bench.scope, a listener on 8091) is there; a dry
# run only reports that.
# Cost for users (go / no-go): the production stop drops the ~124 GiB RAM conversation cache; the SSD tier never restores
# images >= 160K: put the window into a low-load time.
#   ./window-l1a.sh --dry-run   # checks + configs (temp dir under linux/results/l1a-dryrun, removed) + the plan + self-tests;
#                               # no GPU work, no request to 8090 / 8091, no unit armed, nothing posted
#   The window runs ~70 min (default arms): start it DETACHED (it refuses otherwise; WINDOW_ATTACHED_OK=1 overrides):
#     systemctl --user reset-failed strata-window-l1a 2>/dev/null
#     systemd-run --user --unit=strata-window-l1a --collect -p KillMode=mixed -p TimeoutStopSec=1200 \
#         -p Environment=PATH=/usr/local/cuda-13.0/bin:/usr/local/bin:/usr/bin:/bin \
#         [--setenv=ARMS="BASE CANCEL BOTH BASE2" --setenv=SW_SIZES=64000,128000,160000 --setenv=SW_REPS=16 ...] \
#         /media/raid0/StrataQ38FN/linux/perf3/window-l1a.sh
#     journalctl --user -fu strata-window-l1a        # or: tail -f linux/results/l1a-window-*/window.log
#   (needs the user's GPU-window approval; coordinate with the docs/bench session first)
#   env: L1A_BUILD, ARMS, SCEN, PROD_SCEN, WINDOW_S, ARM_CAP, POWER_WANT (380 | any), LATEST_END (HH:MM | none), SW_SIZES, SW_CONVS,
#        SW_REPS, SW_A_TOK, SW_B_TOK, SW_B_AFTER, SW_PAUSE, SW_PC_SIZES, SW_PC_PAUSES, SW_PC_REPS, SW_PC_TOKENS, PLAN_MAX_PCT,
#        MIN_AVAIL_GIB, MAX_TEMP_C, HOT_S, SRV, BASE_GATE (1 | 0), BASE_GATE_CW_SIZE, BASE_GATE_CW_MIN_MS, BASE_GATE_MIN_N,
#        BASE_GATE_AGE_MAX_MS, MAX_BAND
#   results: linux/results/l1a-window-<timestamp>/ (window.log, summary.md (validity, switch tables, engine-log totals,
#            load table + drift band, identity, decision lines), sweep.jsonl, multiturn.jsonl,
#            <arm>/{config.json,arm.json,gate.json,power.csv,power-load.csv,marks.txt,ident.json,switch.json,engine.log,...})
set -u
R=/media/raid0/StrataQ38FN; L=$R/linux; C=$L/configs; P3=$L/perf3
URL=http://127.0.0.1:8090; TPORT=8091; PY=$R/Strata/.venv/bin/python
PB=/media/raid0/StrataQ38FN/linux/perf3/perf3_bench.py
DS=/media/raid0/StrataQ38FN/linux/perf3/decide_summary.py
SWB=/media/raid0/StrataQ38FN/linux/perf3/l1a_switch_bench.py
SUM=/media/raid0/StrataQ38FN/linux/perf3/l1a_summary.py
PROD_EXE_WANT=$R/Strata/engine/strata-212q50-p1pace-43299e95; PROD_EXE_SHA=43299e95
# the l1a build under test (L1A_BUILD): commit -> sha256 prefix of the installed binary, commits on 0783b1fc
L1A_BUILD=${L1A_BUILD:-ba7a7d32}
case $L1A_BUILD in
    c8548c2d) L1A_SHA=146060b1; L1A_NC=3 ;;          # the two switches + capture stopped / settle lines
    469a9ef4) L1A_SHA=6b0e487b; L1A_NC=4 ;;          # + age_ms, drop / discard / start_wait lines (logging only)
    5349bfa3) L1A_SHA=53d9b7a3; L1A_NC=5 ;;          # + age from the workers' release, discard bytes apart
    ba7a7d32) L1A_SHA=171cd433; L1A_NC=6 ;;          # + start_wait site=slot_chain, age_ms in the settle line
    *) echo "L1A_BUILD $L1A_BUILD unknown (c8548c2d 469a9ef4 5349bfa3 ba7a7d32)"; exit 2 ;;
esac
L1A_EXE=$R/Strata/engine/strata-212q50-l1a-$L1A_BUILD
L1A_TREE=$R/Strata-212q50-l1a; L1A_COMMIT=$L1A_BUILD; L1A_PARENT=0783b1fc
SRV=${SRV:-$R/Strata-143-win}; SRV_COMMIT=07322ee1                         # pinned copy of production's server 07322ee1
SPLIT_PROD=12,25,37
HUB=http://192.168.20.119:7420/api/threads/12/messages
DRY=0
while [ $# -gt 0 ]; do
    case $1 in
        --dry-run) DRY=1; shift ;;
        -h|--help) sed -n '2,/^set -u/p' "$0" | sed '$d'; exit 0 ;;
        *) echo "unknown argument $1 (--dry-run)"; exit 2 ;;
    esac
done
ARMS=${ARMS:-BASE CANCEL BASE2}
WINDOW_S=${WINDOW_S:-6000}; RESERVE=${RESERVE:-420}          # outage cap (stop -> restart), room kept for the restart
ARM_CAP=${ARM_CAP:-1800}                                     # per arm hard cap (s); expected times: arm_est
SRV_START_S=${SRV_START_S:-480}                               # a test server that has not loaded by then failed
MEMMAX=${MEMMAX:-224G}                                       # strata-bench.scope, as production's unit
POWER_WANT=${POWER_WANT:-380}                                # every GPU's power.limit at the start (W), or "any"
LATEST_END=${LATEST_END:-22:30}                              # the hard cap (+ restore) must end by then (23:00: 280 W)
MIN_AVAIL_GIB=${MIN_AVAIL_GIB:-24}; MAX_TEMP_C=${MAX_TEMP_C:-85}; HOT_S=${HOT_S:-120}   # guardian
SPLIT_MIN_FREE_MIB=${SPLIT_MIN_FREE_MIB:-1100}               # boot gate (logged: production's split, not strict)
CAPTURE_FLOOR_MIB=${CAPTURE_FLOOR_MIB:-900}                  # (strict arms only - none here; kept for gate_fix)
LOAD_FLOOR_MIB=${LOAD_FLOOR_MIB:-900}
KILL_GRACE=${KILL_GRACE:-150}                                # timeout -k 120 + bench_down: kept off BASE2's time
LEVELS=1,2,4,8,12                                            # bench_concurrency levels (12 = production's slots)
SCEN=${SCEN:-ident switch conc mt}                           # per arm, in this order (BASE without BASE2: + ident2)
PROD_SCEN=${PROD_SCEN:-ident conc}
SW_SIZES=${SW_SIZES:-64000,128000,160000,32000}; SW_CONVS=${SW_CONVS:-2}; SW_REPS=${SW_REPS:-20}
SW_A_TOK=${SW_A_TOK:-400}; SW_B_TOK=${SW_B_TOK:-32}; SW_B_AFTER=${SW_B_AFTER:-0.5}; SW_PAUSE=${SW_PAUSE:-2.0}
SW_PC_SIZES=${SW_PC_SIZES-64000,128000}; SW_PC_PAUSES=${SW_PC_PAUSES:-0.1,0.2,1.0}; SW_PC_REPS=${SW_PC_REPS:-3}; SW_PC_TOKENS=${SW_PC_TOKENS:-64}
SW_ARGS="--sizes $SW_SIZES --convs $SW_CONVS --reps $SW_REPS --a-tokens $SW_A_TOK --b-tokens $SW_B_TOK --b-after $SW_B_AFTER --pause $SW_PAUSE --pc-sizes=$SW_PC_SIZES --pc-pauses $SW_PC_PAUSES --pc-reps $SW_PC_REPS --pc-tokens $SW_PC_TOKENS"
PLAN_MAX_PCT=${PLAN_MAX_PCT:-75}                             # the plan (arms + stop/restart) may use at most this % of WINDOW_S
# the early abort gate after BASE (l1a_summary.py --base-gate; see the header) and the drift band cap of the decision
BASE_GATE=${BASE_GATE:-1}; BASE_GATE_CW_SIZE=${BASE_GATE_CW_SIZE:-128000}; BASE_GATE_CW_MIN_MS=${BASE_GATE_CW_MIN_MS:-100}
BASE_GATE_MIN_N=${BASE_GATE_MIN_N:-12}; BASE_GATE_AGE_MAX_MS=${BASE_GATE_AGE_MAX_MS:-50}; MAX_BAND=${MAX_BAND:-0.10}
GATE_ARGS="--gate-cw-size $BASE_GATE_CW_SIZE --gate-cw-min-ms $BASE_GATE_CW_MIN_MS --gate-min-n $BASE_GATE_MIN_N --gate-age-max-ms $BASE_GATE_AGE_MAX_MS"
SMIQ=index,power.limit,power.draw,temperature.gpu,clocks.sm,memory.used,memory.free,utilization.gpu,clocks_event_reasons.active
STAMP=$(date +%Y%m%d-%H%M%S); TAG=l1aw$(date +%m%d%H%M)      # TAG: prompt key (same for every arm) and label prefix
if [ "$DRY" = 1 ]; then mkdir -p "$L/results/l1a-dryrun"; OUT=$(mktemp -d "$L/results/l1a-dryrun/dry.XXXXXX"); else OUT=$L/results/l1a-window-$STAMP; fi
TIER=/media/raid0/strata-kvspill-bench/l1a                     # (other windows' tier dirs: never shared)
RUNIT=l1a-restore; GUNIT=l1a-guard
for v in $(compgen -e | grep '^STRATA_'); do unset "$v"; done   # nothing of ours from the calling shell
STOPPED=0; ARMED=0
trap 'echo "window aborted before production was stopped"; exit 1' INT TERM HUP
trap final EXIT

[ "$TPORT" != 8090 ] || { echo "the test port must never be 8090"; exit 1; }
log() { if [ -d "$OUT" ]; then echo "[$(date +%T)] $*" | tee -a "$OUT/window.log"; else echo "[$(date +%T)] $*"; fi; }
post() {   # AITalk hub thread 12, best effort (dry run: printed only)
    if [ "$DRY" = 1 ]; then echo "  [hub post, not sent] $(echo "$1" | head -c 300)"; return 0; fi
    python3 -I -c 'import json,sys;print(json.dumps({"sender":"Claude-Strata","content":sys.argv[1]}))' "$1" |
        curl -sS -m 10 -X POST -H 'Content-Type: application/json' --data-binary @- -o /dev/null "$HUB" 2>/dev/null || true; }
gpu_apps() { nvidia-smi --query-compute-apps=pid --format=csv,noheader; }
# the guardian's per-PID check (uses / extends $own; sets $why on a foreign process).  A PID once seen with exe
# under $OWN_EXE_PREFIX is ours for good: an engine that is ending keeps its PID ~30 s with an unreadable exe, and
# readlink -f then prints the path itself with rc 0 (window 2026-12-03 19:25: a false 'foreign GPU process')
OWN_EXE_PREFIX=${OWN_EXE_PREFIX:-$R/Strata}
gpu_pid_check() { local p=$1 e; case "$own" in *" $p "*) return 0 ;; esac
    e=$(readlink -f "/proc/$p/exe" 2>/dev/null); [ "$e" = "/proc/$p/exe" ] && e=
    case "$e" in "$OWN_EXE_PREFIX"*) own="$own$p "; return 0 ;; esac
    if [ -z "$e" ]; then sleep 2      # (gone meanwhile = an engine that ended; still there = another user / root)
        e=$(readlink -f "/proc/$p/exe" 2>/dev/null); [ "$e" = "/proc/$p/exe" ] && e=
        [ -z "$e" ] && ps -p "$p" > /dev/null 2>&1 && e="unreadable exe, user $(ps -o user= -p "$p" 2>/dev/null | tr -d ' '), $(ps -o comm= -p "$p" 2>/dev/null)"
    fi
    case "$e" in "$OWN_EXE_PREFIX"*) own="$own$p " ;; "") ;; *) why="foreign GPU process $p ($e)" ;; esac; }
vram() { nvidia-smi --query-gpu=index,memory.used,memory.free --format=csv,noheader | tr '\n' ';'; }
pwr() { nvidia-smi --query-gpu=index,power.limit,power.draw,temperature.gpu,clocks.sm,clocks_event_reasons.active --format=csv,noheader,nounits 2>/dev/null |
        awk -F', *' '{printf "G%s %s W limit / %s W / %s C / %s MHz / reasons %s; ", $1, $2, $3, $4, $5, $6}'; }
limits() { nvidia-smi --query-gpu=power.limit --format=csv,noheader,nounits 2>/dev/null |   # nothing unless 4 numeric readings
    LC_ALL=C awk '$1 ~ /^[0-9]+([.][0-9]+)?$/ {s = s sprintf("%d ", $1 + 0.5); n++} END {if (n == 4) printf "%s", s}'; }
# kills only engines of $R/Strata* (production is stopped when this runs)
free_gpus() { local i p e; for i in $(seq 45); do [ -z "$(gpu_apps)" ] && return 0; sleep 2; done
    for p in $(gpu_apps); do e=$(readlink -f "/proc/$p/exe" 2>/dev/null)
        case "$e" in "$R"/Strata*) kill "$p" ;; esac; done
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
        --timer-property=AccuracySec=1s /bin/sh -c 'systemctl --user stop strata-bench.scope; systemctl --user start strata.service' \
        && systemctl --user is-active -q "$RUNIT.timer"; }
disarm_guard() { systemctl --user stop "$GUNIT.service" 2>/dev/null; systemctl --user reset-failed "$GUNIT.service" 2>/dev/null; }
arm_guard() {   # restores production within seconds when this script dies without its EXIT trap (SIGKILL, OOM kill)
    disarm_guard
    systemd-run --user --quiet --collect --unit="$GUNIT" /bin/sh -c 'tail --pid="$1" -f /dev/null
        g=$(cat "$2" 2>/dev/null); [ -n "$g" ] && [ "$(ps -o comm= -p "$g" 2>/dev/null)" = timeout ] && /bin/kill -s KILL -- "-$g"
        systemctl --user stop strata-bench.scope; systemctl --user start strata.service' sh "$$" "$OUT/step.pgid" || return 1
    sleep 2; systemctl --user is-active -q "$GUNIT.service"; }
# unit_fp: strata.service's env + drop-in files (the SSD tier's fingerprint inputs besides the binary / config)
unit_fp() { { systemctl --user show strata.service -p Environment -p DropInPaths --value 2>/dev/null
              # ExecStart: only path + argv (its value also carries start_time / pid, which change on every restart)
              systemctl --user show strata.service -p ExecStart --value 2>/dev/null | grep -oE '(path|argv\[\])=[^;}]*'
              for f in $(systemctl --user show strata.service -p DropInPaths --value 2>/dev/null); do cat "$f" 2>/dev/null; done; } | sha256sum | cut -c1-16; }

STEP_PID=; WD=; GD=; BACK_DONE=0; T0=$(date +%s); PROD_HEALTH=unknown; DONE_ARMS=; STEP_KEEP=0; LIM0=
# back: production again (idempotent; every exit path), then checked healthy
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
    log "window done after $(( ($(date +%s) - T0) / 60 )) min of production outage"; }
final() {
    if [ "$STOPPED" != 1 ]; then     # production was never stopped: only undo what this run armed
        if [ "$ARMED" = 1 ]; then disarm_restore; disarm_guard; echo "$RUNIT.timer / $GUNIT.service disarmed (production was not stopped)"; fi
        [ "$DRY" = 1 ] && rm -rf -- "$OUT"
        return 0; fi
    back
    summarize
    local v; v=$( { grep -E '\[prod\] ==>' "$OUT/window.log"; grep -E '^==> (decide|drift band|identity [A-Z0-9]+ vs|identity self-check)|^==> validity .*INVALID' "$OUT/summary.md"
                    grep -E 'step [^ ]+: (SKIP|TIMEOUT)|did not load|POWER LIMIT|guardian:|BASE gate failed' "$OUT/window.log"; } 2>/dev/null |
                  sed 's/^\[[0-9:]*\] *//' | cut -c1-220 | head -30)
    post "**GPU-Messfenster l1a (Switch solo->batch: STRATA_PARK_CKPT_CANCEL / STRATA_PARK_FREE_DEFER auf $(basename "$L1A_EXE")) beendet ($(date +%H:%M)), Produktion: $(systemctl --user is-active strata.service), Health: $PROD_HEALTH.** Ergebnisse: $OUT/summary.md
\`\`\`
${v:-keine Urteilszeilen - siehe $OUT/window.log}
\`\`\`"; }
on_sig() { log "window aborted: ${1:-signal}$([ -s "$OUT/abort.reason" ] && echo " ($(cat "$OUT/abort.reason"))")"; exit 130; }    # -> EXIT trap -> final (back + summary)
left() { echo $(( T0 + WINDOW_S - RESERVE - $(date +%s) )); }
# step <name> <expected s> <cap s> <cmd...>: skipped when the expected time (+ STEP_KEEP, the time kept for BASE2) no
# longer fits; the cap is cut to what is left; output -> $OUT/<name>.txt, its '==>' lines into window.log.  The step
# gets ARM_DEADLINE (epoch): arm_run skips a scenario that would not end before it.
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
    grep -aE '^==>' "$OUT/$name.txt" | cut -c1-700 | sed "s/^/    [$name] /" | tee -a "$OUT/window.log" >/dev/null
    log "step $name: exit $rc"
    bench_down "$name"
    case $name in arm_*) rm -rf -- "${TIER:?}/${name#arm_}" ;; esac   # the arm's spill files: not kept until the end
    return $rc; }

# ---- the plan of one arm (main shell and step shell) ---------------------------------------------------------------------
inl() { case " $2 " in *" $1 "*) return 0 ;; esac; return 1; }
# arm_scen <arm>: its scenarios in order; sc_est / sc_cap <scenario>: expected / cap (s)
arm_scen() { local a=$1 s=$SCEN
    [ "$a" = PROD ] && s=$PROD_SCEN
    [ "$a" = BASE ] && case " $RUN_ARMS " in *" BASE2 "*) ;; *) s="$s ident2" ;; esac   # (the base's self-consistency without BASE2)
    echo $s; }
sc_est() { case $1 in ident|ident2) echo 25 ;; conc) echo 105 ;; mt) echo 105 ;; switch) echo "$SW_EST" ;; *) echo 60 ;; esac; }
sc_cap() { case $1 in ident|ident2) echo 240 ;; conc) echo 600 ;; mt) echo 600 ;; switch) echo $(( SW_EST * 2 )) ;; *) echo 300 ;; esac; }
T_BOOT=${T_BOOT:-120}; T_END=${T_END:-45}                    # server start + gate; englog + stop (decide2: 80-81 s boot)
arm_est() { local t=$(( T_BOOT + T_END + 5 )) s; for s in $(arm_scen "$1"); do t=$(( t + $(sc_est "$s") )); done; echo $t; }
# sc_rest <arm> <scenario>: the expected seconds of the arm's scenarios after <scenario> (kept free by sc_run)
sc_rest() { local t=0 y seen=0; for y in $(arm_scen "$1"); do [ "$seen" = 1 ] && t=$(( t + $(sc_est "$y") )); [ "$y" = "$2" ] && seen=1; done; echo $t; }

# ---- what one arm runs (exported: step runs it under timeout through bash -c) ------------------------------------------
tup() { curl -s -m 3 "http://127.0.0.1:$TPORT/health" | grep -q '"loaded": *true'; }
bench_cg() { local cg; cg=$(systemctl --user show -p ControlGroup --value strata-bench.scope 2>/dev/null); [ -n "$cg" ] && echo "/sys/fs/cgroup$cg"; }
rss_peak() { local cg; cg=$(bench_cg)   # "<memory.peak> / <memory.current>" GiB
    if [ -n "$cg" ] && [ -r "$cg/memory.peak" ]; then
        echo "$(awk '{printf "%.2f", $1 / 1073741824}' "$cg/memory.peak") / $(awk '{printf "%.2f", $1 / 1073741824}' "$cg/memory.current")"
    else echo "?"; fi; }
# the GGUF expert pages out of the scope's page cache once loaded (what strata-reclaim.service does for production's unit)
bench_reclaim() { local cg k=$((8 << 30)) st=$((8 << 30)) f0 f a n; cg=$(bench_cg) || return 0; [ -f "$cg/memory.reclaim" ] || return 0
    fl() { awk '/^(active|inactive)_file /{s+=$2} END{print s+0}' "$cg/memory.stat"; }
    f0=$(fl); for n in $(seq 16); do f=$(fl); [ "$f" -le "$k" ] && break; a=$((f - k)); [ "$a" -gt "$st" ] && a=$st
        echo "$a" > "$cg/memory.reclaim" 2>/dev/null; done
    echo "file LRU $((f0 >> 30)) -> $(( $(fl) >> 30 )) GiB"; }
# smi_rows <phase>: one power.csv row per GPU (epoch,phase,idx,limit_w,draw_w,temp_c,sm_mhz,mem_used_mib,mem_free_mib,
# util_pct,clocks_event_reasons) - decide_summary power() / l1a_summary validity read them
smi_rows() { local t; t=$(date +%s)
    nvidia-smi --query-gpu="$SMIQ" --format=csv,noheader,nounits 2>/dev/null | tr -d ' ' | sed "s/^/$t,$1,/"; }
# mark <arm> <phase>: the phase into marks.txt (the sampler tags its rows with it) + a power sample right away
mark() { echo "$(date +%s) $2" >> "$OUT/$1/marks.txt"; smi_rows "$2" >> "$OUT/$1/power.csv"; }
# gate_fix <arm> <gate.json> <loaded 0|1> <want 4 lanes 0|1> <capture floor MiB, 0 = none> <load floor MiB, 0 = none>
#          <power-load.csv>: what decide_summary gate does not check, added to gate.json (written FAIL when missing);
# load_min (per GPU, the load phase's lowest free MiB) is always recorded; one '==>' line when it changes the verdict
gate_fix() { python3 - "$@" <<'PYEOF'
import csv, json, sys
arm, p, up, lanes4, floor, lfloor, plc = sys.argv[1], sys.argv[2], sys.argv[3] == "1", sys.argv[4] == "1", int(sys.argv[5]), int(sys.argv[6]), sys.argv[7]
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
if lanes4 and (not g.get("lanes") or g["lanes"][0] != 4):
    add.append(f"spec lanes {g.get('lanes')} (want 4)")
cm = g.get("capture_min")
if floor and cm is not None and cm < floor:
    add.append(f"lowest graph-capture line {cm} MiB < {floor}")
if lfloor and up:
    low = [f"G{i} {v}" for i, v in sorted(lm.items()) if v < lfloor]
    if not lm:
        add.append("no load-phase VRAM samples (power-load.csv)")
    elif low:
        add.append(f"load-phase min free below {lfloor} MiB: {', '.join(low)}")
if add:
    why += add; g["verdict"] = "FAIL"; g["gate_fix"] = add
    print(f"==> {arm}: gate amended: {'; '.join(add)} FAIL")
json.dump(g, open(p, "w"), indent=1)
PYEOF
}
# srv_up <arm>: the arm's server (its checkout, production's server env + the arm's) in strata-bench.scope on 127.0.0.1:$TPORT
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
# fits <s>: the arm's cap (ARM_DEADLINE from step) still holds <s> seconds
fits() { [ $(( ${ARM_DEADLINE:-0} - $(date +%s) )) -ge "$1" ]; }
# sc_run <arm> <scenario> [<s kept for the later scenarios>]: one scenario under its cap (cut to the arm's deadline less
# the expected time of the scenarios after it, at least 60 s: a slow switch block does not eat conc / mt); its '==>' lines out
sc_run() { local a=$1 s=$2 d=$OUT/$1 u=http://127.0.0.1:$TPORT cap e X=() rc=0 keep=${3:-0} room
    cap=$(sc_cap "$s"); room=$(( ARM_DEADLINE - $(date +%s) - keep )); [ "$room" -lt 60 ] && room=60
    [ $(( ARM_DEADLINE - $(date +%s) )) -lt "$room" ] && room=$(( ARM_DEADLINE - $(date +%s) ))
    [ "$room" -lt "$cap" ] && cap=$room
    local B=("$PY" -I "$PB" --url "$u" --run-id "$TAG" --label "$a" --engine-log "$d/engine.log" --server-log "$d/server.out")
    local BC=("$PY" -I -B "$L/bench_concurrency.py" --url "$u" --temperature 0)
    case $s in
        ident|ident2) X=("${B[@]}" ident --out "$d/$s.json") ;;
        conc) X=("${BC[@]}" --label "$TAG-$a-conc" --levels "$LEVELS" --rounds 2 --max-tok 512 --prompt-tok 100 --out "$OUT/sweep.jsonl") ;;
        mt) X=("$PY" -I -B "$L/bench_multiturn.py" --url "$u" --users 16 --turns 3 --doc 8000 --temperature 0 --label "$TAG-$a-mt" --out "$OUT/multiturn.jsonl") ;;
        switch) X=("$PY" -I -B "$SWB" run --url "$u" --run-id "$TAG" --label "$a" --engine-log "$d/engine.log" --out "$d/switch.json" \
                   --deadline "$(( $(date +%s) + cap - 5 ))" $SW_ARGS) ;;      # (it stops itself before its cap: rc 0)
        *) echo "==> $a $s: unknown scenario FAIL"; return 1 ;;
    esac
    timeout -s INT -k 30 "$cap" "${X[@]}" > "$d/$s.txt" 2>&1 \
        || { e=$?; rc=$e; echo "==> $a $s: exit $e$([ $e = 124 ] && echo " (timeout ${cap} s; partial results kept)") (see $d/$s.txt) FAIL"; }
    case $s in
        conc) grep -aE '^ +[0-9]+ ' "$d/$s.txt" | awk -v a="$a" -v s="$s" '{printf "==> %s %s: users %s ok %s agg out %s TTFT p50/p95/max %s/%s/%s dec p50 %s steady %s INFO\n", a, s, $1, $2, $4, $7, $8, $9, $5, $12}' ;;
        mt) grep -a '^wall ' "$d/$s.txt" | sed "s/^/==> $a mt: /; s/\$/ INFO/" ;;
        *) grep -a '^==>' "$d/$s.txt" | sed "s/^==> /==> $a $s: /" ;;
    esac
    return $rc; }
arm_run() { local a=$1 d=$OUT/$1 rc=0 s x up=1 strict=0 lanes4=0 SP= est
    [ -e "$d/gate_strict" ] && strict=1; [ "$strict" = 1 ] && lanes4=1
    mark "$a" boot
    # sampler from the server start on: boot -> power-load.csv every 5 s; after the gate -> power.csv every 30 s
    ( while :; do ph=$(tail -1 "$d/marks.txt" 2>/dev/null | cut -d' ' -f2)
        if [ "$ph" = boot ]; then smi_rows load >> "$d/power-load.csv"; sleep 5
        else smi_rows "$ph" >> "$d/power.csv"; sleep 30; fi; done ) &
    SP=$!; trap 'kill '"$SP"' 2>/dev/null' EXIT
    srv_up "$a" || up=0
    "$PY" -I "$DS" gate --log "$d/engine.log" --arm "$a" --split "$(cat "$d/split")" --min-free "$SPLIT_MIN_FREE_MIB" --out "$d/gate.json"
    gate_fix "$a" "$d/gate.json" "$up" "$lanes4" "$([ "$strict" = 1 ] && echo "$CAPTURE_FLOOR_MIB" || echo 0)" \
        "$([ "$strict" = 1 ] && echo "$LOAD_FLOOR_MIB" || echo 0)" "$d/power-load.csv"
    x=$(python3 -c 'import json,sys; g=json.load(open(sys.argv[1])); lm=g.get("load_min") or []
print(" ".join(f"G{i} {v}" for i, v in enumerate(lm)) or "none", "/ lowest capture line", g.get("capture_min"), "MiB / free loaded", "/".join(str(v) for v in g.get("free_loaded") or []))' "$d/gate.json" 2>/dev/null)
    echo "==> $a: load-phase min VRAM free MiB per GPU (power-load.csv, 5 s): ${x:-?} INFO"
    if [ "$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("verdict"))' "$d/gate.json" 2>/dev/null)" != PASS ]; then
        if [ "$up" = 0 ]; then
            echo "==> $a: the server / engine did not load: not measured (gate.json FAIL) FAIL"
            mark "$a" end; sleep 2; systemctl --user stop strata-bench.scope; return 1
        elif [ "$strict" = 1 ]; then
            echo "==> $a: boot gate failed: not measured FAIL"
            mark "$a" end; sleep 2; systemctl --user stop strata-bench.scope; return 3
        fi
        echo "==> $a: boot gate failed on production's split: logged only, the arm is measured WARN"
    fi
    # the switches this arm runs with, as the engine saw them (the l1a binary logs nothing at start: the env is the proof)
    x=$(tr '\0' '\n' < "/proc/$(pgrep -f "$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["exe"])' "$d/config.json")" | head -1)/environ" 2>/dev/null | grep -E '^STRATA_PARK_(CKPT_CANCEL|FREE_DEFER|CAPTURE)=' | tr '\n' ' ')
    echo "==> $a: engine env: ${x:-not readable} INFO"
    echo "==> $a: temperatures at the start (C) $(nvidia-smi --query-gpu=index,temperature.gpu,clocks.sm --format=csv,noheader,nounits 2>/dev/null | awk -F', *' '{printf "G%s %s C %s MHz; ", $1, $2, $3}') INFO"
    mark "$a" warm
    timeout -s INT -k 30 180 "$PY" -I "$PB" --url "http://127.0.0.1:$TPORT" --run-id "$TAG" --label "$a" warm --out "$d/warm.json" > "$d/warm.txt" 2>&1 \
        || { x=$?; rc=1; echo "==> $a warm: exit $x$([ $x = 124 ] && echo ' (timeout 180 s)') (see $d/warm.txt) FAIL"; }
    grep -a '^==>' "$d/warm.txt"
    for s in $(arm_scen "$a"); do
        est=$(sc_est "$s"); [ "$s" = switch ] && est=$(( est / 2 ))   # (switch: stops cleanly at its deadline)
        if ! fits $(( est + 15 )); then
            echo "==> $a $s: SKIP (needs ~$est s, $(( ARM_DEADLINE - $(date +%s) )) s left in the arm's cap) WARN"; echo "$s" >> "$d/skipped"; continue; fi
        tup || { echo "==> $a: the test server is gone before $s FAIL"; rc=1; break; }
        mark "$a" "$s"
        sc_run "$a" "$s" "$(sc_rest "$a" "$s")" || rc=1
    done
    mark "$a" end; kill "$SP" 2>/dev/null
    # one power limit per arm; throttle reasons (clocks_event_reasons.active: 0x4 SW power cap, 0x8 HW slowdown, 0x20 SW
    # thermal, 0x40 HW thermal, 0x80 HW power brake) over the measured rows; temperatures / SM clocks per GPU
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
    "$PY" -I "$PB" englog --engine-log "$d/engine.log" --server-log "$d/server.out" --out "$d/englog.json" | sed "s/^==> /==> $a /" | cut -c1-500
    echo "==> $a: l1a lines: $(grep -ac 'capture stopped; cancel_wait_ms=' "$d/engine.log") capture stopped ($(grep -ac 'cut=[1-9]' "$d/engine.log") cut, ckpt_cancel=1 in $(grep -ac 'ckpt_cancel=1' "$d/engine.log")), $(grep -ac 'settle_wait_ms=' "$d/engine.log") settle, $(grep -ac 'park threads: start_wait_ms=' "$d/engine.log") start_wait, $(grep -ac 'conversation cache: discard_ms=' "$d/engine.log") discard, $(grep -ac 'capture dropped; drop_wait_ms=' "$d/engine.log") dropped INFO"
    echo "==> $a: memory peak / now $(cat "$d/rss.txt") GiB, engine log $d/engine.log INFO"
    return $rc; }
export -f tup bench_cg rss_peak bench_reclaim smi_rows mark gate_fix srv_up arm_run sc_run fits inl arm_scen sc_est sc_cap sc_rest
export PY PB DS SWB L OUT TIER TPORT TAG MEMMAX PROD_LIMITS LEVELS SPLIT_MIN_FREE_MIB SMIQ SRV_START_S SCEN PROD_SCEN \
    CAPTURE_FLOOR_MIB LOAD_FLOOR_MIB SW_ARGS SW_EST RUN_ARMS

# ---- after the window (no GPU, production serving again): identity, tables -------------------------------------------------
summarize() { local a
    for a in $DONE_ARMS; do [ "$a" = BASE ] && continue; [ -d "$OUT/$a" ] || continue
        "$PY" -I "$L/compare_replies.py" "$OUT/sweep.requests.jsonl" "$TAG-BASE-conc" "$TAG-$a-conc" > "$OUT/$a/conc-ident.txt" 2>&1
        echo $? > "$OUT/$a/conc-ident.rc"
        "$PY" -I "$L/compare_replies.py" "$OUT/sweep.requests.jsonl" "$TAG-BASE-conc" "$TAG-$a-conc" --users 1 > "$OUT/$a/conc-ident-c1.txt" 2>&1
        echo $? > "$OUT/$a/conc-ident-c1.rc"; done
    # --planned: the arms this window planned; --arms: the ones that ran.  A planned BASE2 the window did not reach
    # (an abort after CANCEL) makes the decision INCONCLUSIVE instead of rating CANCEL against BASE alone
    "$PY" -I -B "$SUM" summary --dir "$OUT" --arms "$DONE_ARMS" --planned "$RUN_ARMS" --max-band "$MAX_BAND" \
        --sizes "$(case " $SCEN " in *" switch "*) echo "$SW_SIZES" ;; esac)" --base BASE --tag "$TAG" > "$OUT/summary.md" 2>&1 \
        || log "l1a_summary failed (see $OUT/summary.md)"
    { echo; echo "Limits of this window: each arm starts a fresh test server with an empty tier dir; the switch scenario warms only its own conversations, so the cache is far from production's RAM floor (fits decisions differ); switch A / B replies depend on when B joins (INFO); PROD (if run) has no l1a log lines."; } >> "$OUT/summary.md"
    tee -a "$OUT/window.log" < "$OUT/summary.md" > /dev/null
    grep -E '^==> (decide|drift band|identity|validity)' "$OUT/summary.md" | sed 's/^/    /' | tee -a "$OUT/window.log"
    log "summary: $OUT/summary.md"; }

# base_gate_check: after BASE (Fable-5.2 #23058) - does BASE's switch block show the term?  0 = go on; 1 = stop measuring
# (the caller breaks the arm loop; exit -> EXIT trap -> final -> back: the normal restore path, then the summary, whose
# not-run arms make every decision INCONCLUSIVE).  An erroring check counts as failed (fail closed: production back).
base_gate_check() { local out rc why
    if [ "$BASE_GATE" != 1 ] || ! inl switch "$SCEN"; then log "BASE gate: off (BASE_GATE=$BASE_GATE, SCEN $SCEN)"; return 0; fi
    out=$(timeout 120 "$PY" -I -B "$SUM" --base-gate "$OUT/BASE" $GATE_ARGS 2>&1); rc=$?
    echo "$out" > "$OUT/base-gate.txt"
    log "    [gate] $(echo "$out" | grep -a '^==> BASE gate' | head -1 | cut -c1-700)"
    [ $rc = 0 ] && return 0
    why=$(echo "$out" | sed -n 's/^why: //p' | head -1)
    { [ $rc = 1 ] && [ -n "$why" ]; } || why="gate check error (rc $rc): $(echo "$out" | tail -1 | cut -c1-200)"
    echo "BASE gate failed: $why" > "$OUT/abort.reason"
    log "BASE gate failed: $why - stopping the measurement now ($(echo " $RUN_ARMS " | sed 's/ BASE / /; s/^ *//; s/ *$//') not run); production comes back through the normal restore path"
    post "BASE gate failed: $why - GPU-Messfenster l1a bricht nach BASE ab (die Arme danach entfallen), Produktion startet jetzt wieder."
    return 1; }

# ---- prep (no GPU; production keeps serving) ------------------------------------------------------------------------------
CONFLICT=
refuse() { if [ "$DRY" = 1 ]; then CONFLICT="${CONFLICT}$1; "; else echo "$1"; exit 1; fi; }   # a dry run only reports
PRODSRC=$(readlink -f "$C/production.json")
cfg_exe() { python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['exe'])" "$1"; }
for f in "$PB" "$DS" "$SWB" "$SUM" "$L/bench_concurrency.py" "$L/bench_multiturn.py" "$L/compare_replies.py" \
         "$PRODSRC" "$L1A_EXE" "$SRV/serve/server.py"; do
    [ -e "$f" ] || { echo "missing $f"; exit 1; }; done
PEXE=$(cfg_exe "$PRODSRC")
[ "$PEXE" = "$PROD_EXE_WANT" ] || { echo "production.json's exe is $PEXE, not $PROD_EXE_WANT: production changed since the l1a build - the arms (production.json + changes) would not be what this window expects"; exit 1; }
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
if e.get("STRATA_PARK_CAPTURE") != "1":
    bad.append("STRATA_PARK_CAPTURE is not 1: the background capture the switches act on does not run")
for k in ("STRATA_PARK_CKPT_CANCEL", "STRATA_PARK_FREE_DEFER"):
    if k in e:
        bad.append(f"{k} already in production.json's env: BASE would not be 'both off'")
if "--prompt-cache" not in c["args"]:
    bad.append("no --prompt-cache in args: no checkpoint chain to copy")
if bad:
    sys.exit("production.json: " + "; ".join(bad))
PYEOF
[ -x "$L1A_EXE" ] || { echo "$L1A_EXE is not executable"; exit 1; }
EXE_SHA=$(sha256sum "$L1A_EXE" | cut -c1-8); [ "$EXE_SHA" = "$L1A_SHA" ] || { echo "$L1A_EXE sha256 $EXE_SHA, expected $L1A_SHA (rebuilt / replaced?)"; exit 1; }
for k in STRATA_PARK_CKPT_CANCEL STRATA_PARK_FREE_DEFER "cancel_wait_ms=" "settle_wait_ms=" "ckpt_cancel=" STRATA_PARK_CAPTURE; do
    grep -qa "$k" "$L1A_EXE" || { echo "$L1A_EXE lacks '$k'"; exit 1; }; done
grep -qa "cancel_wait_ms=" "$PEXE" && { echo "production's engine already logs cancel_wait_ms: not the expected production binary"; exit 1; }
TREE_NOTE="$L1A_TREE @$(git -C "$L1A_TREE" rev-parse --short=8 HEAD 2>/dev/null)"
git -C "$L1A_TREE" merge-base --is-ancestor "$L1A_PARENT" "$L1A_COMMIT" 2>/dev/null || { echo "$L1A_TREE: $L1A_COMMIT does not sit on $L1A_PARENT (production's source)"; exit 1; }
[ "$(git -C "$L1A_TREE" rev-list --count "$L1A_PARENT..$L1A_COMMIT" 2>/dev/null)" = "$L1A_NC" ] || TREE_NOTE="$TREE_NOTE (WARN: not $L1A_NC commits $L1A_PARENT..$L1A_COMMIT)"
[ "$(git -C "$L1A_TREE" rev-parse --short=8 HEAD 2>/dev/null)" = "$L1A_COMMIT" ] || TREE_NOTE="$TREE_NOTE (note: HEAD is not $L1A_COMMIT: $(git -C "$L1A_TREE" log --oneline "$L1A_COMMIT..HEAD" 2>/dev/null | wc -l) commit(s) later - L1A_BUILD picks the build)"
[ -e "$L1A_TREE/build/strata" ] && { [ "$(sha256sum "$L1A_TREE/build/strata" | cut -c1-8)" = "$L1A_SHA" ] && TREE_NOTE="$TREE_NOTE, build/strata = the installed binary" || TREE_NOTE="$TREE_NOTE (WARN: build/strata differs from the installed binary - rebuilt since?)"; }
git -C "$SRV" diff --quiet HEAD -- serve || { echo "$SRV has uncommitted changes under serve/: the server is not HEAD"; exit 1; }
[ -z "$(git -C "$SRV" status --porcelain --untracked-files=all -- serve)" ] || { echo "$SRV has untracked / unstaged files under serve/"; exit 1; }
"$PY" -I -c 'import ast,sys; ast.parse(open(sys.argv[1]).read(), sys.argv[1])' "$SRV/serve/server.py" || { echo "$SRV/serve/server.py does not parse"; exit 1; }
SRV_HEAD=$(git -C "$SRV" rev-parse --short=8 HEAD)
[ "$SRV_HEAD" = "$SRV_COMMIT" ] || { echo "$SRV is at $SRV_HEAD, not production's server $SRV_COMMIT"; exit 1; }
PSRV=$(systemctl --user show strata.service -p WorkingDirectory --value 2>/dev/null)
grep -q STRATA_YIELD_BY_EST "$SRV/serve/server.py" || { echo "$SRV/serve/server.py lacks STRATA_YIELD_BY_EST"; exit 1; }
for f in "$L/bench_concurrency.py" "$L/bench_multiturn.py" "$L/compare_replies.py" "$PB" "$DS" "$SUM"; do
    "$PY" -I -B "$f" --help > /dev/null 2>&1 || { echo "$f does not load"; exit 1; }; done
"$PY" -I -B "$SWB" --help > /dev/null 2>&1 || { echo "$SWB does not load"; exit 1; }
SW_EST=$("$PY" -I -B "$SWB" --estimate $SW_ARGS) || { echo "SW_* parameters rejected by $SWB: $SW_ARGS"; exit 1; }
[ "$SW_REPS" -ge 20 ] 2>/dev/null || echo "note: SW_REPS $SW_REPS < 20 switches per size (the plan asks for >= 20)"
for s in $SCEN $PROD_SCEN; do case $s in ident|conc|mt|switch) ;; *) echo "SCEN / PROD_SCEN: unknown scenario $s (ident conc mt switch)"; exit 1 ;; esac; done
# the BASE gate: its thresholds parse (a gate that cannot run would end the window after BASE) and its size is measured
case $BASE_GATE in 0|1) ;; *) echo "BASE_GATE $BASE_GATE: 1 (default) or 0"; exit 1 ;; esac
"$PY" -I -B "$SUM" --base-gate /nonexistent-l1a-gate $GATE_ARGS > /dev/null 2>&1; [ $? = 1 ] || { echo "BASE_GATE_* thresholds rejected by $SUM: $GATE_ARGS"; exit 1; }
"$PY" -I -B -c 'import math, sys; v = float(sys.argv[1]); (math.isfinite(v) and v > 0) or sys.exit(1)' "$MAX_BAND" 2>/dev/null || { echo "MAX_BAND $MAX_BAND: a finite number > 0 (0.10 = 10 %)"; exit 1; }
if [ "$BASE_GATE" = 1 ] && inl switch "$SCEN"; then
    case ",$SW_SIZES," in *",$BASE_GATE_CW_SIZE,"*) ;; *) echo "BASE_GATE_CW_SIZE $BASE_GATE_CW_SIZE is not in SW_SIZES $SW_SIZES: the BASE gate would always fail"; exit 1 ;; esac
fi
# another window / bench: a real run refuses, a dry run reports.  Port 8091 is checked by its listening socket only (ss):
# nothing is sent to it
ss -Hltn "sport = :$TPORT" 2>/dev/null | grep -q . && refuse "port $TPORT has a listener ($(ss -Hltnp "sport = :$TPORT" 2>/dev/null | head -1 | tr -s ' ' | cut -c1-120)): the test servers need it"
systemctl --user is-active -q strata-bench.scope && refuse "strata-bench.scope is active: another bench is running"
for u in "$RUNIT.timer" "$GUNIT.service" decide-restore.timer decide-guard.service decide2-restore.timer decide2-guard.service \
         p0-restore.timer p0-guard.service perf3-restore.timer perf3-guard.service borrow-restore.timer borrow-guard.service; do
    systemctl --user is-active -q "$u" && refuse "$u is active: another window"; done
for u in $(systemctl --user list-units --state=active --plain --no-legend 'strata-window*' '*-restore.timer' '*-guard.service' 2>/dev/null | awk '{print $1}'); do
    # (the own service unit, and the timer that started it, if any: strata-window-l1a.timer for strata-window-l1a.service)
    MYU=$(sed -n 's#.*/##p' /proc/$$/cgroup | head -1)
    case $u in "$RUNIT.timer"|"$GUNIT.service") ;; *) [ "$u" = "$MYU" ] || [ "$u" = "${MYU%.service}.timer" ] || refuse "$u is active: another window" ;; esac; done
MYPG=$(ps -o pgid= -p $$ | tr -d ' '); ANC=" $$ "; p=$$
while p=$(ps -o ppid= -p "$p" 2>/dev/null | tr -d ' '); [ -n "$p" ] && [ "$p" -gt 1 ]; do ANC="$ANC$p "; done
OTHER=$(ps -eo pid=,pgid=,args= | awk -v pg="$MYPG" -v anc="$ANC" '$2 != pg && index(anc, " " $1 " ") == 0 && $0 ~ /(window|deploy)-[A-Za-z0-9_-]+[.]sh/ {print $1}' | tr '\n' ' ')
[ -n "$OTHER" ] && refuse "another window / deploy script runs (PIDs $OTHER): not starting"
# the power limit: one level for every GPU and every arm
LIM0=$(limits)
[ "$(echo $LIM0 | wc -w)" = 4 ] || { echo "power limits '$LIM0': not 4 GPUs"; exit 1; }
[ "$(echo $LIM0 | tr ' ' '\n' | sort -u | wc -l)" = 1 ] || { echo "power limits differ between the GPUs ('$LIM0' W): not starting"; exit 1; }
if [ "$POWER_WANT" != any ]; then
    for w in $LIM0; do [ "$w" = "$POWER_WANT" ] || { echo "power limits are '$LIM0' W, not $POWER_WANT on every GPU (night mode? POWER_WANT=any to run anyway)"; exit 1; }; done
fi
# never across 23:00: the hard cap + the restore must end by LATEST_END
if [ "$LATEST_END" != none ]; then
    END_TS=$(( $(date +%s) + WINDOW_S + 600 )); LIM_TS=$(date -d "today $LATEST_END" +%s)
    [ "$(date +%H%M)" -lt 0700 ] && LIM_TS=$(date -d "today 00:00" +%s)     # (00:00-07:00: night limits; the power check refuses too)
    [ "$END_TS" -le "$LIM_TS" ] || refuse "the window's hard cap + restore would end at $(date -d "@$END_TS" +%H:%M), after $LATEST_END (night power limit at 23:00): start earlier or set WINDOW_S lower"
fi
MEMAV=$(awk '/^MemAvailable:/ {printf "%d", $2 / 1048576}' /proc/meminfo)
# production's server env (the drop-ins' STRATA_* keys, read now): every test server gets it
SRVENV=$(systemctl --user show strata.service -p Environment --value | tr ' ' '\n' | grep '^STRATA_' | tr '\n' ' ')
for k in STRATA_ADMIT_BY_NEW STRATA_YIELD_SHORT STRATA_YIELD_MIN_LEFT STRATA_YIELDS_MAX STRATA_ADMIT_SHORT_FIRST STRATA_YIELD_BY_EST; do
    case " $SRVENV " in *" $k="*) ;; *) echo "production's server env lacks $k (drop-ins changed?): $SRVENV"; exit 1 ;; esac; done
case " $SRVENV " in *" STRATA_PARK_CKPT_CANCEL="*|*" STRATA_PARK_FREE_DEFER="*) echo "production's unit env sets an l1a switch: $SRVENV"; exit 1 ;; esac
PRODCFG_SHA=$(sha256sum "$PRODSRC" | cut -c1-16); PROD_SHA=$(sha256sum "$PEXE" | cut -c1-16); UNIT_FP=$(unit_fp)
PMAIN=$(systemctl --user show -p MainPID --value strata.service 2>/dev/null)
PROD_LIMITS=$(awk '/^Max open files|^Max locked memory/ {print $(NF-2)}' "/proc/${PMAIN:-0}/limits" 2>/dev/null | tr '\n' ' ')
PROD_LIMITS=${PROD_LIMITS:-"? ? "}
DETACHED=
grep -qE '/strata-window-[^/]*[.]service$' /proc/$$/cgroup 2>/dev/null && DETACHED="unit $(sed -n 's#.*/##p' /proc/$$/cgroup | head -1)"
[ -z "$DETACHED" ] && [ $(( 0x$(awk '/^SigIgn:/ {print $2}' /proc/$$/status) & 1 )) = 1 ] && DETACHED="nohup (SIGHUP ignored)"
if [ -z "$DETACHED" ]; then
    if [ "${WINDOW_ATTACHED_OK:-0}" = 1 ]; then DETACHED="attached (WINDOW_ATTACHED_OK=1)"
    elif [ "$DRY" != 1 ]; then echo "not detached: start it with systemd-run --user --unit=strata-window-l1a ... (see --help) or nohup, or set WINDOW_ATTACHED_OK=1"; exit 1
    else DETACHED="NOT detached (a real run would refuse: see --help)"; fi
fi
if [ "$DRY" != 1 ]; then
    systemctl --user is-active -q strata.service || { echo "strata.service is not active: start it first"; exit 1; }
    for p in $(gpu_apps); do [ "$(readlink -f "/proc/$p/exe" 2>/dev/null)" = "$(readlink -f "$PEXE")" ] \
        || { echo "GPU process $p ($(readlink -f "/proc/$p/exe" 2>/dev/null)) is not production's engine: not starting"; exit 1; }; done
fi
mkdir -p "$OUT"
log "window prep $TAG ($DETACHED; production's limits nofile/memlock: $PROD_LIMITS): arms $ARMS; power $(pwr); production $(basename "$PRODSRC") sha256 $PRODCFG_SHA, exe $(basename "$PEXE") sha256 $PROD_SHA, split $SPLIT_PROD, unit env/drop-ins $UNIT_FP (server $PSRV); l1a $L1A_EXE sha256 $EXE_SHA ($TREE_NOTE); server $SRV @$SRV_HEAD; model $MODEL; MemAvailable $MEMAV GiB; switch: $SW_ARGS (~$SW_EST s); production's server env: $SRVENV"

# per-arm files: config.json (production.json with exe / env / log / port changed), server.env, arm.json (what the arm
# changes), split, gate_strict (a failed boot gate ends the arm; none here: every arm runs production's split)
mkarm() {   # $1 arm, $2 exe, $3 server dir, $4 server env extra, $5 layer_split ("" = production's), $6 extra engine args,
            # then engine env changes (K=V sets, -K drops)
    local a=$1 exe=$2 sdir=$3 sx=$4 split=$5 xargs=$6; shift 6; local d=$OUT/$a; mkdir -p "$d"; rm -f "$d/gate_strict"
    python3 - "$PRODSRC" "$d/config.json" "$exe" "$TIER/$a" "$d/engine.log" "$TPORT" "$split" "$xargs" "$sx" "$d/arm.json" "$a" "$@" <<'PYEOF' || return 1
import json, os, sys
src, dst, exe, tier, log, port, split, xargs, sx, meta, arm = sys.argv[1:12]
c = json.load(open(src)); p = json.load(open(src))
c["exe"] = exe; c["log"] = log; c["port"] = int(port); e = c["env"]
e["STRATA_CONV_TIER_DIR"] = tier                     # a fresh, empty tier dir per arm (no warm cache shared)
if split:
    c["layer_split"] = split                         # the server passes it as --layer-split (server.py layer_split_value)
if xargs:
    c["args"] = c["args"] + xargs.split()
for kv in sys.argv[12:]:
    if kv.startswith("-"):
        e.pop(kv[1:], None)
    else:
        k, v = kv.split("=", 1); e[k] = v
json.dump(c, open(dst, "w"), indent=1)
ch = [f"{k}={e[k]}" for k in e if p["env"].get(k) != e[k] and k != "STRATA_CONV_TIER_DIR"] + [f"-{k}" for k in p["env"] if k not in e]
if c.get("layer_split") != p.get("layer_split"):
    ch.append(f"layer_split {c['layer_split']}")
if xargs:
    ch.append("args +" + xargs)
if sx:
    ch.append("server " + sx)
if exe != p["exe"]:
    ch.append("exe " + os.path.basename(exe))
json.dump({"arm": arm, "exe": exe, "exe_name": os.path.basename(exe), "split": c.get("layer_split"),
           "changes": " ".join(ch) or "none"}, open(meta, "w"), indent=1)
PYEOF
    { echo "SERVER_DIR=$sdir"; for kv in $SRVENV $sx; do echo "$kv"; done; } > "$d/server.env"
    echo "${split:-$SPLIT_PROD}" > "$d/split"
    { [ "${split:-$SPLIT_PROD}" != "$SPLIT_PROD" ] || [ -n "$xargs" ]; } && : > "$d/gate_strict"
    return 0; }
cfg_line() { log "    [cfg] $1: exe $(basename "$(cfg_exe "$OUT/$1/config.json")"), server $(sed -n 's/^SERVER_DIR=//p' "$OUT/$1/server.env"), split $(cat "$OUT/$1/split")$([ -e "$OUT/$1/gate_strict" ] && echo ' (gate strict)'), changes vs production: $(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["changes"])' "$OUT/$1/arm.json"); scenarios: $(arm_scen "$1")"; }
OFF="-STRATA_PARK_CKPT_CANCEL -STRATA_PARK_FREE_DEFER"
mkarm_named() {
    case $1 in
        BASE|BASE2) mkarm "$1"  "$L1A_EXE" "$SRV" "" "" "" $OFF ;;
        CANCEL) mkarm CANCEL "$L1A_EXE" "$SRV" "" "" "" $OFF STRATA_PARK_CKPT_CANCEL=1 ;;
        DEFER)  mkarm DEFER  "$L1A_EXE" "$SRV" "" "" "" $OFF STRATA_PARK_FREE_DEFER=1 ;;
        BOTH)   mkarm BOTH   "$L1A_EXE" "$SRV" "" "" "" STRATA_PARK_CKPT_CANCEL=1 STRATA_PARK_FREE_DEFER=1 ;;
        PROD)   mkarm PROD   "$PEXE"    "$SRV" "" "" "" ;;
        *) echo "unknown arm $1 (BASE CANCEL DEFER BOTH BASE2; optional PROD)"; return 1 ;;
    esac; }
RUN_ARMS=
for a in $ARMS; do
    case " $RUN_ARMS " in *" $a "*) echo "arm $a listed twice"; exit 1 ;; esac
    mkarm_named "$a" || exit 1
    RUN_ARMS="$RUN_ARMS $a"
done
RUN_ARMS=${RUN_ARMS# }
case " $RUN_ARMS " in *" BASE "*) ;; *) log "note: no BASE arm - the ratios, the identity and the decision have no reference" ;; esac
case " $RUN_ARMS " in *" BASE2 "*) ;; *) log "note: no BASE2 arm - no drift band, no identity self-check of BASE" ;; esac
for a in $RUN_ARMS; do cfg_line "$a"; done
# config checks: every arm's config is production.json but exe / log / port / tier dir and its own switches
python3 - "$PRODSRC" "$OUT" "$L1A_EXE" "$PEXE" $RUN_ARMS <<'PYEOF' || { echo "config check FAIL"; exit 1; }
import json, sys
src, out, l1a, pexe, arms = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5:]
p = json.load(open(src))
want = {"BASE": {}, "BASE2": {}, "CANCEL": {"STRATA_PARK_CKPT_CANCEL": "1"}, "DEFER": {"STRATA_PARK_FREE_DEFER": "1"},
        "BOTH": {"STRATA_PARK_CKPT_CANCEL": "1", "STRATA_PARK_FREE_DEFER": "1"}, "PROD": {}}
bad = []
for a in arms:
    c = json.load(open(f"{out}/{a}/config.json"))
    e = dict(c["env"]); pe = dict(p["env"])
    if e.pop("STRATA_CONV_TIER_DIR", None) != f"/media/raid0/strata-kvspill-bench/l1a/{a}":
        bad.append(f"{a}: tier dir")
    pe.pop("STRATA_CONV_TIER_DIR", None)
    extra = {k: v for k, v in e.items() if pe.get(k) != v}
    gone = [k for k in pe if k not in e]
    if extra != want[a] or gone:
        bad.append(f"{a}: env changes {extra} / dropped {gone}, want {want[a]}")
    if c["exe"] != (pexe if a == "PROD" else l1a):
        bad.append(f"{a}: exe {c['exe']}")
    if c["port"] != 8091:
        bad.append(f"{a}: port {c['port']}")
    for k in p:
        if k not in ("exe", "env", "log", "port") and c.get(k) != p[k]:
            bad.append(f"{a}: {k} differs from production.json")
    if c.get("layer_split") != "12,25,37":
        bad.append(f"{a}: split {c.get('layer_split')}")
print("==> config check: " + ("; ".join(bad) + " FAIL" if bad else f"{len(arms)} arm configs = production.json + exe / log / port 8091 / tier dir + the arm's switches only PASS"))
sys.exit(1 if bad else 0)
PYEOF
NEED_S=180; for a in $RUN_ARMS; do NEED_S=$(( NEED_S + $(arm_est "$a") )); done
# the time kept for BASE2 while another arm decides whether it still fits
keep_for() { local k; for k in BASE2; do case " $RUN_ARMS " in *" $k "*) [ "$1" != $k ] && [ ! -e "$OUT/rc_arm_$k" ] && { arm_est $k; return; } ;; esac; done; echo 0; }
BUDGET_S=$(( WINDOW_S - RESERVE ))
BUDGET_MSG="budget: arms + stop/restart ~$(( NEED_S / 60 )) min ($NEED_S s) of $(( BUDGET_S / 60 )) min for arm starts (WINDOW_S $WINDOW_S - RESERVE $RESERVE), slack $(( (BUDGET_S - NEED_S) / 60 )) min ($(( BUDGET_S - NEED_S )) s); per arm: $(for a in $RUN_ARMS; do printf '%s %d s (~%d min), ' "$a" "$(arm_est "$a")" $(( ($(arm_est "$a") + 30) / 60 )); done | sed 's/, $//')"
if [ "$NEED_S" -gt "$BUDGET_S" ]; then
    BUDGET_MSG="$BUDGET_MSG; WARN: the arms do not fit - the last arms before BASE2 are skipped (fewer SW_REPS / SW_SIZES / SW_CONVS, fewer arms, or a larger WINDOW_S)"
fi
for a in $RUN_ARMS; do [ "$(arm_est "$a")" -gt "$ARM_CAP" ] && BUDGET_MSG="$BUDGET_MSG; WARN: $a expects $(arm_est "$a") s > ARM_CAP $ARM_CAP s: its last scenarios will be skipped"; done
log "$BUDGET_MSG"
PLAN_PCT=$(( (NEED_S * 100 + WINDOW_S - 1) / WINDOW_S ))                 # (rounded up: 75.2 % is not 75 %)
OUTAGE_MSG="outage estimate: ~$(( NEED_S / 60 )) min of production outage (arms ~$(( (NEED_S - 180) / 60 )) min + ~3 min stop / restart) = ${PLAN_PCT} % of the WINDOW_S cap $(( WINDOW_S / 60 )) min (at most ${PLAN_MAX_PCT} % = $(( WINDOW_S * PLAN_MAX_PCT / 100 / 60 )) min: $(( (WINDOW_S * PLAN_MAX_PCT / 100 - NEED_S) / 60 )) min left under it; $(( (WINDOW_S - NEED_S) / 60 )) min to the cap); hard cap $(( WINDOW_S / 60 )) min, restore timer +$(( (WINDOW_S + 600) / 60 )) min"
log "$OUTAGE_MSG"
[ "$PLAN_PCT" -le "$PLAN_MAX_PCT" ] || refuse "the plan needs ${PLAN_PCT} % of WINDOW_S (${NEED_S} of ${WINDOW_S} s), more than PLAN_MAX_PCT ${PLAN_MAX_PCT} %: fewer SW_SIZES / SW_REPS / arms (or PLAN_MAX_PCT=100)"

if [ "$DRY" = 1 ]; then
    echo "launch: $DETACHED"
    [ -n "$CONFLICT" ] && echo "dry run: a real run would refuse now: $CONFLICT" || echo "dry run: no conflicting window / bench / unit / 8091 listener found; time check ok (hard cap + restore end $(date -d "@$(( $(date +%s) + WINDOW_S + 600 ))" +%H:%M) <= $LATEST_END)"
    echo "dry run: prep checks and configs ok (written to $OUT, removed on exit); production untouched; nothing posted; no unit armed"
    echo "plan: outage expected ~$(( NEED_S / 60 )) min; hard cap $(( WINDOW_S / 60 )) min, arms start until $(( (WINDOW_S - RESERVE) / 60 )) min ($(( $(keep_for x) / 60 )) min of it kept for BASE2), watchdog at $(( (WINDOW_S - 240) / 60 )) min, $RUNIT.timer at +$(( (WINDOW_S + 600) / 60 )) min"
    echo "  power now: $(pwr)(start check: $POWER_WANT W on every GPU, all equal); MemAvailable now $MEMAV GiB (production running; guardian floor $MIN_AVAIL_GIB GiB after the stop)"
    echo "  cost: the production stop drops the ~124 GiB RAM conversation cache; the SSD tier never restores images >= 160K - pick a low-load time"
    echo "  1 checks: production loaded, every GPU process its engine; $RUNIT.timer + $GUNIT.service armed; strata.service stopped; GPUs free; guardian (temp > $MAX_TEMP_C C for $HOT_S s, MemAvailable < $MIN_AVAIL_GIB GiB, foreign GPU process, power.limit change) started"
    post "**GPU-Messfenster l1a läuft seit HH:MM:** Produktion pausiert ~$(( NEED_S / 60 )) min (max. $(( WINDOW_S / 60 ))), Arme $RUN_ARMS ... (sent only after the stop)"
    for a in $RUN_ARMS; do
        echo "  step arm_$a (expected ~$(( $(arm_est "$a") / 60 )) min = $(arm_est "$a") s, cap $(( ARM_CAP / 60 )) min; skipped when it no longer fits):"
        echo "    server $(sed -n 's/^SERVER_DIR=//p' "$OUT/$a/server.env")/serve/server.py on 127.0.0.1:$TPORT in strata-bench.scope (MemoryMax $MEMMAX), tier $TIER/$a (fresh), exe $(basename "$(cfg_exe "$OUT/$a/config.json")"), split $(cat "$OUT/$a/split")"
        echo "    changes: $(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["changes"])' "$OUT/$a/arm.json")"
        echo "    boot gate (decide_summary gate, floor $SPLIT_MIN_FREE_MIB MiB; gate_fix: loaded): logged; a load failure ends the arm"
        for s in warm $(arm_scen "$a"); do
            case $s in
                warm) echo "      [warm] perf3_bench warm (1 request, 8 tokens)" ;;
                ident2) echo "      [ident2 ~$(sc_est ident2) s, cap $(sc_cap ident2) s] ident again at the end (the base's self-consistency)" ;;
                ident) "$PY" -I -B "$PB" "$s" --dry-run --run-id "$TAG" --url "http://127.0.0.1:$TPORT" | sed "s/^  \[$s\]/      [$s ~$(sc_est "$s") s, cap $(sc_cap "$s") s]/" ;;
                conc) echo "      [conc ~$(sc_est conc) s, cap $(sc_cap conc) s] bench_concurrency.py --url http://127.0.0.1:$TPORT --temperature 0 --label $TAG-$a-conc --levels $LEVELS --rounds 2 --max-tok 512 --prompt-tok 100 --out \$OUT/sweep.jsonl" ;;
                mt) echo "      [mt ~$(sc_est mt) s, cap $(sc_cap mt) s] bench_multiturn.py --url http://127.0.0.1:$TPORT --users 16 --turns 3 --doc 8000 --temperature 0 --label $TAG-$a-mt --out \$OUT/multiturn.jsonl" ;;
                switch) "$PY" -I -B "$SWB" run --dry-run --run-id "$TAG" --url "http://127.0.0.1:$TPORT" --engine-log "\$OUT/$a/engine.log" $SW_ARGS | sed "s/^  \[switch\]/      [switch ~$(sc_est switch) s, cap $(sc_cap switch) s]/" ;;
            esac
        done
        echo "      power-load.csv every 5 s from the server start to the gate; power.csv every 30 s + at each scenario start ($SMIQ); temperatures at the start, max / SM clocks / throttle rows at the end; engine env STRATA_PARK_* from /proc"
    done
    if [ "$BASE_GATE" = 1 ] && inl switch "$SCEN"; then
        echo "  after arm_BASE: BASE gate (l1a_summary.py --base-gate \$OUT/BASE $GATE_ARGS): fail -> log + hub post 'BASE gate failed: <why>', no further arm, production back at once (normal restore path)"
    else echo "  BASE gate: off (BASE_GATE=$BASE_GATE, SCEN $SCEN)"; fi
    echo "  then: production restarted (EXIT trap / $GUNIT.service / $RUNIT.timer), health checked (production.json + unit env/drop-ins unchanged, engine $(basename "$PEXE") with --layer-split $SPLIT_PROD); compare_replies per arm vs BASE (conc, all levels and c=1); l1a_summary.py summary --base BASE -> summary.md; hub post"
    # self-tests (CPU only)
    miss=$(bash -c 'for f in tup bench_cg rss_peak bench_reclaim smi_rows mark gate_fix srv_up arm_run sc_run fits inl arm_scen sc_est sc_cap sc_rest; do declare -F "$f" > /dev/null || echo "function $f"; done
        for v in PY PB DS SWB L OUT TIER TPORT TAG MEMMAX PROD_LIMITS LEVELS SPLIT_MIN_FREE_MIB SMIQ SRV_START_S SCEN PROD_SCEN CAPTURE_FLOOR_MIB LOAD_FLOOR_MIB SW_ARGS SW_EST; do [ -n "${!v:-}" ] || echo "variable $v"; done
        [ "$(arm_scen PROD)" = "$PROD_SCEN" ] || echo "arm_scen PROD = $(arm_scen PROD)"
        [ "$(sc_est switch)" = "$SW_EST" ] || echo "sc_est switch = $(sc_est switch)"' | tr '\n' ' ')
    [ -z "$miss" ] && echo "  self-test: every function / variable arm_run needs is exported (step shell), arm_scen PROD = '$PROD_SCEN', sc_est switch = $SW_EST: PASS" || { echo "  self-test: missing in the step shell: $miss FAIL"; exit 1; }
    st=$(bash -c 'mkdir -p "$OUT/selftest"; smi_rows selftest' | head -1)
    [ -n "$st" ] && echo "  self-test: power row '$st' ($(echo "$st" | tr ',' '\n' | wc -l) columns, want 11): $([ "$(echo "$st" | tr ',' '\n' | wc -l)" = 11 ] && echo PASS || echo FAIL)" || echo "  self-test: no power row from nvidia-smi WARN"
    [ "$(bash -c 'arm_scen BASE')" = "$SCEN$(case " $RUN_ARMS " in *" BASE2 "*) ;; *) echo " ident2" ;; esac)" ] \
        && echo "  self-test: arm_scen BASE = '$(bash -c 'arm_scen BASE')' (ident2 only without BASE2): PASS" || { echo "  self-test: arm_scen BASE = '$(bash -c 'arm_scen BASE')' FAIL"; exit 1; }
    r=$(bash -c 'nvidia-smi() { printf "380.00\n[N/A]\n380.00\n380.00\n"; }; '"$(declare -f limits)"'; limits'):$(bash -c 'nvidia-smi() { printf "380.00\n380.00\n379.6\n380\n"; }; '"$(declare -f limits)"'; limits')
    [ "$r" = ":380 380 380 380 " ] \
        && echo "  self-test: limits() gives nothing on an [N/A] reading (no false power-limit abort): PASS" || { echo "  self-test: limits() gave '$r' FAIL"; exit 1; }
    # guardian: a PID once seen as ours stays ours while its exe is unreadable (ending engine); a never-seen one is foreign
    r=$( OWN_EXE_PREFIX=$(readlink -f "$(command -v sleep)"); own=" "; why=
        sh -c 'sleep 1 & exec sleep 6' & pp=$!; sleep 0.3; c=$(pgrep -P $pp | head -1)
        sh -c 'sleep 0.2 & exec sleep 6' & qq=$!; sleep 0.3; z=$(pgrep -P $qq | head -1)
        gpu_pid_check "$c"; a1="$why"; sleep 1.2              # c running -> ours; then c is a zombie (exe unreadable)
        e=$(readlink -f /proc/$c/exe); why=; gpu_pid_check "$c"; a2="$why"
        why=; OWN_EXE_PREFIX=/nonexistent gpu_pid_check "$z"; a3="$why"   # never seen, unreadable exe -> foreign
        kill $pp $qq 2>/dev/null; echo "[$a1][$a2][$( [ "$e" = /proc/$c/exe ] && echo zpath)][${a3:+foreign}]" )
    [ "$r" = "[][][zpath][foreign]" ] && echo "  self-test: guardian keeps an ending own engine (exe unreadable, readlink -f gives the path) and flags a never-seen one: PASS" \
        || { echo "  self-test: guardian own-PID check gave '$r', want '[][][zpath][foreign]' FAIL"; exit 1; }
    # unit_fp ignores ExecStart's runtime fields (start_time / pid change on every restart)
    r=$(systemctl --user show strata.service -p ExecStart --value 2>/dev/null | grep -oE '(path|argv\[\])=[^;}]*' | grep -c .)
    [ "$r" = 2 ] && echo "  self-test: unit_fp hashes ExecStart's path + argv only: PASS" || { echo "  self-test: unit_fp ExecStart fields $r, want 2 FAIL"; exit 1; }
    r=$(SCEN="ident switch conc mt" RUN_ARMS="BASE BASE2" bash -c 'echo "$(sc_rest BASE switch) $(sc_rest BASE mt) $(sc_rest BASE ident)"')
    w="$(( 105 + 105 )) 0 $(( SW_EST + 210 ))"
    [ "$r" = "$w" ] && echo "  self-test: sc_rest (time kept for the scenarios after: switch -> conc + mt = ${r%% *} s): PASS" || { echo "  self-test: sc_rest gave '$r', want '$w' FAIL"; exit 1; }
    r=$(sed -n "/^L1A_BUILD=/p; /^ARMS=/p; /^SW_SIZES=/p; /^SW_PC_SIZES=/p; /^BASE_GATE=/p; /^BASE_GATE_MIN_N=/p" "$0" | tr '\n' ' ')
    case $r in *'L1A_BUILD:-ba7a7d32'*'ARMS:-BASE CANCEL BASE2}'*'SW_SIZES:-64000,128000,160000,32000'*'SW_PC_SIZES-64000,128000'*'SW_PC_PAUSES:-0.1,0.2,1.0}'*'BASE_GATE:-1}'*'BASE_GATE_CW_SIZE:-128000}'*'BASE_GATE_CW_MIN_MS:-100}'*'BASE_GATE_MIN_N:-12}'*'BASE_GATE_AGE_MAX_MS:-50}'*'MAX_BAND:-0.10}'*)
        echo "  self-test: defaults L1A_BUILD ba7a7d32, ARMS 'BASE CANCEL BASE2', SW_SIZES 64K 128K 160K 32K, pause 0.1 0.2 1.0 s at 64K 128K, BASE gate on (128K cancel_wait >= 100 ms, n >= 12, age < 50 ms), MAX_BAND 0.10: PASS" ;;
        *) echo "  self-test: defaults not as decided ($r) FAIL"; exit 1 ;; esac
    [ "$PLAN_PCT" -le "$PLAN_MAX_PCT" ] && echo "  self-test: plan ${PLAN_PCT} % of WINDOW_S <= PLAN_MAX_PCT ${PLAN_MAX_PCT} %: PASS" || echo "  self-test: plan ${PLAN_PCT} % of WINDOW_S > PLAN_MAX_PCT ${PLAN_MAX_PCT} % (a real run refuses) WARN"
    r=$("$PY" -I -B "$SWB" run --dry-run --url "http://127.0.0.1:$TPORT" $SW_ARGS | grep -c 'pause continuation after the switch block of')
    [ "$r" = 1 ] && echo "  self-test: l1a_switch_bench takes the pause continuation args ($SW_PC_REPS x $SW_PC_PAUSES s at $SW_PC_SIZES): PASS" || { echo "  self-test: l1a_switch_bench plan lacks the pause continuation FAIL"; exit 1; }
    r=$("$PY" -I -B "$SWB" --estimate $SW_ARGS --pc-reps 0)
    [ "$r" -lt "$SW_EST" ] && echo "  self-test: the pause continuation is in the switch estimate (+$(( SW_EST - r )) s): PASS" || { echo "  self-test: switch estimate without the pause continuation $r, with $SW_EST FAIL"; exit 1; }
    r=$(ARM_DEADLINE=$(( $(date +%s) + 100 )) bash -c 'fits 50 && echo y || echo n; fits 200 && echo y || echo n' | tr -d '\n')
    [ "$r" = yn ] && echo "  self-test: fits() against ARM_DEADLINE: PASS" || { echo "  self-test: fits() gave '$r', want 'yn' FAIL"; exit 1; }
    G=$L/results/decide2-window-20261203-031250/SPLIT/engine.log      # a 12,25,37 boot of the p1pace engine (decide2's SPLIT arm)
    if [ -f "$G" ]; then
        "$PY" -I -B "$DS" gate --log "$G" --arm selftest --split "$SPLIT_PROD" --min-free "$SPLIT_MIN_FREE_MIB" --out "$OUT/selftest/gate.json" | sed 's/^/  self-test (decide2 SPLIT engine.log): /'
        "$PY" -I -B "$DS" gate --log "$G" --arm selftest --split 14,26,37 --out "$OUT/selftest/gate2.json" > /dev/null && { echo "  self-test: the gate passed a wrong split FAIL"; exit 1; } || echo "  self-test: the gate refuses a wrong split (14,26,37 on a 12,25,37 log): PASS"
    fi
    echo '{"verdict": "PASS", "why": [], "lanes": [4, "0,3,6,9"], "capture_min": 1105}' > "$OUT/selftest/g-ok.json"
    gv() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["verdict"])' "$1"; }
    gate_fix t "$OUT/selftest/g-none.json" 0 0 0 0 /dev/null > /dev/null; gate_fix t "$OUT/selftest/g-ok.json" 1 0 0 0 /dev/null > /dev/null
    r="$(gv "$OUT/selftest/g-none.json") $(gv "$OUT/selftest/g-ok.json")"
    [ "$r" = "FAIL PASS" ] && echo "  self-test: gate_fix (no gate.json / ok -> $r): PASS" || { echo "  self-test: gate_fix gave '$r', want 'FAIL PASS' FAIL"; exit 1; }
    "$PY" -I -B "$SWB" --self-test | grep -E '^==>|FAIL' | sed 's/^/  self-test: /'
    "$PY" -I -B "$SWB" --self-test > /dev/null || { echo "  self-test: l1a_switch_bench FAIL"; exit 1; }
    "$PY" -I -B "$SWB" --url "http://127.0.0.1:8090" --dry-run > /dev/null; [ $? = 2 ] && echo "  self-test: l1a_switch_bench refuses 8090: PASS" || { echo "  self-test: l1a_switch_bench does not refuse 8090 FAIL"; exit 1; }
    "$PY" -I -B "$SUM" --self-test | sed 's/^/  self-test: /'
    "$PY" -I -B "$SUM" --self-test > /dev/null || { echo "  self-test: l1a_summary FAIL"; exit 1; }
    declare -f summarize | grep -q -- '--arms "$DONE_ARMS" --planned "$RUN_ARMS" --max-band "$MAX_BAND"' && declare -f summarize | grep -q -- '--sizes "$(case' \
        && echo "  self-test: summarize passes the planned arms ($RUN_ARMS) apart from the ones that ran (a missing BASE2 -> INCONCLUSIVE): PASS" \
        || { echo "  self-test: summarize does not pass --planned / --max-band FAIL"; exit 1; }
    # the BASE gate: wired right after BASE in the arm loop; on a BASE dir without switch.json it fails (rc 1, reason
    # line); synthetic BASE data pass / fail: l1a_summary's self-test (above)
    grep -q '^    if \[ "$a" = BASE \]; then base_gate_check || break; fi$' "$0" \
        && declare -f base_gate_check | grep -q 'post "BASE gate failed: $why' \
        && echo "  self-test: BASE gate wired after arm_BASE (break -> EXIT trap -> back: the normal restore), hub post 'BASE gate failed: <why>': PASS" \
        || { echo "  self-test: BASE gate not wired after BASE FAIL"; exit 1; }
    mkdir -p "$OUT/selftest/BASE"
    r=$("$PY" -I -B "$SUM" --base-gate "$OUT/selftest/BASE" $GATE_ARGS); rc=$?
    { [ $rc = 1 ] && echo "$r" | grep -q '^why: no switch.json'; } && echo "  self-test: BASE gate on a BASE without switch.json -> FAIL (rc 1, why line): PASS" \
        || { echo "  self-test: BASE gate without switch.json gave rc $rc ($r) FAIL"; exit 1; }
    # base_gate_check itself (dry run: post only prints): no switch.json -> rc 1, log + 'BASE gate failed: ..' post;
    # synthetic BASE (64K / 128K x 14 valid switches, cancel_wait 300 ms, age 20 ms) -> rc 0
    r=$( (OUT=$OUT/selftest; base_gate_check) 2>&1); rc=$?
    { [ $rc = 1 ] && echo "$r" | grep -q '\[hub post, not sent\] BASE gate failed: no switch.json' && grep -q '^BASE gate failed: no switch.json' "$OUT/selftest/abort.reason"; } \
        && echo "  self-test: base_gate_check on a BASE without data -> rc 1, abort.reason, hub post 'BASE gate failed: no switch.json ..': PASS" \
        || { echo "  self-test: base_gate_check fail path gave rc $rc ($r) FAIL"; exit 1; }
    python3 -c 'import json, sys
r = [{"valid": True, "b_ttft_s": 0.4, "a_t_rel_b": [0.0, 0.9], "switch_cancel_wait_ms": 300.0,
      "lines": [{"kind": "cancel", "phase": "switch", "age_ms": 20.0, "cancel_wait_ms": 300.0}]} for _ in range(14)]
json.dump({"sizes": {"64000": {"reps": r}, "128000": {"reps": r}}}, open(sys.argv[1], "w"))' "$OUT/selftest/BASE/switch.json"
    r=$( (OUT=$OUT/selftest; base_gate_check) 2>&1); rc=$?
    { [ $rc = 0 ] && echo "$r" | grep -q '==> BASE gate: PASS' && ! echo "$r" | grep -q 'hub post'; } \
        && echo "  self-test: base_gate_check on synthetic BASE data (128K cancel_wait 300 ms, n 14, age 20 ms) -> rc 0, no post: PASS" \
        || { echo "  self-test: base_gate_check pass path gave rc $rc ($r) FAIL"; exit 1; }
    # a gate check that crashes (malformed switch.json: traceback, no why line) fails closed: rc 1 + 'gate check error' post
    echo '{"sizes": {"128K": {}}}' > "$OUT/selftest/BASE/switch.json"; rm -f "$OUT/selftest/abort.reason"
    r=$( (OUT=$OUT/selftest; base_gate_check) 2>&1); rc=$?
    { [ $rc = 1 ] && echo "$r" | grep -q '\[hub post, not sent\] BASE gate failed: gate check error (rc 1)' && grep -q '^BASE gate failed: gate check error' "$OUT/selftest/abort.reason"; } \
        && echo "  self-test: base_gate_check on a malformed switch.json (the check crashes) -> rc 1, 'gate check error' post (fail closed): PASS" \
        || { echo "  self-test: base_gate_check crash path gave rc $rc ($r) FAIL"; exit 1; }
    # the l1a log lines exactly as the binary prints them (format strings in the binary) parse
    fmt=$(grep -aoE 'conversation cache: capture stopped; cancel_wait_ms=%[.0-9a-z]*( age_ms=%[.0-9a-z]*)? capture_ms=%[.0-9a-z]* complete=%d retain=%d cut=%zu/%zu ckpt_cancel=%d' "$L1A_EXE" | head -1)
    case $fmt in *age_ms=*) smp=$(LC_ALL=C printf "strata serve: $(echo "$fmt" | sed 's/%zu/%d/g')" 312.45 80.5 290.1 0 0 3 4 1 2>/dev/null) ;;
                 *) smp=$(LC_ALL=C printf "strata serve: $(echo "${fmt:-MISSING}" | sed 's/%zu/%d/g')" 312.45 290.1 0 0 3 4 1 2>/dev/null) ;; esac
    "$PY" -I -B -c 'import importlib.util,sys
s=importlib.util.spec_from_file_location("b", sys.argv[1]); b=importlib.util.module_from_spec(s); s.loader.exec_module(b)
p=b.parse_line(sys.argv[2]); sys.exit(0 if p and p["kind"]=="cancel" and p["cancel_wait_ms"]==312.45 and p["capture_ms"]==290.1 and p["cut"]==3 and p["stages"]==4 and p["ckpt_cancel"]==1 and (p["age_ms"]==80.5 and b.age_class(p["age_ms"])=="50-100" if "age_ms" in sys.argv[3] else True) else 1)' "$SWB" "$smp" "$fmt" \
        && echo "  self-test: the binary's format string '$fmt' parses: PASS" || { echo "  self-test: the binary's cancel line format '$fmt' does not parse FAIL"; exit 1; }
    fmt2=$(grep -aoE 'slot chain: settle_wait_ms=%.2f( age_ms=%.1f)? slot=%d' "$L1A_EXE" | head -1)
    case $fmt2 in *age_ms=*) smp=$(LC_ALL=C printf "strata serve: $fmt2" 13.2 4.1 5) ;; *) smp=$(LC_ALL=C printf "strata serve: ${fmt2:-MISSING}" 13.2 5) ;; esac
    "$PY" -I -B -c 'import importlib.util,sys
s=importlib.util.spec_from_file_location("b", sys.argv[1]); b=importlib.util.module_from_spec(s); s.loader.exec_module(b)
p=b.parse_line(sys.argv[2]); sys.exit(0 if p and p["kind"]=="settle" and p["settle_wait_ms"]==13.2 and p["slot"]==5 else 1)' "$SWB" "$smp" \
        && echo "  self-test: the binary's settle format '$fmt2' parses: PASS" || { echo "  self-test: the binary's settle format '$fmt2' does not parse FAIL"; exit 1; }
    for k in "park threads: start_wait_ms=" "conversation cache: discard_ms=" "capture dropped; drop_wait_ms="; do
        grep -qa "$k" "$L1A_EXE" && echo "  self-test: '$k' in the binary: parsed (l1a_switch_bench / l1a_summary) INFO" \
            || echo "  self-test: '$k' not in $(basename "$L1A_EXE") (a build before 469a9ef4): that part of the stall is not logged INFO"; done
    exit 0
fi

# ---- the window -----------------------------------------------------------------------------------------------------------
for _ in $(seq 180); do prod_loaded && break; sleep 5; done
prod_loaded || { echo "production does not report loaded: not stopping it"; exit 1; }
if [ "$LATEST_END" != none ]; then                 # (the wait above can take 15 min: the time check again)
    END_TS=$(( $(date +%s) + WINDOW_S + 600 ))
    [ "$END_TS" -le "$LIM_TS" ] || { echo "the window's hard cap + restore would now end at $(date -d "@$END_TS" +%H:%M), after $LATEST_END: not stopping production"; exit 1; }
fi
RESTORE_TS=$(( $(date +%s) + WINDOW_S + 600 ))
ARMED=1                                          # from here on an exit before the stop disarms (final)
arm_restore "$RESTORE_TS" || { echo "could not arm $RUNIT.timer: production left running"; exit 1; }
: > "$OUT/step.pgid"
arm_guard || { echo "could not arm $GUNIT.service: production left running"; exit 1; }
log "window start ($(( WINDOW_S / 60 )) min cap; $GUNIT.service waits for PID $$; $RUNIT.timer armed for $(date -d "@$RESTORE_TS" '+%F %T')); power $(pwr): stopping strata.service"
trap '' INT TERM HUP                             # (not while it stops)
trap final EXIT
systemctl --user stop strata.service
STOPPED=1; T0=$(date +%s)
trap 'on_sig signal' INT TERM HUP               # from here on every exit restores production (EXIT -> final)
post "**GPU-Messfenster l1a läuft seit $(date +%H:%M):** Produktion (Port 8090) pausiert ~$(( NEED_S / 60 )) min, spätestens nach $(( WINDOW_S / 60 )) min automatisch zurück mit demselben Stand. Arme: $RUN_ARMS ($(basename "$L1A_EXE"): STRATA_PARK_CKPT_CANCEL / STRATA_PARK_FREE_DEFER gegen den Switch solo->batch, Split $SPLIT_PROD; Testserver nur auf 127.0.0.1:8091; Powerlimit $(echo $LIM0) W). Der RAM-Cache der Produktion ist danach leer. Bitte die Aufrufe in dieser Zeit nicht in Statistiken zählen."
( sleep $(( WINDOW_S - 240 )); tr '\0' ' ' < /proc/$$/cmdline 2>/dev/null | grep -q window-l1a && kill -TERM $$ ) 2>/dev/null & WD=$!
# guardian: ends the window (production back) on heat, low host RAM, a foreign GPU process or a power.limit change
( hot=0; low=0; me=$$; own=" "   # own: PIDs once seen with exe "$R"/Strata* (an engine that is ending has an unreadable exe)
  while sleep 15; do
    why=
    t=$(nvidia-smi --query-gpu=temperature.gpu --format=csv,noheader,nounits 2>/dev/null | sort -n | tail -1)
    if [ -n "$t" ] && [ "$t" -gt "$MAX_TEMP_C" ]; then hot=$((hot + 15)); else hot=0; fi
    [ "$hot" -ge "$HOT_S" ] && why="a GPU above $MAX_TEMP_C C for $hot s ($t C)"
    m=$(awk '/^MemAvailable:/ {printf "%d", $2 / 1048576}' /proc/meminfo)
    if [ "$m" -lt "$MIN_AVAIL_GIB" ]; then low=$((low + 1)); else low=0; fi
    [ "$low" -ge 2 ] && why="MemAvailable $m GiB < $MIN_AVAIL_GIB GiB"
    for p in $(gpu_apps); do gpu_pid_check "$p"; done
    l=$(limits); [ -n "$l" ] && [ "$l" != "$LIM0" ] && why="power.limit changed: $l W (start $LIM0 W)"
    if [ -n "$why" ]; then echo "$why" > "$OUT/abort.reason"; echo "[$(date +%T)] guardian: $why - ending the window" >> "$OUT/window.log"
        tr '\0' ' ' < /proc/$me/cmdline 2>/dev/null | grep -q window-l1a && kill -TERM $me; exit 0; fi
  done ) 2>/dev/null & GD=$!
for _ in $(seq 60); do ss -Hltn 'sport = :8090' | grep -q . || break; sleep 2; done
free_gpus || on_sig "GPUs not free"

run_arm() { STEP_KEEP=$(keep_for "$1"); DONE_ARMS="${DONE_ARMS:+$DONE_ARMS }$1"; step "arm_$1" "$(arm_est "$1")" "$ARM_CAP" arm_run "$1"; }
for a in $RUN_ARMS; do
    l=$(limits); [ -n "$l" ] && [ "$l" != "$LIM0" ] && { log "POWER LIMIT CHANGED ($l W, start $LIM0 W): no further arm starts"; break; }
    run_arm "$a"
    if [ "$a" = BASE ]; then base_gate_check || break; fi
done
exit 0                                           # -> EXIT trap: production back, health, summary, hub post

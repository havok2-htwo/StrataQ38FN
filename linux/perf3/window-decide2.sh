#!/usr/bin/env bash
# GPU A/B window "decide2" (Performance3.0, after window 1 = window-decide.sh, results decide-window-20261203-020929):
# the stage-0 levers against NEW under the 16-user load that decided PRIO=0 (TESTLOG #101/#102), plus a live BDROP test.
# Window 1 measured decode beside long reads (s2 / s2x8 / s3); what it did not measure for PRIO1 is the 16-user load of
# #101/#102 (agg16 short / long, short and long TTFT p95, bench_multiturn 16x3 follow-up TTFT, the cold 32K joiner):
# PRIO=0 won there, so PRIO1 must not lose it.  Every arm here is NEW-based; NEW is the reference and NEW2 (NEW again at
# the end) the drift band.  Arms run late in the window are warm: power.csv logs temperature, SM clock and the
# clocks_event_reasons (throttle) bitmask per GPU every 30 s, and every arm prints its temperatures and throttle rows.
# One fresh test server per arm on 127.0.0.1:8091 (never 8090), measured with perf3_bench.py (+ perf3_bench2.py bdrop),
# bench_concurrency.py / bench_multiturn.py / piped_read_join_bench.py exactly as window-212.sh ran them for #101/#102,
# tabled by decide_summary.py (unchanged) and this script's load16 / identity / validity passes.
# Arms (ARMS="..." picks and orders them; default "NEW PRIO1 SPLIT BG2 NEW2"; NEW2 keeps its expected time: another arm
# is skipped when it would not leave NEW2 its time):
#   NEW    engine strata-212q50-p1pace-43299e95 (floor off), server Strata-143-win (pinned 07322ee1, contains 9741eebe) +
#          STRATA_YIELD_BY_EST=1, production.json's env otherwise (split 14,26,37): window 1's NEW.  Also the BDROP test.
#   PRIO1  NEW + $PRIO1_ENV (default STRATA_PIPE_OVERLAP_PRIO=1: the overlapped read's streams at the greatest priority)
#   SPLIT  NEW + "layer_split" $SPLIT_PICK (default 12,25,37 = window 1's SPLITA); strict: the boot gate (split, no
#          loan, experts, lanes 4, VRAM free loaded >= SPLIT_MIN_FREE_MIB, lowest capture line >= CAPTURE_FLOOR_MIB,
#          load-phase min free per GPU >= LOAD_FLOOR_MIB) and v31_smoke.py (6 request shapes) must pass, else the arm
#          ends unmeasured.  Its ident is also compared with window 1's PROD reference replies (W1_DIR, read only).
#   BG2    NEW + engine args $BG2_ARGS (default --batch-groups 2): ident, s2, s2x8 only (BG2_SCEN) - a PROBE, NOT A
#          DEPLOY CANDIDATE (confounded: lanes capped at 2 and off with 4 streams); strict gate without the 4-lane rule
#   NEW2   NEW again (the drift / noise band of every number; identity self-check of NEW)
#   optional: PROD / PROD2 (window 1's production arm: engine 8b46bbdf, server Strata-143-prod c724ec81)
# Per arm (one server start, empty tier dir STRATA_CONV_TIER_DIR=$TIER/<arm>; config = production.json with exe / env /
# log / port / layer_split / args changed; power-load.csv every 5 s from the server start to the gate, power.csv every
# 30 s and at every scenario start (both with clocks_event_reasons.active); marks.txt; the tier dir removed after the arm):
#   boot ~1.5 min; warm; [SPLIT: smoke ~1]; ident ~0.3; s1 ~0.9; s2 ~1.1; s2x8 ~0.8; s3 ~1.9 (as window 1: SCEN); [NEW: ident2 ~0.4];
#   load16 (LOAD16_ARMS, default NEW PRIO1 SPLIT NEW2) = the #101/#102 tools and arguments:
#     short  bench_concurrency --temperature 0 --levels 1,2,4,8,16 --rounds 2 --max-tok 512 --prompt-tok 100 ~1.7
#            (label <tag>-<arm>-conc: also the greedy identity at every level, compare_replies vs NEW, and the
#            decide_summary pure-decode table; it replaces window 1's conc step)
#     long   bench_concurrency --temperature 0 --levels 16 --rounds 2 --max-tok 512 --warmup 0 ~0.8
#     mt     bench_multiturn --users 16 --turns 3 --doc 8000 --temperature 0 ~1.7
#     join   Strata-212/tools/piped_read_join_bench.py --port 8091 --scenarios cold32k ~0.6
#   [NEW: bdrop ~2, cap 5 (BDROP_ARMS)]; stop + englog ~0.7.  Every scenario is skipped (logged) when the arm's cap
#   (ARM_CAP, cut to the window) no longer holds its expected time.
# Default ~61 min of arms + ~3 min production stop / restart; WINDOW_S (default 4800 s = 80 min, counted from
# production's stop): an arm that no longer fits is skipped (logged), at WINDOW_S - 4 min a watchdog ends the window,
# production comes back.  Test servers run like production's unit (env -i + unit-like env + production's server
# STRATA_* + the arm's, LimitNOFILE 65536, GGUF page cache reclaimed after load) in strata-bench.scope (MemoryMax $MEMMAX).
# BDROP live (NEW only, perf3_bench2.py bdrop): a cold ~80K read, +2 s three cold ~7K requests: the read gives way into
# a park slot S (server.out '[strata] read yield: gave way at N tokens, slot S holds it'); at that line its HTTP connection
# is shut down (cancel while parked); then phase 1's long prompt again (S holds its start as a cache -> admitted into S)
# + cold shorts (a new give-way, up to 3 tries until it lands in S).  PASS = engine.log 'strata batch: BDROP S: the paused
# read it held (N tokens) was given up' + a later give-way INTO S + no "did not take slot S" in server.out; WEAK = a later
# give-way only into other slots (S not re-asked).
# Safety (as window-decide.sh): production is stopped only after it reports loaded and every GPU process is its engine;
# it is started again on EVERY exit path (EXIT trap, a SIGKILL of this script via the transient decide2-guard.service,
# and the timer decide2-restore.timer at WINDOW_S + 10 min); then checked healthy (8090/health ok + loaded,
# production.json unchanged, its engine running).  Nothing is sent to 8090 while production is stopped except the
# restore's health polls; every bench call goes to 127.0.0.1:8091 (perf3_bench refuses 8090 itself).  production.json,
# strata.service and its drop-ins are only read.  Start / end are posted to the AITalk hub thread 12.  It refuses to
# start while another window (window 1's decide-restore.timer / decide-guard.service, a window-*.sh, strata-bench.scope,
# something on 8091) is there; a dry run only reports that.
#   ./window-decide2.sh --dry-run   # checks + configs (temp dir, removed) + the plan + self-tests; no GPU work, no
#                                   # request to 8090 / 8091, no unit armed, nothing posted
#   The window runs ~65 min: start it DETACHED (it refuses otherwise; WINDOW_ATTACHED_OK=1 overrides):
#     systemctl --user reset-failed strata-window-decide2 2>/dev/null
#     systemd-run --user --unit=strata-window-decide2 --collect -p KillMode=mixed -p TimeoutStopSec=1200 \
#         -p Environment=PATH=/usr/local/cuda-13.0/bin:/usr/local/bin:/usr/bin:/bin \
#         [--setenv=SPLIT_PICK=13,25,37 --setenv=ARMS="NEW PRIO1 SPLIT NEW2" ...] \
#         /media/raid0/StrataQ38FN/linux/perf3/window-decide2.sh
#     journalctl --user -fu strata-window-decide2        # or: tail -f linux/results/decide2-window-*/window.log
#   (needs the user's GPU-window approval; coordinate with the docs/bench session first; window 1 must have ended)
#   env: ARMS, SPLIT_PICK, PRIO1_ENV, BG2_ARGS, SCEN, BG2_SCEN, LOAD16_ARMS, BDROP_ARMS, SMOKE_ARMS, WARMUP_ARMS (none),
#        WINDOW_S, ARM_CAP, POWER_WANT (380 | any), W1_DIR, LOAD_FLOOR_MIB, CAPTURE_FLOOR_MIB, SPLIT_MIN_FREE_MIB
#   results: linux/results/decide2-window-<timestamp>/ (window.log, summary.md (decision tables, load16, identity incl.
#            vs window 1's PROD, BDROP, validity, perf3_bench summary), sweep.jsonl, multiturn.jsonl,
#            <arm>/{config.json,arm.json,gate.json,power.csv,power-load.csv,marks.txt,*.json,join.json,bdrop.json,engine.log})
set -u
R=/media/raid0/StrataQ38FN; L=$R/linux; C=$L/configs; P3=$L/perf3
URL=http://127.0.0.1:8090; TPORT=8091; PY=$R/Strata/.venv/bin/python
PB=/media/raid0/StrataQ38FN/linux/perf3/perf3_bench.py
PB2=/media/raid0/StrataQ38FN/linux/perf3/perf3_bench2.py
DS=/media/raid0/StrataQ38FN/linux/perf3/decide_summary.py
WP=/media/raid0/StrataQ38FN/linux/perf3/warmup_probe.py
SMOKE=/media/raid0/StrataQ38FN/linux/v31_smoke.py
UPJ=$R/Strata-212/tools/piped_read_join_bench.py                 # window-212.sh's $UP/tools/piped_read_join_bench.py
W1_DIR=${W1_DIR:-$L/results/decide-window-20261203-020929}       # window 1 (read only: its PROD ident replies)
PROD_EXE_WANT=$R/Strata/engine/strata-212q50-8b46bbdf; PROD_SRV=$R/Strata-143-prod; PROD_SRV_COMMIT=c724ec81
NEW_SRC=$R/Strata-212q50-p1pace/build/strata; NEW_SHA=43299e95; NEW_EXE=$R/Strata/engine/strata-212q50-p1pace-$NEW_SHA
NEW_SRV=${NEW_SRV:-$R/Strata-143-win}; NEW_SRV_COMMIT=9741eebe   # pinned detached copy at 07322ee1
SPLIT_PROD=14,26,37; SPLIT_PICK=${SPLIT_PICK:-12,25,37}
PRIO1_ENV=${PRIO1_ENV:-STRATA_PIPE_OVERLAP_PRIO=1}; BG2_ARGS=${BG2_ARGS:---batch-groups 2}
HUB=http://192.168.20.119:7420/api/threads/12/messages
DRY=0
while [ $# -gt 0 ]; do
    case $1 in
        --dry-run) DRY=1; shift ;;
        -h|--help) sed -n '2,/^set -u/p' "$0" | sed '$d'; exit 0 ;;
        *) echo "unknown argument $1 (--dry-run)"; exit 2 ;;
    esac
done
ARMS=${ARMS:-NEW SPLIT PRIO1S BG2 SPLIT2}
WINDOW_S=${WINDOW_S:-4800}; RESERVE=${RESERVE:-420}          # outage cap (stop -> restart), room kept for the restart
ARM_CAP=${ARM_CAP:-1500}                                     # per arm hard cap (s); expected times: arm_est
SRV_START_S=${SRV_START_S:-480}                               # a test server that has not loaded by then failed
MEMMAX=${MEMMAX:-224G}                                       # strata-bench.scope, as production's unit
POWER_WANT=${POWER_WANT:-380}                                # every GPU's power.limit at the start (W), or "any"
SPLIT_MIN_FREE_MIB=${SPLIT_MIN_FREE_MIB:-1100}               # boot gate: VRAM free with everything loaded, per card
CAPTURE_FLOOR_MIB=${CAPTURE_FLOOR_MIB:-900}                  # strict gate: lowest graph-capture free line at boot
LOAD_FLOOR_MIB=${LOAD_FLOOR_MIB:-900}                        # strict gate: load-phase min free per GPU (power-load.csv)
KILL_GRACE=${KILL_GRACE:-150}                                # timeout -k 120 + bench_down: kept off NEW2's time
S1_WARM_TOK=${S1_WARM_TOK:-160000}; S1_MID_TOK=${S1_MID_TOK:-164000}; SPLIT2_SCEN=${SPLIT2_SCEN:-s2}
LEVELS16=1,2,4,8,12,16                                          # #101/#102's short levels (window-212.sh)
SCEN=${SCEN:-ident s1 s2 s2x8 s3}                            # perf3_bench scenarios per arm (as window 1)
BG2_SCEN=${BG2_SCEN:-ident s2 s2x8}                          # BG2: only s2 / s2x8 during-read numbers matter
LOAD16_ARMS=${LOAD16_ARMS:-NEW SPLIT PRIO1S}             # the 16-user load of #101/#102
BDROP_ARMS=${BDROP_ARMS:-NEW}; SMOKE_ARMS=${SMOKE_ARMS:-SPLIT PRIO1S}; WARMUP_ARMS=${WARMUP_ARMS:-}
SMIQ=index,power.limit,power.draw,temperature.gpu,clocks.sm,memory.used,memory.free,utilization.gpu,clocks_event_reasons.active
STAMP=$(date +%Y%m%d-%H%M%S); TAG=dc2w$(date +%m%d%H%M)      # TAG: prompt key (same for every arm) and label prefix
if [ "$DRY" = 1 ]; then OUT=$(mktemp -d "${TMPDIR:-/tmp}/decide2-dry.XXXXXX"); else OUT=$L/results/decide2-window-$STAMP; fi
TIER=/media/raid0/strata-kvspill-bench/decide2                 # (window 1's is .../decide: never shared)
RUNIT=decide2-restore; GUNIT=decide2-guard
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
vram() { nvidia-smi --query-gpu=index,memory.used,memory.free --format=csv,noheader | tr '\n' ';'; }
pwr() { nvidia-smi --query-gpu=index,power.limit,power.draw,temperature.gpu,clocks.sm,clocks_event_reasons.active --format=csv,noheader,nounits 2>/dev/null |
        awk -F', *' '{printf "G%s %s W limit / %s W / %s C / %s MHz / reasons %s; ", $1, $2, $3, $4, $5, $6}'; }
limits() { nvidia-smi --query-gpu=power.limit --format=csv,noheader,nounits 2>/dev/null | awk '{printf "%d ", $1 + 0.5}'; }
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

STEP_PID=; WD=; BACK_DONE=0; T0=$(date +%s); PROD_HEALTH=unknown; DONE_ARMS=; STEP_KEEP=0; LIM0=
# back: production again (idempotent; every exit path), then checked healthy
back() { [ "$BACK_DONE" = 1 ] && return 0; BACK_DONE=1; trap '' INT TERM HUP
    [ -n "$WD" ] && { pkill -P "$WD" 2>/dev/null; kill "$WD" 2>/dev/null; }
    if [ -n "$STEP_PID" ] && kill -0 "$STEP_PID" 2>/dev/null; then
        kill -INT -- -"$STEP_PID" 2>/dev/null || kill -INT "$STEP_PID" 2>/dev/null
        for _ in $(seq 30); do kill -0 "$STEP_PID" 2>/dev/null || break; sleep 1; done
        kill -KILL -- -"$STEP_PID" 2>/dev/null; fi
    [ "$STOPPED" = 1 ] || return 0
    bench_down end
    if start_prod || { log "production start failed: one more try"; systemctl --user restart strata.service; start_prod; }; then
        disarm_restore; disarm_guard; log "$RUNIT.timer and $GUNIT.service removed"
    else log "PRODUCTION DID NOT COME BACK - check strata.service now ($RUNIT.timer and $GUNIT.service left armed)"; fi
    local P PE NOWCFG ok=0; P=$(systemctl --user show -p MainPID --value strata.service)
    PE=$(for c in $(pgrep -P "$P" 2>/dev/null); do readlink "/proc/$c/exe"; done | tr '\n' ' ')
    NOWCFG=$(sha256sum "$(readlink -f "$C/production.json")" | cut -c1-16)
    prod_ok && [ "$NOWCFG" = "$PRODCFG_SHA" ] && echo "$PE" | grep -q "$(basename "$PEXE")" && ok=1
    PROD_HEALTH=$([ $ok = 1 ] && echo ok || echo NOT-OK)
    log "    [prod] ==> health $(curl -s -m 5 "$URL/health" | cut -c1-120), production.json sha256 $NOWCFG (at the start $PRODCFG_SHA), engine running: ${PE:-?}: $([ $ok = 1 ] && echo PASS || echo FAIL)"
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
    local v; v=$( { grep -E '\[prod\] ==>' "$OUT/window.log"; grep -E '^==> (decide|identity|load16|bdrop:)|^==> validity .*INVALID' "$OUT/summary.md"
                    grep -E 'step [^ ]+: (SKIP|TIMEOUT)|boot gate failed|gate amended|did not load|POWER LIMIT|smoke .*FAIL' "$OUT/window.log"; } 2>/dev/null |
                  sed 's/^\[[0-9:]*\] *//' | cut -c1-220 | head -30)
    post "**GPU-Messfenster decide2 (PRIO1 unter 16-User-Last, Layer-Split $SPLIT_PICK, BG2-Probe, BDROP live) beendet ($(date +%H:%M)), Produktion: $(systemctl --user is-active strata.service), Health: $PROD_HEALTH.** Ergebnisse: $OUT/summary.md
\`\`\`
${v:-keine Urteilszeilen - siehe $OUT/window.log}
\`\`\`"; }
on_sig() { log "window aborted: ${1:-signal}"; exit 130; }    # -> EXIT trap -> final (back + summary)
left() { echo $(( T0 + WINDOW_S - RESERVE - $(date +%s) )); }
# step <name> <expected s> <cap s> <cmd...>: skipped when the expected time (+ STEP_KEEP, the time kept for NEW2) no
# longer fits; the cap is cut to what is left; output -> $OUT/<name>.txt, its '==>' lines into window.log.  The step
# gets ARM_DEADLINE (epoch): arm_run skips a scenario that would not end before it.
step() { local name=$1 est=$2 limit=$3; shift 3; local l rc lim; l=$(( $(left) - STEP_KEEP ))
    if [ "$l" -lt "$est" ]; then log "step $name: SKIP (needs ~${est} s, ${l} s left in the window$([ "$STEP_KEEP" -gt 0 ] && echo " after ${STEP_KEEP} s kept for NEW2"))"; echo skip > "$OUT/rc_$name"; return 1; fi
    [ "$limit" -gt "$l" ] && limit=$l
    if [ "$STEP_KEEP" -gt 0 ] && [ "$limit" -gt $(( l - KILL_GRACE )) ]; then
        limit=$(( l - KILL_GRACE )); [ "$limit" -lt "$est" ] && limit=$est; fi
    lim=$(limits)
    log "step $name: start (expected ~${est} s, cap ${limit} s); VRAM (index, used, free): $(vram); power: $(pwr)"
    [ "$lim" = "$LIM0" ] || log "step $name: POWER LIMIT CHANGED: now $lim W, at the window start $LIM0 W - this arm is not comparable WARN"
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
# arm_scen <arm>: its scenarios in order; sc_est / sc_cap <scenario>: expected (window 1's marks + margin) / cap (s)
arm_scen() { local a=$1 s=$SCEN
    [ "$a" = BG2 ] && s=$BG2_SCEN
    [ "$a" = SPLIT2 ] && s=${SPLIT2_SCEN:-s2}
    [ "$a" = NEW ] && s="$s ident2"                         # (the base's self-consistency without NEW2, as window 1's PROD)
    inl "$a" "$SMOKE_ARMS" && s="smoke $s"
    inl "$a" "$LOAD16_ARMS" && s="$s short long mt join"
    inl "$a" "$BDROP_ARMS" && s="$s bdrop"
    inl "$a" "$WARMUP_ARMS" && s="$s warmup"
    echo $s; }
sc_est() { case $1 in ident|ident2) echo 25 ;; s1) echo 150 ;; s2) echo 70 ;; s2x8) echo 52 ;; s3) echo 115 ;; short) echo 105 ;;
    long) echo 50 ;; mt) echo 105 ;; join) echo 40 ;; bdrop) echo 120 ;; smoke) echo 60 ;; warmup) echo 240 ;; *) echo 60 ;; esac; }
sc_cap() { case $1 in ident|ident2) echo 240 ;; s1) echo 480 ;; s2) echo 420 ;; s2x8) echo 360 ;; s3) echo 600 ;; short) echo 900 ;;
    long) echo 600 ;; mt) echo 900 ;; join) echo 600 ;; bdrop) echo 300 ;; smoke) echo 600 ;; warmup) echo 420 ;; *) echo 300 ;; esac; }
T_BOOT=${T_BOOT:-120}; T_END=${T_END:-45}                    # server start + gate; englog + stop (window 1: 81-100 s boot)
arm_est() { local t=$(( T_BOOT + T_END + 5 )) s; for s in $(arm_scen "$1"); do t=$(( t + $(sc_est "$s") )); done; echo $t; }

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
# util_pct,clocks_event_reasons) - decide_summary power() reads the first 10 columns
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
# gate_fail <gate.json> <why>: the arm's gate becomes FAIL (smoke)
gate_fail() { python3 - "$1" "$2" <<'PYEOF'
import json, sys
try:
    g = json.load(open(sys.argv[1]))
except (OSError, ValueError):
    g = {"why": []}
g.setdefault("why", []).append(sys.argv[2]); g["verdict"] = "FAIL"; g.setdefault("gate_fix", []).append(sys.argv[2])
json.dump(g, open(sys.argv[1], "w"), indent=1)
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
# sc_run <arm> <scenario>: one scenario under its cap (cut to the arm's deadline); its '==>' lines out
sc_run() { local a=$1 s=$2 d=$OUT/$1 u=http://127.0.0.1:$TPORT cap e X=() rc=0
    cap=$(sc_cap "$s"); [ $(( ARM_DEADLINE - $(date +%s) )) -lt "$cap" ] && cap=$(( ARM_DEADLINE - $(date +%s) ))
    local B=("$PY" -I "$PB" --url "$u" --run-id "$TAG" --label "$a" --engine-log "$d/engine.log" --server-log "$d/server.out")
    local BC=("$PY" -I -B "$L/bench_concurrency.py" --url "$u" --temperature 0)   # window-212.sh's $B
    case $s in
        s1) X=("${B[@]}" --warm-tok "${S1_WARM_TOK:-160000}" --mid-tok "${S1_MID_TOK:-164000}" s1 --out "$d/$s.json") ;;   # advisors: the long Genesis case (160K primer + ~4K warm)
        s2) X=("${B[@]}" s2 --out "$d/$s.json") ;;
        s2x8) X=("${B[@]}" s2 --run-id "${TAG}e" --decoders 8 --no-solo --out "$d/$s.json") ;;  # own prompt key: cold read
        s3) X=("${B[@]}" s3 --out "$d/$s.json") ;;
        ident|ident2) X=("${B[@]}" ident --out "$d/$s.json") ;;
        short) X=("${BC[@]}" --label "$TAG-$a-conc" --levels "$LEVELS16" --rounds 2 --max-tok 512 --prompt-tok 100 --out "$OUT/sweep.jsonl") ;;
        long) X=("${BC[@]}" --label "$TAG-$a-long" --levels 16 --rounds 2 --max-tok 512 --warmup 0 --out "$OUT/sweep.jsonl") ;;
        mt) X=("$PY" -I -B "$L/bench_multiturn.py" --url "$u" --users 16 --turns 3 --doc 8000 --temperature 0 --label "$TAG-$a-mt" --out "$OUT/multiturn.jsonl") ;;
        join) X=("$PY" -I -B "$UPJ" --port "$TPORT" --scenarios cold32k --out "$d/join.json") ;;
        bdrop) X=("$PY" -I -B "$PB2" bdrop --url "$u" --run-id "$TAG" --label "$a" --engine-log "$d/engine.log" --server-log "$d/server.out" --out "$d/bdrop.json") ;;
        smoke) X=("$PY" -I "$SMOKE" --url "$u" --model "$MODEL" --label "$TAG-$a" --out "$OUT/smoke.jsonl") ;;
        warmup) X=("$PY" -I "$WP" --url "$u" --reps 2) ;;
        *) echo "==> $a $s: unknown scenario FAIL"; return 1 ;;
    esac
    timeout -s INT -k 30 "$cap" "${X[@]}" > "$d/$s.txt" 2>&1 \
        || { e=$?; rc=$e; echo "==> $a $s: exit $e$([ $e = 124 ] && echo " (timeout ${cap} s; partial results kept)") (see $d/$s.txt) FAIL"; }
    case $s in
        short|long) grep -aE '^ +[0-9]+ ' "$d/$s.txt" | awk -v a="$a" -v s="$s" '{printf "==> %s %s: users %s ok %s agg out %s TTFT p50/p95/max %s/%s/%s dec p50 %s steady %s INFO\n", a, s, $1, $2, $4, $7, $8, $9, $5, $12}' ;;
        mt) grep -a '^wall ' "$d/$s.txt" | sed "s/^/==> $a mt: /; s/\$/ INFO/" ;;
        join) python3 -c 'import json,sys
j = json.load(open(sys.argv[1])).get("cold32k") or {}
print("==> %s join: cold 32K joiner TTFT %s s, worst stream gap %s s, aggregate %s tok/s INFO"
      % (sys.argv[2], j.get("joiner_ttft_s"), j.get("worst_max_gap_s"), j.get("aggregate_tok_s")))' "$d/join.json" "$a" 2>/dev/null || echo "==> $a join: no join.json WARN" ;;
        smoke) grep -a '^==> smoke' "$d/$s.txt" ;;
        bdrop) grep -a '^==> bdrop' "$d/$s.txt" | sed "s/^==> bdrop/==> $a bdrop/" ;;
        warmup) grep -aE '^ctx ' "$d/$s.txt" | sed "s/^/==> $a warmup /" ;;
        *) grep -a '^==>' "$d/$s.txt" | sed "s/^==> /==> $a $s: /" ;;
    esac
    return $rc; }
arm_run() { local a=$1 d=$OUT/$1 rc=0 s x up=1 strict=0 lanes4=0 SP= est
    [ -e "$d/gate_strict" ] && strict=1; [ "$strict" = 1 ] && [ "$a" != BG2 ] && lanes4=1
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
            echo "==> $a: boot gate failed: not measured (wrong split, a card lends cache slots, too little VRAM, lanes, capture or load-phase floor) FAIL"
            mark "$a" end; sleep 2; systemctl --user stop strata-bench.scope; return 3
        fi
        echo "==> $a: boot gate failed on production's split: logged only, the arm is measured WARN"
    fi
    echo "==> $a: temperatures at the start (C) $(nvidia-smi --query-gpu=index,temperature.gpu,clocks.sm --format=csv,noheader,nounits 2>/dev/null | awk -F', *' '{printf "G%s %s C %s MHz; ", $1, $2, $3}') INFO"
    mark "$a" warm
    timeout -s INT -k 30 180 "$PY" -I "$PB" --url "http://127.0.0.1:$TPORT" --run-id "$TAG" --label "$a" warm --out "$d/warm.json" > "$d/warm.txt" 2>&1 \
        || { x=$?; rc=1; echo "==> $a warm: exit $x$([ $x = 124 ] && echo ' (timeout 180 s)') (see $d/warm.txt) FAIL"; }
    grep -a '^==>' "$d/warm.txt"
    for s in $(arm_scen "$a"); do
        est=$(sc_est "$s")
        if ! fits $(( est + 15 )); then
            echo "==> $a $s: SKIP (needs ~$est s, $(( ARM_DEADLINE - $(date +%s) )) s left in the arm's cap) WARN"; echo "$s" >> "$d/skipped"; continue; fi
        tup || { echo "==> $a: the test server is gone before $s FAIL"; rc=1; break; }
        mark "$a" "$s"
        if [ "$s" = smoke ]; then
            if ! sc_run "$a" smoke; then
                if [ "$strict" = 1 ]; then
                    gate_fail "$d/gate.json" "v31_smoke.py FAIL (see $d/smoke.txt)"
                    echo "==> $a: v31_smoke.py failed: strict gate, not measured FAIL"
                    mark "$a" end; sleep 2; systemctl --user stop strata-bench.scope; return 3
                fi
                echo "==> $a: v31_smoke.py failed (not a strict arm: measured anyway) WARN"; rc=1
            fi
            continue
        fi
        sc_run "$a" "$s" || { [ "$s" = bdrop ] || rc=1; }   # (bdrop is its own verdict, not the arm's validity)
    done
    if inl "$a" "$BDROP_ARMS" && [ -e "$d/bdrop.json" ]; then   # (drop_park=1 goes over the protocol pipe, not to a log)
        echo "==> $a bdrop: engine.log BDROP lines: $(grep -ac 'strata batch: BDROP [0-9]*: the paused read it held' "$d/engine.log" 2>/dev/null) given up, $(grep -ac 'BDROP ignored' "$d/engine.log" 2>/dev/null) ignored, $(grep -ac 'BDROP [0-9]*: nothing dropped' "$d/engine.log" 2>/dev/null) nothing dropped; server.out give-ways: $(grep -ac 'read yield: gave way at' "$d/server.out" 2>/dev/null) INFO"
    fi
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
    echo "==> $a: memory peak / now $(cat "$d/rss.txt") GiB, engine log $d/engine.log INFO"
    return $rc; }
export -f tup bench_cg rss_peak bench_reclaim smi_rows mark gate_fix gate_fail srv_up arm_run sc_run fits inl arm_scen sc_est sc_cap
export PY PB PB2 DS WP SMOKE UPJ L OUT TIER TPORT TAG MEMMAX PROD_LIMITS LEVELS16 SPLIT_MIN_FREE_MIB SMIQ SRV_START_S SCEN \
    BG2_SCEN LOAD16_ARMS BDROP_ARMS SMOKE_ARMS WARMUP_ARMS CAPTURE_FLOOR_MIB LOAD_FLOOR_MIB MODEL S1_WARM_TOK S1_MID_TOK SPLIT2_SCEN

# ---- after the window (no GPU, production serving again): identity, tables -------------------------------------------------
# load16 <sweep.jsonl> <multiturn.jsonl> <dir> <arms> <base> <tag> <short label suffix> <join path pattern>: the #101/#102
# numbers per arm (agg16 short / long, TTFT p95, decode 1/2/4, mt 16x3 wall / follow-up TTFT, cold 32K joiner), ratios vs
# <base>, the drift band <base> -> <base>2, '==> load16 <arm> vs <base>' verdict lines
load16() { python3 - "$@" <<'PYEOF'
import json, sys
sw_p, mt_p, d, arms, base, tag, ssfx, jpat = sys.argv[1:9]
arms = arms.split()
def jl(p):
    try:
        return [json.loads(x) for x in open(p) if x.strip()]
    except (OSError, ValueError):
        return []
sw = {(r.get("label"), r.get("users")): r for r in jl(sw_p)}
mt = {r.get("label"): r for r in jl(mt_p)}
def g(x, kind, u, k):
    r = sw.get((f"{tag}-{x}-{ssfx if kind == 'short' else kind}", u))
    return None if r is None else r.get(k)
def join(x):
    try:
        return json.load(open(jpat.format(dir=d, arm=x))).get("cold32k") or {}
    except (OSError, ValueError):
        return {}
def one(v):
    return v[0] if isinstance(v, list) and v else (None if isinstance(v, list) else v)
# (metric, getter, higher is better)
M = [("agg16 short tok/s", lambda x: g(x, "short", 16, "agg_out_tps"), True),
     ("agg16 long tok/s", lambda x: g(x, "long", 16, "agg_out_tps"), True),
     ("short TTFT p95 @16 s", lambda x: g(x, "short", 16, "ttft_p95"), False),
     ("long TTFT p95 @16 s", lambda x: g(x, "long", 16, "ttft_p95"), False),
     ("short TTFT p50 @16 s", lambda x: g(x, "short", 16, "ttft_p50"), False),
     ("dec p50 1 user", lambda x: g(x, "short", 1, "dec_tps_p50"), True),
     ("dec p50 2 users", lambda x: g(x, "short", 2, "dec_tps_p50"), True),
     ("dec p50 4 users", lambda x: g(x, "short", 4, "dec_tps_p50"), True),
     ("mt 16x3 wall s", lambda x: (mt.get(f"{tag}-{x}-mt") or {}).get("wall_s"), False),
     ("mt follow-up TTFT p50 s", lambda x: (mt.get(f"{tag}-{x}-mt") or {}).get("follow_ttft_p50"), False),
     ("joiner TTFT s", lambda x: one(join(x).get("joiner_ttft_s")), False),
     ("worst stream gap s", lambda x: join(x).get("worst_max_gap_s"), False)]
def f(v, k=2):
    return "-" if v is None else f"{v:.{k}f}"
V = {x: [fn(x) for _, fn, _ in M] for x in arms}
rep = base + "2" if base + "2" in arms else None
band = [abs(V[rep][i] / V[base][i] - 1) if rep and V[base][i] and V[rep][i] is not None else None for i in range(len(M))]
L = [f"## 16-user load (TESTLOG #101/#102 tools and arguments; window-212.sh)", "",
     f"bench_concurrency greedy: short = levels 1,2,4,8,16 x 2 rounds, 512 tokens, ~100-token prompts (label <tag>-<arm>-{ssfx}); "
     "long = 16 users x 2, ~1K prompts; mt = bench_multiturn 16 users x 3 turns, --doc 8000, greedy; join = "
     "piped_read_join_bench cold32k (a cold 32K joiner beside 4 streams).  Ratio = arm / " + base +
     (f"; band = |{rep} / {base} - 1| (drift); + / - = better / worse outside the band" if rep else "; no repeat arm: no band"), "",
     "| metric | band | " + " | ".join(arms) + " |", "|---|---|" + "---|" * len(arms)]
for i, (name, _, hi) in enumerate(M):
    cells = []
    for x in arms:
        v, b = V[x][i], V[base][i] if base in V else None
        c = f(v, 1 if "tok/s" in name or "dec" in name or "wall" in name else 2)
        if x != base and v is not None and b:
            q = v / b
            mk = ""
            if band[i] is not None and abs(q - 1) > band[i]:
                mk = " +" if (q > 1) == hi else " -"
            c += f" ({q:.3f}{mk})"
        cells.append(c)
    L.append(f"| {name} | {f(band[i], 3)} | " + " | ".join(cells) + " |")
# mt greedy replies vs the base (INFO: the later turns resend the earlier replies, so one difference cascades)
def mrep(x):
    r = mt.get(f"{tag}-{x}-mt") or {}
    fl = r.get("reply_fields") or []
    return {(dict(zip(fl, q)).get("uid"), dict(zip(fl, q)).get("turn")): dict(zip(fl, q)).get("sha256") for q in r.get("replies") or []}
mb = mrep(base)
L += ["", "mt 16x3 replies identical to " + base + " (INFO): " + "; ".join(
    f"{x} {sum(1 for k in set(mb) & set(mrep(x)) if mb[k] == mrep(x)[k])}/{len(set(mb) & set(mrep(x)))}" for x in arms if x != base) if mb else "", ""]
for x in arms:
    if x in (base, rep) or all(v is None for v in V[x]):
        continue
    out = []
    for i, (name, _, hi) in enumerate(M):
        v, b = V[x][i], V[base][i] if base in V else None
        if v is None or not b:
            continue
        q = v / b
        if band[i] is not None and abs(q - 1) > band[i]:
            out.append(f"{name} {q:.3f} ({'better' if (q > 1) == hi else 'WORSE'})")
    key = ", ".join(f"{nm} {f(V[x][i] / V[base][i], 3) if V[x][i] is not None and V[base][i] else '-'}"
                    for i, nm in ((0, "agg16 short"), (1, "agg16 long"), (3, "long TTFT p95"), (9, "mt follow-up TTFT"), (10, "joiner TTFT")))
    L.append(f"==> load16 {x} vs {base}: {key}; outside the drift band: {', '.join(out) or 'nothing'}"
             + ("" if rep else " (no band: no repeat arm)"))
print("\n".join(L))
PYEOF
}
# w1ident <window-1 dir> <dir> <arms>: every arm's fixed ident set vs window 1's PROD (items PROD reproduced in its own
# ident2 / PROD2 there); the ident text is fixed (key perf3-ident), so replies are comparable across windows
w1ident() { python3 - "$@" <<'PYEOF'
import json, sys
from pathlib import Path
w1, d, arms = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3].split()
def rep(p):
    try:
        return json.load(open(p)).get("replies") or {}
    except (OSError, ValueError):
        return {}
def ok(r, q):
    return bool((r.get(q) or {}).get("sha")) and not r[q].get("err")
b = rep(w1 / "PROD" / "ident.json")
refs = [r for r in (rep(w1 / "PROD" / "ident2.json"), rep(w1 / "PROD2" / "ident.json")) if r]
L = [f"## Identity vs window 1's PROD ({w1.name}, fixed ident set; production engine 8b46bbdf + server c724ec81)", ""]
if not b:
    print("\n".join(L + [f"(no {w1 / 'PROD' / 'ident.json'}: not compared)"]))
    sys.exit(0)
stable = [q for q in sorted(b) if ok(b, q) and (not refs or all(ok(r, q) and r[q]["sha"] == b[q]["sha"] for r in refs))]
L += [f"window-1 PROD items reproduced by its own repeats ({len(refs)} repeat set(s)): {len(stable)}/{len(b)}", ""]
for x in arms:
    r = rep(d / x / "ident.json")
    if not r:
        L.append(f"==> identity-w1 {x} vs window-1 PROD: no ident.json - not compared INFO")
        continue
    seq = [q for q in stable if q.endswith("-seq")]
    cnc = [q for q in stable if not q.endswith("-seq")]
    ss = sum(1 for q in seq if ok(r, q) and r[q]["sha"] == b[q]["sha"])
    sc = sum(1 for q in cnc if ok(r, q) and r[q]["sha"] == b[q]["sha"])
    if not refs or len(stable) < max(1, len(b) // 2):
        v = "INCONCLUSIVE"
    elif ss < len(seq):
        v = "FAIL (numerical: c=1 replies differ)"
    elif sc < len(cnc):
        v = "DIFF-conc-only (scheduling-dependent: the c=1 replies are identical) INFO"
    else:
        v = "PASS"
    L.append(f"==> identity-w1 {x} vs window-1 PROD: fixed seq {ss}/{len(seq)}, fixed conc {sc}/{len(cnc)} "
             f"(of {len(stable)} items PROD reproduced) {v}")
print("\n".join(L))
PYEOF
}
# bdrop_md <dir> <arms>: the BDROP verdict and its evidence lines from <arm>/bdrop.json
bdrop_md() { python3 - "$@" <<'PYEOF'
import json, sys
from pathlib import Path
d, arms = Path(sys.argv[1]), sys.argv[2].split()
L = ["## BDROP live (perf3_bench2.py bdrop: cancel a read parked by a give-way, then a new give-way)", ""]
n = 0
for x in arms:
    try:
        j = json.load(open(d / x / "bdrop.json"))
    except (OSError, ValueError):
        continue
    n += 1
    p1, p2 = j.get("phase1") or {}, j.get("phase2") or {}
    tries = p2.get("tries") or []
    L.append(f"==> bdrop: {x}: phase 1 gave way into slot {p1.get('slot')} at {p1.get('at_tokens')} tokens, "
             f"engine BDROP line {'seen' if p1.get('bdrop_line') else 'NOT seen'}; phase 2 gave way into slot {p2.get('slot')}"
             f"{' (same slot S)' if j.get('same_slot_again') else ''} (tries: {', '.join(str(t.get('slot')) for t in tries) or '-'}); "
             f"{'; '.join(j.get('why') or [])} {j.get('verdict', 'PARTIAL: ' + str(j.get('partial')))}")
    L += [f"    evidence: {e}" for e in j.get("evidence") or []]
if not n:
    L.append("(no bdrop.json)")
print("\n".join(L))
PYEOF
}
summarize() { local a
    for a in $DONE_ARMS; do [ "$a" = NEW ] && continue; [ -d "$OUT/$a" ] || continue
        "$PY" -I "$L/compare_replies.py" "$OUT/sweep.requests.jsonl" "$TAG-NEW-conc" "$TAG-$a-conc" > "$OUT/$a/conc-ident.txt" 2>&1
        echo $? > "$OUT/$a/conc-ident.rc"
        "$PY" -I "$L/compare_replies.py" "$OUT/sweep.requests.jsonl" "$TAG-NEW-conc" "$TAG-$a-conc" --users 1 > "$OUT/$a/conc-ident-c1.txt" 2>&1
        echo $? > "$OUT/$a/conc-ident-c1.rc"
        "$PY" -I "$L/compare_replies.py" "$OUT/sweep.requests.jsonl" "$TAG-NEW-long" "$TAG-$a-long" > "$OUT/$a/long-ident.txt" 2>&1
        echo $? > "$OUT/$a/long-ident.rc"; done
    "$PY" -I "$PB" summary --dir "$OUT" --arms "$DONE_ARMS" --base NEW --tag "$TAG" > "$OUT/summary-perf3.md" 2>&1
    "$PY" -I "$DS" table --dir "$OUT" --arms "$DONE_ARMS" --base NEW --ref NEW --tag "$TAG" --levels "$LEVELS16" \
        --perf3-summary "$OUT/summary-perf3.md" 2>&1 \
        | sed 's/base NEW (production as it runs), reference NEW (the candidate engine + server without the lever)/base and reference NEW (the candidate engine + server without the lever; window 2 has no PROD arm, NEW2 = the drift band)/; s/^## Identity (perf3_bench summary: fixed ident set + compare_replies at every level, vs PROD)/## Identity (perf3_bench summary: fixed ident set + compare_replies on the load16 short run at every level, vs NEW)/' \
        > "$OUT/summary.md" || log "decide_summary table failed (see $OUT/summary.md)"
    grep -qE 'production as it runs|^## Identity \(.*vs PROD\)' "$OUT/summary.md" \
        && log "WARN: decide_summary's header wording changed - summary.md still says 'production as it runs' / 'vs PROD' (base and reference are NEW)"
    { echo; load16 "$OUT/sweep.jsonl" "$OUT/multiturn.jsonl" "$OUT" "$DONE_ARMS" NEW "$TAG" conc '{dir}/{arm}/join.json'
      echo; echo "long (16 users) greedy replies vs NEW (INFO): $(for a in $DONE_ARMS; do [ -e "$OUT/$a/long-ident.txt" ] && printf '%s: %s; ' "$a" "$(head -1 "$OUT/$a/long-ident.txt" | cut -c1-90)"; done)"
      echo; w1ident "$W1_DIR" "$OUT" "$DONE_ARMS"
      echo; bdrop_md "$OUT" "$DONE_ARMS"
      echo; echo "load16 order note: here short / long / mt / join run after ident s1 s2 s2x8 s3 (long cold reads, give-ways, conversation-cache fills), in window-212.sh (TESTLOG #101/#102) on a fresh server after a bench_concurrency warm + probe: arms in this window compare fairly with each other (same order), their absolute numbers are NOT directly comparable with #102."
      echo; echo "BG2 is a PROBE, NOT A DEPLOY CANDIDATE (lanes capped at 2 and off with 4 streams): only its s2 / s2x8 during-read numbers count."
    } > "$OUT/summary-extra.md" 2>&1
    python3 - "$OUT/summary.md" "$OUT/summary-extra.md" <<'PYEOF'
import sys
sm, ex = sys.argv[1], open(sys.argv[2]).read().rstrip("\n").split("\n")
out = open(sm).read().rstrip("\n").split("\n")
i = next((k for k, ln in enumerate(out) if ln.startswith("## Verdict lines")), len(out))
out[i:i] = ex + [""]
open(sm, "w").write("\n".join(out) + "\n")
PYEOF
    validity "$OUT" "$DONE_ARMS" "$OUT/summary.md" || log "validity pass failed"
    sed -i 's/^\(==> decide BG2: .*\)$/\1 - PROBE, NOT A DEPLOY CANDIDATE/' "$OUT/summary.md"
    { echo; echo "---"; echo; cat "$OUT/summary-perf3.md"; } >> "$OUT/summary.md"
    tee -a "$OUT/window.log" < "$OUT/summary.md" > /dev/null
    grep -E '^==> (decide|identity|load16|bdrop:|validity)' "$OUT/summary.md" | sed 's/^/    /' | tee -a "$OUT/window.log"
    log "summary: $OUT/summary.md"; }
# validity <dir> <arms> <summary.md>: what decide_summary table does not weigh - the arm's rc, engine restarts, '==> ...
# FAIL' / timeout lines in arm_<x>.txt, scenarios skipped for time, the lowest graph-capture line, the load-phase VRAM
# minimum and throttle rows.  Inserts a '## Run validity' section before '## Verdict lines' and appends 'run
# VALID|INVALID (...)' to every '==> decide' and '==> load16' line.
validity() { python3 - "$1" "$2" "$3" "$CAPTURE_FLOOR_MIB" <<'PYEOF'
import csv, re, sys
from pathlib import Path
d, arms, sm, floor = Path(sys.argv[1]), sys.argv[2].split(), Path(sys.argv[3]), int(sys.argv[4])
RST = re.compile(r"the engine had stopped|the engine did not start|the server ended the engine")
CAP = re.compile(r"capturing the \d+-token window \((\d+) MiB of VRAM free\)")
def rd(p):
    try:
        return p.read_text(errors="replace")
    except OSError:
        return ""
V, rows = {}, ["## Run validity (window-decide2.sh validity)", "",
               "| arm | rc | engine starts | server restart lines | FAIL lines | timeouts | skipped (time) | lowest capture MiB (whole run) | "
               "load-phase min free MiB G0..G3 | throttle rows pcap / thermal+hw (measured) | run |", "|---|---|---|---|---|---|---|---|---|---|---|"]
for x in arms:
    rc = rd(d / f"rc_arm_{x}").strip() or "not run"
    el, so, at = rd(d / x / "engine.log"), rd(d / x / "server.out"), rd(d / f"arm_{x}.txt")
    starts, rst = el.count("engine started:"), len(RST.findall(so))
    fl = [ln for ln in at.splitlines() if ln.startswith("==>") and ln.rstrip().endswith("FAIL")
          and not re.match(r"==> \S+ bdrop", ln)]          # (the BDROP test has its own verdict)
    to = sum("timeout" in ln for ln in fl)
    sk = rd(d / x / "skipped").split()
    cap = [int(v) for v in CAP.findall(el)]
    cm = min(cap) if cap else None
    lf = {}
    for r in csv.reader(rd(d / x / "power-load.csv").splitlines()):
        if len(r) >= 9:
            try:
                lf[r[2]] = min(lf.get(r[2], 1e9), float(r[8]))
            except ValueError:
                pass
    th = [0, 0, 0]
    for r in csv.reader(rd(d / x / "power.csv").splitlines()):
        if len(r) >= 11 and r[1] not in ("boot", "end"):
            try:
                v = int(r[10], 16)
            except ValueError:
                continue
            th[0] += bool(v & 0x4); th[1] += bool(v & 0x68); th[2] += 1
    why = []
    if rc == "skip":
        verdict = "SKIPPED"
    elif rc == "not run":
        verdict = "NOT RUN"
    else:
        if rc != "0":
            why.append(f"rc {rc}")
        if starts > 1 or rst:
            why.append(f"engine restarted ({starts} starts, {rst} server lines)")
        if fl:
            why.append(f"{len(fl)} FAIL line(s)" + (f", {to} timeout(s)" if to else ""))
        if cm is not None and cm < floor:
            why.append(f"capture {cm} MiB < {floor}")
        verdict = "INVALID (" + "; ".join(why) + ")" if why else "VALID"
        if sk:
            verdict += f" (skipped for time: {' '.join(sk)})"
    V[x] = verdict
    rows.append(f"| {x} | {rc} | {starts} | {rst} | {len(fl)} | {to} | {' '.join(sk) or '-'} | {cm if cm is not None else '-'} | "
                f"{'/'.join(str(int(lf[i])) for i in sorted(lf)) or '-'} | {th[0]} / {th[1]} of {th[2]} | {verdict} |")
rows += [""] + [f"==> validity {x}: {V[x]}" for x in arms] + [""]
txt = sm.read_text() if sm.exists() else ""
out = []
for ln in txt.splitlines():
    m = re.match(r"==> (?:decide|load16) (\S+)[: ]", ln)
    out.append(ln + f"; run {V.get(m.group(1), '?')}" if m else ln)
i = next((k for k, ln in enumerate(out) if ln.startswith("## Verdict lines")), len(out))
out[i:i] = rows
sm.write_text("\n".join(out) + "\n")
PYEOF
}

# ---- prep (no GPU; production keeps serving) ------------------------------------------------------------------------------
CONFLICT=
refuse() { if [ "$DRY" = 1 ]; then CONFLICT="${CONFLICT}$1; "; else echo "$1"; exit 1; fi; }   # a dry run only reports
PRODSRC=$(readlink -f "$C/production.json")
cfg_exe() { python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['exe'])" "$1"; }
for f in "$PB" "$PB2" "$DS" "$WP" "$SMOKE" "$UPJ" "$L/bench_concurrency.py" "$L/bench_multiturn.py" "$L/compare_replies.py" \
         "$PRODSRC" "$NEW_SRC" "$NEW_SRV/serve/server.py"; do
    [ -e "$f" ] || { echo "missing $f"; exit 1; }; done
PEXE=$(cfg_exe "$PRODSRC")
[ "$PEXE" = "$PROD_EXE_WANT" ] || { echo "production.json's exe is $PEXE, not $PROD_EXE_WANT: production changed since window 1 - the arms (production.json + changes) would not be what this window expects"; exit 1; }
[ -x "$PEXE" ] || { echo "production's exe $PEXE missing"; exit 1; }
MODEL=$(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['model_name'])" "$PRODSRC")
python3 - "$PRODSRC" "$SPLIT_PROD" <<'PYEOF' || exit 1
import json, sys
c = json.load(open(sys.argv[1]))
if c.get("layer_split") != sys.argv[2] or c.get("parallel") != 12 or "--layer-split" in c["args"] or "--batch-groups" in c["args"]:
    sys.exit(f"production.json: layer_split {c.get('layer_split')} (want {sys.argv[2]}), parallel {c.get('parallel')} (want 12), "
             f"args with --layer-split / --batch-groups: the split / BG2 arms would not change what they say")
PYEOF
python3 -c "import sys; v=[int(x) for x in sys.argv[1].split(',')]; sys.exit(not (len(v)==3 and 0<v[0]<v[1]<v[2]<48))" "$SPLIT_PICK" 2>/dev/null \
    || { echo "SPLIT_PICK '$SPLIT_PICK' is not 3 rising layers below 48 (e.g. 12,25,37)"; exit 1; }
[ "$SPLIT_PICK" != "$SPLIT_PROD" ] || { echo "SPLIT_PICK is production's split $SPLIT_PROD: the SPLIT arm would change nothing"; exit 1; }
case "$PRIO1_ENV" in STRATA_*=*) ;; *) echo "PRIO1_ENV '$PRIO1_ENV' is not STRATA_K=V"; exit 1 ;; esac
case "$BG2_ARGS" in --*) ;; *) echo "BG2_ARGS '$BG2_ARGS' does not look like engine args"; exit 1 ;; esac
for s in $SCEN $BG2_SCEN; do case $s in ident|s1|s2|s2x8|s3) ;; *) echo "SCEN / BG2_SCEN: unknown scenario $s (ident s1 s2 s2x8 s3)"; exit 1 ;; esac; done
[ -x "$NEW_SRC" ] || { echo "$NEW_SRC is not executable"; exit 1; }
SRC_SHA=$(sha256sum "$NEW_SRC" | cut -c1-8); [ "$SRC_SHA" = "$NEW_SHA" ] || { echo "NEW_SRC $NEW_SRC sha256 $SRC_SHA, expected $NEW_SHA (rebuilt?)"; exit 1; }
for k in STRATA_OVERLAP_DECODE_FLOOR STRATA_PIPE_OVERLAP_PRIO BDROP "the paused read it held"; do grep -qa "$k" "$NEW_SRC" || { echo "$NEW_SRC lacks '$k'"; exit 1; }; done
grep -qa -- "${BG2_ARGS%% *}" "$NEW_SRC" || { echo "$NEW_SRC does not know ${BG2_ARGS%% *}"; exit 1; }
SRVS="$NEW_SRV"; case " $ARMS " in *" PROD "*|*" PROD2 "*) SRVS="$SRVS $PROD_SRV" ;; esac
for s in $SRVS; do
    git -C "$s" diff --quiet HEAD -- serve || { echo "$s has uncommitted changes under serve/: the server is not HEAD"; exit 1; }
    [ -z "$(git -C "$s" status --porcelain --untracked-files=all -- serve)" ] || { echo "$s has untracked / unstaged files under serve/"; exit 1; }
    "$PY" -I -c 'import ast,sys; ast.parse(open(sys.argv[1]).read(), sys.argv[1])' "$s/serve/server.py" || { echo "$s/serve/server.py does not parse"; exit 1; }
done
case " $ARMS " in *" PROD "*|*" PROD2 "*) [ "$(git -C "$PROD_SRV" rev-parse --short=8 HEAD)" = "$PROD_SRV_COMMIT" ] || { echo "$PROD_SRV is not at $PROD_SRV_COMMIT"; exit 1; } ;; esac
git -C "$NEW_SRV" merge-base --is-ancestor "$NEW_SRV_COMMIT" HEAD 2>/dev/null || { echo "$NEW_SRV's HEAD does not contain $NEW_SRV_COMMIT"; exit 1; }
SRV_HEAD=$(git -C "$NEW_SRV" rev-parse --short=8 HEAD)
grep -q STRATA_YIELD_BY_EST "$NEW_SRV/serve/server.py" || { echo "$NEW_SRV/serve/server.py lacks STRATA_YIELD_BY_EST"; exit 1; }
grep -q 'layer_split_value' "$NEW_SRV/serve/server.py" || { echo "$NEW_SRV/serve/server.py lacks the layer_split -> --layer-split path"; exit 1; }
for k in 'read yield: gave way at' 'read yield: the engine did not take slot' 'BDROP {b} {q}'; do
    grep -qF "$k" "$NEW_SRV/serve/server.py" || { echo "$NEW_SRV/serve/server.py lacks '$k' (the bdrop test greps it)"; exit 1; }; done
for f in "$L/bench_concurrency.py" "$L/bench_multiturn.py" "$L/compare_replies.py" "$PB" "$DS" "$WP" "$SMOKE" "$UPJ"; do
    "$PY" -I -B "$f" --help > /dev/null 2>&1 || { echo "$f does not load"; exit 1; }; done
"$PY" -I -B "$PB2" bdrop --help > /dev/null 2>&1 || { echo "$PB2 does not load"; exit 1; }
"$PY" -I -B "$PB" --help 2>/dev/null | grep -q -- '--decoders' || { echo "$PB lacks --decoders"; exit 1; }
# another window / bench: a real run refuses, a dry run reports (window 1 may be running while this is checked)
if [ "$DRY" = 1 ]; then CONFLICT="${CONFLICT}(port $TPORT not probed in a dry run); "
else curl -s -m 2 "http://127.0.0.1:$TPORT/health" > /dev/null && refuse "port $TPORT already serves something: the test servers need it"; fi
systemctl --user is-active -q strata-bench.scope && refuse "strata-bench.scope is active: another bench is running"
for u in "$RUNIT.timer" "$GUNIT.service" decide-restore.timer decide-guard.service p0-restore.timer p0-guard.service \
         perf3-restore.timer perf3-guard.service borrow-restore.timer borrow-guard.service; do
    systemctl --user is-active -q "$u" && refuse "$u is active: another window (window 1?)"; done
systemctl --user is-active -q strata-window-decide.service && refuse "strata-window-decide.service (window 1) is still running"
MYPG=$(ps -o pgid= -p $$ | tr -d ' '); ANC=" $$ "; p=$$
while p=$(ps -o ppid= -p "$p" 2>/dev/null | tr -d ' '); [ -n "$p" ] && [ "$p" -gt 1 ]; do ANC="$ANC$p "; done
OTHER=$(ps -eo pid=,pgid=,args= | awk -v pg="$MYPG" -v anc="$ANC" '$2 != pg && index(anc, " " $1 " ") == 0 && $0 ~ /(window|deploy)-[A-Za-z0-9_-]+[.]sh/ {print $1}' | tr '\n' ' ')
[ -n "$OTHER" ] && refuse "another window / deploy script runs (PIDs $OTHER): not starting"
# the power limit: one level for every arm
LIM0=$(limits)
if [ "$POWER_WANT" != any ]; then
    for w in $LIM0; do [ "$w" = "$POWER_WANT" ] || { echo "power limits are '$LIM0' W, not $POWER_WANT on every GPU (night mode back? POWER_WANT=any to run anyway)"; exit 1; }; done
    [ "$(echo $LIM0 | wc -w)" = 4 ] || { echo "power limits '$LIM0': not 4 GPUs"; exit 1; }
fi
# production's server env (the drop-ins' STRATA_* keys, read now): every test server gets it
SRVENV=$(systemctl --user show strata.service -p Environment --value | tr ' ' '\n' | grep '^STRATA_' | tr '\n' ' ')
for k in STRATA_ADMIT_BY_NEW STRATA_YIELD_SHORT STRATA_YIELD_MIN_LEFT STRATA_YIELDS_MAX STRATA_ADMIT_SHORT_FIRST; do
    case " $SRVENV " in *" $k="*) ;; *) echo "production's server env lacks $k (drop-ins changed?): $SRVENV"; exit 1 ;; esac; done
case " $SRVENV " in *" STRATA_YIELD_SHORT=0 "*) echo "production's STRATA_YIELD_SHORT=0: no give-way, the bdrop test cannot run"; exit 1 ;; esac
case " $SRVENV " in *" STRATA_YIELD_BY_EST="*) echo "production's server env already has YIELD_BY_EST: NEW would not differ from production as window 1's NEW did"; exit 1 ;; esac
for k in STRATA_PIPE_OVERLAP=1 STRATA_PIPE_OVERLAP_PRIO=0 STRATA_SPEC_LANES=4; do   # what the arms change
    python3 -c "import json,sys; e=json.load(open(sys.argv[1]))['env']; k,v=sys.argv[2].split('='); sys.exit(e.get(k)!=v)" "$PRODSRC" "$k" \
        || { echo "production.json's env does not have $k: the arms would not change what they say"; exit 1; }; done
PRODCFG_SHA=$(sha256sum "$PRODSRC" | cut -c1-16); PROD_SHA=$(sha256sum "$PEXE" | cut -c1-16)
PMAIN=$(systemctl --user show -p MainPID --value strata.service 2>/dev/null)
PROD_LIMITS=$(awk '/^Max open files|^Max locked memory/ {print $(NF-2)}' "/proc/${PMAIN:-0}/limits" 2>/dev/null | tr '\n' ' ')
PROD_LIMITS=${PROD_LIMITS:-"? ? "}
W1_NOTE="window 1 reference $W1_DIR/PROD/ident.json: $([ -f "$W1_DIR/PROD/ident.json" ] && echo present || echo 'NOT there yet (identity vs window-1 PROD is skipped unless it exists by the summary)')"
DETACHED=
grep -qE '/strata-window-[^/]*[.]service$' /proc/$$/cgroup 2>/dev/null && DETACHED="unit $(sed -n 's#.*/##p' /proc/$$/cgroup | head -1)"
[ -z "$DETACHED" ] && [ $(( 0x$(awk '/^SigIgn:/ {print $2}' /proc/$$/status) & 1 )) = 1 ] && DETACHED="nohup (SIGHUP ignored)"
if [ -z "$DETACHED" ]; then
    if [ "${WINDOW_ATTACHED_OK:-0}" = 1 ]; then DETACHED="attached (WINDOW_ATTACHED_OK=1)"
    elif [ "$DRY" != 1 ]; then echo "not detached: start it with systemd-run --user --unit=strata-window-decide2 ... (see --help) or nohup, or set WINDOW_ATTACHED_OK=1"; exit 1
    else DETACHED="NOT detached (a real run would refuse: see --help)"; fi
fi
copy_exe() { local src=$1 dst=$2 sha=$3
    if [ -e "$dst" ]; then [ "$(sha256sum "$dst" | cut -c1-8)" = "$sha" ] || { echo "$dst exists with another sha256"; return 1; }
    else cp "$src" "$dst.tmp" && chmod 755 "$dst.tmp" && mv "$dst.tmp" "$dst" || { echo "cannot copy $src"; return 1; }
        [ "$(sha256sum "$dst" | cut -c1-8)" = "$sha" ] || { echo "$dst: sha256 changed while copying"; return 1; }; fi; }
if [ "$DRY" != 1 ]; then
    systemctl --user is-active -q strata.service || { echo "strata.service is not active: start it first"; exit 1; }
    for p in $(gpu_apps); do [ "$(readlink -f "/proc/$p/exe" 2>/dev/null)" = "$(readlink -f "$PEXE")" ] \
        || { echo "GPU process $p ($(readlink -f "/proc/$p/exe" 2>/dev/null)) is not production's engine: not starting"; exit 1; }; done
    copy_exe "$NEW_SRC" "$NEW_EXE" "$NEW_SHA" || exit 1
else
    [ -e "$NEW_EXE" ] && { [ "$(sha256sum "$NEW_EXE" | cut -c1-8)" = "$NEW_SHA" ] || { echo "$NEW_EXE exists with another sha256"; exit 1; }; }
fi
mkdir -p "$OUT"
log "window prep $TAG ($DETACHED; production's limits nofile/memlock: $PROD_LIMITS): arms $ARMS; power $(pwr); production $(basename "$PRODSRC") sha256 $PRODCFG_SHA, exe $(basename "$PEXE") sha256 $PROD_SHA, split $SPLIT_PROD; new $NEW_EXE ($NEW_SRC sha256 $SRC_SHA); new server $NEW_SRV @$SRV_HEAD (contains $NEW_SRV_COMMIT); SPLIT_PICK $SPLIT_PICK (gate floors: loaded $SPLIT_MIN_FREE_MIB, capture $CAPTURE_FLOOR_MIB, load phase $LOAD_FLOOR_MIB MiB); PRIO1_ENV $PRIO1_ENV; BG2_ARGS $BG2_ARGS; model $MODEL; $W1_NOTE; production's server env: $SRVENV"

# per-arm files: config.json (production.json with exe / env / log / port / layer_split / args changed), server.env,
# arm.json (what the arm changes), split, gate_strict (a failed boot gate / smoke ends the arm)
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
json.dump({"arm": arm, "exe": exe, "exe_name": os.path.basename(exe), "split": c.get("layer_split"),
           "changes": " ".join(ch) or "none"}, open(meta, "w"), indent=1)
PYEOF
    { echo "SERVER_DIR=$sdir"; for kv in $SRVENV $sx; do echo "$kv"; done; } > "$d/server.env"
    echo "${split:-$SPLIT_PROD}" > "$d/split"
    { [ "${split:-$SPLIT_PROD}" != "$SPLIT_PROD" ] || [ -n "$xargs" ]; } && : > "$d/gate_strict"
    return 0; }
cfg_line() { log "    [cfg] $1: exe $(basename "$(cfg_exe "$OUT/$1/config.json")"), server $(sed -n 's/^SERVER_DIR=//p' "$OUT/$1/server.env"), split $(cat "$OUT/$1/split")$([ -e "$OUT/$1/gate_strict" ] && echo ' (gate strict)'), changes vs production: $(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["changes"])' "$OUT/$1/arm.json"); scenarios: $(arm_scen "$1")$([ "$1" = BG2 ] && echo ' - PROBE, NOT A DEPLOY CANDIDATE')"; }
YBE=STRATA_YIELD_BY_EST=1; OFF="-STRATA_OVERLAP_DECODE_FLOOR -STRATA_OVERLAP_DECODE_FLOOR_CAP_MS"
mkarm_named() {
    case $1 in
        PROD|PROD2) mkarm "$1" "$PEXE" "$PROD_SRV" "" "" "" ;;
        NEW|NEW2) mkarm "$1"  "$NEW_EXE" "$NEW_SRV" "$YBE" "" "" $OFF ;;
        PRIO1)  mkarm PRIO1  "$NEW_EXE" "$NEW_SRV" "$YBE" "" "" $OFF $PRIO1_ENV ;;
        SPLIT)  mkarm SPLIT  "$NEW_EXE" "$NEW_SRV" "$YBE" "$SPLIT_PICK" "" $OFF ;;
        SPLIT2) mkarm SPLIT2 "$NEW_EXE" "$NEW_SRV" "$YBE" "$SPLIT_PICK" "" $OFF ;;   # thermal / drift control: s2 only
        PRIO1S) mkarm PRIO1S "$NEW_EXE" "$NEW_SRV" "$YBE" "$SPLIT_PICK" "" $OFF $PRIO1_ENV ;;   # split + PRIO1
        BG2)    mkarm BG2    "$NEW_EXE" "$NEW_SRV" "$YBE" "" "$BG2_ARGS" $OFF ;;
        *) echo "unknown arm $1 (NEW PRIO1 SPLIT PRIO1S BG2 SPLIT2 NEW2; optional PROD PROD2)"; return 1 ;;
    esac; }
RUN_ARMS=
for a in $ARMS; do
    case " $RUN_ARMS " in *" $a "*) echo "arm $a listed twice"; exit 1 ;; esac
    mkarm_named "$a" || exit 1
    RUN_ARMS="$RUN_ARMS $a"
done
RUN_ARMS=${RUN_ARMS# }
case " $RUN_ARMS " in *" NEW "*) ;; *) log "note: no NEW arm - the ratios, the identity and the load16 table have no reference" ;; esac
case " $RUN_ARMS " in *" NEW2 "*) ;; *) log "note: no NEW2 arm - no drift band, no identity self-check of NEW" ;; esac
for a in $RUN_ARMS; do cfg_line "$a"; done
NEED_S=180; for a in $RUN_ARMS; do NEED_S=$(( NEED_S + $(arm_est "$a") )); done
# the time kept for NEW2 while another arm decides whether it still fits
keep_for() { local k; for k in NEW2 SPLIT2; do case " $RUN_ARMS " in *" $k "*) [ "$1" != $k ] && [ ! -e "$OUT/rc_arm_$k" ] && { arm_est $k; return; } ;; esac; done; echo 0; }
BUDGET_S=$(( WINDOW_S - RESERVE ))
BUDGET_MSG="budget: arms + stop/restart ~$(( NEED_S / 60 )) min ($NEED_S s) of $(( BUDGET_S / 60 )) min for arm starts (WINDOW_S $WINDOW_S - RESERVE $RESERVE), slack $(( (BUDGET_S - NEED_S) / 60 )) min ($(( BUDGET_S - NEED_S )) s); per arm: $(for a in $RUN_ARMS; do printf '%s %d s (~%d min), ' "$a" "$(arm_est "$a")" $(( ($(arm_est "$a") + 30) / 60 )); done | sed 's/, $//')"
if [ "$NEED_S" -gt "$BUDGET_S" ]; then
    BUDGET_MSG="$BUDGET_MSG; WARN: the arms do not fit - the last arms before NEW2 are skipped (drop s1/s3 from SCEN, fewer LOAD16_ARMS, or a larger WINDOW_S)"
fi
for a in $RUN_ARMS; do [ "$(arm_est "$a")" -gt "$ARM_CAP" ] && BUDGET_MSG="$BUDGET_MSG; WARN: $a expects $(arm_est "$a") s > ARM_CAP $ARM_CAP s: its last scenarios will be skipped"; done
log "$BUDGET_MSG"

if [ "$DRY" = 1 ]; then
    echo "launch: $DETACHED"
    [ -n "$CONFLICT" ] && echo "dry run: a real run would refuse now: $CONFLICT" || echo "dry run: no conflicting window / bench / unit found"
    echo "dry run: prep checks and configs ok (written to $OUT, removed on exit); production untouched; nothing posted; no unit armed"
    echo "plan: outage expected ~$(( NEED_S / 60 )) min; hard cap $(( WINDOW_S / 60 )) min, arms start until $(( (WINDOW_S - RESERVE) / 60 )) min ($(( $(keep_for x) / 60 )) min of it kept for NEW2), watchdog at $(( (WINDOW_S - 240) / 60 )) min, $RUNIT.timer at +$(( (WINDOW_S + 600) / 60 )) min"
    echo "  power now: $(pwr)(start check: $POWER_WANT W on every GPU)"
    echo "  1 checks: production loaded, every GPU process its engine; $RUNIT.timer + $GUNIT.service armed; strata.service stopped; GPUs free"
    post "**GPU-Messfenster decide2 läuft seit HH:MM:** Produktion pausiert ~$(( NEED_S / 60 )) min (max. $(( WINDOW_S / 60 ))), Arme $RUN_ARMS ... (sent only after the stop)"
    for a in $RUN_ARMS; do
        echo "  step arm_$a (expected ~$(( $(arm_est "$a") / 60 )) min = $(arm_est "$a") s, cap $(( ARM_CAP / 60 )) min; skipped when it no longer fits)$([ "$a" = BG2 ] && echo ' - PROBE, NOT A DEPLOY CANDIDATE'):"
        echo "    server $(sed -n 's/^SERVER_DIR=//p' "$OUT/$a/server.env")/serve/server.py on 127.0.0.1:$TPORT in strata-bench.scope (MemoryMax $MEMMAX), tier $TIER/$a (fresh), exe $(basename "$(cfg_exe "$OUT/$a/config.json")"), split $(cat "$OUT/$a/split")"
        echo "    changes: $(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["changes"])' "$OUT/$a/arm.json")"
        echo "    boot gate (decide_summary gate, floor $SPLIT_MIN_FREE_MIB MiB; gate_fix: loaded$([ -e "$OUT/$a/gate_strict" ] && echo ", capture >= $CAPTURE_FLOOR_MIB MiB, load-phase min free per GPU >= $LOAD_FLOOR_MIB MiB$([ "$a" != BG2 ] && echo ', 4 lanes')"))$([ -e "$OUT/$a/gate_strict" ] && echo ': STRICT - a failure ends the arm unmeasured' || echo ': logged; a load failure ends the arm')"
        for s in warm $(arm_scen "$a"); do
            case $s in
                warm) echo "      [warm] perf3_bench warm (1 request, 8 tokens)" ;;
                smoke) echo "      [smoke ~$(sc_est smoke) s, cap $(sc_cap smoke) s] $SMOKE --url http://127.0.0.1:$TPORT --model $MODEL --label $TAG-$a --out \$OUT/smoke.jsonl$([ -e "$OUT/$a/gate_strict" ] && echo ' (STRICT: a FAIL ends the arm)')" ;;
                ident2) echo "      [ident2 ~$(sc_est ident2) s, cap $(sc_cap ident2) s] ident again after s3 (the base's self-consistency; identity verdicts do not hang on NEW2 alone)" ;;
                ident|s1|s2|s3) "$PY" -I -B "$PB" "$s" --dry-run --run-id "$TAG" --url "http://127.0.0.1:$TPORT" | sed "s/^  \[$s\]/      [$s ~$(sc_est "$s") s, cap $(sc_cap "$s") s]/" ;;
                s2x8) "$PY" -I -B "$PB" s2 --dry-run --run-id "${TAG}e" --url "http://127.0.0.1:$TPORT" --decoders 8 --no-solo | sed "s/^  \[s2\]/      [s2x8 ~$(sc_est s2x8) s, cap $(sc_cap s2x8) s]/" ;;
                short) echo "      [short ~$(sc_est short) s, cap $(sc_cap short) s] bench_concurrency.py --url http://127.0.0.1:$TPORT --temperature 0 --label $TAG-$a-conc --levels $LEVELS16 --rounds 2 --max-tok 512 --prompt-tok 100 --out \$OUT/sweep.jsonl" ;;
                long) echo "      [long ~$(sc_est long) s, cap $(sc_cap long) s] bench_concurrency.py --url http://127.0.0.1:$TPORT --temperature 0 --label $TAG-$a-long --levels 16 --rounds 2 --max-tok 512 --warmup 0 --out \$OUT/sweep.jsonl" ;;
                mt) echo "      [mt ~$(sc_est mt) s, cap $(sc_cap mt) s] bench_multiturn.py --url http://127.0.0.1:$TPORT --users 16 --turns 3 --doc 8000 --temperature 0 --label $TAG-$a-mt --out \$OUT/multiturn.jsonl" ;;
                join) echo "      [join ~$(sc_est join) s, cap $(sc_cap join) s] $UPJ --port $TPORT --scenarios cold32k --out \$OUT/$a/join.json" ;;
                bdrop) "$PY" -I -B "$PB2" bdrop --dry-run --run-id "$TAG" --url "http://127.0.0.1:$TPORT" --engine-log "\$OUT/$a/engine.log" --server-log "\$OUT/$a/server.out" | sed "s/^  \[bdrop\]/      [bdrop ~$(sc_est bdrop) s, cap $(sc_cap bdrop) s]/" ;;
                warmup) echo "      [warmup ~$(sc_est warmup) s, cap $(sc_cap warmup) s] $WP --url http://127.0.0.1:$TPORT --reps 2" ;;
            esac
        done
        echo "      power-load.csv every 5 s from the server start to the gate; power.csv every 30 s + at each scenario start ($SMIQ); temperatures at the start, max / SM clocks / throttle rows at the end"
    done
    echo "  then: production restarted (EXIT trap / $GUNIT.service / $RUNIT.timer), health checked; compare_replies per arm vs NEW (load16 short = <tag>-<arm>-conc, all levels and c=1; long INFO); perf3_bench summary --base NEW -> summary-perf3.md; decide_summary table --base NEW --ref NEW --levels $LEVELS16 -> summary.md; + load16 table, identity vs window-1 PROD ($W1_DIR, read only), BDROP evidence, validity; hub post"
    # self-tests (CPU only, files of earlier windows read only)
    miss=$(bash -c 'for f in tup bench_cg rss_peak bench_reclaim smi_rows mark gate_fix gate_fail srv_up arm_run sc_run fits inl arm_scen sc_est sc_cap; do declare -F "$f" > /dev/null || echo "function $f"; done
        for v in PY PB PB2 DS WP SMOKE UPJ L OUT TIER TPORT TAG MEMMAX PROD_LIMITS LEVELS16 SPLIT_MIN_FREE_MIB SMIQ SRV_START_S SCEN BG2_SCEN LOAD16_ARMS BDROP_ARMS SMOKE_ARMS CAPTURE_FLOOR_MIB LOAD_FLOOR_MIB MODEL; do [ -n "${!v:-}" ] || echo "variable $v"; done
        [ "$(arm_scen BG2)" = "$BG2_SCEN" ] || echo "arm_scen BG2 = $(arm_scen BG2)"' | tr '\n' ' ')
    [ -z "$miss" ] && echo "  self-test: every function / variable arm_run needs is exported (step shell), arm_scen BG2 = '$BG2_SCEN': PASS" || { echo "  self-test: missing in the step shell: $miss FAIL"; exit 1; }
    st=$(bash -c 'mkdir -p "$OUT/selftest"; smi_rows selftest' | head -1)
    [ -n "$st" ] && echo "  self-test: power row '$st' ($(echo "$st" | tr ',' '\n' | wc -l) columns, want 11): $([ "$(echo "$st" | tr ',' '\n' | wc -l)" = 11 ] && echo PASS || echo FAIL)" || echo "  self-test: no power row from nvidia-smi WARN"
    r=$(ARM_DEADLINE=$(( $(date +%s) + 100 )) bash -c 'fits 50 && echo y || echo n; fits 200 && echo y || echo n' | tr -d '\n')
    [ "$r" = yn ] && echo "  self-test: fits() against ARM_DEADLINE: PASS" || { echo "  self-test: fits() gave '$r', want 'yn' FAIL"; exit 1; }
    G=$L/results/p0-window-20261203-001204/NEW/engine.log
    if [ -f "$G" ]; then
        "$PY" -I -B "$DS" gate --log "$G" --arm selftest --split "$SPLIT_PROD" --min-free "$SPLIT_MIN_FREE_MIB" --out "$OUT/selftest/gate.json" | sed 's/^/  self-test (P0 NEW engine.log): /'
        "$PY" -I -B "$DS" gate --log "$G" --arm selftest --split "$SPLIT_PICK" --out "$OUT/selftest/gate2.json" > /dev/null && { echo "  self-test: the gate passed a wrong split FAIL"; exit 1; } || echo "  self-test: the gate refuses a wrong split ($SPLIT_PICK on a 14,26,37 log): PASS"
    fi
    echo '{"verdict": "PASS", "why": [], "lanes": [4, "0,3,6,9"], "capture_min": 1105}' > "$OUT/selftest/g-ok.json"
    for n in cap load okload; do cp "$OUT/selftest/g-ok.json" "$OUT/selftest/g-$n.json"; done
    echo '{"verdict": "PASS", "why": [], "lanes": null, "capture_min": 1105}' > "$OUT/selftest/g-lanes.json"
    printf '1,load,0,380,100,40,1800,20000,2000,5,0x0\n1,load,1,380,100,40,1800,22000,850,5,0x0\n' > "$OUT/selftest/pl-low.csv"
    printf '1,load,0,380,100,40,1800,20000,2000,5,0x0\n1,load,1,380,100,40,1800,22000,1500,5,0x0\n' > "$OUT/selftest/pl-ok.csv"
    gv() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["verdict"])' "$1"; }
    gate_fix t "$OUT/selftest/g-none.json" 0 1 900 0 /dev/null > /dev/null; gate_fix t "$OUT/selftest/g-ok.json" 1 1 900 900 "$OUT/selftest/pl-ok.csv" > /dev/null
    gate_fix t "$OUT/selftest/g-lanes.json" 1 1 900 0 /dev/null > /dev/null; gate_fix t "$OUT/selftest/g-cap.json" 1 0 1200 0 /dev/null > /dev/null
    gate_fix t "$OUT/selftest/g-load.json" 1 1 900 900 "$OUT/selftest/pl-low.csv" > /dev/null; gate_fix t "$OUT/selftest/g-okload.json" 1 1 900 0 "$OUT/selftest/pl-low.csv" > /dev/null
    r="$(gv "$OUT/selftest/g-none.json") $(gv "$OUT/selftest/g-ok.json") $(gv "$OUT/selftest/g-lanes.json") $(gv "$OUT/selftest/g-cap.json") $(gv "$OUT/selftest/g-load.json") $(gv "$OUT/selftest/g-okload.json")"
    [ "$r" = "FAIL PASS FAIL FAIL FAIL PASS" ] && echo "  self-test: gate_fix (no gate.json / ok / no lanes / capture below floor / load phase below floor / load floor off -> $r): PASS" || { echo "  self-test: gate_fix gave '$r', want 'FAIL PASS FAIL FAIL FAIL PASS' FAIL"; exit 1; }
    gate_fail "$OUT/selftest/g-ok.json" "v31_smoke.py FAIL"; [ "$(gv "$OUT/selftest/g-ok.json")" = FAIL ] && echo "  self-test: gate_fail (smoke): PASS" || { echo "  self-test: gate_fail FAIL"; exit 1; }
    "$PY" -I -B "$PB2" bdrop --self-test | sed 's/^/  self-test: /'
    W0=$L/results/perf3-window-20261202-224156       # an older window (PROD / NEW / PROD2 ident.json) standing in for window 1
    if [ -d "$W0" ]; then
        "$PY" -I -B "$DS" table --dir "$W0" --arms "PROD NEW F25 PROD2" --tag p3w12022241 --levels 1,8,12 --perf3-summary "$W0/summary.md" > "$OUT/selftest/table.md" 2>&1 \
            && echo "  self-test: decide_summary table on $(basename "$W0") ($(grep -c '^|' "$OUT/selftest/table.md") table rows, $(grep -c '^==> decide' "$OUT/selftest/table.md") verdict lines): PASS" \
            || { echo "  self-test: decide_summary table failed: $(tail -3 "$OUT/selftest/table.md")"; exit 1; }
        validity "$W0" "PROD NEW F25 PROD2" "$OUT/selftest/table.md" && grep '^==> \(validity\|decide\)' "$OUT/selftest/table.md" | head -3 | sed 's/^/  self-test validity: /' \
            || { echo "  self-test: validity failed FAIL"; exit 1; }
        w1ident "$W0" "$W0" "NEW F25 PROD2" | grep -E '^(==>|window-1)' | sed "s/^/  self-test w1ident ($(basename "$W0") as window 1): /"
    fi
    WG=$L/results/w212g
    if [ -f "$WG/sweep.jsonl" ]; then
        load16 "$WG/sweep.jsonl" "$WG/multiturn.jsonl" "$WG" "PT QP Q8k Q8k-r2 Xo" PT w212 short '{dir}/join-{arm}.json' > "$OUT/selftest/load16.md" 2>&1
        x=$(grep '^| agg16 short' "$OUT/selftest/load16.md")
        case "$x" in *529.1*) echo "  self-test: load16 on w212g (TESTLOG #102: PT agg16 short 529.1): PASS - $(echo "$x" | cut -c1-160)" ;;
                     *) echo "  self-test: load16 on w212g: '$x' does not hold PT's 529.1 FAIL"; cat "$OUT/selftest/load16.md" | head -20; exit 1 ;; esac
        grep '^==> load16' "$OUT/selftest/load16.md" | head -2 | cut -c1-220 | sed 's/^/  self-test load16: /'
    fi
    echo "  $W1_NOTE"
    exit 0
fi

# ---- the window -----------------------------------------------------------------------------------------------------------
for _ in $(seq 180); do prod_loaded && break; sleep 5; done
prod_loaded || { echo "production does not report loaded: not stopping it"; exit 1; }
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
post "**GPU-Messfenster decide2 läuft seit $(date +%H:%M):** Produktion (Port 8090) pausiert ~$(( NEED_S / 60 )) min, spätestens nach $(( WINDOW_S / 60 )) min automatisch zurück mit demselben Stand. Arme: $RUN_ARMS (PRIO1 unter der 16-User-Last aus #101/#102, Layer-Split $SPLIT_PICK, BG2 als Probe, BDROP live im NEW-Arm; Testserver nur auf 127.0.0.1:8091; Powerlimit $(echo $LIM0) W). Bitte die Aufrufe in dieser Zeit nicht in Statistiken zählen."
( sleep $(( WINDOW_S - 240 )); tr '\0' ' ' < /proc/$$/cmdline 2>/dev/null | grep -q window-decide2 && kill -TERM $$ ) 2>/dev/null & WD=$!
for _ in $(seq 60); do ss -Hltn 'sport = :8090' | grep -q . || break; sleep 2; done
free_gpus || on_sig "GPUs not free"

run_arm() { STEP_KEEP=$(keep_for "$1"); DONE_ARMS="${DONE_ARMS:+$DONE_ARMS }$1"; step "arm_$1" "$(arm_est "$1")" "$ARM_CAP" arm_run "$1"; }
for a in $RUN_ARMS; do run_arm "$a"; done
exit 0                                           # -> EXIT trap: production back, health, summary, hub post

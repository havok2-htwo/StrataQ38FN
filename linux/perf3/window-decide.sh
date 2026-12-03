#!/usr/bin/env bash
# GPU A/B window "decide" (Performance3.0, after P0 / TESTLOG #107): which stage-0 lever goes into production.  P0 showed
# that decode beside a long overlapped read is bounded by pipeline stage 0 on GPU0 (14 layers, ~95 % busy even alone, no
# preemption).  This window measures the levers against production as it runs, at the constant 380 W power limit (night
# mode is off; the limit is checked before the start and logged per GPU at every arm start and every 30 s).
# One fresh test server per arm on 127.0.0.1:8091 (never 8090), measured with perf3_bench.py + bench_concurrency.py,
# tabled by decide_summary.py.
# Arms (default order; ARMS="..." runs a subset; PROD first (identity base), PROD2 last (drift band); time is kept for
# PROD2: another arm is skipped when it would not leave PROD2 its expected time):
#   PROD    production as it runs: engine Strata/engine/strata-212q50-8b46bbdf, server Strata-143-prod (c724ec81),
#           production.json's env, split 14,26,37
#   NEW     engine strata-212q50-p1pace-43299e95 (floor off), server Strata-143-yfix HEAD (contains 9741eebe) +
#           STRATA_YIELD_BY_EST=1; the reference of every NEW-based arm.  Only here: warmup_probe.py --reps 2
#   PRIO1   NEW + STRATA_PIPE_OVERLAP_PRIO=1 (the windows' streams at the greatest priority; P0's best lever)
#   PUMP    NEW server, engine strata-212q50-p2host-<sha8> (Strata-212q50-p2host 49bec145 = p1pace + the pump) +
#           STRATA_OVERLAP_PUMP_FAST=1 (stage 0's windows launch first beside an overlapped read, 1 us timer slack)
#   SPLITA  NEW + "layer_split" 12,25,37 (GPU0 -2 layers -> GPU1/GPU2 +1 each; predicted free 3773/1412/1604/2637 MiB)
#   SPLITB  NEW + "layer_split" 13,26,38 (GPU0 -1 -> GPU1, GPU3 -1 -> GPU2: both pipeline ends; free 2472/1412/1366/4169)
#   PRIO1S  NEW + PRIO1 + the better split: PRIO1S_SPLIT=auto (default) picks among SPLITA/SPLITB/SPLITC whose boot gate
#           passed the best mean ratio vs NEW of (s2, s2x8 decode during the read; s2, s2x8 read tok/s) - decided at run
#           time after the split arms; A|B|C forces one.  Skipped when no split arm passed.
#   PROD2   PROD again (ABA: the drift / noise band of every number, the base's identity self-check)
#   optional (not in the default list): SPLITC = NEW + 13,25,37 (the safe fallback, every card >= 1.6 GiB; also run
#           automatically once when SPLITA or SPLITB fails its boot gate, SPLIT_FALLBACK=1), BG2 = NEW + engine arg
#           --batch-groups 2 (packing 4 streams into 2 groups x 2 rows; confounded: lanes capped at 2 and off with 4
#           streams, graph widths up to 6 on CUDA0).  The packing analysis' decoy-admission arms (PACK3 / PACK2) need a
#           client that admits decoys in order - perf3_bench has none, so they are not part of this window.
# Boot gate (decide_summary.py gate, every arm): the engine runs the arm's split; all 4 cards "keep their own prompt
# buffers ... no loan"; 100 % of the experts resident and 24576 on the token graph hit path; "VRAM free with everything
# loaded" >= SPLIT_MIN_FREE_MIB (1100: production's CUDA0 has 1171) on every card.  gate_fix (this script) adds: the
# server / engine loaded at all (a load failure - OOM before READY, the server's no-drafter / MTP retry, no READY in
# SRV_START_S - is a gate FAIL, and srv_up stops waiting as soon as server.out / engine.log say so); for strict arms
# other than BG2 4 spec lanes and the lowest boot graph-capture line >= CAPTURE_FLOOR_MIB (900; production ~1100).
# For an arm that changes the split (or BG2) a failed gate ends the arm before any measurement (it would measure a
# lending card); on production's split it is logged only, except a load failure, which always ends the arm.
# Per arm (one server start, empty tier dir STRATA_CONV_TIER_DIR=$TIER/<arm>; config = production.json with exe / env /
# log / port / layer_split / args changed; power-load.csv every 5 s from the server start to the gate, power.csv every
#   30 s and at every scenario start, both with clocks_event_reasons.active; marks.txt; the tier dir removed after the arm):
#   start ~1.5-2.2 min; warm; ident (identity vs PROD) ~0.3; s1 ~0.9; s2 (solo 100K read, 4 streams alone, a cold 100K
#   read beside them) ~1.1; s2x8 (8 streams + a cold 100K read, no solo) ~0.9; s3 (2 and 4 cold 60K reads beside 4
#   streams) ~1.7; [PROD: ident2 ~0.3]; conc = bench_concurrency 1,4,8,12 users, greedy (pure decode without reads +
#   compare_replies identity) ~1.1; [NEW: warmup_probe.py --reps 2 ~3-4]; stop ~0.3 = ~8.5 min (ARM_EST 9 min, NEW
#   +5 min, PROD +0.5 min; ARM_CAP 20 min hard cap per arm).
# Default 8 arms ~77.5 min + production stop / restart ~3 min = ~81 min; WINDOW_S (default 5400 s = 90 min, counted from
# production's stop): an arm that no longer fits is skipped (logged), at WINDOW_S - 4 min a watchdog ends the window,
# production comes back.  A SPLITC fallback (+9 min) leaves PRIO1S too little time: it is then skipped, PROD2 still runs.
# Test servers run like production's unit (env -i + unit-like env + production's server STRATA_* + the arm's, LimitNOFILE
# 65536, GGUF page cache reclaimed after load) in strata-bench.scope (MemoryMax $MEMMAX).
# Safety (as window-perf3.sh / window-p0.sh): production is stopped only after it reports loaded and every GPU process is
# its engine; it is started again on EVERY exit path (EXIT trap, a SIGKILL of this script via the transient decide-guard
# .service, and the timer decide-restore.timer at WINDOW_S + 10 min); then checked healthy (8090/health ok + loaded,
# production.json unchanged, its engine running).  Nothing is sent to 8090 while production is stopped except the
# restore's health polls; every bench call goes to 127.0.0.1:8091 (perf3_bench refuses 8090 itself).  production.json,
# strata.service and its drop-ins are only read.  Start / end are posted to the AITalk hub thread 12.
#   ./window-decide.sh --dry-run   # checks + configs (temp dir, removed) + the plan + parser self-tests; no GPU / 8090
#   The window runs ~80 min: start it DETACHED (it refuses otherwise; WINDOW_ATTACHED_OK=1 overrides):
#     systemctl --user reset-failed strata-window-decide 2>/dev/null
#     systemd-run --user --unit=strata-window-decide --collect -p KillMode=mixed -p TimeoutStopSec=1200 \
#         -p Environment=PATH=/usr/local/cuda-13.0/bin:/usr/local/bin:/usr/bin:/bin /media/raid0/StrataQ38FN/linux/perf3/window-decide.sh
#     journalctl --user -fu strata-window-decide        # or: tail -f linux/results/decide-window-*/window.log
#   (needs the user's GPU-window approval; coordinate with the docs/bench session first)
#   ARMS="PROD NEW SPLITA PROD2" WINDOW_S=3600 PRIO1S_SPLIT=A POWER_WANT=any SCEN="ident s2 s2x8 s3" (dropping s1 saves
#   ~1 min per arm) (as --setenv / -E of systemd-run)
#   results: linux/results/decide-window-<timestamp>/ (window.log, summary.md (decision tables + perf3_bench summary),
#            summary-perf3.md, sweep.jsonl, <arm>/{config.json,arm.json,gate.json,power.csv,marks.txt,*.json,engine.log})
set -u
R=/media/raid0/StrataQ38FN; L=$R/linux; C=$L/configs; P3=$L/perf3
URL=http://127.0.0.1:8090; TPORT=8091; PY=$R/Strata/.venv/bin/python; PB=$P3/perf3_bench.py
DS=/media/raid0/StrataQ38FN/linux/perf3/decide_summary.py
WP=/media/raid0/StrataQ38FN/linux/perf3/warmup_probe.py          # absolute (window-p0.sh lost it to an unset $P3)
PROD_EXE_WANT=$R/Strata/engine/strata-212q50-8b46bbdf; PROD_SRV=$R/Strata-143-prod; PROD_SRV_COMMIT=c724ec81
NEW_SRC=$R/Strata-212q50-p1pace/build/strata; NEW_SHA=43299e95; NEW_EXE=$R/Strata/engine/strata-212q50-p1pace-$NEW_SHA
NEW_SRV=${NEW_SRV:-$R/Strata-143-win}; NEW_SRV_COMMIT=9741eebe   # pinned detached copy at 07322ee1, the yfix worktree keeps changing
PUMP_REPO=$R/Strata-212q50-p2host; PUMP_SRC=$PUMP_REPO/build/strata; PUMP_SHA=${PUMP_SHA:-dc44dd0b}; PUMP_COMMIT=49bec145
PUMP_EXE=$R/Strata/engine/strata-212q50-p2host-$PUMP_SHA; P1PACE_COMMIT=0783b1fc
SPLIT_PROD=14,26,37; SPLIT_A=${SPLIT_A:-12,25,37}; SPLIT_B=${SPLIT_B:-13,26,38}; SPLIT_C=${SPLIT_C:-13,25,37}
HUB=http://192.168.20.119:7420/api/threads/12/messages
DRY=0
while [ $# -gt 0 ]; do
    case $1 in
        --dry-run) DRY=1; shift ;;
        -h|--help) sed -n '2,/^set -u/p' "$0" | sed '$d'; exit 0 ;;
        *) echo "unknown argument $1 (--dry-run)"; exit 2 ;;
    esac
done
ARMS=${ARMS:-PROD NEW PRIO1 PUMP SPLITA SPLITB PRIO1S PROD2}
WINDOW_S=${WINDOW_S:-5400}; RESERVE=${RESERVE:-420}          # outage cap (stop -> restart), room kept for the restart
ARM_EST=${ARM_EST:-540}; NEW_EXTRA=${NEW_EXTRA:-300}; ARM_CAP=${ARM_CAP:-1200}   # per arm: expected / hard cap (s)
SRV_START_S=${SRV_START_S:-480}                               # a test server that has not loaded by then failed
MEMMAX=${MEMMAX:-224G}                                       # strata-bench.scope, as production's unit
POWER_WANT=${POWER_WANT:-380}                                # every GPU's power.limit at the start (W), or "any"
SPLIT_MIN_FREE_MIB=${SPLIT_MIN_FREE_MIB:-1100}               # boot gate: VRAM free with everything loaded, per card
CAPTURE_FLOOR_MIB=${CAPTURE_FLOOR_MIB:-900}                  # strict gate: lowest graph-capture free line at boot
SPLIT_FALLBACK=${SPLIT_FALLBACK:-1}; PRIO1S_SPLIT=${PRIO1S_SPLIT:-auto}
PICK_MIN=${PICK_MIN:-1.0}                                    # PRIO1S auto: the picked split's score vs NEW must exceed it
KILL_GRACE=${KILL_GRACE:-150}                                # timeout -k 120 + bench_down: kept off PROD2's time
LEVELS=${LEVELS:-1,4,8,12}                                   # bench_concurrency users (pure decode, no reads)
SCEN=${SCEN:-ident s1 s2 s2x8 s3}                            # perf3_bench scenarios per arm (PROD adds ident2)
SMIQ=index,power.limit,power.draw,temperature.gpu,clocks.sm,memory.used,memory.free,utilization.gpu,clocks_event_reasons.active
STAMP=$(date +%Y%m%d-%H%M%S); TAG=dcw$(date +%m%d%H%M)       # TAG: prompt key (same for every arm) and label prefix
if [ "$DRY" = 1 ]; then OUT=$(mktemp -d "${TMPDIR:-/tmp}/decide-dry.XXXXXX"); else OUT=$L/results/decide-window-$STAMP; fi
TIER=/media/raid0/strata-kvspill-bench/decide
RUNIT=decide-restore; GUNIT=decide-guard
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
pwr() { nvidia-smi --query-gpu=index,power.limit,power.draw,temperature.gpu --format=csv,noheader,nounits 2>/dev/null |
        awk -F', *' '{printf "G%s %s W limit / %s W / %s C; ", $1, $2, $3, $4}'; }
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
    local v; v=$( { grep -E '\[prod\] ==>' "$OUT/window.log"; grep -E '^==> (decide|identity)|^==> validity .*INVALID' "$OUT/summary.md"
                    grep -E 'step [^ ]+: (SKIP|TIMEOUT)|boot gate failed|gate amended|did not load|POWER LIMIT' "$OUT/window.log"; } 2>/dev/null |
                  sed 's/^\[[0-9:]*\] *//' | cut -c1-220 | head -24)
    post "**GPU-Messfenster decide (Stage-0-Hebel: PRIO1, Pump, Layer-Split) beendet ($(date +%H:%M)), Produktion: $(systemctl --user is-active strata.service), Health: $PROD_HEALTH.** Ergebnisse: $OUT/summary.md
\`\`\`
${v:-keine Urteilszeilen - siehe $OUT/window.log}
\`\`\`"; }
on_sig() { log "window aborted: ${1:-signal}"; exit 130; }    # -> EXIT trap -> final (back + summary)
left() { echo $(( T0 + WINDOW_S - RESERVE - $(date +%s) )); }
# step <name> <expected s> <cap s> <cmd...>: skipped when the expected time (+ STEP_KEEP, the time kept for PROD2) no
# longer fits; the cap is cut to what is left; output -> $OUT/<name>.txt, its '==>' lines into window.log
step() { local name=$1 est=$2 limit=$3; shift 3; local l rc lim; l=$(( $(left) - STEP_KEEP ))
    if [ "$l" -lt "$est" ]; then log "step $name: SKIP (needs ~${est} s, ${l} s left in the window$([ "$STEP_KEEP" -gt 0 ] && echo " after ${STEP_KEEP} s kept for PROD2"))"; echo skip > "$OUT/rc_$name"; return 1; fi
    [ "$limit" -gt "$l" ] && limit=$l
    # PROD2's time also has to absorb the kill grace (timeout -k 120) and bench_down: cap that much earlier (not below est)
    if [ "$STEP_KEEP" -gt 0 ] && [ "$limit" -gt $(( l - KILL_GRACE )) ]; then
        limit=$(( l - KILL_GRACE )); [ "$limit" -lt "$est" ] && limit=$est; fi
    lim=$(limits)
    log "step $name: start (expected ~${est} s, cap ${limit} s); VRAM (index, used, free): $(vram); power: $(pwr)"
    [ "$lim" = "$LIM0" ] || log "step $name: POWER LIMIT CHANGED: now $lim W, at the window start $LIM0 W - this arm is not comparable WARN"
    timeout -s INT -k 120 "$limit" bash -c '"$@"' "$name" "$@" > "$OUT/$name.txt" 2>&1 < /dev/null &
    STEP_PID=$!; echo "$STEP_PID" > "$OUT/step.pgid"; wait "$STEP_PID"; rc=$?; STEP_PID=; : > "$OUT/step.pgid"
    echo $rc > "$OUT/rc_$name"
    [ $rc -eq 124 ] && log "step $name: TIMEOUT after ${limit} s FAIL"
    grep -aE '^==>' "$OUT/$name.txt" | cut -c1-700 | sed "s/^/    [$name] /" | tee -a "$OUT/window.log" >/dev/null
    log "step $name: exit $rc"
    bench_down "$name"
    case $name in arm_*) rm -rf -- "${TIER:?}/${name#arm_}" ;; esac   # the arm's spill files: not kept until the end
    return $rc; }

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
# smi_rows <phase>: one power.csv row per GPU (epoch,phase,idx,limit_w,draw_w,temp_c,sm_mhz,mem_used_mib,mem_free_mib,util_pct)
smi_rows() { local t; t=$(date +%s)
    nvidia-smi --query-gpu="$SMIQ" --format=csv,noheader,nounits 2>/dev/null | tr -d ' ' | sed "s/^/$t,$1,/"; }
# mark <arm> <phase>: the phase into marks.txt (the sampler tags its rows with it) + a power sample right away
mark() { echo "$(date +%s) $2" >> "$OUT/$1/marks.txt"; smi_rows "$2" >> "$OUT/$1/power.csv"; }
# gate_fix <arm> <gate.json> <loaded 0|1> <want 4 lanes 0|1> <capture floor MiB, 0 = none>: what decide_summary gate does
# not check, added to gate.json (written FAIL when missing); prints one '==>' line when it changes the verdict
gate_fix() { python3 - "$@" <<'PYEOF'
import json, sys
arm, p, up, lanes4, floor = sys.argv[1], sys.argv[2], sys.argv[3] == "1", sys.argv[4] == "1", int(sys.argv[5])
try:
    g = json.load(open(p))
except (OSError, ValueError):
    g = {"arm": arm, "verdict": "FAIL", "why": ["no gate.json from decide_summary gate"]}
why = g.setdefault("why", []); add = []
if not up:
    add.append("server/engine did not load (see server.out)")
if lanes4 and (not g.get("lanes") or g["lanes"][0] != 4):
    add.append(f"spec lanes {g.get('lanes')} (want 4)")
cm = g.get("capture_min")
if floor and cm is not None and cm < floor:
    add.append(f"lowest graph-capture line {cm} MiB < {floor}")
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
        # fail fast: the engine did not come up as configured (server.py StrataEngine.__init__: OOM before READY -> retry
        # without a drafter, DFlash2 -> MTP retry, no READY, exit before READY; the restart loop "did not start (try")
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
arm_run() { local a=$1 d=$OUT/$1 rc=0 s e cap u=http://127.0.0.1:$TPORT seq SP= x up=1 strict=0 lanes4=0
    [ -e "$d/gate_strict" ] && strict=1; [ "$strict" = 1 ] && [ "$a" != BG2 ] && lanes4=1
    mark "$a" boot
    # sampler from the server start on: the load / graph-capture VRAM peak (and an OOM) happen before the gate.  Phase
    # boot -> power-load.csv every 5 s (decide_summary power() ignores boot rows; summarize tables this file); after the
    # gate -> power.csv every 30 s.  The step shell's EXIT trap ends it on every return path.
    ( while :; do ph=$(tail -1 "$d/marks.txt" 2>/dev/null | cut -d' ' -f2)
        if [ "$ph" = boot ]; then smi_rows load >> "$d/power-load.csv"; sleep 5
        else smi_rows "$ph" >> "$d/power.csv"; sleep 30; fi; done ) &
    SP=$!; trap 'kill '"$SP"' 2>/dev/null' EXIT
    srv_up "$a" || up=0
    "$PY" -I "$DS" gate --log "$d/engine.log" --arm "$a" --split "$(cat "$d/split")" --min-free "$SPLIT_MIN_FREE_MIB" --out "$d/gate.json"
    gate_fix "$a" "$d/gate.json" "$up" "$lanes4" "$([ "$strict" = 1 ] && echo "$CAPTURE_FLOOR_MIB" || echo 0)"
    if [ "$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("verdict"))' "$d/gate.json" 2>/dev/null)" != PASS ]; then
        if [ "$up" = 0 ]; then
            echo "==> $a: the server / engine did not load: not measured (gate.json FAIL) FAIL"
            mark "$a" end; sleep 2; systemctl --user stop strata-bench.scope; return 1
        elif [ "$strict" = 1 ]; then
            echo "==> $a: boot gate failed: not measured (wrong split, a card lends cache slots, too little VRAM, lanes or capture) FAIL"
            mark "$a" end; sleep 2; systemctl --user stop strata-bench.scope; return 3
        fi
        echo "==> $a: boot gate failed on production's split: logged only, the arm is measured WARN"
    fi
    x=$(awk -F, '{print $3 " " $9}' "$d/power-load.csv" 2>/dev/null | sort -k1,1n -k2,2n | awk '!s[$1]++ {printf "G%s %s ", $1, $2}')
    echo "==> $a: load phase min VRAM free MiB (power-load.csv, 5 s): ${x:-none} INFO"
    local B=("$PY" -I "$PB" --url "$u" --run-id "$TAG" --label "$a" --engine-log "$d/engine.log" --server-log "$d/server.out")
    mark "$a" warm
    timeout -s INT -k 30 180 "${B[@]}" warm --out "$d/warm.json" > "$d/warm.txt" 2>&1 \
        || { e=$?; rc=1; echo "==> $a warm: exit $e$([ $e = 124 ] && echo ' (timeout 180 s)') (see $d/warm.txt) FAIL"; }
    grep -a '^==>' "$d/warm.txt"
    # ident first (cold, the same cache state in every arm); the base arm repeats it after s3 (its self-consistency)
    seq=$SCEN; [ "$a" = PROD ] && seq="$seq ident2"
    for s in $seq; do
        local X=()
        case $s in
            s1) cap=300; X=(s1) ;;
            s2) cap=420; X=(s2) ;;
            s2x8) cap=360; X=(s2 --run-id "${TAG}e" --decoders 8 --no-solo) ;;   # own prompt key: its read is cold too
            s3) cap=600; X=(s3) ;;
            ident|ident2) cap=240; X=(ident) ;;
        esac
        tup || { echo "==> $a: the test server is gone before $s FAIL"; rc=1; break; }
        mark "$a" "$s"
        timeout -s INT -k 30 "$cap" "${B[@]}" "${X[@]}" --out "$d/$s.json" > "$d/$s.txt" 2>&1 \
            || { e=$?; rc=1; echo "==> $a $s: exit $e$([ $e = 124 ] && echo " (timeout ${cap} s; partial results kept)") (see $d/$s.txt) FAIL"; }
        grep -a '^==>' "$d/$s.txt" | sed "s/^==> /==> $a $s: /"
    done
    if tup; then   # pure decode without reads at 1/4/8/12 users + the batch path's greedy identity (compare_replies vs PROD)
        mark "$a" conc
        timeout -s INT -k 30 420 "$PY" -I "$L/bench_concurrency.py" --url "$u" --label "$TAG-$a-conc" --levels "$LEVELS" --rounds 2 \
            --max-tok 512 --max-tok-min 128 --prompt-tok 100 --temperature 0 --out "$OUT/sweep.jsonl" > "$d/conc.txt" 2>&1 \
            || { e=$?; rc=1; echo "==> $a conc: bench_concurrency exit $e (see $d/conc.txt) FAIL"; }
        grep -aE '^ +[0-9]+ ' "$d/conc.txt" | awk -v a="$a" '{printf "==> %s conc: users %s ok %s agg out %s steady %s dec p50 %s tok/s INFO\n", a, $1, $2, $4, $12, $5}'
    else echo "==> $a: the test server is gone before bench_concurrency FAIL"; rc=1; fi
    if [ "$a" = NEW ] && tup; then   # the client warm-up probe (window-p0.sh's call failed on an unset $P3)
        mark "$a" warmup
        timeout -s INT -k 30 420 "$PY" -I "$WP" --url "$u" --reps 2 > "$d/warmup.txt" 2>&1 || echo "==> $a warmup: exit $? (see $d/warmup.txt) WARN"
        grep -aE '^ctx ' "$d/warmup.txt" | sed "s/^/==> $a warmup /"
    fi
    if [ -e "$d/pump" ]; then   # the pump must have been on during the overlapped reads
        x=$(grep -ac 'STRATA_OVERLAP_PUMP_FAST=1' "$d/engine.log")
        echo "==> $a: STRATA_OVERLAP_PUMP_FAST lines in the engine log: $x $([ "${x:-0}" -gt 0 ] && echo INFO || echo WARN)"
    fi
    mark "$a" end; kill "$SP" 2>/dev/null
    # one power limit per arm; throttle reasons (clocks_event_reasons.active: 0x4 SW power cap, 0x8 HW slowdown,
    # 0x20 SW thermal, 0x40 HW thermal, 0x80 HW power brake) over the measured rows
    x=$(awk -F, '$2 != "boot" && $2 != "end" && NF >= 10 {print $4}' "$d/power.csv" 2>/dev/null | sort -u | tr '\n' ' ')
    [ "$(echo $x | wc -w)" -gt 1 ] && echo "==> $a: POWER LIMIT CHANGED during the arm: limits $x W - not comparable WARN"
    x=$(python3 -c 'import csv, sys
n, c = {}, {}
for r in csv.reader(open(sys.argv[1])):
    if len(r) < 11 or r[1] in ("boot", "end"):
        continue
    try:
        v = int(r[10], 16)
    except ValueError:
        continue
    n[r[2]] = n.get(r[2], 0) + 1; k = c.setdefault(r[2], [0, 0, 0])
    k[0] += bool(v & 0x4); k[1] += bool(v & 0x68); k[2] += bool(v & 0x80)
print(" ".join(f"G{i} pcap {c[i][0]} thermal/hw {c[i][1]} brake {c[i][2]} of {n[i]};" for i in sorted(n)))' "$d/power.csv" 2>/dev/null)
    echo "==> $a: throttle reasons (rows): ${x:-none} INFO"
    echo "$(rss_peak)" > "$d/rss.txt"
    x=$(grep -acE 'the engine had stopped|the engine did not start|the server ended the engine' "$d/server.out")
    [ "${x:-0}" != 0 ] && echo "==> $a: $x engine restart line(s) in $d/server.out WARN"
    sleep 2; systemctl --user stop strata-bench.scope
    "$PY" -I "$PB" englog --engine-log "$d/engine.log" --server-log "$d/server.out" --out "$d/englog.json" | sed "s/^==> /==> $a /" | cut -c1-500
    echo "==> $a: memory peak / now $(cat "$d/rss.txt") GiB, engine log $d/engine.log INFO"
    return $rc; }
export -f tup bench_cg rss_peak bench_reclaim smi_rows mark gate_fix srv_up arm_run
export PY PB DS WP L OUT TIER TPORT TAG MEMMAX PROD_LIMITS LEVELS SPLIT_MIN_FREE_MIB SMIQ SRV_START_S SCEN CAPTURE_FLOOR_MIB

# ---- after the window (no GPU, production serving again): identity, tables -------------------------------------------------
summarize() { local a
    for a in $DONE_ARMS; do [ "$a" = PROD ] && continue; [ -d "$OUT/$a" ] || continue
        "$PY" -I "$L/compare_replies.py" "$OUT/sweep.requests.jsonl" "$TAG-PROD-conc" "$TAG-$a-conc" > "$OUT/$a/conc-ident.txt" 2>&1
        echo $? > "$OUT/$a/conc-ident.rc"
        "$PY" -I "$L/compare_replies.py" "$OUT/sweep.requests.jsonl" "$TAG-PROD-conc" "$TAG-$a-conc" --users 1 > "$OUT/$a/conc-ident-c1.txt" 2>&1
        echo $? > "$OUT/$a/conc-ident-c1.rc"; done
    "$PY" -I "$PB" summary --dir "$OUT" --arms "$DONE_ARMS" --base PROD --tag "$TAG" > "$OUT/summary-perf3.md" 2>&1
    "$PY" -I "$DS" table --dir "$OUT" --arms "$DONE_ARMS" --base PROD --ref NEW --tag "$TAG" --levels "$LEVELS" \
        --perf3-summary "$OUT/summary-perf3.md" > "$OUT/summary.md" 2>&1 || log "decide_summary table failed (see $OUT/summary.md)"
    validity "$OUT" "$DONE_ARMS" "$OUT/summary.md" || log "validity pass failed"
    { echo; echo "---"; echo; cat "$OUT/summary-perf3.md"; } >> "$OUT/summary.md"
    tee -a "$OUT/window.log" < "$OUT/summary.md" > /dev/null
    grep -E '^==> (decide|identity|validity)' "$OUT/summary.md" | sed 's/^/    /' | tee -a "$OUT/window.log"
    log "summary: $OUT/summary.md"; }
# validity <dir> <arms> <summary.md>: what decide_summary table does not weigh - the arm's rc, engine restarts (engine.log
# starts, server.out restart lines), '==> ... FAIL' / timeout lines in arm_<x>.txt, the lowest graph-capture line over the
# whole run, the load-phase VRAM minimum (power-load.csv) and throttle rows.  Inserts a '## Run validity' section before
# '## Verdict lines' and appends 'run VALID|INVALID (...)' to every '==> decide' line.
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
V, rows = {}, ["## Run validity (window-decide.sh validity)", "",
               "| arm | rc | engine starts | server restart lines | FAIL lines | timeouts | lowest capture MiB (whole run) | "
               "load-phase min free MiB G0..G3 | throttle rows pcap / thermal+hw (measured) | run |", "|---|---|---|---|---|---|---|---|---|---|"]
for x in arms:
    rc = rd(d / f"rc_arm_{x}").strip() or "not run"
    el, so, at = rd(d / x / "engine.log"), rd(d / x / "server.out"), rd(d / f"arm_{x}.txt")
    starts, rst = el.count("engine started:"), len(RST.findall(so))
    fl = [ln for ln in at.splitlines() if ln.startswith("==>") and ln.rstrip().endswith("FAIL")]
    to = sum("timeout" in ln for ln in fl)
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
    V[x] = verdict
    rows.append(f"| {x} | {rc} | {starts} | {rst} | {len(fl)} | {to} | {cm if cm is not None else '-'} | "
                f"{'/'.join(str(int(lf[i])) for i in sorted(lf)) or '-'} | {th[0]} / {th[1]} of {th[2]} | {verdict} |")
rows += [""] + [f"==> validity {x}: {V[x]}" for x in arms] + [""]
txt = sm.read_text() if sm.exists() else ""
out = []
for ln in txt.splitlines():
    m = re.match(r"==> decide (\S+):", ln)
    out.append(ln + f"; run {V.get(m.group(1), '?')}" if m else ln)
i = next((k for k, ln in enumerate(out) if ln.startswith("## Verdict lines")), len(out))
out[i:i] = rows
sm.write_text("\n".join(out) + "\n")
PYEOF
}

# ---- prep (no GPU; production keeps serving) ------------------------------------------------------------------------------
PRODSRC=$(readlink -f "$C/production.json")
cfg_exe() { python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['exe'])" "$1"; }
for f in "$PB" "$DS" "$WP" "$L/bench_concurrency.py" "$L/compare_replies.py" "$PRODSRC" "$NEW_SRC" "$PUMP_SRC" \
         "$PROD_SRV/serve/server.py" "$NEW_SRV/serve/server.py"; do
    [ -e "$f" ] || { echo "missing $f"; exit 1; }; done
PEXE=$(cfg_exe "$PRODSRC")
[ "$PEXE" = "$PROD_EXE_WANT" ] || { echo "production.json's exe is $PEXE, not $PROD_EXE_WANT: the PROD arm would not be what this window expects"; exit 1; }
[ -x "$PEXE" ] || { echo "production's exe $PEXE missing"; exit 1; }
python3 - "$PRODSRC" "$SPLIT_PROD" <<'PYEOF' || exit 1
import json, sys
c = json.load(open(sys.argv[1]))
if c.get("layer_split") != sys.argv[2] or c.get("parallel") != 12 or "--layer-split" in c["args"] or "--batch-groups" in c["args"]:
    sys.exit(f"production.json: layer_split {c.get('layer_split')} (want {sys.argv[2]}), parallel {c.get('parallel')} (want 12), "
             f"args with --layer-split / --batch-groups: the split arms would not change what they say")
PYEOF
for s in "$SPLIT_A" "$SPLIT_B" "$SPLIT_C"; do   # 3 rising first layers of GPU1..3 inside the 48 layers
    python3 -c "import sys; v=[int(x) for x in sys.argv[1].split(',')]; sys.exit(not (len(v)==3 and 0<v[0]<v[1]<v[2]<48))" "$s" \
        || { echo "split '$s' is not 3 rising layers below 48"; exit 1; }; done
for pair in "NEW_SRC:$NEW_SRC:$NEW_SHA" "PUMP_SRC:$PUMP_SRC:$PUMP_SHA"; do
    n=${pair%%:*}; rest=${pair#*:}; f=${rest%:*}; want=${rest##*:}
    [ -x "$f" ] || { echo "$f is not executable"; exit 1; }
    got=$(sha256sum "$f" | cut -c1-8); [ "$got" = "$want" ] || { echo "$n $f sha256 $got, expected $want (rebuilt?)"; exit 1; }
done
SRC_SHA=$NEW_SHA
for k in STRATA_OVERLAP_DECODE_FLOOR STRATA_PIPE_OVERLAP_PRIO BDROP; do grep -qa "$k" "$NEW_SRC" || { echo "$NEW_SRC lacks $k"; exit 1; }; done
for k in STRATA_OVERLAP_PUMP_FAST STRATA_PIPE_OVERLAP_PRIO STRATA_OVERLAP_DECODE_FLOOR BDROP; do grep -qa "$k" "$PUMP_SRC" || { echo "$PUMP_SRC lacks $k"; exit 1; }; done
[ "$(git -C "$PUMP_REPO" rev-parse --short=8 HEAD)" = "$PUMP_COMMIT" ] || { echo "$PUMP_REPO is not at $PUMP_COMMIT"; exit 1; }
git -C "$PUMP_REPO" merge-base --is-ancestor "$P1PACE_COMMIT" HEAD || { echo "$PUMP_REPO does not contain p1pace's $P1PACE_COMMIT"; exit 1; }
PUMP_DIRTY=$(git -C "$PUMP_REPO" status --porcelain -- src include 2>/dev/null | grep -q . && echo ' UNCOMMITTED source changes')
for s in "$PROD_SRV" "$NEW_SRV"; do
    git -C "$s" diff --quiet HEAD -- serve || { echo "$s has uncommitted changes under serve/: the server is not HEAD"; exit 1; }
    [ -z "$(git -C "$s" status --porcelain --untracked-files=all -- serve)" ] || { echo "$s has untracked / unstaged files under serve/"; exit 1; }
    "$PY" -I -c 'import ast,sys; ast.parse(open(sys.argv[1]).read(), sys.argv[1])' "$s/serve/server.py" || { echo "$s/serve/server.py does not parse"; exit 1; }
done
[ "$(git -C "$PROD_SRV" rev-parse --short=8 HEAD)" = "$PROD_SRV_COMMIT" ] || { echo "$PROD_SRV is not at $PROD_SRV_COMMIT"; exit 1; }
git -C "$NEW_SRV" merge-base --is-ancestor "$NEW_SRV_COMMIT" HEAD 2>/dev/null || { echo "$NEW_SRV's HEAD does not contain $NEW_SRV_COMMIT"; exit 1; }
SRV_HEAD=$(git -C "$NEW_SRV" rev-parse --short=8 HEAD)
grep -q STRATA_YIELD_BY_EST "$NEW_SRV/serve/server.py" || { echo "$NEW_SRV/serve/server.py lacks STRATA_YIELD_BY_EST"; exit 1; }
grep -q 'layer_split_value' "$NEW_SRV/serve/server.py" || { echo "$NEW_SRV/serve/server.py lacks the layer_split -> --layer-split path"; exit 1; }
for f in "$L/bench_concurrency.py" "$L/compare_replies.py" "$PB" "$DS" "$WP"; do
    "$PY" -I "$f" --help > /dev/null 2>&1 || { echo "$f does not load"; exit 1; }; done
"$PY" -I "$PB" --help 2>/dev/null | grep -q -- '--decoders' || { echo "$PB lacks --decoders"; exit 1; }
curl -s -m 2 "http://127.0.0.1:$TPORT/health" > /dev/null && { echo "port $TPORT already serves something: the test servers need it"; exit 1; }
systemctl --user is-active -q strata-bench.scope && { echo "strata-bench.scope is active: another bench is running"; exit 1; }
for u in "$RUNIT.timer" "$GUNIT.service" p0-restore.timer p0-guard.service perf3-restore.timer perf3-guard.service borrow-restore.timer borrow-guard.service; do
    systemctl --user is-active -q "$u" && { echo "$u is active: another window?"; exit 1; }; done
MYPG=$(ps -o pgid= -p $$ | tr -d ' '); ANC=" $$ "; p=$$
while p=$(ps -o ppid= -p "$p" 2>/dev/null | tr -d ' '); [ -n "$p" ] && [ "$p" -gt 1 ]; do ANC="$ANC$p "; done
OTHER=$(ps -eo pid=,pgid=,args= | awk -v pg="$MYPG" -v anc="$ANC" '$2 != pg && index(anc, " " $1 " ") == 0 && $0 ~ /(window|deploy)-[A-Za-z0-9_-]+[.]sh/ {print $1}' | tr '\n' ' ')
[ -n "$OTHER" ] && { echo "another window / deploy script runs (PIDs $OTHER): not starting"; exit 1; }
# the power limit: one level for every arm (night mode is off: 380 W around the clock; never compare arms across limits)
LIM0=$(limits)
if [ "$POWER_WANT" != any ]; then
    for w in $LIM0; do [ "$w" = "$POWER_WANT" ] || { echo "power limits are '$LIM0' W, not $POWER_WANT on every GPU (night mode back? POWER_WANT=any to run anyway)"; exit 1; }; done
    [ "$(echo $LIM0 | wc -w)" = 4 ] || { echo "power limits '$LIM0': not 4 GPUs"; exit 1; }
fi
# production's server env (the drop-ins' STRATA_* keys, read now): every test server gets it
SRVENV=$(systemctl --user show strata.service -p Environment --value | tr ' ' '\n' | grep '^STRATA_' | tr '\n' ' ')
for k in STRATA_ADMIT_BY_NEW STRATA_YIELD_SHORT STRATA_YIELD_MIN_LEFT STRATA_YIELDS_MAX STRATA_ADMIT_SHORT_FIRST; do
    case " $SRVENV " in *" $k="*) ;; *) echo "production's server env lacks $k (drop-ins changed?): $SRVENV"; exit 1 ;; esac; done
case " $SRVENV " in *" STRATA_YIELD_BY_EST="*) echo "production's server env already has YIELD_BY_EST: PROD would not be the base"; exit 1 ;; esac
for k in STRATA_PIPE_OVERLAP=1 STRATA_PIPE_OVERLAP_PRIO=0 STRATA_SPEC_LANES=4; do   # what the arms change
    python3 -c "import json,sys; e=json.load(open(sys.argv[1]))['env']; k,v=sys.argv[2].split('='); sys.exit(e.get(k)!=v)" "$PRODSRC" "$k" \
        || { echo "production.json's env does not have $k: the arms would not change what they say"; exit 1; }; done
python3 -c "import json,sys; e=json.load(open(sys.argv[1]))['env']; sys.exit('STRATA_OVERLAP_PUMP_FAST' in e)" "$PRODSRC" \
    || { echo "production.json's env already sets STRATA_OVERLAP_PUMP_FAST"; exit 1; }
PRODCFG_SHA=$(sha256sum "$PRODSRC" | cut -c1-16); PROD_SHA=$(sha256sum "$PEXE" | cut -c1-16)
PMAIN=$(systemctl --user show -p MainPID --value strata.service 2>/dev/null)
PROD_LIMITS=$(awk '/^Max open files|^Max locked memory/ {print $(NF-2)}' "/proc/${PMAIN:-0}/limits" 2>/dev/null | tr '\n' ' ')
PROD_LIMITS=${PROD_LIMITS:-"? ? "}
DETACHED=
grep -qE '/strata-window-[^/]*[.]service$' /proc/$$/cgroup 2>/dev/null && DETACHED="unit $(sed -n 's#.*/##p' /proc/$$/cgroup | head -1)"
[ -z "$DETACHED" ] && [ $(( 0x$(awk '/^SigIgn:/ {print $2}' /proc/$$/status) & 1 )) = 1 ] && DETACHED="nohup (SIGHUP ignored)"
if [ -z "$DETACHED" ]; then
    if [ "${WINDOW_ATTACHED_OK:-0}" = 1 ]; then DETACHED="attached (WINDOW_ATTACHED_OK=1)"
    elif [ "$DRY" != 1 ]; then echo "not detached: start it with systemd-run --user --unit=strata-window-decide ... (see --help) or nohup, or set WINDOW_ATTACHED_OK=1"; exit 1
    else DETACHED="NOT detached (a real run would refuse: see --help)"; fi
fi
# the engines under the deploy scripts' naming (copied once, sha checked; never overwritten with another build)
copy_exe() { local src=$1 dst=$2 sha=$3
    if [ -e "$dst" ]; then [ "$(sha256sum "$dst" | cut -c1-8)" = "$sha" ] || { echo "$dst exists with another sha256"; return 1; }
    else cp "$src" "$dst.tmp" && chmod 755 "$dst.tmp" && mv "$dst.tmp" "$dst" || { echo "cannot copy $src"; return 1; }
        [ "$(sha256sum "$dst" | cut -c1-8)" = "$sha" ] || { echo "$dst: sha256 changed while copying"; return 1; }; fi; }
if [ "$DRY" != 1 ]; then
    systemctl --user is-active -q strata.service || { echo "strata.service is not active: start it first"; exit 1; }
    for p in $(gpu_apps); do [ "$(readlink -f "/proc/$p/exe" 2>/dev/null)" = "$(readlink -f "$PEXE")" ] \
        || { echo "GPU process $p ($(readlink -f "/proc/$p/exe" 2>/dev/null)) is not production's engine: not starting"; exit 1; }; done
    copy_exe "$NEW_SRC" "$NEW_EXE" "$NEW_SHA" || exit 1
    case " $ARMS " in *" PUMP "*) copy_exe "$PUMP_SRC" "$PUMP_EXE" "$PUMP_SHA" || exit 1 ;; esac
fi
mkdir -p "$OUT"
log "window prep $TAG ($DETACHED; production's limits nofile/memlock: $PROD_LIMITS): arms $ARMS; power $(pwr); production $(basename "$PRODSRC") sha256 $PRODCFG_SHA, exe $(basename "$PEXE") sha256 $PROD_SHA, server $PROD_SRV @$PROD_SRV_COMMIT, split $SPLIT_PROD; new $NEW_EXE ($NEW_SRC sha256 $SRC_SHA); pump $PUMP_EXE ($PUMP_SRC sha256 $PUMP_SHA, $PUMP_REPO @$PUMP_COMMIT$PUMP_DIRTY, build $(date -r "$PUMP_SRC" '+%F %T')); new server $NEW_SRV @$SRV_HEAD (contains $NEW_SRV_COMMIT); splits A $SPLIT_A B $SPLIT_B C $SPLIT_C (gate floor $SPLIT_MIN_FREE_MIB MiB); production's server env: $SRVENV"

# per-arm files: config.json (production.json with exe / env / log / port / layer_split / args changed), server.env,
# arm.json (what the arm changes), split, gate_strict (a failed boot gate ends the arm), pump (the pump check)
mkarm() {   # $1 arm, $2 exe, $3 server dir, $4 server env extra, $5 layer_split ("" = production's), $6 extra engine args,
            # then engine env changes (K=V sets, -K drops)
    local a=$1 exe=$2 sdir=$3 sx=$4 split=$5 xargs=$6; shift 6; local d=$OUT/$a; mkdir -p "$d"; rm -f "$d/gate_strict" "$d/pump"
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
cfg_line() { log "    [cfg] $1: exe $(basename "$(cfg_exe "$OUT/$1/config.json")"), server $(sed -n 's/^SERVER_DIR=//p' "$OUT/$1/server.env"), split $(cat "$OUT/$1/split")$([ -e "$OUT/$1/gate_strict" ] && echo ' (gate strict)'), changes vs production: $(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["changes"])' "$OUT/$1/arm.json")"; }
YBE=STRATA_YIELD_BY_EST=1; OFF="-STRATA_OVERLAP_DECODE_FLOOR -STRATA_OVERLAP_DECODE_FLOOR_CAP_MS"
split_of() { case $1 in A|SPLITA) echo "$SPLIT_A" ;; B|SPLITB) echo "$SPLIT_B" ;; C|SPLITC) echo "$SPLIT_C" ;; esac; }
mkarm_named() {   # $1 arm [$2 split for PRIO1S]
    case $1 in
        PROD|PROD2) mkarm "$1" "$PEXE" "$PROD_SRV" "" "" "" ;;
        NEW)    mkarm NEW    "$NEW_EXE"  "$NEW_SRV" "$YBE" "" "" $OFF ;;
        PRIO1)  mkarm PRIO1  "$NEW_EXE"  "$NEW_SRV" "$YBE" "" "" $OFF STRATA_PIPE_OVERLAP_PRIO=1 ;;
        PUMP)   mkarm PUMP   "$PUMP_EXE" "$NEW_SRV" "$YBE" "" "" $OFF STRATA_OVERLAP_PUMP_FAST=1 && : > "$OUT/PUMP/pump" ;;
        SPLITA|SPLITB|SPLITC) mkarm "$1" "$NEW_EXE" "$NEW_SRV" "$YBE" "$(split_of "$1")" "" $OFF ;;
        PRIO1S) local s=${2:-$(split_of "$PRIO1S_SPLIT")}
                mkarm PRIO1S "$NEW_EXE"  "$NEW_SRV" "$YBE" "${s:-$SPLIT_A}" "" $OFF STRATA_PIPE_OVERLAP_PRIO=1 ;;
        BG2)    mkarm BG2    "$NEW_EXE"  "$NEW_SRV" "$YBE" "" "--batch-groups 2" $OFF ;;
        *) echo "unknown arm $1 (PROD NEW PRIO1 PUMP SPLITA SPLITB SPLITC PRIO1S BG2 PROD2)"; return 1 ;;
    esac; }
case $PRIO1S_SPLIT in auto|A|B|C) ;; *) echo "PRIO1S_SPLIT=$PRIO1S_SPLIT (auto|A|B|C)"; exit 1 ;; esac
RUN_ARMS=
for a in $ARMS; do
    case " $RUN_ARMS " in *" $a "*) echo "arm $a listed twice"; exit 1 ;; esac
    mkarm_named "$a" || exit 1
    RUN_ARMS="$RUN_ARMS $a"
done
RUN_ARMS=${RUN_ARMS# }
case " $RUN_ARMS " in *" SPLITC "*) ;; *) [ "$SPLIT_FALLBACK" = 1 ] && { mkarm_named SPLITC || exit 1; } ;; esac   # the fallback, ready
case " $RUN_ARMS " in *" PROD "*) ;; *) log "note: no PROD arm - the identity checks have no base" ;; esac
case " $RUN_ARMS " in *" NEW "*) ;; *) log "note: no NEW arm - the ratios have no reference" ;; esac
for a in $RUN_ARMS; do cfg_line "$a"; done
[ "$PRIO1S_SPLIT" = auto ] && case " $RUN_ARMS " in *" PRIO1S "*) log "    [cfg] PRIO1S: the split is picked at run time (auto; the config above holds A as a placeholder)" ;; esac
arm_est() { case $1 in NEW) echo $(( ARM_EST + NEW_EXTRA )) ;; PROD) echo $(( ARM_EST + 30 )) ;; *) echo "$ARM_EST" ;; esac; }
NEED_S=180; for a in $RUN_ARMS; do NEED_S=$(( NEED_S + $(arm_est "$a") )); done
# the time kept for PROD2 while another arm decides whether it still fits
keep_for() { case " $RUN_ARMS " in *" PROD2 "*) [ "$1" != PROD2 ] && [ ! -e "$OUT/rc_arm_PROD2" ] && { arm_est PROD2; return; } ;; esac; echo 0; }

# the budget, said before the stop: the slack, and what a SPLITC fallback (one more ARM_EST) does to the arms before PROD2
BUDGET_S=$(( WINDOW_S - RESERVE )); FB_S=0
case " $RUN_ARMS " in *" SPLITC "*) ;; *) [ "$SPLIT_FALLBACK" = 1 ] && case " $RUN_ARMS " in *" SPLITA "*|*" SPLITB "*) FB_S=$ARM_EST ;; esac ;; esac
BUDGET_MSG="budget: arms + stop/restart ~$(( NEED_S / 60 )) min of $(( BUDGET_S / 60 )) min for arm starts, slack $(( (BUDGET_S - NEED_S) / 60 )) min ($(( BUDGET_S - NEED_S )) s)"
if [ $(( NEED_S + FB_S )) -gt "$BUDGET_S" ]; then
    LAST=$(echo $RUN_ARMS | tr ' ' '\n' | grep -v '^PROD2$' | tail -1)
    BUDGET_MSG="$BUDGET_MSG; WARN: $([ "$NEED_S" -gt "$BUDGET_S" ] && echo 'even without a fallback' || echo "with the SPLITC fallback (+$(( FB_S / 60 )) min)") the arms do not fit, and any overrun beyond the slack skips the last arm before PROD2 ($LAST) - SCEN without s1, a larger WINDOW_S, or PRIO1S_SPLIT forced and PRIO1S earlier in ARMS protect it"
fi
log "$BUDGET_MSG"

if [ "$DRY" = 1 ]; then
    echo "launch: $DETACHED"
    echo "dry run: prep checks and configs ok (written to $OUT, removed on exit); production untouched; nothing posted"
    echo "plan: outage expected ~$(( NEED_S / 60 )) min (arms by ARM_EST $(( ARM_EST / 60 )) min, NEW +$(( NEW_EXTRA / 60 )), + ~3 min production stop/restart); hard cap $(( WINDOW_S / 60 )) min, arms start until $(( (WINDOW_S - RESERVE) / 60 )) min ($(( ARM_EST / 60 )) min of it kept for PROD2), watchdog at $(( (WINDOW_S - 240) / 60 )) min, $RUNIT.timer at +$(( (WINDOW_S + 600) / 60 )) min"
    echo "  power now: $(pwr)(start check: $POWER_WANT W on every GPU)"
    echo "  1 checks: production loaded, every GPU process its engine; $RUNIT.timer + $GUNIT.service armed; strata.service stopped; GPUs free"
    post "**GPU-Messfenster decide läuft seit HH:MM:** Produktion pausiert ~$(( NEED_S / 60 )) min (max. $(( WINDOW_S / 60 ))), Arme $RUN_ARMS ... (sent only after the stop)"
    for a in $RUN_ARMS; do
        echo "  step arm_$a (expected ~$(( $(arm_est "$a") / 60 )) min, cap $(( ARM_CAP / 60 )) min; skipped when it no longer fits):"
        echo "    server $(sed -n 's/^SERVER_DIR=//p' "$OUT/$a/server.env")/serve/server.py on 127.0.0.1:$TPORT in strata-bench.scope (MemoryMax $MEMMAX), tier $TIER/$a (fresh), exe $(basename "$(cfg_exe "$OUT/$a/config.json")"), split $(cat "$OUT/$a/split")"
        echo "    changes: $(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["changes"])' "$OUT/$a/arm.json")"
        echo "    boot gate (decide_summary gate, floor $SPLIT_MIN_FREE_MIB MiB; gate_fix: loaded$([ -e "$OUT/$a/gate_strict" ] && echo ", capture >= $CAPTURE_FLOOR_MIB MiB$([ "$a" != BG2 ] && echo ', 4 lanes')"))$([ -e "$OUT/$a/gate_strict" ] && echo ': STRICT - a failure ends the arm unmeasured' || echo ': logged; a load failure ends the arm')"
        "$PY" -I "$PB" plan --run-id "$TAG" --url "http://127.0.0.1:$TPORT" | grep -v '\[warm\]' | sed 's/^/  /'
        "$PY" -I "$PB" plan --run-id "${TAG}e" --url "http://127.0.0.1:$TPORT" --decoders 8 --no-solo | grep '\[s2\]' | sed 's/\[s2\]/[s2x8]/; s/^/  /'
        [ "$a" = PROD ] && echo "      [ident2] ident again after s3 (the base's self-consistency)"
        echo "      + bench_concurrency.py --label $TAG-$a-conc --levels $LEVELS --rounds 2 --max-tok 512 --max-tok-min 128 --prompt-tok 100 --temperature 0"
        [ "$a" = NEW ] && echo "      + $WP --url http://127.0.0.1:$TPORT --reps 2"
        [ "$a" = PRIO1S ] && echo "      (split: PRIO1S_SPLIT=$PRIO1S_SPLIT$([ "$PRIO1S_SPLIT" = auto ] && echo " - decide_summary pick over the split arms that passed their gate; skipped unless its score vs NEW > PICK_MIN $PICK_MIN" || echo ' - skipped when that split ran here and its gate is not PASS'))"
        echo "      power-load.csv every 5 s from the server start to the gate; power.csv every 30 s + at each scenario start ($SMIQ)"
    done
    [ "$SPLIT_FALLBACK" = 1 ] && echo "  fallback: SPLITC ($SPLIT_C) once, right after SPLITA or SPLITB fails its boot gate"
    echo "  then: production restarted (EXIT trap / $GUNIT.service / $RUNIT.timer), health checked; compare_replies per arm vs PROD; perf3_bench summary -> summary-perf3.md; decide_summary table -> summary.md; hub post"
    # self-tests (CPU only): every name arm_run uses is visible in a step's bash -c; the gate / table parsers on old results
    miss=$(bash -c 'for f in tup bench_cg rss_peak bench_reclaim smi_rows mark gate_fix srv_up arm_run; do declare -F "$f" > /dev/null || echo "function $f"; done
        for v in PY PB DS WP L OUT TIER TPORT TAG MEMMAX PROD_LIMITS LEVELS SPLIT_MIN_FREE_MIB SMIQ SRV_START_S SCEN CAPTURE_FLOOR_MIB; do [ -n "${!v:-}" ] || echo "variable $v"; done' | tr '\n' ' ')
    [ -z "$miss" ] && echo "  self-test: every function / variable arm_run needs is exported: PASS" || { echo "  self-test: missing in the step shell: $miss FAIL"; exit 1; }
    st=$(bash -c 'mkdir -p "$OUT/selftest"; smi_rows selftest' | head -1)
    [ -n "$st" ] && echo "  self-test: power row '$st': PASS" || echo "  self-test: no power row from nvidia-smi WARN"
    G=$L/results/p0-window-20261203-001204/NEW/engine.log
    if [ -f "$G" ]; then
        "$PY" -I "$DS" gate --log "$G" --arm selftest --split "$SPLIT_PROD" --min-free "$SPLIT_MIN_FREE_MIB" --out "$OUT/selftest/gate.json" | sed 's/^/  self-test (P0 NEW engine.log): /'
        "$PY" -I "$DS" gate --log "$G" --arm selftest --split "$SPLIT_A" --out "$OUT/selftest/gate2.json" > /dev/null && { echo "  self-test: the gate passed a wrong split FAIL"; exit 1; } || echo "  self-test: the gate refuses a wrong split: PASS"
    fi
    echo '{"verdict": "PASS", "why": [], "lanes": [4, "0,3,6,9"], "capture_min": 1105}' > "$OUT/selftest/g-ok.json"
    cp "$OUT/selftest/g-ok.json" "$OUT/selftest/g-cap.json"; echo '{"verdict": "PASS", "why": [], "lanes": null, "capture_min": 1105}' > "$OUT/selftest/g-lanes.json"
    gv() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["verdict"])' "$1"; }
    gate_fix t "$OUT/selftest/g-none.json" 0 1 900 > /dev/null; gate_fix t "$OUT/selftest/g-ok.json" 1 1 900 > /dev/null
    gate_fix t "$OUT/selftest/g-lanes.json" 1 1 900 > /dev/null; gate_fix t "$OUT/selftest/g-cap.json" 1 0 1200 > /dev/null
    r="$(gv "$OUT/selftest/g-none.json") $(gv "$OUT/selftest/g-ok.json") $(gv "$OUT/selftest/g-lanes.json") $(gv "$OUT/selftest/g-cap.json")"
    [ "$r" = "FAIL PASS FAIL FAIL" ] && echo "  self-test: gate_fix (no gate.json / ok / no lanes / capture below floor -> $r): PASS" || { echo "  self-test: gate_fix gave '$r', want 'FAIL PASS FAIL FAIL' FAIL"; exit 1; }
    W1=$L/results/perf3-window-20261202-224156
    if [ -d "$W1" ]; then
        "$PY" -I "$DS" table --dir "$W1" --arms "PROD NEW F25 PROD2" --tag p3w12022241 --levels 1,8,12 --perf3-summary "$W1/summary.md" > "$OUT/selftest/table.md" 2>&1 \
            && echo "  self-test: decide_summary table on window 1 ($(grep -c '^|' "$OUT/selftest/table.md") table rows, $(grep -c '^==> decide' "$OUT/selftest/table.md") verdict lines): PASS" \
            || { echo "  self-test: decide_summary table failed: $(tail -3 "$OUT/selftest/table.md")"; exit 1; }
        validity "$W1" "PROD NEW F25 PROD2" "$OUT/selftest/table.md" && grep '^==> \(validity\|decide\)' "$OUT/selftest/table.md" | sed 's/^/  self-test validity (window 1): /' \
            || { echo "  self-test: validity failed FAIL"; exit 1; }
    fi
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
post "**GPU-Messfenster decide läuft seit $(date +%H:%M):** Produktion (Port 8090) pausiert ~$(( NEED_S / 60 )) min, spätestens nach $(( WINDOW_S / 60 )) min automatisch zurück mit demselben Stand. Arme: $RUN_ARMS (Stage-0-Hebel: Priorität, Pump, Layer-Split $SPLIT_A / $SPLIT_B; Testserver nur auf 127.0.0.1:8091; Powerlimit $(echo $LIM0) W). Bitte die Aufrufe in dieser Zeit nicht in Statistiken zählen."
( sleep $(( WINDOW_S - 240 )); tr '\0' ' ' < /proc/$$/cmdline 2>/dev/null | grep -q window-decide && kill -TERM $$ ) 2>/dev/null & WD=$!
for _ in $(seq 60); do ss -Hltn 'sport = :8090' | grep -q . || break; sleep 2; done
free_gpus || on_sig "GPUs not free"

run_arm() { STEP_KEEP=$(keep_for "$1"); DONE_ARMS="${DONE_ARMS:+$DONE_ARMS }$1"; step "arm_$1" "$(arm_est "$1")" "$ARM_CAP" arm_run "$1"; }
# gate_of <arm>: PASS / FAIL from gate.json; an arm that ran (rc not skip) without a gate.json counts as FAIL
gate_of() { local r; r=$(python3 -c 'import json,sys
try: print(json.load(open(sys.argv[1])).get("verdict", "-"))
except Exception: print("-")' "$OUT/$1/gate.json")
    if [ "$r" = - ] && [ -e "$OUT/rc_arm_$1" ] && [ "$(cat "$OUT/rc_arm_$1")" != skip ]; then r=FAIL; fi; echo "$r"; }
FB_DONE=0
for a in $RUN_ARMS; do
    if [ "$a" = PRIO1S ]; then
        if [ "$PRIO1S_SPLIT" = auto ]; then
            cand=; for x in SPLITA SPLITB SPLITC; do [ -d "$OUT/$x" ] && [ -e "$OUT/rc_arm_$x" ] && cand="$cand $x"; done
            pk=$("$PY" -I "$DS" pick --dir "$OUT" --arms "$cand" --ref NEW 2> "$OUT/pick.txt"); sed 's/^/    /' "$OUT/pick.txt" >> "$OUT/window.log"
            [ -z "$pk" ] && { log "step arm_PRIO1S: SKIP (no split arm passed its gate and ran s2: nothing to combine with PRIO1)"; echo skip > "$OUT/rc_arm_PRIO1S"; continue; }
            sc=$(sed -n "s/^pick: $pk score \([0-9.]*\) .*/\1/p" "$OUT/pick.txt" | head -1)
            if ! python3 -c 'import sys; sys.exit(not float(sys.argv[1]) > float(sys.argv[2]))' "${sc:-0}" "$PICK_MIN" 2>/dev/null; then
                log "step arm_PRIO1S: SKIP (the best split $pk scores ${sc:-?} vs NEW, not above PICK_MIN $PICK_MIN: PRIO1 + a losing split is not worth the slot)"
                echo skip > "$OUT/rc_arm_PRIO1S"; continue; fi
            ps=$(split_of "$pk"); log "PRIO1S: picked $pk, score $sc vs NEW (PICK_MIN $PICK_MIN)"
        else
            pk=SPLIT$PRIO1S_SPLIT; ps=$(split_of "$PRIO1S_SPLIT")
            if [ -e "$OUT/rc_arm_$pk" ] && [ "$(cat "$OUT/rc_arm_$pk")" != skip ]; then   # the split ran here: it must have passed
                g=$(gate_of "$pk"); [ "$g" = PASS ] || { log "step arm_PRIO1S: SKIP ($pk's boot gate: $g, not PASS)"; echo skip > "$OUT/rc_arm_PRIO1S"; continue; }
            else log "PRIO1S: forced $pk was not run in this window: PRIO1S's own strict boot gate decides"; fi
        fi
        mkarm_named PRIO1S "$ps" || { log "PRIO1S config failed"; continue; }
        log "PRIO1S: PRIO1 + the split of $pk ($ps)"; cfg_line PRIO1S
    fi
    run_arm "$a"
    case $a in SPLITA|SPLITB)
        if [ "$(gate_of "$a")" = FAIL ] && [ "$SPLIT_FALLBACK" = 1 ] && [ "$FB_DONE" = 0 ]; then
            case " $RUN_ARMS " in *" SPLITC "*) ;; *)
                FB_DONE=1; log "$a failed its boot gate: the fallback SPLITC ($SPLIT_C) runs now"; cfg_line SPLITC; run_arm SPLITC ;; esac
        fi ;;
    esac
done
exit 0                                           # -> EXIT trap: production back, health, summary, hub post

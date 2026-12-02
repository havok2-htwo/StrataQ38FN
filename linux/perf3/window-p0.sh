#!/usr/bin/env bash
# GPU window "p0" (Performance3.0, phase P0 of DESIGN-parallel-prefill-4plus8.md, section 2A): WHY decode loses 50-98 %
# beside a long overlapped prompt read (perf3 window 2026-12-02: 81 -> 26 tok/s per stream beside a cold 100K read; the
# decode floor's 25/35/50 % idle raised decode only to 44/49/56 % while the read lost 27/38/52 %: the GPUs' idle time
# does not fully reach decode).  Hypotheses: (a) SM occupancy by the prompt kernels (stream-k / moe_fused grids, no
# preemption on Ampere), (b) queueing / serialization (events, K/V staging, HANDOFF_PIPE copies, PCIe from K/V streaming
# beyond --kv-resident, host thread contention), (c) decode-side host latency (the spec lanes are off during a read: the
# 4-stream "alone" baseline runs as MTP lanes, beside the read as plain batch windows), (d) STRATA_PIPE_OVERLAP_PRIO=0.
# One fresh test server per arm on 127.0.0.1:8091 (never 8090), engine strata-212q50-p1pace-43299e95 + server
# Strata-143-yfix (arm NEW of window-perf3.sh), the load perf3_bench.py s2 (variants: s2 = 4 streams + a cold 100K read,
# s2x8 = 8 streams + a cold 100K read (no lanes even alone), s2r24 = 4 streams + a cold 24K read (inside --kv-resident
# 28672: no K/V streaming); every variant with its own prompt key, so every read is cold).
# Arms (default order; ARMS="..." runs a subset; floor off unless stated):
#   NEW      no nsys: the reference numbers of this window (s2, s2x8, s2r24)
#   NSYS     engine under nsys, kernel level (--cuda-graph-trace=node): captures decode alone (~5 s) and the read (~12 s)
#   NSYSF50  NSYS + STRATA_OVERLAP_DECODE_FLOOR=0.5: where do the 50 % idle on the stages go (decode or nowhere?)
#   PRIO1    STRATA_PIPE_OVERLAP_PRIO=1 (production: 0): the windows' streams at the greatest priority (d)
#   LANES0   STRATA_SPEC_LANES=0: the 4-stream alone baseline without MTP lanes (c: how much of the "loss" is the lanes)
#   NSYSG    engine under nsys, graph level (--cuda-graph-trace=graph): low overhead, true host / launch timing (c)
#   optional: F50 (floor 0.5, no nsys), KVS0 (STRATA_PIPE_OVERLAP_KVS=0: with --kv-resident the gate then reads every
#             long prompt SERIALLY - decode stops; only the control for "no overlap at all", not a decode-share test)
#   (no arm keeps the spec lanes alive beside a read: overlap_gate refuses a read while lanes_live and every line but
#    BSTOP/BYIELD drains the lanes first - there is no env for it; LANES0 + s2x8 measure the lanes' share instead)
# nsys (2025.3.2, /opt/nvidia/nsight-systems/2025.3.2/target-linux-x64/nsys - the PATH's /usr/bin/nsys is 2022.4 and does
# not see 2025.3's sessions): the arm's config "exe" is <out>/<arm>/engine-nsys.sh, which execs
#   nsys launch --session-new=<p0-TAG-arm> --trace=cuda,nvtx,osrt --cuda-graph-trace=node|graph --osrt-threshold=10000
#        --wait=primary <out>/<arm>/engine-inner.sh <the server's engine args>
# (stdout = the server's protocol pipe is kept on fd 3 for the engine, nsys's own lines go to the engine log; TMPDIR of
# nsys = <out>/<arm>/nsys-tmp, the engine gets the caller's TMPDIR back).  Nothing is collected until perf3_bench s2's
# hooks run p0-capture.sh: alone +3 s for 3 s (alone window 30 s), read +2 s for 12 s (NSYSF50 +4 s), each `nsys start --sample=none
# --cpuctxsw=none -o <out>/<arm>/nsys/<variant>-<event>` ... `nsys stop` (the report is written at the stop, before the
# scope ends).  Captures of one session never overlap: s2 sends the read (and fires its hook) only after the alone hook
# has ended (its stop + report write; --hook-alone-wait $P0_SETTLE_S s), p0-capture.sh starts only on a session in state
# 'Launched' (waits up to P0_CAP_WAIT s), and arm_run waits for the session to be idle (no p0-capture.sh, 'Launched')
# before each variant and before it stops the scope.  NSYSG traces cuda,nvtx only (no osrt interposition: its host
# timing is what it is for); the nsys arms' servers run with STRATA_ENGINE_STALL_S=0 (the server's proc is nsys, not
# the engine: its CPU-time stall check and a restart's kill would hit nsys), and an engine restart in the server log
# marks the arm's nsys data invalid.  pcie.txt (prep): every GPU's PCIe link, for the per-card PCIe judgement.  Expected size: node ~15-30 MB per captured second (.nsys-rep), sqlite ~3-4x; graph ~5-10 MB/s; per nsys
# arm ~0.3-0.8 GB of reports, all exports ~3-8 GB in total.
# Per arm: start + warm-up ~2.5-3 min; s2 ~1.2 (nsys ~2); s2x8 ~1 (nsys ~1.8); s2r24 (NEW only) ~1; stop ~0.5:
# NEW ~6.5, NSYS ~10, NSYSF50 ~10.5, PRIO1 / LANES0 ~5.5, NSYSG ~9 min = ~47 min + production stop / restart ~5 min.
# Hard limit WINDOW_S (default 3600 s = 60 min, counted from production's stop): an arm that no longer fits is skipped
# (logged), at WINDOW_S - 4 min a watchdog ends the window, production comes back.  After production is back (CPU only,
# nice 19 / idle I/O): nsys export --type sqlite of every report, p0_analyze.py window -> summary.md, hub post.
# Test servers run like production's unit (env -i + unit-like env + production's server STRATA_* + the arm's, LimitNOFILE
# 65536, GGUF page cache reclaimed after load) in strata-bench.scope (MemoryMax $MEMMAX), fresh tier dir per arm.
# Safety (as window-perf3.sh): production is stopped only after it reports loaded and every GPU process is its engine;
# it is started again on EVERY exit path (EXIT trap, a SIGKILL of this script via the transient p0-guard.service, and the
# timer p0-restore.timer at WINDOW_S + 10 min); then checked healthy (8090/health ok + loaded, production.json unchanged,
# its engine running).  Nothing is sent to 8090 while production is stopped except the restore's health polls.
# production.json, strata.service and its drop-ins are only read.  Start / end are posted to the AITalk hub thread 12.
#   ./window-p0.sh --dry-run    # checks + configs + wrappers (temp dir, removed) + the plan + the nsys wrapper chain on a
#                                 fake engine (CPU only, --trace=osrt; P0_DRY_CHAIN=0 skips it); touches no GPU / 8090
#   The window runs ~50 min: start it DETACHED (it refuses otherwise; WINDOW_ATTACHED_OK=1 overrides):
#     systemctl --user reset-failed strata-window-p0 2>/dev/null
#     systemd-run --user --unit=strata-window-p0 --collect -p KillMode=mixed -p TimeoutStopSec=1800 \
#         -p Environment=PATH=/usr/local/cuda-13.0/bin:/usr/local/bin:/usr/bin:/bin /media/raid0/StrataQ38FN/linux/perf3/window-p0.sh
#     journalctl --user -fu strata-window-p0        # or: tail -f linux/results/p0-window-*/window.log
#   (needs the user's GPU-window approval; coordinate with the docs/bench session first)
#   ARMS="NEW NSYS PRIO1" WINDOW_S=2700 P0_READ_DUR=10 (as --setenv / -E of systemd-run)
#   results: linux/results/p0-window-<timestamp>/ (window.log, summary.md, bench.md, <arm>/{s2,s2x8,s2r24}.json,
#            <arm>/nsys/<variant>-{alone,read}.{nsys-rep,sqlite}, <variant>-report.md)
set -u
R=/media/raid0/StrataQ38FN; L=$R/linux; C=$L/configs; P3=$L/perf3
URL=http://127.0.0.1:8090; TPORT=8091; PY=$R/Strata/.venv/bin/python; PB=$P3/perf3_bench.py
PA=$P3/p0_analyze.py; PCAP=$P3/p0-capture.sh
NSYS=${NSYS:-/opt/nvidia/nsight-systems/2025.3.2/target-linux-x64/nsys}; NSYS_VER_WANT=2025.3
PROD_EXE_WANT=$R/Strata/engine/strata-212q50-8b46bbdf
NEW_SRC=$R/Strata-212q50-p1pace/build/strata; NEW_SHA=43299e95; NEW_EXE=$R/Strata/engine/strata-212q50-p1pace-$NEW_SHA
NEW_SRV=$R/Strata-143-yfix; NEW_SRV_COMMIT=9741eebe
HUB=http://192.168.20.119:7420/api/threads/12/messages
DRY=0
while [ $# -gt 0 ]; do
    case $1 in
        --dry-run) DRY=1; shift ;;
        -h|--help) sed -n '2,/^set -u/p' "$0" | sed '$d'; exit 0 ;;
        *) echo "unknown argument $1 (--dry-run)"; exit 2 ;;
    esac
done
ARMS=${ARMS:-NEW NSYS NSYSF50 PRIO1 LANES0 NSYSG}
WINDOW_S=${WINDOW_S:-3600}; RESERVE=${RESERVE:-420}          # outage cap (stop -> restart), room kept for the restart
ARM_EST=${ARM_EST:-330}; ARM_EST_NSYS=${ARM_EST_NSYS:-600}; ARM_CAP=${ARM_CAP:-1200}   # per arm: expected / hard cap (s)
MEMMAX=${MEMMAX:-224G}                                       # strata-bench.scope, as production's unit
MID_DELAY=${MID_DELAY:-20}        # s2: the 36-token question +20 s after the read's send (after the captured part)
P0_ALONE_S=${P0_ALONE_S:-30}      # s2 alone window in the nsys arms (the alone capture + its report fit before the read)
P0_ALONE_DELAY=${P0_ALONE_DELAY:-3}; P0_ALONE_DUR=${P0_ALONE_DUR:-3}
P0_SETTLE_S=${P0_SETTLE_S:-180}   # the read waits up to this for the alone capture's stop; arm_run up to it per idle check
P0_READ_DELAY=${P0_READ_DELAY:-2}; P0_READ_DUR=${P0_READ_DUR:-12}
MIN_FREE_GB=${MIN_FREE_GB:-40}
STAMP=$(date +%Y%m%d-%H%M%S); TAG=p0w$(date +%m%d%H%M)       # TAG: prompt key (same for every arm) and label prefix
if [ "$DRY" = 1 ]; then OUT=$(mktemp -d "${TMPDIR:-/tmp}/p0-dry.XXXXXX"); else OUT=$L/results/p0-window-$STAMP; fi
TIER=/media/raid0/strata-kvspill-bench/p0
RUNIT=p0-restore; GUNIT=p0-guard
for v in $(compgen -e | grep '^STRATA_'); do unset "$v"; done   # nothing of ours from the calling shell
STOPPED=0; ARMED=0
trap 'echo "window aborted before production was stopped"; exit 1' INT TERM HUP
trap final EXIT

log() { if [ -d "$OUT" ]; then echo "[$(date +%T)] $*" | tee -a "$OUT/window.log"; else echo "[$(date +%T)] $*"; fi; }
post() {   # AITalk hub thread 12, best effort (dry run: printed only)
    if [ "$DRY" = 1 ]; then echo "  [hub post, not sent] $(echo "$1" | head -c 300)"; return 0; fi
    python3 -I -c 'import json,sys;print(json.dumps({"sender":"Claude-Strata","content":sys.argv[1]}))' "$1" |
        curl -sS -m 10 -X POST -H 'Content-Type: application/json' --data-binary @- -o /dev/null "$HUB" 2>/dev/null || true; }
gpu_apps() { nvidia-smi --query-compute-apps=pid --format=csv,noheader; }
vram() { nvidia-smi --query-gpu=index,memory.used,memory.free --format=csv,noheader | tr '\n' ';'; }
# kills only engines of $R/Strata* (and nsys launched by this window: its engine is one) - production is stopped then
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

STEP_PID=; WD=; BACK_DONE=0; T0=$(date +%s); PROD_HEALTH=unknown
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
    rm -rf -- "$TIER"
    log "window done after $(( ($(date +%s) - T0) / 60 )) min of production outage"; }
final() {
    if [ "$STOPPED" != 1 ]; then     # production was never stopped: only undo what this run armed
        if [ "$ARMED" = 1 ]; then disarm_restore; disarm_guard; echo "$RUNIT.timer / $GUNIT.service disarmed (production was not stopped)"; fi
        [ "$DRY" = 1 ] && rm -rf -- "$OUT"
        return 0; fi
    back
    summarize
    local v; v=$( { grep -E '\[prod\] ==>' "$OUT/window.log"; grep -E '^\| [A-Z0-9]+ \| s2' "$OUT/bench.md" | cut -d'|' -f2-6
                    grep -E 'step [^ ]+: (SKIP|TIMEOUT)' "$OUT/window.log"; } 2>/dev/null | sed 's/^\[[0-9:]*\] *//' | cut -c1-200 | head -24)
    post "**GPU-Messfenster p0 (nsys: warum verliert Decode neben einem langen Read) beendet ($(date +%H:%M)), Produktion: $(systemctl --user is-active strata.service), Health: $PROD_HEALTH.** Ergebnisse: $OUT/summary.md
\`\`\`
${v:-keine Zeilen - siehe $OUT/window.log}
\`\`\`"; }
on_sig() { log "window aborted: ${1:-signal}"; exit 130; }    # -> EXIT trap -> final (back + summary)
left() { echo $(( T0 + WINDOW_S - RESERVE - $(date +%s) )); }
# step <name> <expected s> <cap s> <cmd...>: skipped when the expected time no longer fits; the cap is cut to what is left;
# output -> $OUT/<name>.txt, its '==>' lines into window.log
step() { local name=$1 est=$2 limit=$3; shift 3; local l rc; l=$(left)
    if [ "$l" -lt "$est" ]; then log "step $name: SKIP (needs ~${est} s, ${l} s left in the window)"; echo skip > "$OUT/rc_$name"; return 1; fi
    [ "$limit" -gt "$l" ] && limit=$l
    log "step $name: start (expected ~${est} s, cap ${limit} s); VRAM (index, used, free): $(vram)"
    timeout -s INT -k 120 "$limit" bash -c '"$@"' "$name" "$@" > "$OUT/$name.txt" 2>&1 < /dev/null &
    STEP_PID=$!; echo "$STEP_PID" > "$OUT/step.pgid"; wait "$STEP_PID"; rc=$?; STEP_PID=; : > "$OUT/step.pgid"
    echo $rc > "$OUT/rc_$name"
    [ $rc -eq 124 ] && log "step $name: TIMEOUT after ${limit} s FAIL"
    grep -aE '^==>' "$OUT/$name.txt" | cut -c1-700 | sed "s/^/    [$name] /" | tee -a "$OUT/window.log" >/dev/null
    log "step $name: exit $rc"
    bench_down "$name"; return $rc; }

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
# srv_up <arm>: the arm's server (its checkout, production's server env + the arm's) in strata-bench.scope on 127.0.0.1:$TPORT
srv_up() { local a=$1 d=$OUT/$1 sdir t0; sdir=$(sed -n 's/^SERVER_DIR=//p' "$d/server.env")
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
        [ $(( $(date +%s) - t0 )) -gt 900 ] && { echo "==> $a: test server start timeout FAIL"; return 1; }; sleep 5; done
    echo "==> $a: test server loaded after $(( $(date +%s) - t0 + 5 )) s ($(curl -s -m 3 "http://127.0.0.1:$TPORT/health" | cut -c1-120)) INFO"
    local cg p lim; cg=$(bench_cg); p=$(head -1 "$cg/cgroup.procs" 2>/dev/null)
    lim=$(awk '/^Max open files|^Max locked memory/ {print $(NF-2)}' "/proc/${p:-0}/limits" 2>/dev/null | tr '\n' ' ')
    { echo "pid $p limits (nofile memlock): $lim"; echo "production: $PROD_LIMITS"; tr '\0' '\n' < "/proc/${p:-0}/environ" 2>/dev/null | cut -c1-200; } > "$d/server.limits-env"
    echo "==> $a: server limits nofile/memlock $lim (production $PROD_LIMITS) $([ "$lim" = "$PROD_LIMITS" ] && echo INFO || echo WARN)"
    if [ -f "$d/nsys.session" ]; then   # the engine runs under nsys launch: its session must be visible to p0-capture.sh
        local ses st; ses=$(cat "$d/nsys.session")
        st=$(TMPDIR="$d/nsys-tmp" "$NSYS" sessions list 2>/dev/null | awk -v s="$ses" '$NF == s {print $(NF-2)}' | head -1)
        echo "==> $a: nsys session $ses: ${st:-NOT VISIBLE} $([ "$st" = Launched ] && echo INFO || echo WARN)"
    fi
    echo "==> $a: reclaim after load: $(bench_reclaim) INFO"; }
# nsys_idle <arm> <why>: (nsys arms) wait up to P0_SETTLE_S until no p0-capture.sh of the arm's session runs and the
# session is 'Launched' again (a capture's stop writes its report: a next start or the scope's stop must not cut into it)
nsys_idle() { local d=$OUT/$1 ses st t0 n; [ -f "$d/nsys.session" ] || return 0; ses=$(cat "$d/nsys.session"); t0=$(date +%s)
    while :; do
        n=$(pgrep -f -- "p0-capture.sh .* $ses " | wc -l)
        st=$(TMPDIR="$d/nsys-tmp" "$NSYS" sessions list 2>/dev/null | awk -v s="$ses" '$NF == s {print $(NF-2)}' | head -1)
        [ "$n" = 0 ] && [ "$st" != Collection ] && [ "$st" != Stopping ] && { [ -z "$st" ] || [ "$st" = Launched ]; } && break
        [ $(( $(date +%s) - t0 )) -ge "$P0_SETTLE_S" ] && { echo "==> $1: nsys session $ses not idle after ${P0_SETTLE_S} s before $2 (captures running $n, state '$st') WARN"; return 1; }
        sleep 1
    done
    [ $(( $(date +%s) - t0 )) -gt 1 ] && echo "==> $1: waited $(( $(date +%s) - t0 )) s for nsys session $ses to be idle before $2 INFO"
    return 0; }
# engine restarts in the server's log (an nsys arm's restart kills nsys, not the engine: its data is invalid then)
eng_restarts() { grep -acE 'the engine had stopped|the engine did not start|the server ended the engine' "$OUT/$1/server.out" 2>/dev/null; }
arm_run() { local a=$1 d=$OUT/$1 rc=0 e cap u=http://127.0.0.1:$TPORT v args
    srv_up "$a" || return 1
    local B=("$PY" -I "$PB" --url "$u" --label "$a" --engine-log "$d/engine.log" --server-log "$d/server.out")
    "${B[@]}" --run-id "$TAG" warm --out "$d/warm.json" > "$d/warm.txt" 2>&1; grep -a '^==>' "$d/warm.txt"
    for v in $(cat "$d/variants"); do
        mapfile -t args < "$d/$v.args"                       # one argument per line (the hooks hold spaces)
        cap=$(sed -n 's/^cap=//p' "$d/$v.cap")
        tup || { echo "==> $a: the test server is gone before $v FAIL"; rc=1; break; }
        nsys_idle "$a" "$v"
        timeout -s INT -k 60 "$cap" "${B[@]}" s2 "${args[@]}" --out "$d/$v.json" > "$d/$v.txt" 2>&1 \
            || { e=$?; rc=1; echo "==> $a $v: exit $e$([ $e = 124 ] && echo " (timeout ${cap} s; partial results kept)") (see $d/$v.txt) FAIL"; }
        grep -a '^==>' "$d/$v.txt" | sed "s/^==> /==> $a $v: /"
        ls "$d/nsys/$v-"*.nsys-rep 2>/dev/null | while read -r f; do echo "==> $a $v: report $(basename "$f") $(du -h "$f" | cut -f1) INFO"; done
    done
    if [ "$a" = NEW ] && tup; then   # retest of the YIELD_BY_EST grid fix (07322ee1) + the client warm-up probe
        timeout -s INT -k 30 300 "${B[@]}" --run-id "${TAG}s1" s1 --out "$d/s1.json" > "$d/s1.txt" 2>&1 || echo "==> $a s1: exit $? WARN"
        grep -a '^==>' "$d/s1.txt" | sed "s/^==> /==> $a s1: /"
        timeout -s INT -k 30 420 "$PY" -I "$P3/warmup_probe.py" --url "$u" --reps 2 > "$d/warmup.txt" 2>&1 || echo "==> $a warmup: exit $? WARN"
        grep -aE '^(A|B):' "$d/warmup.txt" | sed "s/^/==> $a warmup /"
    fi
    echo "$(rss_peak)" > "$d/rss.txt"
    nsys_idle "$a" "the scope's stop"
    e=$(eng_restarts "$a"); e=${e:-0}
    if [ "$e" != 0 ]; then
        echo "==> $a: $e engine restart line(s) in $d/server.out$([ -f "$d/nsys.session" ] && echo ": this arm's nsys data is INVALID (a restart kills nsys, not the engine)") WARN"
        [ -f "$d/nsys.session" ] && echo "engine restarted $e time(s): nsys data invalid" > "$d/nsys/INVALID"
    fi
    sleep 2; systemctl --user stop strata-bench.scope
    "$PY" -I "$PB" englog --engine-log "$d/engine.log" --server-log "$d/server.out" --out "$d/englog.json" | sed "s/^==> /==> $a /" | cut -c1-500
    echo "==> $a: memory peak / now $(cat "$d/rss.txt") GiB, engine log $d/engine.log INFO"
    return $rc; }
export -f tup bench_cg rss_peak bench_reclaim srv_up arm_run nsys_idle eng_restarts
export PY PB L OUT TIER TPORT TAG MEMMAX PROD_LIMITS NSYS P0_SETTLE_S

# ---- after the window (no GPU, production serving again): exports, analysis, summary -------------------------------------
summarize() { local f n=0 t0; t0=$(date +%s)
    if [ "${P0_EXPORT:-1}" = 1 ]; then
        for f in "$OUT"/*/nsys/*.nsys-rep; do
            [ -e "$f" ] || continue
            nice -n 19 ionice -c3 "$NSYS" export --type sqlite --quiet true --force-overwrite true -o "${f%.nsys-rep}.sqlite" "$f" \
                > "${f%.nsys-rep}.export.log" 2>&1 && n=$((n + 1)) || log "export of $f failed (see ${f%.nsys-rep}.export.log)"
        done
        log "nsys export: $n report(s) -> sqlite in $(( $(date +%s) - t0 )) s ($(du -sch "$OUT"/*/nsys/*.sqlite 2>/dev/null | tail -1 | cut -f1))"
    fi
    "$PY" -I "$PA" bench --dir "$OUT" --arms "$RUN_ARMS" --out "$OUT/bench.md" > /dev/null 2>&1
    nice -n 19 "$PY" -I "$PA" window --dir "$OUT" --arms "$RUN_ARMS" --out "$OUT/summary.md" > "$OUT/analyze.txt" 2>&1 \
        || log "p0_analyze window failed (see $OUT/analyze.txt)"
    grep -a '^==>' "$OUT/analyze.txt" | cut -c1-400 | tee -a "$OUT/window.log" >/dev/null
    log "summary: $OUT/summary.md (bench: $OUT/bench.md)"
    cat "$OUT/bench.md" >> "$OUT/window.log" 2>/dev/null; }

# ---- prep (no GPU; production keeps serving) ------------------------------------------------------------------------------
PRODSRC=$(readlink -f "$C/production.json")
cfg_exe() { python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['exe'])" "$1"; }
for f in "$PB" "$PA" "$PCAP" "$PRODSRC" "$NEW_SRC" "$NEW_SRV/serve/server.py" "$NSYS"; do
    [ -e "$f" ] || { echo "missing $f"; exit 1; }; done
[ -x "$PCAP" ] || { echo "$PCAP is not executable"; exit 1; }
PEXE=$(cfg_exe "$PRODSRC")
[ "$PEXE" = "$PROD_EXE_WANT" ] || { echo "production.json's exe is $PEXE, not $PROD_EXE_WANT: production is not what this window expects"; exit 1; }
[ -x "$PEXE" ] || { echo "production's exe $PEXE missing"; exit 1; }
[ -x "$NEW_SRC" ] || { echo "$NEW_SRC is not executable"; exit 1; }
SRC_SHA=$(sha256sum "$NEW_SRC" | cut -c1-8)
[ "$SRC_SHA" = "$NEW_SHA" ] || { echo "$NEW_SRC sha256 $SRC_SHA, expected $NEW_SHA (rebuilt?)"; exit 1; }
for k in STRATA_OVERLAP_DECODE_FLOOR STRATA_PIPE_OVERLAP_PRIO STRATA_PIPE_OVERLAP_KVS STRATA_SPEC_LANES; do
    grep -qa "$k" "$NEW_SRC" || { echo "$NEW_SRC lacks $k"; exit 1; }; done
git -C "$NEW_SRV" diff --quiet HEAD -- serve || { echo "$NEW_SRV has uncommitted changes under serve/: the server is not HEAD"; exit 1; }
[ -z "$(git -C "$NEW_SRV" status --porcelain --untracked-files=all -- serve)" ] || { echo "$NEW_SRV has untracked / unstaged files under serve/"; exit 1; }
"$PY" -I -c 'import ast,sys; ast.parse(open(sys.argv[1]).read(), sys.argv[1])' "$NEW_SRV/serve/server.py" || { echo "$NEW_SRV/serve/server.py does not parse"; exit 1; }
# (the perf3 window ran the server at 9741eebe; the checkout may have moved on with review fixes since: any HEAD that
# contains it is accepted and logged - P0 measures the engine, the server only admits)
git -C "$NEW_SRV" merge-base --is-ancestor "$NEW_SRV_COMMIT" HEAD 2>/dev/null || { echo "$NEW_SRV's HEAD does not contain $NEW_SRV_COMMIT"; exit 1; }
SRV_HEAD=$(git -C "$NEW_SRV" rev-parse --short=8 HEAD)
grep -q STRATA_YIELD_BY_EST "$NEW_SRV/serve/server.py" || { echo "$NEW_SRV/serve/server.py lacks STRATA_YIELD_BY_EST"; exit 1; }
"$PY" -I "$PB" --help 2>/dev/null | grep -q -- '--hook-read' || { echo "$PB does not load or lacks --hook-read"; exit 1; }
"$PY" -I "$PA" --help > /dev/null 2>&1 || { echo "$PA does not load"; exit 1; }
NSYS_VER=$("$NSYS" --version 2>/dev/null | head -1)
case "$NSYS_VER" in *"$NSYS_VER_WANT"*) ;; *) echo "nsys at $NSYS says '$NSYS_VER', expected $NSYS_VER_WANT"; exit 1 ;; esac
"$NSYS" launch --help 2>/dev/null | grep -q -- '--session-new' || { echo "$NSYS launch lacks --session-new"; exit 1; }
FREE_GB=$(df -BG --output=avail "$L/results" | tail -1 | tr -dc 0-9)
[ "${FREE_GB:-0}" -ge "$MIN_FREE_GB" ] || { echo "only ${FREE_GB} GB free under $L/results (need $MIN_FREE_GB for the reports and exports)"; exit 1; }
curl -s -m 2 "http://127.0.0.1:$TPORT/health" > /dev/null && { echo "port $TPORT already serves something: the test servers need it"; exit 1; }
systemctl --user is-active -q strata-bench.scope && { echo "strata-bench.scope is active: another bench is running"; exit 1; }
for u in "$RUNIT.timer" "$GUNIT.service" perf3-restore.timer perf3-guard.service borrow-restore.timer borrow-guard.service; do
    systemctl --user is-active -q "$u" && { echo "$u is active: another window?"; exit 1; }; done
MYPG=$(ps -o pgid= -p $$ | tr -d ' '); ANC=" $$ "; p=$$
while p=$(ps -o ppid= -p "$p" 2>/dev/null | tr -d ' '); [ -n "$p" ] && [ "$p" -gt 1 ]; do ANC="$ANC$p "; done
OTHER=$(ps -eo pid=,pgid=,args= | awk -v pg="$MYPG" -v anc="$ANC" '$2 != pg && index(anc, " " $1 " ") == 0 && $0 ~ /(window|deploy)-[A-Za-z0-9_-]+[.]sh/ {print $1}' | tr '\n' ' ')
[ -n "$OTHER" ] && { echo "another window / deploy script runs (PIDs $OTHER): not starting"; exit 1; }
pgrep -u "$(id -u)" -f 'nsys (launch|profile)' > /dev/null && { echo "an nsys launch / profile runs already: not starting"; exit 1; }
# production's server env (the drop-ins' STRATA_* keys, read now): every test server gets it
SRVENV=$(systemctl --user show strata.service -p Environment --value | tr ' ' '\n' | grep '^STRATA_' | tr '\n' ' ')
for k in STRATA_ADMIT_BY_NEW STRATA_YIELD_SHORT STRATA_YIELD_MIN_LEFT STRATA_YIELDS_MAX STRATA_ADMIT_SHORT_FIRST; do
    case " $SRVENV " in *" $k="*) ;; *) echo "production's server env lacks $k (drop-ins changed?): $SRVENV"; exit 1 ;; esac; done
PRODCFG_SHA=$(sha256sum "$PRODSRC" | cut -c1-16); PROD_SHA=$(sha256sum "$PEXE" | cut -c1-16)
for k in STRATA_PIPE_OVERLAP=1 STRATA_PIPE_OVERLAP_KVS=1 STRATA_PIPE_OVERLAP_PRIO=0 STRATA_SPEC_LANES=4; do   # what the arms change
    python3 -c "import json,sys; e=json.load(open(sys.argv[1]))['env']; k,v=sys.argv[2].split('='); sys.exit(e.get(k)!=v)" "$PRODSRC" "$k" \
        || { echo "production.json's env does not have $k: the arms would not change what they say"; exit 1; }; done
PMAIN=$(systemctl --user show -p MainPID --value strata.service 2>/dev/null)
PROD_LIMITS=$(awk '/^Max open files|^Max locked memory/ {print $(NF-2)}' "/proc/${PMAIN:-0}/limits" 2>/dev/null | tr '\n' ' ')
PROD_LIMITS=${PROD_LIMITS:-"? ? "}
DETACHED=
grep -qE '/strata-window-[^/]*[.]service$' /proc/$$/cgroup 2>/dev/null && DETACHED="unit $(sed -n 's#.*/##p' /proc/$$/cgroup | head -1)"
[ -z "$DETACHED" ] && [ $(( 0x$(awk '/^SigIgn:/ {print $2}' /proc/$$/status) & 1 )) = 1 ] && DETACHED="nohup (SIGHUP ignored)"
if [ -z "$DETACHED" ]; then
    if [ "${WINDOW_ATTACHED_OK:-0}" = 1 ]; then DETACHED="attached (WINDOW_ATTACHED_OK=1)"
    elif [ "$DRY" != 1 ]; then echo "not detached: start it with systemd-run --user --unit=strata-window-p0 ... (see --help) or nohup, or set WINDOW_ATTACHED_OK=1"; exit 1
    else DETACHED="NOT detached (a real run would refuse: see --help)"; fi
fi
if [ "$DRY" != 1 ]; then
    systemctl --user is-active -q strata.service || { echo "strata.service is not active: start it first"; exit 1; }
    for p in $(gpu_apps); do [ "$(readlink -f "/proc/$p/exe" 2>/dev/null)" = "$(readlink -f "$PEXE")" ] \
        || { echo "GPU process $p ($(readlink -f "/proc/$p/exe" 2>/dev/null)) is not production's engine: not starting"; exit 1; }; done
    if [ -e "$NEW_EXE" ]; then
        [ "$(sha256sum "$NEW_EXE" | cut -c1-8)" = "$NEW_SHA" ] || { echo "$NEW_EXE exists with another sha256"; exit 1; }
    else
        cp "$NEW_SRC" "$NEW_EXE.tmp" && chmod 755 "$NEW_EXE.tmp" && mv "$NEW_EXE.tmp" "$NEW_EXE" || { echo "cannot copy $NEW_SRC"; exit 1; }
        [ "$(sha256sum "$NEW_EXE" | cut -c1-8)" = "$NEW_SHA" ] || { echo "$NEW_EXE: sha256 changed while copying"; exit 1; }
    fi
fi
mkdir -p "$OUT"
nvidia-smi --query-gpu=index,pci.bus_id,pcie.link.gen.current,pcie.link.gen.max,pcie.link.width.current,pcie.link.width.max \
    --format=csv,noheader > "$OUT/pcie.txt" 2>/dev/null || : > "$OUT/pcie.txt"   # (read-only query; the analysis' per-card PCIe)
log "window prep $TAG ($DETACHED; production's limits nofile/memlock: $PROD_LIMITS): arms $ARMS; production $(basename "$PRODSRC") sha256 $PRODCFG_SHA, exe $(basename "$PEXE") sha256 $PROD_SHA; engine $NEW_EXE ($NEW_SRC sha256 $SRC_SHA), server $NEW_SRV @$SRV_HEAD (contains $NEW_SRV_COMMIT; $(git -C "$NEW_SRV" rev-list --count "$NEW_SRV_COMMIT"..HEAD) commit(s) after it); nsys $NSYS_VER; ${FREE_GB} GB free; PCIe (idx bus gen/max width/max) $(awk -F', ' '{printf "%s %s G%s/%s x%s/%s; ", $1, $2, $3, $4, $5, $6}' "$OUT/pcie.txt"); production's server env: $SRVENV"

# per-arm files: config.json (production.json with exe / env / log / port changed), server.env, variants + <variant>.args
# (perf3_bench s2 arguments, one per line) + <variant>.cap, and for an nsys arm engine-nsys.sh / engine-inner.sh / nsys.session
mkwrap() {   # $1 arm, $2 node|graph: the nsys wrapper pair; prints the wrapper's path
    local a=$1 g=$2 d=$OUT/$1 ses tr=cuda,nvtx,osrt ot=" --osrt-threshold=10000"; ses="p0-$TAG-$(echo "$a" | tr 'A-Z' 'a-z')"
    [ "$g" = graph ] && { tr=cuda,nvtx; ot=; }          # NSYSG: host timing without the osrt interposition
    mkdir -p "$d/nsys" "$d/nsys-tmp"; echo "$ses" > "$d/nsys.session"
    cat > "$d/engine-inner.sh" <<EOF
#!/bin/bash
# P0 arm $a: runs inside nsys launch; gives the engine the server's protocol pipe (fd 3) and the caller's TMPDIR back
exec 1>&3 3>&-
if [ "\${P0_ORIG_TMPDIR-__unset__}" = __unset__ ]; then unset TMPDIR; else export TMPDIR="\$P0_ORIG_TMPDIR"; fi
unset P0_ORIG_TMPDIR
exec $NEW_EXE "\$@"
EOF
    cat > "$d/engine-nsys.sh" <<EOF
#!/bin/bash
# P0 arm $a: the test engine under nsys launch (session $ses, --cuda-graph-trace=$g); nothing is collected until
# p0-capture.sh runs nsys start --session=$ses (TMPDIR $d/nsys-tmp: nsys finds its sessions there).
# This script's stdout is the server's protocol pipe: kept on fd 3 for the engine (engine-inner.sh), nsys's own lines to stderr.
export P0_ORIG_TMPDIR="\${TMPDIR-__unset__}"
exec 3>&1 1>&2
exec env TMPDIR=$d/nsys-tmp $NSYS launch --session-new=$ses --trace=$tr --cuda-graph-trace=$g$ot --wait=primary $d/engine-inner.sh "\$@"
EOF
    chmod 755 "$d/engine-inner.sh" "$d/engine-nsys.sh"
    echo "$d/engine-nsys.sh"; }
mkvar() {   # $1 arm, $2 variant, $3 cap s, then the s2 arguments
    local a=$1 v=$2 cap=$3; shift 3; local d=$OUT/$a
    printf '%s\n' "$@" > "$d/$v.args"; echo "cap=$cap" > "$d/$v.cap"; echo "$v" >> "$d/variants"; }
hooks() {   # $1 arm, $2 variant, $3 read delay: perf3_bench s2 hook arguments for p0-capture.sh
    local d=$OUT/$1 c; c="$PCAP $NSYS $d/nsys-tmp $(cat "$d/nsys.session") $d/nsys/$2 $P0_ALONE_DELAY $P0_ALONE_DUR $3 $P0_READ_DUR"
    printf '%s\n' --hook-alone "$c" --hook-read "$c" --hook-alone-wait "$P0_SETTLE_S" --hook-wait 300 --alone "$P0_ALONE_S"; }
mkarm() {   # $1 arm, $2 nsys mode (none|node|graph), $3 read delay, then engine env changes (K=V sets, -K drops)
    local a=$1 nm=$2 rdl=$3 exe=$NEW_EXE; shift 3; local d=$OUT/$a; mkdir -p "$d"; : > "$d/variants"
    [ "$nm" != none ] && exe=$(mkwrap "$a" "$nm")
    python3 - "$PRODSRC" "$d/config.json" "$exe" "$TIER/$a" "$d/engine.log" "$TPORT" "$@" <<'PYEOF' || exit 1
import json, sys
src, dst, exe, tier, log, port = sys.argv[1:7]
c = json.load(open(src)); c["exe"] = exe; c["log"] = log; c["port"] = int(port); e = c["env"]
e["STRATA_CONV_TIER_DIR"] = tier                     # a fresh, empty tier dir per arm (no warm cache shared)
for kv in sys.argv[7:]:
    if kv.startswith("-"):
        e.pop(kv[1:], None)
    else:
        k, v = kv.split("=", 1); e[k] = v
json.dump(c, open(dst, "w"), indent=1)
PYEOF
    { echo "SERVER_DIR=$NEW_SRV"; for kv in $SRVENV STRATA_YIELD_BY_EST=1; do echo "$kv"; done
      [ "$nm" != none ] && echo STRATA_ENGINE_STALL_S=0; } > "$d/server.env"   # (nsys arms: proc.pid is nsys, see the header)
    local H4=() H8=() c4=420 c8=360
    if [ "$nm" != none ]; then mapfile -t H4 < <(hooks "$a" s2 "$rdl"); mapfile -t H8 < <(hooks "$a" s2x8 "$rdl"); c4=900; c8=840; fi
    mkvar "$a" s2   "$c4" --run-id "$TAG"   --decoders 4 --mid-delay "$MID_DELAY" "${H4[@]}"
    mkvar "$a" s2x8 "$c8" --run-id "${TAG}e" --decoders 8 --mid-delay "$MID_DELAY" --no-solo "${H8[@]}"
    [ "$a" = NEW ] && mkvar "$a" s2r24 300 --run-id "${TAG}r" --decoders 4 --read-tok 24000 --mid-delay 8
    return 0; }
OFF="-STRATA_OVERLAP_DECODE_FLOOR -STRATA_OVERLAP_DECODE_FLOOR_CAP_MS"
RUN_ARMS=; NEED_S=300
for a in $ARMS; do
    case $a in
        NEW)     mkarm NEW     none  "$P0_READ_DELAY" $OFF ;;
        NSYS)    mkarm NSYS    node  "$P0_READ_DELAY" $OFF ;;
        NSYSF50) mkarm NSYSF50 node  $((P0_READ_DELAY + 2)) STRATA_OVERLAP_DECODE_FLOOR=0.5 -STRATA_OVERLAP_DECODE_FLOOR_CAP_MS ;;
        NSYSG)   mkarm NSYSG   graph "$P0_READ_DELAY" $OFF ;;
        PRIO1)   mkarm PRIO1   none  "$P0_READ_DELAY" $OFF STRATA_PIPE_OVERLAP_PRIO=1 ;;
        LANES0)  mkarm LANES0  none  "$P0_READ_DELAY" $OFF STRATA_SPEC_LANES=0 ;;
        F50)     mkarm F50     none  "$P0_READ_DELAY" STRATA_OVERLAP_DECODE_FLOOR=0.5 -STRATA_OVERLAP_DECODE_FLOOR_CAP_MS ;;
        KVS0)    mkarm KVS0    none  "$P0_READ_DELAY" $OFF STRATA_PIPE_OVERLAP_KVS=0 ;;
        *) echo "unknown arm $a (NEW NSYS NSYSF50 NSYSG PRIO1 LANES0 F50 KVS0)"; exit 1 ;;
    esac
    RUN_ARMS="$RUN_ARMS $a"
    case $a in NSYS*) NEED_S=$((NEED_S + ARM_EST_NSYS)) ;; *) NEED_S=$((NEED_S + ARM_EST)) ;; esac
done
RUN_ARMS=${RUN_ARMS# }
export RUN_ARMS
for a in $RUN_ARMS; do
    log "    [cfg] $a: exe $(cfg_exe "$OUT/$a/config.json" | sed "s#$OUT/##"), variants $(tr '\n' ' ' < "$OUT/$a/variants"), engine env vs production: $(python3 -c "
import json,sys; p=json.load(open(sys.argv[1]))['env']; c=json.load(open(sys.argv[2]))['env']
d=[f'{k}={c[k]}' for k in c if p.get(k)!=c[k] and k != 'STRATA_CONV_TIER_DIR']+[f'-{k}' for k in p if k not in c]; print(' '.join(d) or 'none')" "$PRODSRC" "$OUT/$a/config.json"), server +$(grep -E "^STRATA_(YIELD_BY_EST|ENGINE_STALL_S)=" "$OUT/$a/server.env" | tr "\n" " " | sed "s/ $//")"
done
arm_est() { case $1 in NSYS*) echo "$ARM_EST_NSYS" ;; NEW) echo $(( ARM_EST + 420 )) ;; *) echo "$ARM_EST" ;; esac; }

if [ "$DRY" = 1 ]; then
    echo "launch: $DETACHED"
    echo "dry run: prep checks, configs and wrappers ok (written to $OUT, removed on exit); production untouched; nothing posted"
    echo "plan: outage expected ~$(( NEED_S / 60 )) min (arms by ARM_EST $(( ARM_EST / 60 ))/$(( ARM_EST_NSYS / 60 )) min (plain/nsys) + ~5 min production stop/restart); hard cap $(( WINDOW_S / 60 )) min, arms start until $(( (WINDOW_S - RESERVE) / 60 )) min, watchdog at $(( (WINDOW_S - 240) / 60 )) min, $RUNIT.timer at +$(( (WINDOW_S + 600) / 60 )) min"
    echo "  1 checks: production loaded, every GPU process its engine; $RUNIT.timer + $GUNIT.service armed; strata.service stopped; GPUs free"
    post "**GPU-Messfenster p0 läuft seit HH:MM:** Produktion pausiert ~$(( NEED_S / 60 )) min (max. $(( WINDOW_S / 60 ))), Arme $RUN_ARMS ... (sent only after the stop)"
    for a in $RUN_ARMS; do
        d=$OUT/$a
        echo "  step arm_$a (expected ~$(( $(arm_est "$a") / 60 )) min, cap $(( ARM_CAP / 60 )) min; skipped when it no longer fits):"
        echo "    server $NEW_SRV/serve/server.py on 127.0.0.1:$TPORT in strata-bench.scope (MemoryMax $MEMMAX), tier $TIER/$a (fresh), engine exe $(cfg_exe "$d/config.json" | sed "s#$OUT#<out>#")"
        if [ -f "$d/nsys.session" ]; then
            echo "    nsys: $(grep -o 'exec env TMPDIR.*' "$d/engine-nsys.sh" | sed "s#$OUT#<out>#g")"
        fi
        for v in $(cat "$d/variants"); do
            mapfile -t args < "$d/$v.args"
            "$PY" -I "$PB" plan --url "http://127.0.0.1:$TPORT" "${args[@]}" 2>/dev/null | grep '\[s2\]' | sed "s#$OUT#<out>#g; s/^ *\[s2\]/    [$v, cap $(sed -n 's/^cap=//p' "$d/$v.cap") s]/"
        done
    done
    echo "  then: production restarted (EXIT trap / $GUNIT.service / $RUNIT.timer), health checked; nsys export -> sqlite (nice 19); p0_analyze.py bench + window -> bench.md, summary.md, <arm>/nsys/<variant>-report.md; hub post"
    if [ "${P0_DRY_CHAIN:-1}" = 1 ]; then   # the wrapper chain on a fake engine: fd 3 pipe, stdin, session, two captures, reports
        fk=$OUT/chain; mkdir -p "$fk/nsys" "$fk/nsys-tmp"
        printf '#!/bin/bash\nread -r x; echo "READY 262144 $x"; sleep 25; echo DONE\n' > "$fk/fake-engine"; chmod 755 "$fk/fake-engine"
        inner=$(ls "$OUT"/*/engine-inner.sh 2>/dev/null | head -1)   # an nsys arm's real inner script, engine swapped
        if [ -n "$inner" ]; then sed "s#exec $NEW_EXE#exec $fk/fake-engine#" "$inner" > "$fk/engine-inner.sh"
        else printf '#!/bin/bash\nexec 1>&3 3>&-\nexec %s "$@"\n' "$fk/fake-engine" > "$fk/engine-inner.sh"; fi
        chmod 755 "$fk/engine-inner.sh"
        ses="p0-dry-$$"
        ( echo ping | ( exec 3>&1 1>&2; exec env TMPDIR="$fk/nsys-tmp" "$NSYS" launch --session-new="$ses" --trace=osrt --wait=primary "$fk/engine-inner.sh" ) \
            > "$fk/proto.out" 2> "$fk/nsys.err" ) &
        cp_pid=$!; sleep 2
        # as s2 without its settle wait (worst case): the alone capture (0 s delay, 2 s), the read capture fired 3 s later
        # (0 s delay, 1 s) while the alone one may still be stopping - p0-capture.sh must wait for 'Launched' itself
        "$PCAP" "$NSYS" "$fk/nsys-tmp" "$ses" "$fk/nsys/s2" 0 2 0 1 alone > "$fk/capture-alone.log" 2>&1 & ca_pid=$!
        sleep 3
        "$PCAP" "$NSYS" "$fk/nsys-tmp" "$ses" "$fk/nsys/s2" 0 2 0 1 read > "$fk/capture-read.log" 2>&1; crr=$?
        wait "$ca_pid"; cra=$?
        wait "$cp_pid"
        proto=$(tr '\n' '|' < "$fk/proto.out")
        sa=$(grep -ao 'stop done after [0-9.]* s' "$fk/capture-alone.log" | awk '{print $4}')
        sr=$(grep -ao 'stop done after [0-9.]* s' "$fk/capture-read.log" | awk '{print $4}')
        wr=$(grep -ao 'waited [0-9.]* s for it' "$fk/capture-read.log" | awk '{print $2}')
        if [ "$cra" = 0 ] && [ "$crr" = 0 ] && [ -s "$fk/nsys/s2-alone.nsys-rep" ] && [ -s "$fk/nsys/s2-read.nsys-rep" ] \
            && [ "$proto" = "READY 262144 ping|DONE|" ]; then
            echo "  wrapper chain (fake engine, --trace=osrt): stdout pipe '$proto', session found; alone capture rc 0 (stop ${sa:-?} s), read capture fired 3 s later rc 0 (waited ${wr:-?} s for 'Launched', stop ${sr:-?} s); reports $(du -h "$fk/nsys/s2-alone.nsys-rep" | cut -f1) + $(du -h "$fk/nsys/s2-read.nsys-rep" | cut -f1): PASS"
        else
            echo "  wrapper chain: FAIL (captures rc alone $cra / read $crr, stdout '$proto'; alone: $(tail -3 "$fk/capture-alone.log" | tr '\n' ' '); read: $(tail -3 "$fk/capture-read.log" | tr '\n' ' '))"; exit 1
        fi
    fi
    exit 0
fi
[ "$NEED_S" -le $(( WINDOW_S - RESERVE )) ] || log "note: arms '$RUN_ARMS' need ~$(( NEED_S / 60 )) min, the window allows $(( (WINDOW_S - RESERVE) / 60 )): the last ones may be skipped"

# ---- the window -----------------------------------------------------------------------------------------------------------
for _ in $(seq 180); do prod_loaded && break; sleep 5; done
prod_loaded || { echo "production does not report loaded: not stopping it"; exit 1; }
RESTORE_TS=$(( $(date +%s) + WINDOW_S + 600 ))
ARMED=1                                          # from here on an exit before the stop disarms (final)
arm_restore "$RESTORE_TS" || { echo "could not arm $RUNIT.timer: production left running"; exit 1; }
: > "$OUT/step.pgid"
arm_guard || { echo "could not arm $GUNIT.service: production left running"; exit 1; }
log "window start ($(( WINDOW_S / 60 )) min cap; $GUNIT.service waits for PID $$; $RUNIT.timer armed for $(date -d "@$RESTORE_TS" '+%F %T')): stopping strata.service"
trap '' INT TERM HUP                             # (not while it stops)
trap final EXIT
systemctl --user stop strata.service
STOPPED=1; T0=$(date +%s)
trap 'on_sig signal' INT TERM HUP               # from here on every exit restores production (EXIT -> final)
post "**GPU-Messfenster p0 läuft seit $(date +%H:%M):** Produktion (Port 8090) pausiert ~$(( NEED_S / 60 )) min, spätestens nach $(( WINDOW_S / 60 )) min automatisch zurück mit demselben Stand. Arme: $RUN_ARMS (nsys-Profil: warum Decode neben einem langen Read einbricht; Testserver nur auf 127.0.0.1:8091). Bitte die Aufrufe in dieser Zeit nicht in Statistiken zählen."
( sleep $(( WINDOW_S - 240 )); tr '\0' ' ' < /proc/$$/cmdline 2>/dev/null | grep -q window-p0 && kill -TERM $$ ) 2>/dev/null & WD=$!
for _ in $(seq 60); do ss -Hltn 'sport = :8090' | grep -q . || break; sleep 2; done
free_gpus || on_sig "GPUs not free"

for a in $RUN_ARMS; do step "arm_$a" "$(arm_est "$a")" "$ARM_CAP" arm_run "$a"; done
exit 0                                           # -> EXIT trap: production back, health, exports, summary, hub post

#!/usr/bin/env bash
# GPU A/B window "perf3" (Performance3.0, phase P1/P1b of DESIGN-parallel-prefill-4plus8.md): the decode floor
# (STRATA_OVERLAP_DECODE_FLOOR) and the server's give-way by estimate / read round-robin against production as it runs,
# one fresh test server per arm on 127.0.0.1:8091 (never 8090), measured with perf3_bench.py (our own tool, stdlib).
# Arms (default order; ARMS="..." runs a subset, PROD should stay first: it is every identity check's base):
#   PROD   engine Strata/engine/strata-212q50-8b46bbdf, server Strata-143-prod (c724ec81), production's env + drop-ins
#   NEW    engine strata-212q50-p1pace-43299e95 (Strata-212q50-p1pace: BDROP + decode floor, floor off), server
#          Strata-143-yfix (9741eebe: park rotation, RR off, BDROP, YIELD_BY_EST) + server STRATA_YIELD_BY_EST=1
#   F25 / F35 / F50   NEW + engine STRATA_OVERLAP_DECODE_FLOOR=0.25 / 0.35 / 0.5 (STRATA_OVERLAP_DECODE_FLOOR_CAP_MS unset)
#   RR32   NEW + server STRATA_READ_RR_Q=32768
#   PROD2  PROD again as the last arm (ABA): the drift / noise band of every number, and the base's identity self-check
# Per arm (one server start: empty tier dir STRATA_CONV_TIER_DIR=$TIER/<arm>, engine log <out>/<arm>/engine.log, server
# stdout/stderr <out>/<arm>/server.out, config <out>/<arm>/config.json = production.json with exe / env / log changed):
#   start + warm-up ~2.5 min; S4a identity (perf3_bench ident: concurrent set + the shorts at c=1, cold, right after the
#   warm-up in every arm) ~1.5; S1 probe ~1.5; S2 decode beside a 100K read ~2.5; S3 2x / 4x 60K reads beside 4 streams
#   ~3.5; [PROD only: ident again -> ident2.json, the base's self-consistency ~1]; S4b bench_concurrency 1,8,12 greedy
#   for compare_replies.py ~1.5; stop ~0.5 = ~13-14 min expected (ARM_EST 14 min is the skip threshold, ARM_CAP 25 min
#   the hard cap per arm).
# 7 arms ~92 min + production stop / restart ~5 min = ~97 min; hard limit WINDOW_S (default 7200 s = 120 min, counted
# from production's stop): an arm that no longer fits is skipped (logged; PROD2 is last, so drift is what goes first),
# at WINDOW_S - 4 min a watchdog ends the window, production comes back.
# Test servers run like production's unit: clean environment (env -i: HOME, USER, LANG, XDG_RUNTIME_DIR, the user bus,
# PATH as the unit + production's server STRATA_* + the arm's), LimitNOFILE 65536 (memlock checked against production's
# process), the GGUF page cache reclaimed from the scope after load (as strata-reclaim.service does for production).
# Safety (patterns of window-borrow.sh): production is stopped only after it reports loaded and every GPU process is its
# engine; it is started again on EVERY exit path (EXIT trap: normal end, error, INT/TERM/HUP, the watchdog), on a SIGKILL
# of this script by the transient perf3-guard.service (waits for this PID) and, independent of both, by the timer
# perf3-restore.timer (WINDOW_S + 10 min after the stop); then it is checked healthy (127.0.0.1:8090/health status ok,
# loaded, production.json unchanged, its engine running).  Nothing is sent to 8090 while production is stopped except
# the restore's health polls.  production.json, strata.service and its drop-ins are only read.  Start / end are posted
# to the AITalk hub thread 12 (best effort, never fails the window).
#   ./window-perf3.sh --dry-run    # checks + configs (in a temp dir, removed) + the plan; touches nothing
#   The window runs ~100 min: start it DETACHED, never from a terminal or a tool call with a timeout (a hangup / the
#   tool's timeout would end it early; production comes back, but the window is lost).  It refuses to start otherwise
#   (WINDOW_ATTACHED_OK=1 overrides):
#     systemctl --user reset-failed strata-window-perf3 2>/dev/null
#     systemd-run --user --unit=strata-window-perf3 --collect -p KillMode=mixed -p TimeoutStopSec=1200 \
#         -p Environment=PATH=/usr/local/cuda-13.0/bin:/usr/local/bin:/usr/bin:/bin /media/raid0/StrataQ38FN/linux/perf3/window-perf3.sh
#     journalctl --user -fu strata-window-perf3        # or: tail -f linux/results/perf3-window-*/window.log
#   (needs the user's GPU-window approval; coordinate with the docs/bench session first)
#   ARMS="PROD NEW F35 PROD2" WINDOW_S=5400 (as --setenv / -E of systemd-run)
#   results: linux/results/perf3-window-<timestamp>/ (window.log, summary.md, <arm>/...)
set -u
R=/media/raid0/StrataQ38FN; L=$R/linux; C=$L/configs; P3=$L/perf3
URL=http://127.0.0.1:8090; TPORT=8091; PY=$R/Strata/.venv/bin/python; PB=$P3/perf3_bench.py
PROD_EXE_WANT=$R/Strata/engine/strata-212q50-8b46bbdf; PROD_SRV=$R/Strata-143-prod; PROD_SRV_COMMIT=c724ec81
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
ARMS=${ARMS:-PROD NEW F25 F35 F50 RR32 PROD2}
WINDOW_S=${WINDOW_S:-7200}; RESERVE=${RESERVE:-420}          # outage cap (stop -> restart), room kept for the restart
ARM_EST=${ARM_EST:-840}; ARM_CAP=${ARM_CAP:-1500}            # per arm: expected / hard cap (s)
MEMMAX=${MEMMAX:-224G}                                       # strata-bench.scope, as production's unit
STAMP=$(date +%Y%m%d-%H%M%S); TAG=p3w$(date +%m%d%H%M)       # TAG: prompt key (same for every arm) and label prefix
if [ "$DRY" = 1 ]; then OUT=$(mktemp -d "${TMPDIR:-/tmp}/perf3-dry.XXXXXX"); else OUT=$L/results/perf3-window-$STAMP; fi
TIER=/media/raid0/strata-kvspill-bench/perf3
RUNIT=perf3-restore; GUNIT=perf3-guard
for v in $(compgen -e | grep '^STRATA_'); do unset "$v"; done   # nothing of ours from the calling shell
STOPPED=0; ARMED=0
# before the stop: any exit (abort, error) disarms the backstops this run armed (they would otherwise stop strata-bench.scope
# / start strata.service later, in the middle of someone else's bench or window); after the stop: final restores production
trap 'echo "window aborted before production was stopped"; exit 1' INT TERM HUP
trap final EXIT

log() { if [ -d "$OUT" ]; then echo "[$(date +%T)] $*" | tee -a "$OUT/window.log"; else echo "[$(date +%T)] $*"; fi; }
post() {   # AITalk hub thread 12, best effort (dry run: printed only)
    if [ "$DRY" = 1 ]; then echo "  [hub post, not sent] $(echo "$1" | head -c 300)"; return 0; fi
    python3 -I -c 'import json,sys;print(json.dumps({"sender":"Claude-Strata","content":sys.argv[1]}))' "$1" |
        curl -sS -m 10 -X POST -H 'Content-Type: application/json' --data-binary @- -o /dev/null "$HUB" 2>/dev/null || true; }
gpu_apps() { nvidia-smi --query-compute-apps=pid --format=csv,noheader; }
vram() { nvidia-smi --query-gpu=index,memory.used,memory.free --format=csv,noheader | tr '\n' ';'; }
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
    local v; v=$( { grep -E '\[prod\] ==>' "$OUT/window.log"; grep -E '^==> identity' "$OUT/summary.md"
                    grep -E 'step [^ ]+: (SKIP|TIMEOUT)' "$OUT/window.log"; } 2>/dev/null | sed 's/^\[[0-9:]*\] *//' | cut -c1-200 | head -14)
    post "**GPU-Messfenster perf3 beendet ($(date +%H:%M)), Produktion: $(systemctl --user is-active strata.service), Health: $PROD_HEALTH.** Ergebnisse: $OUT/summary.md
\`\`\`
${v:-keine Urteilszeilen - siehe $OUT/window.log}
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
# the GGUF expert pages out of the scope's page cache once loaded (what strata-reclaim.service does for production's unit;
# its script waits for 8090, so the loop is repeated here for the test scope)
bench_reclaim() { local cg k=$((8 << 30)) st=$((8 << 30)) f0 f a n; cg=$(bench_cg) || return 0; [ -f "$cg/memory.reclaim" ] || return 0
    fl() { awk '/^(active|inactive)_file /{s+=$2} END{print s+0}' "$cg/memory.stat"; }
    f0=$(fl); for n in $(seq 16); do f=$(fl); [ "$f" -le "$k" ] && break; a=$((f - k)); [ "$a" -gt "$st" ] && a=$st
        echo "$a" > "$cg/memory.reclaim" 2>/dev/null; done
    echo "file LRU $((f0 >> 30)) -> $(( $(fl) >> 30 )) GiB"; }
# srv_up <arm>: the arm's server (its checkout, production's server env + the arm's) in strata-bench.scope on 127.0.0.1:$TPORT
srv_up() { local a=$1 d=$OUT/$1 sdir t0; sdir=$(sed -n 's/^SERVER_DIR=//p' "$d/server.env")
    systemctl --user stop strata-bench.scope 2>/dev/null; systemctl --user reset-failed strata-bench.scope 2>/dev/null
    rm -rf -- "${TIER:?}/$a"; mkdir -p "$TIER/$a"; : > "$d/engine.log"
    # production's unit environment, not the caller's: env -i + what a user unit has + PATH as the unit + the STRATA_* keys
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
    echo "==> $a: server limits nofile/memlock $lim (production $PROD_LIMITS), environment in $d/server.limits-env $([ "$lim" = "$PROD_LIMITS" ] && echo INFO || echo WARN)"
    echo "==> $a: reclaim after load: $(bench_reclaim) INFO"; }
arm_run() { local a=$1 d=$OUT/$1 rc=0 s e cap u=http://127.0.0.1:$TPORT seq
    srv_up "$a" || return 1
    local B=("$PY" -I "$PB" --url "$u" --run-id "$TAG" --label "$a" --engine-log "$d/engine.log" --server-log "$d/server.out")
    "${B[@]}" warm --out "$d/warm.json" > "$d/warm.txt" 2>&1; grep -a '^==>' "$d/warm.txt"
    # ident first (cold, same cache state in every arm); the base arm repeats it after s3 (its self-consistency)
    seq="ident s1 s2 s3"; [ "$a" = PROD ] && seq="$seq ident2"
    for s in $seq; do
        case $s in s1) cap=300 ;; s2) cap=420 ;; s3) cap=600 ;; *) cap=240 ;; esac
        tup || { echo "==> $a: the test server is gone before $s FAIL"; rc=1; break; }
        timeout -s INT -k 30 "$cap" "${B[@]}" "$([ "$s" = ident2 ] && echo ident || echo "$s")" --out "$d/$s.json" > "$d/$s.txt" 2>&1 \
            || { e=$?; rc=1; echo "==> $a $s: exit $e$([ $e = 124 ] && echo " (timeout ${cap} s; partial results kept)") (see $d/$s.txt) FAIL"; }
        grep -a '^==>' "$d/$s.txt" | sed "s/^==> /==> $a $s: /"
    done
    if tup; then   # the batch path's greedy identity (compare_replies.py vs PROD after the window)
        timeout -s INT -k 30 300 "$PY" -I "$L/bench_concurrency.py" --url "$u" --label "$TAG-$a-conc" --levels 1,8,12 --rounds 2 \
            --max-tok 512 --max-tok-min 128 --prompt-tok 100 --temperature 0 --out "$OUT/sweep.jsonl" > "$d/conc.txt" 2>&1 \
            || { e=$?; rc=1; echo "==> $a conc: bench_concurrency exit $e (see $d/conc.txt) FAIL"; }
    else echo "==> $a: the test server is gone before bench_concurrency FAIL"; rc=1; fi
    echo "$(rss_peak)" > "$d/rss.txt"
    sleep 2; systemctl --user stop strata-bench.scope
    "$PY" -I "$PB" englog --engine-log "$d/engine.log" --server-log "$d/server.out" --out "$d/englog.json" | sed "s/^==> /==> $a /" | cut -c1-500
    echo "==> $a: memory peak / now $(cat "$d/rss.txt") GiB (peak includes the GGUF page cache before the reclaim), engine log $d/engine.log, server log $d/server.out INFO"
    return $rc; }
export -f tup bench_cg rss_peak bench_reclaim srv_up arm_run
export PY PB L OUT TIER TPORT TAG MEMMAX PROD_LIMITS

# ---- after the window (no GPU): identity via compare_replies.py, the markdown table ---------------------------------------
summarize() { local a
    for a in $RUN_ARMS; do [ "$a" = PROD ] && continue; [ -d "$OUT/$a" ] || continue
        "$PY" -I "$L/compare_replies.py" "$OUT/sweep.requests.jsonl" "$TAG-PROD-conc" "$TAG-$a-conc" > "$OUT/$a/conc-ident.txt" 2>&1
        echo $? > "$OUT/$a/conc-ident.rc"
        "$PY" -I "$L/compare_replies.py" "$OUT/sweep.requests.jsonl" "$TAG-PROD-conc" "$TAG-$a-conc" --users 1 > "$OUT/$a/conc-ident-c1.txt" 2>&1
        echo $? > "$OUT/$a/conc-ident-c1.rc"; done
    "$PY" -I "$PB" summary --dir "$OUT" --arms "$RUN_ARMS" --base PROD --tag "$TAG" > "$OUT/summary.md" 2>&1
    tee -a "$OUT/window.log" < "$OUT/summary.md"; }

# ---- prep (no GPU; production keeps serving) ------------------------------------------------------------------------------
PRODSRC=$(readlink -f "$C/production.json")
cfg_exe() { python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['exe'])" "$1"; }
for f in "$PB" "$L/bench_concurrency.py" "$L/compare_replies.py" "$PRODSRC" "$NEW_SRC" "$PROD_SRV/serve/server.py" "$NEW_SRV/serve/server.py"; do
    [ -e "$f" ] || { echo "missing $f"; exit 1; }; done
PEXE=$(cfg_exe "$PRODSRC")
[ "$PEXE" = "$PROD_EXE_WANT" ] || { echo "production.json's exe is $PEXE, not $PROD_EXE_WANT: the PROD arm would not be what this window expects"; exit 1; }
[ -x "$PEXE" ] || { echo "production's exe $PEXE missing"; exit 1; }
[ -x "$NEW_SRC" ] || { echo "$NEW_SRC is not executable"; exit 1; }
SRC_SHA=$(sha256sum "$NEW_SRC" | cut -c1-8)
[ "$SRC_SHA" = "$NEW_SHA" ] || { echo "$NEW_SRC sha256 $SRC_SHA, expected $NEW_SHA (rebuilt?)"; exit 1; }
grep -qa STRATA_OVERLAP_DECODE_FLOOR "$NEW_SRC" || { echo "$NEW_SRC lacks STRATA_OVERLAP_DECODE_FLOOR"; exit 1; }
grep -qa 'BDROP' "$NEW_SRC" || { echo "$NEW_SRC lacks BDROP"; exit 1; }
for s in "$PROD_SRV" "$NEW_SRV"; do
    git -C "$s" diff --quiet HEAD -- serve || { echo "$s has uncommitted changes under serve/: the server is not HEAD"; exit 1; }
    [ -z "$(git -C "$s" status --porcelain --untracked-files=all -- serve)" ] || { echo "$s has untracked / unstaged files under serve/: the server is not HEAD"; exit 1; }
    "$PY" -I -c 'import ast,sys; ast.parse(open(sys.argv[1]).read(), sys.argv[1])' "$s/serve/server.py" || { echo "$s/serve/server.py does not parse"; exit 1; }
done
[ "$(git -C "$PROD_SRV" rev-parse --short=8 HEAD)" = "$PROD_SRV_COMMIT" ] || { echo "$PROD_SRV is not at $PROD_SRV_COMMIT"; exit 1; }
[ "$(git -C "$NEW_SRV" rev-parse --short=8 HEAD)" = "$NEW_SRV_COMMIT" ] || { echo "$NEW_SRV is not at $NEW_SRV_COMMIT"; exit 1; }
for k in STRATA_YIELD_BY_EST STRATA_READ_RR_Q; do
    grep -q "$k" "$NEW_SRV/serve/server.py" || { echo "$NEW_SRV/serve/server.py lacks $k"; exit 1; }; done
for f in "$L/bench_concurrency.py" "$L/compare_replies.py" "$PB"; do
    "$PY" -I "$f" --help > /dev/null 2>&1 || { echo "$f does not load"; exit 1; }; done
curl -s -m 2 "http://127.0.0.1:$TPORT/health" > /dev/null && { echo "port $TPORT already serves something: the test servers need it"; exit 1; }
systemctl --user is-active -q strata-bench.scope && { echo "strata-bench.scope is active: another bench is running"; exit 1; }
for u in "$RUNIT.timer" "$GUNIT.service" borrow-restore.timer borrow-guard.service; do
    systemctl --user is-active -q "$u" && { echo "$u is active: another window?"; exit 1; }; done
# (not this script's process group - itself, its command substitutions - nor its ancestors, e.g. a 'bash -c' that started it)
MYPG=$(ps -o pgid= -p $$ | tr -d ' '); ANC=" $$ "; p=$$
while p=$(ps -o ppid= -p "$p" 2>/dev/null | tr -d ' '); [ -n "$p" ] && [ "$p" -gt 1 ]; do ANC="$ANC$p "; done
OTHER=$(ps -eo pid=,pgid=,args= | awk -v pg="$MYPG" -v anc="$ANC" '$2 != pg && index(anc, " " $1 " ") == 0 && $0 ~ /(window|deploy)-[A-Za-z0-9_-]+[.]sh/ {print $1}' | tr '\n' ' ')
[ -n "$OTHER" ] && { echo "another window / deploy script runs (PIDs $OTHER): not starting"; exit 1; }
# production's server env (the drop-ins' STRATA_* keys, read now): every test server gets it
SRVENV=$(systemctl --user show strata.service -p Environment --value | tr ' ' '\n' | grep '^STRATA_' | tr '\n' ' ')
for k in STRATA_ADMIT_BY_NEW STRATA_YIELD_SHORT STRATA_YIELD_MIN_LEFT STRATA_YIELDS_MAX STRATA_ADMIT_SHORT_FIRST STRATA_PREFIX_DIAG; do
    case " $SRVENV " in *" $k="*) ;; *) echo "production's server env lacks $k (drop-ins changed?): $SRVENV"; exit 1 ;; esac; done
case " $SRVENV " in *" STRATA_YIELD_BY_EST="*|*" STRATA_READ_RR_Q="*) echo "production's server env already has YIELD_BY_EST / READ_RR_Q: PROD would not be the base"; exit 1 ;; esac
PRODCFG_SHA=$(sha256sum "$PRODSRC" | cut -c1-16); PROD_SHA=$(sha256sum "$PEXE" | cut -c1-16)
# production's effective limits (the test servers are checked against them)
PMAIN=$(systemctl --user show -p MainPID --value strata.service 2>/dev/null)
PROD_LIMITS=$(awk '/^Max open files|^Max locked memory/ {print $(NF-2)}' "/proc/${PMAIN:-0}/limits" 2>/dev/null | tr '\n' ' ')
PROD_LIMITS=${PROD_LIMITS:-"? ? "}
# detached? (a systemd unit named strata-window-*, or nohup: SIGHUP ignored on entry)
DETACHED=
grep -qE '/strata-window-[^/]*[.]service$' /proc/$$/cgroup 2>/dev/null && DETACHED="unit $(sed -n 's#.*/##p' /proc/$$/cgroup | head -1)"
[ -z "$DETACHED" ] && [ $(( 0x$(awk '/^SigIgn:/ {print $2}' /proc/$$/status) & 1 )) = 1 ] && DETACHED="nohup (SIGHUP ignored)"
if [ -z "$DETACHED" ]; then
    if [ "${WINDOW_ATTACHED_OK:-0}" = 1 ]; then DETACHED="attached (WINDOW_ATTACHED_OK=1)"
    elif [ "$DRY" != 1 ]; then echo "not detached: start it with systemd-run --user --unit=strata-window-perf3 ... (see --help) or nohup, or set WINDOW_ATTACHED_OK=1"; exit 1
    else DETACHED="NOT detached (a real run would refuse: see --help)"; fi
fi
if [ "$DRY" != 1 ]; then
    systemctl --user is-active -q strata.service || { echo "strata.service is not active: start it first"; exit 1; }
    for p in $(gpu_apps); do [ "$(readlink -f "/proc/$p/exe" 2>/dev/null)" = "$(readlink -f "$PEXE")" ] \
        || { echo "GPU process $p ($(readlink -f "/proc/$p/exe" 2>/dev/null)) is not production's engine: not starting"; exit 1; }; done
    # the new engine under the deploy scripts' naming (copied once, sha checked; never overwritten with another build)
    if [ -e "$NEW_EXE" ]; then
        [ "$(sha256sum "$NEW_EXE" | cut -c1-8)" = "$NEW_SHA" ] || { echo "$NEW_EXE exists with another sha256"; exit 1; }
    else
        cp "$NEW_SRC" "$NEW_EXE.tmp" && chmod 755 "$NEW_EXE.tmp" && mv "$NEW_EXE.tmp" "$NEW_EXE" || { echo "cannot copy $NEW_SRC"; exit 1; }
        [ "$(sha256sum "$NEW_EXE" | cut -c1-8)" = "$NEW_SHA" ] || { echo "$NEW_EXE: sha256 changed while copying"; exit 1; }
    fi
fi
mkdir -p "$OUT"
log "window prep $TAG ($DETACHED; production's limits nofile/memlock: $PROD_LIMITS): arms $ARMS; production $(basename "$PRODSRC") sha256 $PRODCFG_SHA, exe $(basename "$PEXE") sha256 $PROD_SHA, server $PROD_SRV @$PROD_SRV_COMMIT; new $NEW_SRC sha256 $SRC_SHA ($(git -C "$R/Strata-212q50-p1pace" rev-parse --short HEAD 2>/dev/null)$(git -C "$R/Strata-212q50-p1pace" status --porcelain -- src include 2>/dev/null | grep -q . && echo ' UNCOMMITTED source changes')) -> $NEW_EXE; new server $NEW_SRV @$NEW_SRV_COMMIT; production's server env: $SRVENV"

# per-arm config (production.json with exe, env, and the test engine's own log changed; port 8091) + server.env sidecar
mkarm() {   # $1 arm, $2 exe, $3 server dir, $4 server env extra, then engine env changes (K=V sets, -K drops)
    local a=$1 exe=$2 sdir=$3 sx=$4; shift 4; mkdir -p "$OUT/$a"
    python3 - "$PRODSRC" "$OUT/$a/config.json" "$exe" "$TIER/$a" "$OUT/$a/engine.log" "$TPORT" "$@" <<'PYEOF' || exit 1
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
    { echo "SERVER_DIR=$sdir"; for kv in $SRVENV $sx; do echo "$kv"; done; } > "$OUT/$a/server.env"; }
RUN_ARMS=
for a in $ARMS; do
    case $a in
        PROD|PROD2) mkarm "$a" "$PEXE" "$PROD_SRV" "" ;;
        NEW)  mkarm NEW  "$NEW_EXE" "$NEW_SRV"  "STRATA_YIELD_BY_EST=1" -STRATA_OVERLAP_DECODE_FLOOR -STRATA_OVERLAP_DECODE_FLOOR_CAP_MS ;;
        F25)  mkarm F25  "$NEW_EXE" "$NEW_SRV"  "STRATA_YIELD_BY_EST=1" STRATA_OVERLAP_DECODE_FLOOR=0.25 -STRATA_OVERLAP_DECODE_FLOOR_CAP_MS ;;
        F35)  mkarm F35  "$NEW_EXE" "$NEW_SRV"  "STRATA_YIELD_BY_EST=1" STRATA_OVERLAP_DECODE_FLOOR=0.35 -STRATA_OVERLAP_DECODE_FLOOR_CAP_MS ;;
        F50)  mkarm F50  "$NEW_EXE" "$NEW_SRV"  "STRATA_YIELD_BY_EST=1" STRATA_OVERLAP_DECODE_FLOOR=0.5 -STRATA_OVERLAP_DECODE_FLOOR_CAP_MS ;;
        RR32) mkarm RR32 "$NEW_EXE" "$NEW_SRV"  "STRATA_YIELD_BY_EST=1 STRATA_READ_RR_Q=32768" -STRATA_OVERLAP_DECODE_FLOOR -STRATA_OVERLAP_DECODE_FLOOR_CAP_MS ;;
        *) echo "unknown arm $a (PROD NEW F25 F35 F50 RR32 PROD2)"; exit 1 ;;
    esac
    RUN_ARMS="$RUN_ARMS $a"
done
RUN_ARMS=${RUN_ARMS# }
case " $RUN_ARMS " in *" PROD "*) ;; *) log "note: no PROD arm - the identity checks have no base" ;; esac
for a in $RUN_ARMS; do
    log "    [cfg] $a: exe $(basename "$(cfg_exe "$OUT/$a/config.json")"), server $(sed -n 's/^SERVER_DIR=//p' "$OUT/$a/server.env"), server env vs production: $(x=$(grep '^STRATA_' "$OUT/$a/server.env" | grep -vxF -f <(echo "$SRVENV" | tr ' ' '\n' | grep .) | tr '\n' ' '); echo "${x:-none}"), engine env vs production: $(python3 -c "
import json,sys; p=json.load(open(sys.argv[1]))['env']; c=json.load(open(sys.argv[2]))['env']
d=[f'{k}={c[k]}' for k in c if p.get(k)!=c[k]]+[f'-{k}' for k in p if k not in c]; print(' '.join(d) or 'none')" "$PRODSRC" "$OUT/$a/config.json")"
done
NA=$(echo $RUN_ARMS | wc -w); NEED_S=$(( NA * ARM_EST + 300 ))
if [ "$DRY" = 1 ]; then
    echo "launch: $DETACHED"
    echo "dry run: prep checks and configs ok (written to $OUT, removed on exit); production untouched; nothing posted"
    echo "plan: outage expected ~$(( NEED_S / 60 )) min (arms ~$(( NA * ARM_EST / 60 )) min by ARM_EST $(( ARM_EST / 60 )) min each, estimated shape ~13-14; + ~5 min production stop/restart); hard cap $(( WINDOW_S / 60 )) min, arms start until $(( (WINDOW_S - RESERVE) / 60 )) min, watchdog at $(( (WINDOW_S - 240) / 60 )) min, $RUNIT.timer at +$(( (WINDOW_S + 600) / 60 )) min"
    echo "  results: $L/results/perf3-window-<timestamp>/ (window.log, summary.md, sweep.jsonl, <arm>/{config.json,server.env,server.out,engine.log,s1..s3,ident,warm,englog}.json)"
    echo "  1 checks: production loaded, every GPU process its engine; $RUNIT.timer + $GUNIT.service armed (disarmed again on any exit before the stop); strata.service stopped; GPUs free"
    post "**GPU-Messfenster perf3 läuft seit HH:MM:** Produktion pausiert ~$(( NEED_S / 60 )) min (max. $(( WINDOW_S / 60 ))), Arme $RUN_ARMS ... (sent only after the stop)"
    for a in $RUN_ARMS; do
        echo "  step arm_$a (expected ~$(( ARM_EST / 60 )) min, cap $(( ARM_CAP / 60 )) min; skipped when it no longer fits):"
        echo "    server $(sed -n 's/^SERVER_DIR=//p' "$OUT/$a/server.env")/serve/server.py on 127.0.0.1:$TPORT in strata-bench.scope (MemoryMax $MEMMAX), env +$(grep -c '^STRATA_' "$OUT/$a/server.env") STRATA_* keys, tier $TIER/$a (fresh)"
        echo "    limits nofile 65536 (memlock checked vs production's $PROD_LIMITS), env -i + unit-like env, GGUF page cache reclaimed after load"
        "$PY" -I "$PB" plan --run-id "$TAG" --url "http://127.0.0.1:$TPORT" | grep -v '\[warm\]' | sed 's/^/  /'
        [ "$a" = PROD ] && echo "      [ident2] ident again after s3 (the base's self-consistency)"
        echo "      + bench_concurrency.py --label $TAG-$a-conc --levels 1,8,12 --rounds 2 --max-tok 512 --max-tok-min 128 --prompt-tok 100 --temperature 0"
    done
    echo "  then: production restarted (EXIT trap / $GUNIT.service / $RUNIT.timer), health checked (8090/health status ok + loaded, production.json sha, its engine), compare_replies.py per arm vs PROD, perf3_bench summary -> summary.md, hub post"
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
post "**GPU-Messfenster perf3 läuft seit $(date +%H:%M):** Produktion (Port 8090) pausiert ~$(( NEED_S / 60 )) min, spätestens nach $(( WINDOW_S / 60 )) min automatisch zurück mit demselben Stand. Arme: $RUN_ARMS (Decode-Floor / Give-way by estimate / Read-Round-Robin, Testserver nur auf 127.0.0.1:8091). Bitte die Aufrufe in dieser Zeit nicht in Statistiken zählen."
# hard limit: ends the window at WINDOW_S - 4 min (production then back by ~WINDOW_S); only this script's PID
( sleep $(( WINDOW_S - 240 )); tr '\0' ' ' < /proc/$$/cmdline 2>/dev/null | grep -q window-perf3 && kill -TERM $$ ) 2>/dev/null & WD=$!
for _ in $(seq 60); do ss -Hltn 'sport = :8090' | grep -q . || break; sleep 2; done
free_gpus || on_sig "GPUs not free"

for a in $RUN_ARMS; do step "arm_$a" "$ARM_EST" "$ARM_CAP" arm_run "$a"; done
exit 0                                           # -> EXIT trap: production back, health, summary, hub post

#!/usr/bin/env bash
# Production switch of Galactica (:8090, strata.service) to NemoChonk-Nano-95B-A7B Ultra as ONE server with two replicas
# (GPU 0+1 | GPU 2+3, linux/nemochonk/configs/nemochonk-replicas.json) on the Strata-236 server tree. Pattern: linux/deploy-qwen4q8.sh.
# Only after a clean test window (window-nemochonk.sh up replicas on :8091: smoke, vision, bench, conversation test).
#   deploy-nemochonk.sh             switch
#   deploy-nemochonk.sh --dry-run   print the drop-in and the symlink change, touch nothing
#   deploy-nemochonk.sh --rollback  drop-in out, production.json back to the link it had before the switch, restart, wait for /health
# Not done here (AUF DER BOX PRUEFEN): G3's external_backends.json (backend "Qwen3.8-Flash-Next" -> :8090; does G3 need the new model
# name?), the gated variant with smoke/speed gates and auto-rollback (template: linux/perf3/deploy-c104.sh).
set -euo pipefail
R=/media/raid0/StrataQ38FN
C=$R/linux/configs
D=$HOME/.config/systemd/user/strata.service.d
NEW=$R/linux/nemochonk/configs/nemochonk-replicas.json
SAVE=$R/linux/nemochonk/.production-link-before-nemochonk
# zz-: drop-ins apply in name order and the last ExecStart= wins; deploy-qwen4q8.sh leaves qwen4.conf (its own ExecStart=/WorkingDirectory=
# on Strata-228-prod) in this folder, and a plain "nemochonk.conf" sorts BEFORE it, so production would silently start the Qwen4 server.
DROP=$D/zz-nemochonk.conf
others_with_exec() { grep -lE '^(ExecStart|WorkingDirectory)=' "$D"/*.conf 2> /dev/null | grep -v "/zz-nemochonk.conf$" || true; }
wait_up() { for _ in $(seq 1 360); do curl -sf -m 5 http://127.0.0.1:8090/health > /dev/null && { curl -s http://127.0.0.1:8090/health; echo; return 0; }; sleep 5; done; echo "NOT UP" >&2; return 1; }
dropin() { cat <<CONF
[Service]
# NemoChonk-Nano-95B-A7B Ultra, 2 replicas (deploy-nemochonk.sh; rollback: deploy-nemochonk.sh --rollback)
WorkingDirectory=$R/Strata-236/terminal
EnvironmentFile=$R/linux/nemochonk/configs/nemochonk-replicas.env
ExecStart=
ExecStart=$R/Strata-236/.venv/bin/python $R/Strata-236/terminal/serve/server.py --engine strata --config $C/production.json --port 8090 --host 0.0.0.0
MemoryMax=200G
TimeoutStartSec=1800
TimeoutStopSec=120
CONF
}
case "${1:-}" in
--rollback)
    [ -f "$SAVE" ] || { echo "no $SAVE: set the link by hand (ln -sfn <config> $C/production.json)" >&2; exit 2; }
    rm -f "$DROP" "$D/nemochonk.conf"; ln -sfn "$(cat "$SAVE")" "$C/production.json"
    systemctl --user daemon-reload; systemctl --user restart strata.service; wait_up; rm -f "$SAVE"; exit 0 ;;
--dry-run)
    echo "production.json now -> $(readlink "$C/production.json")  (would be saved to $SAVE)"
    echo "production.json would -> $NEW"
    echo "--- $DROP"; dropin
    echo "--- other drop-ins that stay active (check they are harmless on the 0.2.36 server):"; ls "$D"
    o=$(others_with_exec); [ -z "$o" ] || echo "    (these set ExecStart=/WorkingDirectory= too; $DROP sorts after them and wins): $o"
    exit 0 ;;
"") ;;
*) sed -n 2,10p "$0"; exit 2 ;;
esac
[ -f "$NEW" ] || { echo "missing $NEW" >&2; exit 2; }
[ -x "$R/Strata/engine/strata-nemochonk-ncx" ] || { echo "engine missing: build-nemochonk-sm86.sh" >&2; exit 2; }
systemctl --user stop 'strata-nemochonk@*' 2> /dev/null || true
[ -f "$SAVE" ] || readlink "$C/production.json" > "$SAVE"
mkdir -p "$D"; rm -f "$D/nemochonk.conf"; dropin > "$DROP"
o=$(others_with_exec); [ -z "$o" ] || echo "note: $o also set ExecStart=/WorkingDirectory=; $DROP sorts last and wins (rollback removes only $DROP)"
ln -sfn "$NEW" "$C/production.json"
systemctl --user daemon-reload; systemctl --user restart strata.service; wait_up

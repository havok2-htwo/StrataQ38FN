#!/usr/bin/env bash
# Production switch: Qwen4-35B-A3B UD-Q8_K_XL on the merged engine (v0.2.28 + our series, merge-228-l6b fc599c2de).
# Owner 2026-12-06 ~13:30 "start mal live die 4.0er q8".
#   deploy-qwen4q8.sh            switch production (:8090) to Qwen4 Q8
#   deploy-qwen4q8.sh --rollback back to Flash-Next l6 (T16-212q-v31-prod262r-vision-cpu-l6.json, Strata-143-prod server)
set -euo pipefail
C=/media/raid0/StrataQ38FN/linux/configs
D=$HOME/.config/systemd/user/strata.service.d
OLD=T16-212q-v31-prod262r-vision-cpu-l6.json; NEW=Q4-35B-Q8-prod.json
wait_up() { for _ in $(seq 1 120); do curl -sf -m 5 http://127.0.0.1:8090/health > /dev/null && { curl -s http://127.0.0.1:8090/health; echo; return 0; }; sleep 5; done; echo "NOT UP" >&2; return 1; }
if [ "${1:-}" = --rollback ]; then
    rm -f "$D/qwen4.conf"; ln -sfn "$OLD" "$C/production.json"
    systemctl --user daemon-reload; systemctl --user restart strata.service; wait_up; exit 0
fi
cat > "$D/qwen4.conf" <<'CONF'
[Service]
# Qwen4-35B Q8 on the merged v0.2.28 server tree (deploy-qwen4q8.sh; rollback: deploy-qwen4q8.sh --rollback)
WorkingDirectory=/media/raid0/StrataQ38FN/Strata-228-prod/terminal
ExecStart=
ExecStart=/media/raid0/StrataQ38FN/Strata/.venv/bin/python /media/raid0/StrataQ38FN/Strata-228-prod/terminal/serve/server.py --engine strata --config /media/raid0/StrataQ38FN/linux/configs/production.json --port 8090 --host 0.0.0.0
Environment=STRATA_ARENA_CAP=0
CONF
ln -sfn "$NEW" "$C/production.json"
systemctl --user daemon-reload; systemctl --user restart strata.service; wait_up

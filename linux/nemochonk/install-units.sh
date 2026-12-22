#!/usr/bin/env bash
# Installs the NemoChonk user units (template strata-nemochonk@.service + per-instance drop-ins) and creates the SSD-tier folders.
# Enables nothing and starts nothing (production keeps the cards; window-nemochonk.sh / deploy-nemochonk.sh decide).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
U=~/.config/systemd/user
mkdir -p "$U"
cp "$HERE/systemd/strata-nemochonk@.service" "$U/"
for d in "$HERE"/systemd/strata-nemochonk@*.service.d; do
    mkdir -p "$U/$(basename "$d")"
    cp "$d"/*.conf "$U/$(basename "$d")/"
done
systemctl --user daemon-reload
# one SSD tier folder per instance (the replicas config uses the same two)
mkdir -p /media/raid0/strata-kvspill-nemochonk-a /media/raid0/strata-kvspill-nemochonk-b /media/raid0/strata-kvspill-nemochonk-pipe4 /media/raid0/strata-kvspill-nemochonk-pipe4t
for i in a b replicas lsplit pipe4 pipe4t gguf-a; do
    [ -f "$HERE/configs/nemochonk-$i.json" ] || echo "WARN: configs/nemochonk-$i.json missing"
    python3 -c "import json,sys; c=json.load(open(sys.argv[1])); import os; e=c['exe']; print(f'  {sys.argv[2]}: exe', e, 'ok' if os.access(e, os.X_OK) else 'MISSING (build-nemochonk-sm86.sh)')" "$HERE/configs/nemochonk-$i.json" "$i"
done
systemctl --user list-unit-files 'strata-nemochonk@*' --no-pager || true
echo "installed; start with linux/nemochonk/window-nemochonk.sh up a b"

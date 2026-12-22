# NemoChonk-Nano-95B-A7B (Mistral 5 Nano) auf Galactica (4x RTX 3090)

Erster Entwurf vom 2026-12-21, geschrieben auf der Windows-Box. **Auf Galactica ist davon noch nichts gelaufen.**
Was ich hier nicht prüfen konnte, ist mit **AUF DER BOX PRUEFEN** markiert. Quellen stehen als `Datei:Zeile` dabei.
`S236/` steht für den Tree `Strata-236` (v0.2.36.1 plus unsere Patches), `om:` für `origin/main` dieses Repos.

## Ziel

- Mistral 5 Nano (`NemoChonk-Nano-95B-A7B`) läuft auf Galactica als **2 echte parallele Kanäle**: 2 Instanzen mit je 2 Karten.
- Pflicht in jeder Instanz: Vision, MTP (DMTP-5), Conversation-Parking im RAM (256 GB Box) und SSD-Tier.
- Gleiche Engine und Patch-Serie wie auf der 5090 (`windows/build-nemochonk-sm120.bat`, `Strata/strata-nemochonk-ultra.json`).
- Danach Prefill optimieren, Ziel 5.000-7.000 tok/s wie Qwen3.8 hier. Der Plan dazu steht in [OPTIMIZATION-PLAN.md](OPTIMIZATION-PLAN.md).

**Wichtig:** Production (Qwen3.8 Flash-Next, `strata.service` auf :8090) belegt **alle vier Karten**
(`"gpu": [0,1,2,3]`, `layer_split 12,25,37`; G3: `occupies_gpus [0,1,2,3]`, om:linux/cutover.sh:27).
NemoChonk kann also **nicht neben** Production laufen. Es gibt zwei Wege:
- ein **Testfenster**: `window-nemochonk.sh up` stoppt Production, `down` startet sie wieder.
- ein **Modellwechsel** der Box: `deploy-nemochonk.sh` mit `--rollback`, nach dem Muster von om:linux/deploy-qwen4q8.sh.

Die Units haben deshalb `Conflicts=strata.service`.

## Dateien

| Datei | Zweck |
|---|---|
| `topo-check.sh` | Liest Topologie, PCIe, P2P, Power-Limits, CPU-Kerne, RAM und Platten ein und schreibt alles nach `linux/results/nemochonk-topo-<ts>.txt`. **Als Erstes laufen lassen.** |
| `setup-236.sh` | Worktree `Strata-236` auf `v0.2.36.1`, `git am` der Patch-Serie, eigenes venv |
| `build-nemochonk-sm86.sh` | Standalone-Build `engine/src/nemochonk` für sm_86 (Release, Ninja), im Stil von build-228.sh |
| `download-nemochonk.sh` | Lädt die Packs (Ultra, DMTP5, Vision, optional Compact) und `tokenizer/` mit Größe und sha256; optional das GGUF-Set |
| `configs/nemochonk-a.json` + `.env` | Instanz A: GPU 0+1, Port 8093, ncx Ultra im Peer-Pool |
| `configs/nemochonk-b.json` + `.env` | Instanz B: GPU 2+3, Port 8094, ncx Ultra im Peer-Pool |
| `configs/nemochonk-replicas.json` + `.env` | Eine Server-Instanz mit 2 Replicas (0,1 \| 2,3) auf einem Port: Kandidat für Production auf :8090, Test auf :8091 |
| `configs/nemochonk-gguf-a.json` + `.env` | Alternative: nc_main (PR #10138), GGUF UD-Q4_K_XL, Peer-Direct, GPU 0+1, Port 8095 |
| `systemd/strata-nemochonk@.service` | Template-Unit: Instanz `%i` liest `configs/nemochonk-%i.json` und `.env` |
| `systemd/strata-nemochonk@{a,b}.service.d/cpus.conf` | Getrennte CPU-Kerne pro Instanz |
| `systemd/strata-nemochonk@replicas.service.d/mem.conf` | Höheres MemoryMax für die Replica-Instanz |
| `install-units.sh` | Kopiert die Units nach `~/.config/systemd/user` und legt die Tier-Ordner an |
| `window-nemochonk.sh` | `up [a b\|replicas\|gguf-a]` / `down` / `status`: Testfenster mit Restore-Timer für Production |
| `deploy-nemochonk.sh` | Production-Wechsel (:8090) auf die Replica-Config, mit `--dry-run` und `--rollback` |
| `prefill_probe.py` | Prefill-Sonde über HTTP: 4K/32K/100K, einzeln oder auf mehreren URLs gleichzeitig |

## Hardware-Layout

| | Instanz A | Instanz B |
|---|---|---|
| Karten (nvidia-smi-Index) | 0 (Primär) + 1 (Peer) | 2 (Primär) + 3 (Peer) |
| PCIe (om:linux/results/levers/handoff/notes.txt:3-4) | beide Gen3 x16 | beide Gen4 x8 (PHB) |
| Sicht der Engine | `CUDA_VISIBLE_DEVICES=0,1` → `--peer-device 1` | `CUDA_VISIBLE_DEVICES=2,3` → `--peer-device 1` |
| Port (Testbetrieb) | 8093 | 8094 |
| SSD-Tier | `/media/raid0/strata-kvspill-nemochonk-a` | `/media/raid0/strata-kvspill-nemochonk-b` |
| CPU-Kerne (Drop-in) | 0-31, 64-95 | 32-63, 96-127 |

- **P2P:** Galactica hat keins. `nvidia-smi topo -p2p r` zeigt für jedes Paar CNS, `cudaDeviceCanAccessPeer` liefert 0 (notes.txt:3).
  Beide Engines laufen deshalb host-staged. ncx wählt das selbst, `S236/engine/src/nemochonk/ncx/ncx_peer.cu:313-323`.
  NVLink gibt es laut TESTLOG #66 keins. **AUF DER BOX PRUEFEN** mit `topo-check.sh`: falls doch eine Bridge steckt, die Paare danach wählen.
- **Ports:**
  - schon belegt: 8090 Production, 8091 Testfenster, 8000 G3, 8080 Open WebUI, 8082 Dashboard.
  - von älteren Bench-Skripten benutzt, darum gemieden: 8092 (series_q.sh), 8095 (community_bench_144.sh, window-a.sh) und 8096 (bench_vllm_w4a16.sh, window-agentic-cmp.sh). Das GGUF-Testconfig nimmt 8095 trotzdem, weil es nie parallel zu diesen Bench-Skripten läuft.
  - 8093 und 8094 benutzt kein Skript.
- **Primärkarte im Paar:** ncx legt den ganzen Trunk (Attention, GDP, Dense, Shared Expert, LM-Head, KV) auf die Primärkarte, der Peer hält nur Experts.
  `--peer-auto` misst nichts, es nimmt einfach das nächste sichtbare Gerät (ncx_main.cu:4680-4684).
  Darum **AUF DER BOX PRUEFEN**: Paar A einmal mit `"gpu": [1,0]` gegenmessen. ordered_gpus behält die Reihenfolge, sobald `--peer-device` in den Args steht (server.py:4471).

### RAM-Budget (251,5 GiB laut om:linux/systemd/strata.service:14, nicht 128 GB wie im alten README)

Annahme: NemoChonk **ersetzt** Production (die GPUs sind sonst belegt). G3, Open WebUI, Dashboard und Desktop laufen weiter.

| Posten pro Instanz | GiB | Herkunft |
|---|---:|---|
| Conversation-Cache (RAM-Parking) | 64 | `--conversation-cache-mib 65536` |
| Gepinnte Experts (Ultra im Peer-Pool) | ≤ 12 | `user_args --ram-gib 12`. Geschätzt werden ~5-6 GiB gebraucht: 42,2 GiB Experts minus ~37 GiB VRAM im Paar. **AUF DER BOX PRUEFEN** (Engine-Log, Zeile zum pinned tier) |
| Vision auf der CPU | ~2-3 | `nemochonk_vision_device: cpu` |
| Server, Engine, Staging-Puffer | ~6 | Schätzung |
| **Summe anonym** | **~84** | MemoryMax der Unit: 96G |

- Page-Cache der Packs: Ultra 47,2 GiB plus DMTP5 und Vision. Beide Instanzen mappen dieselbe Datei (`MAP_SHARED`, ncx_pack.cpp:281-286).
  Der Cache zählt beim cgroup, der die Seiten zuerst anfasst, ist aber verdrängbar.
- Zusammen: 2 × 96 = 192 GiB Obergrenze. Für den Rest bleiben ~60 GiB; dazu kommt die Untergrenze `--conversation-cache-min-free-mib 16384`, die sich am host-weiten MemAvailable orientiert.
- **Achtung, Linux-Lücke:** Das RAM-Gate von ncx liest `/sys/fs/cgroup/memory.max` des **Root**-cgroups (ncx_main.cu:133-163), nicht das MemoryMax der Unit.
  Ein Park, der über MemoryMax wächst, wird darum **OOM-gekillt statt evicted**. Deshalb liegt der Cache-Budget (64) mit Abstand unter MemoryMax (96).
  Der richtige Fix wäre, den eigenen cgroup über `/proc/self/cgroup` aufzulösen (siehe OPTIMIZATION-PLAN.md, Abschnitt Nebenbaustellen).
- `MALLOC_MMAP_THRESHOLD_` und `MALLOC_TRIM_THRESHOLD_` stehen auf 1 MiB wie in Production. Sonst bleiben freigegebene Parks in den glibc-Arenen hängen; ein Park ist ~27 MiB pro Checkpoint plus 10 KiB pro Token (ncx_serve.inc:98).

### SSD-Tier

- Ein Ordner pro Instanz, angelegt von `install-units.sh`.
- Konfiguriert über `env` in der Config (`NCX_CONV_TIER_*`, ncx_main.cu:4796-4815): Deckel 250 GiB (`NCX_CONV_TIER_CAP_GB` zählt in GiB) und 500 GB Schreiben pro Tag je Instanz, zusammen also so viel wie Production (500 GB, 1.000 GB/Tag). Mindestens 64 GB bleiben frei (`NCX_CONV_TIER_MIN_FREE_GB`, dezimale GB).
- Die Tier-Identität hängt an Engine-Binary, Packs, KV-Typ und Vision-Gerät, aber **nicht** an argv (ncx_main.cu:4816-4830). Ein neues Binary verwirft deshalb die alten Dateien.
- Der Linux-Pfad in `ncx_convtier.cpp` benutzt `fsync` und `rename` (Zeilen 170, 245-247). Er ist aber nur kompiliert, nie gelaufen. **AUF DER BOX PRUEFEN** mit `ncx_convtier_test`:
  Das Build-Skript baut ihn und lässt ihn in `/media/raid0/strata-kvspill-convtier-test` laufen (dasselbe Dateisystem wie der Tier, nicht `/tmp`; `CONVTIER_TEST_DIR=` ändert das).
- **AUF DER BOX PRUEFEN:** Wie viel Platz auf `/media/raid0` frei ist; `topo-check.sh` liest `df`.

## Engine-Wahl

| | **ncx + `.strata` Ultra im Peer-Pool (Standard)** | ncx + Compact, volles EP-2 | nc_main (`strata-nemochonk-pr`) + GGUF UD-Q4_K_XL, Peer-Direct |
|---|---|---|---|
| Qualität | volle MXFP4-Experts, dasselbe Pack wie auf der 5090 | ein Teil der Experts in 3 und 2 Bit | MXFP4-Experts, K-Quant-Trunk |
| Passt in 2 × 24 GB | nein: ~5-6 GiB in gepinntem RAM | ja, komplett im VRAM | ~90 % der Experts im VRAM, der Rest auf der CPU (AVX2) |
| Unsere Patches (RAM-Parking, Boundary-Checkpoints, SSD-Tier) | ja | ja | **nein**: nur ein Prefix-Ring mit 4 Einträgen im VRAM |
| MTP | DMTP-5, **nur greedy** (ncx_serve.inc:1049) | wie links | exaktes spekulatives Sampling auch bei Temperatur > 0 (`--mtp-sample 1`) |
| Vision | Vision-Pack, auf der CPU | wie links | `--mmproj`, über `--serve` (nc_main.cpp:216-221) |
| Gemessen auf 2x3090 | **nichts**: im Peer-Pool laufen keine Mailbox-Graphen, jede Schicht ist event-synchronisiert | nichts (1 Karte: Decode ~90, Prefill 4K ~1,35K) | Upstream bei 280 W: 105 tok/s Base, 149 MTP d=2, pp4K ~1,9K (docs/benchmarks/2026-12-17-...:288-301) |

**Standard ist ncx Ultra im Peer-Pool.** Gründe:
- Es ist dasselbe Pack und dieselbe Qualität wie auf der 5090.
- Nur ncx hat RAM-Parking, Boundary-Checkpoints und SSD-Tier, und das sind Pflichtziele.

Compact und GGUF bleiben Optionen, die die erste Messung entscheidet (Schritt 8):
- Ist Ultra im Peer-Pool deutlich langsamer als Compact im vollen EP-2, ist Compact der Kompromiss: Mailbox und Graphen an, alles im VRAM.
- nc_main ist die Referenz für gesampelte Requests (temp 1.0). Dort bricht ncx-MTP ein; auf der 5090 waren es 189 tok/s greedy gegen 106 tok/s bei temp 1 (windows/results/model-benchmarks-20261221.md:128-129).

Zwei Stolperfallen bei ncx:
- **Ohne `--peer-pool`** fällt ncx mit Ultra **stillschweigend** auf eine Karte plus RAM zurück (ncx_peer_engine.inc:8-31).
  Die Configs setzen deshalb `NCX_PEER_STRICT=1`: Die Engine beendet sich dann mit Code 6, statt still langsam zu laufen.
- `STRATA_NEMOCHONK_FORCE_GREEDY=1` (Server-Schalter, server.py:1675) erzwingt greedy für alle Requests, damit DMTP-5 immer draftet.
  Die Sampling-Wünsche der Clients gehen dabei verloren. Standard ist 0 wie auf der 5090.

## Setup Schritt für Schritt

Alle Pfade gehen von `/media/raid0/StrataQ38FN` aus. Für GPU-Schritte muss Production gestoppt sein (`window-nemochonk.sh up`); für CPU-Schritte nicht.

```bash
cd /media/raid0/StrataQ38FN && git pull
chmod +x linux/nemochonk/*.sh            # falls git die Rechte aus Windows nicht mitbringt

# 0. Topologie einlesen (läuft neben Production, nur lesend)
linux/nemochonk/topo-check.sh

# 1. Tree + Patches + venv
#    Voraussetzung: windows/patches/nemochonk/*.patch existiert. Die Serie entsteht gerade auf Windows
#    (git format-patch v0.2.36.1..nemochonk-strataq38). Fehlt sie, bricht das Skript ab.
linux/nemochonk/setup-236.sh

# 2. Engines bauen (CPU-Job neben Production: MemoryMax 24G, nice, CPUs 0-63)
linux/nemochonk/build-nemochonk-sm86.sh
#    installiert Strata/engine/strata-nemochonk-{ncx,pr}-<sha8> und die Symlinks strata-nemochonk-{ncx,pr}

# 3. Packs laden (~50 GB Ultra + 2,8 GB Shards + Tokenizer, mit sha256-Prüfung)
linux/nemochonk/download-nemochonk.sh                 # Ultra + DMTP5 + Vision + tokenizer/
linux/nemochonk/download-nemochonk.sh --compact       # optional: Compact
linux/nemochonk/download-nemochonk.sh --gguf          # optional: nc_main-Set (UD-Q4_K_XL + mtp-Q8_0 + mmproj)

# 4. Units installieren (legt auch die Tier-Ordner an)
linux/nemochonk/install-units.sh

# 5. Fenster: Production stoppen, A starten, wenn A gesund ist B, Restore-Timer 07:30
linux/nemochonk/window-nemochonk.sh up a b
linux/nemochonk/window-nemochonk.sh status

# 6. Smoke-Test (pro Port)
curl -s http://127.0.0.1:8093/health; echo
curl -s http://127.0.0.1:8093/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model":"nemochonk-ultra","messages":[{"role":"user","content":"Sag hallo auf Deutsch."}],"max_tokens":32,"temperature":0}'
#    Vision: Strata-236/.venv/bin/python linux/vision_check.py --base http://127.0.0.1:8093/v1 --model nemochonk-ultra --out linux/results/nemochonk-vision-a.json
#      (om:linux/vision_check.py; --base mit /v1, Default wäre :8090 = Production)
#    Engine-Log (Strata/strata-nemochonk-a.log) muss zeigen:
#      [ncx] peer ...                (kein "running the experts on GPU0 alone")
#      dmtp5 / drafting an, vision cpu, images=1
#      [ncx] conversation tier: on   (sonst steht der Grund dahinter)

# 7. Bench (greedy, MTP aktiv), einzeln und beide gleichzeitig
Strata-236/.venv/bin/python bench_strata.py NCX-ultra-A --url http://127.0.0.1:8093
Strata-236/.venv/bin/python bench_strata.py NCX-ultra-B --url http://127.0.0.1:8094
#    bench_strata.py hängt an bench_results.jsonl (getrackt) an; den Diff nach dem Fenster committen oder verwerfen
Strata-236/.venv/bin/python linux/nemochonk/prefill_probe.py --url http://127.0.0.1:8093 --sizes 4096,32768,100000 --label A-ultra-pool
Strata-236/.venv/bin/python linux/nemochonk/prefill_probe.py --url http://127.0.0.1:8093 --url http://127.0.0.1:8094 \
  --parallel --sizes 32768 --label AB-parallel

# 8. Kandidaten pro Paar vergleichen (jeweils nur A umbauen, B bleibt Referenz)
#    A: Ultra Peer-Pool (Standard) | Compact EP-2: --model ...Compact.strata, ohne --peer-pool | GGUF: window up gguf-a
#    Bei Nacht (280 W) messen, so wie es auch die Upstream-Zahlen tun.

# 9. Zurück zu Production
linux/nemochonk/window-nemochonk.sh down
```

### Konversations-Tests (RAM-Parking, Siblings, Regenerate, Bild, Restart)

`windows/nemochonk_conv_test.py` ist für Windows geschrieben: Der Pfad zum API-Key ist fest auf `X:/...` gesetzt, und die Messung des freien RAMs läuft über `ctypes.windll`.
Für Linux müssen in einer Kopie `ctypes.windll` durch `/proc/meminfo` (MemAvailable) und der Key-Pfad durch eine Option ersetzt werden; danach mit `--url http://127.0.0.1:8093 --config linux/nemochonk/configs/nemochonk-a.json` aufrufen.
Das ist noch **nicht gemacht** (TODO auf der Box).

### Replicas statt zwei Ports (für Production)

`configs/nemochonk-replicas.json` startet in **einem** Server zwei Engines (`"replicas": [{"gpus":[0,1]},{"gpus":[2,3]}]`, serve/replicas.py:1-35).
Vorteile gegenüber zwei Ports:
- ein Port, ein G3-Backend, ein Modellname;
- Routing nach Prefix: Folge-Turns gehen zur Replica, die die Konversation hält;
- **ein gemeinsamer** `STRATA_DELTA`-Store. Bei zwei Prozessen bekommt ein Delta-Request am falschen Port 409 und der Client schickt alles neu.

Noch nie mit einer NemoChonk-Engine gelaufen. **AUF DER BOX PRUEFEN** als Test auf :8091: `window-nemochonk.sh up replicas`.

Bekannte Punkte:
- `STRATA_REPLICA_START=serial` (in der `.env`) startet die Replicas nacheinander. Sonst lesen beide gleichzeitig dieselbe freie RAM-Menge für `--ram-gib` (server.py:9878-9884). `--ram-gib` steht zusätzlich fest in `user_args`.
- `--ram-gib` muss in `user_args` stehen. Ein `--ram-gib` in `args` oder in den `args` einer Replica wirft `memory_args` weg (nemochonk_kind.py:332-334).
- `replica_shared_arena` bleibt aus. Das ist ein Feature der Flash-Next-Engine, und ncx ignoriert unbekannte Flags stillschweigend.
- Eigene Tier-Ordner pro Replica über `env` im Replica-Eintrag.

### Production-Wechsel (erst nach einem sauberen Fenster)

```bash
linux/nemochonk/deploy-nemochonk.sh --dry-run    # zeigt Drop-in (strata.service.d/zz-nemochonk.conf) und Symlink
linux/nemochonk/deploy-nemochonk.sh              # strata.service :8090 -> Strata-236-Server + nemochonk-replicas.json
linux/nemochonk/deploy-nemochonk.sh --rollback   # zz-nemochonk.conf weg, production.json zurück auf den alten Link, Restart
```

- G3 kennt Strata als Backend `Qwen3.8-Flash-Next` → `127.0.0.1:8090` (`/home/administrator/G3_VLLM/logs/external_backends.json`, om:linux/cutover.sh:24-29).
  Ob G3 den Modellnamen `nemochonk-ultra` durchreicht oder einen eigenen Eintrag braucht: **AUF DER BOX PRUEFEN**. Das Deploy-Skript fasst die Datei nicht an.
- Der Drop-in heißt bewusst `zz-nemochonk.conf`: systemd liest Drop-ins nach Namen, das letzte `ExecStart=` gewinnt.
  `deploy-qwen4q8.sh` hinterlässt `qwen4.conf` mit eigenem `ExecStart=`/`WorkingDirectory=` (Strata-228-prod); ein `nemochonk.conf` käme davor, und Production startete still weiter den Qwen4-Server.
- Die bestehenden Drop-ins in `strata.service.d/` (`admit-by-new.conf`, `read-yield.conf`, `server-env.conf`, `perf3.conf`, ggf. `qwen4.conf` mit `STRATA_ARENA_CAP=0`) setzen Server-Env für Flash-Next bzw. Qwen4.
  Ob der 0.2.36-Server damit etwas Falsches macht: **AUF DER BOX PRUEFEN** (`systemctl --user cat strata.service`).
- `strata-reclaim.service` wirft nach dem Start GGUF-Seiten aus dem Page-Cache. Für `.strata`-Packs ist das wirkungslos, aber harmlos (AUF DER BOX PRUEFEN).
- Für einen Wechsel mit Gates (Health, Smoke, Speed, Watch, Auto-Rollback, Post an den Hub) ist om:linux/perf3/deploy-c104.sh die Vorlage. Das hier ist bewusst die einfache Form von deploy-qwen4q8.sh.

## Offene Fragen, AUF DER BOX PRUEFEN

1. `topo-check.sh` ausführen und lesen:
   - `nvidia-smi topo -m` und `-p2p r`: CNS erwartet, NVLink-Bridges?
   - PCIe-Generation und Breite unter Last (Gen3 x16 für 0/1, Gen4 x8 für 2/3?)
   - Power-Limits: 380 W am Tag, 280 W in der Nacht durch den G3-Power-Manager
   - `lscpu -e`: Sind CPU N und N+64 SMT-Geschwister? Davon hängen die `cpus.conf` ab.
   - `df /media/raid0`
2. CMake ≥ 3.24 auf der Box? (`S236/engine/src/nemochonk/CMakeLists.txt:4`) Sonst greift das Skript auf `cmake` und `ninja` aus dem venv zurück (`pip install cmake ninja`).
3. Baut ncx mit CUDA 13.0 für sm_86 sauber, inklusive `ncx_convtier_test`?
4. Peer-Pool mit Ultra: Wie viel landet in gepinntem RAM, und wie schnell sind Decode und Prefill? Und welche Karte des Paars soll Primär sein?
5. Zieht serve bei einer 3090 DMTP-5 wirklich? `draft_arch` liefert `ampere` (nemochonk_family.py:353), der Drafting-Hold setzt `--vram-gib` auf der Primärkarte (nemochonk_kind.py:353-363). Das Engine-Log muss Drafting zeigen.
6. Vision auf der CPU parallel in zwei Instanzen: Wie lange dauert ein Bild?
7. Läuft der SSD-Tier auf Linux, also schreiben, wiederherstellen und einen Neustart überleben? (Szenario `restart` des Conv-Tests, nach der Portierung)
8. Läuft der Replicas-Modus mit ncx?
9. Läuft der HF-Download ohne Token? (Das Pack-Repo gilt als öffentlich; sonst `HF_TOKEN` setzen.) Wie heißen die GGUF-Shards genau?

## Rollback

- Testfenster: `window-nemochonk.sh down` stoppt alle `strata-nemochonk@*`, startet `strata.service` und wartet auf `/health` an :8090.
  Spätestens um 07:30 startet der Restore-Timer `strata-nc-restore` Production von selbst. Wegen `Conflicts=` stoppt das die NemoChonk-Units.
- Production-Wechsel: `deploy-nemochonk.sh --rollback`.
- Alles ohne Skript: `systemctl --user stop 'strata-nemochonk@*'; systemctl --user start strata.service`.

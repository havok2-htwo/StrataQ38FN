# NemoChonk Prefill auf sm_86 (RTX 3090): Arbeitsplan

Entwurf vom 2026-12-21. Grundlage ist nur gelesener Code, **auf Galactica ist nichts gemessen**.
Pfade beziehen sich auf `Strata-236/engine/src/nemochonk/` (v0.2.36.1 plus unsere Serie).
Alle Zahlen mit „Schätzung“ sind gerechnet, nicht gemessen; vor der ersten Messung sind sie nichts wert.

## 0. Ausgangslage und eine Korrektur

Ziel: Prefill wie bei Qwen3.8 auf dieser Box, also 5.000-7.000 tok/s.

**Korrektur zur Aufgabe:** Der geplante INT8-Tensor-Core-GEMM für die MXFP4-Experts **existiert schon** in v0.2.36.1, und er ist auf Ampere an.
- `ncx/ncx_arch.hpp:212-235` (Zeile `ArchClass::AMPERE`) setzt:
  - `grouped_i8 = 1`
  - `grouped_prefill = true`
  - `pp_x16 = 0`: X8-Trunk-GEMM `k_pp_gemm_sm86`
  - `expert_i8 = 1`: dp4a-Decode
  - `trunk_dp = true`
  - `default_tmax = 2048`
- `ncx/ncx_expert_grouped_i8.inc` enthält `k_i8_w1`, `k_expert_act_q` und `k_i8_w2` auf `mma.sync m16n8k32 s8`.
  - MXFP4 wird **exakt** nach int8 dekodiert: 2 × E2M1 ∈ {0, ±1, ±2, ±3, ±4, ±6, ±8, ±12}. Die E8M0-Blockskala ist eine Zweierpotenz und geht als float in die Zeilenskala.
  - Ein mma-k-Schritt (32) ist genau eine MXFP4-Skalengruppe.
  - Verlustbehaftet ist nur die Aktivierung: int8 pro (Paar, 128er-Block), Golden „within noise of TF32“.
- Gemessene 3090-Werte aus den Kommentaren (eine Karte, Compact, Pool-Modus): Prefill bei 4K
  - tmax 1024: 1.192 tok/s
  - tmax 2048: 1.348 tok/s
  - tmax 4096: 1.469 tok/s, „PCIe bound after that“
  - vorher TF32: 745 tok/s

Die Frage ist also nicht mehr, *ob* es INT8-MMA gibt, sondern **wo die Zeit hingeht**. Dazu eine Überschlagsrechnung (Schätzung):

| | aktive Parameter pro Token | GFLOP pro Token |
|---|---:|---:|
| Routed Experts: 10 × 28 Schichten × (768·4096 + 4096·768) | ~1,76 B | ~3,5 |
| Trunk: Attention/DSA, GDP, Dense, Shared Expert (ohne Embedding) | ~4,1 B | ~8,3 |

- Der Trunk ist also **~70 % des Prefill-Rechenaufwands**, und in ncx EP-2 läuft er **komplett auf GPU0** (ncx_peer.hpp:3-8).
  EP-2 nimmt der Primärkarte nur den Expert-Anteil ab. Deshalb ist der Gewinn von 1 auf 2 Karten beim Prefill klein.
  Upstream nc_main mit Peer-Direct: 1 Karte ~760, 2 Karten ~1.950 tok/s pp4K. Das liegt aber vor allem daran, dass mit 2 Karten mehr Experts im VRAM sitzen.
- 3090 gegen 5090: dichte INT8-TOPS ~284 gegen ~838, also ~⅓. Die 5090 schafft im Pool-Modus 4,8K / 6,1K tok/s bei 4K / 32K (ncx_arch.hpp:169).
  Daraus folgt pro 3090 eine Decke von grob **1,6-2,0K tok/s** bei gleicher Effizienz.
- **Folgerung:** 5-7K tok/s für *einen* Request gehen auf 3090s nur, wenn der **Trunk über mehrere Karten verteilt** wird (Abschnitt 3, Layer-Pipeline über 4 Karten).
  Im Standardbetrieb mit 2 × 2 ist pro Instanz ~2-2,5K realistisch, **zusammen über beide Kanäle ~4-5K** (Schätzung).

## 1. Zuerst messen (ein Nachtfenster, 280 W)

Gleiche Bedingungen wie bei den Qwen3.8-Prefill-Fenstern: om:linux/window-228.sh-Stil, nachts bei 280 W, Testserver auf :8091 (oder 8093/8094), greedy, Thinking aus, `power.limit` pro Arm loggen.

1. **HTTP-Prefill**
   - `prefill_probe.py --url ... --sizes 4096,32768,100000 --runs 2` pro Kandidat:
     - Ultra Peer-Pool
     - Compact EP-2
     - nc_main Peer-Direct
     - nc_main `--gpus 4`
   - Dazu `--parallel` auf A und B, um zu sehen, ob die beiden Paare sich gegenseitig ausbremsen (Host-RAM-Bandbreite, CPU, PCIe-Root).
   - Für die Gegenüberstellung zu Qwen3.8 zusätzlich das upstream `strata_bench.py` mit 32K long (wie window-228.sh).
2. **Phasen-Aufteilung in der Engine**
   - `NCX_PROF=1` schreibt im Serve-Log und bei `ncx bench` `[prof] prefill N tokens (per token)` mit den Phasen (ncx_main.cu:666, 5261).
   - Direkter Engine-Bench ohne Server, Production muss dafür aus sein:
     ```bash
     NCX_PROF=1 CUDA_VISIBLE_DEVICES=0,1 Strata/engine/strata-nemochonk-ncx bench \
       --model <packs>/NemoChonk-Nano-95B-A7B-Ultra.strata --peer-device 1 --peer-pool --ctx 65536 \
       --prompts prompts.json --ids 4096,32768 --gen 64
     ```
   - `--ctx` muss über der größten Größe in `--ids` liegen: Ohne `--ctx` hat die Engine 8192 (ncx_main.cu:4626), und `bench` prüft die Größe nicht gegen den KV.
     Für 100K: `--ctx 131072`. Der Kommentar im Code nennt `--prefill`; geparst wird aber `--ids` (ncx_main.cu:5228, 5238).
   - `prompts.json` ist eine Liste von `{"ids":[...]}`.
     **AUF DER BOX PRUEFEN:** wie wir echte Text-IDs erzeugen (über den serve-Tokenizer). Zufalls-IDs verfälschen die Expert-Verteilung und damit die Pool-Treffer.
3. **Obergrenzen**
   - `NCX_X_SKIP=1`: lässt die Expert-Kernel aus. Die Ausgabe ist Müll, aber man sieht die Obergrenze dessen, was schnellere Expert-Kernel bringen können (ncx_kernels.cu:485).
   - `NCX_PEER_TIME=1`: Zeiten des Peer-Austauschs (ncx_peer.cu:260). Braucht laut Code `NCX_NO_GRAPH=1`.
   - Die Logzeile `[pp-pool] PCIe during the prefill: X GiB ... expert copies` (ncx_main.cu:2979) zeigt, wie viel Expert-Gewicht pro Prefill über PCIe gestreamt wird.
4. **nsys** über einen 32K-Prefill: `nsys profile -t cuda,nvtx --capture-range=cudaProfilerApi` (falls die Engine Profiler-Marken setzt; sonst die ganze Laufzeit mit `--duration`).
   Kernel-Anteile nach Namen: `k_pp_gemm_sm86`, `k_i8_w1/w2`, `k_gdp_*`, `k_mqa_prefill_tc_w4`, `k_topk_det_fast`, Memcpy HtoD/DtoH.

Erst die Ergebnisse von 2 und 3 entscheiden, welcher der folgenden Hebel zuerst kommt.

## 2. Hebel innerhalb einer 2-Karten-Instanz (EP-2)

| # | Hebel | Wo anfangen | Erwartung (Schätzung) | Exakt? |
|---|---|---|---|---|
| 2.1 | **Größere Prefill-Chunks** (`NCX_TMAX` / `--tmax` 4096-8192). Im Ultra-Peer-Pool werden die Experts aus dem RAM-Tier **pro Chunk** über PCIe kopiert, ~5-6 GiB. Bei ~13 GB/s sind das ~0,45 s pro Chunk, egal wie groß der Chunk ist. tmax 2048 deckelt den Prefill damit bei ~4,5K tok/s, tmax 8192 bei ~18K. Kosten: Scratch-VRAM, das Pool-Slots frisst. | `ncx_arch.hpp:235` (default_tmax), `NCX_PP_CHUNK` (ncx_main.cu:548-550), die Pool-Readahead-Logik um ncx_main.cu:3559 | +10-30 % bei Ultra-Pool, Compact EP-2 weniger | ja |
| 2.2 | **Rückweg des Peers kompaktieren.** `dispatch` schickt `ny = T·10·768·4` Bytes zurück, **alle** T·10 Paarzeilen, auch die, die GPU0 selbst rechnet (ncx_peer.cu:537, 573). Nur die Zeilen der Peer-eigenen Paare zu schicken (Index-Liste aus `d_own1_`) halbiert grob den Rückverkehr und bleibt **bit-identisch**, weil `k_combine_peer` dieselben Werte in derselben Reihenfolge summiert. | `PeerExperts::dispatch`/`finish`, `k_combine_peer` (ncx_peer.cu:602-603); die Zeilen-Kompaktierung analog zu `launch_expert_pairs(..., d_pairs, np, ...)` | Rückweg −40-60 %. Bei 2048er-Chunks sind das ~63 MB pro Schicht und Richtung, × 28 Schichten | ja |
| 2.3 | **Rückweg in Stücken überlappen.** Heute erst D2H komplett auf dem Peer, dann H2D komplett auf GPU0 (ncx_peer.cu:567-583). In 4-8 Stücken mit Event pro Stück überlappen sich die beiden Richtungen. Das ist dasselbe, was `STRATA_HANDOFF_PIPE` für Flash-Next gebracht hat: Microbench om:linux/results/levers/handoff/notes.txt, 21 MB 3,20 → 1,75 ms bei 16 Stücken. | `PeerExperts` (h_ret_, ev_out_, s0c_), Puffer pro Stück | Peer-Austausch −30-45 % | ja |
| 2.4 | **bf16 statt float32 auf dem Rückweg**, oder vorab kombinierte Teilsummen pro Token: 2× bzw. ~10× weniger Daten. **Nicht** bit-identisch zu einer Karte, also Golden neu messen. Erst nach 2.2/2.3, und nur wenn `NCX_PEER_TIME` den Austausch noch als Engpass zeigt. | wie 2.2 | Austausch −50-90 % | nein |
| 2.5 | **Peer-Arbeit mit dem Trunk überlappen.** Laut Design liest der Routed-Zweig das Residual *vor* dem Mixer (ncx_peer.hpp:6-7), GPU1 läuft also parallel zu Mixer und Shared Expert auf GPU0. Prüfen, ob das im **Peer-Pool**-Modus auch gilt: dort ist die Mailbox aus (`direct_ = !pool`, ncx_peer.cu:358), und jede Schicht ist event-synchronisiert. | ncx_main.cu:4223-4309 (`peer->dispatch` / `run_local` / `finish`) | hängt von der nsys-Timeline ab | ja |
| 2.6 | **Expert-Kernel auf sm_86 tunen.** Bei tmax 2048 sieht jeder Expert im Schnitt nur 2048·10/512 ≈ 40 Zeilen; das sind kleine M-Tiles, und die Gewichte werden pro Expert einmal gelesen. Ansätze: `cp.async`-Mehrstufen-Pipeline und `ldmatrix` in `k_i8_w1`/`k_i8_w2`, größere Paarblöcke pro CTA bei großem T, persistente Kernel über die Work-List (`wl_e`/`wl_s`). Lohnt nur, wenn `NCX_X_SKIP=1` einen großen Abstand zeigt. | `ncx/ncx_expert_grouped_i8.inc` (k_i8_w1:129, k_expert_act_q:210, k_i8_w2:231), Auswahl `ncx_expert_grouped.inc:255-264`, `NCX_GROUPED_MIN_T` (ncx_kernels.cu:434) | Expert-Anteil −20-40 % | Golden |
| 2.7 | **Trunk-GEMM auf sm_86.** `k_pp_gemm_sm86` (ncx_pp_trunk.cuh:271) ist 64x128x64 mit 2 Stufen, X8 (eine int8-Ebene). Zu prüfen: 3-4 Stufen, `ldmatrix`, Split-K bei großem K, und `k_pp_xq` (Aktivierungs-Quantisierung, :77) mit dem GEMM verschmelzen. Weil der Trunk ~70 % der FLOPs ausmacht, ist das der **größte Einzelhebel** innerhalb einer Karte. | `ncx/ncx_pp_trunk.cuh`, Schalter `NCX_PP_X16` / `NCX_PP_DP4A` / `NCX_PP_TRUNK` (ncx_main.cu:230-236, 1339) | Trunk-GEMM −20-35 % | Golden |
| 2.8 | **GDP- und DSA-Prefill prüfen.** GDP-Scan: `k_gdp_scan_prompt`, `k_gdp_wy_prep_c16` / `k_gdp_wy_scan_c16`, `k_gdp_scan_tc` (ncx_gdp_prefill.cuh:108-683). Welcher Pfad läuft auf sm_86, und was bringt `NCX_WY_SUB` (ncx_main.cu:646)? DSA: `k_topk_det_fast` und `k_mqa_prefill_tc_w4` (ncx_dsa_prefill.cuh) wachsen mit der Kontextlänge; bei 100K ist ihr Anteil wichtiger als bei 4K. | wie genannt | erst nach NCX_PROF bewertbar | Golden |

Golden-Check nach jedem Hebel, der nicht exakt ist: `ncx golden` (ncx_main.cu:4734) gegen die bisherigen Referenzwerte, Top-1 und KL wie in den Kommentaren von ncx_arch.hpp.

## 3. Vier Karten für einen Request (Ziel 5-7K tok/s)

`MAX_GPUS = 2` steht **nur** im Python-Planer `terminal/strata_control/nemochonk_fit.py:73`.
- Serve reicht `args` unverändert weiter (nemochonk_kind.py:370-400).
- nc_main nimmt bis zu 8 Karten (nc_engine.cu:3285).
- ncx kennt nur EP-2 (`--peer-device`, ein Peer).

### 3.1 Sofort: Baseline mit nc_main `--gpus 4`
- Pipeline-Blocksplit, LRU-Experts auf allen Karten, UD-Q4_K_XL komplett im VRAM. Config wie `nemochonk-gguf-a.json`, aber `"gpu": [0,1,2,3]` und `--gpus 4` statt der Peer-Flags.
- Upstream misst Pipeline mit 2 Karten bei 892 tok/s (16K), also schlechter als Peer-Direct, weil die Stufen nacheinander laufen.
- Erwartung: kein Durchbruch. Aber diese Zahl ist der Vergleichspunkt für 3.2.

### 3.2 ncx: Layer-Pipeline über 4 Karten (empfohlenes Design)

Jede Karte hält ein zusammenhängendes Viertel der 72 logischen Schichten, mit Trunk **und** Experts dieser Schichten.
- Ultra: 47,2 GiB / 4 ≈ 12 GiB pro Karte, **alles im VRAM**, kein RAM-Tier, kein Pool-Streaming.
- Rest pro Karte: ~10 GiB für KV, GDP-Zustände und Scratch.
- Prefill: Chunk c läuft in Stufe s, während Chunk c+1 in Stufe s-1 läuft.
  - Die GDP-Rekurrenz und der KV sind pro Schicht lokal und zwischen Chunks sequenziell. Das passt, weil jede Schicht ihre Chunks in Reihenfolge sieht.
  - Übergabe zwischen den Stufen: der Hidden State T × 3072 bf16, das sind 12 MiB bei T = 2048, nur 3 Übergaben pro Chunk.
  - Host-staged wie `STRATA_HANDOFF_PIPE` in Stücken. Bei ~13 GB/s ~1 ms, vernachlässigbar.
- Decode: 3 Hops pro Token, je ~30-60 µs host-staged (Schätzung). Bei ~10 ms pro Token sind das unter 2 %.
  Das MTP-Verify-Fenster (≤ 8 Zeilen) geht als ein Block durch.
- Erwartung (Schätzung): Bei voller Pipeline rechnet jede Karte ¼ des Trunks plus ¼ der Experts ohne PCIe-Streaming. Das ist 4× die Rechenleistung von EP-2, wo der Trunk nur auf GPU0 läuft. Abzüglich Pipeline-Blasen bei kurzen Prompts sind bei 32K-Prompts **~4-6K tok/s** plausibel.
- **Wo anfangen:**
  - `Engine` in `ncx/ncx_main.cu` ist heute ein Ein-Karten-Objekt plus `PeerExperts`. Nötig ist eine Stufen-Abstraktion: Schichtbereich, eigenes Device, eigene Streams, eigener Pool oder eigene Residenz, eigener KV-/GDP-Bereich.
  - Den Ablauf von `prefill_prompt` (ncx_main.cu:616) über Schichtbereiche schneiden.
  - Pack-Laden pro Schichtbereich: `ncx/ncx_pack.cpp`.
  - Referenz für Plan und Transport ist der EP-2/EP-4-Planer in `pack/nemochonk_ep_multigpu.cu:1-20`. Er ist ein Simulator, keine Runtime.
  - Die Checkpoints für Conversation-Parking und SSD-Tier (`ncx_ckpt_layer_bytes`, ncx_serve.inc) müssen pro Stufe gesammelt werden.
  - **Tier-Identität:** Geometrie und Stufenaufteilung in `id` aufnehmen (ncx_main.cu:4824-4826), sonst stellt ein 4-Karten-Engine einen 2-Karten-Park wieder her.
- **Alternative EP-4** (GPU0 Trunk, GPU1-3 Experts): einfacher, weil `PeerExperts` auf N Peers verallgemeinert wird. Weil der Trunk aber ~70 % der FLOPs ist und auf GPU0 bleibt, ist die Decke ~1,4× EP-2. **Nicht empfohlen** für das 5-7K-Ziel.
- **Betrieb:** Eine 4-Karten-Instanz schließt die 2 × 2-Kanäle aus.
  Denkbar ist ein Umschalten nach Last; einfacher ist eine dritte Unit-Instanz (`strata-nemochonk@quad`), die statt A + B gestartet wird.
  Entscheidung erst nach den Zahlen.

### 3.3 Python-Seite für 4 Karten
- `nemochonk_fit.py:73` `MAX_GPUS = 2` → 4, mit einem Plan `layer_pipeline` (Flags analog `PACK_ENGINE_FLAGS`, :153).
- `nemochonk_kind.memory_args` setzt `--vram-gib1` nur für die zweite Karte (nemochonk_kind.py:355-363). Bei 4 Stufen braucht jede Karte ihren Deckel, z. B. `--vram-gib-list`.
- Nur nötig, wenn der Launcher die 4-Karten-Engine selbst planen soll. Mit festen `args` in unserer Config geht es auch ohne.

## 4. Nebenbaustellen (Linux, vor dem Dauerbetrieb)

1. **RAM-Gate und cgroup.** `ncx_host_avail_bytes` liest `/sys/fs/cgroup/memory.max` des Root-cgroups (ncx_main.cu:133-163).
   Fix: den eigenen Pfad aus `/proc/self/cgroup` (v2: `0::/user.slice/.../strata-nemochonk@a.service`) unter `/sys/fs/cgroup` auflösen und dort `memory.max`, `memory.current` und `memory.stat` lesen, entlang der Eltern bis zum kleinsten Limit.
   Damit evictet ein Park beim MemoryMax der Unit, statt OOM-gekillt zu werden. Als Patch in die Serie (`windows/patches/nemochonk/`).
2. **SSD-Tier auf Linux:** `ncx_convtier_test` (das Build-Skript führt ihn aus), danach das Szenario `restart` des Conv-Tests.
3. **Conv-Test portieren:** `windows/nemochonk_conv_test.py`. Statt `ctypes.windll` MemAvailable aus `/proc/meminfo` lesen, den Key-Pfad als Option.
4. **Replicas mit ncx** (README, Abschnitt „Replicas“): Läuft es, wird es der Production-Weg mit einem Port und einem Delta-Store.

## 5. Reihenfolge

| Schritt | Inhalt | Ergebnis |
|---|---|---|
| M0 | README-Setup, ein Fenster mit A/B/C/GGUF4 und `prefill_probe.py` + `NCX_PROF` | Tabelle tok/s und Phasenanteile pro Kandidat |
| M1 | 2.1 tmax-Sweep (1024/2048/4096/8192) pro Kandidat, Decode daneben | neuer default_tmax für 2 × 3090 |
| M2 | 2.2 + 2.3 (exakt, kleiner Eingriff in `PeerExperts`) | Austausch-Anteil halbiert |
| M3 | 2.7 / 2.6, je nachdem, was NCX_PROF zeigt | Kernel-Gewinne mit Golden |
| M4 | 3.2 Prototyp: Layer-Pipeline mit 2 Stufen auf einem Paar, dann 4 Stufen | Prefill pro Request bei 32K / 100K |
| M5 | Entscheidung Betrieb: 2 × 2 (Kanäle) oder 1 × 4 (Prefill) oder Umschalten | Production-Config |

Messprotokoll wie bei Qwen3.8: jede Zahl mit Config-Kopie, Engine-sha (`build-nemochonk-sm86.sh` schreibt sie ins Log), `power.limit` und Uhrzeit nach `linux/results/`. Neue Patches als `git format-patch` in die gemeinsame Serie, damit Windows und Linux auf derselben laufen.

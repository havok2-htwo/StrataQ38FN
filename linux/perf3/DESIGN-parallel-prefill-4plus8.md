# Synthese: 4 parallele Reads + Decode auf 12 Slots (Strata-212q50 @85277f09)

Das war reine Lesearbeit: keine Datei geändert, kein Server gestartet, keine GPU benutzt.
- Kürzel: G = src/program/generate.cpp, P = src/prefill/prefill.cpp, PH = include/strata/prefill/prefill.hpp, RY = include/strata/program/read_yield.hpp, ll7 = Worktree Strata-ll7-reads2 @063af1fd.
- Grundlage: die Entwürfe D1, D2 und D3 sowie die Bewertungen der zwei Judges. D1 und D2 lagen dort ungefähr gleichauf, D3 hat den günstigsten ersten Schritt.
- Zwei Angaben habe ich selbst nachgeprüft:
  - **Prompt-Puffer:** Das Log zeigt je nach Karte 0,30 / 0,39 / 0,86 GiB (nicht pauschal 0,73).
  - **Priorität:** `STRATA_PIPE_OVERLAP_PRIO=0` ist in Produktion explizit gesetzt (linux/deploy-212q.sh:27).

## 1) Empfehlung in 5 Zeilen

1. Bis zu 4 Reads laufen **an Ort und Stelle** in den Top-Row-Slots 2/5/8/11 (je ein Read pro Gruppe), die anderen 8 Slots dekodieren. Das ist genau 4+8.
2. Die Reads wechseln sich **chunkweise im Solo-Raster** in der einen Prompt-Pipeline ab: kürzester Rest zuerst, mit Aging und einer Hintergrundklasse für `max_tokens≤1`. Dadurch bleiben sie bit-identisch zu solo und brauchen ~0 zusätzliches VRAM.
3. Decode bekommt eine **garantierte Untergrenze f**. Zuerst kommt reines Host-Pacing an Stage 0 (2 Tage), danach bei Bedarf Layer-Slice-Arbitration per Event. Das ist exakt, weil es nur die Reihenfolge der Launches ändert.
4. Ehrliche Physik: 4+8 teilt sich **eine** Pipeline mit ~4,7k tok/s.
   - Bei f≈⅓: pro Read ~600–900 tok/s, pro dekodierendem Slot ~10–16 tok/s (heute 0,5–8 neben einem Read).
   - Mehr als 100 % in Summe ginge nur mit SM-Partitionierung. Das ist optional, auf sm_86 ungeprüft und vermutlich nicht exakt.
   - Ein langer Read blockiert dann aber niemanden mehr: Bedienung binnen ~0,1–0,5 s.
5. Aufwand bis 4+8: ~19–26 Agenten-Tage in 6 Phasen. Jede Phase ist per Env-Schalter optional und wird auf :8091 A/B gemessen. Schon nach Phase 1 (+1b), also nach ~3 Tagen, läuft Decode spürbar neben einem langen Read weiter.

## 2) Mechanismus

**A. Decode-Untergrenze (Phase 1/2, exakt)**
- **Ursache, aus dem Log belegt:**
  - Neben einem Read verliert Decode 77–98 %, z. B. „lost 35815 of 38380 ms“ bei 181.466 Tokens oder 18 Zeilen in 6,9 s. Dabei steht jeweils „0 waited / 0 padded“, die Engine-Logik blockiert also nicht.
  - Ampere unterbricht laufende Blöcke nicht. Persistente stream-k-/moe_fused-Grids halten die SMs (DESIGN-overlap.md:102), und PRIO=0 ist in Produktion gesetzt.
  - **Diese Ursache ist noch nicht per nsys bestätigt.** Phase 0 klärt das.
- **Stufe 1, Host-Pacing:**
  - Neuer Hook `Prefill::pace` neben `should_yield`/`stop_at_chunk` in der Chunk-Schleife der ersten Stage (P:3519–3531).
  - Nach jedem Chunk schläft der Read-Thread, bis paused_ms ≥ f/(1−f)·busy_ms erreicht ist, aber nur solange ein Slot dekodiert. Dafür braucht es einen atomaren Spiegel von `pipe_rows` (G:15921).
  - Die Formel gibt es schon: `piped_decode_budget_ms` in batch_read.hpp.
  - Env: `STRATA_OVERLAP_DECODE_FLOOR=f`. Kein SASS-Change, kein Eingriff in den Verifier.
- **Stufe 2, Layer-Slices (nur falls Stufe 1 nicht reicht):**
  - An der Kopfzeile der Layer-Schleife (P:4098, `for (l = LB; l < LE; ++l)`) prüft der Prompt-Stream alle k Layer, ob der Verifier dieser Karte ein Gruppenfenster eingereiht hat.
  - Wenn ja, folgt `cudaStreamWaitEvent` auf das Done-Event dieses Fensters. Nie ein Stream-Sync.
  - Dafür muss src/core/verify.cpp (~1237–1277) „Fenster eingereiht + Done-Event“ nach außen geben.
  - Das ist die minimale Form der „Order Lane“ aus D2. Die volle Event-Kette über alle Streams (Prompt-Streams, Verifier, Side, Drafter, Doorbell-Spins) wird nur gebaut, wenn nsys zeigt, dass die minimale Form Lücken lässt. Bei ihr ist das Deadlock- und Lückenrisiko am höchsten.

**B. Read an Ort und Stelle im Slot (Phase 3)**
- **Sitzung binden:** `bind_session` aus ll7 (7b731a76, PH:173 / P:2297) portieren. Jede Stage bindet vor ihrem Chunk die Sitzung des Ziel-Slots (`bslot_ss[k][slot]`, angelegt bei G:7493).
- **Zustand pro Slot:** GDN-/Conv-State, QSA-Ring, Indexer und `ple_prev` liegen in der Slot-Sitzung (0,28–0,29 GiB, schon vorallokiert).
- **ChunkJob durchreichen:** Die Stage-Kette reicht einen `ChunkJob{seg, tokens, c0, T, p0, stage_ss[4]}` weiter, über die bestehenden Hand-off-Lambdas P:6346–6366. `kv_pending`/Prefetch (P:3726–3748) wird pro (Job, Layer) geschlüsselt, der PLE-Lookahead (P:3660/3707) pro (seg, c0).
- **Muster vorhanden:** `Prefill::Seg.stage_ss` (PH:335–344) und `ss_of` in `run_multi` (P:6927). Übernommen werden nur Struct und Sitzungs-Plumbing, nicht der layer-major Walk, denn der ist nicht exakt.
- **Abschluss seriell, wie heute (Variante D2, sichere Exaktheit):**
  - Slot → Main kopieren (`copy_from_slot` G:16108).
  - Tail-Fenster und erstes Token laufen auf dem Main-Verifier.
  - Main → freier Decode-Slot (`copy_to_slot` G:16024), damit wird der Top-Row-Slot frei.
  - D1s „erstes Token im Gruppenfenster“ ist als Exaktheitspfad unbewiesen und erst ein späteres Experiment.

**C. Mehrere Reads (Phase 4)**
- **Scheduler:** Bis zu 4 `ReadCtx`, gesteuert über `read_sched.hpp` aus ll7 (SRPT, `max_wait`, `reads_limit` = 1 pro Gruppe; Host-Tests vorhanden) plus Hintergrundklasse für `max_tokens≤1`.
- **Ohne Drain zwischen Reads:** Der Chunk von Read B geht in Stage 0, während Read A noch abfließt. Pro Read gibt es nur einen Abschluss-Fence.
- **Persistenter Read-Thread** neben `pump`, nach dem Vorbild `read_overlapped` (G:21015–21245): OvGuard, Watchdog, `set_no_capture`.
- **Genau das korrigiert den Fehler von Stufe 2 (#95–#97, nur ~24 %, schlechtere Tails):** Dort lief der Read nur im Leerlauf (ll7 `bg_turn` G:14088) und pausierte bei jeder eingehenden Zeile (ll7 G:14049–14060). Jetzt wird nur noch bei Zeilen mit exklusiver Gerätearbeit angehalten (Restore/Copy einer Admission, SAVE/RESTORE, GENI/Vision, Flush), und zwar an der nächsten Chunk-Grenze über `should_yield`. BSTOP/BYIELD laufen wie in `scan_ctl_lines` (G:18508).
- **Gate:** `overlap_gate` (G:20888–20950) gilt pro Read. Alle Bedingungen bleiben: `admit_slot`, keine `lanes_live`, kein pmtp, alle Experten resident, KV-Streaming-Check.
- **Server:**
  - N=4 BGEN-Tickets im Zustand „reading“ (Stage-2-Commits 99602e75, d9e25df3, c87b2d7b, 22f4781f, 88b798ac).
  - Admission nach den echten neuen Tokens der Engine nach RAM-Restore (die Blindheit aus #96).
  - Zuordnung auf Top-Row-Slots mit der Logik von `_yield_park_pick`.

**Verworfen:**
- **Gepackte Multi-Read-ubatches:** Sie verletzen die Exaktheit (MMQ-Kachelbreite J / stream-k / cuBLAS-Algorithmus hängen von T ab), vervierfachen bei langem Kontext das Prefix-Staging (~35 ms pro Stage pro Segment bei 150K) und der zweite Staging-Pool passt nicht ins VRAM.
- **Decode-Zeilen im Prefill-Chunk (Sarathi):** nicht exakt, und es spart nur ~4 von 7,6 ms.
- **Kleinere Chunks:** Laut #50 liest jeder Chunk alle Experten neu, Chunk 128 kostete −23 %; außerdem ändert sich das Raster.

## 3) VRAM-Budget pro GPU (4 gleichzeitige Teil-Reads)

Heute frei nach Verifier-Setup: ~1,0–1,5 GiB auf CUDA0/1/3, ~2–3 GiB auf CUDA2. Minimum laut #99 ~0,8 GiB.

| Posten | Größe | Zusätzlich für 4 Reads |
|---|---|---|
| Prompt-Chunk-Puffer T=512 (Aktivierungen, hc, MoE-Scratch, mmq-IDs, Staging) | 0,30–0,86 GiB je Karte (Log) | **0**: ein Chunk pro Stage in Flug, im Zeitmultiplex geteilt. 4 parallele Sätze (+0,9–2,6 GiB) passen nicht |
| GDN-State pro Read (128×128×48 fp32 + Conv 10240×3 fp32 ≈ 3,27 MB/Layer) | Stage 0: ~36 MiB, Stage 1: ~29, Stages 2/3: ~26 | **0**: liegt in der Slot-Sitzung |
| QSA-K/V resident (28.672 Zellen × 3 QSA-Layer × ~1 KiB int8) + Indexer | ~84–90 MiB pro Slot | **0**: in der Slot-Sitzung (0,28–0,29 GiB, vorallokiert) |
| K/V jenseits von 28.672 | pinned Host-Kopie pro Slot | 0 VRAM. PCIe ~130 MB pro Chunk pro Karte bei 200K. Reads stagen seriell über einen Pool |
| KV-Staging-Pool (Prefix eines Layers) | ~0,25–0,28 GiB | **0**: ein Pool, seriell |
| MoE-Experten | 24576/24576 resident, MMQ direkt | 0 |
| Graph-Layouts mit schmaleren Gruppen (Breite 2) | ~22 MiB | 0–25 MiB |
| Events, Metadaten, PLE-Lookahead (pinned) | < 1 MiB VRAM | ~0 |
| **Summe** | | **< 50 MiB pro Karte** |

Host-RAM: bis zu 4 Checkpoint-Listen statt einer (je ≤ --prompt-cache 12). **Die Größe ist nicht gemessen**; Phase 3 muss sie gegen die 16-GiB-Untergrenze und den 124-GiB-Cache prüfen.

## 4) Erwartete Zahlen (Modell, nicht gemessen)

Messbasis:
- Solo-Read 4,5–5,0k tok/s bei 170K, ~6,9k bei 32K.
- Decode-only, 12 Slots: 370–387 Zeilen/s, also ~32 pro Slot.
- Mit 8 Decodern bei Gruppenbreite 2 ~35–40 pro Slot.
- Die Spec-Lanes sind aus, solange ein Read läuft (`lanes_live` im Gate). Gezählt sind deshalb Zeilen = Tokens ohne Lane-Gewinn.

| Phase / Zustand | Reads aktiv | Prefill pro Read | Prefill gesamt | Decode pro Slot (4+4) | Decode pro Slot (4+8) |
|---|---|---|---|---|---|
| Heute | 1 (Rest wartet 30–40 s) | 4,5–5k | 4,7k | — | 0,5–8 |
| P1 Pacing f=0,33 | 1 | ~3,0k | ~3,0k | ~13–18 | ~11–15 |
| P1 f=0,5 | 1 | ~2,3k | ~2,3k | ~18–22 | ~16–20 |
| P2 Slices k=1 (falls nötig) | 1 | ~2,6–3,6k | wie links | ~15–18 | ~13–16 |
| P4 f=0,33 | 4 | ~600–900 | ~2,6–3,0k | ~13–18 | ~10–15 |
| P4 f=0,5 | 4 | ~450–650 | ~2,0–2,4k | ~18–22 | ~15–20 |
| P5 optional, SM-Reserve (spekulativ) | 4 | ~0,8–1,1k | 75–85 % von P0 | 50–70 % von solo | 50–70 % von solo |

- Ein kurzer Read hinter 4 langen: TTFT ≈ Pipeline-Füllung (~0,25 s) + höchstens ein Chunk pro Stage. Mit SRPT ist ein 4K-Read neben einem 150K-Read in ~2–3 s fertig.
- 4 kalte 170K-Reads ergeben ~680K Tokens. Das sind physikalisch ≥ 150–260 s Pipeline-Zeit, egal wie man plant. Die Planung entscheidet nur, wer wartet.
- Die Spanne pro Slot hängt davon ab, ob die Ursache SM-Belegung oder Queueing ist. Erst nach Phase 0 ist sie belastbar.

## 5) Phasen (Agenten-Tage, Meilenstein, A/B auf 127.0.0.1:8091)

Jede Phase ist per Env-Schalter optional. GPU-Fenster vorher mit der Docs/Bench-Session absprechen, Produktion danach wiederherstellen. Ein Deploy erst nach „deploy ja“.

| Phase | Tage | Inhalt | Meilenstein / A/B |
|---|---|---|---|
| **P0 Messung + Vorarbeiten** | 1–2 | nsys eines überlappten 100K-Reads neben 8 Streams. Stage-Leerlauf über PfTimer/PipeProbe (Stage 0 hat 14 Layer, Stages 1–3 haben 12/11/11). A/B von `PIPE_OVERLAP_PRIO` 0/1 nur bei langen Reads. Drop-Zeile für verwaiste `partial`-Parks bei Cancel. Neues Bench-Szenario „1×170K kalt + 3×20–60K + 8 Streaming-Decoder + Kurze“ | Tabelle: Decode-„lost“ (Basis 77–98 %), Aufblähung der Fenster, SM-Belegung vs. Queueing nachgewiesen. Entscheidung, ob P1 reicht oder P2 nötig ist |
| **P1 Decode-Untergrenze per Pacing** | 2 | `Prefill::pace` bei P:3529, Pacing-Lambda in `read_overlapped` (bei G:21076 neben `yield_hook`), atomares `pipe_rows`, `STRATA_OVERLAP_DECODE_FLOOR` | 170K kalt + 8 Decoder: „lost“ ≤ 55 %. 36-Token-Antwort neben 170K in < 5 s (heute 25 s). Read ≥ 0,6× solo. bt16 16/16, compare_replies identisch zu PROD |
| **P1b Server: Genesis-Vorschläge 1+2** | 0,5 | Vorziehen, wenn der Wartende ≤ ½ des Restes des laufenden Reads hat. `max_tokens≤1` weicht allen. Hungergrenze | Genesis-Traces: kein Turn mit 8–32K neuen Tokens wartet einen ganzen langen Read ab. p95 nicht schlechter als PROD |
| **P2 Layer-Slice-Arbitration** (nur wenn P1 < Ziel) | 3–4 | Hook bei P:4098 alle k Layer, Pending-Window-Event im Verifier, `STRATA_MRC_SLICE=k`. Nur Events | „lost“ ≤ 55 % bei k=1, Read ≥ 0,8× bei k=4. bt16 + Antworten identisch |
| **P3 Ein Read an Ort und Stelle** | 5–7 | `bind_session`-Port, ChunkJob-Hand-off, `kv_pending` pro Job. **Audit der Impl-Felder, die Zustand von Chunk zu Chunk tragen** (Staging-Pool/Prefetch-Flags, `hand_buf_`, `ids_identity` P:6941, KVA-Capture). Serieller Abschluss über Main | Identität: Tokens, RESUME und Checkpoint-Bilder byte-gleich zum Read über Main (#88-Satz, 45 Anfragen). Read im Slot ≥ 95 % von heute. Park/Resume-Kopie entfällt (~1,2 s bei 80K) |
| **P4 Bis zu 4 Reads** | 8–11 | 4× `ReadCtx`, read_sched-Port (SRPT/max_wait/Hintergrund), persistenter Read-Thread mit selektivem Quiesce, BSTOP/Cancel/Watchdog pro Read. Server: N=4 Reading-BGEN, RAM-bewusstes `_entry_new`, Top-Row-Zuordnung. `STRATA_READS_TEST_SHUFFLE` über ≥ 3 Seeds | w5: 4 kalte Reads + 8 Decoder → alle Reads kommen voran (verschachtelte BPP-Zeilen), jeder ≥ 0,8× Gesamtrate/N (#97: 24 %). Decode ≥ f·D_ref. TTFT kurzer Reads < 1,5–2 s. bench_agentic/multiturn 16×3 + R3: p95 ≤ PROD (#97 lag bei +62 %), Wall ≤ PROD +2 %, alle Antworten identisch |
| **P5 optional: SM-Reserve** | 3–5 | Spike mit Green Context oder `nsm`-Cap (ggml_cuda_host.cu:101, moe_fused_iq.cu:1832 `d.sms`) | Decode ≥ 60 % und Prefill ≥ 80 % gleichzeitig. Vermutlich nicht exakt, außer der Cap ist immer an. Dann ist ein #17-Eval nötig |

Summe P0–P4: ~19,5–26,5 Tage, mit P2 nur bei Bedarf. P1 + P1b sind nach ~3 Tagen fertig und liefern schon „Decode läuft weiter“ und „ein langer Read blockiert Kurze nicht“ (über BYIELD).

## 6) Größte Risiken

1. **Erwartung:** 4+8 heißt nicht volle Geschwindigkeit für alle. Pro Read ~¼ der Gesamtrate, einzelne lange Reads werden deutlich langsamer (200K allein mit f=0,33: ~65 s statt ~40 s).
2. **Ursache ungeklärt:** Ist es Host- oder Queueing-seitig statt SM-Belegung, bringt Pacing weniger. Und weil bereits eingereihte Prefill-Kernel die SMs halten, sind die k=1-Zahlen optimistisch. P0 entscheidet das.
3. **Versteckter Chunk-zu-Chunk-Zustand in `Prefill::Impl`** bricht beim Sitzungswechsel die Exaktheit. Gegenmittel: Audit + Shuffle-Test + `SLOT_PARK_VERIFY` + `ovkv_ident`.
4. **Top-Row-Engpass:** Nur 2/5/8/11 sind pad-sicher (RY:49–53). Dekodiert ein Top-Slot, kann seine Gruppe keinen Read aufnehmen, und bei 12 belegten Slots sind real weniger als 4 Reads möglich. Abhilfe später: Slot-Remap oder Scratch-Pad-Zeile. Die kostet ~0,28 GiB pro Karte, das ist knapp.
5. **Tails (#88, #95–#97):** Mediane besserten sich, p95 litt. Ohne echte Genesis-Traces kein Deploy.
6. **Spec-Lanes sind aus, solange ein Read läuft** (Gate `lanes_live`). Bei 1–4 Nutzern fällt damit der Lane-Gewinn (+15–50 %, #98) weg.
7. **Gerätearbeit des Main-Threads während des Read-Threads:** Ein Sync löst Stalls oder den Watchdog aus. Es braucht ein striktes Quiesce-Protokoll.
8. **Verwaiste `partial`-Parks:** Das gab es schon zweimal (1.059 / 2.139 Ablehnungen), mit 4 Parks steigt das Risiko.
9. **Port-Drift:** In ll7/ll10 scheitern 12/30 Hunks (9/20 in generate.cpp). Der Admissionsblock G:15957–21900 kollidiert mit 0.2.12-Piece-Pfad, PIPED_CONCURRENT und Borrow. Die Tage sind eher knapp angesetzt.
10. **Fehlerradius:** Ein CUDA-Fault beendet alle 4 Reads.

## 7) Nächste 2 Tage

**Tag 1, ohne GPU:**
- P1b-Serverpatch: Regel „≤ ½ Rest“, Hintergrundklasse `max_tokens≤1`, Hungergrenze, mit Unit-Tests.
- Engine-Fix für verwaiste `partial`-Parks.
- P1-Pacing-Hook implementieren (P:3529 + Lambda bei G:21076 + atomares `pipe_rows`), Standard aus.
- Bench-Szenario w5/„170K + 3×mittel + 8 Decoder + Kurze“ und ein nsys-Skript vorbereiten.

**Tag 2, ein GPU-Fenster auf :8091 (mit der Docs/Bench-Session abgestimmt, Produktion danach wiederhergestellt):**
1. nsys eines 100K-Reads neben 8 Streams.
2. A/B von PRIO 0/1.
3. P1 mit f ∈ {0,25; 0,35; 0,5}: „lost“, 36-Token-Latenz, Read-Rate, bt16, compare_replies.
4. P1b mit Genesis-Traces.

Danach entscheiden: P1 deployen (nur nach „deploy ja“) und P2 überspringen oder bauen. Danach startet P3.

**Ungeprüft, muss gemessen werden:** Ursache SM-Belegung vs. Queueing, alle Decode-/Prefill-Zahlen aus §4, Checkpoint-RAM für 4 Reads, Exaktheit beim Sitzungswechsel (Impl-Audit), Green Context auf sm_86.

Quellen für die Logwerte:
- /media/raid0/StrataQ38FN/Strata/strata-unsloth-ud-iq4_xs.log
- /tmp/claude-1000/-media-raid0-StrataQ38FN/df6f912b-85ff-4ff0-b40e-51d7d6e125ed/scratchpad/ovr-pi.txt
- /tmp/claude-1000/-media-raid0-StrataQ38FN/df6f912b-85ff-4ff0-b40e-51d7d6e125ed/scratchpad/pipe-lines.txt
## Nachtrag 2026-12-03: Ergebnis P0 (TESTLOG #107)

Die Annahme in §2A („Decode verhungert, weil Prefill-Kernel die SMs halten“) stimmt **nur zum kleinen Teil**. Gemessen mit nsys (alle Arme bei 280 W):

- **Hauptursache ist die Host-Seite.** Während eines überlappten 100K-Reads sind die GPUs ca. 19 % der Zeit leer, ohne dass irgendetwas gestartet wurde. Der Decode-Thread startet seine Graphen allein alle ~24 µs, neben dem Read nur alle 1,2–1,7 ms (ca. 50× seltener).
- **Zweitens Queueing:** Decode-Starts warten zu 96–98 % hinter Prefill-Kerneln, die schon auf der GPU liegen, weil sie nicht unterbrochen werden. PRIO=1 hilft: Decode 33 → 41 %, Read −17 %.
- **SM-Teilung ist nachrangig:** Decode-Kernel brauchen neben Prefill nur 1,2–1,4× so lange.
- **Kein Problem:** PCIe (~10 %) und die Spec-Lanes.
- **Floor/Pacing (P1) ist deshalb der falsche Hebel.** Er schenkt Leerlauf, den der Host nicht füllt: Bei f = 0,5 steigt die Leerzeit ohne gestartete Arbeit auf 29 %.

**Konsequenz für den Plan:**
- **P1 neu:** Host-Startkadenz der Decode-Fenster neben dem Read reparieren (Branch g3-212-q50-p2host) plus Stream-Priorität. P2 (Layer-Slices) entfällt voraussichtlich.
- **P3/P4 bleiben,** der Decode-Teil wird aber billiger als in §4 geschätzt, weil die GPU ohnehin Leerlauf hat.

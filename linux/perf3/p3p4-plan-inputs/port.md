## Port der ll7-Multi-Read-Maschinerie auf die p1pace-Produktions-Engine: Bewertung

Ich habe nur gelesen. Keine Datei geändert, nichts gebaut, keine GPU und kein Port angefasst. Einzige Ausnahme: `git apply --check` gegen p1pace. Das ist ein Trockenlauf, `git status` blieb danach leer.

**Kürzel:**
- P = /media/raid0/StrataQ38FN/Strata-212q50-p1pace @0783b1fc
- L7 = /media/raid0/StrataQ38FN/Strata-ll7-reads2 @063af1fd
- G = src/program/generate.cpp, PF = src/prefill/prefill.cpp, PH = include/strata/prefill/prefill.hpp, RY = include/strata/program/read_yield.hpp

**Kennzeichnung:** [B] = im Code gelesen und belegt, [I] = gefolgert.

### 0. Ausgangslage

**Abstand der beiden Linien [B]**
- L7 und P haben als letzten gemeinsamen Stand 296b59d2 (0.1.44.1-Linie).
  - P liegt 3.829 Commits weiter. In G+PF hat P +16.562/−949 Zeilen geändert.
  - L7 liegt 122 Commits weiter, mit +6.001/−269 Zeilen.
  - P liegt nur 5 Commits hinter 85277f09. Die Zeilenangaben im DESIGN-Dokument sind in G daher um höchstens ~200 Zeilen verschoben.
- `git apply --check` scheitert für jeden Engine-Commit von L7 schon am ersten Hunk:
  - 7b731a76: PH:166, PF:2294
  - 1aafb60b: G:68
  - c0a460c4, 96216c62, 0ca034b4, fca65d76, 28de225d, 063af1fd: alle in G
- Sauber übernehmen lassen sich nur die neuen Header und Tests. Bei denen hakt nur CMakeLists.
- **Folge:** Cherry-Picks gehen nicht. Der Port ist eine Neu-Implementierung nach Vorlage.

**Was P von L7 schon hat [B]**
- 45073129 `should_yield` ist in P als d77cb139 enthalten (PF:3529–3532, PH:250–260).
- 6c9607f5 und baadb797 (Yield in einen Top-Row-Slot, `yslot=`, Pin) stecken in P als 044326f8.
- Dazu kommt in P BDROP (f76e1f5c, 4ec01c56).

**Was P von L7 nicht hat [B]**
- f6f2a9c6 `read_sched.hpp`
- 4922a95f `read_plan.hpp`
- 7b731a76 `bind_session`
- 1aafb60b und die Fixups bis 063af1fd (Hintergrund-Reads)
- die Server-Commits 99602e75, c87b2d7b und d9e25df3
- STRATA_READS_FG_BELOW: Es steht nicht in L7, sondern nur in Strata-ll10-borrow G:269–274.

**Produktions-Env [B]** (linux/configs/production.json)
- An: PIPE_OVERLAP=1, PIPE_OVERLAP_KVS=1, SPEC_LANES=4, SOLO_PIPELINE=1, READ_YIELD=1, PARK_BORROW=1, SLOT_PARK=1, PARK_CAPTURE=1, MROPE_SLOTS=1, `--vision`, `--kv-resident 28672`, PIPE_OVERLAP_PRIO=0
- Nicht gesetzt: `--prefill-pipe`, PIPED_CONCURRENT
- PIPED_CONCURRENT und der Piece-Pfad sind in Produktion also inaktiv. Sie zählen aber als Code-Drift, weil sie in denselben Lambdas liegen.

### 1. Was L7 falsch gemacht hat (Ursache für #95–#97)

Alle Punkte sind in L7 G belegt [B].

1. **Read nur im Leerlauf:**
   - `bg_turn` wird nur aufgerufen, wenn `try_next_line` nichts liefert (L7 G:14313–14320).
   - Jede Admission (BGEN) blockiert also alle Hintergrund-Reads.
2. **Pause bei jeder eingehenden Zeile:**
   - Neben den Gruppen: L7 G:14225–14228 setzt `quiesce`, sobald `in_lines` nicht leer ist.
   - Im Exklusiv-Pfad: L7 G:14061–14064 im `should_yield` von `bg_runs`.
3. **Drain und Captures pro Turn:**
   - `pipe_drain()` am Anfang (L7 G:14131) und am Ende jedes Turns (L7 G:14292).
   - Dazu `bg_prepare` (Graph-Layouts) bei jedem Turn (L7 G:14139, Definition G:13922).
4. **Nie zwei Reads gleichzeitig in der Pipeline:**
   - Ein Turn ist ein `sp.run` eines einzigen Reads (L7 G:14049–14082).
   - `Prefill::run` endet immer mit `drain_pipeline` (P PF:8071–8072; L7 identisch).
   - Jeder Wechsel zwischen Reads leert also die Stage-Kette.
   - `bind_session` darf nur ohne laufenden Run gesetzt werden (L7 PH-Kommentar in 7b731a76; `bg_bind` L7 G:13949–13970).
5. **Quantum und Fairness:**
   - Das Quantum steht per Default auf 32 Chunks (L7 G:238–246).
   - `max_wait` entspricht der Zahl der Reads (L7 G:14100).
   - Laut Kommentar L7 G:14097–14099 hungerte ein 11K-Read 80 s lang.
6. **Server-Blindheit:**
   - Der Server entschied „bg“ nach den Tokens im Slot statt nach den echten neuen Tokens nach dem RAM-Restore (TESTLOG #96, linux/TESTLOG.md:128).
   - Behoben ist das nur in ll10 (READS_FG_BELOW).
7. **Ergebnis laut TESTLOG #97 (linux/TESTLOG.md:129):**
   - Hintergrund-Reads liefen mit ~1.325 tok/s, ein Vordergrund-Read mit ~5.500.
   - Agent-Mix p95 +62 %.
   - Die Antworten waren identisch (24/24, 61/61, 48/48, 32/32). Der In-Slot-Read war also exakt.
8. **Kleinere Punkte:**
   - Der Hintergrund-Read baut kein Draft-K/V (L7 G:13993). Das kostet Speed, nicht Exaktheit.
   - Ein Fehler bei einem Checkpoint-Teil ist fatal (L7 G:13984). P hat dafür #3350, `checkpoint_failure_is_survivable` (P G:14301).

### 2. Wiederverwendbar (fast unverändert)

| Stück | Quelle L7 | Ziel P | Anmerkung | Agenten-Tage |
|---|---|---|---|---|
| `read_sched.hpp` (SRPT, `max_wait`, `reads_limit`, `may_read`) + read_sched_test | f6f2a9c6, include/strata/program/read_sched.hpp:1–76 | neu; braucht nur RY:55 `slot_pad_safe`, das P hat | [B] Header-only, nur CMake-Konflikt. [I] Erweitern um Hintergrundklasse `max_tokens≤1` und Stufe-0-Zeitbudget statt Chunk-Zählung (P0-Befund) | 0,25 + 0,5 Erweiterung |
| `read_plan.hpp` (Parts, Cuts, `stop_ok`, `chunks_left`, `add`/`bump`) + read_plan_test | 4922a95f; read_plan.hpp:75, 78, 98, 112 | neu | [B] Die Cut-Liste in P ist identisch: `{reread_to, root_at, message_at, turn_at, n-1}` + `pin_at` (P G:22316–22319, L7 G:16776–16778). [I] `add`/`bump` modellieren L7s `checkpoint_at` und müssen gegen P G:13950 neu verifiziert werden: CKPT_POOL, MSG_CKPT_TAIL, GIVEBACK_CHECKS, SLOT_CHAIN_REUSE, #3350. `--prefill-pipe` (PromptPlan/`partial_plan`, P G:20910, 21484) kennt L7 gar nicht (0 Treffer für seg_plan/PromptPlan) | 1 |
| Pad-Schutz `bs.reading` in `ov_layout.parks` | L7 G:12284 | P G:16801–16807 | [B] Einzeiler | 0,1 |
| Gleichheitsprüfung der Slot-Sitzung (`max_cells`, `qsa`/`gdn` alloc/ord0, `kv_mode`/`n_pages`…) | L7 `bg_handoff` G:16835–16852 | vor dem Binden | [B] Die Slot-Sitzungen in P entstehen mit derselben `session_init` (P G:7488–7514). [I] Unter KVS und `--kv-resident` zur Laufzeit prüfen | 0,25 |
| `bg_kvs_check` (Disjunktheit der Park-Slot-K/V) | L7 G:13863–13893 | neben `overlap_kvs_check` P G:20987 | [B] Dieselben Helfer `kv_span`/`overlap_kvs_allows` | 0,25 |
| BREADY-Abschluss über den bestehenden Yield-Pin | L7 `bg_ready` G:13771–13802 | P `yield_pin` G:19623–19628, `pin_slot` RY:73 | [B] P hat den Pin-Resume-Pfad schon. `bg_ready` setzt genau die `partial_*`-Felder, die P in BSlot hat (P G:15918–15924) | 0,5 |

### 3. Neu zu schreiben (auf P zuschneiden)

| Stück | Warum nicht übernehmbar | Belege | Agenten-Tage |
|---|---|---|---|
| **`bind_session` (Prefill)** | PF in P hat zusätzliche Session-Stellen, die der Diff in 7b731a76 nicht kennt | [B] 14 `ss.`-Stellen in `run_impl` (P PF:3369, 3427, 3481, 3489, 3494, 3733, 4126, 4154, 4167–4170, 4286, 4330, 6428–6429).<br>Neu ist `gather_raw_iq4nl` (PF:3489, PLE_COMPACT): Es muss die PLE-Tabelle der Init-Sitzung nutzen.<br>`overlap_safe` prüft `m.ss->qsa_states` der Init-Sitzung (PF:3328), müsste aber die gebundene prüfen.<br>KVA (PF:3384–3397, `kva_floor_`) und DFlash2-Taps müssen bei gebundener Sitzung abgelehnt werden [I].<br>Vorlage gibt es in P: `run_multi` macht pro Segment schon `ssp->ple_hist` und `m.ss->ple.w` (PF:6928–6932, 7614–7630) | 1–1,5 inkl. Paritätstest „Slot gegen Main, byte-gleich“ |
| **Bindung pro Chunk statt pro Run** (nötig für „kein Drain zwischen Reads“) | L7 bindet pro Run und drainiert dabei | [B] Stages 1..3 rufen `run_impl` pro Chunk über den Hand-off auf (PF:6345–6366, `next_->hand_in_ = h`). Die Bindung lässt sich dort als Job-Feld mitgeben, der Vorgänger-Chunk ist bei 6345 abgewartet.<br>Stufe 0 läuft dagegen in einer Schleife innerhalb eines `run_impl`, und `run()` drainiert die Kette (PF:8071–8072).<br>[I] Nötig sind ein Stufe-0-Run ohne Drain, der Chunks verschiedener Jobs annimmt (ChunkJob), sowie der Audit von `hand_buf_`, `single_chunk_`/`pipe_chunked_`, `ple_next`-Lookahead (PF:3470ff), `chunk_t0_` (Floor) und `kva_floor_` | 3–4 |
| **Read-Thread und Scheduler-Schleife** (ersetzt `bg_turn`/`bg_runs`) | Siehe §1, Punkte 1–5 | [B] Vorbild in P ist `read_overlapped` (G:21166–21441) mit OvGuard, Watchdog, Join, `release_gpu_waits`, Floor-Zählern und `unpin`.<br>Es läuft aber innerhalb der Request-Verarbeitung (`read_part`, G:21691–21693) und scannt nur BSTOP/BYIELD/BDROP (G:18644–18661). BGEN wartet so den ganzen Read ab.<br>Neu nötig: ein persistenter Thread neben der Hauptschleife (G:18663), der während Admissions weiterliest und nur bei exklusiver Gerätearbeit an der Chunk-Grenze anhält | 4–5 |
| **Quiesce-Protokoll in der Hauptschleife** | Jede Zeile außer BSTOP/BYIELD/BDROP drainiert in P die Gruppen | [B] G:18705–18709 `pipe_drain()`; VRAM, SAVE/RESTORE und Park-Capture (G:18752–18760).<br>[I] Pro Zeilentyp festlegen, ob der Read pausiert: RAM-Restore/Copy einer Admission, Vision/GENI-M-RoPE (G:19254–19281), VRAM, Flush. Ein Sync des Main-Threads bei laufendem Read-Thread führt zu Stall oder Watchdog | 2–3 |
| **Callbacks (`bg_bind`)** | L7 ersetzt `on_stage_chunk`/`on_chunk` komplett (L7 G:13955–13958, 13972–14040) | [B] Damit gingen in P verloren: Floor-Wait (G:14268–14274, 14290–14292), Test-Faults (G:14285) und #3350 (G:14301).<br>Neu: umhüllen statt ersetzen, mit Callbacks pro Job | 1 |
| **Gate** (Teil, der nicht vom Request abhängt, plus Teil pro Read) | `bg_gate` in L7 (G:13895–13920) fehlen Bedingungen aus P | [B] `overlap_gate` in P G:21039–21110 hat zusätzlich `pmtp` (21050), `req_imgs`/`embd_rows` (21077–21080), `co_set` (21082), Layer-Major (21084–21089) und `pipe_inflight` (21042).<br>`overlap_gate` verlangt `admit_slot>=0` und Gruppen im Drain. Das passt nicht zu Reads, die zwischen den Zeilen laufen | 0,75 |
| **Hand-off im Request-Pfad** (`bg_handoff`) | Andere Read-Pfade in P | [B] L7 G:16814–16920 hängt am Cut-Loop. In P liegen dazwischen `read_part` (G:22177), `read_part_once` (21444), `give_way` (21654), die Piece-Schleife (22002–22155) und der PIPED_CONCURRENT-Zweig (21706–21770). Das DESIGN-Dokument rechnet mit 12/30 gescheiterten Hunks.<br>[I] Dazu FG_BELOW aus ll10 (echte neue Tokens nach dem Restore) | 2–2,5 |
| **Zustandsmaschine des Slots** | `reading`/`bg_ready` gibt es in P nicht | [B] L7 BSlot G:11622–11625. Abfragen in L7: G:12796, 13338 (BSTOP), 14375, 14415 (SAVE/RESTORE), 15004 (NaN `bg_drop_all`).<br>Diese Stellen in P neu finden und ergänzen, dazu `bg_drop`/`bg_events` (L7 G:13752–13828) | 1,5 |
| **Server** (N=4 BGEN-Tickets im Zustand „reading“, `bg=`, BREAD/BPP/BREADY/BRDONE, Priorität beim Abschluss) | Der Produktions-Server ist ein anderer Stand | [B] L7 serve/server.py hat 7.875 Zeilen (SERVER_READS ab Z. 322–335, BREAD-Parse 1393).<br>Der Produktions-Server 07322ee1 im Worktree Strata/ hat 11.888 Zeilen, mit YIELD_BY_EST (Z. 446–470, 2705–2890) und `_yield_park_pick`. Keiner der ll7-Server-Commits ist enthalten | 3–4 |
| **Tests und A/B** | — | Shuffle-Test über ≥3 Seeds, `SLOT_PARK_VERIFY`/`ovkv_ident`, Paritätssatz #88, Benches w5/R3/agentic, nur auf :8091 | 2–3 |

### 4. Konflikte (P hat etwas, das L7 fehlt)

| P-Feature | P-Stelle | L7-Gegenstelle | Konflikt |
|---|---|---|---|
| Decode-Floor (Pacing) | G:388–405 Env, G:13903–13915 Atomics, G:14207–14274 `overlap_floor_wait`, G:21260–21280 `dec_slots_now`, PF:3533 `chunk_t0_` | L7 hat keinen Floor (0 Treffer für `decode_floor`); `bg_bind` überschreibt `on_stage_chunk` (L7 G:13972ff) | [B] Der Floor hängt an `ov_reading` und einem einzelnen `ov_read_t0`, also an einem Read. [I] Bei N Reads braucht es Busy-Zeit pro Job oder ein gemeinsames Stufe-0-Budget. Laut P0 ist der Floor ohnehin der falsche Hebel; ersetzen statt portieren |
| BDROP / verwaiste Parks | G:15704 INFO, G:18609–18640, RY:89–148 `drop_park` | L7 `bg_drop` G:13752–13769 (eigene Aufräumlogik) | [B] `drop_park` greift nur bei `!active && partial` (RY:118–130). Ein L7-Read setzt `partial=false, reading=true` und ab BREADY `partial=true, bg_ready=true` (L7 G:13786–13793). BDROP könnte also einen fertigen, noch nicht abgeholten Hintergrund-Read verwerfen [I]. Die Semantik muss vereinheitlicht werden, inklusive `take_drops` vor BYIELD (G:18629–18640) |
| Slot-Park / Park-Capture | G:16307 `park_slot`; `park_capture_drop` G:18753; SlotPark G:16829ff | L7 hat `slot_park_on`, aber kein `park_capture_drop` (0 Treffer) | [I] Der Hand-off muss vor dem Binden `park_slot(pk)` aufrufen und laufende Captures dieses Slots abwarten (wie `give_way` G:21662) |
| PARK_BORROW | Env G:689–698; Request G:19729–19736 | fehlt in L7 (0 Treffer) | [I] Ein geborgter Spender-Slot oder Park-Eintrag darf kein Read-Ziel werden. Die Logik zum Restaurieren des Präfixes muss vor dem Hand-off feststehen |
| 0.2.12-Piece-Pfad / PIPED_CONCURRENT | G:21706–21770 (PIPED_CONCURRENT), G:22002–22155 (Pieces), G:21691–21693 (Overlap-Weiche) | L7 hängt an einem einzigen Cut-Loop (G:16913) | [B] Drei mögliche Pfade für den Read. In Produktion ist nur der Overlap-Pfad aktiv [B, Config]. [I] Hand-off nur im Overlap-Zweig erlauben, die anderen Pfade ablehnen |
| `read_overlapped` / `overlap_gate` | G:21039–21441 | `bg_gate`/`bg_turn` L7 G:13895, 14088 | [B] Doppelte Logik: zwei Read-Threads, die sich `sp`, `ov_active`, `ov_reading` und `ov_yield_slot` teilen würden. [I] Zusammenführen: `read_overlapped` wird der Sonderfall „ein Read, Main-Sitzung“ des neuen Read-Threads |
| `--prefill-pipe` PromptPlan | G:20910, 21484 `seg_plan` | fehlt in L7 | [B] `ReadCtx.chunk` ist ein fester Chunk aus `sp.chunk()` (L7 G:16881) und kennt kein `force_chunk(plan)` (P G:21309). In Produktion nicht gesetzt, aber die Exaktheit hängt daran, falls es aktiviert wird |
| KVA, DFlash2-Taps | PF:3384–3397, 3550; G:21431 `kva_floors` | fehlt | [I] Bei gebundener Sitzung ablehnen |
| Vision / M-RoPE-Slots | G:15768 `mrope_identity`, G:16017, 16137–16166 `slot_mrope_img` | L7 `bg_mrope_identity` G:13830–13849: `cudaDeviceSynchronize` und `cudaMemcpy` | [B] In Produktion laufen `--vision` und MROPE_SLOTS. Ein Device-Sync im Main-Thread neben dem Read-Thread ist nicht erlaubt. [I] Bei Slot-Regionen `region-0 identity` nicht erzwingen, sondern die Region des Park-Slots prüfen |
| Spec-Lanes (Produktion: 4) | G:21047–21048 `lanes_live`/`lanes_hold_now` | L7 G:13897–13898 identisch | [B] Kein Codekonflikt. Aber solange Reads laufen, fallen die Lanes weg (Risiko 6 im DESIGN) |
| Draft-K/V (SPLIT_MTP_BATCH=1) | `on_chunk` der letzten Stage G:14266–14275 | L7 G:13993 „No draft K/V“ | [B] Kostet nur Draft-Qualität nach dem Abschluss, die Tokens bleiben exakt |

### 5. Aufwand und Empfehlung

**Aufwand**
- Summe: **~21–28 Agenten-Tage**.
  - Davon Engine ~16–21 Tage, Server 3–4 Tage, Tests 2–3 Tage.
- Das liegt im Rahmen von P3+P4 im DESIGN-Dokument (13–18 Tage) plus Server-Anteil, eher am oberen Ende. Grund ist die Drift: 3.829 Commits, alle Engine-Hunks scheitern.
- Echte Wiederverwendung ist nur in zwei Header-Dateien mit Tests (~2 Tage Wert) und als Vorlage für Zustand und Abschluss.
  - Die gesamte Ablaufsteuerung aus L7 (`bg_turn`, `bg_runs`, `quiesce`) sollte nicht portiert werden. Das ist genau der Teil, der #97 verursacht hat.

**Empfohlene Reihenfolge** [I]
1. `bind_session` + Bindung pro Chunk über den Hand-off + Paritätstest (P3-Kern, ~4–5 Tage).
2. `read_sched.hpp` und `read_plan.hpp` übernehmen und gegen `checkpoint_at` in P neu verifizieren (~2 Tage).
3. Persistenter Read-Thread mit selektivem Quiesce und Planung nach Stufe-0-Budget (ersetzt den Floor) (~7–9 Tage).
4. Server (~3–4 Tage).

Jede Stufe hinter einem eigenen Env-Schalter, A/B nur auf 127.0.0.1:8091.

**Ungeprüft:**
- Exaktheit bei Sitzungswechsel pro Chunk ohne Drain. #97 hat Exaktheit nur mit Drain pro Run gezeigt.
- RAM für bis zu 4 Checkpoint-Listen.
- Unter Last ist nicht geprüft, ob die Slot-Sitzungen unter KVS mit der Main-Sitzung deckungsgleich sind.

**Relevante Dateien:**
- /media/raid0/StrataQ38FN/Strata-212q50-p1pace/src/program/generate.cpp
- /media/raid0/StrataQ38FN/Strata-212q50-p1pace/src/prefill/prefill.cpp
- /media/raid0/StrataQ38FN/Strata-212q50-p1pace/include/strata/program/read_yield.hpp
- /media/raid0/StrataQ38FN/Strata-ll7-reads2/include/strata/program/read_sched.hpp
- /media/raid0/StrataQ38FN/Strata-ll7-reads2/include/strata/program/read_plan.hpp
- /media/raid0/StrataQ38FN/Strata-ll7-reads2/src/program/generate.cpp
- /media/raid0/StrataQ38FN/Strata-ll10-borrow/src/program/generate.cpp (FG_BELOW)
- /media/raid0/StrataQ38FN/linux/TESTLOG.md (Zeilen 128–129)
- /media/raid0/StrataQ38FN/linux/configs/production.json
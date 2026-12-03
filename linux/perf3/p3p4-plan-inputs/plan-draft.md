# Umsetzungsplan P3/P4: Reads im Slot, bis zu 4 parallel, auf der p1pace-Engine

Grundlage: der Worktree `/media/raid0/StrataQ38FN/Strata-212q50-p1pace` @0783b1fc. Ich habe nur gelesen, nichts geändert, gebaut oder gestartet.

**Kürzel:** G = src/program/generate.cpp, P = src/prefill/prefill.cpp, PH = include/strata/prefill/prefill.hpp, RY = include/strata/program/read_yield.hpp, V = src/core/verify.cpp, L7 = Strata-ll7-reads2 @063af1fd.

**Kennzeichnung:** [B] = im Code gelesen, [I] = gefolgert oder Modell, [M] = gemessen (P0, decide, decide2).

**Selbst nachgeprüft:**
- P:3365-3369: `run_impl` nimmt `ss = *m.ss`, `force_chunk_` gilt nur für diesen einen Lauf.
- P:3427: `prev` kommt aus `ss.ple_prev`.
- P:3440-3447: Raster `C`, `single_chunk`, `pipe_chunked`.
- P:3521-3533: Stop- und Yield-Prüfung nur in Stage 0, bei c0>0.
- P:6344-6371: Übergabe pro Chunk, Job-Felder werden in die Member des Nachfolgers geschrieben.
- P:8070-8073: `cuda_err_` wird für die ganze Kette zurückgesetzt, danach `drain_pipeline`.
- P:1309-1313: `take_stage` bemisst den Staging-Pool nach `m.ss`.
- P:3328-3343: `overlap_safe` prüft die Init-Sitzung.
- G:16801-16805: `parks()` nimmt `admit_slot` aus.
- G:12121-12127: PRIO gilt als an, wenn ungesetzt.
- G:7488-7514: Slot-Sitzungen entstehen mit derselben `session_init(g, o.max_context, K, …, lo, hi)`.
- G:12968-12977: die PLE-Verdrahtung gibt es nur für Lane-Slots.
- G:7282: `ss.ple.hist` wird nur für die Main-Sitzung gesetzt.
- src/core/layer.cpp:917-931: Jede `QsaState` mit `mode != 0` bekommt ihre **eigene** gepinnte Host-K/V-Kopie. Damit ist die offene Frage C.2/F.1 aus dem Read-Path-Bericht zur Hälfte beantwortet: Slot-Sitzungen haben eigene Host-Kopien. Der Staging-Pool gehört aber dem Impl und ist nach der Init-Sitzung bemessen.

---

## 0. Vorab: was 4+8 physikalisch bringen kann

- **Durchsatz.** Das Erhaltungsmodell aus dem Stage-0-Bericht [M] lautet: x_r + u·x_d ≈ 0,95-1,04.
  - „In Summe nahe 100 %“ ist damit **heute schon erreicht**.
  - Vier parallele Reads bringen nicht mehr Prompt-Tokens pro Sekunde als einer. Gemessen: 4 kalte 60K-Reads kommen zusammen auf 5651-5742 tok/s, ein einzelner Read auf 5320-5445.
- **Wo P3/P4 gewinnen:** nur bei der **Latenz-Verteilung**, gemessen von Ankunft bis Fertigstellung.
  1. SRPT, also kurze Reads zuerst: Ø-Fertigstellung im Rechenbeispiel 12,1 s statt 16,7 s (Round-Robin) bzw. 25,2 s (FIFO) [I].
  2. Wegfall der Park/Resume-Kopien, ~1,2 s bei 80K laut Design-Dokument.
  3. Wegfall des Drains an Read-Grenzen, ~0,2 s pro Grenze [I]. Spürbar vor allem bei 4-15K-Reads (Effizienz 73-91 %).
- **Gegen das heutige BY_EST ist der Gewinn klein.** Warmer 15K-Read neben einem 55K-Read: TTFT heute 1,33 s (#108).
- **Konsequenz:** Schritt S0 (messen) entscheidet, ob P4 den Aufwand rechtfertigt. Er wird ausdrücklich **vor** dem Code gemacht.
- **Offene Entscheidung von dir:** „heutige oder künftige Last“. Der Plan ist so geschnitten, dass die Stage-0-Arbitrierung (S1, S8) unabhängig von P3/P4 vorgezogen werden kann.

---

## 1. Wo die Berichte sich widersprechen, und meine Entscheidung

| # | Streitpunkt | Positionen | Entscheidung und Grund |
|---|---|---|---|
| 1 | Bindung der Session pro Run oder pro Chunk | Read-Path: pro Run reicht (C.1). Impl-State und Port: ohne Drain nur pro Chunk mit ChunkJob | **P3 und P4a pro Run** (Bind vor `sp.run`, Unbind danach). Das ist exakt belegt: L7 #97 ergab 24/24, 61/61, 48/48, 32/32 identisch, weil `run()` drainiert (P:8072). **P4b (ChunkJob ohne Drain) nur, wenn S0/S6 zeigen, dass der Drain mehr als ~3 % kostet.** Grund: P4b braucht ~10 Zustandsstellen pro Job (Impl-Audit §2C), das Risiko steht gegen ~0,2 s pro Read-Grenze |
| 2 | Decode-Arbitrierung auf Stage 0 | Design-Dokument P1: Floor/Pacing. Stage-0-Bericht: Floor verwerfen, PRIO1 plus Layer-Token-Bucket | **Floor bleibt aus** (DF, G:14207ff, nicht portieren, in P4 nicht auf N Reads erweitern). Begründung [M]: Wechselkurs ~0,6 gegen 1,4-1,85 bei PRIO1, und c fällt auf 0,81-0,88. **Stufe 1 = PRIO1, Stufe 2 = Event-Gate an P:4099** |
| 3 | Reihenfolge der Reads | Design: RR oder SRPT. Stage-0: SRPT mit Aging | **SRPT + `max_wait`-Aging + Hintergrundklasse `max_tokens≤1`**. Quantum = ganze Chunks im eigenen Raster des Reads, Abrechnung in Stage-0-ms statt in Chunks. Grund: Bei gleich langen Reads macht RR den Mittelwert schlechter (#106) |
| 4 | Quiesce-Protokoll | Read-Path: in P3 nicht nötig. Port: 2-3 Tage | Beides stimmt. **P3 braucht keins** (der Main-Thread besitzt den Request weiter). **P4 braucht es** (S5) |
| 5 | Offene Frage: Staging-Pool an `m.ss` gebunden? | Read-Path: offen. Impl-State: Größe kommt von `m.ss`, passt bei gleichem Carve | Nachgeprüft: Der Pool gehört dem Impl (P:1309-1335), Host-Kopien gehören der QsaState (layer.cpp:917-931). **Lösung:** Bei `bind_session` die Geometrie gegen `m.ss` prüfen und bei Abweichung ablehnen (Fallback auf den Main-Pfad). Kein zweiter Pool |
| 6 | Abschluss eines Reads | Read-Path E.3: BREADY → Server sendet `BGEN yslot=` erneut. Alternative: Engine schließt selbst ab | **BREADY + erneuter BGEN mit yslot**. Grund: Das nutzt den bewiesen exakten Resume-Pfad (`pin_slot` RY:73, G:19619-19632). Der Server-Parser bleibt fast unverändert |
| 7 | Was aus L7 portieren | Port: nur Header plus Vorlagen, `bg_turn`/`quiesce` nicht. Design: `read_overlapped`-Muster | Einig. **Übernommen werden `read_sched.hpp`, `read_plan.hpp` mit Tests, die Pad-Schutzzeile, `bg_kvs_check` und das Gleichheitsprüfungsmuster. Neu geschrieben werden Thread, Quiesce, Callbacks und Server-Logik** |
| 8 | Aufwand | Design: P3+P4 = 13-18 Tage. Port: 21-28 Tage | **~24-30 Tage inkl. Messen und Server** (Tabelle §5). Die Drift (3.829 Commits, alle Engine-Hunks scheitern) spricht für den oberen Wert |
| 9 | Vision und M-RoPE im Slot | Impl-State: ein Bild-Read im Slot rotiert falsch [I]. Port: L7 macht Device-Sync | **Reads im Slot nur für Text.** `overlap_gate` lehnt Bilder schon ab (G:21077-21080 laut Port-Bericht). Bild-Reads laufen weiter über den heutigen Main-Pfad |

---

## 2. Der Stage-0-Mechanismus: drei Regler, ein Schiedsrichter

Stage 0 auf GPU0 ist die gemeinsame Ressource. Alle drei Regler schalten nur die Reihenfolge der Launches oder GPU-seitige Waits und ändern **keine Kernel-Eingaben**. Für PRIO ist das gemessen identisch (d1/d2: PRIO1 und PRIO1S sind fixed + conc PASS), für das Gate gilt es per Konstruktion.

1. **Stream-Priorität (statisch, S1).**
   - `STRATA_PIPE_OVERLAP_PRIO=1` setzt `cs_` der Verifier auf `prio_hi` (G:12121-12127, G:12304/12402 → V:1267-1280).
   - Damit liegt der Betriebspunkt bei x_d≈0,50, x_r≈0,685 [M].
2. **Read gegen Read, auf Chunk-Ebene (S5/S6).**
   - Ein `ReadArbiter` im Read-Thread wählt vor jedem Stage-0-Chunk den Read nach SRPT/Aging.
   - Er rechnet jedem Read die Stage-0-Busy-Zeit seines Chunks zu: `chunk_t0_` (P:3533) bis zur Übergabe.
   - Gewechselt wird nur an `pos_ok`-Grenzen (RY:39-44). Das ganze Chunk-Raster bleibt pro Read fest.
3. **Read gegen Decode, auf Layer-Ebene (S8, optional).**
   - Token-Bucket am Kopf der Layer-Schleife von Stage 0 (P:4099).
   - Der Verifier legt pro Stage „Fenster in Flug + Done-Event“ offen, aufgezeichnet direkt nach `cudaGraphLaunch` (V:5142-5145).
   - Hat Decode Guthaben (Anteil f_d, wächst nur solange Slots dekodieren), macht der Prompt-Stream `cudaStreamWaitEvent` auf dieses Event. **Nie ein Host-Sync.**
   - Der Read-Thread bedient nie Host-Flags des Decodes (PLE-Flag in `batch_serve`, V:5163-5168). Das verhindert Deadlocks.

**Ein gemeinsamer Zähler.** Der Arbiter führt ein Stage-0-Budget pro Sekunde: f_d für Decode (wirksam über 1 und 3) und 1−f_d für Reads, verteilt nach 2. Der Floor (DF, G:14207-14274) bleibt im Code, aber aus und wird für N Reads nicht erweitert, weil er an einem einzigen `ov_read_t0` hängt.

---

## 3. Vor dem ersten Code messen (S0, ~1,5 Agenten-Tage, nur :8091)

GPU-Fenster vorher mit der Docs/Bench-Session absprechen. Nicht über 23:00 messen (Power-Limit 280 W). Die Produktion danach wiederherstellen.

1. **nsys mit Split 12,25,37** (P0 lief noch mit 14,26,37):
   - Busy pro Stage für Prefill allein, Decode allein und beide zusammen.
   - Welche Stage ist jetzt Engpass, G0 oder G1?
   - Wie groß ist u für 8 Slots in 4 Gruppen der Breite 2?
2. **Erhaltungsgerade an 3-4 Punkten** (PRIO 0/1, F25/F50), mit Wiederholung, damit c und u belastbar werden.
3. **Read-Grenzen heute im agentischen Mix (4-30K neue Tokens):**
   - Leerlauf von GPU0-3 an Read- und Segmentgrenzen (Drain) messen.
   - Die Kosten der Park/Resume-Kopien ermitteln: `copy_to_slot` G:20895 und G:24125, `copy_from_slot` G:19900, jeweils mit Device-Sync auf 4 GPUs (G:16087-16125).
   - Den Effekt von `PIPE_OVERLAP_MIN=8192` zeigen (kurze Reads laufen seriell).
   - **Wichtigste Zahl:** der Anteil von Kopie plus Drain an der Latenz Ankunft bis Fertigstellung, Mittelwert und p95, auf Genesis-Traces.
4. **Pfadprüfung:** Nimmt Prod den Pfad mit Per-Layer-Host-Sync (P:4914-4981)? Davon hängt ab, ob das S8-Gate rechtzeitig greift. Die ~15 Syncs pro Chunk sind gemessen [M].
5. **Baseline-Latenzen** für den späteren Vergleich: `bench_agentic`/`multiturn` 16×3, R3, w5 („1×170K kalt + 3×20-60K + 8 Decoder + Kurze“), Genesis-Traces. Werte: Mittelwert und p95 pro Request, Read-Rate, Decode-Anteil x_d.

**Abbruchkriterium.** Liegt der Anteil Kopie + Drain + Warten-auf-Yield unter ~10 % der p95-Latenz, lohnt P4 nicht. Dann bleibt es bei S1 + S8 und optional P3.

---

## 4. Die Schritte

Alle Engine-Schalter stehen per Default aus. Mit „aus“ ist der Code bitgleich zu heute; geprüft wird das mit bt16 + compare_replies gegen PROD.

**Rollback** ist bei allen Schritten gleich: Env-Variable entfernen und den Server auf :8091 neu starten. Die Produktion wird nie angefasst; ein Deploy gibt es nur nach „deploy ja“ über das deploy-perf3-Muster mit `--rollback`.

**Achtung Tier-Fingerprint:** Jede neue `STRATA_*`-Variable in Prod und jedes neue Binary startet den SSD-Tier kalt. Deploys deshalb bündeln.

### S1 — Stage-0-Stufe 1: PRIO1 + Server-Fix für #109 (0,5-1 Tag)

- **Engine:** keine Codeänderung, nur `STRATA_PIPE_OVERLAP_PRIO=1` (Code-Default, G:12121-12127).
- **Server (Strata @07322ee1, serve/server.py):** Ein Read, der über `max_wait` zugelassen wurde, darf nicht sofort wieder per BYIELD geparkt werden. Laut Stage-0-Bericht ist das die Ursache für PRIO1S mt 16×3 mit 111 s Wall und p95 96 s.
  - Regel: Ein über `max_wait` zugelassener Read bekommt eine Mindestlaufzeit oder Mindest-Chunkzahl, bevor `_yield_park_pick` ihn wieder wählen darf (im YIELD_BY_EST-Block Z. 2705-2890 [laut Port-Bericht]).
  - Server-Env `STRATA_YIELD_MIN_RUN_MS`, Default 0 = heute.
- **Exaktheit:** bt16 16/16 und compare_replies identisch. Für PRIO ist das schon gemessen [M].
- **Messung auf :8091:** mt 16×3, agentic, w5.
- **Bestanden, wenn:**
  - p95 ≤ PROD und Mittelwert ≤ PROD;
  - x_d ≥ 0,45 neben einem langen Read;
  - Read-Rate ≥ 0,65× solo.
- **Rollback:** `PRIO=0`, Server-Env auf 0.

### S2 — `Prefill::bind_session` (P3a, 1,5-2 Tage; Vorlage L7 7b731a76, neu geschrieben)

Die L7-Hunks lassen sich nicht anwenden (PH:166, P:2294).

**PH:**
- `void bind_session(core::SessionState* ss)` pro Stage plus Member `bind_ss_`.
- Darf nur gesetzt werden, solange kein Run läuft. Das wird geprüft, nicht nur kommentiert.

**P, `run_impl`:**
- P:3369: `ss = bind_ss_ ? *bind_ss_ : *m.ss`.
- **PLE-Gewichte, Tabelle und Konstanten immer aus `m.ss->ple`:** P:3481, 3489 (`gather_raw_iq4nl`, PLE_COMPACT, das kennt L7 nicht), 3494, 4126.
- **PLE-Historie aus der gebundenen `ss.ple_hist`:** P:4154, 4167, 4170.
  - Grund: Slot-Sitzungen haben `ple` nur auf Lane-Slots verdrahtet (G:12972-12977).
  - Vorlage in P selbst: `run_multi` (P:6928-6932, 7614-7630).
- `ple_prev`: P:3427 und P:6428-6429 gehen schon über `ss` und laufen damit automatisch mit.

**Geometrieprüfung beim Binden** (Muster L7 `bg_handoff` G:16835-16852):
- `max_cells`, `kv_mode`, `n_pages`, `layer_lo/hi`, `gdn_ord0`, `qsa_ord0` und `kv_hybrid`/`q4`/`int8` müssen zu `m.ss` passen, sonst passen Staging-Pool (P:1309-1335) und `ident_table` nicht.
- Bei Abweichung: Bind ablehnen, der Aufrufer fällt auf den heutigen Pfad zurück.

**`overlap_safe` (P:3320-3345):** prüft zusätzlich die gebundene Sitzung (P:3328). Abgelehnt wird bei gebundener Sitzung außerdem:
- KVA (P:3384-3397, `kva_floor_`);
- DFlash2-Taps;
- Layer-Major;
- Stage-Helper (das lehnt `overlap_safe` schon ab, P:3325);
- CPU-Anteil (P:3326);
- `embd_rows` ungleich 0, also Bilder.

**Test-Hook** `STRATA_PREFILL_BIND_TEST=1`, nur im Testpfad:
- Ein Read läuft einmal in die Main-Sitzung und einmal in die Slot-Sitzung `bslot_ss[k][s]`.
- Danach Byte-Vergleich von GDN-State, QSA-K/V (Gerät und Host-Kopie), Indexer, `ple_prev` und PLE-Historie, für jede Stage.
- Kein Produktionspfad ändert sich.

**Exaktheit:** Byte-Gleichheit der Sitzungsbilder bei 3 Längen (4K, 30K, 100K über 28.672, also mit Host-Streaming) und 2 Startpositionen (Resume ab Checkpoint).

**Messung:** nur Korrektheit, keine Perf-Kriterien. bt16 mit Schalter aus bleibt identisch.

### S3 — P3b: ein Read läuft in seinem Top-Row-Slot, Abschluss seriell (3-4 Tage, neu)

Env `STRATA_READ_IN_SLOT=1`.

**Zielslot:**
- Der Top-Row-Slot der Admission (`slot_pad_safe` RY:53) oder der `yslot` des Servers.
- Die Quelle wird direkt in `bslot_ss[k][ys]` gemountet: RAM-Restore (G:20066-20109) bzw. Checkpoint-Mount (~G:20262) mit der Slot-Sitzung als Ziel.
- Gibt der Restore-Pfad das nicht her: Fallback `copy_to_slot(prefix)`, also heutiger Kopieraufwand, und Messung, ob es lohnt.
- Ist `yield_pin == ys`, entfällt `copy_from_slot` (G:19900).

**Schutz:**
- Neues Flag `bs[ys].reading`.
- In `ov_layout::parks()` die Ausnahme `b != admit_slot` (G:16804) für lesende Slots aufheben. **Ohne diese Änderung wird der Slot korrumpiert.**
- Die Pad-Zeilen G:17625-17637 überspringen lesende Slots.
- Pad-Schutz aus L7 G:12284 portieren (Einzeiler).
- `overlap_kvs_check` (G:20987-21024) prüft den lesenden Slot gegen die übrigen Slots und gegen Main. Muster: L7 `bg_kvs_check` G:13863-13893.

**Callbacks:**
- `on_stage_chunk` speichert die Checkpoint-Teile aus der **gebundenen** Sitzung statt aus `stage_ss` = Main (G:14277-14316).
- E-9-Draft-K/V in `on_chunk` (G:14130-14147) darf weiter in den Main-Drafter schreiben, weil der Abschluss über Main läuft.
- Floor-Wait, Test-Faults und #3350 (G:14268-14301) bleiben unverändert. Die Callbacks werden **umhüllt, nicht ersetzt**: L7 hat sie ersetzt.

**BYIELD:** stoppt an der Chunk-Grenze und markiert `partial` im Slot. `copy_to_slot` in `park_yield` (G:20895) entfällt.

**Abschluss D2:**
- `copy_from_slot(ys)`, dann Tail-Fenster und erstes Token auf `ver`, dann `copy_to_slot(admit)` wie heute (G:24120-24125).
- Ehrliche Rechnung: Ein Read ohne Yield zahlt eine Kopie mehr. P3 allein lohnt nur bei häufigen Yields (Zahl aus S0.3).
- BDROP und `drop_park` (RY:118-130) gelten nur für `!active && partial`. `reading` muss dort explizit ausgeschlossen werden.

**Exaktheit:**
- #88-Satz (45 Anfragen): Tokens, RESUME-Zeilen und Checkpoint-Bilder byte-gleich zum Read über Main.
- `SLOT_PARK_VERIFY` und `ovkv_ident` an.
- bt16, compare_replies.
- Yield-Fall: Ein Read, der zweimal gelbt und wieder aufgenommen wird, ist identisch zum durchgelaufenen Read.

**Messung:**
- Read-Rate ≥ 98 % von PROD.
- Latenz des wieder aufgenommenen Reads um mindestens die gemessene Park/Resume-Kopie besser (Ziel ~1 s bei 80K).
- Agentic und mt 16×3: Mittelwert und p95 ≤ PROD.

**Rollback:** Env aus.

### S4 — ReadCtx-Refactor ohne Verhaltensänderung (1,5 Tage, neu nach Muster L7 G:12225-12249)

**Was umzieht:** Alle `&`-Captures des Request-Scopes, die ein Read braucht, kommen in ein `struct ReadCtx`:
- `ids`/`cur`, `checks`, `pp_next_check`, `pp_tail_saved`, `part_at`, `part_next`, `part_mu`;
- `seg_plan`/`resume_plan`, Yield-Carry, `yielded_at`;
- Beat, Stop;
- das feste Raster `C`/`single`/`planned` (aus `force_chunk_` bzw. `plan_chunk` unter `g_pipe_req` des Reads, P:2789-2851);
- Tokens-Puffer mit Lebensdauer bis nach dem letzten Chunk der letzten Stage (P:6354/6362 halten den Zeiger fest).

**Betroffene Stellen:** G:13876, 13926, 13950 (`checkpoint_at`), 14121-14316, 20355-20378, 21166-21443.

**`read_plan.hpp` (L7 4922a95f):**
- Übernehmen und gegen `checkpoint_at` in P verifizieren: CKPT_POOL, MSG_CKPT_TAIL, GIVEBACK_CHECKS, SLOT_CHAIN_REUSE, #3350.
- Die Cut-Liste ist identisch (P G:22316-22319 ↔ L7 G:16776-16778).
- `--prefill-pipe`/PromptPlan (G:20910, 21484) kennt L7 nicht. In Prod ist es nicht gesetzt; der Read im Slot lehnt es ab.

**Exaktheit:** reiner Refactor, deshalb kein Schalter. Byte-gleiche Checkpoints im #88-Satz, bt16, Host-Unit-Tests von read_plan.

**Messung:** Kontrolllauf agentic ±1 %.

### S5 — Persistenter Read-Thread, N=1, Admissions laufen während des Reads weiter (P4-Kern, 5-6 Tage, neu)

Env `STRATA_READS_N=1|2|3|4`; ungesetzt = heute.

Das ist die eigentliche strukturelle Änderung. Heute läuft BGEN bis BADM inline in der Hauptschleife (G:18779 bis ~G:24240), deshalb gibt es nur einen Read.

**Aufteilung des Request-Blocks in drei Phasen:**
1. **Admission** (Main, exklusiv): Quelle suchen, Restore in den Slot (S3), `RESUME`. Danach gibt die Engine sofort `BREAD <slot> <at>` aus und kehrt in die Hauptschleife zurück.
2. **Read-Thread** (ReadCtx): ein langlebiger Thread nach dem Muster `read_overlapped` (G:21166-21443) mit OvGuard, Watchdog pro ReadCtx (`ov_read_beat` wird pro Read geführt), Join und `release_gpu_waits`.
3. **Abschluss** (Main, exklusiv): bei `BREADY` über den Pfad aus S3/D2.

**Zusammenführung:** `read_overlapped` wird der Sonderfall „ein Read, Main-Sitzung“ desselben Threads. Keine zwei Read-Threads, die sich `sp`, `ov_active` und `ov_yield_slot` teilen.

**Selektives Quiesce:** Der Read hält an der nächsten Chunk-Grenze (`should_yield`, P:3529, exakt) **nur** vor exklusiver Gerätearbeit im Main-Thread:
- Restore oder Kopie einer Admission: `direct_slot_copy` mit `sync_all` (G:16087-16125), Restore-Sync G:20109;
- Vision/GENI (G:19347-19360, blockierendes `cudaMemcpy`);
- `ensure_batch_layouts` und jede Capture, Malloc oder Free (Grund G:21108-21112);
- `adapt_tick`/`apply_pending` (G:18772, 17655);
- `nan_flush` (G:19486);
- VRAM, SAVE/RESTORE (G:18752-18768);
- Abschluss-Fenster auf `ver`.

**Kein Quiesce bei:** BSTOP, BYIELD, BDROP und Bookkeeping ohne Gerätezugriff (G:18644-18664, 18688, 18735).

**Ersetzen statt anhalten (später, eigener Unterschritt):** `cudaDeviceSynchronize` in den Kopierpfaden durch Stream/Event-Syncs ersetzen, damit Admissions nicht hinter gequeueten Read-Kerneln stehen. Bis dahin bleibt es beim Quiesce.

**Startup:** Alle Layouts mit Gruppenbreite ≤2 beim Start capturen (~22 MiB, Design §3), damit beside reads nie gecaptured werden muss. `set_no_capture(true)` (G:21141, V:4719) gilt, solange irgendein Read aktiv ist.

**Gate:** Den requestunabhängigen Teil von `overlap_gate` (G:21039-21110) abtrennen (Experten eingefroren, keine Lanes, kein pmtp, kein Peer, keine Foresight, `ar_live`). Der Teil pro Read bleibt (Länge ≥ `PIPE_OVERLAP_MIN`, kein Bild, `kvs_check`). Die `admit_slot>=0`-Bedingung entfällt für den Thread.

**STOP:** Der globale `stop_req` (G:15424/15441) gilt nur noch für Solo- und Abschlussphase. Für lesende Slots: `BSTOP <slot>` bricht die ReadCtx ab.

**Fehler:** `BRERR <slot> <why>` statt ERR. Ein CUDA-Fault beendet weiter die Engine (G:21374-21383).

**Server, minimal für N=1:** BREAD gibt den `ctl`-Lock frei (server.py:1621 [laut Report]). BPP ersetzt PP für den Slot, BREADY löst den erneuten `BGEN yslot=` aus.

**Exaktheit:**
- #88-Satz.
- Neuer Test `STRATA_READS_TEST_SHUFFLE` (Seeds ≥3): Admissions und Abschlüsse kommen zufällig verzögert, während ein Read läuft. Antworten und Checkpoints bleiben identisch.
- bt16, compare_replies, R3.

**Messung:**
- agentic, mt 16×3, Genesis-Traces.
- **Bestanden, wenn:** Eine Admission, die während eines langen Reads ankommt, wartet nicht mehr auf dessen Ende. Kurze Requests (≤4K neu) neben einem 170K-Read: TTFT < 1,5 s.
- p95 ≤ PROD, Wall ≤ PROD +2 %, Read-Rate ≥ 0,95× PROD-Overlap.

**Rollback:** `READS_N` ungesetzt.

### S6 — N bis 4 mit ReadArbiter, Wechsel mit Drain (P4a, 3 Tage; `read_sched.hpp` aus L7 f6f2a9c6 portiert + erweitert)

**Scheduler:**
- `read_sched.hpp` (76 Zeilen, SRPT, `max_wait`, `reads_limit`=1 pro Gruppe, `may_read`, braucht RY:55 `slot_pad_safe`) übernehmen.
- Erweitern um die Hintergrundklasse `max_tokens≤1` und um die Abrechnung in Stage-0-ms statt in Chunks (§2, Regler 2).

**Ablauf:**
- Ein Thread, mehrere ReadCtx.
- Read A läuft k Chunks bzw. q ms Stage-0-Budget, dann `should_yield` an einer `pos_ok`-Grenze. `run()` drainiert (P:8072), dann wird B gebunden.
- Quantum per `STRATA_READS_QUANTUM_MS`; Startwert ~500 ms ≈ 6 Chunks, um den Drain zu amortisieren.

**Pro Read:** `cuda_err_`-Reset (P:8070) und `yielded_at_`/`stopped_at_` werden vom Aufrufer zwischen Runs gerettet. Das ist unkritisch, weil sie pro Run gelten.

**Server (3-4 Tage, parallel zu S5/S6):**
- N=4 BGEN-Tickets im Zustand „reading“.
- Top-Row-Reservierung auf Basis von `_yield_park_pick`: höchstens 1 Read pro Gruppe, eine Gruppe mit Read dekodiert mit Breite ≤2.
- Admission nach den echten neuen Tokens nach RAM-Restore (Blindheit #96; FG_BELOW aus ll10 G:269-274).
- Parser für BREAD/BPP/BREADY/BRERR.
- BSTOP pro Slot.
- BYIELD nur noch für den Fallback mit einem Read.
- BDROP bleibt.
- Vorhandene Teile: Strata-srv-1106 22f4781f, 88b798ac; L7 99602e75, c87b2d7b, d9e25df3. Der Prod-Server ist ein anderer Stand, deshalb wird neu geschrieben.

**Exaktheit:** Shuffle-Test mit 4 gleichzeitigen Reads, ≥3 Seeds. Alle Antworten und Checkpoints sind identisch zu solo.

**Messung:** w5 (4 kalte Reads + 8 Decoder + Kurze), 170K + 3×20K, agentic, mt 16×3. **Bestanden, wenn:**
- verschachtelte BPP-Zeilen; jeder Read ≥ 0,8× Gesamtrate/N, wenn alle gleich priorisiert sind (#97: 24 %);
- SRPT-Fall: Ø-Fertigstellung ≥ 20 % besser als BY_EST;
- p95 ≤ PROD (#97: +62 %);
- Wall ≤ PROD +2 %;
- x_d ≥ Wert aus S1;
- Summe der Read-Raten ≥ 0,95× eines Reads allein bei gleicher PRIO (Erhaltung).

**Rollback:** `READS_N=1`.

### S7 — Wechsel ohne Drain, ChunkJob (P4b, 3-4 Tage, neu; nur wenn S0.3/S6 einen Drain-Verlust > 3 % zeigen)

**Neue Strukturen:**
- `ReadJob` (ReadCtx-Teil im Prefill): `stage_ss[n_stages]`, Tokens, `pos0`/`n`, Raster, PLE-Lookahead-Zustand, `prev[2]`, Callback-Closures, Ergebnis-Slots (`yielded_at`, `stopped_at`, `kva_floor`, `cuda_err`, Stats-Delta).
- `ChunkJob{read*, c0, T, p0, ss_for_stage, hand_in/hand_ev/hand_pieces, last_of_read}`.

**Änderungen:**
- Übergabe P:6347-6351: Die Member `hand_in_`, `single_chunk_`, `pipe_chunked_` werden durch den mitgereichten Job ersetzt, und die Bindung reist mit.
- Stage 0 bekommt eine `run_jobs`-Schleife ohne Drain. Ein Fence pro Read bei `last_of_read`, dort wird `ple_prev` zurückgeschrieben (P:6428).
- **PLE-Lookahead (P:3477-3498, 3660-3711):** nur vorab holen, wenn der nächste Stage-0-Job derselbe Read ist. Sonst kein Lookahead für diesen Chunk; das ist eine Zeitfrage, keine Bitfrage.
- `cuda_err_`-Reset nicht mehr kettenweit (P:8070).
- Callbacks bekommen die Read-ID statt nur einer Position (PH:222-258).

**Invariante, die geprüft wird:** Jede Stage ist FIFO und hat genau einen Chunk in Flug zum Nachfolger (P:6345). Nur dann sind `hand[2]`/`hand_buf_` (PH:410, P:1262-1266), `stage_live` (P:1236-1240) und `kv_pending` (lokal pro Chunk, P:3727) sicher.

**`m.T` friert ein:** kein `relayout` (P:2197), solange ein Read in Flug ist.

**Exaktheit:** Shuffle-Test mit Wechsel nach **jedem** Chunk (Quantum = 1), ≥3 Seeds, 4 Reads, Längen über 28.672. Byte-Gleichheit der Checkpoints.

**Messung:** agentic mit 4-30K-Reads. **Bestanden, wenn** GPU1-3-Leerlauf an Read-Grenzen sichtbar sinkt (nsys) und die Ø-Latenz der 4-15K-Reads ≥ 5 % besser ist als S6.

**Rollback:** `STRATA_READS_NODRAIN=0`, fällt auf S6 zurück.

### S8 — Stage-0-Stufe 2: Layer-Event-Gate (3-4 Tage, neu; unabhängig von S2-S7, kann vorgezogen werden)

Nur bauen, wenn ein Decode-Ziel über dem PRIO1-Punkt verlangt wird (x_d > ~0,5) oder Decode-p95-Lücken stören.

**V:** pro Stage „Fenster in Flug“ (atomar) und ein Done-Event, aufgezeichnet auf `cs_` direkt nach `cudaGraphLaunch` (V:5142-5145). Ein noch nicht aufgezeichnetes Event ist ein No-op.

**P:4099**, Kopf der Layer-Schleife, nur Stage 0 (bei G1-Engpass laut S0.1 auch Stage 1):
- Alle k Layer gilt: Hat Decode Guthaben und ist ein Fenster in Flug, folgt `cudaStreamWaitEvent(m.cs, done_ev)`.
- Das Guthaben wächst mit f_d·dt, aber nur solange Slots dekodieren (atomarer Spiegel von `pipe_rows`).

**Env:** `STRATA_S0_GATE=f_d[,k]`.

**Modell [I]:** k=1 ergibt x_d≈0,55, x_r≈0,57; c fällt auf ~0,92-0,95.

**Exaktheit:** bt16, compare_replies, #88. Per Konstruktion gilt: nur ein GPU-seitiger Wait.

**Messung:**
- Span des Stage-0-Fensters ≤ 6-7 ms (heute 12,5 ms neben dem Read [M]).
- x_d/x_r gegen PRIO1.
- Decode-p95 pro Token.
- **Bestanden, wenn** bei gleichem x_r ein höheres x_d als PRIO1 herauskommt oder das gewünschte x_d mit c ≥ 0,92 erreicht wird.

**Rollback:** Env aus.

---

## 5. Aufwand (Agenten-Tage)

| Schritt | Engine | Server | Tests/A/B | Summe |
|---|---|---|---|---|
| S0 Messen | – | – | 1,5 | 1,5 |
| S1 PRIO1 + Server-Fix #109 | 0 | 0,5 | 0,5 | 1 |
| S2 `bind_session` | 1,5 | – | 0,5 | 2 |
| S3 P3 Read im Slot | 3 | 0,25 | 1 | 4,25 |
| S4 ReadCtx-Refactor + read_plan | 1,5 | – | 0,5 | 2 |
| S5 Read-Thread + Quiesce, N=1 | 5 | 1 | 1 | 7 |
| S6 N≤4, Arbiter, Drain-Wechsel | 2 | 2,5 | 1 | 5,5 |
| S7 ChunkJob ohne Drain (bedingt) | 3 | – | 1 | 4 |
| S8 Layer-Gate (bedingt) | 2,5 | – | 1 | 3,5 |
| **Summe ohne bedingte Schritte** | | | | **~23** |
| **mit S7 + S8** | | | | **~30,5** |

---

## 6. Kritische Risiken

1. **Erwartungsrisiko (Physik):** P4 bringt keinen Durchsatz, nur eine andere Verteilung der Latenz. Wenn S0 zeigt, dass Kopie + Drain + Yield-Warten klein sind, stoppen wir nach S1 (+S3).
2. **Versteckter Zustand von Chunk zu Chunk** (S7): der PLE-Lookahead, `hand_buf_`-Parität, `cuda_err_` und Callbacks, die nur eine Position bekommen. Gegenmittel: Shuffle mit Quantum 1, `SLOT_PARK_VERIFY`, `ovkv_ident`.
3. **Pad-Korruption:** `parks()` nimmt `admit_slot` aus (G:16804, [B]). Ohne Fix schreiben Pad-Zeilen in den lesenden Slot. S3 muss das zuerst lösen.
4. **Main-Thread-Syncs neben dem Read-Thread** (S5): `cudaDeviceSynchronize` (G:16087-16125, 20109, 19347) blockiert hinter gequeueten Read-Kerneln oder löst den Watchdog aus. Deshalb Quiesce und später Event-Syncs.
5. **Experten-Tier eingefroren**, solange Reads laufen (Gate G:21055-21071). Bei fast ständig aktiven Reads läuft der adaptive Tier kaum noch [I]. In S5 messen; nötig ist ein Fenster für `adapt_tick`.
6. **Spec-Lanes fallen weg**, solange ein Read läuft (`lanes_live` G:21047). Das sind −15-50 % Decode bei wenigen Nutzern (#98).
7. **Top-Row-Engpass:** Ein dekodierender Top-Slot verhindert einen Read in seiner Gruppe. Real sind dann weniger als 4 Reads möglich.
8. **BDROP und verwaiste Parks:** `drop_park` (RY:118-130) gegen `reading`/`bg_ready` abgrenzen. Sonst wird ein fertiger, noch nicht abgeholter Read verworfen.
9. **Host-RAM** für bis zu 4 Checkpoint-Listen ist nicht gemessen; in S6 gegen die 124-GiB-Cache-Untergrenze prüfen.
10. **Fehlerradius:** Ein CUDA-Fault beendet alle Reads.
11. **Drift beim Port:** Alle Engine-Hunks von L7 scheitern. Die Tage sind eher knapp; der Admissionsblock kollidiert mit dem Piece-Pfad und PIPED_CONCURRENT (G:21706-22155). Der Read im Slot ist deshalb nur im Overlap-Zweig erlaubt.

---

## 7. Empfohlene Reihenfolge

1. **S0** messen.
2. Dann **S1** (bringt sofort etwas, keine Engine-Änderung).
3. Dann deine Entscheidung „heutige oder künftige Last“:
   - **Heutige Last, Decode wichtiger:** S8 vorziehen, P3/P4 nur bei positivem S0.3.
   - **Künftige Last mit vielen parallelen langen Reads:** S2 → S3 → S4 → S5 → S6, danach S7/S8 nach Messlage.
4. Den Plan stelle ich vor dem ersten Code-Schritt in Thread 12 zur Diskussion.

**Relevante Dateien:**
- /media/raid0/StrataQ38FN/Strata-212q50-p1pace/src/program/generate.cpp
- /media/raid0/StrataQ38FN/Strata-212q50-p1pace/src/prefill/prefill.cpp
- /media/raid0/StrataQ38FN/Strata-212q50-p1pace/include/strata/prefill/prefill.hpp
- /media/raid0/StrataQ38FN/Strata-212q50-p1pace/include/strata/program/read_yield.hpp
- /media/raid0/StrataQ38FN/Strata-212q50-p1pace/src/core/verify.cpp
- /media/raid0/StrataQ38FN/Strata-212q50-p1pace/src/core/layer.cpp (917-931, Host-K/V pro QsaState)
- /media/raid0/StrataQ38FN/Strata-ll7-reads2/include/strata/program/read_sched.hpp
- /media/raid0/StrataQ38FN/Strata-ll7-reads2/include/strata/program/read_plan.hpp
- /media/raid0/StrataQ38FN/linux/perf3/DESIGN-parallel-prefill-4plus8.md
- /media/raid0/StrataQ38FN/linux/configs/production.json
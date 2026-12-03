# Umsetzungsplan P3/P4 (überarbeitet nach Review): Reads im Slot, bis zu 4 parallel, auf der p1pace-Engine

**Antwort auf „Umbau an der Engine klingt doch gut?“:** Machbar ist der Umbau, und dieser Plan beschreibt ihn. Die Reviews haben aber zwei Dinge gezeigt, die vor dem ersten Engine-Code stehen müssen:

1. **Der Gewinn ist kleiner als angenommen.** Eine Park/Resume-Kopie kostet laut Engine-Log 50-130 ms, nicht ~1,2 s. Die großen Tail-Latenzen von heute entstehen in der Server-Admission.
2. **Ein Umbau, der nur einen Teil richtig macht, ist nicht exakt.** Sechs Stellen würden still falsche Tokens oder Cache-Inhalte erzeugen. Sie sind unten als Pflichtteil der Schritte eingetragen.

Deshalb kommt jetzt zuerst eine Auswertung der vorhandenen Logs (ohne GPU), dann die Server-Seite und erst danach P3/P4 mit einem klaren Go/No-Go.

Grundlage ist der Worktree `/media/raid0/StrataQ38FN/Strata-212q50-p1pace` @0783b1fc. Ich habe nur gelesen: nichts geändert, gebaut oder gestartet.

**Kürzel:** G = src/program/generate.cpp, P = src/prefill/prefill.cpp, PH = include/strata/prefill/prefill.hpp, RY = include/strata/program/read_yield.hpp, V = src/core/verify.cpp, L7 = Strata-ll7-reads2 @063af1fd, d2 = linux/results/decide2-window-20261203-031250.

**Kennzeichnung:** [B] = im Code oder Log gelesen, [I] = gefolgert oder Modell, [M] = gemessen (P0, decide, decide2), [R] = Befund aus einem Review, den ich nicht selbst nachgelesen habe.

**Selbst nachgeprüft [B]:**
- P:3369: `run_impl` nimmt `ss = *m.ss`.
- P:3427: `prev` kommt aus `ss.ple_prev`.
- P:3440-3447: Raster `C`, `single_chunk`, `pipe_chunked`.
- P:3519: bei `should_stop` → `"cancelled"`, und zwar vor dem `ple_prev`-Rückschreiben an P:6428.
- P:3521-3533: Yield-Prüfung nur in Stage 0, bei c0>0.
- P:6344-6371: Übergabe pro Chunk.
- P:8004: `yielded_at_` wird pro `run()` zurückgesetzt.
- P:8070-8073: `cuda_err_` wird kettenweit zurückgesetzt, danach `drain_pipeline`.
- P:1309-1335: `take_stage` bemisst nach `m.ss`.
- P:3328-3343: `overlap_safe` prüft die Init-Sitzung.
- G:16801-16805: `parks()` nimmt `admit_slot` aus.
- G:12121-12127: PRIO gilt als an, wenn ungesetzt.
- G:7488-7514: Slot-Sitzungen entstehen mit derselben `session_init`.
- G:12968-12977: PLE-Verdrahtung nur auf Lane-Slots.
- G:7282: `ple.hist` nur für Main.
- src/core/layer.cpp:917-931: Host-K/V gehört der jeweiligen QsaState.

**Zusätzlich nach Review nachgeprüft [B]:**
- G:22408-22409: Schnitt-Checkpoints laufen über `checkpoint_at(to, nullptr, …)`. Gesichert werden dort Main-Sitzungen, `k == 0 ? ss : stages[k-1]->ss` (G:13995).
- G:13219-13226: `checks`, `ckpt_pool` und `check_clock` liegen im Engine-Scope.
- G:19907/19911: `checks.clear()` bei Gesprächswechsel.
- G:19200: `Prefill::set_pipe_request(req_pipe)` ist global und wird pro Request gesetzt.
- G:19373: `sp.embd_rows = geni ? … : nullptr` wird pro Request gesetzt.
- kernels.cu:3417-3446: Prefill-RoPE liest die globale `mrope_table()`. `mrope_base` wird in src/prefill nicht verwendet.
- G:20395-20400: `windows_ok` schickt Teile ≤ `short_read` durch die Verify-Fenster.
- G:21041: Segment < `PIPE_OVERLAP_MIN` → Gate lehnt ab.
- G:21231-21237: Der OvGuard-Abbruch setzt `stop_req` und ruft `release_gpu_waits` auf allen Stages.
- V:624-633: `release_gpu_waits` schreibt UINT32_MAX in die Spin-Flags.
- G:21660: give_way ruft `park_slot(ys)` vor dem Überschreiben.
- RY:55: `slot_pad_safe`, nicht RY:53.

**Messbefund aus vorhandenen Logs [B]** (d2/SPLIT/engine.log; Logzeilen G:24259 und G:20938):

| Kopie | Dauer |
|---|---|
| Slot-Übernahme 12.348 Tok | 11,4 ms |
| Slot-Übernahme 20.266 Tok | 17,1 ms |
| Slot-Übernahme 55.366 Tok | 54,1 ms |
| Slot-Übernahme 164.893 Tok | 122,4 ms |
| Yield-Park bei ~11K | 65,8-67,2 ms |

Zahl der „gives way“: SPLIT 11, PRIO1S 14, NEW 16, BG2 2, SPLIT2 1.

Die „~1,2 s bei 80K“ aus dem Design-Dokument (DESIGN-parallel-prefill-4plus8.md:116, Zeile P3) haben keine Quelle und sind damit widerlegt.

---

## 0. Was 4+8 physikalisch bringen kann (korrigiert)

**Durchsatz:**
- Das Erhaltungsmodell lautet x_r + u·x_d ≈ 0,95-1,04 [M]. „In Summe nahe 100 %“ ist damit heute schon erreicht.
- Vier parallele Reads bringen nicht mehr Prompt-Tokens pro Sekunde: 4 kalte 60K-Reads kommen zusammen auf 5651-5742 tok/s, ein einzelner Read auf 5320-5445 [M].

**P4 ist im Kern der heutige Yield-Mechanismus ohne Kopien** [B]:
- Reads parken heute schon in den Top-Row-Slots (RY:46-55, `yield_row`/`slot_pad_safe`).
- Sie werden über `pin_slot` wieder aufgenommen (RY:73-80).
- Logs: „gives way … slot 8/11 holds it“.

**Mehrwert gegenüber heute, pro Wechsel:**
1. Die Park/Resume-Kopie, **~50-130 ms** [B, Log oben].
2. Ein Drain an der Read-Grenze, ~0,2-0,3 s [I, in S0 zu messen].
3. Keine BGEN-Serialisierung über den `ctl`-Lock des Servers [R].

**Nutzenrechnung** = Δ pro Wechsel × Wechsel pro Request, geteilt durch die p95-Latenz. Das 23-30-Tage-Budget für P3/P4 wird nur freigegeben, wenn das Ergebnis über ~10 % liegt (S0, Gate G1).

**Queue-Warten** ist bei Erhaltung nicht kleiner zu bekommen, nur umzuverteilen (SRPT). Es wird getrennt ausgewiesen.

**Gegen BY_EST ist der SRPT-Gewinn klein:**
- warmer 15K-Read neben einem 55K-Read: TTFT 1,33 s (#108);
- 2K kalt neben einem 55K-Read: 0,83-0,91 s (d2 S1).
- Das Rechenbeispiel 12,1 gegen 16,7/25,2 s vergleicht mit RR/FIFO, nicht mit BY_EST [I].

**Wo die Tail-Latenz heute sitzt** [B, d2/SPLIT]:
- mt 16×3 Turn 1: TTFT p95 58,7 s.
- Die Admissions warten linear 0 → 41,9 s, der letzte Request 54,9 s („long, max-wait“, SPLIT/server.out:3081, 3209 [R]).
- Das ist Server-Policy und Read-Rate unter Last, nicht Kopie oder Drain.
- 16 gleich lange 11K-Reads sind ein Fall, in dem SRPT gleich FIFO ist. Parallele Reads verschlechtern dort den Mittelwert (#106).

**Konsequenz:** S0a (Logs) und S1a (Server-Diagnose) kommen vor jeder Engine-Arbeit. P3/P4 starten nur nach Gate G1.

**Offene Entscheidung von dir:** „heutige oder künftige Last“. Die Stage-0-Arbitrierung (S1, S8) und die Server-Schritte bleiben unabhängig von P3/P4.

---

## 1. Wo die Berichte sich widersprechen, und meine Entscheidung

| # | Streitpunkt | Entscheidung und Grund |
|---|---|---|
| 1 | Bindung pro Run oder pro Chunk | **P3 und P4a pro Run.** `run()` drainiert (P:8070-8073), damit ist zwischen zwei Runs kein Chunk in Flug [B]. **Als Beweis gilt nur der Byte-Vergleich aus S2**, nicht TESTLOG #95-#97: Dort liefen ll10-borrow-Binaries, nur HTTP-Antworten wurden verglichen, R3 gab nur 2/16 Reads in den Hintergrund [R]. P4b (ChunkJob) nur bei Drain-Verlust > 3 % |
| 2 | Decode-Arbitrierung | Floor bleibt aus (G:14207ff, nicht auf N Reads erweitern). Stufe 1 = PRIO (jetzt lastabhängig, S1). Stufe 2 = Event-Gate P:4099 (S8) |
| 3 | Reihenfolge der Reads | **SRPT ereignisgetrieben** + `max_wait`-Aging + Hintergrundklasse `max_tokens≤1`. **Kein Zeitscheiben-Quantum.** Gewechselt wird nur bei Ankunft eines kürzeren Reads oder bei Ablauf von `max_wait`, mit einem Mindestquantum von ≥ 32 Chunks. Grund: Bei 6 Chunks und einem Drain von ~0,25 s läge die Effizienz bei ~67 % [I]. RR32 kostete nur −1 % (#106) |
| 4 | Quiesce | P3 braucht keins. P4 braucht es, jetzt definiert als „`run()` ist zurückgekehrt“ (gedrainet), nicht als „nächste Chunk-Grenze“ (S5) |
| 5 | Staging-Pool | Er gehört dem Impl (P:1309-1335), die Host-Kopien der QsaState (layer.cpp:917-931). Beim Bind wird die Geometrie geprüft, inklusive `qsa_kv_format`, `n_slots` und `ple_hist != nullptr`. Bei Abweichung: Fallback |
| 6 | Abschluss eines Reads | BREADY → erneuter `BGEN yslot=` (exakter Resume-Pfad, `pin_slot` RY:73-80) |
| 7 | Was aus L7 portieren | `read_sched.hpp`, `read_plan.hpp` mit Tests, Pad-Schutz, `bg_kvs_check`, Gleichheitsprüfungsmuster. Neu geschrieben werden Thread, Quiesce, Callbacks, Server |
| 8 | Aufwand | ~31 Tage ohne bedingte Schritte, ~38 mit (§5). Die Exaktheitsfixes aus dem Review kosten +4-6 Tage |
| 9 | Vision | Reads im Slot nur für Text (`req_imgs.empty()`, G:21075-21080). **Zusätzlich:** M-RoPE-Region 0 ist global und bleibt nach einem Bild-Request bildförmig (S5) |
| 10 | **Neu:** Segmente | Ein Read besteht aus Segmenten, und jedes entscheidet einzeln (G:21691-21705). Der Read-Thread besitzt nur Segmente, die das Gate pro Segment bestehen. Beim ersten fremden Segment folgt die Übergabe an den Abschluss D2 (S3) |

---

## 2. Der Stage-0-Mechanismus

Stage 0 auf GPU0 ist die gemeinsame Ressource. Alle Regler ändern nur die Launch-Reihenfolge oder GPU-seitige Waits, **keine Kernel-Eingaben**.

1. **Stream-Priorität (S1).** `STRATA_PIPE_OVERLAP_PRIO=1` setzt `cs_` der Verifier auf `prio_hi` (G:12121-12127 → V:1267-1280).
   - Betriebspunkt x_d≈0,50, x_r≈0,685 [M].
   - **Neu:** PRIO senkt x_r (PRIO1S: 0,72 statt 0,77 solo; 4 Reads zusammen 5050 statt 5651 tok/s [R, d2]). Unter Burst-Last verlängert das direkt die Admission-Queue. PRIO wird deshalb lastabhängig gesetzt (S1).
2. **Read gegen Read, auf Run-Ebene (S6).**
   - Der `ReadArbiter` wählt ereignisgetrieben nach SRPT/Aging.
   - Die Abrechnung läuft in Stage-0-ms (`chunk_t0_` P:3533).
   - Gewechselt wird nur an `pos_ok`-Grenzen (RY:39-44), sonst am Ende des Runs.
3. **Read gegen Decode, auf Layer-Ebene (S8, optional).**
   - `cudaStreamWaitEvent` am Kopf der Layer-Schleife (P:4099) auf ein Done-Event des Decode-Fensters (V:5142-5145).
   - Nie ein Host-Sync.
   - Der Read-Thread bedient nie Host-Flags des Decodes.

Der Floor (G:14207-14274) bleibt im Code, ist aus und wird nicht erweitert.

---

## 3. S0 — erst auswerten, dann messen

### S0a — Auswertung der vorhandenen Logs (0,5 Tage, keine GPU)

Quellen: d2/*/engine.log, server.out, mt.txt; decide-window-20261203-020929; p0-window-20261203-001204.

1. Alle `copied in`-Zeilen (G:24259, G:20938) nach Länge und Arm auswerten. Ergebnis jetzt schon: 11-130 ms.
2. Yields pro Request und pro Arm zählen.
3. Die PRIO1S-Mehr-Wall (111 gegen 89 s) zerlegen in Re-Yields (server.out:3119-3156, Yields bei 2.048/4.096 Tok vor einer max-wait-Admission [R]) und niedrigeres x_r.
4. Admission-Wait pro Request aus server.out; Lücken > 5 s erklären (13 s vor dem letzten Request in SPLIT).
5. Effektive Read-Rate pro 11K-Admission unter Last: anfangs ~2 s, später 3-5 s [R]. Zerlegen in Decode daneben, Drain an Segmentgrenzen, BADM-Kopie und Park-Capture.

**Ergebnis:** Δ pro Wechsel × Wechsel pro Request als Anteil an p95, getrennt vom Queue-Warten.

### S0b — GPU-Fenster (1,5 Tage, nur :8091)

GPU-Fenster mit der Docs/Bench-Session absprechen. Nicht über 23:00 messen (280-W-Limit). Die Produktion danach wiederherstellen.

1. **nsys mit Split 12,25,37:**
   - Busy pro Stage (Prefill allein, Decode allein, beide zusammen);
   - Engpass G0 oder G1;
   - u für 8 Slots in Gruppen der Breite 2.
2. **Erhaltungsgerade an 3-4 Punkten** (PRIO 0/1, F25/F50), **mit Wiederholung**.
3. **Read-Grenzen im agentischen Mix (8-30K neue Tokens):**
   - Leerlauf von GPU0-3 an Read- und Segmentgrenzen;
   - schlimmste Quiesce-Latenz: Zeit von einer `should_yield`-Anfrage bis zur Rückkehr von `run()`, inklusive Fällen, in denen `pos_ok` ablehnt.
4. **Top-Row-Belegung:** Anteil der Zeit, in der weniger als N der Slots 2/5/8/11 frei sind. Ohne diese Zahl ist „bis zu 4“ nicht belegt.
5. **Pfadprüfung:** Nimmt Prod den Pfad mit Per-Layer-Host-Sync (P:4914-4981)?
6. **Baseline:** agentic, mt 16×3, R3, w5, Genesis-Traces. Mittelwert und p95 **pro Turn und pro Klasse**, max. Admission-Wait, Read-Rate, x_d, Decode-„worst stream gap“.

**Prod-Herkunft belegen:** `p1pace-43299e95` ist ein Binary-Hash (deploy-perf3.sh:38 `EXE_SHA`), kein Commit. Den Build-Commit über die Build-Info des Binaries belegen, bevor Code auf 0783b1fc aufsetzt [R].

**Gate G1 (vor S2):** (Kopie + Drain + Yield-Overhead pro Wechsel) × Wechsel pro Request ≥ ~10 % der p95. Zusätzlich muss ein heterogener Mix (Genesis) einen klaren SRPT-Abstand zu BY_EST zeigen. Sonst endet der Plan nach S1/S1a/S1b (+ ggf. S8).

---

## 4. Die Schritte

**Für alle Schritte:**
- Alle Engine-Schalter stehen per Default aus. „Aus“ ist bitgleich zu heute (bt16 + compare_replies gegen PROD).
- **Rollback:** Env-Variable entfernen und :8091 neu starten. Die Produktion wird nie angefasst; ein Deploy gibt es nur nach „deploy ja“ über das deploy-perf3-Muster mit `--rollback`.
- **Tier-Fingerprint:** Jede neue `STRATA_*`-Variable, auch eine Server-Env wie `YIELD_MIN_RUN_MS`, und jedes neue Binary startet den SSD-Tier kalt. Deploys deshalb bündeln.

**A/B-Kriterien für jeden Schritt ab S1 (neu, verbindlich):**
- ≥ 2-3 Wiederholungen plus PROD/PROD2-Driftband.
- p95 **und** Max pro Turn und pro Klasse (kurz, ≥8K, Folgeturn).
- Max. Admission-Wait aus server.out.
- Decode-„worst stream gap“.
- Wall.
- Abbruch, wenn eine dieser Größen außerhalb des Bands schlechter ist. Mittelwert ≤ PROD allein reicht nicht (PRIO1S bestand die globalen Werte und fiel mit Turn-1-p95 96 s durch).

### S1a — Server-Diagnose der Admission-Tails (1 Tag, Server @07322ee1)

Den Fall aus S0a.4/5 klären: die 13-s-Lücke, die max-wait-Pfade im YIELD_BY_EST-Block [R: serve/server.py Z. 2705-2890] und den Re-Yield direkt nach einer max-wait-Admission. Danach steht fest, ob der #109-Fix (Mindestlaufzeit) die Ursache trifft. Bisher ist er nur eine Hypothese (TESTLOG.md:141).

### S1 — PRIO lastabhängig + #109-Fix (1 Tag)

- **Engine:** keine Codeänderung. PRIO ist Code-Default (G:12121-12127), heute per `PRIO=0` aus.
- **Policy:** PRIO1 nur, wenn höchstens ein Read wartet. Unter Burst-Last mit wartenden Reads bleibt PRIO0, weil x_r dort direkt die Queue verlängert.
  - Weg: entweder ein Server-Schalter, der die Engine-Priorität pro Phase setzt (braucht einen Engine-Hook, dann kein reiner Env-Schritt mehr), oder eine statische Entscheidung je nach deiner Antwort „heutige/künftige Last“.
- **#109-Fix:** Ein über `max_wait` zugelassener Read bekommt eine Mindestlaufzeit, bevor `_yield_park_pick` ihn wieder wählt. Server-Env `STRATA_YIELD_MIN_RUN_MS`, Default 0. Nur einbauen, wenn S1a das als Ursache bestätigt.
- **Exaktheit:** bt16 16/16, compare_replies. PRIO1S ist exakt [M, d2 Identity PASS].
- **Bestanden:** A/B-Kriterien oben, x_d ≥ 0,45 neben einem langen Read, Read-Rate ≥ 0,65× solo.

### S1b — Top-Row-Freihaltung im Server (1,5 Tage)

- Ein dekodierender Slot 2/5/8/11 blockiert seine Gruppe für Reads (RY:46-55; Pad-Zeilen G:17621-17637). Bei 12 Gesprächen gibt es 0 Read-Plätze.
- **Regel 1:** BADM-Zielwahl „nie Top-Row, solange untere Slots frei sind“.
- **Regel 2:** Vor einer Read-Zulassung optional einen Decoder aus der Top-Row in einen freien unteren Slot verschieben. Das ist bezahlbar, weil Kopien gemessen 11-130 ms kosten.
- **Exaktheit:** Der Slot-Wechsel nutzt den bestehenden exakten Park/Restore-Pfad. bt16, compare_replies.
- **Messung:** Top-Row-Belegung (S0b.4) vorher/nachher, Yield-Häufigkeit, A/B-Kriterien.

### S2 — `Prefill::bind_session` (P3a, 2,5 Tage; Vorlage L7 7b731a76, neu geschrieben)

Startet nur nach Gate G1.

**PH:**
- `bind_session(core::SessionState*)` pro Stage plus Member `bind_ss_`.
- Darf nur gesetzt werden, solange kein Run läuft (Assert).

**P, `run_impl`:**
- P:3369: `ss = bind_ss_ ? *bind_ss_ : *m.ss`.
- PLE-Gewichte, Tabelle und Konstanten immer aus `m.ss->ple`: P:3481, 3489 (`gather_raw_iq4nl`/PLE_COMPACT), 3494, 4126.
- PLE-Historie aus der gebundenen `ss.ple_hist`: P:4154, 4167, 4170. Vorlage `run_multi` (P:6928-6932, 7614-7630).
- P:6443 (NaN-Dump, `ss.ple.ready()`) auf `m.ss` umstellen.
- `ple_prev` (P:3427, 6428-6429) läuft automatisch mit.

**Geometrieprüfung beim Binden** (Muster L7 `bg_handoff`):
- `max_cells`, `kv_mode`, `n_pages`, `layer_lo/hi`, `gdn_ord0`, `qsa_ord0`, `kv_hybrid`/`q4`/`int8`;
- **neu:** `qsa_kv_format(st)`, `n_slots`, `ple_hist != nullptr` auf der gebundenen Stage-0-Sitzung (vgl. conversation_state.cpp:473 [R]).
- Bei Abweichung: Bind ablehnen, Fallback auf den Main-Pfad.

**`overlap_safe` (P:3320-3345):** prüft zusätzlich die gebundene Sitzung. Abgelehnt wird bei gebundener Sitzung außerdem: KVA (P:3384-3397), DFlash2-Taps, Layer-Major, Stage-Helper (P:3325), CPU-Anteil (P:3326), `embd_rows != nullptr`.

**Test-Hook** `STRATA_PREFILL_BIND_TEST=1`:
- Ein Read läuft einmal in Main und einmal in `bslot_ss[k][s]`.
- Byte-Vergleich von GDN-State, QSA-K/V (Gerät **und** Host-Kopie), Indexer, `ple_prev` und PLE-Historie, pro Stage.

**Exaktheit — das ist der eigentliche Beweis, und er ist Gate für S3:**
- 3 Längen: 4K, 30K, 100K. Die 100K liegen über 28.672, also mit KVS-Staging aus der gebundenen Host-Kopie (P:4355-4369).
- 2 Startpositionen (Resume ab Checkpoint).
- `--kv-resident` mit PIPE_OVERLAP_KVS ausdrücklich abdecken.

### S3 — P3b: ein Read im Top-Row-Slot, Abschluss seriell (5 Tage; **kein eigener Deploy-Schritt**)

Env `STRATA_READ_IN_SLOT=1`. Nach S0a ist S3 allein netto ≈ 0: Es spart 50-130 ms Kopie bei einem Yield, ein Read ohne Yield zahlt eine Kopie mehr. S3 ist deshalb nur die Grundlage für S5 und wird nicht separat ausgerollt.

**Zielslot und Mount:**
- Top-Row-Slot (`slot_pad_safe` RY:55) oder der `yslot` des Servers.
- **Vor dem Mount `park_slot(ys)` aufrufen und auf eine laufende SLOT_PARK-Capture von ys warten** (G:17185-17192, 16307-16308; Muster give_way G:21660). Sonst landet ein Mischbild unter dem alten Schlüssel im RAM- und SSD-Cache.
- Danach RAM-Restore (G:20066-20109) bzw. Checkpoint-Mount (~G:20262) in `bslot_ss[k][ys]`, sonst Fallback `copy_to_slot(prefix)`.
- Ist `yield_pin == ys`, entfällt `copy_from_slot` (G:19900).

**Segmentregel (neu):**
- Der Slot-Read besitzt nur Segmente, die das Gate **pro Segment** bestehen (Länge ≥ `PIPE_OVERLAP_MIN`, G:21041; nicht `windows_ok`, G:20395-20400).
- Beim ersten Segment, das das Gate nicht besteht (kurze Message-/Header-Teile aus der Cut-Liste G:22316-22319): Übergabe an D2. Das heißt `copy_from_slot(ys)`, dann den Rest auf Main **genau wie heute**.
- Begründung: Ein anderer Pfad gibt andere Bits (RY:33-36).

**Checkpoints (neu, Blocker):**
- `checkpoint_at` und `pin_checkpoint` bekommen die Sitzungsmenge des Reads (`stage_ss[]`) statt `nullptr` → Main (G:22408-22409, G:13995, 14044, 14052, 14191).
- Synchronisiert wird nur auf den Streams dieser Sitzungen, nicht per `cudaDeviceSynchronize` (G:13942, 13987).
- `on_stage_chunk` (G:14277-14316) wird ebenso auf die gebundene Sitzung umgestellt.

**Schutz:**
- Flag `bs[ys].reading`.
- `parks()` (G:16801-16805): Die Ausnahme `b != admit_slot` gilt nicht für lesende Slots.
- **Gruppenbreite S so wählen, dass ein lesender Slot nie in [0, S) liegt.** Überspringen geht nicht, weil der Graph alle Zeilen in [0, S) schreibt (G:17621-17637).
- Das gilt auch für die Layoutwahl, wenn `ov_active` aus ist (G:17559).
- Assert in der Pump: keine Zeile t mit `bs[t].reading` in [0, G.S).
- Pad-Schutz aus L7 G:12284 portieren.
- `slot_park_flush` (G:17195) und `nan_flush` (G:19486-19514) überspringen lesende Slots oder brechen deren Read sauber ab.
- `overlap_kvs_check` (G:20987-21024) prüft den lesenden Slot. Muster: L7 `bg_kvs_check`.

**Callbacks:**
- Werden umhüllt, nicht ersetzt; Floor, Test-Faults und #3350 bleiben (G:14268-14301).
- Die E-9-Draft-K/V (G:14121-14147) schreiben beim Slot-Read **nicht** in den Main-`mtp`. Stattdessen in `slot_mtp[ys]` (G:21008) oder gar nicht (L7-Verhalten). Drafts ändern keine Tokens (G:14119-14120), es geht um Host-Ring-Races ab S5.

**BYIELD:** stoppt an der `pos_ok`-Grenze und markiert `partial`. `copy_to_slot` in `park_yield` (G:20895) entfällt.

**Abschluss D2:**
- `copy_from_slot(ys)` → Tail-Fenster und erstes Token auf `ver` → `copy_to_slot(admit)` (G:24120-24125).
- Bei `admit == ys` die Rück-Kopie überspringen.
- `set_no_capture(true)` (G:21141, V:4719) muss im exklusiven Abschluss aufgehoben sein.
- BDROP/`drop_park` (RY:118-130) schließt `reading` explizit aus.

**Exaktheit:**
- #88-Satz (45 Anfragen): Tokens und RESUME byte-gleich.
- **Jede Checkpoint-Art einzeln byte-gleich:** periodisch, Tail, Schnitt (turn/root/message), Pin.
- Yield-Fall (2× gelbt und wieder aufgenommen = durchgelaufen).
- `SLOT_PARK_VERIFY` und `ovkv_ident` an; bt16, compare_replies.

**Messung:** Read-Rate ≥ 98 % von PROD; Latenz des wieder aufgenommenen Reads um ≥ die gemessene Kopie (50-130 ms) besser; A/B-Kriterien.

### S4 — ReadCtx-Refactor ohne Verhaltensänderung (3 Tage)

**In `struct ReadCtx` ziehen um:**
- `ids`/`cur`, `pp_next_check`, `pp_tail_saved`, `part_at`, `part_next`, `part_mu`;
- `seg_plan`/`resume_plan`, Yield-Carry, `yielded_at`, Beat, Stop;
- das feste Raster (P:2789-2851);
- ein Tokens-Puffer, der bis nach dem letzten Chunk lebt (P:6354/6362);
- **die Callbacks selbst als ReadCtx-Closures**, nicht nur die Variablen. Heute fangen sie Request-Scope per `&` (G:14121-14316). Ab S5 hingen diese Referenzen sonst ins Leere.

**`checks` ist Engine-Scope, nicht Request-Scope** (G:13219-13226; Suche G:19544/19661/19824, clear G:19907/19911, Ersatz G:19066, Filter für give_way G:21664-21667):
- Jede ReadCtx bekommt eine eigene Checkpoint-Liste und einen eigenen Pool/Clock.
- Zusammengeführt wird in `bs[ys].checks` bzw. Main-`checks` **nur im exklusiven Abschluss**.
- Read- und Main-Thread teilen nie veränderliche Checkpoint-Container.

**Stellen:** G:13876, 13926, 13950, 14121-14316, 20355-20378, 21166-21443.

**`read_plan.hpp` (L7 4922a95f):** übernehmen und gegen `checkpoint_at` verifizieren (CKPT_POOL, MSG_CKPT_TAIL, GIVEBACK_CHECKS, SLOT_CHAIN_REUSE, #3350). `--prefill-pipe`/PromptPlan (G:20910, 21484) wird beim Slot-Read abgelehnt.

**Exaktheit:** byte-gleiche Checkpoints im #88-Satz, bt16, Host-Unit-Tests. **ASan/TSan-Build** des Testpfads.

**Messung:** agentic ±1 %.

### S5 — Persistenter Read-Thread, N=1 (P4-Kern, 9 Tage)

Env `STRATA_READS_N=1..4`; ungesetzt = heute. Heute läuft BGEN…BADM inline (G:18779 bis ~G:24240).

**Phasen:**
1. Admission (Main, exklusiv) → `BREAD <slot> <at>`.
2. Read-Thread (ReadCtx, Muster `read_overlapped` G:21166-21443).
3. Abschluss (Main, exklusiv) bei `BREADY`.

`read_overlapped` wird der Sonderfall dieses Threads.

**Invariante (neu):**
- Nur der Read-Thread ruft `sp.run`. **Jeder** andere Prompt-Read im Main-Thread ist exklusiv: Er pausiert alle Slot-Reads und wartet, bis deren `run()` zurückgekehrt ist. Das gilt für alle Pfade: serielle Segmente, `read_part_once`, give_way, Piece-Pfad G:21640ff, PIPED_CONCURRENT G:21706-21770 und Verify-Fenster-Reads.
- Alternative: diese Reads als ReadCtx in denselben Thread einreihen.
- Grund: Es gibt nur einen Satz `hand_buf_`, `next_run_` und Staging-Pool (PH:408-410, P:1256-1266) [R].
- Loans (`lend()`, G:20691) und Expertentausch sind ebenfalls exklusiv; das Gate setzt eingefrorene Experten voraus (G:21055-21071).

**Prefill-Member pro Read (neu):**
- `embd_rows` (G:19373), `set_pipe_request` (global, G:19200), `force_chunk_` (PH:399), `should_yield`, `should_stop` und `stop_at_chunk` (G:21224, 21892-21893) werden in der ReadCtx gesichert und **bei jedem Bind unter Quiesce neu gesetzt**.
- Der Main-Thread schreibt keine Prefill-Member, solange ein Run läuft (Debug-Assert).

**M-RoPE (neu):**
- Prefill-RoPE liest die globale Tabelle (kernels.cu:3417-3446). GENI schreibt sie auf allen Geräten neu (G:19347-19360), und danach ist `mrope_identity = !geni` (G:19371).
- Regel: Pausierte Slot-Reads laufen erst weiter, wenn Region 0 wieder Identität ist; vor dem Fortsetzen wird die Identität neu aufgebaut (G:19281).
- Später möglich: eine RoPE-Basis pro Bind mit Identitäts-Assert.

**Quiesce = `run()` zurückgekehrt (gedrainet):**
- Angefordert über `should_yield` an `pos_ok` (P:3529, RY:39-44, G:20860-20861).
- Lehnt `pos_ok` ab (erster Chunk, Rest ≤ max(chunk, short_read)), wartet die Quiesce bis zum Ende des Runs. Nie an einer Nicht-`pos_ok`-Stelle stoppen.
- Quiesce wird nötig vor:
  - Restore/Kopie (`direct_slot_copy`/`sync_all` G:16087-16125, G:20109);
  - Vision/GENI (G:19347-19360);
  - `ensure_batch_layouts`/Capture/Malloc/Free (G:21108-21112);
  - `adapt_tick`/`apply_pending` (G:18772, 17655);
  - `nan_flush` (G:19486);
  - VRAM, SAVE/RESTORE (G:18752-18768);
  - jedem Main-Prompt-Read (siehe Invariante);
  - dem Abschluss-Fenster auf `ver`.
- Kein Quiesce bei BSTOP, BYIELD, BDROP und reinem Bookkeeping (G:18644-18664, 18688, 18735).
- `cudaDeviceSynchronize` durch Stream-/Event-Syncs ersetzen kommt später, als eigener Unterschritt.

**Startup:** alle Layouts mit Gruppenbreite ≤2 vorab capturen; `set_no_capture(true)`, solange ein Read aktiv ist. Im exklusiven Abschluss gilt S3/D2.

**Gate:** Den requestunabhängigen Teil abtrennen (G:21039-21110). Den Teil pro Segment beibehalten (G:21041, Bilder G:21075). `admit_slot>=0` entfällt für den Thread.

**STOP und Abbruch (neu):**
- `should_stop` pro ReadCtx. Der globale `stop_req` (G:15424/15441) gilt nur für Solo- und Abschlussphase und wird pro Phase zurückgesetzt.
- Der Abbruch eines Reads stoppt und drainiert nur diesen Run. **Er ruft nie `release_gpu_waits`** (G:21231-21237, V:624-633): Das würde Decode-Fenster anderer Slots ohne Eingaben weiterlaufen lassen.
- Jeder Pfad mit `release_gpu_waits` bleibt fatal (`_Exit`, G:21370-21383).
- BRERR nur für überlebbare Ursachen: #3350-OOM, BSTOP, Test-Faults.
- **Nach Abbruch** (`"cancelled"` vor dem `ple_prev`-Rückschreiben, P:3519 vs. P:6428): Slot auf `cached=false, partial=false` setzen, ReadCtx-Checkpoints nach dem letzten vollständigen Satz verwerfen.

**Server, N=1:** BREAD gibt den `ctl`-Lock frei [R: server.py:1621], BPP für den Slot, BREADY → erneuter `BGEN yslot=`.

**Exaktheit:**
- #88-Satz.
- `STRATA_READS_TEST_SHUFFLE` (≥3 Seeds): Admissions und Abschlüsse kommen zufällig verzögert. **Mit gemischten Bild-Requests, kurzen/seriellen Segmenten, Loans, BSTOP-Abbrüchen und SLOT_PARK-Captures.**
- ASan/TSan-Build; bt16, compare_replies, R3.

**Bestanden:**
- Eine Admission ≥ 8K, die während eines langen Reads ankommt (heute ein Yield-Fall), hat TTFT ≤ 0,8× PROD derselben Klasse.
- Das alte Kriterium „≤4K: TTFT < 1,5 s“ entfällt: Es ist heute schon erfüllt (d2 S1: 0,83-0,91 s), und ≤4K läuft nie über den Thread.
- A/B-Kriterien; Wall ≤ PROD +2 %; Read-Rate ≥ 0,95× PROD-Overlap.
- Die Laufzeitlücke für `adapt_tick` (Experten-Tier) wird gemessen.

### S6 — N bis 4, ReadArbiter (P4a, 5,5 Tage)

**Scheduler:** `read_sched.hpp` (L7 f6f2a9c6: SRPT, `max_wait`, `reads_limit`=1 pro Gruppe, `may_read`, RY:55) plus Hintergrundklasse `max_tokens≤1` plus Abrechnung in Stage-0-ms.

**Ablauf:**
- Ereignisgetrieben: Gewechselt wird nur bei Ankunft eines kürzeren Reads oder bei Ablauf von `max_wait`.
- **Mindestquantum ≥ 32 Chunks** (`STRATA_READS_MIN_CHUNKS`).
- Wechsel = `should_yield` an `pos_ok` → `run()` drainiert (P:8072) → neuer Bind mit allen Membern aus S5.
- Im Normalfall ist ein Read aktiv. Die anderen warten **im Slot**, ohne Kopie.

**Invariante, festgeschrieben:** `run()` setzt `yielded_at_` (P:8004) und `cuda_err_` (P:8070) pro Run zurück. Das ist nur sicher, weil Runs streng seriell auf **einem** Thread laufen.

**Server (3 Tage):**
- N=4 BGEN-Tickets „reading“;
- Top-Row-Reservierung (baut auf S1b auf);
- Admission nach echten neuen Tokens nach RAM-Restore (#96; FG_BELOW ll10);
- BREAD/BPP/BREADY/BRERR, BSTOP pro Slot;
- BYIELD nur noch als Fallback, BDROP bleibt.

**Exaktheit:** Shuffle mit 4 Reads, ≥3 Seeds, inklusive der Fälle aus S5. Antworten und alle Checkpoint-Arten identisch zu solo.

**Bestanden:**
- Das RR-Fairness-Kriterium „jeder ≥ 0,8× Gesamtrate/N“ ist gestrichen. Neu: Starvation-Grenze max(Wartezeit) ≤ `max_wait` + 1 Mindestquantum.
- SRPT-Ziel gegen die **gemessene BY_EST-Baseline** aus S0b.6 auf Genesis-Traces neu ableiten, statt des pauschalen „20 %“.
- Erhaltung: Summe der Read-Raten ≥ 0,95× eines Reads allein bei gleicher PRIO.
- A/B-Kriterien, Wall ≤ PROD +2 %, x_d ≥ Wert aus S1.
- Host-RAM für bis zu 4 Checkpoint-Listen gegen die 124-GiB-Untergrenze prüfen.

**Rollback:** `READS_N=1`.

### S7 — Wechsel ohne Drain, ChunkJob (P4b, 4 Tage, bedingt)

Nur bauen, wenn S0b.3/S6 einen Drain-Verlust > 3 % zeigen. Bei ereignisgetriebenem SRPT mit ≥32 Chunks ist das unwahrscheinlich [I].

**Zielbereich korrigiert:** 8-30K-Reads. Reads unter 8192 laufen seriell (G:21041). Ob `PIPE_OVERLAP_MIN` für Slot-Reads sinken darf, ist eine Exaktheitsfrage (anderer Pfad, RY:33-36) und bleibt außerhalb dieses Plans.

**Inhalt:**
- `ReadJob`/`ChunkJob` ersetzen die Member an der Übergabe (P:6347-6351).
- `run_jobs` ohne Drain; Fence pro Read bei `last_of_read`, dort wird `ple_prev` zurückgeschrieben (P:6428).
- PLE-Lookahead nur innerhalb desselben Reads (P:3477-3498, 3660-3711).
- `cuda_err_` pro Job statt kettenweit (P:8070).
- Callbacks mit Read-ID (PH:222-258).

**Invariante:** Jede Stage ist FIFO und hat genau einen Chunk in Flug (P:6345; `hand_buf_` PH:410, P:1262-1266; `stage_live` P:1236-1240; `kv_pending` P:3727). `m.T` friert ein, kein `relayout` (P:2197).

**Exaktheit:** Shuffle mit Quantum = 1 Chunk, ≥3 Seeds, 4 Reads, Längen > 28.672, Checkpoints byte-gleich.

**Bestanden:** GPU1-3-Leerlauf an Read-Grenzen sinkt (nsys); Ø-Latenz der 8-30K-Reads ≥ 5 % besser als S6.

### S8 — Layer-Event-Gate (3,5 Tage, bedingt, unabhängig von S2-S7)

**Das ist eine Decode-Policy, kein Latenzgewinn für Reads.** Unter Burst-Last verlängert jeder Prozentpunkt weniger x_r die Admission-Queue. Deshalb adaptiv: nur aktiv bei Read-Queue ≤ 1, oder ausdrücklich als Teil deiner Entscheidung „Decode wichtiger“.

**V:** pro Stage „Fenster in Flug“ plus Done-Event auf `cs_` nach `cudaGraphLaunch` (V:5142-5145). **Reihenfolge: erst das Event aufzeichnen, dann das Flag setzen.**

**P:4099**, nur Stage 0: alle k Layer `cudaStreamWaitEvent(m.cs, done_ev)`, wenn Decode Guthaben hat (f_d·dt, nur solange Slots dekodieren).

**Stage 1 nur gaten, wenn geprüft ist,** dass deren Decode-Fenster nicht auf ein Event wartet, das der Prompt erzeugt. Stage-1-Fenster spinnen auf dem Übergabe-Flag von Stage 0 (V:5163-5168, `hflag_in_h_`); sonst ist ein Zyklus möglich.

**Env:** `STRATA_S0_GATE=f_d[,k]`.

**Modell [I]:** k=1 ergibt x_d≈0,55, x_r≈0,57, c≈0,92-0,95.

**Exaktheit:** bt16, compare_replies, #88. Per Konstruktion nur ein GPU-seitiger Wait.

**Bestanden:** Span des Stage-0-Fensters ≤ 6-7 ms (heute 12,5 ms [M]); bei gleichem x_r ein höheres x_d als PRIO1, oder das gewünschte x_d mit c ≥ 0,92; A/B-Kriterien.

---

## 5. Aufwand (Agenten-Tage)

| Schritt | Engine | Server | Tests/A/B | Summe |
|---|---|---|---|---|
| S0a Log-Auswertung | – | – | 0,5 | 0,5 |
| S0b GPU-Messung | – | – | 1,5 | 1,5 |
| S1a Server-Diagnose | – | 1 | – | 1 |
| S1 PRIO lastabhängig + #109 | 0-0,5 | 0,5 | 0,5 | 1-1,5 |
| S1b Top-Row-Freihaltung | – | 1 | 0,5 | 1,5 |
| **Bis Gate G1** | | | | **~5,5-6** |
| S2 `bind_session` | 2 | – | 0,5 | 2,5 |
| S3 Read im Slot (+Checkpoints, Park, Segmentregel) | 3,5 | 0,5 | 1 | 5 |
| S4 ReadCtx + Closures + Checks pro Read | 2,5 | – | 0,5 | 3 |
| S5 Thread, Quiesce, Member, M-RoPE, Abbruch | 6 | 1,5 | 1,5 | 9 |
| S6 N≤4, Arbiter | 1,5 | 3 | 1 | 5,5 |
| **Summe ohne bedingte Schritte** | | | | **~31** |
| S7 ChunkJob (bedingt) | 3 | – | 1 | 4 |
| S8 Layer-Gate (bedingt) | 2,5 | – | 1 | 3,5 |
| **mit S7 + S8** | | | | **~38,5** |

Der erste messbare Latenzgewinn aus der Engine kommt frühestens nach S5, also nach ~25 Tagen. Die Server-Schritte S1a/S1/S1b wirken nach ~5 Tagen.

---

## 6. Kritische Risiken

1. **Erwartung:** P4 bringt keinen Durchsatz. Laut Log spart es pro Wechsel nur 50-130 ms Kopie plus einen Drain. Gate G1 entscheidet.
2. **Stille Korruption durch geteilten Zustand** (S3-S5): Schnitt-Checkpoints aus Main, Engine-weites `checks`, globale Prefill-Member, M-RoPE-Region 0, parallele `sp.run`/Loans, hängende Callback-Referenzen. Gegenmittel: die Pflichtfixes oben, Checkpoint-Byte-Vergleich pro Art, Shuffle mit Bildern, Loans und kurzen Segmenten, ASan/TSan.
3. **Pad-Korruption:** `parks()` (G:16804) und Pad-Zeilen (G:17621-17637). Lösung über die Wahl von S plus Assert.
4. **Mischbilder im Cache:** Mount ohne `park_slot`/Capture-Wait (G:17185-17192).
5. **Abbruch-Radius:** `release_gpu_waits` ist nie pro Read; ein CUDA-Fault beendet weiter alles.
6. **Quiesce-Latenz** bis zum Ende eines Segments (`pos_ok`), in S0b messen.
7. **Experten-Tier eingefroren** (G:21055-21071) und Spec-Lanes aus (G:21047, −15-50 % Decode bei wenigen Nutzern, #98), solange Reads laufen.
8. **Top-Row-Engpass:** ohne S1b real weniger als 4 Reads.
9. **BDROP/`drop_park`** (RY:118-130) gegen `reading`/`bg_ready` abgrenzen.
10. **Host-RAM** für 4 Checkpoint-Listen.
11. **Drift:** Alle L7-Engine-Hunks scheitern; der Admissionsblock kollidiert mit Piece-Pfad und PIPED_CONCURRENT (G:21706-22155). Prod-Build-Commit erst belegen.
12. **Messrauschen:** decide2 hatte kein Wiederholungsband. Ohne die neuen A/B-Kriterien rutschen Tail-Regressionen wie #97/#109 durch.

---

## 7. Empfohlene Reihenfolge

1. **S0a** (Logs, sofort, ohne GPU) → **S1a** (Server-Diagnose).
2. **S0b** im abgesprochenen GPU-Fenster.
3. **S1** und **S1b**, als ein gebündelter Deploy wegen des Tier-Fingerprints.
4. **Gate G1** plus deine Entscheidung „heutige oder künftige Last“:
   - Heutige Last oder Gate G1 negativ: Ende nach S1/S1b, optional S8 (adaptiv).
   - Künftige Last und Gate G1 positiv: S2 → S3 → S4 → S5 → S6, danach S7/S8 nach Messlage. S3 wird nicht separat ausgerollt.
5. Den Plan vor dem ersten Code-Schritt in Thread 12 zur Diskussion stellen.

**Relevante Dateien:**
- /media/raid0/StrataQ38FN/Strata-212q50-p1pace/src/program/generate.cpp
- /media/raid0/StrataQ38FN/Strata-212q50-p1pace/src/prefill/prefill.cpp
- /media/raid0/StrataQ38FN/Strata-212q50-p1pace/src/prefill/kernels.cu (3417-3446, globale M-RoPE-Tabelle)
- /media/raid0/StrataQ38FN/Strata-212q50-p1pace/include/strata/prefill/prefill.hpp
- /media/raid0/StrataQ38FN/Strata-212q50-p1pace/include/strata/program/read_yield.hpp
- /media/raid0/StrataQ38FN/Strata-212q50-p1pace/src/core/verify.cpp
- /media/raid0/StrataQ38FN/Strata-212q50-p1pace/src/core/layer.cpp (917-931)
- /media/raid0/StrataQ38FN/Strata-ll7-reads2/include/strata/program/read_sched.hpp
- /media/raid0/StrataQ38FN/Strata-ll7-reads2/include/strata/program/read_plan.hpp
- /media/raid0/StrataQ38FN/linux/perf3/DESIGN-parallel-prefill-4plus8.md (Z. 116: die 1,2 s ohne Quelle)
- /media/raid0/StrataQ38FN/linux/results/decide2-window-20261203-031250/{summary.md,SPLIT/engine.log,SPLIT/server.out,PRIO1S/server.out,*/mt.txt}
- /media/raid0/StrataQ38FN/linux/TESTLOG.md (127-141)
- /media/raid0/StrataQ38FN/linux/configs/production.json

---

## Änderungen nach Review

**Review „exactness“:**

| Punkt | Status | Begründung |
|---|---|---|
| 1 Schnitt-Checkpoints aus Main | **übernommen** | Nachgeprüft G:22408-22409, G:13995. In S3 als Blocker, mit Byte-Test pro Checkpoint-Art |
| 2 Segmente statt eines Runs | **übernommen** | G:21041, G:20395-20400 und RY:33-36 nachgeprüft. Segmentregel (a) in S3 und Gate pro Segment in S5 |
| 3 M-RoPE-Region 0 | **übernommen** | kernels.cu:3417-3446 und G:19371 nachgeprüft. Regel in S5, Shuffle mit Bildern |
| 4 Prefill-Member pro Request | **übernommen** | G:19200 und G:19373 nachgeprüft. Sichern und neu setzen pro Bind (S5) |
| 5 Andere `sp.run`/Loans | **übernommen** | Als Invariante „nur der Read-Thread ruft `sp.run`“ (S5). Die Buffer-Zeilen PH:408-410 sind [R] |
| 6 `checks` im Engine-Scope | **übernommen** | G:13219-13226 und G:19907/19911 nachgeprüft. Checks pro ReadCtx (S4) |
| 7 Quiesce-Definition | übernommen | |
| 8 Abbruchpfad | übernommen | G:21231-21237 und V:624-633 nachgeprüft |
| 9 Abbruch lässt den Slot halb geschrieben | übernommen | P:3519 vs. P:6428 nachgeprüft |
| 10 Park/Capture vor dem Mount | übernommen | G:21660 nachgeprüft |
| 11 Pad-Zeilen | übernommen | S wählen statt Zeilen überspringen; Assert |
| 12 Main-Drafter | übernommen | Ein Race, keine Bitfrage |
| 13 `stop_req` | übernommen | |
| 14 Callbacks als Closures | übernommen | Plus ASan/TSan |
| 15 #97 ist kein Beweis | übernommen | S2-Byte-Test ist das Gate für S3 |
| 16 Geometrie und P:6443 | übernommen | |
| 17-20 | übernommen | |
| 21 Aufwand | übernommen | Neue Tabelle |

**Review „gain“:**

| Punkt | Status | Begründung |
|---|---|---|
| 1 Kopie ~1,2 s widerlegt | **übernommen** | Selbst im Log geprüft: 11-122 ms Übernahme, 66-67 ms Yield-Park. §0 und S3-Kriterium umgestellt, S3 kein Deploy-Schritt |
| 2 Reihenfolge | **übernommen** | Neue S0a, S1a, Gate G1 vor S2 |
| 3 #109-Ursache nur Hypothese, PRIO kostet x_r | übernommen | S1 lastabhängig, Fix nur nach S1a; Tier-Hinweis gilt auch für die Server-Env |
| 4 Quantum 500 ms | **übernommen** | Ereignisgetriebenes SRPT, Mindestquantum ≥32 Chunks |
| 5 RR-Fairness-Kriterium | übernommen | Gestrichen; Starvation-Grenze; BY_EST-Baseline |
| 6 S5-Kriterium schon erfüllt | übernommen | Ersetzt durch eine Relation zu PROD für ≥8K |
| 7 P4 ≈ Yield ohne Kopie | übernommen | Nutzenrechnung in §0 |
| 8 Top-Row | übernommen | Neuer Schritt S1b plus Messgröße S0b.4. Die Verschiebung eines Decoders ist [I], nutzt aber den bestehenden exakten Pfad |
| 9 S7 auf 4-15K | übernommen | Zielbereich 8-30K |
| 10 A/B-Kriterien | übernommen | Verbindlich für alle Schritte |
| 11 Abbruchkriterium | übernommen | Queue-Warten getrennt ausgewiesen |
| 12 S8 ist Umverteilung | übernommen | Adaptiv bzw. als Decode-Policy gekennzeichnet |
| 13 Zitierdrift | übernommen | RY:55; Build-Commit des Prod-Binaries belegen |
| 14 Server-Aufwand | übernommen | S1a/S1b eigene Schritte, Server-Tage erhöht |

**Abgelehnt:** keiner der Punkte.

**Nur teilweise geprüft:** Die Server-Zeilen (server.py:1621, Z. 2705-2890), die Zuordnung der d2-Turn-1-Zahlen und die Buffer-Zeilen PH:408-410 stammen aus den Reviews und sind mit [R] markiert.
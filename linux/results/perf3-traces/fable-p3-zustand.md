# P3/P4: Zustand, der einen Read im Slot brechen kann (Fable-5.2, 03.12. 07:50 MEZ)

Gelesen, nichts geändert. P = Strata-212q50-p1pace/src/prefill/prefill.cpp, PH = include/strata/prefill/prefill.hpp, G = src/program/generate.cpp, RY = include/strata/program/read_yield.hpp (alle @0783b1fc). ll7 = Strata-ll7-reads2 @7b731a76.
Gelesen habe ich `run_impl` von P:3361 bis P:4110 und P:6296 bis P:6465 ganz, die Schichtschleife dazwischen nur an den Stellen, die Sitzungs- oder Chunk-Zustand anfassen (per Suche gefunden). Was dort an Rechen-Scratch liegt, habe ich nicht Zeile für Zeile geprüft.

## Kurzfassung

- **In `Prefill::Impl` selbst steckt wenig Gefährliches.** Was von Chunk zu Chunk lebt, ist Transport oder wird pro Chunk neu aufgebaut.
- **Die zwei stillen Fallen liegen außerhalb, in generate.cpp:** die Pad-Zeilen-Ausnahme für `admit_slot` und die Read-Closures mit ihrem einen Satz Variablen.
- **Die Vorlage aus ll7 bindet nur zwischen Läufen.** Für P3 reicht das. P4 braucht die Sitzung pro Chunk im Hand-off.

## A) Außerhalb von Impl: hier bricht es still

| Stelle | Was dort steht | Warum es P3/P4 bricht | Nötig |
|---|---|---|---|
| G:16801–16806 `ov_layout` / `parks()` | Eine Gruppe darf während eines Reads auf ein breiteres Layout aufgefüllt werden, wenn die Zusatzzeilen kein Gespräch halten. **`b != admit_slot` ist ausgenommen**, Kommentar G:16788: „the slot being read into is overwritten anyway“ | Heute liest der Read in Main, der Slot wird am Ende überschrieben. Mit P3 liest er **im** `admit_slot`. Eine Pad-Zeile schreibt dort Zustand (RY:45–49: „a pad row that writes the slot's state (token 0 at position 0)“) und zerstört den halb gelesenen Prompt. Kein Absturz, nur falsche Tokens | Der lesende Slot zählt ab dem ersten Chunk als geparkt. Die Ausnahme für `admit_slot` entfällt für Reads im Slot |
| RY:45–55 `slot_pad_safe` | Nur die oberste Zeile einer Gruppe liegt nie unter einem aktiven Slot | Deckt den Normalfall. Den Auffüll-Fall oben deckt es nicht | Top-Row bleibt Pflicht, zusätzlich die Zeile oben |
| G:16791, G:16815–16817, `slot_park_blocks` G:17021 | STRATA_SLOT_PARK / PARK_CAPTURE: Das Gespräch eines beendeten Slots wird asynchron herauskopiert und erst beim Überschreiben in den Cache gelegt | Mit P3 beginnt das Überschreiben beim ersten Chunk, nicht erst bei `copy_to_slot`. Läuft die Aufnahme des Vorgängers noch, landet ein gemischter Zustand im RAM-Cache und fällt erst bei einem späteren Restore auf | Vor dem ersten Chunk: Aufnahme des Vorgängers abwarten und `slot_park_put` ausführen |
| G:14277–14313 `on_stage_chunk` | Fängt `stage_ss` = die **Main**-Sitzung der Stufe (G:14279), `part_next[i]`, `cur`, und legt Teile in `part_at[done]` ab | P3: Der Checkpoint-Teil käme aus Main statt aus dem Slot. P4: `part_at` ist nur nach Position geschlüsselt. Zwei Reads mit einem Checkpoint an derselben Position (z. B. 8192) mischen ihre Stufen-Teile zu einem Satz | Sitzung, `part_next`, `part_at`, `cur` pro Read. Schlüssel (Read, Position) |
| G:14121–14167 `on_chunk` | `cur[p0+t+1]` für die Folge-Tokens, `mtp` (ein Drafter, Zellen nach absoluter Position), `pp_reached`/`pp_t0`/`pp_total`/`pp_next_check`, die Zeile `PP …` ohne Read-Kennung | P3: Der Drafter bekommt die Zellen des Slot-Gesprächs in den Main-Drafter geschrieben. Das passt nur, wenn der Abschluss über Main sie dort erwartet. P4: Zellen zweier Gespräche an derselben Position überschreiben sich | Pro Read: `cur`, `pp_*`, Drafter-Ziel. `PP` mit Slot |
| G:13928 `part_next`, G:20366–20375, G:20920 | Die Yield-Übergabe trägt `part_next` schon pro Slot (`partial_part_next`) | Zeigt, welche Felder der heutige Yield als Read-Zustand kennt: Plan, Checkpoint-Fortschritt, Cut-Ursprung (RY `drop_park` setzt genau diese zurück) | Diese Liste ist der Kern von `ReadCtx` |

## B) In Impl und in `run_impl`: Lebensdauer und was beim Wechsel passieren muss

| Feld / Stelle | Lebensdauer | Beim Sitzungswechsel | Risiko |
|---|---|---|---|
| `m.ss` → `core::SessionState& ss` (P:3369) | pro `run_impl`-Aufruf gebunden. Stufe 0: ganzer Lauf. Stufen 1–3: ein Aufruf je Chunk (P:6354–6368) | P3: vor dem Lauf binden, wie ll7. P4: Stufe 0 braucht einen Aufruf je Chunk oder einen Zeiger statt der Referenz | hoch, aber sichtbar |
| `prev[2]` / `ss.ple_prev` (P:3427, P:3717, zurück erst P:6428) | lauflokal, am Laufende in die Sitzung | steht in der Sitzung. Bei einem Aufruf je Chunk stimmt es von selbst | niedrig |
| PLE-Vorgriff: `ple_next`, `ple_buf` (P:3496–3498, P:3660, P:3702–3711), Puffer `ple_emb_host[2]`, `ple_rows[2]`, `ple_copied[2]`, `ple_compact[2]` | Future lauflokal, Puffer in Impl. Liest den **nächsten Chunk desselben Laufs** | P4: Der nächste Chunk gehört evtl. einem anderen Read. Bei einem Aufruf je Chunk entfällt der Vorgriff (`c0 + C < n` ist falsch). Mit `--ple-io ram` kostet das wenig | mittel, nur P4 |
| PLE-Gewichte: `ss.ple.consts/table/w/scratch`, Historie `ss.ple.hist` (P:3481–3494, P:4126–4170) | Sitzung | Slot-Sitzungen tragen nur die Historie (`ss.ple_hist`), nicht `ple`. ll7 nimmt Gewichte aus der Init-Sitzung. **Neu seit ll7:** `gather_raw_iq4nl` (P:3489) muss mit umgestellt werden | mittel, würde abstürzen statt still zu brechen |
| KV-Staging-Pool `m.stage`, `ident_table` (P:4356–4367) | pro Schicht und Chunk neu aus `st.host` gefüllt | kein Übertrag. Muss nur aus der gebundenen Sitzung lesen | niedrig |
| `kv_pending`, `kv_ready`, `kv_released` (P:3727–3755, P:4359–4364) | `kv_pending` ist **pro Chunk** deklariert. Prefetch gilt der nächsten QSA-Schicht desselben Chunks | kein Übertrag über Chunks | niedrig |
| Pool-Größe aus der Init-Sitzung: `take_stage` (P:1310–1335) | einmal bei `init` | Pool existiert nur, wenn die **Init**-Sitzung streamt, und ist nach deren `n_pages` und Format bemessen. Slot-Sitzung muss dasselbe `kv_mode`, Format, `n_pages` haben | mittel, einmalige Prüfung beim Binden |
| Hand-off: `hand_buf_`, `m.hand[2]`, `hand_done`, `hand_ev`, `hand_worker`, `next_run_`, `next_err_` (P:6319–6369) | pro Stufe, wechselt je Chunk | Transport, hängt an keiner Sitzung. Bleibt gültig, solange Chunks streng der Reihe nach durch jede Stufe gehen | niedrig |
| Briefkasten der Folgestufe: `hand_in_`, `hand_ev_`, `hand_pieces_`, `single_chunk_`, `pipe_chunked_` (P:6347–6351) | je Chunk gesetzt, nachdem die Folgestufe ihren vorigen Chunk beendet hat | **Hier gehört der Sitzungszeiger hin.** Ein gemeinsames „aktuelle Sitzung“-Feld wäre ein Rennen, weil Stufe k Chunk c liest, während Stufe k−1 schon Chunk c+1 eines anderen Reads hat | hoch, nur P4 |
| `force_chunk_`, `single_chunk`, `C` (P:3364, P:3440–3447) | pro Lauf | Das Raster muss das des ungeteilten Reads bleiben. `force_chunk(chunk, single, planned)` (PH:125) gibt es dafür schon. Bei einem Aufruf je Chunk muss `single=false` erzwungen werden | mittel |
| `m.ids_identity` (P:3468) | pro Lauf neu geschrieben | sitzungsunabhängig | keins |
| Experten-Ring `stage_live`, `used`, `used_of`, `copied` (P:3868, P:4014–4027) | über Chunks | sitzungsunabhängig, und mit allen Experten im VRAM leer | keins |
| `static KvaTap kva_capture`, `kva_oracle` (P:3392–3393) | prozessweit, „one cold read at a time“ | nur mit STRATA_KVA. Für P4 dann falsch | keins in Produktion |
| `kva_floor_`, `stopped_at_`, `yielded_at_`, `chunk_t0_`, `cuda_err_`, `stats_` | pro Lauf bzw. Zähler | pro Read auswerten, sonst Diagnose | niedrig |
| CPU-Anteil, Peer, Helper, `warm_prev`, Taps | laufen im Overlap-Pfad nicht (`overlap_safe`, PH:318–325) | – | keins |

## C) Was die ll7-Vorlage abdeckt

- `bind_session` (ll7 PH:173): „Set on every stage before `run` and back to null after it, **with no run in flight**“. Das ist P3.
- Sie stellt um: `ss`, die PLE-Historie (`ss.ple_hist`), `ple_prev`. Gewichte, Tabelle und Konstanten bleiben die der Init-Sitzung.
- Sie stellt nicht um: alles aus Abschnitt A.

## D) Testvorschlag

1. **Byte-Vergleich pro Stufe** nach dem Read im Slot gegen den Read über Main: GDN-Zustand, K/V (VRAM und Host-Kopie), Indexer, PLE-Historie, `ple_prev`, Checkpoint-Teile. Das trennt P3-Fehler von allem anderen.
2. **`STRATA_PIPE_OVERLAP_FORCE_PADUP=1`** (G:408–412) in jedem Identitätslauf. Gezählt: In beiden Fenstern von heute steht bei allen 264 überlappten Reads „0 group starts padded up, 0 waited“, im Produktionslog seit dem 09.11. bei allen 9.252. Die Falle aus Abschnitt A löst im Normalbetrieb also nie aus und bleibt ohne den Schalter unentdeckt.
3. **Vorgänger im Slot:** Der Top-Row-Slot hält ein frisch beendetes Gespräch, dessen Aufnahme noch läuft, wenn der Read beginnt. Danach das Vorgänger-Gespräch aus dem Cache holen und vergleichen (`STRATA_SLOT_PARK_VERIFY`, `STRATA_PARK_CAPTURE_VERIFY`).
4. **Zwei Reads mit Checkpoints an denselben Positionen** (beide ab 0, beide länger als 16k) und danach Restore aus den Checkpoints. Das trifft `part_at`.
5. **Shuffle über mehrere Seeds** erst für P4, mit denselben fünf Größen aus Punkt 1 als Vergleich und nicht nur den Antworten.

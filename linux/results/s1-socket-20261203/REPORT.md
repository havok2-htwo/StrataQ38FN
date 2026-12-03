# S1 Socket: wohin die ~0,5 s pro Request gehen, was vermeidbar ist, und das GPU-Fenster (2026-12-03, Endbericht)

Alles hier war read-only. Production wurde nicht neu gestartet, keine Config geändert, keine Requests an 8090 geschickt, keine GPU genutzt. Parsing lief unter `nice -n 19 taskset -c 0-31`. Geschrieben wurde nur unter `/media/raid0/StrataQ38FN/linux/results/s1-socket-20261203/`.

**Grundlagen**
- Daten: `requests.csv`, `tables.md`, `decomposition.md`, `code-map.md`.
- Hebel-Entwurf: `levers.md`.
- Reviews: `review-attribution/` (Skripte und `sample30.txt`) sowie `review-exactness/REVIEW.md`.
- Population-Matrix dieses Berichts: `final/matrix.py`.

**Labels:** [M] gemessen aus Logzeilen, [C] im Code gelesen, [I] gefolgert.

**Refs**
- G = `Strata-212q50-p1pace@0783b1fc/src/program/generate.cpp`. Die park- und checkpoint-Logik ist identisch mit 8b46bbdf; dort sind es nur +194 eingefügte Zeilen (read_yield, decode_floor) [C].
- CS = `src/core/conversation_state.cpp`
- SN = `src/core/conversation_snapshot.cpp`
- PF = `src/prefill/prefill.cpp`
- RY = `include/strata/program/read_yield.hpp`
- CC = `include/strata/core/conversation_cache.hpp`
- SRV = `Strata-143-prod@07322ee1/serve/server.py`
- CFG = `linux/configs/T16-212q-v31-prod262r-vision-cpu-perf3.json`, Env-Block Zeilen 66–120.

---

## 0. Kurzfassung

1. **Basis 12-02 [M]:** Auf dem 8b-Prod-Tag 2026-12-02 kostet ein Request im Mittel 947 ms prompt_ms. Davon sind 23 % geloggte Kopien (give-back, RAM-restore, park). 77 % sind „unlogged", inklusive echter Read-Compute. Dazu kommen 1.496 s/Tag main→slot-„takes" außerhalb von prompt_ms.

2. **Neuer Hauptbefund [M][C]:** Ein großer Teil des „kontextabhängigen" Anteils ist ein Checkpoint-Term, kein Kontext-Term.
   - `park_capture_job` kopiert zuerst alle Checkpoints tief (G:17725-17726, 12 × ~118 MB, first-touch mmap).
   - Erst danach startet die abbrechbare K/V-Capture (G:17740).
   - Wer auf diesen Job wartet, wartet die ganze Checkpoint-Kopie ab. Das passiert an zwei Stellen:
     - beim Solo→Batch-Switch: `park_capture_take(due=false)`, cancel und `park_threads.wait()`, G:18013-18016; die Capture wird verworfen;
     - beim nächsten Request nach einer Batch-Admission: `slot_chain_settle` → `park_threads.wait()`, G:17956; die Kopie wird benutzt.
   - Keine der beiden Wartezeiten hat eine Logzeile.

3. **Exakt vermeidbar** (12-02-Basis, 8b + alter Server) [I]:
   - In prompt_ms ≈ 3.200–3.900 s/Tag, also 16–19 % von Σprompt_ms bzw. ≈ 150–180 ms pro Request im Mittel.
   - Dazu ≤ 450 s/Tag takes, die die nächste Admission verzögern.
   - Davon sind ~1.330 s billig erreichbar (L1a, 0,5 Agent-Tage).

4. **Nächster Engineering-Schritt:** L1a bauen (Checkpoint-Kopie überspringen, wenn die Capture abgebrochen ist; nur `slot < 0`), dazu zwei Log-Felder `cancel_wait_ms` und `settle_wait_ms`. Danach L1b entwerfen: geteilte, unveränderliche Checkpoints mit Ownership-Regeln für Pool und Move.

5. **Vorbehalt [M]:** Alle s/Tag-Zahlen gelten für 8b46bbdf + alten Server (vor 07322ee1) mit Split 14,26,37. Die Switch-Häufigkeit ist Serverpolitik und auf 07322ee1 unter Last noch nicht gemessen.

---

## 1. Wohin die Zeit geht

### 1.1 Tagesbilanz 2026-12-02 (8b46bbdf, Split 14,26,37) [M]

| Posten | s/Tag | Anteil an Σprompt_ms | Requests |
|---|---|---|---|
| Σ prompt_ms | 20.488 | 100 % | 21.632 (Ø 947 ms) |
| slot→main give-back (in prompt_ms) | 3.464 | 16,9 % | 8.897 |
| RAM/tier restore (in prompt_ms) | 959 | 4,7 % | 3.595 |
| park (geloggt, in prompt_ms) | 235 | 1,1 % | – |
| unlogged rest (inkl. Read-Compute) | 15.809 | 77,2 % | – |
| main→slot „takes" (**nach** prompt_ms, vor der nächsten Admission) | 1.496 | (7,3 %) | 13.555 |

Vorbehalte zum Tag [M]:
- 12-02 ist kein voller Prod-Tag. Es gab Engine-Restarts um 20:52 und 23:35, und die Stunden 21–23 haben nur 280, 258 und 103 Requests.
- Die Woche 11-26..12-02 zeigt dasselbe Muster: 65–77 % unlogged, 16–29 % give-back (tables.md, „Share of total prompt_ms").

### 1.2 Sich gegenseitig ausschließende Populationen, 12-02 [M]

Quelle: `final/matrix.py`. Jede Zeile ist genau einmal gezählt. Alle Spalten außer takes liegen in prompt_ms.

| Population | n | Σprompt s | davon give-back s | restore s | park s | unlogged s | takes s (außerhalb) | unlogged p50 ms | Checkpoints des Vorgängers p50 |
|---|---|---|---|---|---|---|---|---|---|
| P1 1 Token nach Solo = Switch solo→batch (BGEN, live) | 3.795 | 1.064 | 0 | 0 | 0 | 1.063 | 502 | 303 | 12 |
| P2 1 Token nach Batch = batch→solo (aus Slot) | 3.693 | 1.957 | 1.540 | 0 | 1 | 416 | 2 | 30 | 11 |
| P3 live, >1 neu, nach Solo | 3.096 | 2.449 | 0 | 0 | 105 | 2.345 | 0 | 613 | 12 |
| P4 nicht-live nach Solo (due park) | 1.186 | 1.929 | 72 | 142 | 119 | 1.590 | 1 | 489 | 11 |
| P5 >1 neu nach Batch, mit chain_settle | 9.330 | 12.461 | 1.793 | 800 | 0 | 9.856 | 939 | 549 | 11 |
| P6 >1 neu nach Batch, ohne settle | 532 | 628 | 58 | 16 | 10 | 540 | 51 | 508 | 1 |
| Σ | 21.632 | 20.488 | 3.464 | 959 | 235 | 15.809 | 1.496 | | |

Lesart:
- **P1:** 1 neues Token, aber 303 ms p50 „unlogged". Das ist fast reine Wartezeit auf die verworfene Capture (§2).
- **P2:** Die Kosten stecken im geloggten give-back (p50 423 ms). Deshalb war P2 als „Kontrollgruppe" ungeeignet; siehe Korrekturen §6.

### 1.3 Tabelle neue Tokens × wiederverwendeter Kontext, 8b-Ära, 2026-12-02 [M]

Werte sind p50 in ms, die Komponentenspalte ist der Mittelwert. Volle Tabelle mit p90: `tables.md`.

| neu \ reused | n | prompt p50 | give-back p50/p90 | restore p50/p90 | unlogged p50 | Ø prompt = park + s→m + restore + unlogged | takes p50 (danach) |
|---|---|---|---|---|---|---|---|
| 1-64 \ <8k | 527 | 71 | 0/244 | 0/80 | 36 | 145 = 5 + 65 + 23 + 52 | 13 |
| 1-64 \ 32-64k | 1.121 | 323 | 0/402 | 0/0 | 206 | 358 = 0 + 168 + 1 + 189 | 65 |
| 1-64 \ 64-128k | 2.443 | 332 | 0/447 | 0/0 | 297 | 411 = 0 + 191 + 3 + 217 | 98 |
| 1-64 \ ≥128k | 3.323 | 428 | 0/580 | 0/0 | 292 | 493 = 1 + 253 + 3 + 236 | 162 |
| 257-512 \ <8k | 188 | 378 | 0/0 | 0/0 | 370 | 417 = 4 + 4 + 4 + 405 | 4 |
| 257-512 \ ≥128k | 1.812 | 734 | 0/359 | 0/369 | 481 | 750 = 10 + 146 + 125 + 469 | 153 |
| 513-1024 \ <8k | 574 | 476 | 0/0 | 0/0 | 456 | 529 = 35 + 1 + 4 + 488 | 5 |
| 513-1024 \ ≥128k | 1.654 | 844 | 251/372 | 0/338 | 622 | 879 = 7 + 196 + 79 + 596 | 150 |
| 1025-2048 \ <8k | 467 | 575 | 0/0 | 0/0 | 544 | 635 = 44 + 4 + 4 + 583 | 6 |
| 1025-2048 \ ≥128k | 962 | 994 | 0/379 | 0/333 | 758 | 1.121 = 25 + 250 + 75 + 771 | 149 |

Fables Δ (≥128k minus <8k, Mittelwerte), aufgeteilt [M]:

| neu | Δ prompt | Δ give-back | Δ restore | Δ unlogged | Δ park |
|---|---|---|---|---|---|
| 1-64 | +348 | +188 | −20 | +184 | −4 |
| 65-256 | +466 | +169 | +71 | +226 | +1 |
| 257-512 | +333 | +142 | +120 | +65 | +6 |
| 513-1024 | +350 | +195 | +75 | +108 | −28 |
| 1025-2048 | +486 | +246 | +71 | +188 | −19 |

### 1.4 8b-Woche nach Quelle, 1–64 neue Tokens [M]

| Quelle | reused | n | prompt p50 | give-back p50 | restore p50 | unlogged p50 | takes p50 |
|---|---|---|---|---|---|---|---|
| live | <8k | 831 | 47 | – | – | 47 | 13 |
| live | 32-64k | 2.569 | 313 | – | – | 313 | 63 |
| live | ≥128k | 7.392 | 298 | – | – | 298 | 167 |
| slot | <8k | 906 | 160 | 150 | – | 1,5 | 5 |
| slot | ≥128k | 8.769 | 663 | 496 | – | 215 | 147 |
| ram | <8k | 635 | 203 | – | 164 | 38 | 13 |
| ram | ≥128k | 446 | 712 | – | 333 | 355 | 148 |

Live-Turns mit ≥32k Kontext haben ~300 ms unlogged, und zwar flach über den Kontext. Das passt zum Checkpoint-Term, nicht zum Kontext (§2).

### 1.5 p1pace-Ära (Engine 43299e95/0783b1fc, Split 12,25,37) [M]

Prod seit 12-03 03:58, nahezu idle, 263 ganze Reads:

| neu \ reused | n | prompt p50 | Ø = park + s→m + restore + unlogged |
|---|---|---|---|
| 1-64 \ <8k | 18 | 148 | 201 = 50 + 13 + 86 + 52 |
| 1-64 \ 32-64k | 12 | 218 | 236 = 0 + 120 + 0 + 116 |
| 257-512 \ <8k | 8 | 342 | 315 = 9 + 0 + 0 + 306 |
| 513-1024 \ <8k | 34 | 362 | 464 = 61 + 8 + 0 + 394 |
| 1025-2048 \ 64-128k | 13 | 945 | 922 = 209 + 0 + 0 + 713 |
| 2049-8192 \ <8k | 18 | 1.052 | 1.144 = 26 + 0 + 0 + 1.118 |

Bench decide2 (p1pace), cold/kurz, <8k Kontext, prompt p50:

| neu | Split 12,25,37 | Split 14,26,37 |
|---|---|---|
| 1-64 | 92 (n=79) | 98 (n=74) |
| 65-256 | 149 (n=178) | 148 (n=87) |
| 257-512 | 210 | 209 |
| 1025-2048 | 385 | 393 |

Lesart [M][I]:
- Die schnelleren Short-Reads im Bench (Gemini: 100 vs 250 ms) kommen vom Workload: cold, <8k, keine Checkpoints, keine Switches. Weder der Split noch p1pace erklären sie; 14,26,37 auf p1pace liefert dieselben Zahlen.
- Die p1pace-Prod-Daten sind zu dünn für Zellenaussagen.
- Der Checkpoint-Term besteht auf p1pace weiter [M]: Switch-BGEN mit 1 Checkpoint → 46 ms, mit 12 Checkpoints → 300 ms (n = 11).
- 1-Token-Anteil:

  | Ära | Anteil 1-Token-Requests |
  |---|---|
  | p1pace-Prod | 7,9 % |
  | 12-02 | 34,6 % |

  Das ist bei Idle-Last nicht schlüssig, zeigt aber, dass die Switch-Quote nicht stabil ist.

### 1.6 Kopierkosten (lineare Fits, ms = a + b·ktok) [M]

| Kopie | 8b-Woche | p1pace-Prod |
|---|---|---|
| slot→main give-back | 206 + 1,35/ktok (n=96.422) | 247 + 1,73/ktok (n=16) |
| RAM restore | 172 + 1,02/ktok | 95 + 0,78/ktok (n=38) |
| main→slot takes | 17,6 + 0,76/ktok | 9,6 + 0,85/ktok |

Die give-back-Konstante je Typ (12-02) [M]:
- „all it holds … moved" (4.133 Zeilen, alles BGEN): a = 108 ms, p50 unter 16k aber nur 2,5 ms.
- „… of its own" ohne „moved" (4.053 Zeilen, davon 3.822 batch→solo): a = 242 ms, p50 unter 16k 178 ms.

Der Fixanteil hängt also an der **kopierten** (nicht verschobenen) Checkpoint-Kette [I].

---

## 2. Der Checkpoint-Term: Mechanismus und Belege

### Code [C]
- **Konfiguration:** Prod setzt `STRATA_PARK_CAPTURE=1` (CFG:102), `STRATA_CONV_MMAP=1` (CFG:100) und `MALLOC_MMAP_THRESHOLD_=1048576` (CFG:84), sowie `--prompt-cache 12` und `--prompt-cache-every 8192` (CFG:41-44).
- **Start der Capture:** Nach einem Solo-Request startet `park_capture_start` `park_capture_job` auf den Park-Threads.
- **Erste Aktion jedes Stage-Threads:** `conversation_checkpoints_stage_copy(checks, …)` (G:17725-17726, CC:188-218). Das ist eine Tiefkopie aller Checkpoint-Teile in frische, first-touch gefaultete Vektoren.
- **Abbrechbar ist erst die K/V-Capture danach** (`how.cancel = &apark.cancel`, G:17740).
- **Switch (P1):** `park_capture_take(due=false)` setzt cancel und wartet dann mit `park_threads.wait()` (G:18013-18016).
  - Die Checkpoint-Kopie ist nicht abbrechbar.
  - Danach wird die Capture verworfen, oder bei Vollständigkeit als K/V behalten (`conversations.retain`, G:18027-18031).
  - Es gibt keine Logzeile; nur der due-Zweig gibt `wait_ms` aus.
- **Settle (P5):** `slot_chain_start` (G:17788ff) startet denselben Job, und zwar im `slot >= 0`-Zweig, der nur die Checkpoint-Kopie macht (G:17727-17731).
  - `slot_chain_settle` wartet beim nächsten Request mit `park_threads.wait()` ohne cancel (G:17955-17956).
  - Diese Kopie wird **benutzt**. Deshalb kann L1a sie nicht sparen, nur L1b.
- **Versteckte Zeit:** Nach einem verworfenen Take reiht `park_capture_discard` ein munmap von ~1,4 GB auf den Park-Threads ein (G:17765).
  - `ParkThreads::start` wartet zuerst auf diese Runde (G:2724: `wait(); // (the round before…)`).
  - Diese Wartezeit liegt zwischen BADM und dem nächsten Kommando und steht in keiner Spalte.
- **Stall statt TTFT:** `park_threads.wait()` pumpt keine Decode-Fenster. Der P1-Stall trifft also alle Slots, und für den Switch-User ist er ein Stopp mitten im Stream, keine First-Token-Latenz [C].

### Messung [M]
- **Kontext oder Checkpoints:** Bei 1-Token-Live-Zeilen nach Solo mit fixer Checkpoint-Zahl 12 ist unlogged p50 flach über den Kontext: 316/309/304/299/293 ms von <110k bis 300k.
- **Pro Checkpoint:** Über die Checkpoint-Zahl steigt es um ~24 ms pro Checkpoint, von 47 ms (1) auf 308 ms (12). Sauber gefiltert sind es 16.177 Zeilen, p50 303 ms, Steigung 24,5 ms.
- **Kleiner Kontext:** Sample #8 (Log 12458241-12458248) zeigt 265 ms bei nur 11,6k Kontext mit 9 Checkpoints.
- **Gegenprobe über due-Captures nach Solo** (8b-Ära, n = 33.450): capture_ms = 24 + 18,3 × prev_ckpts + 2,0 × prev_ktok. Das sind ~18 ms pro Checkpoint, während daneben dekodiert wird.
  - Die übrigen ~80 ms der ~300 ms Switch-Wartezeit sind noch nicht erklärt: K/V-Capture bis der cancel greift, oder Contention [I].
- **Settle-Term:** Regressiert man auf die Checkpoints des **Vorgängers**, steigen Zeilen nach einer Batch-Admission mit Slot-Park ebenfalls:
  - +13,6 ms je Vorgänger-Checkpoint (Slot-Quelle, n = 8.263);
  - +15,7 ms (RAM-Quelle, n = 2.772);
  - 1-Token nach Batch mit 11 Vorgänger-Checkpoints: p50 132 ms, p90 330 ms, gegenüber 5 ms bei 0 Checkpoints.
  - Beispiele: Sample #10 (Log 12502667-12502675) hat 394 ms, Sample #13 (12316067-12316075) hat 340 ms.
- **Gap-Abhängigkeit:** Nach Solo existiert die Steigung bei 65–2048 neuen Tokens nur, wenn der nächste Request innerhalb ~1 s kommt:

  | Gap | Steigung pro Checkpoint |
  |---|---|
  | ≤ 1 s | 19 ms |
  | 1–3 s | 1,6 ms |
  | > 3 s | ≈ 0 |

  Das passt zu einer Kopie, die noch läuft, wenn der Nachfolger ankommt [I].
- **Joins:** Die Handprüfung von 30 Requests (`sample30.txt`) ergab 30 von 30 korrekte Joins. Für alle Switch-Zeilen gilt n == prev_n + prev_gen, also handelt es sich um dieselbe Konversation.

---

## 3. Was vermeidbar ist (12-02-Basis, 8b + alter Server)

| Hebel | Population (§1.2) | Einsparung prompt_ms s/Tag | Einsparung takes s/Tag | pro betroffenem Request |
|---|---|---|---|---|
| L1a: verworfene Capture überspringt die Checkpoint-Kopie | P1 (3.795 × ~260 ms ≈ 990 s) + P3 (3.096 live, ~9,6 ms/ckpt bei kurzem Gap ≈ 340 s) | ~1.330 (6,5 %) | – (verkürzt das versteckte munmap) | ~260 ms Stall (P1) |
| L1b: geteilte, unveränderliche Checkpoints (zusätzlich zu L1a) | P5 + P2/P4-Anteile (Settle, ~13,6 ms × Σprev_ckpts über ~12.800 Zeilen) | +~1.600 | Teile von G:24255 (überlappt L4) | ~150 ms bei 11 Checkpoints |
| L3′: give-back move statt copy der eigenen Checkpoint-Kette (batch→solo) | P2 (Fixanteil p50 178 ms bei <16k × 3.693) | 0–700 (Obergrenze) | – | ≤ ~180 ms |
| L5: direkter give-back aus Checkpoint | 706 Checkpoint-give-backs (266 über 1 s = 419 s) | ~300 | – | ~1,2–1,5 s |
| L4: Delta-takes main→slot | 4.368 give-backs mit takes; größenproportionaler Anteil | – | ≤ ~450 | ≤ ~95 ms bei 128k+ |

Summe exakter Hebel [I]:
- **Ohne L1b:** ≈ 1.630–2.330 s prompt_ms + ≤ 450 s takes. Das sind 8–11 % von Σprompt_ms bzw. ≈ 75–110 ms pro Request im Mittel.
- **Mit L1b:** ≈ 3.230–3.930 s prompt_ms (16–19 %) + ≤ 450 s takes. Das sind ≈ 150–180 ms pro Request im Mittel.
- Die Überlappung L1b/L4 in takes (BADM-Checkpoint-push_back, G:24255) ist nicht herausgerechnet; die takes-Zahl ist eine Obergrenze.

Nicht exakt oder unbekannt:
- **L2, weniger solo↔batch-Switches:** Die 7.488 1-Token-Requests (P1 + P2) kosten 3.021 s prompt_ms + 505 s takes = 3.526 s (~17 %). Nach L1a bleiben ≤ ~2.540 s, abzüglich verlorener Solo-Decode-Geschwindigkeit. Ob das token-identisch ist, ist unbekannt (Batch-Row vs. Solo-MTP-Pfad). Die Zahl hängt an Serverpolitik und Ära.
- **L8, Read im eigenen Slot:** ≤ 4.400 s, überlappt L1/L3/L4, 5–10 Tage, hohes Risiko.

Der unvermeidbare Rest von ~12.000 s/Tag ist im Wesentlichen echte Read-Compute (Unlogged-Fit: 123 + 2.689 ms/ktok neu bei ≤ 64 neu; 285 + 225 ms/ktok bei 65–512), Restore- und give-back-Bytes sowie Pipeline-Drain [I].

---

## 4. Hebel-Rangliste nach den Reviews, mit Exaktheitsurteil

| Rang | Hebel | Exaktheit | s/Tag (12-02, 8b + alter Server) | Aufwand (Agent-Tage) | Bedingungen aus dem Exaktheits-Review |
|---|---|---|---|---|---|
| 1 (Wert) | **L1b** geteilte, unveränderliche Checkpoints (entfernt die Kopien G:17725, G:17770, G:17979, G:24255) | exakt nur mit Ownership-Regeln [C] | ~2.900 inkl. L1a-Anteil | 2–3 | CKPT_POOL (G:24252-24256) darf nur Buffer mit refcount 1 recyceln. SLOT_CKPT_MOVE (G:24240-24250) darf geteilte Buffer nicht verschieben. Die veränderlichen Felder (`used`, `pinned`, `slot_turn`, `dev_tag`) bleiben pro Kopie. Sonst überschreibt der Pool still den Zustand einer geparkten Konversation. |
| 1 (zuerst bauen) | **L1a** verworfene Capture überspringt die Checkpoint-Kopie (G:17725) | exakt mit Einschränkung [C] | ~1.330 | 0,5 | Cancel-Check **nur bei `apark.slot < 0`**. Im SLOT_PARK-Pfad ist der Job nur die Kopie, und der Merge prüft nur Zählungen (CC:162-176); eine gleichmäßig gekürzte Kette würde gemerged, spätere Resume-Positionen verschieben sich, ein anderer Pfad kann anderes Ergebnis geben (RY:33-36). Bei Skip `ok=0` setzen und die parts leeren. Achtung: Mehr fertige `!due`-Captures werden behalten (G:18027-18031). Das kann RAM-Floor-Evictions (G:18090-18100) und damit Resume-Positionen verschieben, daher `resume`/`read_n` pro Identity-Request vergleichen. |
| 3 | **L2** weniger Switches (`_may_go_solo`, SRV:2589-2600; `STRATA_PARALLEL_SOLO=0` oder MIN_LEFT höher) | unbekannt | ≤ ~2.540 nach L1a | 0,5 | Erst die Switch-Quote auf 07322ee1 unter Last messen. Überlappt L3′ (3.631 der 1-Token-give-backs) und L4 (3.790 Switch-takes, 502 s). |
| 4 | **L3′** move statt copy der eigenen Checkpoint-Kette beim batch→solo give-back | im Code prüfen [I] | 0–700 | 1 | Neuer Kandidat aus dem Review. Zuerst klären, warum der batch→solo-Pfad nicht verschiebt. |
| 4 | **L5** direkter give-back aus Checkpoint | **wie entworfen falsch** [C]; korrigiert exakt | ~300 | 1 | `direct_slot_copy` kopiert den aktuellen Running State des Slots (G:16110), der Checkpoint-Pfad stellt den Zustand des Checkpoints her (G:16231-16233). Korrektur: K/V direkt mit `upto = at->ids.size()` kopieren, dann den Zustand des Checkpoints herstellen. |
| 4 | **L4** Delta-takes main→slot | exakt nur mit Alignment, Invalidierung und echtem Verify [C] | ≤ 450 (takes, nächste Admission, nicht TTFT) | 1,5–2 | Paged K/V mit Scales pro Page und Pooled Rows pro idx_block: Delta ab Page- und Block-Floor (SN:402, 415). `refresh_residency` setzt die ganze Map zurück (SN:453). Padded-up-Gruppen bei überlappten Reads (G:403-406) können in den Idle-Slot schreiben. Invalidieren bei admit_slot ≠ slot_source, park_slot, slot_park_discard, jeder anderen Admission und jeder Gruppe mit dem Slot. Basis um `takes_park_ms` bereinigen (G:24112-24117). |
| – | **L3** give-back mit Events statt geräteweitem Sync | Premisse widerlegt, Ordnungsrisiken [C] | 0–200 | 1–2 | `pipe_drain()` läuft vor jedem GEN/BGEN (G:18705-18713), also gibt es beim Sync keine Decode-Fenster, auf die gewartet würde; der Fixanteil ist die Kopie selbst. Die M-RoPE-Kopie auf dem Legacy-Stream braucht den Device-Sync (G:16085-16087), und Events verpassen Lane-, Drafter- und MTP-Commits. Zurückgestellt. |
| – | **L6** `STRATA_PIPE_OVERLAP_MIN` 8192 → 512 (CFG:119) | unbekannt; padded-up Decode-Rows können andere Kernel-Shapes nehmen [I] | nicht aus Logs | 0 (Env) | Widerspricht einer dokumentierten Messung (G:376-380: TTFT p95 4,3 vs 3,0 s, 2 % weniger Output bei 16 Usern). Nur noch als Diagnose-Arm. |
| – | **L7** nur ausgewählte Blöcke stagen (C1) / residente Blöcke D2D kopieren (C2), 65–512 neu (PF:4357-4368) | C2 exakt nur, wenn die VRAM-Blöcke den Pool spiegeln und die Map frisch ist (SN:451-453); C1 unbewiesen | ~130–260 | 2–3 | KV-Prefetch (`kv_pending`, PF:4359) muss dieselbe Auswahl nutzen. |
| – | **L8** Read im eigenen Slot | unbekannt | ≤ 4.400, überlappt | 5–10 | hohes Risiko |
| aus | `STRATA_CKPT_ASYNC=1` | Race [C] | < 200 | – | `checkpoint_save` joined (CS:282) und gibt den geteilten Staging-Buffer dann ohne Mutex frei bzw. alloziert ihn neu (CS:306-318); der Lock kommt erst bei CS:340. Bleibt „do not use". |
| aus | `--short-read` anheben | nicht exakt (RY:33-36) | – | – | – |
| aus | COALESCE_PREFILL | nicht exakt, cold ab Pos. 0 | – | – | – |

---

## 5. Urteile zu den Advisor-Aussagen

**Fable-5.2**
- **Zahlen:** Reproduziert [M]: 77/404, 394/732, 486/841, 606/991. 16.678 von 19.289 Short-Reads hatten ≥ 32k reused.
- **„~330–385 ms hängen nur vom Kontext ab = State-Kopien": nur teilweise richtig.**
  - Etwa die Hälfte des Δ ist geloggte give-back- und restore-Kopie (§1.3). Deren Fixanteil hängt an kopierten Checkpoints, nicht an Bytes.
  - Der Großteil des unlogged Δ ist der Checkpoint-Term (§2): die Wartezeit auf die nicht abbrechbare Checkpoint-Kopie. Bei fixer Checkpoint-Zahl ist sie flach über den Kontext und korreliert mit dem Kontext nur, weil die Checkpoint-Zahl mit ihm bis zur Kappe 12 wächst.
- **„Warum muss ein warmer Turn durch main?"** Für Slot-Turns ist das die richtige Frage. Die volle Antwort ist L8 (teuer). Billigere Teilantworten sind L1b, L3′ und L4.

**Gemini-Neon**
1. **Synchrone Cut-Checkpoints:** existieren, sind aber klein (~30 MB pro Stage). Der CKPT_ASYNC-Pfad hat eine Race (s. o.) und ist kein Hebel.
2. **Staging des vollen Host-K/V:** bestätigt (PF:4357-4368), das ist L7. `--short-read` anheben ist nicht exakt.
3. **Serielle Reads:** bestätigt, nur 2,4 % der Reads überlappen [M]. Senken von OVERLAP_MIN widerspricht der dokumentierten Messung (G:376-380).
- Der Geschwindigkeitsvorteil im p1pace-Bench ist ein Workload-Effekt (§1.5).

**Codex-Astra**
- **Bestätigt [C]:** prompt_ms läuft von r0 (G:19398) bis G:22441; der Take liegt darin (G:19881).
- **Bestätigt [C]:** Das erste Token (G:23762) kommt vor dem takes-Copy (G:24117-24259). L4 trifft deshalb die nächste Admission, nicht die TTFT desselben Requests.
- **Ergänzung:** Der P1-Stall ist ebenfalls keine TTFT, sondern ein Stopp mitten im Stream für alle Slots.
- **Zur Hintergrund-Park-Capture:** Sie überlappt nur, wenn niemand vor ihrem Ende auf sie wartet. Genau das passiert bei P1 und P5 nicht.

---

## 6. Was gegenüber levers.md korrigiert wurde

1. **L2 zählte den give-back doppelt.**
   - Falsch: 5.067 s / 25 %.
   - Richtig: 3.021 s prompt_ms + 505 s takes = 3.526 s (~17 %), nach L1a ≤ ~2.540 s.
   - L2 fällt von Rang 2 auf Rang 3.
2. **Die Kontrollgruppe „1 Token nach Batch, flach" war ein Artefakt** (P2 = batch→solo mit geloggtem give-back). Regressiert wurde auf die eigenen Checkpoints statt auf die des Vorgängers.
   - slot_chain_settle ist **nicht** ausgeschlossen. Es ist ein zweiter Term ähnlicher Größe (~1.600 s), den nur L1b entfernt.
   - §2 stützt sich jetzt auf die Checkpoint-fixierte Kontextflachheit.
3. **Zweiter L1-Term:** Er lag bei ~560 s, jetzt ~340 s.
   - Nicht-live-Zeilen sind due=true; ihre Capture wird benutzt und ist schon in park_ms geloggt.
   - Die Steigung ist kontextbereinigt 9,6–9,7 ms statt 13 ms und existiert nur bei Gap ≤ ~1 s.
   - L1a insgesamt: ~1.330 s statt 1.550 s.
4. **L3:** Der 206-ms-„Fixanteil" ist kein Device-Sync-Warten, weil `pipe_drain` vorher läuft.
   - L3 wurde auf 0–200 s herabgestuft und zurückgestellt.
   - Neuer Kandidat L3′ (move statt copy), 0–700 s.
   - Die L5-Zeilen wurden aus der L3-Basis genommen.
5. **L4:** Population 4.368 statt 8.191, Wert ≤ 450 s statt 780 s. Die Basis wird um `takes_park_ms` bereinigt.
6. **Gesamtsumme:** Die alte Zahl „2.600–4.400 s, 13–20 %" zählte doppelt und mischte prompt_ms mit takes. Ersetzt durch die getrennte Rechnung in §3: ohne L1b 1.630–2.330 + ≤ 450 takes; mit L1b 3.230–3.930 + ≤ 450 takes.
7. **Ära:** Alle s/Tag-Zahlen sind jetzt als „8b + alter Server, 12-02" gekennzeichnet. 12-02 ist kein voller Tag.
8. **Tabellen-Labels:** Die n-Werte 34.098 / 33.197 / 22.120 waren die ganze 8b-Ära (11-09..12-03, alle Quellen, inklusive cancelled), nicht „8b-Woche, live".
   - Woche, sauber: 16.177 Zeilen, p50 303 ms, Steigung 24,5 ms.
   - Die Steigung „1 Token nach Batch" über die ganze Ära ist 9,9 ms, nicht 4,1 ms.
   - Die einheitliche Switch-Definition ist jetzt P1 = 3.795. Die alten Zahlen 3.855 und 3.790 waren andere Filter; 3.790 sind die mit takes.
9. **„26 ms/ckpt first-touch memcpy":** Die exakte Zahl ist gestrichen. Stattdessen [M]-Gegenprobe 18,3 ms/ckpt (due-Captures) und ~24 ms/ckpt (Switch-Wartezeit); ~80 ms sind ungeklärt.
10. **Versteckte munmap-Wartezeit** über `ParkThreads::start` (G:2724) ergänzt.
11. **P1 ist ein Stall mitten im Stream**, keine TTFT.
12. **L5 korrigiert:** Checkpoint-State statt Running State (s. §4).
13. **L1a eingeschränkt** auf `slot < 0`; bei Skip `ok=0` (s. §4).
14. **L1b-Ownership-Regeln** für Pool und Move ergänzt.
15. **L6 als Prod-Kandidat zurückgezogen.**
16. **CFG-Zeilen korrigiert:** OVERLAP_MIN steht auf CFG:119 (vorher als 113/116 angegeben), der Env-Block auf 66-120 (vorher 65-117).
17. **NOCAP ist keine Schranke für L1a.**
    - Es schaltet auch `slot_chain_start` ab (`if (!park_capture_on …) return`, G:17783). Settle kopiert dann synchron (G:17973-17979).
    - Es entfallen auch die Syncs G:17839-17843 und retain.
    - Due-Requests zahlen dann einen synchronen Park.
    - Nur zusammen mit den Kosten des due-Parks berichten.
18. **Fenster-Verify und Identity verschärft** (§8): Die geplanten VERIFY-Envs konnten L3-, L4- und L5-Fehler nicht erkennen.

---

## 7. Empfohlener nächster Engineering-Schritt

1. **L1a bauen**, auf p1pace 43299e95, mit CUDA 13.0 wie Prod, hinter einem Env-Schalter mit Default aus:
   - Im `park_capture_job` vor und während `conversation_checkpoints_stage_copy` `apark.cancel` prüfen, **nur wenn `apark.slot < 0`**.
   - Bei Abbruch `ok[k]=0` setzen, die parts leeren und kein retain machen.
   - Log-Felder:
     - `cancel_wait_ms` im `!due`-Zweig von `park_capture_take` (G:18027ff);
     - `settle_wait_ms` in `slot_chain_settle` (G:17956);
     - optional `start_wait_ms` in `ParkThreads::start` (G:2724).
   - Damit zeigt Prod beide Terme ohne STRATA_TRACE.
2. **Gleichzeitig L1b entwerfen**, nur als Papier, mit Refcount und Copy-on-Write für Checkpoint-Teile:
   - Der Pool nimmt nur refcount 1.
   - SLOT_CKPT_MOVE verschiebt geteilte Buffer nicht.
   - Die veränderlichen Felder bleiben pro Kopie.
   - Gebaut wird erst, wenn Fenster A den Mechanismus bestätigt.
3. **L2 nicht anfassen**, bevor die Switch-Quote auf 07322ee1 unter Last gemessen ist. Dafür braucht es nur die Logs der nächsten Prod-Tage, kein Fenster.
4. **Die exakten Builds für Fenster B** (L5 korrigiert, L3′, L4) jeweils mit eigenem Verify-Schalter, Default aus, im Hausstil (G:530-760).

---

## 8. GPU-Fensterplan (nur 127.0.0.1:8091)

### Voraussetzungen
- OK des Users.
- Abstimmung mit der docs/bench-Session.
- Start und Ende in AITalk Thread 12 posten.
- Kein anderes Fenster, kein `strata-bench.scope`, kein Listener auf 8091.
- **Kosten für Nutzer** im Go/No-go nennen:
  - Der Prod-Stopp verwirft den 124-GiB-RAM-Cache.
  - Der Tier stellt Images ≥ 160k nie wieder her.
  - Das Fenster daher in eine Schwachlastzeit legen.
- Ende spätestens 22:30. Nie über 23:00, weil dann das 280-W-Power-Limit gilt. `power.limit` = 370 W pro Arm loggen und prüfen.

### Gemeinsame Basis für jeden Arm
- Engine `strata-212q50-p1pace-43299e95`, Split 12,25,37.
- Server 07322ee1 mit den Drop-in-Envs der Unit: `STRATA_YIELD_BY_EST=1`, `YIELD_SHORT=8192`, `YIELD_MIN_LEFT=8192`, `YIELDS_MAX=4`, `ADMIT_SHORT_FIRST=8192`, `ADMIT_BY_NEW=1`, `PREFIX_DIAG=1`.
- Perf3-Config-Env (CFG:66-120) unverändert.
- `STRATA_TRACE=1 STRATA_PARK_TRACE=1` außer bei PROD-NT.
- Eigenes Tier-Dir pro Arm.
- Pro Arm ein **ungetimtes Warm-up**, das RAM-Cache und Checkpoint-Pool füllt, denn die Pool-Pages bestimmen die First-Touch-Kosten (CS:285-289). Der Test-Server bleibt trotzdem näher an leer als Prod am RAM-Floor (die `fits`-Entscheidungen G:17905-17915 unterscheiden sich). Das als Grenze der Aussagekraft festhalten.
- Reihenfolge ABBA bzw. verschränkt.

### Fenster A (ohne Build, ~150 min, `WINDOW_S` = 9000)

| Arm | Änderung | Zweck |
|---|---|---|
| PROD-T | keine | Referenz, Identity-Referenz |
| PROD-NT | Trace aus | Trace-Overhead (±3 %) |
| NOCAP | `STRATA_PARK_CAPTURE=0` | Diagnose für den Mechanismus. **Keine L1a-Schranke** (§6.17); zusammen mit den due-Park-Kosten und der synchronen Settle-Kopie berichten. |
| PSOLO0 | Server `STRATA_PARALLEL_SOLO=0` | L2-Schranke: Switch-Zahl, Solo-tok/s-Verlust, Identity |
| OVMIN | `STRATA_PIPE_OVERLAP_MIN=512` | nur Diagnose (G:376-380), Identity |
| PROD-T2 | keine | Drift-Band, Identity-Selbsttest |

### Fenster B (nach den Builds, ~3 h, anderer Tag)
- **Ein Binary** mit Env-Schalter pro Hebel (L1a, L1b sobald gebaut, L3′, L4, L5 korrigiert), Default aus.
- **Zusätzlich ein neu gebautes No-Patch-Kontroll-Binary** und PROD-T auf dem neuen Binary mit allen Schaltern aus, neben 43299e95-PROD-T.
- **Verify-Schalter pro Hebel**, Default aus:
  - **L4:** Slot gegen main über [0,n) vergleichen: K, V, Scales, Pooled Rows, Running State, M-RoPE-Region, Drafter-K/V.
  - **L3′ und L5:** main gegen den heutigen Pfad in eine Scratch-Session vergleichen.
  - **L1a:** Szenario „due-Park nach retain", damit der Reuse-Pfad über `park_capture_sync` läuft. Zusätzlich `STRATA_PARK_CAPTURE_VERIFY`; das deckt nur den due-Zweig ab (G:18068).
  - `STRATA_SLOT_PARK_VERIFY` allein erkennt keine falschen Bytes im Slot (G:17030-17045) und reicht nicht.

### Workload
- **W1, Warm-Turn-Raster:**
  - Kontexte 8k/32k/64k/128k/160k (Präfixe eines 160k-Dokuments).
  - Neue Tokens: 1–64, 256–512 und 1–2k.
  - Quellen: live, slot, RAM, checkpoint (nur 64k/128k).
  - **n ≥ 12 pro Akzeptanzzelle.** 4 Turns reichen nicht, um 70–80-ms-Schwellen aufzulösen.
- **W2, Switch:** Solo-Antwort mit 1.024 Tokens bei 32k und bei 128k (12 Checkpoints). Nach 2 s kommt ein 100-Token-Request, der den 1-Token-BGEN erzwingt. 12 Wiederholungen.
- **W2b, Settle (neu):** Zwei Admissions direkt hintereinander bei 128k mit ≥ 11 Checkpoints, um die settle-Wartezeit zu messen. 12 Wiederholungen.
- **W3, Replay:** 10 Minuten der Prod-Admits vom 12-02 mit `g3_trace_replay.py` bei echtem Timing. Zuerst PROD-T gegen PROD-T2 auf Replay-Identität vergleichen. Unterscheiden sie sich schon, darf concurrency-Identität keinen Hebel sperren.
- **W4, Identity:**
  - Gescriptete, **serialisierte** Workloads, die jeden geänderten Pfad treffen: Switch, Checkpoint-give-back, Delta-take, überlappter Read.
  - Antworten Byte für Byte vergleichen, **plus top-k-Logprobs** (`emit_lp_line`, G:23763).
  - Pro Request `resume` und `read_n` aus DONE (G:24105) gleich verlangen. Ein Token-Mismatch zählt nur dann als Numerik-Fehler, wenn beide über die Arme gleich sind.
  - Pro Arm prüfen, dass der geänderte Pfad gelaufen ist (Log-Zähler > 0). Sonst ist der Arm ungültig, weil die Identity vakuös bestanden wäre.

### Metriken
Pro Zelle p50, p90 und n:
- TTFT desselben Requests, Client- und Engine-seitig (prompt_ms + `first window`, G:24263-24273).
- **Verzögerung der nächsten Admission:** trace `slot copy`/`slot freed`, nächstes r0 minus vorheriges BADM, und der Start des nächsten Kommandos (versteckte munmap-Wartezeit, G:2724).
- **Komponenten:** drain, read, windows, ckpt sync/save/evict, rest. Dazu give-back, restore, `wait_ms`, `capture_ms`, die neuen `cancel_wait_ms`/`settle_wait_ms` und die Stage-Zeiten aus PARK_TRACE.
- **Stall mitten im Stream** in W2 (Inter-Token-Lücke beim Switch, alle Slots).
- **Durchsatz:** Aggregat-tok/s in W3, Solo-tok/s in W2, Σ engine busy in W3.
- **Identity** wie in W4.
- **Gültigkeit:** power.csv (Limit 370 W, Temperatur, Throttle-Bits) und Drift PROD-T gegen PROD-T2.

### Akzeptanz
- **L1a:** W2-Switch-`rest`/`cancel_wait_ms` bei 128k sinkt um ≥ 200 ms p50, die übrigen Zellen sind unverändert, Identity und `resume`/`read_n` sind sauber.
- **L1b:** zusätzlich sinkt W2b `settle_wait_ms` bei 128k um ≥ 100 ms p50.
- **L4:** `slot copy` bei 128k+ sinkt um ≥ 70 ms, und das erste Fenster nach einer Admission kommt früher.
- **L5:** Checkpoint-give-back bei 128k ≤ 500 ms.
- **L3′:** batch→solo-give-back bei <16k sinkt um ≥ 100 ms p50.
- **Für alle:** Der Gewinn muss das PROD-T/PROD-T2-Driftband übersteigen.
- **PSOLO0 und OVMIN:** nur Identity + netto W3-busy + TTFT p95 nicht schlechter. Beide bleiben „Numerik unbekannt", bis W4 sie über serialisierte Pfade bestätigt.

### Abbruch und Restore
Skelett `linux/perf3/window-decide2.sh`: EXIT-Trap, `*-guard.service` und `*-restore.timer` bei WINDOW_S + 10 min.

- **Arm überspringen** bei:
  - Boot-Gate-Fehler (Split, VRAM-Floors);
  - Engine-ERR (VERIFY-Mismatch, NaN, OOM);
  - Identity-Fehler. Der Hebel gilt dann als „ändert Numerik" und fällt aus der exakten Liste.
- **Fenster abbrechen und Prod wiederherstellen** bei:
  - GPU über 85 °C oder Throttle-Bits länger als 2 min;
  - `power.limit` ≠ 370 W;
  - verfügbarem Host-RAM unter 24 GiB (oomd);
  - einem fremden GPU-Prozess;
  - einem Listener auf 8090 außer Prod;
  - WINDOW_S − 4 min oder 22:30.
- **Restore-Checks auf jedem Exit-Pfad:**
  - `systemctl --user start strata.service`;
  - 8090 `/health` ok und loaded (nur Polls);
  - sha256 von `production.json` unverändert;
  - Engine `strata-212q50-p1pace-43299e95` mit Split 12,25,37;
  - Drop-ins unverändert (Tier-Fingerprint);
  - „restored" in Thread 12 posten.
- Kein Request an 8090 außer Health-Polls.

---

## 9. Offene Punkte
- Die ~80 ms der Switch-Wartezeit, die die Checkpoint-Kopie nicht erklärt (K/V-Capture bis zum Cancel oder Contention), soll der Trace in Fenster A klären [I].
- Die Switch-Quote und die Settle-Häufigkeit unter 07322ee1 bei Last sind unbekannt. Sie bestimmen L1a, L1b und L2 in s/Tag.
- Warum der batch→solo-give-back die Kette kopiert statt verschiebt (L3′), ist im Code noch zu klären.

Dateien:
- `/media/raid0/StrataQ38FN/linux/results/s1-socket-20261203/levers.md` (Entwurf, durch diesen Bericht korrigiert)
- `/media/raid0/StrataQ38FN/linux/results/s1-socket-20261203/tables.md`
- `/media/raid0/StrataQ38FN/linux/results/s1-socket-20261203/requests.csv`
- `/media/raid0/StrataQ38FN/linux/results/s1-socket-20261203/final/matrix.py` (Population-Matrix §1.2)
- `/media/raid0/StrataQ38FN/linux/results/s1-socket-20261203/review-attribution/` (inkl. `sample30.txt`)
- `/media/raid0/StrataQ38FN/linux/results/s1-socket-20261203/review-exactness/REVIEW.md`
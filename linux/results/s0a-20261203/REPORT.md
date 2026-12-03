# S0a: Lohnt sich der Engine-Umbau P3/P4, und ab welcher Last?

Stand 2026-12-03. S0a hat nur gelesen: keine Requests an 8090, keine GPU, keine Restarts, keine Config-Änderung. Alle Simulationsläufe liefen mit `nice -n 19 taskset -c 0-31`. Geschrieben wurde nur unter `linux/results/s0a-20261203/`.

Kennzeichnung: **[M]** gemessen (Log, Journal, Code-Zeile), **[S]** Simulation (`sim.py`, eigener Code), **[I]** abgeleitet oder angenommen.

## Kurzfassung

- **Gate G1 ist bei jedem Lastfaktor negativ.**
  - G1 = (Wechselkosten × Wechsel pro Request) / p95. Der höchste Wert ist 2,1 % [S], mit doppelten Wechselkosten 3,5 % [S]. Die Schwelle liegt bei 10 %.
  - Nach Plan (PLAN-P3P4-engine.md:170) endet P3/P4 damit nach S1/S1a/S1b.
- **Ein Wechsel kostet in Prod 0,17–1,1 s, nicht 50–130 ms.**
  - Median 0,46 s, Mittel 0,59 s, p90 1,11 s, gemessen über 2064 Park+Resume-Paare [M].
  - Für diese Zeit stehen alle dekodierenden Slots still [I aus Code].
  - Die Plan-Annahme „~50–130 ms Kopie“ (PLAN:73) ist damit zu niedrig.
- **Bei Last ×4 und mehr hilft keine Strategie, auch P4 nicht.**
  - Ab ×4 (Spitzentage) bzw. ×8 (alle Tage) ist die Pipeline überlastet.
  - Die Decke ist die Kapazität: 53 % der Pipelinezeit ist fixer Admission-Overhead pro Request [M-Fit].
- **P4 bringt nur bei ×1–×2 etwas messbar, und nur für kurze Requests.**
  - Gegen „gar nicht wechseln“ (TODAY-NOYIELD) sind lange Reads mit P4 gleich oder 4–14 % schlechter [S].
  - Kurze Requests werden bei ×2 um 30–60 % schneller (p95 3,5–3,7 s statt 8,7–9,2 s) [S].
  - Bei ×1 bringt P4 kurz −21 % im Mittel und −54 % im p99.
  - Gegen die heutigen Regeln ist der Gewinn kleiner. Realistisch liegt er bei ×2 im einstelligen bis niedrigen zweistelligen Prozentbereich, weil die Simulation 4–5× zu oft wechselt.
- **Empfehlung:**
  - P3/P4 jetzt nicht bauen.
  - Keine Server-Regel umstellen: SRV-P4RULE und SRV-SRPT schlagen TODAY bei ×1–×2 nicht.
  - Jetzt nur zwei kleine, risikoarme Server-Änderungen (Abschnitt 7).
  - Der nächste echte Hebel ist der Admission-Overhead. Mit halbiertem Overhead wird ×4 bedienbar.
- **Das Bezugsniveau ×1 liegt weit über dem heutigen Verkehr.**
  - ×1 ist der Schnitt 26.11.–02.12. (~813 Admits/h).
  - Der 02.12. lag bei 0,7×.
  - Seit dem Deploy heute 04:00 liegt die Last bei ~0,02–0,1× (18–77 Admits/h, alle mit „0 waiting“, 0 Yields) [M].

---

## 1. Wie die Last heute aussieht [M]

Quellen: `admits.csv` (Journal-Zeilen `[strata] admit:`, server.py:3177), `load-stats.md`, `rules-today.md` §7.

| Größe | Wert |
|---|---|
| Fenster für ×1 | 2026-11-26 00:00 bis 12-03 00:00, **136.609 Requests**, Mittel ~813/h, 19,5k/Tag |
| Tage im Fenster | 29.972 (26.11.), 22.819, 21.148, 21.305, 15.787, 11.759, **13.819 (02.12.)** |
| lang (est. new > 8192) | 2–4 % der Requests, aber 40–60 % der neuen Tokens (z. B. 02.12.: 520 lang, 23,3 M von 36,8 M neuen Tokens) |
| Stundenprofil | flach, 4,0k–6,6k pro Tagesstunde über die Woche: maschinengetrieben, kein Tagesgang |
| Admission-Wait im Fenster | kurz p95 1,6 s / p99 5,1 s / max 84,9 s; lang p95 3,3 s / p99 23,2 s; 61 max-wait-Fälle (≥ 45 s) |
| seit 04:00 heute (Perf3-Prod) | 164 Admits (141 kurz, 23 lang), **alle „0 waiting“**, **0 Yields** |
| Yields im Prod-Journal | 13 Zeilen, 02.12. 20:56 bis 03.12. 01:43 (`yield-lines.txt`), also ~70/Tag; Prozess 427734, der 99,6 % des Fensters bedient hat, loggte keine |

**Pipeline-Auslastung rho** (angebotene serielle Read-Zeit / Zeit) [S, kalibriert an M]:

| K | 1 | 2 | 3 | 4 | 8 |
|---|---|---|---|---|---|
| rho, 7-Tage-Mittel | 0,23 | 0,46 | 0,70 | 0,93 | 1,86 |
| rho bei Admission-Overhead ×0,5 | – | – | – | 0,68 | 1,37 |

- Der Spitzentag (26.11.) liegt bei ×1 schon bei rho 0,36. Mit „compress“ sind die Spitzentage ab ×3 überlastet.
- Kalibrierung:
  - Das Read-Modell ist an 339.163 Engine-Zeilen `strata serve: prompt T = R reused + N read in X ms` gefittet (Engine 8b46bbdf, 09.11.–02.12.).
  - Pro Token: 190 µs + 0,6 µs je 1k Position.
  - Fix pro Admission: 230 ms kalt bzw. 380 ms + 1,4 ms je 1k wiederverwendete Tokens.
  - Unabhängige Prüfung (Review): Summe prompt_ms = 89,5 h, also 0,94 s pro Request gemessen; das Modell bietet 0,98 s pro Request an.
- **53 % der Pipelinezeit ist fixer Overhead pro Admission** (440 s/h), nur 47 % ist Token-Lesen (395 s/h) [M-Fit]. Dass dieser Overhead seriell ist und den nächsten Read blockiert, ist [I] (prompt_ms läuft von BGEN bis zum ersten Token, generate.cpp:24298).

## 2. Was ein Wechsel kostet

Quelle: `switch-costs.md`. Prod-Werte stammen von Engine 8b46bbdf (Prod bis 03.12. 03:58). Die heutige p1pace-Engine hat in Prod noch keinen Yield.

### 2a. Kopie und Drain [M]

| Teil | Wert | Beleg |
|---|---|---|
| Drain vor dem Park (`pipe_drain`, generate.cpp:21386) | p50 12,7 ms, p90 18,0 (n=1570) | `overlapped read ... (drain X ms)` |
| Park-Kopie `C_park` | 4,5 + **62 ms pro Checkpoint** (min(q/8192, 12)) + 0,7 ms/1k Tokens; prod p50 +6 ms, p90 +110 ms; bei q ≥ 96k **767–870 ms** | 2078 prod- + 118 Bench-Parks, MAD ~1 ms, `copied in Z ms` (generate.cpp:20937) |
| Drain für den BGEN des Resume | p50 24,5 ms (4 Gruppen) | `strata trace: drain for BGEN`, ältere Engine g3-1441j: Übertrag ist [I] |
| Resume-Kopie `C_back` | prod 114 + 0,89 ms/1k (p50 170, p90 266 ms); Bench nur ~35 ms | 2070 gematchte prod-Resumes |
| reine K/V-Kopie zum Vergleich | 0,75 ms pro 1k Tokens über alle 4 GPUs | 240k `slot N takes` |

**Summe pro Wechsel** (Park + Resume, 2064 gematchte prod-Paare) [M]:

| q (Präfix beim Park) | < 8k | 8–16k | 16–32k | 32–64k | 64–96k | ≥ 96k | alle |
|---|---|---|---|---|---|---|---|
| T p50 | 169 ms | 253 | 343 | 522 | 877 | 1086 | **464 ms** |
| T p90 | 195 | 310 | 413 | 815 | 1015 | 1209 | **1108 ms** |

- Mittel 594 ms, p99 1325 ms. Die Prod-Parks lagen bei q p50 39k. Die Annahme der Berater (0,25 s pro Wechsel) ist für Prod zu niedrig.
- **Der größte Einzelposten sind die Checkpoint-Kopien:** `park_yield` kopiert die Checkpoints (generate.cpp:20911-20914), der Resume **verschiebt** sie (move_cks, 19951-19985). Das sind 60–75 % von T bei q ≥ 16k.
- Herkunft offen (Review): Die 2078 „prod“-Parks lassen sich keinem Prod-Server-Prozess sicher zuordnen. Ein Teil kann aus Testfenstern auf dem Prod-Binary stammen. Die Kopierzeiten selbst sind davon unberührt; offen ist nur die Lastumgebung, in der sie entstanden.

### 2b. Decode-Stall [I, aus Code; nicht direkt gemessen]

- Park und Resume laufen im Engine-Hauptthread ohne `pump()`. `direct_slot_copy` ruft `sync_all()` auf, also `cudaDeviceSynchronize` auf allen 4 GPUs, vor **und** nach den Kopien (generate.cpp:16095-16126, 16109, 16125). Der BGEN des Resume drained zusätzlich alle Gruppen (18705-18713).
- Annahme daraus: **Jeder dekodierende Slot steht pro Wechsel ~T_switch still**, also 0,17–1,1 s, minus einen Teil der Drains (ein Drain ist nur ein Teil-Stall).
- Bei einem Prod-Yield dekodierten typischerweise 4–8 Slots [I aus dem geloggten D_ref p50 308 rows/s].
- Verlorene Decode-Arbeit pro Wechsel: **p50 123, p90 296 rows** (Produkt aus M × M).
- Es gibt keine Token-Gap-Daten mit Yield. Der Full-Stall ist die wichtigste unbestätigte Annahme (siehe S0b).
- Die Simulation zählt jeden Wechsel als Full-Stall aller Decoder. Mit Mediankosten ergibt das eine schlimmste Token-Lücke von ~0,93–0,96 s [S]. Wegen des Park-p99 (+390 ms bei q ≥ 96k) sind real eher **~1,2–1,3 s** plausibel [I].

## 3. Regeln: heute und geplant

**TODAY** (Server 07322ee1, `rules-today.md`) [M, Code]:
- Ein Read gleichzeitig (Lock `ctl`, server.py:1621).
- Admission in zwei FIFO-Klassen: kurz (rank ≤ 8192 oder ≥ 45 s gewartet) vor lang (server.py:2531-2543).
- Ein laufender Read gibt ab (BYIELD), wenn alle diese Bedingungen gelten (server.py:2603-2622):
  - weniger als 4 Yields bisher;
  - Rest ≥ 8192 Tokens;
  - ein Wartender mit `_entry_new` ≤ 8192 (YIELD_BY_EST);
  - ein freier Top-Row-Slot (2/5/8/11).
- Ein pausierter Read wartet, solange kurze Requests warten, höchstens 45 s (server.py:2624-2630). Danach läuft er im nicht-FIFO-Lock-Rennen.
- Keine Mindestlaufzeit zwischen zwei Wechseln.

**P4-Plan** [I, Planvorgabe]:
- höchstens 4 Read-Plätze;
- SRPT, ereignisgetrieben;
- Aging bzw. max_wait 45 s;
- mindestens 32 Chunks (16.384 Tokens) pro Abschnitt vor einem Wechsel;
- Wechsel ohne Park-Kopie und ohne Device-Sync.

In der Simulation wird P4 so modelliert:
- P4-PLAN: Wechsel kostet nur den Drain (12,7 + 24,5 ms).
- P4-NODRAIN: Wechsel kostet 0.
- SRV-P4RULE: dieselbe Regel auf der heutigen Engine, mit Kopie und Park-Slot. **P4-PLAN gegen SRV-P4RULE ist der reine Engine-Effekt.**

**Server-only-Referenzen:**
- TODAY.
- TODAY-NOYIELD: TODAY ohne Wechsel. Laut Fidelity-Review die einzige Variante, die die gemessenen Waits bei ×1 trifft.
- SRV-SRPT: SRPT mit bis zu 16 Yields.
- SRV-P4RULE.
- FAIR-4x25.

## 4. Ergebnisse pro K und Strategie [S]

Latenz = Ankunft bis erstes Token, in s (h = Stunden). Kurz/lang jeweils Mittel / p95 / p99.
- „compress“: Ankunftsabstände geteilt durch K. Verstärkt Bursts um K.
- „superpose“: K versetzte Kopien des Stroms. Bursts bleiben, wie sie sind.

| K | Variante | Strategie | kurz | lang | Wechsel/lang | Stall s/h |
|---|---|---|---|---|---|---|
| 1 | beide | TODAY | 0,94 / 1,79 / 2,7 | 8,5 / 42,0 / 59,9 | 0,51 | 7,7 |
| 1 | beide | **TODAY-NOYIELD** | 1,17 / 2,02 / 7,2 | **7,8 / 40,8 / 53,3** | 0 | 0 |
| 1 | beide | SRV-P4RULE | 0,96 / 1,91 / 3,6 | 8,3 / 42,0 / 64,2 | 0,44 | 8,1 |
| 1 | beide | P4-PLAN | **0,93 / 1,88 / 3,3** | 7,9 / 40,7 / 58,6 | 0,43 | 0,4 |
| 2 | compress | TODAY | 2,04 / 6,09 / 25,0 | 17,7 / 66,8 / 176 | 1,16 | 31,6 |
| 2 | compress | **TODAY-NOYIELD** | 2,42 / 8,74 / 31,9 | **11,5 / 49,6 / 70,0** | 0 | 0 |
| 2 | compress | SRV-SRPT | 5,02 / 37,7 / 84,9 | 20,0 / 76,4 / 108 | 3,06 | 91,9 |
| 2 | compress | SRV-P4RULE | 2,32 / 5,04 / 45,8 | 14,2 / 59,0 / 88,1 | 0,83 | 32,6 |
| 2 | compress | P4-PLAN | **1,71 / 3,68 / 19,9** | 12,0 / 52,3 / 75,2 | 0,81 | 1,6 |
| 2 | superpose | TODAY | 1,99 / 3,93 / 29,6 | 13,3 / 54,2 / 90,0 | 1,15 | 27,5 |
| 2 | superpose | **TODAY-NOYIELD** | 2,60 / 9,21 / 39,4 | **10,8 / 48,3 / 68,3** | 0 | 0 |
| 2 | superpose | SRV-P4RULE | 2,12 / 4,41 / 33,6 | 13,3 / 63,0 / 94,3 | 1,02 | 39,4 |
| 2 | superpose | P4-PLAN | **1,59 / 3,48 / 14,0** | 11,2 / 54,9 / 75,3 | 1,00 | – |
| 3 | superpose | TODAY | 9,7 / 52 / 106 | 46,6 / 219 / 305 | 1,67 | – |
| 3 | superpose | **TODAY-NOYIELD** | 7,8 / 42,0 / 77,0 | **21,2 / 62,7 / 108** | 0 | 0 |
| 3 | superpose | SRV-P4RULE | 9,6 / 57 / 104 | 27,5 / 89 / 143 | 1,16 | – |
| 3 | superpose | P4-PLAN | 5,8 / 46 / 76 | 21,7 / 73 / 107 | 1,15 | – |
| 3 | compress | alle | überlastet: Mittel 990–2450 s; NOYIELD ≈ P4-PLAN (lang 1201 bzw. 1215 s), TODAY 2452 s | | | |
| 4 | compress | TODAY / NOYIELD / SRV-P4RULE / P4-PLAN | lang Mittel 4,0 h / 2,4 h / 2,7 h / 2,4 h | | | |
| 4 | superpose | TODAY / NOYIELD / SRV-P4RULE / P4-PLAN | lang Mittel 3,8 h / 572 s / 0,4 h / 577 s | | | |
| 8 | beide | alle | 11–13 h (compress) bzw. 76–107 h Mittel (superpose); NOYIELD = P4-PLAN (10,8 h lang, compress) | | | |

**Sensitivität Admission-Overhead ×0,5, K=4** (rho 0,68) [S]:

| Variante | Strategie | kurz | lang |
|---|---|---|---|
| superpose | TODAY | 224 / 0,3 h / 0,5 h | 299 / 0,4 h / 0,6 h |
| superpose | SRV-P4RULE | 33 / 194 / 281 | 53 / 208 / 300 |
| superpose | **TODAY-NOYIELD** | **16,8 / 91 / 149** | **32,2 / 110 / 165** |
| superpose | P4-PLAN | 14,7 / 92 / 149 | 32,4 / 110 / 161 |
| compress | NOYIELD / P4-PLAN | lang 0,42 h / 0,4 h Mittel, p95 1,3 h beide | |

Die NOYIELD-Läufe bei K = 1, 4 und 8 und die ×0,5-Läufe sind neu (`final/noyield_ext.py`). Die Läufe bei K = 2 und 3 stammen aus dem Fidelity-Review.

**Was die Tabellen zeigen:**
1. **Bei langen Reads ist „nicht wechseln“ bei jedem K mindestens so gut wie P4-PLAN**, und besser als jede Server-Strategie mit Wechseln. Unter Überlast (×3 compress, ×4, ×8, auch mit ×0,5) liegen NOYIELD und P4-PLAN innerhalb von 1–2 %. Das ist Erhaltung: Umordnen verteilt Wartezeit um, schafft aber keine Kapazität.
2. **Der einzige robuste P4-Vorteil sind die kurzen Requests bei ×1–×2.** P4 bekommt den Kurz-Vorrang praktisch ohne Kosten für die langen Reads (+0 bis +14 % gegen NOYIELD). Server-only gibt es nur einen Tausch: NOYIELD ist gut für lang und schlecht für kurz, TODAY und SRV-P4RULE sind besser für kurz und kosten lang 15–50 %.
3. **SRV-SRPT thrasht** (2,4–9 Wechsel pro langem Read) und ist ab ×2 die schlechteste Server-Variante.
4. **FAIR-4x25** ist bei ×1 am besten (kurz 0,82 s), ab ×2 aber am schlechtesten, weil die Slots ausgehen.
5. **P4-NODRAIN ≈ P4-PLAN** (0–2 % Unterschied). Der Drain ist kein Thema, P4b (ChunkJob) lohnt nicht.

## 5. Gate G1 pro K [S, mit gemessenen Kosten]

G1 = (Park + Resume + Drain pro Wechsel) × Wechsel pro langem Request / p95 lang. Werte in %, compress / superpose.

| K | TODAY | SRV-SRPT | SRV-P4RULE | Urteil |
|---|---|---|---|---|
| ×1 | 0,7 / 0,7 | 1,3 / 1,3 | 0,7 / 0,7 | **negativ** |
| ×2 | 0,9 / 0,9 | 2,1 / 2,0 | 1,0 / 1,2 | **negativ** |
| ×3 | ~0 (p95 in Stunden) / 0,3 | ~0 / 1,6 | ~0 / 0,9 | **negativ** |
| ×4, ×8 | ~0 (Überlast) | ~0 | ~0 | **negativ** |

- Mit doppelten Wechselkosten (p90-Seite) liegt der Höchstwert bei 3,5 %. Mit halbierten bleibt jede Zelle unter 1 % (Review-Sweep, 284 Läufe).
- Die zweite G1-Bedingung (klarer SRPT-Abstand zu BY_EST auf einem Genesis-Mix) ist laut Simulation ebenfalls nicht erfüllt: SRV-SRPT ist schlechter als TODAY.
- Einschränkung: G1 sieht weder die Queue-Verstärkung in Burst-Stunden noch den Decode-Stall. Beides wird in Abschnitt 6 eingerechnet. Auch dort reicht es nicht für einen Engine-Umbau.

## 6. Ab welchem Lastfaktor lohnt P3/P4, und wie viel gegen Server-only?

Korrekturen aus den Reviews, eingearbeitet:
- **(a) Falsche x1-Validierung.** Die ×1-Validierung lief gegen andere Regeln: 99,6 % des Fensters kamen von Prozess 427734 mit YIELD_SHORT=2048, ohne BY_EST und ohne Park-Rotation. Die gemessenen Waits trifft nur TODAY-NOYIELD plus Solo-Pfad (kurz p99 6,3 s gegen 5,1 s gemessen, lang 26,0 gegen 23,2 s; TODAY: 1,5 bzw. 8,7 s).
- **(b) Zu viele Wechsel.** Die Simulation wechselt 4–5× zu oft: 332 Wechsel/Tag gegen ~70–90 gemessen. Hauptursache: `_entry_new` ist als est_new modelliert.
- **(c) Engine-Gewinn skaliert mit den Wechselkosten.** Der Engine-Gewinn wächst etwa linear mit den Wechselkosten mal der Wechselzahl.

**Deshalb gilt die frühere Aussage „P4 bringt 11–25 % bei ×2–×3“ so nicht mehr.** Korrigiert:

| Lastfaktor (×1 = Mittel 26.11.–02.12.) | P4-PLAN gegen beste Server-only-Variante | Urteil |
|---|---|---|
| heute (seit 04:00, ~0,02–0,1×) | kein Wartender, 0 Yields [M]: kein Effekt | lohnt nicht |
| ×1 (= ~1,4× des 02.12.) | lang ±0 bis +10 % gegen NOYIELD; gegen TODAY −3 bis −9 %. Kurz −21 % Mittel und −54 % p99 gegen NOYIELD; gegen TODAY etwa gleich. Decode-Stall 7,7 → 0,4 s/h | lohnt nicht |
| **×2** (= ~2,8× des 02.12.) | Kurz p95 **−58 bis −62 %** gegen NOYIELD und −27 bis −40 % gegen TODAY/SRV-P4RULE. Lang +4 bis +14 % gegen NOYIELD und −10 bis −15 % gegen SRV-P4RULE. Realistisch (4–5× weniger Wechsel) eher **5–10 %** beim langen Engine-Gewinn | einziges Band mit klarem Nutzen, aber nur für kurze Requests |
| ×3 | Knie, sehr empfindlich: superpose lang ≈ NOYIELD (p95 +17 %), kurz Mittel −26 %; compress überlastet | nicht belastbar |
| ×4 | Überlast; P4 = NOYIELD ±1 %. Mit Overhead ×0,5 bedienbar (p95 ~110 s), aber auch dort P4 = NOYIELD | lohnt nicht, Kapazität fehlt |
| ×8 | Überlast mit jeder Strategie (11–107 h) | lohnt nicht |

**Antwort:**
- Es gibt **keinen Lastfaktor, bei dem P3/P4 gegen die beste Server-only-Variante bei langen Reads gewinnt.** „Nicht wechseln“ ist dort überall gleich gut oder besser.
- P4 kauft nur eins: **kurze Requests dürfen lange Reads fast kostenlos unterbrechen.** Das zählt bei **×1,5–×2,5** (bezogen auf das 7-Tage-Mittel). Dort bringt es kurz p95 −30 bis −60 % bei langen Reads ±10 %.
- Dazu kommen die Decode-Lücken: pro Wechsel 0,5–1,3 s Stillstand aller Decoder mit Kopie, ~0,06 s mit P4.
- Gegen Server-only SRPT (SRV-SRPT, die Fragestellung der Berater) sieht P4 viel besser aus (−30 bis −60 % bei ×2–×3). Das ist aber fast ganz der Regel-Effekt (Mindestquantum, Platz-Cap), nicht die Engine. SRV-SRPT ist schlicht eine schlechte Regel.
- Bei ×4 und mehr entscheidet der Durchsatz, nicht der Wechsel.

## 7. Welche Server-only-Änderung jetzt

1. **Keine Regelumstellung auf SRV-P4RULE oder SRV-SRPT.**
   - SRV-P4RULE ist bei ×1–×2 nicht besser als TODAY: superpose ×2 lang p95 +16 %, kurz Mittel +7 %. Das hält über alle Sensitivitätsfälle (Review).
   - SRV-P4RULE gewinnt erst ab ×3. SRV-SRPT thrasht.
   - Die heutigen Regeln bleiben. Bei heutiger Last feuern sie ohnehin nicht (0 Yields seit 04:00).
2. **Klein und risikoarm, jetzt sinnvoll:**
   - **Wechsel seltener und billiger machen, ohne neue Regel:** einen Yield nur zulassen, wenn der kurze Wartende sofort einen Slot bekommt. Die 45-s-Zurückhaltung des pausierten Reads nur gelten lassen, solange ein kurzer Request wirklich **startbar** ist.
     - Grund: In der Simulation erzeugt die Zurückhaltung Leerlauf mit Wartenden (bis 108 s/h bei ×3) [S].
     - Dass das in Prod passiert, ist nicht gezeigt [I]. Die Änderung schadet aber nicht und zählt erst ab ×3.
   - **Messung einbauen** (reines Logging):
     - pro Yield: Wartezeit des kurzen Requests, der den Yield auslöst;
     - Zeit bis zum Resume;
     - Yields pro Tag;
     - Kopierzeit p1pace unter Prod-Last.
     Ohne diese Zahlen bleibt jede Wechsel-Bilanz geschätzt.
3. **Der nächste echte Hebel ist der Admission-Overhead (53 % der Pipelinezeit).**
   - Halbiert macht er ×4 bedienbar: rho 0,93 → 0,68, superpose p95 von Stunden auf ~110 s [S].
   - Das bringt mehr als jede Wechselregel und mehr als P4.
   - Kandidaten:
     - Admissions bündeln: `STRATA_COALESCE_PREFILL` existiert (server.py:516) und ist aus; nicht simuliert [I].
     - Den fixen BGEN→erstes-Token-Anteil in S0b zerlegen.
4. **Wenn Wechsel billiger werden sollen, gibt es einen kleinen Engine-Hebel statt P3/P4:**
   - In `park_yield` die Checkpoints **verschieben** statt kopieren (generate.cpp:20911-20914). Das spart 62 ms pro Checkpoint, also 60–75 % von T_switch bei q ≥ 16k [M für die Kosten, I für die Machbarkeit].
   - Vorher prüfen, ob die Hauptsession nach einem abgebrochenen Read eigene Kopien braucht.

## 8. Was unsicher ist, und was S0b auf der GPU bestätigen muss

**Unsicher (in Reihenfolge des Einflusses):**
1. **Wechselhäufigkeit.**
   - Die Simulation wechselt 4–5× zu oft. Der Engine-Gewinn bei ×2 liegt daher zwischen ~5 und 30 %, eher am unteren Ende.
   - Eine Neukalibrierung auf `_entry_new` (Ziel ~70 Yields/Tag bei ×1) steht aus.
2. **Bezugslast.**
   - Das 7-Tage-Mittel liegt 1,4× über dem 02.12. und weit über dem heutigen Verkehr.
   - Die simulierte ×1-Wartezeit ist kleiner als gemessen: Lock-Race, Solo-Promotion (~0,4–1,1 s, Review §4), Schätzfehler und YIELDNO fehlen.
   - Reale Schwellen liegen also eher **niedriger** als die simulierten K.
3. **Lastform.**
   - compress, superpose und superday streuen bei ×3 um Faktor 3 (SRV-P4RULE lang p95 89 gegen 263 s).
4. **Inferenzen im Modell.**
   - Full-Stall aller Decoder pro Wechsel.
   - Read-Verlangsamung g durch parallelen Decode.
   - Decode-Raten.
   - Drain des BGEN (ältere Engine).
   - Start-Kosten des fortgesetzten Reads (nicht gemessen, also Kosten eher zu niedrig).
5. **Herkunft der Prod-Kopierkosten.**
   - Sie stammen von 8b46bbdf und möglicherweise teils aus Testfenstern. p1pace hat 0 Prod-Yields.
6. **Schätzfehler.**
   - Ausreißer (z. B. est. new 160 bei 225k total, 26.11. 22:26) erzeugen echte Tail-Lücken. Kein modellierter Wechsel bildet das ab.

**S0b (nur :8091, GPU-Fenster mit der Docs/Bench-Session abgesprochen, nicht über 23:00) muss liefern:**
1. **Decode-Stall pro Wechsel direkt messen.** Erzwungene Yields bei 4 und 8 dekodierenden Streams, per-Token-Zeitstempel, „worst stream gap“. Ziel: Full-Stall bestätigen oder widerlegen, 0,5–1,3 s.
2. **p1pace-Wechselkosten unter Last.** Park und Resume nach q, besonders das Prod-Extra von ~+100 ms beim Resume (`sync_all` wartet auf fremde Streams?), Drain für den BGEN auf p1pace, Startkosten des fortgesetzten Reads.
3. **Admission-Overhead zerlegen.** Ist der fixe Teil von 230–620 ms (BGEN bis erstes Token) wirklich serielle Pipelinezeit? Welcher Anteil lässt sich bündeln oder überlappen (COALESCE_PREFILL)? Davon hängt die Kapazitätsdecke ab, und damit die Antwort für ×3 und mehr.
4. **Yield-Häufigkeit mit echtem `_entry_new`** in einem agentischen bzw. Genesis-Mix, als Kalibrierpunkt für die Simulation. Dazu der SRPT-Abstand zu BY_EST (zweite G1-Bedingung).
5. **Read-Rate neben Decode** (g, x_d) bei 4 bis 8 Streams.
6. **Top-Row-Belegung** (S0b.4) und die Machbarkeit von „Checkpoints verschieben statt kopieren“ im Park.

**Wann neu rechnen:** Wenn die Last nachhaltig über ~1,5× des 7-Tage-Mittels steigt (über ~1200 Admits/h oder ~30k/Tag), mit den S0b-Zahlen und kalibrierter Simulation. Bis dahin ist G1 negativ, und der Plan endet nach S1/S1a/S1b.

---

## Dateien (`/media/raid0/StrataQ38FN/linux/results/s0a-20261203/`)

- `switch-costs.md`, `events-prod.csv`, `events-windows.csv`, `parse_switch.py`, `fit_park.py`, `match.py`: gemessene Wechselkosten.
- `rules-today.md`: heutige Regeln mit Code-Zeilen.
- `load-stats.md`, `admits.csv`, `yield-lines.txt`: Last.
- `sim.py`, `sim-results.md`, `sim-results.json`, `sim/`: Simulator (98 Läufe).
- `review-fidelity/`: Abgleich mit Prod, NOYIELD bei K=2/3, Solo-Pfad.
- `review-numbers/`: 284 Sensitivitätsläufe (`tables.md`).
- `final/noyield_ext.py`, `final/noy-*.json`, `final/noyhalf-*.json`: neue NOYIELD-Läufe bei K = 1, 4 und 8 und mit Overhead ×0,5 bei K = 4 und 8 (sim.py unverändert importiert, nur `today_check` abgeschaltet).
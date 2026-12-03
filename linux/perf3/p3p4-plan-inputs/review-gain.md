Review des Plans P3/P4 unter Aufwand gegen Nutzen. Ich habe nur gelesen: nichts editiert, nichts gebaut, keine GPU und keinen Port angefasst. G/P/RY beziehen sich auf /media/raid0/StrataQ38FN/Strata-212q50-p1pace @0783b1fc; Messdateien liegen unter /media/raid0/StrataQ38FN/linux/results/. [B] = im Code oder Log gelesen, [I] = gefolgert.

**Gesamturteil:** Die Grundannahme des Plans zu den Kopierkosten ist um etwa eine Größenordnung zu hoch. Die Engine-Logs, die schon vorliegen, entscheiden einen Großteil von S0 ohne GPU-Fenster. Danach tragen S2 bis S6 als Latenzhebel kaum noch: über 20 Tage Arbeit, bevor überhaupt ein messbarer Gewinn kommt, und am Ende wenige 100 ms.

1. **[blocker] Park/Resume-Kopie „~1,2 s bei 80K“ ist widerlegt; damit fällt der Haupt-Gewinnposten von P3/P4.**
   - Evidenz [B]: Die Engine-Logs messen die Slot-Kopien direkt (Logzeile G:24259 „slot %d takes … (copied in %.1f ms)“, Yield-Park G:20938):
     - decide2-window-20261203-031250/SPLIT/engine.log: 55K ≈ 52 ms, 80.769 Tok 73,8 ms, 100K ≈ 76 ms, 164.981 Tok 132 ms;
     - Yield-Park bei 11K: 65,8 ms („gives way at 11264 … copied in 65.8 ms“).
   - Die 1,2 s stehen im DESIGN-Dokument (Z. 116) ohne Quelle.
   - Folge [I]:
     - Ein Read mit Yield spart unter P3 höchstens ~0,1–0,2 s.
     - Ein Read ohne Yield zahlt die zusätzliche Kopie Slot→Main (ebenfalls ~50–130 ms). S3 allein ist also netto ≈ 0 bis negativ.
   - Fix:
     - §0 Punkt 2 und das S3-Kriterium („~1 s bei 80K“) auf die gemessenen Werte umstellen.
     - S0.3 zuerst aus den vorhandenen Logs auswerten: `copied in`-Zeilen und Yield-Anzahl pro Arm, z. B. PRIO1S 14 gives way, SPLIT 11.
     - S3 nicht als eigenen Deploy-Schritt führen.

2. **[blocker] Reihenfolge: der erste Latenzgewinn kommt frühestens nach S5 (~15 Agenten-Tage).**
   - S2 bringt nur Korrektheit, S3 ist netto ≈ 0 (Punkt 1), S4 ist ein reiner Refactor.
   - Die tatsächliche Tail-Latenz liegt ohnehin in der Server-Admission, nicht in Kopie oder Drain.
   - Evidenz [B] mt 16×3 Turn 1:
     - SPLIT = heutige Prod: TTFT p95 58,7 s (decide2 SPLIT/mt.txt). Die Admissions warten linear 0 → 41,9 s, der letzte Request „waited 54.9 s, long, max-wait“ (SPLIT/server.out:3081, 3209).
     - Das ist ein Lücke von 13 s vor dem letzten Request, also Server-Policy.
     - 16 gleich lange 11K-Reads sind ein Fall, in dem SRPT gleich FIFO ist. Parallele Reads verschlechtern dort den Mittelwert (#106).
   - Fix: vor S2 zwei Schritte mit ~1 Tag Aufwand einziehen:
     - (a) Die 13-s-Lücke und die max-wait-Pfade im BY_EST-Server erklären.
     - (b) Die effektive Read-Rate pro 11K-Admission unter Last zerlegen: Zuerst ~2 s pro Read (≈5,5k Tok/s), später 3–5 s. Zu klären ist der Anteil von Decode daneben, Drain an Segmentgrenzen, BADM-Kopie und Park-Capture.
   - P3/P4 nur starten, wenn danach ein heterogener Mix (Genesis) noch einen klaren SRPT-Abstand zu BY_EST zeigt.

3. **[major] S1: Die Ursache für #109 ist eine Hypothese, kein Messbefund; der Fix behebt die Physik dahinter wahrscheinlich nicht.**
   - Evidenz:
     - TESTLOG.md:141 nennt die Ursache „(…; Gemini-Neon)“.
     - PRIO1S/server.out:3119-3156: zwei Yields bei 2.048/4.096 Tok direkt vor einer max-wait-Admission. Das stützt die Hypothese teilweise.
     - PRIO1S senkt aber x_r gemessen auf 0,72 statt 0,77 solo (decide2 S2) und die Summe aus 4 Reads um ~11 % (5050 gegen 5651).
     - Bei 16 wartenden 11K-Reads geht dieser Read-Verlust direkt in die Turn-1-Wartezeit: Wall 111 gegen 89 s, Admission-Waits 12,6 → 58 s.
   - Folge [I]: Die Bedingung „p95 ≤ PROD und Mittelwert ≤ PROD“ wird unter Burst-Last strukturell schwer, auch mit `YIELD_MIN_RUN_MS`.
   - Fix:
     - Die Ursache zuerst aus den Logs quantifizieren: Wie viel der 22 s Mehr-Wall sind Re-Yields, wie viel ist niedrigeres x_r?
     - S1 als lastabhängige Policy formulieren, z. B. PRIO nur, wenn ≤1 Read wartet. Das ist die offene Nutzerentscheidung „heutige oder künftige Last“.
     - Achtung: Eine neue `STRATA_*`-Server-Env startet den Tier kalt (siehe Tier-Fingerprint-Memo). Das gilt auch für `YIELD_MIN_RUN_MS`.

4. **[major] S6: Quantum ~500 ms mit Drain widerspricht dem Erhaltungskriterium.**
   - Evidenz: `run()` drainiert immer (P:8070-8073, [B]). Laut Plan kostet ein Drain ~3 Stage-Zeiten ≈ 0,2–0,3 s, bei 512er-Chunks und ~5,4k Tok/s ≈ 95 ms pro Chunk [I].
   - Rechnung [I]: Bei 6 Chunks Quantum ist die Effizienz ≈ 570/(570+285) ≈ 67 %. Das widerspricht dem eigenen Kriterium „Summe der Read-Raten ≥ 0,95×“. RR32 mit 64 Chunks kostete gemessen nur −1 % (#106, TESTLOG:138).
   - Fix:
     - Kein Zeitscheiben-Quantum.
     - SRPT ereignisgetrieben: Gewechselt wird nur bei Ankunft eines kürzeren Reads oder bei Ablauf von `max_wait`.
     - Mindestquantum ≥ ~32 Chunks.
     - Damit ist im Normalfall nur ein Read aktiv. Ein „4 parallel“ entsteht nur als „4 geparkt im Slot“, und genau das macht der heutige Yield schon (Punkt 7).

5. **[major] S6-Kriterien widersprechen sich und sind gegen das falsche Referenzverfahren gerechnet.**
   - „Jeder Read ≥ 0,8× Gesamtrate/N bei gleicher Priorität“ ist Round-Robin-Fairness. Das widerspricht SRPT und ist bei gleich langen Reads laut #106 sogar schlechter für den Mittelwert.
   - „SRPT ≥ 20 % besser als BY_EST“ stützt sich auf das Rechenbeispiel 12,1 gegen 16,7/25,2 s. Dort wird gegen RR/FIFO gerechnet, nicht gegen BY_EST. BY_EST ist bereits schätzungsbasiertes Vorziehen kurzer Reads: warmer 15K-Read TTFT 1,33 s (#108), 2K kalt 0,83–0,91 s (decide2 S1).
   - Fix: Das Fairness-Kriterium streichen und durch eine Starvation-Grenze ersetzen: max(Wartezeit) ≤ `max_wait` + 1 Quantum. Das 20-%-Ziel gegen die gemessene BY_EST-Baseline auf Genesis-Traces aus S0.5 neu ableiten.

6. **[major] S5-Kriterium „kurze Requests ≤4K neben 170K: TTFT < 1,5 s“ ist heute schon erfüllt.**
   - Evidenz: decide2 S1 (summary.md):
     - 2K kalt neben einem 55K-Read: TTFT 0,83–0,91 s;
     - warm 161K + 3,5K neu: TTFT 1,49–1,55 s.
   - Außerdem schließt das Gate Reads unter `PIPE_OVERLAP_MIN` = 8192 aus (G:21041, production.json:119). Ein ≤4K-Request läuft also nie über den Read-Thread.
   - Fix: Das Kriterium relativ zu PROD setzen (≤ 0,8× PROD-TTFT gleicher Klasse) und es auf Admissions ≥ 8K anwenden, die heute einen Yield auslösen.

7. **[major] P4 ist im Kern der heutige Yield-Mechanismus ohne Kopien; der Plan bepreist ihn wie eine neue Fähigkeit.**
   - Evidenz [B]: Reads parken heute schon in den Top-Row-Slots 2/5/8/11. `slot_pad_safe` steht in RY:55 (nicht RY:53, wie der Plan zitiert), `yield_row` in RY:51-54. Logs: „gave way … slot 8/2/5 holds it“ (PRIO1S/server.out). Resume über `pin_slot` (RY:73-80).
   - Physisch kommt Prompt-Durchsatz nicht dazu (Plan §0, s3 n=4 5651 gegen 5445 Tok/s).
   - Der Mehrwert von P4 gegenüber heute:
     - die Kopien (Punkt 1: ~50–130 ms);
     - ein Drain weniger pro Wechsel (~0,2–0,3 s);
     - keine BGEN-Serialisierung über den `ctl`-Lock.
   - Fix: Die Nutzenrechnung in §0 in dieser Form führen, d. h. Δ gegen BY_EST pro Wechsel in ms mal Wechsel pro Request aus den Logs. Das 23–30-Tage-Budget nur freigeben, wenn das Produkt mehr als ~10 % der p95 ergibt.

8. **[major] Den Top-Row-Engpass benennt der Plan, behandelt ihn aber nicht.**
   - Evidenz:
     - Pad-Schutz gibt es nur in der obersten Zeile (RY:46-55).
     - `parks()` nimmt `admit_slot` aus (G:16804).
     - Pad-Zeilen löschen `partial`/`cached` (G:17625-17637).
   - Ein dekodierender Slot 2/5/8/11 blockiert seine Gruppe für Reads. Bei 12 Gesprächen gibt es 0 Read-Plätze.
   - Fix [I]: Weil Kopien gemessen billig sind (Punkt 1), kann der Server einen Decoder aus der obersten Zeile in einen freien unteren Slot derselben oder einer anderen Gruppe verschieben, bevor er einen Read zulässt. Nötig sind dazu:
     - eine BADM-Zielwahl „nie Top-Row, solange untere Slots frei sind“;
     - eine Messgröße in S0: Anteil der Zeit, in der weniger als N Top-Row-Slots frei sind.
   - Ohne diese Zahl ist „bis zu 4“ nicht belegt.

9. **[major] S7 zielt auf Reads, die das Gate gar nicht zulässt.**
   - S7 soll die Ø-Latenz von 4–15K-Reads verbessern, und §0 nennt einen Effizienzgewinn bei 4–15K.
   - Reads unter 8192 laufen aber seriell (G:21041, e55fa457), und S5 behält diese Gate-Bedingung ausdrücklich.
   - Fix: Den Zielbereich auf 8–30K korrigieren oder S0 klären lassen, ob `PIPE_OVERLAP_MIN` beim Read-im-Slot sinken darf (Exaktheit: anderer Pfad, RY:34-37).

10. **[major] Die A/B-Kriterien fangen Tail-Regressionen wie #95–#97 und #109 nicht zuverlässig.**
    - Evidenz:
      - decide2 hat „no repeat arm: no band“ (summary.md, Ratios und load16).
      - PRIO1S bestand agg long, long p95 und joiner, fiel aber mit Turn-1-TTFT p95 96 s durch (mt.txt). Ein globales p95 aus 16 Requests ist faktisch der zweitgrößte Wert.
    - Fix: Für jeden Schritt ab S1 fest vorschreiben:
      - ≥ 2–3 Wiederholungen plus PROD/PROD2-Driftband;
      - p95 und Max **pro Turn und pro Klasse** (kurz, ≥8K, Folgeturn);
      - max. Admission-Wait aus server.out;
      - Decode „worst stream gap“;
      - Wall.
    - Abbruch, wenn eines davon außerhalb des Bands schlechter ist. Mittelwert ≤ PROD allein reicht nicht.

11. **[minor] Im Abbruchkriterium S0 fehlt die Messgröße, die P4 überhaupt beeinflussen kann.**
    - „Kopie + Drain + Warten-auf-Yield“ enthält Wartezeit, die P4 nicht verringert (Erhaltung). Das Warten in der Queue verteilt sich nur um.
    - Fix: Das Kriterium nur auf Kopie + Drain + Yield-Overhead pro Wechsel beziehen (Punkt 7) und das Queue-Warten getrennt ausweisen.

12. **[minor] S8 und PRIO verteilen nur um und bringen keinen Latenzgewinn für Reads.**
    - Der Plan stellt S8 als „vorziehbar“ dar, bei c ≈ 0,92–0,95 [I-Modell].
    - Unter Burst-Last mit wartenden Reads verlängert jeder Prozentpunkt x_r die Admission-Queue (Punkt 3).
    - Fix: S8 an die Bedingung „Read-Queue ≤ 1“ koppeln (adaptiv) oder ausdrücklich als Decode-Policy für die Nutzerentscheidung kennzeichnen.

13. **[minor] Zitierdrift und Herkunft.**
    - `slot_pad_safe` steht in RY:55, nicht RY:53.
    - Der Prod-Binary-Name `p1pace-43299e95` ist ein Binary-Hash und kein Commit (`git cat-file 43299e95` → ungültig; deploy-perf3.sh:38 `EXE_SHA`). Dass Prod genau HEAD 0783b1fc ist, ist also gefolgert.
    - Fix: Vor dem Code den Build-Commit des Prod-Binaries belegen, z. B. über die Build-Info im Binary.

14. **[minor] Aufwand des Server-Teils ist zu knapp angesetzt.**
    - Der Prod-Server hat 11.888 Zeilen mit BY_EST und `_yield_park_pick` (Port-Bericht). S5 plant dafür 1 Tag für Parser, `ctl`-Freigabe und BREADY-Re-BGEN, S6 2,5 Tage.
    - Gleichzeitig verlangen die Punkte 2, 3 und 8 Server-Arbeit, die noch vor der Engine liegt.
    - Fix: Die Server-Diagnose aus Punkt 2 und die Top-Row-Migration aus Punkt 8 als eigene Schritte S1a/S1b mit ~2–3 Tagen einplanen.

**Bestätigt [B], ohne Befund:**
- PRIO ist an, wenn die Variable fehlt (G:12121-12124).
- `parks()` nimmt `admit_slot` aus (G:16804).
- Bilder werden abgelehnt (G:21077-21080).
- `cuda_err_`-Reset plus Drain pro `run()` (P:8070-8073).
- `run_impl` nimmt `ss = *m.ss` (P:3369).
- `overlap_safe` prüft die Init-Sitzung (P:3327).
- `take_stage` dimensioniert nach `ss` und nimmt geborgte Slots, außer bei `STRATA_KV_STAGE_OWN` (P:1309-1335).
- Aufrufstellen `copy_from_slot` G:19900 sowie `copy_to_slot` G:20895 und G:24125.
- PRIO1S ist exakt (decide2 Identity PASS).

**Dateien:**
- /media/raid0/StrataQ38FN/linux/results/decide2-window-20261203-031250/{summary.md,SPLIT/engine.log,SPLIT/server.out,SPLIT/mt.txt,PRIO1S/server.out,PRIO1S/mt.txt}
- /media/raid0/StrataQ38FN/linux/TESTLOG.md:138-141
- /media/raid0/StrataQ38FN/linux/perf3/DESIGN-parallel-prefill-4plus8.md:116
- /media/raid0/StrataQ38FN/Strata-212q50-p1pace/include/strata/program/read_yield.hpp:39-80
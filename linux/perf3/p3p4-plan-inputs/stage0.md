# Stage-0-Scheduling für bis zu 4 Reads + Decode (nur gelesen, nichts geändert)

Kürzel: P = Strata-212q50-p1pace/src/prefill/prefill.cpp, G = …/src/program/generate.cpp, V = …/src/core/verify.cpp, DF = …/include/strata/program/decode_floor.hpp. Messdaten: p0 = linux/results/p0-window-20261203-001204, d1 = decide-window-20261203-020929, d2 = decide2-window-20261203-031250. Die Kennzeichnung [Code] und [Messung] steht für belegt, [abgeleitet] für eigene Rechnung oder Schluss.

## 1. Kurzfassung
- **GPU0-Zeit verhält sich wie eine erhaltene Größe.** Read-Anteil plus u·Decode-Anteil ergibt ≈ 0,95–1,04, egal ob mit oder ohne PRIO. Mehr Gesamtdurchsatz gibt es nur, wenn GPU0 weniger Arbeit bekommt (Split) oder die Pipeline seltener leerläuft (Drain). Scheduling verteilt die vorhandene Zeit nur um.
- **Hauptmechanismus Read gegen Decode:** Stream-Priorität (PRIO=1). Sie tauscht Read-Zeit gegen Decode-Zeit etwa 3× effizienter als der Chunk-Floor.
- **Layer-Slices** braucht es nur für Decode-Ziele über dem PRIO1-Punkt (Decode mehr als ~50 % von allein) oder als steuerbaren Regler. Dann als Token-Bucket an der Layer-Schleife von Stage 0. Chunk-Pausen (der Floor) nicht weiterverfolgen.
- **Read gegen Read:** ganze Chunks, T=512 im eigenen Raster jedes Reads, SRPT mit Aging statt reinem Round-Robin.
- **Die GPU1–3-Blase lässt sich mit „Stage 0 von Read B“ nicht füllen.** Auch Read B muss durch GPU0. Wirksam sind nur zwei Dinge: Split-Balance und der Wegfall des Drains zwischen Reads (je Read-Grenze ~3 Stage-Zeiten, also ~0,2 s).

## 2. Belegte Fakten

**[Code] Chunk-Größe und Chunk-Schleife**
- Prod setzt `--prefill 512` und kein `--prefill-pipe` (linux/configs/production.json). Damit liefert `plan_chunk` 0 (P:2846–2850), und es gilt C = m.T = 512 (P:3440–3441).
- Mit `--prefill-pipe` hinge C von n ab (`pipeline_chunk`). Für die Exaktheit muss jeder Read also sein eigenes Raster auf seinem eigenen n behalten.
- Chunk-Schleife der ersten Stage: P:3518. `stop_at_chunk`/`should_yield` werden nur in Stage 0 bei c0>0 geprüft (P:3523–3532). `chunk_t0_` liegt bei P:3533.
- Layer-Schleife: P:4099, `for (l = LB; l < LE; ++l)`.

**[Code] Übergabe zwischen den Stages**
- D2H in 8 Stücken plus `cudaEventSynchronize(hand_done)`: Der Host wartet auf den ganzen Chunk (P:6316–6340).
- Danach folgt `on_stage_chunk` (P:6344) und das Warten auf den vorigen Chunk des direkten Nachfolgers (P:6345).
- Die nächste Stage startet asynchron (P:6346–6366), der Doppelpuffer wird mit `hand_buf_ ^= 1` umgeschaltet (P:6371). Benachbarte Stages liegen also höchstens 1 Chunk auseinander.
- `Prefill::run` drainiert nach jedem Lauf die ganze Kette (P:8069–8076, `drain_pipeline` P:7956).

**[Code] Per-Layer-Host-Sync im Prompt-Pfad**
- Pfad „host grouping“: `cudaStreamSynchronize(m.cs)` je Layer (P:4914–4981, „waiting for the GPU (attention, router) at layer“).
- [Messung, nsys-sqlite s2x8-read, Read-Thread von Stage 0] 1679 Stream-Syncs in 12,15 s bei ~111 Chunks, also ≈ 15 pro Chunk (14 Layer + Ende). Ø 6,26 ms pro Sync.
- [abgeleitet] Prod nimmt diesen Pfad. Der Host ist damit höchstens ~1 Layer voraus, ein Layer-Gate würde also rechtzeitig entscheiden.

**[Code] Decode-Fenster**
- Ein Fenster ist pro Stage ein einziger Graph über alle Layer dieser Stage (V:5142), und pro Stage läuft nur eines gleichzeitig (`b_running_`, V:5137).
- `pump` startet es je Stage k (G:17672). Prefill kann sich deshalb nur durch Gleichzeitigkeit in ein Fenster schieben, nicht dazwischen.

**[Code] Prioritäten**
- `STRATA_PIPE_OVERLAP_PRIO` gilt im Code als an, wenn ungesetzt (G:12121–12127). Prod setzt explizit 0.
- Bei 1 kommt der `cs_` des Verifiers auf `prio_hi` (G:12304, G:12402 → V:1267–1280), außer wenn `STRATA_GRAPH_PRIO` gesetzt ist (dann gp_mid, V:1271–1273).
- Prompt-Streams laufen mit Default 0 = niedrigste Priorität (nsys: prefill [0]).
- [Messung d1/d2] PRIO1 und PRIO1S sind identisch zu PROD (fixed + conc PASS). Die Reihenfolge der Ausführung ändert also keine Bits.

**[Code] Decode-Floor (1b9a003b, 8f2a51fe, 0783b1fc)**
- Pause pro Stage nach dem Chunk, auf eine gemeinsame Periode ausgerichtet (`overlap_floor_wait` G:14207–14262).
- Aufruf aus `on_stage_chunk` (G:14280–14292). Die letzte Stage wartet erst nach ihrem `on_chunk` (G:14268–14276).
- Arithmetik in DF:72/90/117. Granularität = 1 Chunk (~72–90 ms).

**[Code] Kurze Segmente**
- `STRATA_PIPE_OVERLAP_MIN=8192` (Prod): Segmente unter 8192 neuen Tokens laufen seriell, nicht überlappt (e55fa457).

**[Messung p0, nsys s2x8, Split 14,26,37] Lage auf den GPUs**
- Busy GPU0–3: 98,6 / 78,4 / 68,2 / 73,7 %. Leerlauf GPU1–3: 21,6 / 31,8 / 26,3 %.
- Prefill-Kernel-ms GPU0–3: 9948 / 7690 / 6460 / 6427. Das entspricht 14 / 12 / 11 / 11 Layern: gdn_rec-Aufrufe 1258/1029/913/917 ≈ 11/9/8/8 GDN plus je 3 QSA.
- GPU0-Kernel sind dieselben Aufrufe, aber 17–30 % langsamer (`mul_mat_q_tab` 97 gegen 79 µs/Aufruf, `gdn_rec` 574 gegen 436 µs), weil daneben Decode läuft.
- Decode-Fenster Stage 0: Span 4,3 ms allein gegen 12,5 ms neben dem Read. Start-Abstand 5,6 gegen 13,9 ms. GPU0 ist bei Decode allein zu 77,8 % belegt.

## 3. Erhaltungsmodell [abgeleitet aus den Messungen]

x_r = Read / solo, x_d = Decode / allein, u = GPU0-Bedarf von Decode allein.

| Messung | x_r | x_d | x_r + u·x_d |
|---|---|---|---|
| p0 nsys NEW s2x8 | 56,7K Tok × 1/6338 = 8,94 s | 875 Fenster × 4,29 ms = 3,75 s | 12,69 s in 12,15 s = **1,044** |
| d1 Split 14, NEW | 0,731 | 0,396 | Paar mit PRIO1 → u≈0,70, c≈1,01 |
| d1 Split 14, PRIO1 | 0,655 | 0,505 | (s. o.) |
| d2 Split 12, SPLIT | 0,752 | 0,373 | Paar mit PRIO1S → u≈0,54, c≈0,95 (nur 2 Punkte) |
| d2 Split 12, PRIO1S | 0,685 | 0,497 | (s. o.) |
| p0 Floor 0,5 (s2x8) | ~0,37–0,39 | 0,633 | **≈0,81–0,88** |

- **Wechselkurs:**
  - PRIO1: 1,4–1,85 Punkte Decode pro Punkt Read.
  - Floor: ~0,6 Punkte Decode pro Punkt Read.
- **Grund für den schlechten Floor-Kurs:** In der Pause läuft nur Decode, und Decode lastet GPU0 nur zu u aus. Verlust ≈ (1−u)·f, bei f=0,5 also 12–19 %. NSYSF50 bestätigt das mit 27–30 % GPU-Leerlauf.
- **Folge:** „Nahe 100 %“ ist schon erreicht. Die Pipeline teilt sich ~4,9–5,4k Tok/s (Split 12) zwischen allen Reads. Vier Reads bringen nicht mehr Prompt-Durchsatz als einer.
- **Beleg s3 n=4 (Split 12):** 4 kalte 60K-Reads zusammen kommen auf 5651–5742 Tok/s in Summe, ein Read daneben auf 5320–5445.

## 4. Vorschlag

### a) Read gegen Read (Chunk-Ebene)
- **Quantum:** 1 ganzer Chunk, T=512 im eigenen Raster des Reads (c0 ab pos0 des Reads, letzter Chunk n−c0). Das ist exakt, weil sich nur die Reihenfolge ganzer Chunks ändert. Gepackte Chunks mehrerer Reads und kleinere T bleiben verworfen.
- **Gegen kleinere Chunks spricht #50:** Jeder Chunk liest die gerouteten Experten neu. Mit 128 lag long bei 275 statt 357 Tok/s (−23 %), mit 64 bei −40 %. T beeinflusst außerdem MMQ-, stream-k- und cuBLAS-Wahl (Design-Doc).
- **Reihenfolge:** SRPT mit `max_wait`-Aging und Hintergrundklasse (`read_sched.hpp` aus ll7, 1 Read pro Gruppe auf den Top-Row-Slots). Kein reines Round-Robin.
- **Rechenbeispiel bei 4,87k Tok/s, 1×100K + 3×15K gleichzeitig:**

  | Verfahren | Ø Fertigstellung | p100 (Max) |
  |---|---|---|
  | FIFO, 100K zuerst | 25,2 s | 29,8 s |
  | Round-Robin pro Chunk | 16,7 s | 29,8 s |
  | SRPT | 12,1 s | 29,8 s |

  Bei gleich langen Reads verschlechtert paralleles Vorankommen den Mittelwert: #106 RR32, erster Read fertig bei 66 % statt 25 % der Wall-Zeit.
- **Kein Drain zwischen Reads:** Der erste Chunk von B geht in Stage 0, sobald A's letzter Chunk Stage 0 verlässt. Heute drainiert `run()` (P:8069–8076).
- **Gewinn [abgeleitet]:** pro Read-Grenze ~3 Stage-Zeiten ≈ 0,2 s. Die Effizienz eines Reads mit m Chunks steigt von m/(m+3) auf ~1.

  | Read | Chunks m | heute m/(m+3) |
  |---|---|---|
  | 4K | 8 | 73 % |
  | 15K | 30 | 91 % |
  | 100K | 200 | 98,5 % |

  Das ist die eigentliche Füllung der GPU1–3-Blase, und sie bringt fast nur bei kurzen und mittleren Reads etwas. Voraussetzung: `bind_session` pro Chunk (ll7 7b731a76) sowie `kv_pending`/Prefetch und PLE-Lookahead pro (Job, Layer).

### b) Read gegen Decode auf Stage 0 (Layer-Ebene)
1. **Stufe 1:** PRIO=1, nur auf der Engine-Seite. Das ist verlustarm (c≈0,95–1,0) und als exakt gemessen.
   - Das PRIO1S-Problem unter Burst-Last (mt 16×3: 111 s Wall, p95 96 s, #109) liegt im Server: Ein über max-wait zugelassener Read wird sofort wieder per BYIELD geparkt. Das ist vorher zu beheben.
   - Allein erreicht PRIO1 nur den Punkt x_d≈0,50 und ist nicht regelbar.
2. **Stufe 2, nur falls x_d über 0,5 verlangt wird oder Decode-p95-Lücken stören:** Token-Bucket-Gate am Kopf der Layer-Schleife von Stage 0 (P:4099).
   - Der Verifier legt pro Stage „Fenster in Flug“ und ein Done-Event offen, aufgezeichnet auf `cs_` direkt nach `cudaGraphLaunch` (V:5142–5145).
   - Hat Decode Guthaben (es wächst mit f_d·dt, solange Slots dekodieren), setzt der Prompt-Stream `cudaStreamWaitEvent` auf dieses Event. Nie einen Host-Sync. Ein noch nicht aufgezeichnetes Event ist ein No-op.
   - Gate nur auf Stage 0 (und auf Stage 1, falls sie nach dem Split der Engpass ist). GPU1–3 haben Spielraum.
   - **Modell:** Fensterperiode ≈ 4,3 + k·5,8 ms.
     - k=1: x_d≈0,55, x_r≈0,57, also etwa der PRIO1-Punkt.
     - k=2: x_d≈0,35, x_r≈0,73, also etwa heute.

     Mehr Decode gibt es nur, wenn bei Guthaben jedes Fenster gegated wird.
   - **Kosten:** Ein Teil des Überlappungsgewinns geht verloren, c sinkt geschätzt auf ~0,92–0,95.
   - **Deadlock-Prüfung:** Der Decode-Graph wartet auf Host-Flags (PLE-Flag in `batch_serve`, V:5163–5168). Der Read-Thread darf diese nie bedienen.
3. **Floor (DF, G:14207ff):** abgeschaltet lassen. Nicht weiter ausbauen.

### c) GPU1–3-Blase
- Die Blase ist Stufen-Ungleichgewicht. Alles, auch Decode, muss erst durch GPU0.
- **Split:** 12,25,37 ist gemessen (Solo +11,6 %, 4 Reads +23 %).
- **Rechnung für 12,25,37 [abgeleitet]:** Pro Layer ergibt sich G0 ≈ 8,5 s gegen G1 13 Layer ≈ 8,3 s, damit sind G0 und G1 jetzt Co-Engpass. Bei Decode war GPU3 schon vorher zu 72,9 % belegt (LM-Head).
- **11,24,36** ist vom VRAM her möglich: GPU3 hat 2637 MiB frei, nach einem Layer mehr ~1,3 GiB (Minimum ~0,8). Es kann aber Decode auf Stage 3 kippen. Erst messen.
- **Die Stage-Helper-Hilfe** (P:3428–3430, P:2514ff) ist nicht nutzbar: nur für Ein-Chunk-Prompts mit gestreamten Experten.

## 5. Erwartete Zahlen für 4+8, Split 12

| Betriebspunkt | x_r | Reads gesamt | pro Read (4, RR) | Decode/Stream (8 Slots, allein ~62) |
|---|---|---|---|---|
| PRIO 0, heute (gemessen) | 0,75 | ~5,3k | ~1,3k | ~23 (37 %) |
| PRIO1 (gemessen PRIO1S) | 0,685 | ~4,9k | ~1,2k | ~31 (50 %) |
| Gate x_d=0,65 [Modell] | ~0,60 | ~4,2k | ~1,05k | ~40 |
| Gate x_d=0,8 [Modell] | ~0,52 | ~3,7k | ~0,9k | ~50 |
| Floor f=0,5 (zum Vergleich) | ~0,39 | ~2,8k | ~0,7k | ~39 |

- Mit SRPT bekommt der kürzeste Read die ganze Read-Rate.
- TTFT eines 4K-Reads neben langen Reads ≈ Füllung (~0,2–0,3 s) + 4K/Read-Rate ≈ 1–1,2 s.
- Zum Vergleich heute über Yield (BY_EST): warmer 15K-Read neben einem kalten 55K-Read hat eine TTFT von 1,33 s (#108).
- Der Gewinn von P3/P4 gegenüber heute besteht also aus den Park-/Resume-Kopien und dem Drain. Er ist nicht groß und muss gemessen werden.

## 6. Zuerst messen
1. nsys wie im P0-Arm NSYS, aber mit Split 12,25,37 (fehlt bisher): Busy pro Stage für Prefill und Decode allein. Dabei klären: Welche Stage ist jetzt Engpass, G0 oder G1, und welchen Wert hat u für 8 Slots in 4 Gruppen der Breite 2?
2. Erhaltungsgerade an 3–4 Punkten (PRIO 0/1, F25/F50) mit Wiederholung. Damit c und u statt der jetzigen Zwei-Punkt-Schätzung festlegen.
3. Prüfen, ob Prod wirklich den Per-Layer-Sync-Pfad nimmt (P:4981; einmalig per Log oder Trace). Davon hängt ab, ob das Layer-Gate rechtzeitig greift.
4. Prototyp-Gate (Env, Standard aus) auf :8091: Fenster-Span auf Stage 0 (Ziel ≤ 6–7 ms statt 12,5 ms), x_r/x_d gegen PRIO1, bt16 + compare_replies.
5. Wechselkosten zwischen Reads pro Chunk gegenüber RR32 (−1 %, #106) auf 4×60K und 170K + 3×20K: Bindung der Session, KV-Staging-Lokalität über 28.672 Tokens, PLE-Lookahead.
6. Drain-Verlust heute: Leerlauf von GPU0 und GPU1–3 an Read- und Segmentgrenzen bei agentischem Mix (4–30K neue Tokens). Dabei auch die Wirkung von `PIPE_OVERLAP_MIN=8192` (kurze Reads laufen seriell).
7. Latenz Ankunft bis Fertigstellung (Mittelwert/p95) für SRPT gegen RR gegen heutiges BY_EST, mit Genesis-Traces.

## 7. Exaktheit und Risiken
- **Exakt bleibt:** Reihenfolge ganzer Chunks, Stream-Prioritäten und GPU-seitige Event-Waits ändern keine Kernel-Eingaben. Für PRIO ist das gemessen, für das Gate gilt es per Konstruktion.
- **Nicht exakt:** variable T oder gemeinsame ubatches. Auch der CPU-Expertenanteil wäre zeitabhängig („which stage won the pool…“, P:3444–3446). Er muss bei verschachtelten Reads aus bleiben.
- **Risiko:** versteckter Zustand von Chunk zu Chunk in `Prefill::Impl` beim Wechsel der Session (Audit aus dem Design-Dokument, P3).

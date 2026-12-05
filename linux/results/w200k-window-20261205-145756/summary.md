# w200k - Production bei ~200K Kontext (w200k-window-20261205-145756)

Engine `strata-212q50-l6-75c2f059`, Konfiguration = production.json (none; Port 8091, eigenes Log, frische Tier-Ablage), Split 12,25,37; Modell qwen3.8-flash-next-unsloth-ud-iq4_xs; 3 von 3 Wiederholungen, 3 von 3 Parallel-Läufen; Boot-Gate PASS.
Alle Anfragen: synthetischer Worttext, temperature 0, Thinking aus; Decode 512 Tokens (Wortlisten-Fortsetzung, kein ignore_eos), Parallel 512 Tokens je Strom.

| Messung | Metrik | n | p50 | min | max |
|---|---|---:|---:|---:|---:|
| (1) Kaltes Lesen | Prompt-Tokens | 3 | 200 058 | 200 039 | 200 107 |
|  | TTFT (s) | 3 | 30.77 | 30.75 | 30.83 |
|  | Engine-Leserate (tok/s) | 3 | 6 546 | 6 537 | 6 550 |
|  | Engine-Lesezeit (s) | 3 | 30.56 | 30.54 | 30.61 |
|  | Wall (HTTP, inkl. 1 Token) (s) | 3 | 30.82 | 30.80 | 30.88 |
|  | Paralleles Parken der Vorgänger-Unterhaltung: capture_ms (INFO) (ms) | 3 | 711.8 | 688.5 | 746.5 |
|  | Paralleles Parken: wait_ms (INFO) (ms) | 3 | 0.0 | 0.0 | 0.0 |
| (2) Decode bei 200K | Erzeugte Tokens | 3 | 512 | 512 | 512 |
|  | Engine-Decode (tok/s) | 3 | 263.9 | 203.8 | 269.9 |
|  | Client-Decode (1. bis letzter Text) (tok/s) | 3 | 265.7 | 204.6 | 271.8 |
|  | MTP-Akzeptanz (%) | 3 | 98.2 | 92.2 | 98.7 |
|  | TTFT (Prompt wiederverwendet) (s) | 3 | 0.15 | 0.15 | 0.16 |
| (3) Warmer Folgeturn (+~200 Tokens) | TTFT (s) | 3 | 0.425 | 0.425 | 0.426 |
|  | Engine wiederverwendet (Tokens) | 3 | 200 569 | 200 550 | 200 618 |
|  | Engine gelesen (Tokens) | 3 | 221 | 221 | 222 |
|  | Engine-Lesezeit (ms) | 3 | 319 | 318 | 320 |
| (4) Rückkehr nach ~2K-Fremdanfrage | TTFT Fremdanfrage (s) | 3 | 1.016 | 1.016 | 1.035 |
|  | TTFT Rückkehr [cache-restored-live] (s) | 3 | 0.511 | 0.509 | 0.514 |
|  | Engine gelesen [cache-restored-live] (Tokens) | 3 | 30 | 30 | 30 |
|  | Engine-Prompt-Zeit inkl. Wiederherstellung [cache-restored-live] (ms) | 3 | 405 | 404 | 406 |
|  | Cache-Wiederherstellung [cache-restored-live] (ms) | 3 | 226.0 | 225.9 | 227.2 |
| (5) Slot-Rückgabe 200K (all it holds) | Tokens | 3 | 200 099 | 200 061 | 200 143 |
|  | Gesamt (ms) | 3 | 434.4 | 429.7 | 439.8 |
|  | copy_ms (ms) | 3 | 245.1 | 243.1 | 245.6 |
| (6) Zwei 200K-Gespräche parallel | Pro Strom im Überlappungsfenster (beide senden Text) (tok/s) | 6 | 90.1 | 74.0 | 164.4 |
|  | Gesamt im Überlappungsfenster (tok/s) | 3 | 180.3 | 153.1 | 320.1 |
|  | Überlappung (beide senden Text) (s) | 3 | 3.07 | 1.52 | 5.62 |
|  | Engine pro Slot, token-gewichtet (Lanes-Zeilen mit 2 Slots) (tok/s) | 6 | 92.6 | 79.7 | 170.7 |
|  | Engine Lanes-Zeit mit 2 Slots (ms) | 3 | 2 965 | 1 405 | 5 486 |
|  | Pro Strom ganze Lebensdauer (INFO) (tok/s) | 6 | 107.0 | 45.1 | 128.0 |
|  | Gesamt über die ganze Spanne (INFO) (tok/s) | 3 | 152.5 | 124.0 | 203.0 |
|  | Warten auf usage/DONE nach letztem Text (INFO) (s) | 6 | 0.05 | 0.05 | 0.10 |
|  | Abstand der ersten Tokens (s) | 3 | 1.05 | 1.05 | 1.05 |
|  | Aufnahme gelesen (Admission read) (Tokens) | 6 | 53 | 53 | 53 |
| Speicher nach Kaltlesen | VRAM GPU0 belegt (von 24576 MiB) (MiB) | 3 | 20 385 | 20 384 | 20 390 |
|  | VRAM GPU1 belegt (von 24576 MiB) (MiB) | 3 | 22 771 | 22 765 | 22 771 |
|  | VRAM GPU2 belegt (von 24576 MiB) (MiB) | 3 | 22 557 | 22 551 | 22 557 |
|  | VRAM GPU3 belegt (von 24576 MiB) (MiB) | 3 | 21 551 | 21 543 | 21 551 |
|  | Host MemAvailable (GiB) | 3 | 144.3 | 137.3 | 153.4 |
|  | Host Cached (Page-Cache inkl. GGUF) (GiB) | 3 | 143.2 | 143.2 | 143.3 |
|  | Engine RSS (GiB) | 3 | 148.5 | 139.9 | 157.0 |
|  | Engine RSS anon (GiB) | 3 | 22.2 | 13.7 | 30.7 |
|  | Engine RSS file (GGUF-Seiten) (GiB) | 3 | 83.5 | 83.5 | 83.5 |
|  | Engine RSS shmem (GiB) | 3 | 42.7 | 42.7 | 42.7 |
|  | Engine RSS-Spitze (VmHWM) (GiB) | 3 | 148.5 | 139.9 | 157.0 |
|  | Testserver-cgroup memory.current (GiB) | 3 | 66.5 | 57.9 | 75.0 |
|  | Testserver-cgroup memory.peak (GiB) | 3 | 66.5 | 57.9 | 75.0 |

- (0) Aufwärm-Lesen (ungezählt) nach dem Boot: 200159 Tokens, TTFT 30.6881 s, Engine 200159 gelesen in 30450 ms
- (1) beobachtete Pfade: rep 0 cold, rep 1 cold, rep 2 cold; alle wie gewollt
- (2) beobachtete Pfade: rep 0 reuse, rep 1 reuse, rep 2 reuse; alle wie gewollt
- (3) beobachtete Pfade: rep 0 reuse, rep 1 reuse, rep 2 reuse; alle wie gewollt
- Engine-Zeilen-Zuordnung (eindeutig: Prompt-Tokens = usage, Reihenfolge, erzeugte Tokens): unbekannt 0
- (1) Parken um das Kaltlesen (Vorgänger-Unterhaltung, asynchron): rep 0: 200159 Tok capture=async capture_ms 746.5 wait_ms 0.0 bei 0.19 s; rep 1: 200262 Tok capture=async capture_ms 711.8 wait_ms 0.0 bei 0.18 s; rep 2: 200155 Tok capture=async capture_ms 688.5 wait_ms 0.0 bei 0.184 s
- (4) Pfad der Rückkehr: cache-restored-live 3x; rep 0: restored 200840 of 200840 tok (live) in 227.2 ms; rep 1: restored 200773 of 200773 tok (live) in 225.9 ms; rep 2: restored 200793 of 200793 tok (live) in 226.0 ms
- (5) Slot-Rückgabe: 3 von 3 gültig, moved 3, Pfade ['direct']
- (2) Decode-Ende: length 512, length 512, length 512
- (6) Lauf 0: Überlappung 1.524 s, im Fenster je Strom [74.02, 79.12] tok/s (Tokens [112.8, 120.6], aus dem Textanteil), ganze Lebensdauer [45.11, 127.03] tok/s; Engine-Lanes: 1 von 1 Zeilen mit 2 Slots, Slot 0 112 Tok / 1405 ms = 79.72 tok/s, Slot 3 124 Tok / 1405 ms = 88.26 tok/s; Aufnahme gelesen [53, 53], Zuordnung ['prompt tokens', 'prompt tokens']; Fehler keine
- (6) Lauf 1: Überlappung 3.073 s, im Fenster je Strom [164.37, 155.68] tok/s (Tokens [505.2, 478.4], aus dem Textanteil), ganze Lebensdauer [123.86, 128.01] tok/s; Engine-Lanes: 1 von 1 Zeilen mit 2 Slots, Slot 0 506 Tok / 2965 ms = 170.66 tok/s, Slot 3 486 Tok / 2965 ms = 163.91 tok/s; Aufnahme gelesen [53, 53], Zuordnung ['prompt tokens', 'prompt tokens']; Fehler keine
- (6) Lauf 2: Überlappung 5.617 s, im Fenster je Strom [90.28, 90.01] tok/s (Tokens [507.1, 505.6], aus dem Textanteil), ganze Lebensdauer [76.67, 90.16] tok/s; Engine-Lanes: 1 von 1 Zeilen mit 2 Slots, Slot 0 505 Tok / 5486 ms = 92.05 tok/s, Slot 3 511 Tok / 5486 ms = 93.15 tok/s; Aufnahme gelesen [53, 53], Zuordnung ['prompt tokens', 'prompt tokens']; Fehler keine
- Anfragefehler: 0; Engine 'not parked'-Zeilen 0, CUDA-Fehlerzeilen (Bench) 0

==> (global) PROD: MMQ in place 48 of 48 layers, engine starts 1, restart lines 0, CUDA error lines 0: PASS

Grenzen: absolute Werte einer frischen Testinstanz mit Produktions-Binary und -Konfiguration (Port 8091). Host-RAM wie in Produktion: der Page-Cache (GGUF-Seiten) wird nach dem Laden NICHT zurückgefordert (kein bench_reclaim), MemoryMax wie die Produktions-Unit; aber der RAM-/SSD-Gesprächscache startet leer und es gibt keinen Produktionsverkehr. Ein ungezähltes 200K-Aufwärm-Lesen läuft vor den Wiederholungen; jedes Kaltlesen kann mit dem asynchronen Parken der vorherigen Unterhaltung überlappen (capture_ms / wait_ms oben). Einzelnutzer außer (6); 3 Wiederholungen je Messpunkt (p50 = Median von <= 3 Werten); TTFT/Wall inkl. HTTP; Engine-Werte nur bei eindeutiger Zeilen-Zuordnung; Schritte auf einem anderen Pfad als gewollt und markierte Parallel-Läufe stehen getrennt und zählen nicht im Median. (6): Tokens im Überlappungsfenster aus dem Textanteil des Stroms geschätzt; die Engine-Rate pro Slot = Summe Tokens / Summe Lanes-ms der Zeilen mit zwei erzeugenden Slots. Decode-Raten hängen vom Text ab (Wortliste, MTP-freundlich); 'Engine-Decode' = erzeugte Tokens / Decode-Zeit aus der Engine-Zeile.

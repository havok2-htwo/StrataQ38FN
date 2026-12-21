# NemoChonk-Nano-95B-A7B Ultra (Mistral 5 95B) auf RTX 5090: Endstand 2026-12-21

Vergleich in derselben Liga: **NemoChonk Ultra (95B-A7B)** gegen **Qwen3.8 Flash-Next 180B IQ4_XS**
(nicht Qwen4 35B). Gleiche Box, gleicher Benchmark (`bench_strata.py`, gleiche Prompts, `reasoning_effort: none`).

## Setup

| | |
|---|---|
| Box | RTX 5090 32 GB, 64 GB RAM, Ryzen 9800X3D, Windows 11, CUDA 12.8 |
| Engine | Strata v0.2.36.1 + 7 Patches (`windows/patches/nemochonk/`), ncx, Build `120a`, Branch `nemochonk-strataq38` @ 5356442e2 |
| Packs | Ultra 50.7 GB + DMTP5 1.08 GB (MTP-Drafter) + Vision 1.74 GB, `C:\StrataQ38FN-models\NemoChonk-Nano-95B-A7B-Strata` |
| Config | `Strata\strata-nemochonk-ultra.json` + `.env` (Kopie in `strata-configs\`) |
| Kontext | 131072, KV bf16 fest (1.25 GiB), 1 Slot |
| Features | RAM-Parking 4096 MiB/16 Slots (Floor 2048 MiB), Boundary-Checkpoints, SSD-Tier (64 GB Cap), STRATA_DELTA (256 MiB), MTP/Spec-Decode inkl. Sampling (`--spec-sampled 1`), Vision auf CPU |
| Server | nur `127.0.0.1:8080` (`BIND_HOST=127.0.0.1` in der .env) |

## Speicher-Karte (gemessen nach READY)

| Ebene | Inhalt | Groesse |
|---|---|---|
| VRAM (31.8 GiB) | Trunk 4.33 + Experten-Pool 21.10 (6678 Slots = 47 % der Experten) + State/KV 1.28 + DMTP5 1.07 | Engine 29.47 GiB; nvidia-smi 30.8 GB inkl. Desktop |
| RAM (64 GB) | alle Experten gepinnt 42.17 GiB, CPU-Vision 1.75 GiB | Engine Working Set 44.8 GiB, Private Commit 74.8 GiB; frei nach READY 7.8 GiB |
| RAM, dynamisch | geparkte Konversationen (max. 4 GiB, Floor 2 GiB frei), STRATA_DELTA-Snapshots (max. 256 MiB, Python) | im Test bis 3.76 GB/16 Eintraege; freier RAM fiel dabei auf ~4.3 GB |
| SSD | Tier `C:\StrataQ38FN-models\strata-data\conversation-tier-nemochonk`, Cap 64 GB, 256 GB/Tag, min. 48 GB frei | ~145 MiB pro 6K-Chat, ~240 MiB pro 16K-Chat; C: hat 161 GB frei |

Experten aus dem RAM zu nehmen kostet ~3-4 % Decode pro GiB (Messung Schritt "park"), deshalb bleiben alle gepinnt.

## Geschwindigkeit gegen Qwen3.8 Flash-Next 180B (greedy, Decode tok/s, Median)

| Lauf | chat | code | de | long4k | long32k |
|---|---|---|---|---|---|
| Qwen3.8 `baseline-iq4xs` | 127.2 | 154.5 | 121.1 | 115.9 | - |
| Qwen3.8 `B7-baseline-again` | 127.5 | 160.9 | 132.0 | 130.6 | - |
| Qwen3.8 `C3-ctx128k` | 106.6 | 59.6 | 93.7 | 131.0 | 172.2 |
| Qwen3.8 `PROD-iq4xs-rerun` | 85.3 | 164.4 | 131.4 | 142.9 | - |
| NemoChonk stock `NC-ultra-greedy` | 188.9 | 210.6 | 153.5 | 206.3 | 248.1 |
| **NemoChonk final `NC-final-greedy`** | **184.5** | **212.2** | **158.2** | **193.2** | **250.3** |
| final gegen bestes Qwen3.8 | +45 % | +29 % | +20 % | +35 % | +45 % |

Prefill kalt (TTFT run 0, gleicher Text, andere Tokenizer):

| Prompt | Qwen3.8 | NemoChonk final |
|---|---|---|
| long4k | 6191 Tok in 4.37-5.22 s (~1.3K tok/s) | 5453 Tok in 0.94 s (~5.8K tok/s) |
| long32k | 28070 Tok in 10.4 s (~2.7K tok/s, nur C3) | 23190 Tok in 3.17 s (~7.3K tok/s) |

Sampling T=1 (Kartenwerte min_p 0.005):

| Lauf | chat | code | de | long4k | long32k |
|---|---|---|---|---|---|
| NemoChonk stock `NC-ultra-t1` (kein Spec bei T>0) | 108.2 | 102.9 | 111.0 | 103.3 | 97.0 |
| **NemoChonk final `NC-final-t1`** (exaktes Spec-Sampling) | **173.3** | **200.2** | **151.3** | **195.8** | 175.6* |

\* long32k bei T=1: Antworten nur 25/305/43 Tokens lang, Wert verrauscht. Fuer Qwen3.8 gibt es keine T=1-Zeilen.

Hinweise: Qwen3.8-Zeilen sind vom 2026-10-06 mit 384 statt 512 Ausgabe-Tokens (anderer Server-Stand 228m).
Final vs. stock greedy liegt im Rauschen (long4k-Einzellaeufe 193/193/216).

## Cache-Verhalten (final config, greedy, `windows/nemochonk_conv_test.py`)

| Szenario | Ergebnis | TTFT |
|---|---|---|
| alternate A ~6K / B ~31K, 4 Turns je | 111,426 von 111,602 Prompt-Tokens wiederverwendet (6/6 Turns) | 0.12-0.16 s statt 1.2 / 3.7 s kalt; Park 17-70 ms, Restore 17-34 ms |
| siblings (6K System-Prompt + 5 Tools) | B1, A2 und C1 (anderer reasoning_effort) nutzen den Header: 6350 von ~6.6K | 0.18-0.23 s statt 1.23 s |
| regenerate | naechster Turn 5865/5900, Regenerate 5898/5900, editierte Nachricht 5865/5903 | 0.03-0.09 s |
| image (512x384 PNG + 6K Text, Vision CPU) | Turns 2-6: 6145-6290 wiederverwendet, MTP draftet auch nach dem Bild | t1 6.24 s, danach 0.08-0.10 s |
| delta (STRATA_DELTA, Bild-Chat) | Turns 2-4 als `strata_delta`: 6145/6189/6227 wiederverwendet; der gleiche Turn voll gesendet: gleiche prompt_tokens (6253), **identische** Greedy-Antwort; unbekannte Basis -> **HTTP 409** `strata_delta_base_unknown` | 0.07-0.10 s |
| SSD-Tier (Test-Config 1 Slot/1 GiB, 16K-Chats, `--purge`) | Schreiben 145-165 ms (238 MiB), Laden von SSD 96-107 ms; Antwort nach Disk-Restore **identisch** zur RAM-Restore (2/2) | RAM 0.21 s, Disk 0.32 s, Disk nach Warm-Restart 0.75 s (erster Request 117 tok/s, Experten-Heat kalt) |
| restart (final config, Stop-All) | Chat lag nur im RAM-Cache: nach dem Neustart cached 0 | 1.31 s, Decode 99.6 tok/s (Heat kalt) |

Waehrend der ganzen Session (24 Parks): der RAM-Cache lief auf das Slot-Limit (16 Eintraege, 3.76 GB), danach
wurden die aeltesten Eintraege ins Tier verdraengt (3 Dateien, 84-114 ms Schreiben); keine Ablehnung, RAM-Floor nie erreicht. Nebeneffekt im Benchmark: die T=1-Laeufe fanden die geparkten Zustaende der
greedy-Laeufe (gleicher Prompt): long4k/long32k TTFT 0.06-0.14 s statt 0.94/3.2 s.

## Bilder: Vision CPU oder GPU

| Variante | 1024x768 + 200 Tok Text | 512x384 + 6K Text | Decode greedy chat/code/de/long4k |
|---|---|---|---|
| **CPU-Vision (final)** | **23.6 s** | 6.2 s | 184.5 / 212.2 / 158.2 / 193.2 |
| GPU-Vision, Spec automatisch (geht bei 38 % Experten im VRAM **aus**) | 6.9 s (erster Request) | 2.0 s | 107.3 / 107.2 / 116.0 / 107.7 |
| GPU-Vision + `--spec 1` (`strata-nemochonk-ultra-gpuvision.json`) | **1.67 s** | 2.0 s | 158.7 / 177.5 / 141.9 / 165.0 (-11 bis -16 %) |

GPU-Vision kostet 3.97 GiB Experten-Pool (21.10 -> 17.13 GiB) und gibt 1.75 GiB RAM frei.
**Nachtrag 2026-12-21 13:17:** Weil der Nutzer Vision regelmaessig nutzt, startet `Start-NemoChonk-Ultra.bat` jetzt standardmaessig die
**GPU-Variante** (`strata-nemochonk-ultra-gpuvision.json`, `--spec 1`). Mit `Start-NemoChonk-Ultra.bat cpu` startet die CPU-Variante.
Live-Check: 1024x768 TTFT 1.83 s (kalt), Folgeturn 0.03 s (1082/1084 Tokens aus dem Cache), Text greedy ~150 tok/s, Bildinhalt korrekt.
Pool 17.13 GiB (38 %), GPU nach dem Bild 29.95 von 32.6 GB (nvidia-smi). SSD-Tier-Dateien der CPU-Variante passen nicht
(andere Engine-Identitaet) und werden nach 168 h bzw. bei Platzmangel geloescht.

Urspruengliche Entscheidung: final bleibt **CPU** (Text-Decode ist der Hauptvergleich gegen Qwen3.8). Wer viele Bilder schickt,
nimmt die GPU-Variante (Bild 14x schneller, Text ~13 % langsamer).

## Was geht / was nicht

Geht:
- Parking, Borrow (Geschwister, Regenerate, editierte Nachricht), SSD-Tier mit Warm-Start, STRATA_DELTA inkl. Bildern, MTP nach Bild- und Sampling-Turns, exaktes Spec-Sampling bei T>0 (+60-95 % gegen stock).
- Unit-Tests: `ncx_convtier_test` 91/91, `ncx_sample_test` 156/156, Python 20/20. Patches gegen frisches v0.2.36.1 geprueft (identischer Tree).

Geht nicht / Risiko:
- **Stop-All verliert den RAM-Cache**: Stop-All killt die Engine ohne QUIT; `NCX_CONV_TIER_SAVE_ON_EXIT` wird nie erreicht und ist live ungetestet (aus). Auf Disk landet nur, was aus dem RAM verdraengt wurde.
- **CPU-Vision ist langsam** fuer grosse Bilder (23.6 s bei 1024x768).
- **Freier RAM**: 7.8 GiB nach READY, mit vollem Park-Budget ~4.3 GB. Waechst ein anderer Dienst, werden Parks abgelehnt (nie geswappt); geparkter Speicher wird aber nicht aktiv zurueckgegeben.
- `/metrics` zeigt `disk_on:false` (serve liest die Tier-Zeilen der Engine nicht); Tier-Zahlen nur im Engine-Log.
- Jeder Rebuild macht vorhandene Tier-Dateien unbrauchbar (Exe in der Identitaet).
- `--spec-sampled 1` aendert bei gleichem Seed den Text (Verteilung exakt); kein Antwortqualitaets-A/B gelaufen.
- `/v1/messages` (Anthropic) ignoriert `strata_delta` statt 409.
- Kalter Prompt mit neuem Header ist durch Boundary-Checkpoints 50-190 ms langsamer (einmalig pro neuem Prompt).

## Antwortqualitaet: loopbench (HumanEval+ 41 Code, MATH-500 L5 37 Mathe)

`loopbench/loop_eval.py run --cell nc-ultra-... --effort off|high` gegen die finale Config, mit `LOOPBENCH_MODEL=nemochonk-ultra`,
`LOOPBENCH_OFF_EFFORT=none` und `LOOPBENCH_TEMP=0` bzw. `1.0`. Die Qwen3.8-Zeilen stammen aus loopbench/results.jsonl
(Zelle `q38-off`, ohne Loop) und laufen auf denselben 78 Aufgaben.

| Lauf | Code | Mathe | abgeschnitten | Tokens (Median) | Decode tok/s (Median) | Laufzeit |
|---|---|---|---|---|---|---|
| NemoChonk greedy, reasoning none | 35/41 | 35/37 | 3 | 251 | 327 | 3,4 min |
| NemoChonk T=1 (spec-sampled), reasoning none | 34/41 | 33/37 | 4 | 251 | 281 | 4,3 min |
| **NemoChonk greedy, reasoning high** | **40/41** | **37/37** | 0 | 648 | 230 | 10,9 min |
| Qwen3.8 IQ4_XS, Denken aus | 38/41 | 33/37 | 4 | 586 | 197 | 7,1 min |
| Qwen3.8 IQ4_XS, low | 36/41 | 37/37 | 0 | 716 | 176 | 9,1 min |
| Qwen3.8 IQ4_XS, medium | 38/41 | 37/37 | 0 | 857 | 174 | 9,8 min |
| Qwen3.8 IQ4_XS, xhigh | 39/41 | 36/37 | 0 | 722 | 146 | 25,8 min |

- T=1 mit `--spec-sampled 1` liegt im Rauschen von greedy (-1 Code, -2 Mathe bei 78 Aufgaben). Ein Hinweis, dass die exakte
  Spekulativ-Abtastung die Qualitaet verschlechtert, ist das nicht. Ein A/B gegen `--spec-sampled 0` wurde nicht gemessen.
- Mit Reasoning high ist NemoChonk die beste Zelle aller bisherigen loopbench-Laeufe (77/78; Qwen4 und Qwen3.8 erreichen hoechstens 76/78).
  Es braucht dabei weniger Tokens als Qwen3.8 und laeuft schneller.
- Mit nur 78 Aufgaben ist +-2 Rauschen.

## Start

```bat
X:\dev\StrataQ38FN\Stop-All.bat
X:\dev\StrataQ38FN\_run-strata-236.cmd X:\dev\StrataQ38FN\Strata\strata-nemochonk-ultra.json
```

Oder `Start-NemoChonk-Ultra.bat` (Desktop/Dashboard, ruft dieselbe Config auf). Bereit nach ~30 s (Zeile `ready:`). Endpunkte: `POST http://127.0.0.1:8080/v1/chat/completions`, `GET /metrics`,
`GET /health`, Bearer-Key aus `api_key.txt`. Engine-Log: `Strata\strata-nemochonk-ultra.log`.
`.env` (vom Runner gelesen): `STRATA_NEMOCHONK_FORCE_GREEDY=0`, `STRATA_DELTA=1`, `STRATA_DELTA_MIB=256`.
GPU-Vision-Variante: gleicher Aufruf mit `Strata\strata-nemochonk-ultra-gpuvision.json`.

## Rohdaten (`raw/`)

- `bench_rows.jsonl`: alle Benchmark-Zeilen der Tabellen (Qwen3.8 + NemoChonk), `compare.txt` die Auswertung.
- `conv_rows.jsonl` + `conv_*.txt`: alle `final-*`-Laeufe von `nemochonk_conv_test.py` (inkl. GPU-Vision-Varianten).
- `engine_startup_ultra.log`, `engine_startup_gpuvision.log`: Speicherplan/READY-Zeilen; `metrics_after_greedy.json`.
- Configs: `strata-nemochonk-ultra.json/.env`, Tier-Test `strata-nemochonk-final-tier.json`, GPU-Vision-Test `strata-nemochonk-final-gpuvis-spec.json`.

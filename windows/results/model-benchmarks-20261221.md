# Benchmark-Vergleich: Mistral 5 Nano vs. Qwen4-35B-A3B vs. Qwen3.8-Flash-Next (Stand 2026-12-21)

Modelle (volle offizielle Releases):
- **Mistral 5 Nano** = `mistralai/NemoChonk-Nano-95B-A7B-Preview` (95.2B total / 6.7B aktiv, Effort low/high/max, Default high), Release 2026-12-17
- **Qwen4-35B-A3B** = `Qwen/Qwen4-35B-A3B` (35B/3B ohne 20B N-gram-Embedding + 2B MTP-Head; Effort xhigh/high/low/off, Default high)
- **Qwen3.8-Flash-Next** = `Qwen/Qwen3.8-Flash-Next` (125B total / 6B aktiv + 51B N-gram-Embedding + 4B MTP ≈ 176–180B; Effort xhigh/medium/low, Default xhigh), Release 2026-08 (Karte nennt nur "August 2026" im Zitat; genauer Tag nicht verifiziert)

Lokale Quants: NemoChonk **Ultra** `.strata` (native MXFP4-Experts + 8-bit-Trunk), Qwen4 **UD-Q4_K_XL**, Qwen3.8 **UD-IQ4_XS**.

---

## 1. Kurzfazit

1. **Echte 1:1-Vergleiche für alle drei Modelle gibt es nur in der Artificial-Analysis-Suite (AA).** Das sind der Intelligence Index v5.0.2 und seine 10 Teil-Benchmarks (Mistral-Karte, Zahlen von AA) sowie die AA-Live-Seiten (v5.1). Klassische Benchmarks hat Mistral für Nano **nicht** veröffentlicht: MMLU-Pro, AIME, LiveCodeBench, SWE-bench Verified, GPQA, IFEval, BFCL, tau2 und Aider fehlen alle.
2. **Mistral 5 Nano (max) liegt in 9 von 10 AA-Teilbenchmarks vorn.** Index v5.0.2: **35.7** vs. 28.2 (Qwen3.8) vs. 24.7 (Qwen4 xhigh). Qwen3.8 gewinnt nur AA-Omniscience Accuracy (23.5 vs. 19.7) und knapp MMMU-Pro (79 vs. 78). Bei der Halluzinationsrate fällt Qwen3.8 deutlich zurück (Non-Halluzination 53.2 vs. 82.4).
3. **Die Effort-Stufen sind nicht identisch:** Nano wurde mit max getestet, Qwen4 mit xhigh, für Qwen3.8 nennt AA keine Stufe. In der menschlichen Präferenzwertung (Arena Agent Index) liegen alle drei innerhalb der Konfidenzintervalle: 1064±29 / 1090±19 / 1049±9. Dort gibt es also keinen klaren Sieger.
4. **Qwen4 gegen Qwen3.8 (nur die Qwen-Karte vergleicht beide):** Qwen3.8 ist besser bei GPQA (91.7 vs. 86.9), APEX und Work360. Qwen4 ist besser bei DeepSWE (61.8 vs. 58.7), NL2Repo und HealthBench. Bei AA liegt Qwen3.8 bei Index, CritPt, HLE-D und FrontierCode klar vor Qwen4.
5. **Quant-Faktoren (Top-1-Agreement):** Nano Ultra ≈ **98.3 %**, Qwen4 UD-Q4_K_XL **93.2 %**, Qwen3.8 UD-IQ4_XS **89.6 %**. Rechnet man mit der Benchmark-Retention, sind es bei Qwen4 99.7 % und bei Qwen3.8 ≈ 99.9 % (extrapoliert). Mit der Top-1-Methode wächst Nanos Vorsprung lokal noch. Lokal ist Nano Ultra mit ~189 tok/s (greedy, MTP) schneller als Qwen3.8 IQ4_XS (~128 tok/s). Qwen4 ist mit 336 tok/s am schnellsten.

---

## 2. Haupttabelle (mindestens 2 der 3 Modelle, gleicher Benchmark, gleiche Version und Quelle)

Setting-Legende: **Nano = Reasoning-Effort max**, **Qwen4 = xhigh**, Qwen3.8 = ohne Effort-Angabe (AA). Die Card-Defaults wären xhigh. Bei den Zeilen aus der Qwen4-Karte ist kein Effort angegeben (Card-Default high). Die AA-Werte darin stimmen aber mit AA xhigh überein.
Kennzeichnung: **[AA]** = Third-Party Artificial Analysis. **[AA via Mistral]** = AA-Zahlen, abgedruckt in der Tabelle der Mistral-Karte (Vendor-Vergleich). **[Vendor Qwen]** = von Qwen selbst berichtet. **[Arena]** = Third-Party Arena.ai.

| Benchmark | Setting | Mistral 5 Nano (full) | Qwen4-35B-A3B (full) | Qwen3.8 Flash-Next (full) | Quelle(n) |
|---|---|---|---|---|---|
| AA Intelligence Index v5.0.2 (Gesamt) | Nano max / Qwen4 xhigh / Qwen3.8 o. A. | **35.7** | 24.7 | 28.2 | [AA via Mistral] [M1]; Mistral-Blog zeigt für Nano 35.6 [M2] |
| AA Intelligence Index v5.1 (Gesamt) | Nano max / Qwen4 xhigh | **33** | 24 | n. v. (auf v5.1 nicht veröffentlicht) | [AA] [A1][A2][A3]; Launch-Artikel (ältere Index-Version): Nano 36 [A4] |
| AA-Briefcase v1.1 (Score lt. Mistral-Tabelle) | wie oben | **54.6** | 49.4 | 53.2 | [AA via Mistral] [M1] |
| AA-Briefcase v1.1 (Elo) | wie oben | **1591** | 1488 | 1563 | [AA] [A1][A2][A3]; Qwen-Karte: Qwen4 1486 / Qwen3.8 1567 [Q1] |
| AutomationBench-AA (Version lt. Index v5.0.2) | wie oben | **70.2** | 57.9 | 55.9 | [AA via Mistral] [M1]; identisch auf der Qwen-Karte [Q1] |
| AutomationBench-AA v1.5 | wie oben | **75.2 %** | 49.1 % | 54.8 % | [AA] [A1][A2][A3] |
| GDP.pdf (Index v5.0.2) | wie oben | **23.6** | 15.6 | 15.6 | [AA via Mistral] [M1] |
| GDP.pdf v1.1 | Nano max / Qwen4 xhigh | **45.6 %** | 31.4 % | n. v. | [AA] [A1][A2]. Hinweis: anderer Wert als in der Mistral-Tabelle (vermutlich andere Normierung oder Version) |
| FrontierCode-AA 2.0 | wie oben | **28.2** | 16.1 | 27.1 | [AA] [A1–A3] = [AA via Mistral] [M1] = [Vendor Qwen] [Q1] |
| Terminal-Bench 4.1 (AA-Run, mini-swe-agent, pass@1, Ø 3 Runs) | wie oben | **32.8** | 21.2 | 24.2 | [AA] [A1–A3] = [M1] = [Q1] |
| Terminal-Bench-Science 0.1 | wie oben | **18.1** | 5.2 | 7.1 | [AA] [A1–A3], [M1] |
| CritPt v2 (Hard Subset) | wie oben | **40.0** | 13.5 | 24.5 | [AA] [A1–A3], [M1] |
| AA-Omniscience v1.1 Accuracy | wie oben | 19.7 (19.67) | 18.9 (18.93) | **23.5** (23.53) | [AA] [A1–A3], [M1] |
| AA-Omniscience v1.1 Non-Halluzinationsrate | wie oben | **82.4** (82.37) | 79.6 (79.56) | 53.2 (53.23) | [AA] [A1–A3], [M1] |
| HLE-Diamond (AA-Subset, nicht Standard-HLE) | wie oben | **24.6** | 11.1 | 16.3 | [AA] [A1–A3], [M1] |
| MMMU-Pro (Vision) | wie oben | 78 % | 76 % | **79 %** | [AA] [A1–A3] |
| FrontierPhysics | Nano max / Qwen4 xhigh | **2.9 %** | 2.0 % | n. v. | [AA] [A1][A2] |
| MLCR-AA | Qwen4 xhigh / Qwen3.8 o. A. | n. v. | 5.6 % | **20.6 %** | [AA] [A2][A3] |
| Arena Agent Arena Index (Elo, gesamt) | Human Preference, Stand 2026-12-18; Nano max | 1,064 ± 29 (#53) | **1,090 ± 19** (#48) | 1,049 ± 9 (#57) | [Arena] [R1][R2][R3]; Unterschiede liegen im Konfidenzintervall |
| Arena Agent Arena Coding Index (Elo) | wie oben | **1,106 ± 49** (#44) | 1,100 ± 28 (#49) | 1,079 ± 13 (#54) | [Arena] [R4][R5][R6]; Unterschiede liegen im Konfidenzintervall |
| Arena Code Arena WebDev (Elo) | Human Preference | n. v. | 1,564 ± 19 (#64) | **1,627 ± 6** (#40) | [Arena] [R7][R8] |
| DeepSWE v1.1 | Qwen4-Karte, Effort o. A. | n. v. | **61.8** | 58.7 | [Vendor Qwen] [Q1]; Qwen3.8-Karte ebenfalls 58.7 (bestes von 2 Harnesses: Claude Code / mini-SWE-agent, temp 1.0, 256K) [Q2]; Harness für Qwen4 nicht angegeben |
| NL2Repo | Qwen-Karten | n. v. | **51.7** | 48.1 | [Vendor Qwen] [Q1][Q2] |
| Work360 (Qwen-intern) | Qwen4-Karte | n. v. | 42.9 | **43.7** | [Vendor Qwen] [Q1] |
| APEX Agents v1.1 (Mercor) | Qwen4-Karte | n. v. | 59.0 | **61.0** | [Vendor Qwen, Mercor-Wert] [Q1] |
| HealthBench Professional | Qwen4-Karte | n. v. | **47.4** | 34.8 | [Vendor Qwen] [Q1] |
| GPQA Diamond | Qwen4-Karte (Chart), Effort o. A. (Card-Defaults: Qwen4 high, Qwen3.8 xhigh) | n. v. | 86.9 | **91.7** | [Vendor Qwen] [Q1][Q2]; AA: Qwen3.8 92.3 %; Unsloth-BF16-Run: Qwen3.8 92.6 % |
| Chartography (Vision, min_pixels 4096×32×32) | Qwen4-Karte | n. v. | **27.8** | 24.6 | [Vendor Qwen] [Q1] |
| VideoIndex (Video) | Qwen4-Karte | n. v. | **52.9** | 51.4 | [Vendor Qwen] [Q1] |

Hinweise:
- Die Qwen-Spalten in der Mistral-Tabelle sind AA-Zahlen. Sie stimmen bei FrontierCode, TB 4.1, TB-Science, CritPt, Omniscience und HLE-D mit den AA-Live-Seiten überein. Abweichungen gibt es bei AutomationBench (Index-Version vs. v1.5) und GDP.pdf (23.6/15.6 vs. 45.6/31.4).
- **Nicht 1:1 verfügbar** für Nano: MMLU-Pro, GPQA Diamond, AIME 2025/2026, LiveCodeBench, SWE-bench Verified/Pro, Standard-HLE, Arena-Hard, IFEval, BFCL, tau2, Aider Polyglot, MMMU. Für Qwen4 fehlen ebenfalls MMLU-Pro, AIME, LCB, SWE-bench Verified, HLE, IFEval, BFCL, tau2 und Aider. Qwen3.6-35B-A3B-Tabellen gehören zu einem anderen Modell und wurden nicht verwendet.
- Keine Quelle für "AA Coding Agent Index v2.1" und "AA Cyber Index v1" für die Qwen-Modelle (dort "–"). Deshalb stehen sie im Anhang.

---

## 3. Quant-Faktor

| Modell | Unser Quant | Unsloth-Metrik | Faktor (Top-1-Methode) | Alternativ: Benchmark-Retention | Quelle |
|---|---|---|---|---|---|
| Mistral 5 Nano | NemoChonk **Ultra** `.strata` (MXFP4-Experts nativ + 8-bit-Trunk) | UD-Q4_K_XL (53.38 GB): **Ø Top-1 98.28 %**, Ø KLD 0.0016 gegen UD-Q8_K_XL (= MXFP4-Experts + BF16-Rest, "lossless"; Referenz explizit genannt). Top-1 nach Bereich: Code 99.0, Math 99.2, Multilingual 98.0, 32K 98.0, 128K 99.0 | **0.983** | keine veröffentlicht (Unsloth publiziert für NemoChonk weder Benchmark-Accuracy pro Quant noch PPL), daher ebenfalls 0.983 | [U1] |
| Qwen4-35B-A3B | UD-Q4_K_XL (36.2 GB) | **Top-1 93.20 %**, mean KLD 0.0375 (Referenz für Top-1/KLD auf der Seite nicht explizit genannt; nur die Accuracy-Spalte heißt "vs BF16"), PPL +3.49 % vs. BF16 (MLX-Vergleichstabelle). Accuracy (GSM8K+MATH-500+CRUXEval-O+MMLU-Pro, 300 Fragen × 4, Thinking an): BF16 95.3 %, UD-Q4_K_XL 95.0 % (−0.3); BFCL v3 AST 0.863 vs. 0.870 (Q8_K_XL) | **0.932** | **0.997** (95.0/95.3, abgeleitet; Unterschied im Rauschen, Q8_K_XL liegt mit 94.8 % sogar darunter) | [U2][U3] |
| Qwen3.8-Flash-Next | UD-IQ4_XS (93.7 GB) | **Top-1 89.554 %**, mean KLD 0.083630, 99.9 %-KLD 2.3677; Referenzmodell auf der Seite **nicht genannt** (vermutlich BF16, aber unbestätigt) (zum Vergleich: Q8_0 nur 94.122 % Top-1, UD-Q4_K_XL 92.255 %) | **0.896** | **≈0.999, extrapoliert, nicht veröffentlicht**: Unsloths Accuracy-Plot reicht nur bis UD-IQ3_XXS (kleiner als IQ4_XS), der hält 99.9 % Ø-Recovery | [U4] |

**Warum Ultra = UD-Q4_K_XL-Klasse:** Laut Unsloth "behält UD-Q4_K_XL die originalen MXFP4-Experts verlustfrei und speichert den Rest in Q8_0". Unser Ultra-Pack macht strukturell dasselbe. Die Experts bleiben bit-identisch im nativen MXFP4, und der Trunk (Attention, Shared, Embeddings) liegt 8-bit vor. Bei Unsloth ist das Q8_0, bei uns S8_K, beides 8-bit-Blockquantisierung. Da der Großteil der Parameter (Experts) identisch ist und nur der 8-bit-Trunk-Codec sich unterscheidet, ist ein Faktor nahe 98.3 % plausibel. **Selbst gemessen haben wir das nicht** (keine eigene KLD/Top-1-Messung des Ultra-Packs).

**Achtung, Referenzen sind verschieden:** Nano wird gegen UD-Q8_K_XL gemessen (MXFP4-Experts bleiben dort, also gegen ein bereits "natives" Modell). Bei Qwen4 und Qwen3.8 nennt Unsloth die Top-1/KLD-Referenz nicht explizit (vermutlich BF16). Bei Qwen3.8 erreicht selbst Q8_0 nur 94.1 % Top-1. Top-1-Werte sind daher zwischen den Modellen nicht streng vergleichbar. Normiert man Qwen3.8 auf Q8_0, ergäbe das 89.554/94.122 = 95.1 %.

---

## 4. "Bei uns": Haupttabelle × Quant-Faktor

Methode wie gewünscht: Score × Faktor, gerundet auf 1 Nachkommastelle. Faktoren: Nano ×0.983, Qwen4 ×0.932, Qwen3.8 ×0.896 (Top-1; gerechnet wurde mit dem exakten Wert 0.89554, daher weichen einzelne Qwen3.8-Werte um 0.1 von ×0.896 ab). **In Klammern** steht die Variante mit Benchmark-Retention: Qwen4 ×0.997, Qwen3.8 ×0.999 (extrapoliert). Elo-Werte (Briefcase-Elo, Arena) werden nicht skaliert, weil das bei Elo sinnlos ist.

> **Caveat:** Das ist eine Heuristik. Top-1-Token-Agreement ist **keine** Benchmark-Accuracy. Ein abweichender Token in einer Reasoning-Kette führt oft zur gleichen richtigen Antwort. Wo Unsloth echte Benchmark-Accuracy pro Quant gemessen hat (Qwen4, Qwen3.8 bis IQ3_XXS), liegt der Verlust bei Q4-Klasse im Rauschen (≤0.3 Punkte). Die Top-1-Spalte ist also ein **pessimistischer Worst-Case**, die Klammerwerte sind realistischer. Für Nano gibt es keine Benchmark-Retention; realistisch dürfte er ebenfalls ≈ Vollwert liegen.

| Benchmark | Nano Ultra (×0.983) | Qwen4 UD-Q4_K_XL (×0.932 / ×0.997) | Qwen3.8 UD-IQ4_XS (×0.896 / ×0.999) |
|---|---|---|---|
| AA Intelligence Index v5.0.2 (Gesamt) | **35.1** | 23.0 (24.6) | 25.3 (28.2) |
| AA Intelligence Index v5.1 (Gesamt) | **32.4** | 22.4 (23.9) | – |
| AA-Briefcase v1.1 (Score lt. Mistral-Tabelle) | **53.7** | 46.0 (49.3) | 47.6 (53.1) |
| AutomationBench-AA (Index v5.0.2) | **69.0** | 54.0 (57.7) | 50.1 (55.8) |
| AutomationBench-AA v1.5 | **73.9** | 45.8 (49.0) | 49.1 (54.7) |
| GDP.pdf (Index v5.0.2) | **23.2** | 14.5 (15.6) | 14.0 (15.6) |
| GDP.pdf v1.1 | **44.8** | 29.3 (31.3) | – |
| FrontierCode-AA 2.0 | **27.7** | 15.0 (16.1) | 24.3 (27.1) |
| Terminal-Bench 4.1 | **32.2** | 19.8 (21.1) | 21.7 (24.2) |
| Terminal-Bench-Science 0.1 | **17.8** | 4.8 (5.2) | 6.4 (7.1) |
| CritPt v2 Hard | **39.3** | 12.6 (13.5) | 21.9 (24.5) |
| AA-Omniscience v1.1 Accuracy | 19.4 | 17.6 (18.8) | **21.0 (23.5)** |
| AA-Omniscience v1.1 Non-Halluzination | **81.0** | 74.2 (79.4) | 47.6 (53.1) |
| HLE-Diamond | **24.2** | 10.3 (11.1) | 14.6 (16.3) |
| MMMU-Pro (Vision, nur mit Vision-Encoder) | **76.7** | 70.8 (75.8) | 70.7 (78.9) |
| FrontierPhysics | **2.9** | 1.9 (2.0) | – |
| MLCR-AA | – | 5.2 (5.6) | **18.4 (20.6)** |
| DeepSWE v1.1 | – | **57.6 (61.6)** | 52.6 (58.6) |
| NL2Repo | – | **48.2 (51.5)** | 43.1 (48.1) |
| Work360 (Qwen-intern) | – | 40.0 (42.8) | 39.1 (43.7) |
| APEX Agents v1.1 | – | 55.0 (58.8) | 54.6 (60.9) |
| HealthBench Professional | – | **44.2 (47.3)** | 31.2 (34.8) |
| GPQA Diamond | – | 81.0 (86.6) | **82.1 (91.6)** |
| Chartography (Vision) | – | **25.9 (27.7)** | 22.0 (24.6) |
| VideoIndex (Video) | – | **49.3 (52.7)** | 46.0 (51.3) |

Was die Top-1-Methode an der Reihenfolge ändert:
- **Nano gegen Qwen3.8:** MMMU-Pro kippt zu Nano (76.7 vs. 70.7, voll 78 vs. 79).
- **Qwen4 gegen Qwen3.8:** APEX kippt zu Qwen4 (55.0 vs. 54.6), ebenso Work360 (40.0 vs. 39.1) und knapp MMMU-Pro (70.8 vs. 70.7). Der GDP.pdf-Gleichstand löst sich zugunsten von Qwen4 auf (14.5 vs. 14.0).

Alle anderen Reihenfolgen bleiben gleich. Bei der Retention-Variante entsprechen die Reihenfolgen praktisch denen der Vollmodelle.

---

## 5. Geschwindigkeit (lokal, RTX 5090, `bench_results.jsonl`)

Gemittelter Decode über die 4 gemeinsamen Prompts (chat/code/de/long4k). Laufzeitumgebungen unterscheiden sich: Qwen3.8 mit 384 Out-Tokens vom 2026-10-06, Nano mit 512 Out-Tokens vom 2026-12-21, andere Builds. Die Zahlen sind daher richtungsweisend, kein strenger A/B-Vergleich.

| Modell / Label | Decode tok/s (Ø 4 Prompts) | Pro Prompt (chat/code/de/long4k) | TTFT Ø | long32k |
|---|---|---|---|---|
| NemoChonk Ultra `NC-ultra-greedy` (temp 0, MTP aktiv) | **189.3** | 188.8 / 211.1 / 153.7 / 203.7 | 0.30 s | ~255 tok/s decode, TTFT ~3.2 s (23.2k Prompt) |
| NemoChonk Ultra `NC-ultra-t1` (temp 1.0) | 106.0 | 107.4 / 103.3 / 109.8 / 103.4 | 0.30 s | ~96 tok/s (2 von 3 Runs nur 25 Out-Tokens) |
| Qwen3.8 UD-IQ4_XS `baseline-iq4xs` | 129.7 | 127.2 / 154.5 / 121.1 / 115.9 | ~1.2 s | – |
| Qwen3.8 UD-IQ4_XS `B7-baseline-again` | 128.3 | 119.9 / 150.5 / 120.2 / 122.6 | ~1.2 s | – |
| Qwen3.8 UD-IQ4_XS `PROD-iq4xs-rerun` | 128.2 | 102.1 / 155.0 / 121.2 / 134.6 | ~1.2 s | – |
| Qwen3.8 UD-IQ4_XS `C3-ctx128k` | 92.7 | 96.9 / 67.5 / 82.0 / 124.5 | 1.27 s | ~175 tok/s decode, TTFT ~9.7 s (28.1k Prompt) |
| Qwen4-35B-A3B UD-Q4_K_XL (1 User) | **336** mit MTP / 262 ohne | – | – | – (frühere Messung, nicht in dieser Datei) |

Kurz gesagt: Mit greedy und MTP ist Nano Ultra ~1.5× schneller als Qwen3.8 IQ4_XS. Mit temp 1.0 bricht die MTP-Akzeptanz ein, und Nano ist dann langsamer als Qwen3.8 (~106 vs. ~128). Qwen4 bleibt mit Abstand am schnellsten.

---

## 6. Anhang: Weitere Benchmarks (nur ein Modell hat einen Wert)

| Modell | Benchmark | Setting | Score | Quelle |
|---|---|---|---|---|
| Nano | AA Coding Agent Index v2.1 (Gesamt) | max, Mistral-Vibe-Harness | 31.1 (AA-Artikel: 31) | [M1][A4] |
| Nano | Terminal-Bench 4.1 (im Coding Agent Index) / SWE-Atlas-QnA-AA / FrontierCode 2.0 | max, Vibe | 25.8 / 48.4 / 19.2 | [M1] |
| Nano | AA Cyber Index v1 (preliminary) | o. A. | 64.4 (Blog/AA: 64) | [M1][A4] |
| Nano | CWE-Bench-AA / DeepsecBench-AA (F2) / CyberGym-E2E-AA | Cyber Index v1 | 68.3 / 41.6 / 83.2 | [M1] |
| Nano | Hard agentic tasks (Mistral-intern, 301 Tasks) / Frontend (intern) / Spreadsheet (intern) | o. A. | 66.7 / 68.8 / 68.5 | [M2] |
| Nano | NVIDIA CVDP, Limited Context (OSS) / Agentic CAD-QA (intern, pass@1) | o. A. | 65.7 / 66.0 | [M2] |
| Nano | Refusal-Raten CyberSecEval 4 / StrongREJECT cyber / JailbreakBench cyber | Safety | 81.8 / 97.7 / 100.0 | [M2] |
| Qwen4 | AA Intelligence Index (non-reasoning) | Reasoning aus | 14 | [A2] |
| Qwen4 | SynthDCB Overall (Mean Pass@1) | HF-Eval-Metadaten, 3 Versuche | 82.42 | [Q3] (unverifiziert) |
| Qwen4 | Long-Horizon Terminal Bench 2.0 | terminus-2, 3 h, 1 Trial, gelöst = Reward ≥ 0.95 | 13 von 77 gelöst (Ø Reward ×100 = 51.2) | [Q3] (Community, HF-Lauf) |
| Qwen4 | Physical Engineering's Last Exam | Codex-Harness, Effort high / Harbor terminus-2 | 24.8 / 27.7 | [Q1] (Community) |
| Qwen4 (UD-Q8_K_XL / UD-Q4_K_XL) | BFCL v3 AST | 200 × 2, Thinking an | 0.870 / 0.863 | [U3] |
| Qwen4 (UD-Q4_K_XL) | RULER-artig 32K/64K/128K; Vision ChartQA+DocVQA+TextVQA | Thinking aus | 1.000/1.000/1.000; 0.880 | [U3] |
| Qwen3.8 | SWE-bench Pro (Qwen-korrigierte Fassung) | Claude-Code-Harness, temp 1.0 | 62.5 | [Q2] |
| Qwen3.8 | SWE-bench Multilingual | mini-SWE-agent | 81.0 | [Q2] |
| Qwen3.8 | HLE (Standard, ohne Angabe zu Tools, GPT-4o als Judge) | Thinking (Default) | 35.9 (AA: 38.0 %) | [Q2][A3] |
| Qwen3.8 | LiveCodeBench v6 (Zeitraum o. A.) | Thinking | 91.9 (Unsloth BF16: 90.4) | [Q2][U4] |
| Qwen3.8 | IFBench (nicht IFEval) | Thinking | 81.3 | [Q2] |
| Qwen3.8 | Toolathlon Verified (Pass@1) / CoWorkBench (intern) / JobBench / Agents' Last Exam (Pass@1 / Score) | Thinking | 73.5 / 73.9 / 55.7 / 24.3 / 51.2 | [Q2] |
| Qwen3.8 | VL: ClawEval-MM (pass@3/avg) / AndroidWorld / OSWorld 2.0 (bin/partial) / Vision2Web / ERQA / LVBench / RealWorldQA | Thinking | 64.4/60.4 / 84.5 / 19.4/52.3 / 64.0 / 72.3 / 76.6 / 88.5 | [Q2] |
| Qwen3.8 | MathVision (ohne/mit CI) / CharXiv RQ (ohne/mit CI) | Thinking | 90.6/95.7 / 84.6/90.6 | [Q2] |
| Qwen3.8 | AA: SciCode / AA-LCR v1.1 / Terminal-Bench 2.1 / Terminal-Bench 4.0 / τ³-Banking / GDPval-AA v2.1 (Elo) | o. A. | 50.6 % / 79.7 % / 86.1 % / 25.3 % / 45.4 % / 1639 | [A3] |
| Qwen3.8 (BF16, Unsloth-Run) | AIME 2025 / HMMT Feb 2025 / HMMT Feb 2026 / MATH-500 L5 | xhigh, preserve_thinking, temp 1.0/top_p 0.95/top_k 20, 128K | 99.8 / 98.3 / 97.9 / 99.1 | [U4] |
| Qwen3.8 (BF16, Unsloth-Run) | MMLU-Pro / GPQA-Diamond / Terminal Bench 2.1 / DeepSWE v1.1 / Automation Bench v1.0.6 / Aider Polyglot pass@2 / Zero-shot-Ø | wie oben, agentisch 256K | 87.9 / 92.6 / 68.3 / 55.8 / 51.2 / 89.3 / 76.9 | [U4] |
| Qwen3.8 (UD-IQ1_S) | DeepSWE v1.1 / Terminal Bench 2.1 | Dynamic V3.1 | 54.0 / 68.3 | [U4] |
| Qwen3.8-Base | MMLU 5-shot / MMLU-Pro 5-shot CoT / GPQA 5-shot CoT / GSM8K / MATH / EvalPlus | Base-Modell, nicht mit Chat vergleichbar | 90.36 / 73.23 / 51.42 / 93.29 / 72.78 / 78.76 | [Q4] |
| Qwen3.8 (QSA) | RULER 128K / 128–256K / 256–512K / 512K–1M; MRCR 8-needle 128K/256K/512K/1M | Tech Report Tab. 3 | 99.89 / 99.62 / 98.95 / 93.00; 95.98 / 93.00 / 40.53 / 26.44 | [Q4] |

Nicht verwendet: Reddit-"Codex-Eval" eines Qwen3.8-IQ4_XS (GPQA 42.5 % vs. offiziell 91.7, offenbar defekter Harness) und Reddit-PPL (bf16 4.4708 vs. MLX mixed-4/8 4.5286, kein IQ4_XS-Wert). Außerdem nicht verwendet: KingBench (unterschiedliche Suite-Versionen), LiveBench/Aider-Leaderboard/Vals/Epoch (Modelle nicht gelistet) sowie DataCamp-GLM-Zahlen.

---

## 7. Quellen

- [M1] Mistral HF-Modellkarte: https://huggingface.co/mistralai/NemoChonk-Nano-95B-A7B-Preview
- [M2] Mistral-Blog "Mistral 5": https://mistral.ai/news/mistral-5/ (Chartwerte aus Chart-Text gelesen und per Reihenfolge den Labels zugeordnet)
- [Q1] Qwen4-35B-A3B HF-Modellkarte: https://huggingface.co/Qwen/Qwen4-35B-A3B (Chart: https://qianwen-res.oss-cn-beijing.aliyuncs.com/qwen4-35ba3b/score.png; Teilmenge auch in https://huggingface.co/blog/qwen4)
- [Q2] Qwen3.8-Flash-Next HF-Modellkarte: https://huggingface.co/Qwen/Qwen3.8-Flash-Next
- [Q3] HF-Eval-Metadaten Qwen4: https://huggingface.co/api/models/Qwen/Qwen4-35B-A3B?expand[]=evalResults
- [Q4] Qwen3.8-Flash-Next Tech Report: https://github.com/QwenLM/Qwen3.8-Flash-Next/blob/main/tech_report.pdf
- [A1] Artificial Analysis, Mistral 5 Nano: https://artificialanalysis.ai/models/mistral-5-0-nano
- [A2] Artificial Analysis, Qwen4-35B-A3B: https://artificialanalysis.ai/models/qwen4-35b-a3b
- [A3] Artificial Analysis, Qwen3.8-Flash-Next: https://artificialanalysis.ai/models/qwen3-8-flash-next
- [A4] AA-Artikel (2026-12-17): https://artificialanalysis.ai/articles/mistral-5-flash-and-nano
- [R1] https://arena.ai/leaderboard/agent/models/mistral-5-nano-max-mtu7
- [R2] https://arena.ai/leaderboard/agent/models/qwen4-35b-a3b-i3mi
- [R3] https://arena.ai/leaderboard/agent/models/qwen3.8-flash-next-hyqb
- [R4] https://arena.ai/leaderboard/agent/code/models/mistral-5-nano-max-mtu7
- [R5] https://arena.ai/leaderboard/agent/code/models/qwen4-35b-a3b-i3mi
- [R6] https://arena.ai/leaderboard/agent/code/models/qwen3.8-flash-next-hyqb
- [R7] https://arena.ai/leaderboard/code/webdev/models/qwen4-35b-a3b-i3mi
- [R8] https://arena.ai/leaderboard/code/webdev/models/qwen3.8-flash-next-1j4n
- [U1] Unsloth NemoChonk-Guide: https://unsloth.ai/docs/models/mistral-5-nemochonk
- [U2] Unsloth Qwen4-35B-A3B: https://unsloth.ai/docs/models/qwen4-35b-a3b (auch https://unsloth.ai/docs/models/qwen4)
- [U3] Unsloth Qwen4-35B-A3B (Markdown, BFCL/RULER/Vision): https://unsloth.ai/docs/models/qwen4-35b-a3b.md
- [U4] Unsloth Qwen3.8-Next: https://unsloth.ai/docs/models/qwen3.8-next (BF16-Werte aus Chart-Bild "fully final.png" abgelesen)
- Lokal: `X:/dev/StrataQ38FN/bench_results.jsonl` (Labels NC-ultra-greedy, NC-ultra-t1, baseline-iq4xs, B7-baseline-again, C3-ctx128k, PROD-iq4xs-rerun)

Hinweis: Die Arena-Werte sind ein Snapshot vom 2026-12-18. Wo etwas fehlt, steht "n. v." bzw. "–".

---

## 8. Verifikation (2026-12-21, zweiter Durchgang)

Alle Quellen wurden neu geöffnet und jede Zahl der Haupttabelle (§2) und der Quant-Faktor-Tabelle (§3) gegengeprüft, dazu Stichproben aus §6.

**Bestätigt (Wert, Variante, Setting, Version):**
- [M1] Mistral-Karte, AA Index v5.0.2: alle 11 Zeilen × 3 Spalten exakt. Header: "Mistral 5 Nano Preview (Max)", "Qwen4 35B A3B (xhigh)", "Qwen3.8-Flash-Next" (ohne Effort). Coding Agent Index 31.1 (25.8 / 48.4 / 19.2) und Cyber Index 64.4 (68.3 / 41.6 / 83.2) ebenfalls exakt.
- [A1] Nano (Max): v5.1 = 33, Briefcase 1591, AutomationBench v1.5 75.2 %, GDP.pdf v1.1 45.6 %, FrontierCode 2.0 28.2 %, TB 4.1 32.8 %, TB-Science 18.1 %, CritPt v2 Hard 40.0 %, Omniscience 19.67 / 82.37, HLE-D 24.6 %, MMMU-Pro 78 %, FrontierPhysics 2.9 %.
- [A2] Qwen4 (Xhigh): v5.1 = 24, Briefcase 1488, AutomationBench 49.1 %, GDP.pdf 31.4 %, FrontierCode 16.1 %, TB 4.1 21.2 %, TB-Science 5.2 %, CritPt 13.5 %, Omniscience 18.93 / 79.56, HLE-D 11.1 %, MMMU-Pro 76 %, FrontierPhysics 2.0 %, MLCR-AA 5.6 %. Non-reasoning: Index 14.
- [A3] Qwen3.8 (ohne Effort-Angabe): kein v5.1-Indexwert; alle übrigen Werte der Haupttabelle und des Anhangs (SciCode, AA-LCR, TB 2.1/4.0, τ³-Banking, GDPval-AA, HLE 38.0 %, GPQA 92.3 %) exakt.
- TB-4.1-Setting laut AA-Methodik (https://artificialanalysis.ai/methodology/intelligence-benchmarking): mini-swe-agent, pass@1, Ø 3 Repeats, 66 Tasks. Bestätigt, auch in den HF-Eval-Metadaten von Qwen4 [Q3].
- [Q1] Qwen4-Chart (score.png) direkt abgelesen: DeepSWE v1.1 61.8/58.7, TB 4.1 21.2/24.2, FrontierCode 16.1/27.1, NL2Repo 51.7/48.1, Work360 42.9/43.7, APEX v1.1 59.0/61.0, Briefcase-Elo 1486/1567, AutomationBench-AA 57.9/55.9, HealthBench Prof. 47.4/34.8, GPQA 86.9/91.7, Chartography 27.8/24.6, VideoIndex 52.9/51.4. Alles exakt. Im Chart ist kein Effort angegeben.
- [Q2] Qwen3.8-Karte: alle Anhangswerte exakt (SWE-bench Pro 62.5, Multilingual 81.0, HLE 35.9, LCB v6 91.9 ohne Zeitraum, IFBench 81.3, Toolathlon 73.5, CoWorkBench 73.9, JobBench 55.7, ALE 24.3/51.2, VL-Werte, MathVision, CharXiv). Größe 125B/6B + 51B N-gram + 4B MTP, Effort xhigh/medium/low, Default xhigh.
- [Q4] Tech Report (PDF lokal extrahiert): Tab. 11 Base (90.36 / 73.23 / 51.42 / 93.29 / 72.78 / 78.76) und Tab. 3 QSA (RULER 99.89 / 99.62 / 98.95 / 93.00; MRCR 95.98 / 93.00 / 40.53 / 26.44) exakt.
- [R1]–[R8] Arena: alle Elo-Werte, CIs und Ränge exakt (Stand "Dec 18, 2026"). Nano ist dort als "Mistral 5 Nano (max)" gelistet.
- [U1] NemoChonk: UD-Q4_K_XL 53.38 GB, Ø Top-1 98.28 %, Ø KLD 0.0016, Referenz UD-Q8_K_XL ("keeps the MXFP4 experts and stores the rest in BF16"), Kategorien 99.0/99.2/98.0/98.0/99.0. Keine Accuracy- oder PPL-Werte pro Quant.
- [U2]/[U3] Qwen4: 36.2 GB (MLX-Tabelle: 35.6 GB), Top-1 93.20 %, KLD 0.0375, PPL +3.49 %, Accuracy BF16 95.3 / Q8_K_XL 94.8 / Q4_K_XL 95.0 (300 × 4, Thinking an), BFCL 0.870/0.863, RULER 1.000 ×3, Vision 0.880.
- [U4] Qwen3.8: IQ4_XS 93.7 GB / 89.554 / 0.083630 / 2.3677. Q8_0 94.122, UD-Q4_K_XL 92.255. Chart "fully final.png" direkt abgelesen: BF16-Baselines AIME25 99.8, HMMT Feb25 98.3, HMMT Feb26 97.9, GPQA-D 92.6, LCB v6 90.4, MATH-500 L5 99.1, MMLU-Pro 87.9, TB 2.1 68.3, DeepSWE 55.8, AutomationBench v1.0.6 51.2, Aider pass@2 89.3, Zero-shot 76.9. Größter Quant im Recovery-Plot ist UD-IQ3_XXS (≈84 GB) mit 99.9 %. UD-IQ1_S: DeepSWE 54.0 / TB 2.1 68.3.
- §4: alle skalierten Werte nachgerechnet und korrekt (Qwen3.8 mit 0.89554, Nano ×0.983, Qwen4 ×0.932 bzw. ×0.997).

**Geändert:**
1. Qwen4-AA-Werte für high/low/non-reasoning aus der Haupttabelle entfernt (Briefcase 1489/1460/1347, AutomationBench non-reasoning 20.9, FrontierCode 15.9/16.9, TB 4.1 11.1/11.6, HLE-D 9.9/10.2). AA zeigt auf allen Qwen4-Seiten Benchmarkwerte nur für Xhigh, für High/Low steht "–". Die Werte stehen jetzt unten unter "Nicht verifiziert".
2. GPQA-Zeile: Das Setting "Vendor, Thinking (Default)" wurde auf "Effort o. A." korrigiert. Der Qwen-Chart nennt keinen Effort, und die Card-Defaults unterscheiden sich (high vs. xhigh).
3. Qwen3.8-Quantzeile und der Achtung-Absatz in §3: "vs. BF16" war nicht belegt. Unsloth nennt die Top-1/KLD-Referenz weder für Qwen3.8 noch für Qwen4 explizit. Nur für NemoChonk ist sie genannt (UD-Q8_K_XL).
4. §4-Methodik: Es wird offengelegt, dass für Qwen3.8 mit 0.89554 statt 0.896 gerechnet wurde. Das erklärt die ±0.1-Abweichungen; die Werte selbst sind unverändert.
5. Release-Datum Qwen3.8: "2026-08-26" ließ sich nicht belegen; jetzt steht dort "2026-08".
6. Präzisiert: DeepSWE (Harness Qwen3.8 vs. Qwen4 o. A.), LHTB (Version 2.0, 1 Trial, Reward ≥ 0.95), HLE Qwen3.8 (GPT-4o-Judge), Unsloth-MMLU-Pro ohne den nicht belegten Zusatz "(Chat)".

**Vergleichbarkeit der "1:1"-Zeilen:** Echt gleiche Version, gleicher Lauf und gleiche Quelle gibt es nur bei den AA-Zeilen ([M1] bzw. [A1]–[A3]) und den Arena-Zeilen. Auch dort sind die Effort-Stufen verschieden (Nano max, Qwen4 xhigh, Qwen3.8 o. A.). Die Qwen-Vendor-Zeilen (DeepSWE, NL2Repo, Work360, APEX, HealthBench, GPQA, Chartography, VideoIndex) kommen aus einem Chart, sind aber ohne Effort- und Harness-Angabe pro Modell. Sie sind deshalb nur eingeschränkt 1:1. MMMU-Pro hat bei AA keine Versionsangabe, ist aber für alle drei Modelle dieselbe AA-Messung.

**Nicht verifiziert (entfernt):**
- AA Qwen4-35B-A3B High/Low/Non-reasoning-Teilwerte: Briefcase-Elo 1489 / 1460 / 1347, AutomationBench non-reasoning 20.9 %, FrontierCode 15.9 / 16.9, Terminal-Bench 4.1 11.1 / 11.6, HLE-Diamond 9.9 / 10.2. Die Werte waren ursprünglich per Spaltenposition aus Vergleichstabellen zugeordnet; auf den AA-Modellseiten (auch `qwen4-35b-a3b-low`) ist nichts davon zu finden.
- Mistral-Blog-Chartwerte [M2] (35.6, 66.7, 68.8, …) bleiben als Vendor-Werte im Anhang. Die Zuordnung Wert → Label ist aus dem Chart-Text erschlossen und nicht aus einer Tabelle.

---

## 8. Nachtrag: Artificial Analysis live (artificialanalysis.ai, abgerufen 2026-12-21) × unsere Quant-Faktoren

Quellen: https://artificialanalysis.ai/models/mistral-5-0-nano · https://artificialanalysis.ai/models/qwen4-35b-a3b · https://artificialanalysis.ai/models/qwen3-8-flash-next
Nano = Effort Max (einzige Variante bei AA), Qwen4 = Xhigh, Qwen3.8 = ohne Effort-Angabe; Qwen3.8 hat auf v5.1 keinen Gesamtindex (N/A), die Einzelwerte sind gelistet.
Faktoren: Top-1 (pessimistisch) Nano 0.983 / Qwen4 0.932 / Qwen3.8 0.8955; in Klammern Benchmark-Retention Qwen4 0.997 / Qwen3.8 0.999.

| Benchmark | Nano Ultra (voll → bei uns) | Qwen4 UD-Q4_K_XL (voll → bei uns) | Qwen3.8 UD-IQ4_XS (voll → bei uns) |
|---|---|---|---|
| Intelligence Index v5.1 | 33 → **32.4** | 24 → 22.4 (23.9) | – (nicht bewertet) |
| AutomationBench-AA v1.5 | 75.2 → **73.9** | 49.1 → 45.8 (49.0) | 54.8 → 49.1 (54.7) |
| CritPt v2 Hard | 40.0 → **39.3** | 13.5 → 12.6 (13.5) | 24.5 → 21.9 (24.5) |
| FrontierCode-AA 2.0 | 28.2 → **27.7** | 16.1 → 15.0 (16.1) | 27.1 → 24.3 (27.1) |
| Terminal-Bench 4.1 | 32.8 → **32.2** | 21.2 → 19.8 (21.1) | 24.2 → 21.7 (24.2) |
| Terminal-Bench-Science 0.1 | 18.1 → **17.8** | 5.2 → 4.8 (5.2) | 7.1 → 6.4 (7.1) |
| HLE-Diamond | 24.6 → **24.2** | 11.1 → 10.3 (11.1) | 16.3 → 14.6 (16.3) |
| MMMU-Pro (Vision) | 78 → **76.7** | 76 → 70.8 (75.8) | 79 → 70.7 (**78.9**) |
| AA-Omniscience Accuracy | 19.67 → 19.3 | 18.93 → 17.6 (18.9) | 23.53 → **21.1 (23.5)** |
| AA-Omniscience Non-Halluzination | 82.37 → **81.0** | 79.56 → 74.2 (79.3) | 53.23 → 47.7 (53.2) |
| GDP.pdf v1.1 | 45.6 → **44.8** | 31.4 → 29.3 (31.3) | – |
| FrontierPhysics | 2.9 → **2.9** | 2.0 → 1.9 (2.0) | – |
| MLCR-AA | – | 5.6 → 5.2 (5.6) | 20.6 → **18.4 (20.6)** |
| AA-Briefcase v1.1 (Elo, nicht skaliert) | **1591** | 1488 | 1563 |

Weitere AA-Angaben: Output-Token pro Index-Aufgabe Nano 137k vs. Qwen4 (xhigh) 279k; Zeit pro Aufgabe 7.1 vs. 45.6 min (API-Werte).
Leaderboard-Platz (eigene Zählung über die Tabelle): Nano #24 (zwischen Claude Haiku 5.5 Max/Grok 4.7 Xhigh mit 34 und Tencent Hy4 mit 32), Qwen4 Xhigh #32, Qwen3.8 ungerankt.
Nur bei Qwen3.8 gelistet (kein Vergleich möglich): GPQA Diamond 92.3 %, HLE 38.0 %, SciCode 50.6 %, Terminal-Bench 2.1 86.1 %, AA-LCR v1.1 79.7 %, τ³-Banking 45.4 %, GDPval-AA v2.1 1639.

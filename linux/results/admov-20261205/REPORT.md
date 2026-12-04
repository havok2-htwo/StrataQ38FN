# Admission-Overhead-Zerlegung (2026-12-05)

Workflow wf_46e8a546-0a8 (3 Sweeps Code/Logs/nsys, Synthese, 2 adversariale Prüfungen, Finalisierung). Nur gelesen, keine GPU. Die Agenten konnten diese Datei nicht schreiben; Inhalt hier vom Koordinator übernommen.

## Finalisierte Fassung (Prüfungen eingearbeitet)

## Key conclusions

### 0. Production prefill regression (the largest item, not an admission lever)
- **Cause:** the L1a binary `strata-212q50-l1a-ba7a7d32` was built with STRATA_ORCA_Q4KS_MMQ=OFF. p1pace, the perf3 production binary, had it ON [M: `Strata-212q50-l1a/build/CMakeCache.txt` OFF, `Strata-212q50-p1pace/build/CMakeCache.txt` ON; binaries 131.5 vs 136.0 MB].
- **Engine log:** "MMQ reads resident experts in place: 15 of 48 layers" (live log line 12911869; raw log line 214543), against "48 of 48" for perf3 (raw log line 50) [M].
- **Effect [M-fit / M]:**
  - Cold prompt slope 455-520 vs 154-163 ms/kTok.
  - Cold intercept 425-530 vs 208-246 ms.
  - A 174-token cold read takes 512-546 ms vs 178 ms.
  - prompt_ms per request 1620 vs 1011 ms.
  - Decode is unchanged.
- **Why nobody saw it:** all three L1a window arms ran the same OFF binary, so that A/B could not catch it.

### 1. Station boundaries (corrected)
- prompt_ms runs from r0 (generate.cpp:19476) to "prompt done" (generate.cpp:22519) [M-code]. It is not BGEN to first token; generate.cpp:24298 is slot setup.
- **Outside prompt_ms:**
  - Pre-read drain and the time before r0 (generate.cpp:18785-18790): about 20 ms [M nsys test traces], and 18.8 ms p50 / 34 ms p90 inter-admission gap [M burst_gap].
  - First window: 27 ms p50.
  - Slot copy: 12 ms p50 for reads, 44 ms for switches.
- **Inside prompt_ms:**
  - Restore.
  - SSD disk_ms.
  - Give-back copies (generate.cpp:20127).
  - Checkpoint save, room close and refill.

### 2. Fixed overhead total (corrected)
- I removed two double counts:
  - X2 give-backs, 19.4 s/h: 1828 of 1828 perf3 legs with a give-back have prompt_ms ≥ gave_ms [M].
  - SSD disk_ms, 0.9 s/h: 82 of 82 SSD legs have prompt_ms ≥ disk + restore [M].
- The admission budget drops from 299.9 to **279.6 s/h, 1058 ms per request** [M sums].
- **Non-token share is 43-50 %:** 43 % from the direct fit (94.3 vs 126.3 s/h), 50 % from the budget with its assumptions. The S0a figure of 53 % is superseded.
- **Named parts [M-fit]:**
  - Cold intercept 208-246 ms.
  - 12-57 ms per checkpoint.
  - Warm batch reads pay +10-12 ms per 1k reused tokens; solo pays about 2. The cause is unexplained.
  - Give-back copy 178 ms p50 [M].
  - RAM-checkpoint restore 101 ms p50 [M].

### 3. What the "fixed" part is: pipeline fill
- It is mostly 4-stage pipeline fill, not host code [M nsys idle traces, re-run with p0_chunks.py; test binary, not verified as prod]:
  - 1200 tokens: the stages start at 0 / 86 / 169 / 251 ms, GPU3 finishes at 484 ms, and each stage is busy only about 200-240 ms of that.
  - 150 tokens: the stages run strictly one after another, starting at 0 / 39 / 75 / 112 ms.
- Simple model [S]: latency ≈ (number of chunks + 3) × time per stage. The "+3" is about 230-250 ms for 512-token chunks.
- That matches the cold intercept and the flat residual of about 205-235 ms in shape.txt [M].

### 4. What is serial to what
- **Serial to the next admission: all of it** [M-code]. The server holds self.ctl from BGEN until BADM (server.py:3446-3484, released at 3620). The engine handles one control line at a time (generate.cpp:18719-18737).
  - rho_adm is 0.078 today.
  - At the peak (2026-12-04 09-11, x1.82) it is 0.415, after taking the give-backs out of the earlier 0.45 [M sums].
- **Serial to other slots' decode:** only batch reads under 8192 new tokens, plus first windows and slot copies.
  - Today: about **96-111 s/h, 2.7-3.1 % of the hour** [M]. The 85-100 s/h of that is batch non-overlapped prompt time (85.2 s/h is legs matched with ≥1 request in flight); windows add 4.1 s/h and copies 7.0 s/h.
  - Peak: about **790 s/h, 0.22 of the hour** [M, matched legs].
  - The gate is generate.cpp:21119 with STRATA_PIPE_OVERLAP_MIN=8192.
- **Not serial to decode:**
  - Overlapped reads of 8192+ tokens: 39.2 s/h. Decode kept running at about 51 rows/s p50 [M].
  - Solo legs: 135.3 s/h. Only 1.9 s/h of that had another request in flight.

### 5. Projection to x1..x4
- The linear projection with today's mix gives 0.24 / 0.48 / 0.72 / 0.96 [I]. It is invalid because the mix shifts with load.
- Anchored on the peak instead, x4 comes to about 0.9 rho_adm [I], with decode stopped for roughly half the hour [I].
- Halving the non-token part would bring x4 to about 0.69-0.72 [I]. At today's load no lever has capacity value; only TTFT and decode-stop latency improve.

## Top levers

| # | Lever | Expected gain | Exact? | Effort | Binary / server |
|---|---|---|---|---|---|
| 1 | Rebuild L1a with -DSTRATA_ORCA_Q4KS_MMQ=ON | About −0.30 ms/token and −280 ms cold intercept; prompt_ms per request about 1620 → 1010 ms (−37 %) [I from M]; short-read decode stops 2-3x shorter | Yes by construction (perf3's path; the L1a diff only touches generate.cpp). Re-check identity anyway. | Low | Binary. Needs "deploy ja"; cold-starts the SSD tier. |
| 2 | Shorter fill for short reads: 256-token chunk below about 2k tokens, or a small first chunk | About −18 % at 1200 tokens (~475 → ~390 ms) [S], i.e. −60..−90 ms per 600-2000-token read; decode-blocking about −15 s/h today, about −120 s/h at peak [I] | Unverified: chunking may change accumulation order | Medium. I did not find the chunk-size knob in this pass. | Binary, or env if a knob exists |
| 3 | Fill the bubbles: stage-wise decode resume during a read, or release the control lines when GPU0 hands off its last chunk so the next read pipelines behind it | About 0 today (4 % queued, ~2.5 s/h [I]); up to about half of the 0.22-of-hour decode block at peak [I] | Yes if the kernels are unchanged [I] | High. generate.cpp:376-380 records that naive overlap at 140 tokens lost 105-120 ms of decode. | Binary (+ server for early release) |

- **Host stations:** small (about 25-30 ms per read; give-backs sit in solo legs and block no decode).
- **STRATA_COALESCE_PREFILL:** ranked last.
  - It would almost never fire today: 1.9-4 % of requests find others waiting at admit.
  - Followers are read from position 0 and lose their slot or checkpoint reuse (generate.cpp:21590).
  - It adds park/zero/device-sync work on the serial path (21598-21604).
  - It turns off read-beside-decode and read-yield (21158, 22146).
  - It has never run on the 12,25,37 split, and identity is unverified.

## Pre-registered window
- **Where and when:** port 8091 only, in an owner-approved GPU window, not across 23:00; log power.limit.
- **Arms** (all with the production L1a config and STRATA_PARK_CKPT_CANCEL=1):
  - BASE: ba7a7d32 as in production (MMQ OFF).
  - FIX: the same commit rebuilt with MMQ ON.
  - REF: p1pace-43299e95.
  - Optional CHUNK: FIX with a 256-token chunk for reads under 2048 tokens.
- **Workload:**
  - Cold reads N = 150 / 512 / 1200 / 2000 / 8000 / 32000, 5 reps each, solo and with 8 slots decoding.
  - A warm-slot set: R 16-64k, N 200-2000.
  - nsys on N = 150 and 1200.
- **Measure:** prompt_ms, BGEN→BADM, and the other slots' decode rows/s during the read.
- **FIX passes if:**
  - The engine log says "48 of 48".
  - Cold slope ≤ 170 ms/kTok and intercept ≤ 260 ms.
  - Greedy identity matches REF.
  - Decode stays within ±2 % of BASE.
- **CHUNK passes if:**
  - The 1200-token read p50 is ≤ 0.85 × FIX.
  - The 150-token read is no worse than FIX + 5 %.
  - Identity passes.

## Uncertain
- The nsys traces come from a test binary not verified as prod, and the fill model is fitted on only two read sizes.
- Whether smaller chunks keep identity, and where the chunk-size knob is.
- Why warm batch reads cost about 5x per reused token compared with solo.
- Anything beyond x1.82: only one peak window was measured.
- The decode-blocking range: 1338 batch legs (mostly ra1) have no in_flight match.
- Whether the MMQ flag is the only cause of the L1a slowdown. It is not proven until FIX is measured.

## Review (verdicts applied)

| # | Point | What I did |
|---|---|---|
| R1 | REPORT.md missing at review time | Content written above. Writing the file was refused by the harness. |
| R2 | prompt_ms boundaries (r0..22519; 24298 is slot setup) | Confirmed by reading the lines; station boundaries rewritten. |
| R3 | X2 double-counted | Confirmed: 1828/1828 [M]. Removed; SSD disk_ms (0.9 s/h) also removed. Total 299.9 → 279.6 s/h. |
| R4 | The budget is not all decode-serial | Confirmed by recomputing the split. Admission-serial separated from decode-serial (96-111 s/h). |
| R5 | The intercept is pipeline fill | Confirmed on the idle traces. Levers re-ranked toward fill. |
| R6 / R9 | Do not pool l1a / l1a budget used the perf3 slope | Confirmed. l1a dropped from all fits and budgets. |
| R7 / R11 | Linear projection; "x4 → 0.68" | Confirmed both fail. Replaced by the peak-anchored ~0.9 and ~0.69-0.72 if the non-token part is halved [I]. Peak rho corrected 0.45 → 0.415. |
| R8 | MMQ OFF in the l1a build | Confirmed in both CMakeCache files and the log lines. Made headline and lever #1. |
| R10 | 53 % overstated | Now quoted as 43-50 %. |
| R12 | Seriality only inferred in S0a | Upgraded to [M-code] for the next admission (server.py:3620). Using the GPU0 tail stays [I]. |
| R13 | COALESCE as a lever | Confirmed. Ranked last. |
---

## Synthese vor den Prüfungen (Rohfassung, Zahlen teils oben korrigiert)

I could not write REPORT.md: the harness refuses report files from subagents. The full German report is in section B below; please write it to /media/raid0/StrataQ38FN/linux/results/admov-20261205/REPORT.md.

## A. Summary

**Urgent: the production engine L1a reads prompts about 2.6x slower because a build flag is missing.**
- Since the L1a deploy (2026-12-04 21:26) the engine start line says `prompt MMQ reads resident experts in place: 15 of 48 layers`. perf3 said 48 of 48 (logs/engine-perf3-l1a.raw.log lines 50 vs 214543) [M].
- The source is not the cause. `diff -rq` between the p1pace and l1a worktrees shows only generate.cpp and one test as different, and CMakeLists.txt is identical [M].
- The build caches differ [M]:
  - Strata-212q50-p1pace/build/CMakeCache.txt:1005 has `STRATA_ORCA_Q4KS_MMQ:BOOL=ON`.
  - Strata-212q50-l1a/build/CMakeCache.txt:1011 has `STRATA_ORCA_Q4KS_MMQ:BOOL=OFF`.
- So the L1a binary has neither the Q5_0 MMQ instance nor the Q5_0 pointer table (CMakeLists.txt:142, 2436, 2541-2544; build/mmq_tab has no q5_0). The 33 Q5_0-down layers of v3.1 are no longer read in place [M].
- Effect [M]:

| | perf3 | L1a |
|---|---|---|
| cold batch read 64-256 tokens, p50 | 178 ms | 516 ms |
| token slope | 0.157 ms/token | 0.46-0.52 ms/token |
| solo cold reads of 4k+ tokens | 5520 tok/s | 2102 tok/s |
| solo decode p50 | 174 tok/s | 136 tok/s |
| admission time per request | 1135 ms | 1655 ms |

- This corrects the code analysis: its "about 330-360 ms per pass from the v3.1 gather" is a build defect, not a property of the v3.1 pack.
- Two things I have not checked [I]: whether today's prod output is still token-identical to p1pace, and whether the L1a window of 12-03 ran this same binary. If it did, its relative CANCEL-vs-BASE result holds but its absolute stall values are too high.

**(1) How much of the fixed overhead is serial**
- **Against the next admission: practically all of it.** Under a queue, the next admission starts p50 18.8 ms after the previous one's prompt + first window + slot copy (burst_gap, n=357) [M]. Only the server work before ctl (≈0) and the async park capture are not serial.
- **Against decode of the other slots: about 87%.** That share of the fixed time (perf3 legs.csv, 2789 of 3195 s) is in legs under 8192 new tokens, where the windows are stopped (generate.cpp:376-380) [M]. About 13% is in legs of 8192 tokens or more, where decode overlaps the read.
- **Serial does not mean busy.** During a short read each GPU is busy only about 25% of the time; the rest is the 4-stage pipeline fill [M-old nsys].
- **Today it costs nothing.** 49% of legs run solo with no other slot decoding [M], and only 4% of admits wait.

**(2) Do S0a's 53% and 440 s/h survive? Yes, for the perf3 binary.**
- Non-token share is 605 of 1135 ms per request = 53% [M-fit]. The cold intercept is 208-246 ms against S0a's 230 [M-fit]. The fixed part comes to about 492 s/h at x1 [I].
- S0a's own correction: prompt_ms runs from r0 to prompt done (generate.cpp:19476 -> 22519), not from BGEN to the first token.
- S0a's fit therefore misses three serial stations that sit outside prompt_ms, about 40-65 ms per batch admission [M]: drain (0-24 ms), first window (27 ms), slot copy (12 ms p50).
- About 20% of the budget is solo<->batch switching and yields (X1-X4: 60 s/h today; the give-back copy alone was 131 s/h at the x1.8 peak) [M].
- rho_adm on the perf3 mix is 0.26/0.51/0.77/1.03 at x1/x2/x3/x4 [I], against S0a's 0.23 per x1.
- With the current L1a binary it is about 0.37 at x1 and about 1.5 at x4 [I].

**(3) Ranked levers** (Δrho = 0.000226 × x per ms saved)

| # | Lever | Where | Gain per admission | Δrho x1 / x4 | Exactness risk | Effort | Binary? |
|---|---|---|---|---|---|---|---|
| 0 | Rebuild l1a with `-DSTRATA_ORCA_Q4KS_MMQ=ON`, or roll back to p1pace | CMakeCache.txt:1011 | -340 ms cold short reads [M]; about -520 ms on the mix [I] | -0.12 / -0.47 | low; identity check against p1pace | 0.25 agent-days | new binary; tier already fresh since 12-04 |
| 1 | STRATA_TRACE window on warm/restore admissions (measurement, not a gain) | generate.cpp:24339-24352 | decides whether 3 is worth it | – | none | 0.5 | test instance only |
| 2 | STRATA_PARALLEL_SOLO=0: no batch->solo give-back (X2, X3) | server.py:2592-2600 | -106 ms on average [M: 28 s/h at 264/h] | -0.02 / -0.10, minus any decode loss | low | 0.5 | server env only; still cold-starts the SSD tier |
| 3 | Fuse the warm-read cuts into one sp.run pass with checkpoint callbacks | generate.cpp:22336-22400, 22484 | -110 to -250 ms per warm request [I] | -0.025 / -0.10 | medium | 3-5 | new binary |
| 4 | STRATA_COALESCE_PREFILL as built: do NOT enable (reasons below) | server.py:512-524 | ≥ 0, i.e. worse | – | – | – | – |
| 4b | Rebuild coalescing as a chunk-major multi-prompt read (varlen attention) | prefill.cpp run_multi 6900 | -40% of the cold floor when K=4 reads queue [S] | 0 today, -0.05 to -0.08 at x4 | high | 8-15 | new binary |
| 5 | Async BADM epilogue (slot copy / park_slot) | generate.cpp:24192-24355 | -10 to -15 ms; 75-150 ms above 32k [M] | small | low-medium | 2-3 | new binary |
| 6 | Async checkpoint D2H | generate.cpp:22441-22519 | -7 ms [M-old] | small | low | 1-2 | new binary |
| 7 | Raise --short-read | generate.cpp:1277 | about 0 with the correct binary | – | low | – | arg change, cold-starts tier |
| 8 | Overlap short reads with windows | generate.cpp:376-380 | already measured worse | – | – | – | – |

STRATA_COALESCE_PREFILL as built cannot help in this config [M code]:
- run_multi needs the layer-major path, which is off by default (prefill.cpp:8032).
- lm_prepare declines whenever STRATA_READ_YIELD=1 is set (prefill.cpp:6700), and the prod config sets it.
- co_run has then already run park_slot + session_zero + cudaDeviceSynchronize per follower (generate.cpp:21597-21604) before it falls back to sp.run. That is pure extra serial time.
- Pending co-reads also disable the overlapped read (generate.cpp:21158).

Levers 2 + 3 + 4b together save about 280-330 of the 605 ms fixed part, which gives rho about 0.7 at x4 [S/I], roughly S0a's halving target. Lever 0 is the prerequisite: without it rho at x4 is about 1.5.

Pre-registered thresholds for the :8091 windows:
- **Lever 0:** the start line must say "48 of 48"; cold 176-token batch read p50 ≤ 200 ms; solo reads of 4k+ tokens ≥ 5000 tok/s; solo decode ≥ 165 tok/s; 100% token identity against p1pace.
- **Lever 1:** the second-pass hypothesis is confirmed if ≥ 60% of warm requests show ≥ 2 batched passes.
- **Lever 2:** zero give-back lines; admission s/h about -20%; a lone request's decode ≥ 90% of solo speed; p95 TTFT no worse.
- **Lever 3:** warm 55k+250 prompt_ms p50 at least 150 ms lower; checkpoint state hashes identical; 100% token identity.
- **Lever 4b:** for a burst of 4 cold 150-token requests, summed prompt_ms at least 30% lower; token identity.

Conflicts resolved:
- The code angle's E9/E8 numbers come from the regressed L1a binary.
- The nsys angle's "250-450 ms unexplained" is mostly the same regression. What remains for perf3 is the warm-read extra (60 s/h); only lever 1 can split it.
- Give-back p50 is 13 ms in the code angle (L1a, n=158) vs 178 ms in the logs angle (perf3, n=1828). The mixes differ; I use 178.
- The logs angle expects X1-X3 to shrink at high load, but its own peak measurement contradicts that (X2 131 s/h). I assume it grows.

Files I read: /media/raid0/StrataQ38FN/linux/results/admov-20261205/logs/{station_budget.txt, shape.txt, analysis.txt, legs.csv, engine-perf3-l1a.raw.log}; /media/raid0/StrataQ38FN/Strata-212q50-{l1a,p1pace}/build/CMakeCache.txt; /media/raid0/StrataQ38FN/Strata-212q50-l1a/CMakeLists.txt:142, 2516-2555; /media/raid0/StrataQ38FN/linux/configs/T16-212q-v31-prod262r-vision-cpu-{perf3,l1a}.json (they differ only in exe and STRATA_PARK_CKPT_CANCEL).

## B. REPORT.md (German, to write to /media/raid0/StrataQ38FN/linux/results/admov-20261205/REPORT.md)

# ADMOV: Wohin geht der fixe Admission-Overhead, und was davon ist seriell?

Stand 2026-12-05. Nur gelesen: keine GPU, keine Requests an 8090/8091, keine Restarts, kein Commit.

Quellen sind drei unabhängige Analysen: Code (`eng-l1a-run.log`, `prompts.txt`), Logs (`logs/`) und nsys (`nsys-pf/`). Dazu kommt eine eigene Prüfung der Build-Caches.

Kennzeichnung: [M] gemessen, [M-alt] gemessen an einer älteren Engine, [S] Modell, [I] abgeleitet.

Code-Stand: `Strata-212q50-l1a` @ba7a7d32, `server.py` @07322ee1.

## 0. Dringend: Die Prod-Engine L1a liest Prompts etwa 2,6× langsamer, weil ein Build-Flag fehlt

- **Befund [M]:** Seit dem L1a-Deploy (2026-12-04 21:26) meldet die Engine beim Start `prompt MMQ reads resident experts in place: 15 of 48 layers`. perf3 meldete 48 of 48 (`logs/engine-perf3-l1a.raw.log` Z. 50 vs. 214543).
- **Ursache [M]:** Der Quellcode ist nicht schuld.
  - `diff -rq` zwischen den Worktrees zeigt nur `generate.cpp` und einen Test als verschieden. `CMakeLists.txt` ist identisch.
  - Der Unterschied liegt im Build-Cache:
    - `Strata-212q50-p1pace/build/CMakeCache.txt:1005` hat `STRATA_ORCA_Q4KS_MMQ:BOOL=ON`.
    - `Strata-212q50-l1a/build/CMakeCache.txt:1011` hat `OFF`.
  - Damit fehlen in L1a die Q5_0-MMQ-Instanz und die Q5_0-Pointer-Tabelle (CMakeLists.txt:142, 2436, 2541-2544; kein `mmq-tab-q5_0.cu`).
  - Die 33 Q5_0-Down-Layer von v3.1 werden nicht mehr in place gelesen.
- **Wirkung [M]:**

| Messgröße | perf3 | L1a |
|---|---|---|
| kalte Batch-Reads 64–256 Tokens, p50 | 178 ms | 516 ms |
| Steigung | 0,157 ms/Token | 0,46–0,52 ms/Token |
| solo kalt ≥ 4k | 5520 tok/s | 2102 tok/s |
| solo Decode, p50 | 174 tok/s | 136 tok/s |
| Admission-Zeit pro Request | 1135 ms | 1655 ms |

- **Korrektur an der Code-Analyse:** Die ~330–360 ms „v3.1 gather“ sind ein Build-Fehler, keine Eigenschaft des Packs.
- **Exaktheit [I]:** Ob Prod seit gestern tokenidentisch zu p1pace ist, ist ungeprüft.
- **Nebenwirkung [I]:** Lief das L1a-Fenster vom 03.12. auf demselben Binary, gilt das relative Ergebnis (CANCEL gegen BASE), die absoluten Stall-Werte sind aber zu hoch.
- **Konsequenz:** L1a-Fits sind für die Zerlegung unbrauchbar. Unten stehen perf3-Werte.

## 1. Stationstabelle

Spalte „seriell“:
- **Q** blockiert die nächste Admission.
- **D** stoppt den Decode der anderen Slots.

| # | Station | Ort | ms typ. / p90 | seriell | Belege / Konflikt |
|---|---|---|---|---|---|
| 1 | HTTP, Template, Tokenize, Estimate | server.py:7092-7124, 3138-3151 | ~0 [M Residuum −15±6], 1–30 [I] | nein | Code, Logs |
| 2 | Queue-Wait | server.py:3156-3178 | p50 0 / p90 600 [M]; Spitze ×1,8: p99 2,4–2,7 s | Folge von Q | Logs; 4 % warten heute, 5–7 % in der Spitze |
| 3 | BGEN-Join + Send | server.py:3518 | 1,4 / 11 / 27 ms bei 8k / 55k / 150k [M] | Q ja, D nein | Code |
| 4 | Pipe + Parse + DONE | server.py:3493; generate.cpp:19295 | p50 4,5, p90 20 [M] | Q | Logs |
| 5 | Drain vor BGEN | generate.cpp:18787-18800 | 0 ohne Decoder, 22–24 mit 15 Decodern [M-alt], S0a 24,5 | Q+D | Code, nsys, S0a; außerhalb prompt_ms |
| 6 | Housekeeping, M-RoPE-Reset | generate.cpp:18849-19493, 19359-19440 | 1–3 [M nsys] | Q+D | Code, nsys |
| 7 | slot_chain_settle / L1a-Cancel | generate.cpp:18020-18048 | Mittel 7,5, p90 20; Cancel ~50 (n=6) [M] | Q+D | Code; nur L1a |
| 8 | Prefix-Suche | generate.cpp:19615-19650 | ~1 [I] | Q+D | Code |
| 9 | RAM-Restore / Borrow / SSD | in prompt_ms | p50 101, p90 219; Borrow ~146; SSD p50 281 [M] | Q+D | Code + Logs übereinstimmend; 7,8 s/h |
| 10 | Prefill-Floor kalt: 4 Stages nacheinander, Hops, Draft, Checkpoint-D2H | generate.cpp:22255 → 21642 | Intercept 208–246 [M-Fit]; 64–256 p50 178/199 [M]; nsys pro Stage 18,6 + 0,118 ms/Token [M-alt/I] | Q+D (< 8192); jede GPU ~75 % idle [M-alt] | alle drei; L1a 516 (§0) |
| 11 | Warm-Extra: Cut-Passes und Checkpoint-Saves | generate.cpp:22336-22400, 22484; message_boundary.hpp:52 | 388 + 10/1k R (batch warm_slot); RAM-ckpt ~330 + 1,5/1k [M-Fit] | Q+D | Logs; 60 s/h, größte Nicht-Token-Station. 2.-Pass-These [I] |
| 12 | Token-Anteil | Prefill | 0,155–0,19 ms/Token [M-Fit] | Q; D nur < 8192 (generate.cpp:21117-21160) | Logs, nsys |
| 13 | Windows-Read ≤ 64 | generate.cpp:20473, 1277 | p50 24–109 [M] | Q+D | Code, Logs |
| 14 | erstes Fenster | generate.cpp:22520ff | 27 / 12 [M]; nsys 29 | Q+D | alle; außerhalb prompt_ms |
| 15 | BADM-Epilog (Copy, park_slot, Draft) | generate.cpp:24192-24355 | take p50 12, p90 71; > 32k 75–156 [M] | Q+D | Code, Logs, nsys; außerhalb prompt_ms, von S0a nicht gezählt |
| 16 | Async-Capture | generate.cpp:17824 | 38–303 [M] | nein; wird über #7 seriell | Code |
| 17 | Lücke zwischen Admissions unter Queue | – | p50 18,8, p90 34 [M, n=357] | Q | Logs |
| X1 | Solo→Batch-Re-Admission | server.py:3286-3398 | 44 + 3,3/1k R [M] | Q+D | 10,8 s/h |
| X2 | Batch→Solo-Give-back | generate.cpp:20127 | p50 178, p90 542 [M] | Q+D | 19,4 s/h heute, 131 s/h bei ×1,8; Code-Analyse (L1a) p50 13: anderer Mix |
| X3 | Hand-back-Re-Read | – | 99 + 2,7/1k R [M] | Q+D | 8,5 s/h |
| X4 | Yield-Teile + Resumes | – | 79 pro Request [M] | Q+D | 20,8 s/h |

**prompt_ms [M]:** prompt_ms läuft von r0 (generate.cpp:19476) bis „prompt done“ (22519). Die Annahme in S0a („BGEN bis erstes Token“) ist falsch. Drain, erstes Fenster und Epilog fehlen darin, zusammen +40–65 ms pro Batch-Admission.

## 2. Antworten

**(1) Wie viel ist echt seriell?**
- **Gegenüber der nächsten Admission:** praktisch alles (Lücke p50 18,8 ms [M]).
- **Gegenüber dem Decode:** 87 % der fixen Zeit liegen in Legs < 8192 Tokens, dort stehen die Windows still [M]. 13 % liegen in Legs ≥ 8192, dort läuft der Decode daneben.
- **Seriell heißt nicht ausgelastet:** Die serielle Zeit ist hohl, jede GPU ist ~75 % idle [M-alt].
- **Heute kostet das nichts:** 49 % der Legs laufen solo, nur 4 % der Admits warten [M].

**(2) Halten 53 % und 440 s/h?**
- **Ja, mit dem perf3-Binary:** 605 von 1135 ms = 53 % [M-Fit]; ×1 ≈ 492 s/h [I]; kalter Intercept 208–246 gegen 230.
- **Abweichungen:**
  - S0a fehlen Drain, erstes Fenster und Epilog.
  - ~20 % des Budgets sind Wechsel und Yields; diese Posten hängen von Last und Regeln ab.
- **rho_adm [I]:**

| Last | ×1 | ×2 | ×3 | ×4 |
|---|---|---|---|---|
| perf3-Mix | 0,26 | 0,51 | 0,77 | 1,03 |
| S0a | 0,23 | 0,46 | 0,70 | 0,93 |

  Mit dem L1a-Binary heute: ×1 ≈ 0,37, ×4 ≈ 1,5.

**(3) Hebel**

Δrho = 0,000226 × x pro ms. „Tier kalt“ = neues Binary oder geänderte STRATA_*-Variable.

| Rang | Hebel | Ort | Δms | Δrho ×1 / ×4 | Exaktheit | Aufwand | Binary? | Gate auf :8091 |
|---|---|---|---|---|---|---|---|---|
| 0 | Rebuild mit ORCA_Q4KS_MMQ=ON oder Rollback auf p1pace | CMakeCache:1011 | −340 kalt kurz [M], Mix ≈ −520 [I] | −0,12 / −0,47 | niedrig | 0,25 d | ja (Tier seit 12-04 ohnehin neu) | „48 of 48“; 176-Token-Batch p50 ≤ 200 ms; ≥ 4k solo ≥ 5000 tok/s; Decode ≥ 165 tok/s; Identität 100 % gegen p1pace; Deploy nur mit „deploy ja“ |
| 1 | STRATA_TRACE-Fenster für warme Requests (Messung) | generate.cpp:24339-24352 | – | – | keins | 0,5 d | nein | ≥ 60 % der warmen Requests mit ≥ 2 Batched-Passes bestätigt die These |
| 2 | STRATA_PARALLEL_SOLO=0 | server.py:2592-2600 | −106 im Mittel [M] | −0,02 / −0,10, minus Decode-Verlust | niedrig | 0,5 d | nein, Server-Env (Tier kalt) | Give-back = 0; Admission −20 %; allein laufender Request ≥ 90 % Solo-Decode; p95-TTFT nicht schlechter |
| 3 | Warm-Pass-Fusion (ein Pass, Checkpoint-Callbacks) | generate.cpp:22336-22400 | −110…−250 [I] | −0,025 / −0,10 | mittel | 3–5 d | ja | warm 55k + 250: −≥ 150 ms; State-Hashes gleich; Identität |
| 3b | STRATA_MSG_CKPT_TAIL=0 | message_boundary.hpp:52 | unklar, weniger Reuse | – | niedrig | 0,25 d | nein (Tier kalt) | erst nach 1 |
| 4 | COALESCE_PREFILL wie gebaut: AUS lassen | server.py:512-524; generate.cpp:21569-21627 | ≥ 0 (schlechter) | – | – | – | – | – |
| 4b | Chunk-major Mehr-Prompt-Read | prefill.cpp:6900 | −40 % des Floors bei K=4 [S] | 0 / −0,05…−0,08 | hoch | 8–15 d | ja | 4er-Burst: Summe prompt_ms −≥ 30 %; Identität |
| 5 | BADM-Epilog asynchron | generate.cpp:24192-24355 | −10…−15 (> 32k −75…−150) | ≈ 0 / −0,013 | niedrig bis mittel | 2–3 d | ja | Burst-Gap −≥ 10 ms |
| 6 | Checkpoint-D2H asynchron | generate.cpp:22441-22519 | −7 [M-alt] | ≈ 0 | niedrig | 1–2 d | ja | nsys-Idle → 0 |
| 7 | --short-read anheben | generate.cpp:1277 | ~0 mit korrektem Binary | – | – | – | Arg, Tier kalt | nicht verfolgen |
| 8 | Kurze Reads neben Windows überlappen | generate.cpp:376-380 | gemessen schlechter | – | – | – | – | nicht verfolgen |

**Warum COALESCE_PREFILL wie gebaut nicht hilft [M Code]:**
- run_multi braucht layer-major, und das ist aus (prefill.cpp:8032).
- READ_YIELD=1 lässt lm_prepare ablehnen (prefill.cpp:6700).
- Pro Follower laufen vorher park_slot, session_zero und cudaDeviceSynchronize (generate.cpp:21597-21604).
- Ausstehende Co-Reads schalten den überlappten Read ab (21158).
- Das Gate (≥ 3 Ankünfte in 250 ms) feuert heute nie [I].
- Server-Kommentar: 168 statt 196 tok/s.

**Summe [I]:** 2 + 3 + 4b sparen ≈ 280–330 von 605 ms. rho bei ×4 liegt dann bei ≈ 0,7 und erreicht damit das Halbierungsziel aus S0a. Hebel 0 ist Voraussetzung.

## 3. Konflikte

| Konflikt | Auflösung |
|---|---|
| Code E9: „v3.1 gather“ | Build-Flag (§0) |
| Code: warm +450 ms | L1a-verzerrt; perf3 300–410 + R-Anteil |
| nsys S9: 250–450 ms unerklärt | großteils die L1a-Regression; Rest ist #11 und braucht Hebel 1 |
| S0a: prompt_ms = BGEN bis erstes Token | falsch: r0 bis prompt done |
| Logs: Floor = 3 × 80 ms Fill | nsys: 4 × (18,6 + 0,118 n); der Intercept enthält zusätzlich Checkpoint, Draft und Cuts [I] |
| Give-back p50: 13 (L1a) vs. 178 (perf3) | Mix; für die Kapazität gilt 178 |
| Logs: „X1–X3 schrumpfen bei hoher Last“ | Spitze zeigt X2 131 s/h, also konservativ: wächst |

## 4. Nächste Schritte (nicht ausgeführt)

1. Rebuild mit ORCA_Q4KS_MMQ=ON und Fenster mit den Gates aus Hebel 0, danach Deploy mit „deploy ja“. Alternative: `deploy-l1a.sh --rollback` auf p1pace. Die Regression (≈ 90 s/h [I]) wiegt schwerer als L1a's Gewinn (10–30 s/Tag).
2. STRATA_TRACE-Fenster für warme Requests.
3. PARALLEL_SOLO=0 als A/B, wegen des Tier-Kaltstarts mit 1 bündeln.
4. Dann Hebel 3, später 4b.
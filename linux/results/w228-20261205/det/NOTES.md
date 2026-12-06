# W228 determinism hunt (2026-12-06 night window, GPUs exclusive until 08:00)

Problem: merged engine strata-228m2-fn (W228-M2) gives different greedy replies across fresh starts at 8/16 users
(53/62 identical M2 vs M2b), production l6 (A vs A2) 62/62.

Method: `probe.sh NAME` = two fresh starts of configs/W228-M2-det-NAME.json via `W228_STEPS=det window-228.sh`
(warm + bench_concurrency levels 8,16 x1 round, 512 tok, prompt 100; texts kept in det.texts.jsonl through
linux/bench_concurrency_text.py); `cmp.py X Y` = identical count + first diverging char. Variants: `mkvar.py`.

## Startup differences A (l6) vs M2 (same env except ADAPT_NOWAIT=1 in M2, ARENA_CAP=0)
- sm_86 table: A 8 switches; M2 17 (+DEQUANT_SIDE LFUSE PLE_COMPACT PLE_COPY_STREAM PF_FUSED_KQ HC_UPMIX Q80_ROWS1
  EXP_MODE=8 PREFILL_CPU_SHARE_NT=32 VERIFY_DEVICE_HITS; ADAPT_NOWAIT set by config)
- STRATA_HC_Q8=1 auto-set from the GGUF (native_dense.cpp:693)
- 100% experts resident in both (adaptive swaps irrelevant)
- upstream fused prompt default on sm_86 >=80 SMs for chunks >= stream_all_min() (dup journal; prefill.cpp fused_nat has no
  mmq_plan().direct exclusion); 8 users x ~150 tok >= 1024 tokens merged chunk, 4 users not -> fits "1/2/4 identical"

## Probes
- M2 (baseline, 2 fresh starts): 12/24 identical [8u 6/8, 16u 6/16]; many first diffs within the first 50-150 chars (prompt-side numerics)
- F (STRATA_PF_FUSED_SM86=0): 14/24 [8u 5/8, 16u 9/16] -> not the cause (alone)
- KS (F + STRATA_HC_Q8=0 + STRATA_SM86_PERF=0 with production's 7 sm_86 switches set explicitly): 24/24 -> cause is inside
  {HC_Q8, the 10 new sm_86 defaults, fused-SM86 (in combination)}
- H (STRATA_HC_Q8=0): 22/24 [8u 8/8, 16u 14/16] -> big part, not all
- P (SM86_PERF=0 with production's 7 set; HC_Q8 and fused left on): 12/24 -> not it
- HF (HC_Q8=0 + PF_FUSED_SM86=0): 22/24, same two 16u uids (2000000 @529, 2000001 @872) as H, flipped -> fused not involved; second cause in the 10 new sm_86 defaults
- QT (STRATA_HC_Q8_TC=0: bf16-TC up kernel) 14/24, QS (HC_Q8_TC=0 + HC_Q8_BF16TC=0: scalar decode HC kernels) 14/24
  -> the decode-side Q8 HC read kernels are not it; HC_Q8's part must be outside the decode read (prompt path dequant view?)
- HG1 (H + DEQUANT_SIDE/LFUSE/PLE_COMPACT/PLE_COPY_STREAM/PF_FUSED_KQ =0): 22/24 (2000000 @529 again) -> group 1 innocent
- HG2 (H + HC_UPMIX/Q80_ROWS1/EXP_MODE/CPU_SHARE_NT/VERIFY_DEVICE_HITS =0): 22/24 -> neither group alone; residual needs switches from both groups (or F)
- speed (det, 16u agg / dec p50): M2 466/48.8, P 471/48.7 (the 10 new sm_86 defaults cost nothing to drop), H 442/45.6 (HC_Q8 off: -5 % decode)
- PH (HC_Q8=0 + the 10 new sm_86 defaults off, fused kept): 22/24 (2000000 @663, 2000001 @586 differ) -> fused SM86 also
  involved in the residual? (KS = PH + F was 24/24)

## Root cause 1: STRATA_HC_Q8 decode read not window-width invariant (kernel test)
scratchpad test q8inv.cpp (fused_gr_read_multi, Flash-Next shape, random data; every row of T=1..8 at every offset vs the
row read alone): bf16 read T-invariant; Q8_0 read NOT (row 0, T>=2: 699/2560 mixed values 1 ulp apart), in every Q8
mode (HC_Q8_TC 0/1/2, BF16TC 0/1). Cause: ssg (RMS partials) differ (693.059937 vs 693.059875): the down kernels'
`ssp[k] += r.x*r.x + r.y*r.y + r.z*r.z + r.w*r.w` is FMA-contracted differently per T template instance.
Fix: Strata-228m2 fc599c2de (merge-228-l6b) q8_ss_add with __fmul_rn/__fadd_rn in the 5 Q8 down kernels; test then
T-invariant for 7 seeds x apply 0/1 x all Q8 modes. Engine strata-228m2-fnd (sha256 6e4f79b1..., build-228.sh same flags).
- KS2 (= KS, repeat): 22/24 (2000000 @663, 2000002 @808) -> KS's 24/24 was luck; the residual is NOT any env switch tried
- FX (fixed engine strata-228m2-fnd, M2 config unchanged, HC_Q8 on): 22/24 [8u 8/8, 16u 14/16] (M2: 12/24) -> bug 1
  fixed; residual (2 of the first 3 uids at 16u, mid-reply near-ties) same as with HC_Q8=0
- FXP (fixed engine + the 10 new sm_86 defaults off): 24/24 (needs repeats: KS was 24/24 once too)
- speed det 16u agg / dec p50: FX 467/49.0 (= M2 466/48.8: the fix is free), FXP 471/48.9
- bf16 HC read (the one HC_Q8=0 uses) with fused_gr_check's staged variant: T-invariant, 8 seeds x apply 0/1
- CH (stock v0.2.28 engine+server, C config, HC_Q8=0): 24/24 (1 pair)
- FXP2 (= FXP repeat): 22/24 -> the 10 sm_86 defaults are NOT the residual either (FXP 24/24 was luck)
- residual so far: every merged-engine config 22/24 in ~8 of 10 pairs (2 of the first 3 16u uids, mid-reply near-ties),
  incl. HC_Q8=0, PF_FUSED_SM86=0, all 10 new sm_86 defaults off; stock CH 24/24 (1 pair)
- det mode extended (W228_DET2=1, default in probe.sh): + two more 16-user bursts (uid offset 7000000) for more chances
- FXP3: 22/24. FXE (FX without the server .env features ADMIT_BY_NEW/DELTA/YIELD_*/ADMIT_SHORT_FIRST/PREFIX_DIAG): 52/56, residual again in the FIRST 2-3 requests of each 16-user burst (2000001/2, 71000000/1) -> not the server features

## Root cause 2 (residual): the idle-engine admission is not bitwise the busy-engine admission
rank.py: a uid's reply differs between two starts exactly when it was the FIRST request admitted in its burst (engine
idle: read on the main/solo path, 1 token generated, then moved into slot 0 and re-admitted "N-1 reused + 1 read") in
one start and a later one (read straight into a slot while the batch decodes) in the other; same rank 0 in both -> same
reply. At 8u uid 0 is always first (identical); at 16u the first one varies. Production A/A2 had different first uids
(4000000 vs 4000002) and identical replies -> production's two admission routes are bitwise equal, the merged one's not.
- SA (FX + SPEC_LANES=0, SPLIT_MTP_BATCH=0, EARLY_SAMPLE=0): 52/56, same rank-0 pattern -> not lanes
- SB (FX + PIPE_OVERLAP=0, SOLO_PIPELINE=0, BATCH_SELF_COMMIT=0, ADMIT_MERGE_FIRST=0): 56/56; 6 rank-0 swaps all identical -> cause in this group
- FXK (FX + PARK_CAPTURE=0, SLOT_PARK=0): 50/56, rank-0 swaps all DIFF -> not parking
- SO (FX + STRATA_SOLO_PIPELINE=0 only): 56/56, rank-0 swap identical -> the solo pipeline is the residual's switch
- candidate: STRATA_SERVE_STOP_SKIP (upstream research switch, default on, not in production): a STOP (the yield that moves an idle-started solo request into the batch) drops the in-flight window and rolls the state back to the GDN snapshot
- SR (FX + PIPE_OVERLAP=0, BATCH_SELF_COMMIT=0, ADMIT_MERGE_FIRST=0): 54/56, rank-0 swap DIFF -> of SB only SOLO_PIPELINE matters
- SK (FX + STRATA_SERVE_STOP_SKIP=0, solo pipeline ON): 56/56, 2 rank-0 swaps identical -> candidate root cause 2
- TR (FX + STRATA_PIPELINE_DEBUG/TRACE + SOLO_PIPELINE_LOG, pltrace.txt): every burst's first request runs the solo
  pipeline; window 0 (T=1) verified, window 1 (A) and 2 (B) launched speculatively, then the server's STOP (yield to the
  batch) arrives -> "U 1 0 0": A dropped whole and rolled back (undo_keep 0) on the front stages it was speculatively
  committed on (GDN snapshot + ple_prev only); the request is re-admitted later ("N-1 reused + 1 read").  Whatever A's
  speculative commit wrote outside the GDN snapshot stays (the undo is exact for the doomed-guess case, where the same
  rows are re-committed, not for a dropped window whose rows are later recomputed differently).  Production (0.2.12)
  has no STOP_SKIP: the window is committed and its tokens kept, so both admission routes agree.
- TR (FX + trace, STOP_SKIP on): 54/56, rank-0 swaps DIFF (as FX)
- SK2 (= SK repeat): 56/56, rank-0 swap identical.  SK + SK2: 112/112, 4 of 4 rank-0 swaps identical (with STOP_SKIP on:
  every swap so far differed, ~15 of 15).
=> fix 2: STRATA_SERVE_STOP_SKIP=0 in the config (production's behaviour; it only changes which rows the session keeps
   after a STOP, no emitted token, no speed).  Config W228-M2S = W228-M2 + exe strata-228m2-fnd + STRATA_SERVE_STOP_SKIP=0.

## Result (2026-12-06 04:46): W228-M2S = W228-M2 + engine strata-228m2-fnd (fc599c2de) + STRATA_SERVE_STOP_SKIP=0
Two fresh starts, full window-228 normal mode (det/sweep): short sweep 62/62 identical (M2 vs M2b: 53/62).
(Neither sweep had a rank-0 swap; the swap case is covered by SK/SK2: 4 of 4 identical.)
Speed vs M2 / M2b (window.log arms of 2026-12-05/06):
  short agg out 1/2/4/8/16u: M2 153.1/249.6/350.1/439.1/509.3, M2b 153.5/249.6/346.4/435.0/505.8,
                             M2S 152.2/250.3/354.1/437.2/511.5, M2Sb 151.8/248.8/352.3/435.4/508.5
  long 16u agg: M2 413.0, M2b 411.5, M2S 415.2, M2Sb 410.2
  mt 16x3: M2 138.3, M2b 141.6, M2S 139.7, M2Sb 138.2 tok/s
  std: agent decode M2 155.3 / M2b 158.9 / M2S 157.9 / M2Sb 160.0; 16 clients 241.5 / 245.1 / 244.7 / 246.7
  -> no speed cost (all within run-to-run noise).
Open: the stop-skip rollback itself (upstream) is not exact for a solo-pipeline window dropped after a speculative
commit (what A's commit writes beyond the GDN snapshot / ple_prev is not undone) - not chased further; with
STOP_SKIP=0 the merged engine behaves like production.  gr_down_v3_kernel (bf16, sm_120 default) has the same
contraction-prone sum of squares as the fixed Q8 kernels - not touched, not used on sm_86.
window-228.sh: W228_STEPS=det (+W228_DET2) mode; stop_srv now reset-faileds the scope (the M2Sb arm once failed to
start because the previous arm's stop had timed out and left w228-srv.scope "failed").

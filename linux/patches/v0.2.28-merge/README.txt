merge-228-l6b = upstream v0.2.28 (e654c3151) + our v0.2.12 series (l6 75c2f059d) + round 2 (MMQ restore, dedup ours-over-upstream, production server features incl. STRATA_DELTA) + det fix fc599c2de (Q8 HC sum without FMA contraction).
HEAD fc599c2de. Apply: git checkout v0.2.28 && git apply --binary v0.2.28..merge-228-l6b.diff
Engines: strata-228m2-fnd (flash_next, -DSTRATA_MMQ=ON -DSTRATA_MMQ_TAB=ON -DSTRATA_ORCA_Q4KS_MMQ=ON -DSTRATA_MMQ_KQUANTS=ON), strata-228m2-q4lite (-DSTRATA_GEOMETRY=q4_lite). Config linux/configs/W228-M2S.json (+ STRATA_SERVE_STOP_SKIP=0).

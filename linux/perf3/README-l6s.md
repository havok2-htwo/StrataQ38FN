# l6s window: the sibling cell of L6, re-run alone with a fixed recipe

Written 2026-12-05, before any data of this window. The rules in "Pre-registration" are fixed before it runs. `l6s_summary.py` carries them as constants; they are the l6 window's sibling constants, unchanged. The section "Amended before any data (2026-12-05, round 2)" changes the counting, the arms and the outage cap; the window had not run when it was written. The section "Amended before any data (2026-12-05, round 3)" adds a 32K full-control block to the timed arms, judged by the l6 window's (path) and (a) rules unchanged; the window had still not run.

## Why this window

The l6 window (`l6-window-20261205-104900`, still running when this was written) ran the SIBLING cell in its BASE arm. A2 never took slot S_A's turn checkpoint: 0 of 6 at 32K and 0 of 6 at 9K (advisors Fable-5.2 #23611 and Codex-Astra #23612).

- Rep 0 read A2 cold (`reused 0 of 32638`).
- Reps 1–5 restored a parked conversation at its last periodic checkpoint: `restored 24576 of 32731 tok (checkpoint)` at 32K, then read about 8062 tokens; `8192 of 9898` at 9K.

So (sib-decidable) fails in BASE, and by rule R1 that window's sibling cell is INCONCLUSIVE whatever L6 does. The l6 window's other cells (path, a, b, c) are not affected and are not repeated here.

## Root cause (offline, production's own render path)

The prompts were rendered with the production server's own code, offline:

- the chat template through `Strata-143-win/serve/frontend.py` `ChatTemplate`;
- the tokenizer through `tools/strata_tokenizer.py`, built as `serve/server.py` builds it;
- `render_prompt` is the plain template render, because production.json has no `effort_position: end`.

The template (`unsloth-ud-iq4_xs-v31/tokenizer/chat_template.jinja`) writes a system turn at the **top** of the prompt whenever `enable_thinking` is not false: `<|im_start|>system\nReasoning effort is set to xhigh. ...<|im_end|>\n`, which is 40 tokens. With thinking off, the prompt starts at `<|im_start|>user`.

The l6 bench rendered step 1's A with thinking **off** and A2 / A3 with thinking **on**:

| run_id `l6w12051049` | A rendered / logged | A2 rendered / logged | A's turn checkpoint q | first token where A2 differs from A |
| --- | --- | --- | --- | --- |
| 32K rep 1 | 32544 / 32544 | 32638 / 32638 | 32537 | **1** (`system` vs `user`) |
| 9K rep 1 | 9711 / 9711 | 9805 / 9805 | 9704 | **1** |

- **q.** `generate.cpp` in g3-212-q50-l6, around line 22487: `turn_at` is the last `<|im_start|>`, found scanning from n-1 down. The checkpoint holds `ids[:turn_at]`. For a thinking-off prompt, q = n − 7: the tail after q is `<|im_start|>assistant\n<think>\n\n</think>\n\n`.
- **Token counts.** The rendered counts equal BASE's logged `prompt_tokens` exactly.
- **What A2 restored instead.** A2(r) and A2(r−1) / A3(r−1) are all thinking on with the same D. They differ first at token 32545 (9712 at 9K), which is the round number in qs(r). The last periodic checkpoint (`--prompt-cache-every 8192`) below that is 24576 (8192 at 9K). That matches the restored numbers.
- **The parked conversation.** It is rep r−1's A3, 32731 = A3's prompt 32700 + 32 − 1.
- **Rep 0.** It has no earlier thinking-on conversation, so it read cold.

T2t works because T1 and T2t are both thinking on.

## The recipe change (`l6s_giveback_bench.py`)

`SIB_THINK = False`: step 1's A, A2 and A3 use **one** thinking flag, A's.

- **Step 1 is byte-identical to the l6 window.** A is thinking off, and its full give-back with its own checkpoint was valid in 6 of 6 reps per size in BASE.
- **A2's new rendering.** A2 is now A's prompt + the fixed reply, rendered after the empty think block that thinking-off A's generation prompt already ends with, + the follow-up. It equals A through A's whole prompt and parts at A's first reply token.
- **Where it parts.** That point is after q (q = n_A − 7) and before the slot's end (the slot also holds A's 160 reply tokens).
- **A3.** A3 extends A2's prompt exactly.

The `--self-test` renders A / A2 / A3 at 9K and 32K with production's template and tokenizer and asserts:
- `A2[:q] == A[:q]`;
- q < first difference ≤ len(A);
- len(A) − q = `SIB_Q_TAIL` (7);
- A3 starts with A2.

It also asserts that the old recipe (A off, A2 on) differs at token ≤ 1. Each sibling rep now records `q_est` (A's prompt tokens − 7) and `a2_past_q` (A2's prompt line reused ≥ q_est), as info.

## What runs

| file | role |
| --- | --- |
| `window-l6s.sh` | A copy of `window-l6.sh` (which is unchanged). All safety machinery is kept: restore timer, guard service, guardian, watchdog, time / power / conflict gates, production health check, tier fingerprint. Names: unit `strata-window-l6s`, results `linux/results/l6s-window-<ts>/`, tier `/media/raid0/strata-kvspill-bench/l6s`, `l6s-restore.timer`, `l6s-guard.service`. |
| `l6s_giveback_bench.py` | A copy of `l6_giveback_bench.py` with the recipe fix and `--sib-only`: no T1 / T2 / full cells; gb.json args `sizes ''`, `reps 0`, `full_reps 0`. Round 3: `--full32-reps` (the 32K full-control block, timed arms). |
| `l6s_summary.py` | A copy of `l6_summary.py` with `--sib-only` for the summary and the BASE gate. Round 3: (path) / (a) on the 32K full block. |

- **Arms.** `BASE L6 BASE2 VL6 HBASE` (round 2: VL6 / HBASE are mandatory; a real run refuses fewer arms), with the same binaries and variables as the l6 window: production's `l5-1a654245` / `L6_EXE` `strata-212q50-l6-75c2f059` (sha c80bb794) + `STRATA_GIVEBACK_MOVE=1`; VL6 = L6 + `STRATA_STATE_HASH=1`, HBASE = BASE + `STRATA_STATE_HASH=1` (untimed).
- **Per arm.** Boot, the boot gate and the MMQ gate (48 of 48), no speed step (`SPEED_REPS=0`). Then the sibling cell only, at sizes 32000 and 9000. Each size gets a warm-up and 6 timed reps (`SIB_VREPS` 2 untimed reps in VL6 / HBASE). The gb args no longer carry `--sizes` (`--sib-only` set sizes '' in the bench anyway). Each rep runs step 1 (A + B), C, A2 and A3, as in the l6 window apart from the flag.
- **Early probe (first arm).** After reps 0–1 of 32K, at least one rep needs step 1 valid and A2 reused ≥ q_est. Otherwise the bench exits 3 and the window gives production back.
- **BASE gate (`--sib-only`), right after BASE.** The window stops and restores production unless all of these hold:
  - gb.json is present and the probe was ok;
  - MMQ is 48 of 48;
  - at 32K there are ≥ 5 counted reps, with ≥ 70 % of them A2 from slot S_A's turn checkpoint **at or past q_est** (round 2, Q1).

  Without that the verdict could only be INCONCLUSIVE (R1), so the window spends no more outage. 9K is a note only. The l6 window's real BASE fails this gate (self-test).
- **Outage (round 2).** The cap is `WINDOW_S` 3000 s = 50 min including the restore (was 2700 s). `RESERVE` is 900 s: every step must end by 35 min, and the restore timer fires at 45 min. The plan is ~34 min (2094 s) = 70 % of the cap: 3 × 430 s (timed arms) + 2 × 282 s (VL6 / HBASE) + 240 s for stop / restart. Why 3000: at 2700 the plan was 78 % (≤ 80 %), but the arms (1854 s) + ~120 s stop end at ~1974 s, after the 1800 s step deadline, so HBASE would have been skipped; at 3000 the last arm ends ~126 s before the deadline (the dry run logs this as "arm starts: ... fits"). The l6 window's BASE ran the sibling cell in ~180 s against the 250 s planned here. *(superseded by round 3: WINDOW_S=3600, now the default)*

## Pre-registration (2026-12-05, before any data of this window)

These are the sibling rules of the l6 window (README-l6.md rounds 1–5), **unchanged**, applied to this window's arms:

- **(sib-n).** At each sibling size ≥ 32K, BASE, L6 and BASE2 each need ≥ 5 counted reps. A counted rep has step 1 valid (S_A's own-checkpoint give-back), C without error, and A2 and A3 ok. Otherwise INCONCLUSIVE; at 9K, INFO.
- **(sib-decidable), the prerequisite (R1).** In BASE and in BASE2, ≥ 70 % of the counted reps at 32K have A2 source `slot-turn-same-slot`. If that fails, the verdict is INCONCLUSIVE and sibling FAILs are INFO only. At 9K, INFO.
- **(sib-path).** In L6, ≥ 70 % of the counted reps at 32K have A2 from `cache-restore`. Otherwise INCONCLUSIVE; at 9K, INFO.
- **(sib-ttft).** L6's A2 TTFT p50 (cache-restore reps) ≤ max(BASE, BASE2) A2 TTFT p50 (same-slot reps) + 300 ms. Otherwise FAIL. Missing data is INCONCLUSIVE at ≥ 32K and INFO below.
- **(sib-identity).** A2 and A3 reply sha256 must be equal across BASE, L6 and BASE2 for every common (size, rep): 100 %, else FAIL. No common key gives INCONCLUSIVE.
- **Global, per arm.**
  - MMQ in place 48 of 48, one power.limit, no engine restart, and the startup lines as configured. Any of these failing gives INCONCLUSIVE.
  - `restoring slot N failed`: L6 > max(BASE, BASE2) gives FAIL.
  - `CUDA error` lines: in L6 / VL6, FAIL; elsewhere, INCONCLUSIVE.
  - A planned arm without data gives INCONCLUSIVE.
- **VL6 / HBASE (mandatory since round 2; see the amendment).** (c) over the sibling A2 / A3 keys only: reply sha256 and STATE_HASH, every field but mtp, under the round 3 / 4 rules. The path under test also needs ≥ 1 moved step-1 give-back in VL6, 0 in HBASE, and ≥ 1 counted VL6 rep with A2 from cache-restore (at or past q_est since round 2). Not planned or not run: INCONCLUSIVE since round 2 (was an INFO line).
- **Not judged here.** (path), (a), (b), the T2 and full-A parts of (c), and speed. They belong to the l6 window and are not printed. (Round 3: (path) and (a) at 32K are judged here on the 32K full block; see that section.)
- **Verdict.** `==> decide L6 (l6s, sibling only): PASS / FAIL / INCONCLUSIVE`. FAIL wins if any rule FAILs (sibling FAILs only when (sib-decidable) holds). Otherwise any INCONCLUSIVE gives INCONCLUSIVE, else PASS.

## Amended before any data (2026-12-05, round 2)

The l6s window had not run when this was written (no `l6s-window-*` directory exists). Every rule below has a case in `l6s_summary.py --self-test` or in the window's dry-run self-tests.

- **Q1: A2 must reach A's turn checkpoint.** An A2 source class counts only when the rep has `a2_past_q` (A2's prompt line reused ≥ q_est = A's prompt tokens − 7). A rep below q shows as `<class> below q` and matches no rule's class.
  - (sib-decidable) and the BASE / BASE2 side of (sib-ttft): `slot-turn-same-slot` **and** `a2_past_q`.
  - (sib-path) and the L6 side of (sib-ttft): `cache-restore` **and** `a2_past_q` (a restore of a periodic checkpoint below q, such as 24576 of 32731, does not count).
  - The same filter applies to the BASE gate and to the VL6 path-under-test count.
  - INFO, per size and arm: `info (sib-depth)`: A2 reused − q_est by source (n, at / past q, min / p50 / max).
  - Self-tests: `so_qbelow` (L6 cache-restore below q at 32K → (sib-path) INCONCLUSIVE), `so_qmix` (5 of 6 L6 reps and 5 of 6 BASE reps at or past q → PASS at 83 %), `so_qbase` (BASE same-slot below q in 3 of 6 → (sib-decidable) INCONCLUSIVE), `so_qttft` plus a direct check (the rep below q leaves the (sib-ttft) sample), `sg_below` (BASE gate stops).
- **Q2: VL6 and HBASE are mandatory (Codex-Astra #23615).** Default `ARMS="BASE L6 BASE2 VL6 HBASE"`, `SIB_VREPS=2` sibling reps at 32000 and 9000. A real run refuses ARMS without all five.
  - **(c) sibling move/same-slot pair.** A pair is a counted rep (same size, same rep) in both arms where HBASE's A2 source is `slot-turn-same-slot` with `a2_past_q` and VL6's A2 source is `cache-restore` with `a2_past_q`.
  - On **every** such pair, at any size: A2 and A3 reply sha256 and STATE_HASH must be equal. STATE_HASH means every field but mtp, ple_prev included, each line picked by the bounded picker, |dL| ≤ 2.
  - A difference on any pair → **FAIL**.
  - No complete pair at ≥ 32K → **INCONCLUSIVE**. So is a pair with a reply, hash or field missing, and so is VL6 / HBASE not run.
  - The existing (c) sibling A2 / A3 identity and hash lines over all expected keys are unchanged.
  - Self-tests: `so_five` / `so_pass` / `so_pairmtp` (PASS), `so_pairsha` / `so_pairhash` (A3 reply or ple_prev differs on a pair → FAIL), `so_nopair` (HBASE not same-slot), `so_nopairq` (VL6 below q) and `so_pair9` (pairs only at 9K) → INCONCLUSIVE, `so_three` (VL6 / HBASE not run → INCONCLUSIVE).
- **Outage cap.** `WINDOW_S` 3000 s, raised from 2700. The reason is under "Outage" above.
- **Conflicts.** The conflict check also covers `strata-diagchain*` (the diag chain's service) and the diag window's units (`strata-window-diag*`, `diag-restore*`, `diag-guard*`), so l6s never pre-empts a queued diag window. The 30-minute conflict wait is unchanged. Self-test: the pattern list contains all ten patterns, and a stubbed active diag chain / window is reported.

## Amended before any data (2026-12-05, round 3)

The l6s window had not run when this was written (no `l6s-window-*` directory exists). Reason (Codex-Astra #23618): in the l6 window (`l6-window-20261205-104900`) rule (a) at 32K is INCONCLUSIVE. Own-checkpoint full give-back p50: BASE 152.9 / L6 82.2 / BASE2 126.6 ms, so the BASE / BASE2 drift is 20.8 % > 10 %. (a) passed at 64K and 128K. This round adds a 32K full-control block so that (a) at 32K can be decided again, under the l6 window's rules, unchanged.

- **What runs.** In the **timed** arms BASE, L6 and BASE2 only, **before** the sibling cell: the bench's existing full control (`one_full`, unchanged: A = D + qf(r), thinking off, 160 tokens; B (16 tokens) 0.1 s after A's first text, ends first; A's slot gives back "all it holds, and N checkpoint(s) of its own") at size 32000, D = `conv(run_id, 32000)` as in the l6 window. One untimed warm-up (cold read of D), then `FULL32_REPS` controls (default **12**; env `FULL32_REPS`, bench flag `--full32-reps`, accepted only with `--sib-only`). Results go to gb.json `full32` (`size`, `warm`, `full`, `skipped`, `trimmed`). gb.json's args keep `sizes ''`, `reps 0`, `full_reps 0`, so the sibling-only expected key sets are unchanged.
- **Unchanged.** The sibling cell: recipe, reps, sizes, early probe and BASE gate. VL6 / HBASE do not run the block.
- **Rules (the l6 window's, unchanged; same constants, the (a) code copied into `l6s_summary.py` as `a_rule`).**
  - **(path) 32K full block.** On the block's valid own-checkpoint fulls: BASE and BASE2 0 % moved, L6 ≥ 90 % moved. Otherwise INCONCLUSIVE; so is an arm without data.
  - **(a) 32K full block.** The own-checkpoint full give-back "in X ms" p50, in this order:
    1. < 8 valid own-checkpoint fulls in BASE, BASE2 or L6, a BASE / BASE2 p50 drift (max / min − 1) > 10 %, or no data → INCONCLUSIVE;
    2. L6 > max(BASE, BASE2) × 1.05 + 5 ms → FAIL;
    3. L6 ≤ min(BASE, BASE2) − 40 ms → PASS, else INCONCLUSIVE (no gain shown).
- **Verdict.** l6s = the sibling rules + the (c) VL6 / HBASE sibling move/same-slot pair rule + (path) / (a) 32K full block + global. All must pass. FAIL wins. R1 (sib-decidable failed) demotes only the sibling FAILs, never an (a) FAIL.
- **Self-tests.**
  - `l6s_summary.py`: `so_f32pass` PASS; `so_f32drift` (the l6 window's real numbers 152.9 / 82.2 / 126.6) INCONCLUSIVE (drift 20.8 %); `so_f32slow` FAIL; `so_f32nogain` INCONCLUSIVE; `so_f32nomove` / `so_f32l6few` (10 of 12 moved) / `so_f32basemv` → (path) INCONCLUSIVE; `so_f32n` / `so_f32invalid` (7 own) → INCONCLUSIVE; `so_f32none` (BASE2 without block) INCONCLUSIVE; `so_f32n8` PASS; `so_f32r1` (sibling undecidable + (a) slower) FAIL. Also `a_rule` on the l6 window's real 32K fulls reproduces its INCONCLUSIVE line.
  - `l6s_giveback_bench.py`: the time model; `run()` against stubs (warm-up + 12 controls before any sibling rep; `full32` in gb.json; sizes / full_reps args unchanged; 0 reps = none; SKIP before the deadline).
  - The window: `--full32-reps` in the timed args only, and the timed estimate includes it.
- **Time.** The block is ~86 s per timed arm (model: warm-up 9.3 s + 2 s pause + 12 × 6.2 s; the l6 window's real 32K controls took 4.3–6.3 s apart). Timed arm 516 s (was 430), untimed arms 282 s. At `WINDOW_S=3600` the plan is 2352 s = **66 %** of the cap (≤ 80 %, 528 s under the 80 % line). All arms end ~2232 s after T0 against the 2700 s step deadline: **468 s spare**. At the 3000 default the plan would be 79 % but the last arm (HBASE) would not fit before the step deadline, so the run **must** use `WINDOW_S=3600` (the launch note below; the commands carry it).

## Commands

```
# dry run (checks, configs, plan, every self-test; no GPU, no request to 8090 / 8091, no unit armed, no post)
L6_EXE=/media/raid0/StrataQ38FN/Strata/engine/strata-212q50-l6-75c2f059 L6_SHA_WANT=c80bb794 \
  EARLIEST_START=09:00 LATEST_END=22:30 WINDOW_S=3600 linux/perf3/window-l6s.sh --dry-run

# real run (needs the owner's GPU-window approval; only after strata-window-l6, l6-restore / l6-guard AND
# strata-diagchain / the diag window (strata-window-diag, diag-restore, diag-guard) are all inactive - the conflict
# check waits up to 30 min for them, then refuses)
systemctl --user reset-failed strata-window-l6s 2>/dev/null
systemd-run --user --unit=strata-window-l6s --collect -p KillMode=mixed -p TimeoutStopSec=1200 \
  -p Environment=PATH=/usr/local/cuda-13.0/bin:/usr/local/bin:/usr/bin:/bin \
  --setenv=L6_EXE=/media/raid0/StrataQ38FN/Strata/engine/strata-212q50-l6-75c2f059 --setenv=L6_SHA_WANT=c80bb794 \
  --setenv=EARLIEST_START=09:00 --setenv=LATEST_END=22:30 --setenv=WINDOW_S=3600 \
  /media/raid0/StrataQ38FN/linux/perf3/window-l6s.sh
journalctl --user -fu strata-window-l6s
```

## Risks known before the run

- **Which source wins in BASE.** A2 now reaches A's turn checkpoint in two places: slot S_A, which in BASE still holds the copied checkpoint, and A's parked conversation in the RAM cache, parked by C. Which one the engine prefers in BASE is what (sib-decidable) measures. If BASE takes the cache, the BASE gate stops the window after ~10 min of outage, and the verdict question becomes a different cell design, not a threshold change.
- **A2 / A3 are thinking off now.** Their replies are content only, with no reasoning. Identity across arms is unaffected, because every arm sends the same requests.

**Launch note (2026-12-05, before any data):** the real run is launched with `WINDOW_S=3600` (outage cap 60 min incl. restore) instead of the 3000 default, so HBASE has ~12 min of slack (dry run: 59 % of the cap, 726 s spare). No decision rule changes. (Round 3, with the 32K full block: 66 % of the cap, 468 s spare before the step deadline.)

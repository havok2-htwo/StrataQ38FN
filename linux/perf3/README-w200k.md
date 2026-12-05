# w200k: production at ~200K context (measurement window)

The owner asked on 2026-12-05: "teste auch mal mit 200k kontext ich brauch die werte für mein system".

This window measures production's engine at about 200,000 prompt tokens. It is a **pure measurement**: there is no A/B comparison and no pass/fail decision on the numbers. The only checks are a global sanity line: MMQ 48 of 48, one engine start with no restart, and no CUDA error.

## Files

| File | Role |
|---|---|
| `window-w200k.sh` | The GPU window. It uses the machinery of window-l6i.sh (itself from window-l6s.sh) unchanged: restore timer, guard service, EXIT trap, guardian, watchdog, power / time / conflict gates, production health and tier fingerprint check, detached start and neutral-symlink launch. |
| `w200k_bench.py` | The scenario. It uses the request helpers of `perf3_bench.py` and the parser / `one_full` of `l6s_giveback_bench.py`, both loaded by path. It talks to 127.0.0.1:8091 only. |
| `w200k_summary.py` | Writes `summary.md`: one table with n, p50, min and max per metric (German labels), memory rows, the sanity line, and notes. |
| `w200k_chain.sh` | Waits until the l6i window and a deploy-l6i that follows it are over and production is loaded and steady, then starts the window unit. |

## The arm

There is one arm, `PROD`. It runs whatever `production.json` points to at run time, either the l6 config or, after deploy-l6i, the l6i config.

- **Exe, args and env** are taken from production unchanged. The config check asserts that `config.json` equals `production.json` except for `log`, `port` 8091 and `STRATA_CONV_TIER_DIR`.
- **Tier dir** is `/media/raid0/strata-kvspill-bench/w200k`. It is fresh at the arm's start and removed on every exit path.
- **Host RAM as production.** The page cache is **not** reclaimed after the load. The l6x windows ran `bench_reclaim` so that their A/B arms started alike; this one-arm window wants absolute values, so the engine sees the GGUF pages in the page cache as production does. `srv_up` logs the page cache charged to the scope ("NOT reclaimed"), and `MemoryMax` is 224G as in production's unit. The dry run checks that the script never writes to the scope's reclaim file.
- **Allowed production** is the config `T16-212q-v31-prod262r-vision-cpu-l6.json` or `...-l6i.json`. The exe must be `strata-212q50-l6-75c2f059` (sha256 c80bb794) or `strata-212q50-l6i-067269c0` (a3dfdecb). `PROD_ANY=1` accepts anything else; it is still recorded.
- **If production.json moves while the window waits for a conflict**, for example because a deploy runs, the prep runs once more on the new production.

## What is measured

All requests use synthetic word text, temperature 0 and thinking off. The prompt key is `w200k<MMDDHHMM>`, so every prompt is new to the engine.

`W_SIZE=198800` gives 456 messages. With production's own template and tokenizer that renders to about **200,100 tokens**; `--self-test` checks that this falls between 198K and 202K.

**Warm-up (`W_WARMUP=1`, default).** After boot, one cold read of a separate ~200K conversation (max_tokens 1) runs untimed. Rep 0's cold read is then not the engine's first 200K read. `W_WARMUP=0` passes `--no-warmup`.

**Engine-line attribution.** A request's own `strata serve: prompt` line is used only when the match is unambiguous:
- the line is inside the request's window and logged after its send;
- its prompt count equals `usage.prompt_tokens`;
- when two lines match, its generated count equals `usage.completion_tokens`.

Otherwise the request has no engine line. `engine_src` says `unknown: ...`, and the HTTP numbers are kept. The bench never falls back to an arbitrary last line.

**Observed path.** Each step records `path` and `path_want`:
- (1) is `cold` when it reused fewer than 1024 tokens and has no give-back or cache line.
- (2) and (3) are `reuse` when the cached prompt was reused, meaning at most 1024 of what was cached was read again.
- The other paths are `reread` (more than about 1K tokens read again from a periodic checkpoint), `restore` (a give-back or cache line), `cold`, or `unknown` (no engine line).

A step on another path than wanted stays in `w200k.json`. The summary lists it under its observed path and leaves it out of that step's medians. An `unknown` step keeps its HTTP values in the medians.

**Per rep (`W_REPS`, default 3), conversation X_r:**
1. **Cold read.** X_r + Q_DEC with max_tokens 1. Recorded: TTFT, wall time, and the engine line `prompt N tokens = R reused + X read in Y ms`, giving read tok/s. The previous conversation (the warm-up, or rep r-1) is parked asynchronously, and that park may overlap the read. Its `conversation cache: parked ... capture=async capture_ms=C wait_ms=W` lines are recorded, from the pause before the send to the end of the read. Then a memory snapshot: VRAM per GPU (nvidia-smi), host MemAvailable and Cached, the engine process's RSS (anon / file / shmem / VmHWM) and the test server cgroup's `memory.current` / `memory.peak`.
2. **Decode at 200K.** The same messages, max_tokens 512. The reply is a word-list continuation; the server has no `ignore_eos`, so the prompt asks for 900 words. Recorded: engine `N generated in X ms` (decode tok/s), MTP `drafts accepted a of b`, and the client rate after the first token.
3. **Warm follow-up.** Adds (2)'s reply and a user message of about 200 tokens. Recorded: TTFT and the engine's reused / read counts.
4. **Return after a foreign request.** First a foreign request of about 2K tokens with its own key, then X_r's chat continued. Recorded: TTFT, the source of the returned state (slot give-back `gave back .. path= copy_ms=`, cache `restored N[ of M] tokens (live|checkpoint)` / `borrowed`, main session, or cold) and the engine prompt line. A return that read more than 1024 tokens gets the path `<source>+reread`. The summary gives each path its own rows.
5. **Slot give-back at 200K.** Uses `l6s_giveback_bench.one_full` unchanged, with D = X_r: A has 160 tokens and thinking off, B has 16 tokens and starts 0.1 s after A's first text. B ends first, so A's slot gives back everything it holds. Recorded: total ms, `copy_ms`, path, moved.

**After the reps:**
6. **Concurrency.** `W_CONC_REPS` (3) runs in which the two most recent 200K conversations, both cached, are continued at the same moment. Each stream gets `W_CONC_TOK` 512 tokens, and the prompt asks for 900 words, so both run to the length limit and the overlap dominates.
   - **Metric.** The metric is the rate inside the overlap window, where both streams emit text (Codex-Astra #23677). The window comes from each stream's text-delta timestamps: overlap = [max(first text), min(last text)]. A stream that only waits for usage / DONE after its last text does not count as streaming. Per stream, the tokens inside the window are its completion tokens times its share of the text in the window, and its rate is those tokens divided by the window. The aggregate is their sum.
   - **INFO.** Each stream's whole-life rate (completion - 1) / (last text - first text), the aggregate over the whole span, and the usage/DONE wait after the last text.
   - **Engine evidence.** These are the `STRATA_SPEC_LANES: lanes ran M ms ..: slot S: W windows, T tokens (R tok/s), ..` lines in the run's window. A line with two or more different slots at T > 0 shows both generating in the same interval. Per slot over those lines, the rate is token-weighted: sum(T) / sum(M), not a median of the lines' rates.
   - **Flags.** A run is flagged when a stream's admission read (its prompt line's read) exceeds 1024 tokens, when a stream's engine line is unknown, or when no lanes line shows two slots. A flagged run is listed but left out of the medians.

## Time

| Setting | Value |
|---|---|
| Outage cap `WINDOW_S` | 2400 s (40 min) including the restore. A real run refuses more (`WINDOW_S_MAX`, fixed). |
| `RESERVE` | 900 s. The abort point is at 25 min and the restore timer at 35 min. |
| Plan | The bench estimates about 456 s: warm-up 58 s, 3 reps of about 100 s, 3 parallel runs of about 29 s, and 10 s. Adding boot 130 s, end 40 s and 5 s gives an arm of about 631 s. With about 4 min for the production stop and restart, the plan is about 14.5 min, which is **37 %** of the cap (limit 80 %). The spare before the abort point is 749 s. At twice the bench estimate the arm (1087 s) still ends before the abort point (1380 s). |
| Time gate | Launched with `EARLIEST_START=09:00 LATEST_END=22:30`. The 23:00 night cut always applies, so the latest start is 21:50. |

## Commands

The window runs through a **neutral symlink**. Other windows and deploys refuse while any process has `window-<x>.sh` or `deploy-<x>.sh` in its command line, and a real run of this window refuses if its own command line carries such a name.

```
# once (the symlink already exists in /run/user/1000/strata-w200k; /run is a tmpfs, so make it again after a reboot)
python3 -c 'import os; d="/run/user/1000/strata-w200k"; os.makedirs(d, exist_ok=True); os.path.lexists(d + "/w200k-go.sh") or os.symlink("/media/raid0/StrataQ38FN/linux/perf3/win" + "dow-w200k.sh", d + "/w200k-go.sh")'

# dry run (checks, config, plan, every self-test; no GPU, no request to 8090 / 8091, no unit armed, no post)
EARLIEST_START=09:00 LATEST_END=22:30 /run/user/1000/strata-w200k/w200k-go.sh --dry-run
/bin/bash /media/raid0/StrataQ38FN/linux/perf3/w200k_chain.sh --dry-run

# CHAINED real run (needs the owner's GPU-window approval): starts the window only after strata-window-l6i and
# strata-deploy-l6i are inactive and production is loaded and steady (see "Chain" below)
systemd-run --user --unit=strata-w200k-chain --collect /bin/bash /media/raid0/StrataQ38FN/linux/perf3/w200k_chain.sh
journalctl --user -fu strata-w200k-chain        # then: journalctl --user -fu strata-window-w200k

# DIRECT real run (only when nothing of l6i is pending any more)
systemctl --user reset-failed strata-window-w200k 2>/dev/null
systemd-run --user --unit=strata-window-w200k --collect -p KillMode=mixed -p TimeoutStopSec=1200 \
  -p Environment=PATH=/usr/local/cuda-13.0/bin:/usr/local/bin:/usr/bin:/bin \
  --setenv=EARLIEST_START=09:00 --setenv=LATEST_END=22:30 /run/user/1000/strata-w200k/w200k-go.sh
```

## Chain

**Do not start `strata-window-w200k` while the l6i window or deploy-l6i is still pending.** A waiting window unit is a `strata-window-*` unit, and deploy-l6i's guard refuses while one is active. That would block the automatic l6i deploy.

`w200k_chain.sh` runs as unit `strata-w200k-chain`. That name matches no peer pattern, so the chain blocks nothing while it waits. Every 30 s, until `GIVEUP` (21:40), it requires all of the following:

1. These units are inactive:
   - `strata-window-l6i` (service and timer), `strata-deploy-l6i`, `l6i-restore.timer`, `l6i-guard.service`;
   - every other `strata-window*`, `strata-deploy*`, `*-restore*` and `*-guard*` unit.
2. The newest `l6i-window-*/summary.md` decides whether a deploy follows. When it holds exactly one `==> decide L6I ...: PASS` line, a deploy is expected: the chain waits for a `deploy-l6i-*.log` newer than `summary.md`, with the deploy unit inactive and the log quiet for 60 s. If no such log appears within 15 min, it goes ahead with a WARN. Without that PASS line, or when the window never stopped production and wrote no summary, no deploy follows.
3. `strata.service` is active, 8090/health reports loaded, and the MainPID has stayed the same for 180 s.

When all three hold, the chain runs the launch line above. The window then repeats every check itself: conflicts, power at 380 W on all GPUs, the time gate, and that every GPU process is production's exe.

## Results

Results go to `linux/results/w200k-window-<ts>/`:
- `summary.md`: the table and the `==> (global)` line;
- `window.log`;
- `PROD/`: `w200k.json` (every request with its engine lines and the memory snapshots), `w200k.txt`, `engine.log`, `server.out`, `gate.json`, `config.json`, `arm.json`, `power.csv`, `power-load.csv`, `marks.txt`, `rss.txt`.

The hub post in thread 12 at the start and the end carries the health line, the sanity line and the key p50 values.

## Limits

The summary's "Grenzen" line states these too.

- The numbers come from one fresh test instance. Host RAM is production-like: the page cache is not reclaimed and MemoryMax matches production. The RAM and SSD conversation cache starts empty, and there is no production traffic.
- An untimed 200K warm-up read runs before the reps. Every cold read may overlap the asynchronous park of the previous conversation; its `capture_ms` / `wait_ms` are in the summary.
- Engine values appear only when the engine line is matched unambiguously. Steps on an unexpected path and flagged parallel runs are listed separately, outside the medians.
- Everything is single-user except (6).
- There are 3 values per metric, so p50 is the median of 3 or fewer.
- TTFT and wall times include HTTP.
- Decode rates depend on the text; a word list is easy for MTP.
- The concurrency tokens inside the overlap window are estimated from each stream's text share. The engine's per-slot rate comes from the lanes lines.
- The production stop empties the roughly 124 GiB RAM conversation cache.

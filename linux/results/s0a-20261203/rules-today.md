# S0a: today's admission and read-yield rules in production (2026-12-03)

Scope: the production server process as it runs since 2026-12-03 04:00 (`strata.service`, perf3 deploy). This
document is read-only: nothing was restarted, edited or requested on port 8090, and no GPU was used.

Sources:
- Server: `/media/raid0/StrataQ38FN/Strata-143-prod` HEAD `07322ee1`, file `serve/server.py` (11,888 lines) and
  `serve/admit_est.py`. Every `server.py:N` below refers to that tree.
- Engine: the deployed binary is `Strata/engine/strata-212q50-p1pace-43299e95`. The commit `43299e95` is not in the
  `Strata-212q50-p1pace` worktree (`git cat-file` fails), so engine citations come from that worktree's HEAD
  `0783b1fc` (`src/program/generate.cpp`, `include/strata/program/read_yield.hpp`). I assume the read-yield code is
  the same in both (**inferred**).
- Effective env: `systemctl --user cat strata.service`. Engine args and env: `linux/configs/production.json`, a
  symlink to `T16-212q-v31-prod262r-vision-cpu-perf3.json`.

Labels: **[code]** = read from source at the cited line. **[env]** = an effective value from the unit or config.
**[measured]** = from a log or journal. **[inferred]** = my reading; it was not checked at runtime.

---

## 0. Effective knob values

| Knob | Source | Effective value | Where it is parsed |
|---|---|---|---|
| STRATA_ADMIT_SHORT_FIRST | server-env.conf | **8192** | server.py:394-414 |
| STRATA_ADMIT_BY_NEW | admit-by-new.conf | **on** | server.py:400 |
| STRATA_ADMIT_MAX_WAIT_S | unset | **45 s** (the default with BY_NEW; 30 s without it) | server.py:403-406 |
| STRATA_ADMIT_EST_BLOCKS | unset | 65536 blocks of 256 tokens | server.py:407-410 |
| STRATA_YIELD_SHORT | read-yield.conf | **8192** | server.py:436 |
| STRATA_YIELD_MIN_LEFT | read-yield.conf | **8192** (set explicitly; the default would be 4 x 8192) | server.py:437 |
| STRATA_YIELDS_MAX | read-yield.conf | **4** per request (only yields to short requests count) | server.py:438, 2950 (`YIELDS_MAX`) |
| STRATA_YIELD_RETRY_S | unset | 2.0 s | server.py:439 |
| STRATA_YIELD_REFUSED_S | unset | 600 s | server.py:445 |
| STRATA_YIELD_BY_EST | perf3.conf | **on** | server.py:470 |
| STRATA_YIELD_EST_GRID | unset | None, so the engine's `--prompt-cache-every` = **8192** is used | server.py:482-483, 2750-2761 |
| est window | engine args | (`--prompt-cache` 12 - 4) x 8192 = **65,536** tokens | server.py:2763-2769 |
| STRATA_READ_RR_Q | unset | **0 = round-robin off** | server.py:508 |
| STRATA_COALESCE_PREFILL | unset | 0 = off | server.py:516 |
| STRATA_PREFIX_DIAG | server-env.conf | 1 (diagnostics only, no effect on order) | n/a |
| max_queue / queue_timeout | not in config | None: no admission limit, no FIFO (batch engine) | server.py:6087-6091 |
| Engine `STRATA_READ_YIELD` | production.json env | 1, so the engine prints `INFO read_yield=1 yield_row=k` | generate.cpp:15702-15703 |
| Engine `STRATA_MSG_CKPT_TAIL` | production.json env | 8192 (used in the server's restore-point guess) | server.py:2811-2818 |
| Engine `--prefill` | args | 512 (prompt chunk) | n/a |
| Engine `--short-read` | default | 64 | generate.cpp:1277 |
| Engine `--prompt-cache` / `--prompt-cache-every` | args | 12 / 8192 | n/a |
| Slots / groups | `parallel` 12; `--batch-groups auto` | 12 slots in **4 pipelined groups of 3** ("--batch-groups auto: 4 groups of 3 slots" in the engine log) | server.py:1573-1594 |
| yield_row k | engine: read_yield::yield_row(piped, 12, 4) | **k = 3**, so the park slots are **2, 5, 8, 11** (b % 3 == 2) | read_yield.hpp:51-54 |

Unit env (verbatim from `systemctl --user cat`):
- admit-by-new.conf: `STRATA_ADMIT_BY_NEW=1`
- perf3.conf: `STRATA_YIELD_BY_EST=1`
- read-yield.conf: `STRATA_YIELD_SHORT=8192`, `STRATA_YIELD_MIN_LEFT=8192`, `STRATA_YIELDS_MAX=4`
- server-env.conf: `STRATA_ADMIT_SHORT_FIRST=8192`, `STRATA_PREFIX_DIAG=1`

---

## 1. Resources and concurrency

**R1. One prompt read at a time** [code]. `self.ctl = threading.Lock()` (server.py:1621) is the engine's control
lines. A request takes it in `_take_control` (server.py:2340) and holds it for these steps: from sending `BGEN`/`GEN`
(server.py:3504 / 3303), through the whole prompt read and the first token, until `BADM` (end of the admission). It
then releases it at server.py:3620. A paused read releases it at server.py:3477. So the engine reads at most one
prompt at any moment. Decoding slots keep decoding meanwhile (engine-side interleave or overlap, out of scope here).

**R2. Slots** [code]. 12 slots, each one request. `pick_slot` (server.py:3805-3822), with `slot_gs = 3 > 1`, picks:
1. A free slot that fills a hole below a busy slot of its own group (`fills_hole`).
2. Otherwise the first free slot in `slot_order = [0,3,6,9, 1,4,7,10, 2,5,8,11]` (server.py:1587).

So top-row slots 2/5/8/11 are handed out last. Prefix affinity is **not** used on the grouped path: the
`agree`/held-prefix code after server.py:3823 runs only when `gs <= 1`.

**R3. No slot free** [code]. A request that holds the lock but finds no free slot **gives the lock back**
(server.py:3424-3426). It waits on `slot_cv` (up to 1 s per poll) and re-enters `_take_control` as
`new=True, unadmitted=True, since=arrived_at` (server.py:3447-3450). It keeps its original arrival time.

**R4. Solo path** [code]. When no slot is busy and `waiting == 0` (server.py:3295), a request runs `GEN` alone with
MTP drafts. If another request arrives while it decodes, it is STOPped (`stop_when=others`, server.py:3355) and goes
on in a slot. Under any real load this path is rare.

**R5. Lock hand-off** [code]. `ctl` is a plain `threading.Lock`, so hand-off is **not FIFO**. An eligible waiter
blocks in `ctl.acquire(timeout=0.5)` (server.py:2418). Ineligible waiters re-check every 0.5 s or on
`slot_cv.notify_all()`. After acquiring, a new request with ADMIT_SHORT_FIRST re-checks that it is still
`_admit_next()` and releases if not (server.py:2419-2428). Each acquisition increments `ctl_epoch` (server.py:2465).

---

## 2. Admission order (new requests)

**A1. Estimate at arrival** [code]. `generate_batched` computes, before waiting:
- `rank` = the estimated new tokens, from `AdmitEstimate.estimate(prompt)` (server.py:3144; admit_est.py:88-93).
  Formula: `rank = len(prompt) - 256 * (leading 256-token blocks whose chained hash is known)`, capped so that
  `rank >= 1`.
- The hashes are entered when a read is **sent**: `note(prompt)` in `admitted()` (server.py:3188). They are also
  entered at a request's end as prompt+output with end=True (elsewhere in generate_batched).
- An LRU keeps 65,536 blocks.
- The estimate does not see the engine's RAM-cache or SSD-tier evictions.

**A2. Short/long class** [code]. `_admit_next` (server.py:2531-2543) runs over waiting entries with `new=True` only.
- Class 0: `e.rank <= 8192` **or** `now - e.arrival >= 45 s` (max-wait).
- Class 1: everything else.
- It picks `min(class, arrival)`. This is two FIFO groups, not a sort by size.
- The journal line, printed when the read is sent, classifies the same way (server.py:3175-3178): `short` (rank <=
  8192), `long, max-wait` (waited >= 45 s), `long`. Format:
  `admit: total N, est. new M (cached ~C), waited W s, short|long[, max-wait], K waiting`.

**A3. Who may take the lock** [code]. `may_go` (server.py:2367-2376) for a **new** entry (`after_epoch=None`):
`go = counted and (_admit_next() is entry)`. So among new requests, exactly the `_admit_next` head may go.

**A4. Interplay with paused reads** [code]. Paused reads (section 4) have `new=False`, so `_admit_next` ignores them.
The new-request head and an eligible paused read **race** for the lock (R5). Neither has priority.

---

## 3. When a running read gives way (BYIELD)

The check runs in `ask()` on the slot path (server.py:3523-3555) and in `give_way()` on the solo path
(server.py:3322-3353).

**When the check runs** [code]: at every `PP` progress line from the engine, and after every 0.5 s with no line from
the engine (`on_quiet`, server.py:2071-2078; heartbeats at server.py:3562-3570). There is **no server-side
minimum run time**: a read may be asked to yield at its first PP line.

**Conditions for sending `BYIELD <target>`** [code]. All of these must hold:
1. No BYIELD is outstanding for this read (`asked is None` / `reserved is None`).
2. No token has been produced yet (solo: `not out`), the request has no image, and no `YIELDNO ... final` has come
   back for this request.
3. `yields < YIELDS_MAX = 4`. Only yields to short requests count (server.py:3471-3472). With RR off, every yield is
   of this kind.
4. `_shorter_waiting(...)` returns True (server.py:2603-2622):
   - **Remaining check.** `left = total - done` from the last `PP` line, if that line's total equals `len(prompt)`.
     Otherwise `left = _entry_new(own)`, which is the prompt minus the longest slot-held prefix. That fallback is used
     before the first PP line of a leg, and whenever a new arrival has reset the shared `self.progress` to None
     (server.py:3122). Require `left >= YIELD_MIN_LEFT = 8192`.
   - **Waiter check.** At least one waiting entry `e` with `not e.rr` and `_entry_new(e) <= YIELD_SHORT = 8192`.
     **Any** waiting entry counts here: a new request, one back from waiting for a slot, or **another paused read**
     whose remaining tokens are <= 8192.
5. A target slot exists (section 5). If none does, nothing is sent and the check repeats at the next PP line or
   quiet tick.

**`_entry_new(e)` with YIELD_BY_EST on** [code] (server.py:2705-2738):
- `slot_new = len(ids) - (the longest slot_held[b] that is a proper prefix of ids)` (server.py:2924-2933).
- If `e.chain` exists and `e.est_gen` is the current engine process, then
  `credit = min(len - 1, e.credit)` and `value = min(slot_new, len - _est_credit(chain, credit, taints))`.
  Otherwise `value = slot_new`.
- `e.credit` = `_est_head(est, len - rank, chain, ids)` at arrival (server.py:3151, 2822-2853). It equals the full
  estimated head if that head ends exactly at the end of a finished sequence (`at_end`). Otherwise it is
  `max(p, g)`:
  - `p` = the deepest known restore point (turn boundary, message tail <= 8192 with a prefix >= 8192, or the
    system-prompt end >= 2048 for reads from token 0) that the prompt starts with;
  - `g` = `head - 8192`, credited only if the longest noted sequence through the head ends within 65,536 tokens
    after `head - 8192`.
- `_est_credit` (server.py:2858-2869) cuts the credit to a running, paused or aborted read's own head when the prompt
  shares that read's first block past its head. This guards against the #89 effect: a read is noted when it is sent,
  not when it is cached.
- Paused reads re-enter with `chain=None` (server.py:3481), so only `slot_new` counts for them.
- **Two different measures for "short".** Admission order uses `rank` (raw block estimate, A2). The give-way and
  burst rules use `_entry_new` (checkpoint-rounded, cut, and never above the slot count). A request can be "short"
  for admission and "long" for the give-way.

**Engine side: when the BYIELD is taken** [code], in generate.cpp:20816-20960 and read_yield.hpp:39-46:
- **Arming** (`yield_arm`, :20816). The engine refuses with `YIELDNO <slot> final` for an image, a slot that is not
  top-row, CKPT_REREAD, or a cache-slot loan. It refuses with `YIELDNO <slot> later` if the slot is decoding, or if
  it is not the admission slot and already holds another paused read.
- **Position** (`pos_ok`). The read stops at the next prompt-chunk boundary `q` of the current segment `[a0,b0)`
  such that:
  - `q > a0` (never within a segment's first chunk);
  - `(q - a0) % chunk == 0`;
  - `b0 - q > max(chunk, short_read = 64)`.

  Segments are bounded by the read's checkpoint cuts (turn, message and periodic checkpoints).
- **Park** (`park_yield`, :20870). The slot's previous conversation is parked to the cache, `[0,q)` is copied into
  the target slot (`partial=true`), and the engine prints `YIELDED <slot> <q>` and `DONE ... cancel`. Engine log:
  `the prompt read gives way at q of n tokens; slot s holds it (copied in Z ms, STRATA_READ_YIELD)` (:20937).
- **Copy failure.** If the copy fails, the read continues from q and the engine prints `YIELDNO ... later` (:20931-20958).

**Server reaction to `YIELDNO`** [code] (server.py:2133-2144, 3525-3533):
- `later`: the slot is marked refused for 600 s (`_yield_park_pick` skips it), and the read may ask again after
  YIELD_RETRY_S = 2 s.
- `final`: never again for this request.
- An admission into a slot clears its refused mark (server.py:3781).

---

## 4. What a paused read does, and resume order

**P1. Bookkeeping at the pause** [code] (server.py:3458-3487):
- `slot_held[park] = prompt[:q]`.
- `yields += 1`, then the lock is released.
- `epoch = ctl_epoch` is recorded.
- It re-enters `_take_control(len(prompt), after_epoch=epoch, ids=prompt, rr=False)`. That gives it
  `new=False`, `since=None`, so its **arrival = the pause time**, and `chain=None`.

**P2. Paused-read `may_go`** [code] (server.py:2367-2376). All of these must hold:
- `ctl_epoch > after_epoch` (someone else has taken the lock since the pause) **or** `waiting <= 1`;
- **and** not (`_short_waiting_besides(me)` and `now - pause_time < 45 s`) (server.py:2624-2630). In words: while
  any other waiting entry (not `rr`) has `_entry_new <= 8192`, the paused read stays back, at most 45 s from its
  pause. This is the burst rule: every short request waiting goes first, including ones that arrive during those
  45 s;
- RR's `_rr_held_back` does not apply (RR off), and ADMIT_SHORT_FIRST does not apply (`new=False`).

**P3. Resume order** [code + inferred]:
- There is **no explicit order** among several paused reads, or between paused reads and the new-request head
  (a long one once the shorts are gone). All eligible entries race for `ctl` (R5).
- A paused read gets **no priority** over a later-arriving long request. The new long head may win the race. The
  paused read then waits for that whole read, and that read gives way to the paused one only if the paused one has
  <= 8192 tokens left (condition 4 above).
- **[inferred]** Under contention the effective order is roughly random among eligible waiters, with a bias towards
  threads already blocked in `acquire`.

**P4. Resume** [code]. `BGEN <slot> ... yslot=<park>` (server.py:3491-3494), sent when the park differs from the
admission slot. The engine pins the parked part (`read_yield::pin_slot`, read_yield.hpp:72-81), copies it back into
the admission slot, and reads on from q on the same chunk grid. The read may yield again, into the **same** park
(`target = park if park is not None`, server.py:3544), until `yields == 4`.

**P5. End of the read** [code]. When the read finishes (`BADM`, break at server.py:3618-3619) or the request ends,
`free_park()` (server.py:3232-3240) sends `BDROP <park> <q>` and frees the park slot. The engine drops the part only
if it is still there with exactly q tokens; after a normal resume it is a no-op. An own-slot part goes the same way:
`drop_part` at server.py:3217-3230.

---

## 5. Park slot choice, and how many reads can be parked

**K1. Target slot for the BYIELD** [code] (`_yield_park_pick`, server.py:2953-2965):
- **Slot path:** the read's own admission slot if it is top-row (slot % 3 == 2). Otherwise its existing `park`.
  Otherwise a **free top-row slot** that the engine has not refused within the last 600 s, chosen by
  `min((slot_held non-empty, slot_used))`: an empty one first, then the one used longest ago. The chosen park is
  marked busy and claimed at once (server.py:3544-3548), so it is reserved while the read is paused and for the rest
  of its read.
- **Solo path:** the same pick with `own=None`, so a free top-row slot is always used (server.py:3345-3349). On
  `YIELDED`, that slot becomes the park, and an admission slot is picked with `pick_slot` **before** the lock is
  released (server.py:3405-3420).

**K2. Slots a paused read holds** [code + inferred]:
- **Two slots:** its admission slot (claimed, idle, not decoding) **plus** its top-row park.
- **One slot,** if its admission slot is itself top-row. Since `slot_order` hands out top-row slots last, this
  happens only when 8+ slots are busy.
- Both stay busy until the read finishes (P5). The admission slot is then used for decoding.

**K3. Maximum number of parked reads** [inferred from K1/K2]:
- **<= 4**, the number of top-row slots. Each paused read holds a distinct top-row slot (its park or its own slot),
  and the engine refuses a second paused read in a slot (`the slot holds another read that gave way`).
- In practice, fewer. Each parked read typically also takes a non-top-row slot from the 8 lower rows, which decoding
  requests need too. A yield also needs **a free top-row slot at the moment of asking**. Top-row slots are what
  `pick_slot` hands out last to decoders, so at high occupancy (>= 9 busy) no park is free and **no yield happens**.
- The short request it yields to also needs a free slot. If there is none, it gives the lock back (R3), and the long
  read may resume after the epoch moves.

**K4. YIELDS_MAX** [code]: at most 4 pauses per request. After that its read runs to the end, however many short
requests wait.

---

## 6. Features that are off today, and should be off in the simulator

| Feature | Status | Code |
|---|---|---|
| RR (STRATA_READ_RR_Q) | **off** (0). `rr_check` returns None, `_rr_held_back` is never called, `rr` is always False | server.py:508, 3270-3279, 2372 |
| COALESCE_PREFILL | off | server.py:516 |
| `max_queue` / queue deadline | none | n/a |
| The #656 fallback (`any(e[0]*2 <= plen)`) | **not used**: YIELD_SHORT > 0 and the engine says read_yield=1 | server.py:2615-2616 |
| Images | an image request with an engine without per-slot M-RoPE runs alone. Prod has `STRATA_MROPE_SLOTS=1`, so it runs in slots; images never yield (`YIELDNO final`) | n/a |

---

## 7. Measured today in production [measured]

Source: `journalctl --user -u strata.service --since 2026-12-03 04:00`, read at 08:04.
- **164 `admit:` lines**: 141 `short`, 23 `long`, 0 `max-wait`.
- **Every one says `0 waiting`.** Example: `2026-12-03T04:00:14 ... admit: total 56192, est. new 56192 (cached ~0),
  waited 0.0 s, long, 0 waiting`.
- **0 `[strata] read yield:` lines.**

So at today's arrival rate (x1) the yield machinery never fired after the deploy. Every read ran alone on the
control lines. The 2,658 `gives way at` lines in `Strata/strata-unsloth-ud-iq4_xs.log` are from earlier
windows and tests. The last three show copy times of 71.8 / 882.2 / 723.7 ms for parks at 12,288 / 92,619 / 111,563
of 148,495 tokens into slot 11. Switch costs are task (a), not covered here.

---

## 8. Simulator spec (reproduces the rules above)

State:
- 12 slots (`busy`, `held_prefix`, `used_at`); top row T = {2, 5, 8, 11}.
- One lock `ctl` with `ctl_epoch`.
- A waiting set W of entries `{id, kind: new|paused|unadmitted, arrival, rank, new_tok, ids_len, after_epoch}`.
- Per request: `yields`, `park`, `own_slot`, `remaining`.

```
on_arrival(r):  r.rank = est_new(r); r.new_tok = entry_new(r)       # A1, 3
                W.add(new entry, arrival=now)
eligible(e):
  new/unadmitted:  e is argmin over new entries of (0 if rank<=8192 or now-arrival>=45 else 1, arrival)
  paused:          (ctl_epoch > e.after_epoch or |W| <= 1) and
                   not (now - e.pause_time < 45 and any(x != e and x.new_tok <= 8192 for x in W))
when ctl free:   pick one eligible entry (tie rule: see S3); ctl_epoch += 1
  new: need a free slot = pick_slot (hole-fill, then order 0,3,6,9,1,4,7,10,2,5,8,11)
       none -> release ctl, wait for a slot, re-enter as unadmitted (keeps arrival)
  read prompt (new_tok tokens; paused: remaining) holding ctl; slot idle (not decoding) while reading
  at each check tick (each PP / 0.5 s):
    if yields < 4 and remaining >= 8192 and any(x.new_tok <= 8192 for x in W)
       and (own_slot in T or park or a free top-row slot exists):
         target = own_slot if own_slot in T else (park or free top-row slot, LRU/empty first); mark busy
         engine stops at the next chunk boundary q (512-token grid of the current segment; q > segment start;
           segment rest > 512) -> switch cost C_park(q)
         yields += 1; release ctl; W.add(paused, pause_time=now, after_epoch=ctl_epoch, new_tok=remaining)
  on resume: switch cost C_resume(q) (copy back from park + the engine's per-admission costs)
  end of read: free park; first token; release ctl; decode in own_slot
```

**Simplifications a simulator has to make. List each one in the results.**
- **S1. New-token count.** `new_tok` is the true number of uncached tokens. Production ranks by an estimate:
  `rank` (256-token blocks, no eviction knowledge), and `_entry_new` with checkpoint rounding (8192 grid, 65,536
  window), restore points, and taints. The two measures can disagree (section 3), and the estimate can be wrong in
  both directions (RAM-cache eviction, SSD tier, a restart). Option: model `rank` and `entry_new` as two separate
  fields.
- **S2. Check timing.** In production the check is discrete: at PP lines and every 0.5 s, plus the delay until the
  next chunk boundary that passes `pos_ok`, which is never inside a segment's first chunk and never within
  max(512, 64) tokens of a segment end. A simulator usually takes the yield at once, or after one chunk.
  Segment/cut positions (turn boundary, message tail, and the periodic 8192 checkpoints) are usually ignored.
- **S3. Lock hand-off.** In production it is a non-FIFO race with up to 0.5 s polling latency, both between paused
  reads and between a paused read and the new long head. The simulator needs a rule: FIFO by
  (arrival or pause time), random, or "paused first". The worst case (new long first) should be a sensitivity case.
  The idle gap per hand-off is 0 to 0.5 s; I assume it is about 0 for waiters already blocked in `acquire`.
- **S4. `self.progress` reset** (server.py:3122). A new arrival sets the shared progress to None. Until the next PP
  line, `left` is then computed from `_entry_new(own)`: the full new tokens on a first leg, the remaining-at-pause on
  a resumed leg. That overstates `left`, which can allow a yield with < 8192 actually left. Simulator: use the true
  remaining.
- **S5. Paused reads count as short.** A paused read with <= 8192 remaining counts as a short waiter, both for
  another read's give-way and for the burst rule. Keep this (it is cheap to model), or document leaving it out.
- **S6. YIELDNO.** Refusals (`later`: 600 s exclusion of that park slot and a 2 s retry; `final`: never again for
  the request) and copy failures. Usually assumed never to happen. They happened in bulk on 2026-11-30 to 12-02,
  1,059 refusals per the comment at server.py:440-444, before BDROP.
- **S7. Cancellations and BDROP.** Usually not modelled: a cancelled paused read frees its park and slot at once.
- **S8. Solo path.** Not modelled: alone means slot 0 plus drafts, a different decode speed.
- **S9. Decode during reads.** Not modelled here: interleave or overlap, pipeline drain on every park and resume.
  This belongs to the switch-cost model of task (a). The admission slot of a paused read is idle but counted busy.
- **S10. Images and vision.** Ignored.
- **S11. Slot affinity.** Prefix affinity is not used on the grouped path (R2). The RAM conversation cache and SSD
  tier decide `new_tok`, not the slot. Model `new_tok` from the trace and pick slots by `slot_order` with the hole
  rule.
- **S12. After_epoch.** Model it exactly. It is what stops a paused read from re-taking the lock before the short
  request it yielded to has started.
- **S13. Max-wait.** A long new request becomes class 0 after 45 s from its **first arrival**, kept across slot
  waits. A paused read's burst hold-off is also 45 s, but from its **latest pause**.

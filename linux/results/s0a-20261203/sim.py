#!/usr/bin/env python3
"""S0a discrete-event simulator: one prefill pipeline + 12 decode slots, replaying the production admit stream.

Own code (stdlib only, deterministic). Question: at which load multiple K does an engine rebuild (P3/P4: reads in
place, switches without park copy / drain / device sync) pay off versus server-only scheduling?

usage:  sim.py run   [--jobs N]          -> sim-results.json + sim-results.md (all runs, multiprocessing)
        sim.py one POLICY VARIANT K [BASESCALE]   -> one run, JSON to stdout

=============================================================================================================
ASSUMPTIONS (M = measured, with source; I = inferred / modelling choice)
=============================================================================================================
Arrivals
 A1 (M) Requests = rows of admits.csv (journal "[strata] admit:" lines, Strata-143-prod/serve/server.py:3177) in the
    x1 window 2026-11-26 00:00 .. 2026-12-03 00:00 CET (7 days, ~142k requests). Arrival = epoch_s - waited_s
    (1 s journal resolution). Work = est_new new tokens, read from position `cached`.
 A2 (I) Load multiple K, variant "compress": arrival times divided by K (overstates bursts by K).
        Variant "superpose": K copies of the 7-day stream, copy j shifted by j*7d/K (wrapped), same 7-day span.
 A3 (I) est_new is taken as the true number of uncached tokens (rules-today.md S1).
Pipeline (one prompt read at a time, server lock ctl, server.py:1621), times are wall time under prod load
 P1 (M) Fit of 339,163 engine lines "strata serve: prompt T tokens = R reused + N read in X ms" (prod engine
    strata-212q50-8b46bbdf, 2026-11-09..12-02; sim/fit_serve.py, sim/serve-lines-8b46.txt):
      per-token time  t(pos) = 190 us + 0.6 us * pos/1000      (pos = absolute prompt position)
      fixed admission overhead per request (BGEN..first token): base(c) = 230 ms if c == 0 else 380 + 1.4*c/1000 ms,
      x0.7 for reads of <= 64 new tokens (short_read path).  Checks: 16-32K cold p50 4.75 s (model 4.8 s),
      0-64 tok @131K+ reused 471 ms (model 445), 512-2048 @65-131K 777 ms (model 820).
      This is ~5.0-5.2k tok/s near pos 0 and ~4.4k avg for 165K cold reads; consistent with solo 5.3-5.4k at
      long context times x_r ~0.7-0.77 (PLAN-P3P4-engine.md:68,124).
 P2 (I) Decode beside the read lowers read speed: t(pos) is multiplied by g = 1 + 0.05*max(0, n_dec - 3), n_dec =
    decoding slots at leg start (P1 already contains prod's typical decode load, taken as ~3 streams).
    g is fixed per read leg.
 P3 (I) The fixed overhead (base) is paid once per request (first leg). A resumed leg pays only the switch cost.
Switch costs (switch-costs.md, prod engine 8b46bbdf medians; p90 is ~+200 ms higher -> these are lower-ish)
 C1 (M) Copy-park engine (TODAY, SRV-SRPT): park  Tp = 12.7 + 10 + 62*min(q//8192,12) + 0.7*q/1000 ms
                                            resume Tr = 24.5 + 114 + 0.89*q/1000 ms    (q = absolute prefix)
 C2 (I) P4-PLAN: reads in place, switch = drain only: Tp = 12.7 ms, Tr = 24.5 ms.  P4-NODRAIN: 0.
 C3 (I) FAIR-4x25: processor sharing among <= 4 reads with no switch cost and no throughput gain
    (4 parallel 60K reads 5651-5742 vs 5320-5445 tok/s single, PLAN:68 -> ignored, +5 %).
 C4 (I, code) Every switch is a full stall of all decoding slots for Tp / Tr (generate.cpp 16095-16126,
    20870-20942; switch-costs.md sec. 4). Drains counted as full stall (upper bound for P4).
 C5 (I) A preempted read stops at the next 512-token chunk boundary of its current leg, at least 1 chunk into the
    leg (TODAY/SRV; pos_ok, read_yield.hpp:39-46) or 32 chunks (P4 minimum quantum), and only if > 512 tokens
    would remain. Checkpoint-segment positions are ignored (rules S2).
Slots / decode
 D1 (M/I) 12 slots, admission order 0,3,6,9,1,4,7,10,2,5,8,11 (server.py:1587; hole rule ignored). A request holds
    its slot from its first read leg to its decode end. A paused read in TODAY/SRV also holds a top-row park slot
    (2/5/8/11) unless its own slot is top-row (rules K1/K2). P4/FAIR need no park slot (optimistic for P4: read
    places are not tied to free top-row slots).
 D2 (M) Output tokens: empirical distribution of "N generated" (N > 1, 98,114 solo-path lines of the same log;
    p50 117, mean 272), assigned deterministically per request by index hash. (I: batch requests assumed alike.)
 D3 (M/I) Per-stream decode rate r(n) = min(140, 335*(n/4)^0.41 / n) tok/s (bench 4 streams 83.7, 8 streams 55.5,
    switch-costs.md sec. 4; solo ~143 p50 from the serve lines). While the pipeline reads, decode runs at x_d=0.5
    (PLAN:124): duration = out / (r(n) * (1 - 0.5*u)), u = pipeline busy fraction over the last ~60 s.
    Rate fixed at decode start. Switch stalls delay every running decode by the stall time.
 D4 (I) Worst decode token gap = max over switches of (stall + 1/(0.5*r(n_dec))). Gaps from the per-admission
    overhead (common to all policies) are not counted.
Policies
 TODAY     rules-today.md: one read; new requests in 2 FIFO classes (est_new <= 8192 or waited >= 45 s first);
           BYIELD when yields < 4, left >= 8192, any waiter with new <= 8192 (incl. paused reads, S5), a park
           slot free; paused read re-eligible after another lock take (or <= 1 waiting), held back up to 45 s
           after its pause while another short waits. Lock race (S3): FIFO by key time (arrival / pause time);
           sensitivity TODAY-PF = paused reads first.  A new head without a free slot counts as a lock take.
           YIELDNO, cancellations, images, solo path, progress-reset quirk: not modelled (S4, S6-S8, S10).
 SRV-SRPT  server-only, today's engine: aged (>= 45 s since arrival) first by arrival, else shortest remaining;
           preempt when a startable waiter has remaining <= 0.5 x current remaining (current >= 8192 left), or an
           aged waiter while the current one is not aged; park slot needed; max 16 yields per request; a new
           request needs a free slot besides the park.
 SRV-P4RULE the planned P4 rule (<= 4 read places, 32-chunk minimum, aging, SRPT, max 64) on TODAY's engine:
           copy costs C1 and a top-row park slot per paused read. P4-PLAN minus SRV-P4RULE = pure engine gain.
 P4-PLAN   as SRV-SRPT but <= 4 read places (started, unfinished reads), no park slot, minimum 32 chunks
           (16,384 tok) per leg before a switch, max 64 switches, cost C2.  P4-NODRAIN: same, cost 0.
 FAIR-4x25 <= 4 reads in parallel, each 1/n of the pipeline, admission in TODAY's class order.
Metrics: latency = arrival -> read end (first token); classes short (< 8192 new) / long (>= 8192).
=============================================================================================================
"""
import sys, os, json, heapq, math, csv, datetime as dt

HERE = os.path.dirname(os.path.abspath(__file__))
T0, T1 = 1795647600, 1796252400          # 2026-11-26 00:00 .. 2026-12-03 00:00 CET
SPAN = T1 - T0
TOP = (2, 5, 8, 11)
ORDER = (0, 3, 6, 9, 1, 4, 7, 10, 2, 5, 8, 11)
A_US, B_US = 190e-6, 0.6e-9              # per-token time: A + B*pos  (s)
CH = 512
SHORT = 8192


def base_s(cached, new):
    b = 0.230 if cached == 0 else 0.380 + 1.4e-3 * cached / 1000
    return b * (0.7 if new <= 64 else 1.0)


def tfor(p0, n, g):  # time to read n tokens starting at absolute pos p0
    return g * (A_US * n + B_US * (p0 * n + n * n / 2.0))


def nfor(p0, dt_, g):  # tokens read in dt_ seconds from pos p0
    if dt_ <= 0: return 0.0
    a = A_US + B_US * p0
    return (-a + math.sqrt(a * a + 2 * B_US * dt_ / g)) / B_US


def gfac(ndec):
    return 1.0 + 0.05 * max(0, ndec - 3)


def rdec(n):
    n = max(1, n)
    return min(140.0, 335.0 * (n / 4.0) ** 0.41 / n)


def cost_copy_park(q):
    return (12.7 + 10 + 62 * min(q // 8192, 12) + 0.7 * q / 1000) / 1000


def cost_copy_resume(q):
    return (24.5 + 114 + 0.89 * q / 1000) / 1000


def load_stream():
    reqs = []
    with open(os.path.join(HERE, 'admits.csv')) as f:
        for r in csv.DictReader(f):
            e = int(r['epoch_s'])
            if T0 <= e < T1 + 600:
                a = e - float(r['waited_s'])
                if T0 <= a < T1:
                    reqs.append((a - T0, int(r['est_new']), int(r['cached'])))
    reqs.sort()
    outs = [int(x) for x in open(os.path.join(HERE, 'sim', 'out-tokens.txt'))]
    return reqs, outs


def make_arrivals(reqs, variant, K):
    if variant == 'compress':
        return [(a / K, n, c, i) for i, (a, n, c) in enumerate(reqs)]
    arr = []
    for j in range(K):
        off = j * SPAN / K
        for i, (a, n, c) in enumerate(reqs):
            arr.append(((a + off) % SPAN, n, c, i))
    arr.sort()
    return arr


class Req:
    __slots__ = ('id', 'arr', 'new', 'cached', 'out', 'done', 'yields', 'slot', 'park', 'pause_t', 'after_epoch',
                 'started', 'paused', 'end', 'adm', 'nsw', 'swcost', 'first', 'work', 'g', 'short')

    def __init__(s, i, arr, new, cached, out):
        s.id, s.arr, s.new, s.cached, s.out = i, arr, max(1, new), cached, out
        s.done = 0; s.yields = 0; s.slot = None; s.park = None; s.pause_t = 0.0; s.after_epoch = 0
        s.started = False; s.paused = False; s.end = None; s.adm = None; s.nsw = 0; s.swcost = 0.0; s.first = True
        s.work = 0.0; s.g = 1.0; s.short = s.new < SHORT

    def rem(s):
        return s.new - s.done


def pct(v, p):
    if not v: return None
    v = sorted(v)
    return v[min(len(v) - 1, int(math.ceil(p * len(v))) - 1)]


class Sim:
    def __init__(s, policy, arrivals, outs, base_scale=1.0):
        s.pol = policy
        s.cf = CFG.get(policy, {})
        s.base_scale = base_scale
        s.reqs = [Req(k, a, n, c, outs[(i * 2654435761 + k * 40503) % len(outs)])
                  for k, (a, n, c, i) in enumerate(arrivals)]
        s.ev = []; s.seq = 0
        s.dec = []                 # decode ends in decode-virtual time
        s.S = 0.0                  # cumulative stall (decode clock = t - S)
        s.t = 0.0
        s.free = set(range(12))
        s.ndec = 0
        s.state = 'idle'           # idle | leg | busy
        s.cur = None; s.curinfo = None; s.ver = 0; s.pending = False
        s.epoch = 0
        # waiting structures
        s.wshort = []; s.wlong = []   # (arr, id) new requests, TODAY/FAIR order
        s.srpt = []; s.warr = []      # SRV/P4: (rem, arr, id), (arr, id)
        s.nwait_new = 0; s.nwait_short = 0
        s.paused = []
        s.active = []                 # FAIR
        # metrics
        s.stall_wall = 0.0; s.stall_slot = 0.0; s.worst_gap = 0.0; s.nswitch = 0; s.swcost_tot = 0.0
        s.busy_t = 0.0; s.busy_since = None; s.u_ewma = 0.0; s.u_last = 0.0
        s.maxq = 0
        s.acc_dec = s.acc_busy_slots = s.acc_nofree = s.acc_idlewait = 0.0
        for r in s.reqs:
            s.push(r.arr, 'arr', r)

    # ---------------------------------------------------------------- plumbing
    def push(s, t, kind, x):
        s.seq += 1
        heapq.heappush(s.ev, (t, s.seq, kind, x))

    def set_busy(s, b):
        if b and s.busy_since is None: s.busy_since = s.t
        if not b and s.busy_since is not None:
            s.busy_t += s.t - s.busy_since; s.busy_since = None

    def util(s):
        # busy fraction over the last ~60 s (EWMA updated lazily)
        dt_ = s.t - s.u_last
        if dt_ > 0:
            b = 1.0 if s.state != 'idle' else 0.0
            w = math.exp(-dt_ / 60.0)
            s.u_ewma = s.u_ewma * w + b * (1 - w)
            s.u_last = s.t
        return s.u_ewma

    def stall(s, T):
        if T <= 0: return
        s.stall_wall += T; s.stall_slot += T * s.ndec; s.S += T
        if s.ndec > 0:
            s.worst_gap = max(s.worst_gap, T + 1.0 / (0.5 * rdec(s.ndec)))

    def take_slot(s):
        for b in ORDER:
            if b in s.free:
                s.free.discard(b); return b
        return None

    def free_top(s):
        for b in TOP:
            if b in s.free: return b
        return None

    def nfree(s):
        return len(s.free)

    # ---------------------------------------------------------------- waiting sets
    def add_wait(s, r):
        s.nwait_new += 1
        if r.short: s.nwait_short += 1
        if s.pol in ('TODAY', 'TODAY-PF', 'FAIR-4x25'):
            heapq.heappush(s.wshort if r.new <= SHORT else s.wlong, (r.arr, r.id))
        else:
            heapq.heappush(s.srpt, (r.new, r.arr, r.id))
            heapq.heappush(s.warr, (r.arr, r.id))
            s.push(r.arr + 45.0, 'wake', None)
        s.maxq = max(s.maxq, s.nwait_new + len(s.paused))

    def mark_started(s, r):
        r.started = True; r.adm = s.t
        s.nwait_new -= 1
        if r.short: s.nwait_short -= 1

    def clean(s, h, idx):
        while h and s.reqs[h[0][idx]].started: heapq.heappop(h)

    def today_head(s):
        s.clean(s.wshort, 1); s.clean(s.wlong, 1)
        cand = []
        if s.wshort: cand.append(s.wshort[0])
        if s.wlong and s.t - s.wlong[0][0] >= 45.0: cand.append(s.wlong[0])
        if cand: return s.reqs[min(cand)[1]]
        if s.wlong: return s.reqs[s.wlong[0][1]]
        return None

    def srpt_head(s):
        s.clean(s.srpt, 2); s.clean(s.warr, 1)
        if s.warr and s.t - s.warr[0][0] >= 45.0: return s.reqs[s.warr[0][1]], True
        if s.srpt: return s.reqs[s.srpt[0][2]], False
        return None, False

    # ---------------------------------------------------------------- legs
    def start_leg(s, r):
        s.epoch += 1
        s.state = 'leg'; s.set_busy(True); s.util()
        t = s.t
        if r.paused:
            r.paused = False
            s.paused.remove(r)
            Tr = s.resume_cost(r)
            s.stall(Tr); r.swcost += Tr; s.swcost_tot += Tr
            t += Tr
        else:
            s.mark_started(r)
            r.slot = s.take_slot()
        g = gfac(s.ndec)
        if r.first:
            r.first = False
            t += base_s(r.cached, r.new) * s.base_scale
        s.ver += 1; s.cur = r; s.pending = False
        s.curinfo = (t, r.done, g)      # token reading starts at t from r.done
        tend = t + tfor(r.cached + r.done, r.rem(), g)
        s.push(tend, 'legend', (s.ver, r))

    def resume_cost(s, r):
        q = r.cached + r.done
        if s.cf['cost'] == 'drain': return 0.0245
        if s.cf['cost'] == 'zero': return 0.0
        return cost_copy_resume(q)

    def park_cost(s, r):
        q = r.cached + r.done
        if s.cf['cost'] == 'drain': return 0.0127
        if s.cf['cost'] == 'zero': return 0.0
        return cost_copy_park(q)

    def cur_done_now(s):
        t0, d0, g = s.curinfo
        r = s.cur
        if s.t <= t0: return d0
        return d0 + nfor(r.cached + d0, s.t - t0, g)

    def preempt(s, minq):
        """Schedule the stop of the current leg at the next legal chunk boundary. Returns False if none."""
        r = s.cur; t0, d0, g = s.curinfo
        d = s.cur_done_now()
        k = max(minq, int(math.ceil((d - d0) / CH)) if d > d0 else 1)
        k = max(k, 1)
        bnd = d0 + k * CH
        if r.new - bnd <= CH: return False
        tp = t0 + tfor(r.cached + d0, bnd - d0, g)
        s.pending = True
        s.push(tp, 'park', (s.ver, r, bnd))
        return True

    # ---------------------------------------------------------------- policy: TODAY
    def today_short_waiter(s, excl=None):
        if s.nwait_short > 0: return True
        return any(p is not excl and p.rem() <= SHORT for p in s.paused)

    def today_pick(s):
        head = s.today_head()
        cands = []
        if head is not None:
            if s.free:
                cands.append((head.arr, 1, head))
            else:
                s.epoch += 1      # head takes the lock, finds no slot, releases (R3)
        nw = s.nwait_new + len(s.paused)
        for p in s.paused:
            ok = s.epoch > p.after_epoch or nw <= 1
            if ok and s.t - p.pause_t < 45.0 and s.today_short_waiter(excl=p): ok = False
            if ok: cands.append((p.pause_t, 0, p))
        if not cands: return None
        if s.pol == 'TODAY-PF':
            cands.sort(key=lambda x: (x[1], x[0], x[2].id))
        else:
            cands.sort(key=lambda x: (x[0], x[2].id))
        return cands[0][2]

    def today_check(s):
        r = s.cur
        if r.yields >= 4: return
        if r.new - s.cur_done_now() < SHORT: return
        if not s.today_short_waiter(excl=r): return
        tgt = s.park_target(r)
        if tgt is None: return
        if s.preempt(1):
            if r.park is None and r.slot not in TOP:
                r.park = tgt; s.free.discard(tgt)

    def park_target(s, r):
        if r.slot in TOP: return r.slot
        if r.park is not None: return r.park
        return s.free_top()

    # ---------------------------------------------------------------- policy: SRV-SRPT / P4
    def srpt_pick(s):
        head, aged = s.srpt_head()
        cf = s.cf
        cands = []
        if head is not None and s.free:
            if cf['places'] is None or len(s.paused) < cf['places']:
                cands.append(head)
        best = None
        for p in s.paused:
            if s.t - p.arr >= 45.0:
                if best is None or p.arr < best.arr: best = p
        agedc = [c for c in cands if s.t - c.arr >= 45.0] + ([best] if best is not None else [])
        if agedc:
            return min(agedc, key=lambda x: (x.arr, x.id))
        allc = cands + s.paused
        if not allc: return None
        return min(allc, key=lambda x: (x.rem(), x.arr, x.id))

    def srpt_check(s):
        r = s.cur
        cf = s.cf
        if r.yields >= cf['maxy']: return
        left = r.new - s.cur_done_now()
        cur_aged = s.t - r.arr >= 45.0
        head, aged = s.srpt_head()
        needpark = cf['park'] and r.park is None and r.slot not in TOP
        trigger = None
        if head is not None:
            room = (len(s.paused) + 1 < cf['places']) if cf['places'] is not None else True
            need = 2 if needpark else 1          # park slot + admission slot for the new read
            if room and len(s.free) >= need:
                if aged and not cur_aged: trigger = head
                elif head.rem() <= 0.5 * left and left >= SHORT: trigger = head
        for p in s.paused:
            if trigger: break
            if (s.t - p.arr >= 45.0 and not cur_aged) or (p.rem() <= 0.5 * left and left >= SHORT):
                trigger = p
        if trigger is None: return
        if cf['park']:
            tgt = s.park_target(r)
            if tgt is None: return
            if s.preempt(cf['minq']):
                if r.park is None and r.slot not in TOP:
                    r.park = tgt; s.free.discard(tgt)
        else:
            s.preempt(cf['minq'])

    # ---------------------------------------------------------------- policy: FAIR
    def fair_advance(s):
        n = len(s.active)
        if n == 0: return
        dt_ = s.t - s.fair_t
        if dt_ > 0:
            for r in s.active: r.work -= dt_ / n
        s.fair_t = s.t

    def fair_resched(s):
        s.ver += 1
        n = len(s.active)
        if n == 0:
            s.state = 'idle'; s.set_busy(False); return
        s.state = 'leg'; s.set_busy(True)
        r = min(s.active, key=lambda x: (x.work, x.id))
        s.push(s.t + max(0.0, r.work) * n, 'fairend', (s.ver, r))

    def fair_fill(s):
        changed = False
        while len(s.active) < 4 and s.free:
            head = s.today_head()
            if head is None: break
            s.mark_started(head)
            head.slot = s.take_slot()
            g = gfac(s.ndec)
            head.work = base_s(head.cached, head.new) * s.base_scale + tfor(head.cached, head.new, g)
            s.active.append(head); changed = True
        return changed

    # ---------------------------------------------------------------- decode
    def start_decode(s, r):
        s.ndec += 1
        u = s.util()
        dur = r.out / (rdec(s.ndec) * (1 - 0.5 * u))
        heapq.heappush(s.dec, (s.t - s.S + dur, r.id))

    def end_decode(s, r):
        s.ndec -= 1
        s.free.add(r.slot)

    # ---------------------------------------------------------------- main loop
    def run(s):
        fair = s.pol == 'FAIR-4x25'
        s.fair_t = 0.0
        while s.ev or s.dec:
            te = s.ev[0][0] if s.ev else float('inf')
            td = (s.dec[0][0] + s.S) if s.dec else float('inf')
            tn = min(td, te)
            if tn > s.t:
                d_ = tn - s.t
                s.acc_dec += s.ndec * d_; s.acc_busy_slots += (12 - len(s.free)) * d_
                if not s.free: s.acc_nofree += d_
                if s.state == 'idle' and (s.nwait_new + len(s.paused) + len(s.active)) > 0: s.acc_idlewait += d_
            if td <= te:
                vt, rid = heapq.heappop(s.dec)
                s.t = max(s.t, td)
                if fair: s.fair_advance()
                s.end_decode(s.reqs[rid])
            else:
                t, _, kind, x = heapq.heappop(s.ev)
                s.t = t
                if fair: s.fair_advance()
                if kind == 'arr':
                    s.add_wait(x)
                elif kind == 'wake':
                    pass
                elif kind == 'legend':
                    ver, r = x
                    if ver != s.ver: continue
                    r.done = r.new; r.end = s.t
                    if r.park is not None and r.park != r.slot:
                        s.free.add(r.park)
                    r.park = None
                    s.cur = None; s.state = 'idle'; s.set_busy(False); s.util()
                    s.start_decode(r)
                elif kind == 'park':
                    ver, r, bnd = x
                    if ver != s.ver: continue
                    s.ver += 1
                    r.done = bnd; r.yields += 1; r.nsw += 1; s.nswitch += 1
                    Tp = s.park_cost(r)
                    s.stall(Tp); r.swcost += Tp; s.swcost_tot += Tp
                    r.paused = True; r.pause_t = s.t; r.after_epoch = s.epoch
                    s.paused.append(r)
                    s.cur = None; s.state = 'busy'; s.pending = False
                    s.push(s.t + Tp, 'free', None)
                    if s.pol.startswith('TODAY'):
                        s.push(s.t + Tp + 45.0, 'wake', None)
                    continue
                elif kind == 'free':
                    s.state = 'idle'; s.set_busy(False)
                elif kind == 'fairend':
                    ver, r = x
                    if ver != s.ver: continue
                    s.active.remove(r); r.end = s.t; r.done = r.new
                    s.start_decode(r)
                    s.fair_fill(); s.fair_resched()
                    continue
            # ---- decisions after every event
            if fair:
                if s.fair_fill(): s.fair_resched()
                continue
            if s.state == 'idle':
                r = s.today_pick() if s.pol.startswith('TODAY') else s.srpt_pick()
                if r is not None: s.start_leg(r)
                else: s.set_busy(False)
            if s.state == 'leg' and not s.pending and s.cur is not None:
                if s.pol.startswith('TODAY'): s.today_check()
                else: s.srpt_check()
        s.set_busy(False)
        return s.report()

    def report(s):
        out = {}
        span = max(r.end for r in s.reqs) - min(r.arr for r in s.reqs)
        hours = span / 3600.0
        for cls, sel in (('short', lambda r: r.short), ('long', lambda r: not r.short), ('all', lambda r: True)):
            rs = [r for r in s.reqs if sel(r)]
            lat = [r.end - r.arr for r in rs]
            out[cls] = dict(n=len(rs), mean=sum(lat) / len(lat), p50=pct(lat, .5), p95=pct(lat, .95),
                            p99=pct(lat, .99), max=max(lat),
                            sw_per_req=sum(r.nsw for r in rs) / len(rs),
                            swcost_per_req=sum(r.swcost for r in rs) / len(rs),
                            wait_p90=pct([r.adm - r.arr for r in rs], .9), wait_p99=pct([r.adm - r.arr for r in rs], .99),
                            wait_max=max(r.adm - r.arr for r in rs))
        out['hours'] = hours
        out['busy_frac'] = s.busy_t / span
        out['switches'] = s.nswitch
        out['mean_switch_s'] = (s.swcost_tot / s.nswitch / 2) if s.nswitch else 0.0   # per park or resume half
        out['switch_pair_s'] = (s.swcost_tot / s.nswitch) if s.nswitch else 0.0       # park + resume
        out['stall_wall_s_per_h'] = s.stall_wall / hours
        out['stall_slot_s_per_h'] = s.stall_slot / hours
        out['worst_gap_s'] = s.worst_gap
        out['max_queue'] = s.maxq
        out['avg_decoding'] = s.acc_dec / span
        out['avg_slots_busy'] = s.acc_busy_slots / span
        out['frac_no_free_slot'] = s.acc_nofree / span
        out['idle_with_waiters_s_per_h'] = s.acc_idlewait / hours
        return out


def offered(arr, base_scale=1.0):
    w = sum(base_s(c, n) * base_scale + tfor(c, max(1, n), 1.0) for a, n, c, i in arr)
    span = arr[-1][0] - arr[0][0]
    return w / span


# SRPT-family configs: switch cost model, needs a top-row park slot, read places, min chunks per leg, max switches
CFG = {
    'SRV-SRPT':   dict(cost='copy', park=True, places=None, minq=1, maxy=16),
    'SRV-P4RULE': dict(cost='copy', park=True, places=4, minq=32, maxy=64),
    'P4-PLAN':    dict(cost='drain', park=False, places=4, minq=32, maxy=64),
    'P4-NODRAIN': dict(cost='zero', park=False, places=4, minq=32, maxy=64),
    'TODAY':      dict(cost='copy'), 'TODAY-PF': dict(cost='copy'),
}
POLICIES = ['TODAY', 'TODAY-PF', 'SRV-SRPT', 'SRV-P4RULE', 'P4-PLAN', 'P4-NODRAIN', 'FAIR-4x25']


def one(args):
    pol, var, K, bs = args
    reqs, outs = load_stream()
    arr = make_arrivals(reqs, var, K)
    res = Sim(pol, arr, outs, bs).run()
    res.update(policy=pol, variant=var, K=K, base_scale=bs, rho_offered=offered(arr, bs))
    return res


def main():
    if len(sys.argv) > 1 and sys.argv[1] == 'one':
        bs = float(sys.argv[5]) if len(sys.argv) > 5 else 1.0
        print(json.dumps(one((sys.argv[2], sys.argv[3], int(sys.argv[4]), bs)), indent=1))
        return
    import multiprocessing as mp
    jobs = int(sys.argv[sys.argv.index('--jobs') + 1]) if '--jobs' in sys.argv else 24
    tasks = [(p, v, K, 1.0) for v in ('compress', 'superpose') for K in (1, 2, 3, 4, 8) for p in POLICIES]
    tasks += [(p, v, K, 0.5) for v in ('compress', 'superpose') for K in (4, 8) for p in POLICIES]
    tasks.sort(key=lambda x: -x[2] * (x[2] if x[1] == 'superpose' else 1))   # longest first
    with mp.Pool(jobs) as pool:
        res = pool.map(one, tasks, chunksize=1)
    with open(os.path.join(HERE, 'sim-results.json'), 'w') as f:
        json.dump(res, f, indent=1)
    print('wrote', len(res), 'runs')


if __name__ == '__main__':
    main()

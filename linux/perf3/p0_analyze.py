#!/usr/bin/env python3
"""p0_analyze.py - phase P0 of DESIGN-parallel-prefill-4plus8.md: WHY decode loses 50-98 % beside a long overlapped
prompt read.  Reads nsys sqlite exports of the P0 window (window-p0.sh: the test engine under `nsys launch`, captures
taken by p0-capture.sh around perf3_bench s2's read) and the window's perf3_bench JSONs.  Standard library + sqlite3.

  p0_analyze.py report --read R.sqlite [--alone A.sqlite] [--s2 s2.json] [--label L] [--out R.md]
        one capture: per GPU busy, prefill vs decode kernel time and top kernels, decode/prefill concurrency and decode
        kernel stretch beside prefill (SM occupancy, hypothesis a), decode launch -> first kernel latency split into
        GPU busy with prefill / busy with decode / idle (queueing, a/b/d), idle while a decode launch is pending vs idle
        with nothing launched (dependency waits b vs host latency c), memcpy volume and time per direction (PCIe, b),
        host: decode launch cadence and API time per thread (c), stream priorities (d).  --alone: the same metrics of
        the decode-only capture side by side.
  p0_analyze.py bench --dir OUT [--arms "A B"]       the window's s2 / s2x8 / s2r24 numbers per arm (markdown)
  p0_analyze.py window --dir OUT [--arms "A B"]      bench + a report per <arm>/nsys/<variant>-read.sqlite -> summary
  p0_analyze.py selftest                             synthetic sqlite files (node and graph trace) -> report, checks

Classification (printed in the report so it can be checked, overridable):
  stream class: a stream whose non-graph kernel time >= its graph time is a prefill stream (the prompt path launches
  kernels directly; the slot groups' windows run as CUDA graphs), else a decode stream;
  thread class: a host thread whose launched kernel time lies mostly on prefill streams is a read thread;
  item class (default --class-by thread): the class of the thread that launched it (so a graph the read thread launches,
  e.g. the drafter's catch-up on the last stage, counts as prefill), else its stream's class.
  --prefill-streams / --decode-streams "dev:stream,..." and --read-tids / --decode-tids "tid,..." override.
Items longer than --max-item-ms (default 50) or starting before the capture are CUPTI artifacts or persistent kernels:
excluded from the interval statistics, listed (name, grid, duration) because a persistent grid would hold SMs.
Table / column names are discovered (PRAGMA table_info), so other nsys versions with the same CUPTI tables work;
missing optional tables (MEMCPY, GRAPH_TRACE, SYNCHRONIZATION, OSRT_API, TARGET_INFO_CUDA_STREAM) are skipped.
"""
import argparse, bisect, collections, json, os, re, sqlite3, statistics, sys, tempfile
from pathlib import Path

NS = 1e9
MS = 1e6


# ------------------------------------------------------------------------------------------------- interval tools
class Union:
    """Sorted disjoint union of [s, e) intervals with prefix sums: covered(a, b) in O(log n)."""

    def __init__(self, iv=()):
        iv = sorted((s, e) for s, e in iv if e > s)
        S, E = [], []
        for s, e in iv:
            if S and s <= E[-1]:
                if e > E[-1]:
                    E[-1] = e
            else:
                S.append(s)
                E.append(e)
        self.s, self.e = S, E
        self.cum = [0]
        for s, e in zip(S, E):
            self.cum.append(self.cum[-1] + e - s)

    def total(self):
        return self.cum[-1]

    def covered(self, a, b):
        if b <= a or not self.s:
            return 0
        i = bisect.bisect_right(self.e, a)
        j = bisect.bisect_left(self.s, b)
        if i >= j:
            return 0
        t = self.cum[j] - self.cum[i]
        if self.s[i] < a:
            t -= a - self.s[i]
        if self.e[j - 1] > b:
            t -= self.e[j - 1] - b
        return t

    def clip(self, a, b):
        return Union((max(s, a), min(e, b)) for s, e in zip(self.s, self.e) if e > a and s < b)

    def gaps(self, a, b):
        out, cur = [], a
        for s, e in zip(self.s, self.e):
            if e <= a:
                continue
            if s >= b:
                break
            if s > cur:
                out.append((cur, min(s, b)))
            cur = max(cur, e)
        if cur < b:
            out.append((cur, b))
        return Union(out)

    def intersect(self, o):
        out, i, j = [], 0, 0
        while i < len(self.s) and j < len(o.s):
            s, e = max(self.s[i], o.s[j]), min(self.e[i], o.e[j])
            if e > s:
                out.append((s, e))
            if self.e[i] < o.e[j]:
                i += 1
            else:
                j += 1
        return Union(out)

    def n(self):
        return len(self.s)


def bus_key(b):
    """'00000000:4D:00.0' / '0000:4d:00.0' -> '4d:00.0' (nvidia-smi and nsys write the PCI domain differently)."""
    return str(b).strip().lower().split(":", 1)[-1] if str(b).count(":") >= 2 else str(b).strip().lower()


PCIE_GBS = {1: 0.25, 2: 0.5, 3: 0.985, 4: 1.969, 5: 3.938, 6: 7.563}   # GB/s per lane and direction (after encoding)


def load_links(path):
    """window-p0.sh's pcie.txt (nvidia-smi index, bus id, gen cur, gen max, width cur, width max) -> {bus key: (gen, width)};
    the max generation (an idle link drops its gen to save power) and the current width (a slot wired x8 says max 16)."""
    out = {}
    if not path or not os.path.exists(path):
        return out
    for ln in open(path):
        f = [x.strip() for x in ln.split(",")]
        if len(f) >= 6:
            try:
                out[bus_key(f[1])] = (int(f[3]), int(f[4]))
            except ValueError:
                pass
    return out


def pct(x, d):
    return 100.0 * x / d if d else 0.0


def q(v, p):
    if not v:
        return None
    v = sorted(v)
    k = (len(v) - 1) * p
    f = int(k)
    return v[f] if f + 1 >= len(v) else v[f] + (v[f + 1] - v[f]) * (k - f)


def med(v):
    return q(v, 0.5)


def fnum(x, d=1, unit=""):
    if x is None:
        return "-"
    return f"{x:.{d}f}{unit}"


def tid_of(gtid):
    return int(gtid) & 0xFFFFFF if gtid is not None else None


def pid_of(g):
    return (int(g) >> 24) & 0xFFFFFF if g is not None else None


def s32(x):
    if x is None:
        return None
    x = int(x)
    return x - (1 << 32) if x >= (1 << 31) else x


# ------------------------------------------------------------------------------------------------------- loading
class Trace:
    """One nsys sqlite export, normalized.  items: (dev, stream, s, e, name, is_graph, corr, grid, block)."""

    def __init__(self, path, max_item_ms=50.0):
        self.path = str(path)
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        self.tables = {r[0] for r in db.execute("select name from sqlite_master where type in ('table','view')")}
        self.notes = []
        self.strings = dict(db.execute("select id, value from StringIds")) if "StringIds" in self.tables else {}
        self.items, self.long_items, self.memcpy, self.memset, self.runtime = [], [], [], [], []
        self.tfrac = {}                                   # thread -> share of its launched kernel time on prefill streams
        self.mode = "none"
        self.max_item = max_item_ms * MS
        kt = self.find("CUPTI_ACTIVITY_KIND_KERNEL", "KIND_KERNEL", "KIND_CONCURRENT_KERNEL")
        rt = self.find("CUPTI_ACTIVITY_KIND_RUNTIME", "KIND_RUNTIME")
        # the runtime API range is the capture (host timestamps; kernel records can carry artifacts from before it)
        raw_rt = []
        if rt:
            c = self.cols(db, rt)
            nm = self.pick(c, "nameId", "name")
            if all(x in c for x in ("start", "end", "correlationId")) and nm:
                gt = "globalTid" if "globalTid" in c else "NULL"
                raw_rt = list(db.execute(f"select start, end, {nm}, correlationId, {gt} from {rt}"))
        raw_k = []
        if kt:
            c = self.cols(db, kt)
            nm = self.pick(c, "shortName", "demangledName", "name", "mangledName")
            gn = "graphNodeId" if "graphNodeId" in c else "NULL"
            gp = "globalPid" if "globalPid" in c else "NULL"
            grid = "gridX * gridY * gridZ" if all(x in c for x in ("gridX", "gridY", "gridZ")) else "NULL"
            blk = "blockX * blockY * blockZ" if all(x in c for x in ("blockX", "blockY", "blockZ")) else "NULL"
            raw_k = list(db.execute(f"select deviceId, streamId, start, end, {nm}, {gn}, correlationId, {grid}, {blk}, {gp} "
                                    f"from {kt}"))
        gt_rows = []
        gtt = self.find("CUPTI_ACTIVITY_KIND_GRAPH_TRACE", "KIND_GRAPH_TRACE")
        if gtt:
            c = self.cols(db, gtt)
            gid = "graphId" if "graphId" in c else "NULL"
            gt_rows = list(db.execute(f"select deviceId, streamId, start, end, {gid}, correlationId from {gtt}"))
        if raw_rt:
            self.c0, self.c1 = min(r[0] for r in raw_rt), max(r[1] for r in raw_rt)
        else:
            ss = [r[2] for r in raw_k] + [r[2] for r in gt_rows]
            es = [r[3] for r in raw_k] + [r[3] for r in gt_rows]
            self.c0, self.c1 = (min(ss), max(es)) if ss else (0, 0)
            self.notes.append("no runtime API table: capture range from the GPU records")
        # engine pid: the most common kernel globalPid
        pids = collections.Counter(pid_of(r[9]) for r in raw_k if r[9] is not None)
        self.pid = pids.most_common(1)[0][0] if pids else None
        n_node = 0
        for dev, st, s, e, nm, gn, corr, grid, blk, _ in raw_k:
            name = self.sname(nm)
            it = (dev, st, s, e, name, gn is not None, corr, grid, blk)
            if s < self.c0 - 1 * MS or e - s > self.max_item or e <= s:
                self.long_items.append(it)
            else:
                self.items.append(it)
                n_node += gn is not None
        if n_node:
            self.mode = "node"
        if gt_rows:
            if not n_node:
                self.mode = "graph"
            for dev, st, s, e, gid, corr in gt_rows:
                it = (dev, st, s, e, f"graph#{gid}", True, corr, None, None)
                if s < self.c0 - 1 * MS or e - s > self.max_item or e <= s:
                    self.long_items.append(it)
                elif not n_node:          # node mode already has the graphs' kernels
                    self.items.append(it)
        self.items.sort(key=lambda x: x[2])
        # memcpy / memset
        self.kind_names = {1: "HtoD", 2: "DtoH", 3: "HtoA", 4: "AtoH", 5: "AtoA", 6: "AtoD", 7: "DtoA", 8: "DtoD",
                           9: "HtoH", 10: "PtoP", 11: "UVM-HtoD", 12: "UVM-DtoH", 13: "UVM-DtoD"}
        if "ENUM_CUDA_MEMCPY_OPER" in self.tables:
            try:
                for i, nm, lab in db.execute("select id, name, label from ENUM_CUDA_MEMCPY_OPER"):
                    if i not in self.kind_names:          # (the known ids keep their short names: HtoD, DtoH, ...)
                        self.kind_names[i] = (nm or "").replace("CUDA_MEMCPY_KIND_", "") or lab
            except sqlite3.Error:
                pass
        mt = self.find("CUPTI_ACTIVITY_KIND_MEMCPY", "KIND_MEMCPY")
        if mt:
            c = self.cols(db, mt)
            if all(x in c for x in ("start", "end", "deviceId", "bytes", "copyKind")):
                st = "streamId" if "streamId" in c else "NULL"
                cr = "correlationId" if "correlationId" in c else "NULL"
                for dev, s_, s, e, b, k, corr in db.execute(f"select deviceId, {st}, start, end, bytes, copyKind, {cr} from {mt}"):
                    if s >= self.c0 - 1 * MS and 0 < e - s <= self.max_item:
                        self.memcpy.append((dev, s_, s, e, b or 0, self.kind_names.get(k, str(k)), corr))
        ms = self.find("CUPTI_ACTIVITY_KIND_MEMSET", "KIND_MEMSET")
        if ms:
            c = self.cols(db, ms)
            if all(x in c for x in ("start", "end", "deviceId")):
                st = "streamId" if "streamId" in c else "NULL"
                for dev, s_, s, e in db.execute(f"select deviceId, {st}, start, end from {ms}"):
                    if s >= self.c0 - 1 * MS and 0 < e - s <= self.max_item:
                        self.memset.append((dev, s_, s, e))
        # runtime API (host side): (s, e, name, corr, tid, kind)
        for s, e, nm, corr, g in raw_rt:
            if self.pid is not None and g is not None and pid_of(g) != self.pid:
                continue
            name = re.sub(r"_v\d+$", "", self.sname(nm))
            self.runtime.append((s, e, name, corr, tid_of(g), self.api_kind(name)))
        self.rt_by_corr = {r[3]: r for r in self.runtime if r[5] in ("graph", "kernel", "memcpy", "memset")}
        # streams' priorities (signed: CUDA's greatest priority is the most negative)
        self.prio = {}
        if "TARGET_INFO_CUDA_STREAM" in self.tables:
            c = self.cols(db, "TARGET_INFO_CUDA_STREAM")
            if "streamId" in c and "priority" in c:
                pc = "processId" if "processId" in c else "NULL"
                for sid, pr, p in db.execute(f"select streamId, priority, {pc} from TARGET_INFO_CUDA_STREAM"):
                    if self.pid is None or p is None or p == self.pid:
                        self.prio[sid] = s32(pr)
        # thread names of the engine
        self.tnames = {}
        if "ThreadNames" in self.tables:
            for nid, g in db.execute("select nameId, globalTid from ThreadNames"):
                if self.pid is None or pid_of(g) == self.pid:
                    self.tnames[tid_of(g)] = self.sname(nid)
        # stream wait events per stream (SYNCHRONIZATION), OSRT calls per thread: optional
        self.waits = collections.Counter()
        syt = self.find("CUPTI_ACTIVITY_KIND_SYNCHRONIZATION", "KIND_SYNCHRONIZATION")
        if syt:
            c = self.cols(db, syt)
            ty = self.pick(c, "syncType", "type")
            if ty and "streamId" in c:
                for st, t, n in db.execute(f"select streamId, {ty}, count(*) from {syt} where start >= ? and end <= ? "
                                           f"group by 1, 2", (self.c0, self.c1)):
                    self.waits[(st, t)] = n
        self.osrt = []
        if "OSRT_API" in self.tables:
            c = self.cols(db, "OSRT_API")
            nm = self.pick(c, "nameId", "name")
            if nm and "globalTid" in c:
                for s, e, n, g in db.execute(f"select start, end, {nm}, globalTid from OSRT_API"):
                    if self.pid is None or pid_of(g) == self.pid:
                        self.osrt.append((s, e, self.sname(n), tid_of(g)))
        self.utc0 = None
        if "TARGET_INFO_SESSION_START_TIME" in self.tables:
            try:
                self.utc0 = db.execute("select utcEpochNs from TARGET_INFO_SESSION_START_TIME").fetchone()[0]
            except (sqlite3.Error, TypeError):
                pass
        self.gpu_names, self.gpu_bus = {}, {}
        if "TARGET_INFO_GPU" in self.tables:
            try:
                c = self.cols(db, "TARGET_INFO_GPU")
                dc = self.pick(c, "cuDevice", "id")
                bl = "busLocation" if "busLocation" in c else "NULL"
                for d, n, sm, b in db.execute(f"select {dc}, name, {'smCount' if 'smCount' in c else 'NULL'}, {bl} "
                                              f"from TARGET_INFO_GPU"):
                    self.gpu_names[d] = (n, sm)
                    if b:
                        self.gpu_bus[d] = bus_key(b)
            except sqlite3.Error:
                pass
        db.close()

    def find(self, *names):
        for n in names:
            if n in self.tables:
                return n
        for n in names:
            for t in sorted(self.tables):
                if n in t and not t.startswith("ENUM"):
                    return t
        return None

    @staticmethod
    def cols(db, t):
        return [r[1] for r in db.execute(f"pragma table_info({t})")]

    @staticmethod
    def pick(c, *names):
        for n in names:
            if n in c:
                return n
        return None

    def sname(self, v):
        if isinstance(v, int):
            return self.strings.get(v, f"str#{v}")
        return str(v) if v is not None else "?"

    @staticmethod
    def api_kind(name):
        if "GraphLaunch" in name:
            return "graph"
        if "LaunchKernel" in name or name.startswith("cuLaunch") or "LaunchCooperative" in name:
            return "kernel"
        if "Memcpy" in name:
            return "memcpy"
        if "Memset" in name:
            return "memset"
        if "Synchronize" in name:
            return "sync"
        if "StreamWaitEvent" in name:
            return "wait"
        if "EventRecord" in name:
            return "record"
        if "StreamQuery" in name or "EventQuery" in name:
            return "query"
        return "other"


# ------------------------------------------------------------------------------------------------ classification
def parse_ds(s):
    out = set()
    for x in (s or "").replace(" ", "").split(","):
        if x:
            d, _, st = x.partition(":")
            out.add((int(d), int(st)))
    return out


def classify(T, a):
    """-> (stream class {(dev, stream): 'prefill'|'decode'}, thread class {tid: 'read'|'decode'}, item classifier)."""
    sg, sn = collections.Counter(), collections.Counter()
    for dev, st, s, e, name, g, corr, _, _ in T.items:
        (sg if g else sn)[(dev, st)] += e - s
    scls = {}
    for k in set(sg) | set(sn):
        scls[k] = "prefill" if sn[k] >= sg[k] and sn[k] > 0 else "decode"
        tot = sg[k] + sn[k]
        if tot and 0.2 <= sg[k] / tot <= 0.8 and tot >= 5 * MS:
            T.notes.append(f"stream {k[0]}:{k[1]} is mixed ({100 * sg[k] / tot:.0f} % graph time of {tot / MS:.0f} ms) and "
                           f"was classed {scls[k]} by the majority: check the stream table (--prefill-streams / "
                           f"--decode-streams); its graph items are classed by the launching thread")
    for k in parse_ds(a.prefill_streams):
        scls[k] = "prefill"
    for k in parse_ds(a.decode_streams):
        scls[k] = "decode"
    tp, td = collections.Counter(), collections.Counter()
    for dev, st, s, e, name, g, corr, _, _ in T.items:
        r = T.rt_by_corr.get(corr)
        if r is not None and r[4] is not None:
            (tp if scls.get((dev, st)) == "prefill" else td)[r[4]] += e - s
    # read: most of what the thread launched (kernel time) ran on prefill streams (a read thread also launches the
    # drafter's catch-up graphs on its own stream: ~15 % graph time on 4x3090); decode: the rest (the main loop, which on
    # a drained read also reads stage 0 itself, stays decode: its prompt kernels are on a prefill stream anyway)
    tcls = {}
    for t in set(tp) | set(td):
        f = tp[t] / (tp[t] + td[t]) if tp[t] + td[t] else 0
        tcls[t] = "read" if f >= 0.5 else "decode"
        T.tfrac[t] = f
    for t in (a.read_tids or "").split(","):
        if t.strip():
            tcls[int(t)] = "read"
    for t in (a.decode_tids or "").split(","):
        if t.strip():
            tcls[int(t)] = "decode"
    by_thread = a.class_by == "thread"

    forced = set(parse_ds(a.prefill_streams)) | set(parse_ds(a.decode_streams))

    def item_class(dev, st, corr, g):
        c = scls.get((dev, st), "decode")
        if not by_thread or not g or (dev, st) in forced:
            return c
        # graphs are classed by the thread that launched them, on either kind of stream: a graph on a decode stream that
        # a pure read thread launched (the drafter's catch-up on the last stage, a prompt-path graph) is prompt work; a
        # decode window's graph that landed on a prefill-majority stream (a shared stream beside the read) stays decode
        r = T.rt_by_corr.get(corr)
        if r is None or r[4] is None or r[4] not in tcls:
            return c
        return "prefill" if tcls[r[4]] == "read" else "decode"

    return scls, tcls, item_class


# ------------------------------------------------------------------------------------------------------ analysis
def window_of(T, cls_items, a, s2=None):
    """The read window [w0, w1) in trace ns and how it was chosen."""
    if a.t0_ms is not None or a.t1_ms is not None:
        w0 = T.c0 + (a.t0_ms or 0) * MS
        w1 = T.c0 + a.t1_ms * MS if a.t1_ms is not None else T.c1
        return w0, w1, f"--t0-ms/--t1-ms ({fnum(a.t0_ms, 0)}..{fnum(a.t1_ms, 0)} ms after the capture start)"
    if s2 and T.utc0 and (s2.get("read") or {}).get("t_send"):
        r = s2["read"]
        r0 = int(r["t_send"] * NS) - T.utc0
        r1 = int((r.get("t_first") or r.get("t_end")) * NS) - T.utc0
        w0, w1 = max(r0, T.c0), min(r1, T.c1)
        pf = sorted((s, e) for dev, st, s, e, *_, c in cls_items if c == "prefill")
        bad = None
        if w1 - w0 <= 0.5 * NS:
            bad = "the read's send..first token from s2.json does not fall inside this capture"
        elif not pf:
            bad = "no prefill kernels in the capture although s2.json maps the read into it"
        else:
            # the prompt kernels must start within ~1 s after a mapped send that lies inside the capture, end near a mapped
            # first token inside it, and (both outside) cover most of the capture
            p0, p1 = pf[0][0], max(e for _, e in pf)
            if r0 > T.c0 + 0.2 * NS and not (r0 - 0.2 * NS <= p0 <= r0 + 1.0 * NS):
                bad = f"the first prefill kernel starts {(p0 - r0) / MS:+.0f} ms from the mapped send (expected 0..1000)"
            elif r1 < T.c1 - 0.2 * NS and not (r1 - 1.5 * NS <= p1 <= r1 + 0.5 * NS):
                bad = f"the last prefill kernel ends {(p1 - r1) / MS:+.0f} ms from the mapped first token (expected -1500..+500)"
            elif p1 - p0 < 0.5 * (w1 - w0):
                bad = f"prefill kernels cover only {(p1 - p0) / MS:.0f} ms of the mapped {(w1 - w0) / MS:.0f} ms window"
        if bad is None:
            return w0, w1, f"the read's send..first token from s2.json, clipped to the capture ({(w1 - w0) / MS:.0f} ms)"
        T.notes.append(f"clock mapping s2.json -> trace looks wrong ({bad}): window from the prefill extent instead")
    pf = [(s, e) for dev, st, s, e, *_ , c in cls_items if c == "prefill"]
    if pf:
        w0, w1 = max(T.c0, min(s for s, _ in pf)), min(T.c1, max(e for _, e in pf))
        return w0, w1, f"the prefill kernels' extent ({(w1 - w0) / MS:.0f} ms of the {(T.c1 - T.c0) / MS:.0f} ms capture)"
    return T.c0, T.c1, f"the whole capture ({(T.c1 - T.c0) / MS:.0f} ms; no prefill kernels)"


def analyze(T, a, s2=None):
    scls, tcls, item_class = classify(T, a)
    ci = [(dev, st, s, e, name, g, corr, grid, blk, item_class(dev, st, corr, g)) for dev, st, s, e, name, g, corr, grid, blk in T.items]
    w0, w1, wsrc = window_of(T, [(x[0], x[1], x[2], x[3], x[9]) for x in ci], a, s2)
    W = w1 - w0
    R = {"path": T.path, "mode": T.mode, "window_ms": W / MS, "window_src": wsrc, "capture_ms": (T.c1 - T.c0) / MS,
         "notes": list(T.notes), "devs": {}, "streams": [], "threads": [], "long": [], "top": {}, "hosts": {},
         "memcpy": {}, "n_items": len(T.items), "n_long": len(T.long_items), "bus": dict(T.gpu_bus),
         "links": load_links(getattr(a, "pcie", ""))}
    devs = sorted({x[0] for x in ci} | {m[0] for m in T.memcpy})
    # per corr (one launch): device, class, first start, last end, work
    groups = {}
    for dev, st, s, e, name, g, corr, grid, blk, c in ci:
        gr = groups.get(corr)
        if gr is None:
            groups[corr] = [dev, c, s, e, e - s, 1, g]
        else:
            gr[2] = min(gr[2], s)
            gr[3] = max(gr[3], e)
            gr[4] += e - s
            gr[5] += 1
    for d in devs:
        mine = [x for x in ci if x[0] == d and x[3] > w0 and x[2] < w1]
        allu = Union((x[2], x[3]) for x in mine).clip(w0, w1)
        pu = Union((x[2], x[3]) for x in mine if x[9] == "prefill").clip(w0, w1)
        du = Union((x[2], x[3]) for x in mine if x[9] == "decode").clip(w0, w1)
        mu = Union((m[2], m[3]) for m in T.memcpy if m[0] == d).clip(w0, w1)
        both = pu.intersect(du)
        idle = allu.gaps(w0, w1)
        D = {"busy": pct(allu.total(), W), "prefill": pct(pu.total(), W), "decode": pct(du.total(), W),
             "both": pct(both.total(), W), "idle": pct(idle.total(), W),
             "decode_beside_prefill": pct(both.total(), du.total()), "memcpy_busy": pct(mu.total(), W)}
        # kernel time (sum of clipped durations) per class
        ksum = collections.Counter()
        for x in mine:
            ksum[x[9]] += min(x[3], w1) - max(x[2], w0)
        D["ktime_prefill_ms"], D["ktime_decode_ms"] = ksum["prefill"] / MS, ksum["decode"] / MS
        # decode items beside prefill vs clear: duration per name (node: kernels; graph: whole graphs)
        bes, clr = collections.defaultdict(list), collections.defaultdict(list)
        for x in mine:
            if x[9] != "decode" or x[2] < w0 or x[3] > w1:
                continue
            dur = x[3] - x[2]
            (bes if pu.covered(x[2], x[3]) > 0.5 * dur else clr)[x[4]].append(dur)
        D["dec_names"] = {n: (bes.get(n, []), clr.get(n, [])) for n in set(bes) | set(clr)}
        # decode windows = decode graph launches (by corr) whose first item starts inside W: latency from the API call's
        # end to the first item, span (first start -> last end) vs work (sum of the node kernels: node mode only)
        lat, lat_pf, lat_dc, lat_idle, spans, works, starts = [], 0, 0, 0, [], [], []
        pend_d, pend_p = [], []
        for corr, (dv, c, fs, le, work, n, g) in groups.items():
            if dv != d:
                continue
            r = T.rt_by_corr.get(corr)
            win = c == "decode" and g and (r is None or r[5] == "graph")
            if win and w0 <= fs < w1:
                starts.append(fs)
                spans.append(le - fs)
                if T.mode == "node":
                    works.append(work)
            if r is None:
                continue
            api_end = r[1]
            if fs > api_end:
                (pend_d if c == "decode" else pend_p).append((api_end, fs))
            if win and w0 <= fs < w1:
                L = max(0, fs - api_end)
                lat.append(L)
                if L:
                    p_ = pu.covered(api_end, fs)
                    d_ = du.covered(api_end, fs)
                    o_ = both.covered(api_end, fs)
                    lat_pf += p_
                    lat_dc += d_ - o_
                    lat_idle += L - (p_ + d_ - o_)
        D["launches"] = len(lat)
        D["launch_rate"] = len(starts) / (W / NS) if W else 0
        D["lat_med_us"], D["lat_p90_us"] = (med(lat) or 0) / 1e3, (q(lat, 0.9) or 0) / 1e3
        lt = lat_pf + lat_dc + lat_idle
        D["lat_split"] = (pct(lat_pf, lt), pct(lat_dc, lt), pct(lat_idle, lt))
        D["span_med_us"] = (med(spans) or 0) / 1e3
        D["work_med_us"] = (med(works) or 0) / 1e3 if works else None
        D["span_over_work"] = (statistics.mean(s_ / w_ for s_, w_ in zip(spans, works) if w_) if works and len(works) == len(spans)
                               else None)
        starts.sort()
        per = [b - a_ for a_, b in zip(starts, starts[1:])]
        D["start_gap_med_us"], D["start_gap_p90_us"] = (med(per) or 0) / 1e3, (q(per, 0.9) or 0) / 1e3
        # idle while a decode launch is pending (dependency / event waits) vs a prefill launch pending vs nothing
        PD = Union(pend_d).clip(w0, w1)
        PP = Union(pend_p).clip(w0, w1)
        i_d = idle.intersect(PD).total()
        i_p = idle.intersect(PP).total() - idle.intersect(PD).intersect(PP).total()
        D["idle_dec_pending"] = pct(i_d, W)
        D["idle_pf_pending"] = pct(i_p, W)
        D["idle_nothing"] = pct(idle.total() - i_d - i_p, W)
        gl = [e - s for s, e in zip(idle.s, idle.e)]
        D["idle_gaps"] = len(gl)
        D["idle_gap_med_us"] = (med(gl) or 0) / 1e3
        D["idle_gaps_ge_1ms_ms"] = sum(x for x in gl if x >= MS) / MS
        R["devs"][d] = D
        # memcpy per kind and per stream class
        mc = collections.defaultdict(lambda: [0, 0, 0])
        for dv, st, s, e, b, k, corr in T.memcpy:
            if dv != d or e <= w0 or s >= w1:
                continue
            key = (k, scls.get((dv, st), "?"))
            mc[key][0] += 1
            mc[key][1] += b
            mc[key][2] += e - s
        R["memcpy"][d] = dict(mc)
    # streams
    st_t = collections.defaultdict(lambda: [0, 0, 0, collections.Counter(), collections.Counter()])
    for dev, st, s, e, name, g, corr, grid, blk, c in ci:
        if e <= w0 or s >= w1:
            continue
        v = st_t[(dev, st)]
        v[0] += 1
        v[1] += min(e, w1) - max(s, w0)
        v[2] += (min(e, w1) - max(s, w0)) if g else 0
        v[3][name] += e - s
        v[4][c] += e - s
    for (dev, st), (n, t, gt, names, ic) in sorted(st_t.items(), key=lambda kv: (kv[0][0], -kv[1][1])):
        sc = scls.get((dev, st), "?")
        if ic and ic.most_common(1)[0][0] != sc:         # its items count as the other class (launched by a read thread)
            sc = f"{sc} -> {ic.most_common(1)[0][0]} (launcher)"
        R["streams"].append({"dev": dev, "stream": st, "class": sc, "prio": T.prio.get(st),
                             "items": n, "ms": t / MS, "graph_pct": pct(gt, t),
                             "waits": sum(v for (s_, _), v in T.waits.items() if s_ == st),
                             "top": names.most_common(1)[0][0] if names else ""})
    # top kernels per class (all GPUs)
    for c in ("prefill", "decode"):
        cnt, tot = collections.Counter(), collections.Counter()
        for dev, st, s, e, name, g, corr, grid, blk, cc in ci:
            if cc == c and e > w0 and s < w1:
                cnt[name] += 1
                tot[name] += min(e, w1) - max(s, w0)
        T_ = sum(tot.values())
        R["top"][c] = [(n, cnt[n], tot[n] / MS, tot[n] / cnt[n] / 1e3, pct(tot[n], T_)) for n, _ in tot.most_common(a.top)]
    # long / persistent items
    for dev, st, s, e, name, g, corr, grid, blk in sorted(T.long_items, key=lambda x: -(x[3] - x[2]))[:12]:
        R["long"].append({"dev": dev, "stream": st, "name": name, "ms": (e - s) / MS, "grid": grid, "block": blk,
                          "start_before_capture": s < T.c0})
    # host threads: launches, cadence, API time
    for tid in sorted({r[4] for r in T.runtime if r[4] is not None}):
        rs = [r for r in T.runtime if r[4] == tid and r[1] > w0 and r[0] < w1]
        if not rs:
            continue
        gl = sorted(r[0] for r in rs if r[5] == "graph")
        kl = [r for r in rs if r[5] == "kernel"]
        api = collections.Counter()
        for r in rs:
            api[r[2]] += min(r[1], w1) - max(r[0], w0)
        gdur = [r[1] - r[0] for r in rs if r[5] == "graph"]
        iv = [b - a_ for a_, b in zip(gl, gl[1:])]
        R["threads"].append({"tid": tid, "name": T.tnames.get(tid, ""), "class": tcls.get(tid, "-"),
                             "pf_frac": T.tfrac.get(tid), "graph_launches": len(gl),
                             "kernel_launches": len(kl), "graph_iv_med_us": (med(iv) or 0) / 1e3,
                             "graph_iv_p90_us": (q(iv, 0.9) or 0) / 1e3, "graph_api_med_us": (med(gdur) or 0) / 1e3,
                             "graph_api_p90_us": (q(gdur, 0.9) or 0) / 1e3,
                             "api_busy_pct": pct(sum(api.values()), W),
                             "sync_ms": sum(v for k, v in api.items() if "Synchronize" in k) / MS,
                             "top_api": [(k, v / MS) for k, v in api.most_common(4)]})
    R["threads"].sort(key=lambda t: -(t["graph_launches"] + t["kernel_launches"]))
    # OSRT: blocking calls of the engine's threads in W
    if T.osrt:
        o = collections.Counter()
        for s, e, n, tid in T.osrt:
            if e > w0 and s < w1:
                o[(tid, n)] += min(e, w1) - max(s, w0)
        R["osrt"] = [(tid, T.tnames.get(tid, ""), tcls.get(tid, "-"), n, v / MS) for (tid, n), v in o.most_common(10)]
    return R


# ------------------------------------------------------------------------------------------------------- markdown
def stretch(D):
    """Decode items beside prefill vs clear in the same capture: time-weighted median ratio over names with >= 5 each."""
    num = den = 0.0
    for n, (b, c) in D["dec_names"].items():
        if len(b) >= 5 and len(c) >= 5:
            w = sum(b)
            num += w * (med(b) / med(c))
            den += w
    return num / den if den else None


def vs_alone(D, DA):
    """Decode item duration in the read capture vs the alone capture (same names, >= 5 each), time-weighted."""
    num = den = 0.0
    for n, (b, c) in D["dec_names"].items():
        x = b + c
        y = (DA["dec_names"].get(n) or ([], []))
        y = y[0] + y[1]
        if len(x) >= 5 and len(y) >= 5:
            w = sum(x)
            num += w * (med(x) / med(y))
            den += w
    return num / den if den else None


def md_report(R, RA=None, label="", s2=None):
    L = [f"# P0 capture {label}".rstrip(), "",
         f"- read capture: `{R['path']}` (trace mode **{R['mode']}**, capture {R['capture_ms']:.0f} ms, window "
         f"{R['window_ms']:.0f} ms = {R['window_src']}; {R['n_items']} GPU items, {R['n_long']} long/artifact items excluded)"]
    if RA:
        L.append(f"- alone capture: `{RA['path']}` (mode {RA['mode']}, {RA['window_ms']:.0f} ms)")
    for n in R["notes"] + (RA["notes"] if RA else []):
        L.append(f"- note: {n}")
    if s2:
        L.append(f"- s2: decode/stream alone {s2.get('dec_alone')} tok/s, during the read {s2.get('dec_during')} "
                 f"({s2.get('dec_pct')} %), streams {s2.get('args', {}).get('decoders')}; read "
                 f"{(s2.get('read') or {}).get('prompt_tokens')} tok at {(s2.get('read') or {}).get('tps')} tok/s")
    devs = sorted(R["devs"])
    L += ["", "## Per GPU in the read window (% of the window)", "",
          "| GPU | busy | prefill | decode | both at once | idle | decode beside prefill (% of decode busy) | memcpy busy | "
          "prefill kernel ms | decode kernel ms |", "|---|---|---|---|---|---|---|---|---|---|"]
    for d in devs:
        D = R["devs"][d]
        L.append(f"| {d} | {D['busy']:.1f} | {D['prefill']:.1f} | {D['decode']:.1f} | {D['both']:.1f} | {D['idle']:.1f} | "
                 f"{D['decode_beside_prefill']:.1f} | {D['memcpy_busy']:.1f} | {D['ktime_prefill_ms']:.0f} | {D['ktime_decode_ms']:.0f} |")
    L += ["", "## Decode progress and waiting (per GPU)", "",
          "latency = decode launch API end -> its first GPU item; split = share of that latency the GPU was busy with prefill / "
          "with other decode / idle.  idle while decode pending = GPU idle while a launched decode item had not started "
          "(dependency or event wait); idle, prefill pending = only a prompt-path launch waiting; idle, nothing pending = "
          "nothing launched (host side or pacing).  stretch = decode item duration beside prefill / clear of it (same capture).",
          "", "| GPU | decode launches/s | start gap med/p90 us | launch latency med/p90 us | latency split pf/dec/idle % | "
          "span med us | span/work | stretch beside pf | x alone | idle % : decode pending / prefill pending / nothing | "
          "idle gaps (n, med us, >=1ms ms) |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for d in devs:
        D = R["devs"][d]
        DA = (RA or {}).get("devs", {}).get(d) if RA else None
        sp = D["lat_split"]
        L.append(f"| {d} | {D['launch_rate']:.0f} | {D['start_gap_med_us']:.0f} / {D['start_gap_p90_us']:.0f} | "
                 f"{D['lat_med_us']:.0f} / {D['lat_p90_us']:.0f} | {sp[0]:.0f} / {sp[1]:.0f} / {sp[2]:.0f} | {D['span_med_us']:.0f} | "
                 f"{fnum(D['span_over_work'], 2)} | {fnum(stretch(D), 2)} | {fnum(vs_alone(D, DA), 2) if DA else '-'} | "
                 f"{D['idle_dec_pending']:.1f} / {D['idle_pf_pending']:.1f} / {D['idle_nothing']:.1f} | "
                 f"{D['idle_gaps']}, {D['idle_gap_med_us']:.0f}, {D['idle_gaps_ge_1ms_ms']:.0f} |")
    if RA:
        L += ["", "## Same metrics, decode alone (no read)", "",
              "| GPU | busy | decode | idle | decode launches/s | start gap med us | launch latency med/p90 us | span med us | "
              "span/work | idle decode pending / nothing |", "|---|---|---|---|---|---|---|---|---|---|"]
        for d in sorted(RA["devs"]):
            D = RA["devs"][d]
            L.append(f"| {d} | {D['busy']:.1f} | {D['decode']:.1f} | {D['idle']:.1f} | {D['launch_rate']:.0f} | "
                     f"{D['start_gap_med_us']:.0f} | {D['lat_med_us']:.0f} / {D['lat_p90_us']:.0f} | {D['span_med_us']:.0f} | "
                     f"{fnum(D['span_over_work'], 2)} | {D['idle_dec_pending']:.1f} / {D['idle_nothing']:.1f} |")
    L += ["", "## Memcpy in the read window (PCIe)", "", "| GPU | kind | stream class | n | MB | busy ms | GB/s while copying | "
          "MB/s over the window |", "|---|---|---|---|---|---|---|---|"]
    tot_h2d = 0
    for d in devs:
        for (k, c), (n, b, t) in sorted(R["memcpy"].get(d, {}).items(), key=lambda kv: -kv[1][1]):
            if k in ("HtoD", "UVM-HtoD"):
                tot_h2d += b
            L.append(f"| {d} | {k} | {c} | {n} | {b / 1e6:.1f} | {t / MS:.1f} | {fnum(b / t if t else None, 2)} | "
                     f"{b / 1e6 / (R['window_ms'] / 1e3):.0f} |")
    if not any(R["memcpy"].get(d) for d in devs):
        L.append("| - | none | | | | | | |")
    L += ["", "## Host threads in the read window", "",
          "| tid | name | class | graph launches | kernel launches | graph launch interval med/p90 us | cudaGraphLaunch med/p90 us | "
          "API busy % | sync ms | top API (ms) |", "|---|---|---|---|---|---|---|---|---|---|"]
    for t in R["threads"][:12]:
        L.append(f"| {t['tid']} | {t['name']} | {t['class']} ({fnum(100 * t['pf_frac'] if t['pf_frac'] is not None else None, 0)} % "
                 f"on prefill streams) | {t['graph_launches']} | {t['kernel_launches']} | "
                 f"{t['graph_iv_med_us']:.0f} / {t['graph_iv_p90_us']:.0f} | {t['graph_api_med_us']:.0f} / {t['graph_api_p90_us']:.0f} | "
                 f"{t['api_busy_pct']:.0f} | {t['sync_ms']:.0f} | " + ", ".join(f"{k} {v:.0f}" for k, v in t["top_api"]) + " |")
    if RA:
        L += ["", "Decode alone, host threads:", "", "| tid | name | class | graph launches | interval med/p90 us | "
              "cudaGraphLaunch med/p90 us | API busy % | sync ms |", "|---|---|---|---|---|---|---|---|"]
        for t in RA["threads"][:6]:
            L.append(f"| {t['tid']} | {t['name']} | {t['class']} | {t['graph_launches']} | {t['graph_iv_med_us']:.0f} / "
                     f"{t['graph_iv_p90_us']:.0f} | {t['graph_api_med_us']:.0f} / {t['graph_api_p90_us']:.0f} | "
                     f"{t['api_busy_pct']:.0f} | {t['sync_ms']:.0f} |")
    if R.get("osrt"):
        L += ["", "OS runtime (blocking) calls in the window: " + "; ".join(
            f"tid {t} {nm or ''} ({c}) {n} {v:.0f} ms" for t, nm, c, n, v in R["osrt"])]
    for c in ("prefill", "decode"):
        L += ["", f"## Top {c} kernels in the window (all GPUs)", "", "| kernel | n | ms | mean us | % of class |", "|---|---|---|---|---|"]
        for n, cnt, ms, us, p in R["top"][c]:
            L.append(f"| `{n[:70]}` | {cnt} | {ms:.1f} | {us:.1f} | {p:.1f} |")
    L += ["", "## Streams (classification check)", "",
          "| GPU | stream | class | priority | items | ms | graph % | stream waits | top item |", "|---|---|---|---|---|---|---|---|---|"]
    for s in R["streams"][:40]:
        L.append(f"| {s['dev']} | {s['stream']} | {s['class']} | {s['prio'] if s['prio'] is not None else '-'} | {s['items']} | "
                 f"{s['ms']:.1f} | {s['graph_pct']:.0f} | {s['waits']} | `{s['top'][:50]}` |")
    if len(R["streams"]) > 40:
        L.append(f"| ... | {len(R['streams']) - 40} more | | | | | | | |")
    if R["long"]:
        L += ["", "## Long items (> max-item-ms) or from before the capture: excluded above (persistent grids hold SMs)", "",
              "| GPU | stream | item | ms | grid | block | before capture |", "|---|---|---|---|---|---|---|"]
        for x in R["long"]:
            L.append(f"| {x['dev']} | {x['stream']} | `{x['name'][:50]}` | {x['ms']:.1f} | {x['grid']} | {x['block']} | "
                     f"{x['start_before_capture']} |")
    L += ["", "## Hints (heuristics, check against the tables)", ""] + [f"- {h}" for h in hints(R, RA)]
    return "\n".join(L) + "\n"


def hints(R, RA):
    H, devs = [], sorted(R["devs"])
    if not devs:
        return ["no GPU items in the window"]
    m = lambda k: statistics.mean(R["devs"][d][k] for d in devs)
    st = [x for x in (stretch(R["devs"][d]) for d in devs) if x]
    pf, dc, idl = m("prefill"), m("decode"), m("idle")
    H.append(f"mean over GPUs: busy {m('busy'):.0f} %, prefill {pf:.0f} %, decode {dc:.0f} %, both at once {m('both'):.0f} %, "
             f"idle {idl:.0f} % (decode pending {m('idle_dec_pending'):.0f}, prefill pending {m('idle_pf_pending'):.0f}, "
             f"nothing {m('idle_nothing'):.0f})")
    if st:
        s = statistics.mean(st)
        H.append(f"(a) SM sharing: decode items run {m('decode_beside_prefill'):.0f} % of their busy time beside prefill kernels; "
                 f"beside prefill they take x{s:.2f} as long as clear of it"
                 + (" -> SM occupancy by the prompt kernels slows decode kernels" if s > 1.3 else " -> little stretch: SMs are shared fairly"))
    sp = [R["devs"][d]["lat_split"] for d in devs if R["devs"][d]["launches"]]
    if sp:
        a_ = statistics.mean(x[0] for x in sp)
        i_ = statistics.mean(x[2] for x in sp)
        H.append(f"decode launch latency median {statistics.mean(R['devs'][d]['lat_med_us'] for d in devs):.0f} us; of it the GPU "
                 f"was busy with prefill {a_:.0f} %, idle {i_:.0f} %"
                 + (" -> decode work queues behind prompt kernels already on the GPU (a / d: no preemption, priority)" if a_ > 50
                    else " -> decode launches wait on something else than prompt kernels (b: events / hand-offs)" if i_ > 50 else ""))
    if m("idle_dec_pending") > 5:
        H.append(f"(b) GPUs idle {m('idle_dec_pending'):.0f} % of the window while a decode launch is pending: the windows wait on a "
                 "dependency (stream wait event / the previous stage's hand-off / a copy), not on SMs")
    if m("idle_nothing") > 10:
        H.append(f"(c) GPUs idle {m('idle_nothing'):.0f} % with nothing launched: host side (the pump issues the next window late; "
                 "see the host thread table: launch interval, sync ms) or the floor's pacing pause")
    dthr = [t for t in R["threads"] if t["class"] == "decode" and t["graph_launches"]]
    if dthr and RA:
        athr = [t for t in RA["threads"] if t["class"] == "decode" and t["graph_launches"]]
        if athr:
            H.append(f"(c) busiest decode thread: graph launch interval median {dthr[0]['graph_iv_med_us']:.0f} us beside the "
                     f"read vs {athr[0]['graph_iv_med_us']:.0f} us alone; cudaGraphLaunch {dthr[0]['graph_api_med_us']:.0f} vs "
                     f"{athr[0]['graph_api_med_us']:.0f} us; sync {dthr[0]['sync_ms']:.0f} ms")
    if R["window_ms"]:
        # per card and direction against that card's own link (pcie.txt from the window's prep; else assumed Gen4 x16)
        links, sec, parts, worst = R.get("links") or {}, R["window_ms"] / 1e3, [], 0.0
        for d in devs:
            mc = R["memcpy"].get(d, {})
            h = sum(b for (k, c), (n, b, t) in mc.items() if k in ("HtoD", "UVM-HtoD")) / 1e9 / sec
            o = sum(b for (k, c), (n, b, t) in mc.items() if k in ("DtoH", "UVM-DtoH")) / 1e9 / sec
            ln = links.get((R.get("bus") or {}).get(d))
            gen, wid = ln if ln else (4, 16)
            cap = PCIE_GBS.get(gen, 1.969) * wid * 0.8           # ~80 % of the raw rate is what DMA reaches
            u = max(h, o) / cap if cap else 0
            worst = max(worst, u)
            parts.append(f"GPU {d} {h:.2f} HtoD / {o:.2f} DtoH GB/s of ~{cap:.0f} (Gen{gen} x{wid}{'' if ln else ', assumed'}) "
                         f"= {100 * u:.0f} %")
        H.append("(b) PCIe per card over the window: " + "; ".join(parts) + " -> "
                 + ("a link near saturation: K/V streaming / staging can hold decode copies" if worst > 0.6
                    else "noticeable link load (check the copy timing vs decode gaps)" if worst > 0.3 else "far from saturation"))
    pr = collections.defaultdict(set)
    for s in R["streams"]:
        if s["prio"] is not None:
            pr[s["class"].split(" -> ")[-1].split(" ")[0]].add(s["prio"])
    if pr:
        H.append("(d) stream priorities by class: " + ", ".join(f"{c} {sorted(v)}" for c, v in pr.items() if v)
                 + " (lower = greater; equal sets mean no priority between decode and the read)")
    if R["n_long"]:
        H.append(f"{R['n_long']} long/artifact items excluded (see the table): a real persistent grid there would hold SMs for its whole life")
    if R["mode"] == "graph":   # right after the mean line: it qualifies every share above and below
        H.insert(1, "graph-level trace: each decode item is a whole CUDA graph from its first to its last node, including the "
                 "event waits inside it - busy, 'both at once', 'decode beside prefill' and the stretch are UPPER bounds and "
                 "idle a lower bound; use the node-level capture (NSYS) for (a) and take only host-side timing (c) from here")
    if R["mode"] == "node":
        H.append("node-level graph trace adds host overhead per graph launch (cudaGraphLaunch several x slower than untraced): "
                 "host-side numbers (c) are inflated - compare with the graph-mode capture (NSYSG)")
    return H


# ------------------------------------------------------------------------------------------------------ commands
def cmd_report(a):
    s2 = json.load(open(a.s2)) if a.s2 and os.path.exists(a.s2) else None
    T = Trace(a.read, a.max_item_ms)
    R = analyze(T, a, s2)
    RA = None
    if a.alone and os.path.exists(a.alone):
        TA = Trace(a.alone, a.max_item_ms)
        a2 = argparse.Namespace(**{**vars(a), "t0_ms": None, "t1_ms": None})
        RA = analyze(TA, a2, None)
    md = md_report(R, RA, a.label, s2)
    if a.out:
        Path(a.out).write_text(md)
        json.dump({"read": strip(R), "alone": strip(RA) if RA else None}, open(Path(a.out).with_suffix(".json"), "w"), indent=1,
                  default=str)
    else:
        sys.stdout.write(md)
    for h in hints(R, RA)[:4]:
        print(f"==> {a.label or Path(a.read).stem}: {h}")
    return R, RA


def strip(R):
    if not R:
        return R
    R = dict(R)
    R["devs"] = {d: {k: v for k, v in D.items() if k != "dec_names"} for d, D in R["devs"].items()}
    R["memcpy"] = {d: {f"{k}|{c}": v for (k, c), v in m.items()} for d, m in R["memcpy"].items()}
    return R


VARIANTS = (("s2", "4 streams, 100K read"), ("s2x8", "8 streams, 100K read"), ("s2r24", "4 streams, 24K read (inside --kv-resident)"))


def cmd_bench(a, out=None):
    d = Path(a.dir)
    arms = a.arms.split() if a.arms else sorted(p.name for p in d.iterdir() if p.is_dir() and (p / "config.json").exists())
    L = ["## s2: decode beside one cold read (per arm and variant)", "",
         "decode = tok/s per decoding answer stream (/metrics); % = during / alone; occ = mean streams decoding; lanes: the 4-stream "
         "alone baseline runs as spec lanes (MTP), the 8-stream one as batch windows; during a read the lanes are off.", "",
         "| arm | variant | decode alone | during read | % | occ / restarts | after | read tok | read tok/s | x solo | read s | "
         "36-tok TTFT / done (during read?) | engine overlapped / gives way / floor idle % | hooks |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for arm in arms:
        for v, desc in VARIANTS:
            p = d / arm / f"{v}.json"
            if not p.exists():
                continue
            try:
                j = json.load(open(p))
            except (OSError, ValueError):
                L.append(f"| {arm} | {v} | unreadable | | | | | | | | | | | |")
                continue
            r, sh, lg, x = j.get("read") or {}, j.get("short") or {}, j.get("log") or {}, j.get("dec_during_x") or {}
            hk = ", ".join(f"{k} {h.get('rc')}" for k, h in (j.get("hooks") or {}).items()) or "-"
            L.append(f"| {arm} | {v} | {j.get('dec_alone')} | {j.get('dec_during')} | {j.get('dec_pct')} | {x.get('occ')} / "
                     f"{x.get('restarts')} | {j.get('dec_after')} | {r.get('prompt_tokens')} | {r.get('tps')} | {j.get('read_vs_solo')} | "
                     f"{fnum(r.get('ttft'), 1)} | {fnum(sh.get('ttft'), 2)} / {fnum(sh.get('dur'), 2)} ({j.get('short_during_read')}) | "
                     f"{lg.get('overlapped')} / {lg.get('gives_way')} / {lg.get('floor_idle_mean')} | {hk}"
                     + (f" PARTIAL: {j['partial'][:60]}" if j.get("partial") else "") + " |")
    md = "\n".join(L) + "\n"
    if out is None and not getattr(a, "out", None):
        sys.stdout.write(md)
    elif out is None:
        Path(a.out).write_text(md)
    return md


def cmd_window(a):
    d = Path(a.dir)
    arms = a.arms.split() if a.arms else sorted(p.name for p in d.iterdir() if p.is_dir() and (p / "config.json").exists())
    parts = [f"# P0 window {d.name}", "", f"arms: {' '.join(arms)}", "", cmd_bench(a, out=False)]
    parts += ["## nsys captures", ""]
    found = False
    for arm in arms:
        nd = d / arm / "nsys"
        for v, desc in VARIANTS:
            rd = nd / f"{v}-read.sqlite"
            if not rd.exists():
                continue
            found = True
            if (nd / "INVALID").exists():
                parts += [f"### {arm} {v}: **nsys data INVALID** ({(nd / 'INVALID').read_text().strip()}) - analysed anyway", ""]
            al = nd / f"{v}-alone.sqlite"
            ra = argparse.Namespace(**{**vars(a), "read": str(rd), "alone": str(al) if al.exists() else "",
                                       "pcie": getattr(a, "pcie", "") or str(d / "pcie.txt"),
                                       "s2": str(d / arm / f"{v}.json"), "label": f"{arm} {v} ({desc})",
                                       "out": str(nd / f"{v}-report.md")})
            try:
                R, RA = cmd_report(ra)
                parts += [f"### {arm} {v} ({desc}): [{nd / (v + '-report.md')}]({nd / (v + '-report.md')})", ""]
                parts += [f"- {h}" for h in hints(R, RA)] + [""]
            except Exception as e:  # noqa: BLE001 - one bad capture must not stop the summary
                parts += [f"### {arm} {v}: analysis failed: {type(e).__name__}: {e}", ""]
    if not found:
        parts.append("(no exported captures: <arm>/nsys/<variant>-read.sqlite)")
    md = "\n".join(parts) + "\n"
    if a.out:
        Path(a.out).write_text(md)
    else:
        sys.stdout.write(md)
    return 0


# ------------------------------------------------------------------------------------------------------ selftest
def make_db(path, mode, prefill=True, n_dev=2, dur_ms=100, mixed=False):
    """A tiny synthetic nsys export with the real table / column names (nsys 2025.3): mode 'node' (graph nodes as kernels)
    or 'graph' (GRAPH_TRACE rows).  Read thread 7001 launches prompt kernels (stream 10+d) 0-6 ms of every 10 ms; decode
    thread 7002 launches a graph (stream 11+d) every 5 ms: 2 kernels of 1 ms, 2 ms when they overlap the prompt kernel."""
    if os.path.exists(path):
        os.remove(path)
    db = sqlite3.connect(path)
    x = db.execute
    x("create table StringIds (id integer primary key, value text)")
    x("create table CUPTI_ACTIVITY_KIND_KERNEL (start int, end int, deviceId int, contextId int, greenContextId int, streamId int, "
      "correlationId int, globalPid int, demangledName int, shortName int, mangledName int, gridX int, gridY int, gridZ int, "
      "blockX int, blockY int, blockZ int, graphNodeId int)")
    x("create table CUPTI_ACTIVITY_KIND_RUNTIME (start int, end int, eventClass int, globalTid int, correlationId int, nameId int, "
      "returnValue int, callchainId int)")
    x("create table CUPTI_ACTIVITY_KIND_MEMCPY (start int, end int, deviceId int, contextId int, greenContextId int, streamId int, "
      "correlationId int, globalPid int, bytes int, copyKind int, srcKind int, dstKind int)")
    x("create table CUPTI_ACTIVITY_KIND_GRAPH_TRACE (start int, end int, deviceId int, contextId int, greenContextId int, "
      "streamId int, correlationId int, globalPid int, graphId int, graphExecId int)")
    x("create table ENUM_CUDA_MEMCPY_OPER (id int, name text, label text)")
    x("insert into ENUM_CUDA_MEMCPY_OPER values (1, 'CUDA_MEMCPY_KIND_HTOD', 'Host-to-Device'), (2, 'CUDA_MEMCPY_KIND_DTOH', 'Device-to-Host')")
    x("create table TARGET_INFO_CUDA_STREAM (streamId int, hwId int, vmId int, processId int, contextId int, priority int, flag int)")
    x("create table ThreadNames (nameId int, priority int, globalTid int)")
    x("create table TARGET_INFO_GPU (vmId int, id int, name text, busLocation text, smCount int)")
    for d, b in enumerate(("00000000:01:00.0", "00000000:4D:00.0")[:n_dev]):
        x("insert into TARGET_INFO_GPU values (0, ?, 'NVIDIA GeForce RTX 3090', ?, 82)", (d, b))
    x("create table TARGET_INFO_SESSION_START_TIME (utcEpochNs int, utcTime text, localTime text)")
    x("insert into TARGET_INFO_SESSION_START_TIME values (1796000000000000000, '', '')")
    names = {"mul_mat_q_tab": 1, "native_gu_multi_kernel": 2, "native_down_multi_kernel": 3, "cudaGraphLaunch_v10000": 4,
             "cudaLaunchKernel_v7000": 5, "pump": 6, "read": 7, "wait_flag_kernel": 8}
    x("insert into StringIds values " + ",".join(f"({i}, '{n}')" for n, i in names.items()))
    pid = 4242
    gpid = pid << 24
    g_r, g_d = gpid | 7001, gpid | 7002
    x("insert into ThreadNames values (6, 0, ?), (7, 0, ?)", (g_d, g_r))
    for d in range(n_dev):
        x("insert into TARGET_INFO_CUDA_STREAM values (?, 0, 0, ?, 1, 0, 2), (?, 0, 0, ?, 1, ?, 2)",
          (10 + 10 * d, pid, 11 + 10 * d, pid, (1 << 32) - 5))
    corr, t0, MSi = 1, 1_000_000_000, 1_000_000
    pf_iv = []
    for d in range(n_dev):
        if not prefill:
            continue
        for k in range(dur_ms // 10):
            s = t0 + k * 10 * MSi
            x("insert into CUPTI_ACTIVITY_KIND_RUNTIME values (?, ?, 0, ?, ?, 5, 0, 0)", (s - 50_000, s - 40_000, g_r, corr))
            x("insert into CUPTI_ACTIVITY_KIND_KERNEL (start, end, deviceId, streamId, correlationId, globalPid, shortName, "
              "demangledName, gridX, gridY, gridZ, blockX, blockY, blockZ, graphNodeId) values (?, ?, ?, ?, ?, ?, 1, 1, 82, 1, 1, "
              "256, 1, 1, NULL)", (s, s + 6 * MSi, d, 10 + 10 * d, corr, gpid))
            x("insert into CUPTI_ACTIVITY_KIND_MEMCPY values (?, ?, ?, 1, 0, ?, ?, ?, 1000000, 1, 0, 0)",
              (s + 7 * MSi, s + 7 * MSi + 80_000, d, 10 + 10 * d, corr + 500000, gpid))
            pf_iv.append((d, s, s + 6 * MSi))
            corr += 1
    for d in range(n_dev):
        for k in range(dur_ms // 5):      # every 10 ms one window at +0.5 ms (inside the prompt kernel) and one at +6.5 (clear)
            s = t0 + (k // 2) * 10 * MSi + (500_000 if k % 2 == 0 else 6_500_000)
            x("insert into CUPTI_ACTIVITY_KIND_RUNTIME values (?, ?, 0, ?, ?, 4, 0, 0)", (s - 300_000, s - 200_000, g_d, corr))
            beside = any(dd == d and a <= s < b for dd, a, b in pf_iv)
            L = 2 * MSi if beside else MSi
            ks = [(s, s + L, 2), (s + L, s + 2 * L, 3)]
            if mode == "node":
                for j, (a_, b_, nm) in enumerate(ks):
                    x("insert into CUPTI_ACTIVITY_KIND_KERNEL (start, end, deviceId, streamId, correlationId, globalPid, shortName, "
                      "demangledName, gridX, gridY, gridZ, blockX, blockY, blockZ, graphNodeId) values (?, ?, ?, ?, ?, ?, ?, ?, 64, 1, "
                      "1, 128, 1, 1, ?)", (a_, b_, d, 11 + 10 * d, corr, gpid, nm, nm, 100 + j))
            else:
                x("insert into CUPTI_ACTIVITY_KIND_GRAPH_TRACE values (?, ?, ?, 1, 0, ?, ?, ?, 9, 9)",
                  (ks[0][0], ks[-1][1], d, 11 + 10 * d, corr, gpid))
            corr += 1
    if mixed:   # the decode thread also puts a few graphs on GPU 0's prompt stream (a shared stream beside the read)
        for k in range(3):
            s = t0 + k * 10 * MSi + 8 * MSi
            x("insert into CUPTI_ACTIVITY_KIND_RUNTIME values (?, ?, 0, ?, ?, 4, 0, 0)", (s - 300_000, s - 200_000, g_d, 800000 + k))
            x("insert into CUPTI_ACTIVITY_KIND_KERNEL (start, end, deviceId, streamId, correlationId, globalPid, shortName, "
              "demangledName, gridX, gridY, gridZ, blockX, blockY, blockZ, graphNodeId) values (?, ?, 0, 10, ?, ?, 2, 2, 64, 1, "
              "1, 128, 1, 1, 100)", (s, s + MSi, 800000 + k, gpid))
    # an artifact: a graph-node kernel "from before the capture" lasting 5 s (as the real exports show)
    x("insert into CUPTI_ACTIVITY_KIND_KERNEL (start, end, deviceId, streamId, correlationId, globalPid, shortName, demangledName, "
      "gridX, gridY, gridZ, blockX, blockY, blockZ, graphNodeId) values (?, ?, 0, 11, 999999, ?, 8, 8, 1, 1, 1, 32, 1, 1, 5)",
      (t0 - 4_000 * MSi, t0 + 1_000 * MSi, gpid))
    db.commit()
    db.close()


def cmd_selftest(a):
    tmp = Path(tempfile.mkdtemp(prefix="p0sel-", dir=a.dir or None))     # (--dir: where the synthetic files go)
    ok = True

    def check(c, msg):
        nonlocal ok
        print(f"  {'ok  ' if c else 'FAIL'} {msg}")
        ok = ok and bool(c)

    base = dict(alone="", s2="", label="", out="", t0_ms=None, t1_ms=None, prefill_streams="", decode_streams="",
                read_tids="", decode_tids="", class_by="thread", max_item_ms=50.0, top=8)
    for mode in ("node", "graph"):
        rd, al = tmp / f"read-{mode}.sqlite", tmp / f"alone-{mode}.sqlite"
        make_db(rd, mode, prefill=True)
        make_db(al, mode, prefill=False)
        ns = argparse.Namespace(**{**base, "read": str(rd), "alone": str(al), "out": str(tmp / f"report-{mode}.md"),
                                   "label": f"selftest {mode}"})
        print(f"== {mode}")
        R, RA = cmd_report(ns)
        D0 = R["devs"][0]
        check(R["mode"] == mode, f"trace mode {R['mode']}")
        check(R["n_long"] == 1, f"artifact excluded ({R['n_long']})")
        check(55 <= D0["prefill"] <= 65, f"GPU0 prefill busy {D0['prefill']:.1f} % (~60)")
        check(D0["decode"] > 20, f"GPU0 decode busy {D0['decode']:.1f} %")
        check(D0["both"] > 10, f"GPU0 decode beside prefill {D0['both']:.1f} %")
        cls = {(s["dev"], s["stream"]): s["class"] for s in R["streams"]}
        check(cls.get((0, 10)) == "prefill" and cls.get((0, 11)) == "decode", f"stream classes {cls}")
        th = {t["tid"]: t["class"] for t in R["threads"]}
        check(th.get(7001) == "read" and th.get(7002) == "decode", f"thread classes {th}")
        if mode == "node":
            s = stretch(D0)
            check(s is not None and 1.8 <= s <= 2.2, f"decode kernel stretch beside prefill {s}")
            v = vs_alone(D0, RA["devs"][0])
            check(v is not None and v > 1.2, f"decode kernel duration vs alone x{v}")
        check(abs(D0["launch_rate"] - 200) < 15, f"decode launches/s {D0['launch_rate']:.0f} (~200)")
        mc = R["memcpy"][0].get(("HtoD", "prefill"))
        check(mc is not None and mc[0] >= 8, f"HtoD memcpy on the prefill stream {mc}")
        check(RA["devs"][0]["prefill"] == 0, "alone capture: no prefill")
        check((tmp / f"report-{mode}.md").stat().st_size > 1000, f"report written {tmp / f'report-{mode}.md'}")
    # graph items on a prompt-majority stream are classed by the launching thread
    md = tmp / "mixed.sqlite"
    make_db(md, "node", mixed=True)
    T = Trace(md)
    scls, tcls, ic = classify(T, argparse.Namespace(**base))
    check(scls.get((0, 10)) == "prefill" and ic(0, 10, 800000, 100) == "decode" and ic(0, 10, 1, None) == "prefill",
          "decode-thread graph on a prefill stream -> decode, prompt kernel -> prefill")
    # the s2 clock mapping: accepted when the prompt kernels start at the mapped send, rejected (note) 600 ms off
    lg = tmp / "long.sqlite"
    make_db(lg, "node", dur_ms=2000)
    for t_send, want in ((1796000001.0, True), (1796000001.6, False)):
        T = Trace(lg)
        R = analyze(T, argparse.Namespace(**base, pcie=""), {"read": {"t_send": t_send, "t_first": 1796000002.99}})
        got = R["window_src"].startswith("the read's send")
        check(got == want and (want or any("clock mapping" in n for n in R["notes"])),
              f"s2 clock mapping send {t_send}: {R['window_src'][:60]} {R['notes'][-1:] if not want else ''}")
    # PCIe judged per card against its own link (pcie.txt: GPU 1 = bus 4d at Gen4 x8)
    pc = tmp / "pcie.txt"
    pc.write_text("0, 00000000:01:00.0, 3, 3, 16, 16\n1, 00000000:4D:00.0, 4, 4, 8, 16\n")
    R = analyze(Trace(lg), argparse.Namespace(**base, pcie=str(pc)))
    h = " ".join(hints(R, None))
    check("GPU 0" in h and "Gen3 x16" in h and "Gen4 x8" in h and "assumed" not in h, "PCIe per card with the links from pcie.txt")
    # the window summary over a fake window dir
    wd = tmp / "win"
    (wd / "NSYS" / "nsys").mkdir(parents=True)
    (wd / "NSYS" / "config.json").write_text("{}")
    os.replace(tmp / "read-node.sqlite", wd / "NSYS" / "nsys" / "s2-read.sqlite")
    os.replace(tmp / "alone-node.sqlite", wd / "NSYS" / "nsys" / "s2-alone.sqlite")
    json.dump({"dec_alone": 81.9, "dec_during": 25.8, "dec_pct": 31.5, "dec_during_x": {"occ": 4.0, "restarts": 0},
               "read": {"prompt_tokens": 100877, "tps": 4898.2, "ttft": 20.6, "t_send": 1796000001.0, "t_first": 1796000001.05},
               "short": {"ttft": 0.86, "dur": 2.33}, "log": {"overlapped": 2, "gives_way": 0},
               "hooks": {"alone": {"rc": 0}, "read": {"rc": 0}}, "args": {"decoders": 4}}, open(wd / "NSYS" / "s2.json", "w"))
    ns = argparse.Namespace(**{**base, "dir": str(wd), "arms": "", "out": str(wd / "summary.md")})
    cmd_window(ns)
    sm = (wd / "summary.md").read_text()
    check("| NSYS | s2 |" in sm and "### NSYS s2" in sm, f"window summary {wd / 'summary.md'}")
    print(f"selftest {'PASS' if ok else 'FAIL'} ({tmp})")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["report", "bench", "window", "selftest"])
    ap.add_argument("--read", default="")
    ap.add_argument("--alone", default="")
    ap.add_argument("--s2", default="", help="the variant's perf3_bench JSON (context; read window by the clock if it maps)")
    ap.add_argument("--label", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--dir", default="")
    ap.add_argument("--arms", default="")
    ap.add_argument("--t0-ms", type=float, default=None, help="window start, ms after the capture start (default: prefill extent)")
    ap.add_argument("--t1-ms", type=float, default=None)
    ap.add_argument("--prefill-streams", default="", help="dev:stream,... forced prefill")
    ap.add_argument("--decode-streams", default="", help="dev:stream,... forced decode")
    ap.add_argument("--read-tids", default="")
    ap.add_argument("--decode-tids", default="")
    ap.add_argument("--class-by", choices=["thread", "stream"], default="thread")
    ap.add_argument("--max-item-ms", type=float, default=50.0)
    ap.add_argument("--top", type=int, default=12)
    ap.add_argument("--pcie", default="", help="nvidia-smi pcie table (window-p0.sh's pcie.txt; window: <dir>/pcie.txt)")
    a = ap.parse_args()
    if a.cmd == "selftest":
        return cmd_selftest(a)
    if a.cmd == "report":
        if not a.read:
            ap.error("report needs --read")
        cmd_report(a)
        return 0
    if not a.dir:
        ap.error(f"{a.cmd} needs --dir")
    if a.cmd == "bench":
        cmd_bench(a)
        return 0
    return cmd_window(a)


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""fs_bench.py - the fresh-start (FS) window's workload and process facts (window-fs.sh, README-fs.md; pre-registered
2026-12-05 before any data of the FS window).

Why: the l7 window (linux/results/l7-window-20261205-153600) ended INCONCLUSIVE only on the full give-back classes, because
BASE and BASE2 (the same binary, two fresh starts) drifted 10.9 % (32K) / 16.1 % (128K).  Per start all 5 reps were alike;
copy_ms was 126-130 ms in most starts but 147 (BASE) / 190 (L7ON2).  The give-back time depends on the process start.  The FS
window therefore measures only the full give-back over many independent fresh starts (12, balanced pairs) and records the
process facts of each start (Fable-5.2 #23719 / #23723).

  run     per start, the l7 window's full give-back block and nothing else (no T1 / T2, sibling, P-B or L7 cell): per size in
          --sizes order (128000, then 32000) a warm-up (a cold read of D = l6s_giveback_bench.conv(run_id, size), untimed),
          one pause, then --full-reps x l6s_giveback_bench.one_full (UNCHANGED: A = D + q_full(r), thinking off, streamed; B a
          short cold request --b-after s after A's first text; A's reply ends in a slot, B ends first, A's slot gives back
          'all it holds, and N checkpoint(s) of its own[, moved]').  The same --run-id for every arm: the same prompts.
          With --engine-pid, the engine log tail samples every engine thread's last CPU (/proc/PID/task/*/stat field 39)
          the moment it reads a full give-back line (tokens >= 1000), i.e. right after that rep's give-back - from the tail's
          own thread, so one_full's timing is unchanged (Fable-5.2 #23723 (2)).  Each scored full gets its sample
          (cpu_sample, matched by slot / tokens / total_ms).  gb.json keeps l6s_giveback_bench's layout (sizes[size].full,
          reps []) so l6s_summary / l7_summary's Arm reads it unchanged.
  facts   one snapshot of the process facts (Fable-5.2 #23719 / #23723): /proc/meminfo (MemAvailable, Cached, Buffers,
          AnonHugePages, HugePages_*, Hugetlb, ...), THP settings, the engine's /proc/PID/status (VmRSS, VmHWM, VmPin, VmLck,
          HugetlbPages, RssAnon / RssFile, Threads, ctxt switches, Cpus_allowed_list), per engine thread name, state,
          Cpus_allowed_list and last CPU, nvidia-smi per card (memory used / free, pcie.link.gen / width current and max;
          Fable-5.2 #23723 (3)).  --smaps also reads /proc/PID/smaps_rollup (AnonHugePages, Rss, Pss, Locked): it walks all
          page tables under the mmap read lock, so the window calls it ONLY after the arm's last scored rep (#23723 (1)).
  cpus    once per window: per CPU its thread_siblings_list, core_id, die_id and L3 shared_cpu_list; NUMA nodes.

Talks to 127.0.0.1:8091 only (8090 and any other host / port are refused).  Standard library only (+ l6s_giveback_bench.py
and its perf3_bench.py, loaded from this directory by path).
"""
import argparse, json, os, re, signal, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _load(name, fn):
    import importlib.util
    sp = importlib.util.spec_from_file_location(name, HERE / fn)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


GB = _load("l6s_giveback_bench", "l6s_giveback_bench.py")   # (unchanged) one_full, LogTail, conv, body, the time model
PB = GB.PB
say = GB.say

FULL_MIN_TOKENS = 1000           # a full give-back line (as one_full's pick: tokens >= min(1000, size // 2))
MEMINFO_KEYS = ("MemTotal", "MemFree", "MemAvailable", "Buffers", "Cached", "SwapCached", "Active(file)", "Inactive(file)",
                "AnonPages", "Mapped", "Shmem", "Mlocked", "Unevictable", "AnonHugePages", "ShmemHugePages", "FileHugePages",
                "HugePages_Total", "HugePages_Free", "HugePages_Rsvd", "HugePages_Surp", "Hugepagesize", "Hugetlb")
STATUS_KEYS = ("VmPeak", "VmSize", "VmLck", "VmPin", "VmHWM", "VmRSS", "RssAnon", "RssFile", "RssShmem", "HugetlbPages",
               "Threads", "Cpus_allowed_list", "Mems_allowed_list", "voluntary_ctxt_switches", "nonvoluntary_ctxt_switches")
SMAPS_KEYS = ("Rss", "Pss", "Pss_Anon", "Pss_File", "Anonymous", "AnonHugePages", "ShmemPmdMapped", "FilePmdMapped",
              "Shared_Hugetlb", "Private_Hugetlb", "Swap", "Locked")
SMI_Q = "index,memory.used,memory.free,pcie.link.gen.current,pcie.link.width.current,pcie.link.gen.max,pcie.link.width.max"
SMI_KEYS = ("index", "mem_used_mib", "mem_free_mib", "pcie_gen", "pcie_width", "pcie_gen_max", "pcie_width_max")


# ---- /proc readers (each read is a single small file; a vanished thread / process is skipped) ----------------------------
def _read(p):
    try:
        with open(p, "rb") as fh:
            return fh.read().decode(errors="replace")
    except OSError:
        return None


def kv_file(p, keys):
    """'Key:   value [kB]' lines -> {key: int kB / int / str} for the wanted keys"""
    t, out = _read(p), {}
    if t is None:
        return None
    for ln in t.splitlines():
        k, _, v = ln.partition(":")
        if k in keys:
            v = v.strip()
            m = re.fullmatch(r"(\d+)(?: kB)?", v)
            out[k] = int(m.group(1)) if m else v
    return out


def stat_cpu(text):
    """/proc/.../stat -> (state, last CPU = field 39); comm may hold spaces / parentheses: split after the LAST ')'"""
    if not text:
        return None, None
    rest = text[text.rfind(")") + 2:].split()
    try:
        return rest[0], int(rest[36])           # rest[0] = field 3 (state), rest[36] = field 39 (processor)
    except (IndexError, ValueError):
        return None, None


def threads(pid, full=True):
    """[[tid, comm, last_cpu]] (full: also state and Cpus_allowed_list) of every thread of pid"""
    out = []
    try:
        tids = sorted(int(x) for x in os.listdir(f"/proc/{pid}/task"))
    except (OSError, ValueError):
        return out
    for t in tids:
        st, cpu = stat_cpu(_read(f"/proc/{pid}/task/{t}/stat"))
        comm = (_read(f"/proc/{pid}/task/{t}/comm") or "?").strip()
        if cpu is None:
            continue
        if full:
            s = kv_file(f"/proc/{pid}/task/{t}/status", ("Cpus_allowed_list",)) or {}
            out.append([t, comm, cpu, st, s.get("Cpus_allowed_list")])
        else:
            out.append([t, comm, cpu])
    return out


def smi():
    try:
        r = subprocess.run(["nvidia-smi", f"--query-gpu={SMI_Q}", "--format=csv,noheader,nounits"], capture_output=True,
                           text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    out = []
    for ln in r.stdout.splitlines():
        v = [x.strip() for x in ln.split(",")]
        if len(v) != len(SMI_KEYS):
            continue
        out.append({k: (int(x) if re.fullmatch(r"\d+", x) else x) for k, x in zip(SMI_KEYS, v)})
    return out


def facts(pid, phase, smaps=False, boot_s=None):
    t0 = time.time()
    f = {"t": round(t0, 3), "phase": phase, "pid": pid, "boot_s": boot_s,
         "meminfo": kv_file("/proc/meminfo", MEMINFO_KEYS),
         "thp": {k: (_read(f"/sys/kernel/mm/transparent_hugepage/{k}") or "").strip() for k in ("enabled", "defrag")},
         "smi": smi()}
    if pid:
        f["exe"] = os.path.realpath(f"/proc/{pid}/exe") if os.path.exists(f"/proc/{pid}/exe") else None
        f["status"] = kv_file(f"/proc/{pid}/status", STATUS_KEYS)
        f["threads"] = threads(pid, full=True)
        if smaps:                     # (after the arm's last scored rep only: it walks every page table under mmap_lock)
            f["smaps_rollup"] = kv_file(f"/proc/{pid}/smaps_rollup", SMAPS_KEYS)
    f["took_ms"] = round((time.time() - t0) * 1000.0, 1)
    return f


def cpu_topology():
    base, cpus = Path("/sys/devices/system/cpu"), {}
    for d in sorted(base.glob("cpu[0-9]*"), key=lambda p: int(p.name[3:])):
        n = int(d.name[3:])
        rd = lambda q: (_read(d / q) or "").strip() or None   # noqa: E731
        cpus[n] = {"siblings": rd("topology/thread_siblings_list"), "core_id": rd("topology/core_id"),
                   "die_id": rd("topology/die_id"), "pkg": rd("topology/physical_package_id"),
                   "l3": rd("cache/index3/shared_cpu_list")}
    nodes = sorted(p.name for p in Path("/sys/devices/system/node").glob("node[0-9]*"))
    return {"t": round(time.time(), 3), "cpus": cpus, "numa_nodes": nodes, "online": (_read(base / "online") or "").strip()}


def cpulist(s):
    """'0-3,64-67' -> {0, 1, 2, 3, 64, 65, 66, 67}"""
    out = set()
    for part in (s or "").split(","):
        part = part.strip()
        if not part:
            continue
        a, _, b = part.partition("-")
        out |= set(range(int(a), int(b or a) + 1))
    return out


# ---- the engine log tail with the per-rep CPU sample ------------------------------------------------------------------
class FsTail(GB.LogTail):
    """l6s_giveback_bench.LogTail + a thread-CPU sample taken in the tail's own thread the moment a full give-back line
    (tokens >= FULL_MIN_TOKENS) is parsed"""

    def __init__(self, path, pid):
        super().__init__(path)
        self.pid, self.samples = pid, []

    def feed(self, data, t):
        with self.lock:
            n0 = len(self.lines)
        super().feed(data, t)
        if not self.pid:
            return
        with self.lock:
            new = [dict(x) for x in self.lines[n0:] if x["kind"] == "gb" and x.get("cls") == "full" and x["tokens"] >= FULL_MIN_TOKENS]
        for g in new:
            ts = time.time()
            th = threads(self.pid, full=False)
            self.samples.append({"t_line": round(g["t"], 4), "dt_ms": round((ts - g["t"]) * 1000.0, 1),
                                 "took_ms": round((time.time() - ts) * 1000.0, 1), "slot": g["slot"], "tokens": g["tokens"],
                                 "total_ms": g["total_ms"], "copy_ms": g.get("copy_ms"), "threads": th})


def sample_of(samples, gb):
    if not gb:
        return None
    for s in samples:
        if s["slot"] == gb.get("slot") and s["tokens"] == gb.get("tokens") and abs(s["total_ms"] - gb["total_ms"]) < 0.051:
            return s
    return None


# ---- time model (seconds) -----------------------------------------------------------------------------------------------
def sizes_of(a):
    return [int(x) for x in a.sizes.split(",") if x.strip()]


def size_s(a, size):
    """warm-up + 1 pause + full_reps x one_full, as run() runs it (l6s_giveback_bench's own warm_s / full_s)"""
    return GB.warm_s(a, size) + a.pause + a.full_reps * GB.full_s(a, size)


def est(a):
    return int(sum(size_s(a, s) for s in sizes_of(a)) + 10)


def left(a):
    return float("inf") if not a.deadline else a.deadline - time.time()


def run(a, out):
    m = PB.model_of(a)
    tail = FsTail(a.engine_log, a.engine_pid).start()
    a.reps = 0                         # (gb.json args: no T2 rep planned; l6s_summary's expected sets read reps / full_reps)
    res = {"label": a.label, "run_id": a.run_id, "args": vars(a), "model": m, "sizes": {}, "partial": False, "fs": True,
           "t_start": time.time()}
    stop = {"why": None}

    def on_int(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGINT, on_int)
    try:
        for size in sizes_of(a):
            need = size_s(a, size) + 10
            if left(a) < need:
                say(f"==> fs {size // 1000}K: SKIP (needs ~{need:.0f} s, {left(a):.0f} s left before the deadline) WARN")
                res["sizes"][str(size)] = {"skipped": True}
                continue
            d = GB.conv(a.run_id, size)
            S = res["sizes"][str(size)] = {"reps": [], "full": [], "skipped": False}
            w = PB.request(a.url, GB.body(m, d + [GB.ASK_WARM], 1, False), 900)     # cold read, untimed
            S["warm"] = PB.slim(w)
            say(f"  [fs {size // 1000}K] warm: {w.get('prompt_tokens')} tokens in {w['dur']:.1f} s {w.get('err') or ''}")
            time.sleep(a.pause)
            for r in range(a.full_reps):
                if left(a) < GB.full_s(a, size) + 10:
                    say(f"==> fs {size // 1000}K full: deadline - {r} of {a.full_reps} done WARN")
                    S.setdefault("trimmed", []).append(f"full {r} of {a.full_reps}")
                    break
                fr = GB.one_full(a, m, tail, size, r, d)
                fr["cpu_sample"] = sample_of(tail.samples, fr.get("gb"))
                S["full"].append(fr)
                g = fr.get("gb")
                say(f"  [fs {size // 1000}K full {r}] {'ok' if fr['valid'] else fr['why']}"
                    + (f" ({g['tokens']} tok {g['total_ms']} ms path {g.get('path')} copy {g.get('copy_ms')} {g.get('what')})" if g else "")
                    + ("" if not a.engine_pid else (f"; cpu sample {len(fr['cpu_sample']['threads'])} threads, {fr['cpu_sample']['dt_ms']} ms after the line"
                                                     if fr["cpu_sample"] else "; no cpu sample")))
            ok = [x for x in S["full"] if x["valid"]]
            own = [x for x in ok if re.match(r"all it holds, and \d+ checkpoints? of its own", x["gb"].get("what") or "")]
            p50 = GB.pct([x["gb"]["total_ms"] for x in own], 50)
            cp = GB.pct([x["gb"]["copy_ms"] for x in own if x["gb"].get("copy_ms") is not None], 50)
            say(f"==> fs {size // 1000}K full: {len(ok)} of {len(S['full'])} valid, {len(own)} own-checkpoint, total ms p50 "
                f"{'-' if p50 is None else f'{p50:.1f}'}, copy_ms p50 {'-' if cp is None else f'{cp:.1f}'} INFO")
    except KeyboardInterrupt:
        res["partial"] = True
        stop["why"] = "SIGINT"
        say("==> fs: interrupted (SIGINT): partial results kept WARN")
    except Exception as e:  # noqa: BLE001
        res["partial"] = True
        stop["why"] = f"{type(e).__name__}: {e}"
        say(f"==> fs: error {stop['why']}: partial results kept FAIL")
    finally:
        tail.close()
        res["samples"] = tail.samples
        res["startup"] = [{k: v for k, v in x.items() if k != "t"} for x in tail.kinds("startup")]
        res["t_end"] = time.time()
        res["stop"] = stop["why"]
        Path(out).write_text(json.dumps(res, indent=1))
    say(f"==> fs: done{' (partial)' if res['partial'] else ''}: {len(tail.samples)} cpu sample(s) INFO")
    return 0 if not res["partial"] else 1


def plan(a):
    say(f"  [fs] key {a.run_id}; sizes {', '.join(f'{s // 1000}K' for s in sizes_of(a))} in this order; per size: warm-up (cold read "
        f"of D = conv(run_id, size), untimed) + {a.pause} s + {a.full_reps} x one_full (A = D + q_full(r) {a.a_tokens} tok thinking "
        f"off, B {a.b_after} s after A's first text, {a.fb_tokens} tok; A's slot gives back all it holds and its own checkpoint(s)); "
        f"no T1 / T2 / sibling / P-B / L7 cell; per full a thread-CPU sample right after its give-back line; ~{est(a)} s")


# ---- self-test (CPU only, no server) ----------------------------------------------------------------------------------------
def self_test():
    bad = []

    def chk(c, msg):
        print(("  ok:   " if c else "  FAIL: ") + msg)
        if not c:
            bad.append(msg)
    s = "123 (strata-stage) R 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 77 0 0"
    st, cpu = stat_cpu(s)
    chk(st == "R" and cpu == 77, f"stat field 39 (processor) after the last ')': state {st}, cpu {cpu} (want R / 77)")
    s2 = "124 (a) b (c)) S " + " ".join(str(i) for i in range(4, 39)) + " 99 0"
    chk(stat_cpu(s2) == ("S", 99), f"stat with ')' and spaces in comm -> {stat_cpu(s2)} (want ('S', 99))")
    me = threads(os.getpid(), full=True)
    chk(me and all(len(x) == 5 and isinstance(x[2], int) for x in me) and me[0][0] == os.getpid(),
        f"threads(self): {len(me)} thread(s), first [tid, comm, cpu, state, Cpus_allowed_list] = {me[0] if me else None}")
    fa = facts(os.getpid(), "selftest", smaps=True, boot_s=1)
    chk(fa["meminfo"] and "MemAvailable" in fa["meminfo"] and "HugePages_Total" in fa["meminfo"] and "AnonHugePages" in fa["meminfo"]
        and fa["status"] and "VmRSS" in fa["status"] and "VmPin" in fa["status"] and "VmLck" in fa["status"]
        and fa["smaps_rollup"] is not None and "AnonHugePages" in fa["smaps_rollup"],
        f"facts(self, --smaps): meminfo / status (VmRSS VmPin VmLck HugetlbPages) / smaps_rollup AnonHugePages read in {fa['took_ms']} ms")
    fb = facts(os.getpid(), "selftest", smaps=False)
    chk("smaps_rollup" not in fb, "facts without --smaps does not read smaps_rollup")
    chk(cpulist("0-3,64-67") == {0, 1, 2, 3, 64, 65, 66, 67} and cpulist("5") == {5} and cpulist("") == set(), "cpulist parser")
    tp = cpu_topology()
    chk(len(tp["cpus"]) >= 1 and all(v["siblings"] for v in tp["cpus"].values()),
        f"cpu topology: {len(tp['cpus'])} CPUs with thread_siblings_list, NUMA nodes {tp['numa_nodes']}")
    # the tail's sampler: a synthetic engine log, this process as 'engine': a full give-back line -> one sample; a turn line,
    # a small full (186 tokens) and a non-gb line -> none
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        lg = Path(td) / "engine.log"
        lg.write_text("")
        tl = FsTail(str(lg), os.getpid()).start()
        with open(lg, "a") as fh:
            fh.write("strata batch: slot 3 gave back 186 tokens of this conversation (all it holds, and 1 checkpoint of its own, moved) in 1.4 ms path=direct copy_ms=1.3\n")
            fh.write("strata batch: slot 3 gave back 32100 tokens of this conversation (its turn checkpoint) in 50.1 ms path=direct-ckpt copy_ms=40.0\n")
            fh.write("strata serve: prompt 181 tokens = 180 reused + 1 read in 4 ms (224.7 tok/s), 94 generated in 340 ms (276.5 tok/s), drafts accepted 72 of 74, 1 checkpoints\n")
            fh.write("strata batch: slot 5 gave back 131200 tokens of this conversation (all it holds, and 1 checkpoint of its own, moved) in 245.1 ms path=direct copy_ms=129.6\n")
        time.sleep(0.3)
        tl.close()
        smp = tl.samples
        chk(len(smp) == 1 and smp[0]["tokens"] == 131200 and smp[0]["slot"] == 5 and smp[0]["threads"]
            and sample_of(smp, {"slot": 5, "tokens": 131200, "total_ms": 245.1}) is smp[0]
            and sample_of(smp, {"slot": 5, "tokens": 131200, "total_ms": 245.3}) is None,
            f"FsTail: one sample for the full 131200-token line only ({len(smp)}; {smp[0]['dt_ms'] if smp else '-'} ms after the line, "
            f"{len(smp[0]['threads']) if smp else 0} threads), matched by slot / tokens / total_ms")
    ns = argparse.Namespace(sizes="128000,32000", full_reps=5, pause=2.0, a_tokens=160, fb_tokens=16, b_after=0.1, hold=0.8,
                            deadline=None)
    e = est(ns)
    chk(e == 116, f"time model: 128K + 32K x 5 fulls = {e} s (want 116: warm 25.3 + 2 + 5 x 7.39 and 9.3 + 2 + 5 x 6.24, + 10)")
    chk(GB.check_url("http://127.0.0.1:8090") is not None and GB.check_url("http://127.0.0.1:8091") is None, "8090 refused, 8091 accepted")
    print(f"==> fs_bench self-test: {'PASS' if not bad else 'FAIL (' + '; '.join(bad) + ')'}")
    return 0 if not bad else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", choices=("run", "facts", "cpus"))
    ap.add_argument("--url", default="http://127.0.0.1:8091")
    ap.add_argument("--model", default=None)
    ap.add_argument("--run-id", default="fs")
    ap.add_argument("--label", default="arm")
    ap.add_argument("--engine-log", default=None)
    ap.add_argument("--engine-pid", type=int, default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--sizes", default="128000,32000")
    ap.add_argument("--full-reps", type=int, default=5)
    ap.add_argument("--a-tokens", type=int, default=160)
    ap.add_argument("--fb-tokens", type=int, default=16)
    ap.add_argument("--b-after", type=float, default=0.1)
    ap.add_argument("--pause", type=float, default=2.0)
    ap.add_argument("--hold", type=float, default=0.8)
    ap.add_argument("--deadline", type=float, default=None)
    ap.add_argument("--pid", type=int, default=None, help="facts: the engine's PID")
    ap.add_argument("--phase", default="boot", help="facts: boot | end")
    ap.add_argument("--smaps", action="store_true", help="facts: also /proc/PID/smaps_rollup (only after the last scored rep)")
    ap.add_argument("--boot-s", type=int, default=None)
    ap.add_argument("--estimate", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.cmd == "cpus":
        if not a.out:
            say("cpus needs --out")
            return 2
        Path(a.out).write_text(json.dumps(cpu_topology(), indent=1))
        return 0
    if a.cmd == "facts":
        if not a.out:
            say("facts needs --out")
            return 2
        fa = facts(a.pid, a.phase, a.smaps, a.boot_s)
        Path(a.out).write_text(json.dumps(fa, indent=1))
        st = fa.get("status") or {}
        mi = fa.get("meminfo") or {}
        say(f"==> facts {a.phase}: pid {a.pid} VmRSS {st.get('VmRSS')} kB VmPin {st.get('VmPin')} VmLck {st.get('VmLck')} HugetlbPages "
            f"{st.get('HugetlbPages')}; threads {len(fa.get('threads') or [])}; MemAvailable {mi.get('MemAvailable')} kB Cached {mi.get('Cached')} "
            f"AnonHugePages {mi.get('AnonHugePages')} HugePages_Total {mi.get('HugePages_Total')}"
            + (f"; smaps AnonHugePages {(fa.get('smaps_rollup') or {}).get('AnonHugePages')} kB" if a.smaps else "")
            + "; pcie " + " ".join(f"G{x.get('index')} gen{x.get('pcie_gen')} x{x.get('pcie_width')}" for x in (fa.get("smi") or []))
            + f" ({fa['took_ms']} ms) INFO")
        return 0
    try:
        s = sizes_of(a)
        assert s and all(x >= 1000 for x in s) and a.full_reps >= 1 and a.pause >= 0.5 and 0.3 <= a.hold <= 3 and a.fb_tokens < a.a_tokens
    except (ValueError, AssertionError):
        say("bad parameters: sizes >= 1000 tokens, full-reps >= 1, pause >= 0.5, hold 0.3-3, fb-tokens < a-tokens")
        return 2
    if a.estimate:
        print(est(a))
        return 0
    why = GB.check_url(a.url)
    if why:
        say(why)
        return 2
    if a.dry_run:
        plan(a)
        return 0
    if a.cmd != "run" or not a.out:
        say("run needs --out")
        return 2
    return run(a, a.out)


if __name__ == "__main__":
    sys.exit(main())

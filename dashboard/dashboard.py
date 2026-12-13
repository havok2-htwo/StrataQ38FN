"""Strata LAN dashboard: one page with the engine's live requests (answering progress, batch slots), speed, caches,
memory, every GPU (load, VRAM, power, temperature, clocks, PCIe link and bus traffic), power/energy/cost and disk
traffic.  Runs on Windows (RTX 5090) and Linux (4x RTX 3090) with Python's standard library + psutil.

It always shows a page: without a Strata server the GPU, CPU, RAM, disk and PCIe readings stay live and the engine
panels say offline / last seen.  When a server answers, its GET /metrics (configurable sources, by default
127.0.0.1:8080 with the API key from api_key.txt, then 127.0.0.1:8090, plus every running Strata server.py found in
the process list) supplies the live requests, slots and speeds.

Power at the wall is estimated (no meter): rest of the system (idle measurement minus GPU idle) + GPU power (NVML,
all cards) + an optional CPU load share; the price and these values are set on the page (settings file).

GPUs: NVML through ctypes - Strata's serve/telemetry.py gpu_reader when a Strata checkout is importable (--strata),
else a small reader of its own; every card is read on its own, an error on one card does not hide the others.

Read-only towards Strata: the only request it sends is GET /metrics (never one that runs the model).  The API key stays
on this machine; the page only gets numbers.  Everyone sees everything; changes (power/price, new period, GPU power,
fans, the Strata settings and restart - strata_admin.py) need the admin login (the G3 admin password, g3control.py).  Keeps running totals and peaks across engine restarts in a state file.

usage: python dashboard.py [--port 8082] [--host 0.0.0.0] [--source URL[,KEYFILE]]... [--strata PATH]
                           [--log ENGINE_LOG | --engine-config CONFIG.json] [--state FILE] [--settings FILE]
"""
import argparse
import collections
import ctypes
import importlib.util
import json
import os
import platform
import re
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import psutil

import g3control
import model_switch
import strata_admin

IS_WIN = os.name == "nt"
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent                      # X:\dev\StrataQ38FN  or  /media/raid0/StrataQ38FN
STRATA = ROOT / "Strata"
STATE_FILE = HERE / "state.json"        # main() may point these elsewhere (--state / --settings)
SETTINGS_FILE = HERE / "settings.json"
# power model (all editable on the page): wall = rest + gpu * psu_factor + cpu_extra * cpu_load,
# rest = wall_idle - gpu_idle * psu_factor  (measured 2026-10-08: 123 W at the socket with the GPU at 28 W)
SETTINGS_DEFAULT = {"price_eur_kwh": 0.30, "wall_idle_w": 123.0, "gpu_idle_w": 28.0, "psu_factor": 1.0,
                    "cpu_extra_w": 0.0}
SETTINGS_RANGE = {"price_eur_kwh": (0, 10), "wall_idle_w": (0, 3000), "gpu_idle_w": (0, 1000), "psu_factor": (0.5, 2),
                  "cpu_extra_w": (0, 1000)}
BUCKETS = ("prefill", "decode", "idle", "offline")   # what the time the dashboard ran was spent on
MAX_TICK_GAP = 15                       # a longer gap between two ticks = sleep/hang; it counts as 1 s
HISTORY = 600                           # 10 minutes at 1 s
COARSE_S, COARSE_N = 10, 2160           # the long view: means of 10 s, 6 hours (kept in <state>-history.json)
DAY_S, DAY_N = 60, 1440                 # the 24-h utilisation: means of 1 minute (same file)
DAY_KEYS = ("active", "slots_busy", "slots_pct", "gpu_util", "decode", "prefill", "wall")
SESSION_DIRS = [ROOT / "sessions-x"] + ([Path(r"C:\StrataQ38FN-sessions")] if IS_WIN else [])
FETCH_TIMEOUT = 1.5                     # per source and tick (refused connections return at once)


def read_key(path):
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def default_sources():
    """(url, key file or None): Strata on 8080 with the API key (the Windows service), then the bench port 8090."""
    return [("http://127.0.0.1:8080", ROOT / "api_key.txt"), ("http://127.0.0.1:8090", None)]


# ------------------------------------------------------------------------------------------------ GPUs (NVML)
class _OwnNvml:
    """NVML through ctypes, the same readings as Strata's serve/telemetry.py _Nvml (used when no Strata checkout is
    importable).  Anything that cannot be read is None."""

    class Util(ctypes.Structure):
        _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]

    class Mem(ctypes.Structure):
        _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]

    def __init__(self, index=0):
        self.lib = self.dev = None
        names = ["nvml.dll", os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"),
                                          "NVIDIA Corporation", "NVSMI", "nvml.dll")] if IS_WIN \
            else ["libnvidia-ml.so.1", "libnvidia-ml.so"]
        for n in names:
            try:
                self.lib = ctypes.CDLL(n)
                break
            except OSError:
                continue
        if self.lib is None:
            return
        try:
            init = getattr(self.lib, "nvmlInit_v2", None) or self.lib.nvmlInit
            if init() != 0:
                self.lib = None
                return
            h = ctypes.c_void_p()
            get = getattr(self.lib, "nvmlDeviceGetHandleByIndex_v2", None) or self.lib.nvmlDeviceGetHandleByIndex
            if get(ctypes.c_uint(index), ctypes.byref(h)) != 0:
                self.dev = None
                return
            self.dev = h
        except (AttributeError, OSError):
            self.lib = None

    def ok(self):
        return self.lib is not None and self.dev is not None

    def _uint(self, fn, *args):
        v = ctypes.c_uint()
        try:
            return v.value if getattr(self.lib, fn)(self.dev, *args, ctypes.byref(v)) == 0 else None
        except (AttributeError, OSError):
            return None

    def name(self):
        buf = ctypes.create_string_buffer(96)
        try:
            if self.lib.nvmlDeviceGetName(self.dev, buf, ctypes.c_uint(96)) == 0:
                return buf.value.decode(errors="replace")
        except (AttributeError, OSError):
            pass
        return None

    def read(self):
        out = {}
        u = self.Util()
        try:
            if self.lib.nvmlDeviceGetUtilizationRates(self.dev, ctypes.byref(u)) == 0:
                out["util"] = u.gpu
        except (AttributeError, OSError):
            pass
        m = self.Mem()
        try:
            if self.lib.nvmlDeviceGetMemoryInfo(self.dev, ctypes.byref(m)) == 0:
                out["mem_used"], out["mem_total"] = m.used, m.total
        except (AttributeError, OSError):
            pass
        out["temp"] = self._uint("nvmlDeviceGetTemperature", ctypes.c_uint(0))          # NVML_TEMPERATURE_GPU
        mw = self._uint("nvmlDeviceGetPowerUsage")
        out["power"] = mw / 1000.0 if mw is not None else None
        lim = self._uint("nvmlDeviceGetEnforcedPowerLimit")
        out["power_limit"] = lim / 1000.0 if lim is not None else None
        out["pcie_gen"] = self._uint("nvmlDeviceGetCurrPcieLinkGeneration")        # drops at idle (power saving)
        out["pcie_gen_max"] = self._uint("nvmlDeviceGetMaxPcieLinkGeneration")
        out["pcie_width"] = self._uint("nvmlDeviceGetCurrPcieLinkWidth")
        rx = self._uint("nvmlDeviceGetPcieThroughput", ctypes.c_uint(1))                 # NVML_PCIE_UTIL_RX_BYTES, KB/s
        tx = self._uint("nvmlDeviceGetPcieThroughput", ctypes.c_uint(0))
        out["pcie_rx_mb"] = rx / 1024.0 if rx is not None else None                      # telemetry.py's unit
        out["pcie_tx_mb"] = tx / 1024.0 if tx is not None else None
        return out


class _PciInfo(ctypes.Structure):           # nvmlPciInfo_t (v3)
    _fields_ = [("busIdLegacy", ctypes.c_char * 16), ("domain", ctypes.c_uint), ("bus", ctypes.c_uint),
                ("device", ctypes.c_uint), ("pciDeviceId", ctypes.c_uint), ("pciSubSystemId", ctypes.c_uint),
                ("busId", ctypes.c_char * 32)]


def strata_candidates(given):
    """Where Strata's serve/telemetry.py may be: --strata first, then the checkouts next to this repo."""
    out = [Path(given)] if given else []
    return out + [ROOT / "Strata" / "serve", ROOT / "Strata-142" / "serve"]


def load_telemetry(paths):
    """Strata's serve/telemetry.py as a module of its own (no sys.path change), or (None, None)."""
    for p in paths:
        for d in (p, p / "serve"):
            f = d / "telemetry.py"
            if not f.is_file():
                continue
            try:
                spec = importlib.util.spec_from_file_location("strata_telemetry", f)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                if hasattr(mod, "gpu_reader"):
                    return mod, str(d)
            except Exception:
                continue
    return None, None


def _cpu_name_own():
    if IS_WIN:
        try:
            import winreg
            k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
            return winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
        except OSError:
            pass
    elif os.path.exists("/proc/cpuinfo"):
        try:
            for line in open("/proc/cpuinfo", encoding="utf-8", errors="replace"):
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
        except OSError:
            pass
    return platform.processor() or None


class GpuSet:
    """Every NVIDIA card: static facts once (name, PCI bus id, maximum link width and SM clock), the readings each
    tick.  Only read-only NVML queries - safe while benchmarks run on the cards."""

    def __init__(self, strata_path=None):
        self.mod, self.mod_path = load_telemetry(strata_candidates(strata_path))
        self.cards, self.error = [], None
        self.backend = f"Strata telemetry.py ({self.mod_path})" if self.mod else "eigener NVML-Leser"
        make = (lambda i: self.mod.gpu_reader(i)) if self.mod else _OwnNvml
        try:
            first = make(0)
            if getattr(first, "lib", None) is None and self.mod:     # the Strata reader failed: try our own
                first, make, self.backend = _OwnNvml(0), _OwnNvml, "eigener NVML-Leser"
        except Exception as e:
            first, self.error = None, f"NVML: {e!r}"
        lib = getattr(first, "lib", None)
        if lib is None:
            self.error = self.error or "NVML nicht verfügbar (kein NVIDIA-Treiber?)"
            return
        n = ctypes.c_uint()
        try:
            cnt = getattr(lib, "nvmlDeviceGetCount_v2", None) or lib.nvmlDeviceGetCount
            count = n.value if cnt(ctypes.byref(n)) == 0 else 1
        except (AttributeError, OSError):
            count = 1
        for i in range(count):
            card = {"index": i, "reader": None, "name": None, "bus": None, "pcie_width_max": None,
                    "sm_clock_max": None, "error": None}
            try:
                r = first if i == 0 else make(i)
                card["reader"] = r
                if not r.ok():
                    card["error"] = "NVML: kein Handle für diese Karte"
                else:
                    card["name"] = r.name()
                    card["pcie_width_max"] = r._uint("nvmlDeviceGetMaxPcieLinkWidth")
                    card["sm_clock_max"] = r._uint("nvmlDeviceGetMaxClockInfo", ctypes.c_uint(1))   # NVML_CLOCK_SM
                    pi = _PciInfo()
                    try:                            # the bus id is a nice-to-have: never an error for the card
                        fn = getattr(r.lib, "nvmlDeviceGetPciInfo_v3", None) or getattr(r.lib, "nvmlDeviceGetPciInfo_v2")
                        if fn(r.dev, ctypes.byref(pi)) == 0:
                            card["bus"] = pi.busId.decode(errors="replace").lower()
                    except (AttributeError, OSError):
                        pass
            except Exception as e:                  # one card's error does not hide the others
                card["error"] = card["error"] or f"NVML: {e!r}"
            self.cards.append(card)

    def names(self):
        return [c["name"] for c in self.cards if c["name"]]

    def read(self):
        out = []
        for c in self.cards:
            g = {"index": c["index"], "name": c["name"], "bus": c["bus"], "error": c["error"],
                 "pcie_width_max": c["pcie_width_max"], "sm_clock_max": c["sm_clock_max"]}
            r = c["reader"]
            if r is not None and c["error"] is None:
                try:
                    d = r.read() or {}
                    for k in ("util", "mem_used", "mem_total", "temp", "power", "power_limit", "pcie_gen",
                              "pcie_gen_max", "pcie_width"):
                        g[k] = d.get(k)
                    # NVML gives KB/s; telemetry.py divides by 1024 - here decimal MB/s (KB/s / 1000)
                    for k in ("rx", "tx"):
                        v = d.get(f"pcie_{k}_mb")
                        g[f"pcie_{k}_mb"] = v * 1024 / 1000 if v is not None else None
                    g["sm_clock"] = r._uint("nvmlDeviceGetClockInfo", ctypes.c_uint(1))       # NVML_CLOCK_SM, MHz
                    g["mem_clock"] = r._uint("nvmlDeviceGetClockInfo", ctypes.c_uint(2))      # NVML_CLOCK_MEM
                    if all(g.get(k) is None for k in ("util", "mem_used", "temp", "power")):
                        g["error"] = "NVML liefert keine Werte (Karte verloren?)"
                except Exception as e:
                    g["error"] = f"NVML: {e!r}"
            out.append(g)
        return out


def gpu_totals(gpus):
    """The single-card fields the page always had: sums (power, VRAM, PCIe), mean load, hottest card."""
    ok = [g for g in gpus if not g.get("error")]

    def tot(k):
        v = [g[k] for g in ok if g.get(k) is not None]
        return sum(v) if v else None

    util = [g["util"] for g in ok if g.get("util") is not None]
    temps = [g["temp"] for g in ok if g.get("temp") is not None]
    names = collections.Counter(g["name"] for g in gpus if g.get("name"))
    name = " + ".join(f"{n}× {k}" if n > 1 else k for k, n in names.items()) or None
    first = ok[0] if ok else {}
    return {"gpu_util": sum(util) / len(util) if util else None, "gpu_mem_used": tot("mem_used"),
            "gpu_mem_total": tot("mem_total"), "gpu_temp": max(temps) if temps else None, "gpu_power": tot("power"),
            "gpu_power_limit": tot("power_limit"), "gpu_pcie_gen": first.get("pcie_gen"),
            "gpu_pcie_gen_max": first.get("pcie_gen_max"), "gpu_pcie_width": first.get("pcie_width"),
            "gpu_pcie_rx_mb": tot("pcie_rx_mb"), "gpu_pcie_tx_mb": tot("pcie_tx_mb"), "gpu_name": name,
            "gpu_count": len(gpus), "gpu_ok": len(ok)}


# ------------------------------------------------------------------------------------------------ system readings
class PERFINFO(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_ulong), ("CommitTotal", ctypes.c_size_t), ("CommitLimit", ctypes.c_size_t),
                ("CommitPeak", ctypes.c_size_t), ("PhysicalTotal", ctypes.c_size_t),
                ("PhysicalAvailable", ctypes.c_size_t), ("SystemCache", ctypes.c_size_t),
                ("KernelTotal", ctypes.c_size_t), ("KernelPaged", ctypes.c_size_t),
                ("KernelNonpaged", ctypes.c_size_t), ("PageSize", ctypes.c_size_t),
                ("HandleCount", ctypes.c_ulong), ("ProcessCount", ctypes.c_ulong), ("ThreadCount", ctypes.c_ulong)]


def _overcommit_mode():
    try:
        return int(Path("/proc/sys/vm/overcommit_memory").read_text().strip())
    except (OSError, ValueError):
        return None


OVERCOMMIT = None if IS_WIN else _overcommit_mode()


def commit_info():
    """Windows: GetPerformanceInfo.  Linux: /proc/meminfo (Committed_AS / CommitLimit - only a limit with
    vm.overcommit_memory = 2) and psutil's available memory; the page labels it accordingly."""
    if IS_WIN:
        pi = PERFINFO()
        pi.cb = ctypes.sizeof(pi)
        ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(pi), pi.cb)
        p = pi.PageSize
        return {"commit_used": pi.CommitTotal * p, "commit_limit": pi.CommitLimit * p,
                "phys_total": pi.PhysicalTotal * p, "phys_avail": pi.PhysicalAvailable * p,
                "system_cache": pi.SystemCache * p, "os": "windows", "commit_enforced": True}
    mi = {}
    try:
        for line in open("/proc/meminfo", encoding="ascii", errors="replace"):
            k, _, v = line.partition(":")
            parts = v.split()
            if parts:
                mi[k] = int(parts[0]) * 1024
    except (OSError, ValueError):
        pass
    vm = psutil.virtual_memory()
    return {"commit_used": mi.get("Committed_AS"), "commit_limit": mi.get("CommitLimit"),
            "phys_total": vm.total, "phys_avail": vm.available,
            "system_cache": (mi.get("Cached") or 0) + (mi.get("Buffers") or 0),
            "swap_used": (mi.get("SwapTotal") or 0) - (mi.get("SwapFree") or 0), "swap_total": mi.get("SwapTotal"),
            "os": "linux", "commit_enforced": OVERCOMMIT == 2}


def disk_letters():
    """Windows: PhysicalDriveN -> 'C:' etc. (one PowerShell call at start).
    Linux: the whole block devices worth showing -> 'nvme0n1 /data': loop/ram/optical devices are skipped, and so
    is every disk that belongs to a RAID / device-mapper volume (the md/dm device is shown instead), so no byte is
    counted twice."""
    out = {}
    if IS_WIN:
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-Command",
                                "Get-Partition | Where-Object DriveLetter | ForEach-Object { \"$($_.DiskNumber) $($_.DriveLetter)\" }"],
                               capture_output=True, text=True, timeout=20)
            for line in r.stdout.split("\n"):
                parts = line.split()
                if len(parts) == 2:
                    out.setdefault(f"PhysicalDrive{parts[0]}", []).append(parts[1] + ":")
        except Exception:
            pass
        return {k: "+".join(sorted(v)) for k, v in out.items()}
    mounts = {}
    try:
        for p in psutil.disk_partitions(all=False):
            mounts.setdefault(os.path.basename(os.path.realpath(p.device)), []).append(p.mountpoint)
    except Exception:
        pass
    sb = Path("/sys/block")
    try:
        devs = sorted(os.listdir(sb))
    except OSError:
        return {}
    for dev in devs:
        if dev.startswith(("loop", "ram", "zram", "sr", "fd", "nbd")):
            continue
        try:
            subs = [s for s in os.listdir(sb / dev) if s.startswith(dev)]          # its partitions
            if any(os.listdir(sb / dev / x / "holders") for x in ["."] + subs):     # part of md/dm: shown there
                continue
        except OSError:
            continue
        mps = sorted(set(mounts.get(dev, []) + [m for s in subs for m in mounts.get(s, [])]))
        out[dev] = dev + (" " + ",".join(mps) if mps else "")
    return out


_PROC_CACHE = {"at": 0.0, "procs": []}       # [(psutil.Process, kind, server info or None)]
PROC_RESCAN_S = 5                               # a full process scan costs ~0.1 s CPU with ~1,500 processes


def _scan_processes():
    """Every Strata engine, server and facade process (name first: the command line only of Python processes)."""
    found = []
    for p in psutil.process_iter(["name"]):
        name = (p.info["name"] or "").lower()
        try:
            if name == "strata.exe" or (not IS_WIN and name.startswith("strata")):
                found.append((p, "engine", None))
            elif name.startswith("python"):
                cmdl = p.cmdline()
                cmd = " ".join(cmdl)
                if "server.py" in cmd and "--engine" in cmd:
                    try:
                        cwd = p.cwd()
                    except (psutil.Error, OSError):
                        cwd = None
                    found.append((p, "server", {"pid": p.pid, "cmdline": list(cmdl), "cwd": cwd}))
                elif "vllm_facade.py" in cmd:
                    found.append((p, "server", None))
        except (psutil.Error, OSError):
            pass
    return found


def strata_processes(now=None):
    """The biggest engine process (memory), the I/O counters of every Strata process, and the running Strata servers.
    'engine' = strata.exe on Windows / strata* on Linux (expert and PLE reads bypass the cache, so they are real SSD
    reads), 'server' = the Python server and the vLLM facade (mostly pipe, socket and log traffic).  The process list
    is scanned every PROC_RESCAN_S seconds; in between only the known processes are read."""
    now = time.time() if now is None else now
    pc = _PROC_CACHE
    if now - pc["at"] >= PROC_RESCAN_S or any(not p.is_running() for p, _, _ in pc["procs"]):
        pc["procs"], pc["at"] = _scan_processes(), now
    best, io, servers = None, {}, []
    for p, kind, info in pc["procs"]:
        try:
            if kind == "engine":
                mi = p.memory_info()
                private = getattr(mi, "private", None)
                if private is None:                         # Linux: resident minus shared (file-backed) pages
                    private = mi.rss - getattr(mi, "shared", 0)
                if best is None or private > best["private"]:
                    best = {"pid": p.pid, "name": p.name(), "private": private, "working_set": mi.rss}
            elif info:
                servers.append(info)
            c = p.io_counters()
            io[(p.pid, p.create_time())] = (kind, c.read_bytes, c.write_bytes)
        except (psutil.Error, OSError):
            pass
    return best, io, servers


def _arg(argv, flag):
    for i, a in enumerate(argv):
        if a == flag and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith(flag + "="):
            return a.split("=", 1)[1]
    return None


_CONF_CACHE = {}


def read_config(path):
    """A Strata run config (JSON), cached by mtime; {} when unreadable."""
    try:
        mt = path.stat().st_mtime
    except OSError:
        return {}
    c = _CONF_CACHE.get(str(path))
    if c and c[0] == mt:
        return c[1]
    try:
        j = json.loads(path.read_text(encoding="utf-8"))
        j = j if isinstance(j, dict) else {}
    except (OSError, ValueError):
        j = {}
    _CONF_CACHE[str(path)] = (mt, j)
    return j


def config_log(conf_path, base=None):
    """The engine log a run config names ("log"), absolute."""
    j = read_config(conf_path)
    log = j.get("log")
    if not log:
        return None
    p = Path(log)
    if not p.is_absolute():
        p = Path(j.get("cwd") or base or conf_path.parent) / p
    return p


def server_info(servers):
    """The running Strata servers from their command lines: the URL to ask and the engine log of their config."""
    out = []
    for s in servers:
        argv, cwd = s["cmdline"], s["cwd"]
        conf = _arg(argv, "--config")
        cp = None
        if conf:
            cp = Path(conf)
            if not cp.is_absolute() and cwd:
                cp = Path(cwd) / cp
        port = _arg(argv, "--port") or (read_config(cp).get("port") if cp else None) or 8080
        host = _arg(argv, "--host") or "127.0.0.1"
        if host in ("0.0.0.0", "::", ""):
            host = "127.0.0.1"
        try:
            url = f"http://{host}:{int(port)}"
        except (TypeError, ValueError):
            url = None
        out.append({"pid": s["pid"], "url": url, "config": str(cp) if cp else None,
                    "log": config_log(cp, cwd) if cp else None})
    return out


def session_files():
    files, total = 0, 0
    for d in SESSION_DIRS:
        try:
            for f in d.iterdir():
                if f.is_file():
                    files += 1
                    total += f.stat().st_size
        except OSError:
            pass
    return {"files": files, "bytes": total, "dirs": [str(d) for d in SESSION_DIRS if d.exists()]}


RE_TIMING = re.compile(r"decode timing: (\d+) windows, avg T ([\d.]+), ([\d.]+) tokens/window, ([\d.]+) ms/window = "
                       r"verify ([\d.]+) \(GPU-reach wait ([\d.]+) \+ per-layer host ([\d.]+) \[.*?CPU ([\d.]+)\] \+ stage ([\d.]+)\)"
                       r".*?draft ([\d.]+)")
RE_SUFFIX = re.compile(r"suffix drafts: (\d+) windows, (\d+) of (\d+) drafts accepted")
RE_PARK = re.compile(r"conversation cache: parked (\d+) tokens .*snapshot_bytes=(\d+)")


def newest_glob_log():
    cands = list(STRATA.glob("strata-*.log")) + list((ROOT / "logs").glob("engine-*.log"))
    cands = [c for c in cands if c.exists()]
    return max(cands, key=lambda c: c.stat().st_mtime) if cands else None


def tail_lines(path, max_bytes=200_000):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            n = f.tell()
            f.seek(max(0, n - max_bytes))
            return f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []


# ------------------------------------------------------------------------------------------------ throughput
class RateMeter:
    """Decode and prefill throughput (tokens per second of all slots together) from the slots' own counters.

    The server's per-slot tok_s (generated / time since first_token) is not summed any more: a request that goes on
    after a pause (STRATA_YIELD_SHORT, a resumed leg) gets a new first_token while generated still holds the tokens of
    its earlier legs, so for a moment one slot reads 10,000+ tok/s (2026-11-26 11:53:05: 15,434 with 2 slots busy),
    and a sum of per-request means is not the rate of the last second either.  Instead every tick counts what each
    slot's `generated` grew by since the last tick (a request alone on --batch's solo path, or without --batch: the
    top-level live fields as slot -1).

    Prefill: a slot's prompt_read is a position in the prompt (the reused part included) and the engine reports it only
    now and then - a read of a few hundred tokens after a held conversation (the common case) shows none.  So when a
    request starts decoding, its read is estimated as prompt length - the tokens its slot held before (within a few
    tokens in the samples of 2026-11-26), and only a plausible growth between two progress reports counts live.

    All of that is provisional.  When the finished request shows up in /metrics' requests, its own numbers settle it
    for every slot session (leg) it ran in: the decode tokens it made that were not counted (after its slot was last
    seen; or counted too many: taken back where they were counted), and its prompt_read replaces whatever was counted
    for its prompt, spread over the time it was read (end of reading = start + first_engine_token_s, length prompt_ms).
    tick() returns these as (key, t0, t1, tokens) for the history to add in place (negative: taken back)."""
    SLOT_RATE_MAX = 400.0       # tok/s one slot cannot reach (a resumed leg's first look is above it: counted from there)
    SLOT_READ_MAX = 8000.0      # tok/s one slot cannot read (a bigger jump of prompt_read is another position;
                                # measured up to 4,700 on the 3090s, 2026-11-26)
    READ_SPREAD_RATE = 6000.0   # a record's read is spread over at least prompt_read / this: a request in legs
                                # sums prompt_read but keeps only the longest leg's prompt_ms (server.py merge_legs)
    START_SLACK_S = 1.5         # the same request in a slot: same prompt length and start time within this
    ENDED_KEEP_S = 900.0        # an ended slot session waits this long for its request record
    RECORD_WAIT_S = 15.0        # a record whose request still shows in a slot waits this long for the slot to end
    EST_MAX = 8192              # the most tokens a prefill estimate counts before the record settles it
    UNSEEN_MAX_S = 2.0          # a record without a session: counted when the request was this short (between 2 ticks)

    def __init__(self):
        self.sessions = {}      # slot -> the request running in it
        self.ended = []         # sessions whose slot went idle / changed, not yet settled by a request record
        self.waiting = []       # (record, until): records whose request still runs in a slot
        self.held = {}          # slot -> tokens it holds for the next turn (the estimate's base)
        self.since = None       # first tick: what lies before it is not this meter's

    def reset(self, now):
        """The engine went away: its running requests end here (their records may still come)."""
        for slot in list(self.sessions):
            self._end(slot, now)
        self.held = {}

    @staticmethod
    def slots_of(live, mtime):
        """Every slot as (slot, state, prompt_tokens, started, prompt_read, generated, tok_s, held); a request outside
        the slots (without --batch, or alone on its solo path) as slot -1."""
        slots = list(live.get("slots") or [])
        st = live.get("state")
        if st in ("reading", "generating") and (not slots or (live.get("outside_slots") and
                                                             all((x.get("state") or "idle") == "idle" for x in slots))):
            slots.append({"slot": -1, "state": "reading" if st == "reading" else "decoding",
                          "prompt_tokens": live.get("prompt_tokens"), "prompt_read": live.get("prompt_read"),
                          "generated": live.get("generated"), "elapsed_s": live.get("elapsed_s"),
                          "tok_s": live.get("tok_s_mean")})
        out = []
        for s in slots:
            state = s.get("state") or "idle"
            if state == "idle":
                out.append((s.get("slot"), "idle", 0, 0, 0, 0, None, s.get("held_tokens") or 0))
                continue
            out.append((s.get("slot"), "reading" if state == "reading" else "decoding", s.get("prompt_tokens") or 0,
                        mtime - (s.get("elapsed_s") or 0), s.get("prompt_read") or 0, s.get("generated") or 0,
                        s.get("tok_s"), None))
        return out

    def _end(self, slot, now):
        s = self.sessions.pop(slot)
        s["ended_t"] = now
        self.ended.append(s)
        self.held[slot] = s["prompt_tokens"] + (s["gen"] or 0)    # (an idle slot's held_tokens replace it)

    def tick(self, now, prev_t, live, mtime, records):
        """One tick (prev_t: the one before): (decode tokens, prefill tokens) since then, and the late corrections."""
        self.since = self.since or now
        dt = max(1.0, now - prev_t)
        dec = pre = 0
        busy = set()
        for slot, state, pt, started, read, gen, tok_s, held in self.slots_of(live or {}, mtime or now):
            if state == "idle":
                if slot in self.sessions:
                    self._end(slot, now)
                self.held[slot] = held
                continue
            busy.add(slot)
            s = self.sessions.get(slot)
            if s is not None and (s["prompt_tokens"] != pt or abs(s["started"] - started) > self.START_SLACK_S):
                self._end(slot, now)
                s = None
            if s is None:
                s = self.sessions[slot] = {"prompt_tokens": pt, "started": started, "pos": 0, "plog": [],
                                           "gen": None, "dec": 0, "dec_t0": None, "last_t": now, "ended_t": None,
                                           "base": self.held.get(slot)}
            if state == "reading":
                if read:
                    grow = read - s["pos"]
                    if s["pos"] and 0 < grow <= self.SLOT_READ_MAX * dt:
                        pre += grow
                        s["plog"].append((prev_t, now, grow))
                    s["pos"] = read
            else:
                if s["gen"] is None:
                    # first look at it decoding: what it generated since its first token - unless that comes out
                    # faster than a slot can go (the tokens of an earlier leg) or the first token came before the
                    # last tick (the dashboard just started, the engine was away): then only from here on
                    since_ft = gen / tok_s if tok_s else 0.0
                    old = tok_s and (tok_s > self.SLOT_RATE_MAX or since_ft > now - prev_t + self.START_SLACK_S)
                    fresh = 0 if old else gen
                    # its read is done: prompt - what the slot held, less what the progress reports showed (a slot
                    # that held another, shorter chat would make a whole prompt of it: only when it held most of this
                    # one, and never more than EST_MAX - a longer read reports its progress)
                    base = s["base"]
                    seen = sum(x[2] for x in s["plog"])
                    est = min(self.EST_MAX, pt - base - seen) if base and base * 2 >= pt and pt > base else 0
                    if est > 0:
                        pre += est
                        s["plog"].append((prev_t, now, est))
                else:
                    fresh = max(0, gen - s["gen"])
                if fresh:
                    dec += fresh
                    s["dec"] += fresh
                    s["dec_t0"] = s["dec_t0"] or prev_t
                s["gen"] = gen if s["gen"] is None else max(gen, s["gen"])
            s["last_t"] = now
        for slot in [k for k in self.sessions if k not in busy]:
            self._end(slot, now)
        late = []
        waiting, self.waiting = self.waiting + [(r, now + self.RECORD_WAIT_S) for r in records], []
        for r, until in waiting:
            if now < until and any(self._legs(r, list(self.sessions.values()))):
                self.waiting.append((r, until))         # still in a slot: settled once it ended there
            else:
                late += self._settle(r)
        self.ended = [s for s in self.ended if now - s["ended_t"] < self.ENDED_KEEP_S]
        return dec, pre, late

    @staticmethod
    def _legs(r, sessions):
        """The slot sessions a request ran in: its prompt length, or - moved from the solo path into a slot, or a
        later pass of the engine - its prompt plus what it had generated by then; started while it ran."""
        start = r.get("time") or 0
        end = start + (r.get("duration_s") or 0)
        pts = {r.get("prompt_tokens"), r.get("prompt_total")} - {None}
        p = min(pts) if pts else 0
        g = r.get("engine_generated") or r.get("output_tokens") or 0
        return [s for s in sessions if start - 2 <= s["started"] <= end + 2 and
                (s["prompt_tokens"] in pts or (p < s["prompt_tokens"] <= p + g and s["started"] <= end - 0.3))]

    def _settle(self, r):
        start = r.get("time") or 0                  # the request's start (its end: + duration_s)
        end = start + (r.get("duration_s") or 0)
        since = self.since or 0
        gen = r.get("engine_generated") or r.get("output_tokens") or 0
        read = r.get("prompt_read")
        if read is None:
            read = max(0, (r.get("prompt_tokens") or 0) - (r.get("reused") or 0))
        pe = min(end, start + (r.get("first_engine_token_s") or 0))
        p0 = max(start, pe - max((r.get("prompt_ms") or 0) / 1000, read / self.READ_SPREAD_RATE))
        if p0 < since:                              # (read before this meter ran: not its to count)
            read = 0 if pe <= since else read * (pe - since) / (pe - p0)
            p0 = since
        legs = self._legs(r, self.ended)
        out = []
        if not legs:
            if end < since or (r.get("duration_s") or 0) > self.UNSEEN_MAX_S:
                return []                           # seen under another key, or from before this meter ran
            if gen:
                out.append(("decode", end - (r.get("decode_ms") or 0) / 1000, end, gen))
            if read > 0:
                out.append(("prefill", p0, pe, read))
            return out
        for s in legs:
            self.ended.remove(s)
        # decode: what it made that the live counters did not see (or saw twice)
        seen = sum(s["dec"] for s in legs)
        last = max(legs, key=lambda c: c["last_t"])
        diff = gen - seen
        if diff > 0:
            gap = max(0.0, end - last["last_t"])
            if diff <= self.SLOT_RATE_MAX * (gap + 1):
                out.append(("decode", last["last_t"], max(end, last["last_t"]), diff))
            else:                                   # a stretch no tick saw: over its decode time
                d0 = max(since, end - (r.get("decode_ms") or 0) / 1000)
                if end > d0:
                    out.append(("decode", d0, end, diff * (end - d0) / max(1e-3, (r.get("decode_ms") or 0) / 1000)))
        elif diff < 0:
            for s in legs:
                if s["dec"]:
                    out.append(("decode", s["dec_t0"], s["last_t"], diff * s["dec"] / seen))
        # prefill: the estimates and progress counted live are taken back, the record's own count goes in their place
        for s in legs:
            out += [("prefill", a, b, -tok) for a, b, tok in s["plog"]]
        if read > 0:
            out.append(("prefill", p0, pe, read))
        return out


# ------------------------------------------------------------------------------------------------ collector
class Collector(threading.Thread):
    def __init__(self, sources=None, strata_path=None, log_path=None, engine_config=None, discover=True):
        super().__init__(daemon=True)
        self.lock = threading.RLock()            # (_spread takes it inside tick's own)
        # configured sources: (url, api key or "") - the key never leaves this process
        self.sources = [(u.rstrip("/"), read_key(k) if k else "") for u, k in (sources or default_sources())]
        self.discover = discover
        self.good_source = None                 # the source that answered last: asked first
        self.source_status = []
        self.servers = []
        self.log_path = Path(log_path) if log_path else None
        self.engine_config = Path(engine_config) if engine_config else None
        self.letters = disk_letters()
        self.hist = collections.defaultdict(lambda: collections.deque(maxlen=HISTORY))
        self.meter = RateMeter()
        self.meter_error = None
        self.carry = {"decode": 0.0, "prefill": 0.0}     # late tokens that fall into the tick still open
        self.coarse = collections.OrderedDict()          # 10-s bucket number -> {"t": .., key: mean}
        self.coarse_from = None                          # the oldest bucket a late count touched (rebuilt next tick)
        self.day = collections.OrderedDict()             # minute number -> {"t": .., key: mean} (DAY_KEYS)
        self.coarse_file = STATE_FILE.with_name(STATE_FILE.stem + "-history.json")
        self.load_coarse()
        self.last_coarse_save = time.time()
        self.snapshot = {}
        self.state = self.load_state()
        self.prev_disk = None
        self.prev_t = None
        self.seen_requests = set(self.state.get("seen", []))
        self.last_save = 0
        self.log_cache = {"path": None, "mtime": 0, "parsed_at": 0, "timing": None, "suffix": None}
        self.last_m = None
        self.last_seen = None                   # when a Strata server last answered
        self.settings = self.load_settings()
        self.reset_box = None
        self.started = time.time()
        self.prev_io = {}                   # (pid, create_time) -> (kind, read, write) of the last tick
        self.prev_io_t = None
        try:
            self.gpus = GpuSet(strata_path)
        except Exception as e:              # never without a page
            self.gpus = None
            self.gpu_error = repr(e)
        else:
            self.gpu_error = self.gpus.error
        mod = self.gpus.mod if self.gpus else None
        try:
            self.cpu_name = mod._cpu_name() if mod and hasattr(mod, "_cpu_name") else _cpu_name_own()
        except Exception:
            self.cpu_name = _cpu_name_own()
        psutil.cpu_percent(None)

    # ---- persistent totals
    @staticmethod
    def base_state(now):
        return {"since": now, "requests": 0, "prompt_tokens": 0, "reused": 0, "read": 0, "output_tokens": 0,
                "prompt_ms": 0.0, "decode_ms": 0.0, "drafts_offered": 0, "drafts_accepted": 0,
                "hit_weighted": 0.0, "hit_weight": 0.0, "pcie_weighted": 0.0, "engine_file_mb": 0.0,
                "peak_decode": 0.0, "peak_decode_at": None, "peak_prefill": 0.0, "peak_prefill_at": None,
                "peak_power": 0.0, "peak_power_at": None, "longest_prompt": 0,
                "disk": {}, "seen": [],
                # time + energy meter (added 2026-10-08; older state files start it at the first run of this version).
                # Per bucket: seconds, GPU joules, CPU load-seconds (0..1 * s) - the wall energy is a linear function of
                # these, so a changed power setting applies to the whole period.
                "meter_since": now, "meter": {b: {"t": 0.0, "gpu_j": 0.0, "cpu_s": 0.0} for b in BUCKETS},
                # the tokens counted since meter_since (the energy per token must use the same period)
                "meter_tokens": {"prompt": 0, "read": 0, "out": 0, "requests": 0, "prompt_s": 0.0, "decode_s": 0.0},
                # Strata process I/O since meter_since, and the drive totals at meter_since (for the share)
                "strata_io": {"engine": {"read": 0, "write": 0}, "server": {"read": 0, "write": 0}},
                "disk_at_meter": None}

    def load_state(self):
        now = time.time()
        base = self.base_state(now)
        try:
            s = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            base.update(s)
        except (OSError, ValueError):
            pass
        if base.get("disk_at_meter") is None:      # older state: the share counts from now on
            base["disk_at_meter"] = {k: dict(v) for k, v in base["disk"].items()}
        return base

    @staticmethod
    def _key_time(key):
        try:
            return float(key.split("-", 1)[0])
        except ValueError:
            return 0.0

    def save_state(self):
        # the newest keys by request time (the engine lists up to 500 recent requests; a set has no order, and a
        # dropped key that the engine still lists would be counted again after a restart)
        newest = sorted(self.seen_requests, key=self._key_time)[-1000:]
        self.seen_requests = set(newest)
        self.state["seen"] = newest
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state), encoding="utf-8")
        os.replace(tmp, STATE_FILE)

    def request_reset(self, timeout=10):
        """Called from an HTTP thread: the collector thread does the reset between two ticks (it owns self.state)."""
        box = {"event": threading.Event(), "result": None}
        self.reset_box = box
        return box["result"] if box["event"].wait(timeout) else None

    def do_reset(self):
        """'new period': archive state.json as state.<date>_<time>.json and start every total at zero.  The requests
        already seen stay seen, so the engine's list of recent requests is not counted again."""
        self.save_state()
        archive = STATE_FILE.with_name(f"{STATE_FILE.stem}.{time.strftime('%Y-%m-%d_%H%M%S')}.json")
        archive.write_bytes(STATE_FILE.read_bytes())
        seen = self.state.get("seen", [])
        self.state = self.base_state(time.time())
        self.state["seen"] = seen
        self.state["disk_at_meter"] = {}
        self.save_state()
        self.last_save = time.time()
        return archive.name

    def load_settings(self):
        s = dict(SETTINGS_DEFAULT)
        try:
            for k, v in json.loads(SETTINGS_FILE.read_text(encoding="utf-8")).items():
                if k in SETTINGS_DEFAULT:
                    try:
                        v = float(v)
                    except (ValueError, TypeError):
                        continue
                    lo, hi = SETTINGS_RANGE[k]
                    if lo <= v <= hi:
                        s[k] = v
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        return s

    def update_settings(self, new):
        """Validates and stores the power/price settings; returns the stored settings or raises ValueError."""
        s = dict(self.settings)
        for k, v in new.items():
            if k not in SETTINGS_DEFAULT:
                continue
            v = float(v)
            lo, hi = SETTINGS_RANGE[k]
            if not (lo <= v <= hi):
                raise ValueError(f"{k} must be between {lo} and {hi}")
            s[k] = v
        tmp = SETTINGS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(s, indent=1), encoding="utf-8")
        os.replace(tmp, SETTINGS_FILE)
        self.settings = s
        return s

    # ---- sources
    def candidates(self):
        """The configured sources, then the running servers found in the process list (no key: a server that needs
        one shows up as 'needs API key'); the one that answered last goes first."""
        seen, out = set(), []
        for url, key in self.sources:
            if url not in seen:
                seen.add(url)
                out.append({"url": url, "key": key, "origin": "config"})
        if self.discover:
            for s in self.servers:
                if s.get("url") and s["url"] not in seen:
                    seen.add(s["url"])
                    out.append({"url": s["url"], "key": "", "origin": "process"})
        out.sort(key=lambda c: c["url"] != self.good_source)
        return out

    def fetch_metrics(self):
        """GET /metrics of the first source that is a Strata server (JSON with "live" and "engine"); read-only.
        Returns (metrics or None, the status of every source tried - without keys)."""
        status = []
        for c in self.candidates():
            st = {"url": c["url"], "origin": c["origin"], "key": bool(c["key"]), "state": "offline"}
            status.append(st)
            req = urllib.request.Request(c["url"] + "/metrics", headers={"Accept": "application/json"})
            if c["key"]:
                req.add_header("Authorization", "Bearer " + c["key"])
            try:
                with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT) as r:
                    body = r.read(16_000_000)
                m = json.loads(body)
                if not isinstance(m, dict) or "live" not in m or "engine" not in m:
                    st["state"] = "kein Strata-Server"
                    continue
            except urllib.error.HTTPError as e:
                st["state"] = "API-Key nötig" if e.code == 401 else f"HTTP {e.code}"
                continue
            except (ValueError, UnicodeDecodeError):
                st["state"] = "kein Strata-Server"
                continue
            except Exception:
                continue
            st["state"] = "online"
            m["_source"] = c["url"]
            self.good_source = c["url"]
            return m, status
        return None, status

    def account_requests(self, m):
        """Counts the requests not seen before into the totals; returns them."""
        st = self.state
        new = []
        for r in m.get("requests") or []:
            key = f"{r.get('time')}-{r.get('prompt_tokens')}-{r.get('output_tokens')}"
            if key in self.seen_requests:
                continue
            self.seen_requests.add(key)
            new.append(r)
            st["requests"] += 1
            pt, reused = r.get("prompt_tokens") or 0, r.get("reused") or 0
            read = r.get("prompt_read") if r.get("prompt_read") is not None else max(0, pt - reused)
            st["prompt_tokens"] += pt
            st["reused"] += reused
            st["read"] += read or 0
            st["output_tokens"] += r.get("output_tokens") or 0
            # the meter only counts requests that finished while it was measuring (not ones from before meter_since or
            # from while this dashboard was not running), so tokens and energy cover the same time
            if (r.get("time") or 0) >= max(st["meter_since"], self.started):
                mt = st["meter_tokens"]
                mt["requests"] += 1
                mt["prompt"] += pt
                mt["read"] += read or 0
                mt["out"] += r.get("output_tokens") or 0
                mt["prompt_s"] = mt.get("prompt_s", 0.0) + (r.get("prompt_ms") or 0) / 1000
                mt["decode_s"] = mt.get("decode_s", 0.0) + (r.get("decode_ms") or 0) / 1000
            st["prompt_ms"] += r.get("prompt_ms") or 0
            st["decode_ms"] += r.get("decode_ms") or 0
            st["drafts_offered"] += r.get("drafts_offered") or 0
            st["drafts_accepted"] += r.get("drafts_accepted") or 0
            st["engine_file_mb"] += r.get("file_mb") or 0
            st["longest_prompt"] = max(st["longest_prompt"], pt)
            w = r.get("engine_generated") or r.get("output_tokens") or 0
            if r.get("hit_rate") is not None and w:
                st["hit_weighted"] += r["hit_rate"] * w
                st["pcie_weighted"] += (r.get("pcie_share") or 0) * w
                st["hit_weight"] += w
            dts = r.get("decode_tok_s")
            if dts and (r.get("output_tokens") or 0) >= 64 and dts > st["peak_decode"]:
                st["peak_decode"], st["peak_decode_at"] = dts, r.get("time")
            t = r.get("time") or 0
            if dts and (r.get("output_tokens") or 0) >= 16 and t >= (st.get("last_decode") or {}).get("at", 0):
                st["last_decode"] = {"tps": dts, "tokens": r.get("output_tokens"), "at": t}
            if read and read >= 256 and r.get("prompt_ms") and t >= (st.get("last_prefill") or {}).get("at", 0):
                st["last_prefill"] = {"tps": read / (r["prompt_ms"] / 1000), "tokens": read, "at": t}
            if read and read >= 1024 and r.get("prompt_ms"):
                pps = read / (r["prompt_ms"] / 1000)
                if pps > st["peak_prefill"]:
                    st["peak_prefill"], st["peak_prefill_at"] = pps, r.get("time")
        return new

    def disk_sample(self, now):
        cur = psutil.disk_io_counters(perdisk=True) or {}
        if not IS_WIN:                              # whole disks and md/dm volumes only (no partitions, no members)
            cur = {k: v for k, v in cur.items() if k in self.letters}
        drives = {}
        if self.prev_disk is not None:
            dt = max(1e-3, now - self.prev_t)
            for name, c in cur.items():
                p = self.prev_disk.get(name)
                if p is None:
                    continue
                dr, dw = max(0, c.read_bytes - p.read_bytes), max(0, c.write_bytes - p.write_bytes)
                label = self.letters.get(name, name)
                tot = self.state["disk"].setdefault(label, {"read": 0, "write": 0})
                tot["read"] += dr
                tot["write"] += dw
                drives[label] = {"read_mbs": dr / dt / 1e6, "write_mbs": dw / dt / 1e6,
                                 "boot_read": c.read_bytes, "boot_write": c.write_bytes,
                                 "total_read": tot["read"], "total_write": tot["write"]}
        self.prev_disk, self.prev_t = cur, now
        return drives

    def engine_log(self):
        """--log, else the log of a running server's config, else --engine-config's, else the newest Strata log."""
        if self.log_path:
            return self.log_path
        logs = [s["log"] for s in self.servers if s.get("log") and s["log"].exists()]
        if logs:
            return max(logs, key=lambda p: p.stat().st_mtime)
        if self.engine_config:
            p = config_log(self.engine_config)
            if p and p.exists():
                return p
        return newest_glob_log()

    def log_sample(self, now):
        path = self.engine_log()
        lc = self.log_cache
        if path is None:
            return lc
        try:
            mt = path.stat().st_mtime
        except OSError:
            return lc
        # a busy engine writes its log all the time: parse at most every 5 s
        if path != lc["path"]:                      # another engine log: nothing of the old one carries over
            lc.update(timing=None, suffix=None, park_bpt=None)
        if path != lc["path"] or (mt != lc["mtime"] and now - lc["parsed_at"] >= 5):
            lc.update(path=path, mtime=mt, parsed_at=now)
            for line in reversed(tail_lines(path)):
                m = RE_TIMING.search(line)
                if m:
                    g = [float(x) for x in m.groups()]
                    lc["timing"] = {"windows": g[0], "tokens_per_window": g[2], "ms_per_window": g[3],
                                    "verify": g[4], "gpu_wait": g[5], "host": g[6], "cpu_experts": g[7],
                                    "stage": g[8], "draft": g[9]}
                    break
            for line in reversed(tail_lines(path, 50_000)):
                m = RE_SUFFIX.search(line)
                if m:
                    lc["suffix"] = {"windows": int(m.group(1)), "accepted": int(m.group(2)), "offered": int(m.group(3))}
                    break
            # parked conversations: bytes per token of the last 200 parks (Σ bytes / Σ tokens) -> token estimate in the UI
            parks = [m.groups() for m in map(RE_PARK.search, tail_lines(path, 2_000_000)) if m][-200:]
            tok = sum(int(t) for t, _ in parks)
            if tok:
                lc["park_bpt"] = {"bytes_per_token": sum(int(b) for _, b in parks) / tok, "samples": len(parks)}
        return lc

    def io_sample(self, io, now):
        """Strata process I/O: deltas per process (restarts and several processes add up), MB/s now + the totals."""
        tot = self.state["strata_io"]
        rate = {"engine": [0.0, 0.0], "server": [0.0, 0.0]}
        if self.prev_io_t is not None:
            dt = max(1e-3, now - self.prev_io_t)
            for key, (kind, rd, wr) in io.items():
                p = self.prev_io.get(key)
                dr, dw = (rd - p[1], wr - p[2]) if p else (rd, wr)   # a process started since the last tick: all new
                dr, dw = max(0, dr), max(0, dw)
                tot[kind]["read"] += dr
                tot[kind]["write"] += dw
                rate[kind][0] += dr / dt / 1e6
                rate[kind][1] += dw / dt / 1e6
        self.prev_io, self.prev_io_t = io, now
        return {k: {"read_mbs": v[0], "write_mbs": v[1], "total_read": tot[k]["read"], "total_write": tot[k]["write"]}
                for k, v in rate.items()}

    def meter_sample(self, now, bucket, gpu_w, cpu_pct):
        """Adds the time since the last tick to the bucket the engine is in now (1 Hz sampling of its state)."""
        prev = getattr(self, "prev_meter_t", None)
        self.prev_meter_t = now
        if prev is None:
            return
        dt = now - prev
        if dt <= 0:
            return
        if dt > MAX_TICK_GAP:                       # the PC slept or the dashboard hung: not running time
            dt = 1.0
        b = self.state["meter"][bucket]
        b["t"] += dt
        b["gpu_j"] += (gpu_w or 0.0) * dt
        b["cpu_s"] += (cpu_pct or 0.0) / 100 * dt

    def energy_view(self, now, bucket, gpu_w, cpu_pct):
        """Wall power now, energy and cost per bucket, the cost per 1M tokens and the 24 h projection."""
        s, st = self.settings, self.state
        psu, cpu_x = s["psu_factor"], s["cpu_extra_w"]
        rest = max(0.0, s["wall_idle_w"] - s["gpu_idle_w"] * psu)
        wall_j = lambda b: rest * b["t"] + psu * b["gpu_j"] + cpu_x * b["cpu_s"]
        kwh = lambda j: j / 3.6e6
        price = s["price_eur_kwh"]
        mb = st["meter"]
        mt = st["meter_tokens"]
        # The busy time (and its energy) comes from the 1 Hz state sampling, which is unbiased for the total but
        # misses most sub-second prefills.  So the split between prefill and decode is taken from the requests' own
        # timings (prompt_ms / decode_ms, same period), and the sampled busy buckets are shared out by that ratio.
        busy = {f: mb["prefill"][f] + mb["decode"][f] for f in ("t", "gpu_j", "cpu_s")}
        ps, ds = mt.get("prompt_s", 0.0), mt.get("decode_s", 0.0)
        if ps + ds > 0:
            r = ps / (ps + ds)
            split = {"prefill": {f: v * r for f, v in busy.items()}, "decode": {f: v * (1 - r) for f, v in busy.items()}}
        else:
            split = {"prefill": mb["prefill"], "decode": mb["decode"]}
        src = {"prefill": split["prefill"], "decode": split["decode"], "idle": mb["idle"], "offline": mb["offline"]}
        per = {}
        for k in BUCKETS:
            b = src[k]
            j = wall_j(b)
            per[k] = {"t": b["t"], "kwh": kwh(j), "gpu_kwh": kwh(b["gpu_j"]), "eur": kwh(j) * price,
                      "avg_w": j / b["t"] if b["t"] else None, "avg_gpu_w": b["gpu_j"] / b["t"] if b["t"] else None}
        run_t = sum(per[k]["t"] for k in BUCKETS)
        online_t = run_t - per["offline"]["t"]
        busy_t = busy["t"]
        all_j = sum(wall_j(mb[k]) for k in BUCKETS)
        busy_j = wall_j(busy)
        idle_j = wall_j(mb["idle"])             # engine online but not computing
        off_j = wall_j(mb["offline"])           # engine not reachable (stopped, loading, restarting)
        per_m = lambda eur, n: eur / n * 1e6 if n else None
        # online idle energy shared out by the busy-time split (prefill vs decode); offline time is not Strata's
        idle_eur = kwh(idle_j) * price
        share_p = per["prefill"]["t"] / busy_t if busy_t else 0.5
        cpu_now = (cpu_pct or 0.0) / 100
        wall_now = rest + psu * (gpu_w or 0.0) + cpu_x * cpu_now
        # 24 h, all from the same meter period: tokens per running second (= the utilisation so far) and tokens per
        # busy second (= 100 % busy with the same mix of reading and writing); now = full * util
        day = 86400
        proj = {"util": busy_t / run_t if run_t else None,
                "now_in": mt["read"] / run_t * day if run_t else None,
                "now_in_prompt": mt["prompt"] / run_t * day if run_t else None,
                "now_out": mt["out"] / run_t * day if run_t else None,
                "full_in": mt["read"] / busy_t * day if busy_t else None,
                "full_out": mt["out"] / busy_t * day if busy_t else None,
                "decode_only": st["output_tokens"] / (st["decode_ms"] / 1000) * day if st["decode_ms"] else None,
                "kwh_now": kwh(all_j) / run_t * day if run_t else None,
                "kwh_full": kwh(busy_j) / busy_t * day if busy_t else None}
        proj["eur_now"] = proj["kwh_now"] * price if proj["kwh_now"] is not None else None
        proj["eur_full"] = proj["kwh_full"] * price if proj["kwh_full"] is not None else None
        return {
            "settings": s, "rest_w": rest, "bucket": bucket,
            "now": {"wall": wall_now, "gpu": gpu_w, "rest": rest, "cpu_extra": cpu_x * cpu_now},
            "since": st["meter_since"], "tokens_since": st["since"],
            "run_t": run_t, "online_t": online_t, "busy_t": busy_t, "per": per,
            "kwh": kwh(all_j), "gpu_kwh": sum(per[k]["gpu_kwh"] for k in BUCKETS), "eur": kwh(all_j) * price,
            "busy_kwh": kwh(busy_j), "idle_kwh": kwh(idle_j), "offline_kwh": kwh(off_j),
            "avg_w": all_j / run_t if run_t else None,
            "avg_gpu_w": sum(mb[k]["gpu_j"] for k in BUCKETS) / run_t if run_t else None,
            "avg_busy_w": busy_j / busy_t if busy_t else None,
            "avg_idle_w": idle_j / mb["idle"]["t"] if mb["idle"]["t"] else None,
            "avg_offline_w": off_j / mb["offline"]["t"] if mb["offline"]["t"] else None,
            "tokens": dict(mt),
            # active only: the energy while reading / writing per token read / written
            "eur_per_m_in": per_m(per["prefill"]["eur"], mt["read"]),
            "eur_per_m_out": per_m(per["decode"]["eur"], mt["out"]),
            "eur_per_m_prompt": per_m(per["prefill"]["eur"], mt["prompt"]),
            # including the online idle time (not engine-offline time), shared out by the busy-time split
            "eur_per_m_in_all": per_m(per["prefill"]["eur"] + idle_eur * share_p, mt["read"]),
            "eur_per_m_out_all": per_m(per["decode"]["eur"] + idle_eur * (1 - share_p), mt["out"]),
            "projection": proj,
        }

    # ---- loop
    def run(self):
        while True:
            t0 = time.time()
            box = self.reset_box
            if box is not None:
                self.reset_box = None
                try:
                    box["result"] = self.do_reset()
                except Exception as e:
                    box["result"] = None
                    with self.lock:
                        self.snapshot["error"] = "reset: " + repr(e)
                box["event"].set()
            try:
                self.tick(t0)
            except Exception as e:  # never die
                with self.lock:
                    self.snapshot["error"] = repr(e)
            time.sleep(max(0.2, 1.0 - (time.time() - t0)))

    @staticmethod
    def batch_view(live):
        """--batch: the slots summed up (decode rate of all slots, how many read / decode / idle)."""
        slots = live.get("slots") or []
        if not slots:
            return None
        busy = [s for s in slots if s.get("state") != "idle"]
        return {"slots": len(slots), "busy": len(busy),
                "reading": sum(1 for s in busy if s.get("state") == "reading"),
                "decoding": sum(1 for s in busy if s.get("state") != "reading"),
                "tok_s_sum": sum(s.get("tok_s") or 0 for s in busy),
                "generated_sum": sum(s.get("generated") or 0 for s in busy),
                "held_tokens": sum(s.get("held_tokens") or 0 for s in slots if s.get("state") == "idle")}

    def tick(self, now):
        proc, io, servers = strata_processes(now)
        self.servers = server_info(servers)
        m, status = self.fetch_metrics()
        self.source_status = status
        drives = self.disk_sample(now)
        com = commit_info()
        sio = self.io_sample(io, now)
        lc = self.log_sample(now)
        new_records = self.account_requests(m) if m else []
        if m:
            self.last_m = m
            self.last_seen = now
        shown = m or self.last_m or {}             # offline: keep the last engine facts and requests, marked stale
        hw = {k: v for k, v in (shown.get("hardware") or {}).items()
              if not k.startswith(("gpu", "cpu")) and k != "gpus"}
        try:
            gpus = self.gpus.read() if self.gpus else []
        except Exception as e:
            gpus, self.gpu_error = [], repr(e)
        hw.update(gpu_totals(gpus))
        hw.update(cpu=psutil.cpu_percent(None), cpu_name=self.cpu_name,
                  cores=psutil.cpu_count(False), threads=psutil.cpu_count(True))
        live = (m or {}).get("live") or {"state": "offline"}
        batch = self.batch_view(live) if m else None
        eng = shown.get("engine") or {}
        st = self.state
        power = hw.get("gpu_power")
        if power and power > st["peak_power"]:
            st["peak_power"], st["peak_power_at"] = power, now
        bucket = ("offline" if m is None else "prefill" if live.get("state") == "reading"
                  else "decode" if live.get("state") == "generating" else "idle")
        self.meter_sample(now, bucket, power, hw.get("cpu"))
        energy = self.energy_view(now, bucket, power, hw.get("cpu"))
        wall = energy["now"]["wall"]
        if wall > st.get("peak_wall", 0):
            st["peak_wall"], st["peak_wall_at"] = wall, now
        h = self.hist
        prev_t = h["t"][-1] if h["t"] else now - 1
        # throughput of all slots together: what their counters grew by since the last tick (RateMeter), plus late
        # tokens that fell into this tick; what the finished requests settle later is added in place (_spread)
        try:
            if m:
                dec, pre, late = self.meter.tick(now, prev_t, live, m.get("time"), new_records)
            else:
                self.meter.reset(now)
                dec, pre, late = 0, 0, []
        except Exception as e:                      # never a tick without its history point
            self.meter_error = repr(e)
            self.meter = RateMeter()
            dec, pre, late = 0, 0, []
        dt = max(0.2, now - prev_t)
        with self.lock:                             # (a reader sees every column of a tick, or none)
            h["t"].append(now)
            h["decode"].append((dec + self.carry["decode"]) / dt)
            h["prefill"].append((pre + self.carry["prefill"]) / dt)
            self.carry = {"decode": 0.0, "prefill": 0.0}
            for key, t0, t1, tokens in late:
                self._spread(key, t0, t1, tokens)
            h["slots_busy"].append(batch["busy"] if batch else None)
            h["slots_reading"].append(batch["reading"] if batch else None)
            h["slots_decoding"].append(batch["decoding"] if batch else None)
            # utilisation: a request running (in a slot or outside), and the share of slots busy
            running = (batch["busy"] if batch else 0) + int(live.get("outside_slots") or 0)
            h["active"].append(None if m is None else 100.0 if running or live.get("state") in ("reading", "generating")
                               else 0.0)
            h["slots_pct"].append(100.0 * batch["busy"] / batch["slots"] if batch and batch["slots"] else None)
            h["power"].append(power)
            h["wall"].append(wall)
            h["strata_r"].append(sio["engine"]["read_mbs"])
            h["strata_w"].append(sio["engine"]["write_mbs"])
            h["gpu_util"].append(hw.get("gpu_util"))
            h["vram_used"].append(hw.get("gpu_mem_used"))
            h["pcie_rx"].append(hw.get("gpu_pcie_rx_mb"))
            h["pcie_tx"].append(hw.get("gpu_pcie_tx_mb"))
            for g in gpus:
                i = g["index"]
                h[f"gpu{i}_util"].append(g.get("util"))
                h[f"gpu{i}_power"].append(g.get("power"))
                h[f"gpu{i}_rx"].append(g.get("pcie_rx_mb"))
                h[f"gpu{i}_tx"].append(g.get("pcie_tx_mb"))
                h[f"gpu{i}_temp"].append(g.get("temp"))
            h["ram_used"].append(com["phys_total"] - com["phys_avail"])
            h["commit_used"].append(com["commit_used"])
            h["cpu"].append(hw.get("cpu"))
            for label, d in drives.items():
                h[f"disk_r_{label}"].append(d["read_mbs"])
                h[f"disk_w_{label}"].append(d["write_mbs"])
        # Strata's share of all SSD traffic since the meter started (both counted only while the dashboard runs)
        base = st.get("disk_at_meter") or {}
        disk_r = sum(v["read"] - (base.get(k) or {}).get("read", 0) for k, v in st["disk"].items())
        disk_w = sum(v["write"] - (base.get(k) or {}).get("write", 0) for k, v in st["disk"].items())
        share_r = min(1.0, sio["engine"]["total_read"] / disk_r) if disk_r > 0 else None
        share_w = min(1.0, sio["engine"]["total_write"] / disk_w) if disk_w > 0 else None
        hit = st["hit_weighted"] / st["hit_weight"] if st["hit_weight"] else None
        pcie = st["pcie_weighted"] / st["hit_weight"] if st["hit_weight"] else None
        reqs = []
        for r in shown.get("requests") or []:
            pt, reused = r.get("prompt_tokens") or 0, r.get("reused") or 0
            read = r.get("prompt_read") if r.get("prompt_read") is not None else max(0, pt - reused)
            reqs.append({"time": r.get("time"), "prompt": pt, "reused": reused, "read": read,
                         "out": r.get("output_tokens"), "prompt_ms": r.get("prompt_ms"),
                         "prefill_tps": (read / (r["prompt_ms"] / 1000)) if read and r.get("prompt_ms") else None,
                         "decode_tps": r.get("decode_tok_s"), "hit": r.get("hit_rate"), "pcie": r.get("pcie_share"),
                         "file_mb": r.get("file_mb"), "finish": r.get("finish"),
                         "accept": (r["drafts_accepted"] / r["drafts_offered"]) if r.get("drafts_offered") else None,
                         "duration": r.get("duration_s")})
        # the newest values from the engine's list too (requests counted before a dashboard restart are skipped above)
        for r in reqs:                              # newest first
            if r["decode_tps"] and (r["out"] or 0) >= 16 and (r["time"] or 0) > (st.get("last_decode") or {}).get("at", 0):
                st["last_decode"] = {"tps": r["decode_tps"], "tokens": r["out"], "at": r["time"]}
            if r["prefill_tps"] and (r["read"] or 0) >= 256 and (r["time"] or 0) > (st.get("last_prefill") or {}).get("at", 0):
                st["last_prefill"] = {"tps": r["prefill_tps"], "tokens": r["read"], "at": r["time"]}
        snap = {
            "now": now,
            "platform": "windows" if IS_WIN else "linux",
            "source": (m or {}).get("_source"),
            "sources": status,
            "servers": [{k: (str(v) if isinstance(v, Path) else v) for k, v in s.items()} for s in self.servers],
            "online": m is not None,
            "stale_at": None if m else (self.last_m or {}).get("time"),
            "last_seen": self.last_seen,
            "engine": {k: eng.get(k) for k in ("model", "version", "max_context", "kv", "kv_resident", "expert_slots",
                                               "expert_cache_mib", "spec", "mtp_max", "pool_workers", "pcie_frac",
                                               "spec_min_p", "vram_free_mib", "conversation_cache_mib",
                                               "conversation_cache_slots", "arena_mib", "batch_slots")},
            "live": live,
            "batch": batch,
            "hardware": hw,
            "gpus": gpus,
            "gpu_backend": self.gpus.backend if self.gpus else None,
            "gpu_error": self.gpu_error,
            "conversation_cache": ({**shown["conversation_cache"], "park_bpt": lc.get("park_bpt")}
                                   if isinstance(shown.get("conversation_cache"), dict) else shown.get("conversation_cache")),
            "server_totals": (m or {}).get("totals"),
            "totals": {k: st[k] for k in ("since", "requests", "prompt_tokens", "reused", "read", "output_tokens",
                                          "prompt_ms", "decode_ms", "drafts_offered", "drafts_accepted",
                                          "engine_file_mb", "peak_decode", "peak_decode_at", "peak_prefill",
                                          "peak_prefill_at", "peak_power", "peak_power_at", "longest_prompt")}
                      | {k: st.get(k) for k in ("last_prefill", "last_decode", "peak_wall", "peak_wall_at")},
            "hit_rate": hit, "pcie_share": pcie,
            "memory": {**com, "process": proc},
            "disks": drives,
            "energy": energy,
            "strata_io": {**sio, "share_read": share_r, "share_write": share_w, "procs": len(io)},
            "sessions": session_files(),
            "timing": lc.get("timing"), "suffix": lc.get("suffix"),
            "log": str(lc.get("path")) if lc.get("path") else None,
            "requests": reqs[:12],
            "rates": {**self.rates_view(), "error": self.meter_error},
        }
        with self.lock:
            self.snapshot = snap
        self._coarse_rebuild()
        if now - self.last_save > 15:
            self.save_state()
            self.last_save = now
        if now - self.last_coarse_save > 60:
            self.save_coarse()
            self.last_coarse_save = now

    # ---- history: 1 s for 10 minutes, 10-s means for 6 hours
    def _spread(self, key, t0, t1, tokens):
        """Adds tokens made between t0 and t1 to the history, each tick its share by overlap (a tick holds the rate of
        the time since the tick before).  The share after the newest tick comes with the next one; the share before
        the 1-s history goes into the 10-s means."""
        t, v = self.hist["t"], self.hist[key]
        if not t or not tokens:
            return
        if t1 - t0 < 1e-3:
            t0 = t1 - 1e-3
        span = t1 - t0
        if t1 > t[-1]:
            self.carry[key] += tokens * (t1 - max(t0, t[-1])) / span
        lo = t[0] - 1.0
        first = int(lo // COARSE_S) + 1             # (the same as _coarse_rebuild's)
        if t0 < lo:
            self._spread_coarse(key, t0, min(t1, lo), tokens / span)
        off = len(t) - len(v)
        with self.lock:
            for i in range(len(t) - 1, max(off, 0) - 1, -1):
                a, b = (t[i - 1] if i else lo), t[i]
                if b <= t0:
                    break
                o = min(b, t1) - max(a, t0)
                if o > 0:
                    v[i - off] = (v[i - off] or 0) + tokens * o / span / max(0.2, b - a)
                    bk = int(b // COARSE_S)
                    if bk < first:              # the oldest bucket, only partly in the 1-s history: never rebuilt
                        e = self.coarse.get(bk)
                        if e is not None:
                            e[key] = (e.get(key) or 0) + tokens * o / span / COARSE_S
                    else:
                        self.coarse_from = bk if self.coarse_from is None else min(self.coarse_from, bk)

    def _spread_coarse(self, key, t0, t1, rate):
        with self.lock:
            for bk in range(int(t0 // COARSE_S), int(t1 // COARSE_S) + 1):
                e = self.coarse.get(bk)
                o = min(t1, (bk + 1) * COARSE_S) - max(t0, bk * COARSE_S)
                if e is not None and o > 0:
                    e[key] = (e.get(key) or 0) + rate * o / COARSE_S

    def _coarse_rebuild(self):
        """The 10-s means of the buckets the 1-s history holds completely: the open one and the one just closed
        every tick, from coarse_from on when late tokens changed older ticks.  Older buckets stay as they are."""
        t = list(self.hist["t"])
        if not t:
            return
        first = int((t[0] - 1.0) // COARSE_S) + 1
        cur = int(t[-1] // COARSE_S)
        start = max(first, min(cur - 1, self.coarse_from if self.coarse_from is not None else cur))
        self.coarse_from = None
        idx = [i for i, ti in enumerate(t) if ti // COARSE_S >= start]
        if not idx:
            return
        cols = {k: (len(t) - len(v), list(v)) for k, v in self.hist.items() if k != "t"}
        groups = collections.defaultdict(list)
        for i in idx:
            groups[int(t[i] // COARSE_S)].append(i)
        out = {}
        for bk, ii in groups.items():
            e = {"t": t[ii[-1]]}
            for k, (off, vals) in cols.items():
                xs = [vals[i - off] for i in ii if i >= off and vals[i - off] is not None]
                e[k] = sum(xs) / len(xs) if xs else None
            out[bk] = e
        with self.lock:
            self.coarse.update(out)
            while len(self.coarse) > COARSE_N:
                self.coarse.popitem(last=False)
            self._day_rebuild(min(out), max(out))

    def _day_rebuild(self, b0, b1):
        """The minutes the 10-s buckets b0..b1 belong to, from their means (called with the lock)."""
        per = DAY_S // COARSE_S
        for mn in range(b0 // per, b1 // per + 1):
            es = [self.coarse[b] for b in range(mn * per, (mn + 1) * per) if b in self.coarse]
            if not es:
                continue
            e = {"t": es[-1]["t"]}
            for k in DAY_KEYS:
                xs = [x.get(k) for x in es if x.get(k) is not None]
                e[k] = sum(xs) / len(xs) if xs else None
            self.day[mn] = e
            self.day.move_to_end(mn)
        while len(self.day) > DAY_N:
            self.day.popitem(last=False)

    def load_coarse(self):
        try:
            data = json.loads(self.coarse_file.read_text(encoding="utf-8"))
            if isinstance(data, list):
                data = {"coarse": data}
            now = time.time()
            for store, rows, keep in ((self.coarse, data.get("coarse") or [], COARSE_S * COARSE_N),
                                      (self.day, data.get("day") or [], DAY_S * DAY_N)):
                for bk, e in rows:
                    if e.get("t", 0) >= now - keep:
                        store[int(bk)] = e
            if self.coarse and not self.day:            # (a file from before the 24-h view: its minutes from the 6 h)
                self._day_rebuild(min(self.coarse), max(self.coarse))
        except (OSError, ValueError, TypeError, AttributeError):
            pass

    def save_coarse(self):
        with self.lock:
            data = {name: [[bk, {k: (round(v, 2) if isinstance(v, float) and k != "t" else v) for k, v in e.items()}]
                           for bk, e in store.items()] for name, store in (("coarse", self.coarse), ("day", self.day))}
        try:
            tmp = self.coarse_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
            os.replace(tmp, self.coarse_file)
        except OSError:
            pass

    @staticmethod
    def _out(v):
        return round(max(0.0, v), 2) if isinstance(v, float) else v      # (a taken-back estimate: never below 0)

    def history(self, seconds, keys=None):
        with self.lock:
            n = min(len(self.hist["t"]), seconds)
            return {k: [self._out(x) for x in list(v)[-n:]] for k, v in self.hist.items() if not keys or k in keys}

    def history_since(self, t_after):
        """The 1-s points newer than t_after (the stream sends each tick once)."""
        with self.lock:
            t = list(self.hist["t"])
            n = len(t) - next((i for i in range(len(t) - 1, -1, -1) if self._out(t[i]) <= t_after), -1) - 1
            return {k: [self._out(x) for x in list(v)[-n:]] if n else [] for k, v in self.hist.items()}

    def coarse_history(self, keys=None, day=False):
        with self.lock:
            rows = list((self.day if day else self.coarse).values())
        ks = sorted({k for e in rows for k in e} - {"t"})
        out = {"t": [e["t"] for e in rows]}
        for k in ks:
            if not keys or k in keys:
                out[k] = [self._out(e.get(k)) for e in rows]
        return out

    def rates_view(self):
        """Throughput of the last 5 s and 60 s (tokens per second, all slots)."""
        h = self.hist
        def mean(k, n):
            v = list(h[k])[-n:]
            return sum(v) / len(v) if v else None
        return {"decode_5s": mean("decode", 5), "decode_60s": mean("decode", 60),
                "prefill_5s": mean("prefill", 5), "prefill_60s": mean("prefill", 60)}

    def get(self):
        with self.lock:
            return dict(self.snapshot)


# ------------------------------------------------------------------------------------------------ HTTP
def make_handler(col, ctl=None, adm=None, models=None):
    page = HERE / "index.html"

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _ctl_token(self):
            for part in (self.headers.get("Cookie") or "").split(";"):
                k, _, v = part.strip().partition("=")
                if k == g3control.COOKIE:
                    return v
            return None

        def _same_origin(self):
            """Writes to G3 only from this page: no other site may ride the login (and JSON forces a CORS preflight)."""
            site = (self.headers.get("Sec-Fetch-Site") or "").lower()
            if site and site not in ("same-origin", "none"):
                return False
            origin = self.headers.get("Origin")
            if origin and origin.split("://", 1)[-1].rstrip("/").lower() != (self.headers.get("Host") or "").lower():
                return False
            return (self.headers.get("Content-Type") or "").startswith("application/json")

        def _control(self, path, body):
            if not self._same_origin():
                return self._send(403, b'{"error": "nur von der Monitor-Seite selbst"}', "application/json")
            tok = self._ctl_token()
            try:
                data = json.loads(body or b"{}")
                if path == "/api/control/login":
                    tok = ctl.login(str((data or {}).get("password") or ""))
                    raw = json.dumps({"ok": True}).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Set-Cookie", f"{g3control.COOKIE}={tok}; Path=/; HttpOnly; SameSite=Strict; "
                                                   f"Max-Age={g3control.SESSION_S}")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    return self.wfile.write(raw)
                if path == "/api/control/logout":
                    ctl.logout(tok)
                    out = {"ok": True}
                elif path == "/api/control/power":
                    out = ctl.save_power(tok, data)
                elif path == "/api/control/fan":
                    out = ctl.save_fan(tok, data)
                elif path == "/api/control/strata/config" and adm:
                    ctl._need(tok)
                    out = {"saved": adm.save(data)}
                    if data.get("restart"):
                        out["restart"] = adm.restart()
                elif path == "/api/control/strata/restart" and adm:
                    ctl._need(tok)
                    out = adm.restart()
                elif path == "/api/control/model" and models:
                    ctl._need(tok)
                    out = models.switch(str((data or {}).get("id") or ""))
                else:
                    return self._send(404, b"not found", "text/plain")
            except PermissionError as e:
                return self._send(401, json.dumps({"error": str(e)}).encode(), "application/json")
            except ConnectionError as e:
                return self._send(502, json.dumps({"error": str(e)}).encode(), "application/json")
            except (ValueError, TypeError) as e:
                return self._send(400, json.dumps({"error": str(e)}).encode(), "application/json")
            except OSError as e:
                return self._send(500, json.dumps({"error": str(e)}).encode(), "application/json")
            self._send(200, json.dumps(out).encode(), "application/json")

        def do_GET(self):
            path = self.path.split("?")[0]
            if path in ("/", "/index.html"):
                self._send(200, page.read_bytes(), "text/html; charset=utf-8")
            elif path == "/api/snapshot":
                self._send(200, json.dumps(col.get()).encode(), "application/json")
            elif path == "/api/history":
                q = urllib.parse.parse_qs(self.path.partition("?")[2])
                keys = set(",".join(q.get("keys", [])).split(",")) - {""} or None
                if keys:
                    keys.add("t")
                res = (q.get("res") or [""])[0]
                h = (col.coarse_history(keys) if res == str(COARSE_S) else col.coarse_history(keys, day=True)
                     if res == str(DAY_S) else col.history(HISTORY, keys))
                self._send(200, json.dumps(h).encode(), "application/json")
            elif path == "/api/control" and ctl:
                self._send(200, json.dumps(ctl.view(self._ctl_token())).encode(), "application/json")
            elif path == "/api/models":
                self._send(200, json.dumps(models.view() if models else {"available": False}).encode(),
                           "application/json")
            elif path == "/api/strata" and adm:
                # read by everyone; the engine log's tail only with the login
                admin = bool(ctl and ctl.session(self._ctl_token()))
                self._send(200, json.dumps(adm.view(logged_in=admin)).encode(), "application/json")
            elif path == "/api/stream":
                # Server-Sent Events: one snapshot per second (+ the newest history point)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                try:
                    sent, n = (col.history(1).get("t") or [0])[-1], 0
                    while True:
                        point = col.history_since(sent)
                        if point.get("t"):
                            sent = point["t"][-1]
                        data = {"snap": col.get(), "point": point}
                        if n % 5 == 0:      # throughput settled later by the finished requests (RateMeter)
                            data["settled"] = col.history(HISTORY, {"t", "decode", "prefill"})
                        n += 1
                        self.wfile.write(b"data: " + json.dumps(data).encode() + b"\n\n")
                        self.wfile.flush()
                        time.sleep(1)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    return
            else:
                self._send(404, b"not found", "text/plain")

        def do_POST(self):
            # the writes: the power/price settings, a new counting period (the old one is archived) and /api/control/*
            # (G3 power/fans, Strata settings/restart) - all of them only with the admin login when there is one (ctl)
            path = self.path.split("?")[0]
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if not 0 <= n <= 10_000:
                return self._send(413, b"too large", "text/plain")
            body = self.rfile.read(n) if n else b"{}"
            if path.startswith("/api/control/") and ctl:
                return self._control(path, body)
            if ctl and path in ("/api/settings", "/api/reset"):
                if not self._same_origin():
                    return self._send(403, b'{"error": "nur von der Monitor-Seite selbst"}', "application/json")
                if not ctl.session(self._ctl_token()):
                    return self._send(401, '{"error": "nur nach Anmeldung"}'.encode(), "application/json")
            try:
                if path == "/api/settings":
                    data = json.loads(body or b"{}")
                    if not isinstance(data, dict):
                        raise ValueError("expected an object")
                    out = {"settings": col.update_settings(data)}
                elif path == "/api/reset":
                    archive = col.request_reset()
                    if archive is None:
                        return self._send(503, b'{"error": "reset timed out"}', "application/json")
                    out = {"archived": archive}
                else:
                    return self._send(404, b"not found", "text/plain")
            except (ValueError, TypeError) as e:
                return self._send(400, json.dumps({"error": str(e)}).encode(), "application/json")
            except OSError as e:
                return self._send(500, json.dumps({"error": str(e)}).encode(), "application/json")
            self._send(200, json.dumps(out).encode(), "application/json")

    return H


def main():
    global STATE_FILE, SETTINGS_FILE
    ap = argparse.ArgumentParser(description="Strata LAN dashboard (Windows + Linux)")
    ap.add_argument("--port", type=int, default=8082)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--source", action="append", metavar="URL[,KEYFILE]",
                    help="a Strata server to read GET /metrics from (repeatable, asked in this order); KEYFILE holds "
                         "its API key.  Default: http://127.0.0.1:8080 with ../api_key.txt, then http://127.0.0.1:8090")
    ap.add_argument("--no-discover", action="store_true",
                    help="do not also ask the Strata servers found in the process list")
    ap.add_argument("--strata", help="Strata checkout (or its serve/ folder) whose telemetry.py reads the GPUs; "
                                     "default ../Strata, then ../Strata-142; without one an own NVML reader is used")
    ap.add_argument("--log", help="engine log to read the decode timing from (default: the running server's config "
                                  "\"log\", else --engine-config's, else the newest Strata/strata-*.log)")
    ap.add_argument("--engine-config", help="Strata run config whose \"log\" is the engine log")
    ap.add_argument("--state", help=f"running totals file (default {STATE_FILE})")
    ap.add_argument("--settings", help=f"power/price settings file (default {SETTINGS_FILE})")
    ap.add_argument("--g3", default="http://127.0.0.1:8000", help="G3 (Genesis3) whose admin API sets the GPU power "
                    "limits and fan curves (settings menu; writes need the G3 admin password); 'off' = no menu")
    ap.add_argument("--strata-unit", default=strata_admin.UNIT, help="systemd user unit of the Strata server that "
                    "the settings menu restarts (Linux; the settings are written to --engine-config)")
    ap.add_argument("--g3-dir", default="/home/administrator/G3_VLLM", help="G3 folder (its logs/ settings are read "
                    "without a login)")
    a = ap.parse_args()
    if a.state:
        STATE_FILE = Path(a.state).resolve()
    if a.settings:
        SETTINGS_FILE = Path(a.settings).resolve()
    sources = None
    if a.source:
        sources = []
        for s in a.source:
            url, _, key = s.partition(",")
            sources.append((url.strip(), key.strip() or None))
    col = Collector(sources=sources, strata_path=a.strata, log_path=a.log, engine_config=a.engine_config,
                    discover=not a.no_discover)
    col.start()
    ctl = None if a.g3 == "off" else g3control.G3Control(a.g3, a.g3_dir)
    # the Strata settings need the login, so only with the G3 login and a run config to write to
    adm = strata_admin.StrataAdmin(a.engine_config, a.strata_unit) if ctl and a.engine_config and not IS_WIN else None
    # Modellwechsel: nur Windows (Start-*.bat) und nur mit G3-Login
    models = model_switch.ModelSwitch() if ctl and IS_WIN else None
    srv = ThreadingHTTPServer((a.host, a.port), make_handler(col, ctl, adm, models))
    srv.daemon_threads = True
    print(f"Strata dashboard on http://{a.host}:{a.port}/  (state: {STATE_FILE}, settings: {SETTINGS_FILE}, "
          f"GPUs: {len(col.gpus.cards) if col.gpus else 0} via {col.gpus.backend if col.gpus else col.gpu_error}, "
          f"sources: {', '.join(u for u, _ in col.sources)}{' + discovered' if col.discover else ''})", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        col.save_state()
        col.save_coarse()


if __name__ == "__main__":
    main()

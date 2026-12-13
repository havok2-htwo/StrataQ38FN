r"""Faehrt die ganze Matrix: je Loop-Stufe einen Server starten, 4 Thinking-Stufen durchlaufen, Server stoppen.

Reihenfolge: Loop aus (normale Config, 262K, 8 Slots; dazu einmal der Langkontext-Test) -> Loop x2 -> Loop x3.
Abgebrochene Laeufe: einfach neu starten, fertige Aufgaben werden uebersprungen.
usage: run_all.py [--only off,x2,x3] [--efforts off,low,high,xhigh] [--limit K]
"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PY = sys.executable
URL = "http://127.0.0.1:8080"
CELLS = {"off": ("strata-qwen4-ud-q4_k_xl.json", None), "x2": ("strata-qwen4-ud-q4_k_xl-loop.json", 2),
         "x3": ("strata-qwen4-ud-q4_k_xl-loop.json", 3),
         # Qwen3.8-Flash-Next UD-IQ4_XS auf der 228m-Engine (Loop-Adapter alesha-pro, T=2); Config schon fertig, kein Generator
         "q38-off": ("strata-qwen38-228m.json", None), "q38-x2": ("strata-qwen38-228m-loop2.json", 2),
         "q38-x3": ("strata-qwen38-228m-loop3.json", 3), "q38-x4": ("strata-qwen38-228m-loop4.json", 4)}
MODELS = {c: "qwen3.8-flash-next-unsloth-ud-iq4_xs-v31" for c in CELLS if c.startswith("q38")}


def up():
    try:
        with urllib.request.urlopen(URL + "/health", timeout=3) as r:
            return r.status == 200
    except Exception:                                   # noqa: BLE001
        return False


def ram():
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "$o=Get-CimInstance Win32_OperatingSystem; '{0:N1} GB frei, Commit {1:N1}/{2:N1} GB' -f ($o.FreePhysicalMemory/1MB), "
                          "(($o.TotalVirtualMemorySize-$o.FreeVirtualMemory)/1MB), ($o.TotalVirtualMemorySize/1MB)"], capture_output=True, text=True)
    return out.stdout.strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="off,x2,x3")
    ap.add_argument("--efforts", default="off,low,high,xhigh")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--no-longctx", action="store_true")
    ap.add_argument("--suite", default="small", choices=["small", "big"])
    ap.add_argument("--failed-of", default="", help='"cell:effort" an loop_eval weiterreichen (Stufenleiter)')
    ap.add_argument("--plan", default="", help='je Zelle eigene Stufen, z.B. "x2:low,high;q38-x2:medium,xhigh" (ersetzt --only/--efforts)')
    a = ap.parse_args()
    plan = [(c, e.split(",")) for c, e in (x.split(":") for x in a.plan.split(";") if x)] if a.plan else \
           [(c, a.efforts.split(",")) for c in a.only.split(",")]
    if up():
        sys.exit("Port 8080 ist belegt: erst das laufende Modell stoppen (Stop-All.bat).")
    for cell, efforts in plan:
        cfg, loop = CELLS[cell]
        if loop and not cell.startswith("q38"):
            subprocess.run([PY, str(ROOT / "_qwen4-loop-config.py"), str(loop)], check=True)
        os.environ["LOOPBENCH_MODEL"] = MODELS.get(cell, "qwen4-35b-a3b-ud-q4_k_xl")
        log = open(HERE / f"server-{cell}.log", "w", encoding="utf-8", errors="replace")
        srv = subprocess.Popen(["cmd", "/c", str(ROOT / "_run-strata-228m.cmd"), str(ROOT / "Strata" / cfg)],
                               stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        print(f"== {cell}: Server startet (pid {srv.pid}) ...", flush=True)
        t0 = time.time()
        while not up():
            if srv.poll() is not None or time.time() - t0 > 2400:
                sys.exit(f"{cell}: Server kam nicht hoch, siehe server-{cell}.log")
            time.sleep(5)
        print(f"== {cell}: bereit nach {time.time() - t0:.0f} s; RAM {ram()}", flush=True)
        try:
            if cell == "off" and not a.no_longctx:
                subprocess.run([PY, str(HERE / "loop_eval.py"), "longctx", "--cell", cell])
                print(f"== nach Langkontext: RAM {ram()}", flush=True)
            for eff in efforts:
                cmd = [PY, str(HERE / "loop_eval.py"), "run", "--cell", cell, "--effort", eff, "--suite", a.suite]
                if loop:
                    cmd += ["--loop", str(loop)]
                if a.failed_of:
                    cmd += ["--failed-of", a.failed_of]
                if a.limit:
                    cmd += ["--limit", str(a.limit)]
                subprocess.run(cmd)
            print(f"== {cell}: fertig; RAM {ram()}", flush=True)
        finally:
            subprocess.run(["taskkill", "/PID", str(srv.pid), "/T", "/F"], capture_output=True)
            for _ in range(30):
                if not up():
                    break
                time.sleep(2)
            time.sleep(10)                                # VRAM freigeben lassen
    subprocess.run([PY, str(HERE / ("report_big.py" if a.suite == "big" else "report.py"))])
    if a.failed_of:
        subprocess.run([PY, str(HERE / "report_ladder.py")])


if __name__ == "__main__":
    main()

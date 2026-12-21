"""Modellwechsel im Monitor (nur Windows): Stop-All.bat, dann das Start-Skript des gewuenschten Modells.

Die Modelle sind fest hinterlegt (MODELS), die Route nimmt nur deren id entgegen - keine beliebigen Befehle.
Der Wechsel laeuft in einem Hintergrund-Thread; view() zeigt, was gerade passiert.
"""
import json
import socket
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
STATE = HERE / "model-active.json"
PORT = 8080                      # Strata-Server (Start-Skripte nehmen denselben Port)
STOP_BAT = ROOT / "Stop-All.bat"

# Qwen3.8 laeuft seit 2026-11-23 ueber das Strata-0.2.20-Terminal (Preset v31-5090); Start-IQ4_XS.bat (0.1.43.1)
# ist seit 2026-12-02 ohne Modelldaten und startet nicht mehr.
# "match": Praefix des Modellnamens, den der laufende Server in GET /health meldet (ohne API-Key lesbar)
MODELS = [
    {"id": "qwen38-iq4xs", "label": "Qwen3.8 Flash-Next UD-IQ4_XS (v3.1)",
     "bat": Path(r"X:\dev\StrataNew\Start-v31.bat"), "model": "qwen3.8-flash-next-unsloth-ud-iq4_xs-v31",
     "match": "qwen3.8-flash-next"},
    {"id": "qwen4-q4xl", "label": "Qwen4-35B-A3B UD-Q4_K_XL",
     "bat": ROOT / "Start-Qwen4-Q4_K_XL.bat", "bat_args": ["1"], "model": "qwen4-35b-a3b-ud-q4_k_xl",
     "match": "qwen4-35b-a3b-ud-q4_k_xl"},
    # seit 2026-12-21: Mistral 5 Nano NemoChonk-95B-A7B (Strata-Pack Ultra) auf Strata 0.2.36.1 + windows/patches/nemochonk
    {"id": "nemochonk-ultra", "label": "Mistral 5 NemoChonk 95B-A7B Ultra (GPU-Vision)",
     "bat": ROOT / "Start-NemoChonk-Ultra.bat", "model": "nemochonk-ultra",
     "match": "nemochonk"},
]
BY_ID = {m["id"]: m for m in MODELS}
CREATE_NEW_CONSOLE = 0x00000010


def _listening():
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=0.3):
            return True
    except OSError:
        return False


def _served_model():
    """Name des Modells, das der Server auf PORT gerade meldet (GET /health), oder None."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=1.0) as r:
            return (json.loads(r.read() or b"{}") or {}).get("model")
    except (OSError, ValueError):
        return None


def _match(name):
    for m in MODELS:
        if name and name.startswith(m["match"]):
            return m["id"]
    return None


class ModelSwitch:
    def __init__(self, run=None):
        # run: Befehlsausfuehrer (fuer Tests austauschbar); Standard: echte Prozesse
        self._run = run or self._real_run
        self.lock = threading.Lock()
        self.job = {"state": "idle", "target": None, "message": "", "at": None}
        self.active = self._load_active()

    # ---- state -------------------------------------------------------------------------------
    @staticmethod
    def _load_active():
        try:
            return json.loads(STATE.read_text(encoding="utf-8")).get("id")
        except (OSError, ValueError):
            return None

    def _save_active(self, mid):
        self.active = mid
        STATE.write_text(json.dumps({"id": mid, "since": time.time()}), encoding="utf-8")

    def view(self):
        with self.lock:
            job = dict(self.job)
        listening = _listening()
        served = _served_model() if listening else None
        # was der Server selbst meldet, schlaegt den gemerkten Stand (auch per Desktop/Skript gestartete Modelle)
        active = _match(served) or (self.active if listening and not served else None)
        return {
            "available": True,
            "models": [{"id": m["id"], "label": m["label"], "model": m["model"]} for m in MODELS],
            "active": active,
            "served": served,
            "listening": listening,
            "job": job,
        }

    # ---- actions -----------------------------------------------------------------------------
    def switch(self, mid):
        """mid = Modell-id oder 'stop'. Startet den Wechsel im Hintergrund und kehrt sofort zurueck."""
        if mid != "stop" and mid not in BY_ID:
            raise ValueError(f"unbekanntes Modell: {mid!r}")
        with self.lock:
            if self.job["state"] in ("stopping", "starting"):
                raise ValueError("ein Modellwechsel laeuft bereits")
            self.job = {"state": "stopping", "target": mid, "message": "beende laufendes Modell ...",
                        "at": time.time()}
        threading.Thread(target=self._do, args=(mid,), daemon=True).start()
        return {"started": mid}

    def _do(self, mid):
        try:
            rc = self._run(["cmd", "/c", str(STOP_BAT), "quiet"], wait=True)
            if rc not in (0, None):
                raise RuntimeError(f"Stop-All.bat endete mit Code {rc}")
            if mid == "stop":
                self._save_active(None)
                self._set("idle", None, "gestoppt")
                return
            m = BY_ID[mid]
            self._set("starting", mid, f"starte {m['label']} (ca. 1-2 Min. bis zur Bereitschaft) ...")
            self._run(["cmd", "/c", str(m["bat"]), *m.get("bat_args", [])], wait=False)   # bat_args: Qwen4 1 = ohne Loop-Frage
            self._save_active(mid)
            self._set("starting", mid, f"{m['label']} wird geladen ...")
            deadline = time.time() + 600
            while time.time() < deadline and not _listening():
                time.sleep(3)
            ok = _listening()
            self._set("idle" if ok else "error", mid,
                      f"{m['label']} laeuft" if ok else f"{m['label']} ist nach 10 Min. nicht erreichbar")
        except Exception as e:                       # noqa: BLE001 - Fehler landen im Status, nicht im Log-Spam
            self._set("error", mid, str(e))

    def _set(self, state, target, message):
        with self.lock:
            self.job = {"state": state, "target": target, "message": message, "at": time.time()}

    @staticmethod
    def _real_run(cmd, wait):
        flags = CREATE_NEW_CONSOLE if not wait else 0
        if wait:
            return subprocess.run(cmd, cwd=str(ROOT), timeout=120, creationflags=0).returncode
        subprocess.Popen(cmd, cwd=str(ROOT), creationflags=flags)
        return None

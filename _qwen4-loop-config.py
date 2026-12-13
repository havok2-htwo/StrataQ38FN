r"""intern (Start-Qwen4-Q4_K_XL.bat): schreibt die Run-Config fuer Qwen4 Q4_K_XL mit Loop.

Aufruf: python _qwen4-loop-config.py PASSES
  PASSES 2 oder 3: Strata\strata-qwen4-ud-q4_k_xl-loop.json aus der normalen Config ableiten
  (qwen4_loop = Loop-Datei, --loop-passes N, parallel 1). Fehlt die Loop-Datei, wird sie geladen
  (oeffentliches HF-Repo strata-engine/Qwen4-35B-A3B-Strata, Groesse + SHA256 geprueft).

Der Server (serve/qwen4_kind.py) macht daraus --loop-adapter F --loop-passes N --loop-coda universal,
schaltet MTP ab und schickt Anfragen ohne Thinking mit loop_passes=1 (loop_direct_t1).
Loop laeuft nur mit EINEM Slot: mit "parallel" > 1 wuerde --batch gesetzt und die Engine bricht ab.
"""
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BASE = ROOT / "Strata" / "strata-qwen4-ud-q4_k_xl.json"
OUT = ROOT / "Strata" / "strata-qwen4-ud-q4_k_xl-loop.json"
LOOP = Path(r"C:\StrataQ38FN-models\strata-data\models\qwen4-35b-a3b\Qwen4-35B-A3B-Loop.safetensors")
URL = "https://huggingface.co/strata-engine/Qwen4-35B-A3B-Strata/resolve/main/Qwen4-35B-A3B-Loop.safetensors"
SIZE, SHA = 147_355_424, "072faae7c344eaa807fa19c0e6c2a1d87bec7503452f5403be75d05e2210b7f2"


def fetch():
    part = LOOP.with_suffix(".safetensors.part")
    LOOP.parent.mkdir(parents=True, exist_ok=True)
    print(f"Loop-Datei fehlt, lade {SIZE / 1e6:.0f} MB von Hugging Face ...", flush=True)
    h = hashlib.sha256()
    with urllib.request.urlopen(URL, timeout=60) as r, open(part, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
            h.update(chunk)
    if part.stat().st_size != SIZE or h.hexdigest() != SHA:
        part.unlink()
        sys.exit("Loop-Datei: Groesse/SHA256 stimmt nicht, verworfen.")
    part.replace(LOOP)


def main():
    passes = int(sys.argv[1])
    if passes not in (2, 3):
        sys.exit("PASSES muss 2 oder 3 sein (die Qwen4-Loop-Datei hat pass_1 und pass_2).")
    if not LOOP.is_file() or LOOP.stat().st_size != SIZE:
        fetch()
    cfg = json.loads(BASE.read_text(encoding="utf-8"))
    args = [a for a in cfg["args"]]
    for flag in ("--loop-adapter", "--loop-passes", "--loop-coda"):  # alte Werte raus, falls die Basis-Config welche hat
        while flag in args:
            i = args.index(flag)
            del args[i:i + 2]
    cfg["args"] = args + ["--loop-passes", str(passes)]  # Adapter + Coda setzt der Server aus qwen4_loop
    cfg["qwen4_loop"] = str(LOOP)
    cfg["parallel"] = 1
    OUT.write_text(json.dumps(cfg, indent=1), encoding="utf-8")
    print(f"Loop {passes} Durchlaeufe: {OUT.name}")


if __name__ == "__main__":
    main()

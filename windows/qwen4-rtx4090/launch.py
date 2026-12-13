"""Start the RTX 4090 Qwen4 API with the version-matched upstream Strata server."""

import argparse
import csv
import json
import os
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA = ROOT / "Strata-data/qwen4-rtx4090"
DEFAULT_SOURCE = ROOT / "Strata-Qwen4-230"
ENGINE_PATH = Path("components/shapes/q4_lite/engine/0.1.79-windows-x86_64-cuda-cuda13/strata-q4-lite.exe")


def gpu_index(requested):
    raw = subprocess.check_output([
        "nvidia-smi", "--query-gpu=index,name,compute_cap,memory.total", "--format=csv,noheader,nounits",
    ], text=True)
    indices = [int(gpu[0]) for gpu in csv.reader(raw.splitlines(), skipinitialspace=True)
               if gpu[1] == "NVIDIA GeForce RTX 4090" and gpu[2] == "8.9" and int(gpu[3]) >= 24000]
    if requested is None and len(indices) == 1:
        return indices[0]
    if requested in indices:
        return requested
    raise ValueError("Select one RTX 4090 with --gpu INDEX. Use nvidia-smi to list the GPU indices.")


def config(args):
    terminal = args.source.resolve() / "terminal"
    if not (terminal / "serve/server.py").is_file():
        raise ValueError(f"Run setup.py to install the Strata server at {terminal}.")
    data = args.data.resolve()
    sys.path.insert(0, str(terminal))
    from strata_control import drafting, qwen4_family as family

    models = data / "models"
    release = data / ENGINE_PATH
    model = models / family.MODEL_FILES[args.tier]
    ple = models / family.ple_file("Q8")
    mtp = models / family.MTP_FILE
    tokenizer = data / "tokenizer"
    has_dflash2 = drafting.qwen4_converted_ok(data) or drafting.qwen4_pack_ok(data)
    draft = args.draft
    if draft == "auto":
        eligible = args.tier == "Compact" and args.slots == 1 and args.context <= 65536
        draft = "dflash2" if eligible and has_dflash2 else "mtp"
    required = [release, model, ple, tokenizer / "vocab.json", tokenizer / "chat_template.jinja"]
    if draft == "mtp":
        required.append(mtp)
    elif draft == "dflash2" and not has_dflash2:
        raise ValueError("Run setup.py to prepare the Qwen4 DFlash2 drafter.")
    for path in required:
        if not path.is_file() or (path.name in family.FILES and path.stat().st_size != family.FILES[path.name][0]):
            raise ValueError(f"Missing or incomplete runtime file: {path}")
    flags = family.engine_args(model, ple=ple, ctx=args.context, device=args.gpu, kv=args.kv, backend="cuda")
    flags += ["--ram-reserve-mib", "12288", "--chunk", str(args.chunk)]
    runtime = data / "runs" / str(args.port)
    runtime.mkdir(parents=True, exist_ok=True)
    cfg = {"exe": str(release), "cwd": str(terminal), "backend": "cuda", "gpu": args.gpu,
           "arch": family.ARCH, "model_name": family.model_key(args.tier), "args": flags,
           "log": str(runtime / "engine.log"), "tokenizer": str(tokenizer), "host": "127.0.0.1",
           "port": args.port, "parallel": args.slots, "drafting": draft, "open_browser": False,
           **family.effort_keys(args.effort)}
    if draft == "mtp":
        cfg.update({family.MTP_CONFIG_KEY: str(mtp), family.MTP_MODE_KEY: "on"})
    out = runtime / "qwen4.json"
    out.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    return out, cfg


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--tier", choices=("Compact", "Balanced"), default="Compact")
    parser.add_argument("--context", type=int, default=65536)
    parser.add_argument("--kv", choices=("int8", "fp16", "fp8", "k8v4", "q4_0"), default="int8")
    parser.add_argument("--effort", choices=("off", "low", "high", "xhigh"), default="off")
    parser.add_argument("--draft", choices=("auto", "mtp", "off", "dflash2"), default="auto")
    parser.add_argument("--chunk", type=int, choices=(1024, 2048, 4096), default=1024)
    parser.add_argument("--slots", type=int, choices=(1, 2, 4, 8), default=1)
    parser.add_argument("--gpu", type=int)
    parser.add_argument("--port", type=int, default=8190)
    parser.add_argument("--config-only", action="store_true")
    args = parser.parse_args()
    if not 1024 <= args.context <= 1048576 or not 1 <= args.port <= 65535:
        parser.error("The context must be 1024–1048576 and the port must be 1–65535.")
    if args.draft == "dflash2" and args.slots > 1:
        parser.error("Use one slot with DFlash2, or select MTP for parallel requests.")
    try:
        args.gpu = gpu_index(args.gpu)
        path, cfg = config(args)
    except ValueError as exc:
        parser.error(str(exc))
    print(path, flush=True)
    if args.config_only:
        return 0
    data = args.data.resolve()
    python = data / ".venv/Scripts/python.exe"
    if not python.is_file():
        parser.error(f"Run setup.py to install the Python runtime at {python}.")
    env = {**os.environ, "STRATA_HOME": str(data / "home"), "STRATA_DATA_DIR": str(data),
           "STRATA_COMPONENTS_DIR": str(data / "components"), "STRATA_QWEN4_ON_MAIN": "0"}
    return subprocess.call([str(python), "-u", "-m", "serve.server", "--engine", "strata", "--config", str(path),
                            "--host", cfg["host"], "--port", str(cfg["port"]), "--no-api-key", "--offline"],
                           cwd=cfg["cwd"], env=env)


if __name__ == "__main__":
    raise SystemExit(main())

"""Serve Qwen4 Compact v3 with host KV streaming and NVMe conversation parking."""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from launch import DEFAULT_DATA, DEFAULT_SOURCE, ENGINE_PATH, gpu_index


def prepare(data, family, paths, ple, model, mtp):
    import setup as upstream

    tokenizer = {name: data / "tokenizer-hf" / name for name in family.TOKENIZER_FILES}
    result = upstream.qwen4_main_prepare(paths, model, ple, tokenizer, mtp, build="Compact",
                                         free_bytes=shutil.disk_usage(data).free)
    if not result["ok"] or not result["mtp_ok"]:
        raise ValueError(f"Qwen4 main engine preparation failed: {result}")


def config(args, data, terminal, family, paths, ple, gpu):
    engine = data / ENGINE_PATH.with_name("strata.exe")
    for path in (engine, paths["gguf"], paths["pack"] / "native_experts.txt", paths["mtp_rt"] / "dense.bin"):
        if not path.is_file():
            raise ValueError(f"Missing {path}. Run tiered.py --prepare-only first.")

    flags = family.main_engine_args(paths, ple, ctx=args.context, kv="int8", build="Compact", backend="cuda")
    flags.remove("--kv-grow")
    flags[flags.index("--ple-io") + 1] = "ram"
    flags += ["--kv-resident", "32768", "--no-prefill-borrow", "--ram-keep-gib", "16",
              "--vram-reserve-mib", "1536", "--conversation-cache-min-free-mib", "16384",
              "--conversation-cache-mib", str(args.park_ram_mib), "--conversation-cache-slots", "16",
              "--conversation-spill-mib", "32768",
              "--conversation-spill-dir", str(data / "conversation-spill" / "qwen4-compact-v3")]
    run = data / "runs" / str(args.port)
    run.mkdir(parents=True, exist_ok=True)
    cfg = {"exe": str(engine), "cwd": str(terminal), "backend": "cuda", "gpu": gpu, "gpus_asked": True,
           "arch": family.ARCH, "model_name": family.model_key("Compact"), "args": flags,
           "log": str(run / "engine-tiered.log"), "tokenizer": str(paths["pack"] / "tokenizer"),
           "host": "127.0.0.1", "port": args.port, "parallel": args.slots, "drafting": "mtp", "open_browser": False,
           family.MTP_CONFIG_KEY: str(paths["mtp_rt"]), family.MTP_MODE_KEY: "on", family.MTP_SPEC_CONFIG_KEY: 2,
           "env": dict(family.MAIN_ENV), **family.effort_keys(args.effort)}
    path = run / "qwen4-tiered.json"
    path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--port", type=int, default=8190)
    parser.add_argument("--slots", type=int, choices=(1, 2, 4, 8), default=2)
    parser.add_argument("--context", type=int, default=262144)
    parser.add_argument("--gpu", type=int)
    parser.add_argument("--effort", choices=("off", "low", "high", "xhigh"), default="off")
    parser.add_argument("--park-ram-mib", type=int, default=22528, help="RAM budget for idle conversation snapshots")
    parser.add_argument("--prepare-only", action="store_true")
    args = parser.parse_args()
    if not 32768 < args.context <= 1048576 or not 1 <= args.port <= 65535 or args.park_ram_mib < 1:
        parser.error("Set a context above 32768 and at most 1048576, a valid port and a positive RAM parking cache.")

    data = args.data.resolve()
    terminal = args.source.resolve() / "terminal"
    if not (terminal / "setup.py").is_file():
        parser.error(f"The Strata checkout is incomplete: {terminal}")
    sys.path.insert(0, str(terminal))
    from strata_control import qwen4_family as family

    models = data / "models"
    paths = family.main_paths(models, "Compact")
    ple = models / family.ple_file("Q8")
    model = models / family.MODEL_FILES["Compact"]
    mtp = models / family.MTP_FILE
    try:
        if args.prepare_only:
            prepare(data, family, paths, ple, model, mtp)
            print(paths["pack"], flush=True)
            return 0
        path = config(args, data, terminal, family, paths, ple, gpu_index(args.gpu))
    except ValueError as exc:
        parser.error(str(exc))

    env = {**os.environ, "STRATA_HOME": str(data / "home"), "STRATA_DATA_DIR": str(data),
           "STRATA_COMPONENTS_DIR": str(data / "components"), "STRATA_QWEN4_ON_MAIN": "1",
           "STRATA_SLOT_RAM_RESERVE_GIB": "16"}
    return subprocess.call([sys.executable, "-u", "-m", "serve.server", "--engine", "strata", "--config", str(path),
                            "--host", "127.0.0.1", "--port", str(args.port), "--no-api-key", "--offline"],
                           cwd=terminal, env=env)


if __name__ == "__main__":
    raise SystemExit(main())

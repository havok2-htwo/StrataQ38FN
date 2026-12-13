"""Install the verified native Windows Qwen4 v3 runtime into local data folders."""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from download import fetch, verify
from launch import DEFAULT_DATA, DEFAULT_SOURCE, ENGINE_PATH


VERSION = "v0.2.30"
COMMIT = "68d642db54d4e41054f74ff09d9d173dbcaa446d"
REVISION = "7075570aadec5c33168c9295521d032bc2b83c48"
UPSTREAM = "https://github.com/Niko1221/Strata.git"
MODEL_URL = f"https://huggingface.co/strata-engine/Qwen4-35B-A3B-Strata/resolve/{REVISION}/"
ENGINE = {"name": "strata-q4-lite-0.1.79-windows-x86_64-cuda-cuda13.tar.gz", "bytes": 756_392_366,
          "sha256": "b0c3e95ac45bc3dd25aa7139e426fb53cc9fbbe9b3ca7d05f73c95d927d90425"}
ENGINE["url"] = f"https://github.com/Niko1221/Strata/releases/download/{VERSION}/{ENGINE['name']}?download=1"


def source_terminal(source):
    if not source.exists():
        subprocess.run(["git", "clone", "--depth", "1", "--branch", VERSION, "--config", "core.autocrlf=false",
                        UPSTREAM, str(source)], check=True)
    head = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    if head != COMMIT:
        raise ValueError(f"Expected Strata {VERSION} ({COMMIT}) in {source}")
    return source / "terminal"


def runtime(data, terminal):
    python = data / ".venv/Scripts/python.exe"
    if not python.is_file():
        subprocess.run([sys.executable, "-m", "venv", str(python.parents[1])], check=True)
    subprocess.run([str(python), "-m", "pip", "--isolated", "--disable-pip-version-check", "install",
                    "--index-url", "https://pypi.org/simple", "-r", str(terminal / "requirements.txt")], check=True)
    return python


def install_engine(data, terminal, python, archive, workers, env):
    exe = data / ENGINE_PATH
    if archive:
        verify(archive.resolve(), ENGINE)
    if not exe.is_file():
        archive = archive.resolve() if archive else fetch(ENGINE, data / "engine/downloads", workers)
        subprocess.run([str(python), str(terminal / "strata.py"), "components", "install-file", str(archive)],
                       env=env, check=True)
    subprocess.run([str(exe), "--version"], check=True)


def install_model(data, terminal, python, balanced, workers):
    sys.path.insert(0, str(terminal))
    from strata_control import qwen4_family as family

    models = data / "models"
    models.mkdir(parents=True, exist_ok=True)
    names = [family.MODEL_FILES["Compact"], family.ple_file("Q8"), family.MTP_FILE]
    if balanced:
        names.append(family.MODEL_FILES["Balanced"])
    missing_bytes = 0
    for name in names:
        if (models / name).is_file():
            continue
        part = models / (name + ".part")
        size = family.FILES[name][0]
        if not (part.is_file() and part.with_suffix(".part.json").is_file() and part.stat().st_size == size):
            missing_bytes += size
    if shutil.disk_usage(models).free < missing_bytes + 2 * 1024**3:
        raise ValueError(f"Insufficient free space on the volume for {models}")
    for name in names:
        size, digest = family.FILES[name]
        remote = family.REMOTE_NAMES.get(name, name)
        fetch({"name": name, "url": MODEL_URL + remote + "?download=true", "bytes": size, "sha256": digest}, models, workers)
    tokenizer = data / "tokenizer-hf"
    for name, (size, digest) in family.TOKENIZER_FILES.items():
        fetch({"name": name, "url": MODEL_URL + "tokenizer/" + name + "?download=true", "bytes": size, "sha256": digest}, tokenizer)
    tools_path = terminal / "tools"
    subprocess.run([str(python), "-c", "import sys; sys.path.insert(0,sys.argv[1]); "
                    "from strata_tokenizer import extract_hf; extract_hf(sys.argv[2], sys.argv[3], pre=sys.argv[4])",
                    str(tools_path), str(tokenizer), str(data), family.TOKENIZER_PRE], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--engine-archive", type=Path)
    parser.add_argument("--balanced", action="store_true", help="also fetch Balanced v3 for comparison")
    parser.add_argument("--skip-dflash2", action="store_true", help="install the MTP drafter alone")
    parser.add_argument("--workers", type=int, default=16)
    args = parser.parse_args()
    if not 1 <= args.workers <= 32:
        parser.error("Use between 1 and 32 HTTP range workers.")
    data = args.data.resolve()
    terminal = source_terminal(args.source.resolve())
    python = runtime(data, terminal)
    env = {**os.environ, "STRATA_HOME": str(data / "home"), "STRATA_COMPONENTS_DIR": str(data / "components")}
    install_engine(data, terminal, python, args.engine_archive, args.workers, env)
    install_model(data, terminal, python, args.balanced, args.workers)
    if not args.skip_dflash2:
        subprocess.run([str(python), str(terminal / "strata.py"), "drafting", "fetch", "--data-dir", str(data),
                        "--family", "qwen4-35b-a3b", "--model", "Compact", "--mode", "dflash2", "--if-needed"],
                       env=env, check=True)


if __name__ == "__main__":
    main()

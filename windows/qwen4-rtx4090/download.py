"""Fetch pinned artifacts with size and SHA-256 verification. Requires curl.exe."""

import hashlib
import json
import shutil
import subprocess
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path


CHUNK = 128 * 1024**2


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(8 * 1024**2), b""):
            digest.update(block)
    return digest.hexdigest()


def verify(path, artifact):
    if path.stat().st_size != artifact["bytes"] or sha256(path) != artifact["sha256"]:
        raise ValueError(f"Size or SHA-256 mismatch: {path}")


def curl(url, dest, *options):
    return subprocess.check_output([
        "curl.exe", "--fail", "--location", "--silent", "--show-error", "--retry", "4",
        "--retry-all-errors", "--connect-timeout", "30", "--speed-limit", "16384",
        "--speed-time", "60", "--output", str(dest), *options, url,
    ], text=True).strip()


def fetch_range(url, part, index, size):
    start = index * CHUNK
    stop = min(start + CHUNK, size)
    temporary = part.with_name(f"{part.name}.{index}.chunk")
    try:
        status = curl(url, temporary, "--range", f"{start}-{stop - 1}", "--max-filesize",
                      str(stop - start), "--write-out", "%{http_code} %header{content-range}")
        if status != f"206 bytes {start}-{stop - 1}/{size}" or temporary.stat().st_size != stop - start:
            raise ValueError(f"Incomplete HTTP range {start}-{stop - 1} for {part.name}")
        with temporary.open("rb") as source, part.open("r+b", buffering=0) as target:
            target.seek(start)
            shutil.copyfileobj(source, target, 8 * 1024**2)
    finally:
        temporary.unlink(missing_ok=True)
    return index


def fetch_ranges(artifact, part, workers):
    size = artifact["bytes"]
    count = (size + CHUNK - 1) // CHUNK
    progress = part.with_suffix(".part.json")
    expected = {"sha256": artifact["sha256"], "bytes": size, "chunk": CHUNK}
    if progress.exists():
        state = json.loads(progress.read_text(encoding="utf-8"))
        if state["artifact"] != expected or part.stat().st_size != size:
            raise ValueError(f"Resume metadata does not match {part}")
        done = set(state["complete"])
        if not done <= set(range(count)):
            raise ValueError(f"Invalid resume ranges in {progress}")
    else:
        with part.open("wb") as target:
            target.truncate(size)
        done = set()

    def save():
        staged = progress.with_suffix(".tmp")
        staged.write_text(json.dumps({"artifact": expected, "complete": sorted(done)}), encoding="utf-8")
        staged.replace(progress)

    save()
    remaining = iter(sorted(set(range(count)) - done))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        def submit():
            index = next(remaining, None)
            if index is not None:
                return pool.submit(fetch_range, artifact["url"], part, index, size)
            return None

        pending = {future for _ in range(workers) if (future := submit()) is not None}
        while pending:
            finished, pending = wait(pending, return_when=FIRST_COMPLETED)
            for future in finished:
                done.add(future.result())
            save()
            if len(done) % 8 < len(finished) or len(done) == count:
                print(f"{part.stem}: {len(done)}/{count} ranges", flush=True)
            for _ in finished:
                if (future := submit()) is not None:
                    pending.add(future)
    return progress


def fetch(artifact, folder: Path, workers=8):
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / artifact["name"]
    if dest.exists():
        verify(dest, artifact)
        print(f"Verified {dest.name}", flush=True)
        return dest
    part = dest.with_suffix(dest.suffix + ".part")
    print(f"Fetching {dest.name} ({artifact['bytes']:,} bytes)", flush=True)
    progress = None
    if artifact["bytes"] > CHUNK * 4:
        progress = fetch_ranges(artifact, part, workers)
    elif not part.exists() or part.stat().st_size != artifact["bytes"]:
        curl(artifact["url"], part, "--continue-at", "-")
    verify(part, artifact)
    part.replace(dest)
    if progress is not None:
        progress.unlink(missing_ok=True)
    print(f"Verified {dest.name}", flush=True)
    return dest

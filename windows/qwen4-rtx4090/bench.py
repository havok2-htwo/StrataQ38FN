"""Measure fresh, reused and concurrent prompts on the local Qwen4 API."""

import argparse
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
import statistics
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psutil

from launch import DEFAULT_DATA, DEFAULT_SOURCE


CONTEXTS = (4096, 8192, 16384, 32768, 65536, 131072, 262144)
MAX_NEW = 96


class PerformanceInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD)] + [(name, ctypes.c_size_t) for name in (
        "commit_total", "commit_limit", "commit_peak", "physical_total", "physical_available", "system_cache",
        "kernel_total", "kernel_paged", "kernel_nonpaged", "page_size",
    )] + [("handles", wintypes.DWORD), ("processes", wintypes.DWORD), ("threads", wintypes.DWORD)]


def windows_memory():
    info = PerformanceInfo()
    info.size = ctypes.sizeof(info)
    if not ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(info), info.size):
        raise ctypes.WinError()
    return {"commit_bytes": info.commit_total * info.page_size, "commit_limit_bytes": info.commit_limit * info.page_size,
            "system_cache_bytes": info.system_cache * info.page_size}


def pagefile_usage():
    output = subprocess.check_output([
        "powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
        "Get-CimInstance Win32_PageFileUsage -ErrorAction Stop | "
        "Select-Object AllocatedBaseSize,CurrentUsage,PeakUsage | ConvertTo-Json -Compress",
    ], text=True, timeout=20).strip()
    return json.loads(output) if output else None


class Sampler:
    def __init__(self, path, gpu, server, interval):
        self.path, self.gpu, self.server, self.interval = path, gpu, server, interval
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.sample, daemon=True)
        self.failure = None

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.stop.set()
        self.thread.join()
        if self.failure:
            raise RuntimeError("Hardware sampling failed") from self.failure

    def sample(self):
        try:
            with self.path.open("w", encoding="utf-8") as file:
                while True:
                    gpu = self.gpu.read() if self.gpu is not None else {}
                    memory = psutil.virtual_memory()
                    counters = psutil.disk_io_counters(perdisk=True) or {}
                    engine = next((p for p in self.server.children(recursive=True)
                                   if p.name() in ("strata.exe", "strata-q4-lite.exe")), None)
                    proc = engine.memory_info() if engine is not None else None
                    row = {"monotonic_s": time.monotonic(), "physical_used_bytes": memory.total - memory.available,
                           "physical_available_bytes": memory.available, "cpu_pct": psutil.cpu_percent(),
                           "gpu": gpu, "engine_working_set_bytes": proc.rss if proc else None,
                           "engine_private_bytes": proc.private if proc else None, **windows_memory(),
                           "engine_page_faults": proc.num_page_faults if proc else None,
                           "disk_read_bytes": {k: v.read_bytes for k, v in counters.items()},
                           "disk_write_bytes": {k: v.write_bytes for k, v in counters.items()}}
                    file.write(json.dumps(row) + "\n")
                    file.flush()
                    if self.stop.wait(self.interval):
                        break
        except (OSError, psutil.Error) as exc:
            self.failure = exc


def long_code(tokenizer, long_prompt, context, nonce):
    # Reserve room for Qwen4's rendered chat template and the server's control tokens.
    budget = context - MAX_NEW - 192
    marker = f"K{context}-{nonce}"
    begin = f"Archive {nonce}. Inspect this generated Python service registry.\narchive_key = '{marker}'\n\n"
    rows = "\n".join(f"services['svc_{j:06d}'] = {{'retries': {j % 7}, 'port': {10000 + j % 5000}}}"
                     for j in range((budget // 12) + 32))
    end = "\n\nState the archive_key from the beginning, then explain how you would validate this registry."
    ids = tokenizer.encode(rows if context >= 8192 else long_prompt(context + 64))
    return begin + tokenizer.decode(ids[:budget]) + end, marker


def run_suite(args, helper, tokenizer, endpoint, key, ready_context, output):
    failed = False
    def run(case, messages, *, tokens=MAX_NEW, expected=None, think=False, metrics=True):
        started = time.monotonic()
        response = helper.chat(endpoint, key, messages, tokens, think=think, timeout=args.timeout)
        completed = time.monotonic()
        stats = helper.digest(response)
        if not (response.get("usage") or {}).get("completion_tokens"):
            stats["generated_tokens"] = None  # upstream digest falls back to stream chunks
        if stats["decode_tps_source"] == "client" and stats["generated_tokens"] is None:
            stats.update(decode_tps=None, decode_tps_source=None)
        if metrics:
            recent = helper.http_json(endpoint, "/metrics", key).get("requests", [])
            last = recent[0] if stats["ok"] and recent else {}
            stats.update({name: last.get(name) for name in ("hit_rate", "pcie_share", "file_mb", "ram_blobs", "file_blobs")})
            for name in ("drafts_offered", "drafts_accepted"):
                if stats[name] is None:
                    stats[name] = last.get(name)
        offered = stats.get("drafts_offered")
        accepted = stats.get("drafts_accepted")
        stats["acceptance"] = accepted / offered if offered and accepted is not None else None
        answer = response["text"].strip()
        result = {"case": case, "request_start_s": started, "request_end_s": completed, **stats,
                  "answer_sha256": hashlib.sha256(answer.encode()).hexdigest(),
                  "expected_pass": (expected in answer) if expected is not None and stats["ok"] else None}
        return result, answer

    def record(row):
        nonlocal failed
        print(json.dumps(row, ensure_ascii=False), file=output, flush=True)
        print(f"{row['case']}: {row['prompt_tokens']} in / {row['generated_tokens']} out, "
              f"TTFT {row['ttft_s']} s, prefill {row['prompt_tps']}, decode {row['decode_tps']}", flush=True)
        if not row["ok"]:
            print(row["err"], file=sys.stderr, flush=True)
            failed = True

    def user(prompt):
        return [{"role": "user", "content": prompt}]

    first, _ = run(args.first_label, user(helper.PROMPTS[1]))
    record(first)
    if not first["ok"]:
        return 1
    for iteration in range(args.runs):
        nonce = f"{args.prompt_seed}-{iteration}"
        row, _ = run("warm-chat", user(nonce + "\n" + helper.PROMPTS[1]))
        record(row)
        if args.quality:
            for case, message, expected in (
                ("reasoning", "13 trays hold 17 tickets each. Remove 29 tickets, then give half the remainder. "
                 "How many tickets are left? State the integer.", "96"),
                ("coding", "State the exact Python output of sorted({-2, 1, -3}, key=abs).", "[1, -2, -3]"),
            ):
                row, _ = run(case, user(nonce + "\n" + message), expected=expected, think=(case == "reasoning"), tokens=256)
                record(row)
        for context in args.contexts:
            if context > ready_context:
                print(f"Skipping {context} because the API reports context {ready_context}", flush=True)
                failed = True
                continue
            prompt, expected = long_code(tokenizer, helper.long_prompt, context, nonce)
            row, _ = run(f"fresh-{context}", user(prompt), expected=expected)
            record(row)
            if args.prefix_hits and row["ok"]:
                row, _ = run(f"repeat-{context}", user(prompt), expected=expected)
                record(row)
        if args.turns:
            messages = user(f"Archive {nonce}. Its reference code is BLUELAMP-754.\n"
                            f"{helper.long_prompt(args.turn_words * 2)}\n"
                            "We will use this archive in a later turn. Reply only OK for now.")
            for turn in range(args.turns):
                if turn:
                    messages.append({"role": "user", "content": f"{helper.long_prompt(args.turn_words)}\n"
                                     "Give the exact archive reference code from my first message. Output only the code."})
                row, answer = run(f"turn-{turn + 1}", messages, tokens=32, expected="BLUELAMP-754" if turn else None)
                record(row)
                if not row["ok"]:
                    break
                messages.append({"role": "assistant", "content": answer})
        if args.sustained:
            row, _ = run("sustained", user(nonce + "\nWrite 20 detailed paragraphs about coral reef ecology."), tokens=1024)
            record(row)
        for clients in args.clients:
            with ThreadPoolExecutor(max_workers=clients) as workers:
                results = list(workers.map(lambda i: run(f"{clients}-clients-{i + 1}",
                    user(f"{nonce} client {i + 1}\n{helper.PROMPTS[i % len(helper.PROMPTS)]}"), metrics=False)[0], range(clients)))
            for row in results:
                record(row)
            seconds = max(r["request_end_s"] for r in results) - min(r["request_start_s"] for r in results)
            if all(row["ok"] and row["generated_tokens"] is not None for row in results):
                total = sum(row["generated_tokens"] for row in results)
                print(f"{clients} clients: {total / seconds:.2f} aggregate output tokens/s, "
                      f"median TTFT {statistics.median(r['ttft_s'] for r in results):.3f} s", flush=True)
    return int(failed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("label")
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--port", type=int, default=8190)
    parser.add_argument("--gpu", type=int, default=0)
    parser.add_argument("--server-pid", type=int, required=True)
    parser.add_argument("--prompt-seed", default="rtx4090-qwen4-1", help="keep this fixed across comparison arms")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--contexts", type=int, nargs="*", choices=CONTEXTS)
    parser.add_argument("--clients", type=int, nargs="*", choices=(2, 4, 8), default=[])
    parser.add_argument("--first-label", choices=("cold-process", "warm-process"), default="warm-process")
    parser.add_argument("--prefix-hits", action="store_true")
    parser.add_argument("--quality", action="store_true")
    parser.add_argument("--turns", type=int, default=0)
    parser.add_argument("--turn-words", type=int, default=1024)
    parser.add_argument("--sustained", action="store_true")
    parser.add_argument("--timeout", type=float, default=3600)
    args = parser.parse_args()
    if Path(args.label).name != args.label or args.label in (".", "..") or args.runs < 1 or args.turns < 0 or args.turn_words < 1:
        parser.error("Provide a file-safe label and positive run and turn sizes.")
    terminal = args.source.resolve() / "terminal"
    sys.path[:0] = [str(terminal / "tools"), str(terminal)]
    import strata_bench as helper
    from serve.telemetry import gpu_reader
    from strata_control import qwen4_family as family
    from strata_tokenizer import Tokenizer

    endpoint = f"http://127.0.0.1:{args.port}"
    key = os.environ.get("STRATA_KEY", "")
    health = helper.http_json(endpoint, "/health", key)
    models = helper.http_json(endpoint, "/v1/models", key)["data"]
    if not any(model["id"] in {family.model_key("Compact"), family.model_key("Balanced")} for model in models):
        parser.error("The endpoint is not serving a Qwen4 profile model ID.")
    context = health.get("context_size") or health.get("context") or health.get("max_context")
    if not context:
        cfg = json.loads((args.data / "runs" / str(args.port) / "qwen4.json").read_text(encoding="utf-8"))
        context = cfg["args"][cfg["args"].index("--max-ctx") + 1]
    context = int(context)
    if args.contexts is None:
        args.contexts = [length for length in CONTEXTS if length <= context]
    tokenizer = Tokenizer.from_hf(args.data / "tokenizer-hf/tokenizer.json", pre=family.TOKENIZER_PRE)
    out = args.data / "benchmarks" / args.label
    out.mkdir(parents=True, exist_ok=False)
    paging = {"before": pagefile_usage()}
    try:
        with (out / "requests.jsonl").open("w", encoding="utf-8") as file, Sampler(
            out / "hardware.jsonl", gpu_reader(args.gpu), psutil.Process(args.server_pid), 0.5,
        ):
            return run_suite(args, helper, tokenizer, endpoint, key, context, file)
    finally:
        paging["after"] = pagefile_usage()
        (out / "pagefile.json").write_text(json.dumps(paging, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())

"""NemoChonk (ncx) conversation-cache live test against a running Strata-236 server.

usage: python nemochonk_conv_test.py SCENARIO [--config CFG.json] [--label L] [options]

Scenarios (each request records cached_tokens = usage.prompt_tokens_details.cached_tokens, prompt tokens, TTFT, decode tok/s,
the engine log's conversation-cache lines of that request (parked/restored N tokens in X ms, skips), MTP_STATS and the free RAM):
  alternate   conversations A and B (--sizes 6000,32000 tokens) take turns, --turns turns each: A1 B1 A2 B2 ...
              (step 2: every switch parks the outgoing chat and restores the incoming one)
  siblings    chats with the same system prompt (--sizes first value = its size) + tools JSON, different user messages:
              A1, B1 (sibling: reuses the shared header), A2 (back to A), C1 (sibling with another reasoning_effort:
              --sibling-effort, its [MODEL_SETTINGS] block differs) (step 4: boundary checkpoints)
  regenerate  a 2-turn chat, then the identical last request again (a regenerate), then a sibling of turn 2 (the last
              user message edited)
  image       turn 1 with a generated PNG picture (--image-size, default 512x384), turn 2 text only, turn 3 text only
              (MTP after a picture turn, step 6a; with --sizes 200 the first turn's TTFT is mostly the picture encoder)
  delta       STRATA_DELTA=1 in the server: an image chat (as in image) whose turns 2.. are sent as {"strata_delta": {"base":
              <last strata_snapshot id>, "keep": k}} with only the new messages; then the last turn again in full (same
              prompt_tokens and, greedy, the same answer as the delta turn: the server joined the same history), then one
              delta on an unknown base (must answer 409 strata_delta_base_unknown)
  restart     a chat of --turns turns, the server restarted with --config (Stop-All + _run-strata-236.cmd), then one more turn
              (step 3: the SSD tier / warm start must give the prefix back)
  tier        step 3, the SSD tier (run with a 1-slot RAM cache and engine env NCX_PARK_SUPERSEDE_TAIL=0, see strata-nemochonk-tier.json):
              A1, B1, X = A's second turn (A restored from RAM), C1 (X's state parks and pushes A out to the tier: written),
              D1 (C parks and pushes X's state out: the file of A holds it, nothing written), X again (A read back from the
              disk: the same checkpoint as from RAM, so the greedy answer must be identical), then with --restart the server
              restarted (NCX_CONV_TIER_WARM=1) and X a third time (A from the disk after a warm start).  --sizes first value =
              the size of every chat.  --purge: before each disk read the tier files' cached pages are dropped (one
              unbuffered read), so the load is timed from the SSD and not from the file cache.

Results are printed and appended to windows/results/nemochonk_conv.jsonl.  The engine log path comes from the run config's "log".
The API key is X:/dev/StrataQ38FN/api_key.txt.
"""
import argparse
import base64
import ctypes
import json
import os
import re
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # X:/dev/StrataQ38FN
RESULTS = Path(__file__).resolve().parent / "results" / "nemochonk_conv.jsonl"
DEFAULT_CONFIG = ROOT / "Strata" / "strata-nemochonk-ultra.json"

CACHE_RE = re.compile(r"conversation cache: (parked|restored) (\d+) tokens \(([^)]*)\) in ([\d.]+) ms")
SKIP_RE = re.compile(r"conversation cache: (skip parking \(.*\)|allocation failed.*|evicted \d+ parked.*)")
MTP_RE = re.compile(r"MTP_STATS used=(\d+) accepted=(\d+) drafted=(\d+)")
BOUND_RE = re.compile(r"boundary checkpoints: (.*) \(resume")
PREFIX_RE = re.compile(r"\[ncx\] prefix: (.*)")
TIER_RE = re.compile(r"conversation tier: (.*)")
TIER_LOAD_RE = re.compile(r"conversation tier: loaded (\d+) tokens \((\d+) ckpts, ([\d.]+) MiB[^)]*\) from disk in ([\d.]+) ms")
TIER_WRITE_RE = re.compile(r"conversation tier: wrote (\d+) tokens \(\d+ checkpoints, ([\d.]+) MiB\) to \S+ in ([\d.]+) ms")


# ---------------------------------------------------------------- helpers

def free_ram_mib():
    """(available physical MiB, available commit MiB) via GlobalMemoryStatusEx."""
    class MS(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong), ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
    ms = MS()
    ms.dwLength = ctypes.sizeof(MS)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
        return None, None
    return ms.ullAvailPhys // 1048576, ms.ullAvailPageFile // 1048576


def filler(tag, n_tokens):
    """About n_tokens of text that shares nothing with another tag's text (~40 tokens per line, measured on the bench prompts)."""
    lines = [f"[{tag}] Record {i}: node {tag}{i % 31} moved shard s{(i * 7) % 113} to rack r{(i * 3) % 17}; queue depth "
             f"{(i * 37) % 900}, {(i * 11) % 60} retries, owner {tag.lower()}-team-{i % 13}, change {tag}-{2000 + i}."
             for i in range(max(1, n_tokens // 40))]
    return "\n".join(lines)


def png_rgb(w, h, seed):
    """A small deterministic RGB PNG (no Pillow needed)."""
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            raw += bytes(((x * 3 + seed) % 256, (y * 5 + seed * 7) % 256, ((x ^ y) + seed * 13) % 256))
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b""))


class LogTail:
    """New lines of the engine log since the last call."""
    def __init__(self, path):
        self.path = Path(path) if path else None
        self.pos = self.path.stat().st_size if self.path and self.path.exists() else 0

    def new(self):
        if not self.path or not self.path.exists():
            return []
        size = self.path.stat().st_size
        if size < self.pos:
            self.pos = 0
        with open(self.path, "rb") as f:
            f.seek(self.pos)
            data = f.read(size - self.pos)
        end = data.rfind(b"\n") + 1
        self.pos += end
        return data[:end].decode("utf-8", "replace").splitlines()


class Client:
    def __init__(self, url, key, log, max_tokens, temperature, effort):
        self.url, self.key, self.log = url, key, log
        self.max_tokens, self.temperature, self.effort = max_tokens, temperature, effort

    def chat(self, messages, tools=None, effort=None, extra=None):
        body = {"model": "strata", "messages": messages, "max_tokens": self.max_tokens, "stream": True,
                "stream_options": {"include_usage": True}, "temperature": self.temperature}
        body.update(extra or {})                        # e.g. strata_delta
        effort = self.effort if effort is None else effort
        if effort:
            body["reasoning_effort"] = effort
        if tools:
            body["tools"] = tools
        req = urllib.request.Request(self.url + "/v1/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"})
        self.log.new()                                  # skip what came before this request
        t0 = time.perf_counter()
        first = last = None
        n_chunks, text, usage, snapshot = 0, [], None, None
        with urllib.request.urlopen(req, timeout=1800) as r:
            for raw in r:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                obj = json.loads(data)
                if obj.get("usage"):
                    usage = obj["usage"]
                if obj.get("strata_snapshot"):           # STRATA_DELTA=1: the id a later delta request may name as its base
                    snapshot = obj["strata_snapshot"]
                for ch in obj.get("choices") or []:
                    piece = (ch.get("delta") or {}).get("content") or ""
                    if piece or (ch.get("delta") or {}).get("reasoning_content"):
                        now = time.perf_counter()
                        first = first or now
                        last = now
                        n_chunks += 1
                    text.append(piece)
        t_end = time.perf_counter()
        time.sleep(0.3)                                 # the engine's stderr lines of this request reach the log
        lines = self.log.new()
        out_tokens = (usage or {}).get("completion_tokens") or n_chunks
        rec = {"prompt_tokens": (usage or {}).get("prompt_tokens"),
               "cached_tokens": ((usage or {}).get("prompt_tokens_details") or {}).get("cached_tokens"),
               "out_tokens": out_tokens, "ttft_s": round((first or t_end) - t0, 3),
               "decode_tps": round((out_tokens - 1) / (last - first), 1) if first and last and last > first and out_tokens > 1 else None,
               "e2e_s": round(t_end - t0, 3)}
        cache = []
        for ln in lines:
            m = CACHE_RE.search(ln)
            if m:
                cache.append({"event": m.group(1), "tokens": int(m.group(2)), "what": m.group(3), "ms": float(m.group(4))})
                continue
            m = SKIP_RE.search(ln)
            if m:
                cache.append({"event": "note", "text": m.group(1)[:200]})
            m = MTP_RE.search(ln)
            if m:
                rec["mtp_accepted"], rec["mtp_drafted"] = int(m.group(2)), int(m.group(3))
            m = BOUND_RE.search(ln)                     # NCX_PREFIX_DEBUG=1 in the engine env
            if m:
                rec["bounds"] = m.group(1).strip()
            m = PREFIX_RE.search(ln)
            if m:
                rec["prefix"] = m.group(1)[:300]
            m = TIER_LOAD_RE.search(ln)
            if m:
                cache.append({"event": "tier-load", "tokens": int(m.group(1)), "what": m.group(3) + " MiB", "ms": float(m.group(4))})
            m = TIER_WRITE_RE.search(ln)
            if m:
                cache.append({"event": "tier-write", "tokens": int(m.group(1)), "what": m.group(2) + " MiB", "ms": float(m.group(3))})
            m = TIER_RE.search(ln)
            if m:
                rec.setdefault("tier", []).append(m.group(1)[:200])
        rec["cache"] = cache
        if snapshot:
            rec["snapshot"] = snapshot
        rec["free_ram_mib"], rec["free_commit_mib"] = free_ram_mib()
        rec["text"] = "".join(text)
        return "".join(text), rec


# ---------------------------------------------------------------- scenarios

QUESTIONS = ["Which three nodes appear most often? Answer in two sentences.",
             "Now list two owners with the highest retries, briefly.",
             "Summarize the racks used, one sentence.",
             "Name one change id and its shard, briefly.",
             "Which queue depth is the largest you saw? One line.",
             "Give a one-line overall summary.",
             "Name any record with zero retries, briefly.",
             "What is the most common rack? One line."]


TOOLS = [{"type": "function", "function": {"name": n, "description": d, "parameters": {"type": "object", "properties": p, "required": list(p)[:1]}}}
         for n, d, p in [
             ("lookup_node", "Look up one node of the cluster by its id and return its rack, shard list, owner team and the last ten changes.",
              {"node": {"type": "string", "description": "node id, e.g. S12"}, "fields": {"type": "array", "items": {"type": "string"}}}),
             ("move_shard", "Move a shard to another rack. Refuses when the target rack is over 80% full or the shard is locked by a change.",
              {"shard": {"type": "string"}, "rack": {"type": "string"}, "dry_run": {"type": "boolean"}}),
             ("open_change", "Open a change request for the owner team with a title, a risk level and the affected nodes.",
              {"title": {"type": "string"}, "risk": {"type": "string", "enum": ["low", "medium", "high"]},
               "nodes": {"type": "array", "items": {"type": "string"}}}),
             ("queue_stats", "Return queue depth percentiles and retry counts over a time window for a set of nodes.",
              {"nodes": {"type": "array", "items": {"type": "string"}}, "window_min": {"type": "integer"}}),
             ("page_owner", "Page the on-call engineer of an owner team with a short message.",
              {"team": {"type": "string"}, "message": {"type": "string"}, "urgent": {"type": "boolean"}})]]


class Conv:
    def __init__(self, name, size, system=None, image=None, tools=None, effort=None):
        self.name, self.system, self.tools, self.effort = name, system, tools, effort
        self.first = filler(name, size) + "\n\n" + QUESTIONS[0]
        self.image = image
        self.history = []                               # (next user message, previous assistant answer) pairs
        self.turn = 0
        self.last_msgs, self.last_snapshot = None, None

    def messages(self):
        user0 = self.first
        if self.image is not None:
            user0 = [{"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(self.image).decode()}},
                     {"type": "text", "text": self.first}]
        msgs = ([{"role": "system", "content": self.system}] if self.system else []) + [{"role": "user", "content": user0}]
        for q, a in self.history:
            msgs += [{"role": "assistant", "content": a}, {"role": "user", "content": q}]
        return msgs

    def step(self, cl, results, label, scenario, delta=None):
        msgs = self.messages()
        if delta:                                       # (snapshot id, k): send only messages[k:], the server joins the rest
            text, rec = cl.chat(msgs[delta[1]:], tools=self.tools, effort=self.effort,
                                extra={"strata_delta": {"base": delta[0], "keep": delta[1]}})
            rec["delta_sent"] = len(msgs) - delta[1]
        else:
            text, rec = cl.chat(msgs, tools=self.tools, effort=self.effort)
        self.last_msgs, self.last_snapshot = msgs, rec.get("snapshot")
        self.turn += 1
        rec.update({"label": label, "scenario": scenario, "conv": self.name, "turn": self.turn, "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "head": text[:80]})
        results.append(rec)
        show(rec)
        self.history.append((QUESTIONS[self.turn % len(QUESTIONS)], text))
        return msgs, text


def show(rec):
    ev = "; ".join(f"{c['event']} {c.get('tokens', '')} {c.get('ms', '')}ms" if c["event"] != "note" else c["text"][:90] for c in rec["cache"])
    print(f"{rec['conv']:>3} t{rec['turn']}  prompt {rec['prompt_tokens']!s:>6}  cached {rec['cached_tokens']!s:>6}  ttft {rec['ttft_s']:6.2f}s  "
          f"tg {rec['decode_tps']!s:>6} tok/s  mtp {rec.get('mtp_accepted', '-')}/{rec.get('mtp_drafted', '-')}  "
          f"free {rec['free_ram_mib']} MiB (commit {rec['free_commit_mib']})  [{ev}]"
          + (f"  bounds [{rec['bounds']}]" if rec.get("bounds") else ""), flush=True)


def purge_file_cache(folder):
    """One unbuffered read of every tier file: NTFS drops the file's cached pages, so the engine's next read comes from the SSD
    (measured on a 1 GB file: 5.0 GB/s from the cache, 2.7 GB/s after this)."""
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k32.VirtualAlloc.restype = ctypes.c_void_p
    k32.VirtualAlloc.argtypes = [ctypes.c_void_p, ctypes.c_size_t, wintypes.DWORD, wintypes.DWORD]
    k32.VirtualFree.argtypes = [ctypes.c_void_p, ctypes.c_size_t, wintypes.DWORD]
    k32.ReadFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    buf = k32.VirtualAlloc(None, 1 << 20, 0x3000, 4)
    n = 0
    for p in Path(folder).glob("*.ncxconv"):
        h = k32.CreateFileW(str(p), 0x80000000, 7, None, 3, 0x20000000, None)   # GENERIC_READ, share all, OPEN_EXISTING, NO_BUFFERING
        if h is None or h == wintypes.HANDLE(-1).value:
            continue
        got = wintypes.DWORD(0)
        k32.ReadFile(h, buf, 1 << 20, ctypes.byref(got), None)
        k32.CloseHandle(h)
        n += 1
    k32.VirtualFree(buf, 0, 0x8000)
    return n


def restart_server(config):
    """Stop-All, kill leftovers, start the runner with `config` in the background and wait for 'ready:'."""
    config = Path(config).resolve()                     # the runner cds into Strata-236\terminal: a relative path is lost there
    subprocess.run(["cmd", "/c", str(ROOT / "Stop-All.bat"), "quiet"], check=False)
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "Get-Process strata-nemochonk* -ErrorAction SilentlyContinue | Stop-Process -Force"], check=False)
    out = Path(config).with_suffix(".server.out")
    f = open(out, "w", encoding="utf-8", errors="replace")
    subprocess.Popen(["cmd", "/c", str(ROOT / "_run-strata-236.cmd"), str(config)], stdout=f, stderr=subprocess.STDOUT,
                     creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    t0 = time.time()
    while time.time() - t0 < 600:
        time.sleep(3)
        txt = out.read_text(encoding="utf-8", errors="replace")
        if any(ln.startswith("ready:") for ln in txt.splitlines()):
            print(f"server ready after {time.time() - t0:.0f} s", flush=True)
            return
    raise SystemExit("server did not become ready in 600 s (see " + str(out) + ")")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scenario", choices=["alternate", "siblings", "regenerate", "image", "delta", "restart", "tier"])
    ap.add_argument("--config", default=str(DEFAULT_CONFIG), help="run config (its 'log' is the engine log; restart uses it)")
    ap.add_argument("--url", default="http://127.0.0.1:8080")
    ap.add_argument("--label", default="")
    ap.add_argument("--turns", type=int, default=6, help="turns per conversation")
    ap.add_argument("--sizes", default="6000,32000", help="first-prompt sizes in tokens (A,B)")
    ap.add_argument("--max-tokens", type=int, default=96)
    ap.add_argument("--temperature", type=float, default=0.0)
    ap.add_argument("--effort", default="none", help="reasoning_effort ('' = the card's default)")
    ap.add_argument("--sibling-effort", default="high", help="siblings: reasoning_effort of the last sibling C")
    ap.add_argument("--no-tools", action="store_true", help="siblings: no tools JSON")
    ap.add_argument("--no-save", action="store_true")
    ap.add_argument("--restart", action="store_true", help="tier: restart the server and send X a third time")
    ap.add_argument("--purge", action="store_true", help="tier: drop the tier files from the file cache before a disk read")
    ap.add_argument("--image-size", default="512x384", help="image/delta: picture size WxH")
    a = ap.parse_args()
    cfg = json.loads(Path(a.config).read_text(encoding="utf-8"))
    key = (ROOT / "api_key.txt").read_text(encoding="utf-8").strip()
    cl = Client(a.url, key, LogTail(cfg.get("log")), a.max_tokens, a.temperature, a.effort)
    sizes = [int(x) for x in a.sizes.split(",") if x.strip()]
    label = a.label or f"{a.scenario}-{time.strftime('%H%M%S')}"
    res = []
    t_start = time.time()
    if a.scenario == "alternate":
        convs = [Conv("A", sizes[0]), Conv("B", sizes[1] if len(sizes) > 1 else sizes[0])]
        for _ in range(a.turns):
            for c in convs:
                c.step(cl, res, label, a.scenario)
    elif a.scenario == "siblings":
        system = "You are a careful log analyst.\n" + filler("S", sizes[0])
        tools = None if a.no_tools else TOOLS
        ca, cb = Conv("A", 200, system=system, tools=tools), Conv("B", 200, system=system, tools=tools)
        cc = Conv("C", 200, system=system, tools=tools, effort=a.sibling_effort)
        for c in (ca, cb, ca, cc):
            c.step(cl, res, label, a.scenario)
    elif a.scenario == "regenerate":
        c = Conv("A", sizes[0])
        c.step(cl, res, label, a.scenario)
        c.step(cl, res, label, a.scenario)
        c.history.pop()                                 # the same request again
        c.turn -= 1
        c.step(cl, res, label + "-regen", a.scenario)
        c.history.pop()                                 # turn 2 again with its user message edited (a sibling of the last turn)
        c.turn -= 1
        q, ans = c.history[-1]
        c.history[-1] = (q.replace("briefly", "in one short line"), ans)
        c.step(cl, res, label + "-edit", a.scenario)
    elif a.scenario == "image":
        iw, ih = (int(x) for x in a.image_size.lower().split("x"))
        c = Conv("A", sizes[0], image=png_rgb(iw, ih, 7))
        for _ in range(max(3, a.turns)):
            c.step(cl, res, label, a.scenario)
    elif a.scenario == "delta":
        iw, ih = (int(x) for x in a.image_size.lower().split("x"))
        c = Conv("A", sizes[0], image=png_rgb(iw, ih, 11))
        c.step(cl, res, label, a.scenario)
        for _ in range(max(2, a.turns) - 1):
            if not c.last_snapshot:
                raise SystemExit("no strata_snapshot in the reply: is STRATA_DELTA=1 set for the server?")
            c.step(cl, res, label + "-delta", a.scenario, delta=(c.last_snapshot["id"], len(c.last_msgs)))
        d_rec = res[-1]
        c.history.pop()                                 # the last turn again, now sent in full
        c.turn -= 1
        c.step(cl, res, label + "-full", a.scenario)
        same = res[-1]["text"] == d_rec["text"] and res[-1]["prompt_tokens"] == d_rec["prompt_tokens"]
        res[-1]["same_as_delta"] = same
        print(f"  full resend of the last delta turn: prompt {res[-1]['prompt_tokens']} vs {d_rec['prompt_tokens']}, "
              f"answer identical: {res[-1]['text'] == d_rec['text']}", flush=True)
        try:
            cl.chat([{"role": "user", "content": "hello"}], extra={"strata_delta": {"base": "0" * 32, "keep": 1}})
            print("  unknown base: NOT refused (expected 409)", flush=True)
            bad = None
        except urllib.error.HTTPError as ex:
            bad = ex.code
            body = ex.read().decode("utf-8", "replace")[:200]
            print(f"  unknown base: HTTP {bad} {body}", flush=True)
        res.append({"label": label + "-unknown-base", "scenario": a.scenario, "conv": "-", "turn": 0, "http_status": bad,
                    "prompt_tokens": None, "cached_tokens": None, "ttft_s": 0.0, "decode_tps": None, "cache": [],
                    "free_ram_mib": None, "free_commit_mib": None, "ts": time.strftime("%Y-%m-%d %H:%M:%S")})
    elif a.scenario == "tier":
        tier_dir = (cfg.get("env") or {}).get("NCX_CONV_TIER_DIR")
        ca, cb, cc, cd = (Conv(n, sizes[0]) for n in "ABCD")
        ca.step(cl, res, label, a.scenario)
        cb.step(cl, res, label, a.scenario)
        x_msgs, x_ram = ca.step(cl, res, label + "-ram", a.scenario)  # X: A's second turn, A restored from RAM

        def x_again(tag):
            if a.purge and tier_dir:
                print(f"  purged {purge_file_cache(tier_dir)} tier file(s) from the file cache", flush=True)
            text, rec = cl.chat(x_msgs, effort=ca.effort)
            rec.update({"label": label + tag, "scenario": a.scenario, "conv": "A", "turn": 2, "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                        "head": text[:80], "same_as_ram": text == x_ram})
            res.append(rec)
            show(rec)
            print(f"  X {tag}: answer identical to the RAM restore: {text == x_ram}", flush=True)
            return text

        cc.step(cl, res, label, a.scenario)
        cd.step(cl, res, label, a.scenario)
        time.sleep(2.0)                                 # the writer finishes A's file
        x_again("-disk")
        if a.restart:
            restart_server(a.config)
            cl.log = LogTail(cfg.get("log"))
            x_again("-disk-warm")
        for r in res:
            for t in r.get("tier", []):
                print(f"    [{r['conv']} t{r['turn']} {r['label']}] tier: {t}")
    elif a.scenario == "restart":
        c = Conv("A", sizes[0])
        for _ in range(max(1, a.turns)):
            c.step(cl, res, label, a.scenario)
        restart_server(a.config)
        cl.log = LogTail(cfg.get("log"))
        c.step(cl, res, label + "-after-restart", a.scenario)
    # summary
    print(f"\n{len(res)} requests in {time.time() - t_start:.0f} s")
    for ev in ("parked", "restored", "tier-write", "tier-load"):
        ms = [c["ms"] for r in res for c in r["cache"] if c["event"] == ev]
        if ms:
            print(f"  {ev}: n={len(ms)}  ms min/med/max {min(ms):.1f}/{sorted(ms)[len(ms) // 2]:.1f}/{max(ms):.1f}")
    later = [r for r in res if r["turn"] > 1]
    if later:
        hit = sum(1 for r in later if (r["cached_tokens"] or 0) > 0)
        print(f"  turns > 1 with cached_tokens > 0: {hit}/{len(later)}; cached/prompt = "
              f"{sum(r['cached_tokens'] or 0 for r in later)}/{sum(r['prompt_tokens'] or 0 for r in later)}")
    tps = [r["decode_tps"] for r in res if r["decode_tps"]]
    if tps:
        print(f"  decode tok/s median {sorted(tps)[len(tps) // 2]}")
    try:
        req = urllib.request.Request(a.url + "/metrics", headers={"Authorization": f"Bearer {key}"})
        m = json.loads(urllib.request.urlopen(req, timeout=10).read())
        cc = m.get("conversation_cache")
        print("  /metrics conversation_cache:", json.dumps(cc)[:600])
    except Exception as ex:                             # noqa: BLE001 - a summary extra
        print("  /metrics unavailable:", ex)
    if not a.no_save:
        RESULTS.parent.mkdir(parents=True, exist_ok=True)
        with open(RESULTS, "a", encoding="utf-8") as f:
            for r in res:
                f.write(json.dumps(r) + "\n")
        print("appended to", RESULTS)


if __name__ == "__main__":
    sys.exit(main())

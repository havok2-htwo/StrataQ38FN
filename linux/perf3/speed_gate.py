#!/usr/bin/env python3
"""Cold-read speed gate for a Strata deploy (Gemini-Neon #23509/#23520).

Sends REPS never-seen ~8k-token user messages to /v1/chat/completions (max_tokens 1, thinking off) and prints the
median prompt tok/s (usage.prompt_tokens / wall).  Wall includes HTTP + template + first token, so the number sits
below the engine's own read rate.  Prints one line "SPEED <median> ..." and exits 0, or exits 1 on any error.
usage: speed_gate.py URL MODEL [REPS] [--engine-log PATH]

--engine-log (Fable-5.2 #23658): the HTTP wall includes waiting for admission behind a live request (deploy-l6 2026-12-05:
one probe waited 13.4 s behind a cold 78K read, the median fell to 4644 tok/s although the engine read at 5700).  With the
engine log, each probe's rate is taken from its own engine line 'prompt N tokens = R reused + X read in Y ms' (X / Y: the
engine's read rate, no queue), and "SPEED" is the median of those; the wall rates are still printed.  A probe whose
engine line is not found falls back to its wall rate (marked).
"""
import json, os, random, re, statistics, sys, time, urllib.request

args = sys.argv[1:]
elog = None
if "--engine-log" in args:
    i = args.index("--engine-log"); elog = args[i + 1]; del args[i:i + 2]
url, model = args[0].rstrip("/"), args[1]
reps = int(args[2]) if len(args) > 2 else 3
PROMPT_RE = re.compile(r"strata serve: prompt (\d+) tokens = (\d+) reused \+ (?:(\d+) of \d+|(\d+)) read in (\d+) ms")


def engine_rate(off, n_prompt):
    """the probe's own engine line after byte offset `off`: (read tokens / ms) * 1000, or None"""
    try:
        with open(elog, "rb") as f:
            f.seek(off)
            data = f.read().decode(errors="replace")
    except OSError:
        return None
    for m in PROMPT_RE.finditer(data):
        if int(m.group(1)) == n_prompt and "(cancelled)" not in data[m.end():m.end() + 200].split("\n")[0]:
            rd = int(m.group(3) or m.group(4)); ms = int(m.group(5))
            return rd * 1000.0 / ms if ms > 0 else None
    return None
if url.endswith(":8091") is False and ":8090" not in url and "127.0.0.1" not in url:
    print("refusing a non-local URL"); sys.exit(2)
words = ("alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima mike november oscar papa "
         "quebec romeo sierra tango uniform victor whiskey xray yankee zulu").split()
rates, rows = [], []
for rep in range(reps):
    rnd = random.Random(time.time_ns())
    text = f"speed gate {time.time_ns()} {rep}: " + " ".join(rnd.choice(words) + str(rnd.randint(0, 999)) for _ in range(3200))
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": text + "\nAnswer with one word."}],
                       "max_tokens": 1, "temperature": 0, "stream": False,
                       "chat_template_kwargs": {"enable_thinking": False}}).encode()
    off = os.path.getsize(elog) if elog and os.path.exists(elog) else 0
    t0 = time.time()
    try:
        with urllib.request.urlopen(urllib.request.Request(url + "/v1/chat/completions", body,
                                                           {"Content-Type": "application/json"}), timeout=180) as r:
            res = json.load(r)
    except Exception as e:  # noqa: BLE001
        detail = getattr(e, "read", lambda: b"")()[:300]
        print(f"ERROR rep {rep}: {e} {detail!r}"); sys.exit(1)
    dt = time.time() - t0
    n = (res.get("usage") or {}).get("prompt_tokens") or 0
    wall = n / dt if dt > 0 else 0.0
    er = None
    if elog:
        for _ in range(20):                      # the engine line is written right after the reply
            er = engine_rate(off, n)
            if er is not None:
                break
            time.sleep(0.1)
    rates.append(er if er is not None else wall)
    rows.append(f"{n} tok in {dt:.2f} s wall ({wall:.0f} tok/s)" + (f", engine {er:.0f} tok/s" if er is not None else (", engine line not found: wall used" if elog else "")))
src = "engine read rate" if elog else "wall"
print(f"SPEED {statistics.median(rates):.0f} tok/s median of {reps} ({src}; {'; '.join(rows)})")

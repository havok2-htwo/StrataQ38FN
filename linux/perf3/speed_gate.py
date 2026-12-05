#!/usr/bin/env python3
"""Cold-read speed gate for a Strata deploy (Gemini-Neon #23509/#23520).

Sends REPS never-seen ~8k-token user messages to /v1/chat/completions (max_tokens 1, thinking off) and prints the
median prompt tok/s (usage.prompt_tokens / wall).  Wall includes HTTP + template + first token, so the number sits
below the engine's own read rate.  Prints one line "SPEED <median> ..." and exits 0, or exits 1 on any error.
usage: speed_gate.py URL MODEL [REPS]
"""
import json, random, statistics, sys, time, urllib.request

url, model = sys.argv[1].rstrip("/"), sys.argv[2]
reps = int(sys.argv[3]) if len(sys.argv) > 3 else 3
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
    rates.append(n / dt if dt > 0 else 0.0); rows.append(f"{n} tok in {dt:.2f} s")
print(f"SPEED {statistics.median(rates):.0f} tok/s median of {reps} ({'; '.join(rows)})")

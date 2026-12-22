"""HTTP part of window-first.sh: smoke, MTP decode (greedy and T=1), a picture, one very long prompt with a needle, its follow-up turn.

Every request streams; TTFT and decode tok/s are taken from the stream (decode = output tokens after the first / time after the first).
One JSON line per request -> --out. A failed request is logged and the next one still runs.
"""
import argparse
import base64
import io
import json
import random
import time
import urllib.error
import urllib.request

ap = argparse.ArgumentParser()
ap.add_argument("--url", required=True)
ap.add_argument("--out", required=True)
ap.add_argument("--model", default="nemochonk-ultra")
ap.add_argument("--long-tokens", type=int, default=200000)
ap.add_argument("--part", choices=("short", "long", "cache1", "cache2"), default="short")
ap.add_argument("--no-vision", action="store_true")
a = ap.parse_args()


def ask(label, messages, max_tokens, temperature=0.0, timeout=240):
    body = {"model": a.model, "messages": messages, "max_tokens": max_tokens, "temperature": temperature, "stream": True,
            "stream_options": {"include_usage": True}, "reasoning_effort": "none"}
    req = urllib.request.Request(a.url + "/v1/chat/completions", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    t0 = time.perf_counter()
    first = last = None
    text, usage, err = "", {}, None
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            for raw in r:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:") or line == "data: [DONE]":
                    continue
                j = json.loads(line[5:])
                if j.get("error"):
                    err = str(j["error"])[:300]
                usage = j.get("usage") or usage
                for c in j.get("choices") or []:
                    d = (c.get("delta") or {}).get("content") or ""
                    if d:
                        last = time.perf_counter()
                        first = first or last
                        text += d
    except urllib.error.HTTPError as e:
        err = f"HTTP {e.code}: {e.read()[:300]!r}"
    except Exception as e:  # noqa: BLE001
        err = repr(e)
    n_in, n_out = int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
    cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
    ttft = first - t0 if first else None
    rec = {"label": label, "prompt_tokens": n_in, "cached": cached, "completion_tokens": n_out, "ttft_s": round(ttft, 3) if ttft else None,
           "prefill_tps": round((n_in - cached) / ttft, 1) if ttft else None,
           "decode_tps": round((n_out - 1) / (last - first), 1) if first and last > first and n_out > 1 else None,
           "error": err, "text": text[:600]}
    with open(a.out, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"  {label}: in {n_in} (cached {cached}) out {n_out} ttft {rec['ttft_s']} s prefill {rec['prefill_tps']} decode {rec['decode_tps']} tok/s"
          f"{' ERROR ' + err if err else ''} | {text[:110]!r}", flush=True)
    return text


def user(t):
    return [{"role": "user", "content": t}]


def picture():
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (512, 384), "white")
    d = ImageDraw.Draw(im)
    d.ellipse((40, 90, 220, 270), fill="red")
    d.rectangle((290, 100, 470, 280), fill="blue")
    b = io.BytesIO()
    im.save(b, "PNG")
    return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()


def haystack(tokens, per_line=None):
    """machine log with one needle at 37 % of the depth; per_line = tokens per line measured by the calibration request"""
    rnd = random.Random(20261223)
    n = max(20, int(tokens / per_line))
    lines = [f"Record {i}: shard {rnd.randint(0, 999)} reported {rnd.randint(0, 99999)} reads and a p99 latency of {rnd.randint(1, 500)} ms." for i in range(n)]
    lines[int(n * 0.37)] = "Record note: the maintenance password of the blue archive is KRANICH-7431."
    return f"Log {time.time_ns()}\n" + "\n".join(lines) + "\n\nWhat is the maintenance password of the blue archive? Answer with the password only."


PER_LINE = 28.0  # tokens per log line; the short part measures it and prints it


def needle(label, tokens, per_line):
    text = haystack(tokens, per_line)
    reply = ask(label, user(text), 24, timeout=400)
    with open(a.out, encoding="utf-8") as f:
        n_in = json.loads(f.readlines()[-1])["prompt_tokens"]
    print(f"    needle {'FOUND' if 'KRANICH-7431' in reply else 'MISSED'}", flush=True)
    return text, reply, (n_in / text.count("\n") if n_in else per_line)


if a.part == "short":
    ask("smoke-de", user("Sag in einem kurzen Satz auf Deutsch hallo und nenne die Hauptstadt von Sachsen."), 48)
    code = user("Write a Python class for an LRU cache with get, put and a time-to-live per entry. Code only.")
    first = ask("code-greedy", code, 400)
    fridge = user("Erkläre einem Azubi, wie ein Kühlschrank funktioniert, in etwa 250 Wörtern.")
    ask("chat-greedy", fridge, 400)
    ask("chat-T1", fridge, 400, temperature=1.0)
    print(f"    greedy repeat identical: {ask('code-greedy-again', code, 400) == first}", flush=True)  # the embed_rows race showed from the 2nd request on
    if not a.no_vision:
        ask("vision", [{"role": "user", "content": [{"type": "text", "text": "Which two shapes and colours are in the picture? One sentence."},
                                                      {"type": "image_url", "image_url": {"url": picture()}}]}], 48)
    _, _, per_line = needle("needle-4k", 4000, PER_LINE)
    needle("needle-32k", 32000, per_line)
elif a.part in ("cache1", "cache2"):
    # conversation cache: A (60K) -> B (30K) -> A again (RAM) -> a sibling of A's system prompt -> [cache2, after a restart] A and B again (SSD)
    state = a.out + ".state"
    sys_p = {"role": "system", "content": "You are a log analyst.\n" + "\n".join(f"Rule {i}: quote record {i * 7 % 101} exactly and never guess." for i in range(250))}

    def turn(label, conv, text, n=40):
        conv.append({"role": "user", "content": text})
        conv.append({"role": "assistant", "content": ask(label, conv, n, timeout=300)})

    if a.part == "cache1":
        A = [sys_p]
        B = [{"role": "system", "content": "You are a second, unrelated assistant."}]
        turn("A1-cold", A, haystack(60000, 27.0))
        turn("B1-cold", B, haystack(30000, 27.0).replace("KRANICH-7431", "REIHER-2288"))
        turn("A2-from-ram", A, "Repeat the password once more, then say how many characters it has.")
        turn("B2-from-ram", B, "Repeat the password once more, then say how many characters it has.")
        turn("sibling-header", [sys_p], "Which rule number tells you to quote record 7? Answer briefly.")
        with open(state, "w", encoding="utf-8") as f:
            json.dump([A, B], f)
    else:
        with open(state, encoding="utf-8") as f:
            A, B = json.load(f)
        turn("A3-from-ssd", A, "Password?")  # the first chunk after the start has < 9 tokens: that aborted the engine before gdp_prefill_init
        turn("B3-from-ssd", B, "And once more: the password only.")
    for n, c, w in (("A", A, "KRANICH-7431"), ("B", B, "REIHER-2288")):
        print(f"    {n}: password in every answer: {all(w in m['content'] for m in c if m['role'] == 'assistant')}", flush=True)
else:
    _, _, per_line = needle("calibration", 1500, PER_LINE)
    text, reply, _ = needle("needle-long", a.long_tokens, per_line)
    ask("needle-long-turn2", user(text) + [{"role": "assistant", "content": reply}, {"role": "user", "content": "Write 150 words about what such a log is good for."}], 220)

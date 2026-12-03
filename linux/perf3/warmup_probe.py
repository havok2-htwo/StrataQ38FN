#!/usr/bin/env python3
"""Does a client warm-up after an answer (history without the thoughts, max_tokens 1) make the next turn fast?

Per rep: a fresh conversation (~CTX tokens of filler + a question) is answered with thinking on.  The
assistant message is stored WITHOUT its thoughts (content only).  Then
  A (no warm-up): the follow-up "Danke ..." is sent right away;
  B (warm-up):    the history up to the stored answer is sent first with max_tokens 1, then the follow-up.
Measured for the follow-up: TTFT, prompt and cached tokens (usage), so new = prompt - cached.
Standard library only.  Small load: one request at a time.
"""
import argparse, json, random, time, urllib.request

WORDS = ["apple", "river", "stone", "cloud", "garden", "window", "silver", "forest",
         "engine", "paper", "light", "mountain", "ocean", "table", "yellow", "bridge"]


def filler(seed, n):
    rnd = random.Random(seed)
    return " ".join(rnd.choice(WORDS) for _ in range(n))


def call(url, messages, max_tokens, thinking, stream=True):
    body = {"model": "probe", "stream": stream, "stream_options": {"include_usage": True}, "temperature": 0,
            "max_tokens": max_tokens, "chat_template_kwargs": {"enable_thinking": thinking}, "messages": messages}
    req = urllib.request.Request(url.rstrip("/") + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    t0 = time.time()
    out = {"ttft": None, "content": "", "reasoning": "", "usage": None}
    with urllib.request.urlopen(req, timeout=600) as f:
        for raw in f:
            if not raw.startswith(b"data: {"):
                continue
            j = json.loads(raw[6:])
            for ch in j.get("choices") or []:
                d = ch.get("delta") or {}
                if out["ttft"] is None and (d.get("content") or d.get("reasoning_content")):
                    out["ttft"] = time.time() - t0
                out["content"] += d.get("content") or ""
                out["reasoning"] += d.get("reasoning_content") or ""
            if j.get("usage"):
                out["usage"] = j["usage"]
    out["dur"] = time.time() - t0
    return out


def tokens(u):
    u = u or {}
    return u.get("prompt_tokens"), (u.get("prompt_tokens_details") or {}).get("cached_tokens")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--ctx", default="7000", help="filler words in the first user message; several: 7500,11000,14500")
    ap.add_argument("--answer", type=int, default=2500, help="max_tokens of the thinking answer")
    ap.add_argument("--follow-thinking", action="store_true",
                    help="warm-up and follow-up keep thinking on, like the answer (a client that does not toggle)")
    ap.add_argument("--allow-production", action="store_true",
                    help="allow port 8090 (only with the owner's explicit OK; light load: one request at a time)")
    a = ap.parse_args()
    if a.url.rstrip("/").endswith(":8090") and not a.allow_production:
        raise SystemExit("warmup_probe: refuses production's port 8090 (test servers run on 127.0.0.1:8091)")
    run = f"wp{int(time.time())}"
    rows = []
    for ctx in [int(x) for x in str(a.ctx).split(",")]:
      for rep in range(a.reps):
        for variant in ("A", "B"):
            seed = f"{run}/{ctx}/{variant}/{rep}"
            msgs = [{"role": "system", "content": f"[{seed}] You are a helpful assistant."},
                    {"role": "user", "content": "Here is a long note:\n" + filler(seed, ctx) +
                     "\n\nThink only briefly, then write an essay of about 700 words on why rivers shape cities."}]
            ans = call(a.url, msgs, a.answer, True)
            hist = msgs + [{"role": "assistant", "content": ans["content"]}]   # the thoughts are dropped
            warm = None
            if variant == "B":
                warm = call(a.url, hist, 1, a.follow_thinking)
            follow = call(a.url, hist + [{"role": "user", "content": "Danke! Fasse es in einem Satz zusammen."}],
                          400 if a.follow_thinking else 40, a.follow_thinking)
            p, c = tokens(follow["usage"])
            row = {"ctx": ctx, "valid": len(ans["content"]) > 200, "rep": rep, "variant": variant, "answer_tokens": (ans["usage"] or {}).get("completion_tokens"),
                   "answer_chars": len(ans["content"]), "reasoning_chars": len(ans["reasoning"]),
                   "warm_s": round(warm["dur"], 2) if warm else None, "warm_cached": tokens(warm["usage"])[1] if warm else None,
                   "follow_prompt": p, "follow_cached": c, "follow_new": (p - c) if p is not None and c is not None else None,
                   "follow_ttft": round(follow["ttft"] or -1, 3), "follow_dur": round(follow["dur"], 3)}
            rows.append(row)
            print(json.dumps(row), flush=True)
    for ctx in sorted({x["ctx"] for x in rows}):
        for v in ("A", "B"):
            r = [x for x in rows if x["variant"] == v and x["ctx"] == ctx and x["valid"]]
            if not r:
                print(f"ctx {ctx} {v}: no valid rep (the answer had no content)")
                continue
            tt = sorted(x["follow_ttft"] for x in r)
            nw = sorted(x["follow_new"] or 0 for x in r)
            pr = r[0]["follow_prompt"]
            print(f"ctx {ctx} {v}: follow-up prompt ~{pr}, TTFT median {tt[len(tt)//2]:.3f} s (all {tt}), new tokens {nw}")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Replay a Genesis3 call trace against an OpenAI-compatible endpoint (Strata :8090 / :8091).

The trace holds sizes and times only (no chat content): per call the start offset, prompt_tokens,
cached_tokens, max_tokens, completion_tokens and a conversation group. This tool rebuilds prompts of
the same size from synthetic words and keeps the PREFIX STRUCTURE: a call that was 99 % cached
extends the previous prompt of its group, a call that was cached up to 8,192 keeps only that much
and continues with new text (a fold swap, a new About-me pin). Prompts are many short messages, so
the server finds message boundaries like in real chats.

Not modelled: tools[], images, reasoning. One synthetic word is about one token (measured on
Qwen3.8 Flash Next: 15,000 words -> 15,021 tokens); the server's own counts are recorded per call.

Standard library only.  Examples:
  python g3_trace_replay.py trace_t1_fold_swap.json --dry-run
  python g3_trace_replay.py trace_t1_fold_swap.json --url http://127.0.0.1:8091 --out run_prod.jsonl
  python g3_trace_replay.py trace_t2_mission_burst.json --url http://127.0.0.1:8091 --foreign 171000@140
"""
import argparse
import hashlib
import json
import random
import sys
import threading
import time
import urllib.error
import urllib.request

WORDS = ["apple", "river", "stone", "cloud", "garden", "window", "silver", "forest",
         "engine", "paper", "light", "mountain", "ocean", "table", "yellow", "bridge"]
MSG_TOKENS = 400          # size of one synthetic message
MSG_OVERHEAD = 5          # role and separator tokens per message (estimate)
APPEND_SLACK = 64         # cached within this of the previous prompt: plain append


def words(seed, n):
    rnd = random.Random(seed)
    return " ".join(rnd.choice(WORDS) for _ in range(max(1, n)))


class Msg:
    __slots__ = ("role", "text", "tokens")

    def __init__(self, role, text, tokens):
        self.role, self.text, self.tokens = role, text, tokens


def new_messages(seed, tokens, first_role):
    """Messages worth `tokens`, roles alternating from first_role, the last one a user message."""
    out, left, index, role = [], max(1, tokens), 0, first_role
    while left > 0:
        size = min(MSG_TOKENS, left)
        body = max(1, size - MSG_OVERHEAD)
        out.append(Msg(role, words(f"{seed}/{index}", body), size))
        left -= size
        index += 1
        role = "assistant" if role == "user" else "user"
    out[-1].role = "user"
    return out


def total(msgs):
    return sum(m.tokens for m in msgs)


def keep_prefix(msgs, cached, prompt=None):
    """(kept messages, shared head of the next message): the first `cached` tokens of a prompt.

    A plain append (cached reaches the end and the new prompt is not shorter) keeps everything.
    Otherwise the cut is exact to the token: whole messages, then the first words of the next one,
    which the caller puts in front of its fresh text (the same message with another ending)."""
    if cached >= total(msgs) - APPEND_SLACK and (prompt is None or prompt >= total(msgs)):
        return list(msgs), None
    kept, acc = [], 0
    for m in msgs:
        if acc + m.tokens > cached:
            share = cached - acc - MSG_OVERHEAD
            head = (m.role, " ".join(m.text.split(" ")[:share])) if share >= 8 else None
            return kept, head
        kept.append(m)
        acc += m.tokens
    return kept, None


def plan(trace, run_id):
    """Per call: the message list to send, and per group the priming prompt (what was warm before t=0)."""
    last = {}       # group -> messages of its latest prompt
    root = []       # shared head (group 'ca', the first prompt): other groups borrow from it
    primes, items = [], []
    for n, call in enumerate(trace["calls"]):
        prompt, cached = int(call.get("prompt_tokens") or 0), int(call.get("cached_tokens") or 0)
        if prompt <= 0:
            continue
        group = call.get("group")
        key = group or f"single{n}"
        seed = f"{run_id}/{key}/{n}"
        base = last.get(key)
        if cached > 0 and (base is None or total(base) < cached - MSG_TOKENS):
            # More was warm than this trace has shown: it was read before t=0, so prime it.
            # Only the short common head (tools and system prompt, 8,192) is shared with the CA.
            if key != "ca" and root and cached <= 8192 + APPEND_SLACK:
                base = keep_prefix(root, cached)[0]
            else:
                base = new_messages(f"{run_id}/{key}/prime{n}", cached, "system" if key == "ca" else "user")
                if key == "ca":
                    base[0].role = "system"
                    root = root or base
                primes.append({"group": key, "messages": base, "tokens": total(base)})
        kept, head = keep_prefix(base, cached, prompt) if base else ([], None)
        fresh = new_messages(seed, max(1, prompt - total(kept)), "assistant" if kept and kept[-1].role == "user" else "user")
        if head:
            # The same message as before up to the cut, then other words: a token-exact shared prefix.
            fresh[0].role = head[0] if len(fresh) > 1 else "user"
            tail = fresh[0].text.split(" ")
            shared = head[1].split(" ")
            fresh[0].text = " ".join(shared + tail[: max(1, len(tail) - len(shared))])
        msgs = kept + fresh
        if key == "ca" and not root:
            root = msgs
        last[key] = msgs
        max_tokens = call.get("max_tokens")
        if max_tokens is None or int(max_tokens) > 1:
            observed = int(call.get("completion_tokens") or 0)
            max_tokens = max(2, observed) if observed > 0 else 64
        items.append({
            "n": n, "id": call.get("id"), "t": float(call["t"]), "kind": call.get("kind"), "group": key,
            "messages": msgs, "plan_prompt": total(msgs), "plan_new": max(1, total(msgs) - min(cached, total(kept) + (len(head[1].split(" ")) if head else 0))), "max_tokens": int(max_tokens),
            "trace_prompt": prompt, "trace_cached": cached, "observed_ms": call.get("observed_ms"),
        })
    return primes, items


def send(url, key, msgs, max_tokens, timeout):
    body = json.dumps({
        "model": "replay", "stream": True, "stream_options": {"include_usage": True},
        "temperature": 0.1, "max_tokens": max_tokens,
        "chat_template_kwargs": {"enable_thinking": False},
        "messages": [{"role": m.role, "content": m.text} for m in msgs],
    }).encode("utf-8")
    req = urllib.request.Request(url.rstrip("/") + "/v1/chat/completions", data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    if key:
        req.add_header("Authorization", "Bearer " + key)
    t0 = time.time()
    res = {"start": t0, "ttft_s": None, "end": None, "error": None, "prompt_tokens": None, "cached_tokens": None, "completion_tokens": None}
    try:
        with urllib.request.urlopen(req, timeout=timeout) as f:
            for raw in f:
                if not raw.startswith(b"data: {"):
                    continue
                try:
                    j = json.loads(raw[6:])
                except ValueError:
                    continue
                for ch in j.get("choices") or []:
                    d = ch.get("delta") or {}
                    if res["ttft_s"] is None and (d.get("content") or d.get("reasoning_content") or d.get("tool_calls")):
                        res["ttft_s"] = round(time.time() - t0, 3)
                u = j.get("usage")
                if u:
                    res["prompt_tokens"] = u.get("prompt_tokens")
                    res["cached_tokens"] = (u.get("prompt_tokens_details") or {}).get("cached_tokens")
                    res["completion_tokens"] = u.get("completion_tokens")
    except urllib.error.HTTPError as e:
        res["error"] = f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:200]}"
    except Exception as e:  # noqa: BLE001 - a replay records every failure and goes on
        res["error"] = f"{type(e).__name__}: {e}"
    res["end"] = time.time()
    res["duration_s"] = round(res["end"] - t0, 3)
    return res


def pct(values, p):
    if not values:
        return None
    s = sorted(values)
    return round(s[min(len(s) - 1, int(round((len(s) - 1) * p)))], 2)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("trace")
    ap.add_argument("--url", default="http://127.0.0.1:8091")
    ap.add_argument("--api-key", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--scale", type=float, default=1.0, help="stretch (>1) or squeeze (<1) the trace's start times")
    ap.add_argument("--foreign", default="", help="extra cold prompts from 'another client': TOKENS@SECONDS[,TOKENS@SECONDS]")
    ap.add_argument("--foreign-max-tokens", type=int, default=64)
    ap.add_argument("--from-t", type=float, default=None, help="replay only calls at or after this trace second (priming covers the rest)")
    ap.add_argument("--to-t", type=float, default=None)
    ap.add_argument("--no-prime", action="store_true", help="do not warm the prefixes that were warm before the trace began")
    ap.add_argument("--open-loop", action="store_true", help="start every call at its trace time, even if the group's previous call is still running")
    ap.add_argument("--timeout", type=float, default=900.0)
    ap.add_argument("--run-id", default="", help="text seed; a new id makes every prompt cold for the server")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    trace = json.load(open(args.trace, encoding="utf-8"))
    run_id = args.run_id or hashlib.sha1(f"{time.time()}".encode()).hexdigest()[:10]
    primes, items = plan(trace, run_id)

    # A window: everything before it only shapes the state; the last earlier prompt of each group is primed instead.
    if args.from_t is not None or args.to_t is not None:
        lo = args.from_t if args.from_t is not None else float("-inf")
        hi = args.to_t if args.to_t is not None else float("inf")
        before = [it for it in items if it["t"] < lo]
        items = [it for it in items if lo <= it["t"] <= hi]
        latest = {}
        for it in before:
            latest[it["group"]] = it
        primes = [{"group": g, "messages": it["messages"], "tokens": it["plan_prompt"]} for g, it in latest.items()
                  if not g.startswith("single")]
        base = min((it["t"] for it in items), default=0.0)
        for it in items:
            it["t"] -= base

    for spec in [s for s in args.foreign.split(",") if s.strip()]:
        tokens, at = spec.split("@")
        msgs = new_messages(f"{run_id}/foreign/{spec}", int(tokens), "user")
        items.append({"n": -1, "id": None, "t": float(at), "kind": "foreign", "group": f"foreign{spec}", "messages": msgs,
                      "plan_prompt": total(msgs), "plan_new": total(msgs), "max_tokens": args.foreign_max_tokens,
                      "trace_prompt": int(tokens), "trace_cached": 0, "observed_ms": None})
    items.sort(key=lambda it: it["t"])

    print(f"trace {trace.get('name')}: {len(items)} calls, {len(primes)} priming prompt(s), run id {run_id}, target {args.url}")
    for p in primes:
        print(f"  prime {p['group']}: {p['tokens']} tokens")
    if args.dry_run:
        for it in items:
            print(f"  t={it['t'] * args.scale:8.2f}s {str(it['kind']):11} {it['group']:12} prompt {it['plan_prompt']:7d} "
                  f"(trace {it['trace_prompt']:7d}) new {it['plan_new']:7d} (trace {it['trace_prompt'] - it['trace_cached']:7d}) max_tokens {it['max_tokens']}")
        return

    if not args.no_prime:
        for p in primes:
            r = send(args.url, args.api_key, p["messages"], 1, args.timeout)
            print(f"  primed {p['group']}: {r['prompt_tokens']} tokens, cached {r['cached_tokens']}, {r['duration_s']} s {r['error'] or ''}")

    out = open(args.out, "w", encoding="utf-8") if args.out else None
    lock = threading.Lock()
    group_free = {}                      # group -> threading.Event set when its running call ended
    results = []
    t_zero = time.time() + 1.0

    def run(it, wait_for):
        delay = t_zero + it["t"] * args.scale - time.time()
        if delay > 0:
            time.sleep(delay)
        if wait_for is not None and not args.open_loop:
            wait_for.wait()               # a chat sends its next turn only after the previous one came back
        r = send(args.url, args.api_key, it["messages"], it["max_tokens"], args.timeout)
        row = {k: it[k] for k in ("n", "id", "t", "kind", "group", "plan_prompt", "plan_new", "max_tokens", "trace_prompt", "trace_cached", "observed_ms")}
        row.update({"sched_s": round(it["t"] * args.scale, 3), "start_s": round(r["start"] - t_zero, 3), "end_s": round(r["end"] - t_zero, 3),
                    "late_s": round(r["start"] - t_zero - it["t"] * args.scale, 3), "start_utc": time.strftime("%H:%M:%S", time.gmtime(r["start"])),
                    **{k: r[k] for k in ("ttft_s", "duration_s", "prompt_tokens", "cached_tokens", "completion_tokens", "error")}})
        with lock:
            results.append(row)
            if out:
                out.write(json.dumps(row) + "\n")
                out.flush()
        it["done"].set()

    threads = []
    for it in items:
        it["done"] = threading.Event()
        prev = group_free.get(it["group"])
        group_free[it["group"]] = it["done"]
        th = threading.Thread(target=run, args=(it, prev), daemon=True)
        th.start()
        threads.append(th)
    for th in threads:
        th.join()
    if out:
        out.close()

    print(f"\n{'kind':11} {'calls':>5} {'dur p50':>8} {'p95':>7} {'max':>7} {'ttft p50':>9} {'p95':>7} {'trace p50':>10} {'p95':>7}")
    for kind in sorted({r["kind"] or "-" for r in results}):
        rows = [r for r in results if (r["kind"] or "-") == kind and not r["error"]]
        d = [r["duration_s"] for r in rows]
        tt = [r["ttft_s"] for r in rows if r["ttft_s"] is not None]
        ob = [r["observed_ms"] / 1000 for r in rows if r["observed_ms"]]
        print(f"{kind:11} {len(rows):5d} {pct(d, .5)!s:>8} {pct(d, .95)!s:>7} {max(d) if d else None!s:>7} {pct(tt, .5)!s:>9} {pct(tt, .95)!s:>7} {pct(ob, .5)!s:>10} {pct(ob, .95)!s:>7}")
    errors = [r for r in results if r["error"]]
    wall = max((r["end_s"] for r in results), default=0)
    print(f"wall {wall:.1f} s, errors {len(errors)}")
    slow = sorted((r for r in results if not r["error"] and r["duration_s"] >= 5), key=lambda r: -r["duration_s"])[:12]
    if slow:
        print("slowest calls (start UTC, kind, prompt/cached as the server counted, new planned, duration, ttft):")
        for r in slow:
            print(f"  {r['start_utc']} {str(r['kind']):11} {r['prompt_tokens']}/{r['cached_tokens']} new~{r['plan_new']} max_tokens {r['max_tokens']}: {r['duration_s']} s, ttft {r['ttft_s']}")
    for r in errors[:5]:
        print("  error:", r["kind"], r["error"])


if __name__ == "__main__":
    main()

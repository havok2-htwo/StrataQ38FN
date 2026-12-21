r"""Qualitaets-/Tempo-Benchmark fuer Qwen4 Q4_K_XL: Loop (aus / x2 / x3) x Thinking (off / low / high / xhigh).

Aufgaben (Daten in X:\dev\StrataQ38FN\eval-data, nicht hier):
  code: HumanEval+ Mini (EvalPlus v0.1.10), jede 4. Aufgabe (41)  -> Basis- + Plus-Tests gegen die kanonische Loesung
  math: MATH-500 Level 5 mit ganzzahliger Antwort, jede 2. (37)  -> letzte \boxed{} == Antwort

usage: loop_eval.py run   --cell NAME --effort off|low|high|xhigh [--loop N] [--limit K] [--url ...]
       loop_eval.py longctx --cell NAME [--tokens 220000]
Ergebnisse: results.jsonl (eine Zeile je Aufgabe; schon vorhandene (cell, effort, task) werden uebersprungen).
"""
import argparse
import gzip
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DATA = ROOT / "eval-data"
RESULTS = HERE / "results.jsonl"
KEY = (ROOT / "api_key.txt").read_text().strip()
MODEL = os.environ.get("LOOPBENCH_MODEL", "qwen4-35b-a3b-ud-q4_k_xl")
MAX_TOKENS = {"off": 4096, "low": 12288, "medium": 16384, "high": 24576, "xhigh": 32768}
PY = sys.executable


def tasks(suite="small"):
    """small: 41 Code + 37 Mathe (erster Lauf).  big: alle 164 HumanEval+, alle 74 MATH-L5, dazu AIME 2024+2025 (60).
    small ist eine Teilmenge von big, fertige Ergebnisse werden also weiterverwendet."""
    step = 4 if suite == "small" else 1
    he = [json.loads(l) for l in gzip.open(DATA / "HumanEvalPlus-Mini.jsonl.gz", "rt", encoding="utf-8")]
    out = [{"kind": "code", "id": p["task_id"], "p": p} for i, p in enumerate(he) if i % step == 0]
    m = [json.loads(l) for l in open(DATA / "math500.jsonl", encoding="utf-8")]
    l5 = [x for x in m if x["level"] == 5 and x["answer"].strip().lstrip("-").isdigit()]
    out += [{"kind": "math", "id": x["unique_id"], "p": x} for x in (l5[::2] if suite == "small" else l5)]
    if suite == "big":
        out += [{"kind": "aime", "id": x["id"], "p": x} for x in map(json.loads, open(DATA / "aime_2024_2025.jsonl", encoding="utf-8"))]
    return out


def prompt_of(t):
    if t["kind"] == "code":
        return ("Complete the following Python function. Reply with the complete function (including any imports and helper "
                "functions it needs) in a single ```python code block.\n\n```python\n" + t["p"]["prompt"] + "```")
    return t["p"]["problem"] + "\n\nPut the final answer (an integer) in \\boxed{}."  # math + aime


def ask(url, text, effort, loop, max_tokens, timeout=3600):
    body = {"model": MODEL, "messages": [{"role": "user", "content": text}], "max_tokens": max_tokens, "seed": 1}
    if os.environ.get("LOOPBENCH_TEMP"):          # z.B. 0 (greedy) oder 1.0; ohne: Server-Default
        body["temperature"] = float(os.environ["LOOPBENCH_TEMP"])
    if effort == "off" and os.environ.get("LOOPBENCH_OFF_EFFORT"):   # NemoChonk: "none" statt enable_thinking
        body["reasoning_effort"] = os.environ["LOOPBENCH_OFF_EFFORT"]
    elif effort == "off":
        body["chat_template_kwargs"] = {"enable_thinking": False}
    else:
        body["reasoning_effort"] = effort
    if loop:
        body["loop_passes"] = loop          # explizit: sonst laeuft "off" per loop_direct_t1 ohne Loop
    req = urllib.request.Request(url + "/v1/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json", "Authorization": "Bearer " + KEY})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.load(r)
    return d, time.time() - t0


def extract_code(s):
    blocks = re.findall(r"```(?:python|py)?\s*\n(.*?)```", s or "", re.S)
    return max(blocks, key=len) if blocks else (s or "")


CHECK = r'''
import json, math, sys, copy
p = json.load(open(sys.argv[1], encoding="utf-8"))
cand = open(sys.argv[2], encoding="utf-8").read()
ref_ns, ns = {}, {}
exec(p["prompt"] + p["canonical_solution"], ref_ns)
exec(p["prompt"] + "\n    pass\n", ns)
exec(cand, ns)
ref, fn, atol = ref_ns[p["entry_point"]], ns[p["entry_point"]], p["atol"]
def same(a, b):
    if isinstance(a, float) or isinstance(b, float):
        try: return math.isclose(a, b, rel_tol=1e-6, abs_tol=max(atol, 1e-6)) or (a != a and b != b)
        except TypeError: return False
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return a == b
n = 0
for inp in p["base_input"] + p["plus_input"]:
    want = ref(*copy.deepcopy(inp))
    got = fn(*copy.deepcopy(inp))
    if p["entry_point"] == "find_zero":            # EvalPlus: jede Nullstelle zaehlt (|poly(x)| <= 1e-6), nicht nur die der Referenz
        if isinstance(got, (int, float)) and abs(ref_ns["poly"](inp[0], got)) <= 1e-6:
            n += 1; continue
    if not same(got, want):
        print("FAIL", repr(inp)[:200], repr(got)[:100], repr(want)[:100]); sys.exit(1)
    n += 1
print("PASS", n)
'''


def grade_code(p, content):
    code = extract_code(content)
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "p.json").write_text(json.dumps(p), encoding="utf-8")
        (Path(d) / "c.py").write_text(code, encoding="utf-8")
        (Path(d) / "check.py").write_text(CHECK, encoding="utf-8")
        try:
            r = subprocess.run([PY, "-I", "check.py", "p.json", "c.py"], cwd=d, capture_output=True, text=True, timeout=60)
        except subprocess.TimeoutExpired:
            return False, "timeout"
    return r.returncode == 0 and r.stdout.startswith("PASS"), (r.stdout + r.stderr)[-300:]


def boxed(s):
    i = (s or "").rfind("\\boxed{")
    if i < 0:
        return None
    j, depth = i + 7, 1
    while j < len(s) and depth:
        depth += {"{": 1, "}": -1}.get(s[j], 0)
        j += 1
    return s[i + 7:j - 1]


def grade_math(p, content):
    b = boxed(content)
    if b is None:
        return False, "no boxed"
    v = re.sub(r"\\text\{.*?\}|\\[,!; ]|\^\\circ|\^\{\\circ\}|\$|\s|,", "", b).replace("\\dfrac", "\\frac")
    try:
        return int(v) == int(p["answer"]), b[:80]
    except ValueError:
        return False, b[:80]


def done_keys():
    if not RESULTS.exists():
        return set()
    return {(r["cell"], r["effort"], r["task"]) for r in map(json.loads, RESULTS.read_text(encoding="utf-8").splitlines()) if r.get("task")}


def run(a):
    seen = done_keys()
    pool = tasks(a.suite)
    if a.failed_of and tuple(a.failed_of.split(":")) != (a.cell, a.effort):
        # Stufenleiter: nur die Aufgaben, an denen die Basis (z.B. "ohne Loop, ohne Denken") gescheitert ist
        base = {r["task"]: r["ok"] for r in map(json.loads, RESULTS.read_text(encoding="utf-8").splitlines())
                if r.get("task") and (r["cell"], r["effort"]) == tuple(a.failed_of.split(":"))}
        missing = [t["id"] for t in pool if t["id"] not in base]
        if missing:
            sys.exit(f"Basis {a.failed_of} fehlt fuer {len(missing)} Aufgaben, erst die Basis laufen lassen")
        pool = [t for t in pool if not base[t["id"]]]
    todo = [t for t in pool if (a.cell, a.effort, t["id"]) not in seen][: a.limit or None]
    print(f"[{a.cell}/{a.effort}] {len(todo)} Aufgaben offen", flush=True)
    for k, t in enumerate(todo, 1):
        rec = {"cell": a.cell, "loop": a.loop or 1, "effort": a.effort, "task": t["id"], "kind": t["kind"]}
        try:
            d, wall = ask(a.url, prompt_of(t), a.effort, a.loop, MAX_TOKENS[a.effort])
            ch = d["choices"][0]
            content = ch["message"].get("content") or ""
            ok, info = (grade_code if t["kind"] == "code" else grade_math)(t["p"], content)
            u, tm = d.get("usage") or {}, d.get("timings") or {}
            rec.update(ok=ok, info=info, finish=ch.get("finish_reason"), wall_s=round(wall, 2),
                       completion_tokens=u.get("completion_tokens"),
                       reasoning_tokens=(u.get("completion_tokens_details") or {}).get("reasoning_tokens"),
                       decode_tps=tm.get("predicted_per_second"), prompt_tps=tm.get("prompt_per_second"))
        except Exception as e:                          # noqa: BLE001 - Fehler zaehlt als falsch, Lauf geht weiter
            rec.update(ok=False, error=repr(e)[:300])
        with open(RESULTS, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        if "content" in locals():                       # Antworten fuer spaeteres Nachbewerten
            with open(HERE / "answers.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps({k2: rec[k2] for k2 in ("cell", "effort", "task")} | {"content": content}, ensure_ascii=False) + "\n")
        print(f"  {k}/{len(todo)} {t['id']}: {'OK ' if rec['ok'] else 'X  '} {rec.get('completion_tokens')} tok "
              f"{rec.get('decode_tps')} tok/s {rec.get('finish') or rec.get('error', '')}", flush=True)


def longctx(a):
    """Nadel im Heuhaufen: ~a.tokens Tokens Fuelltext, Geheimzahl bei 40 %."""
    words = ["river", "stone", "lantern", "harbor", "copper", "meadow", "violet", "engine", "orchard", "glacier"]
    lines, i = [], 0
    while sum(map(len, lines)) < a.tokens * 3.0:
        lines.append(f"Log entry {i}: the {words[i % 10]} near the {words[(i * 7) % 10]} counted {i * 37 % 1000} {words[(i * 3) % 10]}s today.\n")
        i += 1
    lines.insert(int(len(lines) * 0.4), "Important: the secret code for the blue door is 73914.\n")
    text = "".join(lines) + "\nWhat is the secret code for the blue door? Answer with the number only."
    rec = {"cell": a.cell, "kind": "longctx"}
    try:
        d, wall = ask(a.url, text, "off", None, 32, timeout=3600)
        content = d["choices"][0]["message"].get("content") or ""
        rec.update(ok="73914" in content, answer=content[:80], prompt_tokens=(d.get("usage") or {}).get("prompt_tokens"),
                   wall_s=round(wall, 1), prompt_tps=(d.get("timings") or {}).get("prompt_per_second"))
    except Exception as e:                              # noqa: BLE001
        body = e.read().decode(errors="replace")[:400] if hasattr(e, "read") else ""
        rec.update(ok=False, error=(repr(e) + " " + body)[:600])
    with open(RESULTS, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    print("longctx:", rec, flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["run", "longctx"])
    ap.add_argument("--cell", required=True)
    ap.add_argument("--effort", default="high", choices=list(MAX_TOKENS))
    ap.add_argument("--loop", type=int, default=None)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--suite", default="small", choices=["small", "big"])
    ap.add_argument("--failed-of", default="", help='"cell:effort": nur Aufgaben, die diese Basis nicht geloest hat')
    ap.add_argument("--tokens", type=int, default=220000)
    ap.add_argument("--url", default="http://127.0.0.1:8080")
    a = ap.parse_args()
    run(a) if a.mode == "run" else longctx(a)

"""Tabelle aus results.jsonl: je Loop x Thinking Trefferquote Code/Mathe, Tokens, Tempo, Zeit."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
rows = [json.loads(l) for l in (HERE / "results.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
LOOPS = ["off", "x2", "x3", "q38-off", "q38-x2"]
EFFORTS = ["off", "low", "medium", "high", "xhigh"]


def med(xs):
    xs = sorted(x for x in xs if x is not None)
    return xs[len(xs) // 2] if xs else None


out = ["| Loop | Thinking | Code (HumanEval+) | Mathe (MATH L5) | gesamt | Tokens/Antw. (Median) | Thinking-Tokens (Median) | tok/s (Median) | abgeschnitten | Zeit gesamt |",
       "|---|---|---|---|---|---|---|---|---|---|"]
for c in LOOPS:
    for e in EFFORTS:
        r = [x for x in rows if x.get("cell") == c and x.get("effort") == e and x.get("task")]
        if not r:
            continue
        code = [x for x in r if x["kind"] == "code"]
        math = [x for x in r if x["kind"] == "math"]
        pct = lambda xs: f"{sum(x['ok'] for x in xs)}/{len(xs)} ({100 * sum(x['ok'] for x in xs) / len(xs):.0f}%)" if xs else "-"
        cut = sum(1 for x in r if x.get("finish") == "length")
        err = sum(1 for x in r if x.get("error"))
        mins = sum(x.get("wall_s") or 0 for x in r) / 60
        out.append(f"| {c} | {e} | {pct(code)} | {pct(math)} | {pct(r)} | {med(x.get('completion_tokens') for x in r)} | "
                   f"{med(x.get('reasoning_tokens') for x in r)} | {med(x.get('decode_tps') for x in r)} | {cut}{f' (+{err} Fehler)' if err else ''} | {mins:.0f} min |")
for x in rows:
    if x.get("kind") == "longctx":
        out.append(f"\nLangkontext ({x['cell']}): {'gefunden' if x.get('ok') else 'NICHT gefunden'}, {x.get('prompt_tokens')} Prompt-Tokens, "
                   f"{x.get('prompt_tps')} tok/s Prompt, {x.get('wall_s')} s, Antwort {x.get('answer') or x.get('error')!r}")
text = "\n".join(out)
(HERE / "REPORT.md").write_text(text + "\n", encoding="utf-8")
print(text)

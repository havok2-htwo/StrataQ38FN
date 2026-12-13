"""Auswertung des grossen Satzes (298 Aufgaben: 164 HumanEval+, 74 MATH L5, 60 AIME 24/25) -> REPORT_BIG.md.

Nur Zellen, die den grossen Satz komplett haben, kommen in die Tabelle; unvollstaendige werden mit Stand gelistet.
Dazu 95-%-Wilson-Intervall fuer gesamt und ein paarweiser Vergleich (gleiche Aufgaben: A richtig/B falsch vs. umgekehrt).
"""
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from loop_eval import tasks  # noqa: E402

BIG = {t["id"]: t["kind"] for t in tasks("big")}
rows = [json.loads(l) for l in (HERE / "results.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
NAMES = {"off": "Qwen4 ohne Loop", "x2": "Qwen4 Loop x2", "x3": "Qwen4 Loop x3",
         "q38-off": "Qwen3.8 ohne Loop", "q38-x2": "Qwen3.8 Loop x2"}
ORDER = [("off", "high"), ("x2", "low"), ("x2", "high"), ("x3", "low"), ("x3", "xhigh"),
         ("q38-off", "medium"), ("q38-off", "xhigh"), ("q38-x2", "medium"), ("q38-x2", "xhigh")]


def wilson(k, n, z=1.96):
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return 100 * (c - h), 100 * (c + h)


def med(xs):
    xs = sorted(x for x in xs if x is not None)
    return xs[len(xs) // 2] if xs else None


cells = {}
for c, e in ORDER:
    r = {x["task"]: x for x in rows if x.get("cell") == c and x.get("effort") == e and x.get("task") in BIG}
    cells[(c, e)] = r

out = ["| Modell | Denken | Code (164) | MATH L5 (74) | AIME 24/25 (60) | gesamt (298) | 95-%-Bereich | tok/s (Median) | abgeschnitten | Zeit |",
       "|---|---|---|---|---|---|---|---|---|---|"]
pend = []
for (c, e), r in cells.items():
    if len(r) < len(BIG):
        pend.append(f"- {NAMES[c]} / {e}: {len(r)}/{len(BIG)} Aufgaben")
        continue
    pct = lambda kind: f"{100 * sum(x['ok'] for x in r.values() if x['kind'] == kind) / sum(1 for x in r.values() if x['kind'] == kind):.1f} %"
    k = sum(x["ok"] for x in r.values())
    lo, hi = wilson(k, len(r))
    cut = sum(1 for x in r.values() if x.get("finish") == "length")
    err = sum(1 for x in r.values() if x.get("error"))
    out.append(f"| {NAMES[c]} | {e} | {pct('code')} | {pct('math')} | {pct('aime')} | **{100 * k / len(r):.1f} %** | {lo:.0f}-{hi:.0f} % | "
               f"{med(x.get('decode_tps') for x in r.values())} | {cut}{f' (+{err} Fehler)' if err else ''} | "
               f"{sum(x.get('wall_s') or 0 for x in r.values()) / 3600:.1f} h |")

full = [(ce, r) for ce, r in cells.items() if len(r) == len(BIG)]
if len(full) > 1:
    out += ["", "Paarweise (gleiche 298 Aufgaben): `+a/-b` = Zeile richtig & Spalte falsch / umgekehrt; * = Vorzeichentest p < 0.05", "",
            "| | " + " | ".join(f"{NAMES[c]} {e}" for (c, e), _ in full) + " |", "|---|" + "---|" * len(full)]
    for (c1, e1), r1 in full:
        cells_txt = []
        for (c2, e2), r2 in full:
            if (c1, e1) == (c2, e2):
                cells_txt.append("-")
                continue
            a = sum(1 for t in BIG if r1[t]["ok"] and not r2[t]["ok"])
            b = sum(1 for t in BIG if r2[t]["ok"] and not r1[t]["ok"])
            n = a + b
            p = min(1.0, 2 * sum(math.comb(n, i) for i in range(0, min(a, b) + 1)) / 2 ** n) if n else 1.0
            cells_txt.append(f"+{a}/-{b}{' *' if p < 0.05 else ''}")
        out.append(f"| {NAMES[c1]} {e1} | " + " | ".join(cells_txt) + " |")
if pend:
    out += ["", "Noch nicht fertig:"] + pend
text = "\n".join(out)
(HERE / "REPORT_BIG.md").write_text(text + "\n", encoding="utf-8")
print(text)
